"""
Multi-Model Debate Engine
=========================
When ENABLE_DEBATE_MODE=true, replaces single LLM calls with a 3-phase cycle.

Two modes, chosen automatically by ``_build_engine()``:
  - cross_provider    — 2+ distinct providers configured (DEBATE_PROVIDERS).
  - same_provider_roles — only one provider configured. Instead of skipping
    debate, runs the same model under 2 (or 3, via DEBATE_SAME_PROVIDER_ROLES=3)
    distinct role personas ("generator", "skeptic", optionally a domain
    reviewer) so debate's independent-generation/critique/synthesis benefit is
    still available. Disable with DEBATE_SAME_PROVIDER_FALLBACK=false.
    ``DebateResult.debate_metadata["mode"]`` tells callers which one ran —
    same-provider agreement scores run structurally higher since it's one
    underlying model, not independent judgment.

The 3 phases:

  Phase 1 – Generate (parallel):
      N providers each produce a full response to the same prompt.

  Phase 2 – Critique (parallel, round-robin):
      Each provider critiques the next provider's output — missing content,
      severity inflation, coverage gaps, hallucinations.

  Phase 3 – Synthesize:
      The primary model reads all responses + critiques and produces the
      final, improved answer with disagreements resolved.

Architecture note
-----------------
The calling layer is modelled after ``core/copilot/rag/query_engine.py``:
  - Providers are called BY NAME — no pre-built client objects to manage.
  - Clients are created inline per call (same pattern the copilot uses).
  - Provider discovery uses ``_has_key()`` — identical to copilot's approach.
  - Supports the same 8 providers: anthropic, groq, openai, gemini,
    openrouter, together, cerebras, oci.
  - Automatic fallback on billing/quota errors (borrowed from copilot).

The key difference vs. copilot: full ``max_tokens`` control (6 000 for
generation, 2 000 for critiques) rather than role-capped short answers.

Drop-in usage::

    _call_ai = get_debate_caller(call_ai, provider, model, "test_generation")
    raw = _call_ai(client, provider, model, system_prompt, user_prompt, max_tokens)
"""
from __future__ import annotations

import os
import re
import time
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────────────────────────────────────
# Provider registry  (mirrors copilot's _KEY_MAP / _MODEL_DEFAULTS)
# ──────────────────────────────────────────────────────────────────────────────

_KEY_MAP: Dict[str, str] = {
    "anthropic":   "ANTHROPIC_API_KEY",
    "openai":      "OPENAI_API_KEY",
    "groq":        "GROQ_API_KEY",
    "gemini":      "GOOGLE_API_KEY",
    "openrouter":  "OPENROUTER_API_KEY",
    "together":    "TOGETHER_API_KEY",
    "cerebras":    "CEREBRAS_API_KEY",
    "oci":         "OCI_USER",
}

_MODEL_DEFAULTS: Dict[str, str] = {
    "anthropic":   "claude-sonnet-4-6",
    "openai":      "gpt-4o",
    "groq":        "openai/gpt-oss-120b",  # llama-3.3-70b-versatile retired from Groq's catalog (2026-09-27)
    "gemini":      "gemini-2.5-flash",
    "openrouter":  "google/gemma-4-31b-it:free",
    "together":    "meta-llama/Llama-3.3-70B-Instruct-Turbo",
    "cerebras":    "gpt-oss-120b",
    "oci":         "cohere.command-r-plus",
}

# Same priority order as copilot's _FALLBACK_ORDER
_FALLBACK_ORDER = ["anthropic", "groq", "gemini", "openrouter", "together", "cerebras", "openai", "oci"]


def _has_key(provider: str) -> bool:
    """True if the env var for this provider's API key is set (mirrors copilot)."""
    return bool(os.environ.get(_KEY_MAP.get(provider, ""), "").strip())


def _is_billing_error(exc: Exception) -> bool:
    """True for quota/billing/auth errors — not worth retrying same provider."""
    msg = str(exc).lower()
    return any(k in msg for k in [
        "credit balance", "insufficient_quota", "billing", "payment",
        "too low", "rate limit", "quota", "authentication", "invalid_api_key",
    ])


# ──────────────────────────────────────────────────────────────────────────────
# Per-provider inline callers  (no pre-built client objects — same style as
# copilot's _call_anthropic / _call_groq / etc., but with explicit max_tokens)
# ──────────────────────────────────────────────────────────────────────────────

def _call_anthropic(system: str, user: str, model: str, max_tokens: int) -> str:
    import anthropic
    client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""), timeout=300.0)
    resp = client.messages.create(
        model=model or "claude-sonnet-4-6",
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
        temperature=0.3,
    )
    return resp.content[0].text.strip()


def _call_openai_compat(
    system: str, user: str, model: str, max_tokens: int,
    api_key: str, base_url: Optional[str] = None,
) -> str:
    """Shared caller for OpenAI-compatible APIs (openai, groq, openrouter, together, cerebras)."""
    from openai import OpenAI
    # Production Readiness plan, Phase-4 finding: a real job hung 53 minutes
    # on a provider call with no client-side timeout — see the matching fix
    # and rationale in core/test_generator.py::_PROVIDER_CALL_TIMEOUT_SECONDS.
    kwargs: Dict[str, Any] = {"api_key": api_key, "timeout": 300.0}
    if base_url:
        kwargs["base_url"] = base_url
    client = OpenAI(**kwargs)
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        temperature=0.3,
        max_tokens=max_tokens,
    )
    content = resp.choices[0].message.content
    if content is None:
        # Same technically-successful-but-empty response core.test_generator.call_ai
        # already raises on; .strip() on None was an AttributeError with no hint why.
        raise RuntimeError(f"provider returned empty content (finish_reason={getattr(resp.choices[0], 'finish_reason', 'unknown')})")
    return content.strip()


def _call_gemini(system: str, user: str, model: str, max_tokens: int) -> str:
    from google import genai
    from google.genai import types
    client = genai.Client(
        api_key=os.environ.get("GOOGLE_API_KEY", ""),
        http_options=types.HttpOptions(timeout=300_000),
    )
    model_name = model or "gemini-2.5-flash"
    config_kwargs = dict(
        system_instruction=system,
        max_output_tokens=max(max_tokens, 16000),
    )
    if "2.5" in model_name:
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    resp = client.models.generate_content(
        model=model_name,
        contents=user,
        config=types.GenerateContentConfig(**config_kwargs),
    )
    if resp.text is not None:
        return resp.text.strip()
    for candidate in (resp.candidates or []):
        parts = getattr(getattr(candidate, "content", None), "parts", None) or []
        for part in parts:
            if getattr(part, "text", None):
                return part.text.strip()
    raise RuntimeError("Gemini returned an empty response")


def _call_oci(system: str, user: str, model: str, max_tokens: int) -> str:
    import oci
    from oci.generative_ai_inference import GenerativeAiInferenceClient
    from oci.generative_ai_inference.models import (
        ChatDetails, UserMessage, SystemMessage,
        GenericChatRequest, OnDemandServingMode,
    )
    config = oci.config.from_file()
    client = GenerativeAiInferenceClient(config)
    request = ChatDetails(
        compartment_id=os.environ.get("OCI_COMPARTMENT_ID", ""),
        serving_mode=OnDemandServingMode(model_id=model or "cohere.command-r-plus"),
        chat_request=GenericChatRequest(
            api_format=GenericChatRequest.API_FORMAT_GENERIC,
            messages=[
                SystemMessage(role="SYSTEM", content=[{"type": "TEXT", "text": system}]),
                UserMessage(role="USER",     content=[{"type": "TEXT", "text": user}]),
            ],
            max_tokens=max_tokens,
            temperature=0.3,
        ),
    )
    resp = client.chat(request)
    return resp.data.chat_response.choices[0].message.content[0].text.strip()


def _call_provider(
    provider: str, model: str, system: str, user: str, max_tokens: int,
    role_system_prompt: str = "",
) -> str:
    """
    Call a provider by name — no client object required.
    Mirrors copilot's dispatch pattern with added max_tokens control.
    Falls back through _FALLBACK_ORDER on billing/quota errors.

    ``role_system_prompt``, when set, is appended to ``system`` — it's what
    gives a same-provider debate role (e.g. "skeptic") a different lens on
    top of the task's own instructions, rather than replacing them.

    SEC-080 (2026-11-23): every debate call used to bypass core.test_generator
    .call_ai's gateway entirely — a debate (1 primary + N fallbacks × 3
    phases) could run well past MAX_DAILY_COST_USD/MAX_TOKENS_PER_REQUEST
    with no enforcement, and sent raw (non-minimized) prompt text regardless
    of ENABLE_DATA_MINIMIZATION. Both are now applied at this one real
    dispatch point, same as call_ai's gateway. Real per-call token/cost
    recording (cost_tracker.record_llm_call with actual usage, as call_ai's
    non-debate path does) is NOT replicated here — it would need per-SDK
    response-usage extraction for 5 different providers; this closes the
    enforcement gap, not full usage telemetry parity, and is disclosed, not
    hidden.
    """
    if role_system_prompt:
        system = f"{system}\n\n{role_system_prompt}"

    from .cost_tracker import cost_tracker as _ct
    from .data_minimization import minimize_text as _minimize
    system = _minimize(system)
    user = _minimize(user)

    def _try(p: str, m: str) -> str:
        _ct.check_call_budget(p, _ct.estimate_call_tokens(system, user, max_tokens))
        if p == "anthropic":
            return _call_anthropic(system, user, m, max_tokens)
        if p == "openai":
            return _call_openai_compat(system, user, m, max_tokens,
                                       api_key=os.environ.get("OPENAI_API_KEY", ""))
        if p == "groq":
            return _call_openai_compat(system, user, m, max_tokens,
                                       api_key=os.environ.get("GROQ_API_KEY", ""),
                                       base_url="https://api.groq.com/openai/v1")
        if p == "openrouter":
            return _call_openai_compat(system, user, m, max_tokens,
                                       api_key=os.environ.get("OPENROUTER_API_KEY", ""),
                                       base_url="https://openrouter.ai/api/v1")
        if p == "together":
            return _call_openai_compat(system, user, m, max_tokens,
                                       api_key=os.environ.get("TOGETHER_API_KEY", ""),
                                       base_url="https://api.together.xyz/v1")
        if p == "cerebras":
            return _call_openai_compat(system, user, m, max_tokens,
                                       api_key=os.environ.get("CEREBRAS_API_KEY", ""),
                                       base_url="https://api.cerebras.ai/v1")
        if p == "gemini":
            return _call_gemini(system, user, m, max_tokens)
        if p == "oci":
            return _call_oci(system, user, m, max_tokens)
        raise ValueError(f"[Debate] Unknown provider: {p}")

    try:
        return _try(provider, model)
    except Exception as first_err:
        if not _is_billing_error(first_err):
            raise
        # Billing/quota: try fallback providers (same logic as copilot)
        logger.warning("[Debate] %s billing/quota error — trying fallbacks: %s", provider, first_err)
        for fallback in _FALLBACK_ORDER:
            if fallback == provider or not _has_key(fallback):
                continue
            try:
                result = _try(fallback, _MODEL_DEFAULTS[fallback])
                logger.info("[Debate] Fallback to %s succeeded", fallback)
                return result
            except Exception as fb_err:
                logger.warning("[Debate] Fallback %s failed: %s", fallback, fb_err)
        raise RuntimeError(f"[Debate] All providers exhausted. Original: {first_err}") from first_err


# ──────────────────────────────────────────────────────────────────────────────
# Domain-specific critique prompts
# ──────────────────────────────────────────────────────────────────────────────

_CRITIQUE_PROMPTS: Dict[str, str] = {
    "test_generation": """\
You are a senior Oracle Fusion QA architect peer-reviewing AI-generated test cases.

Critically analyze the test cases below. Identify SPECIFIC, ACTIONABLE issues:

1. MISSING SCENARIOS — which positive/negative/boundary/security scenarios are absent?
   Target mix: 40% Positive / 30% Validation / 20% Boundary / 10% Security.
2. THIN STEPS — test cases with fewer than 6 steps (name the exact test case IDs).
3. GENERIC DATA — placeholder values like "Test Value", "Sample", "123" instead of
   Oracle-specific data (PO-2024-10001, SUPP-001, INV-2024-50001, etc.).
4. BAD NAVIGATION — steps missing Navigator paths (must contain ">") or using wrong paths.
5. HALLUCINATIONS — fabricated Oracle field names, non-existent menu paths,
   incorrect module names not in Oracle Fusion Cloud.

Be precise. Quote specific test case IDs and step numbers. Do NOT summarise.

RESPONSE UNDER REVIEW:
{response}

Return a JSON object:
{{
  "issues": [
    {{"type": "missing_coverage|thin_steps|generic_data|bad_navigation|hallucination",
      "location": "<tc_id or field name>",
      "description": "<exact problem>",
      "suggested_fix": "<specific correction>"}}
  ],
  "missing_scenarios": ["<scenario description>"],
  "quality_score": <0-100>
}}""",

    "impact_analysis": """\
You are a senior Oracle Fusion Cloud consultant peer-reviewing an AI-generated release impact analysis.

Critically analyze the analysis below. Identify SPECIFIC, ACTIONABLE issues:

1. SEVERITY INFLATION — modules marked High that should be Medium or Low
   (minor UI-only changes, optional opt-in, informational updates).
2. MISSING AI CAPABILITIES — AI agents not detected for this release
   (check HCM, Finance, SCM, Procurement, CX pillars).
3. MODULE GAPS — important Oracle modules in the release notes but not analyzed.
4. MISSING OPT-IN — features requiring explicit customer activation not listed.
5. MISSING REDWOOD — UI migration impacts not captured.
6. WRONG TERMINOLOGY — incorrect Oracle module names, release codes, or API names.

Be precise. Reference specific module names and severity ratings.

RESPONSE UNDER REVIEW:
{response}

Return a JSON object:
{{
  "issues": [
    {{"type": "severity_inflation|missing_ai|module_gap|missing_opt_in|missing_redwood|wrong_terminology",
      "location": "<module name or field>",
      "description": "<exact problem>",
      "suggested_fix": "<specific correction>"}}
  ],
  "missing_modules": ["<module name>"],
  "quality_score": <0-100>
}}""",

    "generic": """\
You are an expert AI output reviewer. Critically analyze the response below.

Identify SPECIFIC issues only:
1. Factual inaccuracies or hallucinations
2. Missing important information
3. Inconsistencies or contradictions
4. Vague or unsupported claims

RESPONSE UNDER REVIEW:
{response}

Return a JSON object:
{{
  "issues": [
    {{"type": "factual_error|missing_info|inconsistency|vague_claim",
      "location": "<field or section>",
      "description": "<exact problem>",
      "suggested_fix": "<specific correction>"}}
  ],
  "quality_score": <0-100>
}}""",
}

# ──────────────────────────────────────────────────────────────────────────────
# Domain-specific synthesis prompts
# ──────────────────────────────────────────────────────────────────────────────

_SYNTHESIS_PROMPTS: Dict[str, str] = {
    "test_generation": """\
You are a senior Oracle Fusion QA architect. You have {n} AI-generated test case responses \
and peer critiques of each.

Synthesize the BEST possible final test case set by:
1. Including the strongest, most specific test cases from ALL responses (deduplicate by scenario).
2. Fixing every issue flagged in the critiques — add missing scenarios, expand thin steps,
   replace generic data with Oracle-specific values (PO-2024-10001, SUPP-001, etc.).
3. Ensuring coverage mix: 40% Positive / 30% Validation / 20% Boundary / 10% Security.
4. Every test case must have ≥ 6 steps with full Oracle Navigator paths (containing ">").
5. Where models disagreed on a scenario's importance, include it (err on more coverage).

RESPONSES AND CRITIQUES:
{combined_context}

Return the final improved test cases in the SAME JSON format as the original responses.
Add a "_debate_summary" field at the top level explaining the key improvements made.""",

    "impact_analysis": """\
You are a senior Oracle Fusion Cloud architect. You have {n} AI-generated release impact analyses \
and peer critiques of each.

Synthesize the BEST possible final analysis by:
1. Using the most ACCURATE severity ratings — when models disagree, prefer LOWER severity
   unless there is strong evidence for High (Financial/AI/Breaking API always = High).
2. Including ALL AI capabilities identified across any response.
3. Covering ALL modules mentioned across any response.
4. Including ALL opt-in features and Redwood UI impacts from any response.
5. Flagging genuine uncertainty: where models disagreed significantly, add
   "confidence": "medium" to that module entry.
6. Removing severity inflation flagged in the critiques.

RESPONSES AND CRITIQUES:
{combined_context}

Return the final improved analysis in the SAME JSON format as the original responses.
Add a "_debate_summary" field at the top level explaining key conflicts resolved.""",

    "generic": """\
You have received {n} AI responses to the same query and peer critiques of each.

Synthesize the BEST possible final answer by:
1. Incorporating the strongest, most accurate elements from each response.
2. Addressing every specific issue raised in the critiques.
3. Resolving conflicts conservatively — flag areas of genuine uncertainty.

RESPONSES AND CRITIQUES:
{combined_context}

Return the final improved response in the same format as the originals.
Add a "_debate_summary" field explaining the key improvements made.""",
}


# ──────────────────────────────────────────────────────────────────────────────
# Data classes
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class Participant:
    """
    One debate participant — identified by ``role_id`` (unique within one engine
    instance), not bare ``provider``. In cross-provider debates ``role_id``
    defaults to ``provider`` (unchanged behavior). In same-provider multi-role
    debates, multiple participants share a ``provider`` but carry distinct
    ``role_id``s (e.g. "anthropic:generator", "anthropic:skeptic") — required
    so Phase 1/2/3 can tell them apart instead of one silently overwriting
    the other in the ``provider``-keyed results dict.
    """
    provider: str
    model: str
    role_id: str = ""
    role_system_prompt: str = ""

    def __post_init__(self) -> None:
        if not self.role_id:
            self.role_id = self.provider


# Appended to the task's system prompt for the "skeptic" role in same-provider
# multi-role debates — it's what makes a second call to the *same* model produce
# a genuinely different response instead of restating the first pass.
_SKEPTIC_ROLE_PROMPT = """\
ADDITIONAL ROLE FOR THIS RESPONSE: You are an independent skeptic, not the \
first-pass author. Do not anchor on "the obvious interpretation." Re-derive \
your own answer from the requirements, and deliberately hunt for the negative \
paths, edge cases, and easily-missed requirements a first pass tends to gloss \
over. If your instinct is to give the safe, expected answer, push further and \
surface at least one thing a less careful pass would miss."""

# Optional third same-provider role (DEBATE_SAME_PROVIDER_ROLES=3) — a domain-
# specific lens matching the existing critique categories for that response type.
_DOMAIN_THIRD_ROLE_PROMPTS: Dict[str, str] = {
    "test_generation": """\
ADDITIONAL ROLE FOR THIS RESPONSE: You are the domain compliance reviewer. \
Before finalizing, explicitly re-check: (a) every navigation step uses a \
plausible Oracle Fusion Cloud Navigator path, not a generic or fabricated one; \
(b) the test-type mix approaches 40% Positive / 30% Validation / 20% Boundary / \
10% Security; (c) no test case relies on generic placeholder data instead of \
Oracle-specific values. Fix anything you find before answering.""",
    "impact_analysis": """\
ADDITIONAL ROLE FOR THIS RESPONSE: You are the severity-calibration reviewer. \
Before finalizing, explicitly re-check every High severity rating — downgrade \
anything that is UI-only, opt-in, or purely informational unless it also \
touches Financial, AI-capability, or breaking-API surfaces. Flag any Oracle \
module that should be covered but is missing from your analysis.""",
}


@dataclass
class DebateResult:
    """Full result from a debate cycle."""
    final_output: str
    raw_responses: Dict[str, str]     # provider → raw LLM output
    critiques: Dict[str, str]         # "A→B" → critique text
    debate_metadata: Dict[str, Any]
    success: bool = True
    error: Optional[str] = None


# ──────────────────────────────────────────────────────────────────────────────
# DebateEngine
# ──────────────────────────────────────────────────────────────────────────────

class DebateEngine:
    """
    3-phase multi-model debate orchestrator.

    Modelled after the copilot's calling pattern (core/copilot/rag/query_engine.py):
    providers are referenced by name — no pre-built client objects required.

    Usage::

        engine = DebateEngine(
            participants=[Participant("anthropic", "claude-opus-4-5"),
                          Participant("groq", "openai/gpt-oss-120b")]
        )
        result = engine.debate(system_prompt, user_prompt, response_type="test_generation")
        final_text = result.final_output
    """

    def __init__(
        self, participants: List[Participant], max_tokens: int = 6000,
        mode: str = "cross_provider",
    ) -> None:
        self._participants = participants
        self._max_tokens = max_tokens
        self.mode = mode

    # ── Public API ────────────────────────────────────────────────────────────

    def debate(
        self,
        system_prompt: str,
        user_prompt: str,
        response_type: str = "generic",
        primary_idx: int = 0,
    ) -> DebateResult:
        """Run a full 3-phase debate. Falls back gracefully when < 2 providers respond."""
        if len(self._participants) < 2:
            return self._single_participant_fallback(system_prompt, user_prompt)

        t0 = time.time()

        # Phase 1: Parallel generation
        logger.info("[Debate] Phase 1 — parallel generation (%d providers)", len(self._participants))
        raw_responses = self._parallel_generate(system_prompt, user_prompt)

        if not raw_responses:
            # Every participant failed. next(iter({}.items())) below raised a bare
            # StopIteration out of debate() (an empty-message error that skipped
            # the caller's single-call fallback entirely).
            return DebateResult(
                final_output="", raw_responses={}, critiques={}, debate_metadata={},
                success=False, error="no debate participant returned a response",
            )
        if len(raw_responses) < 2:
            role_id, raw = next(iter(raw_responses.items()))
            return DebateResult(
                final_output=raw,
                raw_responses=raw_responses,
                critiques={},
                debate_metadata={
                    "providers_used": [role_id],
                    "mode": self.mode,
                    "debate_skipped": "only_one_provider_responded",
                },
            )

        # Phase 2: Cross-critique
        logger.info("[Debate] Phase 2 — cross-critique")
        critiques = self._cross_critique(raw_responses, response_type)

        # Phase 3: Synthesis
        logger.info("[Debate] Phase 3 — synthesis")
        primary = self._participants[primary_idx % len(self._participants)]
        final_output = self._synthesize(primary, raw_responses, critiques, response_type, system_prompt)

        elapsed = round(time.time() - t0, 1)
        metadata: Dict[str, Any] = {
            "providers_used":     list(raw_responses.keys()),
            "mode":               self.mode,
            "agreement_score":    self._compute_agreement(raw_responses),
            "key_disagreements":  self._extract_disagreements(critiques),
            "rounds":             3,
            "elapsed_seconds":    elapsed,
            "response_type":      response_type,
        }
        logger.info(
            "[Debate] Complete — %.1fs, agreement=%.2f, disagreements=%d",
            elapsed, metadata["agreement_score"], len(metadata["key_disagreements"]),
        )
        return DebateResult(
            final_output=final_output,
            raw_responses=raw_responses,
            critiques=critiques,
            debate_metadata=metadata,
        )

    # ── Phase 1: Parallel generation ─────────────────────────────────────────

    def _parallel_generate(self, system_prompt: str, user_prompt: str) -> Dict[str, str]:
        results: Dict[str, str] = {}

        def _call(p: Participant) -> Tuple[str, str]:
            raw = _call_provider(p.provider, p.model, system_prompt, user_prompt,
                                  self._max_tokens, p.role_system_prompt)
            return p.role_id, raw

        with ThreadPoolExecutor(max_workers=len(self._participants)) as pool:
            futures = {pool.submit(_call, p): p for p in self._participants}
            for fut in as_completed(futures):
                p = futures[fut]
                try:
                    role_id, raw = fut.result()
                    results[role_id] = raw
                    logger.debug("[Debate] Phase 1 response from %s: %d chars", role_id, len(raw))
                except Exception as exc:
                    logger.warning("[Debate] Phase 1 — %s failed: %s", p.role_id, exc)

        return results

    # ── Phase 2: Cross-critique ───────────────────────────────────────────────

    def _cross_critique(self, raw_responses: Dict[str, str], response_type: str) -> Dict[str, str]:
        """Round-robin: participant[i] critiques participant[(i+1) % n]."""
        template = _CRITIQUE_PROMPTS.get(response_type, _CRITIQUE_PROMPTS["generic"])
        role_ids = list(raw_responses.keys())
        pairs: List[Tuple[str, str]] = [
            (role_ids[i], role_ids[(i + 1) % len(role_ids)])
            for i in range(len(role_ids))
        ]
        critiques: Dict[str, str] = {}

        def _critique(reviewer_role_id: str, target_role_id: str) -> Tuple[str, str]:
            reviewer = next(p for p in self._participants if p.role_id == reviewer_role_id)
            prompt = template.format(response=raw_responses[target_role_id])
            raw = _call_provider(
                reviewer.provider, reviewer.model,
                "You are an expert AI output reviewer. Be specific and constructive.",
                prompt,
                2000,   # critiques are short — 2000 tokens is plenty
                reviewer.role_system_prompt,
            )
            return f"{reviewer_role_id}→{target_role_id}", raw

        with ThreadPoolExecutor(max_workers=len(pairs)) as pool:
            futures = {pool.submit(_critique, r, t): (r, t) for r, t in pairs}
            for fut in as_completed(futures):
                r, t = futures[fut]
                try:
                    key, critique = fut.result()
                    critiques[key] = critique
                    logger.debug("[Debate] Critique %s→%s: %d chars", r, t, len(critique))
                except Exception as exc:
                    logger.warning("[Debate] Critique %s→%s failed: %s", r, t, exc)

        return critiques

    # ── Phase 3: Synthesis ────────────────────────────────────────────────────

    def _synthesize(
        self,
        primary: Participant,
        raw_responses: Dict[str, str],
        critiques: Dict[str, str],
        response_type: str,
        original_system_prompt: str,
    ) -> str:
        template = _SYNTHESIS_PROMPTS.get(response_type, _SYNTHESIS_PROMPTS["generic"])
        parts: List[str] = []
        for i, (role_id, response) in enumerate(raw_responses.items(), 1):
            parts.append(f"=== RESPONSE {i} (from {role_id}) ===\n{response}")
        for pair_key, critique in critiques.items():
            parts.append(f"=== CRITIQUE ({pair_key}) ===\n{critique}")

        synthesis_prompt = template.format(
            n=len(raw_responses),
            combined_context="\n\n".join(parts),
        )
        return _call_provider(
            primary.provider, primary.model,
            original_system_prompt,
            synthesis_prompt,
            self._max_tokens,
            primary.role_system_prompt,
        )

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _single_participant_fallback(self, system_prompt: str, user_prompt: str) -> DebateResult:
        p = self._participants[0]
        try:
            raw = _call_provider(p.provider, p.model, system_prompt, user_prompt,
                                  self._max_tokens, p.role_system_prompt)
            return DebateResult(
                final_output=raw,
                raw_responses={p.role_id: raw},
                critiques={},
                debate_metadata={"providers_used": [p.role_id], "mode": self.mode,
                                  "debate_skipped": "only_one_provider"},
            )
        except Exception as exc:
            return DebateResult(
                final_output="", raw_responses={}, critiques={}, debate_metadata={},
                success=False, error=str(exc),
            )

    def _compute_agreement(self, raw_responses: Dict[str, str]) -> float:
        """Jaccard token overlap between first two responses (0–1)."""
        responses = list(raw_responses.values())
        if len(responses) < 2:
            return 1.0
        t_a = set(responses[0].lower().split())
        t_b = set(responses[1].lower().split())
        if not t_a or not t_b:
            return 0.0
        return round(len(t_a & t_b) / len(t_a | t_b), 3)

    def _extract_disagreements(self, critiques: Dict[str, str]) -> List[str]:
        """Pull concrete disagreement signals from critique text via regex (no LLM)."""
        disagreements: List[str] = []
        for pair_key, text in critiques.items():
            for sev in re.findall(r'\b(High|Medium|Low)\b\s+severity', text, re.IGNORECASE)[:2]:
                disagreements.append(f"{pair_key}: severity conflict — {sev.title()}")
            for m in re.findall(r'missing\s+([^.]{5,70})', text, re.IGNORECASE)[:3]:
                disagreements.append(f"{pair_key}: missing — {m.strip()}")
            if re.search(r'hallucin|fabricat|does not exist|incorrect.*module', text, re.IGNORECASE):
                disagreements.append(f"{pair_key}: hallucination flagged")
        return disagreements[:12]


# ──────────────────────────────────────────────────────────────────────────────
# Public factory — returns a drop-in call_ai replacement
# ──────────────────────────────────────────────────────────────────────────────

def get_debate_caller(
    call_ai_fn: Callable,
    primary_provider: str,
    primary_model: str,
    response_type: str = "generic",
    max_tokens: int = 6000,
) -> Callable:
    """
    Return a ``call_ai``-compatible callable.

    When ENABLE_DEBATE_MODE=true and at least one additional provider has an
    API key configured, returns a wrapper that runs the full 3-phase debate.
    Otherwise returns ``call_ai_fn`` unchanged — zero overhead.

    Note: signature no longer requires ``client`` or ``primary_client`` —
    the engine discovers and calls providers by name (copilot-style).

    Usage::

        _call_ai = get_debate_caller(call_ai, provider, model, "impact_analysis")
        raw = _call_ai(client, provider, model, system_prompt, user_prompt, max_tokens)
    """
    if os.environ.get("ENABLE_DEBATE_MODE", "false").lower() not in ("1", "true", "yes"):
        return call_ai_fn

    engine = _build_engine(primary_provider, primary_model, max_tokens, response_type)
    if engine is None:
        return call_ai_fn

    # Wrap engine in a call_ai-compatible signature
    def _debate_aware_call(
        _client: Any,
        _provider: str,
        _model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = max_tokens,
        call_purpose: str = "",
    ) -> str:
        try:
            result = engine.debate(system_prompt, user_prompt, response_type=response_type)
        except Exception as exc:
            # A failure in any phase (e.g. the synthesis call) used to propagate
            # and fail the caller's whole chunk even though the plain single
            # call it falls back to for "result.success is False" was available.
            logger.warning("[Debate] Debate raised (%s) — falling back to single call", exc)
            return call_ai_fn(_client, _provider, _model, system_prompt, user_prompt, max_tokens, call_purpose=call_purpose)
        if not result.success or not (result.final_output or "").strip():
            logger.warning("[Debate] Debate failed (%s) — falling back to single call", result.error or "empty output")
            return call_ai_fn(_client, _provider, _model, system_prompt, user_prompt, max_tokens, call_purpose=call_purpose)
        return result.final_output

    logger.info(
        "[Debate] Debate caller active — mode=%s, roles: %s, type: %s",
        engine.mode, [p.role_id for p in engine._participants], response_type,
    )
    return _debate_aware_call


def _build_engine(
    primary_provider: str,
    primary_model: str,
    max_tokens: int,
    response_type: str = "generic",
) -> Optional[DebateEngine]:
    """
    Build a DebateEngine from DEBATE_PROVIDERS env var (cross-provider mode).

    When fewer than 2 distinct providers have keys configured, falls back to a
    same-provider, multi-role debate (one model, a "generator" role and an
    adversarial "skeptic" role, optionally a third domain-focused role) instead
    of skipping debate entirely — controlled by DEBATE_SAME_PROVIDER_FALLBACK
    (default true) and DEBATE_SAME_PROVIDER_ROLES (default 2, or 3).

    Uses _has_key() (copilot pattern) — no client object creation needed.
    """
    # PRIV-004/005: debate mode sends the same customer-content prompt to
    # every participant provider — apply the same allow-list used by
    # get_enterprise_providers(). Unset = every provider, no behaviour change.
    from core.enterprise_provider import is_provider_allowed_for_customer_content
    if not is_provider_allowed_for_customer_content(primary_provider):
        logger.warning("[Debate] Primary provider '%s' is not on the customer-content "
                        "allow-list — debate skipped entirely", primary_provider)
        return None

    debate_providers_env = os.environ.get("DEBATE_PROVIDERS", "").strip()

    participants: List[Participant] = [
        Participant(
            provider=primary_provider,
            model=primary_model or _MODEL_DEFAULTS.get(primary_provider, ""),
        )
    ]

    if debate_providers_env:
        requested = [p.strip().lower() for p in debate_providers_env.split(",") if p.strip()]
        for pname in requested:
            if pname == primary_provider:
                continue
            if pname not in _KEY_MAP:
                logger.warning("[Debate] Unknown provider '%s' in DEBATE_PROVIDERS — skipped", pname)
                continue
            if not is_provider_allowed_for_customer_content(pname):
                logger.info("[Debate] '%s' is not on the customer-content allow-list — skipped", pname)
                continue
            if not _has_key(pname):
                logger.info("[Debate] No API key for '%s' (%s) — skipped", pname, _KEY_MAP[pname])
                continue
            model_override = os.environ.get(f"DEBATE_{pname.upper()}_MODEL", _MODEL_DEFAULTS.get(pname, ""))
            participants.append(Participant(provider=pname, model=model_override))
            logger.info("[Debate] Participant added: %s (%s)", pname, model_override)

    if len(participants) >= 2:
        return DebateEngine(participants=participants, max_tokens=max_tokens, mode="cross_provider")

    if os.environ.get("DEBATE_SAME_PROVIDER_FALLBACK", "true").lower() not in ("1", "true", "yes"):
        logger.info("[Debate] Fewer than 2 providers available, same-provider fallback disabled — debate skipped")
        return None

    primary = participants[0]
    role_participants: List[Participant] = [
        Participant(provider=primary.provider, model=primary.model,
                    role_id=f"{primary.provider}:generator"),
        Participant(provider=primary.provider, model=primary.model,
                    role_id=f"{primary.provider}:skeptic",
                    role_system_prompt=_SKEPTIC_ROLE_PROMPT),
    ]

    if os.environ.get("DEBATE_SAME_PROVIDER_ROLES", "2").strip() == "3":
        domain_prompt = _DOMAIN_THIRD_ROLE_PROMPTS.get(response_type)
        if domain_prompt:
            role_participants.append(Participant(
                provider=primary.provider, model=primary.model,
                role_id=f"{primary.provider}:domain_reviewer",
                role_system_prompt=domain_prompt,
            ))
        else:
            logger.info(
                "[Debate] DEBATE_SAME_PROVIDER_ROLES=3 but no domain role defined for '%s' — using 2 roles",
                response_type,
            )

    logger.info(
        "[Debate] Same-provider multi-role debate — provider: %s, roles: %s",
        primary.provider, [p.role_id for p in role_participants],
    )
    return DebateEngine(participants=role_participants, max_tokens=max_tokens, mode="same_provider_roles")
