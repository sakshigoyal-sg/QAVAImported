"""Customer-hosted execution agent (core/automation_studio/agent_cli.py).

Everything runs against an isolated QAVA server (uvicorn, temp DB) and the local
fixture application (tests/fixtures/studio_app/, NOT Oracle Fusion and NOT a
customer deployment): the agent talks to QAVA only over HTTP, exactly as it would
from a customer network.
"""
import asyncio
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

import core.database as _database
from core.automation_studio import store, worker
from core.automation_studio.agent_cli import Agent, AgentConfigError
from core.automation_studio.engine import StepOutcome
from core.database import add_project_member, create_project, remove_project_member

from test_automation_studio_ui import HAVE_PW, _api, _user, fixture_url, qava  # noqa: F401

pytestmark = pytest.mark.anyio
ROOT = Path(__file__).resolve().parent.parent
needs_browser = pytest.mark.skipif(not HAVE_PW, reason="playwright not installed")
LOOP = {"QAVA_AGENT_ALLOW_HTTP": "true"}


def _sign_in_component(c, P):
    return next(x for x in c.get(P + "/tests", params={"kind": "component"}).json()["tests"] if x["is_system"])


async def _project_with_agent_env(qava, fixture_url, *, credential_mode="agent_local", password=""):
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Agent P", "Client", ["AP"])
    P = f"/api/studio/projects/{proj['id']}"
    with _api(qava, token) as c:
        env = c.post(P + "/environments", json={"name": "Customer TEST (fixture)", "base_url": fixture_url, "tier": "TEST",
                                                "application_type": "oracle_fusion",
                                                "runner_provider": "agent", "credential_mode": credential_mode,
                                                "credential_username": "tester", "password": password,
                                                "login_profile": {"start_path": "login.html"}}).json()
        assert env["runner_provider"] == "agent", env
    return owner, token, proj, P, env


class FakeDriver:
    """Scripted browser stand-in; on_step(node_id) runs before a step is performed."""

    def __init__(self, on_step=None):
        self.performed, self.on_step = [], on_step

    def perform(self, step, allow_retry):
        if self.on_step:
            self.on_step(step.node_id)
        self.performed.append(step.node_id)
        return StepOutcome(ok=True, message="ok", actual=step.expected or "")

    def condition(self, kind, candidates, frame_path):
        return True

    def screenshot(self, label):
        return ""

    def close(self):
        pass


THREE = {"nodes": [{"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
                   {"id": "b", "type": "step", "action": "assert_visible", "target": {"candidates": [{"strategy": "label", "value": "User ID"}]}},
                   {"id": "c", "type": "step", "action": "assert_visible", "target": {"candidates": [{"strategy": "label", "value": "Password"}]}}]}


# ── real browser, credentials stay on the agent ──────────────────────────────

@needs_browser
async def test_agent_executes_with_credentials_that_never_leave_it(qava, fixture_url, tmp_path):
    owner, token, proj, P, env = await _project_with_agent_env(qava, fixture_url)
    assert env["credential_mode"] == "agent_local" and env["has_password"] is False
    with _api(qava, token) as c:
        reg = c.post(P + "/workers", json={"name": "acme-dc1", "environment_ids": [env["id"]]}).json()
        comp = _sign_in_component(c, P)
        t = c.post(P + "/tests", json={"name": "Sign in on the agent", "definition": {"nodes": [
            {"id": "si", "type": "component", "component_id": comp["id"], "inputs": {}},
            {"id": "w", "type": "step", "action": "assert_visible", "target": {"candidates": [{"strategy": "text", "value": "Welcome, tester"}]}},
            {"id": "s", "type": "step", "action": "screenshot"}]}}).json()
        run = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
    # QAVA's own runners never take a customer-agent run
    assert await asyncio.to_thread(worker.work_once, "qava-runner") is None
    agent = Agent(qava, reg["token"], name="acme-dc1", work_dir=str(tmp_path),
                  env=dict(LOOP, **{f"QAVA_ENV_PASSWORD_{env['id']}": "Fixture-Pass-1"}))
    # the agent's start-up (run_forever / --once): a real browser self-test first
    health = await asyncio.to_thread(agent.ensure_health)
    assert health["ok"] is True and health["browser"] == "chromium", health
    hello = await asyncio.to_thread(agent.heartbeat, agent._status())
    assert [e["id"] for e in hello["environments"]] == [env["id"]]
    status = await asyncio.to_thread(agent.run_once)
    assert status == "PASSED", [(s["path"], s["status"], s["message"]) for s in store.list_run_steps(proj["id"], run["id"])]
    with _api(qava, token) as c:
        d = c.get(P + f"/runs/{run['id']}").json()
        assert d["status"] == "PASSED" and d["summary"]["runner"] == "customer_agent" and d["summary"]["agent"] == "acme-dc1"
        assert d["worker_id"].startswith("agent:")
        signed = next(s for s in d["steps"] if s["action"] == "sign_in")
        assert signed["status"] == "PASSED" and "tester" in signed["message"]
        shot = next(s["screenshot"] for s in d["steps"] if s["screenshot"])
        img = c.get(P + f"/runs/{run['id']}/evidence/{shot}")
        assert img.status_code == 200 and img.content[:2] == b"\xff\xd8"           # a real JPEG from the agent
        logs = " ".join(l["message"] for l in d["logs"])
        assert "acme-dc1" in logs and "FIXTURE" in logs
        w = next(x for x in c.get(P + "/workers").json()["workers"] if x["name"] == "acme-dc1")
        assert w["online"] and w["capabilities"]["reported"]["version"] == "1.0.0"
        assert w["state"] in ("ONLINE", "BUSY") and w["health"]["ok"] is True
        assert w["capabilities"]["environment_ids"] == [env["id"]]
        # the claim payload of an agent_local environment carries no password or secret
        run2 = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
    raw = httpx.post(qava + "/api/studio/agent/claim", headers={"Authorization": f"Bearer {reg['token']}"}).json()["run"]
    assert raw["id"] == run2["id"] and "password" not in raw["environment"] and "secrets" not in raw
    assert b"Fixture-Pass-1" not in Path(_database.DB_PATH).read_bytes()
    assert not list(Path(tmp_path, "qava-agent").glob("run-*"))                   # local evidence cleaned up


# ── stop safely: cancellation and access revoked mid-run ─────────────────────

async def test_cancel_and_revocation_stop_the_agent_at_the_next_step(qava, fixture_url, tmp_path):
    owner, token, proj, P, env = await _project_with_agent_env(qava, fixture_url, credential_mode="stored", password="x")
    member, mtoken = await _user("analyst")
    await add_project_member(proj["id"], member["id"], "analyst", owner["id"])
    with _api(qava, token) as c:
        reg = c.post(P + "/workers", json={"name": "dc2"}).json()
        t = c.post(P + "/tests", json={"name": "Three steps", "definition": THREE}).json()
    # 1) cancellation requested in QAVA while step b runs
    with _api(qava, token) as c:
        r1 = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]

    def cancel_on_b(nid):
        if nid == "b":
            httpx.post(qava + P + f"/runs/{r1['id']}/cancel", headers={"Authorization": f"Bearer {token}"})
            time.sleep(2.1)            # let the per-step check run again before c
    d1 = FakeDriver(cancel_on_b)
    a = Agent(qava, reg["token"], work_dir=str(tmp_path), env=LOOP, driver_factory=lambda **kw: d1)
    assert await asyncio.to_thread(a.run_once) == "CANCELLED"
    assert "c" not in d1.performed
    rows = {s["node_id"]: s["status"] for s in store.list_run_steps(proj["id"], r1["id"])}
    assert rows["b"] == "PASSED" and rows["c"] in ("CANCELLED", "NOT_RUN")
    # 2) the member who started the run loses access while step b runs
    with _api(qava, mtoken) as c:
        r2 = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]

    def revoke_on_b(nid):
        if nid == "b":
            th = threading.Thread(target=lambda: asyncio.run(remove_project_member(proj["id"], member["id"], owner["id"])))
            th.start(); th.join()
            time.sleep(2.1)
    d2 = FakeDriver(revoke_on_b)
    a2 = Agent(qava, reg["token"], work_dir=str(tmp_path), env=LOOP, driver_factory=lambda **kw: d2)
    assert await asyncio.to_thread(a2.run_once) == "BLOCKED"
    assert "c" not in d2.performed                                                  # no further read or action
    run = store.get_run(proj["id"], r2["id"])
    assert run["status"] == "BLOCKED" and "no longer has access" in run["verdict_reason"]
    rows = {s["node_id"]: s["status"] for s in store.list_run_steps(proj["id"], r2["id"])}
    assert rows.get("b") == "PASSED", rows                       # began while access was valid: its result is kept
    assert rows.get("c") in ("NOT_RUN", "BLOCKED"), rows         # never run, and still visible as such


# ── isolation and authentication ─────────────────────────────────────────────

async def test_agents_are_isolated_by_project_and_environment(qava, fixture_url, tmp_path):
    ownerA, tokA, pA, PA, envA = await _project_with_agent_env(qava, fixture_url, credential_mode="stored", password="x")
    ownerB, tokB, pB, PB, envB = await _project_with_agent_env(qava, fixture_url, credential_mode="stored", password="x")
    with _api(qava, tokA) as c:
        envA2 = c.post(PA + "/environments", json={"name": "Second", "base_url": fixture_url, "tier": "DEV",
                                                   "runner_provider": "agent"}).json()
        agA = c.post(PA + "/workers", json={"name": "a-only-env1", "environment_ids": [envA["id"]]}).json()
        assert c.post(PA + "/workers", json={"name": "x", "environment_ids": [envB["id"]]}).status_code == 422   # B's env
        tA = c.post(PA + "/tests", json={"name": "A", "definition": THREE}).json()
        runA2 = c.post(PA + f"/tests/{tA['id']}/run", json={"environment_id": envA2["id"]}).json()["run"]
    with _api(qava, tokB) as c:
        agB = c.post(PB + "/workers", json={"name": "b"}).json()
        tB = c.post(PB + "/tests", json={"name": "B", "definition": THREE}).json()
        runB = c.post(PB + f"/tests/{tB['id']}/run", json={"environment_id": envB["id"]}).json()["run"]
    hA = {"Authorization": f"Bearer {agA['token']}"}
    # agent A sees neither project B's run nor the project-A run on an environment it is not assigned to
    assert httpx.post(qava + "/api/studio/agent/claim", headers=hA).json() == {"run": None}
    for path in ("check", "steps", "finish"):
        r = httpx.post(qava + f"/api/studio/agent/runs/{runB['id']}/{path}", headers=hA, json={"status": "PASSED", "steps": []})
        assert r.status_code == 404, (path, r.status_code)
    up = httpx.post(qava + f"/api/studio/agent/runs/{runB['id']}/evidence", headers=hA, files={"file": ("x.jpg", b"\xff\xd8x", "image/jpeg")})
    assert up.status_code == 404
    # assigning the second environment lets it claim that run
    with _api(qava, tokA) as c:
        assert c.put(PA + f"/workers/{agA['worker']['id']}/environments", json={"environment_ids": [envA["id"], envA2["id"]]}).status_code == 200
        # a member who can only author cannot reassign runners
    claim = httpx.post(qava + "/api/studio/agent/claim", headers=hA).json()["run"]
    assert claim["id"] == runA2["id"]
    # agent B still gets only its own project's run
    assert httpx.post(qava + "/api/studio/agent/claim", headers={"Authorization": f"Bearer {agB['token']}"}).json()["run"]["id"] == runB["id"]
    # revoked and unknown tokens are refused everywhere
    with _api(qava, tokA) as c:
        c.delete(PA + f"/workers/{agA['worker']['id']}")
    for path in ("/api/studio/agent/heartbeat", "/api/studio/agent/claim", f"/api/studio/agent/runs/{runA2['id']}/check"):
        assert httpx.post(qava + path, headers=hA, json={}).status_code == 401, path
    assert httpx.post(qava + "/api/studio/agent/claim", headers={"Authorization": "Bearer qwa_forged"}).status_code == 401
    assert httpx.post(qava + "/api/studio/agent/claim").status_code == 401
    # client-side refusals
    with pytest.raises(AgentConfigError):
        Agent("http://qava.example.com", "qwa_x", env=LOOP)              # plain http to a real host
    with pytest.raises(AgentConfigError):
        Agent(qava, "qwa_x", env={})                                     # loopback http without the opt-in
    with pytest.raises(AgentConfigError):
        Agent(qava, "not-an-agent-token", env=LOOP)


async def test_agent_cannot_report_a_pass_it_did_not_earn_and_lost_lease_is_blocked(qava, fixture_url):
    owner, token, proj, P, env = await _project_with_agent_env(qava, fixture_url, credential_mode="stored", password="x")
    with _api(qava, token) as c:
        reg = c.post(P + "/workers", json={"name": "dc3"}).json()
        t = c.post(P + "/tests", json={"name": "T", "definition": THREE}).json()
        r1 = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
        r2 = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
    h = {"Authorization": f"Bearer {reg['token']}"}
    assert httpx.post(qava + "/api/studio/agent/claim", headers=h).json()["run"]["id"] == r1["id"]
    httpx.post(qava + f"/api/studio/agent/runs/{r1['id']}/steps", headers=h, json={"steps": [
        {"seq": 1, "node_id": "a", "path": "1", "action": "navigate", "status": "PASSED"},
        {"seq": 2, "node_id": "b", "path": "2", "action": "assert_visible", "status": "PASSED", "is_assertion": True},
        {"seq": 3, "node_id": "c", "path": "3", "action": "assert_visible", "status": "NOT_RUN", "is_assertion": True}]})
    assert httpx.post(qava + f"/api/studio/agent/runs/{r1['id']}/finish", headers=h, json={"status": "PASSED"}).json()["status"] == "BLOCKED"
    bad = httpx.post(qava + f"/api/studio/agent/runs/{r1['id']}/steps", headers=h, json={"steps": [{"status": "WHATEVER"}]})
    assert bad.status_code in (409, 422)
    # an agent that goes silent: the lease expires and the run is BLOCKED, never handed out again
    assert httpx.post(qava + "/api/studio/agent/claim", headers=h).json()["run"]["id"] == r2["id"]
    with store._conn() as conn:
        conn.execute("UPDATE studio_runs SET lease_expires_at=? WHERE id=?", (time.time() - 1, r2["id"]))
    assert httpx.post(qava + "/api/studio/agent/claim", headers=h).json() == {"run": None}
    run = store.get_run(proj["id"], r2["id"])
    assert run["status"] == "BLOCKED" and "not re-run" in run["verdict_reason"]
    assert httpx.post(qava + f"/api/studio/agent/runs/{r2['id']}/check", headers=h).status_code == 409


def test_agent_package_runs_without_the_qava_server_code(tmp_path):
    """The Docker image ships only these files; prove they import on their own
    (no core.database, FastAPI, app.py or customer data needed)."""
    import shlex

    # Stage the actual COPY inputs so adding a missing dependency to the test
    # fixture alone cannot hide a packaging regression.
    docker = (ROOT / "Dockerfile.agent").read_text().replace("\\\n", " ")
    copied = set()
    for line in docker.splitlines():
        if not line.startswith("COPY "):
            continue
        *sources, destination = shlex.split(line)[1:]
        for source in sources:
            target = tmp_path / destination
            if destination == "." or destination.endswith("/"):
                target /= Path(source).name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / source, target)
            copied.add(target.relative_to(tmp_path).as_posix())

    assert "requirements-worker.txt" in copied
    assert "core/automation_studio/agent_cli.py" in copied
    assert all(path in {"requirements-worker.txt", "core/__init__.py"} or
               path.startswith("core/automation_studio/") for path in copied)
    for forbidden in ("routes.py", "store.py", "worker.py"):
        assert "core/automation_studio/" + forbidden not in copied

    code = """
import runpy
import sys

sys.path.insert(0, sys.argv[1])
sys.argv = ['agent_cli', '--help']
try:
    runpy.run_module('core.automation_studio.agent_cli', run_name='__main__')
except SystemExit as exc:
    assert exc.code == 0
else:
    raise AssertionError('CLI failed to exit after --help')
for name in ('core.database', 'fastapi', 'app', 'core.automation_studio.store'):
    assert name not in sys.modules, name
print('ok')
"""
    out = subprocess.run([sys.executable, "-I", "-c", code, str(tmp_path)], capture_output=True, text=True,
                         timeout=30, cwd=tmp_path)
    assert out.returncode == 0 and out.stdout.rstrip().endswith("ok"), out.stderr
