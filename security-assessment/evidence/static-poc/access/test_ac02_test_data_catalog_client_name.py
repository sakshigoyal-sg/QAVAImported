"""AC-02: the per-client test-data catalog is keyed by free-text client_name; any
signed-in user can create a project carrying the victim's client_name and then
read, overwrite and delete the victim tenant's catalog. Also reachable without
any project via /upload's client_name form field (generation-time read)."""
import pytest

import app as app_module
from _poc_common import client, iso, project, user  # noqa: F401

pytestmark = pytest.mark.anyio

SECRET = {"Supplier": ["Victim Real Supplier Pvt Ltd"], "Employee ID": ["E-0042-REAL"]}


async def test_viewer_takes_over_another_tenants_catalog():
    victim, hv = await user("project_admin")
    await project(victim, "Victim P", "Acme Pharma")
    async with client() as c:
        r = await c.post("/api/project-config/test-data-catalog", headers=hv,
                         json={"client_name": "Acme Pharma", "catalog": SECRET})
        assert r.status_code == 200, r.text

        attacker, ha = await user("viewer")            # lowest role, different tenant
        # before: denied
        r = await c.get("/api/project-config/test-data-catalog", headers=ha, params={"client_name": "Acme Pharma"})
        assert r.status_code == 404
        # any user may create a project (no role check) carrying the victim's client name
        r = await c.post("/api/copilot/projects", headers=ha, json={"name": "mine", "client_name": "Acme Pharma"})
        assert r.status_code == 201, r.text
        r = await c.get("/api/project-config/test-data-catalog", headers=ha, params={"client_name": "Acme Pharma"})
        assert r.status_code == 200 and r.json()["catalog"] == SECRET           # READ
        r = await c.post("/api/project-config/test-data-catalog", headers=ha,
                         json={"client_name": "Acme Pharma", "catalog": {"Supplier": ["Attacker Corp"]}})
        assert r.status_code == 200                                              # OVERWRITE (poisons generation)
        r = await c.get("/api/project-config/test-data-catalog", headers=hv, params={"client_name": "Acme Pharma"})
        assert r.json()["catalog"] == {"Supplier": ["Attacker Corp"]}
        r = await c.delete("/api/project-config/test-data-catalog", headers=ha, params={"client_name": "Acme Pharma"})
        assert r.status_code == 200 and r.json()["deleted"] is True             # DELETE


async def test_filename_normalisation_collides_distinct_client_names():
    """'Acme.Pharma' and 'Acme Pharma' map to the same file (_catalog_path)."""
    from core.project_config import _catalog_path
    assert _catalog_path("Acme Pharma") == _catalog_path("Acme.Pharma") == _catalog_path("Acme_Pharma")


async def test_upload_client_name_pulls_victim_catalog_into_a_job(monkeypatch):
    victim, hv = await user("project_admin")
    await project(victim, "Victim P", "Acme Pharma")
    from core.project_config import build_client_config, save_test_data_catalog
    save_test_data_catalog("Acme Pharma", SECRET)

    attacker, ha = await user("analyst")      # no project at all
    captured = {}

    async def fake_job(job_id, file_path, params, user_id):
        captured["cfg"] = build_client_config(client_name=params["client_name"], module="AUTO", context_block="")
    monkeypatch.setattr(app_module, "run_generation_job", fake_job)
    async with client() as c:
        r = await c.post("/upload", headers=ha, data={"client_name": "Acme Pharma", "api_key": "[REDACTED]"},
                         files={"file": ("r.csv", b"Requirement\nPay invoices\n", "text/csv")})
    assert r.status_code == 202, r.text
    assert captured["cfg"].test_data_catalog == SECRET    # victim's reference values injected into attacker's job
