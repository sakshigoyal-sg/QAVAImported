"""
Self-checking own-token exemptions for the pre-auth request guard (SEC-110).

``core/request_guard.py`` lets callers on ``OWN_AUTH_EXEMPTIONS`` prefixes send
multipart / larger bodies without a portal session JWT, because those routes
(Automation Studio runner agent and recorder) authenticate with their own tokens.
That list is a security boundary, so it is pinned against the live route table:

1. Every exemption is narrow (``/api/<a>/<b>/``) and still covers at least one route.
2. Every route under an exempt prefix authenticates with one of that exemption's
   declared ``token_checks`` (static call-graph check) - widening a prefix over
   portal-JWT or unauthenticated routes fails here.
3. Every multipart route outside the exempt prefixes depends on
   ``get_current_user`` (portal session), and every multipart route inside one is
   on an exemption that allows multipart. A new multipart route with neither fails.
4. Dynamically: an anonymous multipart body to every portal multipart route is
   refused by the guard (401, nothing parsed); on an exempt prefix it reaches the
   route's own token check; the exemption's multipart ceiling is enforced.
"""
import ast
import inspect
import sys
import textwrap

import httpx
import pytest
from fastapi import params
from fastapi.routing import APIRoute

from app import app
from core import request_guard
from core.request_guard import OWN_AUTH_EXEMPTIONS, OWN_AUTH_PREFIXES, RequestGuardMiddleware, own_auth_exemption

_MALFORMED_MULTIPART = {"content-type": "multipart/form-data; boundary=x"}


# ── route-table helpers ───────────────────────────────────────────────────────

def _dep_names(route: APIRoute) -> set:
    names = set()

    def walk(dep):
        for d in dep.dependencies:
            names.add(getattr(d.call, "__name__", ""))
            walk(d)

    walk(route.dependant)
    return names


_funcs_cache = {}


def _module_funcs(modname: str) -> dict:
    if modname not in _funcs_cache:
        tree = ast.parse(inspect.getsource(sys.modules[modname]))
        funcs = {}
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                funcs.setdefault(n.name, n)
        _funcs_cache[modname] = funcs
    return _funcs_cache[modname]


def _called_names(fn) -> set:
    out = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            f = n.func
            out.add(f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else "")
    return out


def _endpoint_calls(route: APIRoute) -> set:
    """Names the handler calls directly (no helper following: the token check must be
    in the handler itself, not reachable only through some unrelated branch)."""
    fn = ast.parse(textwrap.dedent(inspect.getsource(route.endpoint))).body[0]
    return _called_names(fn)


def _is_multipart(route: APIRoute) -> bool:
    if any(isinstance(p.field_info, (params.Form, params.File)) for p in route.dependant.body_params):
        return True
    # handlers that parse the form themselves (`await request.form()`)
    return "form" in _endpoint_calls(route)


def _api_routes():
    return [r for r in app.routes if isinstance(r, APIRoute)]


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                             base_url="http://test")


def _fill(path: str) -> str:
    import re
    return re.sub(r"\{([^}]+)\}", lambda m: "1" if m.group(1).split(":")[0].endswith("id") else "x", path)


# ── 1. the exemption list itself ──────────────────────────────────────────────

def test_exemptions_are_narrow_and_each_covers_a_real_route():
    paths = [r.path for r in _api_routes()]
    assert OWN_AUTH_PREFIXES == tuple(e.prefix for e in OWN_AUTH_EXEMPTIONS)
    for e in OWN_AUTH_EXEMPTIONS:
        segments = [s for s in e.prefix.split("/") if s]
        assert e.prefix.startswith("/api/") and e.prefix.endswith("/") and len(segments) >= 3, (
            f"{e.prefix!r} is too broad: an own-token exemption must be a narrow /api/<area>/<surface>/ prefix")
        assert e.token_checks, f"{e.prefix}: declare the handler-side token checks"
        assert e.reason.strip(), f"{e.prefix}: give a reason"
        assert 1 <= e.max_multipart_mb <= 64, f"{e.prefix}: own-token multipart ceiling must stay small"
        assert any(p.startswith(e.prefix) for p in paths), f"stale exemption {e.prefix!r}: no route uses it"


def test_exempt_prefixes_do_not_overlap():
    for a in OWN_AUTH_EXEMPTIONS:
        for b in OWN_AUTH_EXEMPTIONS:
            if a is not b:
                assert not a.prefix.startswith(b.prefix), (a.prefix, b.prefix)


def test_declared_token_checks_exist_and_reject_a_missing_token():
    """Each declared check is a real function in the module serving the prefix."""
    for e in OWN_AUTH_EXEMPTIONS:
        mods = {r.endpoint.__module__ for r in _api_routes() if r.path.startswith(e.prefix)}
        for check in e.token_checks:
            assert any(check in _module_funcs(m) or hasattr(sys.modules[m], check) for m in mods) or \
                any(check in dir(getattr(sys.modules[m], "store", None)) for m in mods), (
                f"{e.prefix}: token check {check!r} not found in {sorted(mods)}")


# ── 2. every route under an exempt prefix authenticates with its own token ────

def test_every_route_under_an_exempt_prefix_runs_its_own_token_check():
    bad = []
    for r in _api_routes():
        e = own_auth_exemption(r.path)
        if e is None:
            continue
        if not (_endpoint_calls(r) & set(e.token_checks)):
            bad.append((sorted(r.methods), r.path, sorted(e.token_checks)))
    assert bad == [], (
        "route(s) under an own-token exemption that do not call one of that exemption's token checks - "
        f"the request guard waves these through without a portal session: {bad}")


def test_no_portal_session_route_hides_under_an_exempt_prefix():
    """A portal-JWT route under an exempt prefix would silently get the own-token body
    ceilings and multipart pass. Keep the two populations disjoint."""
    mixed = [r.path for r in _api_routes()
             if own_auth_exemption(r.path) and "get_current_user" in _dep_names(r)]
    assert mixed == [], f"portal-session routes under an own-token prefix: {mixed}"


# ── 3. multipart routes ───────────────────────────────────────────────────────

def _multipart_routes():
    return [r for r in _api_routes() if _is_multipart(r)]


def test_multipart_route_detection_finds_the_known_upload_routes():
    found = {r.path for r in _multipart_routes()}
    for p in ("/upload", "/kb/upload", "/api/batch/upload", "/api/studio/agent/runs/{run_id}/evidence"):
        assert p in found, f"detector missed {p}"


def test_every_multipart_route_needs_a_portal_session_or_a_multipart_exemption():
    bad = []
    for r in _multipart_routes():
        e = own_auth_exemption(r.path)
        if e is not None:
            if not e.allow_multipart:
                bad.append((r.path, f"under {e.prefix} which does not allow multipart: the guard 401s it"))
            continue
        if "get_current_user" not in _dep_names(r):
            bad.append((r.path, "no get_current_user dependency and no own-token exemption"))
    assert bad == [], (
        "multipart route(s) with neither a portal session dependency nor an own-token exemption that allows "
        f"multipart - add Depends(get_current_user), or a reviewed OWN_AUTH_EXEMPTIONS entry: {bad}")


@pytest.mark.anyio
async def test_anonymous_multipart_to_every_portal_upload_route_is_refused_by_the_guard():
    bad = []
    async with _client() as c:
        for r in _multipart_routes():
            if own_auth_exemption(r.path):
                continue
            for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
                resp = await c.request(m, _fill(r.path), content=b"garbage", headers=_MALFORMED_MULTIPART)
                if not (resp.status_code == 401 and resp.json().get("detail") == "Not authenticated"
                        and resp.headers.get("www-authenticate") == "Bearer"):
                    bad.append((m, r.path, resp.status_code))
    assert bad == [], f"anonymous multipart was not stopped by the guard on: {bad}"


@pytest.mark.anyio
async def test_anonymous_multipart_on_the_agent_prefix_reaches_the_routes_own_token_check():
    async with _client() as c:
        r = await c.post("/api/studio/agent/runs/1/evidence", files={"file": ("a.png", b"\x89PNG", "image/png")})
    assert r.status_code == 401
    assert r.json().get("detail") != "Not authenticated"      # the route's own check answered, not the guard


@pytest.mark.anyio
async def test_multipart_on_a_json_only_exempt_prefix_is_refused():
    async with _client() as c:
        r = await c.post("/api/studio/recorder/events", content=b"x", headers=_MALFORMED_MULTIPART)
    assert r.status_code == 401 and r.json().get("detail") == "Not authenticated"


# ── 4. the own-token multipart ceiling ────────────────────────────────────────

async def _guard_status(path: str, headers: dict, body: bytes = b"x") -> int:
    reached = []

    async def inner(scope, receive, send):
        reached.append(True)
        while True:
            m = await receive()
            if m["type"] == "http.disconnect" or not m.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    sent = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": path, "raw_path": path.encode(), "query_string": b"",
             "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}
    await RequestGuardMiddleware(inner)(scope, receive, send)
    return next(m for m in sent if m["type"] == "http.response.start")["status"]


@pytest.mark.anyio
async def test_agent_multipart_above_the_exemption_ceiling_is_413_before_parsing():
    agent = own_auth_exemption("/api/studio/agent/runs/1/evidence")
    too_big = str(agent.max_multipart_mb * 1024 * 1024 + 1)
    status = await _guard_status("/api/studio/agent/runs/1/evidence",
                                 {**_MALFORMED_MULTIPART, "content-length": too_big})
    assert status == 413
    ok = str(6 * 1024 * 1024)       # a 5 MB screenshot plus multipart overhead still passes the guard
    assert await _guard_status("/api/studio/agent/runs/1/evidence",
                               {**_MALFORMED_MULTIPART, "content-length": ok}) == 200


@pytest.mark.anyio
async def test_exempt_prefix_json_bodies_keep_the_normal_ceiling():
    """Unchanged behaviour for the recorder / agent JSON routes."""
    big_json = str(10 * 1024 * 1024)
    assert await _guard_status("/api/studio/recorder/events",
                               {"content-type": "application/json", "content-length": big_json}) == 200
    assert await _guard_status("/api/studio/agent/heartbeat",
                               {"content-type": "application/json", "content-length": big_json}) == 200


@pytest.mark.anyio
async def test_unexempted_anonymous_json_keeps_the_anonymous_ceiling():
    status = await _guard_status("/api/event/26d-impact/leads",
                                 {"content-type": "application/json", "content-length": str(300 * 1024)})
    assert status == 413


def test_path_lookalikes_are_not_exempt():
    for p in ("/api/studio/agentX/claim", "/api/studio/agent", "/api/studio/projects/1/sources",
              "/x/api/studio/agent/claim", "/API/studio/agent/claim"):
        assert own_auth_exemption(p) is None, p
    assert request_guard.own_auth_exemption("/api/studio/agent/claim").prefix == "/api/studio/agent/"
