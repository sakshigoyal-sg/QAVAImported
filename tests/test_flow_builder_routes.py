"""
Wave 3 / Packet 3.5 (ADR-069) — the /api/copilot/projects/{id}/flows,
/flow-versions, and /objects route families (app.py), the thin HTTP layer
over core/automation_flow_engine.py and core/automation_object_repository.py.

Runs against an isolated temporary SQLite DB (monkeypatch
core.database.DB_PATH) — same isolation pattern as
tests/test_environment_profiles.py. Never touches data/portal.db.
"""
import uuid

import httpx
import pytest

import core.database as _database
from app import app
from core.auth import create_access_token
from core.database import create_project, create_user_with_role, init_db

pytestmark = pytest.mark.anyio


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_flow_builder_routes_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def admin_ctx(_temp_db):
    await init_db()
    user = await create_user_with_role(
        f"fbadmin-{uuid.uuid4().hex[:8]}@example.com", "fbadmin", "not-a-real-hash", role="project_admin",
    )
    proj = await create_project(user["id"], "Project A", "Acme", ["Receiving"])
    token = create_access_token(user["id"], user["email"])
    return {"user_id": user["id"], "project_id": proj["id"], "token": token}


@pytest.fixture()
async def analyst_ctx(admin_ctx):
    """Has CREATE_JOB but not APPROVE_AUTOMATION — for the "can author,
    cannot approve" RBAC-tier boundary. Owns its OWN project — every
    mutating route in this codebase (POST/PATCH) checks project ownership
    via core.database.get_project(project_id, user_id), which is owner-only
    by design (see .claude/skills/backend-api-change.md), independent of
    RBAC role. A same-project-different-role setup (like viewer_ctx below,
    which only needs to prove a 403 that fires before ownership is ever
    checked) doesn't exercise the tier boundary this fixture is for."""
    user = await create_user_with_role(
        f"fbanalyst-{uuid.uuid4().hex[:8]}@example.com", "fbanalyst", "not-a-real-hash", role="analyst",
    )
    proj = await create_project(user["id"], "Analyst's Project", "Acme", ["Receiving"])
    token = create_access_token(user["id"], user["email"])
    return {"user_id": user["id"], "project_id": proj["id"], "token": token}


@pytest.fixture()
async def viewer_ctx(admin_ctx):
    user = await create_user_with_role(
        f"fbviewer-{uuid.uuid4().hex[:8]}@example.com", "fbviewer", "not-a-real-hash", role="viewer",
    )
    token = create_access_token(user["id"], user["email"])
    return {"user_id": user["id"], "project_id": admin_ctx["project_id"], "token": token}


@pytest.fixture()
async def other_project_ctx(admin_ctx):
    proj = await create_project(admin_ctx["user_id"], "Project B", "Widgets Inc", ["Finance"])
    return {"project_id": proj["id"]}


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _create_flow(client, ctx, steps=None, object_refs=None):
    resp = await client.post(
        f"/api/copilot/projects/{ctx['project_id']}/flows",
        headers=_auth(ctx["token"]),
        json={"name": "Create Requisition", "module": "Receiving",
              "steps": steps or [{"action": "click", "target": "#btn"}], "object_refs": object_refs or []},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


class TestFlowCreateAndFetch:
    async def test_create_flow_creates_flow_and_initial_draft(self, admin_ctx):
        async with _client() as client:
            body = await _create_flow(client, admin_ctx)
        assert body["flow"]["name"] == "Create Requisition"
        assert body["version"]["version_number"] == 1
        assert body["version"]["status"] == "DRAFT"

    async def test_get_flow_returns_version_history(self, admin_ctx):
        async with _client() as client:
            created = await _create_flow(client, admin_ctx)
            resp = await client.get(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flows/{created['flow']['id']}",
                headers=_auth(admin_ctx["token"]),
            )
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["versions"]) == 1

    async def test_list_flows(self, admin_ctx):
        async with _client() as client:
            await _create_flow(client, admin_ctx)
            resp = await client.get(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flows", headers=_auth(admin_ctx["token"]),
            )
        assert resp.status_code == 200
        assert len(resp.json()) == 1

    async def test_analyst_can_create_flow(self, analyst_ctx):
        async with _client() as client:
            resp = await client.post(
                f"/api/copilot/projects/{analyst_ctx['project_id']}/flows",
                headers=_auth(analyst_ctx["token"]),
                json={"name": "Flow", "steps": [{"action": "click", "target": "#a"}]},
            )
        assert resp.status_code == 201

    async def test_viewer_cannot_create_flow(self, viewer_ctx):
        async with _client() as client:
            resp = await client.post(
                f"/api/copilot/projects/{viewer_ctx['project_id']}/flows",
                headers=_auth(viewer_ctx["token"]),
                json={"name": "Flow", "steps": []},
            )
        assert resp.status_code == 403


class TestCrossProjectIsolation:
    async def test_get_flow_from_wrong_project_is_404(self, admin_ctx, other_project_ctx):
        async with _client() as client:
            created = await _create_flow(client, admin_ctx)
            # Need a token scoped to other_project_ctx's project but owned by
            # the same admin user (create_project doesn't return a token).
            resp = await client.get(
                f"/api/copilot/projects/{other_project_ctx['project_id']}/flows/{created['flow']['id']}",
                headers=_auth(admin_ctx["token"]),
            )
        assert resp.status_code == 404


class TestContentUpdateAndFreeze:
    async def test_patch_draft_content(self, admin_ctx):
        async with _client() as client:
            created = await _create_flow(client, admin_ctx)
            resp = await client.patch(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{created['version']['id']}",
                headers=_auth(admin_ctx["token"]),
                json={"steps": [{"action": "fill", "target": "#qty", "value": "5"}]},
            )
        assert resp.status_code == 200
        assert resp.json()["steps"] == [{"action": "fill", "target": "#qty", "value": "5"}]

    async def test_patch_non_draft_version_is_409(self, admin_ctx):
        async with _client() as client:
            created = await _create_flow(client, admin_ctx)
            version_id = created["version"]["id"]
            await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{version_id}/submit",
                headers=_auth(admin_ctx["token"]),
            )
            resp = await client.patch(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{version_id}",
                headers=_auth(admin_ctx["token"]),
                json={"steps": [{"action": "hack"}]},
            )
        assert resp.status_code == 409


class TestLifecycleTransitions:
    async def test_full_happy_path_via_routes(self, admin_ctx, monkeypatch):
        monkeypatch.delenv("STUDIO_ALLOW_SELF_APPROVAL", raising=False)
        reviewer = await create_user_with_role(
            f"reviewer-{uuid.uuid4().hex[:8]}@example.com", "reviewer",
            "not-a-real-hash", role="project_admin",
        )
        reviewer_token = create_access_token(reviewer["id"], reviewer["email"])
        project_id = admin_ctx["project_id"]
        async with _client() as client:
            created = await _create_flow(client, admin_ctx)
            version_url = f"/api/copilot/projects/{project_id}/flow-versions/{created['version']['id']}"
            author_headers = _auth(admin_ctx["token"])
            reviewer_headers = _auth(reviewer_token)

            resp = await client.post(f"{version_url}/submit", headers=author_headers)
            assert resp.status_code == 200 and resp.json()["status"] == "IN_REVIEW", resp.text

            resp = await client.post(f"{version_url}/approve", headers=author_headers)
            assert resp.status_code == 409 and "Someone else must approve" in resp.json()["detail"]
            resp = await client.post(f"{version_url}/approve", headers=reviewer_headers)
            assert resp.status_code == 404

            await _database.add_project_member(project_id, reviewer["id"], role="viewer")
            resp = await client.post(f"{version_url}/approve", headers=reviewer_headers)
            assert resp.status_code == 404

            await _database.add_project_member(project_id, reviewer["id"], role="project_admin", expires_at=1)
            resp = await client.post(f"{version_url}/approve", headers=reviewer_headers)
            assert resp.status_code == 404

            await _database.add_project_member(project_id, reviewer["id"], role="project_admin")
            resp = await client.post(f"{version_url}/approve", headers=reviewer_headers)
            assert resp.status_code == 200 and resp.json()["status"] == "APPROVED", resp.text

            resp = await client.post(f"{version_url}/activate", headers=author_headers)
            assert resp.status_code == 200 and resp.json()["status"] == "ACTIVE", resp.text

    async def test_analyst_can_submit_but_not_approve(self, analyst_ctx):
        async with _client() as client:
            created = await _create_flow(client, analyst_ctx)
            version_id = created["version"]["id"]

            resp = await client.post(
                f"/api/copilot/projects/{analyst_ctx['project_id']}/flow-versions/{version_id}/submit",
                headers=_auth(analyst_ctx["token"]),
            )
            assert resp.status_code == 200

            resp = await client.post(
                f"/api/copilot/projects/{analyst_ctx['project_id']}/flow-versions/{version_id}/approve",
                headers=_auth(analyst_ctx["token"]),
            )
            assert resp.status_code == 403

    async def test_reject_returns_to_draft(self, admin_ctx):
        async with _client() as client:
            created = await _create_flow(client, admin_ctx)
            version_id = created["version"]["id"]
            await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{version_id}/submit",
                headers=_auth(admin_ctx["token"]),
            )
            resp = await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{version_id}/reject",
                headers=_auth(admin_ctx["token"]),
                json={"reason": "missing assertions"},
            )
        assert resp.status_code == 200 and resp.json()["status"] == "DRAFT"

    async def test_invalid_transition_is_409(self, admin_ctx):
        async with _client() as client:
            created = await _create_flow(client, admin_ctx)
            version_id = created["version"]["id"]
            resp = await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{version_id}/approve",
                headers=_auth(admin_ctx["token"]),
            )
        assert resp.status_code == 409

    async def test_submit_with_invalid_object_ref_is_422(self, admin_ctx):
        async with _client() as client:
            created = await _create_flow(client, admin_ctx, object_refs=[999999])
            resp = await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{created['version']['id']}/submit",
                headers=_auth(admin_ctx["token"]),
            )
        assert resp.status_code == 422


class TestNewDraftAndCompare:
    async def test_new_draft_from_active_version(self, admin_ctx):
        async with _client() as client:
            created = await _create_flow(client, admin_ctx)
            version_id = created["version"]["id"]
            await client.post(f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{version_id}/submit",
                               headers=_auth(admin_ctx["token"]))
            await client.post(f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{version_id}/approve",
                               headers=_auth(admin_ctx["token"]))
            await client.post(f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{version_id}/activate",
                               headers=_auth(admin_ctx["token"]))

            resp = await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{version_id}/new-draft",
                headers=_auth(admin_ctx["token"]),
            )
        assert resp.status_code == 201
        assert resp.json()["version_number"] == 2
        assert resp.json()["previous_version_id"] == version_id

    async def test_compare_versions(self, admin_ctx):
        async with _client() as client:
            created = await _create_flow(client, admin_ctx)
            v1_id = created["version"]["id"]
            new_draft_resp = await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{v1_id}/new-draft",
                headers=_auth(admin_ctx["token"]),
            )
            v2_id = new_draft_resp.json()["id"]
            resp = await client.get(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/compare",
                headers=_auth(admin_ctx["token"]),
                params={"version_a": v1_id, "version_b": v2_id},
            )
        assert resp.status_code == 200
        assert resp.json()["any_changed"] is False  # new-draft with no overrides carries content forward unchanged


class TestObjectRoutes:
    async def test_create_and_get_object(self, admin_ctx):
        async with _client() as client:
            resp = await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/objects",
                headers=_auth(admin_ctx["token"]),
                json={"semantic_name": "Submit Button", "oracle_module": "Receiving", "oracle_page": "Receipts",
                      "locator_candidates": [{"locator_type": "css", "locator_value": "#submit"}]},
            )
            assert resp.status_code == 201
            object_id = resp.json()["id"]

            resp = await client.get(
                f"/api/copilot/projects/{admin_ctx['project_id']}/objects/{object_id}",
                headers=_auth(admin_ctx["token"]),
            )
        assert resp.status_code == 200
        assert resp.json()["current_locators"] == [{"locator_type": "css", "locator_value": "#submit"}]

    async def test_update_locators_appends_version(self, admin_ctx):
        async with _client() as client:
            create_resp = await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/objects",
                headers=_auth(admin_ctx["token"]),
                json={"semantic_name": "Button", "locator_candidates": [{"locator_type": "css", "locator_value": "#a"}]},
            )
            object_id = create_resp.json()["id"]

            resp = await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/objects/{object_id}/locators",
                headers=_auth(admin_ctx["token"]),
                json={"locator_candidates": [{"locator_type": "css", "locator_value": "#b"}]},
            )
        assert resp.status_code == 201
        assert resp.json()["version_number"] == 2

    async def test_flow_can_reference_a_real_object_end_to_end(self, admin_ctx):
        async with _client() as client:
            obj_resp = await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/objects",
                headers=_auth(admin_ctx["token"]),
                json={"semantic_name": "Button", "locator_candidates": [{"locator_type": "css", "locator_value": "#a"}]},
            )
            object_id = obj_resp.json()["id"]

            created = await _create_flow(client, admin_ctx, object_refs=[object_id])
            resp = await client.post(
                f"/api/copilot/projects/{admin_ctx['project_id']}/flow-versions/{created['version']['id']}/submit",
                headers=_auth(admin_ctx["token"]),
            )
        assert resp.status_code == 200
