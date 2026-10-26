"""
Oracle AI World event booth page (2026-10-25) — public lead-capture route
(POST /api/event/26d-impact/leads) and the privileged CSV export.

Isolated temp-DB pattern (same as tests/test_regression_suite_lineage.py) —
never touches the real data/portal.db.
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
    db_path = tmp_path / "test_event_leads_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setattr(_app, "_event_lead_times", {})
    await init_db()
    yield


def _valid_payload(**overrides):
    payload = {
        "full_name": "Jordan Rivera",
        "company": "Acme Manufacturing",
        "work_email": f"jordan.{uuid.uuid4().hex[:8]}@acme.example",
        "industries": ["Manufacturing"],
        "pillars": ["SCM"],
        "modules": ["Inventory Management", "Manufacturing"],
        "consent": True,
        "shown_change_ids": ["26D-F50195"],
    }
    payload.update(overrides)
    return payload


async def _post(payload):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        return await c.post("/api/event/26d-impact/leads", json=payload)


async def test_valid_submission_succeeds_and_is_stored():
    resp = await _post(_valid_payload())
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert "lead_id" in body

    rows = await _database.get_event_leads()
    assert len(rows) == 1
    assert rows[0]["company"] == "Acme Manufacturing"
    assert rows[0]["consent"] == 1


async def test_missing_work_email_rejected():
    """work_email is the only required field — Step 4 asks for nothing else."""
    payload = _valid_payload()
    del payload["work_email"]
    resp = await _post(payload)
    assert resp.status_code == 422
    assert not await _database.get_event_leads()


async def test_full_name_and_company_are_optional():
    payload = _valid_payload()
    del payload["full_name"]
    del payload["company"]
    resp = await _post(payload)
    assert resp.status_code == 200
    rows = await _database.get_event_leads()
    assert rows[0]["full_name"] == "" and rows[0]["company"] == ""


async def test_invalid_email_rejected():
    resp = await _post(_valid_payload(work_email="not-an-email"))
    assert resp.status_code == 422
    assert not await _database.get_event_leads()


async def test_consent_false_rejected():
    resp = await _post(_valid_payload(consent=False))
    assert resp.status_code == 400
    assert not await _database.get_event_leads()


async def test_unknown_industry_rejected():
    resp = await _post(_valid_payload(industries=["Not A Real Industry"]))
    assert resp.status_code == 422


async def test_unknown_pillar_rejected():
    resp = await _post(_valid_payload(pillars=["Not A Real Pillar"]))
    assert resp.status_code == 422


async def test_unknown_module_rejected():
    resp = await _post(_valid_payload(modules=["Not A Real Module"]))
    assert resp.status_code == 422


async def test_duplicate_submission_within_window_is_deduped():
    payload = _valid_payload()
    first = await _post(payload)
    second = await _post(payload)
    assert first.status_code == 200 and second.status_code == 200
    assert second.json().get("deduped") is True
    rows = await _database.get_event_leads()
    assert len(rows) == 1  # not two


async def test_rate_limit_trips_after_n_requests():
    for _ in range(5):
        resp = await _post(_valid_payload())
        assert resp.status_code == 200
    resp = await _post(_valid_payload())
    assert resp.status_code == 429


async def test_export_requires_privileged_login():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        resp = await c.get("/api/event/26d-impact/leads/export")
    assert resp.status_code in (401, 403)


async def test_export_returns_csv_for_privileged_user():
    from core.auth import create_access_token
    user = await create_user_with_role(
        f"admin-{uuid.uuid4().hex[:8]}@example.com", "admin", "not-a-real-hash", role="super_admin",
    )
    token = create_access_token(user["id"], user["email"])
    await _post(_valid_payload())

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        resp = await c.get("/api/event/26d-impact/leads/export",
                            headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert "work_email" in resp.text
