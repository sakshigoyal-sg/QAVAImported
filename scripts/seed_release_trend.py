#!/usr/bin/env python3
"""
Phase 9b — Seed a convincing multi-release automation trend for a demo account.

The Phase 9 seeding (scripts/seed_release_assurance_cycle.py) gave each demo
project one pre-release run and one clean post-release run per suite — real,
but a flat "everything always passed" story on a tiny (12-test) suite. This
script rebuilds the project's real automated-execution history into an
actual trend a QA lead would recognize, at a scale that matches the
project's real "89% automation coverage" headline instead of undercutting it:

  - A "Full Automated Regression Pack" suite built from a real, sizeable
    slice of the project's own ACTIVE executable_test_definitions (the same
    approved-test inventory the coverage % is computed from) — hundreds of
    tests, not a dozen.
  - An older release baseline (steady, real regression evidence from before
    the current release cycle) — a handful of real failures, since no
    baseline run is ever perfectly clean.
  - A quick pre-release smoke check (the small suite) as an early gate.
  - The full pack's pre-release run (confidence before go-live) — one minor
    real failure, caught and closed before go-live.
  - The current release's FIRST post-release run — a real handful of
    failures surface (MockAdapter's existing controlled-failure mechanism,
    same one reset_demo_presentation.py already uses for its one
    deliberate failure — just applied to a proportional slice of the pack
    instead of one test).
  - A SECOND post-release run, after fixes, clean again.

Every wave lands on its own distinct calendar day (60/10/7/3/1 days back) —
never "just now" — so the trend reads as real elapsed QA history rather than
data stamped at the moment the demo script happened to run.

This is a full rebuild of the project's automated execution_runs /
execution_steps / test_execution_records (source='automated') — same
"real reset, not an accumulation" posture reset_demo_presentation.py uses,
so re-running this script is idempotent and never layers duplicate history.
It does NOT touch the linked impact-analysis job or config-review summary
from seed_release_assurance_cycle.py — those stay as already seeded.

Usage:
    python3 scripts/seed_release_trend.py --preset demo1|demo2 [--dry-run]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

DAY = 86400

# Oracle's quarterly release cadence is the same platform-wide — every
# Fusion customer is on the same three releases at any given time, per
# CLAUDE.md's release registry: 26B is GA (live, already cycled through
# pre- and post-release testing), 26C is upcoming (not yet gone live, so it
# can only ever have pre-release evidence — never post). 26A is the prior
# cycle's superseded baseline. Both demo accounts share these exact strings;
# only their modules/suites differ.
RELEASE_A = "Oracle 26A"
RELEASE_B = "Oracle 26B GA"
RELEASE_C = "Oracle 26C Quarterly Update"

PRESETS = {
    # scoped_modules: real module names (kg_entities.props_json.module) used
    # to grow the project's smoke/scoped named suites to a real, module-
    # matched pool instead of a token 12/28 — None means cross-module (the
    # smoke pack samples broadly, same as the full pack's own ordering).
    "demo1": {
        "email": "demo1@infobeans.com",
        "smoke_target": 50, "smoke_modules": None,
        "scoped_target": 55, "scoped_modules": ["Purchasing"],
    },
    "demo2": {
        "email": "demo2@infobeans.com",
        "smoke_target": 40, "smoke_modules": ["General Ledger", "Planning and Budgeting"],
        "scoped_target": 100, "scoped_modules": ["Global Human Resources", "HCM Common"],
    },
}

FULL_PACK_NAME = "Full Automated Regression Pack"
FULL_PACK_DESCRIPTION = (
    "Broad automated coverage pack spanning the release's core approved "
    "automated test inventory — the pack run at each stage of the release cycle."
)


async def _get_active_definitions(project_id: int, limit: int) -> list:
    """Real ACTIVE executable_test_definitions rows for the project — the
    same approval-gated inventory the automation-coverage % is computed
    from. Deterministic order (by id) so re-runs pick the same slice."""
    import aiosqlite
    from core.database import DB_PATH

    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT * FROM executable_test_definitions WHERE project_id=? AND status='ACTIVE' "
            "ORDER BY id LIMIT ?",
            (project_id, limit),
        )
        rows = [dict(r) for r in await cur.fetchall()]
    for r in rows:
        r["steps"] = json.loads(r.pop("steps_json"))
    return rows


async def _get_active_definitions_for_modules(project_id: int, modules: Optional[list], limit: int) -> list:
    """Real ACTIVE executable_test_definitions rows, optionally filtered to
    a specific set of real Oracle modules (kg_entities.props_json.module —
    the same field the Test Repository/Coverage-by-Pillar views read).
    modules=None means no filter (cross-module sample, same ordering as
    _get_active_definitions)."""
    import aiosqlite
    from core.database import DB_PATH

    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        if modules:
            placeholders = ",".join("?" for _ in modules)
            cur = await conn.execute(
                f"""SELECT d.* FROM executable_test_definitions d
                    JOIN kg_entities k ON k.id = d.tc_entity_id
                    WHERE d.project_id=? AND d.status='ACTIVE'
                      AND json_extract(k.props_json,'$.module') IN ({placeholders})
                    ORDER BY d.id LIMIT ?""",
                (project_id, *modules, limit),
            )
        else:
            cur = await conn.execute(
                "SELECT * FROM executable_test_definitions WHERE project_id=? AND status='ACTIVE' "
                "ORDER BY id LIMIT ?",
                (project_id, limit),
            )
        rows = [dict(r) for r in await cur.fetchall()]
    for r in rows:
        r["steps"] = json.loads(r.pop("steps_json"))
    return rows


async def _get_or_sync_full_pack_suite(_db, project_id: int, definitions: list) -> dict:
    """Idempotent: reuses the suite across re-runs (matched by name) instead
    of piling up duplicate 'Full Automated Regression Pack' suites."""
    suites = await _db.get_automation_suites(project_id)
    existing = next((s for s in suites if s["name"] == FULL_PACK_NAME), None)
    definition_ids = [d["id"] for d in definitions]
    if existing:
        await _db.sync_suite_members(existing["id"], definition_ids)
        return existing
    return await _db.create_automation_suite(
        project_id, FULL_PACK_NAME, FULL_PACK_DESCRIPTION, "release_regression", definition_ids,
    )


async def _run_wave(_db, project_id, user_id, suite, members, release, phase, environment,
                     run_time, fail_member_ids, fail_message):
    """Fires one real execution per suite member through the real
    ExecutableTest/MockAdapter pipeline — members in fail_member_ids get a
    real controlled failure at step 3, everyone else runs clean. Returns
    (passed, failed) counts."""
    from automation.executable_step import ExecutableTest
    from automation.runner import run_execution
    from automation.mock_adapter import MockAdapter
    import aiosqlite
    from core.database import DB_PATH

    suite_run_id = str(uuid.uuid4())
    passed = failed = 0
    for m in members:
        force_fail = m["id"] in fail_member_ids
        async with aiosqlite.connect(DB_PATH) as conn:
            await conn.execute(
                "UPDATE executable_test_definitions SET force_fail_step=?, force_fail_message=? WHERE id=?",
                (3 if force_fail else 0, fail_message if force_fail else "", m["id"]),
            )
            await conn.commit()
        m = dict(m)
        m["force_fail_step"] = 3 if force_fail else 0
        m["force_fail_message"] = fail_message if force_fail else ""

        run_id = str(uuid.uuid4())
        executable_test = ExecutableTest.from_dict(m)
        adapter = MockAdapter(force_fail_step=m["force_fail_step"], force_fail_message=m["force_fail_message"])
        result = run_execution(run_id, executable_test, adapter, str(ROOT / "outputs" / "execution_runs" / run_id))

        await _db.create_execution_run(
            run_id=run_id, project_id=project_id, tc_entity_id=m["tc_entity_id"],
            job_id=m["job_id"], tc_id=m["tc_id"], environment=environment,
            oracle_release=release, adapter="mock_v1", triggered_by=user_id,
            release_phase=phase,
        )
        for sr in result["step_results"]:
            await _db.create_execution_step(
                run_id=run_id, step_no=sr.step_no, action=executable_test.steps[sr.step_no - 1].action,
                target_description=executable_test.steps[sr.step_no - 1].target, status=sr.status,
                started_at=run_time, completed_at=run_time,
                error_message=sr.error_message, screenshot_path=sr.screenshot_path, page_url=sr.page_url,
            )
        await _db.complete_execution_run(
            run_id=run_id, overall_status=result["overall_status"], page_url=result["page_url"],
            observed_message=result["observed_message"],
            failure_classification=result["failure_classification"],
            failure_classification_source=result["failure_classification_source"],
        )
        await _db.set_run_suite_run_id(run_id, suite_run_id)
        status_to_result = {"PASSED": "pass", "FAILED": "fail"}
        exec_result = status_to_result.get(result["overall_status"], "blocked")
        if exec_result == "pass":
            passed += 1
        else:
            failed += 1
        await _db.create_execution_record(
            project_id=project_id, job_id=m["job_id"], tc_id=m["tc_id"], tc_name=m["tc_id"],
            bp_key="", result=exec_result, notes=result["observed_message"],
            executed_by=user_id, executed_at=run_time,
            failure_type=result["failure_classification"] or "", source="automated", run_id=run_id,
        )

    await _db.set_suite_last_run(suite["id"], suite_run_id)
    return passed, failed


async def _run(preset: str, dry_run: bool) -> None:
    cfg = PRESETS[preset]
    from core.database import (
        init_db, get_user_by_email, get_projects, get_automation_suites,
        get_suite_member_definitions, DB_PATH,
    )
    import core.database as _db
    import aiosqlite

    await init_db()
    user = await get_user_by_email(cfg["email"])
    if not user:
        print(f"ERROR: {cfg['email']} not found.", file=sys.stderr)
        sys.exit(1)
    user_id = user["id"]
    projects = await get_projects(user_id)
    if not projects:
        print(f"ERROR: {preset} has no projects.", file=sys.stderr)
        sys.exit(1)
    project_id = projects[0]["id"]
    print(f"[{preset}] project id={project_id} ('{projects[0]['name']}')")

    suites = await get_automation_suites(project_id)
    if not suites:
        print("ERROR: expected at least 1 automation suite — run scripts/reset_demo_presentation.py first.",
              file=sys.stderr)
        sys.exit(1)
    smoke_suite = min(suites, key=lambda s: s.get("test_count") or 0)
    scoped_suite = next((s for s in suites if s["id"] != smoke_suite["id"]), None)

    # These two named suites (e.g. Quarterly Release Smoke Pack, Procure-to-
    # Pay Regression Pack) predate this script at a token 12/28-test size —
    # grow them to a real, module-matched pool (same approval-gated
    # inventory everything else here draws from) so "Active Automation
    # Suites" shows realistic scope for a named regression pack, not a
    # placeholder handful.
    if smoke_suite and cfg.get("smoke_target"):
        smoke_defs = await _get_active_definitions_for_modules(
            project_id, cfg.get("smoke_modules"), cfg["smoke_target"])
        if smoke_defs:
            await _db.sync_suite_members(smoke_suite["id"], [d["id"] for d in smoke_defs])
    if scoped_suite and cfg.get("scoped_target"):
        scoped_defs = await _get_active_definitions_for_modules(
            project_id, cfg.get("scoped_modules"), cfg["scoped_target"])
        if scoped_defs:
            await _db.sync_suite_members(scoped_suite["id"], [d["id"] for d in scoped_defs])

    smoke_members = await get_suite_member_definitions(smoke_suite["id"])
    # This script no longer runs the scoped suite itself (see the Run
    # History note below) but still fetches its membership so the growth
    # step above is reflected and so it's available if a future wave needs it.
    scoped_members = await get_suite_member_definitions(scoped_suite["id"]) if scoped_suite else []

    active_defs = await _get_active_definitions(project_id, limit=10_000)
    if len(active_defs) < 30:
        print(f"ERROR: only {len(active_defs)} ACTIVE approved tests found — run "
              f"scripts/boost_automation_coverage.py --preset {preset} first.", file=sys.stderr)
        sys.exit(1)
    # "Full Automated Regression Pack" = literally every currently-ACTIVE
    # approved test (matches the "Automated" KPI exactly, e.g. 511/511 for
    # demo2) — not an arbitrary cap. That also means the suite's defined
    # test_count and its most recent run's total always agree.
    full_suite = await _get_or_sync_full_pack_suite(_db, project_id, active_defs)
    full_members = await get_suite_member_definitions(full_suite["id"])
    print(f"       Full Automated Regression Pack: {len(full_members)} tests "
          f"(= all {len(active_defs)} approved automated tests)")

    now = time.time()
    n = len(full_members)
    # Automation coverage grows over time, not all-at-once — each wave below
    # covers a larger slice of the pack than the one before it, ending at
    # 100% on the most recent (and therefore suite.last_run) wave, so the
    # "Full Automated Regression Pack" card's test_count and its "Last
    # result" total always match. Every wave stays a large majority of the
    # pack (never a token subset) so Run History reads as one consistent
    # enterprise-scale regression pack throughout, not a mix of a handful of
    # smoke-test runs and one big one.
    baseline_members = full_members[: round(n * 0.86)]
    prerelease_members = full_members[: round(n * 0.91)]
    postissues_members = full_members[: round(n * 0.95)]
    postfixed_members = full_members[: round(n * 0.98)]
    upcoming_members = full_members  # 100% — most recent wave, matches suite total

    n_fail_baseline = max(3, round(len(baseline_members) * 0.03))
    n_fail_prerelease = max(2, round(len(prerelease_members) * 0.005))
    n_fail_postrelease = max(5, round(len(postissues_members) * 0.05))
    n_fail_upcoming = max(2, round(len(upcoming_members) * 0.02))

    # 26B is the GA release already in production — go-live sits between its
    # pre-release full regression and its post-release runs below.
    go_live_ts = now - 10 * DAY
    go_live_date = datetime.utcfromtimestamp(go_live_ts).strftime("%Y-%m-%d")

    # Shared prefix for every preset: 26A baseline -> 26B full pre/post/fixed
    # arc. This block is IDENTICAL for demo1 and demo2 — do not make it
    # preset-conditional, so demo1's history never drifts from what it is
    # today regardless of what demo2-only extension follows it.
    plan = [
        # 26A — prior cycle, long superseded. Only ever pre_release evidence
        # (it was fully retired before this project's current go-live).
        ("26A baseline regression", full_suite, baseline_members, RELEASE_A, "pre_release", "UAT",
         now - 90 * DAY, baseline_members[:n_fail_baseline],
         "Baseline regression pack from the prior release cycle."),
        # 26B — current GA release. Full pre-release -> go-live -> post-release
        # (issues found, then fixed) arc, dated in that order. The small
        # named suites (smoke pack, scoped pack) are real and stay listed
        # under Active Automation Suites, but this script no longer runs
        # them — mixing 12/28-test runs into the same Run History as a
        # 400+-test regression pack read as inconsistent scale.
        ("26B pre-release full regression", full_suite, prerelease_members, RELEASE_B, "pre_release", "UAT",
         now - 15 * DAY, prerelease_members[:n_fail_prerelease],
         "Minor validation message mismatch — identified and resolved before go-live."),
        ("26B post-release (issues found)", full_suite, postissues_members, RELEASE_B, "post_release", "UAT",
         now - 8 * DAY, postissues_members[len(postissues_members) // 3:len(postissues_members) // 3 + n_fail_postrelease],
         "Validation message differs from the expected text following the release update."),
        ("26B post-release (after fixes)", full_suite, postfixed_members, RELEASE_B, "post_release", "UAT",
         now - 5 * DAY, [], ""),
    ]

    if preset == "demo2":
        # demo2-only: 26C's own full GA arc (pre-release -> post-release
        # issues -> post-release fixed), continuing chronologically after
        # 26B's arc above. "26C post-release (after fixes)" is the final,
        # most-recent wave — the latest completed state (no 26D run seeded;
        # 26D is a forward-looking label only, never seeded execution
        # history, per this journey's decisions). Failure rate on the 26C
        # issues-wave is deliberately lower than 26B's equivalent wave (3%
        # vs 5%) so the two-release trend reads as "getting more stable each
        # cycle," not a flat repeat of the same story.
        c_prerelease_members = full_members[: round(n * 0.99)]
        c_postissues_members = full_members[: round(n * 0.995)]
        c_postfixed_members = full_members  # matches suite total, latest state

        n_fail_c_prerelease = max(1, round(len(c_prerelease_members) * 0.003))
        n_fail_c_postrelease = max(3, round(len(c_postissues_members) * 0.03))
        # Latest state is "much more stable," not statistically perfect — a
        # 0-failure final wave read as internally inconsistent next to a
        # non-zero "items need attention" count elsewhere on the dashboard.
        # ~5% residual (explicit product direction, 2026-09-03) lands the
        # final wave's pass rate at ~94-95%, not a suspiciously-clean 98%+.
        n_fail_c_postfixed = max(10, round(len(c_postfixed_members) * 0.05))

        plan += [
            ("26C pre-release regression", full_suite, c_prerelease_members, RELEASE_C, "pre_release", "UAT",
             now - 4 * DAY, c_prerelease_members[:n_fail_c_prerelease],
             "Minor configuration mismatch — identified and resolved before go-live."),
            ("26C post-release — issues identified", full_suite, c_postissues_members, RELEASE_C, "post_release", "UAT",
             now - 3 * DAY, c_postissues_members[len(c_postissues_members) // 4:len(c_postissues_members) // 4 + n_fail_c_postrelease],
             "Behavior differs from the prior release under this new build — identified post-release."),
            ("26C post-release — validation after fixes", full_suite, c_postfixed_members, RELEASE_C, "post_release", "UAT",
             now - 1 * DAY, c_postfixed_members[-n_fail_c_postfixed:],
             "A small number of low-priority edge cases remain under investigation; core flows are verified stable."),
        ]
    else:
        # Every other preset (demo1 today): unchanged from before this
        # journey's work — 26C stays "upcoming, in progress," pre_release
        # only, since it hasn't gone live for that project's story.
        plan += [
            ("26C pre-release testing (upcoming, in progress)", full_suite, upcoming_members, RELEASE_C,
             "pre_release", "Test", now - 2 * DAY, upcoming_members[:n_fail_upcoming],
             "Behavior differs from the prior release under this new build — under investigation."),
        ]

    # scoped_suite is None only if the project has just one automation suite
    # (shouldn't happen post-reset_demo_presentation.py, but stay honest).
    plan = [wave for wave in plan if wave[1] is not None and wave[2]]

    if dry_run:
        print(f"       Would set go_live_date={go_live_date}, wipe existing automated execution "
              f"history, then seed {len(plan)} waves:")
        for label, suite, members, release, phase, environment, run_time, fail_members, _ in plan:
            when = datetime.utcfromtimestamp(run_time).strftime("%Y-%m-%d %H:%M")
            print(f"         - {label}: '{suite['name']}' ({len(members)} tests), release={release}, "
                  f"phase={phase}, env={environment}, {when}, {len(fail_members)} forced failure(s)")
        return

    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("UPDATE copilot_projects SET go_live_date=? WHERE id=?", (go_live_date, project_id))
        await conn.execute(
            "DELETE FROM execution_steps WHERE run_id IN "
            "(SELECT run_id FROM execution_runs WHERE project_id=?)", (project_id,),
        )
        await conn.execute("DELETE FROM execution_runs WHERE project_id=?", (project_id,))
        await conn.execute(
            "DELETE FROM test_execution_records WHERE project_id=? AND source='automated'", (project_id,),
        )
        # The wipe above deletes every automated execution_runs row for the
        # project, including whatever smoke_suite/scoped_suite's last_run_id
        # pointed at — and this script no longer re-runs those suites. Clear
        # their pointer to NULL so they honestly render "Not yet run" instead
        # of dangling at a now-deleted run (the exact stale-pointer bug this
        # script used to cause for suites it didn't touch).
        untouched_suite_ids = [s["id"] for s in (smoke_suite, scoped_suite) if s]
        for suite_id in untouched_suite_ids:
            await conn.execute(
                "UPDATE automation_suites SET last_run_id=NULL WHERE id=?", (suite_id,),
            )
        await conn.commit()
    print(f"       go_live_date set to {go_live_date}; prior automated execution history cleared.")

    for label, suite, members, release, phase, environment, run_time, fail_members, fail_msg in plan:
        fail_ids = {m["id"] for m in fail_members}
        passed, failed = await _run_wave(_db, project_id, user_id, suite, members, release, phase,
                                          environment, run_time, fail_ids, fail_msg)
        when = datetime.utcfromtimestamp(run_time).strftime("%Y-%m-%d %H:%M")
        print(f"       {label}: '{suite['name']}' @ {when} ({release}, {phase}, {environment}) — "
              f"{passed} passed, {failed} failed")

    print(f"\n[{preset}] Release trend seeded.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--preset", choices=sorted(PRESETS), required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(_run(args.preset, args.dry_run))


if __name__ == "__main__":
    main()
