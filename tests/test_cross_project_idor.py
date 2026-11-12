"""
Cross-project IDOR attack tests (SEC-040..SEC-069, 2026-11-08).

Two users, two projects. User A (owner of project A) tries every read and write
on project B's records BY ID through the real routes: B's record id under A's own
project URL (the classic IDOR - the URL's project check passes, so only the
record-to-project binding stops it), and B's project URL directly. Every attempt
must answer 403/404 (or a 4xx that refuses the input), must not contain B's data,
and must leave B's records unchanged.

Covers the route families of the isolation review
(docs/security/database-isolation-review.md):
  * portal (app.py): execution runs/evidence, executable test definitions,
    automation suites, environment profiles, flows/flow versions, objects, impact
    jobs, job artifacts, chat sessions;
  * config platform: change requests, FSCR sessions, platform-admin connection
    routes (SEC-041);
  * Automation Studio token routes: customer-agent tokens, recorder tokens,
    runners, healing, members (SEC-042), legacy migration.
Gaps that live in app.py (not editable by this workstream) are recorded as
`xfail(strict=True)` with the SEC id of their hand-off, so the suite stays green
and turns red the moment someone fixes them (then drop the marker).

Isolated temp DB, ASGI client, no browser, no network.
"""
import time
import uuid

import aiosqlite
import httpx
import pytest

import app as app_module
import core.database as _database
from app import app
from core.auth import create_access_token, hash_password
from core.automation_studio import store as studio_store
from core.config_platform import store as cp_store
from core.database import add_project_member, create_project, create_user_with_role, remove_project_member
from test_automation_studio_e2e import _isolated, _setup, fixture_url  # noqa: F401  (autouse temp DB + fixture site)

pytestmark = pytest.mark.anyio

DENIED = (403, 404)
MARK = "confidential-B-7f3a"


@pytest.fixture(autouse=True)
def _no_cost_gate(monkeypatch):
    from core.cost_tracker import cost_tracker
    monkeypatch.setattr(app_module, "_PER_USER_RPM", 100000)
    monkeypatch.setattr(app_module, "_user_request_times", {})
    monkeypatch.setattr(cost_tracker, "pre_flight", lambda *a, **k: None)


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                             base_url="http://test", timeout=60)


async def _user(role="project_admin", email=None):
    email = email or f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    u = await create_user_with_role(email, email.split("@")[0], hash_password("Correct-Horse-1"), role)
    return u, {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


async def _two_projects(role="project_admin"):
    a, ha = await _user(role)
    b, hb = await _user(role)
    pa = await create_project(a["id"], "Project A", "Client A", ["AP"])
    pb = await create_project(b["id"], f"Project B {MARK}", "Client B", ["AP"])
    return (a, ha, pa), (b, hb, pb)


async def _job_row(job_id, user_id, project_id, tmp_json=None):
    async with aiosqlite.connect(str(_database.DB_PATH)) as c:
        await c.execute(
            "INSERT INTO job_history (job_id, user_id, job_type, status, created_at, project_id, stats_json, "
            "output_json_path) VALUES (?,?,?,?,?,?,?,?)",
            (job_id, user_id, "impact_analysis", "complete", time.time(), project_id,
             '{"note": "%s"}' % MARK, tmp_json))
        await c.commit()


def _clean(r):
    assert MARK.encode() not in r.content, (r.request.method, str(r.request.url), r.text[:200])


# ── portal (app.py) record ids ───────────────────────────────────────────────

async def _portal_records_of(b, pb):
    pid, uid = pb["id"], b["id"]
    run_id = "run-" + uuid.uuid4().hex[:8]
    await _database.create_execution_run(run_id, pid, "tc:b", "job-b", "TC-1", "TEST", "26D", "mock_v1", uid)
    await _database.create_execution_step(run_id, 1, "click", MARK, "passed", time.time(), time.time())
    d = await _database.create_executable_test_definition(pid, "tc:b", "job-b", "TC-1",
                                                          [{"action": "click", "target": MARK}], "FUSION_TEST", uid)
    suite = await _database.create_automation_suite(pid, f"Suite {MARK}", "", "", [d["id"]])
    env = await _database.create_environment_profile(pid, None, f"Env {MARK}", "test", "https://b.example.com", "26D",
                                                     "vault:b", "L1", "mock_v1", ["read"], uid)
    flow = await _database.create_automation_flow(pid, f"Flow {MARK}", "AP", uid)
    ver = await _database.insert_flow_version(flow["id"], pid, 1, None, [{"action": "click", "target": MARK}], [], [],
                                              [], {}, [], [], {}, "manual", uid)
    obj = await _database.create_automation_object(pid, f"Obj {MARK}", "AP", "Invoices", True, False, "manual", uid)
    job_id = "job-" + uuid.uuid4().hex[:8]
    await _job_row(job_id, uid, pid)
    session = await _database.create_chat_session(uid, pid, f"Chat {MARK}")
    msg = await _database.save_chat_message(session["id"], "assistant", f"answer {MARK}")
    return {"run": run_id, "definition": d["id"], "suite": suite["id"], "env": env["id"], "flow": flow["id"],
            "version": ver["id"], "object": obj["id"], "job": job_id, "session": session["id"], "message": msg["id"]}


async def test_portal_record_ids_of_another_project_never_resolve():
    (a, ha, pa), (b, hb, pb) = await _two_projects()
    ids = await _portal_records_of(b, pb)
    A, B = f"/api/copilot/projects/{pa['id']}", f"/api/copilot/projects/{pb['id']}"
    attempts = [
        ("GET", f"{A}/executions/{ids['run']}", None),
        ("GET", f"{A}/test-definitions/{ids['definition']}", None),
        ("GET", f"{A}/automation-suites/{ids['suite']}/operations", None),
        ("POST", f"{A}/automation-suites/{ids['suite']}/run", None),
        ("POST", f"{A}/environments/{ids['env']}/approve", {}),
        ("POST", f"{A}/environments/{ids['env']}/deactivate", None),
        ("GET", f"{A}/flows/{ids['flow']}", None),
        ("GET", f"{A}/flow-versions/{ids['version']}", None),
        ("PATCH", f"{A}/flow-versions/{ids['version']}", {"steps": []}),
        ("POST", f"{A}/flow-versions/{ids['version']}/submit", {}),
        ("POST", f"{A}/flow-versions/{ids['version']}/approve", {}),
        ("POST", f"{A}/flow-versions/{ids['version']}/activate", {}),
        ("POST", f"{A}/flow-versions/{ids['version']}/new-draft", {}),
        ("GET", f"{A}/objects/{ids['object']}", None),
        ("GET", f"{A}/impact-jobs/{ids['job']}/regression-suite", None),
        ("POST", f"{A}/impact-jobs/{ids['job']}/regression-suite/preview", None),
        # and B's own project URL
        ("GET", f"{B}/executions/{ids['run']}", None),
        ("GET", f"{B}/test-definitions/{ids['definition']}", None),
        ("GET", f"{B}/flows/{ids['flow']}", None),
        ("GET", f"{B}/objects/{ids['object']}", None),
        # job artifacts and chat by id
        ("GET", f"/api/jobs/{ids['job']}/summary", None),
        ("GET", f"/download/{ids['job']}", None),
        ("GET", f"/api/regression/{ids['job']}", None),
        ("GET", f"/api/readiness/{ids['job']}", None),
        ("GET", f"/api/copilot/sessions/{ids['session']}/messages", None),
        ("GET", f"/api/test-chat/sessions/{ids['session']}/export", None),
        ("DELETE", f"/api/copilot/sessions/{ids['session']}", None),
        ("POST", f"/api/copilot/messages/{ids['message']}/feedback", {"feedback": "down"}),
    ]
    leaks = []
    async with _client() as c:
        for method, url, body in attempts:
            r = await (c.request(method, url, headers=ha, json=body) if body is not None
                       else c.request(method, url, headers=ha))
            if r.status_code not in DENIED:
                leaks.append((method, url, r.status_code, r.text[:120]))
            _clean(r)
        # B's records are untouched
        assert (await c.get(f"{B}/executions/{ids['run']}", headers=hb)).status_code == 200
        assert (await c.get(f"/api/copilot/sessions/{ids['session']}/messages", headers=hb)).status_code == 200
    assert not leaks, leaks
    prof = await _database.get_environment_profile(pb["id"], ids["env"])
    assert prof["approval_owner_id"] is None and prof["is_active"]
    assert (await _database.get_flow_version(pb["id"], ids["version"]))["status"] == "DRAFT"
    assert not [m for m in await _database.get_chat_messages(ids["session"]) if m.get("feedback")]


# ── config platform ──────────────────────────────────────────────────────────

async def test_config_platform_change_requests_and_sessions_are_bound_to_their_project():
    (a, ha, pa), (b, hb, pb) = await _two_projects("org_admin")
    rid = cp_store.create_change_request({
        "project_id": pb["id"], "environment_id": 99, "title": f"Dept {MARK}", "task_code": "T", "operation": "CREATE",
        "plan_json": "{}", "plan_sha256": "x", "state": "DRAFT", "requested_by": b["id"]})
    sid = cp_store.create_session(pb["id"], 99, f"plan {MARK}", {"goal": MARK}, b["id"], rid)
    A = f"/api/config-platform/projects/{pa['id']}"
    attempts = [("GET", f"/change-requests/{rid}"), ("POST", f"/change-requests/{rid}/propose"),
                ("POST", f"/change-requests/{rid}/approve-plan"), ("POST", f"/change-requests/{rid}/close/reject"),
                ("POST", f"/change-requests/{rid}/close/cancel"), ("POST", f"/change-requests/{rid}/prepare"),
                ("POST", f"/change-requests/{rid}/approve-execution"), ("POST", f"/change-requests/{rid}/execute"),
                ("POST", f"/change-requests/{rid}/reconcile"), ("POST", f"/change-requests/{rid}/verify"),
                ("POST", f"/change-requests/{rid}/tests/select"), ("POST", f"/change-requests/{rid}/tests/collect"),
                ("GET", f"/sessions/{sid}/events")]
    leaks = []
    async with _client() as c:
        for method, path in attempts:
            r = await c.request(method, A + path, headers=ha)
            if r.status_code not in DENIED:
                leaks.append((method, path, r.status_code))
            _clean(r)
        r = await c.get(f"/api/config-platform/projects/{pb['id']}/change-requests/{rid}", headers=ha)
        assert r.status_code in DENIED
    assert not leaks, leaks
    assert cp_store.get_change_request(pb["id"], rid)["state"] == "DRAFT"


async def test_privileged_demo_account_cannot_drive_another_projects_fusion_connection():
    """SEC-041: the demo accounts are privileged (require_privileged passes) but are
    project_admin by role; the five Setup connection routes skipped the project
    visibility check that create_connection already applies, so demo1 could
    approve/connect/disconnect demo2's Fusion connection, and the connection list
    showed every project's pod URL."""
    owner_b, _ = await _user("project_admin")
    pb = await create_project(owner_b["id"], "B", "Client B", ["HCM"])
    demo, hd = await _user("project_admin", email="demo1@infobeans.com")
    pd = await create_project(demo["id"], "Demo", "Client D", ["HCM"])
    _, hs = await _user("super_admin")
    prof = await _database.create_environment_profile(pb["id"], None, "B DEV", "dev", f"https://{MARK}.example.com",
                                                      "", "fscr-pkce:B DEV", "L4", "fscr", ["config_read"], owner_b["id"])
    cp_store.create_connection(prof["id"], pb["id"], "DEV", "B DEV", f"https://{MARK}.example.com", "", "cid", "", {},
                               owner_b["id"])
    own = await _database.create_environment_profile(pd["id"], None, "D DEV", "dev", "https://demo.example.com",
                                                     "", "fscr-pkce:D DEV", "L4", "fscr", ["config_read"], demo["id"])
    cp_store.create_connection(own["id"], pd["id"], "DEV", "D DEV", "https://demo.example.com", "", "cid", "", {},
                               demo["id"])
    B = f"/api/config-platform/projects/{pb['id']}/connections/{prof['id']}"
    async with _client() as c:
        for method, path, body in [("POST", "/approve", {"days": 30}), ("POST", "/connect", None),
                                   ("GET", "/status", None), ("POST", "/preflight", None),
                                   ("POST", "/disconnect", None)]:
            r = await (c.request(method, B + path, headers=hd, json=body) if body is not None
                       else c.request(method, B + path, headers=hd))
            assert r.status_code == 404, (path, r.status_code, r.text[:200])
        listed = (await c.get("/api/config-platform/connections", headers=hd)).json()["connections"]
        assert [x["project_id"] for x in listed] == [pd["id"]]
        assert MARK not in str(listed)
        # a super_admin still operates across projects (unchanged)
        everything = (await c.get("/api/config-platform/connections", headers=hs)).json()["connections"]
        assert {x["project_id"] for x in everything} == {pb["id"], pd["id"]}
    assert (await _database.get_environment_profile(pb["id"], prof["id"])).get("approval_owner_id") is None


# ── Automation Studio token routes, runners, healing, members, migration ─────

async def test_studio_agent_token_of_project_a_cannot_touch_project_b_runs(fixture_url):  # noqa: F811
    ownerB, hB, pB, baseB, envB = await _setup(fixture_url, runner="agent")
    ownerA, hA, pA, baseA, envA = await _setup(fixture_url, runner="agent")
    async with _client() as c:
        t = (await c.post(baseB + "/tests", headers=hB, json={"name": f"B test {MARK}", "definition": {"nodes": [
            {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}}]}})).json()
        run_b = (await c.post(baseB + f"/tests/{t['id']}/run", headers=hB, json={"environment_id": envB["id"]})).json()["run"]
        reg = await c.post(baseA + "/workers", headers=hA, json={"name": "A agent", "kind": "agent"})
        assert reg.status_code == 201, reg.text
        tok = {"Authorization": f"Bearer {reg.json()['token']}"}
        # A's agent is never handed B's queued run
        claim = (await c.post("/api/studio/agent/claim", headers=tok)).json()
        assert claim.get("run") is None
        _clean(await c.post("/api/studio/agent/heartbeat", headers=tok, json={"status": "IDLE"}))
        for path, kw in [(f"/api/studio/agent/runs/{run_b['id']}/check", {}),
                         (f"/api/studio/agent/runs/{run_b['id']}/steps",
                          {"json": {"steps": [{"seq": 1, "status": "PASSED", "action": "navigate"}]}}),
                         (f"/api/studio/agent/runs/{run_b['id']}/steps", {"json": {"steps": [{"status": "BLOCKED"}]}}),
                         (f"/api/studio/agent/runs/{run_b['id']}/evidence",
                          {"files": {"file": ("step-1.jpg", b"\xff\xd8 x", "image/jpeg")}}),
                         (f"/api/studio/agent/runs/{run_b['id']}/finish", {"json": {"status": "PASSED"}})]:
            r = await c.post(path, headers=tok, **kw)
            assert r.status_code == 404, (path, r.status_code, r.text[:200])
            _clean(r)
        # an agent token is not a portal session token, and a portal token is not an agent token
        assert (await c.get(baseB + "/tests", headers=tok)).status_code == 401
        assert (await c.get(baseA + "/tests", headers=tok)).status_code == 401
        assert (await c.post("/api/studio/agent/claim", headers=hA)).status_code == 401
    got = studio_store.get_run(pB["id"], run_b["id"])
    assert got["status"] == "QUEUED" and not studio_store.list_run_steps(pB["id"], run_b["id"])
    from core.automation_studio import service
    assert not service.evidence_dir(pB["id"], run_b["id"]).exists()


async def test_studio_recorder_token_is_bound_to_its_own_session(fixture_url):  # noqa: F811
    ownerB, hB, pB, baseB, envB = await _setup(fixture_url)
    ownerA, hA, pA, baseA, envA = await _setup(fixture_url)
    async with _client() as c:
        rec_b = (await c.post(baseB + "/recorder/sessions", headers=hB, json={"environment_id": envB["id"]})).json()
        rec_a = (await c.post(baseA + "/recorder/sessions", headers=hA, json={"environment_id": envA["id"]})).json()
        tok_a = {"Authorization": "Bearer " + (await c.post("/api/studio/recorder/claim",
                                                            json={"pairing_code": rec_a["pairing_code"]})).json()["token"]}
        state = (await c.get("/api/studio/recorder/session", headers=tok_a)).json()
        assert state["session_id"] == rec_a["id"]
        # A's recorder token reaches only A's session; it is not a portal token
        assert (await c.get(baseB + f"/recorder/sessions/{rec_b['id']}", headers=tok_a)).status_code == 401
        assert (await c.get(baseA + "/tests", headers=tok_a)).status_code == 401
        # and A (portal user) cannot read or finish B's recording by id
        for method, path in [("GET", f"/recorder/sessions/{rec_b['id']}"),
                             ("POST", f"/recorder/sessions/{rec_b['id']}/discard")]:
            assert (await c.request(method, baseA + path, headers=hA)).status_code in DENIED
    assert studio_store.get_recorder_session(pB["id"], rec_b["id"])["status"] == "WAITING_FOR_EXTENSION"


async def test_studio_runners_healing_members_and_migration_are_bound_to_their_project(fixture_url):  # noqa: F811
    ownerB, hB, pB, baseB, envB = await _setup(fixture_url)
    ownerA, hA, pA, baseA, envA = await _setup(fixture_url)
    stranger, _ = await _user("analyst")
    async with _client() as c:
        w = (await c.post(baseB + "/workers", headers=hB, json={"name": f"B agent {MARK}", "kind": "agent"})).json()["worker"]
        heal = studio_store.add_healing(pB["id"], {"node_id": "n1", "proposed": [{"strategy": "label", "value": MARK}]})
        flow = await _database.create_automation_flow(pB["id"], f"Legacy {MARK}", "AP", ownerB["id"])
        ver = await _database.insert_flow_version(flow["id"], pB["id"], 1, None, [{"action": "click", "target": MARK}],
                                                  [], [], [], {}, [], [], {}, "manual", ownerB["id"])
        attempts = [("POST", f"/workers/{w['id']}/health-check", None),
                    ("PUT", f"/workers/{w['id']}/environments", {"environment_ids": []}),
                    ("DELETE", f"/workers/{w['id']}", None),
                    ("POST", f"/healing/{heal['id']}/accept", None),
                    ("POST", f"/healing/{heal['id']}/reject", None),
                    ("POST", "/migration/preview", {"format": "flow_version", "id": ver["id"]}),
                    ("POST", "/migration/import", {"format": "flow_version", "id": ver["id"]})]
        leaks = []
        for method, path, body in attempts:
            r = await (c.request(method, baseA + path, headers=hA, json=body) if body is not None
                       else c.request(method, baseA + path, headers=hA))
            if r.status_code not in DENIED:
                leaks.append((method, path, r.status_code, r.text[:120]))
            _clean(r)
        assert not leaks, leaks
        # A's runner list never shows B's agent
        _clean(await c.get(baseA + "/workers", headers=hA))
        # A cannot grant itself (or anyone) access to B, nor revoke B's members
        r = await c.post(baseB + "/members", headers=hA, json={"email": ownerA["email"]})
        assert r.status_code in DENIED
        await add_project_member(pB["id"], stranger["id"], "analyst", ownerB["id"])
        assert (await c.delete(baseB + f"/members/{stranger['id']}", headers=hA)).status_code in DENIED
        assert await _database.is_project_member(pB["id"], stranger["id"])
        assert not await _database.is_project_member(pB["id"], ownerA["id"])
        # SEC-042: the owner cannot record a free-text membership role
        r = await c.post(baseB + "/members", headers=hB, json={"email": ownerA["email"], "role": "super_admin"})
        assert r.status_code == 422
        assert not await _database.is_project_member(pB["id"], ownerA["id"])
        # VAPT-014: only an account in the owner's organisation can be added, and the
        # answer is the same neutral 202 either way. Across organisations nothing is added...
        ok = await c.post(baseB + "/members", headers=hB, json={"email": ownerA["email"], "role": "viewer"})
        assert ok.status_code == 202 and "role" not in ok.json()
        assert not await _database.is_project_member(pB["id"], ownerA["id"])
        # ...and once both accounts are in one organisation the same call adds the member.
        org = await _database.ensure_organization(f"Org {MARK}")
        for u in (ownerA, ownerB):
            await create_user_with_role(u["email"], u["username"], "", u["role"], org_id=org, update_password=False)
        ok = await c.post(baseB + "/members", headers=hB, json={"email": ownerA["email"], "role": "viewer"})
        assert ok.status_code == 202
        gov = (await c.get(baseB + "/governance", headers=hB)).json()
        assert {m["user_id"] for m in gov["members"]} == {stranger["id"], ownerA["id"]}
        assert next(m for m in gov["members"] if m["user_id"] == ownerA["id"])["role"] == "viewer"
        assert all("account_role" not in m for m in gov["members"])
    assert studio_store.get_healing(pB["id"], heal["id"])["status"] == "PROPOSED"
    assert any(x["id"] == w["id"] for x in studio_store.list_workers(pB["id"]))


# ── VAPT-005: /api/test-chat/upload verifies the form's project_id ────────────

def _fake_extract(monkeypatch):
    async def fake_extract(parsed):          # no LLM
        return {"business_processes": [{"id": "BP1", "name": "Procure to Pay"}], "functional_requirements": []}
    monkeypatch.setattr(app_module, "_test_chat_extract_with_fallback", fake_extract)


_CSV = {"file": ("reqs.csv", b"Requirement,Detail\nR1,Pay invoices\n", "text/csv")}


async def test_vapt005_upload_with_foreign_project_id_is_refused(monkeypatch):
    _fake_extract(monkeypatch)
    (a, ha, pa), (b, hb, pb) = await _two_projects()
    async with _client() as c:
        r = await c.post("/api/test-chat/upload", headers=ha, data={"project_id": str(pb["id"])}, files=_CSV)
    assert r.status_code == 404, r.text
    assert not [s for s in await _database.get_chat_sessions(a["id"]) if s.get("project_id") == pb["id"]]


async def test_vapt005_upload_with_own_or_member_project_still_works(monkeypatch):
    _fake_extract(monkeypatch)
    (a, ha, pa), (b, hb, pb) = await _two_projects()
    member, hm = await _user("analyst")
    await add_project_member(pb["id"], member["id"], "analyst", b["id"])
    async with _client() as c:
        r_own = await c.post("/api/test-chat/upload", headers=ha, data={"project_id": str(pa["id"])}, files=_CSV)
        r_mem = await c.post("/api/test-chat/upload", headers=hm, data={"project_id": str(pb["id"])}, files=_CSV)
        r_none = await c.post("/api/test-chat/upload", headers=ha, files=_CSV)
    assert r_own.status_code == 200, r_own.text
    assert r_mem.status_code == 200, r_mem.text
    assert r_none.status_code == 200, r_none.text
    sess = {s["id"]: s for s in await _database.get_chat_sessions(member["id"])}
    assert sess[r_mem.json()["session_id"]]["project_id"] == pb["id"]


async def test_vapt005_upload_into_stored_session_after_revocation_is_refused(monkeypatch):
    _fake_extract(monkeypatch)
    owner, _ = await _user("project_admin")
    member, hm = await _user("analyst")
    p = await create_project(owner["id"], "P", "C", ["AP"])
    await add_project_member(p["id"], member["id"], "analyst", owner["id"])
    session = await _database.create_chat_session(member["id"], p["id"], "chat", session_type="test_gen")
    await remove_project_member(p["id"], member["id"], owner["id"])
    async with _client() as c:
        r = await c.post("/api/test-chat/upload", headers=hm, data={"session_id": str(session["id"])}, files=_CSV)
    assert r.status_code == 404, r.text


# ── recorded app.py gaps (hand-offs) ─────────────────────────────────────────

async def test_revoked_member_cannot_keep_using_a_project_chat_session(monkeypatch):
    """SEC-044 (fixed with VAPT-005): /message re-checks a stored session's project."""
    owner, _ = await _user("project_admin")
    member, hm = await _user("analyst")
    p = await create_project(owner["id"], "P", "C", ["AP"])
    await add_project_member(p["id"], member["id"], "analyst", owner["id"])
    session = await _database.create_chat_session(member["id"], p["id"], "chat", session_type="test_gen")
    await remove_project_member(p["id"], member["id"], owner["id"])

    def _stop(*a, **k):
        raise RuntimeError("reached project-scoped generation after revocation")
    monkeypatch.setattr(app_module, "_test_chat_resolve_provider", _stop)
    async with _client() as c:
        r = await c.post("/api/test-chat/message", headers=hm, json={"session_id": session["id"], "message": "more"})
    assert r.status_code == 404


# SEC-045 / PRE-006 fixed 2026-11-12 (_assert_job_project_access).
async def test_removed_member_loses_their_project_jobs_artifacts():
    owner, _ = await _user("project_admin")
    member, hm = await _user("analyst")
    p = await create_project(owner["id"], "P", "C", ["AP"])
    await add_project_member(p["id"], member["id"], "analyst", owner["id"])
    job_id = "job-" + uuid.uuid4().hex[:8]
    await _job_row(job_id, member["id"], p["id"])
    await remove_project_member(p["id"], member["id"], owner["id"])
    async with _client() as c:
        r = await c.get(f"/api/jobs/{job_id}/summary", headers=hm)
    assert r.status_code in DENIED


@pytest.mark.xfail(strict=True, reason="SEC-043 decision pending: privileged demo accounts (project_admin role) get "
                                       "visible_project_ids()=None, i.e. the platform-wide KB / KG / coverage views")
async def test_privileged_demo_account_is_scoped_to_its_own_projects():
    from core.scope_context import visible_project_ids
    owner_b, _ = await _user("project_admin")
    await create_project(owner_b["id"], "B", "Client B", ["AP"])
    demo, _ = await _user("project_admin", email="demo2@infobeans.com")
    pd = await create_project(demo["id"], "Demo", "Client D", ["AP"])
    assert await visible_project_ids(demo) == [str(pd["id"])]
