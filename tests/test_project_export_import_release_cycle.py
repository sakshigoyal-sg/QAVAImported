"""Quarterly Release Cycle data in scripts/export_project.py / import_project.py
(2026-10-05) — a deploy was found to carry a project's test cases, jobs, and
KG content but silently drop its Release Window status, opt-in decisions, and
sign-off history, since the export bundle never read project_release_cycles /
release_opt_in_decisions at all. Round-trips through two separate isolated
SQLite databases (never the real data/portal.db) to prove a cycle and its
opt-in decision survive an export -> import into a fresh environment.

Sign-off (assurance_assessments) replay needs a live Postgres with
ENABLE_ASSURANCE_STATE_MACHINE on, so it isn't exercised end-to-end here —
instead this proves importing a bundle THAT CARRIES assessment history never
crashes or blocks the rest of the import when that service is unavailable,
matching core/assurance_engine.py's own best-effort contract.
"""
from contextlib import asynccontextmanager
import uuid

import pytest

import core.database as _database
import core.settings as _settings
from core.database import (
    init_db, create_user_with_role, create_project, create_release_cycle,
    create_opt_in_decision, get_release_cycle, get_opt_in_decisions,
)
from scripts.export_project import export_project
from scripts.import_project import import_project

pytestmark = pytest.mark.anyio


async def _fresh_db(monkeypatch, tmp_path, name: str):
    from core import project_config
    from scripts import import_project as project_import

    monkeypatch.setattr(project_import, "ROOT", tmp_path)
    monkeypatch.setattr(project_config, "_PRESENTATION_DIR", tmp_path / "presentation")
    db_path = tmp_path / f"{name}.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()


async def test_release_cycle_and_opt_in_decision_survive_export_import_roundtrip(monkeypatch, tmp_path):
    # ── Source environment: seed a project with a real release cycle ──
    await _fresh_db(monkeypatch, tmp_path, "source_portal")
    owner = await create_user_with_role(
        f"owner-{uuid.uuid4().hex[:8]}@example.com", "owner", "not-a-real-hash", role="project_admin",
    )
    project = await create_project(owner["id"], "Export Test Project", "Acme Co", ["Finance"], None, None)
    cycle = await create_release_cycle(project["id"], "26C", "2026-08-07", "2026-08-21")
    await create_opt_in_decision(
        cycle["id"], project["id"], "fin::some_feature", "Adopt", "Needed for compliance.", owner["id"],
    )

    bundle = await export_project(project["id"])
    assert len(bundle["release_cycles"]) == 1
    assert bundle["release_cycles"][0]["release"] == "26C"
    assert bundle["release_cycles"][0]["opt_in_decisions"][0]["feature_id"] == "fin::some_feature"
    assert bundle["release_cycles"][0]["opt_in_decisions"][0]["decided_by_email"] == owner["email"]

    # ── Target environment: a completely separate, fresh database ──
    await _fresh_db(monkeypatch, tmp_path, "target_portal")
    await create_user_with_role(owner["email"], "owner", "not-a-real-hash", role="project_admin")

    counts = await import_project(bundle, dry_run=False)
    assert counts["warnings"] == 0

    imported_project_id = (await _database.get_user_by_email(owner["email"]))  # sanity: user exists
    assert imported_project_id is not None
    new_cycle = await get_release_cycle(
        (await _find_project_id(project["name"])), "26C",
    )
    assert new_cycle is not None
    assert new_cycle["test_pod_date"] == "2026-08-07"
    decisions = await get_opt_in_decisions(new_cycle["id"])
    assert len(decisions) == 1
    assert decisions[0]["feature_id"] == "fin::some_feature"
    assert decisions[0]["decision"] == "Adopt"

    # Re-importing the same bundle must not duplicate the cycle or decision.
    counts2 = await import_project(bundle, dry_run=False)
    new_cycle_again = await get_release_cycle((await _find_project_id(project["name"])), "26C")
    assert new_cycle_again["id"] == new_cycle["id"]
    assert len(await get_opt_in_decisions(new_cycle["id"])) == 1


async def test_suite_last_run_id_survives_export_import_roundtrip(monkeypatch, tmp_path):
    # 2026-10-06: a real deploy showed the Last Automation Run card staying
    # permanently blank for an imported project even though its suites,
    # execution_runs, and test_execution_records all imported correctly --
    # because get_automation_suites() only ever reads automation_suites.
    # last_run_id, and neither export_project.py nor import_project.py
    # carried/set that column. This proves the fix round-trips.
    from core.database import (
        create_executable_test_definition, create_automation_suite, create_execution_run,
        complete_execution_run, set_run_suite_run_id, set_run_suite_id, set_suite_last_run,
        get_automation_suites,
    )

    await _fresh_db(monkeypatch, tmp_path, "source_portal3")
    owner = await create_user_with_role(
        f"owner3-{uuid.uuid4().hex[:8]}@example.com", "owner3", "not-a-real-hash", role="project_admin",
    )
    project = await create_project(owner["id"], "Export Test Project 3", "Acme Co", ["Finance"], None, None)
    td = await create_executable_test_definition(
        project["id"], "tcent-1", "job-1", "tc-1", [{"action": "click"}], "UAT", owner["id"], 0, "",
    )
    suite = await create_automation_suite(project["id"], "Smoke Suite", "", "smoke", [td["id"]])
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    suite_run_id = f"suiterun-{uuid.uuid4().hex[:8]}"
    await create_execution_run(run_id, project["id"], "tcent-1", "job-1", "tc-1", "UAT", "26C", "mock_v1", owner["id"], "")
    await complete_execution_run(run_id, "PASSED")
    await set_run_suite_run_id(run_id, suite_run_id)
    await set_run_suite_id(run_id, suite["id"])
    await set_suite_last_run(suite["id"], suite_run_id)

    bundle = await export_project(project["id"])
    assert bundle["automation_suites"][0]["last_run_id"] == suite_run_id

    await _fresh_db(monkeypatch, tmp_path, "target_portal3")
    await create_user_with_role(owner["email"], "owner3", "not-a-real-hash", role="project_admin")
    counts = await import_project(bundle, dry_run=False)
    assert counts["warnings"] == 0

    new_project_id = await _find_project_id(project["name"])
    suites = await get_automation_suites(new_project_id)
    assert suites[0]["last_run_id"] == suite_run_id


async def _find_project_id(name: str) -> int:
    from core.repository import DatabaseDomain, router as _repo
    import aiosqlite
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT id FROM copilot_projects WHERE name=?", (name,)) as cur:
            row = await cur.fetchone()
            return row["id"]


@pytest.mark.parametrize("failure", ["offline", "schema_missing"])
async def test_import_never_crashes_on_assessment_history_without_postgres(monkeypatch, tmp_path, capsys, failure):
    import asyncpg
    # A bundle that carries assessment_history but the target environment has
    # no reachable Postgres / ENABLE_ASSURANCE_STATE_MACHINE off (the default)
    # — the whole import must still complete cleanly, same contract as every
    # other best-effort write in this codebase.
    await _fresh_db(monkeypatch, tmp_path, "source_portal2")
    owner = await create_user_with_role(
        f"owner2-{uuid.uuid4().hex[:8]}@example.com", "owner2", "not-a-real-hash", role="project_admin",
    )
    project = await create_project(owner["id"], "Export Test Project 2", "Acme Co", ["Finance"], None, None)
    await create_release_cycle(project["id"], "26C", "2026-08-07", "2026-08-21")
    bundle = await export_project(project["id"])
    bundle["release_cycles"][0]["assessment_id"] = "asr-doesnotexist"
    bundle["release_cycles"][0]["assessment_history"] = [{
        "version": 1, "status": "DRAFT", "organization_id": "", "source_job_id": "",
        "release": "26C", "citation_tier_summary": {}, "override_reason": None,
        "approved_by_email": None, "approved_at": None,
        "created_by_email": owner["email"], "created_at": 1790568959.0, "metadata": {},
    }]

    await _fresh_db(monkeypatch, tmp_path, "target_portal2")
    await create_user_with_role(owner["email"], "owner2", "not-a-real-hash", role="project_admin")

    closed = False

    class MissingSchema:
        @asynccontextmanager
        async def transaction(self):
            yield

        async def fetch(self, *_):
            raise asyncpg.UndefinedTableError("assurance_assessments missing")

        async def close(self):
            nonlocal closed
            closed = True

    async def connect(**_):
        if failure == "offline":
            raise OSError("test connection unavailable")
        return MissingSchema()

    monkeypatch.setattr(_settings.settings, "enable_assurance_state_machine", True)
    monkeypatch.setenv("POSTGRES_PASSWORD", "mock-connection-only")
    monkeypatch.setattr(asyncpg, "connect", connect)
    counts = await import_project(bundle, dry_run=False)
    assert counts["warnings"] == 0
    assert "sign-off history for asr-doesnotexist skipped" in capsys.readouterr().out
    assert closed is (failure == "schema_missing")
