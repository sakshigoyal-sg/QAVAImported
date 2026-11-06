"""Automation Studio Phase 1: environment management, connection checks, the
Playwright runner's real health, and a basic end-to-end execution.

Everything runs against an isolated QAVA server (uvicorn, temp DB, temp evidence)
and local applications started by the test: the fixture app in
tests/fixtures/studio_app/ (NOT Oracle Fusion) and tiny HTTP servers for the
401/500 cases. Nothing touches data/portal.db, knowledge_base/ or any live system.

The runner tests start the real runner loop (worker.run_forever) in a thread: its
health comes from launching and closing a real Chromium. The single stubbed
self-test (test_runner_that_cannot_start_a_browser_takes_no_runs) stands in for a
broken runner machine and is labelled as such; it never produces a run result.
"""
import asyncio
import http.server
import socket
import threading
import time

import httpx
import pytest

from core.automation_studio import store, worker
from core.automation_studio.agent_cli import Agent
from core.database import create_project

from test_automation_studio_ui import HAVE_PW, _api, _user, fixture_url, qava  # noqa: F401

pytestmark = pytest.mark.anyio
needs_browser = pytest.mark.skipif(not HAVE_PW, reason="playwright not installed (pip install -r requirements-worker.txt)")
PASSWORD = "Fixture-Pass-1"     # the fixture app's synthetic test user (tests/fixtures/studio_app/login.html)


async def _project():
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Phase 1", "Client", ["AP"])
    return owner, token, proj, f"/api/studio/projects/{proj['id']}"


def _env_body(url, **kw):
    b = {"name": "Fixture DEV", "application_type": "oracle_fusion", "tier": "DEV", "base_url": url,
         "credential_username": "tester", "password": PASSWORD, "login_profile": {"start_path": "login.html"}}
    b.update(kw)
    return b


def _closed_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class _Status(http.server.BaseHTTPRequestHandler):
    """/secure answers 401, /broken answers 500."""

    def do_GET(self):
        code = 401 if self.path.startswith("/secure") else 500
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"no")

    def log_message(self, *a):
        pass


@pytest.fixture
def status_url():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Status)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _wait(fn, timeout=90, every=0.5):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(every)
    raise AssertionError("timed out waiting")


# ── 1-2. Register, retrieve, edit, activate/deactivate, delete with dependency checks ──

async def test_environment_lifecycle_and_dependency_checks(qava, fixture_url):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        made = {}
        for tier in ("DEV", "TEST", "UAT", "SANDBOX"):
            r = c.post(P + "/environments", json=_env_body(fixture_url, name=f"Fixture {tier}", tier=tier))
            assert r.status_code == 201, r.text
            made[tier] = r.json()
            # the password is stored encrypted and never returned
            assert PASSWORD not in r.text and "credential_secret_enc" not in r.text and "password" not in r.json()
            assert r.json()["has_password"] is True and r.json()["enabled"] is True
            assert r.json()["project_id"] == proj["id"]
        assert c.post(P + "/environments", json=_env_body(fixture_url, tier="QA")).status_code == 422
        env = made["DEV"]
        listed = c.get(P + "/environments").json()["environments"]
        assert {e["tier"] for e in listed} == {"DEV", "TEST", "UAT", "SANDBOX"} and PASSWORD not in str(listed)

        # retrieve and edit (keeping the stored password)
        got = c.get(P + f"/environments/{env['id']}").json()
        assert got["base_url"] == fixture_url and got["application_type"] == "oracle_fusion"
        edit = {k: got[k] for k in ("application_type", "tier", "base_url", "tenant", "auth_type", "login_profile",
                                    "credential_mode", "credential_username", "runner_provider")}
        edit.update(name="Fixture DEV (renamed)", allowed_hosts=["login.example-idp.test"])
        r = c.put(P + f"/environments/{env['id']}", json=edit)
        assert r.status_code == 200, r.text
        got = c.get(P + f"/environments/{env['id']}").json()
        assert got["name"] == "Fixture DEV (renamed)" and "login.example-idp.test" in got["allowed_hosts"]
        assert got["has_password"] is True, "an edit without a password must keep the stored one"
        assert store.environment_password(proj["id"], env["id"]) == PASSWORD

        # another project cannot see it
        _, token2, proj2, P2 = await _project()
        with _api(qava, token2) as c2:
            assert c2.get(P + f"/environments/{env['id']}").status_code == 404

        # deactivate: kept and listed, but no run or recording may use it
        comp = next(x for x in c.get(P + "/tests", params={"kind": "component"}).json()["tests"] if x["is_system"])
        t = c.post(P + "/tests", json={"name": "Open sign-in page", "definition": {"nodes": [
            {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
            {"id": "b", "type": "step", "action": "assert_visible", "target": {"candidates": [{"strategy": "label", "value": "User ID"}]}}]}}).json()
        r = c.put(P + f"/environments/{env['id']}/state", json={"enabled": False})
        assert r.status_code == 200 and r.json()["enabled"] is False
        assert any(e["id"] == env["id"] and e["enabled"] is False for e in c.get(P + "/environments").json()["environments"])
        r = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]})
        assert r.status_code == 422 and "deactivated" in r.text, r.text
        r = c.post(P + "/recorder/sessions", json={"environment_id": env["id"], "name": "x"})
        assert r.status_code == 422 and "deactivated" in r.text
        assert c.post(P + f"/environments/{env['id']}/sign-in-check").status_code == 422

        # a run queued before deactivation is BLOCKED when a runner picks it up
        assert c.put(P + f"/environments/{env['id']}/state", json={"enabled": True}).json()["enabled"] is True
        queued = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
        c.put(P + f"/environments/{env['id']}/state", json={"enabled": False})
        assert await asyncio.to_thread(worker.work_once, "pytest-worker") == "BLOCKED"
        assert "deactivated" in store.get_run(proj["id"], queued["id"])["verdict_reason"]
        c.put(P + f"/environments/{env['id']}/state", json={"enabled": True})

        # removal is refused while something still uses it, and says what
        run = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
        suite = c.post(P + "/suites", json={"name": "Smoke", "members": [{"test_id": t["id"], "order": 1}],
                                            "environment_id": env["id"]}).json()
        r = c.delete(P + f"/environments/{env['id']}")
        assert r.status_code == 409, r.text
        assert f"#{run['id']}" in r.json()["detail"] and "Smoke" in r.json()["detail"]
        assert r.json()["dependencies"]["active_runs"][0]["id"] == run["id"]
        deps = c.get(P + f"/environments/{env['id']}/dependencies").json()
        assert deps["blocking"] and deps["dependencies"]["suites"][0]["id"] == suite["id"]
        assert c.post(P + f"/runs/{run['id']}/cancel").status_code == 200
        assert c.delete(P + f"/suites/{suite['id']}").status_code == 200
        r = c.delete(P + f"/environments/{env['id']}")
        assert r.status_code == 200 and r.json() == {"removed": True}
        assert c.get(P + f"/environments/{env['id']}").status_code == 404
        # history is kept; the password is erased
        assert store.get_run(proj["id"], queued["id"]) is not None
        assert store.environment_password(proj["id"], env["id"]) == ""


# ── 3-4. Connection checks: reachable, unreachable, and sign-in kept apart ──

async def test_connection_check_separates_connection_from_sign_in(qava, fixture_url, status_url):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        def check(url, **kw):
            e = c.post(P + "/environments", json=_env_body(url, name=f"E{time.time()}", **kw)).json()
            r = c.post(P + f"/environments/{e['id']}/check")
            assert r.status_code == 200, r.text
            return e, r.json()

        _, ok = check(fixture_url)
        assert ok["status"] == "REACHABLE" and ok["check"]["category"] == "ok" and ok["check"]["http_status"] == 200
        _, form = check(fixture_url + "/login.html")
        assert form["status"] == "REACHABLE" and form["check"]["sign_in"] == "form"

        _, refused = check(f"http://127.0.0.1:{_closed_port()}")
        assert refused["status"] == "UNREACHABLE" and refused["check"]["category"] == "connection"
        assert refused["check"]["reason"] == "REFUSED" and "refused" in refused["check"]["message"]

        _, dns = check("https://qava-phase1-unresolvable.invalid")
        assert dns["status"] == "UNREACHABLE" and dns["check"]["reason"] == "DNS", dns

        _, auth = check(status_url + "/secure")
        assert auth["status"] == "REACHABLE" and auth["check"]["sign_in"] == "required" and auth["check"]["http_status"] == 401
        _, broken = check(status_url + "/broken")
        assert broken["status"] == "UNREACHABLE" and broken["check"]["reason"] == "SERVER_ERROR"

        # the result is stored on the environment for the Environments page
        e, _ = check(f"http://127.0.0.1:{_closed_port()}")
        stored = c.get(P + f"/environments/{e['id']}").json()
        assert stored["status"] == "UNREACHABLE" and stored["last_check"]["reason"] == "REFUSED"


# ── 5-10. Runner online with a real browser, then a real end-to-end run ──

@needs_browser
async def test_runner_health_and_end_to_end_execution_with_evidence(qava, fixture_url):
    owner, token, proj, P = await _project()
    stop = threading.Event()
    th = threading.Thread(target=worker.run_forever, args=("phase1", 1, 0.5, stop), daemon=True)
    th.start()
    try:
        with _api(qava, token) as c:
            # 5-6. the runner is ONLINE only after its own browser self-test passed
            def online():
                ws = [w for w in c.get(P + "/workers").json()["workers"] if w["name"].startswith("phase1@")]
                return ws[0] if ws and ws[0]["state"] == "ONLINE" else None
            w = _wait(online, timeout=120)
            assert w["health"]["ok"] is True and w["health"]["browser"] == "chromium" and w["health"]["version"]
            assert w["health"]["launch_ms"] > 0 and "chromium" in w["capabilities"]["browsers"]
            assert c.get(P + "/pulse").json()["runners_online"] >= 1

            # 7. launch and close a browser on request: the runner itself reports a new result
            first = w["health"]["checked_at"]
            r = c.post(P + f"/workers/{w['id']}/health-check")
            assert r.status_code == 200, r.text
            w2 = _wait(lambda: next((x for x in c.get(P + "/workers").json()["workers"] if x["id"] == w["id"]
                                     and (x["health"] or {}).get("checked_at", 0) > first), None), timeout=120)
            assert w2["health"]["ok"] is True and w2["health_check_pending"] is False

            # 8. register a DEV environment, check it, and run a basic test on it
            env = c.post(P + "/environments", json=_env_body(fixture_url)).json()
            assert c.post(P + f"/environments/{env['id']}/check").json()["status"] == "REACHABLE"
            comp = next(x for x in c.get(P + "/tests", params={"kind": "component"}).json()["tests"] if x["is_system"])
            lit = lambda v: {"kind": "literal", "value": v}
            loc = lambda s, v: {"candidates": [{"strategy": s, "value": v}]}
            nodes = [
                {"id": "si", "type": "component", "component_id": comp["id"], "inputs": {"start_path": lit("invoice.html")}},
                {"id": "n1", "type": "step", "action": "navigate", "value": lit("invoice.html")},
                {"id": "w1", "type": "step", "action": "wait_visible", "target": loc("label", "Amount")},
                {"id": "f1", "type": "step", "action": "fill", "target": loc("label", "Supplier"), "value": lit("Acme Corporation")},
                {"id": "f2", "type": "step", "action": "fill", "target": loc("label", "Amount"), "value": lit("250")},
                {"id": "s1", "type": "step", "action": "select", "target": loc("label", "Business Unit"), "value": lit("US1 Business Unit")},
                {"id": "c1", "type": "step", "action": "click", "target": loc("role", "button:Submit"), "mutating": True},
                {"id": "v1", "type": "step", "action": "assert_visible", "target": loc("role", "dialog:Confirmation")},
                {"id": "v2", "type": "step", "action": "assert_text", "target": loc("test_id", "invoice-status"),
                 "value": lit("Validated"), "match": "equals"},
                {"id": "sh", "type": "step", "action": "screenshot"},
            ]
            t = c.post(P + "/tests", json={"name": "Create and validate invoice (Phase 1)", "definition": {"nodes": nodes}})
            assert t.status_code == 201, t.text
            t = t.json()
            assert not t.get("errors"), t.get("errors")
            run = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
            assert run["status"] == "QUEUED"

            # the runner claims it (BUSY while it runs), then finishes it
            def finished():
                d = c.get(P + f"/runs/{run['id']}").json()
                return d if d["status"] in ("PASSED", "FAILED", "NOT_VERIFIED", "BLOCKED", "CANCELLED") else None
            d = _wait(finished, timeout=240)
            assert d["status"] == "PASSED", {"reason": d["verdict_reason"], "steps": [(s["node_id"], s["status"], s["message"][:150]) for s in d["steps"]]}
            assert d["worker_id"].startswith("phase1@")

            # 9. step-level results and evidence
            by_node = {s["node_id"]: s for s in d["steps"] if s.get("node_id")}
            for nid in ("n1", "w1", "f1", "f2", "s1", "c1", "v1", "v2", "sh"):
                assert by_node[nid]["status"] == "PASSED", (nid, by_node[nid])
            assert by_node["v2"]["actual"] == "Validated" and by_node["v2"]["is_assertion"] is True
            assert d["summary"]["assertions_passed"] >= 2 and d["summary"]["fixture_environment"] is True
            shots = [s["screenshot"] for s in d["steps"] if s.get("screenshot")]
            assert shots, "no screenshot evidence was stored"
            img = c.get(P + f"/runs/{run['id']}/evidence/{shots[-1]}")
            assert img.status_code == 200 and img.content[:2] == b"\xff\xd8"           # a real JPEG
            assert PASSWORD not in str(d), "a credential appeared in the run record or logs"

            # 10. Execution Centre shows the real result
            listed = c.get(P + "/runs").json()
            row = next(x for x in listed["runs"] if x["id"] == run["id"])
            assert row["status"] == "PASSED" and row["environment_name"] == "Fixture DEV" and row["is_fixture_environment"]
            assert row["summary"]["counts"]["PASSED"] >= 9
            assert c.get(P + f"/runs/{run['id']}/report.html").status_code == 200

            # a deliberately wrong expectation FAILS on that step and the rest are NOT_RUN
            bad = [dict(n) for n in nodes]
            bad[8] = dict(bad[8], value=lit("Draft"))
            t2 = c.post(P + "/tests", json={"name": "Wrong expectation", "definition": {"nodes": bad}}).json()
            run2 = c.post(P + f"/tests/{t2['id']}/run", json={"environment_id": env["id"]}).json()["run"]
            run = run2
            d2 = _wait(finished, timeout=240)
            assert d2["status"] == "FAILED"
            s2 = {s["node_id"]: s for s in d2["steps"] if s.get("node_id")}
            assert s2["v2"]["status"] == "FAILED" and s2["v2"]["actual"] == "Validated"
            assert s2["sh"]["status"] == "NOT_RUN"
            assert d2["rca"]["category"] == "CHECK_MISMATCH"
    finally:
        stop.set()
        th.join(30)
    # the runner reports itself offline once it stops
    with _api(qava, token) as c:
        w = next(x for x in c.get(P + "/workers").json()["workers"] if x["name"].startswith("phase1@"))
        assert w["state"] == "OFFLINE"


@needs_browser
async def test_unreachable_environment_blocks_the_run_as_a_connection_problem(qava, fixture_url):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        env = c.post(P + "/environments", json=_env_body(f"http://127.0.0.1:{_closed_port()}")).json()
        run = c.post(P + f"/environments/{env['id']}/sign-in-check").json()["run"]
    assert await asyncio.to_thread(worker.work_once, "pytest-worker") == "BLOCKED"
    with _api(qava, token) as c:
        d = c.get(P + f"/runs/{run['id']}").json()
    assert "Connection problem" in d["verdict_reason"] and "ERR_CONNECTION_REFUSED" in d["verdict_reason"], d["verdict_reason"]
    assert d["rca"]["category"] == "CONNECTION", d["rca"]
    assert all(s["status"] != "PASSED" for s in d["steps"])


# ── a runner that cannot start a browser reports ERROR and takes nothing ──

async def test_runner_that_cannot_start_a_browser_takes_no_runs(qava, fixture_url):
    owner, token, proj, P = await _project()
    # Stand-in for a runner machine whose browser is missing; it never executes anything.
    health = {"ok": False}
    stub = lambda: ({"ok": False, "browser": "chromium", "error": "chromium is not installed on this runner",
                     "installed": {"chromium": False}, "launch_ms": 3, "checked_at": time.time()}
                    if not health["ok"] else
                    {"ok": True, "browser": "chromium", "version": "stub", "installed": {"chromium": True},
                     "launch_ms": 3, "checked_at": time.time()})
    stop = threading.Event()
    th = threading.Thread(target=worker.run_forever, args=("broken", 1, 0.3, stop), kwargs={"self_test": stub}, daemon=True)
    th.start()
    try:
        with _api(qava, token) as c:
            env = c.post(P + "/environments", json=_env_body(fixture_url)).json()
            t = c.post(P + "/tests", json={"name": "t", "definition": {"nodes": [
                {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
                {"id": "b", "type": "step", "action": "assert_visible", "target": {"candidates": [{"strategy": "label", "value": "User ID"}]}}]}}).json()
            run = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
            w = _wait(lambda: next((x for x in c.get(P + "/workers").json()["workers"]
                                    if x["name"].startswith("broken@") and x["state"] == "ERROR"), None), timeout=30)
            assert w["online"] is False and "not installed" in w["health"]["error"]
            pulse = c.get(P + "/pulse").json()
            assert pulse["runners_online"] == 0 and pulse["runners_error"][0]["error"].startswith("chromium is not installed")
            att = c.get(P + "/overview").json()["attention"]
            assert any(a["kind"] == "runner_error" for a in att)
            time.sleep(2)
            assert c.get(P + f"/runs/{run['id']}").json()["status"] == "QUEUED", "a runner in ERROR must not claim runs"
            # cancel it, then fix the machine and ask for a check: the runner recovers by itself
            c.post(P + f"/runs/{run['id']}/cancel")
            health["ok"] = True
            assert c.post(P + f"/workers/{w['id']}/health-check").status_code == 200
            w = _wait(lambda: next((x for x in c.get(P + "/workers").json()["workers"]
                                    if x["id"] == w["id"] and x["state"] == "ONLINE"), None), timeout=30)
            assert w["health"]["ok"] is True
    finally:
        stop.set()
        th.join(10)
    with _api(qava, token) as c:
        w = next(x for x in c.get(P + "/workers").json()["workers"] if x["name"].startswith("broken@"))
        assert w["state"] == "OFFLINE"
        assert c.post(P + f"/workers/{w['id']}/health-check").status_code == 409


async def test_customer_agent_reports_its_browser_health_and_is_gated_by_it(qava, fixture_url, tmp_path):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        env = c.post(P + "/environments", json=_env_body(fixture_url, runner_provider="agent", credential_mode="agent_local",
                                                         password="")).json()
        reg = c.post(P + "/workers", json={"name": "acme-agent", "environment_ids": [env["id"]]}).json()
        t = c.post(P + "/tests", json={"name": "t", "definition": {"nodes": [
            {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
            {"id": "b", "type": "step", "action": "assert_visible", "target": {"candidates": [{"strategy": "label", "value": "User ID"}]}}]}}).json()
        run = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
    # Stand-in self-test for an agent machine without a browser (never executes anything).
    agent = Agent(qava, reg["token"], work_dir=str(tmp_path), env={"QAVA_AGENT_ALLOW_HTTP": "true"},
                  self_test=lambda: {"ok": False, "browser": "chromium", "error": "chromium is not installed on this runner",
                                     "checked_at": time.time(), "installed": {"chromium": False}})
    agent.ensure_health()
    agent.heartbeat(agent._status())
    with _api(qava, token) as c:
        w = next(x for x in c.get(P + "/workers").json()["workers"] if x["id"] == reg["worker"]["id"])
        assert w["state"] == "ERROR" and w["health"]["ok"] is False
    # even if it asked, QAVA gives an agent with a failed self-test no work
    r = httpx.post(qava + "/api/studio/agent/claim", headers={"Authorization": f"Bearer {reg['token']}"})
    assert r.json() == {"run": None, "health_check_failed": True}
    assert store.get_run(proj["id"], run["id"])["status"] == "QUEUED"
    # an admin asks for a re-check; the agent sees the request on its next heartbeat
    with _api(qava, token) as c:
        assert c.post(P + f"/workers/{reg['worker']['id']}/health-check").status_code == 200
    assert agent.heartbeat(agent._status())["health_check_requested"] is True
