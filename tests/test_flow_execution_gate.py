"""
Wave 3 / Packet 3.4 (ADR-068) — tests for core/flow_execution_gate.py.

Runs against an isolated temporary SQLite DB (monkeypatch
core.database.DB_PATH) — same isolation pattern as
tests/test_automation_flow_engine.py. Never touches data/portal.db.

This packet was scoped down (at explicit user direction: "actual env and
automation is not connected yet") to the pre-flight authorization gate
only — no execution runtime exists yet to test end-to-end, so these tests
exercise the gate's composition logic against constructed environment/
adapter descriptor dicts, the same way core/capability_gate.py's own tests
(tests/test_capability_gate.py) do.
"""
import time
import uuid

import pytest

import core.automation_flow_engine as engine
import core.automation_object_repository as object_repo
import core.database as _database
from core.database import create_project, create_user_with_role, init_db
from core.flow_execution_gate import authorize_flow_execution

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_flow_execution_gate_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def ctx(_temp_db):
    await init_db()
    user = await create_user_with_role(
        f"gatetest-{uuid.uuid4().hex[:8]}@example.com", "gatetest", "not-a-real-hash", role="project_admin",
    )
    proj = await create_project(user["id"], "Project A", "Acme", ["Receiving"])
    return {"user_id": user["id"], "project_id": proj["id"]}


@pytest.fixture()
async def other_project_ctx(ctx):
    proj = await create_project(ctx["user_id"], "Project B", "Widgets Inc", ["Finance"])
    return {"project_id": proj["id"]}


def _good_environment_profile():
    return {
        "is_active": True,
        "approval_expires_at": None,
        "allowed_action_classes": ["oracle_ui_write"],
        "capability_level": "L3",
    }


def _good_adapter_descriptor():
    return {
        "max_capability_level": "L3",
        "supported_actions": ["click", "fill", "navigate"],
        "evidence_types": ["screenshot"],
    }


async def _active_version(ctx, steps=None, object_refs=None):
    flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
    v = await engine.create_initial_draft(
        ctx["project_id"], flow["id"], ctx["user_id"],
        steps=steps or [{"action": "click", "target": "#btn"}], object_refs=object_refs or [],
    )
    v = await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
    v = await engine.approve_version(ctx["project_id"], v["id"], ctx["user_id"])
    v = await engine.activate_version(ctx["project_id"], v["id"], ctx["user_id"])
    return v


class TestVersionStatusGate:
    async def test_draft_version_is_rejected(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"],
                                               steps=[{"action": "click", "target": "#btn"}])
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), _good_adapter_descriptor(),
            True, "oracle_ui_write", True,
        )
        assert result.ok is False
        assert "not ACTIVE" in result.reason

    async def test_active_version_passes_the_status_check(self, ctx):
        v = await _active_version(ctx)
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), _good_adapter_descriptor(),
            True, "oracle_ui_write", True,
        )
        assert result.ok is True

    async def test_nonexistent_version_is_rejected(self, ctx):
        result = await authorize_flow_execution(
            ctx["project_id"], 999999, _good_environment_profile(), _good_adapter_descriptor(),
            True, "oracle_ui_write", True,
        )
        assert result.ok is False
        assert "not found" in result.reason


class TestActionSupportGate:
    async def test_unsupported_action_is_rejected_before_ceiling_checks(self, ctx):
        v = await _active_version(ctx, steps=[{"action": "select", "target": "#dropdown"}])
        descriptor = dict(_good_adapter_descriptor())
        descriptor["supported_actions"] = ["click", "fill"]  # no "select"
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), descriptor,
            True, "oracle_ui_write", True,
        )
        assert result.ok is False
        assert "select" in result.reason

    async def test_step_missing_action_key_is_rejected_not_silently_skipped(self, ctx):
        """Regression test for a real gap independent review found: a step
        with no 'action' key must be an explicit rejection, not silently
        excluded from the action-support diff (which would make a version
        with an unexecutable step pass as if every action were supported)."""
        v = await _active_version(ctx, steps=[{"target": "#btn"}])  # no "action" key
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), _good_adapter_descriptor(),
            True, "oracle_ui_write", True,
        )
        assert result.ok is False
        assert "no valid 'action'" in result.reason

    async def test_non_dict_step_is_rejected(self, ctx):
        v = await _active_version(ctx, steps=["not a dict"])
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), _good_adapter_descriptor(),
            True, "oracle_ui_write", True,
        )
        assert result.ok is False
        assert "no valid 'action'" in result.reason

    async def test_all_actions_supported_passes(self, ctx):
        v = await _active_version(ctx, steps=[
            {"action": "click", "target": "#a"}, {"action": "fill", "target": "#b", "value": "x"},
        ])
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), _good_adapter_descriptor(),
            True, "oracle_ui_write", True,
        )
        assert result.ok is True


class TestEvidenceCapabilityGate:
    async def test_adapter_with_no_evidence_types_is_rejected(self, ctx):
        v = await _active_version(ctx)
        descriptor = dict(_good_adapter_descriptor())
        descriptor["evidence_types"] = []
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), descriptor,
            True, "oracle_ui_write", True,
        )
        assert result.ok is False
        assert "evidence_types" in result.reason


class TestObjectReferenceGate:
    async def test_valid_same_project_object_ref_passes(self, ctx):
        obj = await object_repo.create_object(
            ctx["project_id"], "Button", "Receiving", "Receipts",
            [{"locator_type": "css", "locator_value": "#btn"}], ctx["user_id"],
        )
        v = await _active_version(ctx, object_refs=[obj["id"]])
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), _good_adapter_descriptor(),
            True, "oracle_ui_write", True,
        )
        assert result.ok is True

    async def test_object_ref_since_removed_from_project_scope_is_rejected(self, ctx, other_project_ctx):
        """Simulates re-validation catching a reference that's no longer
        valid by execution time even though it passed at submit_for_review
        (e.g. an object that existed then was somehow disassociated) — here
        modeled directly as a reference into a different project, which
        validate_object_refs must reject regardless of when it's checked."""
        obj = await object_repo.create_object(
            other_project_ctx["project_id"], "Other Project's Button", "Receiving", "Receipts",
            [{"locator_type": "css", "locator_value": "#btn"}], ctx["user_id"],
        )
        # Bypass submit_for_review's own validation by inserting the
        # cross-project ref directly via the DB layer, to isolate what
        # THIS gate checks independently at execution time.
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"],
                                               steps=[{"action": "click", "target": "#btn"}])
        await _database.update_draft_version_content(ctx["project_id"], v["id"], object_refs=[obj["id"]])
        v = await engine.get_version(ctx["project_id"], v["id"])
        await _database.update_flow_version_status(ctx["project_id"], v["id"], "IN_REVIEW", ctx["user_id"],
                                                     timestamp_field="submitted_at")
        await _database.update_flow_version_status(ctx["project_id"], v["id"], "APPROVED", ctx["user_id"],
                                                     timestamp_field="approved_at")
        await _database.update_flow_version_status(ctx["project_id"], v["id"], "ACTIVE", ctx["user_id"],
                                                     timestamp_field="activated_at")

        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), _good_adapter_descriptor(),
            True, "oracle_ui_write", True,
        )
        assert result.ok is False
        assert "object reference invalid" in result.reason


class TestDelegationToCapabilityGate:
    async def test_missing_execute_permission_surfaces_capability_gate_reason(self, ctx):
        v = await _active_version(ctx)
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), _good_adapter_descriptor(),
            False, "oracle_ui_write", True,
        )
        assert result.ok is False
        assert "EXECUTE_AUTOMATION" in result.reason

    async def test_inactive_environment_surfaces_capability_gate_reason(self, ctx):
        v = await _active_version(ctx)
        env = dict(_good_environment_profile())
        env["is_active"] = False
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], env, _good_adapter_descriptor(),
            True, "oracle_ui_write", True,
        )
        assert result.ok is False
        assert "inactive" in result.reason

    async def test_deployment_flag_off_caps_below_l3(self, ctx):
        v = await _active_version(ctx)
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), _good_adapter_descriptor(),
            True, "oracle_ui_write", False,  # ENABLE_FUSION_EXECUTION off
        )
        assert result.ok is False
        assert "below L3" in result.reason


class TestCapabilityGateOptOut:
    """Packet 3.6 (ADR-070) amendment: capability_gate_enabled lets a caller
    skip the environment/RBAC-ceiling delegation entirely, mirroring the
    existing ENABLE_ENVIRONMENT_CAPABILITY_GATE precedent in
    app.py::run_execution_job. Without this, a mock-adapter run (L0) would
    be rejected unconditionally by the L3 floor even in an environment with
    no live Oracle sandbox — this is the switch that makes a demo-mode run
    reachable at all."""

    async def test_l0_mock_adapter_would_fail_with_gate_enabled(self, ctx):
        v = await _active_version(ctx)
        mock_descriptor = dict(_good_adapter_descriptor())
        mock_descriptor["max_capability_level"] = "L0"
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], _good_environment_profile(), mock_descriptor,
            True, "oracle_ui_write", True, capability_gate_enabled=True,
        )
        assert result.ok is False
        assert "below L3" in result.reason

    async def test_l0_mock_adapter_passes_with_gate_disabled(self, ctx):
        v = await _active_version(ctx)
        mock_descriptor = dict(_good_adapter_descriptor())
        mock_descriptor["max_capability_level"] = "L0"
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], {}, mock_descriptor,
            True, "oracle_ui_write", False, capability_gate_enabled=False,
        )
        assert result.ok is True

    async def test_rbac_still_enforced_with_gate_disabled(self, ctx):
        """Disabling the capability-ceiling delegation must never disable
        the RBAC check itself — caller_can_execute=False must still fail
        even when capability_gate_enabled=False."""
        v = await _active_version(ctx)
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], {}, _good_adapter_descriptor(),
            False, "oracle_ui_write", False, capability_gate_enabled=False,
        )
        assert result.ok is False
        assert "EXECUTE_AUTOMATION" in result.reason

    async def test_status_and_action_checks_still_apply_with_gate_disabled(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"],
                                               steps=[{"action": "click", "target": "#btn"}])
        result = await authorize_flow_execution(
            ctx["project_id"], v["id"], {}, _good_adapter_descriptor(),
            True, "oracle_ui_write", False, capability_gate_enabled=False,
        )
        assert result.ok is False
        assert "not ACTIVE" in result.reason
