"""
Wave 3 Packet 1G (ADR-085) — human-reviewed impact-job -> regression-suite
path: preview integrity, repository-boundary resolution, atomic suite
creation, durable lineage, exact idempotency, and durable job/project
authorization for the new routes.

Isolated temp-DB pattern throughout — never touches the real
data/portal.db or the real PostgreSQL IDENTITY database.
"""
import asyncio
import json
import os
import time
import uuid

import httpx
import pytest

import app as _app
import core.database as _database
import core.settings as _settings
from core.database import create_user_with_role, create_project, init_db

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_regression_suite_lineage_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    output_dir = tmp_path / "outputs"
    output_dir.mkdir()
    monkeypatch.setattr(_app, "OUTPUT_DIR", output_dir)
    await init_db()
    yield


async def _make_user(email_prefix="reguser", role="project_admin", org_id=None):
    from core.auth import create_access_token
    user = await create_user_with_role(
        f"{email_prefix}-{uuid.uuid4().hex[:8]}@example.com", email_prefix, "not-a-real-hash", role=role,
        org_id=org_id,
    )
    token = create_access_token(user["id"], user["email"])
    return user, token


async def _seed_completed_impact_job(tmp_path, user_id: int, project_id: int, impacted_modules: list) -> str:
    """Writes a real persisted-JSON file (matching build_impact_json's
    {"meta":..., "analysis": {...}} shape) and a job_history row pointing
    at it — the durable path _load_authorized_completed_impact_job reads,
    never JOB_STORE."""
    job_id = str(uuid.uuid4())
    output_dir = tmp_path / "outputs"
    output_dir.mkdir(exist_ok=True)
    json_path = output_dir / f"{job_id}.json"
    analysis = {
        "impacted_modules": impacted_modules,
        "impacted_configurations": [], "impacted_integrations": [],
        "stats": {}, "overall_risk": "Medium",
    }
    with open(json_path, "w") as f:
        json.dump({"meta": {}, "analysis": analysis}, f)

    job = _app.Job(job_id=job_id, job_type=_app.JobType.IMPACT_ANALYSIS, status=_app.JobStatus.COMPLETE,
                   output_json_path=str(json_path), project_id=project_id)
    await _database.upsert_job(job, user_id)
    return job_id


async def _seed_active_definition(project_id: int, tc_entity_id: str, approved_by: int) -> dict:
    return await _database.create_executable_test_definition(
        project_id=project_id, tc_entity_id=tc_entity_id, job_id="seed-job", tc_id=tc_entity_id,
        steps=[{"action": "click"}], environment_binding="FUSION_TEST", approved_by=approved_by,
    )


async def _seed_kg_candidate(project_id: int, module_name: str, tc_name: str) -> str:
    from core.knowledge_graph import KnowledgeGraph
    from core.knowledge_graph.entity_types import EntityType
    from core.knowledge_graph.relations import Relation
    kg = KnowledgeGraph()
    mod = kg.add_entity(EntityType.MODULE, module_name, project_id=str(project_id))
    tc = kg.add_entity(EntityType.TEST_CASE, tc_name, project_id=str(project_id))
    kg.add_edge(tc, mod, Relation.BELONGS_TO)
    return tc


class TestBuildPreview:
    async def test_preview_reports_funnel_counts_and_persists_nothing(self, tmp_path):
        user, _token = await _make_user()
        project = await create_project(user["id"], "Regression Preview Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])

        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High",
             "impact_description": "Payroll batch validation changed", "key_changes": []},
        ])

        from core.regression_suite_lineage import build_preview
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])

        assert preview["impacted_module_count"] == 1
        assert len(preview["automation_ready"]) == 1
        assert preview["automation_ready"][0]["tc_entity_id"] == tc_entity_id
        assert preview["manual_only"] == []
        assert preview["already_has_suite"] is None
        assert preview["preview_hash"]

        # Persists nothing.
        lineage = await _database.get_regression_suite_lineage(job_id, project["id"])
        assert lineage is None
        suites = await _database.get_automation_suites(project["id"])
        assert suites == []

    async def test_preview_classifies_predicted_but_unapproved_as_manual_only(self, tmp_path):
        user, _token = await _make_user()
        project = await create_project(user["id"], "Manual Only Project", "Acme", ["Payroll"])
        await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        # No executable_test_definitions row created — never approved.

        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High",
             "impact_description": "Payroll batch validation changed", "key_changes": []},
        ])
        from core.regression_suite_lineage import build_preview
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])

        assert preview["automation_ready"] == []
        assert len(preview["manual_only"]) == 1
        assert preview["manual_only"][0]["reason_not_includable"] == "NO_ACTIVE_EXECUTABLE_DEFINITION"


class TestApproveAtomicity:
    async def test_approve_creates_suite_members_and_lineage_atomically(self, tmp_path):
        user, _token = await _make_user()
        project = await create_project(user["id"], "Atomic Approve Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        defn = await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])

        from core.regression_suite_lineage import build_preview, approve_regression_suite
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])

        result = await approve_regression_suite(
            analysis=analysis, impact_job_id=job_id, project_id=project["id"],
            name="Regression Suite A", description="", selected_tc_entity_ids=[tc_entity_id],
            preview_hash=preview["preview_hash"], approved_by=user["id"],
        )
        assert result["idempotent_replay"] is False

        members = await _database.get_suite_member_definitions(result["suite_id"])
        assert len(members) == 1
        assert members[0]["id"] == defn["id"]

        lineage = await _database.get_regression_suite_lineage(job_id, project["id"])
        assert lineage is not None
        assert lineage["automation_suite_id"] == result["suite_id"]
        assert lineage["approved_by"] == user["id"]

    async def test_stale_preview_rejected_no_partial_rows(self, tmp_path):
        """The definition is superseded (re-approved) AFTER the preview was
        built but BEFORE approve() commits — must roll back completely, no
        suite/members/lineage survive."""
        user, _token = await _make_user()
        project = await create_project(user["id"], "Stale Preview Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])

        from core.regression_suite_lineage import build_preview, approve_regression_suite, StalePreviewMismatchError
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])

        # Re-approve (supersede) the definition between preview and approve.
        # This bumps the definition's version, which changes preview_hash
        # itself (Design #4 explicitly covers executable-definition
        # id/version) — so approve_regression_suite() catches this via the
        # hash-mismatch check BEFORE ever reaching the DB transaction. This
        # is the intended, faster-failing outer layer; the DB function's own
        # re-resolution (StalePreviewError) is the independent inner
        # defense-in-depth layer, exercised directly below.
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])

        with pytest.raises(StalePreviewMismatchError):
            await approve_regression_suite(
                analysis=analysis, impact_job_id=job_id, project_id=project["id"],
                name="Regression Suite B", description="", selected_tc_entity_ids=[tc_entity_id],
                preview_hash=preview["preview_hash"], approved_by=user["id"],
            )
        assert await _database.get_regression_suite_lineage(job_id, project["id"]) is None
        assert await _database.get_automation_suites(project["id"]) == []

    async def test_db_layer_stale_resolution_rejects_no_partial_rows(self, tmp_path):
        """Independent defense-in-depth layer: core.database.
        create_regression_suite_with_lineage() re-resolves every selected
        tc_entity_id itself at commit time, even if a caller somehow bypasses
        approve_regression_suite()'s own hash check — a selected id with no
        ACTIVE definition must roll back the WHOLE transaction (no suite, no
        members, no lineage), never a partial suite with fewer members than
        requested."""
        user, _token = await _make_user()
        project = await create_project(user["id"], "DB Layer Stale Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        # Deliberately NOT seeding an ACTIVE executable_test_definitions row.
        with pytest.raises(_database.StalePreviewError):
            await _database.create_regression_suite_with_lineage(
                project_id=project["id"], impact_job_id=job_id, name="Should Not Exist",
                description="", selected_tc_entity_ids=[tc_entity_id], reviewed_definitions={},
                preview_hash="deadbeef" * 8, selected_ids_hash="deadbeef" * 8,
                approval_context_hash="deadbeef" * 8,
                selection_reason_json="{}", excluded_json="[]", approved_by=user["id"],
            )
        assert await _database.get_regression_suite_lineage(job_id, project["id"]) is None
        assert await _database.get_automation_suites(project["id"]) == []

    async def test_inner_lock_rejects_replaced_definition_distinct_from_missing(self, tmp_path):
        """Item #5's specific case: a definition REPLACED (superseded, then
        re-approved — a brand-new id+version, same tc_entity_id) between
        outer preview validation and the locked inner query, as opposed to
        simply MISSING (the case above). `reviewed_definitions` here
        deliberately names an id/version that no longer matches ANY row —
        proving the inner BEGIN IMMEDIATE re-resolution catches a stale
        SNAPSHOT, not just a stale/absent row."""
        user, _token = await _make_user()
        project = await create_project(user["id"], "Replaced Definition Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        original = await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        # Supersede + re-approve — a brand-new ACTIVE row, different id/version.
        replaced = await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        assert replaced["id"] != original["id"] or replaced["version"] != original["version"]
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])

        with pytest.raises(_database.StalePreviewError):
            await _database.create_regression_suite_with_lineage(
                project_id=project["id"], impact_job_id=job_id, name="Should Not Exist",
                description="", selected_tc_entity_ids=[tc_entity_id],
                # Snapshot deliberately points at the ORIGINAL (now-superseded) id/version.
                reviewed_definitions={tc_entity_id: {"id": original["id"], "version": original["version"]}},
                preview_hash="deadbeef" * 8, selected_ids_hash="deadbeef" * 8,
                approval_context_hash="deadbeef" * 8,
                selection_reason_json="{}", excluded_json="[]", approved_by=user["id"],
            )
        assert await _database.get_regression_suite_lineage(job_id, project["id"]) is None
        assert await _database.get_automation_suites(project["id"]) == []


class TestCrossDomainWriteContextValidation:
    """Item #6 — create_regression_suite_with_lineage() must independently
    validate project_id/impact_job_id/approved_by through their own
    repositories, not trust whichever caller invoked it (e.g. a future
    script or mesh capability bypassing app.py's HTTP-layer checks).
    impact_regression_suite_lineage carries no cross-domain FK by design
    (ADR-085), so this is the only enforcement of "these ids are real"."""

    async def test_nonexistent_project_id_rejected(self, tmp_path):
        user, _token = await _make_user()
        with pytest.raises(_database.UnvalidatedRegressionSuiteContextError, match="does not exist"):
            await _database.create_regression_suite_with_lineage(
                project_id=999999, impact_job_id="whatever", name="X", description="",
                selected_tc_entity_ids=["tc_x"], reviewed_definitions={},
                preview_hash="deadbeef" * 8, selected_ids_hash="deadbeef" * 8,
                approval_context_hash="deadbeef" * 8,
                selection_reason_json="{}", excluded_json="[]", approved_by=user["id"],
            )

    async def test_job_belonging_to_different_project_rejected(self, tmp_path):
        user, _token = await _make_user()
        project_a = await create_project(user["id"], "Context Project A", "Acme", ["Payroll"])
        project_b = await create_project(user["id"], "Context Project B", "Acme", ["Payroll"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project_a["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        with pytest.raises(_database.UnvalidatedRegressionSuiteContextError, match="does not belong to"):
            await _database.create_regression_suite_with_lineage(
                project_id=project_b["id"], impact_job_id=job_id, name="X", description="",
                selected_tc_entity_ids=["tc_x"], reviewed_definitions={},
                preview_hash="deadbeef" * 8, selected_ids_hash="deadbeef" * 8,
                approval_context_hash="deadbeef" * 8,
                selection_reason_json="{}", excluded_json="[]", approved_by=user["id"],
            )

    async def test_nonexistent_approver_rejected(self, tmp_path):
        user, _token = await _make_user()
        project = await create_project(user["id"], "Context Approver Project", "Acme", ["Payroll"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        with pytest.raises(_database.UnvalidatedRegressionSuiteContextError, match="does not exist"):
            await _database.create_regression_suite_with_lineage(
                project_id=project["id"], impact_job_id=job_id, name="X", description="",
                selected_tc_entity_ids=["tc_x"], reviewed_definitions={},
                preview_hash="deadbeef" * 8, selected_ids_hash="deadbeef" * 8,
                approval_context_hash="deadbeef" * 8,
                selection_reason_json="{}", excluded_json="[]", approved_by=999999,
            )
        assert await _database.get_regression_suite_lineage(job_id, project["id"]) is None
        assert await _database.get_automation_suites(project["id"]) == []


class _FailOnSqlSubstring:
    """Item #5 — real failure-injection at a specific point inside
    create_regression_suite_with_lineage()'s single connection, without
    mocking the function itself: temporarily wraps aiosqlite.Connection.
    execute at the class level so any connection (including the one this
    function opens internally via core.repository.router) raises on its
    FIRST call whose SQL contains `substring`, and delegates to the real
    implementation for every other call. Restored via __exit__ regardless
    of outcome, so this scope never leaks into other tests."""

    def __init__(self, substring: str):
        self.substring = substring
        self._fired = False
        self._original = None

    def __enter__(self):
        import aiosqlite as _aiosqlite
        self._original = _aiosqlite.Connection.execute
        # aiosqlite.Connection.execute supports BOTH `await conn.execute(...)`
        # and `async with conn.execute(...) as cur:` via its own custom
        # `@contextmanager` decorator (aiosqlite.core.contextmanager, not
        # contextlib's) — a plain `async def` replacement lacks the
        # `__aenter__`/`__aexit__` that produces, so it must be wrapped the
        # same way to be a drop-in replacement for either calling style.
        substring, state, original_unwrapped = self.substring, self, self._original.__wrapped__

        @_aiosqlite.core.contextmanager
        async def _patched(conn_self, sql, parameters=None):
            if not state._fired and substring in sql:
                state._fired = True
                raise RuntimeError(f"injected failure at: {substring!r}")
            if parameters is None:
                return await original_unwrapped(conn_self, sql)
            return await original_unwrapped(conn_self, sql, parameters)

        _aiosqlite.Connection.execute = _patched
        return self

    def __exit__(self, *exc):
        import aiosqlite as _aiosqlite
        _aiosqlite.Connection.execute = self._original
        return False


class TestFailureInjectionNoPartialRows:
    """Item #5 — every failure point inside create_regression_suite_with_
    lineage()'s single BEGIN IMMEDIATE...COMMIT transaction must leave
    ZERO partial rows: not just no lineage row, but no suite and no
    members either, even if the failure happens after the suite (or suite
    + members) already inserted within the same transaction."""

    async def test_failure_during_member_insert_leaves_no_partial_rows(self, tmp_path):
        user, _token = await _make_user()
        project = await create_project(user["id"], "Fail Member Insert Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        defn = await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])

        with _FailOnSqlSubstring("INTO automation_suite_members"):
            with pytest.raises(RuntimeError, match="injected failure"):
                await _database.create_regression_suite_with_lineage(
                    project_id=project["id"], impact_job_id=job_id, name="Should Not Exist",
                    description="", selected_tc_entity_ids=[tc_entity_id],
                    reviewed_definitions={tc_entity_id: {"id": defn["id"], "version": defn["version"]}},
                    preview_hash="deadbeef" * 8, selected_ids_hash="deadbeef" * 8,
                    approval_context_hash="deadbeef" * 8,
                    selection_reason_json="{}", excluded_json="[]", approved_by=user["id"],
                )
        assert await _database.get_regression_suite_lineage(job_id, project["id"]) is None
        assert await _database.get_automation_suites(project["id"]) == []

    async def test_failure_during_lineage_insert_leaves_no_partial_rows(self, tmp_path):
        user, _token = await _make_user()
        project = await create_project(user["id"], "Fail Lineage Insert Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        defn = await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])

        with _FailOnSqlSubstring("INSERT INTO impact_regression_suite_lineage"):
            with pytest.raises(RuntimeError, match="injected failure"):
                await _database.create_regression_suite_with_lineage(
                    project_id=project["id"], impact_job_id=job_id, name="Should Not Exist",
                    description="", selected_tc_entity_ids=[tc_entity_id],
                    reviewed_definitions={tc_entity_id: {"id": defn["id"], "version": defn["version"]}},
                    preview_hash="deadbeef" * 8, selected_ids_hash="deadbeef" * 8,
                    approval_context_hash="deadbeef" * 8,
                    selection_reason_json="{}", excluded_json="[]", approved_by=user["id"],
                )
        assert await _database.get_regression_suite_lineage(job_id, project["id"]) is None
        # Suite must ALSO be gone — proves the failure after suite+member
        # inserts still rolled back the WHOLE transaction, not just the
        # lineage row.
        assert await _database.get_automation_suites(project["id"]) == []


class TestIdempotencyAndConcurrency:
    async def test_identical_retry_returns_same_suite(self, tmp_path):
        user, _token = await _make_user()
        project = await create_project(user["id"], "Idempotent Retry Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])

        from core.regression_suite_lineage import build_preview, approve_regression_suite
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])

        kwargs = dict(analysis=analysis, impact_job_id=job_id, project_id=project["id"],
                      name="Regression Suite C", description="", selected_tc_entity_ids=[tc_entity_id],
                      preview_hash=preview["preview_hash"], approved_by=user["id"])
        r1 = await approve_regression_suite(**kwargs)
        r2 = await approve_regression_suite(**kwargs)
        assert r1["suite_id"] == r2["suite_id"]
        assert r2["idempotent_replay"] is True
        suites = await _database.get_automation_suites(project["id"])
        assert len(suites) == 1

    async def test_same_selection_different_name_conflicts_not_silent_replay(self, tmp_path):
        """Follow-up review item #6 — selected_ids_hash alone used to make
        this look like an identical retry (same test cases), silently
        returning the ORIGINAL suite's name. A different name/description
        for the same job+selection must 409, identifying the existing
        suite, never succeed as if the new name had been applied."""
        user, _token = await _make_user()
        project = await create_project(user["id"], "Renamed Retry Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])

        from core.regression_suite_lineage import (
            build_preview, approve_regression_suite, RegressionSuiteAlreadyExistsError,
        )
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])

        first = await approve_regression_suite(
            analysis=analysis, impact_job_id=job_id, project_id=project["id"],
            name="Original Name", description="", selected_tc_entity_ids=[tc_entity_id],
            preview_hash=preview["preview_hash"], approved_by=user["id"],
        )
        with pytest.raises(RegressionSuiteAlreadyExistsError) as exc_info:
            await approve_regression_suite(
                analysis=analysis, impact_job_id=job_id, project_id=project["id"],
                name="A Completely Different Name", description="", selected_tc_entity_ids=[tc_entity_id],
                preview_hash=preview["preview_hash"], approved_by=user["id"],
            )
        assert exc_info.value.existing["automation_suite_id"] == first["suite_id"]
        suites = await _database.get_automation_suites(project["id"])
        assert len(suites) == 1
        assert suites[0]["name"] == "Original Name"

    async def test_different_selection_same_job_conflicts(self, tmp_path):
        user, _token = await _make_user()
        project = await create_project(user["id"], "Conflict Project", "Acme", ["Payroll", "Benefits"])
        tc_a = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        tc_b = await _seed_kg_candidate(project["id"], "Benefits", "Run Benefits Enrollment Check")
        await _seed_active_definition(project["id"], tc_a, user["id"])
        await _seed_active_definition(project["id"], tc_b, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
            {"module_name": "Benefits", "severity": "High", "impact_description": "y", "key_changes": []},
        ])

        from core.regression_suite_lineage import (
            build_preview, approve_regression_suite, RegressionSuiteAlreadyExistsError,
        )
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])

        first = await approve_regression_suite(
            analysis=analysis, impact_job_id=job_id, project_id=project["id"],
            name="First Suite", description="", selected_tc_entity_ids=[tc_a],
            preview_hash=preview["preview_hash"], approved_by=user["id"],
        )
        with pytest.raises(RegressionSuiteAlreadyExistsError) as exc_info:
            await approve_regression_suite(
                analysis=analysis, impact_job_id=job_id, project_id=project["id"],
                name="Second Suite (different selection)", description="",
                selected_tc_entity_ids=[tc_a, tc_b],
                preview_hash=preview["preview_hash"], approved_by=user["id"],
            )
        assert exc_info.value.existing["automation_suite_id"] == first["suite_id"]
        suites = await _database.get_automation_suites(project["id"])
        assert len(suites) == 1  # only the first suite was ever created

    async def test_concurrent_identical_approvals_produce_one_suite(self, tmp_path):
        user, _token = await _make_user()
        project = await create_project(user["id"], "Concurrent Identical Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])

        from core.regression_suite_lineage import build_preview, approve_regression_suite
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])

        kwargs = dict(analysis=analysis, impact_job_id=job_id, project_id=project["id"],
                      name="Concurrent Suite", description="", selected_tc_entity_ids=[tc_entity_id],
                      preview_hash=preview["preview_hash"], approved_by=user["id"])
        results = await asyncio.gather(
            approve_regression_suite(**kwargs), approve_regression_suite(**kwargs),
            approve_regression_suite(**kwargs),
            return_exceptions=True,
        )
        succeeded = [r for r in results if not isinstance(r, Exception)]
        assert len(succeeded) == 3  # identical retries are all successful (idempotent)
        suite_ids = {r["suite_id"] for r in succeeded}
        assert len(suite_ids) == 1
        suites = await _database.get_automation_suites(project["id"])
        assert len(suites) == 1

    async def test_concurrent_approvals_with_different_selections_one_wins_rest_conflict(self, tmp_path):
        """Item #5 — unlike the identical-retry case above, two GENUINELY
        different selections racing for the same job must produce exactly
        ONE suite; every loser gets RegressionSuiteAlreadyExistsError
        (never a second suite, never a silent partial success)."""
        user, _token = await _make_user()
        project = await create_project(user["id"], "Concurrent Different Project", "Acme", ["Payroll", "Benefits"])
        tc_a = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        tc_b = await _seed_kg_candidate(project["id"], "Benefits", "Run Benefits Enrollment Check")
        await _seed_active_definition(project["id"], tc_a, user["id"])
        await _seed_active_definition(project["id"], tc_b, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
            {"module_name": "Benefits", "severity": "High", "impact_description": "y", "key_changes": []},
        ])

        from core.regression_suite_lineage import (
            build_preview, approve_regression_suite, RegressionSuiteAlreadyExistsError,
        )
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])

        results = await asyncio.gather(
            approve_regression_suite(
                analysis=analysis, impact_job_id=job_id, project_id=project["id"],
                name="Selection A", description="", selected_tc_entity_ids=[tc_a],
                preview_hash=preview["preview_hash"], approved_by=user["id"],
            ),
            approve_regression_suite(
                analysis=analysis, impact_job_id=job_id, project_id=project["id"],
                name="Selection B", description="", selected_tc_entity_ids=[tc_b],
                preview_hash=preview["preview_hash"], approved_by=user["id"],
            ),
            approve_regression_suite(
                analysis=analysis, impact_job_id=job_id, project_id=project["id"],
                name="Selection AB", description="", selected_tc_entity_ids=[tc_a, tc_b],
                preview_hash=preview["preview_hash"], approved_by=user["id"],
            ),
            return_exceptions=True,
        )
        succeeded = [r for r in results if not isinstance(r, Exception)]
        conflicts = [r for r in results if isinstance(r, RegressionSuiteAlreadyExistsError)]
        assert len(succeeded) == 1
        assert len(conflicts) == 2
        suites = await _database.get_automation_suites(project["id"])
        assert len(suites) == 1  # exactly one suite survives the race, never zero, never more than one

    async def test_unrelated_integrity_error_with_matching_lineage_still_propagates(self, tmp_path, monkeypatch):
        """Item #5 — an unrelated IntegrityError must propagate, never be
        silently reinterpreted as the expected UNIQUE(impact_job_id)
        conflict. No lineage row exists yet for this job (the upfront
        fast-path in approve_regression_suite() correctly finds nothing
        and falls through to a fresh create attempt) — the patched DB
        function raises a CHECK-constraint error instead, proving the
        message-content check (core/regression_suite_lineage.py's
        _LINEAGE_UNIQUE_CONSTRAINT_MARKER), not "any IntegrityError", is
        what gates the idempotent-replay reinterpretation."""
        user, _token = await _make_user()
        project = await create_project(user["id"], "Unrelated Integrity Error Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])

        from core.regression_suite_lineage import build_preview, approve_regression_suite
        import aiosqlite as _aiosqlite
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])

        async def _raise_unrelated(*a, **k):
            raise _aiosqlite.IntegrityError("CHECK constraint failed: some_unrelated_column")
        monkeypatch.setattr(_database, "create_regression_suite_with_lineage", _raise_unrelated)

        with pytest.raises(_aiosqlite.IntegrityError, match="some_unrelated_column"):
            await approve_regression_suite(
                analysis=analysis, impact_job_id=job_id, project_id=project["id"],
                name="First Approval", description="", selected_tc_entity_ids=[tc_entity_id],
                preview_hash=preview["preview_hash"], approved_by=user["id"],
            )
        assert await _database.get_regression_suite_lineage(job_id, project["id"]) is None


class TestLineageImmutability:
    """Item #5 — the DB-level trg_irsl_no_update/trg_irsl_no_delete
    triggers must reject a direct UPDATE/DELETE even from a caller that
    bypasses create_regression_suite_with_lineage() entirely (a script, a
    future migration) — append-only is enforced at the schema layer, not
    only by application-code convention."""

    async def test_direct_update_rejected(self, tmp_path):
        user, _token = await _make_user()
        project = await create_project(user["id"], "Immutable Update Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        from core.regression_suite_lineage import build_preview, approve_regression_suite
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])
        await approve_regression_suite(
            analysis=analysis, impact_job_id=job_id, project_id=project["id"],
            name="Immutable Suite", description="", selected_tc_entity_ids=[tc_entity_id],
            preview_hash=preview["preview_hash"], approved_by=user["id"],
        )

        import aiosqlite as _aiosqlite
        async with _database._repo.connection(_database.DatabaseDomain.AUTOMATION) as conn:
            with pytest.raises(_aiosqlite.IntegrityError, match="append-only"):
                await conn.execute(
                    "UPDATE impact_regression_suite_lineage SET approved_by=? WHERE impact_job_id=?",
                    (999, job_id),
                )

    async def test_direct_delete_rejected(self, tmp_path):
        user, _token = await _make_user()
        project = await create_project(user["id"], "Immutable Delete Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        from core.regression_suite_lineage import build_preview, approve_regression_suite
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])
        await approve_regression_suite(
            analysis=analysis, impact_job_id=job_id, project_id=project["id"],
            name="Immutable Suite", description="", selected_tc_entity_ids=[tc_entity_id],
            preview_hash=preview["preview_hash"], approved_by=user["id"],
        )

        import aiosqlite as _aiosqlite
        async with _database._repo.connection(_database.DatabaseDomain.AUTOMATION) as conn:
            with pytest.raises(_aiosqlite.IntegrityError, match="append-only"):
                await conn.execute(
                    "DELETE FROM impact_regression_suite_lineage WHERE impact_job_id=?", (job_id,)
                )
        # Confirm the row genuinely survives — the trigger firing isn't
        # enough on its own if the DELETE somehow still went through.
        lineage = await _database.get_regression_suite_lineage(job_id, project["id"])
        assert lineage is not None


class TestRegressionSuiteRouteAuthorization:
    @staticmethod
    async def _post(path, token, body=None):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            return await c.post(path, json=body or {}, headers={"Authorization": f"Bearer {token}"})

    @staticmethod
    async def _get(path, token):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            return await c.get(path, headers={"Authorization": f"Bearer {token}"})

    async def test_preview_rejects_job_with_no_project(self, tmp_path):
        user, token = await _make_user(role="project_admin")
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], None, [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        project = await create_project(user["id"], "Some Project", "Acme", ["Payroll"])
        res = await self._post(f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", token)
        assert res.status_code == 422  # "this job has no associated project" — rejected before any project match check

    async def test_preview_rejects_cross_project_job(self, tmp_path):
        owner, owner_token = await _make_user(role="project_admin")
        project_a = await create_project(owner["id"], "Project A", "Acme", ["Payroll"])
        project_b = await create_project(owner["id"], "Project B", "Acme", ["Payroll"])
        job_id = await _seed_completed_impact_job(tmp_path, owner["id"], project_a["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        # Attempt to reach project A's job via project B's URL.
        res = await self._post(f"/api/copilot/projects/{project_b['id']}/impact-jobs/{job_id}/regression-suite/preview", owner_token)
        assert res.status_code == 404

    async def test_preview_rejects_non_owner(self, tmp_path):
        owner, _owner_token = await _make_user(role="project_admin")
        other, other_token = await _make_user(role="project_admin")
        project = await create_project(owner["id"], "Owner Only Project", "Acme", ["Payroll"])
        job_id = await _seed_completed_impact_job(tmp_path, owner["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        res = await self._post(f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", other_token)
        assert res.status_code == 404  # get_project(project_id, other_user_id) finds nothing

    async def test_preview_rejects_incomplete_job(self, tmp_path):
        user, token = await _make_user(role="project_admin")
        project = await create_project(user["id"], "Incomplete Job Project", "Acme", ["Payroll"])
        job_id = str(uuid.uuid4())
        job = _app.Job(job_id=job_id, job_type=_app.JobType.IMPACT_ANALYSIS,
                       status=_app.JobStatus.ANALYZING, project_id=project["id"])
        await _database.upsert_job(job, user["id"])
        res = await self._post(f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", token)
        assert res.status_code == 409

    async def test_preview_rejects_wrong_job_type(self, tmp_path):
        user, token = await _make_user(role="project_admin")
        project = await create_project(user["id"], "Wrong Type Project", "Acme", ["Payroll"])
        job_id = str(uuid.uuid4())
        job = _app.Job(job_id=job_id, job_type=_app.JobType.TEST_GENERATION,
                       status=_app.JobStatus.COMPLETE, project_id=project["id"])
        await _database.upsert_job(job, user["id"])
        res = await self._post(f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", token)
        assert res.status_code == 404

    async def test_full_preview_then_approve_route_roundtrip(self, tmp_path):
        user, token = await _make_user(role="project_admin")
        project = await create_project(user["id"], "Roundtrip Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])

        preview_res = await self._post(f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", token)
        assert preview_res.status_code == 200, preview_res.text
        preview = preview_res.json()
        assert preview["automation_ready"][0]["tc_entity_id"] == tc_entity_id

        approve_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve", token,
            body={"name": "Route Roundtrip Suite", "description": "", "selected_tc_entity_ids": [tc_entity_id],
                  "preview_hash": preview["preview_hash"]},
        )
        assert approve_res.status_code == 201, approve_res.text
        suite_id = approve_res.json()["suite_id"]

        # Approving does NOT run the suite (requirement #4/#9 — no auto-run).
        suites = await _database.get_automation_suites(project["id"])
        assert suites[0]["last_run_id"] is None

        get_res = await self._get(f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite", token)
        assert get_res.status_code == 200
        assert get_res.json()["lineage"]["automation_suite_id"] == suite_id

    async def test_approve_rejects_selection_outside_preview_candidates(self, tmp_path):
        user, token = await _make_user(role="project_admin")
        project = await create_project(user["id"], "Smuggled Id Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        preview_res = await self._post(f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", token)
        preview = preview_res.json()

        approve_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve", token,
            body={"name": "Smuggled", "description": "", "selected_tc_entity_ids": ["tc_not_in_preview_at_all"],
                  "preview_hash": preview["preview_hash"]},
        )
        assert approve_res.status_code == 422

    async def test_approve_rejects_unknown_fields_and_oversized_selection(self, tmp_path):
        user, token = await _make_user(role="project_admin")
        project = await create_project(user["id"], "Strict Model Project", "Acme", ["Payroll"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve", token,
            body={"name": "X", "selected_tc_entity_ids": ["a"], "preview_hash": "x" * 64,
                  "unexpected_field": "sneaky"},
        )
        assert res.status_code == 422

        res2 = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve", token,
            body={"name": "X", "selected_tc_entity_ids": [], "preview_hash": "x" * 64},
        )
        assert res2.status_code == 422  # empty selection rejected by the model (min_length=1)

        res3 = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve", token,
            body={"name": "X", "selected_tc_entity_ids": ["dup", "dup"], "preview_hash": "x" * 64},
        )
        assert res3.status_code == 422  # duplicate ids rejected


class TestActiveUniquenessInvariantReadiness:
    """Second follow-up review requirement #2 — the partial UNIQUE INDEX
    enforcing 'at most one ACTIVE executable_test_definitions row per
    (project_id, tc_entity_id)' must fail CLOSED, not open, when it cannot
    be established. Regression-suite preview/approve must be disabled
    (503) rather than silently proceeding without the guarantee."""

    async def test_clean_startup_reports_ready_and_routes_work(self, tmp_path):
        """Baseline — _isolated_env's own init_db() call already ran with
        no duplicate data, so the flag must be True and the routes must
        work normally (regression guard against a wrongly-inverted check)."""
        assert _database.regression_suite_invariant_ready() is True
        user, token = await _make_user(role="project_admin")
        project = await create_project(user["id"], "Ready Project", "Acme", ["Payroll"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", token,
        )
        assert res.status_code == 200

    @staticmethod
    async def _post(path, token, body=None):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            return await c.post(path, json=body or {}, headers={"Authorization": f"Bearer {token}"})

    async def test_preexisting_duplicate_active_rows_leave_invariant_not_ready(self, tmp_path):
        """Simulates the real failure mode: two ACTIVE rows for the same
        (project_id, tc_entity_id) already exist when the migration runs
        (e.g. a pre-Packet-1G database, or the index was somehow dropped).
        Re-running the migration must find them, skip (re-)creating the
        index, and leave the readiness flag False — never silently True."""
        user, token = await _make_user(role="project_admin")
        project = await create_project(user["id"], "Duplicate Rows Project", "Acme", ["Payroll"])
        tc_entity_id = f"tc_{uuid.uuid4().hex[:8]}"

        # The index (created by _isolated_env's own init_db() call) would
        # normally reject a second ACTIVE row outright — drop it first to
        # simulate a database that never had it, or lost it.
        async with _database._repo.connection(_database.DatabaseDomain.AUTOMATION) as conn:
            await conn.execute("DROP INDEX IF EXISTS idx_etd_project_tc_active")
            await conn.commit()

        await _database.create_executable_test_definition(
            project_id=project["id"], tc_entity_id=tc_entity_id, job_id="seed-job-1", tc_id="TC-DUP-1",
            steps=[{"action": "click"}], environment_binding="FUSION_TEST", approved_by=user["id"],
        )
        # Insert a SECOND ACTIVE row for the same (project_id, tc_entity_id)
        # directly — bypassing create_executable_test_definition's own
        # supersede logic, to construct the exact duplicate state the
        # migration must detect.
        async with _database._repo.connection(_database.DatabaseDomain.AUTOMATION) as conn:
            await conn.execute(
                "INSERT INTO executable_test_definitions "
                "(project_id, tc_entity_id, job_id, tc_id, steps_json, environment_binding, "
                " status, version, approved_by, approved_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (project["id"], tc_entity_id, "seed-job-2", "TC-DUP-2", "[]", "FUSION_TEST",
                 "ACTIVE", 1, user["id"], time.time()),
            )
            await conn.commit()

        # Re-run the migration directly (mirrors what a process restart does).
        async with _database._repo.connection(_database.DatabaseDomain.AUTOMATION) as conn:
            await _database._migrate_executable_test_definitions_active_unique_index(conn)

        assert _database.regression_suite_invariant_ready() is False

        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        preview_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", token,
        )
        assert preview_res.status_code == 503

    async def test_index_creation_failure_leaves_invariant_not_ready(self, tmp_path):
        """Independent path: no duplicate data, but the CREATE UNIQUE INDEX
        statement itself fails for an unrelated reason (simulated here via
        a genuine SQLite name collision — a TABLE already using the
        index's name — rather than a mock, so this is a real database
        error, not a simulated one). Must also leave the flag False."""
        async with _database._repo.connection(_database.DatabaseDomain.AUTOMATION) as conn:
            # _isolated_env's own init_db() call already created the index
            # cleanly — drop it first so the name is free for the
            # colliding table below to actually cause a genuine failure.
            await conn.execute("DROP INDEX IF EXISTS idx_etd_project_tc_active")
            await conn.execute("CREATE TABLE idx_etd_project_tc_active (blocking_name_collision INTEGER)")
            await conn.commit()
            await _database._migrate_executable_test_definitions_active_unique_index(conn)

        assert _database.regression_suite_invariant_ready() is False

    async def test_preview_and_approve_routes_return_503_when_not_ready(self, tmp_path, monkeypatch):
        """Direct route-level proof — both routes must fail closed, not just
        the internal flag."""
        monkeypatch.setattr(_database, "_REGRESSION_SUITE_ACTIVE_UNIQUE_INDEX_READY", False)
        user, token = await _make_user(role="project_admin")
        project = await create_project(user["id"], "Not Ready Project", "Acme", ["Payroll"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        preview_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", token,
        )
        assert preview_res.status_code == 503

        approve_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve", token,
            body={"name": "Should Not Be Created", "selected_tc_entity_ids": ["tc_x"], "preview_hash": "x" * 64},
        )
        assert approve_res.status_code == 503
        suites = await _database.get_automation_suites(project["id"])
        assert suites == []


class TestImpactRegressionSuiteLineageColumnMigration:
    """Third follow-up review, requirement #3 — found via the required live
    browser walkthrough against the real, already-deployed data/portal.db:
    approval_context_hash was added to impact_regression_suite_lineage's
    CREATE TABLE statement, but every pre-existing database (created before
    that column existed) never got it, since CREATE TABLE IF NOT EXISTS is
    a no-op on a table that already exists. Every automated test's schema
    is created fresh (via the CREATE TABLE statement, which already
    includes the column), so this needs an explicit simulation of an
    OLD-shaped table to reproduce and prove the fix."""

    async def test_migration_adds_column_to_pre_existing_old_shaped_table(self):
        async with _database._repo.connection(_database.DatabaseDomain.AUTOMATION) as conn:
            # Simulate the real pre-existing table shape: no
            # approval_context_hash column at all (the exact shape the
            # live data/portal.db had before this fix).
            await conn.execute("DROP TABLE impact_regression_suite_lineage")
            await conn.execute("""
                CREATE TABLE impact_regression_suite_lineage (
                    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
                    impact_job_id           TEXT    NOT NULL,
                    project_id              INTEGER NOT NULL,
                    automation_suite_id     INTEGER NOT NULL,
                    preview_hash            TEXT    NOT NULL,
                    selected_ids_hash       TEXT    NOT NULL,
                    selection_reason_json   TEXT    NOT NULL,
                    excluded_json           TEXT    NOT NULL DEFAULT '[]',
                    approved_by             INTEGER NOT NULL,
                    approved_at             REAL    NOT NULL
                )
            """)
            await conn.commit()
            async with conn.execute("PRAGMA table_info(impact_regression_suite_lineage)") as cur:
                cols_before = {r[1] for r in await cur.fetchall()}
            assert "approval_context_hash" not in cols_before

            await _database._migrate_impact_regression_suite_lineage_approval_context_hash(conn)

            async with conn.execute("PRAGMA table_info(impact_regression_suite_lineage)") as cur:
                cols_after = {r[1] for r in await cur.fetchall()}
            assert "approval_context_hash" in cols_after

    async def test_migration_is_idempotent_on_already_migrated_table(self):
        """_isolated_env's own init_db() call already ran this migration
        once (the table has the column from CREATE TABLE already) —
        running it again must not raise 'duplicate column'."""
        async with _database._repo.connection(_database.DatabaseDomain.AUTOMATION) as conn:
            await _database._migrate_impact_regression_suite_lineage_approval_context_hash(conn)
            await _database._migrate_impact_regression_suite_lineage_approval_context_hash(conn)

    async def test_full_approve_flow_succeeds_end_to_end_after_migration(self, tmp_path):
        """The actual bug this migration fixes: BEFORE the fix, EVERY
        approval against a table in the old shape raised a bare
        sqlite3.OperationalError (uncaught, surfaced as a 500) the instant
        create_regression_suite_with_lineage tried to INSERT
        approval_context_hash into a column that didn't exist. Proves the
        real end-to-end route now succeeds against that exact starting
        shape."""
        async with _database._repo.connection(_database.DatabaseDomain.AUTOMATION) as conn:
            await conn.execute("DROP TABLE impact_regression_suite_lineage")
            await conn.execute("""
                CREATE TABLE impact_regression_suite_lineage (
                    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
                    impact_job_id           TEXT    NOT NULL,
                    project_id              INTEGER NOT NULL,
                    automation_suite_id     INTEGER NOT NULL,
                    preview_hash            TEXT    NOT NULL,
                    selected_ids_hash       TEXT    NOT NULL,
                    selection_reason_json   TEXT    NOT NULL,
                    excluded_json           TEXT    NOT NULL DEFAULT '[]',
                    approved_by             INTEGER NOT NULL,
                    approved_at             REAL    NOT NULL
                )
            """)
            await conn.commit()
            await _database._migrate_impact_regression_suite_lineage_approval_context_hash(conn)

        user, _token = await _make_user()
        project = await create_project(user["id"], "Post-Migration Approve Project", "Acme", ["Payroll"])
        tc_entity_id = await _seed_kg_candidate(project["id"], "Payroll", "Run Payroll Batch Validation")
        await _seed_active_definition(project["id"], tc_entity_id, user["id"])
        job_id = await _seed_completed_impact_job(tmp_path, user["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])

        from core.regression_suite_lineage import build_preview, approve_regression_suite
        with open(tmp_path / "outputs" / f"{job_id}.json") as f:
            analysis = json.load(f)["analysis"]
        preview = await build_preview(analysis, job_id, project["id"])

        result = await approve_regression_suite(
            analysis=analysis, impact_job_id=job_id, project_id=project["id"],
            name="Post-Migration Suite", description="", selected_tc_entity_ids=[tc_entity_id],
            preview_hash=preview["preview_hash"], approved_by=user["id"],
        )
        assert result["idempotent_replay"] is False
        assert result["suite_id"]


class TestPermissionAlignment:
    """Second follow-up review requirement #4 — the Impact Detail CTA is
    active based on role alone, but the backend used to require strict
    OWNER-scoped project access for preview too, so an org_admin with real
    org-wide visibility (the same visibility core.database.
    get_project_for_user/get_visible_projects already grant everywhere
    else) would see an enabled action and get a bare 404. Fix: preview (and
    the read-only lineage-lookup route) now use org-visibility; approval
    stays strictly owner-scoped, protected separately. Covers: owner,
    project-admin (non-owner, same org), org-admin (non-owner, same org),
    ordinary/viewer user, and cross-org — each against BOTH preview and
    approve, since the two routes are now deliberately asymmetric."""

    @staticmethod
    async def _post(path, token, body=None):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            return await c.post(path, json=body or {}, headers={"Authorization": f"Bearer {token}"})

    async def _setup(self, tmp_path, owner_org_id=100):
        owner, owner_token = await _make_user(role="project_admin", org_id=owner_org_id)
        project = await create_project(owner["id"], "Permission Alignment Project", "Acme", ["Payroll"],
                                        org_id=owner_org_id)
        job_id = await _seed_completed_impact_job(tmp_path, owner["id"], project["id"], [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ])
        return owner, owner_token, project, job_id

    async def test_owner_can_preview_and_approve(self, tmp_path):
        owner, owner_token, project, job_id = await self._setup(tmp_path)
        preview_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", owner_token,
        )
        assert preview_res.status_code == 200
        # Third follow-up review item #1 — the owner is the one case where
        # the server-derived field must say approval IS allowed.
        assert preview_res.json()["can_approve"] is True
        assert preview_res.json()["approval_restriction_reason"] is None
        approve_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve", owner_token,
            body={"name": "Owner Suite", "selected_tc_entity_ids": [], "preview_hash": "x" * 64},
        )
        # 422 (empty selection) — proves auth passed and we reached model/business validation, not a 404.
        assert approve_res.status_code == 422

    async def test_project_admin_same_org_non_owner_cannot_preview_or_approve(self, tmp_path):
        """A project_admin role does NOT get org-wide visibility anywhere
        else in this codebase (core.database._project_visibility_where) —
        this fix must not accidentally grant it here either."""
        owner, _owner_token, project, job_id = await self._setup(tmp_path, owner_org_id=200)
        other, other_token = await _make_user(role="project_admin", org_id=200)
        preview_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", other_token,
        )
        assert preview_res.status_code == 404
        approve_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve", other_token,
            body={"name": "X", "selected_tc_entity_ids": ["tc_x"], "preview_hash": "x" * 64},
        )
        assert approve_res.status_code == 404

    async def test_org_admin_same_org_non_owner_rejected_without_membership(self, tmp_path):
        """G1-1 Step 3 — same-org org_admin access alone is no longer
        sufficient for preview either; explicit project membership is
        required (see CLAUDE.md's Tenant-Scope Enforcement section)."""
        owner, _owner_token, project, job_id = await self._setup(tmp_path, owner_org_id=300)
        org_admin, org_admin_token = await _make_user(role="org_admin", org_id=300)
        preview_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview",
            org_admin_token,
        )
        assert preview_res.status_code == 404

    async def test_org_admin_with_membership_can_preview_but_not_approve(self, tmp_path):
        """The exact mismatch item #4 named: an org_admin sees the CTA
        (role check passes) and, once explicitly added as a project member,
        must genuinely be able to preview — but approval remains
        owner-scoped, so the SAME org_admin still cannot approve someone
        else's project's suite."""
        owner, _owner_token, project, job_id = await self._setup(tmp_path, owner_org_id=301)
        org_admin, org_admin_token = await _make_user(role="org_admin", org_id=301)
        await _database.add_project_member(project["id"], org_admin["id"])
        preview_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview",
            org_admin_token,
        )
        assert preview_res.status_code == 200
        # Third follow-up review item #1 — this is the exact mismatch case:
        # the org_admin CAN see the preview but must be told, by the server,
        # that they cannot approve it — not left to discover that via a 404
        # after clicking a role-enabled button.
        preview_body = preview_res.json()
        assert preview_body["can_approve"] is False
        assert isinstance(preview_body["approval_restriction_reason"], str) and preview_body["approval_restriction_reason"]
        approve_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve",
            org_admin_token,
            body={"name": "X", "selected_tc_entity_ids": ["tc_x"], "preview_hash": "x" * 64},
        )
        assert approve_res.status_code == 404  # protected separately — membership never implies approval

    async def test_forged_can_approve_field_in_approve_request_is_rejected(self, tmp_path):
        """A hostile/forged frontend cannot smuggle a client-supplied
        `can_approve` (or any other unrecognized) field into the approve
        request to influence server behavior — RegressionSuiteApprove's
        `extra=\"forbid\"` rejects it outright, and even if it were silently
        ignored, the route never reads anything but the authenticated
        user's own identity to decide ownership."""
        owner, _owner_token, project, job_id = await self._setup(tmp_path, owner_org_id=300)
        org_admin, org_admin_token = await _make_user(role="org_admin", org_id=300)
        approve_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve",
            org_admin_token,
            body={
                "name": "Forged", "selected_tc_entity_ids": ["tc_x"], "preview_hash": "x" * 64,
                "can_approve": True,
            },
        )
        assert approve_res.status_code == 422  # unknown field rejected before any business logic runs

    async def test_org_admin_no_org_id_falls_back_to_owner_only(self, tmp_path):
        """core.database._project_visibility_where's own documented rule:
        an org_admin whose org_id IS NULL gets owner-only, never org-wide —
        this fix must preserve that, not accidentally broaden it."""
        owner, _owner_token, project, job_id = await self._setup(tmp_path, owner_org_id=400)
        org_admin_no_org, token = await _make_user(role="org_admin", org_id=None)
        preview_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", token,
        )
        assert preview_res.status_code == 404

    async def test_ordinary_viewer_user_cannot_preview_or_approve(self, tmp_path):
        owner, _owner_token, project, job_id = await self._setup(tmp_path, owner_org_id=500)
        viewer, viewer_token = await _make_user(role="viewer", org_id=500)
        preview_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", viewer_token,
        )
        assert preview_res.status_code == 403  # role gate rejects before any project-visibility check
        approve_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve", viewer_token,
            body={"name": "X", "selected_tc_entity_ids": ["tc_x"], "preview_hash": "x" * 64},
        )
        assert approve_res.status_code == 403

    async def test_cross_org_admin_cannot_preview_or_approve(self, tmp_path):
        """An org_admin in a DIFFERENT org must never see another org's
        project via the relaxed preview visibility."""
        owner, _owner_token, project, job_id = await self._setup(tmp_path, owner_org_id=600)
        cross_org_admin, token = await _make_user(role="org_admin", org_id=601)
        preview_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", token,
        )
        assert preview_res.status_code == 404
        approve_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve", token,
            body={"name": "X", "selected_tc_entity_ids": ["tc_x"], "preview_hash": "x" * 64},
        )
        assert approve_res.status_code == 404

    async def test_super_admin_can_preview_but_not_approve_others_project(self, tmp_path):
        owner, _owner_token, project, job_id = await self._setup(tmp_path, owner_org_id=700)
        super_admin, token = await _make_user(role="super_admin")
        preview_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/preview", token,
        )
        assert preview_res.status_code == 200
        # A super_admin sees everything but still is not THIS project's
        # owner — can_approve must be False even for the most privileged role.
        preview_body = preview_res.json()
        assert preview_body["can_approve"] is False
        assert isinstance(preview_body["approval_restriction_reason"], str) and preview_body["approval_restriction_reason"]
        approve_res = await self._post(
            f"/api/copilot/projects/{project['id']}/impact-jobs/{job_id}/regression-suite/approve", token,
            body={"name": "X", "selected_tc_entity_ids": ["tc_x"], "preview_hash": "x" * 64},
        )
        assert approve_res.status_code == 404
