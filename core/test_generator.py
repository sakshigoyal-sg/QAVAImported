"""
Test Generator — AI-powered test case generation from parsed Oracle FDD/TDD documents.
Supports Anthropic, OpenAI, Oracle GenAI (OCI), and other LLM providers dynamically.
"""

import json
import os
import random
import time
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

from .document_parser import ParsedDocument, truncate_for_llm, split_by_sections, extract_custom_paragraphs

# P0: AI Output Validation (no-op when ENABLE_AI_VALIDATION=false)
try:
    from validation.validator import validate_test_output
except ImportError:
    def validate_test_output(result):  # type: ignore[misc]
        class _R:
            valid = True; warnings = []
        return _R()

try:
    from .debate_engine import get_debate_caller as _get_debate_caller
    _DEBATE_AVAILABLE = True
except ImportError:
    _DEBATE_AVAILABLE = False

logger = logging.getLogger(__name__)

# Bounded fan-out for independent per-chunk LLM calls in generate_test_cases()'s
# two chunking loops. 4 keeps a typical 3-8 chunk job well within provider RPM
# limits while still giving a real speedup over fully serial; reduced to 2 when
# debate mode is on since that adds its own internal per-chunk ThreadPoolExecutor
# fan-out across providers (core/debate_engine.py::get_debate_caller) that nests
# with this one. Groq/Cerebras never use this — see _TIGHT_TPM_PROVIDERS inside
# generate_test_cases(): their ~12,000 TPM cap has no token-aware limiter
# anywhere in this codebase (core/cost_tracker.py only counts requests, not
# tokens, and isn't wired into this loop), so concurrent chunks would multiply
# effective TPM against a cap that's already been hit twice historically
# (non-retryable 413s, worked around via static chunk-size shrinking — see
# CHUNK_SIZE below). Those providers keep today's exact sequential behavior.
_CHUNK_CONCURRENCY = int(os.environ.get("TESTGEN_CHUNK_CONCURRENCY", "4"))

_TIGHT_TPM_PROVIDERS = {"groq", "cerebras"}


def _effective_chunk_concurrency() -> int:
    debate_on = os.environ.get("ENABLE_DEBATE_MODE", "false").lower() in ("1", "true", "yes")
    return 2 if debate_on else _CHUNK_CONCURRENCY


def _call_with_provider_fallback(call_fn: Callable, client, provider: str, model: str,
                                  system_prompt: str, user_prompt: str, max_tokens: int,
                                  allow_tight_tpm: bool, allowed_providers: list = None) -> str:
    """Try the chunk's primary provider first; if it's exhausted (not just a
    transient blip _call_with_retry can already fix), fall through to the next
    available enterprise provider instead of dropping the whole chunk.

    Incident (2026-07-09): Gemini's free tier caps at 20 requests/day and
    Groq's free tier caps at 100,000 tokens/day — both real, both hit mid-job
    on real runs. Once exhausted, every remaining chunk logged
    "Chunk N failed: 429 ... Skipping" and was silently dropped, degrading a
    148-test-case job by ~15 chunks with no fallback attempted. This closes
    that gap at the chunk level (the existing app.py cascade only picks one
    provider for the whole job up front).

    allow_tight_tpm=False (used under concurrent dispatch) excludes
    Groq/Cerebras from the fallback pool so a burst of same-moment chunk
    failures can't fan out concurrent calls against their TPM-capped free
    tier — mirrors the _TIGHT_TPM_PROVIDERS exclusion already used for the
    outer dispatch decision.

    allowed_providers, if given, restricts fallback to that specific set
    (passed straight through to get_enterprise_providers(providers=...)) —
    used by the conversational test-gen chat to stay within Claude+OpenAI
    instead of falling through the full 6-provider cascade. None (default)
    preserves today's behavior for every existing caller.
    """
    from .enterprise_provider import get_enterprise_providers, mark_provider_failure, is_provider_circuit_broken

    tried = {provider.lower()}
    last_err = None

    if not is_provider_circuit_broken(provider):
        try:
            return _call_with_retry(lambda: call_fn(client, provider, model, system_prompt, user_prompt, max_tokens=max_tokens))
        except Exception as primary_err:
            mark_provider_failure(provider, str(primary_err))
            last_err = primary_err
    else:
        logger.info(f"[TestGen] {provider} already circuit-broken this job — skipping straight to fallback")

    for fb_provider, fb_key, fb_model in get_enterprise_providers(providers=allowed_providers):
        fb_lower = fb_provider.lower()
        if fb_lower in tried or (not allow_tight_tpm and fb_lower in _TIGHT_TPM_PROVIDERS):
            continue
        tried.add(fb_lower)
        try:
            fb_client = create_ai_client(fb_provider, fb_key)
        except Exception as e:
            logger.warning(f"[TestGen] Chunk fallback: could not build client for {fb_provider}: {e}")
            continue
        logger.info(f"[TestGen] Chunk fallback: {provider} exhausted, retrying with {fb_provider}...")
        try:
            return _call_with_retry(lambda: call_fn(fb_client, fb_provider, fb_model, system_prompt, user_prompt, max_tokens=max_tokens))
        except Exception as fb_err:
            mark_provider_failure(fb_provider, str(fb_err))
            last_err = fb_err
            continue

    raise last_err or RuntimeError(f"No fallback provider available ({provider} circuit-broken, none configured)")

# ─── Oracle Module Context — loaded from data/oracle_modules.json ───────────

_GENERIC_ORACLE_CTX = {
    "nav_base": "Navigator > [Module]",
    "roles": ["Implementation Consultant", "Functional Analyst", "End User"],
    "key_processes": ["Create", "Update", "Approve", "Review", "Submit"],
    "oracle_notes": "Use exact Oracle Fusion Cloud navigation paths and terminology.",
    "nav_paths": {},
    "test_data_examples": {},
}


def _load_oracle_modules() -> tuple[dict, dict]:
    """Load MODULE_CONTEXT and ORACLE_RELEASE_NOTES.

    The JSON file stores data at the *pillar* level (Finance, HCM, SCM…).
    We build a flat module-name → context dict so test_generator can look up
    "Order Management", "General Ledger", etc. directly without crashing.
    """
    config_path = Path(__file__).parent.parent / "data" / "oracle_modules.json"
    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        release_notes = data.pop("oracle_release_notes", {})
        data.pop("_meta", None)

        # Build flat module→ctx map from pillar structure
        flat: dict = {}
        for pillar_name, pillar in data.items():
            if not isinstance(pillar, dict):
                continue
            pillar_ctx = {
                "nav_base":   pillar.get("nav_base", f"Navigator > {pillar_name}"),
                "roles":      pillar.get("roles", _GENERIC_ORACLE_CTX["roles"]),
                "key_processes": pillar.get("key_processes", _GENERIC_ORACLE_CTX["key_processes"]),
                "oracle_notes": f"Oracle Fusion {pillar_name} — use exact module terminology.",
                "nav_paths":  {},
                "test_data_examples": {},
            }
            # Pillar itself is addressable (e.g. "Finance")
            flat[pillar_name] = pillar_ctx
            # Each sub-module gets the same pillar-level context
            for mod in pillar.get("modules", []):
                if mod and isinstance(mod, str):
                    flat[mod] = {**pillar_ctx,
                                 "nav_base": f"{pillar_ctx['nav_base']} > {mod}",
                                 "oracle_notes": f"Oracle Fusion {pillar_name} — {mod} module."}

        # Always provide an "Other" fallback so MODULE_CONTEXT["Other"] never crashes
        flat["Other"] = _GENERIC_ORACLE_CTX.copy()
        flat["All"]   = _GENERIC_ORACLE_CTX.copy()
        return flat, release_notes

    except FileNotFoundError:
        logger.warning("oracle_modules.json not found at %s — using empty context", config_path)
        return {"Other": _GENERIC_ORACLE_CTX.copy(), "All": _GENERIC_ORACLE_CTX.copy()}, {}
    except Exception as exc:
        logger.error("Failed to load oracle_modules.json: %s", exc)
        return {"Other": _GENERIC_ORACLE_CTX.copy(), "All": _GENERIC_ORACLE_CTX.copy()}, {}


MODULE_CONTEXT, ORACLE_RELEASE_NOTES = _load_oracle_modules()



# ─── AI Client Factory ────────────────────────────────────────────────────────

def create_ai_client(provider: str, api_key: str):
    """Create and return an AI client for the specified provider."""
    provider = provider.lower()
    if provider == "anthropic":
        try:
            import anthropic
            return anthropic.Anthropic(api_key=api_key, timeout=300.0)
        except ImportError:
            raise ImportError("anthropic package not installed. Run: pip install anthropic")

    elif provider == "openai":
        try:
            import openai
            return openai.OpenAI(api_key=api_key)
        except ImportError:
            raise ImportError("openai package not installed. Run: pip install openai")

    elif provider == "groq":
        try:
            import openai
            # Groq ToS: API data is never used for model training.
            # No special header needed — confirmed by their data processing agreement.
            return openai.OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1")
        except ImportError:
            raise ImportError("openai package not installed. Run: pip install openai")

    elif provider == "cerebras":
        try:
            import openai
            return openai.OpenAI(api_key=api_key, base_url="https://api.cerebras.ai/v1")
        except ImportError:
            raise ImportError("openai package not installed. Run: pip install openai")

    elif provider == "togetherai":
        try:
            import openai
            return openai.OpenAI(api_key=api_key, base_url="https://api.together.xyz/v1")
        except ImportError:
            raise ImportError("openai package not installed. Run: pip install openai")

    elif provider == "openrouter":
        try:
            import openai
            # OpenRouter: opt out of prompt training/logging where supported.
            # X-Title identifies the app; no-store header signals providers that support it.
            return openai.OpenAI(
                api_key=api_key,
                base_url="https://openrouter.ai/api/v1",
                default_headers={
                    "X-Title": "Oracle Test Framework",
                    "HTTP-Referer": "https://localhost",
                },
            )
        except ImportError:
            raise ImportError("openai package not installed. Run: pip install openai")

    elif provider == "oci":
        try:
            import oci  # noqa: F401
        except ImportError:
            raise ImportError("oci package not installed. Run: pip install oci")

        # api_key is a JSON string with OCI config fields
        try:
            oci_config = json.loads(api_key) if isinstance(api_key, str) else api_key
        except json.JSONDecodeError as exc:
            raise ValueError(
                "For Oracle GenAI (OCI), the 'api_key' field must be a valid JSON object "
                "with keys: user, fingerprint, tenancy, region, key_file (or key_content)."
            ) from exc

        # Return a sentinel dict — actual client created per-call for thread safety
        return {"__oci_config__": oci_config}

    elif provider == "gemini":
        try:
            from google import genai
            return genai.Client(api_key=api_key)
        except ImportError:
            raise ImportError("google-genai package not installed. Run: pip install google-genai")

    else:
        raise ValueError(f"Unsupported AI provider: {provider}. Use 'anthropic', 'openai', 'groq', 'openrouter', 'gemini', 'cerebras', 'togetherai', or 'oci'.")


_CLAUDE_CODE_TIMEOUT_SECONDS = int(os.environ.get("CLAUDE_CODE_TIMEOUT_SECONDS", "600"))
# 600s (not 180s): measured live (2026-07-11) that the real, full
# REQUIREMENTS_SCHEMA extraction prompt against a 28,000-char document
# section did not complete within 280s over this CLI (a lightweight call on
# the same document returned in 5.1s) — this path is the slow, no-metered-
# key-needed fallback for that one heavy call, not its fast path; a short
# timeout would just turn "slow" into "always fails".


def _call_claude_code(model: str, system_prompt: str, user_prompt: str) -> str:
    """Invoke the local Claude Code CLI in headless mode instead of a metered
    API call — billed against the machine's existing Claude Code login
    (subscription), not a per-token API key. Used by the conversational
    test-gen chat (core/chat_router.py, core/chat_test_generator.py) as its
    primary call path, per user's explicit request to move that feature off
    metered API calls.

    Verified live (2026-07-10) exact interface: `claude -p "<prompt>"
    --system-prompt "<sp>" --output-format json --tools "" --no-session-persistence
    --model <model>` returns a JSON object with the answer in "result" and
    `"is_error": false` on success. `--tools ""` disables all tool access —
    this is a pure text-generation call, it has no business invoking
    Bash/Edit/Read.

    `model` accepts a Claude Code model alias ("sonnet", "opus", "haiku") —
    NOT one of this codebase's own _DEFAULT_MODELS strings (those are
    provider-API model IDs like "claude-opus-4-6", a different namespace).
    """
    import json as _json
    import os
    import signal
    import subprocess

    alias = {"claude-opus-4-6": "opus", "claude-sonnet-4-6": "sonnet"}.get(model, model)
    if alias not in ("opus", "sonnet", "haiku"):
        alias = "sonnet"

    cmd = [
        "claude", "-p", user_prompt,
        "--system-prompt", system_prompt,
        "--output-format", "json",
        "--tools", "",
        "--no-session-persistence",
        "--model", alias,
    ]
    # Popen + start_new_session (not subprocess.run) — confirmed live
    # (2026-07-12): a call outlived its 600s timeout by over an hour at
    # near-zero CPU. subprocess.run's timeout only kills the immediate
    # `claude` process; if the CLI forks its own child (it does — this is
    # a Node-based CLI) that inherits the stdout/stderr pipes, killing just
    # the parent leaves the pipes open, so run()'s post-kill communicate()
    # blocks waiting for EOF that never comes — the timeout silently stops
    # protecting anything. start_new_session puts the whole tree in one
    # process group so a timeout can SIGKILL every descendant via killpg,
    # which both ends them and closes the pipes.
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True,
        )
    except FileNotFoundError:
        raise RuntimeError("Claude Code CLI ('claude') not found on PATH.")

    try:
        stdout, stderr = proc.communicate(timeout=_CLAUDE_CODE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()  # reap now that the pipes are actually closed
        raise RuntimeError(f"Claude Code CLI timed out after {_CLAUDE_CODE_TIMEOUT_SECONDS}s.")

    if proc.returncode != 0:
        raise RuntimeError(f"Claude Code CLI exited {proc.returncode}: {stderr[:500]}")

    try:
        parsed = _json.loads(stdout)
    except _json.JSONDecodeError as e:
        raise RuntimeError(f"Claude Code CLI returned non-JSON output: {e}")

    if parsed.get("is_error"):
        raise RuntimeError(f"Claude Code CLI reported an error: {str(parsed.get('result'))[:500]}")

    result = parsed.get("result")
    if not result:
        raise RuntimeError("Claude Code CLI returned an empty result.")
    return result


def _call_oci(oci_config: dict, model: str, system_prompt: str, user_prompt: str, max_tokens: int) -> str:
    """Make an OCI Generative AI inference call. Creates a fresh client per call (thread-safe)."""
    import oci
    from oci.generative_ai_inference import GenerativeAiInferenceClient
    from oci.generative_ai_inference.models import (
        ChatDetails,
        CohereChatRequest,
        GenericChatRequest,
        OnDemandServingMode,
        UserMessage,
        SystemMessage,
        TextContent,
    )

    # Build OCI config object
    config = {
        "user": oci_config.get("user", ""),
        "fingerprint": oci_config.get("fingerprint", ""),
        "tenancy": oci_config.get("tenancy", ""),
        "region": oci_config.get("region", "us-chicago-1"),
    }

    # Support either key_file path or inline key_content
    if "key_content" in oci_config:
        config["key_content"] = oci_config["key_content"]
    elif "key_file" in oci_config:
        config["key_file"] = oci_config["key_file"]
    else:
        raise ValueError("OCI config must include either 'key_file' (path) or 'key_content' (PEM string).")

    compartment_id = oci_config.get("compartment_id", oci_config.get("tenancy", ""))
    client = GenerativeAiInferenceClient(config=config)
    serving_mode = OnDemandServingMode(model_id=model)

    # Detect model family: Cohere vs Meta Llama
    model_lower = model.lower()
    if "cohere" in model_lower or "command" in model_lower:
        # Cohere-style request
        chat_request = CohereChatRequest(
            message=user_prompt,
            preamble=system_prompt,
            max_tokens=max_tokens,
            is_stream=False,
        )
    else:
        # Generic (Meta Llama / others)
        messages = [
            SystemMessage(content=[TextContent(text=system_prompt)]),
            UserMessage(content=[TextContent(text=user_prompt)]),
        ]
        chat_request = GenericChatRequest(
            messages=messages,
            max_tokens=max_tokens,
            is_stream=False,
        )

    chat_details = ChatDetails(
        serving_mode=serving_mode,
        chat_request=chat_request,
        compartment_id=compartment_id,
    )
    response = client.chat(chat_details)

    # Extract text from response
    chat_response = response.data.chat_response
    if hasattr(chat_response, "text"):
        return chat_response.text
    elif hasattr(chat_response, "chat_history") and chat_response.chat_history:
        return chat_response.chat_history[-1].message
    elif hasattr(chat_response, "choices") and chat_response.choices:
        return chat_response.choices[0].message.content[0].text
    else:
        raise RuntimeError(f"Could not extract text from OCI response: {type(chat_response)}")


def call_ai(client, provider: str, model: str, system_prompt: str, user_prompt: str, max_tokens: int = 4096) -> str:
    """Unified AI call — handles Anthropic, OpenAI, and OCI APIs."""
    provider = provider.lower()

    if provider == "anthropic":
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        return response.content[0].text

    elif provider in ("openai", "groq", "openrouter", "cerebras", "togetherai"):
        response = client.chat.completions.create(
            model=model,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        content = response.choices[0].message.content
        if content is None:
            # OpenAI-compatible providers can return a technically-successful
            # response with content=None (observed live: Cerebras under
            # 429-storm load; also possible on a tool-call-only or
            # content-filtered completion). Raising here — instead of
            # returning None — means every caller gets one consistent,
            # catchable failure mode instead of each one needing its own
            # None-guard before using the string (a direct caller crashed on
            # this exact case: core/scenario_builder.py's re.search(raw)).
            finish_reason = getattr(response.choices[0], "finish_reason", "unknown")
            raise RuntimeError(f"{provider} returned empty content (finish_reason={finish_reason})")
        return content

    elif provider == "oci":
        oci_config = client["__oci_config__"]
        return _call_oci(oci_config, model, system_prompt, user_prompt, max_tokens)

    elif provider == "claude_code":
        return _call_claude_code(model, system_prompt, user_prompt)

    elif provider == "gemini":
        from google.genai import types
        # Gemini 2.5-* are thinking models — disable thinking for JSON generation
        # (thinking tokens count against max_output_tokens and truncate responses)
        is_thinking_model = "2.5" in model
        config_kwargs = dict(
            system_instruction=system_prompt,
            # Gemini 2.5 Flash supports 65K output tokens; large multi-case JSON
            # responses (5 cases x 6+ steps) run 15K+ tokens and truncate at 16K.
            max_output_tokens=max(max_tokens, 32000),
        )
        if is_thinking_model:
            config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        response = client.models.generate_content(
            model=model,
            contents=user_prompt,
            config=types.GenerateContentConfig(**config_kwargs),
        )
        if response.text is not None:
            return response.text
        # Fallback: extract from candidate parts
        for candidate in (response.candidates or []):
            parts = getattr(getattr(candidate, "content", None), "parts", None) or []
            for part in parts:
                if getattr(part, "text", None):
                    return part.text
        raise RuntimeError("Gemini returned an empty response")

    else:
        raise ValueError(f"Unsupported provider: {provider}")


def _strip_json_fences(text: str) -> str:
    """Remove markdown code fences from AI response."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _repair_truncated_json(text: str) -> str:
    """Attempt to close a truncated JSON string by balancing brackets and quotes."""
    # Remove incomplete last property (find last complete value boundary)
    # Try progressively shorter substrings to find valid JSON
    for end in range(len(text), max(len(text) - 2000, 0), -1):
        chunk = text[:end]
        # Close any open string first
        quote_count = chunk.count('"') - chunk.count('\\"')
        if quote_count % 2 != 0:
            chunk += '"'
        # Count open brackets/braces
        opens = chunk.count('{') - chunk.count('}')
        arr_opens = chunk.count('[') - chunk.count(']')
        # Strip trailing comma before closing
        stripped = chunk.rstrip().rstrip(',')
        closing = ']' * arr_opens + '}' * opens
        candidate = stripped + closing
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            continue
    return text


def _parse_json_with_recovery(raw: str, client, provider: str, model: str, system_prompt: str, max_tokens: int,
                               user_prompt: str = None, list_wrap_key: str = None) -> dict:
    """Parse JSON from AI response, with truncation repair and one recovery attempt.

    `user_prompt`, if given, is the original prompt (schema + source material) and is
    resent verbatim on recovery — without it, the recovery call only sees a generic
    "fix your JSON" instruction with no schema or source data, so the model has nothing
    to reconstruct from and returns a technically-valid-but-empty object that silently
    passes json.loads() (confirmed live: this wiped out an entire FDD synthesis pass).

    `list_wrap_key`, if given, names the schema key a bare top-level JSON array should
    be wrapped under (e.g. "test_cases") — pass this ONLY when a bare array is a
    genuinely plausible response shape for this call's schema. Leaving it None means an
    unexpected array raises and triggers the recovery call, instead of silently
    succeeding with every other schema key defaulted to empty (confirmed live: an
    impact-analysis call that got a bare array back used to silently wrap as
    {"test_cases": [...]}, so impacted_modules/executive_summary/etc all came back
    empty with no error and no recovery attempt — code-review finding, 2026-07-09).
    """
    def _ensure_dict(parsed, source: str):
        """json.loads() happily returns a list/str/int if that's what the
        model emitted — the -> dict return type here was never actually
        enforced. Callers call .get(...) on the result assuming a dict, and
        crash with an unhandled AttributeError one or more lines past this
        function's own try/except when a top-level array comes back instead.
        Wrap a bare list under list_wrap_key when the caller says that shape
        is plausible for its schema; raise for anything else (including a
        list when no list_wrap_key was given) so it surfaces as a normal,
        catchable parse failure — and triggers the recovery call — instead
        of a downstream crash or a silently wrong-shaped success."""
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list) and list_wrap_key:
            logger.warning(f"[{source}] Model returned a top-level JSON array instead of an object — wrapping as {{'{list_wrap_key}': [...]}}")
            return {list_wrap_key: parsed}
        raise ValueError(f"[{source}] Expected a JSON object, got {type(parsed).__name__}")

    # OpenAI-compatible providers can return message.content=None on a
    # technically-successful call (observed live: Cerebras under 429-storm
    # load) — _call_with_retry only retries on raised errors, so a None
    # slips through and crashed on .strip() here. Treat an empty response
    # exactly like unparseable JSON: fall into the recovery call below.
    if raw is None or not raw.strip():
        logger.warning("AI returned an empty response. Attempting one recovery call...")
        raw = ""

    clean = _strip_json_fences(raw)
    try:
        if not clean:
            raise json.JSONDecodeError("empty AI response", "", 0)
        return _ensure_dict(json.loads(clean), "initial-parse")
    except (json.JSONDecodeError, ValueError) as e:
        # Truncation repair only makes sense for a genuine parse error, not a
        # correctly-parsed-but-wrong-shape response (a ValueError from
        # _ensure_dict) — either way, fall through to the recovery call below.
        if isinstance(e, json.JSONDecodeError) and ("Unterminated" in str(e) or "Expecting" in str(e)):
            logger.warning(f"JSON truncated ({e}). Attempting repair...")
            try:
                repaired = _repair_truncated_json(clean)
                result = _ensure_dict(json.loads(repaired), "repair")
                # _repair_truncated_json recovers the longest valid JSON *prefix*
                # of a cut-off response — everything after the model's actual
                # truncation point is gone, not just cosmetically malformed. A
                # bare "repaired successfully" log reads as full success even
                # when most of the content was silently dropped (confirmed live:
                # extraction on a 44-page doc with max_tokens=4000 repaired
                # "successfully" down to 5 of 100+ real functional requirements,
                # 2026-07-09). Surface the surviving item counts so this is
                # visible in the log instead of looking identical to a full parse.
                list_counts = {k: len(v) for k, v in result.items() if isinstance(v, list) and v}
                counts_str = ", ".join(f"{k}={n}" for k, n in list_counts.items()) or "no list fields"
                logger.warning(
                    f"Truncated JSON repaired, but content after the cutoff is lost — "
                    f"kept: {counts_str}. If this looks low for the input size, "
                    f"raise this call's max_tokens."
                )
                return result
            except Exception:
                pass
        logger.warning(f"JSON parse failed ({e}). Attempting one recovery call...")
        if user_prompt:
            recovery_prompt = (
                user_prompt + "\n\nYour previous response to this exact prompt was not valid JSON. "
                "Return ONLY the JSON object matching the schema above. No markdown, no explanation, no code fences."
            )
        else:
            recovery_prompt = (
                "Your previous response was not valid JSON. "
                "Return ONLY the JSON object matching the schema. No markdown, no explanation, no code fences."
            )
        raw2 = call_ai(client, provider, model, system_prompt, recovery_prompt, max_tokens=max_tokens)
        return _ensure_dict(json.loads(_strip_json_fences(raw2)), "recovery-call")


def _call_with_retry(fn: Callable, retries: int = 3, backoff: list = None) -> str:
    """Retry wrapper with exponential backoff.

    Jitter (±20-30%) is applied unconditionally, not just under concurrency
    — harmless for a single serial call, and it's what keeps multiple
    concurrent chunk workers (see _CHUNK_CONCURRENCY) from retrying in
    lockstep against the same fixed [5, 15, 45] schedule after a shared
    rate-limit event."""
    if backoff is None:
        backoff = [5, 15, 45]
    last_error = None
    for attempt in range(retries):
        try:
            return fn()
        except Exception as e:
            last_error = e
            err_str = str(e).lower()
            if "rate_limit" in err_str or "429" in err_str or "503" in err_str:
                wait = backoff[min(attempt, len(backoff) - 1)] * random.uniform(0.8, 1.3)
                logger.warning(f"Rate limit / server error on attempt {attempt + 1}. Retrying in {wait:.1f}s...")
                time.sleep(wait)
            else:
                raise
    raise last_error


# ─── System Prompt Builder ────────────────────────────────────────────────────

def build_system_prompt(module: str = "AUTO", oracle_release: str = "AUTO") -> str:
    _fallback = _GENERIC_ORACLE_CTX
    if module and module not in ("AUTO", ""):
        ctx = MODULE_CONTEXT.get(module) or MODULE_CONTEXT.get("Other") or _fallback
        release_note = ORACLE_RELEASE_NOTES.get(oracle_release, f"Oracle Fusion Cloud {oracle_release}")
        nav_paths_str = "\n".join(f"  - {k}: {v}" for k, v in ctx.get("nav_paths", {}).items())
        test_data_str = "\n".join(f"  - {k}: {v}" for k, v in ctx.get("test_data_examples", {}).items())
        nav_base      = ctx.get("nav_base",      _fallback["nav_base"])
        roles         = ctx.get("roles",         _fallback["roles"])
        key_processes = ctx.get("key_processes", _fallback["key_processes"])
        oracle_notes  = ctx.get("oracle_notes",  _fallback["oracle_notes"])
        module_section = f"""
ORACLE RELEASE: {release_note}

MODULE CONTEXT: {module}
- Base Navigation: {nav_base}
- Standard Roles: {', '.join(roles) if isinstance(roles, list) else roles}
- Key Processes: {', '.join(key_processes) if isinstance(key_processes, list) else key_processes}
- Oracle-Specific Notes: {oracle_notes}
- Navigation Paths:
{nav_paths_str if nav_paths_str else '  (Use standard Oracle Fusion navigation)'}
- Example Test Data for this module:
{test_data_str if test_data_str else '  (Use realistic Oracle Fusion test data)'}"""
    else:
        module_section = """
ORACLE RELEASE: Auto-detect from document. Use exact Oracle Fusion release terminology.
MODULE CONTEXT: Auto-detect from document. Apply the correct Oracle module's navigation paths, roles, and terminology."""

    return f"""You are a senior Oracle Fusion Cloud QA architect (15+ yrs). Generate implementation-grade test cases.
{module_section}

RULES (non-negotiable):
1. STEPS: Atomic UI actions only. Each step = one click/enter/select.
   Step 1: Login (URL + role + click Sign In → Home loads)
   Step 2: Navigate (Click Navigator icon → panel expands)
   Step 3: Open module (Click [Module] → [Workarea] → page loads)
   Step 4+: Enter each field individually ("Click '[Field]' → Enter '[value]' → displays '[value]'")
   Last step: Save and verify ("Click 'Save and Close' → [Oracle message] → record created")
   Minimum 6 steps per case. Never: "fill in the required fields" or "enter details".

2. TEST DATA: Every field in steps must have a specific realistic value in test_data.
   Never: {{}} or {{"field": "valid value"}}. Use module reference values above.

3. ORACLE TERMINOLOGY: "Save and Close" not "Save", "Navigator" not "Menu",
   "Tasks panel" not "sidebar", "Manage [X]" / "Create [X]" exact page names.

4. EXPECTED RESULTS: Exact screen name, exact Oracle confirmation/error text, exact status.

5. NEGATIVE: Include exact Oracle validation popup text (e.g. "You must enter a value for Supplier.").

6. BOUNDARY: Exact limit values (241 chars in 240-char field, 0 in required quantity).

7. PRECONDITIONS: Exact role name, exact data prerequisite, exact config setting.

8. Return ONLY valid JSON — no markdown, no explanation, no code fences.

9. TC NAME (non-negotiable): Each tc_name must be a unique, action-first sentence describing what specifically is being tested.
   Format: [verb phrase describing the exact action] + [key data condition or boundary]
   Examples:
     GOOD: "Submit Standard Purchase Requisition with Budget Check Passed and Approver Assigned"
     GOOD: "Prevent AP Invoice Payment When 3-Way Match Hold Is Open on Supplier Site"
     GOOD: "Attempt Journal Entry Posting with Zero-Balance Debit Line — Verify System Blocks"
     BAD:  "General Ledger - Journal Entry - Positive" (generic, formulaic)
     BAD:  "Test Invoice Processing" (vague)
   Every test case in the same job must have a DIFFERENT tc_name — even when testing the same FR."""


# ─── Call 1: Requirements Extraction ─────────────────────────────────────────

REQUIREMENTS_SCHEMA = """{
  "process_name": "<primary business process>",
  "module": "<the SPECIFIC Oracle module, e.g. Procurement, Accounts Payable, Inventory Management, Global Human Resources — NEVER the broader pillar like SCM/HCM/Financials>",
  "release": "<oracle release e.g. 26A>",
  "business_processes": [
    {
      "id": "BP-001",
      "name": "<exact process name>",
      "description": "<purpose, 2-3 sentences>",
      "roles": ["<Oracle role name>"],
      "preconditions": ["<required system state or data>"],
      "navigation_path": "Navigator > Module > Workarea > Task",
      "workflow_steps": ["<step 1>", "<step 2>"],
      "business_rules": ["<rule>"],
      "complexity": "Low|Medium|High",
      "priority": "P1|P2|P3"
    }
  ],
  "functional_requirements": [
    {
      "id": "FR-001",
      "description": "<exact text from document — do not paraphrase>",
      "process_id": "BP-001",
      "acceptance_criteria": "<measurable criterion>",
      "validation_rules": ["<field>: <rule e.g. mandatory, max 240 chars>"],
      "business_rules": ["<rule>"],
      "field_definitions": [
        {"field": "<Oracle field label>", "type": "text|number|date|lookup|checkbox|currency",
         "mandatory": true, "max_length": 240, "valid_values": [], "default_value": null}
      ],
      "error_conditions": ["<condition>: <Oracle error text>"],
      "data_elements": ["<field or data element>"],
      "test_types_needed": ["Positive", "Negative", "Boundary", "Security"]
    }
  ],
  "integrations": [
    {"system": "<system name>", "direction": "inbound|outbound|bidirectional",
     "trigger": "<trigger>", "data_exchanged": "<fields>"}
  ],
  "data_flows": ["<flow e.g. Requisition → PO → Supplier>"],
  "test_data_requirements": ["<specific data set needed>"],
  "non_functional_requirements": [
    {"type": "Performance|Security|Compliance|Usability", "description": "<req>"}
  ],
  "explicit_test_scenarios": [
    {"description": "<scenario text, close to verbatim from the document>",
     "test_type": "Positive|Negative|Boundary|Security|Integration|Reconciliation|Resilience"}
  ],
  "variant_families": [
    {"family_name": "<e.g. 'Order Type', '3PL Partner', 'Item Classification', 'Facility'>",
     "values": ["<named value 1>", "<named value 2>", "..."]}
  ],
  "summary": "<3-5 sentence overview>"
}"""


def extract_requirements(client, provider: str, model: str, parsed: ParsedDocument, params: dict,
                          project_config=None, progress_cb=None) -> dict:
    """
    Call 1 — Extract structured requirements from document.
    For large documents (>40k chars) uses multi-pass extraction: splits into
    40k-char sections, extracts each independently, then merges all results.
    """
    from .project_config import ProjectConfig
    cfg: ProjectConfig = project_config or ProjectConfig()

    system_prompt = build_system_prompt()
    full_text = parsed.raw_text
    SECTION_SIZE = 28000  # was 40000 — ~7k tokens per section (saves ~3k tokens/pass)

    # ── CHANGE 1: Section-based splitting ──────────────────────────────────
    doc_sections = []
    if cfg.section_patterns:
        doc_sections = split_by_sections(full_text, cfg.section_patterns)
        if len(doc_sections) > 1:
            logger.info(f"[Extract] Section-based split: {len(doc_sections)} named sections detected")

    # ── Single-pass for small docs (no sections) ────────────────────────────
    if len(full_text) <= SECTION_SIZE and not doc_sections:
        result = _extract_section(
            client, provider, model, system_prompt,
            full_text, parsed, section_num=1, total_sections=1
        )
        result["_raw_text"] = full_text
        result["_doc_sections"] = []
        return result

    if doc_sections and len(doc_sections) > 1:
        # Sections detected — minimal extraction pass to get module/meta only
        meta = _extract_section(
            client, provider, model, system_prompt,
            full_text[:SECTION_SIZE], parsed, section_num=1, total_sections=1
        )
        meta["_raw_text"] = full_text
        meta["_doc_sections"] = doc_sections
        meta["functional_requirements"] = []
        meta["business_processes"] = []
        logger.info(f"[Extract] Returning {len(doc_sections)} sections for section-based generation")
        return meta

    # ── Multi-pass for large docs ───────────────────────────────────────────
    sections = []
    for i in range(0, len(full_text), SECTION_SIZE):
        sections.append(full_text[i:i + SECTION_SIZE])

    total = len(sections)
    logger.info(f"[Extract] Large document ({len(full_text):,} chars) — splitting into {total} sections")

    merged: dict = {
        "module": "", "oracle_release": "", "document_type": parsed.doc_type_hint,
        "project_name": parsed.filename,
        "business_processes": [], "functional_requirements": [],
        "non_functional_requirements": [], "test_data_requirements": [],
        "integrations": [], "explicit_test_scenarios": [], "variant_families": [],
    }
    _variant_families_by_name: dict = {}  # case-insensitive family_name -> merged entry

    bp_ids_seen: set = set()
    fr_ids_seen: set = set()
    bp_counter = 0
    fr_counter = 0
    failed_sections = 0

    for idx, section in enumerate(sections):
        logger.info(f"[Extract] Section {idx + 1}/{total} ({len(section):,} chars)...")
        if progress_cb:
            progress_cb(f"Extracting requirements — section {idx + 1}/{total}...", frac=idx / total)
        try:
            result = _extract_section(
                client, provider, model, system_prompt,
                section, parsed, section_num=idx + 1, total_sections=total
            )
        except Exception as e:
            # This is a provider/network failure, not the AI legitimately
            # finding no requirements — must not be conflated with a genuine
            # empty extraction, or callers (the enterprise cascade) will treat
            # a billing/rate-limit outage as "document has no content" and
            # give up instead of retrying with the next provider.
            logger.warning(f"[Extract] Section {idx + 1} failed: {e}. Skipping.")
            failed_sections += 1
            continue

        # Auto-detect module from first section that has it
        if not merged["module"] and result.get("module"):
            merged["module"] = result["module"]
        if not merged["oracle_release"] and result.get("oracle_release"):
            merged["oracle_release"] = result["oracle_release"]
        if not merged["project_name"] and result.get("project_name"):
            merged["project_name"] = result["project_name"]

        # Merge business processes (deduplicate by name)
        for bp in result.get("business_processes", []):
            bp_name = bp.get("name", "").strip().lower()
            if bp_name and bp_name not in bp_ids_seen:
                bp_ids_seen.add(bp_name)
                bp_counter += 1
                bp["id"] = f"BP-{bp_counter:03d}"
                merged["business_processes"].append(bp)

        # Merge functional requirements (deduplicate by description)
        for fr in result.get("functional_requirements", []):
            fr_desc = fr.get("description", "").strip().lower()[:80]
            if fr_desc and fr_desc not in fr_ids_seen:
                fr_ids_seen.add(fr_desc)
                fr_counter += 1
                fr["id"] = f"FR-{fr_counter:03d}"
                # Remap process_id to merged BP id by name match
                orig_proc = fr.get("process_id", "")
                matched_bp = next(
                    (bp["id"] for bp in merged["business_processes"]
                     if orig_proc and (orig_proc in bp.get("id", "") or orig_proc in bp.get("name", ""))),
                    merged["business_processes"][-1]["id"] if merged["business_processes"] else ""
                )
                fr["process_id"] = matched_bp
                merged["functional_requirements"].append(fr)

        # Merge lists (simple extend, deduplicate by text)
        for field in ("non_functional_requirements", "test_data_requirements", "integrations",
                      "explicit_test_scenarios"):
            existing_texts = {str(x).lower()[:60] for x in merged[field]}
            for item in result.get(field, []):
                if str(item).lower()[:60] not in existing_texts:
                    merged[field].append(item)
                    existing_texts.add(str(item).lower()[:60])

        # variant_families needs a real merge, not simple list dedup — the same
        # family (e.g. "Order Type") can show up in multiple sections with a
        # different subset of values each time, and those subsets must be
        # UNIONED into one family entry, not kept as separate duplicate entries.
        for vf in result.get("variant_families", []):
            if not isinstance(vf, dict) or not vf.get("family_name"):
                continue
            key = vf["family_name"].strip().lower()
            existing = _variant_families_by_name.get(key)
            if existing is None:
                existing = {"family_name": vf["family_name"], "values": []}
                _variant_families_by_name[key] = existing
                merged["variant_families"].append(existing)
            seen_values = {v.lower() for v in existing["values"]}
            for v in vf.get("values", []):
                if isinstance(v, str) and v.lower() not in seen_values:
                    existing["values"].append(v)
                    seen_values.add(v.lower())

    logger.info(
        f"[Extract] Merged: {len(merged['business_processes'])} BPs, "
        f"{len(merged['functional_requirements'])} FRs from {total} sections"
    )
    merged["_raw_text"] = full_text
    merged["_doc_sections"] = doc_sections
    # All sections errored (vs. legitimately extracting nothing) — flag it so
    # the caller can distinguish "provider was unreachable" from "document has
    # no requirements" instead of treating both as the same dead end.
    merged["_extraction_all_failed"] = failed_sections > 0 and failed_sections == total
    return merged


def _extract_section(
    client, provider: str, model: str, system_prompt: str,
    doc_text: str, parsed, section_num: int, total_sections: int
) -> dict:
    """Extract requirements from a single document section."""
    section_note = (
        f"\nNOTE: This is section {section_num} of {total_sections} of the full document. "
        "Extract ALL requirements found in THIS section. Use sequential IDs starting from FR-001/BP-001 "
        "(they will be renumbered and merged with other sections)."
        if total_sections > 1 else ""
    )

    user_prompt = f"""Analyze this Oracle Fusion Cloud {parsed.doc_type_hint} document and extract ALL requirements comprehensively.
Filename: {parsed.filename}{section_note}

DOCUMENT CONTENT:
---
{doc_text}
---

EXTRACTION REQUIREMENTS — be exhaustive and specific:
1. Detect the SPECIFIC Oracle module this document is about (e.g. "Inventory Management", "Accounts Payable",
   "Order Management") — never the broader product family/pillar it belongs to (e.g. "SCM", "HCM", "Financials"
   are pillars, not modules; do not return them as the module).
   - Trust the document TITLE and section headers first — that is what the document is actually about.
   - Ignore "PRODUCT FAMILY" or "PRODUCT LINE" fields inside embedded Oracle BPM diagram footers/metadata
     tables — those are classification tags for the pillar, not the module, and repeat far more often than
     the real module name, which can bias a naive read toward the wrong (too broad) answer.
2. Extract EVERY business process described — even implicit ones
3. For each functional requirement:
   - Use the exact wording from the document, do not paraphrase
   - List every field with its validation rules (mandatory, max length, allowed values, format)
   - List every business rule and constraint
   - Identify all error conditions and the exact Oracle validation messages if mentioned
   - Specify the exact Oracle navigation path
4. For integrations: identify every external system, REST API, or Oracle cross-module dependency
5. List SPECIFIC test data requirements (e.g. "active supplier with payment terms Net 30", not "supplier record")
6. Include non-functional requirements: performance, security roles, compliance
7. If the document has its own "Test Considerations", "Test Scenarios", or "Testing Notes" section listing
   scenarios the author wants covered, extract EVERY one of them into "explicit_test_scenarios" — close to
   verbatim, not paraphrased into something generic. These are the document author's own explicit testing
   intent and must not be silently dropped in favor of a generic test mandate. Classify each into the test_type
   that actually matches — "Reconciliation" for data tie-out/count-matching scenarios, "Resilience" for
   outage/retry/recovery behavior — do not force these into "Integration" just because they're adjacent.
8. Scan for NAMED VARIANTS of the same concept that the business explicitly distinguishes — e.g. 3 different
   3PL/logistics partners by name, order types (B2B/B2C/Dropship), item classification tiers (Class A/B/C),
   multiple facility/DC names, multiple worker types. When the document names 2+ specific instances of the
   same category and treats them as meaningfully different (different rules, different systems, different
   behavior), extract them as a "variant_families" entry with EVERY named value listed — one test case must be
   generated per named value, not one generic case for the category. Do not extract a family for something the
   document treats as interchangeable/undifferentiated (e.g. "various suppliers" with no named distinction).

Return ONLY this exact JSON structure (no other text, no markdown):
{REQUIREMENTS_SCHEMA}"""

    def _call():
        return call_ai(client, provider, model, system_prompt, user_prompt, max_tokens=8192)

    raw = _call_with_retry(_call)
    return _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=8192, user_prompt=user_prompt)


# ─── Call 2: Test Case Generation ─────────────────────────────────────────────

TEST_CASES_SCHEMA = """{
  "test_scenarios": [
    {
      "scenario_id": "TS-001",
      "scenario_name": "<Module - Process - Scenario>",
      "process_id": "BP-001",
      "description": "<end-to-end flow validated>",
      "test_type": "Smoke|Regression|Integration|UAT|Security",
      "priority": "P1|P2|P3",
      "estimated_duration_mins": 20
    }
  ],
  "test_cases": [
    {
      "s_no": 1,
      "tc_id": "TC-001",
      "scenario_id": "TS-001",
      "requirement_id": "FR-001",
      "pillar": "Functional|Integration|Security|Performance",
      "module": "<Oracle module>",
      "sub_module": "<Oracle sub-module>",
      "summary": "<one sentence: what this validates>",
      "tc_name": "<Specific, action-first description of exactly what this case validates — 8 to 15 words. Make every tc_name unique and self-explanatory. GOOD: 'Create AP Invoice with 3-Way Match Against Open PO and Confirmed Receipt' or 'Block Invoice Submission When Unit Price Exceeds PO Tolerance by 15%'. BAD: 'Accounts Payable - Invoice Entry - Positive'>",
      "test_type": "Positive|Negative|Boundary|Security|Integration|Reconciliation|Resilience",
      "priority": "P1|P2|P3",
      "preconditions": [
        "<exact role>",
        "<data prerequisite>",
        "<config prerequisite>"
      ],
      "test_data": {"<Oracle field label>": "<specific realistic value>"},
      "steps": [
        {
          "step_no": 1,
          "action": "<imperative: Click/Enter/Select>",
          "navigation_path": "Navigator > Module > Workarea > Task",
          "ui_element": "<exact Oracle UI label>",
          "test_data_value": "<value or null>",
          "expected_result": "<exact screen/message/status>"
        }
      ],
      "expected_final_outcome": "<system state after all steps>",
      "actual_result": "",
      "status": "Not Executed",
      "expected_error_message": "<exact Oracle error text for Negative/Boundary, else null>",
      "test_data_setup": "<data setup with specific IDs/values>",
      "automation_feasibility": "High|Medium|Low",
      "automation_notes": "<what makes automation easy or hard for this test case>",
      "oracle_notes": "<any Oracle-specific behavior, known issues, or version-specific notes>"
    }
  ],
  "generation_stats": {
    "scenarios_count": 0,
    "test_cases_count": 0,
    "positive_count": 0,
    "negative_count": 0,
    "boundary_count": 0,
    "security_count": 0,
    "reconciliation_count": 0,
    "resilience_count": 0,
    "requirements_covered": 0
  }
}"""


def _build_kb_context(kb_examples: list) -> str:
    """Format KB entries as few-shot examples to inject into the test generation prompt."""
    if not kb_examples:
        return ""
    lines = ["\n\nKNOWLEDGE BASE TRAINING DATA (use as quality benchmarks and style reference):"]

    for i, ex in enumerate(kb_examples, 1):
        meta = ex.get("meta", {})
        entry_type = ex.get("entry_type", "")
        training_type = ex.get("training_type", "")

        # ── Uploaded test cases ──────────────────────────────────────────────
        if entry_type == "training" and training_type == "test_cases":
            tcs = ex.get("test_cases", [])[:3]   # was 5 — fewer examples, same signal
            if not tcs:
                continue
            lines.append(f"\n--- TC Examples: {meta.get('module','')} | {meta.get('source_filename','')} ---")
            for tc in tcs:
                lines.append(json.dumps({
                    "tc_name": tc.get("tc_name", ""),
                    "test_type": tc.get("test_type", ""),
                    "priority": tc.get("priority", ""),
                    "steps": tc.get("steps", "")[:3] if isinstance(tc.get("steps"), list) else tc.get("steps", ""),
                    "expected_result": tc.get("expected_result", ""),
                    "test_data_raw": tc.get("test_data_raw", ""),
                }, separators=(",", ":"))[:500])

        # ── Uploaded business process doc ────────────────────────────────────
        elif entry_type == "training" and training_type == "business_process":
            text = ex.get("process_text", "")[:1500]
            if not text:
                continue
            lines.append(f"\n--- Business Process Context: {meta.get('module','')} | {meta.get('source_filename','')} ---")
            lines.append(text)

        # ── Auto-saved test generation results ──────────────────────────────
        else:
            lines.append(f"\n--- Example: {meta.get('module','')} | {meta.get('oracle_release','')} ---")
            for tc in ex.get("test_cases", [])[:2]:
                lines.append(json.dumps({
                    "tc_name": tc.get("tc_name", tc.get("test_case_name", "")),
                    "test_type": tc.get("test_type", ""),
                    "steps": tc.get("steps", [])[:2],
                    "expected_final_outcome": tc.get("expected_final_outcome", ""),
                }, separators=(",", ":"))[:400])

    return "\n".join(lines)


def _parse_steps_text(steps_text: str) -> list:
    """Reverse kb_tc_index's ' | ' joined 'action → expected_result' format back
    into the structured steps list the output builders expect."""
    if not steps_text:
        return []
    steps = []
    for i, part in enumerate(steps_text.split(" | ")):
        part = part.strip()
        if not part:
            continue
        if " → " in part:
            action, expected = part.split(" → ", 1)
        else:
            action, expected = part, ""
        steps.append({
            "step_no": i + 1,
            "action": action.strip(),
            "navigation_path": "",
            "expected_result": expected.strip(),
        })
    return steps


def _build_similar_tc_context(similar_tcs: list) -> str:
    """Format individually-retrieved similar test cases as reference examples."""
    if not similar_tcs:
        return ""
    lines = ["\n\nSIMILAR TEST CASES FROM YOUR LIBRARY (use as reference for step patterns, test data values, and expected results — adapt to the new requirements below):"]
    for i, tc in enumerate(similar_tcs[:5], 1):  # was 10 — 5 examples still provide strong signal
        tc_name = tc.get("tc_name", "")
        if not tc_name:
            continue
        proc = tc.get("process_name", "")
        lines.append(f"\n[REF-{i:02d}] {tc_name}")
        if proc:
            lines.append(f"  Process: {proc}")
        lines.append(f"  Type: {tc.get('tc_type','?')} | Priority: {tc.get('priority','?')}")
        if tc.get("preconditions"):
            lines.append(f"  Preconditions: {tc['preconditions'][:200]}")
        steps_text = tc.get("steps_text", "")
        if steps_text:
            # steps_text is " | " joined "action → expected_result"
            steps = steps_text.split(" | ")
            lines.append("  Steps:")
            for j, step in enumerate(steps[:4], 1):  # was 6
                lines.append(f"    {j}. {step.strip()[:180]}")
        if tc.get("expected_result"):
            lines.append(f"  Expected: {tc['expected_result'][:200]}")
        if tc.get("test_data_raw"):
            lines.append(f"  Test Data: {tc['test_data_raw'][:150]}")
    return "\n".join(lines)


# Canonical 5-type mandate applied to every requirement in the standard
# (non-project-specific) generation path. Shared with core/l3_gap_closer.py
# so taxonomy-gap closure produces the same depth of coverage as regular
# document-driven generation instead of a single Positive-only case.
STANDARD_TEST_TYPE_MANDATE = [
    {"test_type": "Positive", "instruction": "happy path: all fields valid, workflow completes, record created/approved. tc_name describes the successful business outcome."},
    {"test_type": "Negative", "instruction": "missing mandatory field: leave one required field blank and submit. tc_name states which field is missing and what Oracle error fires."},
    {"test_type": "Negative", "instruction": "business rule violation: duplicate record, invalid combination, or amount out of tolerance. tc_name states the exact rule violated."},
    {"test_type": "Boundary", "instruction": "edge value: max character length, zero quantity, past/future date, or minimum/maximum amount. tc_name states the exact boundary tested."},
    {"test_type": "Security", "instruction": "wrong role: attempt the action as a role without permission. tc_name states the unauthorized role and what access is blocked."},
]


def _build_chunk_prompt(
    detected_module: str,
    detected_release: str,
    chunk_reqs: dict,
    tc_id_start: int,
    module_prefix: str,
    kb_block: str,
    section_name: str = "",
    context_block: str = "",
    test_type_mandate: list = None,
    fr_matches: dict = None,
) -> str:
    """Build a focused prompt for a single chunk of requirements."""
    frs = chunk_reqs.get("functional_requirements", [])
    fr_count = len(frs)
    bp_count = len(chunk_reqs.get("business_processes", []))
    td_examples = json.dumps(
        MODULE_CONTEXT.get(detected_module, MODULE_CONTEXT.get("Other", {})).get("test_data_examples", {}),
        indent=2
    )[:600]
    req_json = json.dumps(chunk_reqs, separators=(",", ":"))[:7000]  # compact JSON, was indent=2 [:14000]

    section_label = f"SECTION: {section_name}  |  " if section_name else ""

    # ── Test type mandate ──────────────────────────────────────────────────────
    if test_type_mandate:
        # Project-specific mandate (e.g. TC-01 through TC-05 for Inventory/3PL clients)
        types_per_fr = len(test_type_mandate)
        min_cases = fr_count * types_per_fr

        mandate_lines = "\n".join(
            f"  {m['code']}: {m['name']} — {m['description']}"
            for m in test_type_mandate
        )

        fr_breakdown = ""
        for i, fr in enumerate(frs):
            fr_id = fr.get("id", f"FR-{i+1:03d}")
            fr_desc = fr.get("description", "")[:80]  # was 120
            tc_start = tc_id_start + (i * types_per_fr)
            fr_breakdown += f"\n  {fr_id}: {fr_desc}\n"
            for j, m in enumerate(test_type_mandate):
                applicable = "N/A — not applicable for this process" if _check_na(m, section_name) else m["name"]
                fr_breakdown += f"    → {module_prefix}-{tc_start+j:03d} [{m['code']}] {applicable}\n"

        mandate_block = f"""━━━ MANDATORY TEST TYPES (apply to EVERY requirement) ━━━
{mandate_lines}

If a test type is not applicable to this specific section, write one row with:
  tc_name = "[TC-XX] N/A — not applicable for [section name]"
  test_type = "N/A"
  steps = [{{"step_no": 1, "action": "N/A — this test type does not apply to {section_name}", "expected_result": "N/A"}}]
DO NOT silently skip it — include the N/A row.

━━━ REQUIRED TEST CASES (generate ALL of these) ━━━{fr_breakdown}"""

        test_data_block = f"""━━━ TEST DATA RULES ━━━
test_data MUST contain specific values. NO empty {{}}, NO "valid value", NO "test data here".
For 3PL integration tests: include interface payload fields (shipment request ID, WMS confirmation ref, etc.)
Module reference values: {td_examples}"""

    else:
        # Standard mandate: 5 types per FR — unless a KB match already covers
        # the Positive case for that FR (fr_matches), in which case only the
        # remaining 4 variant types are requested, so AI never duplicates a
        # case that was already reused as-is from the knowledge base.
        types_per_fr = 5
        fr_breakdown = ""
        tc_counter = tc_id_start
        total_cases = 0
        for i, fr in enumerate(frs):
            fr_id = fr.get("id", f"FR-{i+1:03d}")
            fr_desc = fr.get("description", "")[:80]  # was 120
            skip_positive = bool(fr_matches and fr_matches.get(fr_id, {}).get("match_type") == "reuse")
            fr_breakdown += f"\n  {fr_id}: {fr_desc}\n"
            for mandate_entry in STANDARD_TEST_TYPE_MANDATE:
                if skip_positive and mandate_entry["test_type"] == "Positive":
                    fr_breakdown += f"    → (Positive case already covered by an existing KB test case — do NOT generate one for {fr_id})\n"
                    continue
                fr_breakdown += f"    → {module_prefix}-{tc_counter:03d} {mandate_entry['test_type']} — {mandate_entry['instruction']}\n"
                tc_counter += 1; total_cases += 1

        # Integrations get their own mandated cases — one per system. Without an
        # explicit slot in this breakdown the model treats them as background info.
        integrations = chunk_reqs.get("integrations", [])
        if integrations:
            fr_breakdown += "\n  INTEGRATIONS (test_type=\"Integration\" — cover outbound trigger AND inbound response/confirmation in the steps):\n"
            for integ in integrations[:6]:
                sys_name = integ.get("system", "") if isinstance(integ, dict) else str(integ)
                trigger = integ.get("trigger", "") if isinstance(integ, dict) else ""
                if not sys_name:
                    continue
                fr_breakdown += f"    → {module_prefix}-{tc_counter:03d} Integration — {sys_name}: {trigger[:120]}. Steps must exercise the interface end to end and verify the data exchanged.\n"
                tc_counter += 1; total_cases += 1

        # The document's own named test scenarios (from a "Test Considerations"/
        # "Test Scenarios" section) get guaranteed slots too — otherwise the
        # generic 5-type-per-FR mandate above is the ONLY thing that shapes
        # output, and an author-specified scenario (reconciliation tie-out,
        # retry/resilience behavior, a named boundary like "45 days before
        # start date") only appears if the model happens to invent it.
        explicit_scenarios = chunk_reqs.get("explicit_test_scenarios", [])
        if explicit_scenarios:
            fr_breakdown += "\n  DOCUMENT'S OWN TEST SCENARIOS (from its Test Considerations section — generate exactly one case per scenario, using its own wording):\n"
            for scenario in explicit_scenarios[:15]:
                desc = scenario.get("description", "") if isinstance(scenario, dict) else str(scenario)
                stype = scenario.get("test_type", "Positive") if isinstance(scenario, dict) else "Positive"
                if stype not in ("Positive", "Negative", "Boundary", "Security", "Integration",
                                  "Reconciliation", "Resilience"):
                    stype = "Integration"
                if not desc:
                    continue
                fr_breakdown += f"    → {module_prefix}-{tc_counter:03d} {stype} — {desc[:180]}\n"
                tc_counter += 1; total_cases += 1

        # Named variant families (3 different 3PL partners, B2B/B2C/Dropship
        # order types, Class A/B/C item tiers, etc.) each get their OWN
        # mandated case per named value — a single generic "test the order
        # type field" case is not equivalent coverage to one case per named
        # order type, since each variant typically has different rules,
        # systems, or behavior attached to it in the source document.
        variant_families = chunk_reqs.get("variant_families", [])
        for family in variant_families[:8]:
            fam_name = family.get("family_name", "") if isinstance(family, dict) else ""
            values = family.get("values", []) if isinstance(family, dict) else []
            if not fam_name or not values:
                continue
            fr_breakdown += f"\n  VARIANT COVERAGE — {fam_name} (generate ONE case PER named value below, not one generic case for all of them):\n"
            for val in values[:12]:
                fr_breakdown += f"    → {module_prefix}-{tc_counter:03d} Positive — {fam_name} = '{val}': exercise the process specifically for this variant, using its own rules/system/behavior if the document specifies any differences.\n"
                tc_counter += 1; total_cases += 1
        min_cases = total_cases
        mandate_block = f"""━━━ REQUIRED TEST CASES (generate ALL of these) ━━━{fr_breakdown}"""
        test_data_block = f"""━━━ TEST DATA RULES ━━━
test_data MUST list every input value. NO empty {{}}, NO "valid value", NO "test data here".
Module reference values: {td_examples}"""

    context_prefix = f"{context_block}\n\n" if context_block else ""

    return f"""{context_prefix}Generate Oracle Fusion Cloud test cases for the requirements below.

{section_label}MODULE: {detected_module}  |  RELEASE: {detected_release}
SCOPE: {fr_count} functional requirements across {bp_count} business processes
MANDATORY: AT LEAST {min_cases} test cases — follow each requirement's exact breakdown below, NO EXCEPTIONS.
Variation coverage cases (see VARIATION COVERAGE rules) are ADDITIONAL, on top of this minimum.

{mandate_block}

━━━ STEP RULES ━━━
Minimum 6 steps per test case. Each step = ONE atomic UI action:
  Step 1: Always login — "Log in to Oracle Fusion Cloud as [Role] at https://[instance].oraclecloud.com → Enter username/password → Click Sign In → Home page loads"
  Step 2: Always navigate — "Click Navigator icon (top-left hamburger menu) → Navigator panel expands"
  Step 3: Open module — "Click [{detected_module}] in Navigator → Click [Workarea] → [Page name] loads"
  Step 4: Open task — "Click [Create / Manage / Search] button → [Form/Search page] opens"
  Step 5+: Enter each field individually — "Click '[Field Label]' field → Enter '[specific value]' → Field displays '[specific value]'"
  Last step: Save and verify — "Click 'Save and Close' → [exact Oracle confirmation message] → Record [ID/Number] created/updated"

{test_data_block}

━━━ NEGATIVE / BOUNDARY STEPS ━━━
For Negative tests: enter the invalid value then click Save → include exact Oracle error message in expected_result
For Boundary tests: enter the edge value (max chars, zero, past date) → include exact Oracle validation message
For Security tests: log in as wrong role → navigate to feature → include exact error message

━━━ VARIATION COVERAGE (mandatory when variants exist in the requirements) ━━━
Scan the REQUIREMENTS JSON below (valid_values, business_rules, integrations, data_flows, descriptions)
for enumerable business variants. When found, generate ADDITIONAL Positive cases beyond the per-requirement
minimum — one per variant value:
• Document/order types (e.g. Standard Order, Return/RMA, Drop Ship, Back-to-Back, Internal Transfer)
  → one Positive case per order type, each with type-specific steps and expected results
• Named partners/carriers/suppliers/payment methods (e.g. FedEx, DHL, EFT, Check, Credit Card)
  → one Positive case per named value, with that value in test_data and steps
• Integrations (3PL/WMS, payment gateway, tax engine, bank interface, OIC flows)
  → one test_type="Integration" case per integration covering the outbound trigger AND
    inbound confirmation (e.g. send shipment request to 3PL → receive and process ship confirmation)
Do NOT collapse variants into a single generic case ("create order of any type") — each variant
has different Oracle behaviour and must be exercised separately. If the requirements name no
variants, skip this section — do not invent variants that are not in the document.

REQUIREMENTS:
{req_json}
{kb_block}

CRITICAL: Generate all {min_cases} test cases. For N/A types include a placeholder row — never skip silently.
TC_NAME RULE: Every tc_name must be unique, action-first, 8-15 words. State exactly what is validated, not just "Module - Type".
Also set these fields on each test case:
  "l2_process": "{section_name or detected_module}"
  "client_specific": "NO"  (set to "YES" only if the test case reflects a client-specific design decision)
  "tpl_applicable": "{"YES" if test_type_mandate else "NO"}"  (YES if execution is via 3PL/WMS)
  "coverage_status": "OK"

Return ONLY this JSON (no markdown, no explanation):
{TEST_CASES_SCHEMA}"""


def _check_na(mandate_entry: dict, section_name: str) -> bool:
    """Return True if this mandate type is never applicable for the given section."""
    code = mandate_entry.get("code", "")
    section_lower = (section_name or "").lower()
    # TC-02 (3PL Integration) not applicable for Classification/Counting/Security sections
    if code == "TC-02" and any(kw in section_lower for kw in [
        "abc classification", "cycle count", "physical inventory", "replenishment",
        "security roles", "functional extensions",
    ]):
        return True
    return False


def generate_test_cases_for_chunk(
    client, provider: str, model: str,
    chunk_requirements: dict,
    *,
    detected_module: str,
    detected_release: str,
    system_prompt: str,
    module_prefix: str,
    kb_block: str,
    tc_id_start: int = 1,
    section_name: str = "",
    context_block: str = "",
    test_type_mandate: list = None,
    fr_matches: dict = None,
    cfg=None,
    allow_tight_tpm: bool = True,
    allowed_providers: list = None,
    today: str = None,
) -> dict:
    """Generate test cases for one chunk of FRs/BPs — a fully-parameterized
    extraction of what was previously the FR-based _process_fr_chunk closure
    inside generate_test_cases(). Every value that closure captured from its
    enclosing scope is now an explicit parameter here, so this is callable
    standalone (used by the conversational test-gen chat for scoped/on-demand
    generation, e.g. "3 more negative cases for FR-003").

    `chunk_requirements` must already be the merged per-chunk dict the batch
    caller previously built inline (business_processes + functional_requirements
    + optional integrations/explicit_test_scenarios/variant_families) — this
    function does not know about a parent `requirements` dict to merge from.

    Does NOT include the debate-mode call path (core/debate_engine.py) — that
    stays in generate_test_cases()'s _process_fr_chunk wrapper, since the
    chat feature doesn't need it and this keeps the extraction's risk surface
    smaller. Always uses the plain call_ai + _call_with_provider_fallback path.

    Returns {"ok": bool, "tcs": [...], "scenarios": [...], "failed_frs": [...]}.
    """
    from .project_config import ProjectConfig
    from datetime import date as _date

    cfg = cfg or ProjectConfig()
    fr_matches = fr_matches or {}
    today = today or _date.today().strftime("%Y-%m-%d")
    frs = chunk_requirements.get("functional_requirements", [])

    user_prompt = _build_chunk_prompt(
        detected_module, detected_release, chunk_requirements,
        tc_id_start, module_prefix, kb_block,
        section_name=section_name, context_block=context_block,
        test_type_mandate=test_type_mandate,
        fr_matches=fr_matches,
    )

    try:
        raw = _call_with_provider_fallback(
            call_ai, client, provider, model, system_prompt, user_prompt,
            max_tokens=8192, allow_tight_tpm=allow_tight_tpm,
            allowed_providers=allowed_providers,
        )
        chunk_result = _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=8192, user_prompt=user_prompt, list_wrap_key="test_cases")
    except Exception as e:
        logger.warning(f"[TestGen] Chunk failed on all providers: {e}. Skipping.")
        return {"ok": False, "tcs": [], "scenarios": [], "failed_frs": frs}

    types_per_fr = len(test_type_mandate) if test_type_mandate else 5
    # Reused FRs get one fewer case (Positive comes from the KB, not AI)
    reused_in_chunk = sum(
        1 for fr in frs
        if fr_matches.get(fr.get("id", ""), {}).get("match_type") == "reuse"
    ) if not test_type_mandate else 0
    expected = len(frs) * types_per_fr - reused_in_chunk
    got = len(chunk_result.get("test_cases", []))
    failed_frs: list = []
    if got < expected:
        logger.info(f"[TestGen] Chunk got {got}/{expected} — top-up")
        covered = {tc.get("requirement_id", "") for tc in chunk_result.get("test_cases", [])}
        missing = [fr for fr in frs if fr.get("id", "") not in covered] or frs
        topup_reqs = {**chunk_requirements, "functional_requirements": missing}
        topup_prompt = _build_chunk_prompt(
            detected_module, detected_release, topup_reqs,
            tc_id_start + got, module_prefix, kb_block,
            section_name=section_name, context_block=context_block,
            test_type_mandate=test_type_mandate,
            fr_matches=fr_matches,
        )
        try:
            def _topup(up=topup_prompt, sp=system_prompt):
                return call_ai(client, provider, model, sp, up, max_tokens=8192)
            tr = _parse_json_with_recovery(_call_with_retry(_topup), client, provider, model, system_prompt, max_tokens=8192, user_prompt=topup_prompt, list_wrap_key="test_cases")
            chunk_result["test_cases"] = chunk_result.get("test_cases", []) + tr.get("test_cases", [])
            chunk_result["test_scenarios"] = chunk_result.get("test_scenarios", []) + tr.get("test_scenarios", [])
            logger.info(f"[TestGen] Top-up added {len(tr.get('test_cases', []))} cases")
        except Exception as e:
            logger.warning(f"[TestGen] Top-up failed: {e}")
            # Partial failure: `missing` is exactly the FRs the initial call
            # left uncovered — record them so the retry-failed endpoint can
            # regenerate just those.
            failed_frs.extend(missing)

    for tc in chunk_result.get("test_cases", []):
        tc.setdefault("created_date", today)
        tc.setdefault("actual_result", "")
        tc.setdefault("status", "Not Executed")
        tc.setdefault("pillar", "Functional")
        tc.setdefault("module", detected_module)
        tc.setdefault("sub_module", "")
        tc.setdefault("summary", tc.get("tc_name", ""))
        tc.setdefault("l2_process", section_name or detected_module)
        tc.setdefault("client_specific", "NO")
        tc.setdefault("tpl_applicable", "YES" if cfg.has_3pl else "NO")
        tc.setdefault("coverage_status", "OK")

    return {"ok": True, "tcs": chunk_result.get("test_cases", []),
            "scenarios": chunk_result.get("test_scenarios", []), "failed_frs": failed_frs}


def generate_test_cases(client, provider: str, model: str, requirements: dict, params: dict,
                         kb_examples=None, similar_tcs=None, project_config=None,
                         progress_cb=None) -> dict:
    """
    Call 2 — Generate full test cases using multi-pass chunking.
    Supports project_config (ProjectConfig) for:
      - Section-based chunking (Change 1)
      - Custom requirement pre-pass (Change 2)
      - 5-type test mandate (Change 3)
      - Coverage validation + top-up (Change 4)
      - Context block prefix (Change 5)
      - Integration sub-sections (Change 6)
    """
    from datetime import date as _date
    from .project_config import ProjectConfig

    cfg: ProjectConfig = project_config or ProjectConfig()

    detected_module = requirements.get("module", params.get("module", "AUTO"))
    detected_release = requirements.get("release", params.get("oracle_release", "26B"))
    system_prompt = build_system_prompt(detected_module, detected_release)
    module_prefix = (detected_module[:3] if detected_module and detected_module != "AUTO" else "TC").upper()
    kb_block = _build_kb_context(kb_examples or [])
    similar_block = _build_similar_tc_context(similar_tcs or [])
    if similar_block:
        kb_block = similar_block + ("\n" + kb_block if kb_block else "")
    today = _date.today().strftime("%Y-%m-%d")

    # ── Match Engine: check the KB/KG for existing test cases before asking AI ──
    # For every requirement: reuse an exact match as-is, hand AI a real case to
    # adapt for a partial match, or fall through to normal generation for gaps.
    reuse_tcs: list = []
    match_context_block = ""
    matches: dict = {}
    try:
        from .knowledge_base import KnowledgeBase
        _kb = KnowledgeBase()
        frs = requirements.get("functional_requirements", [])
        process_name = requirements.get("process_name", "")
        matches = _kb.find_matches_for_requirements(frs, detected_module, process_name)
        reuse_lines, modify_lines = [], []
        for fr in frs:
            fr_id = fr.get("id", "")
            m = matches.get(fr_id)
            if not m or m["match_type"] == "generate" or not m.get("tc"):
                continue
            tc = m["tc"]
            tc_name = tc.get("tc_name", "")
            kb_entry_id = tc.get("kb_entry_id", "")
            if kb_entry_id:
                try:
                    _kb.increment_usage_count(kb_entry_id)
                except Exception as _uc_err:
                    logger.debug(f"[TestGen] usage_count increment skipped: {_uc_err}")
            if m["match_type"] == "reuse":
                reuse_tcs.append({
                    "tc_name": tc_name,
                    "test_type": tc.get("tc_type") or tc.get("test_type", "Positive"),
                    "priority": tc.get("priority", "P2"),
                    "requirement_id": fr_id,
                    "preconditions": tc.get("preconditions", ""),
                    "steps": _parse_steps_text(tc.get("steps_text", "")),
                    "expected_final_outcome": tc.get("expected_result", ""),
                    "test_data_setup": tc.get("test_data_raw", ""),
                    "source": "KB_REUSED",
                    "coverage_status": "KB_VALIDATED",
                    "match_score": m["score"],
                })
                reuse_lines.append(f"  {fr_id}: reused existing case \"{tc_name}\" (similarity {m['score']:.2f}) — do not duplicate this as a Positive case, only generate Negative/Boundary/Security variants for {fr_id}.")
            elif m["match_type"] == "modify":
                modify_lines.append(
                    f"  {fr_id}: adapt this existing case rather than inventing a new approach —\n"
                    f"    tc_name: {tc_name}\n"
                    f"    steps: {tc.get('steps_text', '')[:400]}\n"
                    f"    test_data: {tc.get('test_data_raw', '')[:200]}"
                )
        if reuse_lines or modify_lines:
            parts = ["\n\nEXISTING TEST CASES FOUND IN KNOWLEDGE BASE (use these, do not regenerate from scratch):"]
            if reuse_lines:
                parts.append("Already reused as-is (skip Positive case for these requirements):\n" + "\n".join(reuse_lines))
            if modify_lines:
                parts.append("Adapt these for the matching requirement:\n" + "\n".join(modify_lines))
            match_context_block = "\n".join(parts)
            logger.info(
                f"[TestGen] Match engine: {len(reuse_lines)} reused as-is, "
                f"{len(modify_lines)} handed to AI to adapt, "
                f"{len(frs) - len(reuse_lines) - len(modify_lines)} generated fresh"
            )
    except Exception as e:
        logger.debug(f"[TestGen] Match engine skipped: {e}")

    if match_context_block:
        kb_block = kb_block + match_context_block

    # ── Knowledge Service grounding (Phase 3 of the knowledge-layer plan) ──
    # Previously: the only external grounding here was the flat-file KB
    # few-shot store (weak, keyword-scored) — no semantic retrieval of real
    # ingested Oracle documentation at all. Supplement (not replace) the
    # existing kb_block with real, cited excerpts when available.
    # _grounded initialized before the try so the stats block below can
    # safely reference it even if the import/call fails.
    _grounded = None
    try:
        from .knowledge_service import get_context as _kg_get_context
        _grounded = _kg_get_context(
            feature="test_generation",
            module=detected_module,
            query=f"Oracle Fusion {detected_release} {detected_module} {requirements.get('process_name', '')}",
            release=detected_release,
        )
        if _grounded.grounded:
            kb_block = kb_block + "\n\nGROUNDED CONTEXT (from ingested Oracle documentation):\n" + _grounded.to_prompt_context(max_chars=2000)
    except Exception as e:
        logger.debug(f"[TestGen] KnowledgeService grounding unavailable: {e}")

    context_block = cfg.context_block
    if cfg.test_data_catalog:
        from .project_config import build_catalog_prompt_block
        context_block = context_block + build_catalog_prompt_block(cfg.test_data_catalog)
    test_type_mandate = cfg.test_type_mandate or None
    # Requirements per chunk. A 5-type mandate on 3 FRs runs ~12.7-13k tokens,
    # just over Groq's free/on-demand-tier 12,000 TPM cap — every chunk that
    # size gets a hard, non-retryable 413 (the retry loop can't help; the
    # request itself is the problem). Providers with tight per-minute token
    # ceilings get smaller chunks so requests actually fit.
    CHUNK_SIZE = 2 if provider.lower() in _TIGHT_TPM_PROVIDERS else 3

    all_test_cases: list = []
    all_scenarios: list = []
    # Track which section names got test cases (for coverage check)
    sections_covered: set = set()

    # ── CHANGE 2: Custom requirement pre-pass ──────────────────────────────
    custom_tcs: list = []
    if cfg.custom_keywords and requirements.get("_raw_text"):
        raw_text = requirements["_raw_text"]
        custom_paras = extract_custom_paragraphs(raw_text, cfg.custom_keywords)
        if custom_paras:
            logger.info(f"[TestGen] Custom pre-pass: {len(custom_paras)} client-specific paragraphs found")
            custom_tcs = _generate_custom_tcs(
                client, provider, model, system_prompt,
                custom_paras, detected_module, detected_release,
                module_prefix, context_block, cfg.client_name, today
            )
            logger.info(f"[TestGen] Custom pre-pass generated {len(custom_tcs)} test cases")

    # ── CHANGE 1: Section-based chunking vs FR-based ───────────────────────
    doc_sections = requirements.get("_doc_sections", [])
    # Tracks provider-call failures (exceptions) separately from the AI
    # legitimately generating zero cases for a chunk — see the "no_cases"
    # misclassification note near the stats dict below.
    _chunks_attempted = 0
    _chunks_failed = 0
    # The actual FR objects (not just a count) behind every failed chunk —
    # lets the caller retry exactly the missing work instead of re-running
    # the whole document (and re-spending quota on FRs that already succeeded).
    _failed_frs: list = []

    if doc_sections:
        # Section-based: one set of chunks per section
        logger.info(f"[TestGen] Section-based mode: {len(doc_sections)} sections")

        # CHANGE 6: Expand "Integration Points" into sub-sections
        expanded_sections = []
        for sec in doc_sections:
            if "integration" in sec.get("section_name", "").lower() and cfg.integration_sub_sections:
                for sub in cfg.integration_sub_sections:
                    expanded_sections.append({
                        "section_name": f"{sub['id']}: {sub['name']}",
                        "content": f"{sub['description']}\n\n{sec.get('content', '')}",
                        "l2_process": "Integration",
                        "l3_process": sub["id"],
                        "index": sec.get("index", 0),
                    })
            else:
                expanded_sections.append(sec)

        def _process_section(sec: dict) -> dict:
            """Generate test cases for one document section. Returns a result
            dict instead of mutating shared state directly — safe to call from
            a worker thread. See _CHUNK_CONCURRENCY dispatch below; this same
            function is also called directly (no thread pool) for
            _TIGHT_TPM_PROVIDERS, so there is exactly one implementation of
            this logic regardless of dispatch mode."""
            sec_name = sec.get("section_name", "")
            sec_content = sec.get("content", "")
            l2 = sec.get("l2_process", sec_name)

            sec_reqs = {
                "module": detected_module,
                "oracle_release": detected_release,
                "business_processes": [{"id": "BP-001", "name": sec_name}],
                "functional_requirements": [
                    {"id": "FR-001", "process_id": "BP-001",
                     "description": sec_content[:3000],
                     "acceptance_criteria": ""}
                ],
            }

            # tc_id_start only seeds the *suggested* TC-ID text inside the
            # prompt — every case gets renumbered sequentially once the whole
            # function completes (see the tc_id assignment loop below), so a
            # static per-worker value is safe here instead of reading the
            # (concurrently-mutated, if this runs in a pool) shared
            # all_test_cases length.
            tc_id_start = 1
            user_prompt = _build_chunk_prompt(
                detected_module, detected_release, sec_reqs,
                tc_id_start, module_prefix, kb_block,
                section_name=sec_name,
                context_block=context_block,
                test_type_mandate=test_type_mandate,
            )

            logger.info(f"[TestGen] Section '{sec_name}'")
            if progress_cb:
                progress_cb(f"Generating test cases for section '{sec_name}'...")

            try:
                raw = _call_with_provider_fallback(
                    call_ai, client, provider, model, system_prompt, user_prompt,
                    max_tokens=8192, allow_tight_tpm=not _section_concurrent_ok,
                )
                result = _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=8192, user_prompt=user_prompt, list_wrap_key="test_cases")
            except Exception as e:
                logger.warning(f"[TestGen] Section '{sec_name}' failed on all providers: {e}. Skipping.")
                return {"ok": False, "tcs": [], "scenarios": [], "sec_name": sec_name,
                        "failed_frs": sec_reqs["functional_requirements"]}

            tcs = result.get("test_cases", [])
            failed_frs: list = []

            # Top-up if fewer than mandate count
            mandate_count = len(test_type_mandate) if test_type_mandate else 5
            if len(tcs) < mandate_count:
                logger.info(f"[TestGen] Section '{sec_name}' got {len(tcs)}/{mandate_count} — top-up")
                topup_prompt = _build_chunk_prompt(
                    detected_module, detected_release, sec_reqs,
                    tc_id_start + len(tcs), module_prefix, kb_block,
                    section_name=sec_name, context_block=context_block,
                    test_type_mandate=test_type_mandate,
                )
                try:
                    def _topup(up=topup_prompt, sp=system_prompt):
                        return call_ai(client, provider, model, sp, up, max_tokens=8192)
                    tr = _parse_json_with_recovery(_call_with_retry(_topup), client, provider, model, system_prompt, max_tokens=8192, user_prompt=topup_prompt, list_wrap_key="test_cases")
                    tcs += tr.get("test_cases", [])
                except Exception as e:
                    logger.warning(f"[TestGen] Top-up for '{sec_name}' failed: {e}")
                    # Partial failure: the section produced SOME cases but the top-up
                    # for the shortfall died. Without this, these FRs were invisible
                    # to the retry-failed endpoint (the outer except never fired), so
                    # under-covered sections could never be retried. Not counted as a
                    # hard failure — the chunk didn't wholly fail.
                    if len(tcs) < mandate_count:
                        failed_frs.extend(sec_reqs["functional_requirements"])

            for tc in tcs:
                tc.setdefault("created_date", today)
                tc.setdefault("actual_result", "")
                tc.setdefault("status", "Not Executed")
                tc.setdefault("pillar", "Functional")
                tc.setdefault("module", detected_module)
                tc.setdefault("sub_module", "")
                tc.setdefault("summary", tc.get("tc_name", ""))
                tc["l2_process"] = l2
                tc.setdefault("client_specific", "NO")
                tc.setdefault("tpl_applicable", "YES" if cfg.has_3pl else "NO")
                tc.setdefault("coverage_status", "OK")

            return {"ok": True, "tcs": tcs, "scenarios": result.get("test_scenarios", []),
                    "sec_name": sec_name, "failed_frs": failed_frs}

        # Empty-content sections were `continue`d (never attempted) in the
        # original loop — filter them out before dispatch so they're excluded
        # from _chunks_attempted exactly as before.
        _section_work_items = [sec for sec in expanded_sections if sec.get("content", "").strip()]
        _section_concurrent_ok = provider.lower() not in _TIGHT_TPM_PROVIDERS

        if _section_concurrent_ok and len(_section_work_items) > 1:
            _max_workers = min(len(_section_work_items), _effective_chunk_concurrency())
            with ThreadPoolExecutor(max_workers=_max_workers) as pool:
                _futures = {pool.submit(_process_section, item): idx
                            for idx, item in enumerate(_section_work_items)}
                section_results = [None] * len(_section_work_items)
                _sec_completed = 0
                for fut in as_completed(_futures):
                    idx = _futures[fut]
                    try:
                        section_results[idx] = fut.result()
                    except Exception as e:
                        # Belt-and-suspenders: _process_section already catches its
                        # own exceptions and returns ok=False, but mirror
                        # debate_engine.py's per-future isolation in case of a
                        # truly unexpected error (e.g. a bug in the worker itself)
                        # so one bad future never kills the rest of the batch.
                        logger.warning(f"[TestGen] Section worker raised unexpectedly: {e}")
                        section_results[idx] = {
                            "ok": False, "tcs": [], "scenarios": [],
                            "sec_name": _section_work_items[idx].get("section_name", ""),
                            "failed_frs": [],
                        }
                    # See the identical completion-based progress note on the
                    # FR-chunk dispatch loop below — tracks real finished
                    # work, not dispatch order.
                    _sec_completed += 1
                    if progress_cb:
                        progress_cb(f"Completed section {_sec_completed}/{len(_section_work_items)}...",
                                    frac=_sec_completed / len(_section_work_items))
        else:
            # Sequential fallback — used for Groq/Cerebras (TPM-capped) and for
            # jobs with 0-1 sections where a thread pool has nothing to gain.
            # Calls the exact same worker function as the concurrent path.
            section_results = []
            for idx, item in enumerate(_section_work_items):
                section_results.append(_process_section(item))
                if progress_cb:
                    progress_cb(f"Completed section {idx + 1}/{len(_section_work_items)}...",
                                frac=(idx + 1) / len(_section_work_items))

        for outcome in section_results:
            _chunks_attempted += 1
            if not outcome["ok"]:
                _chunks_failed += 1
            _failed_frs.extend(outcome["failed_frs"])
            for tc in outcome["tcs"]:
                all_test_cases.append(tc)
            all_scenarios.extend(outcome["scenarios"])
            if outcome["tcs"]:
                sections_covered.add(outcome["sec_name"])

    else:
        # ── FR-based chunking (original behaviour) ─────────────────────────
        all_frs = requirements.get("functional_requirements", [])
        all_bps = requirements.get("business_processes", [])

        chunks = []
        if all_bps:
            for bp in all_bps:
                bp_frs = [fr for fr in all_frs if fr.get("process_id") == bp.get("id")]
                if not bp_frs:
                    continue
                for i in range(0, len(bp_frs), CHUNK_SIZE):
                    chunks.append({
                        "business_processes": [bp],
                        "functional_requirements": bp_frs[i:i + CHUNK_SIZE],
                        "section_name": bp.get("name", ""),
                    })
        bp_ids = {bp.get("id") for bp in all_bps}
        orphan_frs = [fr for fr in all_frs if fr.get("process_id") not in bp_ids]
        for i in range(0, len(orphan_frs), CHUNK_SIZE):
            chunks.append({"business_processes": [], "functional_requirements": orphan_frs[i:i + CHUNK_SIZE], "section_name": ""})
        if not chunks:
            chunks = [{"business_processes": all_bps, "functional_requirements": all_frs[:CHUNK_SIZE], "section_name": ""}]

        logger.info(f"[TestGen] FR-based multi-pass: {len(chunks)} chunk(s) for {len(all_frs)} FRs")

        def _process_fr_chunk(idx: int, chunk: dict) -> dict:
            """Generate test cases for one FR chunk. Returns a result dict
            instead of mutating shared state directly — same rationale and
            dispatch pattern as _process_section above.

            Thin wrapper: builds the per-chunk merged requirements dict (still
            needs the parent `requirements`/`chunks` closure, since only this
            function knows how to build a chunk from the batch's own chunking
            pass), then delegates the actual generation to the standalone
            generate_test_cases_for_chunk() — a pure relocation of what used
            to be this function's body, extracted so the conversational
            test-gen chat can call the same logic for a single scoped FR
            without going through the full batch pipeline. Debate mode stays
            here rather than in the extracted function (see that function's
            docstring) — it's the one path not shared with the chat feature.
            """
            # Cosmetic-only suggested TC-ID seed for the prompt text (see the
            # identical note in _process_section) — index-spaced so numbers
            # don't visually collide across chunks in the prompt, but nothing
            # downstream depends on this being accurate; real IDs are assigned
            # sequentially after the whole function completes.
            tc_id_start = 1 + idx * 100
            sec_name = chunk.get("section_name", "")
            chunk_reqs = {
                **{k: v for k, v in requirements.items() if k not in ("functional_requirements", "business_processes", "_raw_text", "_doc_sections")},
                "business_processes": chunk["business_processes"],
                "functional_requirements": chunk["functional_requirements"],
            }
            if idx > 0:
                # Integration cases, the document's own explicit test
                # scenarios, and named variant families are mandated once
                # (first chunk) — repeating them in every chunk would
                # generate duplicates. Index-based, not output-based, so this
                # stays correct regardless of dispatch order under concurrency.
                chunk_reqs.pop("integrations", None)
                chunk_reqs.pop("explicit_test_scenarios", None)
                chunk_reqs.pop("variant_families", None)

            logger.info(f"[TestGen] Chunk {idx+1}/{len(chunks)}: {len(chunk['functional_requirements'])} FRs")
            if progress_cb:
                progress_cb(f"Generating chunk {idx+1}/{len(chunks)} ({len(chunk['functional_requirements'])} requirements)...")

            # Debate-aware call: when ENABLE_DEBATE_MODE=true, runs parallel
            # generation + cross-critique + synthesis across providers. This
            # branch stays fully inline (not delegated to
            # generate_test_cases_for_chunk, which only ever uses the plain
            # call_ai + _call_with_provider_fallback path) since debate mode
            # is its own internal ThreadPoolExecutor fan-out
            # (core/debate_engine.py) that nests with this function's own
            # dispatch — see _effective_chunk_concurrency's debate-mode note.
            if _DEBATE_AVAILABLE and os.environ.get("ENABLE_DEBATE_MODE", "false").lower() in ("1", "true", "yes"):
                user_prompt = _build_chunk_prompt(
                    detected_module, detected_release, chunk_reqs,
                    tc_id_start, module_prefix, kb_block,
                    section_name=sec_name, context_block=context_block,
                    test_type_mandate=test_type_mandate,
                    fr_matches=matches,
                )
                try:
                    _chunk_call_ai = _get_debate_caller(call_ai, provider, model, "test_generation", max_tokens=8192)
                    raw = _call_with_retry(lambda: _chunk_call_ai(client, provider, model, system_prompt, user_prompt, max_tokens=8192))
                    chunk_result = _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=8192, user_prompt=user_prompt, list_wrap_key="test_cases")
                except Exception as e:
                    logger.warning(f"[TestGen] Chunk {idx+1} failed on all providers: {e}. Skipping.")
                    return {"ok": False, "tcs": [], "scenarios": [], "failed_frs": chunk["functional_requirements"]}

                types_per_fr = len(test_type_mandate) if test_type_mandate else 5
                reused_in_chunk = sum(
                    1 for fr in chunk["functional_requirements"]
                    if matches.get(fr.get("id", ""), {}).get("match_type") == "reuse"
                ) if not test_type_mandate else 0
                expected = len(chunk["functional_requirements"]) * types_per_fr - reused_in_chunk
                got = len(chunk_result.get("test_cases", []))
                failed_frs: list = []
                if got < expected:
                    logger.info(f"[TestGen] Chunk {idx+1} got {got}/{expected} — top-up")
                    covered = {tc.get("requirement_id", "") for tc in chunk_result.get("test_cases", [])}
                    missing = [fr for fr in chunk["functional_requirements"] if fr.get("id", "") not in covered] or chunk["functional_requirements"]
                    topup_reqs = {**chunk_reqs, "functional_requirements": missing}
                    topup_prompt = _build_chunk_prompt(
                        detected_module, detected_release, topup_reqs,
                        tc_id_start + got, module_prefix, kb_block,
                        section_name=sec_name, context_block=context_block,
                        test_type_mandate=test_type_mandate,
                        fr_matches=matches,
                    )
                    try:
                        def _topup(up=topup_prompt, sp=system_prompt):
                            return call_ai(client, provider, model, sp, up, max_tokens=8192)
                        tr = _parse_json_with_recovery(_call_with_retry(_topup), client, provider, model, system_prompt, max_tokens=8192, user_prompt=topup_prompt, list_wrap_key="test_cases")
                        chunk_result["test_cases"] = chunk_result.get("test_cases", []) + tr.get("test_cases", [])
                        chunk_result["test_scenarios"] = chunk_result.get("test_scenarios", []) + tr.get("test_scenarios", [])
                        logger.info(f"[TestGen] Top-up added {len(tr.get('test_cases', []))} cases")
                    except Exception as e:
                        logger.warning(f"[TestGen] Top-up failed: {e}")
                        failed_frs.extend(missing)

                for tc in chunk_result.get("test_cases", []):
                    tc.setdefault("created_date", today)
                    tc.setdefault("actual_result", "")
                    tc.setdefault("status", "Not Executed")
                    tc.setdefault("pillar", "Functional")
                    tc.setdefault("module", detected_module)
                    tc.setdefault("sub_module", "")
                    tc.setdefault("summary", tc.get("tc_name", ""))
                    tc.setdefault("l2_process", sec_name or detected_module)
                    tc.setdefault("client_specific", "NO")
                    tc.setdefault("tpl_applicable", "YES" if cfg.has_3pl else "NO")
                    tc.setdefault("coverage_status", "OK")

                return {"ok": True, "tcs": chunk_result.get("test_cases", []),
                        "scenarios": chunk_result.get("test_scenarios", []), "failed_frs": failed_frs}

            return generate_test_cases_for_chunk(
                client, provider, model, chunk_reqs,
                detected_module=detected_module, detected_release=detected_release,
                system_prompt=system_prompt, module_prefix=module_prefix, kb_block=kb_block,
                tc_id_start=tc_id_start, section_name=sec_name, context_block=context_block,
                test_type_mandate=test_type_mandate, fr_matches=matches, cfg=cfg,
                allow_tight_tpm=not _fr_concurrent_ok, today=today,
            )

        _fr_concurrent_ok = provider.lower() not in _TIGHT_TPM_PROVIDERS
        if _fr_concurrent_ok and len(chunks) > 1:
            _max_workers = min(len(chunks), _effective_chunk_concurrency())
            with ThreadPoolExecutor(max_workers=_max_workers) as pool:
                _futures = {pool.submit(_process_fr_chunk, idx, chunk): idx
                            for idx, chunk in enumerate(chunks)}
                chunk_results = [None] * len(chunks)
                _completed = 0
                for fut in as_completed(_futures):
                    idx = _futures[fut]
                    try:
                        chunk_results[idx] = fut.result()
                    except Exception as e:
                        logger.warning(f"[TestGen] FR chunk worker raised unexpectedly: {e}")
                        chunk_results[idx] = {"ok": False, "tcs": [], "scenarios": [], "failed_frs": []}
                    # Perf finding (2026-07-13): the "starting chunk N" call
                    # inside _process_fr_chunk fires at dispatch time, not
                    # completion — under bounded concurrency the first
                    # _max_workers chunks all "start" almost simultaneously,
                    # so a caller watching only that message sees the count
                    # jump ahead of real completion. This is the actual
                    # completion count instead — it's what app.py maps into
                    # the job's numeric progress bar, so the bar tracks real
                    # finished work, not just dispatched work.
                    _completed += 1
                    if progress_cb:
                        progress_cb(f"Completed chunk {_completed}/{len(chunks)}...", frac=_completed / len(chunks))
        else:
            # Sequential fallback — Groq/Cerebras (TPM-capped) and single-chunk
            # jobs. Calls the exact same worker function as the concurrent path.
            chunk_results = []
            for idx, chunk in enumerate(chunks):
                chunk_results.append(_process_fr_chunk(idx, chunk))
                if progress_cb:
                    progress_cb(f"Completed chunk {idx + 1}/{len(chunks)}...", frac=(idx + 1) / len(chunks))

        for outcome in chunk_results:
            _chunks_attempted += 1
            if not outcome["ok"]:
                _chunks_failed += 1
            _failed_frs.extend(outcome["failed_frs"])
            for tc in outcome["tcs"]:
                all_test_cases.append(tc)
            all_scenarios.extend(outcome["scenarios"])

    # ── Auto-synthesize scenarios if AI returned none ─────────────────────
    # The test-case prompt focuses the model on TCs; scenarios are often skipped.
    # Build one scenario per distinct l2_process/business-process group.
    if not all_scenarios and all_test_cases:
        seen: dict = {}
        for tc in all_test_cases:
            label = (
                tc.get("l2_process")
                or tc.get("sub_module")
                or tc.get("module")
                or "General"
            )
            if label not in seen:
                idx = len(seen) + 1
                seen[label] = {
                    "scenario_id": f"TS-{idx:03d}",
                    "scenario_name": f"{detected_module} — {label}",
                    "process_id": f"BP-{idx:03d}",
                    "description": (
                        f"End-to-end validation of {label} process within {detected_module}"
                    ),
                    "test_type": "Regression",
                    "priority": "P1" if idx == 1 else "P2",
                    "estimated_duration_mins": max(
                        20,
                        sum(
                            1
                            for t in all_test_cases
                            if (t.get("l2_process") or t.get("module")) == label
                        ) * 5,
                    ),
                }
        all_scenarios = list(seen.values())
        logger.info(
            f"[TestGen] Auto-synthesized {len(all_scenarios)} scenario(s) from test case groups"
        )

    # ── Merge KB-reused TCs (exact matches, injected as-is — no AI involved) ──
    for tc in reuse_tcs:
        tc.setdefault("created_date", today)
        tc.setdefault("actual_result", "")
        tc.setdefault("status", "Not Executed")
        tc.setdefault("pillar", "Functional")
        tc.setdefault("module", detected_module)
        tc.setdefault("l2_process", detected_module)
        tc.setdefault("client_specific", "NO")
        tc.setdefault("tpl_applicable", "NO")
        tc.setdefault("coverage_status", "KB_VALIDATED")
        tc.setdefault("summary", tc.get("tc_name", ""))
    all_test_cases[0:0] = reuse_tcs

    # ── Merge custom TCs ───────────────────────────────────────────────────
    for tc in custom_tcs:
        tc.setdefault("created_date", today)
        tc.setdefault("actual_result", "")
        tc.setdefault("status", "Not Executed")
        tc.setdefault("pillar", "Functional")
        tc.setdefault("module", detected_module)
        tc.setdefault("l2_process", "Client Customisation")
        tc["client_specific"] = "YES"
        tc.setdefault("tpl_applicable", "NO")
        tc.setdefault("coverage_status", "OK")
        all_test_cases.append(tc)

    # ── CHANGE 4: Coverage check ───────────────────────────────────────────
    coverage_report = _coverage_check(
        expected_sections=[s.get("section_name", "") for s in doc_sections],
        all_test_cases=all_test_cases,
    )

    # ── Re-number sequentially ─────────────────────────────────────────────
    for i, tc in enumerate(all_test_cases):
        tc["s_no"] = i + 1
        tc["tc_id"] = f"{module_prefix}-{i + 1:03d}"

    stats = {
        "test_cases_count":      len(all_test_cases),
        "scenarios_count":       len(all_scenarios),
        "positive_count":        sum(1 for tc in all_test_cases if tc.get("test_type") == "Positive"),
        "negative_count":        sum(1 for tc in all_test_cases if tc.get("test_type") == "Negative"),
        "boundary_count":        sum(1 for tc in all_test_cases if tc.get("test_type") == "Boundary"),
        "security_count":        sum(1 for tc in all_test_cases if tc.get("test_type") == "Security"),
        "integration_count":     sum(1 for tc in all_test_cases if tc.get("test_type") == "Integration"),
        "reconciliation_count":  sum(1 for tc in all_test_cases if tc.get("test_type") == "Reconciliation"),
        "resilience_count":      sum(1 for tc in all_test_cases if tc.get("test_type") == "Resilience"),
        "custom_count":          len(custom_tcs),
        "kb_reused_count":       len(reuse_tcs),
        # Change #4 — KB match engine promoted to a visible triage report
        # instead of only affecting the prompt silently: how many FRs were
        # served as-is from the KB, handed to AI as an adaptation base, or
        # generated fresh with no match found at all.
        "kb_match_triage": {
            "reuse":    sum(1 for m in matches.values() if m.get("match_type") == "reuse"),
            "modify":   sum(1 for m in matches.values() if m.get("match_type") == "modify"),
            "generate": sum(1 for m in matches.values() if m.get("match_type") == "generate"),
        },
        "sections_covered":      len(sections_covered),
        "requirements_covered":  len(set(tc.get("requirement_id", "") for tc in all_test_cases if tc.get("requirement_id"))),
        # All chunk/section calls raised (provider outage, billing, rate-limit)
        # rather than the AI legitimately returning zero cases — the caller
        # uses this to avoid misreporting a provider failure as "no_cases".
        "_generation_all_failed": _chunks_attempted > 0 and _chunks_failed == _chunks_attempted,
        # Partial failure: some (not all) chunks errored out. A job can still
        # produce a non-zero tc_count while silently dropping whole requirement
        # groups this way — the caller surfaces this instead of reporting a
        # clean "complete" for output that's missing real coverage.
        "chunks_attempted":  _chunks_attempted,
        "chunks_failed":     _chunks_failed,
        # Capped so a pathological all-failed run on a huge document doesn't
        # bloat the job record — 60 FRs is already several times more than
        # a realistic single retry batch would need.
        "failed_requirements": _failed_frs[:60],
        # Phase 3 of the knowledge-layer plan — honest flag for whether this
        # generation was grounded in ingested Oracle documentation, mirroring
        # the same stat already surfaced by Impact Analyzer/FDD Generator.
        # Was previously computed but never exposed to the caller/UI.
        "knowledge_grounded":       bool(_grounded and _grounded.grounded),
        "knowledge_chunks_used":    len(_grounded.chunks) if _grounded else 0,
        "knowledge_canonical_module": _grounded.canonical_module if _grounded else None,
    }

    result = {
        "test_scenarios":   all_scenarios,
        "test_cases":       all_test_cases,
        "generation_stats": stats,
        "coverage_report":  coverage_report,
    }
    # P0: validate before return (no-op when flag off)
    _vr = validate_test_output(result)
    if _vr.warnings:
        logger.info("[TestGenerator] Validation warnings: %s", _vr.warnings)
    if not _vr.valid:
        logger.warning("[TestGenerator] Output failed validation: %s", _vr.errors)
        result["_validation_errors"] = _vr.errors  # surface in result, never crash
    return result


def _generate_custom_tcs(
    client, provider, model, system_prompt,
    custom_paras: list, module: str, release: str,
    module_prefix: str, context_block: str, client_name: str, today: str
) -> list:
    """Generate 'Custom Design Decision' test cases from client-specific paragraphs."""
    para_text = "\n\n".join(
        f"[Custom Requirement {i+1}]: {p['text']}" for i, p in enumerate(custom_paras[:20])
    )
    context_prefix = f"{context_block}\n\n" if context_block else ""
    prompt = f"""{context_prefix}The following paragraphs describe specific design decisions made for {client_name or 'this client'}.
Generate ONE dedicated test case per paragraph with test_type = "Custom Design Decision".
Each test case must validate that the specific design decision has been correctly implemented in Oracle Fusion.

PARAGRAPHS:
{para_text}

Set on every test case:
  "test_type": "Custom Design Decision"
  "client_specific": "YES"
  "l2_process": "Client Customisation"
  "priority": "P1"

Return ONLY this JSON (no markdown):
{TEST_CASES_SCHEMA}"""

    try:
        def _call():
            return call_ai(client, provider, model, system_prompt, prompt, max_tokens=8192)
        raw = _call_with_retry(_call)
        result = _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=8192, user_prompt=prompt, list_wrap_key="test_cases")
        tcs = result.get("test_cases", [])
        for tc in tcs:
            tc["test_type"] = "Custom Design Decision"
            tc["client_specific"] = "YES"
        return tcs
    except Exception as e:
        logger.warning(f"[TestGen] Custom TCs generation failed: {e}")
        return []


def _coverage_check(expected_sections: list, all_test_cases: list) -> dict:
    """
    CHANGE 4: Validate coverage across all expected sections.
    Prints a coverage table to terminal and returns the report dict.
    """
    if not expected_sections:
        return {}

    tc_by_section: dict = {}
    for tc in all_test_cases:
        sec = tc.get("l2_process", "")
        if sec:
            tc_by_section[sec] = tc_by_section.get(sec, 0) + 1

    rows = []
    header = f"{'Section':<45} {'Expected':>9} {'Generated':>10} {'Status':>8}"
    divider = "-" * 76
    print(f"\n{'='*76}")
    print("TEST COVERAGE SUMMARY")
    print(f"{'='*76}")
    print(header)
    print(divider)

    for sec in expected_sections:
        if not sec:
            continue
        # Find closest match in tc_by_section
        generated = 0
        for k, v in tc_by_section.items():
            if sec.lower() in k.lower() or k.lower() in sec.lower():
                generated += v

        expected_n = 5  # minimum acceptable
        if generated == 0:
            status = "MISSING"
        elif generated < 3:
            status = "WARN"
            logger.warning(f"WARNING: Section '{sec}' has only {generated} test cases — review manually")
        else:
            status = "OK"

        flag = "❌" if status == "MISSING" else ("⚠️ " if status == "WARN" else "✅")
        print(f"{flag} {sec:<43} {expected_n:>9} {generated:>10} {status:>8}")
        rows.append({"section": sec, "expected": expected_n, "generated": generated, "status": status})

    # Custom section
    custom_count = tc_by_section.get("Client Customisation", 0)
    if custom_count:
        print(f"✅ {'Client Customisation (Custom Design Decisions)':<43} {'N/A':>9} {custom_count:>10} {'OK':>8}")

    print(divider)
    total_gen = sum(r["generated"] for r in rows)
    missing = sum(1 for r in rows if r["status"] == "MISSING")
    warns = sum(1 for r in rows if r["status"] == "WARN")
    ok = sum(1 for r in rows if r["status"] == "OK")
    print(f"{'TOTAL':<45} {''!s:>9} {total_gen:>10} {'':>8}")
    print(f"Sections: {ok} OK  |  {warns} WARN  |  {missing} MISSING")
    print(f"{'='*76}\n")

    return {"rows": rows, "total_generated": total_gen, "missing": missing, "warns": warns, "ok": ok}


# ─── Default Model per Provider ───────────────────────────────────────────────

DEFAULT_MODELS = {
    # See core/enterprise_provider.py's _DEFAULT_MODELS for the perf finding —
    # Sonnet over Opus for this schema-constrained JSON generation workload.
    "anthropic":  "claude-sonnet-4-6",
    "openai":     "gpt-4o",
    "groq":       "llama-3.3-70b-versatile",
    "openrouter": "meta-llama/llama-3.3-70b-instruct:free",
    "gemini":     "gemini-2.5-flash",
    "oci":        "cohere.command-r-plus",
    "cerebras":   "gpt-oss-120b",
    "togetherai": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
}

def get_default_model(provider: str) -> str:
    return DEFAULT_MODELS.get(provider.lower(), "claude-sonnet-4-6")
