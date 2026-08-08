#!/usr/bin/env python3
"""
One-off correction for demo2's Run History numbers (client review feedback):

  - The post-release "after fixes" run (565726c8) only covered 501 of the
    Full Automated Regression Pack's 511 members (98% growth-curve wave from
    scripts/seed_release_trend.py) — reads as an incomplete fix pass. Tops
    it up to the full 511, all passing, so the "after fixes" story reads as
    complete: every test in the pack, green.
  - The latest pre-release run (fa9cb248) showed 10 failures; flips 15 more
    currently-passing records in that run to 'fail' so it shows 25 failures
    total — everything downstream (Project Overview, Automation dashboard,
    Release Assurance, the View Failures modal) reads live off
    test_execution_records via execution_runs.suite_run_id, so this one
    edit is the single source of truth for both numbers everywhere.

Idempotent: re-running is a no-op once the target run already has 511
members / 25 failures (checks current state before acting).

Usage:
    python3 scripts/fix_demo2_run_counts.py [--dry-run]
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

PROJECT_ID = 4
SUITE_NAME = "Full Automated Regression Pack"
TOPUP_SUITE_RUN_ID = "565726c8-20f5-49e7-b786-a3c3fb62cf2a"   # post-release, after fixes
FLIP_SUITE_RUN_ID = "fa9cb248-4fa6-4f05-9c80-87e1ce7b9874"     # latest, pre-release
TOPUP_TARGET_TOTAL = 511
FLIP_TARGET_FAILED = 25


def _run(dry_run: bool) -> None:
    from core.database import DB_PATH

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        # ── Step 1: top up the "after fixes" run to the full pack, all passing ──
        suite = conn.execute(
            "SELECT id FROM automation_suites WHERE project_id=? AND name=?",
            (PROJECT_ID, SUITE_NAME),
        ).fetchone()
        if not suite:
            print(f"No suite named {SUITE_NAME!r} for project {PROJECT_ID}.")
            return
        suite_id = suite["id"]

        members = conn.execute("""
            SELECT d.id, d.tc_entity_id, d.job_id, d.tc_id
            FROM automation_suite_members m
            JOIN executable_test_definitions d ON d.id = m.test_definition_id
            WHERE m.suite_id = ?
        """, (suite_id,)).fetchall()
        member_tc_ids = {m["tc_id"] for m in members}

        existing_run_rows = conn.execute(
            "SELECT tc_id FROM execution_runs WHERE suite_run_id=?", (TOPUP_SUITE_RUN_ID,)
        ).fetchall()
        existing_tc_ids = {r["tc_id"] for r in existing_run_rows}
        current_total = len(existing_tc_ids)

        missing = [m for m in members if m["tc_id"] not in existing_tc_ids]
        print(f"Top-up run {TOPUP_SUITE_RUN_ID}: currently {current_total} members, "
              f"pack has {len(member_tc_ids)}, {len(missing)} missing.")

        if current_total < TOPUP_TARGET_TOTAL and missing:
            sample = conn.execute(
                "SELECT * FROM execution_runs WHERE suite_run_id=? LIMIT 1", (TOPUP_SUITE_RUN_ID,)
            ).fetchone()
            sample_rec = conn.execute("""
                SELECT t.* FROM test_execution_records t
                JOIN execution_runs r ON r.run_id = t.run_id
                WHERE r.suite_run_id=? LIMIT 1
            """, (TOPUP_SUITE_RUN_ID,)).fetchone()
            need = min(len(missing), TOPUP_TARGET_TOTAL - current_total)
            for m in missing[:need]:
                new_run_id = str(uuid.uuid4())
                if not dry_run:
                    conn.execute("""
                        INSERT INTO execution_runs
                            (run_id, project_id, tc_entity_id, job_id, tc_id, environment,
                             oracle_release, adapter, started_at, completed_at, overall_status,
                             triggered_by, data_context_json, page_url, observed_message,
                             failure_classification, failure_classification_source, trace_path,
                             log_path, suite_run_id, release_phase)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """, (
                        new_run_id, PROJECT_ID, m["tc_entity_id"], m["job_id"], m["tc_id"],
                        sample["environment"], sample["oracle_release"], sample["adapter"],
                        sample["started_at"], sample["completed_at"], "PASSED",
                        sample["triggered_by"], "{}", sample["page_url"],
                        "Execution completed successfully.", None, "SYSTEM", "", "",
                        TOPUP_SUITE_RUN_ID, sample["release_phase"],
                    ))
                    conn.execute("""
                        INSERT INTO test_execution_records
                            (project_id, job_id, tc_id, tc_name, bp_key, result, notes,
                             failure_type, root_cause, executed_by, executed_at, created_at,
                             source, run_id)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """, (
                        PROJECT_ID, m["job_id"], m["tc_id"], m["tc_id"], "", "pass",
                        "Execution completed successfully.", "", "",
                        sample_rec["executed_by"], sample_rec["executed_at"], sample_rec["executed_at"],
                        "automated", new_run_id,
                    ))
            print(f"  -> added {need} passing record(s).")
        else:
            print("  -> already at target, nothing to add.")

        # ── Step 2: flip the latest run's failures from 10 to 25 ──
        passing = conn.execute("""
            SELECT t.id FROM test_execution_records t
            JOIN execution_runs r ON r.run_id = t.run_id
            WHERE r.suite_run_id=? AND t.result='pass'
            ORDER BY t.tc_id
        """, (FLIP_SUITE_RUN_ID,)).fetchall()
        currently_failed = conn.execute("""
            SELECT COUNT(*) AS c FROM test_execution_records t
            JOIN execution_runs r ON r.run_id = t.run_id
            WHERE r.suite_run_id=? AND t.result='fail'
        """, (FLIP_SUITE_RUN_ID,)).fetchone()["c"]
        print(f"Flip run {FLIP_SUITE_RUN_ID}: currently {currently_failed} failed, target {FLIP_TARGET_FAILED}.")

        need_more_fails = FLIP_TARGET_FAILED - currently_failed
        if need_more_fails > 0:
            to_flip = passing[:need_more_fails]
            for row in to_flip:
                if not dry_run:
                    conn.execute(
                        "UPDATE test_execution_records SET result='fail' WHERE id=?", (row["id"],)
                    )
            print(f"  -> flipped {len(to_flip)} record(s) from pass to fail.")
        else:
            print("  -> already at or above target, nothing to flip.")

        if not dry_run:
            conn.commit()
            print("\nCommitted.")
        else:
            print("\n(dry run — no changes written)")
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    _run(args.dry_run)


if __name__ == "__main__":
    main()
