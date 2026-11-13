"""
Wave 1 / Packet 1.4 (ADR-055) — proves the actual core/database.py IDENTITY
functions (not just the shim) behave correctly with
DATABASE_BACKEND_IDENTITY flipped to "postgres". This is the test that
stands in for "does login/project access survive the cutover" without
touching the live running app.py process at all — everything here runs
against this test process's own monkeypatched settings and is cleaned up at
teardown.

Covers, end to end, every one of the 15 IDENTITY-domain functions in
core/database.py: ensure_organization, create_user, create_user_with_role,
get_user_by_email, get_user_by_id, update_last_login, upsert_platform_api_key,
get_platform_api_keys, create_project, get_projects, get_project,
get_project_for_user, get_visible_projects, get_all_users, update_user_role.

Same isolation pattern as the other tests/live/*_postgres.py modules:
skipped by default, only runs with RUN_LIVE_POSTGRES_TESTS=true against a
reachable PostgreSQL instance. Does NOT modify the running app's .env or
restart any server — the actual live-cutover decision (setting
DATABASE_BACKEND_IDENTITY=postgres in .env and restarting app.py) stays a
separate, explicit step.

Run explicitly with:
    RUN_LIVE_POSTGRES_TESTS=true POSTGRES_USER=oracle POSTGRES_PASSWORD=oracledev \\
    POSTGRES_DB=portal_test POSTGRES_HOST=localhost POSTGRES_PORT=5432 \\
    .venv/bin/python3 -m pytest tests/live/test_identity_cutover_postgres.py -v
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

asyncpg = pytest.importorskip("asyncpg")

import core.database as db  # noqa: E402
from core.settings import settings  # noqa: E402

_LIVE_ENABLED = os.environ.get("RUN_LIVE_POSTGRES_TESTS", "false").lower() in ("1", "true", "yes")

# Refuse to touch the live app's database: IDENTITY (users/organizations/
# copilot_projects) lives in POSTGRES_DB=portal, and an unset POSTGRES_DB falls
# back to 'portal' in core/*'s DSN builders. A hard crash mid-test there could
# leave rows in real tables. Use the dedicated portal_test database instead.
_NOT_LIVE_APP_DB = pytest.mark.skipif(
    os.environ.get("POSTGRES_DB", "portal").strip().lower() == "portal",
    reason="Refusing to run live PostgreSQL tests against POSTGRES_DB=portal (the live app's "
           "database, also the default when unset). Set POSTGRES_DB=portal_test — create it once "
           "with: docker compose exec postgres createdb -U oracle portal_test",
)

pytestmark = [
    pytest.mark.skipif(
        not _LIVE_ENABLED,
        reason="Live PostgreSQL identity-cutover tests require RUN_LIVE_POSTGRES_TESTS=true "
               "and a reachable POSTGRES_* instance (see module docstring).",
    ),
    _NOT_LIVE_APP_DB,
]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def postgres_identity(monkeypatch):
    """Flips ONLY this test process's settings.database_backend_map —
    core.settings.settings is a module-level singleton, so mutating the
    dict item (not reassigning the whole object) is what RepositoryRouter's
    live per-call lookup (core/repository.py) actually reads. Never touches
    the real .env or the running server."""
    original = settings.database_backend_map["identity"]
    monkeypatch.setitem(settings.database_backend_map, "identity", "postgres")
    yield
    assert settings.database_backend_map["identity"] == "postgres"  # sanity: monkeypatch applied
    settings.database_backend_map["identity"] = original


@pytest.fixture
async def cleanup_users():
    created_user_ids = []
    created_org_ids = []
    created_project_ids = []
    yield created_user_ids, created_org_ids, created_project_ids
    # Cleanup in FK-safe order: projects -> users -> orgs
    async with db._repo.connection(db.DatabaseDomain.IDENTITY) as conn:
        for pid in created_project_ids:
            await conn.execute("DELETE FROM copilot_projects WHERE id=?", (pid,))
        for uid in created_user_ids:
            # platform_api_keys.updated_by references users(id) with no CASCADE —
            # clear it first or the user delete below hits a FK violation.
            await conn.execute("DELETE FROM platform_api_keys WHERE updated_by=?", (uid,))
            await conn.execute("DELETE FROM users WHERE id=?", (uid,))
        for oid in created_org_ids:
            await conn.execute("DELETE FROM organizations WHERE id=?", (oid,))
        await conn.commit()


@pytest.mark.anyio
async def test_ensure_organization_idempotent(postgres_identity, cleanup_users):
    created_user_ids, created_org_ids, _ = cleanup_users
    name = f"pytest-cutover-org-{uuid.uuid4().hex[:8]}"
    oid1 = await db.ensure_organization(name)
    oid2 = await db.ensure_organization(name)
    created_org_ids.append(oid1)
    assert oid1 == oid2  # lookup-or-insert must not create a duplicate row


@pytest.mark.anyio
async def test_create_user_and_lookup_by_email_and_id(postgres_identity, cleanup_users):
    created_user_ids, _, _ = cleanup_users
    email = f"pytest-cutover-{uuid.uuid4().hex[:8]}@example.test"
    result = await db.create_user(email, "pytest cutover user", "not-a-real-hash", "Acme Test", "")
    created_user_ids.append(result["id"])
    assert result["id"] is not None

    by_email = await db.get_user_by_email(email)
    assert by_email is not None
    assert by_email["id"] == result["id"]
    assert by_email["email"] == email.lower()
    assert by_email["hashed_pw"] == "not-a-real-hash"  # exact field the login path checks

    by_id = await db.get_user_by_id(result["id"])
    assert by_id is not None
    assert by_id["email"] == email.lower()


@pytest.mark.anyio
async def test_create_user_with_role_insert_then_upsert_update(postgres_identity, cleanup_users):
    created_user_ids, created_org_ids, _ = cleanup_users
    org_id = await db.ensure_organization(f"pytest-cutover-org-{uuid.uuid4().hex[:8]}")
    created_org_ids.append(org_id)
    email = f"pytest-cutover-role-{uuid.uuid4().hex[:8]}@example.test"

    first = await db.create_user_with_role(
        email, "pytest role user", "hash1", "analyst", "impact_analysis", "dark", org_id
    )
    created_user_ids.append(first["id"])
    assert first["role"] == "analyst"

    # Re-running with the same email must UPDATE the existing row, not insert
    # a second one — this is the exact idempotent-seed behavior
    # scripts/seed_users.py relies on.
    second = await db.create_user_with_role(
        email, "pytest role user renamed", "hash2", "org_admin", "impact_analysis,fdd", "light", org_id
    )
    assert second["id"] == first["id"]
    assert second["role"] == "org_admin"

    fetched = await db.get_user_by_id(first["id"])
    assert fetched["role"] == "org_admin"
    assert fetched["username"] == "pytest role user renamed"
    assert fetched["org_id"] == org_id


@pytest.mark.anyio
async def test_update_last_login(postgres_identity, cleanup_users):
    created_user_ids, _, _ = cleanup_users
    email = f"pytest-cutover-login-{uuid.uuid4().hex[:8]}@example.test"
    result = await db.create_user(email, "pytest login user", "h", "", "")
    created_user_ids.append(result["id"])

    before = await db.get_user_by_id(result["id"])
    assert before["last_login"] is None

    await db.update_last_login(result["id"])
    after = await db.get_user_by_id(result["id"])
    assert after["last_login"] is not None


@pytest.mark.anyio
async def test_platform_api_key_upsert_and_roundtrip(postgres_identity, cleanup_users):
    created_user_ids, _, _ = cleanup_users
    email = f"pytest-cutover-apikey-{uuid.uuid4().hex[:8]}@example.test"
    result = await db.create_user(email, "pytest apikey user", "h", "", "")
    created_user_ids.append(result["id"])

    await db.upsert_platform_api_key("anthropic", "sk-ant-first-value", result["id"])
    keys = await db.get_platform_api_keys()
    assert keys["anthropic"] == "sk-ant-first-value"

    # Second call with the same provider must UPDATE via ON CONFLICT DO
    # UPDATE, not raise a unique-constraint violation.
    await db.upsert_platform_api_key("anthropic", "sk-ant-second-value", result["id"])
    keys = await db.get_platform_api_keys()
    assert keys["anthropic"] == "sk-ant-second-value"

    await db.delete_platform_api_key("anthropic")


@pytest.mark.anyio
async def test_project_crud_and_visibility(postgres_identity, cleanup_users):
    created_user_ids, created_org_ids, created_project_ids = cleanup_users
    org_id = await db.ensure_organization(f"pytest-cutover-org-{uuid.uuid4().hex[:8]}")
    created_org_ids.append(org_id)

    owner_email = f"pytest-cutover-owner-{uuid.uuid4().hex[:8]}@example.test"
    owner = await db.create_user_with_role(owner_email, "owner", "h", "analyst", "", "", org_id)
    created_user_ids.append(owner["id"])

    other_email = f"pytest-cutover-other-{uuid.uuid4().hex[:8]}@example.test"
    other = await db.create_user_with_role(other_email, "other", "h", "analyst", "", "", org_id)
    created_user_ids.append(other["id"])

    proj = await db.create_project(owner["id"], "Pytest Cutover Project", "Acme", ["ERP", "SCM"], None, org_id)
    created_project_ids.append(proj["id"])
    assert proj["modules_scope"] == ["ERP", "SCM"]

    fetched = await db.get_project(proj["id"], owner["id"])
    assert fetched is not None
    assert fetched["modules_scope"] == ["ERP", "SCM"]

    projects = await db.get_projects(owner["id"])
    assert any(p["id"] == proj["id"] for p in projects)

    # Owner-only get_project() must reject a non-owner even in the same org.
    assert await db.get_project(proj["id"], other["id"]) is None

    # get_project_for_user() / get_visible_projects() are owner-or-member
    # (G1-1 Step 3) — "other" is a plain analyst here with no membership
    # grant, so should be owner-only.
    other_user_row = await db.get_user_by_id(other["id"])
    assert await db.get_project_for_user(proj["id"], other_user_row) is None
    visible = await db.get_visible_projects(other_user_row)
    assert not any(p["id"] == proj["id"] for p in visible)

    # Promoting "other" to org_admin must NOT grant visibility on its own
    # (same-org org_admin access alone is no longer sufficient — see
    # CLAUDE.md's Tenant-Scope Enforcement section).
    await db.update_user_role(other["id"], "org_admin")
    other_user_row = await db.get_user_by_id(other["id"])
    assert other_user_row["role"] == "org_admin"
    assert await db.get_project_for_user(proj["id"], other_user_row) is None
    visible = await db.get_visible_projects(other_user_row)
    assert not any(p["id"] == proj["id"] for p in visible)

    # Only an explicit project_members grant restores visibility.
    await db.add_project_member(proj["id"], other["id"])
    assert await db.get_project_for_user(proj["id"], other_user_row) is not None
    visible = await db.get_visible_projects(other_user_row)
    assert any(p["id"] == proj["id"] for p in visible)


@pytest.mark.anyio
async def test_get_all_users_includes_created_user(postgres_identity, cleanup_users):
    created_user_ids, _, _ = cleanup_users
    email = f"pytest-cutover-listall-{uuid.uuid4().hex[:8]}@example.test"
    result = await db.create_user(email, "pytest listall user", "h", "", "")
    created_user_ids.append(result["id"])

    all_users = await db.get_all_users()
    assert any(u["id"] == result["id"] and u["email"] == email.lower() for u in all_users)
