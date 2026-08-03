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

import json
import re
from dataclasses import dataclass, field
from typing import Optional

# Closure phase, 2026-07-22 — confirmed live bug: a KB match tagged
# ADAPT_TO_IMPLEMENTATION/OPTIONAL_STANDARD_FUSION correctly means "don't
# reuse verbatim," but nothing enforced it. On a real job (1a3e1a5c) the LLM
# copied a starter-library KB example's placeholder values ("V1 - Seattle
# Mfg", "AS54888") straight into 9/31 generated cases despite the correct
# tag. This closes the gap deterministically instead of trusting the prompt
# instruction alone.
_TOKEN_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9]{2,}(?:-[A-Za-z0-9]+)*")


def _distinctive_tokens(text: str) -> set:
    """Alphanumeric IDENTIFIER/CODE tokens worth checking for verbatim
    KB-example leakage (item codes, work order numbers, org codes — e.g.
    "AS54888", "WO-AS54888-001", "V1"). Deliberately requires a digit:
    ordinary capitalized business words ("Order", "Organization", "Verify")
    appear constantly in legitimately-generated prose and are not evidence
    of a leak — only a specific alphanumeric code reused verbatim is."""
    if not text:
        return set()
    tokens = _TOKEN_PATTERN.findall(text)
    return {t for t in tokens if len(t) >= 2 and any(c.isdigit() for c in t)}


def _check_kb_data_leak(tc: dict, kb_match: Optional[dict]) -> list:
    """Returns the KB reference's own distinctive tokens that still appear
    verbatim in this case's generated test_data/steps. Only checked for
    kb_reuse_mode values where verbatim copying is NOT the intended
    behavior — REUSE_AS_IS is deliberately excluded since copying there is
    correct by design."""
    if not kb_match or tc.get("kb_reuse_mode") not in ("ADAPT_TO_IMPLEMENTATION", "OPTIONAL_STANDARD_FUSION"):
        return []
    ref = kb_match.get("tc") or {}
    ref_text = f"{ref.get('test_data_raw', '')} {ref.get('steps_text', '')}"
    ref_tokens = _distinctive_tokens(ref_text)
    if not ref_tokens:
        return []
    tc_text = json.dumps(tc.get("test_data", {})) + " " + json.dumps(tc.get("steps", []))
    return sorted(t for t in ref_tokens if t in tc_text)


@dataclass
class QualityGateResult:
    verdict: str  # "CONFIRMED" | "PLAUSIBLE" | "UNKNOWN_REQUIRES_REVIEW"
    reasons: list = field(default_factory=list)
    leaked_kb_tokens: list = field(default_factory=list)


def check_test_case(tc: dict, business_context_values: Optional[list] = None,
                     kb_match: Optional[dict] = None) -> QualityGateResult:
    reasons = []
    context_values = {v.lower() for v in (business_context_values or []) if v}

    leaked = _check_kb_data_leak(tc, kb_match)
    if leaked:
        reasons.append(f"Possible KB-example data leak, unadapted values: {', '.join(leaked)}")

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

    # 2026-08-01 — a case with zero steps, a step with no expected_result, or
    # no documented final outcome is not deliverable as-is: a reviewer/tester
    # has nothing to execute or verify against. These checks don't fix the
    # content — they flag it for review the same way the leaked-KB-data check
    # above already does, so an empty case never ships silently as CONFIRMED
    # or gets softened to merely PLAUSIBLE.
    incomplete = False
    if not is_na_placeholder:
        if not steps:
            reasons.append("No steps generated.")
            incomplete = True
        elif any(isinstance(s, dict) and not str(s.get("expected_result", "")).strip() for s in steps):
            reasons.append("At least one step has no expected_result.")
            incomplete = True
        elif len(steps) < 3:
            reasons.append(f"Only {len(steps)} step(s) — likely incomplete for a real scenario.")
            incomplete = True

        if not str(tc.get("expected_final_outcome", "")).strip():
            reasons.append("No expected_final_outcome documented.")
            incomplete = True

    if not reasons:
        verdict = "CONFIRMED"
    elif leaked or incomplete:
        # Unadapted fabricated data, or a case with no steps/expected
        # results/outcome to execute against, is more severe than the other
        # checks — never softened to PLAUSIBLE even if it's the only reason.
        verdict = "UNKNOWN_REQUIRES_REVIEW"
    elif len(reasons) == 1 and "no requirement_id" not in reasons[0].lower():
        verdict = "PLAUSIBLE"
    else:
        verdict = "UNKNOWN_REQUIRES_REVIEW"

    return QualityGateResult(verdict=verdict, reasons=reasons, leaked_kb_tokens=leaked)


def check_test_cases(test_cases: list, business_context_values: Optional[list] = None,
                      kb_match_map: Optional[dict] = None) -> dict:
    """Batch version — returns {tc_id: QualityGateResult}, keyed by position when tc_id is missing."""
    kb_match_map = kb_match_map or {}
    return {
        tc.get("tc_id", f"__idx_{i}"): check_test_case(
            tc, business_context_values, kb_match_map.get(tc.get("requirement_id", ""))
        )
        for i, tc in enumerate(test_cases)
    }
