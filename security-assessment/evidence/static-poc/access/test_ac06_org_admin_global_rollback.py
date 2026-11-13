"""AC-06: MANAGE_INGESTION is granted to org_admin (a customer-tenant role) but gates
platform-global operations. An org_admin of tenant X rolls back the shared OTM
Scenario Library, which deletes every project's overlays and journey drafts,
including tenant Y's."""
import pytest
import httpx

import app as app_module
import core.otm_scenario_library as otm_lib
from app import app
from core.auth import create_access_token
from test_otm_scenario_library import _isolated_env, _make_org, _make_project, _make_user, _registered_collection  # noqa: F401

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _relax(monkeypatch):
    import core.settings as _settings
    for k in list(_settings.settings.database_backend_map):
        monkeypatch.setitem(_settings.settings.database_backend_map, k, "sqlite")
    monkeypatch.setattr(app_module, "_PER_USER_RPM", 100000)
    monkeypatch.setattr(app_module, "_user_request_times", {})


def _h(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


async def test_org_admin_of_other_tenant_wipes_victims_overlay():
    coll = await _registered_collection()
    org_y, org_x = await _make_org("Victim Co"), await _make_org("Other Co")
    victim = await _make_user("owner@victim.example", role="project_admin", org_id=org_y)
    pv = await _make_project(victim["id"], "Victim OTM", org_id=org_y)
    await otm_lib.save_project_overlay(pv["id"], coll["id"], {"currency": "EUR"}, actor_id=victim["id"])
    assert (await otm_lib.get_project_overlay(pv["id"], coll["id"]))["overlay"] == {"currency": "EUR"}

    other_admin = await _make_user("admin@other.example", role="org_admin", org_id=org_x)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/api/admin/otm-scenario-library/rollback", headers=_h(other_admin),
                         json={"collection_key": coll["collection_key"], "content_hash": coll["content_hash"],
                               "confirm": True})
    assert r.status_code == 200, r.text
    assert (await otm_lib.get_project_overlay(pv["id"], coll["id"]))["overlay"] == {}   # victim tenant's data deleted
