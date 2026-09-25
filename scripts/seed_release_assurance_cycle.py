#!/usr/bin/env python3
"""
Phase 9 — Seed a full, real 4-stage Release Assurance cycle for a demo account.

Release Assurance's 4 stages (Impact Analysis, Config Book Cross-Check,
Pre-Release Testing, Post-Release Testing) all read from real, persisted
sources: a linked impact-analysis job, a linked config-review summary, and
execution_runs tagged with release_phase (see app.py's
GET /api/copilot/projects/{id}/release-assurance and core/database.py's
release_phase migration). Neither demo account has any of these linked
today. This script establishes all 4, additively — it never touches the two
real automation-suite runs scripts/reset_demo_presentation.py already
seeded, it only adds a go_live_date, backfills their release_phase, and adds
one new post-release run.

Stage 1 (Impact Analysis): runs the REAL analyze_release_impact() engine
in-process for the project's own release, with a real LLM call — same code
path app.py's /api/jobs/impact-analysis route uses.

Stage 2 (Config Book Cross-Check): authors one small, realistic sample
config workbook per project's story (module names/parameters only — no
Oracle platform facts are invented, this is client-configuration data the
kind a real project would author) and runs it through the REAL
ConfigWorkbookReviewer engine. The scoring itself is 100% real; only the
input workbook is authored rather than client-supplied (approved by user).

Stage 3/4 (Pre/Post-Release Testing): sets a go_live_date on the project
(yesterday), backfills the two existing real suite runs to 'pre_release'
(they predate go-live), and fires one new real suite run today, which lands
as 'post_release' automatically per app.py's _resolve_release_phase().

Usage:
    python3 scripts/seed_release_assurance_cycle.py --preset demo1|demo2 [--dry-run]
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

DAY = 86400

PRESETS = {
    "demo1": {
        "email": "demo1@infobeans.com",
        "oracle_release": "26C",
        "active_modules": "Inventory Management, Manufacturing",
        "config_sheets": {
            "Inventory Setup": [
                ("Subinventory Locator Control", "Dynamic entry, prevalidated", "Confirmed", "Inventory Management"),
                ("Lot/Serial Control", "Full lot control with expiration", "Confirmed", "Inventory Management"),
                ("Picking Rule Assignment", "FEFO by default", "Confirmed", "Inventory Management"),
                ("Cycle Count Approval Tolerance", "TBD", "Open", "Inventory Management"),
                ("Warehouse Security Roles", "TBD", "Under Review", "Inventory Management"),
            ],
            "Manufacturing Setup": [
                ("Work Definition Approval Workflow", "Single approver, plant manager", "Confirmed", "Manufacturing"),
                ("Routing Operation Sequencing", "Standard sequential", "Confirmed", "Manufacturing"),
                ("Cost Organization Relationships", "1:1 with legal entity", "Confirmed", "Manufacturing"),
                ("Segregation of Duties Ruleset", "TBD", "Pending", "Manufacturing"),
            ],
        },
    },
    "demo2": {
        "email": "demo2@infobeans.com",
        "oracle_release": "26C",
        "active_modules": "Core HR, Payroll",
        "config_sheets": {
            "Core HR Setup": [
                ("Position Hierarchy Structure", "3-tier, department-based", "Confirmed", "Core HR"),
                ("Job Family Classification", "Standard Oracle taxonomy", "Confirmed", "Core HR"),
                ("Employee Self-Service Approval Workflow", "Manager then HRBP", "Confirmed", "Core HR"),
                ("Grade Structure Setup", "TBD", "Open", "Core HR"),
                ("Legal Entity / Business Unit Mapping", "TBD", "Under Review", "Core HR"),
            ],
            "Payroll Setup": [
                ("Pay Run Calendar", "Bi-weekly, Friday close", "Confirmed", "Payroll"),
                ("Earnings & Deduction Elements", "Standard US template", "Confirmed", "Payroll"),
                ("Tax Reporting Unit Configuration", "TBD", "Pending", "Payroll"),
            ],
        },
    },
}


def _author_config_workbook(sheets: dict) -> str:
    """Writes a small, realistic sample config workbook (openpyxl) matching
    agent/config_workbook_reviewer.py's expected header-keyword shape
    (Parameter | Value | Module | Status | Notes)."""
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sheet_name, rows in sheets.items():
        ws = wb.create_sheet(sheet_name)
        ws.append(["Setup Item", "Configuration Value", "Module", "Status", "Notes"])
        for parameter, value, status, module in rows:
            ws.append([parameter, value, module, status, ""])
    fd, path = tempfile.mkstemp(suffix=".xlsx")
    os.close(fd)
    wb.save(path)
    return path


async def _seed_impact_analysis(project_id: int, user_id: int, cfg: dict, dry_run: bool) -> None:
    from core.test_generator import create_ai_client
    from core.impact_analyzer import analyze_release_impact
    from core.impact_output_builder import build_impact_excel, build_impact_json, build_impact_word
    from core.settings import settings
    from core.database import upsert_job
    from core.project_config import save_presentation_config

    # Try providers in order — same cascade posture as the rest of this
    # codebase (e.g. core/enterprise_provider.py's cascade), so a usage-limit
    # or outage on one real provider doesn't block seeding on another.
    from core.test_generator import get_default_model
    # OpenRouter added as a real fallback (2026-09-03) — Anthropic/Groq keys
    # in this environment were confirmed invalid/unavailable, leaving Stage 1
    # permanently "Not Started" while Stages 2-4 (no live LLM call needed)
    # showed real completed data, an inconsistent-looking dashboard. A model
    # override map sits alongside candidates since OpenRouter's own
    # get_default_model() fallback (a free-tier model) isn't reliable enough
    # for this schema-heavy a call — this doesn't touch that shared default.
    _MODEL_OVERRIDE = {"openrouter": "anthropic/claude-3-haiku"}
    candidates = [
        (name, os.environ.get(env_var, "").strip())
        for name, env_var in (("anthropic", "ANTHROPIC_API_KEY"), ("groq", "GROQ_API_KEY"),
                               ("openrouter", "OPENROUTER_API_KEY"))
    ]
    candidates = [(name, key) for name, key in candidates if key]
    if not candidates:
        print("       SKIPPED — no provider API key in environment, can't run a real impact analysis.")
        return
    if dry_run:
        print(f"       Would run analyze_release_impact() for release={cfg['oracle_release']}, "
              f"modules={cfg['active_modules']}, then link the job to project {project_id}.")
        return

    impact_data = None
    for provider, api_key in candidates:
        model = _MODEL_OVERRIDE.get(provider) or get_default_model(provider)
        params = {
            "oracle_release": cfg["oracle_release"], "module": "AUTO",
            "provider": provider, "api_key": api_key, "model": model,
            "active_modules": cfg["active_modules"], "user_id": user_id,
        }
        try:
            client = create_ai_client(provider, api_key)
            start = time.time()
            impact_data = analyze_release_impact(client, provider, model, "", params, kb_examples=[])
            elapsed = time.time() - start
            break
        except Exception as ex:
            print(f"       {provider} failed ({type(ex).__name__}: {ex}) — trying next provider.")
    if impact_data is None:
        print("       SKIPPED — every available provider failed.")
        return
    stats = impact_data.get("stats", {})

    job_id = str(uuid.uuid4())
    output_dir = str(settings.output_dir)
    excel_path = build_impact_excel(impact_data, params, job_id, output_dir)
    json_path = build_impact_json(impact_data, params, output_dir, elapsed)
    word_path = build_impact_word(impact_data, params, job_id, output_dir)

    job_stats = {
        **stats, "elapsed_seconds": round(elapsed, 1),
        "overall_risk": impact_data.get("overall_risk", "Unknown"),
        "release_version": impact_data.get("release_version", cfg["oracle_release"]),
        "executive_summary": impact_data.get("executive_summary", ""),
    }
    job = SimpleNamespace(
        job_id=job_id, job_type="impact_analysis", status="complete", progress=100,
        message=f"Complete! {stats.get('total_impacted_modules', 0)} modules impacted.",
        error=None, created_at=start, completed_at=time.time(),
        output_excel_path=excel_path, output_json_path=json_path, output_word_path=word_path,
        output_pdf_path=None, stats=job_stats, params=params, project_id=project_id,
    )
    await upsert_job(job, user_id)
    save_presentation_config(project_id, {"latest_release_assessment_job_id": job_id})
    print(f"       Linked impact-analysis job {job_id[:8]} — "
          f"{stats.get('total_impacted_modules', 0)} modules impacted, "
          f"risk={impact_data.get('overall_risk', '?')}")


async def _seed_config_review(project_id: int, cfg: dict, dry_run: bool) -> None:
    from agent.config_workbook_reviewer import ConfigWorkbookReviewer
    from core.project_config import save_presentation_config

    if dry_run:
        n = sum(len(rows) for rows in cfg["config_sheets"].values())
        print(f"       Would author a {n}-item sample workbook and run it through "
              f"ConfigWorkbookReviewer, then link the summary to project {project_id}.")
        return

    wb_path = _author_config_workbook(cfg["config_sheets"])
    try:
        reviewer = ConfigWorkbookReviewer()
        workbook_data = reviewer.parse_workbook(wb_path)
        if not workbook_data.get("success"):
            print(f"       SKIPPED — sample workbook failed to parse: {workbook_data.get('error')}")
            return
        workbook_data["oracle_release"] = cfg["oracle_release"]
        validation = reviewer.validate_completeness(workbook_data)
        impact = reviewer.analyze_release_impact(workbook_data, "", cfg["oracle_release"])

        save_presentation_config(project_id, {
            "latest_config_review": {
                "completeness_score": validation.get("completeness_score"),
                "missing_fields_count": len(validation.get("missing_fields", [])),
                "high_risk_tbd_count": len(validation.get("high_risk_tbd", [])),
                "overall_risk": impact.get("overall_risk", ""),
                "module": workbook_data.get("module_detected"),
                "oracle_release": workbook_data.get("oracle_release"),
                "filename": "config_workbook_sample.xlsx",
                "reviewed_at": time.time(),
            }
        })
        print(f"       Linked config review — completeness={validation.get('completeness_score')}%, "
              f"high-risk/TBD={len(validation.get('high_risk_tbd', []))}, "
              f"module={workbook_data.get('module_detected')}")
    finally:
        try:
            os.remove(wb_path)
        except OSError:
            pass


async def _seed_pre_post_release(project_id: int, user_id: int, cfg: dict, dry_run: bool) -> None:
    from core.database import (
        DB_PATH, get_automation_suites, get_suite_member_definitions, set_suite_last_run,
        create_execution_run, create_execution_step, complete_execution_run,
        create_execution_record, set_run_suite_run_id,
    )
    from automation.executable_step import ExecutableTest
    from automation.runner import run_execution
    from automation.mock_adapter import MockAdapter
    import aiosqlite

    go_live = (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
    if dry_run:
        print(f"       Would set go_live_date={go_live}, backfill existing suite runs to "
              f"'pre_release', and fire one new real suite run (lands as 'post_release').")
        return

    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("UPDATE copilot_projects SET go_live_date=? WHERE id=?", (go_live, project_id))
        await conn.execute(
            "UPDATE execution_runs SET release_phase='pre_release' WHERE project_id=? AND release_phase IS NULL",
            (project_id,),
        )
        await conn.commit()
    print(f"       go_live_date set to {go_live}; existing suite runs backfilled to pre_release.")

    suites = await get_automation_suites(project_id)
    if not suites:
        print("       SKIPPED post-release wave — no automation suites on this project.")
        return
    suite = min(suites, key=lambda s: s.get("test_count") or 0)  # the smaller suite, lighter wave
    members = await get_suite_member_definitions(suite["id"])
    if not members:
        print(f"       SKIPPED post-release wave — '{suite['name']}' has no approved members.")
        return

    suite_run_id = str(uuid.uuid4())
    await set_suite_last_run(suite["id"], suite_run_id)
    run_time = time.time()
    for definition in members:
        run_id = str(uuid.uuid4())
        executable_test = ExecutableTest.from_dict(definition)
        adapter = MockAdapter()  # no forced failure — confirming stability post-release
        result = run_execution(run_id, executable_test, adapter,
                                str(ROOT / "outputs" / "execution_runs" / run_id))
        await create_execution_run(
            run_id=run_id, project_id=project_id, tc_entity_id=definition["tc_entity_id"],
            job_id=definition["job_id"], tc_id=definition["tc_id"], environment="UAT",
            oracle_release=cfg["oracle_release"], adapter="mock_v1", triggered_by=user_id,
            release_phase="post_release",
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
            observed_message=result["observed_message"],
            failure_classification=result["failure_classification"],
            failure_classification_source=result["failure_classification_source"],
        )
        await set_run_suite_run_id(run_id, suite_run_id)
        status_to_result = {"PASSED": "pass", "FAILED": "fail"}
        await create_execution_record(
            project_id=project_id, job_id=definition["job_id"], tc_id=definition["tc_id"],
            tc_name=definition.get("tc_id", ""), bp_key="",
            result=status_to_result.get(result["overall_status"], "blocked"),
            notes=result["observed_message"], executed_by=user_id, executed_at=run_time,
            failure_type=result["failure_classification"] or "", source="automated", run_id=run_id,
        )
    print(f"       Post-release wave: '{suite['name']}' re-run today ({len(members)} tests, "
          f"suite_run_id={suite_run_id[:8]}).")


async def _run(preset: str, dry_run: bool) -> None:
    cfg = PRESETS[preset]
    from core.database import init_db, get_user_by_email, get_projects

    await init_db()
    user = await get_user_by_email(cfg["email"])
    if not user:
        print(f"ERROR: {cfg['email']} not found — run core.seed_accounts first.", file=sys.stderr)
        sys.exit(1)
    user_id = user["id"]
    projects = await get_projects(user_id)
    if not projects:
        print(f"ERROR: {preset} has no projects.", file=sys.stderr)
        sys.exit(1)
    project_id = projects[0]["id"]
    print(f"[{preset}] project id={project_id} ('{projects[0]['name']}')")

    print("[1/3] Release Impact Analysis...")
    await _seed_impact_analysis(project_id, user_id, cfg, dry_run)

    print("[2/3] Config Book Cross-Check...")
    await _seed_config_review(project_id, cfg, dry_run)

    print("[3/3] Pre-Release / Post-Release Testing...")
    await _seed_pre_post_release(project_id, user_id, cfg, dry_run)

    print(f"\n[{preset}] Release Assurance cycle seeded."
          + (" (dry run — no changes written)" if dry_run else ""))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--preset", choices=sorted(PRESETS), required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(_run(args.preset, args.dry_run))


if __name__ == "__main__":
    main()
