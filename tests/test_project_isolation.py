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

Run with: python -m pytest tests/test_project_isolation.py -v
"""
import uuid

import aiosqlite
import httpx
import pytest

from app import app
from core.auth import create_access_token, hash_password
from core.database import (
    DB_PATH, create_project, create_user, create_user_with_role,
    ensure_organization, get_visible_projects,
)

ROUTES = [
    "/api/copilot/projects/{project_id}",
    "/api/copilot/projects/{project_id}/executions",
    "/api/copilot/projects/{project_id}/process-map",
]


async def _make_two_users_one_project():
    """User A owns a project with an identifiable name; user B has no relation
    to it. Emails are unique per call (uuid suffix) so repeated runs don't
    collide on the users table's unique email constraint.

    core.database has no test-DB override -- this writes into the real
    data/portal.db, same as every other caller of create_user/create_project.
    Cleaned up by _cleanup() immediately after each test, same anti-fabrication
    discipline as DECISIONS.md ADR-013 (delete fabricated test content right
    after verifying, don't leave it sitting in real data)."""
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
    async with aiosqlite.connect(DB_PATH) as conn:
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
    async with aiosqlite.connect(DB_PATH) as conn:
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
async def test_org_admin_can_read_teammates_project_same_org():
    ctx = await _make_org_scenario()
    try:
        resp = await _get_project_as(ctx, ctx["org_admin_same"])
        assert resp.status_code == 200, (
            f"org_admin in the same org got {resp.status_code}, expected 200 -- "
            f"org-level read visibility not engaging"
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
    drift. org_admin_same sees P; org_admin_other does not."""
    ctx = await _make_org_scenario()
    try:
        same_ids = {p["id"] for p in await get_visible_projects(ctx["org_admin_same"])}
        other_ids = {p["id"] for p in await get_visible_projects(ctx["org_admin_other"])}
        assert ctx["project_id"] in same_ids, "org_admin_same missing its org's project in list"
        assert ctx["project_id"] not in other_ids, "org_admin_other sees a foreign org's project in list"
    finally:
        await _cleanup_org(ctx)
