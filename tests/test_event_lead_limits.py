"""
SEC-083 — abuse controls on the public event-booth lead form.

Covers core/event_catalogue.py's client_ip() (X-Forwarded-For trusted only from
EVENT_TRUSTED_PROXIES) and LeadRateLimiter (per-device, per-IP, per-email and a
global ceiling), plus the route wiring. Isolated temp DB.
"""
import uuid

import httpx
import pytest

import app as _app
import core.database as _database
import core.settings as _settings
from core.database import init_db
from core.event_catalogue import LeadRateLimiter, client_ip, clean_device_id, trusted_proxy_networks


# ── client_ip ────────────────────────────────────────────────────────────────

def test_forwarded_for_ignored_without_trusted_proxies(monkeypatch):
    monkeypatch.delenv("EVENT_TRUSTED_PROXIES", raising=False)
    assert client_ip("203.0.113.9", "198.51.100.1") == "203.0.113.9"


def test_spoofed_forwarded_for_from_untrusted_peer_is_ignored(monkeypatch):
    monkeypatch.setenv("EVENT_TRUSTED_PROXIES", "10.0.0.5")
    assert client_ip("203.0.113.9", "1.2.3.4") == "203.0.113.9"


def test_trusted_proxy_forwarded_for_is_used_rightmost_untrusted_hop(monkeypatch):
    monkeypatch.setenv("EVENT_TRUSTED_PROXIES", "10.0.0.0/24")
    # the client prepended a fake hop; our proxy appended the real client address
    assert client_ip("10.0.0.5", "6.6.6.6, 198.51.100.7") == "198.51.100.7"
    # chain through two trusted proxies
    assert client_ip("10.0.0.5", "198.51.100.7, 10.0.0.9") == "198.51.100.7"


def test_malformed_chain_and_bad_config_fall_back_to_peer(monkeypatch):
    monkeypatch.setenv("EVENT_TRUSTED_PROXIES", "10.0.0.5, not-an-ip")
    assert len(trusted_proxy_networks()) == 1
    assert client_ip("10.0.0.5", "garbage, 198.51.100.7") in ("198.51.100.7", "10.0.0.5")
    assert client_ip("10.0.0.5", "198.51.100.7, garbage") == "10.0.0.5"


def test_device_id_validation():
    assert clean_device_id("abcDEF12_-xyz") == "abcDEF12_-xyz"
    assert clean_device_id("short") == ""
    assert clean_device_id("<script>alert(1)</script>") == ""


# ── LeadRateLimiter ──────────────────────────────────────────────────────────

def test_per_ip_limit_unchanged_without_device_id(monkeypatch):
    for k in ("EVENT_LEAD_PER_IP_PER_MIN", "EVENT_LEAD_GLOBAL_PER_MIN"):
        monkeypatch.delenv(k, raising=False)
    lim = LeadRateLimiter({})
    assert all(lim.check_request("1.1.1.1", now=100.0) is None for _ in range(5))
    assert lim.check_request("1.1.1.1", now=100.0) is not None
    assert lim.check_request("2.2.2.2", now=100.0) is None        # other visitors unaffected
    assert lim.check_request("1.1.1.1", now=161.0) is None        # window slides


def test_one_device_cannot_lock_out_a_shared_ip():
    lim = LeadRateLimiter({})
    abuser = "abuser-device-0001"
    for _ in range(5):
        assert lim.check_request("9.9.9.9", abuser, now=10.0) is None
    assert lim.check_request("9.9.9.9", abuser, now=10.0) is not None   # abuser's own device bucket full
    # another visitor behind the same venue NAT still gets through
    assert lim.check_request("9.9.9.9", "visitor-device-0002", now=10.0) is None


def test_rotating_device_ids_still_hit_the_shared_ip_ceiling(monkeypatch):
    monkeypatch.setenv("EVENT_LEAD_SHARED_IP_PER_MIN", "8")
    lim = LeadRateLimiter({})
    results = [lim.check_request("9.9.9.9", f"rotating-dev-{i:04d}", now=10.0) for i in range(10)]
    assert results[:8] == [None] * 8 and all(r is not None for r in results[8:])


def test_global_ceiling(monkeypatch):
    monkeypatch.setenv("EVENT_LEAD_GLOBAL_PER_MIN", "3")
    lim = LeadRateLimiter({})
    assert [lim.check_request(f"5.5.5.{i}", now=1.0) for i in range(3)] == [None] * 3
    assert lim.check_request("5.5.5.99", now=1.0) is not None
    assert lim.check_request("5.5.5.99", now=62.0) is None


def test_per_email_cap():
    lim = LeadRateLimiter({})
    assert [lim.check_email("A@x.example", now=1.0) for _ in range(3)] == [None] * 3
    assert lim.check_email("a@x.example ", now=1.0) is not None        # normalised
    assert lim.check_email("b@x.example", now=1.0) is None
    assert lim.check_email("a@x.example", now=700.0) is None


# ── Route wiring ─────────────────────────────────────────────────────────────

@pytest.fixture
async def _db(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "event_lead_limits.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setattr(_app, "_event_lead_times", {})
    await init_db()
    yield


def _payload():
    return {"work_email": f"v.{uuid.uuid4().hex[:8]}@acme.example", "industries": ["Manufacturing"],
            "pillars": ["SCM"], "modules": ["Manufacturing"], "consent": True, "shown_change_ids": []}


async def _post(headers=None):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        return await c.post("/api/event/26d-impact/leads", json=_payload(), headers=headers or {})


@pytest.mark.anyio
async def test_route_spoofed_forwarded_for_does_not_reset_the_bucket(_db, monkeypatch):
    monkeypatch.delenv("EVENT_TRUSTED_PROXIES", raising=False)
    for i in range(5):
        assert (await _post({"X-Forwarded-For": f"7.7.7.{i}"})).status_code == 200
    assert (await _post({"X-Forwarded-For": "7.7.7.200"})).status_code == 429


@pytest.mark.anyio
async def test_route_trusted_proxy_separates_clients(_db, monkeypatch):
    monkeypatch.setenv("EVENT_TRUSTED_PROXIES", "127.0.0.1")     # ASGITransport's peer address
    for _ in range(5):
        assert (await _post({"X-Forwarded-For": "198.51.100.1"})).status_code == 200
    assert (await _post({"X-Forwarded-For": "198.51.100.1"})).status_code == 429
    assert (await _post({"X-Forwarded-For": "198.51.100.2"})).status_code == 200


@pytest.mark.anyio
async def test_route_global_cap(_db, monkeypatch):
    monkeypatch.setenv("EVENT_TRUSTED_PROXIES", "127.0.0.1")
    monkeypatch.setenv("EVENT_LEAD_GLOBAL_PER_MIN", "2")
    assert (await _post({"X-Forwarded-For": "198.51.100.10"})).status_code == 200
    assert (await _post({"X-Forwarded-For": "198.51.100.11"})).status_code == 200
    assert (await _post({"X-Forwarded-For": "198.51.100.12"})).status_code == 429
