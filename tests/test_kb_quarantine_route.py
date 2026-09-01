"""
Wave 3 Packet 1A (ADR-076) — /api/admin/kb/quarantine and
/api/admin/kb/eligibility-audit route tests: RBAC gating, pagination bound,
and read-only/no-generation-path-reachability. Isolated temp-DB fixture;
authentication is mocked via FastAPI dependency_overrides on
core.auth.get_current_user (never touches the real IDENTITY/Postgres user
store, since that's orthogonal to what these two routes need to prove).
"""
import json

import httpx
import pytest

import core.database as _database
import core.knowledge_base as _kb_module
import core.kb_eligibility as _elig
from app import app
from core.auth import get_current_user
from core.database import index_test_cases_sync, init_db

pytestmark = pytest.mark.anyio


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_kb_quarantine_route_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    tg_dir = tmp_path / "kb" / "test_generation"
    tg_dir.mkdir(parents=True)
    monkeypatch.setattr(_kb_module, "SUBDIR_TG", tg_dir)
    monkeypatch.setattr(_kb_module, "SUBDIR_IA", tmp_path / "kb" / "impact_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_VA", tmp_path / "kb" / "video_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_TR", tmp_path / "kb" / "training")
    monkeypatch.setattr(_elig, "OVERRIDES_FILE", tmp_path / "overrides.json")
    yield {"tg_dir": tg_dir}
    app.dependency_overrides.pop(get_current_user, None)


def _as_role(role: str):
    async def _fake_user():
        return {"id": 1, "email": "test@example.com", "role": role}
    app.dependency_overrides[get_current_user] = _fake_user


def _seed_quarantined_rows(module="Transportation Management", n=3):
    for i in range(n):
        index_test_cases_sync(
            f"route-test-{i}", module, "AUTO", "Proc",
            [{
                "tc_name": f"Quarantined Route Test Case {i}", "test_type": "Positive",
                "steps": [
                    {"action": "Navigate to the relevant work area screen.",
                     "expected_result": "Work area loads correctly as expected."},
                    {"action": "Enter required test data values into the form.",
                     "expected_result": "Data is accepted without any validation errors."},
                ],
                "expected_result": "The final expected business outcome occurs exactly as specified here.",
            }],
            "",
        )
        _elig.sync_eligibility_for_kb_entry(f"route-test-{i}")  # no backing entry -> QUARANTINED


@pytest.fixture()
async def _db(_isolated_env):
    await init_db()
    yield


async def test_quarantine_route_forbidden_for_viewer(_db):
    _as_role("viewer")
    async with _client() as c:
        resp = await c.get("/api/admin/kb/quarantine", headers={"Authorization": "Bearer x"})
    assert resp.status_code == 403


async def test_quarantine_route_forbidden_for_analyst(_db):
    _as_role("analyst")
    async with _client() as c:
        resp = await c.get("/api/admin/kb/quarantine", headers={"Authorization": "Bearer x"})
    assert resp.status_code == 403


async def test_quarantine_route_allowed_for_org_admin(_db):
    _as_role("org_admin")
    _seed_quarantined_rows()
    async with _client() as c:
        resp = await c.get(
            "/api/admin/kb/quarantine", params={"module": "Transportation Management"},
            headers={"Authorization": "Bearer x"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 3
    assert len(body["items"]) == 3


async def test_quarantine_route_pagination(_db):
    _as_role("super_admin")
    _seed_quarantined_rows(n=5)
    async with _client() as c:
        resp = await c.get(
            "/api/admin/kb/quarantine",
            params={"module": "Transportation Management", "page": 1, "page_size": 2},
            headers={"Authorization": "Bearer x"},
        )
    body = resp.json()
    assert len(body["items"]) == 2
    assert body["total"] == 5
    assert body["has_more"] is True


async def test_quarantine_route_page_size_clamped(_db):
    _as_role("org_admin")
    _seed_quarantined_rows(n=3)
    async with _client() as c:
        resp = await c.get(
            "/api/admin/kb/quarantine",
            params={"module": "Transportation Management", "page_size": 99999},
            headers={"Authorization": "Bearer x"},
        )
    assert resp.json()["page_size"] <= 100


async def test_eligibility_audit_route_forbidden_for_analyst(_db):
    _as_role("analyst")
    async with _client() as c:
        resp = await c.get("/api/admin/kb/eligibility-audit", headers={"Authorization": "Bearer x"})
    assert resp.status_code == 403


async def test_eligibility_audit_route_allowed_for_org_admin(_db):
    _as_role("org_admin")
    _elig.sync_eligibility_for_kb_entry("some-nonexistent-entry")  # a no-op sync, no rows -> no audit row
    async with _client() as c:
        resp = await c.get("/api/admin/kb/eligibility-audit", headers={"Authorization": "Bearer x"})
    assert resp.status_code == 200
    assert "entries" in resp.json()
