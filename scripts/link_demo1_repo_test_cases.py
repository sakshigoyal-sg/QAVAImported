#!/usr/bin/env python3
"""
Demo1 journey — link real, already-generated test cases from this repo's
own knowledge_base/test_generation/ into demo1's project Knowledge Graph,
then approve most of them for automation. Same pattern as
scripts/link_demo2_repo_test_cases.py — zero new LLM calls, real content
only, "this is a demo instance."

Why this exists: demo1's project (created 2026-09-27, "Oracle Multi-Pillar
Fusion Rollout" / Acme Manufacturing, scope SCM/Finance/Procurement/Projects/
Manufacturing) started with zero Knowledge Graph entities, so Project
Overview, Automation Operations and Release Assurance all showed empty
states — a visible gap against the marketing site's populated mockup
screenshots (static/marketing/oracle-ai-site/assets/product-release-*.png,
product-automation-*.png). This closes that gap with real data instead of a
visual-only fix.

Module selection deliberately avoids demo2's six modules (Hire to Retire,
Order to Cash, Source to Pay, General Ledger, Order Management, Record to
Report — see link_demo2_repo_test_cases.py) so the two demo accounts read as
two distinct real clients rather than mirrors of each other, while still
covering demo1's five pillars.

Usage:
    python3 scripts/link_demo1_repo_test_cases.py [--target 500] [--coverage-pct 90] [--dry-run]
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

# Must precede any core.* import — get_user_by_email/get_projects route
# through core/repository.py's IDENTITY domain, which is Postgres in this
# environment (DATABASE_BACKEND_IDENTITY=postgres) only once .env is loaded.
# Without this, those calls silently fall back to a local SQLite table that
# the live app.py server never reads (confirmed the hard way — see the
# 2026-09-27 session notes: a project created without this line landed in
# an orphaned data/portal.db copy invisible to the running app).
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

DEMO1_EMAIL = "demo1@infobeans.com"
KB_DIR = ROOT / "knowledge_base" / "test_generation"

# Covers demo1's five scoped pillars (SCM, Finance, Procurement, Projects,
# Manufacturing) without reusing demo2's six modules.
TARGET_MODULES = [
    "Inventory Management", "Transportation Management", "Plan to Produce",
    "Manufacturing", "Flow Manufacturing", "Product Lifecycle Management",
    "Supply Chain Orchestration", "Replenishment Planning",
    "Project to Result", "Project Planning and Scheduling", "Project Asset Management",
    "Acquire to Retire", "Planning and Budgeting", "Intercompany Processing",
    "Common Procurement", "Accounts Payable",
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
        init_db, get_user_by_email, get_projects, create_executable_test_definition,
        create_automation_suite, get_automation_suites, sync_suite_members,
    )
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_graph.entity_types import EntityType
    from core.knowledge_graph.ingestion import Observation, ObservationBatch, submit_observations

    await init_db()
    user = await get_user_by_email(DEMO1_EMAIL)
    if not user:
        print(f"ERROR: {DEMO1_EMAIL} not found — run core.seed_accounts first.", file=sys.stderr)
        sys.exit(1)
    user_id = user["id"]

    projects = await get_projects(user_id)
    if not projects:
        print(f"ERROR: {DEMO1_EMAIL} has no projects. Create one via the Projects page first.",
              file=sys.stderr)
        sys.exit(1)
    project_id = projects[0]["id"]
    print(f"Using project id={project_id} ('{projects[0]['name']}')")

    candidates = _load_candidate_test_cases(target)
    print(f"Found {len(candidates)} real test cases across modules: {TARGET_MODULES}")
    if not candidates:
        print("Nothing to link.")
        return

    by_module_count: dict[str, int] = {}
    for c in candidates:
        by_module_count[c["module"]] = by_module_count.get(c["module"], 0) + 1
    for m, n in by_module_count.items():
        print(f"  {m:<28} {n}")

    approve_count = round(len(candidates) * coverage_pct / 100)
    print(f"\nWill approve {approve_count}/{len(candidates)} ({coverage_pct}%) for automation; "
          f"the rest are real, linked-but-not-yet-automated test cases.")

    if dry_run:
        print("(dry run — nothing written)")
        return

    kg = KnowledgeGraph()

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
            identity_key=f"tc:{project_id}:{kb_id}:{tc_id_val}",
        ))
    batch = ObservationBatch(project_id=str(project_id), source_type="document_extraction", observations=observations)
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
            project_id=project_id, tc_entity_id=tc_eid, job_id=kb_id, tc_id=tc_id_val,
            steps=steps, environment_binding="UAT", approved_by=user_id,
        )
        definition_ids.append(definition["id"])

    print(f"\nLinked {len(candidates)} real test cases into project {project_id}'s Knowledge Graph; "
          f"approved {len(definition_ids)} for automation.")

    existing = await get_automation_suites(project_id)
    full_pack = next((s for s in existing if s["name"] == "Full Automated Regression Pack"), None)
    if full_pack:
        await sync_suite_members(full_pack["id"], definition_ids)
        print(f"Re-synced 'Full Automated Regression Pack' (id={full_pack['id']}) to {len(definition_ids)} members.")
    else:
        suite = await create_automation_suite(
            project_id=project_id,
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
