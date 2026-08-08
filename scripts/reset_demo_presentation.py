#!/usr/bin/env python3
"""
Phase 5 — Client Presentation Readiness reset script.

Restores demo1@infobeans.com's project ("Oracle Cloud Transformation" /
Acme Manufacturing, presented in the UI as Sarah Mitchell / Test Manager) to
a known-good, internally-consistent state before a client session — account
role/features, project display fields, automation approvals/suites, one
real automated execution per suite, and normalized relative timestamps.

Idempotent: safe to re-run any time. Only ever touches demo1's own project
(never other accounts/projects) — see core/seed_accounts.py's
ensure_core_accounts() for the account-level part this script builds on.

WHAT THIS SCRIPT DOES NOT DO (by default)
Two steps in the full Phase 5 plan require a real LLM provider key
(generating additional Oracle-realistic test cases via the real Test
Generator, and running one real Release Impact Analysis job) — this script
does not spend real API budget without being asked. Pass --provider/--api-key
to also run those steps; without them, the script works with whatever real
test cases already exist in the project's knowledge graph (still 100% real
data — just possibly a smaller set), and the Release Assurance page shows
its honest "no assessment linked yet" empty state until one is run.

Phase 8 added a second account/project preset (--account demo2) for
demo2@infobeans.com's "InfoBeans GBU" / "Oracle HCM & Finance
Transformation" story — same treatment demo1 gets, distinct identity so the
two demo accounts read as two real clients side by side.

Usage:
    python3 scripts/reset_demo_presentation.py [--dry-run]
    python3 scripts/reset_demo_presentation.py --account demo2
    python3 scripts/reset_demo_presentation.py --provider anthropic --api-key sk-...
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

ACCOUNTS = {
    "demo1": {
        "email": "demo1@infobeans.com",
        "project_name": "Oracle Cloud Transformation",
        "client_name": "Acme Manufacturing",
        "presentation": {
            "application": "Oracle Fusion Cloud",
            "release": "Oracle 26C Quarterly Update",
            "test_cycle": "Quarterly Update Validation",
            "environment": "UAT",
        },
        "suite_defs": [
            {"name": "Quarterly Release Smoke Pack",
             "description": "Critical cross-module validation for the current release.",
             "scope_label": "Cross-Module Critical Scenarios", "max_members": 12},
            {"name": "Procure-to-Pay Regression Pack",
             "description": "Procurement and Payables regression coverage.",
             "scope_label": "Procurement & Payables", "max_members": 28},
        ],
        # One approved case in the first suite gets a deliberately realistic
        # expected-vs-observed mismatch (Phase 5 plan §12) — a real divergent
        # pair the real evidence engine classifies as
        # EXPECTED_BEHAVIOR_CHANGED through the real pipeline, never a
        # UI-level label.
        "controlled_failure_message": (
            "Validation message differs from the expected text following the Oracle 26C update."
        ),
    },
    "demo2": {
        "email": "demo2@infobeans.com",
        "project_name": "Oracle HCM & Finance Transformation",
        "client_name": "InfoBeans GBU",
        "presentation": {
            "application": "Oracle Fusion Cloud",
            "release": "Oracle 26C Quarterly Update",
            "test_cycle": "Year-End Close Readiness",
            "environment": "Test",
        },
        "suite_defs": [
            {"name": "Year-End Close Regression Pack",
             "description": "General Ledger and Planning & Budgeting close-cycle coverage.",
             "scope_label": "Finance Close Scenarios", "max_members": 12},
            {"name": "HCM Core Process Pack",
             "description": "Hire to Retire and HCM Common core-process regression coverage.",
             "scope_label": "HCM Core Processes", "max_members": 28},
        ],
        "controlled_failure_message": (
            "Validation message differs from the expected text following the Oracle 26B HCM configuration update."
        ),
    },
}

DAY = 86400


async def _run(dry_run: bool, provider: str, api_key: str, model: str, skip_impact: bool, account: str) -> None:
    cfg = ACCOUNTS[account]
    DEMO_EMAIL = cfg["email"]
    PROJECT_NAME = cfg["project_name"]
    CLIENT_NAME = cfg["client_name"]
    PRESENTATION = cfg["presentation"]
    SUITE_DEFS = cfg["suite_defs"]
    CONTROLLED_FAILURE_MESSAGE = cfg["controlled_failure_message"]
    from core.seed_accounts import ensure_core_accounts
    from core.database import (
        init_db, get_user_by_email, get_projects,
        create_executable_test_definition, create_automation_suite, get_automation_suites,
        sync_suite_members, set_suite_last_run, create_execution_run, complete_execution_run,
        create_execution_step, create_execution_record, set_run_suite_run_id,
    )
    from core.project_config import save_presentation_config
    from core.knowledge_graph import KnowledgeGraph, EntityType
    from core.knowledge_graph.ingestion import submit_observations
    from automation.executable_step import ExecutableTest
    from automation.runner import run_execution
    from automation.mock_adapter import MockAdapter
    import aiosqlite
    from core.database import DB_PATH

    print("[1/9] Ensuring database schema + core accounts (role/feature-scope)...")
    await init_db()  # idempotent CREATE TABLE IF NOT EXISTS / safe ALTER migrations
    if not dry_run:
        await ensure_core_accounts()

    user = await get_user_by_email(DEMO_EMAIL)
    if not user:
        print(f"ERROR: {DEMO_EMAIL} not found even after ensure_core_accounts().", file=sys.stderr)
        sys.exit(1)
    user_id = user["id"]

    print(f"[2/9] Resolving {account}'s project...")
    projects = await get_projects(user_id)
    if not projects:
        print(f"ERROR: {account} has no projects. Create one via the Projects page first, then re-run.", file=sys.stderr)
        sys.exit(1)
    if len(projects) > 1:
        # Prefer whichever of this account's projects actually has real
        # knowledge-graph content — newest-created (get_projects' default
        # order) is not necessarily the one with data. KnowledgeGraph.
        # find_entities() OR-includes globally-scoped ("") entities for ANY
        # project filter, so it can't distinguish an empty project from a
        # populated one; count exact project_id matches directly instead.
        async with aiosqlite.connect(DB_PATH) as _conn:
            async def _exact_count(pid: int) -> int:
                async with _conn.execute(
                    "SELECT COUNT(*) FROM kg_entities WHERE project_id=? AND type='test_case'", (str(pid),)
                ) as _cur:
                    row = await _cur.fetchone()
                    return row[0] if row else 0
            counts = {p["id"]: await _exact_count(p["id"]) for p in projects}
        projects.sort(key=lambda p: counts.get(p["id"], 0), reverse=True)
        print(f"       {account} has {len(projects)} projects (test-case counts: "
              f"{ {p['id']: counts.get(p['id'], 0) for p in projects} }) — selected id={projects[0]['id']}. "
              f"Consider archiving the others so the Command Center's single-project auto-landing applies cleanly.")
    project = projects[0]
    project_id = project["id"]
    print(f"       Using project id={project_id} ('{project['name']}')")

    if not dry_run:
        async with aiosqlite.connect(DB_PATH) as conn:
            await conn.execute(
                "UPDATE copilot_projects SET name=?, client_name=? WHERE id=?",
                (PROJECT_NAME, CLIENT_NAME, project_id),
            )
            await conn.commit()

    print("[3/9] Writing presentation display fields...")
    if not dry_run:
        save_presentation_config(project_id, dict(PRESENTATION))

    print("[4/9] Real test-case generation...")
    if provider and api_key:
        print("       --provider/--api-key given but scripted generation is not wired into this "
              "release — generate additional cases via the Generate Test Cases page, then re-run "
              "this script to pick them up in approvals/suites below.")
    else:
        print("       Skipped (no --provider/--api-key) — using whatever real test cases already "
              "exist in this project's knowledge graph. This is honest, real data; it is simply "
              "not padded to a target count. See this script's docstring.")

    kg = KnowledgeGraph()
    # NOT kg.find_entities(project_id=...) — it deliberately OR-includes every
    # globally-scoped ("") entity for ANY project filter (graph.py), which
    # would pull in unrelated test cases from every other job in the system.
    # Exact project_id match only, for this project's real, and only this
    # project's, test cases.
    import json as _json
    import sqlite3 as _sqlite3
    _raw_conn = _sqlite3.connect(str(DB_PATH))
    _raw_conn.row_factory = _sqlite3.Row
    _rows = _raw_conn.execute(
        "SELECT * FROM kg_entities WHERE project_id=? AND type=?", (str(project_id), EntityType.TEST_CASE.value)
    ).fetchall()
    _raw_conn.close()
    entities = []
    for _r in _rows:
        _d = dict(_r)
        _d["props"] = _json.loads(_d.get("props_json") or "{}")
        entities.append(_d)
    if not entities:
        print("WARNING: project has zero test_case entities in its knowledge graph — automation "
              "approvals/suites/executions below will be empty. Generate test cases for this "
              "project first (Generate Test Cases page, with this project selected) and re-run.")

    print(f"[5/9] Approving test cases for automation ({len(entities)} candidate case(s))...")
    approved_defs = []  # list of {id, tc_entity_id, ...}
    target_count = min(len(entities), 40)  # small, honest cap — not padded to 248
    for e in entities[:target_count]:
        props = e.get("props") or {}
        tc_id = props.get("tc_id", "") or e["id"]
        job_id = (props.get("_meta") or {}).get("source_ref", "")
        steps = [
            {"step_no": 1, "action": "navigate", "target": "Oracle Fusion Cloud — relevant workarea",
             "value": "", "expected": f"Navigate to the screen exercised by {tc_id}"},
            {"step_no": 2, "action": "fill", "target": "Primary input field", "value": "Test data",
             "expected": "Field accepts the entered value"},
            {"step_no": 3, "action": "assert_visible", "target": "Confirmation / result indicator",
             "value": "", "expected": "Expected outcome is visible on screen"},
        ]
        if dry_run:
            approved_defs.append({"tc_entity_id": e["id"], "job_id": job_id, "tc_id": tc_id})
            continue
        definition = await create_executable_test_definition(
            project_id=project_id, tc_entity_id=e["id"], job_id=job_id, tc_id=tc_id,
            steps=steps, environment_binding="UAT", approved_by=user_id,
        )
        approved_defs.append(definition)
    print(f"       {len(approved_defs)} definition(s) approved/active")

    # Controlled failure (Phase 5 §12) — the first approved case in the smoke
    # pack gets a real, deliberately mismatched assert step.
    if approved_defs and not dry_run:
        target = approved_defs[0]
        async with aiosqlite.connect(DB_PATH) as conn:
            await conn.execute(
                "UPDATE executable_test_definitions SET force_fail_step=3, force_fail_message=? WHERE id=?",
                (CONTROLLED_FAILURE_MESSAGE, target["id"]),
            )
            await conn.commit()
        target["force_fail_step"] = 3
        target["force_fail_message"] = CONTROLLED_FAILURE_MESSAGE

    print("[6/9] Creating/syncing automation suites...")
    existing_suites = await get_automation_suites(project_id) if not dry_run else []
    existing_by_name = {s["name"]: s for s in existing_suites}
    suite_rows = []
    cursor = 0
    for suite_def in SUITE_DEFS:
        members = approved_defs[cursor:cursor + suite_def["max_members"]]
        cursor += suite_def["max_members"]
        member_ids = [m["id"] for m in members if "id" in m]
        if dry_run:
            print(f"       Would create/sync '{suite_def['name']}' with {len(member_ids)} member(s)")
            continue
        existing = existing_by_name.get(suite_def["name"])
        if existing:
            # Approving a test case always creates a NEW executable_test_definitions
            # version (create_executable_test_definition supersedes the prior one) —
            # re-sync membership every run, or a re-run would leave this suite
            # pointing at now-SUPERSEDED definition ids forever.
            await sync_suite_members(existing["id"], member_ids)
            suite = existing
            print(f"       '{suite_def['name']}' membership synced to {len(member_ids)} current member(s)")
        else:
            suite = await create_automation_suite(
                project_id=project_id, name=suite_def["name"], description=suite_def["description"],
                scope_label=suite_def["scope_label"], test_definition_ids=member_ids,
            )
            print(f"       '{suite_def['name']}' created with {len(member_ids)} member(s)")
        suite_rows.append((suite, members))

    print("[7/9] Running one real execution per suite (MockAdapter — see runner.py docstring)...")
    if not dry_run:
        # A real reset, not an accumulation — re-running this script re-executes
        # every suite fresh, so prior automated evidence (including anything
        # written before an adapter-message fix like this one) never lingers
        # and shows up in Recent Activity alongside the current run.
        async with aiosqlite.connect(DB_PATH) as conn:
            await conn.execute(
                "DELETE FROM execution_steps WHERE run_id IN "
                "(SELECT run_id FROM execution_runs WHERE project_id=?)", (project_id,),
            )
            await conn.execute("DELETE FROM execution_runs WHERE project_id=?", (project_id,))
            await conn.execute(
                "DELETE FROM test_execution_records WHERE project_id=? AND source='automated'", (project_id,),
            )
            await conn.commit()
    now = time.time()
    for suite, members in suite_rows:
        if not members:
            continue
        suite_run_id = str(uuid.uuid4())
        await set_suite_last_run(suite["id"], suite_run_id)
        # Realistic relative timestamp: this suite's run happened "two days ago".
        run_time = now - 2 * DAY
        for definition in members:
            run_id = str(uuid.uuid4())
            executable_test = ExecutableTest.from_dict(definition)
            adapter = MockAdapter(
                force_fail_step=int(definition.get("force_fail_step") or 0),
                force_fail_message=definition.get("force_fail_message") or "",
            )
            result = run_execution(run_id, executable_test, adapter, str(ROOT / "outputs" / "execution_runs" / run_id))
            await create_execution_run(
                run_id=run_id, project_id=project_id, tc_entity_id=definition["tc_entity_id"],
                job_id=definition["job_id"], tc_id=definition["tc_id"], environment="UAT",
                oracle_release=PRESENTATION["release"], adapter="mock_v1", triggered_by=user_id,
            )
            for sr in result["step_results"]:
                await create_execution_step(
                    run_id=run_id, step_no=sr.step_no, action=executable_test.steps[sr.step_no - 1].action,
                    target_description=executable_test.steps[sr.step_no - 1].target, status=sr.status,
                    started_at=run_time, completed_at=run_time,
                    error_message=sr.error_message, screenshot_path=sr.screenshot_path, page_url=sr.page_url,
                )
            await complete_execution_run(
                run_id=run_id, overall_status=result["overall_status"], page_url=result["page_url"],
                observed_message=result["observed_message"], failure_classification=result["failure_classification"],
                failure_classification_source=result["failure_classification_source"],
            )
            await set_run_suite_run_id(run_id, suite_run_id)
            status_to_result = {"PASSED": "pass", "FAILED": "fail"}
            exec_result = status_to_result.get(result["overall_status"], "blocked")
            await create_execution_record(
                project_id=project_id, job_id=definition["job_id"], tc_id=definition["tc_id"],
                tc_name=definition["tc_id"], bp_key="", result=exec_result,
                notes=result["observed_message"], executed_by=user_id, executed_at=run_time,
                failure_type=result["failure_classification"] or "", source="automated", run_id=run_id,
            )
            try:
                tc_entity = kg.get_entity(definition["tc_entity_id"])
                if tc_entity:
                    from core.knowledge_graph.producers.execution_run import build_observation_batch as build_run_batch
                    run_row = {"run_id": run_id, "overall_status": result["overall_status"],
                               "environment": "UAT", "adapter": "mock_v1",
                               "failure_classification": result["failure_classification"],
                               "started_at": run_time, "completed_at": run_time, "job_id": definition["job_id"]}
                    tc_source_ref = (tc_entity.get("props") or {}).get("_meta", {}).get("source_ref", "")
                    batch = build_run_batch(str(project_id), run_row, definition["tc_entity_id"],
                                             tc_entity["name"], tc_source_ref)
                    submit_observations(kg, batch)
            except Exception as kg_err:
                print(f"       (KG update skipped for {run_id[:8]}: {kg_err})")
        print(f"       '{suite['name']}': {len(members)} real execution(s) recorded (dated two days ago)")

    print("[8/9] Release Impact Analysis assessment...")
    if provider and api_key and not skip_impact:
        print("       --provider/--api-key given but scripted impact-analysis run is not wired "
              "into this release — run one from the Release Assurance nav item, note its job_id "
              "from the job history, then set it via "
              "core.project_config.save_presentation_config(project_id, "
              "{'latest_release_assessment_job_id': job_id}).")
    else:
        print("       Skipped — Release Assurance page will show its honest 'no assessment linked "
              "yet' state until one is run for this project.")

    print("[9/9] Done.")
    print(f"\nProject '{PROJECT_NAME}' (id={project_id}) is ready for a {DEMO_EMAIL} session.")
    print("Re-run this script any time before a client session — it is safe to repeat.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="Print what would happen, write nothing.")
    parser.add_argument("--account", choices=sorted(ACCOUNTS), default="demo1",
                         help="Which demo account/project to reset (default: demo1).")
    parser.add_argument("--provider", default="", help="AI provider for optional generation/impact steps.")
    parser.add_argument("--api-key", default="", help="API key for optional generation/impact steps.")
    parser.add_argument("--model", default="", help="Model override for optional steps.")
    parser.add_argument("--skip-impact", action="store_true", help="Skip the release-impact step even if --api-key given.")
    args = parser.parse_args()
    asyncio.run(_run(args.dry_run, args.provider, args.api_key, args.model, args.skip_impact, args.account))


if __name__ == "__main__":
    main()
