"""
G1-1 Step 3 — project_members activation tests.

Covers core/database.py's add_project_member/remove_project_member/
is_project_member/list_project_members: the minimal data-access layer that
makes project_members the real source of project-level access, replacing
the org-level visibility rule _project_visibility_where used before (see
CLAUDE.md's Tenant-Scope Enforcement section).

Isolated temp-DB fixture, same pattern as tests/test_scope_context.py.
"""
import uuid

import pytest

import core.database as _database
import core.settings as _settings
from core.database import (
    add_project_member,
    create_project,
    create_user_with_role,
    init_db,
    is_project_member,
    list_project_members,
    remove_project_member,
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
