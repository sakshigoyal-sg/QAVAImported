"""PRIV-007 — scripts/export_subject_data.py. Isolated temp DB only (same
pattern as tests/test_event_leads.py / tests/test_regression_suite_lineage.py)
— never touches data/portal.db."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

import core.database as _database
import core.settings as _settings
from core.audit import AuditEvent, audit_log
from core.database import (
    create_chat_session,
    create_event_lead,
    create_user_with_role,
    ensure_organization,
    init_db,
    save_chat_message,
    upsert_job,
)

pytestmark = pytest.mark.anyio

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "export_subject_data.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("export_subject_data", _SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_export_subject_data_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


class _FakeJob:
    """Minimal stand-in for app.Job — just enough for upsert_job()."""
    def __init__(self, job_id, job_type="test_generation", status="complete"):
        self.job_id = job_id
        self.job_type = job_type
        self.status = status
        self.progress = 100
        self.message = "done"
        self.error = None
        self.created_at = 1_700_000_000.0
        self.completed_at = 1_700_000_100.0
        self.params = {}
        self.stats = {}
        self.output_excel_path = None
        self.output_json_path = None
        self.output_word_path = None
        self.output_pdf_path = None


async def test_export_includes_user_org_jobs_chats_leads_and_audit():
    mod = _load_script()
    org = await ensure_organization("Acme Org")
    user = await create_user_with_role("subject@example.com", "Subject", "not-a-real-hash",
                                        role="analyst", org_id=org)

    await upsert_job(_FakeJob("job-1"), user["id"])

    session = await create_chat_session(user["id"], None, title="Chat 1")
    await save_chat_message(session["id"], "user", "hello there")

    await create_event_lead(full_name="Subject Name", company="Acme", work_email="subject@example.com",
                             industries=["Manufacturing"], pillars=["SCM"], modules=["Inventory"],
                             consent=True, shown_change_ids=[], campaign_source="test", ip_hash="deadbeef")

    audit_log(AuditEvent.LOGIN, user_id=user["id"])

    report = await mod._collect("Subject@Example.com ")  # case/whitespace tolerant

    assert report["user"]["id"] == user["id"]
    assert "hashed_pw" not in report["user"]
    assert report["organization"]["name"] == "Acme Org"
    assert len(report["job_history"]) == 1
    assert report["job_history"][0]["job_id"] == "job-1"
    assert len(report["chat_sessions"]) == 1
    assert report["chat_sessions"][0]["messages"][0]["content"] == "hello there"
    assert len(report["event_leads"]) == 1
    assert report["event_leads"][0]["company"] == "Acme"
    assert any(r["event"] == "login" for r in report["audit_log"])


async def test_export_for_unknown_email_reports_no_user_but_checks_leads():
    mod = _load_script()
    await create_event_lead(full_name="Ghost", company="Nowhere Inc", work_email="ghost@example.com",
                             industries=[], pillars=[], modules=[], consent=True, shown_change_ids=[],
                             campaign_source="test", ip_hash="cafebabe")
    report = await mod._collect("ghost@example.com")
    assert report["user"] is None
    assert len(report["event_leads"]) == 1


async def test_export_rejects_invalid_email():
    mod = _load_script()
    with pytest.raises(SystemExit):
        await mod._collect("not-an-email")


async def test_cli_writes_json_file(tmp_path):
    import asyncio
    mod = _load_script()
    await create_user_with_role("clitest@example.com", "CLI Test", "not-a-real-hash", role="analyst")
    out_dir = tmp_path / "out"
    # main() calls asyncio.run() internally; run it off-thread so it doesn't
    # collide with the event loop this (async) test is already running on.
    rc = await asyncio.to_thread(mod.main, ["clitest@example.com", "--out", str(out_dir)])
    assert rc == 0
    files = list(out_dir.glob("subject_export_*.json"))
    assert len(files) == 1
    data = json.loads(files[0].read_text())
    assert data["user"]["email"] == "clitest@example.com"
    assert "hashed_pw" not in data["user"]
