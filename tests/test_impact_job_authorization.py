"""
Packet 1E correction pass — shared read-authorization for persisted job
artifacts (GET /api/jobs/{job_id}/summary and GET /download/{job_id}).

Finding #1: an org_admin could see a "View Details" button (their project's
Analysis History listing already uses the project-visibility-aware
get_project_for_user()) but then get a bare 403 from the job-artifact routes,
which only ever allowed the exact job owner. Both routes now share one
authorization helper (app._authorize_job_artifact_read) matching the same
visibility rule already used elsewhere for project reads.

Isolated temp-DB pattern throughout (monkeypatches core.database.DB_PATH) —
never touches the real data/portal.db.
"""
import json
import os
import uuid

import httpx
import pytest

import app as _app
import core.database as _database
import core.settings as _settings
from core.database import create_user_with_role, ensure_organization, init_db

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_impact_job_authorization_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    output_dir = tmp_path / "outputs"
    output_dir.mkdir()
    monkeypatch.setattr(_app, "OUTPUT_DIR", output_dir)
    # run_impact_job auto-saves a KB entry and links the job into the project's
    # presentation config; without redirecting both, every run of this file
    # dropped kb_*_All_26C.json files into the real knowledge_base/ and rewrote
    # the tracked data/project_presentation/1.json.
    import core.knowledge_base as _kb_module
    import core.project_config as _project_config
    monkeypatch.setattr(_kb_module, "SUBDIR_IA", tmp_path / "kb" / "impact_analysis")
    monkeypatch.setattr(_project_config, "_PRESENTATION_DIR", tmp_path / "presentation")
    await init_db()
    yield


def _fake_create_ai_client(provider, api_key):
    return object()


def _fake_analyze_release_impact(client, provider, model, release_text, params, kb_examples=None,
                                  scope_provenance=None, project_integration_rows=None, stop_check=None):
    return {
        "impacted_modules": [], "impacted_configurations": [], "impacted_integrations": [],
        "ai_capabilities": [], "deprecated_features": [], "coverage_gaps": [],
        "recommended_actions": [], "redwood_impacts": [], "opt_in_tracker": [],
        "client_context": {"active_modules_source": "kg_test_coverage (proxy)"},
        "overall_risk": "Low", "risk_score": 10,
        "executive_summary": "Stubbed analysis for authorization testing.",
        "stats": {
            "total_impacted_modules": 0, "high_severity_count": 0, "critical_count": 0,
            "ai_capabilities_count": 0, "opt_in_required_count": 0, "redwood_changes_count": 0,
            "breaking_changes": 0,
        },
    }


def _fake_build_binary(analysis, params, job_id, output_dir):
    path = os.path.join(output_dir, f"{job_id}.stub")
    with open(path, "w") as f:
        f.write("stub")
    return path


@pytest.fixture(autouse=True)
def _stub_pipeline(monkeypatch):
    monkeypatch.setattr(_app, "create_ai_client", _fake_create_ai_client)
    monkeypatch.setattr(_app, "analyze_release_impact", _fake_analyze_release_impact)
    monkeypatch.setattr(_app, "build_impact_excel", _fake_build_binary)
    monkeypatch.setattr(_app, "build_impact_word", _fake_build_binary)
    # Keep run_impact_job from writing to REAL repo files (a KB entry per run under
    # knowledge_base/impact_analysis/ and the tracked data/project_presentation/{id}.json).
    monkeypatch.setattr(_app.kb, "save_impact_analysis", lambda *a, **k: None)
    monkeypatch.setattr("core.project_config.save_presentation_config", lambda *a, **k: None)


async def _make_user(email_prefix, role, org_id=None):
    from core.auth import create_access_token
    user = await create_user_with_role(
        f"{email_prefix}-{uuid.uuid4().hex[:8]}@example.com", email_prefix, "not-a-real-hash",
        role=role, org_id=org_id,
    )
    token = create_access_token(user["id"], user["email"])
    return user, token


async def _create_project(owner_id, org_id=None, name="Test Project"):
    from core.database import create_project
    return await create_project(owner_id, name, "Acme", ["Financials"], org_id=org_id)


async def _run_completed_job(owner_token, project_id=None):
    """Creates a completed impact_analysis job (via the real route + stubbed
    pipeline) owned by whichever user owner_token belongs to, optionally
    linked to project_id. Returns the job_id. The job is deliberately
    removed from JOB_STORE before returning so every authorization check in
    this file exercises the DB-backed (get_job_by_id) path — the one that
    matters once a server has restarted."""
    data = {
        "oracle_release": "26C", "module": "All", "release_text": "",
        "provider": "anthropic", "api_key": "test-key-not-real", "model": "",
        "active_modules": "",
    }
    if project_id is not None:
        data["project_id"] = str(project_id)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        res = await c.post("/impact/analyze", data=data, headers={"Authorization": f"Bearer {owner_token}"})
    assert res.status_code == 202, res.text
    job_id = res.json()["job_id"]
    assert _app.JOB_STORE[job_id].status == _app.JobStatus.COMPLETE
    del _app.JOB_STORE[job_id]  # force the DB-backed path for every test below
    return job_id


async def _get(path, token):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        return await c.get(path, headers={"Authorization": f"Bearer {token}"})


class TestJobArtifactAuthorization:
    async def test_owner_access(self):
        owner, token = await _make_user("owner", "analyst")
        job_id = await _run_completed_job(token)

        res_summary = await _get(f"/api/jobs/{job_id}/summary", token)
        res_download = await _get(f"/download/{job_id}?format=json", token)
        assert res_summary.status_code == 200, res_summary.text
        assert res_download.status_code == 200, res_download.text

    async def test_same_org_admin_rejected_without_membership(self):
        """G1-1 Step 3 — same-org org_admin access alone no longer grants
        job-artifact access; explicit project membership is required (see
        CLAUDE.md's Tenant-Scope Enforcement section)."""
        org_id = await ensure_organization(f"OrgA-{uuid.uuid4().hex[:8]}")
        owner, owner_token = await _make_user("owner", "project_admin", org_id=org_id)
        admin, admin_token = await _make_user("orgadmin", "org_admin", org_id=org_id)
        project = await _create_project(owner["id"], org_id=org_id)
        job_id = await _run_completed_job(owner_token, project_id=project["id"])

        res_summary = await _get(f"/api/jobs/{job_id}/summary", admin_token)
        res_download = await _get(f"/download/{job_id}?format=json", admin_token)
        assert res_summary.status_code == 403, res_summary.text
        assert res_download.status_code == 403, res_download.text

    async def test_same_org_admin_access_through_explicit_membership(self):
        org_id = await ensure_organization(f"OrgA2-{uuid.uuid4().hex[:8]}")
        owner, owner_token = await _make_user("owner", "project_admin", org_id=org_id)
        admin, admin_token = await _make_user("orgadmin", "org_admin", org_id=org_id)
        project = await _create_project(owner["id"], org_id=org_id)
        await _database.add_project_member(project["id"], admin["id"])
        job_id = await _run_completed_job(owner_token, project_id=project["id"])

        res_summary = await _get(f"/api/jobs/{job_id}/summary", admin_token)
        res_download = await _get(f"/download/{job_id}?format=json", admin_token)
        assert res_summary.status_code == 200, res_summary.text
        assert res_download.status_code == 200, res_download.text

    async def test_super_admin_access_through_project(self):
        org_id = await ensure_organization(f"OrgB-{uuid.uuid4().hex[:8]}")
        owner, owner_token = await _make_user("owner", "project_admin", org_id=org_id)
        super_admin, sa_token = await _make_user("superadmin", "super_admin")  # no org — sees everything
        project = await _create_project(owner["id"], org_id=org_id)
        job_id = await _run_completed_job(owner_token, project_id=project["id"])

        res_summary = await _get(f"/api/jobs/{job_id}/summary", sa_token)
        res_download = await _get(f"/download/{job_id}?format=json", sa_token)
        assert res_summary.status_code == 200, res_summary.text
        assert res_download.status_code == 200, res_download.text

    async def test_ordinary_same_org_non_owner_rejected(self):
        """A same-org, non-owner, non-admin (plain analyst/project_admin)
        user must NOT gain visibility just by sharing an org. Since G1-1
        Step 3, no role gets automatic same-org visibility at all — only
        ownership, explicit project_members, or super_admin
        (core.database._project_visibility_where)."""
        org_id = await ensure_organization(f"OrgC-{uuid.uuid4().hex[:8]}")
        owner, owner_token = await _make_user("owner", "project_admin", org_id=org_id)
        colleague, colleague_token = await _make_user("colleague", "project_admin", org_id=org_id)
        project = await _create_project(owner["id"], org_id=org_id)
        job_id = await _run_completed_job(owner_token, project_id=project["id"])

        res_summary = await _get(f"/api/jobs/{job_id}/summary", colleague_token)
        res_download = await _get(f"/download/{job_id}?format=json", colleague_token)
        assert res_summary.status_code == 403
        assert res_download.status_code == 403

    async def test_cross_org_admin_rejected(self):
        org_a = await ensure_organization(f"OrgD-{uuid.uuid4().hex[:8]}")
        org_b = await ensure_organization(f"OrgE-{uuid.uuid4().hex[:8]}")
        owner, owner_token = await _make_user("owner", "project_admin", org_id=org_a)
        other_admin, other_admin_token = await _make_user("otheradmin", "org_admin", org_id=org_b)
        project = await _create_project(owner["id"], org_id=org_a)
        job_id = await _run_completed_job(owner_token, project_id=project["id"])

        res_summary = await _get(f"/api/jobs/{job_id}/summary", other_admin_token)
        res_download = await _get(f"/download/{job_id}?format=json", other_admin_token)
        assert res_summary.status_code == 403
        assert res_download.status_code == 403

    async def test_job_without_project_id_remains_owner_only(self):
        """Even an org_admin/super_admin gets no automatic bypass for a job
        with no project_id — there is no project-visibility rule to extend
        to it, and no blanket admin override is introduced."""
        owner, owner_token = await _make_user("owner", "analyst")
        job_id = await _run_completed_job(owner_token, project_id=None)

        _sa, sa_token = await _make_user("superadmin2", "super_admin")
        res_summary = await _get(f"/api/jobs/{job_id}/summary", sa_token)
        res_download = await _get(f"/download/{job_id}?format=json", sa_token)
        assert res_summary.status_code == 403
        assert res_download.status_code == 403

    async def test_summary_and_download_use_identical_authorization(self):
        """Same rejection scenario against both routes — proves they share
        one authorization decision, not two independently-drifting ones."""
        org_a = await ensure_organization(f"OrgF-{uuid.uuid4().hex[:8]}")
        org_b = await ensure_organization(f"OrgG-{uuid.uuid4().hex[:8]}")
        owner, owner_token = await _make_user("owner", "project_admin", org_id=org_a)
        outsider, outsider_token = await _make_user("outsider", "org_admin", org_id=org_b)
        project = await _create_project(owner["id"], org_id=org_a)
        job_id = await _run_completed_job(owner_token, project_id=project["id"])

        res_summary = await _get(f"/api/jobs/{job_id}/summary", outsider_token)
        res_download = await _get(f"/download/{job_id}?format=json", outsider_token)
        assert res_summary.status_code == res_download.status_code == 403

        # And the allow-path, symmetrically, via the actual owner.
        res_summary_ok = await _get(f"/api/jobs/{job_id}/summary", owner_token)
        res_download_ok = await _get(f"/download/{job_id}?format=json", owner_token)
        assert res_summary_ok.status_code == res_download_ok.status_code == 200
