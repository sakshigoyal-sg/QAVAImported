"""
Durable authorization matrix for every HTTP route (security review, 2026-11-04).

The matrix is built from the live route table (``app.routes``), never from a
hand-kept list, so a new route lands in it automatically:

    route -> auth dependency? / RBAC dependency / project-scope check found in
             the handler's call graph / LLM-gated? / module

What it pins:

1. The set of routes reachable WITHOUT a session token is an explicit, reviewed
   allow-list (PUBLIC_ROUTES). A new public route fails here until someone
   consciously adds it with a reason.
2. Every other route answers 401/403 to an anonymous caller and to a garbage token
   (dynamic - requests are really sent, no handler runs).
3. Every route that takes ``{project_id}`` verifies the caller may see that project
   (static call-graph check) and a signed-in non-member really gets 404/403, never
   data (dynamic), including the Automation Studio routes (read-only here).
4. Platform-administrator-only routes stay platform-administrator-only.
5. Any POST route whose handler can reach an LLM call is inside the per-user /
   global cost gate (``_LLM_ROUTE_PATTERNS``).
6. No ``except Exception`` handler hands the exception text to the client.
7. Job / batch / message IDs: another user gets 403/404, not the data. Three
   confirmed gaps in code owned by other workstreams are recorded as non-strict
   ``xfail`` so they turn green by themselves when fixed.

Run ``python tests/test_api_authz_matrix.py`` to print the matrix as a table.
"""
import ast
import asyncio
import inspect
import re
import sys
import textwrap
import time
import uuid
from collections import namedtuple

import httpx
import pytest
from fastapi.routing import APIRoute
from starlette.routing import Route

import app as app_module
import core.database as _database
import core.settings as _settings
from app import app
from core.auth import create_access_token, hash_password
from core.database import create_project, create_user_with_role, init_db

Row = namedtuple("Row", "method path auth rbac params scope llm_gated module endpoint")

# ── what counts as a project / ownership check ────────────────────────────────
SCOPE_CHECKS = {
    "get_project_for_user", "get_project", "resolve_scope", "_kg_for_user", "visible_project_ids",
    "get_visible_projects", "revalidate_or_raise", "_project", "_load_authorized_completed_impact_job",
    "_authorize_job_artifact_read", "_assert_job_owner", "_get_session_or_404", "is_privileged_user",
}

# ── routes that are intentionally reachable without a portal session token ────
PUBLIC_ROUTES = {
    ("GET", "/health"): "infrastructure health check; minimal payload",
    ("GET", "/api/config/current-release"): "constant release code the login page needs",
    ("POST", "/auth/login"): "sign-in",
    ("POST", "/auth/register"): "closed: always 403",
    ("POST", "/auth/logout"): "revokes the presented token; a no-op without one",
    ("GET", "/api/event/26d-impact/catalogue"): "event booth: Oracle's published 26D content",
    ("GET", "/api/event/26d-impact/industry-relevance"): "event booth: InfoBeans' public notes",
    ("POST", "/api/event/26d-impact/leads"): "event booth lead form (validated, rate limited, deduped)",
    ("POST", "/api/marketing/leads"): "marketing homepage lead form (validated, rate limited, deduped)",
    ("GET", "/api/copilot/roles"): "static role labels, no data",
    ("POST", "/api/webhooks/execution"): "HMAC-signed per-source authentication, not a session",
    ("GET", "/"): "marketing landing page",
    ("GET", "/app"): "SPA shell (the API behind it is authenticated)",
    ("GET", "/app/{full_path:path}"): "SPA shell",
    ("GET", "/marketing/oracle-ai-site"): "marketing site",
    ("GET", "/marketing/oracle-ai-site/{full_path:path}"): "marketing site (path-traversal tested elsewhere)",
    ("GET", "/{slug}/"): "marketing pages from a fixed slug allow-list",
    ("GET", "/assets/{full_path:path}"): "marketing assets",
    ("GET", "/event-26d-impact/{full_path:path}"): "event booth static files",
    # Automation Studio (read-only here): own recorder / runner-agent tokens, not a portal session.
    ("POST", "/api/studio/recorder/claim"): "Studio recorder pairing token",
    ("POST", "/api/studio/recorder/events"): "Studio recorder session token",
    ("GET", "/api/studio/recorder/session"): "Studio recorder session token",
    ("GET", "/api/studio/recorder/steps"): "Studio recorder session token",
    ("PUT", "/api/studio/recorder/edits"): "Studio recorder session token",
    ("POST", "/api/studio/recorder/pause"): "Studio recorder session token",
    ("POST", "/api/studio/recorder/finish"): "Studio recorder session token",
    ("POST", "/api/studio/agent/claim"): "Studio runner-agent enrolment token",
    ("POST", "/api/studio/agent/heartbeat"): "Studio runner-agent token",
    ("POST", "/api/studio/agent/runs/{run_id}/check"): "Studio runner-agent token (mid-run access re-check)",
    ("POST", "/api/studio/agent/runs/{run_id}/steps"): "Studio runner-agent token",
    ("POST", "/api/studio/agent/runs/{run_id}/evidence"): "Studio runner-agent token",
    ("POST", "/api/studio/agent/runs/{run_id}/finish"): "Studio runner-agent token",
}
# Served only while settings.api_docs_enabled (development, or ENABLE_API_DOCS=true).
DEV_ONLY_PUBLIC = {
    ("GET", "/openapi.json"), ("GET", "/api/docs"), ("GET", "/api/redoc"), ("GET", "/docs/oauth2-redirect"),
}

# Project-scoped routes that are deliberately NOT visibility-checked: platform
# administrators operate across projects (require_privileged), by design.
PRIVILEGED_PROJECT_ROUTES = {
    ("POST", "/api/config-platform/projects/{project_id}/connections/{env_id}/approve"),
    ("POST", "/api/config-platform/projects/{project_id}/connections/{env_id}/connect"),
    ("GET", "/api/config-platform/projects/{project_id}/connections/{env_id}/status"),
    ("POST", "/api/config-platform/projects/{project_id}/connections/{env_id}/preflight"),
    ("POST", "/api/config-platform/projects/{project_id}/connections/{env_id}/disconnect"),
}

# Routes that must stay behind require_privileged() (platform administrators only).
REQUIRE_PRIVILEGED = PRIVILEGED_PROJECT_ROUTES | {
    ("GET", "/api/config-platform/connections"),
    ("POST", "/api/config-platform/connections"),
    ("DELETE", "/kb/entries/{kb_id}"),
    ("POST", "/api/knowledge-graph/reindex"),
    ("POST", "/api/agents/mesh/dispatch"),
}

# Routes with platform-wide effect on every tenant: super_admin ROLE only, so the demo
# accounts (which pass require_privileged()) cannot reach them. VAPT-004, 2026-11-10.
REQUIRE_SUPER_ADMIN = {
    ("GET", "/api/event/26d-impact/leads/export"),
    ("GET", "/api/marketing/leads/export"),
    ("GET", "/api/admin/platform-keys"),
    ("POST", "/api/admin/platform-keys"),
    ("DELETE", "/api/admin/platform-keys/{provider}"),
    # VAPT-017: the platform detail /health used to disclose anonymously.
    ("GET", "/api/admin/platform-info"),
    # VAPT-012: platform-global ingestion and the shared OTM scenario library
    # (rollback wipes every tenant's overlays) - not an org_admin (tenant) action.
    ("POST", "/api/copilot/admin/ingest/trigger"),
    ("POST", "/api/copilot/admin/ingest/product-docs"),
    ("GET", "/api/copilot/admin/ingest/logs"),
    ("POST", "/api/release-ingestion/trigger"),
    ("GET", "/api/copilot/admin/sources"),
    ("GET", "/api/admin/kb/design-references"),
    ("POST", "/api/admin/otm-scenario-library/register"),
    ("GET", "/api/admin/otm-scenario-library/inspect-dependents"),
    ("POST", "/api/admin/otm-scenario-library/rollback"),
    # PRE-008 (2026-11-13): resetting another user's password is a platform-admin action.
    ("POST", "/api/admin/users/{user_id}/reset-password"),
}

# VAPT-013: POST routes in app._LLM_ROUTE_PATTERNS that are gated by something
# other than require_permission(CREATE_JOB) - every other one must carry CREATE_JOB.
LLM_ROUTES_OTHER_GATE = {
    ("POST", "/kb/upload"): "CREATE_KB (or privileged) inside _resolve_kb_upload_scope",
    ("POST", "/api/kb/smart-ingest"): "CREATE_KB (or privileged) inside _resolve_kb_upload_scope",
    ("POST", "/api/agents/mesh/dispatch"): "require_privileged",
    ("POST", "/api/config-platform/projects/{project_id}/design-documents"): "PLAN_CONFIG_CHANGE in _project()",
    ("POST", "/api/config-platform/projects/{project_id}/assistant/chat"): "PLAN_CONFIG_CHANGE in _project()",
    # VAPT-020: FSCR agent sessions, now inside the cost gate
    ("POST", "/api/config-platform/projects/{project_id}/snapshots"): "PLAN_CONFIG_CHANGE in _gate()",
    ("POST", "/api/config-platform/projects/{project_id}/change-requests/{request_id}/prepare"):
        "APPLY_CONFIG_CHANGE in _gate()",
    ("POST", "/api/config-platform/projects/{project_id}/connections/{env_id}/preflight"): "require_privileged",
}

# POST handlers that reach LLM-provider code but are deliberately outside the cost gate.
LLM_GATE_EXEMPT = {
    ("POST", "/oci/test"): "only parses the OCI JSON into a dict; makes no network call",
    ("POST", "/test-oci-connection"): "alias of /oci/test",
}

# Names whose appearance in a handler's call graph (called OR passed to add_task /
# to_thread) means the request can start model calls.
LLM_MARKERS = {
    "create_ai_client", "generate_test_cases", "extract_requirements", "analyze_release_impact", "analyze_video",
    "chat_turn", "get_enterprise_providers", "call_llm", "_call_with_provider_fallback", "generate_fdd",
    "run_generation_job", "run_impact_job", "run_video_job", "run_fdd_job", "run_enterprise_generation_job",
    "run_session", "extract_document", "ScenarioBuilder", "build_scenario", "generate_draft_steps",
    "compose_flow", "RAGQueryEngine", "QueryEngine", "smart_ingest",
}

_STUB_VALUES = {"release": "26D", "action": "cancel", "decision": "accept", "version": "1"}


# ── matrix construction ───────────────────────────────────────────────────────

def _dep_names(route: APIRoute) -> list:
    names = []

    def walk(dep):
        for d in dep.dependencies:
            names.append(getattr(d.call, "__name__", ""))
            walk(d)

    walk(route.dependant)
    return names


_mod_funcs_cache = {}


def _module_funcs(modname: str) -> dict:
    if modname not in _mod_funcs_cache:
        tree = ast.parse(inspect.getsource(sys.modules[modname]))
        funcs = {}
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                funcs.setdefault(n.name, n)
        _mod_funcs_cache[modname] = funcs
    return _mod_funcs_cache[modname]


def _names_in(fn) -> set:
    out = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
        elif isinstance(n, ast.ImportFrom):
            out.update(al.asname or al.name for al in n.names)
    return out


def _reach(fn, modname: str, depth: int = 0, seen=None) -> set:
    """Every name the handler mentions, following same-module helper functions."""
    seen = seen if seen is not None else set()
    names = _names_in(fn)
    out = set(names)
    if depth < 4:
        funcs = _module_funcs(modname)
        for n in names:
            if n in funcs and n not in seen:
                seen.add(n)
                out |= _reach(funcs[n], modname, depth + 1, seen)
    return out


def build_route_matrix() -> list:
    rows = []
    for r in app.routes:
        if isinstance(r, APIRoute):
            names = _dep_names(r)
            try:
                fn = ast.parse(textwrap.dedent(inspect.getsource(r.endpoint))).body[0]
                reached = _reach(fn, r.endpoint.__module__)
            except (OSError, TypeError, SyntaxError):
                reached = set()
            for m in sorted((r.methods or set()) - {"HEAD", "OPTIONS"}):
                rows.append(Row(
                    m, r.path, "get_current_user" in names,
                    tuple(sorted({n for n in names if n.startswith("require_")})),
                    tuple(p.name for p in r.dependant.path_params),
                    tuple(sorted(reached & SCOPE_CHECKS)),
                    app_module._is_llm_route(r.path) if m == "POST" else None,
                    r.endpoint.__module__.split(".")[-1], r.endpoint))
        elif isinstance(r, Route):  # /openapi.json, /api/docs, /api/redoc ...
            for m in sorted((r.methods or set()) - {"HEAD", "OPTIONS"}):
                rows.append(Row(m, r.path, False, (), (), (), None, "starlette", None))
    return rows


MATRIX = build_route_matrix()


def _fill(path: str, project_id=None) -> str:
    def sub(m):
        name = m.group(1).split(":")[0]
        if name == "project_id" and project_id is not None:
            return str(project_id)
        if name in _STUB_VALUES:
            return _STUB_VALUES[name]
        return "1" if (name.endswith("_id") or name == "id") else "x"
    return re.sub(r"\{([^}]+)\}", sub, path)


def print_matrix() -> None:  # python tests/test_api_authz_matrix.py
    print(f"{'METHOD':7s} {'PATH':88s} AUTH RBAC / SCOPE / LLM-GATED")
    for r in MATRIX:
        extra = ",".join(r.rbac) or "-"
        scope = ",".join(r.scope) or "-"
        print(f"{r.method:7s} {r.path:88s} {'yes ' if r.auth else 'NO  '} {extra} | {scope} | {r.llm_gated}")


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture()
def isolated_db(monkeypatch, tmp_path):
    """Sync on purpose: this module mixes sync and async tests (pytest 9 errors on a
    sync test that depends on an async fixture)."""
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "authz_matrix.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    asyncio.run(init_db())


@pytest.fixture()
def no_rate_limit(monkeypatch):
    from core.cost_tracker import cost_tracker
    monkeypatch.setattr(app_module, "_PER_USER_RPM", 100000)
    monkeypatch.setattr(app_module, "_user_request_times", {})
    monkeypatch.setattr(app_module, "_LOGIN_IP_RATE_LIMIT_PER_MIN", 100000)
    monkeypatch.setattr(app_module, "_login_ip_attempt_times", {})
    monkeypatch.setattr(cost_tracker, "pre_flight", lambda *a, **k: None)


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                             base_url="http://test")


async def _user(role="user"):
    email = f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    u = await create_user_with_role(email, email.split("@")[0], hash_password("Correct-Horse-1"), role)
    return u, {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


# ── 1. the public allow-list is exact ─────────────────────────────────────────

def test_public_routes_are_exactly_the_reviewed_allow_list():
    public = {(r.method, r.path) for r in MATRIX if not r.auth}
    expected = set(PUBLIC_ROUTES) | (DEV_ONLY_PUBLIC if _settings.settings.api_docs_enabled else set())
    assert public - expected == set(), (
        "route(s) reachable without a session token that are not in PUBLIC_ROUTES - add "
        "`Depends(get_current_user)`, or list them with a reason if they are meant to be public")
    assert expected - public == set(), "stale PUBLIC_ROUTES / DEV_ONLY_PUBLIC entries (route no longer public or gone)"


def test_api_docs_are_off_in_production(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.delenv("ENABLE_API_DOCS", raising=False)
    assert _settings.settings.api_docs_enabled is False
    monkeypatch.setenv("ENABLE_API_DOCS", "true")
    assert _settings.settings.api_docs_enabled is True
    monkeypatch.setenv("ENV", "development")
    monkeypatch.delenv("ENABLE_API_DOCS", raising=False)
    assert _settings.settings.api_docs_enabled is True


# ── 2. everything else rejects anonymous callers ──────────────────────────────

@pytest.mark.anyio
async def test_every_non_public_route_rejects_anonymous_and_garbage_tokens(no_rate_limit):
    bad = []
    async with _client() as c:
        for r in MATRIX:
            if not r.auth:
                continue
            url = _fill(r.path)
            for headers in ({}, {"Authorization": "Bearer not-a-real-token"}):
                resp = await c.request(r.method, url, headers=headers)
                if resp.status_code not in (401, 403):
                    bad.append((r.method, r.path, "anon" if not headers else "garbage", resp.status_code))
    assert bad == [], f"routes that answered an unauthenticated caller with something other than 401/403: {bad}"


# ── 3. project scoping ────────────────────────────────────────────────────────

def test_every_project_scoped_route_checks_project_visibility():
    """Static: a handler with a {project_id} path parameter must reach a visibility check
    (get_project_for_user / get_project / resolve_scope / a helper that wraps them)."""
    missing = [(r.method, r.path) for r in MATRIX
               if "project_id" in r.params and not r.scope
               and (r.method, r.path) not in PRIVILEGED_PROJECT_ROUTES]
    assert missing == [], f"project-scoped routes with no visibility check in their call graph: {missing}"


@pytest.mark.anyio
async def test_non_member_cannot_reach_any_project_scoped_route(isolated_db, no_rate_limit):
    """Dynamic: user B (not a member, not privileged) against user A's project on every route
    that has {project_id}. 401/403/404 (or 405/409/422 for a body the route rejects first) are
    fine; a 2xx would be a data leak and a 5xx an unhandled error."""
    owner, _ = await _user("org_admin")
    _, hb = await _user("user")
    project = await create_project(owner["id"], "A", "Client A", ["HCM"])
    bad = []
    async with _client() as c:
        for r in MATRIX:
            if "project_id" not in r.params or (r.method, r.path) in PRIVILEGED_PROJECT_ROUTES:
                continue
            kw = {"json": {}} if r.method in ("POST", "PUT", "PATCH", "DELETE") else {}
            resp = await c.request(r.method, _fill(r.path, project["id"]), headers=hb, **kw)
            if resp.status_code not in (401, 403, 404, 405, 409, 422):
                bad.append((r.method, r.path, resp.status_code))
    assert bad == [], f"a non-member got through on: {bad}"


# ── 4. platform-administrator-only routes stay that way ───────────────────────

def test_sensitive_routes_require_a_platform_administrator():
    have = {(r.method, r.path) for r in MATRIX if "require_privileged" in r.rbac}
    assert REQUIRE_PRIVILEGED <= have, f"lost require_privileged(): {sorted(REQUIRE_PRIVILEGED - have)}"
    assert have <= REQUIRE_PRIVILEGED, (
        f"new platform-admin-only route(s) - add to REQUIRE_PRIVILEGED so a later edit cannot drop the gate: "
        f"{sorted(have - REQUIRE_PRIVILEGED)}")


def test_platform_wide_routes_require_the_super_admin_role():
    have = {(r.method, r.path) for r in MATRIX if "require_super_admin" in r.rbac}
    assert REQUIRE_SUPER_ADMIN <= have, f"lost require_super_admin(): {sorted(REQUIRE_SUPER_ADMIN - have)}"
    assert have <= REQUIRE_SUPER_ADMIN, (
        f"new super_admin-only route(s) - add to REQUIRE_SUPER_ADMIN: {sorted(have - REQUIRE_SUPER_ADMIN)}")


@pytest.mark.anyio
async def test_platform_assets_need_a_platform_administrator(isolated_db, no_rate_limit):
    """Checks that live inside the handler (not visible as a dependency)."""
    _, pa = await _user("project_admin")      # a tenant admin is NOT a platform admin
    _, sa = await _user("super_admin")
    async with _client() as c:
        for method, url, body in [
            ("POST", "/api/prompts/some_prompt/versions", {"template": "x"}),
            ("POST", "/api/prompts/some_prompt/activate/1", None),
            ("POST", "/api/prompts/some_prompt/rollback", None),
            ("POST", "/api/kb/x/approve", {}),
            ("POST", "/api/kb/x/reject", {}),
        ]:
            kw = {"json": body} if body is not None else {}
            assert (await c.request(method, url, headers=pa, **kw)).status_code == 403, (method, url)
        # a super_admin passes the gate (and then gets an ordinary 4xx for the made-up prompt/entry)
        r = await c.post("/api/prompts/some_prompt/rollback", headers=sa)
        assert r.status_code == 400


# ── 5. cost gate coverage ─────────────────────────────────────────────────────

def test_every_post_route_that_can_reach_an_llm_is_inside_the_cost_gate():
    missing = []
    for r in MATRIX:
        if r.method != "POST" or r.endpoint is None or r.llm_gated:
            continue
        if (r.method, r.path) in LLM_GATE_EXEMPT:
            continue
        fn = ast.parse(textwrap.dedent(inspect.getsource(r.endpoint))).body[0]
        hit = _reach(fn, r.endpoint.__module__) & LLM_MARKERS
        if hit:
            missing.append((r.path, sorted(hit)))
    assert missing == [], (
        f"POST route(s) that can start model calls but are not in app._LLM_ROUTE_PATTERNS "
        f"(no per-user / global rate or cost limit applies): {missing}")


def test_every_llm_post_route_requires_create_job():
    """VAPT-013: the viewer role is read-only - every POST the cost gate treats as an
    LLM route carries require_permission(CREATE_JOB) unless listed in LLM_ROUTES_OTHER_GATE."""
    missing = []
    for r in MATRIX:
        if r.method != "POST" or not r.llm_gated or (r.method, r.path) in LLM_ROUTES_OTHER_GATE:
            continue
        if "require_create_job" not in r.rbac:
            missing.append(r.path)
    assert missing == [], f"LLM POST route(s) a viewer can call (no CREATE_JOB): {missing}"
    assert "require_create_job" in next(r.rbac for r in MATRIX
                                        if (r.method, r.path) == ("POST", "/api/copilot/projects"))


# ── 6. error text ─────────────────────────────────────────────────────────────

def _leaky_broad_handlers(path: str) -> list:
    """`except Exception as e` handlers that raise HTTPException / return something built from `e`."""
    src = open(path, encoding="utf-8").read()
    hits = []
    for n in ast.walk(ast.parse(src)):
        if not (isinstance(n, ast.ExceptHandler) and n.name):
            continue
        t = n.type
        names = ([t.id] if isinstance(t, ast.Name) else [e.id for e in t.elts if isinstance(e, ast.Name)]
                 if isinstance(t, ast.Tuple) else [])
        if t is not None and not {"Exception", "BaseException"} & set(names):
            continue
        for sub in ast.walk(n):
            node = sub.exc if isinstance(sub, ast.Raise) else sub.value if isinstance(sub, ast.Return) else None
            if node is None:
                continue
            uses = any(isinstance(x, ast.Name) and x.id == n.name for x in ast.walk(node))
            is_http = isinstance(node, ast.Call) and getattr(node.func, "id", "") == "HTTPException"
            if uses and (is_http or isinstance(sub, ast.Return)):
                hits.append((sub.lineno, n.name))
    return hits


def test_no_broad_exception_handler_returns_the_exception_text():
    allowed = {"_ce"}  # the cost gate deliberately returns CostLimitError's message ("daily budget reached")
    for path in ("app.py", "core/config_platform/routes.py"):
        leaks = [(ln, var) for ln, var in _leaky_broad_handlers(path) if var not in allowed]
        assert leaks == [], f"{path}: broad `except Exception` handler returns the exception text to the client: {leaks}"


# ── 7. job / batch / message ownership ────────────────────────────────────────

@pytest.mark.anyio
async def test_job_routes_reject_a_different_user(isolated_db, no_rate_limit):
    a, ha = await _user()
    _, hb = await _user()
    jid = str(uuid.uuid4())
    job = app_module.Job(job_id=jid, job_type=app_module.JobType.TEST_GENERATION, params={"user_id": a["id"]})
    job.status = app_module.JobStatus.COMPLETE
    app_module.JOB_STORE[jid] = job
    try:
        async with _client() as c:
            assert (await c.get(f"/status/{jid}", headers=ha)).status_code == 200
            for method, url in [("GET", f"/status/{jid}"), ("DELETE", f"/jobs/{jid}"),
                                ("GET", f"/download/{jid}"), ("GET", f"/api/jobs/{jid}/summary"),
                                ("POST", f"/api/jobs/{jid}/retry-failed"), ("GET", f"/api/jobs/{jid}/process-map")]:
                r = await c.request(method, url, headers=hb)
                assert r.status_code in (403, 404), (method, url, r.status_code)
    finally:
        app_module.JOB_STORE.pop(jid, None)


@pytest.mark.anyio
async def test_agent_activity_shows_other_users_jobs_only_to_platform_admins(isolated_db, no_rate_limit):
    a, _ = await _user()
    b, hb = await _user()
    _, sa = await _user("super_admin")
    jid = str(uuid.uuid4())
    app_module.JOB_STORE[jid] = app_module.Job(job_id=jid, job_type=app_module.JobType.TEST_GENERATION,
                                               params={"user_id": a["id"], "original_filename": "acme-secret-fdd.docx"})
    try:
        async with _client() as c:
            as_b = (await c.get("/agent/activity", headers=hb)).json()
            as_admin = (await c.get("/agent/activity", headers=sa)).json()
    finally:
        app_module.JOB_STORE.pop(jid, None)
    ids = lambda body: {x["job_id"] for x in (body.get("activity") or body.get("jobs") or body.get("items") or [])}
    assert jid not in ids(as_b) and "acme-secret-fdd" not in str(as_b)
    assert jid in ids(as_admin)


@pytest.mark.anyio
async def test_batch_routes_reject_a_different_user(isolated_db, no_rate_limit):
    a, _ = await _user()
    _, hb = await _user()
    bid = str(uuid.uuid4())
    batch = app_module.BatchJob(batch_id=bid, params={"user_id": a["id"]})
    batch.status = "complete"
    app_module.BATCH_JOB_STORE[bid] = batch
    try:
        async with _client() as c:
            for url in (f"/batch/status/{bid}", f"/batch/download/{bid}"):
                assert (await c.get(url, headers=hb)).status_code in (403, 404), url
    finally:
        app_module.BATCH_JOB_STORE.pop(bid, None)


@pytest.mark.anyio
async def test_api_batch_status_rejects_a_different_user(isolated_db, no_rate_limit):
    from core import batch_processor as bp
    a, _ = await _user()
    _, hb = await _user()
    bid = "b" * 16
    bp.BATCH_STORE[bid] = bp.Batch(batch_id=bid, job_type="test_generation", user_id=a["id"], project_id="")
    try:
        async with _client() as c:
            assert (await c.get(f"/api/batch/{bid}/status", headers=hb)).status_code in (403, 404)
    finally:
        bp.BATCH_STORE.pop(bid, None)


@pytest.mark.anyio
async def test_message_feedback_requires_owning_the_session(isolated_db, no_rate_limit):
    """Feedback was written by message id alone: any signed-in user could rate (or overwrite the rating of)
    any other user's copilot message. Only the session's owner may; a stranger gets the same 404 as for a
    message that does not exist, and the stored rating stays untouched."""
    a, ha = await _user()
    _, hb = await _user()
    session = await _database.create_chat_session(a["id"], None, "mine")
    msg = await _database.save_chat_message(session["id"], "assistant", "an answer")
    async with _client() as c:
        stranger = await c.post(f"/api/copilot/messages/{msg['id']}/feedback", headers=hb, json={"feedback": "down"})
        missing = await c.post("/api/copilot/messages/999999/feedback", headers=ha, json={"feedback": "up"})
        owner = await c.post(f"/api/copilot/messages/{msg['id']}/feedback", headers=ha, json={"feedback": "up"})
    assert stranger.status_code == 404 and missing.status_code == 404
    assert owner.status_code == 200 and owner.json() == {"ok": True}
    stored = [m for m in await _database.get_chat_messages(session["id"]) if m["id"] == msg["id"]]
    assert stored and stored[0].get("feedback") == "up"


if __name__ == "__main__":
    print_matrix()
