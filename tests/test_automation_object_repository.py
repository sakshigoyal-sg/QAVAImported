"""
Wave 3 / Packet 3.3 (ADR-067) — tests for core/automation_object_repository.py
+ its core/database.py persistence layer (automation_objects /
automation_object_locator_versions).

Runs against an isolated temporary SQLite DB (monkeypatch
core.database.DB_PATH) — same isolation pattern as
tests/test_automation_flow_engine.py. Never touches data/portal.db.
"""
import uuid

import pytest

import core.automation_object_repository as repo
import core.database as _database
from core.database import create_project, create_user_with_role, init_db

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_automation_objects_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def ctx(_temp_db):
    await init_db()
    user = await create_user_with_role(
        f"objtest-{uuid.uuid4().hex[:8]}@example.com", "objtest", "not-a-real-hash", role="project_admin",
    )
    proj = await create_project(user["id"], "Project A", "Acme", ["Procurement"])
    return {"user_id": user["id"], "project_id": proj["id"]}


@pytest.fixture()
async def other_project_ctx(ctx):
    proj = await create_project(ctx["user_id"], "Project B", "Widgets Inc", ["Finance"])
    return {"project_id": proj["id"]}


def _locators():
    return [{"locator_type": "css", "locator_value": "#create-req-btn", "priority": 1}]


class TestCreateAndFetch:
    async def test_create_object_creates_identity_and_first_locator_version(self, ctx):
        obj = await repo.create_object(
            ctx["project_id"], "Create Requisition Button", "Self Service Procurement", "Requisitions",
            _locators(), ctx["user_id"],
        )
        assert obj["semantic_name"] == "Create Requisition Button"
        assert obj["current_locators"] == _locators()
        assert obj["locator_version_number"] == 1
        assert obj["verification_state"] == "unverified"

    async def test_object_with_no_locator_history_reports_empty_current_locators(self, ctx):
        """Defensive: get_object must not crash on an object somehow
        missing a locator version (shouldn't happen via create_object, but
        get_object itself must degrade gracefully)."""
        raw = await _database.create_automation_object(
            ctx["project_id"], "Orphan Object", "Receiving", "Receipts", True, False, "manual", ctx["user_id"],
        )
        fetched = await repo.get_object(ctx["project_id"], raw["id"])
        assert fetched["current_locators"] == []
        assert fetched["locator_version_number"] == 0


class TestLocatorVersioning:
    async def test_update_locators_appends_never_overwrites(self, ctx):
        obj = await repo.create_object(
            ctx["project_id"], "Submit Button", "Receiving", "Receipts", _locators(), ctx["user_id"],
        )
        new_locators = [{"locator_type": "css", "locator_value": "#submit-btn-v2", "priority": 1}]
        await repo.update_locators(ctx["project_id"], obj["id"], new_locators, ctx["user_id"])

        current = await repo.get_current_locators(ctx["project_id"], obj["id"])
        assert current["locator_candidates"] == new_locators
        assert current["version_number"] == 2

        history = await repo.get_locator_history(ctx["project_id"], obj["id"])
        assert len(history) == 2
        assert history[0]["version_number"] == 2
        assert history[1]["version_number"] == 1
        assert history[1]["locator_candidates"] == _locators(), "old version must be untouched, not overwritten"

    async def test_locator_versions_are_append_only_at_the_db_layer(self, ctx):
        """Proves the DB trigger, not just application discipline — directly
        attempts an UPDATE against automation_object_locator_versions and
        confirms SQLite rejects it."""
        import aiosqlite
        obj = await repo.create_object(
            ctx["project_id"], "Locked Object", "Receiving", "Receipts", _locators(), ctx["user_id"],
        )
        async with aiosqlite.connect(_database.DB_PATH) as conn:
            with pytest.raises(Exception):
                await conn.execute(
                    "UPDATE automation_object_locator_versions SET locator_candidates_json='[]' WHERE object_id=?",
                    (obj["id"],),
                )
                await conn.commit()

    async def test_update_locators_on_nonexistent_object_raises(self, ctx):
        with pytest.raises(repo.ObjectReferenceError):
            await repo.update_locators(ctx["project_id"], 999999, _locators(), ctx["user_id"])


class TestVerificationState:
    async def test_set_verification_state(self, ctx):
        obj = await repo.create_object(
            ctx["project_id"], "Verified Object", "Receiving", "Receipts", _locators(), ctx["user_id"],
        )
        updated = await repo.set_verification_state(ctx["project_id"], obj["id"], "verified", "26C", ctx["user_id"])
        assert updated["verification_state"] == "verified"
        assert updated["last_verified_release"] == "26C"

    async def test_set_verification_state_rejects_unknown_state(self, ctx):
        obj = await repo.create_object(
            ctx["project_id"], "Object", "Receiving", "Receipts", _locators(), ctx["user_id"],
        )
        with pytest.raises(ValueError):
            await repo.set_verification_state(ctx["project_id"], obj["id"], "bogus_state", "26C", ctx["user_id"])


class TestTenantIsolation:
    async def test_get_object_scoped_to_wrong_project_returns_none(self, ctx, other_project_ctx):
        obj = await repo.create_object(
            ctx["project_id"], "Object", "Receiving", "Receipts", _locators(), ctx["user_id"],
        )
        cross = await repo.get_object(other_project_ctx["project_id"], obj["id"])
        assert cross is None

    async def test_update_locators_rejects_cross_project_object_id(self, ctx, other_project_ctx):
        obj = await repo.create_object(
            ctx["project_id"], "Object", "Receiving", "Receipts", _locators(), ctx["user_id"],
        )
        with pytest.raises(repo.ObjectReferenceError):
            await repo.update_locators(other_project_ctx["project_id"], obj["id"], _locators(), ctx["user_id"])

    async def test_validate_object_refs_rejects_cross_project_reference(self, ctx, other_project_ctx):
        obj = await repo.create_object(
            ctx["project_id"], "Object", "Receiving", "Receipts", _locators(), ctx["user_id"],
        )
        with pytest.raises(repo.ObjectReferenceError):
            await repo.validate_object_refs(other_project_ctx["project_id"], [obj["id"]])

    async def test_validate_object_refs_rejects_nonexistent_id(self, ctx):
        with pytest.raises(repo.ObjectReferenceError):
            await repo.validate_object_refs(ctx["project_id"], [999999])

    async def test_validate_object_refs_rejects_malformed_non_int_entry(self, ctx):
        """Regression test for a diagnostics gap independent review flagged:
        a malformed ref (e.g. a dict instead of an int id) must raise a
        clear type error, not a confusing 'object reference {...} does not
        exist' message from the DB lookup."""
        with pytest.raises(repo.ObjectReferenceError, match="not a valid object id"):
            await repo.validate_object_refs(ctx["project_id"], [{"not": "an int"}])

    async def test_validate_object_refs_passes_for_real_same_project_refs(self, ctx):
        obj = await repo.create_object(
            ctx["project_id"], "Object", "Receiving", "Receipts", _locators(), ctx["user_id"],
        )
        await repo.validate_object_refs(ctx["project_id"], [obj["id"]])  # must not raise
