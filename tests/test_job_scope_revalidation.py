"""
G1-1 Step 2 — background-job mid-job scope revalidation tests.

Covers app.py::_revalidate_job_scope, wired into run_generation_job and
run_impact_job right before each job's main KB read/write phase. Confirms
it's a no-op for an unscoped job, raises when the owning user's access to
the job's project has been revoked since job creation, and passes for a
still-valid scope — catching mid-job revocation that job-creation-time
checks alone cannot.
"""
import uuid

import pytest

import core.database as _database
import core.settings as _settings
from core.database import (
    add_project_member,
    create_project,
    create_user_with_role,
    ensure_organization,
    init_db,
    remove_project_member,
)
from core.auth import hash_password
from core.scope_context import ScopeDeniedError

from app import Job, _revalidate_job_scope


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_job_scope_revalidation_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


def _suffix():
    return uuid.uuid4().hex[:8]


async def _make_user():
    s = _suffix()
    pw_hash = hash_password("test-password-not-real")
    return await create_user_with_role(f"jobscope-{s}@test.local", f"jobscope-{s}", pw_hash, "project_admin")


@pytest.mark.anyio
async def test_revalidate_noop_when_job_has_no_project_id():
    owner = await _make_user()
    job = Job(job_id="j1", project_id=None)
    await _revalidate_job_scope(job, owner["id"])  # must not raise


@pytest.mark.anyio
async def test_revalidate_passes_for_still_valid_scope():
    owner = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    job = Job(job_id="j2", project_id=project["id"])
    await _revalidate_job_scope(job, owner["id"])  # must not raise


@pytest.mark.anyio
async def test_revalidate_raises_when_project_no_longer_visible():
    owner = await _make_user()
    other_user = await _make_user()
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [])
    # Job was created under owner's scope, but the job object itself only
    # carries project_id — simulate the owning user's own id no longer
    # being able to see that project (e.g. ownership/org changed mid-job)
    # by revalidating with other_user's id instead of owner's.
    job = Job(job_id="j3", project_id=project["id"])
    with pytest.raises(ScopeDeniedError):
        await _revalidate_job_scope(job, other_user["id"])


@pytest.mark.anyio
async def test_revalidate_raises_when_owning_user_no_longer_exists():
    job = Job(job_id="j4", project_id=1)
    with pytest.raises(ScopeDeniedError):
        await _revalidate_job_scope(job, 999999)


@pytest.mark.anyio
async def test_revalidate_denies_next_check_after_membership_revoked_mid_run():
    """G1-1 Step 3 — a job running under an explicit project_members grant
    (not ownership) must be denied on the next mid-run revalidation once
    that membership is revoked, exactly as job-start-time visibility
    changes are already caught."""
    org_id = await ensure_organization(f"Org-{_suffix()}")
    owner = await _make_user()
    member = await create_user_with_role(
        f"jobscope-{_suffix()}@test.local", f"jobscope-{_suffix()}", hash_password("x"),
        "org_admin", org_id=org_id,
    )
    project = await create_project(owner["id"], f"P-{_suffix()}", "Client Co", [], org_id=org_id)
    await add_project_member(project["id"], member["id"])
    job = Job(job_id="j5", project_id=project["id"])
    await _revalidate_job_scope(job, member["id"])  # still valid, must not raise
    await remove_project_member(project["id"], member["id"])
    with pytest.raises(ScopeDeniedError):
        await _revalidate_job_scope(job, member["id"])
