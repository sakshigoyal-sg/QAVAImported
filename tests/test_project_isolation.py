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

Run with: python -m pytest tests/test_project_isolation.py -v
"""
import uuid

import aiosqlite
import httpx
import pytest

from app import app
from core.auth import create_access_token, hash_password
from core.database import DB_PATH, create_project, create_user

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
