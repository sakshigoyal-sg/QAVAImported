"""
Packet UX-1 Part 2, Packet C — the release-assurance half of the attention
queue (core.evidence_engine.get_release_assurance_attention_items): real
environment blockers and real automation-suite execution failures, merged
into the existing project attention queue by app.py's route. Isolated
temp-DB pattern, matching tests/test_automation_operations_packet_a.py.
"""
import time
import uuid

import pytest

import core.database as _database
import core.settings as _settings
from core.database import (
    init_db, create_user_with_role, create_project, create_execution_run,
    set_run_suite_run_id, complete_execution_run, create_automation_suite,
    create_executable_test_definition, set_suite_last_run, create_environment_profile,
    approve_environment_profile, set_environment_profile_active,
)
from core.evidence_engine import get_release_assurance_attention_items, _SEVERITY_RANK

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_release_assurance_attention_queue.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


async def _make_user_and_project():
    user = await create_user_with_role(
        f"attn-{uuid.uuid4().hex[:8]}@example.com", "attn", "not-a-real-hash", role="project_admin",
    )
    project = await create_project(user["id"], "Attention Queue Project", "Acme", ["Payroll"])
    return user, project


class TestEnvironmentBlockers:

    async def test_no_environments_yields_no_items(self):
        _, project = await _make_user_and_project()
        items = await get_release_assurance_attention_items(project["id"])
        assert items == []

    async def test_inactive_environment_is_a_blocker(self):
        user, project = await _make_user_and_project()
        profile = await create_environment_profile(
            project_id=project["id"], organization_id=None, name="FUSION_UAT", environment_type="test",
            oracle_base_url="https://fusion.example.test", oracle_release="26C", credential_ref="cred_1",
            capability_level="L3", allowed_adapter="playwright_fusion_v1", allowed_action_classes=[],
            created_by=user["id"],
        )
        await set_environment_profile_active(project["id"], profile["id"], False, user["id"])
        items = await get_release_assurance_attention_items(project["id"])
        assert len(items) == 1
        assert items[0]["status"] == "ENVIRONMENT_BLOCKED"
        assert "deactivated" in items[0]["reason"]

    async def test_never_approved_environment_is_a_blocker(self):
        user, project = await _make_user_and_project()
        await create_environment_profile(
            project_id=project["id"], organization_id=None, name="FUSION_TEST", environment_type="test",
            oracle_base_url="https://fusion.example.test", oracle_release="26C", credential_ref="cred_1",
            capability_level="L3", allowed_adapter="playwright_fusion_v1", allowed_action_classes=[],
            created_by=user["id"],
        )
        items = await get_release_assurance_attention_items(project["id"])
        assert len(items) == 1
        assert "never explicitly approved" in items[0]["reason"]

    async def test_approval_expiring_soon_is_a_blocker(self):
        user, project = await _make_user_and_project()
        profile = await create_environment_profile(
            project_id=project["id"], organization_id=None, name="FUSION_UAT", environment_type="test",
            oracle_base_url="https://fusion.example.test", oracle_release="26C", credential_ref="cred_1",
            capability_level="L3", allowed_adapter="playwright_fusion_v1", allowed_action_classes=[],
            created_by=user["id"],
        )
        await approve_environment_profile(project["id"], profile["id"], user["id"], time.time() + 3600)
        items = await get_release_assurance_attention_items(project["id"])
        assert len(items) == 1
        assert "expires in" in items[0]["reason"]

    async def test_fully_approved_environment_is_not_a_blocker(self):
        user, project = await _make_user_and_project()
        profile = await create_environment_profile(
            project_id=project["id"], organization_id=None, name="FUSION_UAT", environment_type="test",
            oracle_base_url="https://fusion.example.test", oracle_release="26C", credential_ref="cred_1",
            capability_level="L3", allowed_adapter="playwright_fusion_v1", allowed_action_classes=[],
            created_by=user["id"],
        )
        await approve_environment_profile(project["id"], profile["id"], user["id"], time.time() + 86400 * 365)
        items = await get_release_assurance_attention_items(project["id"])
        assert items == []


class TestSuiteExecutionFailures:

    async def test_suite_never_run_is_not_flagged(self):
        user, project = await _make_user_and_project()
        defn = await create_executable_test_definition(
            project_id=project["id"], tc_entity_id="tc1", job_id="seed-job", tc_id="TC-1",
            steps=[{"action": "click"}], environment_binding="FUSION_TEST", approved_by=user["id"],
        )
        await create_automation_suite(
            project_id=project["id"], name="Suite", description="", scope_label="test",
            test_definition_ids=[defn["id"]],
        )
        items = await get_release_assurance_attention_items(project["id"])
        assert items == []

    async def test_real_execution_failure_is_flagged(self):
        user, project = await _make_user_and_project()
        defn = await create_executable_test_definition(
            project_id=project["id"], tc_entity_id="tc1", job_id="seed-job", tc_id="TC-1",
            steps=[{"action": "click"}], environment_binding="FUSION_TEST", approved_by=user["id"],
        )
        suite = await create_automation_suite(
            project_id=project["id"], name="Failing Suite", description="", scope_label="test",
            test_definition_ids=[defn["id"]],
        )
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        suite_run_id = f"suiterun_{uuid.uuid4().hex[:10]}"
        await create_execution_run(
            run_id=run_id, project_id=project["id"], tc_entity_id="tc1", job_id="seed-job",
            tc_id="TC-1", environment="FUSION_TEST", oracle_release="26C", adapter="playwright_fusion_v1",
            triggered_by=user["id"],
        )
        await set_run_suite_run_id(run_id, suite_run_id)
        await complete_execution_run(run_id, "FAILED", trace_path="x")
        await set_suite_last_run(suite["id"], suite_run_id)

        items = await get_release_assurance_attention_items(project["id"])
        assert len(items) == 1
        assert items[0]["status"] == "SUITE_EXECUTION_FAILURE"
        assert items[0]["name"] == "Failing Suite"

    async def test_mock_simulation_is_not_flagged_as_a_real_failure(self):
        """A failed MOCK run must never surface as a release-blocking
        SUITE_EXECUTION_FAILURE — that state only exists for the real
        adapter (see _classify_execution_rows)."""
        user, project = await _make_user_and_project()
        defn = await create_executable_test_definition(
            project_id=project["id"], tc_entity_id="tc1", job_id="seed-job", tc_id="TC-1",
            steps=[{"action": "click"}], environment_binding="FUSION_TEST", approved_by=user["id"],
        )
        suite = await create_automation_suite(
            project_id=project["id"], name="Mock Suite", description="", scope_label="test",
            test_definition_ids=[defn["id"]],
        )
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        suite_run_id = f"suiterun_{uuid.uuid4().hex[:10]}"
        await create_execution_run(
            run_id=run_id, project_id=project["id"], tc_entity_id="tc1", job_id="seed-job",
            tc_id="TC-1", environment="FUSION_TEST", oracle_release="26C", adapter="mock_v1",
            triggered_by=user["id"],
        )
        await set_run_suite_run_id(run_id, suite_run_id)
        await complete_execution_run(run_id, "FAILED", trace_path="x")
        await set_suite_last_run(suite["id"], suite_run_id)

        items = await get_release_assurance_attention_items(project["id"])
        assert items == []


async def test_severity_rank_puts_release_assurance_items_ahead_of_test_case_items():
    assert _SEVERITY_RANK["ENVIRONMENT_BLOCKED"] < _SEVERITY_RANK["UNKNOWN_REQUIRES_REVIEW"]
    assert _SEVERITY_RANK["SUITE_EXECUTION_FAILURE"] < _SEVERITY_RANK["UNKNOWN_REQUIRES_REVIEW"]
