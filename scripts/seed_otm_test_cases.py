#!/usr/bin/env python3
"""
OTM Test Case Library Seeder — Oracle Transportation Management.

Drafts a curated (not bulk) test-case library for the "Transportation
Management" module, one L2 group at a time, grounded in
data/otm_capability_map.json's sub-capabilities (themselves anchored to the
real Transportation Management L1 in data/oracle_taxonomy.json — 8 L2
groups, 20 L3 leaves). Test-type selection is capability-driven per group
(e.g. planning gets optimization/constraint-boundary cases, tendering gets
timeout/rejection/re-tender exception cases, freight settlement gets
variance/dispute/reconciliation cases) rather than a fixed
Positive/Negative/Boundary/Security template applied everywhere.

Queued via core.knowledge_base.KnowledgeBase.queue_for_review — same
governance path as every other seed script and live generation job. Nothing
is verified_by_human=True until an SME approves it in the Review Queue.

Usage:
    python3 scripts/seed_otm_test_cases.py                    # all L2 groups
    python3 scripts/seed_otm_test_cases.py --l2 "Manage Booking / Tendering"
    python3 scripts/seed_otm_test_cases.py --force
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("seed_otm_test_cases")

_MODEL = "claude-opus-4-6"
_MODULE = "Transportation Management"
_CAPABILITY_MAP_PATH = Path(__file__).parent.parent / "data" / "otm_capability_map.json"
_SEED_STATE_FILE = Path(__file__).parent.parent / "data" / "otm_test_case_seed_state.json"

# Target case count per L2 group — weighted toward the functionally heavier
# areas (planning, tendering, freight settlement) per the brief's emphasis,
# not an equal split across all 8 groups. Sums to ~68.
_TARGET_COUNTS = {
    "Manage Transportation Network": 6,
    "Manage Transportation Sourcing": 8,
    "Manage Transportation Orders": 8,
    "Manage Shipment Planning and Optimization": 12,
    "Manage Booking / Tendering": 12,
    "Track Shipments and Manage Events": 8,
    "Manage Fleet": 4,
    "Manage Freight Payment and Audit": 8,
    "Analyze Transportation Management": 4,
}

# Guidance on which test types genuinely apply per group — capability-driven,
# not a fixed template. Handed to the LLM as a constraint, not a suggestion.
_TEST_TYPE_GUIDANCE = {
    "Manage Transportation Network": "Configuration and data-validation cases (master data setup, invalid/incomplete location or rate data). Boundary cases only where a real limit exists (e.g. effective-dated rate overlap).",
    "Manage Transportation Sourcing": "Functional cases across the bid lifecycle, plus negative cases (bid with no carrier response, invalid rate submission) and one reconciliation case (awarded bid vs. generated rate record).",
    "Manage Transportation Orders": "Functional and negative cases (invalid order data, order change after planning has started) plus at least one boundary case (partial shipment / backorder threshold).",
    "Manage Shipment Planning and Optimization": "Functional, boundary (capacity/weight/time-window limits), and exception cases (no feasible plan, constraint conflict, replanning after disruption). This is the most constraint-heavy area — do not skip boundary cases here.",
    "Manage Booking / Tendering": "Exception-heavy: tender rejection, tender timeout, no carrier response, auto re-tender, manual re-tender to alternate carrier — alongside the standard accept/execute path. This is a primary source of negative/exception coverage for the whole library.",
    "Track Shipments and Manage Events": "Exception and recovery cases (missed milestone, late/early shipment, damaged/lost shipment, ETA recalculation) alongside standard tracking cases.",
    "Manage Fleet": "Functional/configuration cases only — this is an optional-addon capability area, keep it light per the brief's 'not equal depth everywhere' guidance.",
    "Manage Freight Payment and Audit": "Reconciliation-heavy: rate/accessorial validation, variance detection, dispute workflow, accrual-vs-actual reconciliation, settlement failure — alongside standard invoice matching.",
    "Analyze Transportation Management": "Reporting/visibility cases only (a small, focused set) — do not force Positive/Negative/Boundary/Security here.",
}

_SYSTEM_PROMPT = """You are an Oracle Transportation Management (OTM) Cloud QA architect drafting a
curated, implementation-aware test case library. You are given the real
sub-capabilities for one L2 process group (grounded in Oracle OTM Cloud
documentation) and explicit guidance on which test types genuinely apply to
this group — do NOT apply a fixed Positive/Negative/Boundary/Security
template uniformly; let the functionality drive the test type mix.

For every test case, when the test data (carrier name, rate value, exact
address, order id) is not something you can verify from Oracle
documentation, mark it clearly as synthetic — set "synthetic_data": true and
use realistic but obviously generic values (e.g. "Carrier A", "Lane 1:
Chicago, IL -> Dallas, TX"), never invented but specific-sounding company or
product names presented as if real.

Return ONLY a JSON array of test case objects, no prose, no markdown fences:
[
  {
    "tc_name": "short descriptive name",
    "sub_capability": "exact sub-capability name from the list given",
    "test_type": "Positive | Negative | Boundary | Exception | Recovery | Reconciliation | Configuration | Integration",
    "priority": "High | Medium | Low",
    "risk": "High | Medium | Low",
    "preconditions": "setup required before this test",
    "test_data": "key test data values used, synthetic where applicable",
    "steps": [{"action": "...", "expected_result": "..."}],
    "expected_result": "overall expected outcome",
    "business_rules": "the business rule(s) this case validates, if any",
    "synthetic_data": true
  }
]
Use real Oracle Transportation Management Cloud navigation paths and
terminology where you are confident of them; if uncertain, use a generic
description of the screen/action rather than inventing a specific menu path."""


def _load_capability_map() -> dict:
    return json.loads(_CAPABILITY_MAP_PATH.read_text())


def _load_state() -> dict:
    if _SEED_STATE_FILE.exists():
        try:
            return json.loads(_SEED_STATE_FILE.read_text())
        except Exception:
            return {}
    return {}


def _save_state(state: dict) -> None:
    _SEED_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    _SEED_STATE_FILE.write_text(json.dumps(state, indent=2))


def _sub_capabilities_for_group(cap_map: dict, l2_name: str) -> list:
    group = (cap_map.get("l2_groups") or {}).get(l2_name) or {}
    lines = []
    for l3_name, l3_data in (group.get("l3_leaves") or {}).items():
        for sc in l3_data.get("sub_capabilities", []):
            lines.append(f"[{l3_name}] {sc['name']} (provenance: {sc['provenance']})")
    return lines


def _generate_cases_for_group(l2_name: str, sub_caps: list, count: int) -> list:
    from core.test_generator import call_ai, create_ai_client, _call_with_provider_fallback
    from core.enterprise_provider import get_enterprise_providers

    providers = get_enterprise_providers()
    if not providers:
        logger.error("No AI provider configured — cannot seed OTM test cases")
        return []
    provider, api_key, model = providers[0]

    guidance = _TEST_TYPE_GUIDANCE.get(l2_name, "Use whichever test types the functionality genuinely calls for.")
    user_prompt = f"""OTM L2 process group: {l2_name}

Real sub-capabilities to draw from (do not invent capabilities beyond this list):
{chr(10).join('- ' + s for s in sub_caps)}

Test-type guidance for this group: {guidance}

Draft {count} DISTINCT test cases covering this group's sub-capabilities,
following the test-type guidance above. Do not repeat the same sub-capability
+ test-type combination twice."""

    try:
        client = create_ai_client(provider, api_key)
        raw = _call_with_provider_fallback(
            call_ai, client, provider, model, _SYSTEM_PROMPT, user_prompt,
            max_tokens=8000, allow_tight_tpm=True, call_purpose="otm_test_case_seed",
        )
        raw = raw.strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
        cases = json.loads(raw)
        return cases if isinstance(cases, list) else []
    except Exception as exc:
        logger.warning("OTM test case generation failed for %s: %s", l2_name, exc)
        return []


def _case_to_tc(case: dict, l2_name: str) -> dict:
    return {
        "tc_name": case.get("tc_name", f"{l2_name} case"),
        "test_type": case.get("test_type", "Positive"),
        "priority": case.get("priority", "Medium"),
        "risk": case.get("risk", "Medium"),
        "l2_process": l2_name,
        "sub_capability": case.get("sub_capability", ""),
        "process_name": _MODULE,
        "preconditions": case.get("preconditions", ""),
        "test_data": case.get("test_data", ""),
        "steps": case.get("steps", []),
        "expected_result": case.get("expected_result", ""),
        "business_rules": case.get("business_rules", ""),
        "synthetic_data": bool(case.get("synthetic_data", False)),
        "oracle_source_reference": "data/otm_capability_map.json",
        "source": "otm_test_case_seed",
    }


def seed_group(l2_name: str, sub_caps: list, count: int) -> dict:
    from core.knowledge_base import KnowledgeBase

    cases = _generate_cases_for_group(l2_name, sub_caps, count)
    if not cases:
        return {"l2": l2_name, "queued": 0, "reason": "no cases generated"}

    tcs = [_case_to_tc(c, l2_name) for c in cases]

    kb = KnowledgeBase()
    requirements = {
        "module": _MODULE,
        "release": "AUTO",
        "process_name": f"{_MODULE} — {l2_name}",
        "functional_requirements": [
            {"fr_id": f"OTM-{l2_name[:4].upper()}-{i+1}", "description": c.get("tc_name", l2_name)}
            for i, c in enumerate(cases)
        ],
    }
    test_data = {"test_cases": tcs}
    params = {"module": _MODULE, "oracle_release": "AUTO", "doc_type": "otm_test_case_seed"}
    job_stats = {"elapsed_seconds": 0}

    result = kb.queue_for_review(requirements, test_data, params, job_stats)
    logger.info("Seeded %-45s → queued=%d duplicates_skipped=%d",
                l2_name, result.get("queued", 0), result.get("duplicates_skipped", 0))
    return {"l2": l2_name, **result}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--l2", help="Only seed this single L2 group")
    parser.add_argument("--force", action="store_true", help="Re-seed even if already done")
    args = parser.parse_args()

    cap_map = _load_capability_map()
    state = _load_state()
    results = []

    for l2_name, count in _TARGET_COUNTS.items():
        if args.l2 and l2_name != args.l2:
            continue
        if not args.force and state.get(l2_name, {}).get("seeded"):
            logger.info("Skipping %s — already seeded (use --force to redo)", l2_name)
            continue
        sub_caps = _sub_capabilities_for_group(cap_map, l2_name)
        result = seed_group(l2_name, sub_caps, count)
        results.append(result)
        state[l2_name] = {
            "seeded": True,
            "seeded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "queued": result.get("queued", 0),
        }
        _save_state(state)
        time.sleep(2)  # be gentle on the API

    total_queued = sum(r.get("queued", 0) for r in results)
    logger.info("Done. %d L2 group(s) processed, %d OTM test case(s) queued for SME review.",
                len(results), total_queued)


if __name__ == "__main__":
    main()
