"""
Wave 3 Packet 3.6 (ADR-070) — tests for core/flow_execution_engine.py.

Isolated temp-DB pattern matching tests/test_flow_execution_gate.py. Runs
through MockAdapter (ENABLE_FUSION_EXECUTION defaults false in every test
environment) — the deliberate "no live Oracle sandbox" demo mode this
packet builds.
"""
import uuid

import pytest

import core.automation_flow_engine as engine
import core.database as _database
from core.database import create_project, create_user_with_role, init_db
from core.flow_execution_engine import execute_flow_version, flow_version_tc_entity_id

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_flow_execution_engine_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def ctx(_temp_db):
    await init_db()
    user = await create_user_with_role(
        f"exectest-{uuid.uuid4().hex[:8]}@example.com", "exectest", "not-a-real-hash", role="project_admin",
    )
    proj = await create_project(user["id"], "Project A", "Acme", ["Receiving"])
    return {"user_id": user["id"], "project_id": proj["id"]}


async def _active_version(ctx, steps=None):
    flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
    v = await engine.create_initial_draft(
        ctx["project_id"], flow["id"], ctx["user_id"],
        steps=steps or [{"action": "click", "target": "#btn"}],
    )
    v = await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
    v = await engine.approve_version(ctx["project_id"], v["id"], ctx["user_id"])
    v = await engine.activate_version(ctx["project_id"], v["id"], ctx["user_id"])
    return v


class TestExecuteFlowVersion:
    async def test_active_version_without_assertions_is_not_verified(self, ctx):
        # Automation Studio defect G1: steps that all ran but verified nothing never PASS.
        v = await _active_version(ctx, steps=[
            {"action": "click", "target": "#btn"}, {"action": "fill", "target": "#field", "value": "x"},
        ])
        result = await execute_flow_version(ctx["project_id"], v["id"], str(uuid.uuid4()), ctx["user_id"])
        assert result["overall_status"] == "NOT_VERIFIED"

    async def test_active_version_runs_through_mock_adapter_and_passes(self, ctx):
        v = await _active_version(ctx, steps=[
            {"action": "click", "target": "#btn"}, {"action": "assert_visible", "target": "#done"},
        ])
        run_id = str(uuid.uuid4())
        result = await execute_flow_version(ctx["project_id"], v["id"], run_id, ctx["user_id"])
        assert result["overall_status"] == "PASSED"
        assert result["run_id"] == run_id
        assert result["flow_id"] == v["flow_id"]
        assert result["version_id"] == v["id"]
        assert result["adapter_name"] == "mock_v1"
        assert len(result["step_results"]) == 2
        assert len(result["steps"]) == 2

    async def test_tc_entity_id_is_synthetic_and_distinguishable(self, ctx):
        v = await _active_version(ctx)
        tc_id = flow_version_tc_entity_id(v["flow_id"], v["id"])
        assert tc_id == f"flow_version:{v['flow_id']}:{v['id']}"
        assert tc_id.startswith("flow_version:")

    async def test_nonexistent_version_raises_value_error(self, ctx):
        with pytest.raises(ValueError, match="not found"):
            await execute_flow_version(ctx["project_id"], 999999, str(uuid.uuid4()), ctx["user_id"])

    async def test_draft_version_is_aborted_by_the_gate_not_run(self, ctx):
        """A DRAFT version must never reach the adapter — the gate rejects
        it before run_execution() is ever called, and the result reflects
        that as ABORTED rather than PASSED/FAILED."""
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"],
                                               steps=[{"action": "click", "target": "#btn"}])
        run_id = str(uuid.uuid4())
        result = await execute_flow_version(ctx["project_id"], v["id"], run_id, ctx["user_id"])
        assert result["overall_status"] == "ABORTED"
        assert "not ACTIVE" in result["observed_message"]
        assert result["step_results"] == []

    async def test_gate_rejection_writes_an_audit_log_entry(self, ctx):
        """Regression test: a blocked execution attempt must be audited,
        same posture as app.py::run_execution_job's capability-gate
        rejection branch — verifies the triggered_by param is actually
        wired to something, not accepted-and-ignored."""
        from core.audit import get_audit_log

        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"],
                                               steps=[{"action": "click", "target": "#btn"}])
        run_id = str(uuid.uuid4())
        await execute_flow_version(ctx["project_id"], v["id"], run_id, ctx["user_id"])

        entries = await get_audit_log(project_id=str(ctx["project_id"]))
        matching = [e for e in entries if e.get("resource_id") == run_id]
        assert len(matching) == 1
        assert matching[0]["user_id"] == ctx["user_id"]
        assert matching[0]["event"] == "permission_denied"

    async def test_mock_adapter_force_fail_step_produces_failed_status(self, ctx, monkeypatch):
        """Verifies the pipeline genuinely runs steps through the adapter's
        execute() rather than always reporting PASSED — swaps in a
        force-failing MockAdapter to prove a FAILED step actually surfaces
        as overall_status FAILED with a real failure_classification."""
        v = await _active_version(ctx, steps=[
            {"action": "click", "target": "#btn"}, {"action": "fill", "target": "#field", "value": "x"},
        ])

        import automation.mock_adapter as mock_adapter_module

        class _ForceFailAdapter(mock_adapter_module.MockAdapter):
            def __init__(self):
                super().__init__(force_fail_step=1, force_fail_message="differs from the expected value")

        monkeypatch.setattr(mock_adapter_module, "MockAdapter", _ForceFailAdapter)

        run_id = str(uuid.uuid4())
        result = await execute_flow_version(ctx["project_id"], v["id"], run_id, ctx["user_id"])
        assert result["overall_status"] == "FAILED"
        assert result["failure_classification"] == "EXPECTED_BEHAVIOR_CHANGED"
