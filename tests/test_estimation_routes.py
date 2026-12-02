"""HTTP contracts for the estimation capability, including safe workbook export."""
from io import BytesIO

import httpx
import pytest
from openpyxl import load_workbook

from app import app
from core.auth import get_current_user

BASE = "/api/estimation"
SCOPE = {"Source to Pay": ["Purchasing"]}


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: {"id": 7, "role": "viewer"})
    return httpx.ASGITransport(app=app)


@pytest.mark.anyio
async def test_taxonomy_requires_login_and_returns_available_scope(transport, monkeypatch):
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        data = await client.get(BASE + "/taxonomy")
        monkeypatch.delitem(app.dependency_overrides, get_current_user)
        denied = await client.get(BASE + "/taxonomy")

    assert data.status_code == 200
    assert "Source to Pay" in data.json()
    assert denied.status_code in (401, 403)


@pytest.mark.anyio
async def test_estimation_calculates_and_exports_from_recorded_inputs(transport):
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        calculated = await client.post(BASE + "/calculate", json={"selected_scope": SCOPE, "phases": ["sit", "uat"]})
        assert calculated.status_code == 200, calculated.text
        data = calculated.json()
        assert data["combined"]["total_scripts"] > 0
        bogus_total = 987654321
        data["combined"]["total_scripts"] = bogus_total
        exported = await client.post(BASE + "/export", json=data)

    assert exported.status_code == 200, exported.text[:200]
    assert exported.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert exported.headers["content-disposition"].startswith("attachment; filename=")
    workbook = load_workbook(BytesIO(exported.content), read_only=True)
    try:
        assert len(workbook.sheetnames) > 1
        assert not any(bogus_total in row for sheet in workbook for row in sheet.values)
    finally:
        workbook.close()


@pytest.mark.anyio
async def test_estimation_validation_and_safe_server_errors(transport, monkeypatch):
    from core import estimation_engine

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        empty = await client.post(BASE + "/calculate", json={"selected_scope": {}, "phases": ["sit"]})
        invalid = await client.post(BASE + "/calculate", json={"selected_scope": SCOPE, "phases": ["unknown"]})
        export = await client.post(BASE + "/export", json={})

        def unavailable(*_args, **_kwargs):
            raise RuntimeError("private path /server/internal")

        monkeypatch.setattr(estimation_engine, "calculate_estimation", unavailable)
        error = await client.post(BASE + "/calculate", json={"selected_scope": SCOPE, "phases": ["sit"]})

    assert empty.status_code == invalid.status_code == export.status_code == 422
    assert empty.json()["detail"] == "selected_scope must not be empty."
    assert error.status_code == 500
    assert error.json() == {"detail": "Estimation failed."}


@pytest.mark.anyio
async def test_estimation_export_validates_envelope_and_keeps_legacy_inputs(transport):
    inputs = {"selected_scope": SCOPE, "phases": ["sit"]}
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        malformed = await client.post(BASE + "/export", json={"inputs": inputs, "combined": "invalid"})
        missing = await client.post(BASE + "/export", json={"inputs": inputs})
        legacy = await client.post(BASE + "/export", json={
            "inputs": inputs, "combined": {"manual_script_count": 27}, "sit": {"ignored": True},
        })

    assert malformed.status_code == missing.status_code == 422
    assert missing.json()["detail"] == "Invalid estimation result payload."
    assert legacy.status_code == 200
