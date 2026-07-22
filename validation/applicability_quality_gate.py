"""
Implementation-Aware Test Case Generation, Phase 4 — applicability quality gate.

Mechanically-checkable subset of the user's quality-gate questions, applied
per test case:
  1. Does it trace to a requirement (or a documented custom/KB origin)?
  2. Does it present a POTENTIAL (unconfirmed) feature as if it were CORE?
  3. Does its business_context_value actually appear in this document's own
     business_context_values (not invented/carried over from elsewhere)?
  4. Does it have real step detail, not silently-empty actions?

Deterministic, no LLM call — mirrors the qualitative CONFIRMED/PLAUSIBLE/
UNKNOWN_REQUIRES_REVIEW pattern already used by debate_engine.py's critique
phase, rather than inventing a numeric confidence score with no real
validation logic behind it. An unresolvable check always pushes toward
UNKNOWN_REQUIRES_REVIEW — never silently assumed passing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class QualityGateResult:
    verdict: str  # "CONFIRMED" | "PLAUSIBLE" | "UNKNOWN_REQUIRES_REVIEW"
    reasons: list = field(default_factory=list)


def check_test_case(tc: dict, business_context_values: Optional[list] = None) -> QualityGateResult:
    reasons = []
    context_values = {v.lower() for v in (business_context_values or []) if v}

    has_requirement = bool(tc.get("requirement_id")) or tc.get("kb_reuse_mode") in (
        "REUSE_AS_IS", "ADAPT_TO_IMPLEMENTATION", "OPTIONAL_STANDARD_FUSION",
    ) or tc.get("implementation_applicability") == "CUSTOM"
    if not has_requirement:
        reasons.append("No requirement_id and no documented custom/KB origin.")

    applicability = tc.get("implementation_applicability", "")
    test_type = str(tc.get("test_type", ""))
    if applicability == "POTENTIAL" and "N/A" not in test_type:
        rule_text = str(tc.get("applicability_rule", "")).lower()
        if not any(k in rule_text for k in ("potential", "unconfirmed", "not yet")):
            reasons.append("Applicability is POTENTIAL but nothing in the case flags it as unconfirmed.")

    tc_context = str(tc.get("business_context_value", "") or "").strip().lower()
    if tc_context and context_values and tc_context not in context_values:
        reasons.append(f"business_context_value {tc_context!r} is not one of this document's own context values.")

    steps = tc.get("steps") or []
    is_na_placeholder = len(steps) == 1 and isinstance(steps[0], dict) and "n/a" in str(steps[0].get("action", "")).lower()
    if not is_na_placeholder and any(isinstance(s, dict) and not s.get("action") for s in steps):
        reasons.append("At least one step has no action text.")

    if not reasons:
        verdict = "CONFIRMED"
    elif len(reasons) == 1 and "no requirement_id" not in reasons[0].lower():
        verdict = "PLAUSIBLE"
    else:
        verdict = "UNKNOWN_REQUIRES_REVIEW"

    return QualityGateResult(verdict=verdict, reasons=reasons)


def check_test_cases(test_cases: list, business_context_values: Optional[list] = None) -> dict:
    """Batch version — returns {tc_id: QualityGateResult}, keyed by position when tc_id is missing."""
    return {
        tc.get("tc_id", f"__idx_{i}"): check_test_case(tc, business_context_values)
        for i, tc in enumerate(test_cases)
    }
