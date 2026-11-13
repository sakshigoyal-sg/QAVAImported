"""Automation Studio end to end, with a REAL browser (Playwright) against the
local fixture application in tests/fixtures/studio_app/ (not Oracle Fusion).

Covers: recording ingestion -> normalised steps and objects -> editing ->
approval rules -> queued run -> worker -> fresh browser playback -> step results,
evidence and verdict; ambiguity; approved-host blocking; sign-in problems;
suites with dependencies; project isolation and permissions; the customer-agent
API; discovery; and self-healing proposals.

Isolation: temp DB, temp evidence directory; nothing touches data/portal.db or
knowledge_base/.
"""
import asyncio
import functools
import http.server
import sqlite3
import threading
import uuid
from pathlib import Path

import httpx
import pytest

import core.database as _database
import core.settings as _settings
from app import app
from core.auth import create_access_token, hash_password
from core.automation_studio import store, worker
from core.database import add_project_member, create_project, create_user_with_role, init_db, remove_project_member

pytestmark = pytest.mark.anyio
FIXTURE = Path(__file__).parent / "fixtures" / "studio_app"
try:
    import playwright  # noqa: F401
    HAVE_PW = True
except ImportError:
    HAVE_PW = False
needs_browser = pytest.mark.skipif(not HAVE_PW, reason="playwright not installed (pip install -r requirements-worker.txt)")


@pytest.fixture(scope="module")
def fixture_url():
    handler = functools.partial(_Quiet, directory=str(FIXTURE))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture(autouse=True)
async def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "studio.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setenv("STUDIO_EVIDENCE_ROOT", str(tmp_path / "evidence"))
    monkeypatch.setenv("STUDIO_ALLOW_LOOPBACK_HTTP", "true")
    from cryptography.fernet import Fernet
    monkeypatch.setenv("PORTAL_FERNET_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(_database, "_fernet", None)
    await init_db()
    yield


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=60)


async def _user(role):
    email = f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    u = await create_user_with_role(email, email.split("@")[0], hash_password("Correct-Horse-1"), role)
    return u, {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


async def _setup(fixture_url, password="Fixture-Pass-1", app_type="oracle_fusion", runner="local"):
    owner, h = await _user("project_admin")
    p = await create_project(owner["id"], "Studio P", "Client", ["AP"])
    base = f"/api/studio/projects/{p['id']}"
    async with _client() as c:
        r = await c.post(base + "/environments", headers=h, json={
            "name": "Fixture TEST", "application_type": app_type, "tier": "TEST", "base_url": fixture_url,
            "credential_username": "tester", "password": password, "runner_provider": runner,
            "login_profile": {"start_path": "login.html"}})
        assert r.status_code == 201, r.text
        env = r.json()
    assert env["is_fixture"] is True and "password" not in env and env["has_password"] is True
    return owner, h, p, base, env


async def _approve(c, base, h, p, owner, test_id):
    """VAPT-023: the author submits for review and a SECOND project_admin member
    approves (an author can no longer approve their own test). Returns the
    approval response."""
    r = await c.post(base + f"/tests/{test_id}/state", headers=h, json={"action": "submit"})
    assert r.status_code == 200, r.text
    reviewer, hr = await _user("project_admin")
    await add_project_member(p["id"], reviewer["id"], "project_admin", owner["id"])
    return await c.post(base + f"/tests/{test_id}/state", headers=hr, json={"action": "approve"})


async def _drain(max_runs=20):
    """Execute queued local runs with the real Playwright driver."""
    statuses = []
    for _ in range(max_runs):
        s = await asyncio.to_thread(worker.work_once, "pytest-worker")
        if s is None:
            break
        statuses.append(s)
    return statuses


def _explain(pid, rid):
    r = store.get_run(pid, rid)
    return {"reason": r["verdict_reason"], "steps": [(s["path"], s["action"], s["status"], s["message"][:160])
                                                     for s in store.list_run_steps(pid, rid)],
            "logs": [l["message"][:200] for l in store.list_run_logs(pid, rid)]}


def _sign_in_node(comp_id, **inputs):
    return {"id": "si", "type": "component", "component_id": comp_id,
            "inputs": {k: {"kind": "literal", "value": v} for k, v in inputs.items()}}


async def _sign_in_component(c, base, h):
    comps = (await c.get(base + "/tests", params={"kind": "component"}, headers=h)).json()["tests"]
    return next(x for x in comps if x["name"] == "Sign in & open task")


RECORDED = lambda url: [
    {"seq": 1, "type": "navigate", "url": f"{url}/invoice.html", "title": "Create Invoice"},
    {"seq": 2, "type": "input", "url": f"{url}/invoice.html", "value": "Ac",
     "element": {"tag": "input", "role": "combobox", "label": "Supplier", "attributes": {"id": "pt1:r1:0:it1::content"}}},
    {"seq": 3, "type": "input", "url": f"{url}/invoice.html", "value": "Acme",
     "element": {"tag": "input", "role": "combobox", "label": "Supplier", "attributes": {"id": "pt1:r1:0:it1::content"}}},
    {"seq": 4, "type": "click", "url": f"{url}/invoice.html",
     "element": {"tag": "div", "role": "option", "name": "Acme Corporation", "text": "Acme Corporation", "attributes": {}}},
    {"seq": 5, "type": "input", "url": f"{url}/invoice.html", "value": "250",
     "element": {"tag": "input", "role": "textbox", "label": "Amount",
                 "attributes": {"id": "pt1:r1:0:it2::content", "data-oj-subid": "invoice-amount"}}},
    {"seq": 6, "type": "change", "url": f"{url}/invoice.html", "value": "US1 Business Unit",
     "element": {"tag": "select", "role": "combobox", "label": "Business Unit", "attributes": {"id": "bu", "name": "bu"}}},
    {"seq": 7, "type": "click", "url": f"{url}/invoice.html",
     "element": {"tag": "button", "role": "button", "name": "Submit", "attributes": {"id": "pt1:r1:0:cb1"}}},
    {"seq": 8, "type": "assert", "url": f"{url}/invoice.html", "assertion": {"kind": "text", "expected": "was created", "match": "contains"},
     "element": {"tag": "dialog", "role": "dialog", "name": "Confirmation", "attributes": {}}},
    {"seq": 9, "type": "assert", "url": f"{url}/invoice.html", "assertion": {"kind": "text", "expected": "Validated", "match": "equals"},
     "element": {"tag": "b", "role": "", "name": "", "text": "Validated", "attributes": {"data-testid": "invoice-status", "id": "status"}}},
]


@needs_browser
async def test_record_edit_approve_and_replay_in_fresh_browser(fixture_url, tmp_path):
    owner, h, p, base, env = await _setup(fixture_url)
    async with _client() as c:
        # 1. Record (the extension's calls, with a pairing code instead of the user's session)
        sess = (await c.post(base + "/recorder/sessions", headers=h, json={"environment_id": env["id"]})).json()
        claim = await c.post("/api/studio/recorder/claim", json={"pairing_code": sess["pairing_code"]})
        assert claim.status_code == 200
        assert (await c.post("/api/studio/recorder/claim", json={"pairing_code": sess["pairing_code"]})).status_code == 404
        tok = {"Authorization": f"Bearer {claim.json()['token']}"}
        events = RECORDED(fixture_url) + [{"seq": 10, "type": "click", "url": "https://evil.example.com/x",
                                            "element": {"tag": "a", "name": "x", "attributes": {}}}]
        r1 = (await c.post("/api/studio/recorder/events", headers=tok, json={"events": events[:5]})).json()
        r2 = (await c.post("/api/studio/recorder/events", headers=tok, json={"events": events})).json()  # resend: idempotent
        assert r1["accepted"] == 5 and r2["accepted"] == 4 and r2["duplicates"] == 5 and r2["rejected"] == 1
        prev = (await c.get(base + f"/recorder/sessions/{sess['id']}", headers=h)).json()
        assert [s["action"] for s in prev["steps"]][:2] == ["navigate", "oracle_fusion.select_lov"]
        fin = (await c.post(base + f"/recorder/sessions/{sess['id']}/finish", headers=h, json={"name": "Create invoice"})).json()
        test = fin["test"]
        assert fin["objects_created"] >= 4 and test["origin"] == "recorded"
        acts = [n["action"] for n in test["definition"]["nodes"]]
        assert acts == ["navigate", "oracle_fusion.select_lov", "fill", "select", "click", "assert_text", "assert_text"]
        assert test["definition"]["nodes"][4]["mutating"] is True        # Submit is data-changing
        # 2. Edit: sign in first (built-in component; credentials come from the environment)
        comp = await _sign_in_component(c, base, h)
        d = test["definition"]
        d["nodes"].insert(0, _sign_in_node(comp["id"]))
        v = await c.post(base + f"/tests/{test['id']}/versions", headers=h, json={"definition": d, "change_note": "sign in"})
        assert v.status_code == 201 and v.json()["errors"] == []
        assert "Fixture-Pass-1" not in v.text
        # 3. Approve, then run in a fresh browser
        assert (await _approve(c, base, h, p, owner, test["id"])).status_code == 200
        run = (await c.post(base + f"/tests/{test['id']}/run", headers=h, json={"environment_id": env["id"]})).json()["run"]
        assert run["status"] == "QUEUED"
    assert await _drain() == ["PASSED"], _explain(p["id"], run["id"])
    async with _client() as c:
        detail = (await c.get(base + f"/runs/{run['id']}", headers=h)).json()
        assert detail["status"] == "PASSED", detail["verdict_reason"]
        statuses = {s["status"] for s in detail["steps"]}
        assert statuses <= {"PASSED", "DONE", "SKIPPED"}
        checks = [s for s in detail["steps"] if s["is_assertion"]]
        assert len(checks) == 2 and "was created for Acme Corporation" in checks[0]["actual"]
        shots = [s["screenshot"] for s in detail["steps"] if s["screenshot"]]
        assert shots
        img = await c.get(base + f"/runs/{run['id']}/evidence/{shots[0]}", headers=h)
        assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
        assert (await c.get(base + f"/runs/{run['id']}/evidence/..%2F..%2Fstudio.db", headers=h)).status_code == 404
        rep = await c.get(base + f"/runs/{run['id']}/report.html", headers=h)
        assert rep.status_code == 200 and "FIXTURE environment" in rep.text
        guide = (await c.get(base + f"/tests/{test['id']}/guide", headers=h)).json()
        assert guide["run"]["id"] == run["id"] and any(s["screenshot"] for s in guide["steps"])
    # The password never reached the database in clear text
    raw = Path(_database.DB_PATH).read_bytes()
    assert b"Fixture-Pass-1" not in raw


@needs_browser
async def test_zero_checks_is_not_verified_and_ambiguity_is_never_guessed(fixture_url):
    owner, h, p, base, env = await _setup(fixture_url)
    async with _client() as c:
        comp = await _sign_in_component(c, base, h)
        nodes = [_sign_in_node(comp["id"], start_path="invoice.html"),
                 {"id": "a", "type": "step", "action": "click", "target": {"candidates": [{"strategy": "role", "value": "button:Edit"}]}},
                 {"id": "b", "type": "step", "action": "assert_visible", "target": {"candidates": [{"strategy": "label", "value": "Amount"}]}}]
        t1 = (await c.post(base + "/tests", headers=h, json={"name": "Ambiguous", "definition": {"nodes": nodes}})).json()
        nodes2 = [_sign_in_node(comp["id"], start_path="invoice.html"),
                  {"id": "a", "type": "step", "action": "click",
                   "target": {"candidates": [{"strategy": "row_cell", "value": "data-row-key=L2::2"}]}}]
        t2 = (await c.post(base + "/tests", headers=h, json={"name": "Row anchored, no checks", "definition": {"nodes": nodes2}})).json()
        r1 = (await c.post(base + f"/tests/{t1['id']}/run", headers=h, json={"environment_id": env["id"]})).json()["run"]
        r2 = (await c.post(base + f"/tests/{t2['id']}/run", headers=h, json={"environment_id": env["id"]})).json()["run"]
        # approval refuses a test with no verification
        assert (await c.post(base + f"/tests/{t2['id']}/state", headers=h, json={"action": "approve"})).status_code == 422
    assert sorted(await _drain()) == ["FAILED", "NOT_VERIFIED"]
    async with _client() as c:
        d1 = (await c.get(base + f"/runs/{r1['id']}", headers=h)).json()
        failed = next(s for s in d1["steps"] if s["status"] == "FAILED")
        assert "Ambiguous" in failed["message"] and "2 visible" in failed["message"]
        assert d1["steps"][-1]["status"] == "NOT_RUN" and d1["steps"][-1]["node_id"] == "b"
        assert d1["rca"]["category"] == "AMBIGUOUS"
        d2 = (await c.get(base + f"/runs/{r2['id']}", headers=h)).json()
        assert d2["status"] == "NOT_VERIFIED" and d2["rca"]["category"] == "NO_CHECKS"


@needs_browser
async def test_unapproved_host_and_bad_credentials_are_blocked(fixture_url):
    owner, h, p, base, env = await _setup(fixture_url, password="wrong-password")
    async with _client() as c:
        comp = await _sign_in_component(c, base, h)
        t = (await c.post(base + "/tests", headers=h, json={"name": "Login", "definition": {"nodes": [
            _sign_in_node(comp["id"]), {"id": "z", "type": "step", "action": "assert_visible",
                                        "target": {"candidates": [{"strategy": "text", "value": "Welcome, tester"}]}}]}})).json()
        run = (await c.post(base + f"/tests/{t['id']}/run", headers=h, json={"environment_id": env["id"]})).json()["run"]
        ext = (await c.post(base + "/tests", headers=h, json={"name": "Leave env", "definition": {"nodes": [
            {"id": "n", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "https://example.org/"}}]}})).json()
        run2 = (await c.post(base + f"/tests/{ext['id']}/run", headers=h, json={"environment_id": env["id"]})).json()["run"]
    await _drain()
    assert store.get_run(p["id"], run["id"])["status"] == "BLOCKED"
    assert "Sign-in problem" in store.get_run(p["id"], run["id"])["verdict_reason"] or \
        any("Sign-in problem" in s["message"] for s in store.list_run_steps(p["id"], run["id"]))
    r2 = store.get_run(p["id"], run2["id"])
    assert r2["status"] == "BLOCKED" and "not an approved host" in r2["verdict_reason"]


async def test_isolation_permissions_and_revocation_before_start(fixture_url):
    owner, h, p, base, env = await _setup(fixture_url)
    outsider, ho = await _user("org_admin")
    member, hm = await _user("analyst")
    await add_project_member(p["id"], member["id"], "analyst", owner["id"])
    async with _client() as c:
        for path in ("/overview", "/tests", "/environments", "/objects", "/runs", "/governance", "/processes"):
            assert (await c.get(base + path, headers=ho)).status_code == 404, path
        t = await c.post(base + "/tests", headers=hm, json={"name": "Member test"})
        assert t.status_code == 201
        tid = t.json()["id"]
        assert (await c.post(base + f"/tests/{tid}/state", headers=hm, json={"action": "approve"})).status_code == 403
        assert (await c.post(base + "/environments", headers=hm, json={"name": "x", "base_url": fixture_url})).status_code == 403
        assert (await c.put(base + "/secrets", headers=hm, json={"name": "s", "value": "v"})).status_code == 403
        d = {"nodes": [{"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
                       {"id": "b", "type": "step", "action": "assert_visible",
                        "target": {"candidates": [{"strategy": "label", "value": "User ID"}]}}]}
        await c.post(base + f"/tests/{tid}/versions", headers=hm, json={"definition": d})
        run = (await c.post(base + f"/tests/{tid}/run", headers=hm, json={"environment_id": env["id"]})).json()["run"]
        envs = (await c.get(base + "/environments", headers=hm)).json()["environments"]
        assert all("password" not in e and "credential_secret_enc" not in e for e in envs)
    await remove_project_member(p["id"], member["id"], owner["id"])
    assert await _drain() == ["BLOCKED"]
    assert "no longer has access" in store.get_run(p["id"], run["id"])["verdict_reason"]
    async with _client() as c:
        assert (await c.get(base + "/tests", headers=hm)).status_code == 404


@needs_browser
async def test_suite_dependencies_stop_on_failure_and_derived_verdict(fixture_url):
    owner, h, p, base, env = await _setup(fixture_url)
    ok = {"nodes": [{"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
                    {"id": "b", "type": "step", "action": "assert_visible", "target": {"candidates": [{"strategy": "label", "value": "User ID"}]}}]}
    bad = {"nodes": [{"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
                     {"id": "b", "type": "step", "action": "assert_text", "target": {"candidates": [{"strategy": "role", "value": "heading:Sign In"}]},
                      "value": {"kind": "literal", "value": "Welcome"}, "timeout_seconds": 2}]}
    async with _client() as c:
        ids = []
        for name, d in (("ok1", ok), ("bad", bad), ("ok2", ok)):
            t = (await c.post(base + "/tests", headers=h, json={"name": name, "definition": d})).json()
            # suites run approved versions only (VAPT-023)
            assert (await _approve(c, base, h, p, owner, t["id"])).status_code == 200
            ids.append(t["id"])
        s = await c.post(base + "/suites", headers=h, json={"name": "Smoke", "stop_on_failure": True, "parallelism": 2,
                                                             "members": [{"test_id": i} for i in ids],
                                                             "environment_id": env["id"]})
        assert s.status_code == 201, s.text
        run = (await c.post(base + f"/suites/{s.json()['id']}/run", headers=h, json={})).json()["run"]
    await _drain()
    detail = store.get_run(p["id"], run["id"])
    kids = {store.get_test(p["id"], k["test_id"])["name"]: k["status"] for k in store.list_runs(p["id"], parent_run_id=run["id"])}
    assert kids == {"ok1": "PASSED", "bad": "FAILED", "ok2": "BLOCKED"}
    assert detail["status"] == "FAILED"


async def test_customer_agent_cannot_report_a_false_pass(fixture_url):
    owner, h, p, base, env = await _setup(fixture_url, runner="agent")
    async with _client() as c:
        reg = (await c.post(base + "/workers", headers=h, json={"name": "customer-dc-1"})).json()
        at = {"Authorization": f"Bearer {reg['token']}"}
        t = (await c.post(base + "/tests", headers=h, json={"name": "Agent", "definition": {"nodes": [
            {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}}]}})).json()
        run = (await c.post(base + f"/tests/{t['id']}/run", headers=h, json={"environment_id": env["id"]})).json()["run"]
        assert await _drain() == []                         # local workers never take agent runs
        claim = (await c.post("/api/studio/agent/claim", headers=at)).json()["run"]
        assert claim["id"] == run["id"] and claim["environment"]["password"] == "Fixture-Pass-1"  # credential_mode=stored
        await c.post(f"/api/studio/agent/runs/{run['id']}/steps", headers=at, json={"steps": [
            {"seq": 1, "node_id": "a", "path": "1", "action": "navigate", "status": "PASSED", "message": "ok"}]})
        fin = (await c.post(f"/api/studio/agent/runs/{run['id']}/finish", headers=at, json={"status": "PASSED"})).json()
        assert fin["status"] == "NOT_VERIFIED"
        bad = {"Authorization": "Bearer qwa_nope"}
        assert (await c.post("/api/studio/agent/claim", headers=bad)).status_code == 401


async def test_discovery_to_reviewed_flow_with_source_trace(fixture_url, monkeypatch):
    # VAPT-023 (2026-11-13): process review now needs a second person too, and
    # this is a deliberately single-person flow (discover, then review your
    # own discovered process) — the escape hatch is exactly what it's for.
    monkeypatch.setenv("STUDIO_ALLOW_SELF_APPROVAL", "true")
    owner, h, p, base, env = await _setup(fixture_url)
    doc = """# Procure to Pay
1. Requester creates a purchase requisition for laptops
2. Manager approves the requisition; if the amount exceeds 5000 it is rejected
3. Buyer creates a purchase order from the approved requisition
4. Receiver records the goods receipt
5. AP Clerk enters the supplier invoice and validates it
6. Verify the invoice status is Validated
"""
    async with _client() as c:
        src = (await c.post(base + "/sources", headers=h, data={"title": "P2P FDD", "kind": "FDD", "text": doc})).json()
        res = (await c.post(base + "/discovery/run", headers=h, json={"source_ids": [src["id"]]})).json()
        proc = res["processes"][0]
        assert proc["domain"] == "Procure to Pay" and len(proc["steps"]) == 6
        assert proc["steps"][1]["source_ref"]["line"] == 3 and "Manager approves" in proc["steps"][1]["source_ref"]["quote"]
        assert {s["type"] for s in proc["scenarios"]} >= {"positive", "boundary", "branch"}
        assert "Approver" not in proc["actors"] and "Buyer" in proc["actors"]
        gen = await c.post(base + f"/processes/{proc['id']}/generate-flow", headers=h, json={})
        assert gen.status_code == 409                      # must be reviewed first
        await c.post(base + f"/processes/{proc['id']}/review", headers=h, json={"status": "APPROVED"})
        t = (await c.post(base + f"/processes/{proc['id']}/generate-flow", headers=h, json={"application": "oracle_fusion"})).json()
        assert t["review_status"] == "NEEDS_REVIEW" and t["source_refs"][0]["source_id"] == src["id"]
        groups = [n for n in t["definition"]["nodes"] if n["type"] == "group"]
        assert len(groups) == 6 and groups[0]["children"][0]["todo"] == "record"
        ap = await c.post(base + f"/tests/{t['id']}/state", headers=h, json={"action": "approve"})
        assert ap.status_code == 422                       # placeholders and no checks: cannot be approved yet
        adv = (await c.get(base + "/advisor", headers=h)).json()
        assert any(r["type"] == "no_checks" for r in adv["recommendations"])


@needs_browser
async def test_fallback_locator_produces_a_healing_proposal_that_needs_approval(fixture_url):
    owner, h, p, base, env = await _setup(fixture_url)
    async with _client() as c:
        obj = (await c.post(base + "/objects", headers=h, json={"name": "User ID field", "page": "Sign In", "candidates": [
            {"strategy": "attribute", "value": "id=user-id-renamed"}, {"strategy": "label", "value": "User ID"}]})).json()
        t = (await c.post(base + "/tests", headers=h, json={"name": "Heal", "definition": {"nodes": [
            {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
            {"id": "b", "type": "step", "action": "assert_visible", "target": {"object_id": obj["id"]}}]}})).json()
        await c.post(base + f"/tests/{t['id']}/run", headers=h, json={"environment_id": env["id"]})
    assert await _drain() == ["PASSED"]
    async with _client() as c:
        props = (await c.get(base + "/healing", headers=h)).json()["proposals"]
        assert len(props) == 1 and props[0]["kind"] == "promote_fallback" and props[0]["status"] == "PROPOSED"
        assert store.get_object(p["id"], obj["id"])["candidates"][0]["value"] == "id=user-id-renamed"   # unchanged until accepted
        await c.post(base + f"/healing/{props[0]['id']}/accept", headers=h)
        o = (await c.get(base + f"/objects/{obj['id']}", headers=h)).json()
        assert o["version"] == 2 and o["candidates"][0] == {"strategy": "label", "value": "User ID"}
        assert len(o["versions"]) == 2
    with pytest.raises(sqlite3.IntegrityError):
        with store._conn() as conn:
            conn.execute("UPDATE studio_object_versions SET reason='x'")


async def test_recorded_password_never_stored(fixture_url):
    owner, h, p, base, env = await _setup(fixture_url)
    canary = "Canary-Pwd-987"
    async with _client() as c:
        sess = (await c.post(base + "/recorder/sessions", headers=h, json={"environment_id": env["id"]})).json()
        tok = {"Authorization": "Bearer " + (await c.post("/api/studio/recorder/claim",
                                                         json={"pairing_code": sess["pairing_code"]})).json()["token"]}
        # A misbehaving extension that sends the value anyway: the server still drops it.
        await c.post("/api/studio/recorder/events", headers=tok, json={"events": [
            {"seq": 1, "type": "input", "url": f"{fixture_url}/login.html", "value": canary,
             "element": {"tag": "input", "type": "password", "label": "Password", "attributes": {"type": "password", "value": canary}}}]})
        fin = (await c.post(base + f"/recorder/sessions/{sess['id']}/finish", headers=h, json={"name": "Pwd"})).json()
        node = fin["test"]["definition"]["nodes"][0]
        assert node["value"]["kind"] == "secret" and any("secret" in w for w in fin["warnings"])
    assert canary.encode() not in Path(_database.DB_PATH).read_bytes()
