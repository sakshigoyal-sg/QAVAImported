"""Automation Studio: project isolation and post-revocation access.

1. Another project's resource ids, used under your own project, never resolve:
   every id-addressed route answers 404, and cross-project references inside a
   test definition, suite, discovery request, impact request or run never reach
   the other project's objects, components, data, sources or secrets. Discovery
   sources are what the AI discovery path sends to the model, so this is also
   the guard against one project's documents entering another's prompt.
2. After a member is removed, every sensitive read and write is refused,
   including evidence downloads, run reports, secrets, recordings and runs.
Isolated temp DB, ASGI client, no browser.
"""
import pytest

from core.automation_studio import service, store
from core.database import add_project_member, remove_project_member
from test_automation_studio_e2e import _client, _isolated, _setup, _user, fixture_url  # noqa: F401

pytestmark = pytest.mark.anyio


async def _populate(c, base, h, env):
    o = (await c.post(base + "/objects", headers=h, json={"name": "Secret field", "candidates": [{"strategy": "label", "value": "X"}]})).json()
    comp = (await c.post(base + "/tests", headers=h, json={"name": "Comp", "kind": "component"})).json()
    ds = (await c.post(base + "/datasets", headers=h, json={"name": "B data", "columns": ["a"], "rows": [{"a": "confidential-row"}]})).json()
    await c.put(base + "/secrets", headers=h, json={"name": "b_secret", "value": "b-secret-value-123"})
    t = (await c.post(base + "/tests", headers=h, json={"name": "B test", "definition": {"nodes": [
        {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
        {"id": "b", "type": "step", "action": "assert_visible", "target": {"object_id": o["id"]}}]}})).json()
    suite = (await c.post(base + "/suites", headers=h, json={"name": "B suite", "members": [{"test_id": t["id"]}], "environment_id": env["id"]})).json()
    run = (await c.post(base + f"/tests/{t['id']}/run", headers=h, json={"environment_id": env["id"]})).json()["run"]
    src = (await c.post(base + "/sources", headers=h, data={"title": "B confidential FDD", "kind": "FDD",
                                                            "text": "1. Clerk approves the confidential B invoice\n2. Verify the status is Approved"})).json()
    procs = (await c.post(base + "/discovery/run", headers=h, json={"source_ids": [src["id"]]})).json()["processes"]
    rec = (await c.post(base + "/recorder/sessions", headers=h, json={"environment_id": env["id"]})).json()
    sched = (await c.post(base + "/schedules", headers=h, json={"name": "n", "suite_id": suite["id"], "environment_id": env["id"],
                                                               "interval_minutes": 60})).json()
    # an evidence file for the run, as a worker would write it
    d = service.evidence_dir(int(base.rsplit("/", 1)[1]), run["id"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "step-1.jpg").write_bytes(b"\xff\xd8 confidential screenshot")
    return {"object": o["id"], "component": comp["id"], "dataset": ds["id"], "test": t["id"], "suite": suite["id"],
            "run": run["id"], "source": src["id"], "process": procs[0]["id"], "recording": rec["id"],
            "schedule": sched["id"], "env": env["id"]}


ID_ROUTES = [
    ("GET", "/environments/{env}/x", None),
    ("PUT", "/environments/{env}", {"name": "x", "base_url": "https://x.example.com"}),
    ("DELETE", "/environments/{env}", None),
    ("POST", "/environments/{env}/check", None),
    ("POST", "/environments/{env}/sign-in-check", None),
    ("GET", "/tests/{test}", None),
    ("PUT", "/tests/{test}", {"name": "x"}),
    ("POST", "/tests/{test}/versions", {"definition": {"nodes": []}}),
    ("GET", "/tests/{test}/versions/1", None),
    ("GET", "/tests/{test}/compare?a=1&b=1", None),
    ("POST", "/tests/{test}/state", {"action": "submit"}),
    ("POST", "/tests/{test}/duplicate", None),
    ("POST", "/tests/{test}/parameterise", None),
    ("POST", "/tests/{test}/variants", None),
    ("POST", "/tests/{test}/run", {"environment_id": "{env}"}),
    ("GET", "/tests/{test}/guide", None),
    ("GET", "/objects/{object}", None),
    ("PUT", "/objects/{object}", {"name": "x"}),
    ("POST", "/objects/{object}/versions", {"candidates": [{"strategy": "label", "value": "Y"}], "reason": "x"}),
    ("PUT", "/datasets/{dataset}", {"name": "x", "columns": ["a"], "rows": []}),
    ("DELETE", "/datasets/{dataset}", None),
    ("PUT", "/suites/{suite}", {"name": "x", "members": []}),
    ("DELETE", "/suites/{suite}", None),
    ("POST", "/suites/{suite}/run", {}),
    ("PATCH", "/schedules/{schedule}", {"enabled": False}),
    ("DELETE", "/schedules/{schedule}", None),
    ("GET", "/runs/{run}", None),
    ("POST", "/runs/{run}/cancel", None),
    ("POST", "/runs/{run}/rerun", None),
    ("GET", "/runs/{run}/evidence/step-1.jpg", None),
    ("GET", "/runs/{run}/report.html", None),
    ("GET", "/recorder/sessions/{recording}", None),
    ("POST", "/recorder/sessions/{recording}/finish", {"name": "x"}),
    ("POST", "/recorder/sessions/{recording}/discard", None),
    ("GET", "/sources/{source}", None),
    ("PUT", "/processes/{process}", {"name": "x"}),
    ("POST", "/processes/{process}/review", {"status": "APPROVED"}),
    ("DELETE", "/processes/{process}", None),
    ("POST", "/processes/{process}/generate-flow", {}),
]


def _fill(v, ids):
    if isinstance(v, str):
        for k, i in ids.items():
            v = v.replace("{" + k + "}", str(i))
        return int(v) if v.isdigit() else v
    if isinstance(v, dict):
        return {k: _fill(x, ids) for k, x in v.items()}
    if isinstance(v, list):
        return [_fill(x, ids) for x in v]
    return v


async def _call(c, method, url, h, body):
    return await c.request(method, url, headers=h, json=body) if body is not None else await c.request(method, url, headers=h)


async def test_other_projects_ids_never_resolve_under_your_project(fixture_url):
    ownerB, hB, pB, baseB, envB = await _setup(fixture_url)
    ownerA, hA, pA, baseA, envA = await _setup(fixture_url)
    async with _client() as c:
        idsB = await _populate(c, baseB, hB, envB)
        leaks = []
        for method, path, body in ID_ROUTES:
            if path == "/environments/{env}/x":
                continue
            r = await _call(c, method, baseA + _fill(path, idsB), hA, _fill(body, dict(idsB, env=envA["id"])))
            if r.status_code not in (404, 422):
                leaks.append((method, path, r.status_code, r.text[:120]))
            assert b"confidential" not in r.content and b"b-secret-value-123" not in r.content, (method, path)
        assert not leaks, leaks
        # references to B's resources inside A's own definitions are refused, on create and on save
        for node in ({"id": "c", "type": "component", "component_id": idsB["component"], "inputs": {}},
                     {"id": "o", "type": "step", "action": "assert_visible", "target": {"object_id": idsB["object"]}},
                     {"id": "l", "type": "loop", "mode": "rows", "dataset_id": idsB["dataset"], "children": []}):
            r = await c.post(baseA + "/tests", headers=hA, json={"name": "A refs B", "definition": {"nodes": [node]}})
            assert r.status_code == 422 and "not" in r.json()["detail"] and "project" in r.json()["detail"], r.text
        own = (await c.post(baseA + "/tests", headers=hA, json={"name": "A own"})).json()
        r = await c.post(baseA + f"/tests/{own['id']}/versions", headers=hA, json={"definition": {"nodes": [
            {"id": "l", "type": "loop", "mode": "rows", "dataset_id": idsB["dataset"], "children": []}]}})
        assert r.status_code == 422
        s = await c.post(baseA + "/suites", headers=hA, json={"name": "x", "members": [{"test_id": idsB["test"]}]})
        assert s.status_code in (404, 422)
        disc = await c.post(baseA + "/discovery/run", headers=hA, json={"source_ids": [idsB["source"]]})
        assert disc.status_code in (404, 422) or disc.json()["processes"] == []
        assert b"confidential" not in disc.content
        imp = await c.post(baseA + "/impact", headers=hA, json={"object_ids": [idsB["object"]]})
        assert imp.status_code == 404
        imp = (await c.post(baseA + "/impact", headers=hA, json={"component_ids": [idsB["component"]]})).json()
        assert imp["impacted_tests"] == []
        reg = (await c.post(baseA + "/regression-selection", headers=hA, json={"change_text": "confidential B invoice approval",
                                                                               "object_ids": [idsB["object"]]})).json()
        assert all(x["test_key"] for x in reg["recommended"]) and b"B test" not in str(reg).encode()
        # A secret named like B's secret is not B's secret
        assert store.resolve_secret(pA["id"], "b_secret") is None
        # project-level lists never show B's records
        for path in ("/tests", "/objects", "/datasets", "/suites", "/runs", "/sources", "/processes", "/secrets",
                     "/recorder/sessions", "/healing", "/schedules", "/reports", "/overview", "/locator-report", "/advisor"):
            r = await c.get(baseA + path, headers=hA)
            assert r.status_code == 200, path
            assert b"confidential" not in r.content and b"B test" not in r.content and b"B suite" not in r.content, path


async def test_removed_member_loses_every_sensitive_read_and_write(fixture_url):
    owner, h, p, base, env = await _setup(fixture_url)
    member, hm = await _user("analyst")
    await add_project_member(p["id"], member["id"], "analyst", owner["id"])
    async with _client() as c:
        ids = await _populate(c, base, h, env)
        assert (await c.get(base + f"/runs/{ids['run']}/evidence/step-1.jpg", headers=hm)).status_code == 200   # while a member
        await remove_project_member(p["id"], member["id"], owner["id"])
        refused = []
        for method, path, body in ID_ROUTES:
            if path == "/environments/{env}/x":
                continue
            r = await _call(c, method, base + _fill(path, ids), hm, _fill(body, ids))
            if r.status_code not in (403, 404):
                refused.append((method, path, r.status_code))
            assert b"confidential" not in r.content and b"b-secret-value-123" not in r.content, (method, path)
        for method, path, body in [("GET", "/secrets", None), ("GET", "/tests", None), ("GET", "/runs", None),
                                   ("GET", "/datasets", None), ("POST", "/recorder/sessions", {"environment_id": ids["env"]}),
                                   ("POST", "/discovery/run", {"source_ids": [ids["source"]]}),
                                   ("GET", "/governance", None), ("PUT", "/secrets", {"name": "x", "value": "y"})]:
            r = await _call(c, method, base + path, hm, body)
            if r.status_code not in (403, 404):
                refused.append((method, path, r.status_code))
        assert not refused, refused
