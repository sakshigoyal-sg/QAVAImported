"""The portal transport shares one 401 refresh while retaining the retry limit."""
import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from agent.portal_client import PortalClient


@pytest.mark.anyio
async def test_concurrent_401_responses_share_one_refresh_and_preserve_methods():
    stale_requests = []
    fresh_requests = []
    both_stale = asyncio.Event()
    logins = 0

    async def handle(request):
        nonlocal logins
        if request.url.path == "/auth/login":
            logins += 1
            return httpx.Response(200, json={"access_token": f"token-{logins}"})
        if request.headers["Authorization"] == "Bearer token-1":
            stale_requests.append((request.method, request.url.path))
            if len(stale_requests) == 2:
                both_stale.set()
            await asyncio.wait_for(both_stale.wait(), timeout=2)
            return httpx.Response(401)
        fresh_requests.append((request.method, request.url.path))
        if request.method == "POST":
            assert b"as_draft" in request.content and b"true" in request.content
        return httpx.Response(200, json={"ok": True})

    portal = PortalClient("http://test", "agent@example.test", "fixture")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        portal._client = client
        await portal._login()
        responses = await asyncio.gather(portal.get_kb_stats(), portal.upload_kb_text("Title", "Content"))

    assert responses == [{"ok": True}, {"ok": True}]
    assert logins == 2
    assert sorted(stale_requests) == sorted(fresh_requests) == [("GET", "/kb/stats"), ("POST", "/kb/upload")]


@pytest.mark.anyio
async def test_second_401_propagates_without_repeated_login():
    calls = []

    async def handle(request):
        calls.append(request.url.path)
        if request.url.path == "/auth/login":
            return httpx.Response(200, json={"access_token": "unchanged"})
        return httpx.Response(401)

    portal = PortalClient("http://test", "agent@example.test", "fixture")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        portal._client = client
        await portal._login()
        with pytest.raises(httpx.HTTPStatusError):
            await portal._delete("/test-resource")

    assert calls == ["/auth/login", "/test-resource", "/auth/login", "/test-resource"]


@pytest.mark.anyio
async def test_failed_initial_login_closes_client(monkeypatch):
    portal = PortalClient("http://test", "agent@example.test", "fixture")
    client = AsyncMock()
    monkeypatch.setattr(httpx, "AsyncClient", lambda **_: client)
    monkeypatch.setattr(portal, "_login", AsyncMock(side_effect=RuntimeError("login failed")))

    with pytest.raises(RuntimeError, match="login failed"):
        async with portal:
            pytest.fail("login should not enter the context")

    client.aclose.assert_awaited_once()


@pytest.mark.anyio
@pytest.mark.parametrize("login_failure", [401, 503])
async def test_concurrent_failed_refresh_does_not_reauthenticate_waiters(login_failure):
    both_expired = asyncio.Event()
    expired_requests = 0
    logins = 0

    async def handle(request):
        nonlocal logins, expired_requests
        if request.url.path == "/auth/login":
            logins += 1
            if logins == 2:
                return httpx.Response(login_failure)
            return httpx.Response(200, json={"access_token": f"token-{logins}"})
        if request.headers["Authorization"] == "Bearer token-1":
            expired_requests += 1
            if expired_requests == 2:
                both_expired.set()
            await asyncio.wait_for(both_expired.wait(), timeout=2)
            return httpx.Response(401)
        return httpx.Response(200, json={"ok": True})

    portal = PortalClient("http://test", "agent@example.test", "fixture")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        portal._client = client
        await portal._login()
        errors = await asyncio.gather(portal.get_kb_stats(), portal.get_kb_stats(), return_exceptions=True)

        assert all(isinstance(error, httpx.HTTPStatusError) for error in errors)
        assert sorted(error.response.status_code for error in errors) == sorted([401, login_failure])
        assert logins == 2
        assert expired_requests == 2

        assert await portal.get_kb_stats() == {"ok": True}
        assert logins == 3
