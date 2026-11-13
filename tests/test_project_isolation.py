"""
Project-isolation regression test — v1.

Confirmed gap (see docs/ENGINEERING_BASELINE.md, docs/architecture/knowledge-graph.md
Invariant 1): nothing tested that a user can't reach another user's project data.
core.database.get_project(project_id, user_id) enforces scoping by convention at
each app.py call site (WHERE id=? AND user_id=?, None -> 404) -- there's no central
guarantee. This file covers 3 concrete, high-value routes, not an exhaustive sweep:

  - GET /api/copilot/projects/{project_id}            (copilot_get_project)
  - GET /api/copilot/projects/{project_id}/executions  (copilot_list_executions)
  - GET /api/copilot/projects/{project_id}/process-map (copilot_project_process_map,
    KG-backed -- checks the graph layer also respects scoping, not just the flat
    copilot_projects table)

v1, scoped deliberately. Should expand over time to cover documents, tests,
execution run-detail routes, evidence, release analysis, and FDDs as those
surfaces stabilize -- see .claude/skills/backend-api-change.md.

Org-level visibility (Part A, 2026-08-11) is now also covered here: the
GET routes use get_project_for_user(), which broadens read visibility to
org_admin/super_admin within their own org while keeping non-admin roles
owner-only. The single most important case below is
test_org_admin_cannot_read_project_different_org -- that's the demo1/demo2
cross-org isolation guarantee for two real, currently-shipping client demos.

Isolated temp-DB pattern (fixed 2026-08-31): this file used to write real
users/organizations/projects into whatever the IDENTITY domain resolved to
at test time, then "clean up" via a raw `aiosqlite.connect(DB_PATH)` DELETE.
That cleanup was silently a no-op the moment IDENTITY was cut over to
PostgreSQL (ADR-055, `DATABASE_BACKEND_IDENTITY=postgres`) -- a bare SQLite
connection to `DB_PATH` has none of the rows the test just created via the
real (Postgres) backend, so every run of this file left a permanent
`org_admin`/user/org/project trail in the real dev database, undetected
(0 rows affected raises no error). Fixed the same way every other isolated
test in this suite already handles this (see tests/test_impact_scope_provenance.py,
tests/test_impact_job_authorization.py, tests/test_otm_scenario_to_flow.py):
force IDENTITY to `sqlite` and point `DB_PATH` at a fresh `tmp_path` file for
the duration of each test, so creation AND the existing cleanup calls both
target the same disposable file -- which pytest deletes anyway when the test
ends, so cleanup is now genuinely redundant-but-harmless rather than a false
no-op against the wrong backend entirely.

Run with: python -m pytest tests/test_project_isolation.py -v
"""
import uuid

import aiosqlite
import httpx
import pytest

from app import app
from core.auth import create_access_token, hash_password
import core.database as _database
import core.settings as _settings
from core.database import (
    add_project_member, create_project, create_user, create_user_with_role,
    ensure_organization, get_visible_projects, init_db,
)


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    """Forces every domain (including IDENTITY) onto a fresh, disposable
    SQLite file for this test only -- never the real data/portal.db, and
    never the real Postgres IDENTITY backend this environment normally uses.
    Matches the isolated-DB convention already established elsewhere in this
    suite; see the module docstring for why this was load-bearing here."""
    db_path = tmp_path / "test_project_isolation_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


ROUTES = [
    "/api/copilot/projects/{project_id}",
    "/api/copilot/projects/{project_id}/executions",
    "/api/copilot/projects/{project_id}/process-map",
]


async def _make_two_users_one_project():
    """User A owns a project with an identifiable name; user B has no relation
    to it. Emails are unique per call (uuid suffix) so repeated runs don't
    collide on the users table's unique email constraint.

    Writes go through the _isolated_env fixture's disposable SQLite file, not
    the real data/portal.db or the real Postgres IDENTITY backend. Cleaned up
    by _cleanup() immediately after each test anyway (belt-and-suspenders,
    same anti-fabrication discipline as DECISIONS.md ADR-013), even though
    pytest's tmp_path teardown would discard the whole file regardless."""
    suffix = uuid.uuid4().hex[:8]
    pw_hash = hash_password("test-password-not-real")
    user_a = await create_user(f"isolation-a-{suffix}@test.local", f"isolation-a-{suffix}", pw_hash)
    user_b = await create_user(f"isolation-b-{suffix}@test.local", f"isolation-b-{suffix}", pw_hash)
    project = await create_project(
        user_a["id"], f"Project-A-Secret-{suffix}", "Client A Secret Co", ["Financials"],
    )
    return {
        "project_id": project["id"],
        "project_name": project["name"],
        "user_a_id": user_a["id"],
        "user_b_id": user_b["id"],
        "token_a": create_access_token(user_a["id"], user_a["email"]),
        "token_b": create_access_token(user_b["id"], user_b["email"]),
    }


async def _cleanup(ctx: dict) -> None:
    # _database.DB_PATH (not a bare imported name) -- must be looked up fresh
    # on every call so this always targets whatever _isolated_env pointed it
    # at for THIS test, never a value captured once at import time.
    async with aiosqlite.connect(_database.DB_PATH) as conn:
        await conn.execute("DELETE FROM copilot_projects WHERE id=?", (ctx["project_id"],))
        await conn.execute("DELETE FROM users WHERE id IN (?,?)", (ctx["user_a_id"], ctx["user_b_id"]))
        await conn.commit()


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.anyio
@pytest.mark.parametrize("route_template", ROUTES)
async def test_user_cannot_read_another_users_project(route_template):
    ctx = await _make_two_users_one_project()
    try:
        url = route_template.format(project_id=ctx["project_id"])
        async with _client() as client:
            resp = await client.get(url, headers={"Authorization": f"Bearer {ctx['token_b']}"})

        # get_project()'s None-on-mismatch branch -> every covered route's own
        # `if not project: raise HTTPException(404, ...)` -- frozen as the invariant.
        assert resp.status_code == 404, (
            f"{route_template} returned {resp.status_code} instead of 404 for a "
            f"user who doesn't own the project"
        )
        # Belt-and-suspenders: even on an unexpected status, the body must never
        # contain the owning project's identifying name -- catches the realistic
        # failure mode where a route checks ownership on the primary object but
        # leaks fields from an unfiltered joined query.
        assert ctx["project_name"] not in resp.text, (
            f"{route_template} leaked project A's name in the response body"
        )
    finally:
        await _cleanup(ctx)


@pytest.mark.anyio
@pytest.mark.parametrize("route_template", ROUTES)
async def test_owner_can_read_own_project(route_template):
    """Sanity check the fixture and routes aren't vacuously passing -- the
    real owner must still get a 200, or the 404 assertions above prove
    nothing about isolation specifically (could just be a broken route)."""
    ctx = await _make_two_users_one_project()
    try:
        url = route_template.format(project_id=ctx["project_id"])
        async with _client() as client:
            resp = await client.get(url, headers={"Authorization": f"Bearer {ctx['token_a']}"})

        assert resp.status_code == 200, (
            f"{route_template} returned {resp.status_code} for the actual project "
            f"owner -- fixture or route broken, not an isolation result"
        )
    finally:
        await _cleanup(ctx)


# ── Org-level visibility (Part A) ─────────────────────────────────────────────

_PROJECT_ROUTE = "/api/copilot/projects/{project_id}"


async def _make_org_scenario():
    """Two orgs. Org 1 has an owner (project_admin) who owns project P, an
    org_admin, and a second non-owner project_admin. Org 2 has its own
    org_admin. A super_admin sits in org 2 to prove org-independence.

    All accounts get a role + org_id via create_user_with_role (the seeding
    path), and P is created with org 1's org_id via create_project."""
    suffix = uuid.uuid4().hex[:8]
    pw = hash_password("test-password-not-real")
    org1 = await ensure_organization(f"IsolationOrg1-{suffix}")
    org2 = await ensure_organization(f"IsolationOrg2-{suffix}")

    async def mk(tag, role, org_id):
        u = await create_user_with_role(
            f"iso-{tag}-{suffix}@test.local", f"iso-{tag}-{suffix}", pw, role, org_id=org_id
        )
        return u

    owner = await mk("owner", "project_admin", org1)
    org_admin_same = await mk("oa-same", "org_admin", org1)
    org_admin_other = await mk("oa-other", "org_admin", org2)
    padmin_same = await mk("pa-same", "project_admin", org1)
    superadmin = await mk("super", "super_admin", org2)

    project = await create_project(
        owner["id"], f"OrgProject-Secret-{suffix}", "Org1 Client Co", ["Financials"],
        org_id=org1,
    )
    ids = [owner["id"], org_admin_same["id"], org_admin_other["id"],
           padmin_same["id"], superadmin["id"]]
    return {
        "project_id": project["id"],
        "project_name": project["name"],
        "org1": org1, "org2": org2,
        "user_ids": ids,
        "owner": owner,
        "org_admin_same": org_admin_same,
        "org_admin_other": org_admin_other,
        "padmin_same": padmin_same,
        "superadmin": superadmin,
        "token": lambda u: create_access_token(u["id"], u["email"]),
    }


async def _cleanup_org(ctx: dict) -> None:
    async with aiosqlite.connect(_database.DB_PATH) as conn:
        await conn.execute("DELETE FROM copilot_projects WHERE id=?", (ctx["project_id"],))
        await conn.executemany("DELETE FROM users WHERE id=?", [(i,) for i in ctx["user_ids"]])
        # Scoped org deletes only -- never a bare DELETE FROM organizations.
        await conn.execute("DELETE FROM organizations WHERE id IN (?,?)", (ctx["org1"], ctx["org2"]))
        await conn.commit()


async def _get_project_as(ctx, user):
    url = _PROJECT_ROUTE.format(project_id=ctx["project_id"])
    async with _client() as client:
        return await client.get(url, headers={"Authorization": f"Bearer {ctx['token'](user)}"})


@pytest.mark.anyio
async def test_org_admin_cannot_read_teammates_project_same_org_without_membership():
    """G1-1 Step 3 — same-org org_admin access alone is no longer
    sufficient; explicit project membership is required (reverses the
    org-level read rule ADR-034 previously documented here -- see CLAUDE.md's
    Tenant-Scope Enforcement section)."""
    ctx = await _make_org_scenario()
    try:
        resp = await _get_project_as(ctx, ctx["org_admin_same"])
        assert resp.status_code == 404, (
            f"org_admin in the same org (not an explicit member) got {resp.status_code}, "
            f"expected 404 -- same-org admin access must not substitute for project membership"
        )
    finally:
        await _cleanup_org(ctx)


@pytest.mark.anyio
async def test_org_admin_can_read_teammates_project_with_explicit_membership():
    ctx = await _make_org_scenario()
    try:
        await add_project_member(ctx["project_id"], ctx["org_admin_same"]["id"])
        resp = await _get_project_as(ctx, ctx["org_admin_same"])
        assert resp.status_code == 200, (
            f"org_admin with an explicit project_members grant got {resp.status_code}, expected 200"
        )
    finally:
        await _cleanup_org(ctx)


@pytest.mark.anyio
async def test_org_admin_cannot_read_project_different_org():
    """The demo1/demo2 cross-org isolation guarantee. Most important test here."""
    ctx = await _make_org_scenario()
    try:
        resp = await _get_project_as(ctx, ctx["org_admin_other"])
        assert resp.status_code == 404, (
            f"org_admin in a DIFFERENT org got {resp.status_code}, expected 404 -- "
            f"cross-org project leak (this is the demo1/demo2 regression case)"
        )
        assert ctx["project_name"] not in resp.text, "leaked cross-org project name in body"
    finally:
        await _cleanup_org(ctx)


@pytest.mark.anyio
async def test_project_admin_cannot_read_teammates_project_same_org():
    """Non-admin roles stay owner-only even within the same org."""
    ctx = await _make_org_scenario()
    try:
        resp = await _get_project_as(ctx, ctx["padmin_same"])
        assert resp.status_code == 404, (
            f"non-owner project_admin in the same org got {resp.status_code}, "
            f"expected 404 -- org visibility must not extend below org_admin"
        )
        assert ctx["project_name"] not in resp.text
    finally:
        await _cleanup_org(ctx)


@pytest.mark.anyio
async def test_super_admin_can_read_any_project():
    ctx = await _make_org_scenario()
    try:
        resp = await _get_project_as(ctx, ctx["superadmin"])
        assert resp.status_code == 200, (
            f"super_admin got {resp.status_code}, expected 200 -- super_admin "
            f"should see any project regardless of org"
        )
    finally:
        await _cleanup_org(ctx)


@pytest.mark.anyio
async def test_get_visible_projects_matches_route_visibility():
    """Direct (non-HTTP) check that get_visible_projects agrees with
    get_project_for_user -- they have independently-written SQL that could
    drift. Since G1-1 Step 3, same-org admin access alone no longer lists the
    project; an explicit project_members grant does."""
    ctx = await _make_org_scenario()
    try:
        same_ids = {p["id"] for p in await get_visible_projects(ctx["org_admin_same"])}
        other_ids = {p["id"] for p in await get_visible_projects(ctx["org_admin_other"])}
        assert ctx["project_id"] not in same_ids, (
            "org_admin_same should not list its org's project without explicit membership"
        )
        assert ctx["project_id"] not in other_ids, "org_admin_other sees a foreign org's project in list"

        await add_project_member(ctx["project_id"], ctx["org_admin_same"]["id"])
        same_ids_after = {p["id"] for p in await get_visible_projects(ctx["org_admin_same"])}
        assert ctx["project_id"] in same_ids_after, "explicit membership should now list the project"
    finally:
        await _cleanup_org(ctx)


# ── Isolation self-check (regression guard for the leak this file used to cause) ──

@pytest.mark.anyio
async def test_identity_writes_are_isolated_from_real_backend():
    """Proves the fix itself, not just that the fixtures still work: with
    _isolated_env active, IDENTITY resolves to a disposable SQLite file, and
    a user created here is genuinely absent from the real IDENTITY backend
    this environment normally uses for that domain. A future regression that
    silently drops the fixture's IDENTITY override (e.g. someone deleting
    the monkeypatch.setitem call) would make this test fail loudly instead
    of quietly resuming the old leak."""
    from core.repository import DatabaseDomain, router as _repo
    from core.settings import settings as _live_settings

    assert _live_settings.database_backend_map["identity"] == "sqlite"
    assert str(_database.DB_PATH) != str(_database.BASE_DIR / "data" / "portal.db")
    assert _database.DB_PATH.exists()

    suffix = uuid.uuid4().hex[:8]
    pw_hash = hash_password("test-password-not-real")
    user = await create_user(f"isolation-selfcheck-{suffix}@test.local", f"isolation-selfcheck-{suffix}", pw_hash)

    # The connection this test's own creation call used really is the
    # isolated SQLite file, not whatever backend "identity" normally maps to
    # outside this fixture (Postgres in this environment, per ADR-055).
    provider = _repo._provider_for(DatabaseDomain.IDENTITY)
    assert provider.__class__.__name__ == "SQLiteConnectionProvider"

    async with aiosqlite.connect(_database.DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT id FROM users WHERE id=?", (user["id"],)) as cur:
            row = await cur.fetchone()
    assert row is not None, "user was not actually written to the isolated file"
