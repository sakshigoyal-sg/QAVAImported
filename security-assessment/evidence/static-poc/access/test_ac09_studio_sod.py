"""AC-09 (design): Studio approval has no segregation of duties and does not gate
execution - an analyst can queue a run of a never-reviewed DRAFT, and one
project_admin can author, submit and approve their own test."""
import pytest

from _poc_common import client, iso, project, user  # noqa: F401

pytestmark = pytest.mark.anyio

DEFN = {"application": "generic_web", "nodes": [
    {"id": "n1", "type": "step", "action": "navigate",
     "value": {"kind": "literal", "value": "https://pod-test.example.com/"}},
    {"id": "n2", "type": "step", "action": "assert_url",
     "value": {"kind": "literal", "value": "https://pod-test.example.com/"}}]}


async def test_draft_runs_without_approval_and_author_self_approves():
    owner, ho = await user("project_admin")
    p = await project(owner)
    base = f"/api/studio/projects/{p['id']}"
    analyst, ha = await user("analyst")
    async with client() as c:
        await c.post(base + "/members", headers=ho, json={"email": analyst["email"], "role": "analyst"})
        env = (await c.post(base + "/environments", headers=ho, json={
            "name": "T", "base_url": "https://pod-test.example.com", "tier": "TEST"})).json()
        t = (await c.post(base + "/tests", headers=ha, json={"name": "draft"})).json()
        tid = t["id"]
        v = await c.post(base + f"/tests/{tid}/versions", headers=ha, json={"definition": DEFN})
        assert v.status_code == 201, v.text
        r = await c.post(base + f"/tests/{tid}/run", headers=ha, json={"environment_id": env["id"]})
        assert r.status_code == 201, r.text                     # DRAFT queued for execution, never reviewed
        # same person authors + approves
        t2 = (await c.post(base + "/tests", headers=ho, json={"name": "mine"})).json()
        await c.post(base + f"/tests/{t2['id']}/versions", headers=ho, json={"definition": DEFN})
        a = await c.post(base + f"/tests/{t2['id']}/state", headers=ho, json={"action": "approve"})
    assert a.status_code == 200 and a.json()["state"] == "APPROVED", a.text
