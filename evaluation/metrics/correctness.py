"""
Correctness metrics for AI output evaluation.

Three metrics, all callable independently:

1. bertscore(reference, hypothesis)
   - Uses bert_score library if available, else falls back to token F1
   - Returns {"precision": f, "recall": f, "f1": f}

2. hallucination_score(text, context)
   - Wraps validation.hallucination_detector
   - Returns {"issues": [...], "score": 0.0–1.0}  (1.0 = clean)

3. token_cost(provider, tokens_used)
   - Wraps core.cost_tracker
   - Returns {"cost_usd": f, "tokens": n}

All functions are pure (no side-effects on cost_tracker state).
"""
from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)


# ── 1. BERTScore ───────────────────────────────────────────────────────────────

def bertscore(reference: str, hypothesis: str) -> dict[str, float]:
    """
    Compute BERTScore F1 between reference and hypothesis.

    Falls back to token-level F1 if bert_score not installed.
    """
    try:
        from bert_score import score as _bs  # type: ignore
        P, R, F = _bs(
            [hypothesis], [reference],
            lang="en",
            verbose=False,
            rescale_with_baseline=True,
        )
        return {
            "precision": round(float(P[0]), 4),
            "recall":    round(float(R[0]), 4),
            "f1":        round(float(F[0]), 4),
            "method":    "bertscore",
        }
    except ImportError:
        return _token_f1(reference, hypothesis)
    except Exception as exc:
        logger.warning("[BERTScore] Failed: %s — using token F1 fallback", exc)
        return _token_f1(reference, hypothesis)


def _token_f1(reference: str, hypothesis: str) -> dict[str, float]:
    """Token-level F1 (precision/recall of word overlap). Zero-dependency fallback."""
    def tokenize(s: str) -> list[str]:
        return re.findall(r"\w+", s.lower())

    ref_tokens  = tokenize(reference)
    hyp_tokens  = tokenize(hypothesis)
    ref_counter: dict[str, int] = {}
    for t in ref_tokens:
        ref_counter[t] = ref_counter.get(t, 0) + 1
    hyp_counter: dict[str, int] = {}
    for t in hyp_tokens:
        hyp_counter[t] = hyp_counter.get(t, 0) + 1

    common = sum(min(ref_counter.get(t, 0), hyp_counter.get(t, 0)) for t in hyp_counter)
    precision = common / len(hyp_tokens) if hyp_tokens else 0.0
    recall    = common / len(ref_tokens)  if ref_tokens  else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

    return {
        "precision": round(precision, 4),
        "recall":    round(recall,    4),
        "f1":        round(f1,        4),
        "method":    "token_f1_fallback",
    }


# ── 2. Hallucination score ─────────────────────────────────────────────────────

def hallucination_score(text_or_dict: "str | dict", context: str = "") -> dict:
    """
    Score hallucination risk. 1.0 = clean, 0.0 = highly suspicious.

    Args:
        text_or_dict: Raw output text OR structured dict from AI engine
        context:      "test_generation" | "impact_analysis" | ""

    Returns:
        {"issues": [...], "score": float, "clean": bool}
    """
    from validation.hallucination_detector import detect_hallucinations

    if isinstance(text_or_dict, str):
        data = {"executive_summary": text_or_dict}
    else:
        data = text_or_dict

    issues = detect_hallucinations(data, context=context)
    score  = max(0.0, 1.0 - len(issues) * 0.2)  # each issue docks 0.2

    return {
        "issues": [{"field": f, "reason": r} for f, r in issues],
        "score":  round(score, 3),
        "clean":  len(issues) == 0,
    }


# ── 3. Token cost ──────────────────────────────────────────────────────────────

def token_cost(provider: str, tokens_used: int) -> dict:
    """
    Estimate cost for a completed LLM call.
    Pure computation — does NOT mutate the cost_tracker singleton.
    """
    _RATES: dict[str, float] = {
        "anthropic": 0.015, "openai": 0.010, "gemini": 0.002,
        "groq": 0.001, "openrouter": 0.002, "togetherai": 0.002,
        "cerebras": 0.001, "oci": 0.005,
    }
    rate = _RATES.get(provider, 0.010)
    cost = tokens_used * rate / 1000
    return {
        "provider":  provider,
        "tokens":    tokens_used,
        "cost_usd":  round(cost, 6),
        "rate_per_1k": rate,
    }
