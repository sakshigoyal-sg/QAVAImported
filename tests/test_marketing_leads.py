"""
Marketing homepage lead-capture route (2026-11-25) — POST /api/marketing/leads,
its Gmail notification (core.mailer, mocked here — no real network/SMTP call),
and the privileged CSV export.

Isolated temp-DB pattern (same as tests/test_event_leads.py) — never touches
the real data/portal.db.
"""
import uuid

import httpx
import pytest

import app as _app
import core.database as _database
import core.settings as _settings
from core.database import create_user_with_role, init_db

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_marketing_leads_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setattr(_app, "_marketing_lead_times", {})
    # No real Gmail credentials in CI/dev — core.mailer already no-ops without
    # them, but every test here mocks send_gmail_notification directly so no
    # test depends on that env-var-absence behaviour by accident.
    await init_db()
    yield


def _valid_payload(**overrides):
    payload = {"work_email": f"visitor.{uuid.uuid4().hex[:8]}@acme.example"}
    payload.update(overrides)
    return payload


async def _post(payload):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        return await c.post("/api/marketing/leads", json=payload)


async def test_valid_submission_succeeds_and_is_stored(monkeypatch):
    sent = []
    monkeypatch.setattr("core.mailer.send_gmail_notification", lambda subject, body: sent.append((subject, body)) or True)
    payload = _valid_payload()
    resp = await _post(payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert "lead_id" in body

    rows = await _database.get_marketing_leads()
    assert len(rows) == 1
    assert rows[0]["work_email"] == payload["work_email"].lower()
    assert rows[0]["source_page"] == "homepage-hero"
    assert rows[0]["notified"] == 1
    assert len(sent) == 1


async def test_notification_failure_does_not_fail_the_request(monkeypatch):
    """core.mailer is best-effort — a failed/absent Gmail credential must
    never stop the lead itself from being stored and returning success."""
    monkeypatch.setattr("core.mailer.send_gmail_notification", lambda subject, body: False)
    resp = await _post(_valid_payload())
    assert resp.status_code == 200
    rows = await _database.get_marketing_leads()
    assert len(rows) == 1
    assert rows[0]["notified"] == 0


async def test_missing_work_email_rejected(monkeypatch):
    monkeypatch.setattr("core.mailer.send_gmail_notification", lambda *a, **k: True)
    payload = _valid_payload()
    del payload["work_email"]
    resp = await _post(payload)
    assert resp.status_code == 422
    assert not await _database.get_marketing_leads()


async def test_invalid_email_rejected(monkeypatch):
    monkeypatch.setattr("core.mailer.send_gmail_notification", lambda *a, **k: True)
    resp = await _post(_valid_payload(work_email="not-an-email"))
    assert resp.status_code == 422
    assert not await _database.get_marketing_leads()


async def test_honeypot_filled_is_silently_dropped(monkeypatch):
    sent = []
    monkeypatch.setattr("core.mailer.send_gmail_notification", lambda *a, **k: sent.append(1) or True)
    resp = await _post(_valid_payload(hp="I am a bot"))
    assert resp.status_code == 200
    assert resp.json() == {"success": True}
    assert not await _database.get_marketing_leads()
    assert not sent


async def test_duplicate_submission_within_window_is_deduped(monkeypatch):
    monkeypatch.setattr("core.mailer.send_gmail_notification", lambda *a, **k: True)
    payload = _valid_payload()
    first = await _post(payload)
    second = await _post(payload)
    assert first.status_code == 200 and second.status_code == 200
    assert second.json().get("deduped") is True
    rows = await _database.get_marketing_leads()
    assert len(rows) == 1  # not two


async def test_rate_limit_trips_after_n_requests(monkeypatch):
    monkeypatch.setattr("core.mailer.send_gmail_notification", lambda *a, **k: True)
    for _ in range(5):
        resp = await _post(_valid_payload())
        assert resp.status_code == 200
    resp = await _post(_valid_payload())
    assert resp.status_code == 429


async def test_export_requires_privileged_login():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        resp = await c.get("/api/marketing/leads/export")
    assert resp.status_code in (401, 403)


async def test_export_returns_csv_for_privileged_user(monkeypatch):
    monkeypatch.setattr("core.mailer.send_gmail_notification", lambda *a, **k: True)
    from core.auth import create_access_token
    user = await create_user_with_role(
        f"admin-{uuid.uuid4().hex[:8]}@example.com", "admin", "not-a-real-hash", role="super_admin",
    )
    token = create_access_token(user["id"], user["email"])
    await _post(_valid_payload())

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        resp = await c.get("/api/marketing/leads/export",
                            headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert "work_email" in resp.text
