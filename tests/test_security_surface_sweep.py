"""
Application security sweep, 2026-11-08 (SEC-110..SEC-159).

Pins the controls the sweep confirmed in the files it owns, plus regression probes
against the real ``app`` for controls owned elsewhere (headers, CORS, traversal,
auth-token handling). Probes that document an open hand-off are ``xfail(strict=False)``
so they turn green on their own once the hand-off lands.
"""
import gzip

import httpx
import pytest
from starlette.applications import Starlette
from starlette.responses import Response
from starlette.routing import Route

from core.http_compression import NEVER_COMPRESS_PREFIXES, SelectiveGZipMiddleware

BIG = ('{"access_token": "' + "x" * 40 + '", "pad": "' + "portal row " * 300 + '"}').encode()


# ── SEC-113: credential-bearing responses are never compressed ───────────────

def _compress_app():
    async def body(request):
        return Response(BIG, media_type="application/json")

    app = Starlette(routes=[Route("/auth/login", body, methods=["GET", "POST"]),
                            Route("/auth/download-token", body, methods=["POST"]),
                            Route("/api/list", body)])
    app.add_middleware(SelectiveGZipMiddleware, minimum_size=500, compresslevel=5)
    return app


@pytest.mark.anyio
async def test_auth_responses_are_never_gzipped_but_api_json_still_is():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_compress_app()), base_url="http://t") as c:
        login = await c.post("/auth/login", headers={"Accept-Encoding": "gzip"})
        dl = await c.post("/auth/download-token", headers={"Accept-Encoding": "gzip"})
        api = await c.get("/api/list", headers={"Accept-Encoding": "gzip"})
    for r in (login, dl):
        assert "content-encoding" not in r.headers and r.content == BIG
    assert api.headers.get("content-encoding") == "gzip" and api.content == BIG
    assert NEVER_COMPRESS_PREFIXES == ("/auth/",)


# ── probes against the real app ───────────────────────────────────────────────

def _client():
    from app import app
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                             base_url="http://test")


@pytest.mark.anyio
async def test_baseline_security_headers_on_spa_and_api():
    async with _client() as c:
        for path in ("/app", "/health", "/api/releases"):
            r = await c.get(path)
            h = r.headers
            assert h["x-content-type-options"] == "nosniff", path
            assert h["x-frame-options"] == "DENY", path
            assert h["referrer-policy"] == "strict-origin-when-cross-origin", path
            assert "camera=()" in h["permissions-policy"], path
            csp = h["content-security-policy"]
            assert "frame-ancestors 'none'" in csp and "object-src 'none'" in csp, path
            assert "'unsafe-eval'" not in csp, path


@pytest.mark.anyio
async def test_auth_responses_are_not_cacheable():
    async with _client() as c:
        r = await c.post("/auth/login", json={"email": "", "password": ""})
    assert r.headers.get("cache-control") == "no-store"


@pytest.mark.anyio
async def test_foreign_origin_gets_no_cors_grant():
    async with _client() as c:
        r = await c.options("/auth/login", headers={"Origin": "https://evil.example",
                                                    "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in r.headers


@pytest.mark.anyio
@pytest.mark.xfail(strict=False, reason="SEC-111 hand-off: 'unsafe-eval' keyed on a substring, not the bundle paths")
async def test_unsafe_eval_is_not_granted_to_the_spa_shell_via_a_lookalike_path():
    """/app/{full_path} serves the authenticated SPA shell for ANY sub-path, so
    /app/assets/videos/x.html returned the SPA with 'unsafe-eval' + blob: script and
    SAMEORIGIN framing (confirmed against the running server 2026-11-08)."""
    async with _client() as c:
        r = await c.get("/app/assets/videos/x.html")
    assert "'unsafe-eval'" not in r.headers.get("content-security-policy", "")
    assert r.headers.get("x-frame-options") == "DENY"


@pytest.mark.anyio
async def test_hsts_is_sent_on_https_requests():
    from app import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                                 base_url="https://test") as c:
        r = await c.get("/health")
    assert "max-age=" in r.headers.get("strict-transport-security", "")


@pytest.mark.anyio
async def test_static_routes_refuse_path_traversal():
    async with _client() as c:
        for p in ("/assets/..%2f..%2f..%2f.env", "/assets/%2e%2e/%2e%2e/app.py",
                  "/event-26d-impact/..%2f..%2f..%2f..%2fapp.py",
                  "/marketing/oracle-ai-site/..%2f..%2f..%2fapp.py"):
            r = await c.get(p)
            assert r.status_code == 404, p
            assert b"PORTAL_JWT_SECRET" not in r.content and b"import" not in r.content[:200], p


def test_jwt_algorithm_is_pinned_and_alg_none_is_refused():
    import base64
    import json

    from core.auth import ALGORITHM, create_access_token, decode_token
    assert ALGORITHM == "HS256"
    good = create_access_token(1, "a@b.c")
    assert decode_token(good)["sub"] == "1"
    header, payload, _ = good.split(".")
    none_header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    assert decode_token(f"{none_header}.{payload}.") is None
    assert decode_token(f"{header}.{payload}.AAAA") is None
    forged_payload = base64.urlsafe_b64encode(json.dumps({"sub": "999"}).encode()).rstrip(b"=").decode()
    assert decode_token(f"{header}.{forged_payload}.{good.split('.')[2]}") is None


@pytest.mark.anyio
async def test_session_token_is_refused_in_the_query_string_and_download_token_is_get_only():
    from core.auth import create_access_token, create_download_token
    session = create_access_token(1, "a@b.c")
    dl = create_download_token(1, "a@b.c")
    async with _client() as c:
        assert (await c.get(f"/history?token={session}")).status_code == 401
        assert (await c.post(f"/api/copilot/sessions?token={dl}", json={})).status_code == 401
        assert (await c.get("/history", headers={"Authorization": f"Bearer {dl}"})).status_code == 401


def test_expired_token_is_refused():
    from datetime import timedelta

    from core.auth import _encode, decode_token
    assert decode_token(_encode(1, "a@b.c", timedelta(seconds=-5))) is None
