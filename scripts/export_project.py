#!/usr/bin/env python3
"""Export one project's full footprint to a portable JSON file.

Carries everything a deployed environment needs to render this project's
dashboard, test cases, and automation history: the project/org identity,
active executable test definitions, automation suites + membership,
execution runs + steps, job history, and this project's Knowledge Graph
entities/edges.

Deliberately carries NO integer ids or numeric project_id/user_id values —
only names, emails, and natural (UUID/TEXT) keys — so the file is portable
across environments whose autoincrement ids differ. See
scripts/import_project.py for the counterpart, and
.claude/plans/crystalline-drifting-sloth.md for the full design rationale.

Usage:
    python3 scripts/export_project.py --project-id 230 --out project_230.json
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")  # must precede core.settings' first import

from core.database import init_db, get_project_by_id, get_user_by_id, DB_PATH
import core.database as _core_db  # late-bound DB_PATH lookups below (see the KG read)
from core.repository import DatabaseDomain, router as _repo
import aiosqlite


async def _user_email(cache: dict, user_id):
    if user_id is None:
        return None
    if user_id not in cache:
        u = await get_user_by_id(user_id)
        cache[user_id] = u["email"] if u else None
    return cache[user_id]


# Per-project data files that are keyed by this environment's numeric project id (or live in the
# gitignored outputs/). They travel inside the bundle and are re-keyed to the importing
# environment's id by scripts/import_project.py. Missing files are simply skipped.
_ROOT = Path(__file__).parent.parent
_PROJECT_FILE_PATTERNS = {
    "tailoring_rules": "data/test_data_tailoring/project_{id}.json",
    "tailoring_steps": "data/test_data_tailoring/project_{id}_steps.json",
    "workbook_review": "outputs/config_workbook_reviews/project_{id}_latest.json",
}


def _collect_project_files(project_id: int) -> dict:
    found = {}
    for key, pattern in _PROJECT_FILE_PATTERNS.items():
        f = _ROOT / pattern.format(id=project_id)
        if f.exists():
            found[key] = json.loads(f.read_text(encoding="utf-8"))
    return found


async def export_project(project_id: int) -> dict:
    await init_db()

    project = await get_project_by_id(project_id)
    if not project:
        raise SystemExit(f"No project with id={project_id}")

    user_cache: dict = {}
    owner_email = await _user_email(user_cache, project["user_id"])
    if not owner_email:
        raise SystemExit(f"Project {project_id}'s owner user_id={project['user_id']} no longer exists")

    org_name = None
    if project.get("org_id") is not None:
        async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute("SELECT name FROM organizations WHERE id=?", (project["org_id"],)) as cur:
                row = await cur.fetchone()
                org_name = row["name"] if row else None

    print(f"[1/6] Project {project_id} ({project['name']!r}), owner {owner_email}, org {org_name!r}")

    # ── executable_test_definitions (ACTIVE only — SUPERSEDED history isn't
    # needed for the dashboard/current test list, and the reused import-side
    # function (create_executable_test_definition) always assigns the next
    # sequential version itself, so replaying old SUPERSEDED rows in order
    # would just be re-deriving the same ACTIVE end state the long way). ──
    test_defs = []
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM executable_test_definitions WHERE project_id=? AND status='ACTIVE'",
            (project_id,),
        ) as cur:
            rows = await cur.fetchall()
        old_id_to_key = {}
        for r in rows:
            d = dict(r)
            approved_by_email = await _user_email(user_cache, d["approved_by"])
            key = {"tc_entity_id": d["tc_entity_id"], "job_id": d["job_id"], "tc_id": d["tc_id"]}
            old_id_to_key[d["id"]] = key
            test_defs.append({
                **key,
                "steps": json.loads(d["steps_json"]),
                "environment_binding": d["environment_binding"],
                "approved_by_email": approved_by_email,
                "force_fail_step": d["force_fail_step"],
                "force_fail_message": d["force_fail_message"],
            })
    print(f"[2/6] {len(test_defs)} active executable test definitions")

    # ── automation_suites + membership (by test-definition natural key) ──
    suites = []
    old_suite_id_to_name = {}
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_suites WHERE project_id=?", (project_id,)
        ) as cur:
            suite_rows = await cur.fetchall()
        for s in suite_rows:
            old_suite_id_to_name[s["id"]] = s["name"]
            async with conn.execute(
                "SELECT test_definition_id FROM automation_suite_members WHERE suite_id=?",
                (s["id"],),
            ) as mcur:
                member_ids = [m["test_definition_id"] for m in await mcur.fetchall()]
            member_keys = [old_id_to_key[mid] for mid in member_ids if mid in old_id_to_key]
            suites.append({
                "name": s["name"],
                "description": s["description"],
                "scope_label": s["scope_label"],
                "member_keys": member_keys,
                # automation_suites.last_run_id (a portable TEXT suite_run_id,
                # same value as execution_runs.suite_run_id below, no id
                # translation needed) is what get_automation_suites() actually
                # reads to decide a suite has ever been run — without it, an
                # imported suite's Last Automation Run / pass-rate rollup
                # stays permanently blank even though its execution_runs and
                # test_execution_records import correctly. See
                # scripts/import_project.py's matching set_suite_last_run call.
                "last_run_id": s["last_run_id"],
            })
    print(f"[3/6] {len(suites)} automation suites")

    # ── execution_runs + execution_steps ──
    execution_runs = []
    execution_steps = []
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM execution_runs WHERE project_id=?", (project_id,)
        ) as cur:
            run_rows = await cur.fetchall()
        for r in run_rows:
            d = dict(r)
            triggered_by_email = await _user_email(user_cache, d["triggered_by"])
            execution_runs.append({
                "run_id": d["run_id"], "tc_entity_id": d["tc_entity_id"], "job_id": d["job_id"],
                "tc_id": d["tc_id"], "environment": d["environment"], "oracle_release": d["oracle_release"],
                "adapter": d["adapter"], "started_at": d["started_at"], "completed_at": d["completed_at"],
                "overall_status": d["overall_status"], "triggered_by_email": triggered_by_email,
                "data_context": json.loads(d["data_context_json"] or "{}"),
                "page_url": d["page_url"], "observed_message": d["observed_message"],
                "failure_classification": d["failure_classification"],
                "failure_classification_source": d["failure_classification_source"],
                "trace_path": d["trace_path"], "log_path": d["log_path"],
                "suite_run_id": d["suite_run_id"],
                "suite_name": old_suite_id_to_name.get(d["suite_id"]),
                "release_phase": d["release_phase"],
            })
            async with conn.execute(
                "SELECT * FROM execution_steps WHERE run_id=? ORDER BY step_no", (d["run_id"],)
            ) as scur:
                for st in await scur.fetchall():
                    sd = dict(st)
                    execution_steps.append({k: sd[k] for k in (
                        "run_id", "step_no", "action", "target_description", "status",
                        "started_at", "completed_at", "error_message", "screenshot_path", "page_url",
                    )})
    print(f"[4/6] {len(execution_runs)} execution runs, {len(execution_steps)} execution steps")

    # ── job_history ──
    job_history = []
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM job_history WHERE project_id=?", (project_id,)
        ) as cur:
            for r in await cur.fetchall():
                d = dict(r)
                user_email = await _user_email(user_cache, d["user_id"])
                job_history.append({
                    "job_id": d["job_id"], "user_email": user_email, "job_type": d["job_type"],
                    "status": d["status"], "progress": d["progress"], "message": d["message"],
                    "error": d["error"], "created_at": d["created_at"], "completed_at": d["completed_at"],
                    "params": json.loads(d["params_json"] or "{}"), "stats": json.loads(d["stats_json"] or "{}"),
                    "output_excel_path": d["output_excel_path"], "output_json_path": d["output_json_path"],
                    "output_word_path": d["output_word_path"], "output_pdf_path": d["output_pdf_path"],
                })
    print(f"[5/6] {len(job_history)} job history rows")

    # ── test_execution_records (manual + automated results) — Run History,
    # the automation dashboard, Release Assurance and the View Failures modal
    # all read results from here, not from execution_runs, so a bundle
    # without them imports runs that show no results. No natural UUID key
    # exists, so the importer matches on (job_id, tc_id, executed_at, source). ──
    execution_records = []
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM test_execution_records WHERE project_id=? ORDER BY executed_at, id",
            (project_id,),
        ) as cur:
            for r in await cur.fetchall():
                d = dict(r)
                execution_records.append({
                    "job_id": d["job_id"], "tc_id": d["tc_id"], "tc_name": d["tc_name"],
                    "bp_key": d["bp_key"], "result": d["result"], "notes": d["notes"],
                    "failure_type": d["failure_type"], "root_cause": d["root_cause"],
                    "executed_by_email": await _user_email(user_cache, d["executed_by"]),
                    "executed_at": d["executed_at"], "source": d["source"], "run_id": d["run_id"],
                })
    print(f"[5b] {len(execution_records)} test execution records")

    # ── Knowledge Graph (kg_entities/kg_edges bypass the repository router
    # entirely, same as core/knowledge_graph/graph.py itself — always SQLite). ──
    kg_entities = []
    kg_edges = []
    # Read core.database.DB_PATH at call time, not the value captured at import:
    # the import-time copy ignored a redirected DB (tests, alternate data dirs)
    # and silently read — or created — data/portal.db instead of the database
    # the rest of this export just read from.
    async with aiosqlite.connect(str(_core_db.DB_PATH)) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM kg_entities WHERE project_id=?", (str(project_id),)
        ) as cur:
            for r in await cur.fetchall():
                d = dict(r)
                kg_entities.append({
                    "id": d["id"], "type": d["type"], "name": d["name"],
                    "props": json.loads(d["props_json"] or "{}"),
                    "entity_scope": d["entity_scope"],
                })
        async with conn.execute(
            "SELECT * FROM kg_edges WHERE edge_project_id=?", (str(project_id),)
        ) as cur:
            for r in await cur.fetchall():
                d = dict(r)
                kg_edges.append({
                    "from_id": d["from_id"], "to_id": d["to_id"], "relation": d["relation"],
                    "weight": d["weight"],
                })
        # Edges may point at shared (GOVERNED_GLOBAL) entities such as modules or releases that
        # belong to no project. Carry them too, or the importing environment cannot write those
        # edges when it does not already hold the same entity.
        have = {e["id"] for e in kg_entities}
        missing = {x for ed in kg_edges for x in (ed["from_id"], ed["to_id"])} - have
        for eid in sorted(missing):
            async with conn.execute("SELECT * FROM kg_entities WHERE id=?", (eid,)) as cur:
                r = await cur.fetchone()
            if r:
                d = dict(r)
                kg_entities.append({
                    "id": d["id"], "type": d["type"], "name": d["name"],
                    "props": json.loads(d["props_json"] or "{}"),
                    "entity_scope": d["entity_scope"],
                })
    print(f"[6/6] {len(kg_entities)} knowledge-graph entities, {len(kg_edges)} edges")

    # ── presentation config + the impact analysis it links to. The config
    # file is keyed by this environment's numeric project id and the analysis
    # JSON lives in gitignored outputs/, so neither travels without this;
    # Release Assurance reads both. ──
    from core.project_config import load_presentation_config
    presentation = load_presentation_config(project_id)
    impact_outputs = {}
    linked_job = presentation.get("latest_release_assessment_job_id")
    for j in job_history:
        if j["job_id"] == linked_job and j["output_json_path"] and Path(j["output_json_path"]).exists():
            impact_outputs[linked_job] = {
                "filename": Path(j["output_json_path"]).name,
                "content": json.loads(Path(j["output_json_path"]).read_text()),
            }
    print(f"[7] presentation config ({len(presentation)} keys), {len(impact_outputs)} linked impact output(s)")

    # ── Quarterly Release Cycle pilot: project_release_cycles,
    # release_opt_in_decisions, and (best-effort) the assurance_assessments
    # sign-off history — added 2026-10-05 after a deploy showed these were
    # the one piece of "what's showing for this project" the export never
    # carried (Release Window status, opt-in decisions, sign-off state all
    # came back empty on a freshly-imported environment even though
    # everything else matched). suite_id is translated to a portable suite
    # name via old_suite_id_to_name, same pattern as execution_runs above;
    # last_suite_run_id is already a portable TEXT value (see
    # scripts/import_project.py's suite_run_id handling) so it travels as-is. ──
    release_cycles = []
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM project_release_cycles WHERE project_id=?", (project_id,)
        ) as cur:
            cycle_rows = await cur.fetchall()
        for c in cycle_rows:
            d = dict(c)
            confirmed_by_email = await _user_email(user_cache, d["confirmed_by"])
            async with conn.execute(
                "SELECT * FROM release_opt_in_decisions WHERE release_cycle_id=? ORDER BY decided_at",
                (d["id"],),
            ) as ocur:
                opt_in_rows = await ocur.fetchall()
            opt_in_decisions = []
            for o in opt_in_rows:
                od = dict(o)
                decided_by_email = await _user_email(user_cache, od["decided_by"])
                opt_in_decisions.append({
                    "feature_id": od["feature_id"], "decision": od["decision"],
                    "rationale": od["rationale"], "decided_by_email": decided_by_email,
                    "decided_at": od["decided_at"],
                })
            assessment_history = []
            if d["assessment_id"]:
                try:
                    from core.assurance_engine import get_history
                    # assessment_id in project_release_cycles is the engine's
                    # own TEXT assessment_id (e.g. "asr-...") — see the
                    # 2026-09-27 fix note in this session's CLAUDE.md entry
                    # for the earlier bug where the numeric row id leaked in
                    # here instead.
                    rows = await get_history(str(d["assessment_id"]), str(project_id))
                    for a in rows:
                        approved_by_email = await _user_email(user_cache, a.get("approved_by"))
                        created_by_email = await _user_email(user_cache, a.get("created_by"))
                        assessment_history.append({
                            "version": a["version"], "status": a["status"],
                            "organization_id": a.get("organization_id", ""),
                            "source_job_id": a.get("source_job_id"), "release": a.get("release"),
                            "citation_tier_summary": a.get("citation_tier_summary") or {},
                            "override_reason": a.get("override_reason"),
                            "approved_by_email": approved_by_email, "approved_at": a.get("approved_at"),
                            "created_by_email": created_by_email, "created_at": a.get("created_at"),
                            "metadata": a.get("metadata") or {},
                        })
                except Exception as exc:
                    print(f"  (assurance history for {d['assessment_id']} unavailable: {exc} — "
                          f"best-effort, not fatal to the export)")
            release_cycles.append({
                "release": d["release"], "test_pod_date": d["test_pod_date"],
                "production_date": d["production_date"], "date_source": d["date_source"],
                "confirmed_by_email": confirmed_by_email, "confirmed_at": d["confirmed_at"],
                "impact_job_id": d["impact_job_id"],
                "suite_name": old_suite_id_to_name.get(d["suite_id"]),
                "last_suite_run_id": d["last_suite_run_id"],
                "assessment_id": d["assessment_id"],
                "status": d["status"],
                "opt_in_decisions": opt_in_decisions,
                "assessment_history": assessment_history,
            })
    print(f"[8] {len(release_cycles)} release cycle(s), "
          f"{sum(len(c['opt_in_decisions']) for c in release_cycles)} opt-in decision(s), "
          f"{sum(len(c['assessment_history']) for c in release_cycles)} sign-off version(s)")

    import datetime
    return {
        "schema_version": "1.0",
        "exported_at": datetime.datetime.utcnow().isoformat() + "Z",
        "organization": {"name": org_name} if org_name else None,
        "project": {
            "name": project["name"], "client_name": project["client_name"],
            "modules_scope": project["modules_scope"], "go_live_date": project["go_live_date"],
            "status": project["status"], "owner_email": owner_email,
        },
        "executable_test_definitions": test_defs,
        "automation_suites": suites,
        "execution_runs": execution_runs,
        "execution_steps": execution_steps,
        "job_history": job_history,
        "test_execution_records": execution_records,
        "kg_entities": kg_entities,
        "kg_edges": kg_edges,
        "presentation": presentation,
        "impact_outputs": impact_outputs,
        "release_cycles": release_cycles,
        "project_files": _collect_project_files(project_id),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project-id", type=int, required=True)
    ap.add_argument("--out", required=True, help="Output JSON file path")
    args = ap.parse_args()

    bundle = asyncio.run(export_project(args.project_id))
    Path(args.out).write_text(json.dumps(bundle, indent=2, default=str))
    print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()
