"""
Wave 2 / Packet 2.2 (ADR-043/060) — environment_profiles CRUD (core/database.py)
and the /api/copilot/projects/{id}/environments route family (core/api_routes/environment_profiles.py).

Runs against an isolated temporary SQLite DB (monkeypatch core.database.DB_PATH)
— same isolation pattern as tests/test_webhook_security.py. Never touches
data/portal.db.
"""
import time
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
    db_path = tmp_path / "test_env_profiles_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def admin_ctx(_temp_db):
    await init_db()
    user = await create_user_with_role(
        f"envtest-{uuid.uuid4().hex[:8]}@example.com", "envtest", "not-a-real-hash", role="project_admin",
    )
    proj = await create_project(user["id"], "Project A", "Acme", ["ERP"])
    token = create_access_token(user["id"], user["email"])
    return {"user_id": user["id"], "project_id": proj["id"], "token": token}


@pytest.fixture()
async def viewer_ctx(admin_ctx):
    """A viewer-role user in the SAME project — for the RBAC-rejection case."""
    user = await create_user_with_role(
        f"envviewer-{uuid.uuid4().hex[:8]}@example.com", "envviewer", "not-a-real-hash", role="viewer",
    )
    token = create_access_token(user["id"], user["email"])
    return {"user_id": user["id"], "project_id": admin_ctx["project_id"], "token": token}


@pytest.fixture()
async def other_project_ctx(admin_ctx):
    """A second project owned by the same admin — for cross-project isolation checks."""
    proj = await create_project(admin_ctx["user_id"], "Project B", "Widgets Inc", ["SCM"])
    return {"project_id": proj["id"]}


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_create_environment_profile_via_route(admin_ctx):
    async with _client() as client:
        resp = await client.post(
            f"/api/copilot/projects/{admin_ctx['project_id']}/environments",
            headers=_auth(admin_ctx["token"]),
            json={"name": "FUSION_TEST", "capability_level": "L3", "allowed_adapter": "playwright_fusion_v1"},
        )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "FUSION_TEST"
    assert body["capability_level"] == "L3"
    assert body["is_active"] == 1


async def test_create_rejects_l4(admin_ctx):
    async with _client() as client:
        resp = await client.post(
            f"/api/copilot/projects/{admin_ctx['project_id']}/environments",
            headers=_auth(admin_ctx["token"]),
            json={"name": "prod", "capability_level": "L4"},
        )
    assert resp.status_code == 422


async def test_create_rejects_unknown_level(admin_ctx):
    async with _client() as client:
        resp = await client.post(
            f"/api/copilot/projects/{admin_ctx['project_id']}/environments",
            headers=_auth(admin_ctx["token"]),
            json={"name": "prod", "capability_level": "L99"},
        )
    assert resp.status_code == 422


async def test_viewer_role_cannot_create_environment_profile(viewer_ctx):
    """RBAC gate: creating/approving an environment profile requires
    APPROVE_AUTOMATION (project_admin+), not just VIEW_JOBS (viewer)."""
    async with _client() as client:
        resp = await client.post(
            f"/api/copilot/projects/{viewer_ctx['project_id']}/environments",
            headers=_auth(viewer_ctx["token"]),
            json={"name": "FUSION_TEST", "capability_level": "L3"},
        )
    assert resp.status_code == 403


async def test_credential_ref_never_a_raw_looking_secret_is_returned_as_is(admin_ctx):
    """The route stores/returns credential_ref verbatim (it's documented as
    a reference-only field) — this test locks in that a short reference id
    round-trips exactly, and that an absurdly long value (a likely-pasted
    raw secret) is rejected outright rather than silently accepted."""
    async with _client() as client:
        good = await client.post(
            f"/api/copilot/projects/{admin_ctx['project_id']}/environments",
            headers=_auth(admin_ctx["token"]),
            json={"name": "FUSION_TEST", "capability_level": "L3", "credential_ref": "vault:fusion-test-svc-acct"},
        )
        assert good.status_code == 201
        assert good.json()["credential_ref"] == "vault:fusion-test-svc-acct"

        too_long = await client.post(
            f"/api/copilot/projects/{admin_ctx['project_id']}/environments",
            headers=_auth(admin_ctx["token"]),
            json={"name": "FUSION_TEST_2", "capability_level": "L3", "credential_ref": "x" * 500},
        )
        assert too_long.status_code == 422


async def test_cross_project_environment_access_rejected(admin_ctx, other_project_ctx):
    async with _client() as client:
        create_resp = await client.post(
            f"/api/copilot/projects/{admin_ctx['project_id']}/environments",
            headers=_auth(admin_ctx["token"]),
            json={"name": "FUSION_TEST", "capability_level": "L3"},
        )
        profile_id = create_resp.json()["id"]

        # Attempt to approve it via the OTHER project's id in the URL path —
        # must be rejected as not-found (project-scoped lookup), not silently
        # act on a profile belonging to a different project.
        cross_resp = await client.post(
            f"/api/copilot/projects/{other_project_ctx['project_id']}/environments/{profile_id}/approve",
            headers=_auth(admin_ctx["token"]), json={},
        )
    assert cross_resp.status_code == 404


async def test_approve_sets_owner_and_expiry(admin_ctx):
    async with _client() as client:
        create_resp = await client.post(
            f"/api/copilot/projects/{admin_ctx['project_id']}/environments",
            headers=_auth(admin_ctx["token"]),
            json={"name": "FUSION_TEST", "capability_level": "L3"},
        )
        profile_id = create_resp.json()["id"]
        expires = time.time() + 86400
        approve_resp = await client.post(
            f"/api/copilot/projects/{admin_ctx['project_id']}/environments/{profile_id}/approve",
            headers=_auth(admin_ctx["token"]), json={"approval_expires_at": expires},
        )
    assert approve_resp.status_code == 200
    body = approve_resp.json()
    assert body["approval_owner_id"] == admin_ctx["user_id"]
    assert body["approval_expires_at"] == expires


async def test_deactivate_flips_is_active_false(admin_ctx):
    async with _client() as client:
        create_resp = await client.post(
            f"/api/copilot/projects/{admin_ctx['project_id']}/environments",
            headers=_auth(admin_ctx["token"]),
            json={"name": "FUSION_TEST", "capability_level": "L3"},
        )
        profile_id = create_resp.json()["id"]
        deactivate_resp = await client.post(
            f"/api/copilot/projects/{admin_ctx['project_id']}/environments/{profile_id}/deactivate",
            headers=_auth(admin_ctx["token"]),
        )
        assert deactivate_resp.status_code == 200
        assert deactivate_resp.json()["is_active"] == 0

        list_resp = await client.get(
            f"/api/copilot/projects/{admin_ctx['project_id']}/environments",
            headers=_auth(admin_ctx["token"]),
        )
    # list defaults to active_only=True, per core.database.list_environment_profiles
    assert all(p["id"] != profile_id for p in list_resp.json())
