"""
G1-1 Step 2 — ScopeContext resolution tests.

Covers core/scope_context.py: resolve_scope() must verify a requested
project_id against DB-recorded visibility (owner / same-org admin /
privileged), never trust it at face value, and must raise ScopeDeniedError
(not silently fall back to unscoped) when it doesn't resolve.

Isolated temp-DB fixture, same pattern as tests/test_project_isolation.py.
"""
import uuid

import pytest

import core.database as _database
import core.settings as _settings
from core.database import (
    add_project_member,
    create_project,
    create_user_with_role,
    ensure_organization,
    init_db,
    remove_project_member,
)
from core.auth import hash_password
from core.scope_context import ScopeDeniedError, resolve_scope, visible_project_ids


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_scope_context_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


def _suffix():
    return uuid.uuid4().hex[:8]


async def _make_user(role="project_admin", org_id=None):
    s = _suffix()
    pw_hash = hash_password("test-password-not-real")
    return await create_user_with_role(
        f"scopectx-{s}@test.local", f"scopectx-{s}", pw_hash, role, org_id=org_id
    )


@pytest.mark.anyio
async def test_resolve_scope_owner_can_see_own_project():
    owner = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    ctx = await resolve_scope(owner, project["id"])
    assert ctx.project_id == str(project["id"])
    assert ctx.user_id == owner["id"]
    assert ctx.is_privileged is False


@pytest.mark.anyio
async def test_resolve_scope_rejects_cross_tenant_project_claim():
    owner = await _make_user()
    other_user = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    with pytest.raises(ScopeDeniedError):
        await resolve_scope(other_user, project["id"])


@pytest.mark.anyio
async def test_resolve_scope_denies_same_org_admin_not_a_member():
    """G1-1 Step 3 — same-org org_admin access alone is no longer sufficient
    (closes the gap ADR-034's org-level visibility rule left open; see
    CLAUDE.md's Tenant-Scope Enforcement section)."""
    org_id = await ensure_organization(f"Org-{_suffix()}")
    owner = await _make_user(role="project_admin", org_id=org_id)
    org_admin = await _make_user(role="org_admin", org_id=org_id)
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [], org_id=org_id)
    with pytest.raises(ScopeDeniedError):
        await resolve_scope(org_admin, project["id"])


@pytest.mark.anyio
async def test_resolve_scope_allows_explicit_project_member():
    org_id = await ensure_organization(f"Org-{_suffix()}")
    owner = await _make_user(role="project_admin", org_id=org_id)
    org_admin = await _make_user(role="org_admin", org_id=org_id)
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [], org_id=org_id)
    await add_project_member(project["id"], org_admin["id"])
    ctx = await resolve_scope(org_admin, project["id"])
    assert ctx.project_id == str(project["id"])


@pytest.mark.anyio
async def test_resolve_scope_denies_after_membership_revoked():
    org_id = await ensure_organization(f"Org-{_suffix()}")
    owner = await _make_user(role="project_admin", org_id=org_id)
    member = await _make_user(role="analyst", org_id=org_id)
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [], org_id=org_id)
    await add_project_member(project["id"], member["id"])
    ctx = await resolve_scope(member, project["id"])
    assert ctx.project_id == str(project["id"])
    await remove_project_member(project["id"], member["id"])
    with pytest.raises(ScopeDeniedError):
        await resolve_scope(member, project["id"])


@pytest.mark.anyio
async def test_resolve_scope_rejects_different_org_admin():
    org_a = await ensure_organization(f"Org-{_suffix()}")
    org_b = await ensure_organization(f"Org-{_suffix()}")
    owner = await _make_user(role="project_admin", org_id=org_a)
    other_org_admin = await _make_user(role="org_admin", org_id=org_b)
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [], org_id=org_a)
    with pytest.raises(ScopeDeniedError):
        await resolve_scope(other_org_admin, project["id"])


@pytest.mark.anyio
async def test_resolve_scope_super_admin_sees_any_project():
    owner = await _make_user()
    super_admin = await _make_user(role="super_admin")
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    ctx = await resolve_scope(super_admin, project["id"])
    assert ctx.project_id == str(project["id"])
    assert ctx.is_privileged is True


@pytest.mark.anyio
async def test_resolve_scope_no_project_requested_returns_none():
    owner = await _make_user()
    ctx = await resolve_scope(owner, None)
    assert ctx.project_id is None


@pytest.mark.anyio
async def test_resolve_scope_malformed_project_id_denied():
    owner = await _make_user()
    with pytest.raises(ScopeDeniedError):
        await resolve_scope(owner, "not-a-number")


@pytest.mark.anyio
async def test_requires_project_raises_when_unscoped():
    owner = await _make_user()
    ctx = await resolve_scope(owner, None)
    with pytest.raises(ScopeDeniedError):
        ctx.requires_project("test op")


@pytest.mark.anyio
async def test_visible_project_ids_owner_only_sees_own():
    owner = await _make_user()
    other = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    await create_project(other["id"], f"P-{_suffix()}", "Client Co", [])
    ids = await visible_project_ids(owner)
    assert ids is not None
    assert str(project["id"]) in ids
    assert len(ids) == 1


@pytest.mark.anyio
async def test_visible_project_ids_privileged_returns_none():
    super_admin = await _make_user(role="super_admin")
    assert await visible_project_ids(super_admin) is None
