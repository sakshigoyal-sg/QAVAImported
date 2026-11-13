"""Security remediation pass, 2026-11-13.

Covers (see CLAUDE.md "Security Controls" for the current-state summary):
  - VAPT-004 / PRE-007 / SEC-043: demo accounts lose all platform-wide power
    (is_privileged_user() == is_super_admin()) — tests for this item live in
    tests/test_security_hardening.py and tests/test_cross_project_idor.py.
  - SEC-045: a job's owner must still see the job's project everywhere a job
    listing/read happens, not only on the two routes PRE-006 already covered.
  - SEC-batch: /api/batch/upload answers 501 and creates nothing.
  - SEC-116: the 5-minute download token is bound to the one path it names.
  - VAPT-023 remainder: Studio requirement/process review needs a second
    person, same STUDIO_ALLOW_SELF_APPROVAL escape hatch as test approval.
  - PRE-008 remainder: admin password reset.

Isolated temp DB, ASGI client, no browser, no network, no model calls.
"""
import time
import uuid

import httpx
import pytest

import app as app_module
import core.database as _database
from app import app, Job, JobStatus, JobType
from core.auth import create_access_token, hash_password
from core.database import create_project, create_user_with_role, remove_project_member, add_project_member
from test_automation_studio_e2e import _isolated, _setup, fixture_url  # noqa: F401  (autouse temp DB)

pytestmark = pytest.mark.anyio
PW = "Correct-Horse-1"


@pytest.fixture(autouse=True)
def _no_cost_gate(monkeypatch):
    from core.cost_tracker import cost_tracker
    monkeypatch.setattr(app_module, "_PER_USER_RPM", 100000)
    monkeypatch.setattr(app_module, "_user_request_times", {})
    monkeypatch.setattr(cost_tracker, "pre_flight", lambda *a, **k: None)


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                             base_url="http://test", timeout=60)


async def _user(role="project_admin"):
    email = f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    u = await create_user_with_role(email, email.split("@")[0], hash_password(PW), role)
    return u, {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


# ── SEC-045: job listings follow current project access, not just the two
#    single-job read routes PRE-006 already covered ─────────────────────────

async def test_sec045_history_hides_a_project_job_after_membership_is_removed():
    owner, ho = await _user("project_admin")
    member, hm = await _user("analyst")
    p = await create_project(owner["id"], "P", "C", ["AP"])
    await add_project_member(p["id"], member["id"])

    job = Job(job_id=str(uuid.uuid4()), job_type=JobType.TEST_GENERATION, status=JobStatus.COMPLETE,
              params={"user_id": member["id"]}, project_id=p["id"])
    app_module.JOB_STORE[job.job_id] = job
    try:
        async with _client() as c:
            before = await c.get("/history", headers=hm)
            assert job.job_id in {j["job_id"] for j in before.json()["jobs"]}

            await remove_project_member(p["id"], member["id"], owner["id"])

            after = await c.get("/history", headers=hm)
            assert job.job_id not in {j["job_id"] for j in after.json()["jobs"]}
    finally:
        app_module.JOB_STORE.pop(job.job_id, None)


async def test_sec045_agent_activity_hides_a_demo_accounts_own_lost_project_job():
    owner, _ = await _user("project_admin")
    demo, hd = await _user("project_admin")
    # demo1/demo2 are plain project_admin now (VAPT-004) — use an explicit
    # membership instead of relying on the old is_privileged_user() shortcut.
    p = await create_project(owner["id"], "P", "C", ["AP"])
    await add_project_member(p["id"], demo["id"])

    job = Job(job_id=str(uuid.uuid4()), job_type=JobType.TEST_GENERATION, status=JobStatus.COMPLETE,
              params={"user_id": demo["id"]}, project_id=p["id"])
    app_module.JOB_STORE[job.job_id] = job
    try:
        async with _client() as c:
            before = await c.get("/agent/activity", headers=hd)
            assert job.job_id in {j.get("job_id") for j in before.json()["activity"]}
            await remove_project_member(p["id"], demo["id"], owner["id"])
            after = await c.get("/agent/activity", headers=hd)
            assert job.job_id not in {j.get("job_id") for j in after.json()["activity"]}
    finally:
        app_module.JOB_STORE.pop(job.job_id, None)


# ── SEC-batch: batch processing is retired ───────────────────────────────────

async def test_batch_submit_is_unavailable_and_creates_nothing():
    _, h = await _user("analyst")
    from core.batch_processor import BATCH_STORE
    before = len(BATCH_STORE)
    async with _client() as c:
        r = await c.post("/api/batch/upload", headers=h)
    assert r.status_code == 501
    assert "not available" in r.json()["detail"]
    assert len(BATCH_STORE) == before


async def test_batch_status_404_for_unknown_id():
    _, h = await _user("analyst")
    async with _client() as c:
        r = await c.get(f"/api/batch/{uuid.uuid4()}/status", headers=h)
    assert r.status_code == 404


# ── SEC-116: download token bound to its one path ───────────────────────────

async def test_sec116_download_token_refused_on_a_different_path():
    _, h = await _user("analyst")
    async with _client() as c:
        dl = (await c.post("/auth/download-token", headers=h, json={"path": "/auth/me"})).json()["token"]
        same = await c.get(f"/auth/me?token={dl}")
        other = await c.get(f"/history?token={dl}")
    assert same.status_code == 200
    assert other.status_code == 401


async def test_sec116_token_without_a_path_is_refused_at_mint_time():
    _, h = await _user("analyst")
    async with _client() as c:
        r = await c.post("/auth/download-token", headers=h, json={"path": ""})
    assert r.status_code == 422


async def test_sec116_query_string_is_not_part_of_the_binding():
    _, h = await _user("analyst")
    async with _client() as c:
        dl = (await c.post("/auth/download-token", headers=h,
                           json={"path": "/history?foo=bar"})).json()["token"]
        r = await c.get(f"/history?other=1&token={dl}")
    assert r.status_code == 200


# ── VAPT-023 remainder: Studio requirement/process review second-person ────

async def test_vapt023_requirement_author_cannot_approve_their_own(monkeypatch, fixture_url):  # noqa: F811
    from core.automation_studio import store as studio_store
    monkeypatch.delenv("STUDIO_ALLOW_SELF_APPROVAL", raising=False)
    owner, ho = await _user("project_admin")
    p = await create_project(owner["id"], "P", "C", ["AP"])
    req = studio_store.upsert_requirement(p["id"], owner["id"], {
        "req_key": f"R-{uuid.uuid4().hex[:6]}", "kind": "requirement", "text": "The system shall...",
        "fingerprint": uuid.uuid4().hex,
    })
    async with _client() as c:
        r = await c.post(f"/api/studio/projects/{p['id']}/requirements/{req['id']}/review",
                         headers=ho, json={"status": "APPROVED"})
    assert r.status_code == 409
    # Rejecting / sending back for review stays open to the author.
    async with _client() as c:
        r2 = await c.post(f"/api/studio/projects/{p['id']}/requirements/{req['id']}/review",
                          headers=ho, json={"status": "NEEDS_REVIEW"})
    assert r2.status_code == 200


async def test_vapt023_requirement_second_person_can_approve(fixture_url):  # noqa: F811
    from core.automation_studio import store as studio_store
    owner, ho = await _user("project_admin")
    other, hoth = await _user("project_admin")
    p = await create_project(owner["id"], "P", "C", ["AP"])
    await add_project_member(p["id"], other["id"])
    req = studio_store.upsert_requirement(p["id"], owner["id"], {
        "req_key": f"R-{uuid.uuid4().hex[:6]}", "kind": "requirement", "text": "The system shall...",
        "fingerprint": uuid.uuid4().hex,
    })
    async with _client() as c:
        r = await c.post(f"/api/studio/projects/{p['id']}/requirements/{req['id']}/review",
                         headers=hoth, json={"status": "APPROVED"})
    assert r.status_code == 200


async def test_vapt023_process_author_cannot_approve_their_own(monkeypatch, fixture_url):  # noqa: F811
    from core.automation_studio import store as studio_store
    monkeypatch.delenv("STUDIO_ALLOW_SELF_APPROVAL", raising=False)
    owner, ho = await _user("project_admin")
    p = await create_project(owner["id"], "P", "C", ["AP"])
    proc = studio_store.save_process(p["id"], owner["id"], {"name": "Checkout", "domain": "SCM"})
    async with _client() as c:
        r = await c.post(f"/api/studio/projects/{p['id']}/processes/{proc['id']}/review",
                         headers=ho, json={"status": "APPROVED"})
    assert r.status_code == 409


async def test_vapt023_process_self_approval_escape_hatch(monkeypatch, fixture_url):  # noqa: F811
    from core.automation_studio import store as studio_store
    monkeypatch.setenv("STUDIO_ALLOW_SELF_APPROVAL", "true")
    owner, ho = await _user("project_admin")
    p = await create_project(owner["id"], "P", "C", ["AP"])
    proc = studio_store.save_process(p["id"], owner["id"], {"name": "Checkout", "domain": "SCM"})
    async with _client() as c:
        r = await c.post(f"/api/studio/projects/{p['id']}/processes/{proc['id']}/review",
                         headers=ho, json={"status": "APPROVED"})
    assert r.status_code == 200


# ── PRE-008 remainder: admin password reset ──────────────────────────────────

async def test_admin_password_reset_revokes_sessions_and_logs_in_with_new_password():
    target, ht = await _user("analyst")
    admin, ha = await _user("super_admin")
    async with _client() as c:
        assert (await c.get("/auth/me", headers=ht)).status_code == 200
        r = await c.post(f"/api/admin/users/{target['id']}/reset-password", headers=ha,
                         json={"new_password": "A-much-longer-passphrase-9"})
        assert r.status_code == 200
        # old session is gone
        assert (await c.get("/auth/me", headers=ht)).status_code == 401
        login = await c.post("/auth/login", json={"email": target["email"],
                                                   "password": "A-much-longer-passphrase-9"})
        assert login.status_code == 200


async def test_admin_password_reset_rejects_short_password_and_non_admin():
    target, ht = await _user("analyst")
    admin, ha = await _user("super_admin")
    _, hpa = await _user("project_admin")
    async with _client() as c:
        short = await c.post(f"/api/admin/users/{target['id']}/reset-password", headers=ha,
                             json={"new_password": "short"})
        assert short.status_code == 422
        forbidden = await c.post(f"/api/admin/users/{target['id']}/reset-password", headers=hpa,
                                 json={"new_password": "A-much-longer-passphrase-9"})
        assert forbidden.status_code == 403
