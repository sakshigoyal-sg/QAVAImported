"""
G1-1 Step 3 — project_members activation tests.

Covers core/database.py's add_project_member/remove_project_member/
is_project_member/list_project_members: the minimal data-access layer that
makes project_members the real source of project-level access, replacing
the org-level visibility rule _project_visibility_where used before (see
CLAUDE.md's Tenant-Scope Enforcement section).

Also covers G2-4 (2026-11-23) — time-bound support access: add_project_member's
optional ``expires_at`` and the real-time expiry filter in
get_project_member_role/is_project_member/get_project_for_user/
get_visible_projects, plus sweep_expired_project_members.

Isolated temp-DB fixture, same pattern as tests/test_scope_context.py.
"""
import time
import uuid

import pytest

import core.database as _database
import core.settings as _settings
from core.database import (
    add_project_member,
    create_project,
    create_user_with_role,
    get_project_for_user,
    get_project_member_role,
    get_visible_projects,
    init_db,
    is_project_member,
    list_project_members,
    remove_project_member,
    sweep_expired_project_members,
)
from core.auth import hash_password


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_project_membership_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


def _suffix():
    return uuid.uuid4().hex[:8]


async def _make_user():
    s = _suffix()
    pw_hash = hash_password("test-password-not-real")
    return await create_user_with_role(f"pmtest-{s}@test.local", f"pmtest-{s}", pw_hash, "analyst")


@pytest.mark.anyio
async def test_add_project_member_grants_and_is_listed():
    owner = await _make_user()
    member = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    assert not await is_project_member(project["id"], member["id"])
    await add_project_member(project["id"], member["id"], role="analyst", invited_by=owner["id"])
    assert await is_project_member(project["id"], member["id"])
    members = await list_project_members(project["id"])
    assert len(members) == 1
    assert members[0]["user_id"] == member["id"]
    assert members[0]["role"] == "analyst"


@pytest.mark.anyio
async def test_add_project_member_is_idempotent():
    owner = await _make_user()
    member = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    await add_project_member(project["id"], member["id"], role="analyst")
    await add_project_member(project["id"], member["id"], role="project_admin")
    members = await list_project_members(project["id"])
    assert len(members) == 1
    assert members[0]["role"] == "project_admin"


@pytest.mark.anyio
async def test_remove_project_member_revokes():
    owner = await _make_user()
    member = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    await add_project_member(project["id"], member["id"])
    assert await is_project_member(project["id"], member["id"])
    removed = await remove_project_member(project["id"], member["id"])
    assert removed is True
    assert not await is_project_member(project["id"], member["id"])


@pytest.mark.anyio
async def test_remove_project_member_returns_false_when_not_a_member():
    owner = await _make_user()
    non_member = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    removed = await remove_project_member(project["id"], non_member["id"])
    assert removed is False


@pytest.mark.anyio
async def test_grant_with_future_expiry_is_still_a_member():
    owner = await _make_user()
    support = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    await add_project_member(project["id"], support["id"], role="analyst", expires_at=time.time() + 3600)
    assert await is_project_member(project["id"], support["id"])
    assert await get_project_member_role(project["id"], support["id"]) == "analyst"
    assert await get_project_for_user(project["id"], {"id": support["id"], "role": "user"}) is not None
    visible = await get_visible_projects({"id": support["id"], "role": "user"})
    assert any(p["id"] == project["id"] for p in visible)


@pytest.mark.anyio
async def test_grant_past_its_expiry_is_treated_as_no_access():
    owner = await _make_user()
    support = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    await add_project_member(project["id"], support["id"], role="analyst", expires_at=time.time() - 1)
    assert not await is_project_member(project["id"], support["id"])
    assert await get_project_member_role(project["id"], support["id"]) is None
    assert await get_project_for_user(project["id"], {"id": support["id"], "role": "user"}) is None
    visible = await get_visible_projects({"id": support["id"], "role": "user"})
    assert not any(p["id"] == project["id"] for p in visible)


@pytest.mark.anyio
async def test_re_granting_without_expiry_clears_a_previous_expiry():
    owner = await _make_user()
    support = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    await add_project_member(project["id"], support["id"], role="analyst", expires_at=time.time() + 3600)
    await add_project_member(project["id"], support["id"], role="analyst")
    members = await list_project_members(project["id"])
    assert members[0]["expires_at"] is None


@pytest.mark.anyio
async def test_sweep_removes_only_rows_past_their_expiry():
    owner = await _make_user()
    expired_member = await _make_user()
    active_member = await _make_user()
    permanent_member = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    await add_project_member(project["id"], expired_member["id"], expires_at=time.time() - 1)
    await add_project_member(project["id"], active_member["id"], expires_at=time.time() + 3600)
    await add_project_member(project["id"], permanent_member["id"])

    removed = await sweep_expired_project_members()
    assert removed == 1

    members = {m["user_id"] for m in await list_project_members(project["id"])}
    assert members == {active_member["id"], permanent_member["id"]}
