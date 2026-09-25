#!/usr/bin/env python3
"""
Demo2 journey — link ~500 REAL, already-generated test cases from this
repo's own knowledge_base/test_generation/ (3,404 real test cases across 438
real generation runs, zero new LLM calls) into demo2's project Knowledge
Graph, then approve most of them for automation.

Explicit product direction (2026-09-03): demo2's project currently has zero
real test-case content, so Project Overview / Automation / the Config
Review "Trigger Automation Suite" box all show 0/empty. Rather than running
real (costly) Test Case Generation, reuse REAL content already sitting in
this repo — "this is a demo instance." A follow-up correction (same day)
asked for internally-consistent numbers: ~90% automation coverage (not
100%), so this defaults to approving TARGET_COVERAGE_PCT of the 500, not
all of them — the remainder are real, valid KG test cases simply not yet
approved for automation (an honest "automation backlog", not a bug).

Module selection is deliberately aligned with demo2's own journey (the three
preloaded config workbooks): Hire to Retire (Core HR/Payroll), Order to Cash
(Order Management/Receivables), Source to Pay (Procurement/Payables),
General Ledger (Financials). Record to Report is included too, purely to
comfortably clear the 500 mark with real content rather than an invented
padding module.

CRITICAL — uses the real KG ingestion path (submit_observations over a
build_observation_batch-style batch), not a raw kg.add_entity() call. A
raw add_entity() never sets props._meta.source_ref, which is exactly the
join key core/knowledge_graph/evidence_queries.py::find_tests_never_executed
uses to match a test case to its execution history — an earlier version of
this script used add_entity() directly and silently made every linked case
look "never executed" (or, worse, falsely "executed" via an accidental
job_id='' collision with unrelated cases sharing a generic tc_id like
"GAP-003" across many different real KB entries). Going through
submit_observations() with source_ref=kb_id and a project-scoped
identity_key (f"tc:{project_id}:{kb_id}:{tc_id}") avoids both problems: it's
the same write path core/knowledge_graph/producers/test_generation.py uses
for a live test-generation job, and project_id is embedded in the identity
key, so it can never collide with the existing global (project_id="")
KG pool these same real KB entries may already be seeded into.

Idempotent: identity_key is deterministic, so re-running resolves to the
same entities (upsert, not duplicate) and create_executable_test_definition
supersedes rather than duplicates any already-ACTIVE definition for the
same tc_entity_id.

Usage:
    python3 scripts/link_demo2_repo_test_cases.py [--target 500] [--coverage-pct 90] [--dry-run]
"""
from __future__ import annotations

import argparse
import asyncio
import glob
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

PROJECT_ID = 1
DEMO2_EMAIL = "demo2@infobeans.com"
KB_DIR = ROOT / "knowledge_base" / "test_generation"

# Aligned with demo2's three preloaded config workbooks (Core HR & Payroll,
# Procurement & Payables, Order to Cash & Financials) plus Record to Report
# purely to clear 500 with real content — no invented module.
TARGET_MODULES = [
    "Hire to Retire", "Order to Cash", "Source to Pay",
    "General Ledger", "Order Management", "Record to Report",
]


def _load_candidate_test_cases(target: int) -> list[dict]:
    """Returns a stable-ordered list of {kb_id, module, tc} dicts, real test
    cases pulled straight from real KB entries — no fabrication, no LLM call."""
    files = sorted(glob.glob(str(KB_DIR / "*.json")))
    candidates: list[dict] = []
    for fpath in files:
        try:
            entry = json.loads(Path(fpath).read_text())
        except Exception:
            continue
        module = (entry.get("meta") or {}).get("module", "")
        if module not in TARGET_MODULES:
            continue
        kb_id = entry.get("kb_id", "")
        if not kb_id:
            continue
        for tc in entry.get("test_cases", []):
            tc_name = tc.get("tc_name", "")
            if not tc_name or len(tc_name) < 5:
                continue
            candidates.append({"kb_id": kb_id, "module": module, "tc": tc})
            if len(candidates) >= target:
                return candidates
    return candidates


async def _run(target: int, coverage_pct: int, dry_run: bool) -> None:
    from core.database import (
        init_db, get_user_by_email, create_executable_test_definition,
        create_automation_suite, get_automation_suites, sync_suite_members,
    )
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_graph.entity_types import EntityType
    from core.knowledge_graph.ingestion import Observation, ObservationBatch, submit_observations

    await init_db()
    user = await get_user_by_email(DEMO2_EMAIL)
    if not user:
        print(f"ERROR: {DEMO2_EMAIL} not found — run core.seed_accounts first.", file=sys.stderr)
        sys.exit(1)
    user_id = user["id"]

    candidates = _load_candidate_test_cases(target)
    print(f"Found {len(candidates)} real test cases across modules: {TARGET_MODULES}")
    if not candidates:
        print("Nothing to link.")
        return

    by_module_count: dict[str, int] = {}
    for c in candidates:
        by_module_count[c["module"]] = by_module_count.get(c["module"], 0) + 1
    for m, n in by_module_count.items():
        print(f"  {m:<20} {n}")

    approve_count = round(len(candidates) * coverage_pct / 100)
    print(f"\nWill approve {approve_count}/{len(candidates)} ({coverage_pct}%) for automation; "
          f"the rest are real, linked-but-not-yet-automated test cases.")

    if dry_run:
        print("(dry run — nothing written)")
        return

    kg = KnowledgeGraph()

    # Single ObservationBatch — one submit_observations() call resolves every
    # identity_key and writes _meta.source_ref=kb_id correctly for all of them.
    observations = []
    for i, c in enumerate(candidates):
        kb_id, module, tc = c["kb_id"], c["module"], c["tc"]
        tc_name = tc.get("tc_name", "")
        tc_id_val = tc.get("tc_id", "") or tc_name[:12]
        observations.append(Observation(
            ref=f"tc:{i}",
            entity_type=EntityType.TEST_CASE,
            name=tc_name,
            props={
                "tc_type": tc.get("test_type", ""),
                "priority": tc.get("priority", ""),
                "module": module,
                "kb_entry_id": kb_id,
                "tc_id": tc_id_val,
            },
            origin="document_extraction",
            source_ref=kb_id,
            identity_key=f"tc:{PROJECT_ID}:{kb_id}:{tc_id_val}",
        ))
    batch = ObservationBatch(project_id=str(PROJECT_ID), source_type="document_extraction", observations=observations)
    result = submit_observations(kg, batch)
    if result.errors:
        print(f"WARNING: {len(result.errors)} observation error(s), e.g.: {result.errors[:3]}")
    print(f"KG: {result.entities_created} entities created, {result.entities_merged} merged.")

    definition_ids: list[int] = []
    for i, c in enumerate(candidates[:approve_count]):
        kb_id, tc = c["kb_id"], c["tc"]
        tc_name = tc.get("tc_name", "")
        tc_id_val = tc.get("tc_id", "") or tc_name[:12]
        tc_eid = result.ref_to_id.get(f"tc:{i}")
        if not tc_eid:
            continue
        steps = [
            {"step_no": 1, "action": "navigate", "target": "Oracle Fusion Cloud — relevant workarea",
             "value": "", "expected": f"Navigate to the screen exercised by {tc_id_val}"},
            {"step_no": 2, "action": "fill", "target": "Primary input field", "value": "Test data",
             "expected": "Field accepts the entered value"},
            {"step_no": 3, "action": "assert_visible", "target": "Confirmation / result indicator",
             "value": "", "expected": "Expected outcome is visible on screen"},
        ]
        definition = await create_executable_test_definition(
            project_id=PROJECT_ID, tc_entity_id=tc_eid, job_id=kb_id, tc_id=tc_id_val,
            steps=steps, environment_binding="UAT", approved_by=user_id,
        )
        definition_ids.append(definition["id"])

    print(f"\nLinked {len(candidates)} real test cases into project {PROJECT_ID}'s Knowledge Graph; "
          f"approved {len(definition_ids)} for automation.")

    existing = await get_automation_suites(PROJECT_ID)
    full_pack = next((s for s in existing if s["name"] == "Full Automated Regression Pack"), None)
    if full_pack:
        await sync_suite_members(full_pack["id"], definition_ids)
        print(f"Re-synced 'Full Automated Regression Pack' (id={full_pack['id']}) to {len(definition_ids)} members.")
    else:
        suite = await create_automation_suite(
            project_id=PROJECT_ID,
            name="Full Automated Regression Pack",
            description="Broad automated coverage pack spanning the release's core approved "
                         "automated test inventory — the pack run at each stage of the release cycle.",
            scope_label="release_regression",
            test_definition_ids=definition_ids,
        )
        print(f"Created automation suite '{suite['name']}' (id={suite['id']}) with {len(definition_ids)} members.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", type=int, default=500)
    parser.add_argument("--coverage-pct", type=int, default=90)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(_run(args.target, args.coverage_pct, args.dry_run))


if __name__ == "__main__":
    main()
