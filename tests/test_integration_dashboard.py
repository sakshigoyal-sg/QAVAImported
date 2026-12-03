"""The project Integrations tab reads real records and real test results
(2026-11-15). Demo data is only for demo accounts; never mixed with real rows."""
import json

import pytest

from core.automation_studio import store, worker
from core.config_platform import store as cp
from core.database import create_project

from test_automation_studio_ui import _api, _user, qava  # noqa: F401
from test_automation_studio_unified import _NoBrowser, stub_api  # noqa: F401

pytestmark = pytest.mark.anyio


def _integration(pid, name="Invoice feed", src="Billing", tgt="Payables"):
    doc = cp.create_document(pid, "TDD", "TDD", "1", "t.pdf", "s", [], 1)
    cp.create_integration(pid, doc["id"], {"name": name, "source_system": src, "target_system": tgt,
                                           "interface": "REST", "direction": "inbound", "data_mapping": "Invoice -> AP",
                                           "endpoint": "https://billing.example.com/api", "auth_method": "OAuth",
                                           "schedule": "daily", "status": "DOCUMENTED"})


def _defn():
    return {"schema": "qava.flow/1", "application": "generic_web", "parameters": [], "nodes": [
        {"id": "a", "type": "step", "action": "api_request", "params": {"connection": "erp", "method": "GET", "path": "/invoices/1"}},
        {"id": "c", "type": "step", "action": "assert_response", "match": "equals",
         "value": {"kind": "literal", "value": "APPROVED"}, "params": {"source": "json", "path": "Status"}}]}


async def test_no_records_is_an_empty_list_for_a_real_user(qava):
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Empty", "Client", ["AP"])
    with _api(qava, token) as c:
        d = c.get(f"/api/copilot/projects/{proj['id']}/integration-status").json()
    assert d["source"] == "none" and d["total"] == 0 and d["integrations"] == [] and "No integrations" in d["message"]


async def test_real_rows_start_not_verified_and_follow_linked_test_runs(qava, stub_api, monkeypatch, tmp_path):
    import core.integration_defects as _defects
    monkeypatch.setattr(_defects, "_DEFECTS_PATH", tmp_path / "integration_defects.json")   # never the real file
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Real", "Client", ["AP"])
    pid = proj["id"]
    _integration(pid)
    _integration(pid, "GL export", "Ledger", "Warehouse")
    P = f"/api/studio/projects/{pid}"
    with _api(qava, token) as c:
        d = c.get(f"/api/copilot/projects/{pid}/integration-status").json()
        assert d["source"] == "project" and d["total"] == 2 and d["unverified"] == 2 and d["passing"] == 0
        assert all(r["status"] == "unverified" for r in d["integrations"])          # never "Connected" without a result
        rows = c.get(P + "/integrations").json()["integrations"]
        subject = next(r["subject"] for r in rows if r["name"] == "Invoice feed")
        env = c.post(P + "/environments", json={"name": "TEST pod", "base_url": stub_api, "auth_type": "none",
                                                "tier": "TEST"}).json()
        assert c.post(P + f"/environments/{env['id']}/connections", json={"name": "erp", "base_url": stub_api + "/api"}).status_code == 201
        tid = c.post(P + "/tests", json={"name": "Invoice feed check", "kind": "test", "application": "generic_web",
                                         "definition": _defn()}).json()["id"]
        assert c.put(P + f"/tests/{tid}/integrations", json={"subjects": ["not a real one"]}).status_code == 422
        assert c.put(P + f"/tests/{tid}/integrations", json={"subjects": [subject]}).status_code == 200
        c.post(P + f"/tests/{tid}/run", json={"environment_id": env["id"]})
    # a loopback environment is a fixture: its PASS is not evidence about the real integration
    run = store.claim_next_run("w", ("local",))
    assert worker.execute_run(run, "w", driver_factory=lambda **kw: _NoBrowser(**kw)) == "PASSED"
    with _api(qava, token) as c:
        d = c.get(f"/api/copilot/projects/{pid}/integration-status").json()
        row = next(r for r in d["integrations"] if r["name"] == "Invoice feed")
        assert row["status"] == "unverified" and row["evidence_ref"] == f"studio_run:{run['id']}"
        assert row["linked_tests"][0]["id"] == tid
    # the same run on a real (non-fixture) environment counts
    from core import integration_dashboard as igd
    real_env = {"name": "TEST pod", "is_fixture": False}
    assert igd.record_studio_run(pid, tid, dict(store.get_run(pid, run["id"])), "TC-0001", real_env) == 1
    with _api(qava, token) as c:
        d = c.get(f"/api/copilot/projects/{pid}/integration-status").json()
        row = next(r for r in d["integrations"] if r["name"] == "Invoice feed")
        assert row["status"] == "pass" and row["evidence_kind"] == "automated" and d["passing"] == 1 and d["unverified"] == 1
    failed = dict(store.get_run(pid, run["id"]), status="FAILED")
    igd.record_studio_run(pid, tid, failed, "TC-0001", real_env)
    with _api(qava, token) as c:
        d = c.get(f"/api/copilot/projects/{pid}/integration-status").json()
        row = next(r for r in d["integrations"] if r["name"] == "Invoice feed")
        assert row["status"] == "fail" and d["failing"] == 1 and "Automation Studio run" in row["failure_reason"]
        assert c.post(f"/api/copilot/projects/{pid}/integration-status/{row['id']}/defect").status_code == 200
        assert "billing.example.com" not in json.dumps(d)                            # the endpoint is not exposed here


async def test_demo_catalogue_only_for_a_demo_account(qava, monkeypatch):
    import core.seed_accounts as sa
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Demo", "Client", ["AP"])
    monkeypatch.setattr(sa, "CORE_ACCOUNTS", [{"email": owner["email"], "role": "project_admin"}])
    with _api(qava, token) as c:
        d = c.get(f"/api/copilot/projects/{proj['id']}/integration-status").json()
    assert d["source"] == "demo" and d["total"] > 20
