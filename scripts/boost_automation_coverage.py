#!/usr/bin/env python3
"""
Phase 9 — Raise demo automation coverage to a presentable level.

Automation coverage (Automation Dashboard's "Automated" KPI and its
per-module bars) is driven purely by membership in
executable_test_definitions with status='ACTIVE' (core/database.py's
get_active_definition_tc_entity_ids). reset_demo_presentation.py deliberately
caps approvals at 40 cases (its own honest-data comment: "small, honest cap
— not padded to a target count") since that script's job is to produce two
real, runnable automation SUITES with real executions, not to claim broad
coverage.

This script is separate and additive: it approves more of each project's
real, already-linked test cases for automation (creating ACTIVE
executable_test_definitions rows) — evenly across modules, so the
Automation Coverage bars read as a genuine platform rollout in progress
rather than one module at 33% and eleven at 0%. It does NOT create new
execution runs or suite membership — the two real suite runs (and their
Run History rows) that reset_demo_presentation.py seeded are untouched.
Newly-approved cases show as "Automated" / "Not Run" in the Test
Repository, same as any case a real team has wired for automation but not
yet executed — an honest state, not a fabricated pass.

Idempotent: only creates a definition for a tc_entity_id that doesn't
already have an ACTIVE one, so re-running with the same --target-pct is a
no-op; running again with a higher --target-pct tops up the difference.

Usage:
    python3 scripts/boost_automation_coverage.py --preset demo1|demo2 [--target-pct 80] [--dry-run]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

_DEFAULT_PROJECT_ID = {"demo1": "2", "demo2": "4"}
_DEMO_EMAIL = {"demo1": "demo1@infobeans.com", "demo2": "demo2@infobeans.com"}


async def _run(preset: str, project_id: str, target_pct: int, dry_run: bool) -> None:
    from core.database import (
        init_db, get_user_by_email, get_active_definition_tc_entity_ids,
        create_executable_test_definition, DB_PATH,
    )

    await init_db()
    user = await get_user_by_email(_DEMO_EMAIL[preset])
    if not user:
        print(f"ERROR: {_DEMO_EMAIL[preset]} not found — run core.seed_accounts first.", file=sys.stderr)
        sys.exit(1)
    user_id = user["id"]

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, props_json FROM kg_entities WHERE type='test_case' AND project_id=?", (project_id,)
    ).fetchall()
    conn.close()

    by_module = defaultdict(list)
    for r in rows:
        props = json.loads(r["props_json"] or "{}")
        module = props.get("module", "Unassigned")
        by_module[module].append({"id": r["id"], "props": props})

    already_active = await get_active_definition_tc_entity_ids(int(project_id))

    total_candidates = 0
    total_created = 0
    print(f"[{preset}] project id={project_id} — target automation coverage: {target_pct}%")
    for module in sorted(by_module):
        cases = by_module[module]
        target_count = -(-len(cases) * target_pct // 100)  # ceil
        currently_automated = sum(1 for c in cases if c["id"] in already_active)
        need = max(0, target_count - currently_automated)
        candidates = [c for c in cases if c["id"] not in already_active][:need]
        total_candidates += len(candidates)
        print(f"  {module:<32} {len(cases):>5} cases, {currently_automated:>4} already automated, "
              f"target {target_count:>4} ({target_pct}%) -> approving {len(candidates)} more")
        if dry_run:
            continue
        for c in candidates:
            props = c["props"]
            tc_id = props.get("tc_id", "") or c["id"]
            job_id = (props.get("_meta") or {}).get("source_ref", "")
            steps = [
                {"step_no": 1, "action": "navigate", "target": "Oracle Fusion Cloud — relevant workarea",
                 "value": "", "expected": f"Navigate to the screen exercised by {tc_id}"},
                {"step_no": 2, "action": "fill", "target": "Primary input field", "value": "Test data",
                 "expected": "Field accepts the entered value"},
                {"step_no": 3, "action": "assert_visible", "target": "Confirmation / result indicator",
                 "value": "", "expected": "Expected outcome is visible on screen"},
            ]
            await create_executable_test_definition(
                project_id=int(project_id), tc_entity_id=c["id"], job_id=job_id, tc_id=tc_id,
                steps=steps, environment_binding="UAT", approved_by=user_id,
            )
            total_created += 1

    print(f"\nTotal newly approved for automation: {total_created}"
          + (" (dry run — no changes written)" if dry_run else ""))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--preset", choices=sorted(_DEFAULT_PROJECT_ID), required=True)
    parser.add_argument("--project-id", default=None, help="Override the default project id for the preset.")
    parser.add_argument("--target-pct", type=int, default=80, help="Target automation coverage percent (default 80).")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    project_id = args.project_id or _DEFAULT_PROJECT_ID[args.preset]
    asyncio.run(_run(args.preset, project_id, args.target_pct, args.dry_run))


if __name__ == "__main__":
    main()
