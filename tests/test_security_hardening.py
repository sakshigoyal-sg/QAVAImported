"""
Regression tests for the 2026-10-17 security hardening pass:

  - unauthenticated path traversal through the marketing-site file server
  - login lockout (3 failed attempts -> 24h lock), uniform for unknown emails
  - token revocation on logout; ?token= only for short-lived download tokens
  - knowledge-graph tenant scoping (non-admins see only their own projects)
  - KB writes / plugin execute / mesh dispatch restricted by role
  - outbound URL validation (webhooks, plugins, Jira)
  - per-user rate limit on LLM-backed routes
  - /api/config-download owner check

Same isolated temp-DB pattern as tests/test_project_isolation.py: every
domain, IDENTITY included, points at a disposable SQLite file per test.
"""
import asyncio
import socket
import uuid

import httpx
import pytest
from fastapi import HTTPException

import app as app_module
from app import app
import core.database as _database
import core.settings as _settings
from core import auth_store
from core.auth import create_access_token, hash_password
from core.database import create_project, create_user, create_user_with_role, init_db
from core.url_safety import UnsafeURLError, validate_outbound_url


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    # A SYNC autouse fixture: this module mixes sync and async tests, and pytest 9
    # errors on a sync test that depends on an async fixture. Creating the schema
    # with asyncio.run() serves both kinds.
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "test_security_hardening.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    # SEC-114's per-IP login limiter is a module-level dict; the ASGI test
    # transport presents every request as 127.0.0.1, so reset it per test
    # (same pattern as _user_request_times below) rather than let this
    # module's own repeated /auth/login calls accumulate.
    monkeypatch.setattr(app_module, "_login_ip_attempt_times", {})
    asyncio.run(init_db())
    yield


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _uniq(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@test.local"


async def _user(role: str = "user", password: str = "Correct-Horse-1", email: str = None):
    email = email or _uniq(role)
    if role == "user":
        u = await create_user(email, email.split("@")[0], hash_password(password))
    else:
        u = await create_user_with_role(email, email.split("@")[0], hash_password(password), role)
    return u, create_access_token(u["id"], u["email"])


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ── Path traversal ────────────────────────────────────────────────────────────

@pytest.mark.anyio
@pytest.mark.parametrize("path", [
    "/assets/..%2f..%2f..%2f..%2f.env",
    "/assets/..%2f..%2f..%2fdata%2f.fernet_key",
    "/marketing/oracle-ai-site/..%2f..%2f..%2f.env",
    "/marketing/oracle-ai-site/assets/..%2f..%2f..%2f..%2fapp.py",
])
async def test_marketing_file_server_rejects_traversal(path):
    async with _client() as c:
        r = await c.get(path)
    assert r.status_code == 404
    assert b"PORTAL_JWT_SECRET" not in r.content and b"FastAPI" not in r.content


@pytest.mark.anyio
async def test_marketing_file_server_still_serves_real_assets():
    async with _client() as c:
        r = await c.get("/assets/nav.js")
    assert r.status_code == 200


# ── Login lockout ─────────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_three_failed_logins_lock_the_account_for_24h():
    u, _ = await _user()
    async with _client() as c:
        r1 = await c.post("/auth/login", json={"email": u["email"], "password": "wrong-1"})
        r2 = await c.post("/auth/login", json={"email": u["email"], "password": "wrong-2"})
        r3 = await c.post("/auth/login", json={"email": u["email"], "password": "wrong-3"})
        r4 = await c.post("/auth/login", json={"email": u["email"], "password": "Correct-Horse-1"})
    assert r1.status_code == 401 and "2 attempts left" in r1.json()["detail"]
    assert r2.status_code == 401 and "1 attempt left" in r2.json()["detail"]
    assert r3.status_code == 423 and "locked" in r3.json()["detail"]
    # The right password does not get through while locked.
    assert r4.status_code == 423 and "24 hours" in r4.json()["detail"]
    import time
    state = await auth_store.get_lock_state(u["email"])
    assert state["locked"]
    assert abs(state["locked_until"] - (time.time() + 24 * 3600)) < 60


@pytest.mark.anyio
async def test_successful_login_resets_the_counter_and_unlock_clears_lock():
    u, _ = await _user()
    async with _client() as c:
        await c.post("/auth/login", json={"email": u["email"], "password": "wrong"})
        ok = await c.post("/auth/login", json={"email": u["email"], "password": "Correct-Horse-1"})
        assert ok.status_code == 200
        assert (await auth_store.get_lock_state(u["email"]))["failed_count"] == 0
        for _ in range(3):
            await c.post("/auth/login", json={"email": u["email"], "password": "wrong"})
        assert (await c.post("/auth/login", json={"email": u["email"], "password": "Correct-Horse-1"})).status_code == 423
        await auth_store.clear_failed_logins(u["email"])
        assert (await c.post("/auth/login", json={"email": u["email"], "password": "Correct-Horse-1"})).status_code == 200


@pytest.mark.anyio
async def test_unknown_email_gets_identical_responses():
    """No account enumeration: same messages and same lock behaviour."""
    async with _client() as c:
        msgs = [(await c.post("/auth/login", json={"email": _uniq("ghost"), "password": "x"})).json()["detail"]]
        u, _ = await _user()
        msgs.append((await c.post("/auth/login", json={"email": u["email"], "password": "x"})).json()["detail"])
    assert msgs[0] == msgs[1]


# ── Tokens ────────────────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_logout_revokes_the_token():
    u, token = await _user()
    async with _client() as c:
        assert (await c.get("/auth/me", headers=_h(token))).status_code == 200
        assert (await c.post("/auth/logout", headers=_h(token))).status_code == 200
        assert (await c.get("/auth/me", headers=_h(token))).status_code == 401


@pytest.mark.anyio
async def test_session_token_refused_in_query_string_download_token_accepted():
    u, token = await _user()
    async with _client() as c:
        assert (await c.get(f"/auth/me?token={token}")).status_code == 401
        dl = (await c.post("/auth/download-token", headers=_h(token), json={"path": "/auth/me"})).json()["token"]
        assert (await c.get(f"/auth/me?token={dl}")).status_code == 200
        # A download token is not a session token, and is GET-only.
        assert (await c.get("/auth/me", headers=_h(dl))).status_code == 401
        assert (await c.post(f"/api/admin/platform-keys?token={dl}", data={"provider": "groq", "api_key": "k"})).status_code == 401
        # SEC-116: a download token opens only the path it was minted for.
        assert (await c.get(f"/api/config-download?filename=x.xlsx&token={dl}")).status_code == 401


# ── Knowledge graph tenant scoping ────────────────────────────────────────────

@pytest.mark.anyio
async def test_kg_entities_scoped_to_callers_projects_for_non_admins():
    from core.knowledge_graph import KnowledgeGraph, EntityType
    owner, owner_token = await _user()
    other, other_token = await _user()
    admin, admin_token = await _user("super_admin")
    proj = await create_project(owner["id"], "Owner project", "Owner Co", ["Financials"])
    secret = f"Owner-secret-case-{uuid.uuid4().hex[:6]}"
    KnowledgeGraph().add_entity(EntityType.TEST_CASE, secret, {"module": "GL"}, project_id=str(proj["id"]))

    async def names(token, **params):
        async with _client() as c:
            r = await c.get("/api/knowledge-graph/entities", headers=_h(token),
                            params={"entity_type": "test_case", "limit": 5000, **params})
        return r, {e["name"] for e in (r.json() if r.status_code == 200 else [])}

    _, seen = await names(owner_token)
    assert secret in seen
    _, seen = await names(other_token)
    assert secret not in seen
    r, _ = await names(other_token, project_id=str(proj["id"]))
    assert r.status_code == 404
    _, seen = await names(admin_token)
    assert secret in seen


@pytest.mark.anyio
async def test_kg_stats_scoped_for_non_admins():
    from core.knowledge_graph import KnowledgeGraph, EntityType
    owner, owner_token = await _user()
    _, other_token = await _user()
    proj = await create_project(owner["id"], "P", "C", ["Financials"])
    empty = await create_project(owner["id"], "Empty", "C", ["Financials"])
    for i in range(3):
        KnowledgeGraph().add_entity(EntityType.TEST_CASE, f"tc-{i}", {}, project_id=str(proj["id"]))
    async with _client() as c:
        url = "/api/knowledge-graph/stats"
        for project, expected in [(proj, 3), (empty, 0)]:
            selected = await c.get(url, headers=_h(owner_token), params={"project_id": project["id"]})
            assert selected.status_code == 200
            assert selected.json()["by_type"].get("test_case", 0) == expected
        denied = await c.get(url, headers=_h(other_token), params={"project_id": proj["id"]})
        assert denied.status_code == 404
        r = await c.get(url, headers=_h(other_token))
    assert r.status_code == 200
    assert r.json()["by_type"].get("test_case", 0) == 0


# ── Role restrictions ─────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_kb_writes_restricted_to_privileged_users():
    _, user_token = await _user()
    _, pa_token = await _user("project_admin")   # a tenant admin is NOT enough
    _, admin_token = await _user("super_admin")
    async with _client() as c:
        assert (await c.delete("/kb/entries/does-not-exist", headers=_h(user_token))).status_code == 403
        assert (await c.delete("/kb/entries/does-not-exist", headers=_h(pa_token))).status_code == 403
        assert (await c.post("/api/kb/x/approve", headers=_h(pa_token), json={})).status_code == 403
        # SEC-082: /kb/upload is no longer privileged-only — a project member may
        # upload into their OWN project's KB. A non-privileged caller with no
        # project_id (as here) is rejected 422, not 403 (see test_kb_upload_scope.py
        # for the full project-scoped matrix: member/non-member/viewer/admin-global).
        assert (await c.post("/kb/upload", headers=_h(user_token),
                             data={"entry_type": "test_cases"},
                             files={"file": ("a.csv", b"a,b\n", "text/csv")})).status_code == 422
        # JSON import (quarantined pending review) stays a platform-admin action.
        assert (await c.post("/kb/upload", headers=_h(user_token),
                             data={"entry_type": "test_generation"},
                             files={"file": ("a.json", b"{}", "application/json")})).status_code == 403
        # Privileged: passes the gate, then a normal 404 for the missing entry.
        assert (await c.delete("/kb/entries/does-not-exist", headers=_h(admin_token))).status_code == 404


@pytest.mark.anyio
async def test_platform_api_keys_are_super_admin_only_and_never_leak_the_raw_value():
    # Provider LLM keys are platform-wide and admin-managed (2026-11-05) — no
    # user, including a tenant project_admin, can view or set them, and the
    # list endpoint never returns the decrypted secret.
    _, user_token = await _user()
    _, pa_token = await _user("project_admin")
    _, admin_token = await _user("super_admin")
    async with _client() as c:
        for tok in (user_token, pa_token):
            assert (await c.get("/api/admin/platform-keys", headers=_h(tok))).status_code == 403
            assert (await c.post("/api/admin/platform-keys", headers=_h(tok),
                                 data={"provider": "groq", "api_key": "k"})).status_code == 403
            assert (await c.delete("/api/admin/platform-keys/groq", headers=_h(tok))).status_code == 403

        assert (await c.post("/api/admin/platform-keys", headers=_h(admin_token),
                             data={"provider": "groq", "api_key": "gsk_real_secret_value"})).status_code == 200
        listed = (await c.get("/api/admin/platform-keys", headers=_h(admin_token))).json()
        assert listed["groq"]["configured"] is True
        assert "gsk_real_secret_value" not in str(listed)
        assert listed["groq"]["masked_key"].endswith("alue")

        assert (await c.delete("/api/admin/platform-keys/groq", headers=_h(admin_token))).status_code == 200
        listed = (await c.get("/api/admin/platform-keys", headers=_h(admin_token))).json()
        assert "groq" not in listed


def test_demo_accounts_are_not_privileged():
    """VAPT-004 / PRE-007 / SEC-043 (2026-11-13): is_privileged_user() is now
    the super_admin ROLE only — the demo accounts (project_admin by role)
    hold no platform-wide power any more."""
    from core.rbac import is_privileged_user
    assert not is_privileged_user({"email": "demo1@infobeans.com", "role": "project_admin"})
    assert not is_privileged_user({"email": "DEMO2@infobeans.com", "role": "project_admin"})
    assert is_privileged_user({"email": "x@y.z", "role": "super_admin"})
    assert not is_privileged_user({"email": "demo1@infobeans.com.evil.io", "role": "user"})
    assert not is_privileged_user({"email": "someone@infobeans.com", "role": "project_admin"})


@pytest.mark.anyio
async def test_demo_account_gets_403_on_privileged_route_and_a_scoped_kg_view():
    """VAPT-004 / PRE-007 / SEC-043 (2026-11-13): demo1 is project_admin by
    role, used to pass require_privileged() and get the full, unscoped
    knowledge graph. Now it is 403'd like any other project_admin and its KG
    reads are scoped to its own projects only."""
    from core.knowledge_graph import KnowledgeGraph, EntityType
    demo, demo_token = await _user("project_admin", email="demo1@infobeans.com")
    other, _ = await _user()
    own_proj = await create_project(demo["id"], "Demo project", "Demo Co", ["Financials"])
    other_proj = await create_project(other["id"], "Other project", "Other Co", ["Financials"])
    secret = f"Other-secret-case-{uuid.uuid4().hex[:6]}"
    KnowledgeGraph().add_entity(EntityType.TEST_CASE, secret, {"module": "GL"}, project_id=str(other_proj["id"]))

    async with _client() as c:
        assert (await c.post("/api/knowledge-graph/reindex", headers=_h(demo_token))).status_code == 403
        assert (await c.post("/api/agents/mesh/dispatch", headers=_h(demo_token),
                             json={"capability": "x"})).status_code == 403
        r = await c.get("/api/knowledge-graph/entities", headers=_h(demo_token),
                        params={"entity_type": "test_case", "limit": 5000})
        assert r.status_code == 200
        seen = {e["name"] for e in r.json()}
        assert secret not in seen
        r = await c.get("/api/knowledge-graph/entities", headers=_h(demo_token),
                        params={"entity_type": "test_case", "limit": 5000, "project_id": str(other_proj["id"])})
        assert r.status_code == 404


@pytest.mark.anyio
async def test_plugin_execute_requires_manage_plugins_and_blocks_internal_urls():
    _, user_token = await _user()
    _, pa_token = await _user("project_admin")
    body = {"capability": "notify", "config": {"webhook_url": "http://127.0.0.1:6379/"}, "payload": {}}
    async with _client() as c:
        assert (await c.post("/api/plugins/slack/execute", headers=_h(user_token), json=body)).status_code == 403
        r = await c.post("/api/plugins/slack/execute", headers=_h(pa_token), json=body)
    assert r.status_code in (400, 404)  # 404 if the slack plugin isn't registered in tests
    if r.status_code == 400:
        assert "private or internal" in r.json()["detail"] or "Unknown capability" in r.json()["detail"]


@pytest.mark.anyio
async def test_mesh_dispatch_and_reindex_need_privileged_user():
    _, pa_token = await _user("project_admin")
    async with _client() as c:
        assert (await c.post("/api/agents/mesh/dispatch", headers=_h(pa_token), json={"capability": "x"})).status_code == 403
        assert (await c.post("/api/knowledge-graph/reindex", headers=_h(pa_token))).status_code == 403


# ── Outbound URL validation ───────────────────────────────────────────────────

@pytest.mark.parametrize("url", [
    "http://127.0.0.1/hook", "http://localhost:8000/", "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.5/", "http://[::1]/", "http://[::ffff:127.0.0.1]/", "file:///etc/passwd",
    "gopher://example.com/", "http://user:pw@example.com/", "http://metadata.google.internal/",
])
def test_outbound_url_rejects_internal_targets(url):
    with pytest.raises(UnsafeURLError):
        validate_outbound_url(url)


def test_outbound_url_rejects_hostname_resolving_to_private_ip(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", 443))])
    with pytest.raises(UnsafeURLError):
        validate_outbound_url("https://looks-public.example.com/hook")


def test_outbound_url_accepts_public_host(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))])
    assert validate_outbound_url("https://hooks.example.com/x") == "https://hooks.example.com/x"


def test_every_webhook_route_helper_validates():
    with pytest.raises(HTTPException) as exc:
        app_module._clean_webhook("http://127.0.0.1/x")
    assert exc.value.status_code == 400
    assert app_module._clean_webhook("   ") is None


# ── Per-user rate limit on LLM routes ─────────────────────────────────────────

@pytest.mark.anyio
async def test_llm_routes_are_rate_limited_per_user(monkeypatch):
    monkeypatch.setattr(app_module, "_PER_USER_RPM", 2)
    monkeypatch.setattr(app_module, "_user_request_times", {})
    _, token = await _user()
    async with _client() as c:
        codes = [(await c.post("/api/copilot/chat", headers=_h(token), json={})).status_code for _ in range(3)]
    assert codes[2] == 429 and codes[0] != 429 and codes[1] != 429


def test_gate_covers_the_expensive_routes():
    for path in ("/upload", "/impact/analyze", "/fdd/generate", "/video/upload", "/api/copilot/chat",
                 "/enterprise/generate", "/scenario/generate", "/batch/upload", "/api/kb/smart-ingest"):
        assert app_module._is_llm_route(path), path
    assert not app_module._is_llm_route("/auth/login")


# ── Config-review download ownership ─────────────────────────────────────────

@pytest.mark.anyio
async def test_config_download_only_for_the_owner(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "OUTPUT_DIR", tmp_path)
    owner, owner_token = await _user()
    _, other_token = await _user()
    f = tmp_path / "ConfigReview_GL_20261017_1200.xlsx"
    f.write_bytes(b"PK\x03\x04 fake")
    (tmp_path / (f.name + ".owner")).write_text(str(owner["id"]))
    dl_path = "/api/config-download"
    async with _client() as c:
        dl_owner = (await c.post("/auth/download-token", headers=_h(owner_token),
                                 json={"path": dl_path})).json()["token"]
        dl_other = (await c.post("/auth/download-token", headers=_h(other_token),
                                 json={"path": dl_path})).json()["token"]
        ok = await c.get(f"/api/config-download?filename={f.name}&token={dl_owner}")
        no = await c.get(f"/api/config-download?filename={f.name}&token={dl_other}")
    assert ok.status_code == 200
    assert no.status_code == 404


# ── SEC-111: CSP/X-Frame video-bundle path must be exact-prefix, not substring ─

def test_video_bundle_path_exact_prefix_not_substring():
    is_video = app_module._is_video_bundle_path
    assert is_video("/assets/videos/erp.html")
    assert is_video("/marketing/oracle-ai-site/assets/videos/scm.html")
    # The bug: a path merely CONTAINING "/assets/videos/" used to match too.
    assert not is_video("/app/assets/videos/x.html")
    assert not is_video("/anything/assets/videos/x.html")
    assert not is_video("/assets/videos/nested/x.html")
    assert not is_video("/assets/videos/x.htm")
    assert not is_video("/assets/other/x.html")


@pytest.mark.anyio
async def test_unsafe_eval_csp_not_granted_outside_the_real_bundle_path():
    async with _client() as c:
        spoofed = await c.get("/app/assets/videos/x.html")
    csp = spoofed.headers.get("content-security-policy", "")
    assert "unsafe-eval" not in csp
    assert spoofed.headers.get("x-frame-options") != "SAMEORIGIN"


# ── SEC-114: per-IP login rate limit ──────────────────────────────────────────

@pytest.mark.anyio
async def test_login_is_throttled_per_ip_independent_of_account_lockout(monkeypatch):
    monkeypatch.setattr(app_module, "_login_ip_attempt_times", {})
    monkeypatch.setattr(app_module, "_LOGIN_IP_RATE_LIMIT_PER_MIN", 3)
    async with _client() as c:
        # Three different, unknown accounts from the "same" IP (the test
        # transport always presents 127.0.0.1) — the point is this is NOT
        # the per-account lockout, which only counts failures against one email.
        rs = [await c.post("/auth/login", json={"email": _uniq("ip"), "password": "x"}) for _ in range(4)]
    assert [r.status_code for r in rs[:3]] == [401, 401, 401]
    assert rs[3].status_code == 429
    assert "Too many login attempts" in rs[3].json()["detail"]
