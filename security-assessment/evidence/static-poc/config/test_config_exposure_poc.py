"""Throwaway PoCs for the config/exposure static review. Isolated temp DB, no network."""
import asyncio
import logging
import socket

import httpx
import pytest

import app as app_module
import core.database as _database
import core.settings as _settings
from app import app
from core.auth import create_access_token, hash_password, verify_password
from core.database import create_user_with_role, init_db


@pytest.fixture()
def isolated_db(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "poc.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    asyncio.run(init_db())
    from core.cost_tracker import cost_tracker
    monkeypatch.setattr(app_module, "_PER_USER_RPM", 100000)
    monkeypatch.setattr(app_module, "_user_request_times", {})
    monkeypatch.setattr(app_module, "_LOGIN_IP_RATE_LIMIT_PER_MIN", 100000)
    monkeypatch.setattr(app_module, "_login_ip_attempt_times", {})
    monkeypatch.setattr(cost_tracker, "pre_flight", lambda *a, **k: None)


def _req(method, path, **kw):
    async def go():
        t = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=t, base_url="http://testserver") as c:
            return await c.request(method, path, **kw)
    return asyncio.run(go())


# CFG-01: ENV unset + *_PASSWORD unset => committed default passwords become live super_admin creds
def test_seeded_super_admin_gets_committed_default_when_env_not_production(isolated_db, monkeypatch):
    from core import seed_accounts
    monkeypatch.delenv("ENV", raising=False)
    for a in seed_accounts.CORE_ACCOUNTS:
        monkeypatch.delenv(a["password_env"], raising=False)
    asyncio.run(seed_accounts.ensure_core_accounts())
    supers = [a for a in seed_accounts.CORE_ACCOUNTS if a["role"] == "super_admin"]
    assert supers
    for a in supers:
        u = asyncio.run(_database.get_user_by_email(a["email"]))
        assert u and u["role"] == "super_admin"
        assert verify_password(a["default_password"], u["hashed_pw"])  # committed default is live


def test_seeded_password_is_reset_on_every_start(isolated_db, monkeypatch):
    """A password changed out-of-band is overwritten back to the default on restart."""
    from core import seed_accounts
    monkeypatch.delenv("ENV", raising=False)
    a = next(x for x in seed_accounts.CORE_ACCOUNTS if x["role"] == "super_admin")
    monkeypatch.delenv(a["password_env"], raising=False)
    asyncio.run(seed_accounts.ensure_core_accounts())
    u = asyncio.run(_database.get_user_by_email(a["email"]))
    asyncio.run(create_user_with_role(a["email"], u["username"], hash_password("[REDACTED-rotated]"), "super_admin"))
    asyncio.run(seed_accounts.ensure_core_accounts())
    u2 = asyncio.run(_database.get_user_by_email(a["email"]))
    assert verify_password(a["default_password"], u2["hashed_pw"])


# CFG-02: shared-address-space / cloud metadata range (100.64.0.0/10) treated as public
def test_cgnat_range_passes_outbound_validation(monkeypatch):
    from core import url_safety
    fake = lambda host, port, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("100.100.100.200", port))]
    monkeypatch.setattr(url_safety.socket, "getaddrinfo", fake)
    assert url_safety.validate_outbound_url("http://attacker-controlled.example/latest") == \
        "http://attacker-controlled.example/latest"
    t = url_safety.resolve_pinned_target("http://attacker-controlled.example/x")
    assert t.request_url.startswith("http://100.100.100.200")
    # literal too
    assert url_safety.validate_outbound_url("http://100.64.0.1/")


# CFG-03: Studio environment base_url accepts private / loopback-equivalent / link-local targets
@pytest.mark.parametrize("url", ["https://10.0.0.5", "https://169.254.169.254/latest", "https://192.168.1.1:8443",
                                 "https://172.16.0.10", "https://0.0.0.0:8000", "https://[::1]"[:0] or "https://100.100.100.200"])
def test_studio_base_url_accepts_internal_targets(url):
    from core.automation_studio.redaction import normalize_base_url
    assert normalize_base_url(url)  # no PolicyError


def test_studio_connection_check_requests_internal_url(monkeypatch):
    """The /environments/{id}/check handler GETs env['base_url'] with no address check."""
    import core.automation_studio.routes as sr
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, text="<html>internal admin</html>", headers={"content-type": "text/html"})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: real(transport=httpx.MockTransport(handler),
                                                                   **{x: y for x, y in k.items() if x != "verify"}))
    env = {"base_url": "https://10.0.0.5", "allowed_hosts": ["10.0.0.5"], "runner_provider": "local"}
    monkeypatch.setattr(sr, "_project", lambda *a, **k: asyncio.sleep(0, {}))
    monkeypatch.setattr(sr.store, "get_environment", lambda p, e: env)
    monkeypatch.setattr(sr.store, "set_environment_status", lambda *a, **k: None)
    out = asyncio.run(sr.check_env(1, 1, {"id": 1, "role": "project_admin"}))
    assert seen == ["https://10.0.0.5"]
    assert out["status"] == "REACHABLE" and out["check"]["http_status"] == 200


# CFG-04: responses produced by outer middleware carry none of the security headers
def test_request_guard_and_rate_gate_responses_lack_security_headers(isolated_db):
    r = _req("POST", "/upload", files={"file": ("a.txt", b"x")})
    assert r.status_code == 401
    assert "x-frame-options" not in r.headers and "content-security-policy" not in r.headers
    assert "referrer-policy" not in r.headers
    # normal route for contrast
    ok = _req("GET", "/health")
    assert ok.headers.get("x-frame-options") == "DENY"


# CFG-05: route-level authorization denials are not audited
def test_privileged_route_403_not_audited(isolated_db, monkeypatch):
    import core.audit as audit
    events = []
    real = audit.audit_log
    monkeypatch.setattr(audit, "audit_log", lambda ev, *a, **k: (events.append(ev), real(ev, *a, **k))[1])
    u = asyncio.run(create_user_with_role("analyst-poc@example.com", "a", hash_password("[REDACTED]"), "analyst"))
    tok = create_access_token(u["id"], u["email"])
    r = _req("GET", "/api/admin/platform-keys", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code in (401, 403)
    assert audit.AuditEvent.PERMISSION_DENIED not in events
    bad = _req("GET", "/api/admin/platform-keys", headers={"Authorization": "Bearer garbage"})
    assert bad.status_code == 401 and not events


# CFG-06: anonymous /health discloses stack details
def test_health_discloses_providers_and_formats(isolated_db):
    r = _req("GET", "/health")
    j = r.json()
    assert r.status_code == 200 and j["supported_providers"] and j["supported_formats"] and j["version"]


# CFG-07: development log formatter allows CRLF log forging (start_server.sh runs dev mode into app.log)
def test_dev_formatter_allows_log_forging(monkeypatch):
    from core.logging_config import _DevFormatter, _DEV_FORMAT
    rec = logging.LogRecord("x", logging.INFO, __file__, 1, "user said %s", ("hi\n2026-11-10 00:00:00 [INFO] auth — admin login ok",), None)
    out = _DevFormatter(_DEV_FORMAT).format(rec)
    assert "\n2026-11-10 00:00:00 [INFO] auth" in out


# CFG-08: unauthenticated download of marketing build source
def test_marketing_build_scripts_public(isolated_db):
    for p in ("/marketing/oracle-ai-site/pages.py", "/marketing/oracle-ai-site/build_site.py"):
        r = _req("GET", p)
        assert r.status_code == 200 and b"def " in r.content
