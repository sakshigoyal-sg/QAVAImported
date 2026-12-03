"""
SEC-082 — /kb/upload and /api/kb/smart-ingest store every entry for a verified
project (or, for platform administrators only, as an explicit global entry).

Before: both routes were privileged-only and saved entries with no project_id
and scope_level="project", so under tenant scoping no tenant could retrieve
them. Isolated temp DB + temp KB dirs; never touches data/portal.db.
"""
import uuid

import httpx
import pytest

import app as _app
import core.database as _database
import core.kb_eligibility as _elig
import core.knowledge_base as _kb_module
import core.settings as _settings
from core.auth import create_access_token
from core.database import add_project_member, create_project, create_user_with_role, init_db

pytestmark = pytest.mark.anyio

CSV = (b"TC ID,Test Case Name,Test Type,Priority,Steps,Expected Result\n"
       b"TC-001,Create supplier invoice,Positive,P1,Open Payables,Invoice saved\n")


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "kb_upload_scope.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    for name, sub in (("SUBDIR_TG", "test_generation"), ("SUBDIR_IA", "impact_analysis"),
                      ("SUBDIR_VA", "video_analysis"), ("SUBDIR_TR", "training"), ("SUBDIR_RQ", "review_queue")):
        monkeypatch.setattr(_kb_module, name, tmp_path / "kb" / sub)
    monkeypatch.setattr(_elig, "OVERRIDES_FILE", tmp_path / "overrides.json")
    monkeypatch.setattr(_app, "_user_request_times", {})
    await init_db()
    _database.init_kb_index()
    yield


async def _user(role: str) -> dict:
    u = await create_user_with_role(f"{role}-{uuid.uuid4().hex[:8]}@example.com", role, "not-a-real-hash", role=role)
    u["token"] = create_access_token(u["id"], u["email"])
    return u


async def _upload(user: dict, data: dict):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        return await c.post(
            "/kb/upload",
            headers={"Authorization": f"Bearer {user['token']}"},
            data={"entry_type": "test_cases", "module": "Payables", **data},
            files={"file": ("cases.csv", CSV, "text/csv")},
        )


def _training_entries():
    return list(_app.kb._load_all("training"))


async def test_member_upload_is_stored_for_that_project_only():
    owner = await _user("analyst")
    member = await _user("analyst")
    project = await create_project(owner["id"], f"P-{uuid.uuid4().hex[:6]}", "Client", [])
    other = await create_project(owner["id"], f"Q-{uuid.uuid4().hex[:6]}", "Client", [])
    await add_project_member(project["id"], member["id"], role="analyst", invited_by=owner["id"])

    resp = await _upload(member, {"project_id": str(project["id"])})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["scope_level"] == "project" and body["project_id"] == str(project["id"])

    entries = _training_entries()
    assert len(entries) == 1
    entry = entries[0]
    assert entry["project_id"] == str(project["id"])
    assert entry["scope_level"] == "project" and entry["provenance_status"] == "resolved"
    # retrievable by that project, not by another one
    assert _app.kb._entry_in_scope(entry, str(project["id"])) is True
    assert _app.kb._entry_in_scope(entry, str(other["id"])) is False
    assert [e["kb_id"] for e in _app.kb.list_entries("training", [str(project["id"])])] == [entry["kb_id"]]
    assert _app.kb.list_entries("training", [str(other["id"])]) == []


async def test_non_member_upload_is_forbidden():
    owner = await _user("analyst")
    outsider = await _user("analyst")
    project = await create_project(owner["id"], f"P-{uuid.uuid4().hex[:6]}", "Client", [])
    resp = await _upload(outsider, {"project_id": str(project["id"])})
    assert resp.status_code == 403
    assert _training_entries() == []


async def test_viewer_member_cannot_write():
    owner = await _user("analyst")
    viewer = await _user("viewer")
    project = await create_project(owner["id"], f"P-{uuid.uuid4().hex[:6]}", "Client", [])
    await add_project_member(project["id"], viewer["id"], role="viewer", invited_by=owner["id"])
    resp = await _upload(viewer, {"project_id": str(project["id"])})
    assert resp.status_code == 403


async def test_no_project_as_non_admin_is_422():
    user = await _user("analyst")
    resp = await _upload(user, {})
    assert resp.status_code == 422
    assert "project" in resp.json()["detail"].lower()
    assert _training_entries() == []


async def test_admin_global_upload_is_explicitly_global():
    admin = await _user("super_admin")
    resp = await _upload(admin, {})
    assert resp.status_code == 200, resp.text
    assert resp.json()["scope_level"] == "global"
    entry = _training_entries()[0]
    assert entry["scope_level"] == "global" and entry["project_id"] is None
    assert entry["provenance_status"] == "resolved"
    assert _app.kb._entry_in_scope(entry, "12345") is True


async def test_smart_ingest_no_project_as_non_admin_is_422_before_any_llm_call(monkeypatch):
    called = []
    import agent.document_memory_agent as dma
    monkeypatch.setattr(dma.DocumentMemoryAgent, "analyze_document", lambda *a, **k: called.append(1) or {})
    user = await _user("analyst")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        resp = await c.post("/api/kb/smart-ingest", headers={"Authorization": f"Bearer {user['token']}"},
                            files={"file": ("notes.txt", b"hello", "text/plain")})
    assert resp.status_code == 422
    assert called == []


def test_internal_caller_without_project_is_quarantined_not_silently_resolved(tmp_path):
    kb_id = _app.kb.save_training_upload("test_cases", "Payables", "x.csv", [], "", [])
    entry = next(e for e in _training_entries() if e["kb_id"] == kb_id)
    assert entry["provenance_status"] == "quarantined"


async def test_agent_draft_upload_is_quarantined_not_global():
    """CR-53: an upload flagged as_draft (what the autonomous agent sends) is held for review even
    when the caller is a platform administrator who could otherwise write a global entry."""
    admin = await _user("super_admin")
    resp = await _upload(admin, {"as_draft": "true"})
    assert resp.status_code == 200, resp.text
    entries = _training_entries()
    assert len(entries) == 1
    assert entries[0]["scope_level"] == "project"
    assert entries[0]["provenance_status"] == "quarantined"
    assert not entries[0].get("project_id")


async def test_draft_upload_still_needs_the_create_permission():
    viewer = await _user("viewer")
    resp = await _upload(viewer, {"as_draft": "true"})
    assert resp.status_code == 403


async def test_portal_client_uploads_json_and_text_as_quarantined_drafts():
    from agent.portal_client import PortalClient

    admin = await _user("super_admin")
    portal = PortalClient("http://test", admin["email"], "")
    portal._token = admin["token"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app)) as client:
        portal._client = client
        imported = await portal.upload_kb_json("test_generation", {"meta": {}, "test_cases": []})
        uploaded = await portal.upload_kb_text("Draft process", "Review the invoice before posting.", module="Payables")

    assert imported["provenance_status"] == "quarantined"
    entry = next(e for e in _training_entries() if e["kb_id"] == uploaded["kb_id"])
    assert entry["provenance_status"] == "quarantined"
    assert not entry.get("project_id")
