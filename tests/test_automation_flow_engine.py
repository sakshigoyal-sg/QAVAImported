"""
Wave 3 / Packet 3.2 (ADR-066) — tests for core/automation_flow_engine.py +
its core/database.py persistence layer (automation_flows /
automation_flow_versions).

Runs against an isolated temporary SQLite DB (monkeypatch
core.database.DB_PATH) — same isolation pattern as
tests/test_environment_profiles.py. Never touches data/portal.db.
"""
import uuid

import pytest

import core.automation_flow_engine as engine
import core.automation_object_repository as object_repo
import core.database as _database
from core.database import create_project, create_user_with_role, init_db

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_automation_flows_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def ctx(_temp_db):
    await init_db()
    user = await create_user_with_role(
        f"flowtest-{uuid.uuid4().hex[:8]}@example.com", "flowtest", "not-a-real-hash", role="project_admin",
    )
    proj = await create_project(user["id"], "Project A", "Acme", ["Procurement"])
    return {"user_id": user["id"], "project_id": proj["id"]}


@pytest.fixture()
async def other_project_ctx(ctx):
    proj = await create_project(ctx["user_id"], "Project B", "Widgets Inc", ["Finance"])
    return {"project_id": proj["id"]}


def _steps():
    return [{"action": "click", "target": "Create Requisition"}]


class TestCreationAndInitialState:
    async def test_create_flow_and_initial_draft(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Create Requisition", "Self Service Procurement", ctx["user_id"])
        version = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        assert version["version_number"] == 1
        assert version["status"] == "DRAFT"
        assert version["previous_version_id"] is None
        assert version["steps"] == _steps()

    async def test_ai_generated_and_manual_flows_share_the_same_model(self, ctx):
        """No parallel schema for AI vs manual — source is just a label."""
        flow = await engine.create_flow(ctx["project_id"], "AI Flow", "Receiving", ctx["user_id"])
        version = await engine.create_initial_draft(
            ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps(), source="ai_generated",
        )
        assert version["source"] == "ai_generated"
        fetched = await engine.get_version(ctx["project_id"], version["id"])
        assert fetched["source"] == "ai_generated"


class TestTransitions:
    async def test_full_happy_path_draft_to_active(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        v = await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
        assert v["status"] == "IN_REVIEW"
        assert v["submitted_at"] is not None
        v = await engine.approve_version(ctx["project_id"], v["id"], ctx["user_id"])
        assert v["status"] == "APPROVED"
        assert v["approved_by"] == ctx["user_id"]
        v = await engine.activate_version(ctx["project_id"], v["id"], ctx["user_id"])
        assert v["status"] == "ACTIVE"
        assert v["activated_at"] is not None

    async def test_reject_sends_back_to_draft(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        v = await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
        v = await engine.reject_version(ctx["project_id"], v["id"], ctx["user_id"], reason="missing assertions")
        assert v["status"] == "DRAFT"

    async def test_draft_cannot_skip_straight_to_approved(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        with pytest.raises(engine.InvalidTransitionError):
            await engine.approve_version(ctx["project_id"], v["id"], ctx["user_id"])

    async def test_active_cannot_transition_to_draft(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        v = await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
        v = await engine.approve_version(ctx["project_id"], v["id"], ctx["user_id"])
        v = await engine.activate_version(ctx["project_id"], v["id"], ctx["user_id"])
        with pytest.raises(engine.InvalidTransitionError):
            await engine.reject_version(ctx["project_id"], v["id"], ctx["user_id"])

    async def test_retired_is_a_terminal_state(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        v = await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
        v = await engine.approve_version(ctx["project_id"], v["id"], ctx["user_id"])
        v = await engine.activate_version(ctx["project_id"], v["id"], ctx["user_id"])
        v = await engine.retire_version(ctx["project_id"], v["id"], ctx["user_id"])
        assert v["status"] == "RETIRED"
        with pytest.raises(engine.InvalidTransitionError):
            await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])


class TestContentFreeze:
    async def test_draft_content_can_be_edited_in_place(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        updated = await engine.update_draft_content(ctx["project_id"], v["id"], ctx["user_id"], steps=[{"action": "type", "target": "Quantity"}])
        assert updated["steps"] == [{"action": "type", "target": "Quantity"}]
        assert updated["version_number"] == 1, "editing a DRAFT in place must not create a new version"

    async def test_in_review_content_is_frozen(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        v = await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
        with pytest.raises(engine.VersionNotEditableError):
            await engine.update_draft_content(ctx["project_id"], v["id"], ctx["user_id"], steps=[{"action": "hack"}])

    async def test_active_content_is_frozen(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        v = await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
        v = await engine.approve_version(ctx["project_id"], v["id"], ctx["user_id"])
        v = await engine.activate_version(ctx["project_id"], v["id"], ctx["user_id"])
        with pytest.raises(engine.VersionNotEditableError):
            await engine.update_draft_content(ctx["project_id"], v["id"], ctx["user_id"], steps=[{"action": "hack"}])
        unchanged = await engine.get_version(ctx["project_id"], v["id"])
        assert unchanged["steps"] == _steps(), "a rejected content-freeze attempt must not have mutated the row"

    async def test_db_layer_where_clause_independently_rejects_non_draft_row(self, ctx):
        """Exercises core/database.py::update_draft_version_content's own
        'WHERE status=DRAFT' guard directly (bypassing the engine's
        pre-check), proving the defense-in-depth claim in both the
        docstring and the code comment is real, not just asserted —
        flagged as an untested claim by independent review."""
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        v = await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
        assert v["status"] == "IN_REVIEW"
        result = await _database.update_draft_version_content(ctx["project_id"], v["id"], steps=[{"action": "bypass"}])
        assert result is None
        unchanged = await _database.get_flow_version(ctx["project_id"], v["id"])
        assert unchanged["steps"] == _steps()


class TestNewDraftAndRollback:
    async def test_content_change_creates_a_new_version_not_an_edit(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v1 = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        v1 = await engine.submit_for_review(ctx["project_id"], v1["id"], ctx["user_id"])
        v1 = await engine.approve_version(ctx["project_id"], v1["id"], ctx["user_id"])
        v1 = await engine.activate_version(ctx["project_id"], v1["id"], ctx["user_id"])

        v2 = await engine.create_new_draft_from(ctx["project_id"], v1["id"], ctx["user_id"],
                                                 steps=[{"action": "click", "target": "Submit"}])
        assert v2["version_number"] == 2
        assert v2["status"] == "DRAFT"
        assert v2["previous_version_id"] == v1["id"]
        # v1 itself must be untouched by the new draft's creation
        v1_reloaded = await engine.get_version(ctx["project_id"], v1["id"])
        assert v1_reloaded["status"] == "ACTIVE"
        assert v1_reloaded["steps"] == _steps()

    async def test_omitted_fields_carry_forward_from_base_version(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v1 = await engine.create_initial_draft(
            ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps(),
            assertions=[{"type": "text_present", "value": "Requisition Created"}],
        )
        v2 = await engine.create_new_draft_from(ctx["project_id"], v1["id"], ctx["user_id"], steps=[{"action": "new_step"}])
        assert v2["steps"] == [{"action": "new_step"}]
        assert v2["assertions"] == [{"type": "text_present", "value": "Requisition Created"}], (
            "assertions weren't overridden, so they must carry forward unchanged from the base version"
        )

    async def test_rollback_to_an_old_version_is_a_new_draft_not_a_revert(self, ctx):
        """Rollback == create_new_draft_from an OLD version while a LATER one
        is ACTIVE — proves this never mutates either the old version or the
        currently-active one in place."""
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v1 = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=[{"action": "v1"}])
        v1 = await engine.submit_for_review(ctx["project_id"], v1["id"], ctx["user_id"])
        v1 = await engine.approve_version(ctx["project_id"], v1["id"], ctx["user_id"])
        v1 = await engine.activate_version(ctx["project_id"], v1["id"], ctx["user_id"])

        v2 = await engine.create_new_draft_from(ctx["project_id"], v1["id"], ctx["user_id"], steps=[{"action": "v2"}])
        v2 = await engine.submit_for_review(ctx["project_id"], v2["id"], ctx["user_id"])
        v2 = await engine.approve_version(ctx["project_id"], v2["id"], ctx["user_id"])
        v2 = await engine.activate_version(ctx["project_id"], v2["id"], ctx["user_id"])

        # v1 should now be RETIRED (superseded by v2's activation)
        v1_after_v2_active = await engine.get_version(ctx["project_id"], v1["id"])
        assert v1_after_v2_active["status"] == "RETIRED"

        # Roll back: base the new draft on v1's OLD content, not v2's
        v3 = await engine.create_new_draft_from(ctx["project_id"], v1["id"], ctx["user_id"])
        assert v3["version_number"] == 3
        assert v3["previous_version_id"] == v1["id"]
        assert v3["steps"] == [{"action": "v1"}]

        # v1 is still RETIRED, v2 is still ACTIVE — nothing was reverted in place
        v1_final = await engine.get_version(ctx["project_id"], v1["id"])
        v2_final = await engine.get_version(ctx["project_id"], v2["id"])
        assert v1_final["status"] == "RETIRED"
        assert v2_final["status"] == "ACTIVE"

    async def test_at_most_one_active_version_per_flow(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v1 = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        v1 = await engine.submit_for_review(ctx["project_id"], v1["id"], ctx["user_id"])
        v1 = await engine.approve_version(ctx["project_id"], v1["id"], ctx["user_id"])
        v1 = await engine.activate_version(ctx["project_id"], v1["id"], ctx["user_id"])

        v2 = await engine.create_new_draft_from(ctx["project_id"], v1["id"], ctx["user_id"], steps=[{"action": "v2"}])
        v2 = await engine.submit_for_review(ctx["project_id"], v2["id"], ctx["user_id"])
        v2 = await engine.approve_version(ctx["project_id"], v2["id"], ctx["user_id"])
        v2 = await engine.activate_version(ctx["project_id"], v2["id"], ctx["user_id"])

        active = await _database.get_active_flow_version(ctx["project_id"], flow["id"])
        assert active["id"] == v2["id"]

        history = await engine.get_version_history(ctx["project_id"], flow["id"])
        active_count = sum(1 for v in history if v["status"] == "ACTIVE")
        assert active_count == 1


class TestTenantIsolation:
    async def test_version_lookup_scoped_to_wrong_project_returns_none(self, ctx, other_project_ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        cross = await engine.get_version(other_project_ctx["project_id"], v["id"])
        assert cross is None

    async def test_flow_lookup_scoped_to_wrong_project_returns_none(self, ctx, other_project_ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        cross = await engine.get_flow(other_project_ctx["project_id"], flow["id"])
        assert cross is None

    async def test_create_initial_draft_rejects_flow_id_from_another_project(self, ctx, other_project_ctx):
        """Regression test for a real gap an independent review found:
        create_initial_draft took flow_id as a raw caller-supplied integer
        with no check that it belongs to project_id, so a caller in one
        project could insert a version row into another project's flow
        (and, via the global UNIQUE(flow_id, version_number) constraint,
        pre-claim version_number=1 and block that flow's legitimate
        owner)."""
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        with pytest.raises(ValueError):
            await engine.create_initial_draft(other_project_ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        # And the legitimate owner must still be able to claim version 1 —
        # proves no version row was written by the rejected cross-tenant call.
        legit = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        assert legit["version_number"] == 1

    async def test_cross_project_base_version_rejected_by_new_draft(self, ctx, other_project_ctx):
        """create_new_draft_from resolves the base version scoped to the
        CALLING project_id — a cross-project base_version_id must fail, not
        silently succeed against another tenant's content."""
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        with pytest.raises(ValueError):
            await engine.create_new_draft_from(other_project_ctx["project_id"], v["id"], ctx["user_id"])


class TestObjectReferenceValidation:
    """Wave 3 Packet 3.3 integration: submit_for_review validates
    object_refs against core/automation_object_repository.py."""

    async def test_submit_with_no_object_refs_is_unaffected(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps())
        v = await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
        assert v["status"] == "IN_REVIEW"

    async def test_submit_with_valid_object_ref_succeeds(self, ctx):
        obj = await object_repo.create_object(
            ctx["project_id"], "Submit Button", "Receiving", "Receipts",
            [{"locator_type": "css", "locator_value": "#submit"}], ctx["user_id"],
        )
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps(),
                                               object_refs=[obj["id"]])
        v = await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
        assert v["status"] == "IN_REVIEW"

    async def test_submit_with_nonexistent_object_ref_fails(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps(),
                                               object_refs=[999999])
        with pytest.raises(object_repo.ObjectReferenceError):
            await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])
        # The version must remain DRAFT — a failed validation must not have
        # partially transitioned it.
        unchanged = await engine.get_version(ctx["project_id"], v["id"])
        assert unchanged["status"] == "DRAFT"

    async def test_submit_with_cross_project_object_ref_fails(self, ctx, other_project_ctx):
        obj = await object_repo.create_object(
            other_project_ctx["project_id"], "Other Project's Button", "Receiving", "Receipts",
            [{"locator_type": "css", "locator_value": "#submit"}], ctx["user_id"],
        )
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps(),
                                               object_refs=[obj["id"]])
        with pytest.raises(object_repo.ObjectReferenceError):
            await engine.submit_for_review(ctx["project_id"], v["id"], ctx["user_id"])

    async def test_draft_may_carry_unresolved_object_ref_before_submit(self, ctx):
        """A DRAFT being actively authored is allowed to reference an
        object id that doesn't exist yet (e.g. still being created in
        parallel) — validation only happens at submit_for_review, not on
        every in-place draft edit."""
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v = await engine.create_initial_draft(ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps(),
                                               object_refs=[999999])
        updated = await engine.update_draft_content(ctx["project_id"], v["id"], ctx["user_id"], object_refs=[999999])
        assert updated["object_refs"] == [999999]


class TestCompareVersions:
    async def test_compare_flags_changed_and_unchanged_fields(self, ctx):
        flow = await engine.create_flow(ctx["project_id"], "Flow", "Receiving", ctx["user_id"])
        v1 = await engine.create_initial_draft(
            ctx["project_id"], flow["id"], ctx["user_id"], steps=_steps(),
            assertions=[{"type": "text_present", "value": "OK"}],
        )
        v2 = await engine.create_new_draft_from(ctx["project_id"], v1["id"], ctx["user_id"], steps=[{"action": "new"}])
        diff = await engine.compare_versions(ctx["project_id"], v1["id"], v2["id"])
        assert diff["fields"]["steps"]["changed"] is True
        assert diff["fields"]["assertions"]["changed"] is False
        assert diff["any_changed"] is True

    async def test_compare_across_different_flows_rejected(self, ctx):
        flow_a = await engine.create_flow(ctx["project_id"], "Flow A", "Receiving", ctx["user_id"])
        flow_b = await engine.create_flow(ctx["project_id"], "Flow B", "Receiving", ctx["user_id"])
        va = await engine.create_initial_draft(ctx["project_id"], flow_a["id"], ctx["user_id"], steps=_steps())
        vb = await engine.create_initial_draft(ctx["project_id"], flow_b["id"], ctx["user_id"], steps=_steps())
        with pytest.raises(ValueError):
            await engine.compare_versions(ctx["project_id"], va["id"], vb["id"])
