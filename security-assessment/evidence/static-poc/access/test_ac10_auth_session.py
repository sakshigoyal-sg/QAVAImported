"""AC-10 (design): unauthenticated 24h account lockout = targeted DoS; logout
revokes only the presented jti (download tokens and other sessions survive)."""
import pytest

from _poc_common import client, iso, user  # noqa: F401

pytestmark = pytest.mark.anyio


async def test_anonymous_attacker_locks_victim_for_24h():
    victim, _ = await user("project_admin")
    async with client() as c:
        for _ in range(3):
            await c.post("/auth/login", json={"email": victim["email"], "password": "wrong-guess-1"})
        r = await c.post("/auth/login", json={"email": victim["email"], "password": "[REDACTED]"})
    assert r.status_code == 423          # the real owner, correct password, is locked out for 24h


async def test_logout_leaves_other_tokens_of_the_same_user_valid():
    u, h = await user("analyst")
    async with client() as c:
        dl = (await c.post("/auth/download-token", headers=h)).json()["token"]
        from core.auth import create_access_token
        other = {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}  # e.g. a second browser
        assert (await c.post("/auth/logout", headers=h)).status_code == 200
        assert (await c.get("/auth/me", headers=h)).status_code == 401
        assert (await c.get("/auth/me", headers=other)).status_code == 200
        assert (await c.get("/auth/me", params={"token": dl})).status_code == 200   # download token outlives logout
