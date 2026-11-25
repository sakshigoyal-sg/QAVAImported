"""
Enterprise provider cascade — selects the best available server-side AI provider.
Priority order: anthropic → gemini → groq → openrouter → togetherai → cerebras
Video order: anthropic → gemini → openrouter → togetherai (Groq/Cerebras have no vision)
"""
import os
import time
import logging

logger = logging.getLogger(__name__)

_PROVIDER_ORDER = ["anthropic", "gemini", "groq", "openrouter", "togetherai", "cerebras"]
_VIDEO_PROVIDER_ORDER = ["anthropic", "gemini", "openrouter", "togetherai"]

# ── Admin-configured platform keys (2026-11-24) ──────────────────────────────
# get_enterprise_providers() is synchronous and called from ~15 places across
# app.py/core/, so it can't itself await core.database.get_platform_api_keys()
# (an async DB call) on every invocation. Before this, it read _API_KEY_ENVS
# straight from os.environ, so a key a super_admin set via POST
# /api/admin/platform-keys (core.database.platform_api_keys, decision:
# PRIV-003/004 — a provider is "allowed for customer content" the moment an
# admin has configured a key for it, no separate curated allow-list) was
# invisible to this cascade: /api/admin/platform-keys worked for an explicit
# single-provider pick (app.py::_resolve_api_key, which does check the DB
# table) but never actually reached test generation, impact analysis, video,
# debate mode or nav_resolver, which all go through this module instead.
# Fixed with a small write-through cache, same "best-effort, JSON/DB is the
# real source of truth" posture as core/redis_memory.py: app.py's lifespan()
# primes it once at startup from the DB, and the two platform-key routes
# update it immediately on every set/delete — no polling, no TTL, always
# current within the same process.
_platform_keys_cache: dict = {}


def set_platform_keys_cache(keys: dict) -> None:
    """Replace the whole cache — called once at startup with every
    admin-configured key (core.database.get_platform_api_keys())."""
    global _platform_keys_cache
    _platform_keys_cache = dict(keys or {})


def set_platform_key_cache_entry(provider: str, api_key: str) -> None:
    """Called right after POST /api/admin/platform-keys writes the DB row."""
    _platform_keys_cache[(provider or "").strip().lower()] = (api_key or "").strip()


def clear_platform_key_cache_entry(provider: str) -> None:
    """Called right after DELETE /api/admin/platform-keys/{provider}."""
    _platform_keys_cache.pop((provider or "").strip().lower(), None)


# ── PRIV-004/005: customer-content provider allow-list ───────────────────────
# Every caller of get_enterprise_providers() in this codebase sends customer
# content (uploaded documents, release text, video frames, config design
# docs, KB context) to the provider it returns — there is no caller today
# that is provider-cascade-driven but NOT customer content. So the filter
# below is applied inside get_enterprise_providers() itself rather than at
# each call site, where it would be easy for a new caller to forget it.
def allowed_providers_for_customer_content():
    """None = every provider allowed (unset = no behaviour change). Otherwise
    the lower-cased, stripped set from ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT
    (comma-separated)."""
    raw = os.environ.get("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "").strip()
    if not raw:
        return None
    return {p.strip().lower() for p in raw.split(",") if p.strip()}


def is_provider_allowed_for_customer_content(provider: str) -> bool:
    allowed = allowed_providers_for_customer_content()
    return allowed is None or (provider or "").strip().lower() in allowed


class ProviderNotAllowedError(RuntimeError):
    """G1-2 (2026-11-23): raised by core.test_generator.call_ai() itself when
    `provider` is not on ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT — the
    mandatory, fail-closed backstop. Every call site that builds its own
    cascade already filters through get_enterprise_providers()/
    is_provider_allowed_for_customer_content() before this point (that's the
    normal path and the friendlier, earlier error for an explicit single-
    provider choice — see app.py::_resolve_api_key, core/debate_engine.py,
    core/model_router/router.py, core/copilot/rag/query_engine.py). This
    exists so a call that reaches call_ai() with a disallowed provider is
    refused there too, at the one real dispatch chokepoint every feature
    shares, rather than trusting every present and future caller to have
    checked first."""

# In-memory circuit breaker: a provider that just failed with an unambiguous,
# non-transient error (credits exhausted, invalid key, quota) is deprioritized
# for a bounded window instead of being re-attempted first on every single
# job. Performance finding (2026-07-09): the live job cascade
# (app.py::_run_enterprise_cascade) always tries providers in _PROVIDER_ORDER
# starting from anthropic — with Anthropic credits exhausted, every test-gen
# and impact-analysis job paid for a full failed anthropic attempt before
# falling through to a working provider. This doesn't touch generation
# quality (a circuit-broken provider was never going to succeed anyway) and
# self-heals: the breaker expires on its own once credits/keys are fixed, no
# restart needed.
_CIRCUIT_BREAK_SECONDS = 600
_circuit_broken_until: dict = {}  # provider -> epoch seconds

_NON_TRANSIENT_ERROR_SIGNATURES = [
    "credit balance is too low",
    "insufficient_quota",
    "invalid api key",
    "invalid_api_key",
    "incorrect api key",
    # Confirmed live (2026-07-12): Anthropic's actual 401 body reads
    # 'authentication_error' / 'invalid x-api-key' — the "x-" broke every
    # signature above (none of them matched), so a genuinely dead key was
    # retried with full exponential backoff on every single chunk of every
    # job instead of being circuit-broken after the first failure. Matching
    # on the error `type` field covers this and any future auth failure
    # (revoked/expired/malformed key) regardless of the exact message text.
    "authentication_error",
    "invalid x-api-key",
    # Daily quota/token caps (Gemini free tier: 20 req/day; Groq free tier:
    # 100k tokens/day) are technically 429s, but retrying the same provider
    # again this job is pointless — the window resets in minutes-to-hours,
    # not seconds. Circuit-breaking these stops every remaining chunk in a
    # job from wasting a full 3x-retry-with-backoff cycle against a provider
    # that's already known to be out for the day (2026-07-09 incident).
    "you exceeded your current quota",
    "resource_exhausted",
    "tokens per day",
    "requests per day",
]

# Incident (2026-07-24, root cause of test-case-count variance): Gemini uses the
# SAME error body — "You exceeded your current quota" / RESOURCE_EXHAUSTED — for
# both its per-DAY cap and its per-MINUTE throttle. The signatures above match
# both, so a 13-second per-minute throttle circuit-broke Gemini for 600s, i.e.
# for the rest of the job: every remaining chunk then fell through to a
# credit-exhausted fallback and was dropped. Same document, same prompts, 41
# cases on one run and 6 on the next, purely on where in the minute the throttle
# landed. Discriminate on the quota SCOPE the provider reports.
_PER_MINUTE_QUOTA_MARKERS = (
    "perminute", "per minute", "per-minute", "requests per minute",
    "tokens per minute", "rpm", "tpm",
)
_PER_DAY_QUOTA_MARKERS = (
    "perday", "per day", "per-day", "daily",
)


def quota_scope(error_str: str) -> str:
    """Classify a quota/rate error as 'minute' (short throttle — wait it out on
    the same provider), 'day' (out until the window resets — circuit-break), or
    '' (not a quota error). Per-day markers win when a body mentions both, since
    a daily cap is the binding constraint."""
    err_lower = (error_str or "").lower()
    if any(m in err_lower for m in _PER_DAY_QUOTA_MARKERS):
        return "day"
    if any(m in err_lower for m in _PER_MINUTE_QUOTA_MARKERS):
        return "minute"
    return ""


def mark_provider_failure(provider: str, error_str: str) -> None:
    """Record a provider failure. Only circuit-breaks on error signatures that
    won't resolve by retrying — a 429/503/timeout is left alone since those
    are exactly the transient cases retrying is supposed to handle."""
    err_lower = (error_str or "").lower()
    if quota_scope(error_str) == "minute":
        logger.info(
            "[EnterpriseProvider] %s hit a per-minute throttle (not circuit-breaking): %s",
            provider, (error_str or "")[:150],
        )
        return
    if any(sig in err_lower for sig in _NON_TRANSIENT_ERROR_SIGNATURES):
        _circuit_broken_until[provider] = time.time() + _CIRCUIT_BREAK_SECONDS
        logger.warning(
            "[EnterpriseProvider] %s circuit-broken for %ds after non-transient failure: %s",
            provider, _CIRCUIT_BREAK_SECONDS, error_str[:150],
        )


def _is_circuit_broken(provider: str) -> bool:
    broken_until = _circuit_broken_until.get(provider)
    if broken_until is None:
        return False
    if time.time() >= broken_until:
        # pop, not del: this runs from several chunk-worker threads at once, and
        # two of them can both see the entry expired — the second `del` raised
        # KeyError out of get_enterprise_providers() into the chunk.
        _circuit_broken_until.pop(provider, None)
        return False
    return True


def is_provider_circuit_broken(provider: str) -> bool:
    """Public wrapper — lets a caller skip a known-exhausted provider before
    even attempting a call, instead of only deprioritizing it in
    get_enterprise_providers()'s ordering."""
    return _is_circuit_broken(provider)

_API_KEY_ENVS = {
    "anthropic":   "ANTHROPIC_API_KEY",
    "gemini":      "GOOGLE_API_KEY",
    "groq":        "GROQ_API_KEY",
    "openrouter":  "OPENROUTER_API_KEY",
    "togetherai":  "TOGETHER_API_KEY",
    "cerebras":    "CEREBRAS_API_KEY",
    # OpenAI is deliberately NOT in _PROVIDER_ORDER — it must never become a
    # silent 7th fallback for the other 4 features' default cascades. It's
    # metadata-only here so it's resolvable when a caller explicitly passes
    # providers=[...] including "openai" (see get_enterprise_providers below).
    "openai":      "OPENAI_API_KEY",
}

_DEFAULT_MODELS = {
    # Perf finding (2026-07-11): Opus was the default for every enterprise
    # text-generation job (test-gen, impact analysis, FDD, config review).
    # These are schema-constrained JSON generation tasks, not open-ended
    # reasoning — Sonnet is 2-3x faster for this workload with comparable
    # structured-output quality given how heavily these prompts already
    # constrain format/content. Video/vision default (below) stays on Opus —
    # a different workload, not part of this speed complaint.
    "anthropic":   "claude-sonnet-4-6",
    "gemini":      "gemini-2.5-flash",
    "groq":        "openai/gpt-oss-120b",  # llama-3.3-70b-versatile retired from Groq's catalog (2026-09-27)
    "openrouter":  "google/gemma-4-31b-it:free",
    "togetherai":  "meta-llama/Llama-3.3-70B-Instruct-Turbo",
    "cerebras":    "gpt-oss-120b",
    "openai":      "gpt-4o",
}

# Vision-capable models for providers that support image input
_DEFAULT_VIDEO_MODELS = {
    "anthropic":   "claude-opus-4-6",
    "gemini":      "gemini-2.5-flash",
    "openrouter":  "meta-llama/Llama-3.2-11B-Vision-Instruct-Turbo:free",
    "togetherai":  "meta-llama/Llama-3.2-11B-Vision-Instruct-Turbo",
}


def get_enterprise_providers(video: bool = False, *, providers: list = None) -> list:
    """Return list of (provider, api_key, model) for available server-side providers.

    Providers that just failed with a non-transient error (see
    mark_provider_failure) are moved to the end rather than removed — still
    tried as a last resort if every other configured provider also fails, but
    no longer wasting the first attempt of every job on a guaranteed failure.

    `providers`, if given, is a caller-supplied allowlist that FULLY REPLACES
    the default _PROVIDER_ORDER/_VIDEO_PROVIDER_ORDER walk (not an
    intersection) — this lets a specific caller (e.g. the conversational
    test-gen chat) opt into a provider like "openai" that isn't part of the
    other 4 features' default cascade, without touching their behavior.
    Keyword-only so no positional caller can ever collide with it. Every
    existing call site passes nothing, so default behavior is unchanged."""
    if providers is not None:
        candidate_order = providers
        model_map = _DEFAULT_VIDEO_MODELS if video else _DEFAULT_MODELS
    else:
        candidate_order = _VIDEO_PROVIDER_ORDER if video else _PROVIDER_ORDER
        model_map = _DEFAULT_VIDEO_MODELS if video else _DEFAULT_MODELS
    allowed = allowed_providers_for_customer_content()
    result = []
    for p in candidate_order:
        if allowed is not None and p not in allowed:
            continue  # PRIV-004: not on the customer-content allow-list — skip, don't call it
        # Admin-configured platform key wins over the env var, matching
        # app.py::_resolve_api_key's own precedence for an explicit pick.
        key = _platform_keys_cache.get(p, "").strip() or os.getenv(_API_KEY_ENVS.get(p, ""), "").strip()
        if key:
            result.append((p, key, model_map.get(p, _DEFAULT_MODELS.get(p, ""))))
    healthy = [r for r in result if not _is_circuit_broken(r[0])]
    broken = [r for r in result if _is_circuit_broken(r[0])]
    return healthy + broken


def get_available_provider_names(video: bool = False) -> list:
    """Return just the names of available providers."""
    return [p for p, _, _ in get_enterprise_providers(video=video)]


def is_enterprise_available(video: bool = False) -> bool:
    return len(get_enterprise_providers(video=video)) > 0
