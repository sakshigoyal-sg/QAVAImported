"""
Multi-Model Debate Engine
=========================
When ENABLE_DEBATE_MODE=true, replaces single LLM calls with a 3-phase cycle:

  Phase 1 – Generate (parallel):
      N providers each produce a full response to the same prompt.

  Phase 2 – Critique (parallel, round-robin):
      Each provider critiques the next provider's output, identifying
      missing content, severity inflation, hallucinations, coverage gaps.

  Phase 3 – Synthesize:
      The primary model reads all responses + all critiques and produces
      the final, improved answer with disagreements resolved.

Output includes ``_debate_metadata``:
    {
      "providers_used": ["anthropic", "groq"],
      "agreement_score": 0.72,         # token-overlap 0–1
      "key_disagreements": [...],      # extracted conflict points
      "rounds": 3,
      "elapsed_seconds": 14.2,
      "response_type": "impact_analysis"
    }

Drop-in usage:
    # In test_generator / impact_analyzer — replace call_ai with:
    _call_ai = get_debate_caller(call_ai, client, provider, model, "test_generation")
    raw = _call_ai(client, provider, model, system_prompt, user_prompt, max_tokens)
"""
from __future__ import annotations

import os
import re
import time
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────────────────────────────────────
# Domain-specific critique prompts
# ──────────────────────────────────────────────────────────────────────────────

_CRITIQUE_PROMPTS: Dict[str, str] = {
    "test_generation": """\
You are a senior Oracle Fusion QA architect peer-reviewing AI-generated test cases.

Critically analyze the test cases below. Identify SPECIFIC, ACTIONABLE issues:

1. MISSING SCENARIOS — which positive/negative/boundary/security scenarios are absent?
   Target mix: 40% Positive / 30% Negative / 20% Boundary / 10% Security.
2. THIN STEPS — test cases with fewer than 6 steps (name the test case IDs).
3. GENERIC DATA — placeholder values like "Test Value", "Sample", "123" instead of
   Oracle-specific data (PO-2024-10001, SUPP-001, INV-2024-50001, etc.).
4. BAD NAVIGATION — steps missing Navigator paths (must contain ">") or using
   wrong Oracle module paths.
5. HALLUCINATIONS — fabricated Oracle field names, non-existent menu paths,
   incorrect module names not in Oracle Fusion Cloud.

Be precise. Quote specific test case IDs and step numbers where you find issues.
Do NOT summarise — identify concrete defects only.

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
  "missing_scenarios": ["<scenario description>", ...],
  "quality_score": <0-100>
}}""",

    "impact_analysis": """\
You are a senior Oracle Fusion Cloud consultant peer-reviewing an AI-generated release impact analysis.

Critically analyze the analysis below. Identify SPECIFIC, ACTIONABLE issues:

1. SEVERITY INFLATION — modules marked High that should be Medium or Low
   (minor UI-only changes, optional opt-in features, informational updates).
2. MISSING AI CAPABILITIES — AI agents or capabilities not detected for this release
   (check HCM, Finance, SCM, Procurement, CX pillars).
3. MODULE GAPS — important Oracle modules present in the release notes but not analyzed.
4. MISSING OPT-IN — features requiring explicit customer activation not listed in the opt-in tracker.
5. MISSING REDWOOD — UI migration impacts (Redwood redesign) not captured.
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
  "missing_modules": ["<module name>", ...],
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
2. Fixing every issue flagged in the critiques — add missing scenarios, expand thin steps, \
   replace generic data with Oracle-specific values (PO-2024-10001, SUPP-001, etc.).
3. Ensuring coverage mix: 40% Positive / 30% Negative / 20% Boundary / 10% Security.
4. Every test case must have ≥ 6 steps with full Oracle Navigator paths (containing ">").
5. Where models disagreed on a scenario's importance, include it (err on the side of more coverage).

RESPONSES AND CRITIQUES:
{combined_context}

Return the final improved test cases in the SAME JSON format as the original responses.
Add a "_debate_summary" field at the top level explaining the key improvements made.""",

    "impact_analysis": """\
You are a senior Oracle Fusion Cloud architect. You have {n} AI-generated release impact analyses \
and peer critiques of each.

Synthesize the BEST possible final analysis by:
1. Using the most ACCURATE severity ratings — when models disagree, prefer the LOWER severity \
   unless there is strong evidence for High (Financial/AI/Breaking API always = High).
2. Including ALL AI capabilities identified across any response.
3. Covering ALL modules mentioned across any response.
4. Including ALL opt-in features and Redwood UI impacts from any response.
5. Flagging genuine uncertainty: where models disagreed significantly, add \
   "confidence": "medium" to that module entry.
6. Removing severity inflation flagged in the critiques.

RESPONSES AND CRITIQUES:
{combined_context}

Return the final improved analysis in the SAME JSON format as the original responses.
Add a "_debate_summary" field at the top level explaining key conflicts resolved and improvements made.""",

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
class ProviderConfig:
    """One debate participant — a provider + its client + model."""
    provider: str
    client: Any
    model: str
    label: str = ""

    def __post_init__(self) -> None:
        if not self.label:
            self.label = self.provider


@dataclass
class DebateResult:
    """Full result from a debate cycle."""
    final_output: str
    raw_responses: Dict[str, str]           # provider → raw LLM output
    critiques: Dict[str, str]               # "A→B" → critique text
    debate_metadata: Dict[str, Any]
    success: bool = True
    error: Optional[str] = None


# ──────────────────────────────────────────────────────────────────────────────
# DebateEngine
# ──────────────────────────────────────────────────────────────────────────────

class DebateEngine:
    """
    3-phase multi-model debate orchestrator.

    Usage::

        engine = DebateEngine(call_ai_fn=call_ai, providers=[pc_anthropic, pc_groq])
        result = engine.debate(system_prompt, user_prompt, response_type="test_generation")
        final_text = result.final_output   # use exactly like a single call_ai() return
    """

    def __init__(
        self,
        call_ai_fn: Callable,
        providers: List[ProviderConfig],
        max_tokens: int = 6000,
    ) -> None:
        self._call_ai = call_ai_fn
        self._providers = providers
        self._max_tokens = max_tokens

    # ── Public API ────────────────────────────────────────────────────────────

    def debate(
        self,
        system_prompt: str,
        user_prompt: str,
        response_type: str = "generic",
        primary_idx: int = 0,
    ) -> DebateResult:
        """
        Run a full 3-phase debate.  Falls back gracefully when < 2 providers respond.
        """
        if len(self._providers) < 2:
            return self._single_provider_fallback(system_prompt, user_prompt)

        t0 = time.time()

        # ── Phase 1: Parallel generation ──────────────────────────────────
        logger.info("[Debate] Phase 1 — parallel generation (%d providers)", len(self._providers))
        raw_responses = self._parallel_generate(system_prompt, user_prompt)

        if len(raw_responses) < 2:
            # Only one provider succeeded
            provider, raw = next(iter(raw_responses.items()))
            return DebateResult(
                final_output=raw,
                raw_responses=raw_responses,
                critiques={},
                debate_metadata={
                    "providers_used": [provider],
                    "debate_skipped": "only_one_provider_responded",
                },
            )

        # ── Phase 2: Cross-critique ───────────────────────────────────────
        logger.info("[Debate] Phase 2 — cross-critique")
        critiques = self._cross_critique(raw_responses, response_type)

        # ── Phase 3: Synthesis ────────────────────────────────────────────
        logger.info("[Debate] Phase 3 — synthesis by primary model")
        primary = self._providers[primary_idx % len(self._providers)]
        final_output = self._synthesize(
            primary, raw_responses, critiques, response_type, system_prompt
        )

        elapsed = round(time.time() - t0, 1)
        agreement = self._compute_agreement(raw_responses)
        disagreements = self._extract_disagreements(critiques)

        metadata: Dict[str, Any] = {
            "providers_used": list(raw_responses.keys()),
            "agreement_score": agreement,
            "key_disagreements": disagreements,
            "rounds": 3,
            "elapsed_seconds": elapsed,
            "response_type": response_type,
        }
        logger.info(
            "[Debate] Complete — %.1fs, agreement=%.2f, disagreements=%d",
            elapsed, agreement, len(disagreements),
        )
        return DebateResult(
            final_output=final_output,
            raw_responses=raw_responses,
            critiques=critiques,
            debate_metadata=metadata,
        )

    # ── Phase 1 ───────────────────────────────────────────────────────────────

    def _parallel_generate(self, system_prompt: str, user_prompt: str) -> Dict[str, str]:
        results: Dict[str, str] = {}

        def _call(pc: ProviderConfig) -> Tuple[str, str]:
            raw = self._call_ai(
                pc.client, pc.provider, pc.model,
                system_prompt, user_prompt, self._max_tokens,
            )
            return pc.provider, raw

        with ThreadPoolExecutor(max_workers=len(self._providers)) as pool:
            futures = {pool.submit(_call, pc): pc for pc in self._providers}
            for fut in as_completed(futures):
                pc = futures[fut]
                try:
                    provider, raw = fut.result()
                    results[provider] = raw
                    logger.debug("[Debate] Response from %s: %d chars", provider, len(raw))
                except Exception as exc:
                    logger.warning("[Debate] Provider %s failed in Phase 1: %s", pc.provider, exc)

        return results

    # ── Phase 2 ───────────────────────────────────────────────────────────────

    def _cross_critique(
        self,
        raw_responses: Dict[str, str],
        response_type: str,
    ) -> Dict[str, str]:
        """Round-robin: provider[i] critiques provider[(i+1) % n]."""
        template = _CRITIQUE_PROMPTS.get(response_type, _CRITIQUE_PROMPTS["generic"])
        providers = list(raw_responses.keys())

        # Build (reviewer, target) pairs
        pairs: List[Tuple[str, str]] = [
            (providers[i], providers[(i + 1) % len(providers)])
            for i in range(len(providers))
        ]

        critiques: Dict[str, str] = {}

        def _critique(reviewer_name: str, target_name: str) -> Tuple[str, str]:
            reviewer_pc = next(p for p in self._providers if p.provider == reviewer_name)
            prompt = template.format(response=raw_responses[target_name])
            raw = self._call_ai(
                reviewer_pc.client, reviewer_pc.provider, reviewer_pc.model,
                "You are an expert AI output reviewer. Be specific and constructive.",
                prompt,
                2000,   # critiques are short
            )
            return f"{reviewer_name}→{target_name}", raw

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

    # ── Phase 3 ───────────────────────────────────────────────────────────────

    def _synthesize(
        self,
        primary: ProviderConfig,
        raw_responses: Dict[str, str],
        critiques: Dict[str, str],
        response_type: str,
        original_system_prompt: str,
    ) -> str:
        template = _SYNTHESIS_PROMPTS.get(response_type, _SYNTHESIS_PROMPTS["generic"])

        parts: List[str] = []
        for i, (provider, response) in enumerate(raw_responses.items(), 1):
            parts.append(f"=== RESPONSE {i} (from {provider}) ===\n{response}")
        for pair_key, critique in critiques.items():
            parts.append(f"=== CRITIQUE ({pair_key}) ===\n{critique}")

        synthesis_user_prompt = template.format(
            n=len(raw_responses),
            combined_context="\n\n".join(parts),
        )

        return self._call_ai(
            primary.client, primary.provider, primary.model,
            original_system_prompt,
            synthesis_user_prompt,
            self._max_tokens,
        )

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _single_provider_fallback(self, system_prompt: str, user_prompt: str) -> DebateResult:
        p = self._providers[0]
        try:
            raw = self._call_ai(
                p.client, p.provider, p.model, system_prompt, user_prompt, self._max_tokens
            )
            return DebateResult(
                final_output=raw,
                raw_responses={p.provider: raw},
                critiques={},
                debate_metadata={"providers_used": [p.provider], "debate_skipped": "only_one_provider"},
            )
        except Exception as exc:
            return DebateResult(
                final_output="",
                raw_responses={},
                critiques={},
                debate_metadata={},
                success=False,
                error=str(exc),
            )

    def _compute_agreement(self, raw_responses: Dict[str, str]) -> float:
        """Jaccard token overlap between first two responses (0–1)."""
        responses = list(raw_responses.values())
        if len(responses) < 2:
            return 1.0
        tokens_a = set(responses[0].lower().split())
        tokens_b = set(responses[1].lower().split())
        if not tokens_a or not tokens_b:
            return 0.0
        union = tokens_a | tokens_b
        intersection = tokens_a & tokens_b
        return round(len(intersection) / len(union), 3)

    def _extract_disagreements(self, critiques: Dict[str, str]) -> List[str]:
        """Pull concrete disagreement signals from critique text (regex, no LLM)."""
        disagreements: List[str] = []
        for pair_key, text in critiques.items():
            # Severity conflicts
            severities = re.findall(r'\b(High|Medium|Low)\b\s+severity', text, re.IGNORECASE)
            if severities:
                unique = list(dict.fromkeys(s.title() for s in severities))
                disagreements.append(f"{pair_key}: severity — {', '.join(unique)}")
            # Missing items
            for m in re.findall(r'missing\s+([^.]{5,70})', text, re.IGNORECASE)[:3]:
                disagreements.append(f"{pair_key}: missing — {m.strip()}")
            # Hallucination flags
            if re.search(r'hallucin|fabricat|does not exist|incorrect.*module', text, re.IGNORECASE):
                disagreements.append(f"{pair_key}: possible hallucination flagged")
        return disagreements[:12]   # cap


# ──────────────────────────────────────────────────────────────────────────────
# Public factory — returns a drop-in call_ai replacement
# ──────────────────────────────────────────────────────────────────────────────

def get_debate_caller(
    call_ai_fn: Callable,
    primary_client: Any,
    primary_provider: str,
    primary_model: str,
    response_type: str = "generic",
    max_tokens: int = 6000,
) -> Callable:
    """
    Return a ``call_ai``-compatible callable.

    If ENABLE_DEBATE_MODE is true and at least one debate provider is configured
    with a valid API key, returns a wrapper that runs the full debate.
    Otherwise returns ``call_ai_fn`` unchanged — zero overhead.

    Usage::

        _call_ai = get_debate_caller(call_ai, client, provider, model, "test_generation")
        raw = _call_ai(client, provider, model, system_prompt, user_prompt, max_tokens)
    """
    if os.environ.get("ENABLE_DEBATE_MODE", "false").lower() not in ("1", "true", "yes"):
        return call_ai_fn

    engine = _build_engine(call_ai_fn, primary_client, primary_provider, primary_model, max_tokens)
    if engine is None:
        return call_ai_fn

    # Wrap the engine in a call_ai-compatible signature
    def _debate_aware_call(
        _client: Any,
        _provider: str,
        _model: str,
        system_prompt: str,
        user_prompt: str,
        _max_tokens: int = max_tokens,
    ) -> str:
        result = engine.debate(system_prompt, user_prompt, response_type=response_type)
        if not result.success:
            logger.warning("[Debate] Debate failed (%s), falling back to single call", result.error)
            return call_ai_fn(_client, _provider, _model, system_prompt, user_prompt, _max_tokens)
        return result.final_output

    logger.info(
        "[Debate] Debate caller active — providers: %s, type: %s",
        [p.provider for p in engine._providers], response_type,
    )
    return _debate_aware_call


def _build_engine(
    call_ai_fn: Callable,
    primary_client: Any,
    primary_provider: str,
    primary_model: str,
    max_tokens: int,
) -> Optional[DebateEngine]:
    """Build DebateEngine from DEBATE_PROVIDERS env var."""
    debate_providers_env = os.environ.get("DEBATE_PROVIDERS", "").strip()
    if not debate_providers_env:
        return None

    requested = [p.strip().lower() for p in debate_providers_env.split(",") if p.strip()]

    # Provider registry: name → (api_key_env_var, default_model)
    _REGISTRY: Dict[str, Tuple[str, str]] = {
        "anthropic":  ("ANTHROPIC_API_KEY",  "claude-opus-4-5"),
        "groq":       ("GROQ_API_KEY",        "llama-3.3-70b-versatile"),
        "openai":     ("OPENAI_API_KEY",      "gpt-4o"),
        "gemini":     ("GEMINI_API_KEY",      "gemini-2.5-flash"),
        "openrouter": ("OPENROUTER_API_KEY",  "anthropic/claude-3.5-sonnet"),
        "cerebras":   ("CEREBRAS_API_KEY",    "llama3.1-70b"),
    }

    participants: List[ProviderConfig] = [
        ProviderConfig(
            provider=primary_provider,
            client=primary_client,
            model=primary_model,
            label=f"{primary_provider}(primary)",
        )
    ]

    # Lazy import to avoid circular dependency
    try:
        from core.test_generator import create_ai_client
    except ImportError:
        logger.warning("[Debate] Could not import create_ai_client — debate disabled")
        return None

    for pname in requested:
        if pname == primary_provider:
            continue  # already the primary
        if pname not in _REGISTRY:
            logger.warning("[Debate] Unknown provider in DEBATE_PROVIDERS: %s (skipped)", pname)
            continue
        env_key, default_model = _REGISTRY[pname]
        api_key = os.environ.get(env_key, "")
        if not api_key:
            logger.info(
                "[Debate] No API key for %s (env: %s) — skipping this participant", pname, env_key
            )
            continue
        model_override = os.environ.get(f"DEBATE_{pname.upper()}_MODEL", default_model)
        try:
            debate_client = create_ai_client(pname, api_key)
            participants.append(
                ProviderConfig(provider=pname, client=debate_client, model=model_override)
            )
            logger.info("[Debate] Participant added: %s (%s)", pname, model_override)
        except Exception as exc:
            logger.warning("[Debate] Could not init %s: %s (skipped)", pname, exc)

    if len(participants) < 2:
        logger.info("[Debate] Fewer than 2 providers available — debate disabled for this request")
        return None

    return DebateEngine(call_ai_fn=call_ai_fn, providers=participants, max_tokens=max_tokens)
