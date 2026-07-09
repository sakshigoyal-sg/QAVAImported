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


def mark_provider_failure(provider: str, error_str: str) -> None:
    """Record a provider failure. Only circuit-breaks on error signatures that
    won't resolve by retrying — a 429/503/timeout is left alone since those
    are exactly the transient cases retrying is supposed to handle."""
    err_lower = (error_str or "").lower()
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
        del _circuit_broken_until[provider]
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
}

_DEFAULT_MODELS = {
    "anthropic":   "claude-opus-4-6",
    "gemini":      "gemini-2.5-flash",
    "groq":        "llama-3.3-70b-versatile",
    "openrouter":  "meta-llama/llama-3.3-70b-instruct:free",
    "togetherai":  "meta-llama/Llama-3.3-70B-Instruct-Turbo",
    "cerebras":    "gpt-oss-120b",
}

# Vision-capable models for providers that support image input
_DEFAULT_VIDEO_MODELS = {
    "anthropic":   "claude-opus-4-6",
    "gemini":      "gemini-2.5-flash",
    "openrouter":  "meta-llama/Llama-3.2-11B-Vision-Instruct-Turbo:free",
    "togetherai":  "meta-llama/Llama-3.2-11B-Vision-Instruct-Turbo",
}


def get_enterprise_providers(video: bool = False) -> list:
    """Return list of (provider, api_key, model) for available server-side providers.

    Providers that just failed with a non-transient error (see
    mark_provider_failure) are moved to the end rather than removed — still
    tried as a last resort if every other configured provider also fails, but
    no longer wasting the first attempt of every job on a guaranteed failure."""
    order = _VIDEO_PROVIDER_ORDER if video else _PROVIDER_ORDER
    model_map = _DEFAULT_VIDEO_MODELS if video else _DEFAULT_MODELS
    result = []
    for p in order:
        key = os.getenv(_API_KEY_ENVS[p], "").strip()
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
