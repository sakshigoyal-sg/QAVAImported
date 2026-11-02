"""
Configuration platform routes (core/config_platform/routes.py): tenancy,
permissions, admin-only Setup, the config_write gate, the assistant's
deterministic MANUAL answer for unsupported operations, integration
readiness and the readiness rule that readback alone is never process proof.

No LLM or FSCR subprocess runs here: the assistant's model client is a
MOCK, and FSCR session results are seeded directly as rows.
"""
import json
import time
import uuid

import httpx
import pytest

import core.database as _database
import core.settings as _settings
from app import app
from core import implementation_readiness as ir, integration_readiness as irr
from core.auth import create_access_token, hash_password
from core.capability_gate import authorize_config_action
from core.config_platform import store
from core.database import create_project, create_user_with_role, init_db

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "cp_api.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setenv("FSCR_TOKEN_ROOT", str(tmp_path / "tokens"))
    await init_db()
    yield


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def _user(role):
    email = f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    u = await create_user_with_role(email, email.split("@")[0], hash_password("Correct-Horse-1"), role)
    return u, {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


async def _two_projects():
    a, ha = await _user("org_admin")
    b, hb = await _user("org_admin")
    pa = await create_project(a["id"], "Project A", "Client A", ["HCM"])
    pb = await create_project(b["id"], "Project B", "Client B", ["HCM"])
    return (a, ha, pa), (b, hb, pb)


async def test_setup_is_admin_only():
    _, h = await _user("org_admin")
    async with _client() as c:
        r = await c.get("/api/config-platform/connections", headers=h)
    assert r.status_code == 403


async def test_super_admin_registers_connection_and_prod_is_read_only():
    admin, h = await _user("super_admin")
    p = await create_project(admin["id"], "P", "C", ["HCM"])
    body = {"project_id": p["id"], "environment_name": "nwm-prod", "tier": "PROD",
            "pod_url": "https://nwm.fa.example.com", "oauth_client_id": "client-id-12345"}
    async with _client() as c:
        r = await c.post("/api/config-platform/connections", json=body, headers=h)
        assert r.status_code == 201, r.text
        prof = r.json()["environment_profile"]
        assert prof["capability_level"] == "L2"
        bad = await c.post("/api/config-platform/connections", headers=h,
                           json=dict(body, pod_url="http://insecure.example.com"))
        assert bad.status_code == 422


async def test_project_data_is_isolated():
    (a, ha, pa), (b, hb, pb) = await _two_projects()
    doc = store.create_document(pa["id"], "FDD", "Secret FDD", "1", "f.pdf", "s1", [], a["id"])
    store.replace_requirements(pa["id"], doc["id"], [{"req_key": "x", "kind": "functional", "status": "confirmed",
                                                      "text": "t", "quote": "quoted text", "page": 1}])
    async with _client() as c:
        mine = await c.get(f"/api/config-platform/projects/{pa['id']}/design-requirements", headers=ha)
        theirs = await c.get(f"/api/config-platform/projects/{pa['id']}/design-requirements", headers=hb)
        docs = await c.get(f"/api/config-platform/projects/{pa['id']}/design-documents", headers=hb)
        sess = await c.get(f"/api/config-platform/projects/{pa['id']}/sessions", headers=hb)
    assert mine.status_code == 200 and len(mine.json()["requirements"]) == 1
    assert theirs.status_code == 404 and docs.status_code == 404 and sess.status_code == 404
    assert store.list_requirements(pb["id"]) == []


async def test_decisions_need_permission_reason_and_derive_their_key():
    owner, ho = await _user("org_admin")
    p = await create_project(owner["id"], "P", "C", ["HCM"])
    doc = store.create_document(p["id"], "FDD", "F", "1", "f.pdf", "s", [], owner["id"])
    rid = store.replace_requirements(p["id"], doc["id"], [{
        "req_key": "c", "kind": "config_value", "status": "conflict", "text": "set", "quote": "set COMMON",
        "target_object": "Department", "target_field": "SetCode", "expected_value": "COMMON", "scope": "India",
        "page": 2}])[0]
    url = f"/api/config-platform/projects/{p['id']}/design-decisions"
    async with _client() as c:
        short = await c.post(url, headers=ho, json={"requirement_id": rid, "chosen_value": "IN_SET", "reason": "x"})
        ok = await c.post(url, headers=ho, json={"requirement_id": rid, "chosen_value": "IN_SET",
                                                  "reason": "KDD-07-01 is the approved decision"})
    assert short.status_code == 422
    assert ok.status_code == 201 and ok.json()["subject_key"] == "department|setcode|india"


def _profile(level="L4", approved=True, expires=None):
    return {"is_active": 1, "approval_owner_id": 1 if approved else None,
            "approval_expires_at": expires, "capability_level": level}


async def test_config_write_gate():
    conn = {"tier": "DEV", "instance_fingerprint": "fp"}
    assert authorize_config_action(_profile(), conn, "config_write", True, True).ok
    assert not authorize_config_action(_profile(), conn, "config_write", True, False).ok  # flag off
    assert not authorize_config_action(_profile(), dict(conn, tier="PROD"), "config_write", True, True).ok
    assert not authorize_config_action(_profile(), dict(conn, instance_fingerprint=""), "config_write", True, True).ok
    assert not authorize_config_action(_profile("L2"), conn, "config_write", True, True).ok
    assert authorize_config_action(_profile("L2"), conn, "config_read", True, False).ok
    assert not authorize_config_action(_profile(approved=False), conn, "config_read", True, True).ok
    assert not authorize_config_action(_profile(expires=time.time() - 1), conn, "config_read", True, True).ok
    assert not authorize_config_action(_profile(), None, "config_read", True, True).ok


def _mock_llm(system, tools, messages, state):  # MOCK model: asks for capabilities, then answers
    last = messages[-1]["content"]
    if not any(b["type"] == "tool_result" for b in last):
        return {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "t1",
                "name": "list_fscr_capabilities", "input": {"query": "purchase order approval", "pillar": "SCM"}}]}
    result = json.loads(last[0]["content"])
    executable = [c for c in result if c["qava_executable_operations"]]
    text = "MANUAL: no executable FSCR operation" if not executable else "executable"
    return {"stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}


async def test_assistant_reports_po_approval_as_manual():
    from agent import config_assistant
    out = config_assistant.chat(1, 1, [{"role": "user", "text": "PO above 10 lakh needs Finance Controller"}],
                                [], llm=_mock_llm)
    assert out["reply"].startswith("MANUAL")
    assert out["tool_calls"] == ["list_fscr_capabilities"]


async def test_readback_pass_alone_is_not_process_validated():
    rid = store.create_change_request({"project_id": 1, "environment_id": 5, "title": "t",
                                       "task_code": "PER_MANAGE_DEPARTMENT", "operation": "CREATE",
                                       "plan_json": json.dumps({"object": "Department", "target": {"Name": "X"}}),
                                       "plan_sha256": "x", "state": "VERIFIED", "requested_by": 1})
    store.add_check(1, rid, "config_readback", "Department.Name", "PASS", executed=True)
    rep = ir.build_report(1)
    proc = rep["processes"]["Hire to Retire: organisation structures (HCM)"]
    assert proc["configuration"] == "Working"
    assert proc["end_to_end"] == "CONFIGURED_NOT_PROCESS_TESTED"
    assert rep["traceability"]["processes_passed_testing"] == []
    store.add_check(1, rid, "functional", "Scenario: assign worker", "PASS", executed=True)
    assert ir.build_report(1)["processes"]["Hire to Retire: organisation structures (HCM)"]["end_to_end"] == "VALIDATED"
    md = ir.to_markdown(ir.build_report(1), "P")
    assert "Implementation readiness" in md and ir.to_xlsx(ir.build_report(1))[:2] == b"PK"


async def test_integration_connectivity_never_implies_transaction():
    doc = store.create_document(1, "TDD", "TDD", "1", "t.pdf", "s", [], 1)
    store.create_integration(1, doc["id"], {"name": "HRIS feed", "source_system": "HRIS", "target_system": "HCM",
                                            "interface": "REST", "direction": "inbound",
                                            "data_mapping": "Org unit -> Department",
                                            "endpoint": "https://hris.example.com/api", "auth_method": "OAuth",
                                            "schedule": "daily", "status": "DOCUMENTED"})
    out = irr.assess(1, run_connectivity=True,
                     probe=lambda url: {"status": "PASS", "executed": True, "note": "MOCK reachable"})
    assert out[0]["connectivity"]["status"] == "PASS"
    assert out[0]["transaction"]["status"] == "NOT_EXECUTED"
    assert out[0]["readiness"] == "CONFIGURED_NOT_TESTED"
    with pytest.raises(ValueError):
        irr.record_transaction_result(1, out[0]["subject"], "PASS", "", 1)
    irr.record_transaction_result(1, out[0]["subject"], "PASS", "UAT run 2026-11-02 #42", 1)
    assert irr.assess(1)[0]["readiness"] == "CONFIGURED_AND_VERIFIED"


async def test_missing_endpoint_is_blocked_not_probed():
    doc = store.create_document(1, "TDD", "TDD", "1", "t.pdf", "s2", [], 1)
    store.create_integration(1, doc["id"], {"name": "Feed", "source_system": "A", "target_system": "B",
                                            "interface": "HDL", "status": "DESIGN_INFORMATION_MISSING"})
    probed = []
    out = irr.assess(1, run_connectivity=True, probe=lambda u: probed.append(u))
    assert probed == [] and out[0]["readiness"] == "MISSING_ENDPOINT"
    assert out[0]["connectivity"]["status"] == "BLOCKED"
