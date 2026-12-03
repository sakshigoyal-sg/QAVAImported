"""Automation Studio WS4 functional coverage, part 2: schedules firing, regression-pack
creation, retention purge, members add/remove, re-run (`docs/architecture/automation-studio/
PROGRESS.md`'s "WS4, remaining" list, items 5-9).

Same isolated-server pattern as tests/test_automation_studio_env_runner.py: a real QAVA
server (uvicorn) on a free port, a temp SQLite DB, real HTTP calls through httpx.
"""
import time

import pytest

from core.automation_studio import service, store
from core.database import add_project_member, create_project

from test_automation_studio_ui import _api, _reviewer, _submit_and_approve, _user, qava  # noqa: F401

pytestmark = pytest.mark.anyio


async def _project(role="project_admin"):
    owner, token = await _user(role)
    proj = await create_project(owner["id"], "WS4 Schedules & Ops", "Client", ["AP"])
    return owner, token, proj, f"/api/studio/projects/{proj['id']}"


def _target(desc):
    return {"candidates": [{"strategy": "label", "value": desc}], "description": desc}


def _definition():
    return {"schema": "qava.flow/1", "application": "generic_web", "parameters": [], "nodes": [
        {"id": "n1", "type": "step", "action": "click", "target": _target("Go")},
        {"id": "n2", "type": "step", "action": "assert_visible", "target": _target("Done")},
    ]}


def _create_approved_test(c, P, reviewer, name="Flow"):
    r = c.post(P + "/tests", json={"name": name, "kind": "test", "application": "generic_web",
                                   "definition": _definition()})
    assert r.status_code == 201, r.text
    t = r.json()
    # VAPT-023: the author submits, a second person approves
    assert _submit_and_approve(c, reviewer, P, t["id"]).status_code == 200
    return t


def _create_env(c, P, base_url="http://127.0.0.1:9/", tier="DEV", name="Env"):
    r = c.post(P + "/environments", json={"name": name, "application_type": "generic_web", "tier": tier,
                                          "base_url": base_url, "credential_username": "tester"})
    assert r.status_code == 201, r.text
    return r.json()


# ── 5. Schedules firing ───────────────────────────────────────────────────────

async def test_due_schedule_enqueues_a_suite_run_and_advances_next_run_at(qava):
    owner, token, proj, P = await _project()
    reviewer = await _reviewer(qava, proj, owner)
    with _api(qava, token) as c:
        t = _create_approved_test(c, P, reviewer)
        env = _create_env(c, P)
        s = c.post(P + "/suites", json={"name": "Nightly", "members": [{"test_id": t["id"], "order": 1}],
                                        "environment_id": env["id"]})
        assert s.status_code == 201, s.text
        suite = s.json()
        sched = c.post(P + "/schedules", json={"name": "Nightly 2am", "suite_id": suite["id"],
                                               "environment_id": env["id"], "interval_minutes": 60})
        assert sched.status_code == 201, sched.text
        schedule = sched.json()

    # force it due: set next_run_at into the past directly (store-level, as permitted by the task)
    now = time.time()
    store.update_schedule(proj["id"], schedule["id"], {"next_run_at": now - 10})

    started = service.run_due_schedules(now)
    assert started, "expected a run to be enqueued"

    with _api(qava, token) as c:
        runs = c.get(P + "/runs").json()["runs"]
        matching = [r for r in runs if r["id"] in started]
        assert matching and matching[0]["trigger"] == f"schedule:{schedule['id']}"
        assert matching[0]["kind"] == "suite" and matching[0]["suite_id"] == suite["id"]

        updated = c.get(P + "/schedules").json()["schedules"]
        row = next(x for x in updated if x["id"] == schedule["id"])
        assert row["next_run_at"] > now
        assert row["last_run_id"] == started[0]


async def test_due_schedule_with_a_deleted_suite_is_skipped_not_crashed(qava):
    owner, token, proj, P = await _project()
    reviewer = await _reviewer(qava, proj, owner)
    with _api(qava, token) as c:
        t = _create_approved_test(c, P, reviewer)
        env = _create_env(c, P)
        s = c.post(P + "/suites", json={"name": "Orphan-able", "members": [{"test_id": t["id"], "order": 1}],
                                        "environment_id": env["id"]})
        suite = s.json()
        sched = c.post(P + "/schedules", json={"name": "S", "suite_id": suite["id"],
                                               "environment_id": env["id"], "interval_minutes": 60}).json()

    # the suite is deleted after the schedule points to it
    assert store.delete_suite(proj["id"], suite["id"])
    now = time.time()
    store.update_schedule(proj["id"], sched["id"], {"next_run_at": now - 10})
    # service.run_due_schedules looks the suite up fresh and must skip cleanly, not raise
    started = service.run_due_schedules(now)
    assert started == []


# ── 6. Regression-pack creation ───────────────────────────────────────────────

async def test_regression_selection_with_create_suite_makes_a_real_usable_suite(qava):
    owner, token, proj, P = await _project()
    reviewer = await _reviewer(qava, proj, owner)
    with _api(qava, token) as c:
        t1 = _create_approved_test(c, P, reviewer, name="High priority flow")
        r = c.put(P + f"/tests/{t1['id']}", json={"priority": "HIGH"})
        assert r.status_code == 200, r.text

        res = c.post(P + "/regression-selection", json={"change_text": "high priority flow changed",
                                                         "create_suite": True, "suite_name": "Regression Pack 1"})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["recommended"], "expected at least one recommended test"
        suite = body["suite"]
        assert suite["name"] == "Regression Pack 1"
        assert set(suite["tags"]) == {"regression", "ai-selected"}
        rec_ids = {r_["test_id"] for r_ in body["recommended"]}
        suite_ids = {m["test_id"] for m in suite["members"]}
        assert suite_ids == rec_ids and t1["id"] in suite_ids

        # the suite is real and usable: fetchable and runnable-shaped (references real test ids)
        all_suites = c.get(P + "/suites").json()["suites"]
        fetched = next(s for s in all_suites if s["id"] == suite["id"])
        assert {int(m["test_id"]) for m in fetched["members"]} == rec_ids


async def test_regression_selection_create_suite_with_no_recommendations_is_422(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        res = c.post(P + "/regression-selection", json={"change_text": "", "create_suite": True})
        assert res.status_code == 422


# ── 7. Retention purge ────────────────────────────────────────────────────────

async def _terminal_run_with_evidence(project_id, user_id, finished_at, status="PASSED"):
    run = store.enqueue_run(project_id, user_id, kind="test", status=status)
    store._update("studio_runs", "project_id=? AND id=?", (project_id, run["id"]),
                 {"status": status, "finished_at": finished_at})
    d = service.evidence_dir(project_id, run["id"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "screenshot.png").write_bytes(b"fake")
    (d / "log.txt").write_text("log")
    return run["id"], d


async def test_retention_purge_removes_old_evidence_keeps_recent(qava, monkeypatch):
    monkeypatch.setenv("STUDIO_EVIDENCE_RETENTION_DAYS", "90")
    owner, token, proj, P = await _project()
    now = time.time()
    old_id, old_dir = await _terminal_run_with_evidence(proj["id"], owner["id"], now - 200 * 86400)
    recent_id, recent_dir = await _terminal_run_with_evidence(proj["id"], owner["id"], now - 1 * 86400)

    with _api(qava, token) as c:
        r = c.post(P + "/retention/purge")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["older_than_days"] == 90
        assert body["files_removed"] == 2  # old run's 2 files

    assert not old_dir.exists()
    assert recent_dir.exists() and (recent_dir / "screenshot.png").exists()


async def test_retention_purge_refuses_non_privileged_caller(qava):
    owner, token, proj, P = await _project()
    analyst, analyst_token = await _user("analyst")
    await add_project_member(proj["id"], analyst["id"], "analyst", owner["id"])
    with _api(qava, analyst_token) as c:
        r = c.post(P + "/retention/purge")
        assert r.status_code == 403


# ── 8. Members add/remove ─────────────────────────────────────────────────────

async def test_add_and_remove_member_as_owner(qava):
    # VAPT-014: members come from the owner's organisation; the answer is a neutral 202
    from core.database import create_user_with_role, ensure_organization
    owner, token, proj, P = await _project()
    member, member_token = await _user("analyst")
    org = await ensure_organization("WS4 Org")
    for u in (owner, member):
        await create_user_with_role(u["email"], u["username"], "", u["role"], org_id=org, update_password=False)
    with _api(qava, token) as c:
        r = c.post(P + "/members", json={"email": member["email"], "role": "analyst"})
        assert r.status_code == 202, r.text
        added = next(m for m in c.get(P + "/governance").json()["members"] if m["user_id"] == member["id"])
        assert added["role"] == "analyst"

        # the member can now see the project (delegation worked, not just a 201)
        with _api(qava, member_token) as c2:
            assert c2.get(P + "/tests").status_code == 200

        r = c.delete(P + f"/members/{member['id']}")
        assert r.status_code == 200
        assert r.json()["removed"] is True

        # removed member can no longer see the project
        with _api(qava, member_token) as c3:
            assert c3.get(P + "/tests").status_code == 404


async def test_add_member_unknown_email_gets_the_same_neutral_answer(qava):
    # VAPT-014: an unknown email is not distinguishable from a known one (was 404: an account oracle)
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        r = c.post(P + "/members", json={"email": "nobody-at-all@nowhere.invalid", "role": "analyst"})
        assert r.status_code == 202 and "role" not in r.json()
        assert c.get(P + "/governance").json()["members"] == []


async def test_add_member_refused_for_non_owner(qava):
    owner, token, proj, P = await _project()
    other, other_token = await _user("project_admin")
    await add_project_member(proj["id"], other["id"], "analyst", owner["id"])
    victim, _ = await _user("analyst")
    with _api(qava, other_token) as c:
        r = c.post(P + "/members", json={"email": victim["email"], "role": "analyst"})
        assert r.status_code == 403


# ── 9. Re-run ──────────────────────────────────────────────────────────────────

async def test_rerun_preserves_version_browser_and_dataset(qava):
    owner, token, proj, P = await _project()
    reviewer = await _reviewer(qava, proj, owner)
    with _api(qava, token) as c:
        t = _create_approved_test(c, P, reviewer)
        env = _create_env(c, P)
        ds = c.post(P + "/datasets", json={"name": "DS1", "columns": ["a"], "rows": [{"a": "1"}]})
        assert ds.status_code == 201, ds.text
        dataset = ds.json()

        run = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"], "browser": "webkit",
                                                         "dataset_id": dataset["id"]})
        assert run.status_code == 201, run.text
        original = run.json()["run"]
        assert original["browser"] == "webkit" and original["dataset_id"] == dataset["id"]

        rerun = c.post(P + f"/runs/{original['id']}/rerun")
        assert rerun.status_code == 201, rerun.text
        new_run = rerun.json()["run"]
        assert new_run["id"] != original["id"]
        assert new_run["browser"] == "webkit"
        assert new_run["dataset_id"] == dataset["id"]
        assert new_run["test_version"] == original["test_version"]
        assert new_run["trigger"] == f"rerun:{original['id']}"


async def test_rerun_fails_cleanly_when_the_original_environment_was_deleted(qava):
    owner, token, proj, P = await _project()
    reviewer = await _reviewer(qava, proj, owner)
    with _api(qava, token) as c:
        t = _create_approved_test(c, P, reviewer)
        env = _create_env(c, P)
        run = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]})
        assert run.status_code == 201, run.text
        original = run.json()["run"]

    # mark the run terminal (as a finished run would be) so the environment is deletable
    store._update("studio_runs", "project_id=? AND id=?", (proj["id"], original["id"]),
                 {"status": "PASSED", "finished_at": time.time()})

    with _api(qava, token) as c:
        d = c.delete(P + f"/environments/{env['id']}")
        assert d.status_code == 200, d.text

        rerun = c.post(P + f"/runs/{original['id']}/rerun")
        # read the actual behaviour rather than assuming a shape: the route looks up the
        # run's environment via _need(store.get_environment(...)), which 404s once deleted
        assert rerun.status_code == 404, rerun.text
