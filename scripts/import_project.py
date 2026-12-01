#!/usr/bin/env python3
"""Import a project bundle produced by scripts/export_project.py into THIS
environment's databases (its own .env / Postgres+SQLite connections).

Idempotent and safe to re-run: every row is matched by a natural key
(project/org by name, users by email, test definitions by tc_entity_id,
suites by name, runs by run_id, jobs by job_id, KG entities/edges by their
existing id/from-to-relation) before anything is created — an already-present
row is skipped, never duplicated. The one exception is a run/result
correction: an existing execution run or result row whose outcome fields
differ from the bundle is updated to match, so a re-exported project's
corrected results reach an environment that imported an earlier bundle.

Fails closed on identity: the project owner's email MUST already exist as a
user in this environment, or the import aborts before writing anything (no
account is ever fabricated). A missing approver/triggering-user email on an
individual test definition, run, or job is not fatal to the whole import —
that one row is skipped with a warning, since many different users can show
up across hundreds of historical rows.

Usage:
    python3 scripts/import_project.py --file project_230.json [--dry-run]

See .claude/plans/crystalline-drifting-sloth.md for the full design.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")  # must precede core.settings' first import

from core.database import (
    init_db, get_user_by_email, ensure_organization, create_project,
    create_executable_test_definition, create_automation_suite, sync_suite_members,
    create_execution_run, create_execution_step, complete_execution_run,
    set_run_suite_run_id, set_run_suite_id, create_execution_record, get_release_cycle, create_release_cycle, update_release_cycle,
    create_opt_in_decision, get_opt_in_decisions, set_suite_last_run,
)
import core.database as _core_db  # late-bound DB_PATH (see the kg_edges existence check)
from core.repository import DatabaseDomain, router as _repo
from core.knowledge_graph.graph import KnowledgeGraph, KGWriteError
from core.knowledge_graph.entity_types import EntityType
from core.knowledge_graph.relations import Relation
import aiosqlite

ROOT = Path(__file__).parent.parent
_RUN_OUTCOME_FIELDS = ("overall_status", "observed_message", "failure_classification")
_RECORD_OUTCOME_FIELDS = ("result", "notes", "failure_type", "root_cause")


async def _find_org_id(name: str):
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT id FROM organizations WHERE name=?", (name,)) as cur:
            row = await cur.fetchone()
            return row["id"] if row else None


async def _find_project(name: str, org_id):
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        if org_id is not None:
            sql, params = "SELECT * FROM copilot_projects WHERE name=? AND org_id=?", (name, org_id)
        else:
            sql, params = "SELECT * FROM copilot_projects WHERE name=? AND org_id IS NULL", (name,)
        async with conn.execute(sql, params) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def _find_active_test_def(project_id: int, tc_entity_id: str):
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT id FROM executable_test_definitions WHERE project_id=? AND tc_entity_id=? AND status='ACTIVE'",
            (project_id, tc_entity_id),
        ) as cur:
            row = await cur.fetchone()
            return row["id"] if row else None


async def _find_suite(project_id: int, name: str):
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT id, last_run_id FROM automation_suites WHERE project_id=? AND name=?", (project_id, name)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def _run_exists(run_id: str) -> bool:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        async with conn.execute("SELECT 1 FROM execution_runs WHERE run_id=?", (run_id,)) as cur:
            return (await cur.fetchone()) is not None


async def _sync_run_outcome(r: dict, dry_run: bool) -> bool:
    """Bring an existing run's outcome fields in line with the bundle; True if changed."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        async with conn.execute(
            "SELECT " + ", ".join(_RUN_OUTCOME_FIELDS) + " FROM execution_runs WHERE run_id=?", (r["run_id"],)
        ) as cur:
            current = tuple(await cur.fetchone())
        wanted = tuple(r[f] for f in _RUN_OUTCOME_FIELDS)
        if current == wanted:
            return False
        if not dry_run:
            await conn.execute(
                "UPDATE execution_runs SET " + ", ".join(f"{f}=?" for f in _RUN_OUTCOME_FIELDS) + " WHERE run_id=?",
                (*wanted, r["run_id"]),
            )
            await conn.commit()
        return True


async def _step_exists(run_id: str, step_no: int) -> bool:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        async with conn.execute(
            "SELECT 1 FROM execution_steps WHERE run_id=? AND step_no=?", (run_id, step_no)
        ) as cur:
            return (await cur.fetchone()) is not None


async def _job_exists(job_id: str) -> bool:
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        async with conn.execute("SELECT 1 FROM job_history WHERE job_id=?", (job_id,)) as cur:
            return (await cur.fetchone()) is not None


async def _insert_job_history(project_id: int, user_id: int, j: dict) -> None:
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        await conn.execute("""
            INSERT INTO job_history
                (job_id, user_id, job_type, status, progress, message, error,
                 created_at, completed_at, params_json, stats_json,
                 output_excel_path, output_json_path, output_word_path, output_pdf_path, project_id)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(job_id) DO NOTHING
        """, (
            j["job_id"], user_id, j["job_type"], j["status"], j["progress"], j["message"], j["error"],
            j["created_at"], j["completed_at"], json.dumps(j["params"], default=str),
            json.dumps(j["stats"], default=str), j["output_excel_path"], j["output_json_path"],
            j["output_word_path"], j["output_pdf_path"], project_id,
        ))
        await conn.commit()


async def _import_assessment_history(assessment_id, project_id: str, history: list,
                                       resolve_email, note) -> int:
    """Best-effort replay of a sign-off version history into
    assurance_assessments, re-keyed to this environment's project_id.
    Direct insert rather than assurance_engine.create_assessment/
    transition_state: those always mint version 1 or advance from whatever
    "current" is in THIS environment, neither of which can reproduce an
    exact imported version sequence (DRAFT -> EVIDENCE_PENDING ->
    VALIDATED-with-override -> APPROVED). previous_id (the lineage self-
    reference) is left NULL on every replayed row — get_current/get_history
    (the only readers) order by version and never read previous_id, so the
    app's own read paths are unaffected; only a raw lineage-graph query
    would notice. Returns 0, logging why, if ENABLE_ASSURANCE_STATE_MACHINE
    is off or Postgres is unreachable — same best-effort contract
    core/assurance_engine.py uses for every write of its own."""
    if not assessment_id or not history:
        return 0
    try:
        from core.settings import settings
        if not settings.enable_assurance_state_machine:
            note(f"  (sign-off history for {assessment_id} skipped — "
                 f"ENABLE_ASSURANCE_STATE_MACHINE is off in this environment)")
            return 0
        import asyncpg
        from core.assurance_engine import _dsn
        conn = await asyncpg.connect(dsn=_dsn())
    except Exception as exc:
        note(f"  (sign-off history for {assessment_id} skipped — Postgres unavailable: {exc})")
        return 0
    created = 0
    try:
        async with conn.transaction():
            existing_versions = {
                r["version"] for r in await conn.fetch(
                    "SELECT version FROM assurance_assessments WHERE assessment_id=$1 AND project_id=$2",
                    assessment_id, project_id,
                )
            }
            for v in history:
                if v["version"] in existing_versions:
                    continue
                approved_by = await resolve_email(v["approved_by_email"]) if v["approved_by_email"] else None
                created_by = await resolve_email(v["created_by_email"])
                if created_by is None:
                    print(f"  WARN: user {v['created_by_email']!r} not found, skipping sign-off "
                          f"version {v['version']} for {assessment_id}")
                    continue
                result = await conn.execute(
                    """
                    INSERT INTO assurance_assessments
                    (assessment_id, version, previous_id, organization_id, project_id, release,
                     source_job_id, status, citation_tier_summary_json, approved_by, approved_at,
                     override_reason, created_by, created_at, metadata_json)
                    VALUES ($1,$2,NULL,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
                    ON CONFLICT DO NOTHING
                    """,
                    assessment_id, v["version"], v.get("organization_id", ""), project_id, v.get("release", ""),
                    v.get("source_job_id", ""), v["status"], json.dumps(v.get("citation_tier_summary") or {}),
                    approved_by, v.get("approved_at"), v.get("override_reason"), created_by, v["created_at"],
                    json.dumps(v.get("metadata") or {}),
                )
                created += int(result == "INSERT 0 1")
        if created:
            note(f"  Sign-off history for {assessment_id}: {created} version(s) replayed")
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError) as exc:
        note(f"  (sign-off history for {assessment_id} skipped — replay failed: {type(exc).__name__})")
        return 0
    finally:
        await conn.close()
    return created


async def import_project(bundle: dict, dry_run: bool) -> dict:
    await init_db()
    counts = {"created": 0, "updated": 0, "skipped": 0, "warnings": 0}

    def note(msg):
        print(("[dry-run] " if dry_run else "") + msg)

    # ── organization ──
    org_id = None
    if bundle.get("organization"):
        org_name = bundle["organization"]["name"]
        org_id = await _find_org_id(org_name)
        if org_id is not None:
            note(f"Organization {org_name!r} already exists (id={org_id})")
        elif dry_run:
            note(f"Would create organization {org_name!r}")
        else:
            org_id = await ensure_organization(org_name)
            note(f"Created organization {org_name!r} (id={org_id})")
            counts["created"] += 1

    # ── project owner ──
    owner = await get_user_by_email(bundle["project"]["owner_email"])
    if not owner:
        raise SystemExit(
            f"ABORT: project owner {bundle['project']['owner_email']!r} does not exist in this "
            f"environment. Create that user account first, then re-run import."
        )

    # ── project ──
    p = bundle["project"]
    existing_project = await _find_project(p["name"], org_id)
    if existing_project:
        project_id = existing_project["id"]
        note(f"Project {p['name']!r} already exists (id={project_id})")
    elif dry_run:
        note(f"Would create project {p['name']!r} under org_id={org_id}")
        project_id = None
    else:
        created = await create_project(owner["id"], p["name"], p["client_name"],
                                        p["modules_scope"], p["go_live_date"], org_id)
        project_id = created["id"]
        note(f"Created project {p['name']!r} (id={project_id})")
        counts["created"] += 1

    if project_id is None:
        note("(dry-run, no project id yet — remaining checks report against nothing existing)")
        # In dry-run with a not-yet-created project, nothing downstream can
        # already exist for it either; still walk the bundle so counts are
        # informative, but every existence check below naturally returns
        # "not found" for a project_id of None (no rows anywhere reference it).

    # ── executable_test_definitions ──
    key_to_test_def_id = {}
    user_cache = {}

    async def resolve_email(email):
        if not email:
            return None
        if email not in user_cache:
            u = await get_user_by_email(email)
            user_cache[email] = u["id"] if u else None
        return user_cache[email]

    for td in bundle["executable_test_definitions"]:
        key = (td["tc_entity_id"], td["job_id"], td["tc_id"])
        existing_id = await _find_active_test_def(project_id, td["tc_entity_id"]) if project_id else None
        if existing_id:
            key_to_test_def_id[key] = existing_id
            counts["skipped"] += 1
            continue
        approved_by = await resolve_email(td["approved_by_email"])
        if approved_by is None:
            print(f"  WARN: approver {td['approved_by_email']!r} not found, skipping test def {td['tc_id']}")
            counts["warnings"] += 1
            continue
        if dry_run:
            note(f"Would create test definition {td['tc_id']} ({td['tc_entity_id']})")
            counts["created"] += 1
            continue
        created = await create_executable_test_definition(
            project_id, td["tc_entity_id"], td["job_id"], td["tc_id"], td["steps"],
            td["environment_binding"], approved_by, td["force_fail_step"], td["force_fail_message"],
        )
        key_to_test_def_id[key] = created["id"]
        counts["created"] += 1
    note(f"Test definitions: {len(bundle['executable_test_definitions'])} in bundle")

    # ── automation_suites ──
    suite_name_to_id = {}
    for s in bundle["automation_suites"]:
        member_ids = [key_to_test_def_id[(mk["tc_entity_id"], mk["job_id"], mk["tc_id"])]
                      for mk in s["member_keys"]
                      if (mk["tc_entity_id"], mk["job_id"], mk["tc_id"]) in key_to_test_def_id]
        bundle_last_run_id = s.get("last_run_id")  # absent in bundles exported before this field existed
        existing = await _find_suite(project_id, s["name"]) if project_id else None
        if existing:
            existing_id = existing["id"]
            suite_name_to_id[s["name"]] = existing_id
            # Only fill a genuinely missing last_run_id, never overwrite one
            # this environment already has — it may be newer than the bundle's.
            needs_last_run = bundle_last_run_id and not existing["last_run_id"]
            if dry_run:
                note(f"Suite {s['name']!r} already exists (id={existing_id}), membership would be synced"
                     + (", last_run_id would be set" if needs_last_run else ""))
            else:
                if member_ids:
                    await sync_suite_members(existing_id, member_ids)
                if needs_last_run:
                    await set_suite_last_run(existing_id, bundle_last_run_id)
                note(f"Suite {s['name']!r} already exists (id={existing_id}), membership synced"
                     + (", last_run_id set" if needs_last_run else ""))
            counts["skipped"] += 1
            continue
        if dry_run:
            note(f"Would create suite {s['name']!r} with {len(member_ids)} members")
            counts["created"] += 1
            continue
        created = await create_automation_suite(project_id, s["name"], s["description"],
                                                  s["scope_label"], member_ids)
        suite_name_to_id[s["name"]] = created["id"]
        if bundle_last_run_id:
            await set_suite_last_run(created["id"], bundle_last_run_id)
        counts["created"] += 1
    note(f"Automation suites: {len(bundle['automation_suites'])} in bundle")

    # ── execution_runs + steps ──
    run_created = 0
    run_updated = 0
    for r in bundle["execution_runs"]:
        if await _run_exists(r["run_id"]):
            if await _sync_run_outcome(r, dry_run):
                run_updated += 1
                counts["updated"] += 1
            else:
                counts["skipped"] += 1
            continue
        triggered_by = await resolve_email(r["triggered_by_email"])
        if triggered_by is None:
            print(f"  WARN: user {r['triggered_by_email']!r} not found, skipping run {r['run_id']}")
            counts["warnings"] += 1
            continue
        if dry_run:
            counts["created"] += 1
            run_created += 1
            continue
        await create_execution_run(r["run_id"], project_id, r["tc_entity_id"], r["job_id"], r["tc_id"],
                                    r["environment"], r["oracle_release"], r["adapter"], triggered_by,
                                    r["release_phase"])
        if r["overall_status"] != "RUNNING" and r["completed_at"]:
            await complete_execution_run(r["run_id"], r["overall_status"], r["page_url"],
                                          r["observed_message"], r["failure_classification"],
                                          r["failure_classification_source"], r["trace_path"],
                                          r["log_path"], r["data_context"])
        if r["suite_run_id"]:
            await set_run_suite_run_id(r["run_id"], r["suite_run_id"])
        if r["suite_name"] and r["suite_name"] in suite_name_to_id:
            await set_run_suite_id(r["run_id"], suite_name_to_id[r["suite_name"]])
        run_created += 1
        counts["created"] += 1
    note(f"Execution runs: {len(bundle['execution_runs'])} in bundle, {run_created} created, {run_updated} outcome-corrected")

    step_created = 0
    for st in bundle["execution_steps"]:
        if await _step_exists(st["run_id"], st["step_no"]):
            counts["skipped"] += 1
            continue
        if dry_run:
            counts["created"] += 1
            step_created += 1
            continue
        await create_execution_step(st["run_id"], st["step_no"], st["action"], st["target_description"],
                                     st["status"], st["started_at"], st["completed_at"],
                                     st["error_message"], st["screenshot_path"], st["page_url"])
        step_created += 1
        counts["created"] += 1
    note(f"Execution steps: {len(bundle['execution_steps'])} in bundle, {step_created} created/would-create")

    # ── job_history ──
    job_created = 0
    for j in bundle["job_history"]:
        if await _job_exists(j["job_id"]):
            counts["skipped"] += 1
            continue
        user_id = await resolve_email(j["user_email"])
        if user_id is None:
            print(f"  WARN: user {j['user_email']!r} not found, skipping job {j['job_id']}")
            counts["warnings"] += 1
            continue
        if dry_run:
            counts["created"] += 1
            job_created += 1
            continue
        await _insert_job_history(project_id, user_id, j)
        job_created += 1
        counts["created"] += 1
    note(f"Job history: {len(bundle['job_history'])} in bundle, {job_created} created/would-create")

    # ── linked impact analysis output (outputs/ is gitignored, so the bundle
    # carries the JSON and this job's output_json_path is pointed at it) ──
    for job_id, out in (bundle.get("impact_outputs") or {}).items():
        target = ROOT / "outputs" / Path(out["filename"]).name
        if dry_run:
            note(f"Would write impact output {target.name} for job {job_id[:8]}")
            continue
        target.parent.mkdir(exist_ok=True)
        if not target.exists():
            target.write_text(json.dumps(out["content"], indent=2, default=str))
            counts["created"] += 1
        async with _repo.connection(DatabaseDomain.JOBS) as conn:
            await conn.execute("UPDATE job_history SET output_json_path=? WHERE job_id=?", (str(target), job_id))
            await conn.commit()
        note(f"Impact output {target.name} linked to job {job_id[:8]}")

    # ── test_execution_records ── (absent from bundles exported before this
    # section existed; .get keeps those importable). No UUID key, so an
    # existing row is recognised by (job_id, tc_id, executed_at, source),
    # loaded once up front rather than one lookup per record.
    records = bundle.get("test_execution_records", [])
    existing = {}
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        async with conn.execute(
            "SELECT job_id, tc_id, executed_at, source, id, " + ", ".join(_RECORD_OUTCOME_FIELDS)
            + " FROM test_execution_records WHERE project_id=?",
            (project_id,),
        ) as cur:
            for row in await cur.fetchall():
                existing[(row[0], row[1], float(row[2]), row[3])] = (row[4], tuple(row[5:]))
    rec_created = rec_updated = 0
    for rec in records:
        key = (rec["job_id"], rec["tc_id"], float(rec["executed_at"]), rec["source"])
        if key in existing:
            row_id, current = existing[key]
            wanted = tuple(rec[f] for f in _RECORD_OUTCOME_FIELDS)
            if current == wanted:
                counts["skipped"] += 1
                continue
            if not dry_run:
                async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
                    await conn.execute(
                        "UPDATE test_execution_records SET "
                        + ", ".join(f"{f}=?" for f in _RECORD_OUTCOME_FIELDS) + " WHERE id=?",
                        (*wanted, row_id),
                    )
                    await conn.commit()
            existing[key] = (row_id, wanted)
            rec_updated += 1
            counts["updated"] += 1
            continue
        user_id = await resolve_email(rec["executed_by_email"])
        if user_id is None:
            print(f"  WARN: user {rec['executed_by_email']!r} not found, skipping execution record {rec['tc_id']}")
            counts["warnings"] += 1
            continue
        if not dry_run:
            await create_execution_record(
                project_id, rec["job_id"], rec["tc_id"], rec["tc_name"], rec["bp_key"],
                rec["result"], rec["notes"], user_id, executed_at=rec["executed_at"],
                failure_type=rec["failure_type"], root_cause=rec["root_cause"],
                source=rec["source"], run_id=rec["run_id"],
            )
        existing[key] = (None, tuple(rec[f] for f in _RECORD_OUTCOME_FIELDS))
        rec_created += 1
        counts["created"] += 1
    note(f"Execution records: {len(records)} in bundle, {rec_created} created, {rec_updated} outcome-corrected")

    # ── Knowledge Graph ──
    kg = KnowledgeGraph()
    entity_created = 0
    for e in bundle["kg_entities"]:
        if kg.get_entity(e["id"]):
            counts["skipped"] += 1
            continue
        if dry_run:
            counts["created"] += 1
            entity_created += 1
            continue
        try:
            kg.add_entity(EntityType(e["type"]), e["name"], e["props"], project_id=str(project_id),
                          entity_id=e["id"], governed_global=(e["entity_scope"] == "GOVERNED_GLOBAL"))
            entity_created += 1
            counts["created"] += 1
        except KGWriteError as exc:
            print(f"  WARN: KG entity {e['id']} failed to write: {exc}")
            counts["warnings"] += 1
    note(f"KG entities: {len(bundle['kg_entities'])} in bundle, {entity_created} created/would-create")

    edge_created = 0
    for ed in bundle["kg_edges"]:
        async with aiosqlite.connect(str(_core_db.DB_PATH)) as conn:
            async with conn.execute(
                "SELECT 1 FROM kg_edges WHERE from_id=? AND to_id=? AND relation=?",
                (ed["from_id"], ed["to_id"], ed["relation"]),
            ) as cur:
                exists = (await cur.fetchone()) is not None
        if exists:
            counts["skipped"] += 1
            continue
        if dry_run:
            counts["created"] += 1
            edge_created += 1
            continue
        try:
            kg.add_edge(ed["from_id"], ed["to_id"], Relation(ed["relation"]), ed["weight"])
            edge_created += 1
            counts["created"] += 1
        except KGWriteError as exc:
            print(f"  WARN: KG edge {ed['from_id']}->{ed['to_id']} failed to write: {exc}")
            counts["warnings"] += 1
    note(f"KG edges: {len(bundle['kg_edges'])} in bundle, {edge_created} created/would-create")

    # ── per-project data files keyed by project id (tailoring rules, config workbook review) ──
    _FILE_PATTERNS = {
        "tailoring_rules": "data/test_data_tailoring/project_{id}.json",
        "tailoring_steps": "data/test_data_tailoring/project_{id}_steps.json",
        "workbook_review": "outputs/config_workbook_reviews/project_{id}_latest.json",
    }
    for key, content in (bundle.get("project_files") or {}).items():
        pattern = _FILE_PATTERNS.get(key)
        if not pattern or project_id is None:
            continue
        target = ROOT / pattern.format(id=project_id)
        if dry_run:
            note(f"Would write {target.relative_to(ROOT)}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(content, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        note(f"Wrote {target.relative_to(ROOT)}")

    # ── presentation config, re-keyed to this environment's project id ──
    if bundle.get("presentation") and project_id is not None:
        if not dry_run:
            from core.project_config import save_presentation_config
            save_presentation_config(project_id, bundle["presentation"])
        note(f"Presentation config: {len(bundle['presentation'])} keys saved for project id={project_id}")

    # ── Quarterly Release Cycle pilot: project_release_cycles,
    # release_opt_in_decisions, and (best-effort) assurance_assessments
    # sign-off history. Matched by (project_id, release) — the same unique
    # key the table itself enforces — so re-importing only fills in a
    # cycle's fields the first time; opt-in decisions are append-only on
    # the DB side, so they're matched by feature_id within the cycle before
    # inserting. Assurance history is written via direct Postgres inserts
    # (not assurance_engine's own create_assessment/transition_state, which
    # always mint a fresh version 1 / advance from "current" — neither fits
    # replaying an exact historical version sequence) and is skipped
    # entirely, without failing the rest of the import, if
    # ENABLE_ASSURANCE_STATE_MACHINE is off or Postgres is unreachable here
    # — the same best-effort contract core/assurance_engine.py uses itself. ──
    cycles_created = cycles_updated = optin_created = assess_created = 0
    for rc in bundle.get("release_cycles", []):
        if project_id is None:
            counts["skipped"] += 1
            continue
        existing_cycle = await get_release_cycle(project_id, rc["release"])
        suite_id = suite_name_to_id.get(rc["suite_name"]) if rc["suite_name"] else None
        confirmed_by = await resolve_email(rc["confirmed_by_email"]) if rc["confirmed_by_email"] else None
        if existing_cycle:
            cycle_id = existing_cycle["id"]
            counts["skipped"] += 1
        elif dry_run:
            note(f"Would create release cycle {rc['release']} for project {project_id}")
            cycle_id = None
            cycles_created += 1
            counts["created"] += 1
        else:
            created_cycle = await create_release_cycle(
                project_id, rc["release"], rc["test_pod_date"], rc["production_date"], rc["date_source"],
            )
            cycle_id = created_cycle["id"]
            await update_release_cycle(
                cycle_id, confirmed_by=confirmed_by, confirmed_at=rc["confirmed_at"],
                impact_job_id=rc["impact_job_id"], suite_id=suite_id,
                last_suite_run_id=rc["last_suite_run_id"], assessment_id=rc["assessment_id"],
                status=rc["status"],
            )
            cycles_created += 1
            counts["created"] += 1
            note(f"Created release cycle {rc['release']} (id={cycle_id}) for project {project_id}")

        if cycle_id is not None and not dry_run:
            existing_feature_ids = {d["feature_id"] for d in await get_opt_in_decisions(cycle_id)}
            for od in rc.get("opt_in_decisions", []):
                if od["feature_id"] in existing_feature_ids:
                    counts["skipped"] += 1
                    continue
                decided_by = await resolve_email(od["decided_by_email"])
                if decided_by is None:
                    print(f"  WARN: user {od['decided_by_email']!r} not found, skipping opt-in decision "
                          f"{od['feature_id']!r} for cycle {rc['release']}")
                    counts["warnings"] += 1
                    continue
                await create_opt_in_decision(
                    cycle_id, project_id, od["feature_id"], od["decision"], od["rationale"], decided_by,
                )
                optin_created += 1
                counts["created"] += 1

        if rc.get("assessment_history") and not dry_run:
            assess_created += await _import_assessment_history(
                rc["assessment_id"], str(project_id), rc["assessment_history"], resolve_email, note,
            )
    if bundle.get("release_cycles"):
        note(f"Release cycles: {cycles_created} created/already-present, {optin_created} opt-in decision(s) "
             f"added, {assess_created} sign-off version(s) replayed")

    return counts


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--file", required=True, help="Export JSON file from export_project.py")
    ap.add_argument("--dry-run", action="store_true", help="Report what would happen, write nothing")
    args = ap.parse_args()

    bundle = json.loads(Path(args.file).read_text())
    counts = asyncio.run(import_project(bundle, args.dry_run))
    print(f"\n{'[DRY RUN] ' if args.dry_run else ''}Done: "
          f"{counts['created']} created, {counts['updated']} corrected, {counts['skipped']} already present, "
          f"{counts['warnings']} warnings")


if __name__ == "__main__":
    main()
