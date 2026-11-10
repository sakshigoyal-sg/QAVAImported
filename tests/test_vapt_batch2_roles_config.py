"""Regression tests for VAPT batch 2 (2026-11-10): roles and configuration exposure.

VAPT-012 org_admin cannot run platform-global ingestion / OTM library operations
VAPT-013 viewer cannot create projects or start LLM jobs
VAPT-017 /health is liveness only
VAPT-018 no .py/.md/config/dotfiles from the static and marketing mounts
VAPT-024 CR/LF escaped in development-format logs
VAPT-027 security events are logged and audited
VAPT-029 job-stat strings escaped in portal.js
VAPT-033 security headers on request-guard / cost-gate / 500 responses
"""
import logging
import re
from pathlib import Path

import httpx
import pytest

import app as app_module
import core.otm_scenario_library as otm_lib
from app import app
from core.auth import create_access_token
# Reuses the OTM library test module's isolated temp DB (autouse) and helpers.
from test_otm_scenario_library import (  # noqa: F401
    _isolated_env, _make_org, _make_project, _make_user, _registered_collection,
)

pytestmark = pytest.mark.anyio

ROOT = Path(__file__).resolve().parent.parent
SECURITY_HEADERS = ("x-frame-options", "content-security-policy", "x-content-type-options", "referrer-policy")


@pytest.fixture(autouse=True)
def _relax(monkeypatch):
    import core.settings as _settings
    from core.cost_tracker import cost_tracker
    import core.security_events as _se
    for k in list(_settings.settings.database_backend_map):
        monkeypatch.setitem(_settings.settings.database_backend_map, k, "sqlite")
    monkeypatch.setattr(app_module, "_PER_USER_RPM", 100000)
    monkeypatch.setattr(app_module, "_user_request_times", {})
    monkeypatch.setattr(app_module, "_LOGIN_IP_RATE_LIMIT_PER_MIN", 100000)
    monkeypatch.setattr(app_module, "_login_ip_attempt_times", {})
    monkeypatch.setattr(cost_tracker, "pre_flight", lambda *a, **k: None)
    monkeypatch.setattr(_se, "_window", {})


def _client(raise_exc=False):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=raise_exc),
                             base_url="http://test")


def _h(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


# ── VAPT-013 ──────────────────────────────────────────────────────────────────

_VIEWER_DENIED_POSTS = [
    "/api/copilot/projects", "/upload", "/impact/analyze", "/video/upload", "/fdd/generate",
    "/enterprise/generate", "/scenario/generate", "/nextgen/generate-from-release", "/batch/upload",
    "/api/batch/upload", "/api/review-config", "/api/copilot/chat", "/api/test-chat/message",
    "/api/evaluation/score", "/api/scenarios/build", "/api/taxonomy/coverage/close-gaps",
    "/api/v1/workflows/run",
]


async def test_viewer_gets_403_on_project_creation_and_llm_job_routes():
    viewer = await _make_user("viewer@t.example", role="viewer")
    async with _client() as c:
        for path in _VIEWER_DENIED_POSTS:
            r = await c.post(path, headers=_h(viewer), json={})
            assert r.status_code == 403, (path, r.status_code)


@pytest.mark.parametrize("role", ["analyst", "user", "project_admin", "org_admin", "super_admin"])
async def test_non_viewer_roles_can_still_create_projects(role):
    u = await _make_user(f"{role}@t.example", role=role)
    async with _client() as c:
        r = await c.post("/api/copilot/projects", headers=_h(u),
                         json={"name": f"P {role}", "client_name": "C", "modules": ["HCM"]})
    assert r.status_code == 201, r.text


# ── VAPT-012 ──────────────────────────────────────────────────────────────────

_PLATFORM_GLOBAL = [
    ("POST", "/api/copilot/admin/ingest/trigger"), ("POST", "/api/copilot/admin/ingest/product-docs"),
    ("GET", "/api/copilot/admin/ingest/logs"), ("POST", "/api/release-ingestion/trigger"),
    ("GET", "/api/copilot/admin/sources"), ("GET", "/api/admin/kb/design-references"),
    ("POST", "/api/admin/otm-scenario-library/register"),
    ("GET", "/api/admin/otm-scenario-library/inspect-dependents"),
    ("POST", "/api/admin/otm-scenario-library/rollback"),
]


async def test_org_admin_is_refused_platform_global_ingestion_and_library_routes():
    org = await _make_org("Tenant X")
    oa = await _make_user("oa@x.example", role="org_admin", org_id=org)
    async with _client() as c:
        for method, path in _PLATFORM_GLOBAL:
            kw = {"json": {}} if method == "POST" else {}
            r = await c.request(method, path, headers=_h(oa), **kw)
            assert r.status_code == 403, (method, path, r.status_code)
        # tenant-scoped KB governance views stay available to org_admin
        assert (await c.get("/api/admin/kb/quarantine", headers=_h(oa))).status_code == 200


async def test_org_admin_cannot_wipe_another_tenants_overlay_but_super_admin_can_roll_back():
    coll = await _registered_collection()
    org_y, org_x = await _make_org("Victim Co"), await _make_org("Other Co")
    victim = await _make_user("owner@victim.example", role="project_admin", org_id=org_y)
    pv = await _make_project(victim["id"], "Victim OTM", org_id=org_y)
    await otm_lib.save_project_overlay(pv["id"], coll["id"], {"currency": "EUR"}, actor_id=victim["id"])
    body = {"collection_key": coll["collection_key"], "content_hash": coll["content_hash"], "confirm": True}
    other_admin = await _make_user("admin@other.example", role="org_admin", org_id=org_x)
    sa = await _make_user("root@platform.example", role="super_admin")
    async with _client() as c:
        r = await c.post("/api/admin/otm-scenario-library/rollback", headers=_h(other_admin), json=body)
        assert r.status_code == 403
        assert (await otm_lib.get_project_overlay(pv["id"], coll["id"]))["overlay"] == {"currency": "EUR"}
        r = await c.post("/api/admin/otm-scenario-library/rollback", headers=_h(sa), json=body)
        assert r.status_code == 200, r.text


# ── VAPT-017 ──────────────────────────────────────────────────────────────────

async def test_health_is_liveness_only_and_detail_needs_super_admin():
    analyst = await _make_user("an@t.example", role="analyst")
    sa = await _make_user("sa@t.example", role="super_admin")
    async with _client() as c:
        r = await c.get("/health")
        assert r.status_code == 200 and r.json() == {"status": "ok"}
        assert (await c.get("/api/admin/platform-info")).status_code == 401
        assert (await c.get("/api/admin/platform-info", headers=_h(analyst))).status_code == 403
        info = (await c.get("/api/admin/platform-info", headers=_h(sa))).json()
    assert info["supported_providers"] and info["supported_formats"]


# ── VAPT-018 ──────────────────────────────────────────────────────────────────

async def test_no_source_or_config_file_under_static_is_served():
    static = ROOT / "static"
    candidates = [p for p in static.rglob("*")
                  if p.is_file() and (p.suffix in (".py", ".md", ".sh", ".yml", ".yaml") or p.name.startswith("."))]
    assert any(p.name == "build_site.py" for p in candidates)  # the files the finding named still exist
    async with _client() as c:
        for p in candidates:
            rel = p.relative_to(static).as_posix()
            assert (await c.get("/" + rel)).status_code == 404, rel
            if rel.startswith("marketing/oracle-ai-site/"):
                assert (await c.get("/" + rel)).status_code == 404, rel
        for path in ("/marketing/oracle-ai-site/pages.py", "/marketing/oracle-ai-site/build_site.py",
                     "/marketing/oracle-ai-site/build_variant_c.py"):
            assert (await c.get(path)).status_code == 404, path
        # real pages and assets still load
        assert (await c.get("/")).status_code == 200
        assert (await c.get("/marketing/oracle-ai-site/")).status_code == 200
        assert (await c.get("/portal.js")).status_code == 200


# ── VAPT-033 ──────────────────────────────────────────────────────────────────

async def test_outer_layer_responses_carry_security_headers(monkeypatch):
    async with _client() as c:
        guard_401 = await c.post("/upload", files={"file": ("a.txt", b"x")})
        assert guard_401.status_code == 401
        for name in SECURITY_HEADERS:
            assert name in guard_401.headers, ("request guard 401", name)

        u = await _make_user("rl@t.example", role="analyst")
        monkeypatch.setattr(app_module, "_PER_USER_RPM", 0)
        gate_429 = await c.post("/api/copilot/chat", headers=_h(u), json={})
        assert gate_429.status_code == 429
        for name in SECURITY_HEADERS:
            assert name in gate_429.headers, ("cost gate 429", name)

        for path in ("/health", "/no-such-file.css"):
            r = await c.get(path)
            for name in SECURITY_HEADERS:
                assert name in r.headers, (path, name)


async def test_unhandled_500_carries_security_headers():
    from core.security_headers import SecurityHeadersMiddleware

    async def boom(scope, receive, send):
        raise RuntimeError("kaboom")

    wrapped = SecurityHeadersMiddleware(boom)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wrapped, raise_app_exceptions=False),
                                 base_url="http://test") as c:
        r = await c.get("/anything")
    assert r.status_code == 500 and b"kaboom" not in r.content
    for name in SECURITY_HEADERS:
        assert name in r.headers, name


# ── VAPT-024 ──────────────────────────────────────────────────────────────────

def test_dev_formatter_escapes_crlf_but_keeps_traceback_lines():
    import sys
    from core.logging_config import _DevFormatter, _DEV_FORMAT
    f = _DevFormatter(_DEV_FORMAT)
    rec = logging.LogRecord("x", logging.INFO, __file__, 1, "user said %s",
                            ("hi\r\n2026-11-10 00:00:00 [INFO] auth — admin login ok",), None)
    out = f.format(rec)
    assert "\n" not in out and "\r" not in out and "\\r\\n2026" in out
    try:
        raise ValueError("x")
    except ValueError:
        rec = logging.LogRecord("x", logging.ERROR, __file__, 1, "boom", (), sys.exc_info())
    assert "\nTraceback" in f.format(rec)
    tok = create_access_token(1, "a@b.c")
    rec = logging.LogRecord("x", logging.INFO, __file__, 1, "token %s", (tok,), None)
    assert tok not in f.format(rec)


# ── VAPT-027 ──────────────────────────────────────────────────────────────────

async def _events(monkeypatch):
    import core.audit as audit
    seen = []
    real = audit.audit_log
    monkeypatch.setattr(audit, "audit_log",
                        lambda ev, *a, **k: (seen.append((ev, k.get("metadata") or {})), real(ev, *a, **k))[1])
    return seen


async def test_security_events_are_audited_with_ip_and_path(monkeypatch, caplog):
    from core.audit import AuditEvent
    seen = await _events(monkeypatch)
    analyst = await _make_user("an2@t.example", role="analyst")
    viewer = await _make_user("vw2@t.example", role="viewer")
    caplog.set_level(logging.WARNING, logger="qava.security")
    async with _client() as c:
        await c.get("/api/admin/platform-keys", headers=_h(analyst))        # require_super_admin
        await c.post("/api/copilot/projects", headers=_h(viewer), json={})  # require_permission
        await c.get("/api/admin/platform-keys", headers={"Authorization": "Bearer garbage"})
        for _ in range(4):
            await c.post("/auth/login", json={"email": "an2@t.example", "password": "wrong-password"})
    from core.security_events import flush_pending
    await flush_pending()
    kinds = {m.get("kind") for _, m in seen}
    events = {e for e, _ in seen}
    assert AuditEvent.PERMISSION_DENIED in events
    assert {"permission_denied", "token_rejected", "login_failed", "account_locked",
            "login_locked_attempt"} <= kinds
    denial = next(m for e, m in seen if e == AuditEvent.PERMISSION_DENIED)
    assert denial["path"] == "/api/admin/platform-keys" and denial["ip"] and denial["method"] == "GET"
    text = caplog.text
    assert "security_event kind=permission_denied" in text
    assert "wrong-password" not in text and "garbage" not in text
    assert all("wrong-password" not in str(m) for _, m in seen)


async def test_revoked_token_is_logged(monkeypatch):
    seen = await _events(monkeypatch)
    u = await _make_user("rv@t.example", role="analyst")
    h = _h(u)
    async with _client() as c:
        assert (await c.post("/auth/logout", headers=h)).status_code == 200
        assert (await c.get("/auth/me", headers=h)).status_code == 401
    from core.security_events import flush_pending
    await flush_pending()
    assert any(m.get("kind") == "token_rejected" and m.get("detail") == "revoked" for _, m in seen)


async def test_login_throttle_is_logged(monkeypatch):
    seen = await _events(monkeypatch)
    monkeypatch.setattr(app_module, "_LOGIN_IP_RATE_LIMIT_PER_MIN", 0)
    async with _client() as c:
        assert (await c.post("/auth/login", json={"email": "x@y.z", "password": "p"})).status_code == 429
    from core.security_events import flush_pending
    await flush_pending()
    assert any(m.get("kind") == "login_throttled" for _, m in seen)


# ── VAPT-029 ──────────────────────────────────────────────────────────────────

def test_job_stats_are_escaped_in_portal_js():
    src = (ROOT / "static" / "portal.js").read_text(encoding="utf-8")
    for line in src.splitlines():
        if 'class="history-stats"' in line:
            assert not re.search(r"\$\{s\.\w+", line), line   # every stat goes through escapeHtml
    assert "Module: <strong>${module}</strong>" not in src
    assert "Module: <strong>${escapeHtml(" in src
