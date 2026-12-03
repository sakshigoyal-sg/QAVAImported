"""AC-05 viewer role not enforced on job/project creation;
AC-07 cross-tenant account enumeration + forced membership via Studio add-member;
AC-08 SEC-043 write/PII variants: demo accounts (project_admin) hold platform-admin
writes (platform LLM keys, lead export) that CLAUDE.md documents as super_admin-only."""
import pytest

import app as app_module
from _poc_common import client, iso, project, user  # noqa: F401

pytestmark = pytest.mark.anyio


async def test_ac05_viewer_creates_project_and_llm_job(monkeypatch):
    viewer, hv = await user("viewer")
    ran = []

    async def fake_job(*a, **k):
        ran.append(a)
    monkeypatch.setattr(app_module, "run_generation_job", fake_job)
    async with client() as c:
        r = await c.post("/api/copilot/projects", headers=hv, json={"name": "v", "client_name": "c"})
        assert r.status_code == 201                                   # viewer becomes a project owner
        pid = r.json()["id"]
        r = await c.post("/upload", headers=hv, data={"api_key": "[REDACTED]", "project_id": str(pid)},
                         files={"file": ("r.csv", b"Requirement\nPay invoices\n", "text/csv")})
    assert r.status_code == 202, r.text                               # CREATE_JOB never checked
    assert ran


async def test_ac07_any_user_enumerates_and_enrols_accounts_across_tenants():
    victim, _ = await user("org_admin", email="cfo@othercustomer.example")
    attacker, ha = await user("viewer")
    async with client() as c:
        r = await c.post("/api/copilot/projects", headers=ha, json={"name": "probe", "client_name": "x"})
        base = f"/api/studio/projects/{r.json()['id']}"
        hit = await c.post(base + "/members", headers=ha, json={"email": "cfo@othercustomer.example"})
        miss = await c.post(base + "/members", headers=ha, json={"email": "nobody@othercustomer.example"})
        gov = await c.get(base + "/governance", headers=ha)
    assert hit.status_code == 201 and miss.status_code == 404            # registered-email oracle
    m = [x for x in gov.json()["members"] if x["user_id"] == victim["id"]][0]
    assert m["account_role"] == "org_admin"                              # other tenant's account role disclosed
    from core.database import get_visible_projects
    assert any(p["name"] == "probe" for p in await get_visible_projects(victim))   # victim enrolled without consent


async def test_ac08_demo_account_rotates_platform_llm_key_and_exports_leads():
    demo, hd = await user("project_admin", email="demo1@infobeans.com")
    async with client() as c:
        r = await c.post("/api/admin/platform-keys", headers=hd,
                         data={"provider": "anthropic", "api_key": "[REDACTED]"})
        assert r.status_code == 200 and r.json()["saved"] is True       # every tenant's LLM traffic re-keyed
        r = await c.delete("/api/admin/platform-keys/anthropic", headers=hd)
        assert r.status_code == 200
        r = await c.get("/api/event/26d-impact/leads/export", headers=hd)
        assert r.status_code == 200                                     # all booth leads (PII) as CSV
        ordinary, ho = await user("project_admin")
        r = await c.post("/api/admin/platform-keys", headers=ho,
                         data={"provider": "anthropic", "api_key": "[REDACTED]"})
        assert r.status_code == 403                                     # control: same role, other email
