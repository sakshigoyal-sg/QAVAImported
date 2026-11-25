"""PRIV-013/014: core/data_retention.py. Temp DBs only (init_db against a
monkeypatched DB_PATH, same pattern as tests/test_event_leads.py) — never
touches data/portal.db."""
import json
import sqlite3
import time

import pytest
from cryptography.fernet import Fernet

import core.database as _database
import core.settings as _settings
from core import data_retention as dr

NOW = 2_000_000_000.0
OLD = NOW - 400 * dr.DAY
RECENT = NOW - 5 * dr.DAY


@pytest.fixture
def db(monkeypatch, tmp_path):
    import asyncio
    path = tmp_path / "retention_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    asyncio.run(_database.init_db())
    return path


def _exec(path, sql, params=()):
    with sqlite3.connect(str(path)) as c:
        c.execute(sql, params)


def _n(path, table, where="1=1"):
    with sqlite3.connect(str(path)) as c:
        return c.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]


def _telemetry(path, ts):
    _exec(path, "INSERT INTO telemetry_events (event_type, created_at) VALUES ('llm_call', ?)", (ts,))


def _webhook(path, ts, state, delivery):
    _exec(path, "INSERT INTO execution_webhook_events (source_id, delivery_id, state, received_at) "
                "VALUES ('s', ?, ?, ?)", (delivery, state, ts))


def _lead(path, ts, email="a@x.example"):
    _exec(path, "INSERT INTO event_leads (full_name, company, work_email, consent, created_at) "
                "VALUES ('', '', ?, 1, ?)", (email, ts))


def _audit(path, ts, resource=""):
    _exec(path, "INSERT INTO audit_log (event, resource_id, created_at) VALUES ('login', ?, ?)", (resource, ts))


ENV_ON = {"RETENTION_ENABLED": "true", "RETENTION_TELEMETRY_DAYS": "90",
          "RETENTION_WEBHOOK_EVENTS_DAYS": "90"}


def test_default_is_dry_run_and_policies_off(db):
    _telemetry(db, OLD)
    report = dr.run_retention(db, env={}, now=NOW)
    assert report["dry_run"] is True and report["enabled"] is False
    assert report["tables"]["telemetry_events"]["status"] == "not_configured"
    assert report["tables"]["telemetry_events"]["total_rows"] == 1
    assert _n(db, "telemetry_events") == 1


def test_dry_run_reports_counts_without_deleting(db):
    _telemetry(db, OLD)
    _telemetry(db, RECENT)
    report = dr.run_retention(db, env=ENV_ON, now=NOW)  # dry_run defaults to True
    t = report["tables"]["telemetry_events"]
    assert t["status"] == "dry_run" and t["eligible_rows"] == 1
    assert _n(db, "telemetry_events") == 2


def test_execute_without_enable_flag_deletes_nothing(db):
    _telemetry(db, OLD)
    env = dict(ENV_ON, RETENTION_ENABLED="false")
    report = dr.run_retention(db, env=env, now=NOW, dry_run=False)
    assert report["tables"]["telemetry_events"]["status"] == "disabled"
    assert _n(db, "telemetry_events") == 1


def test_execute_purges_only_old_rows_and_audits_it(db):
    _telemetry(db, OLD)
    _telemetry(db, RECENT)
    report = dr.run_retention(db, env=ENV_ON, now=NOW, dry_run=False, tables=["telemetry_events"])
    assert report["tables"]["telemetry_events"]["status"] == "purged"
    assert report["tables"]["telemetry_events"]["deleted_rows"] == 1
    assert _n(db, "telemetry_events") == 1
    assert _n(db, "audit_log", "event='data_retention_purge'") == 1


def test_webhook_in_flight_rows_are_never_purged(db):
    _webhook(db, OLD, "PROCESSED", "d1")
    _webhook(db, OLD, "PROCESSING", "d2")
    _webhook(db, OLD, "RECEIVED", "d3")
    _webhook(db, RECENT, "FAILED", "d4")
    dr.run_retention(db, env=ENV_ON, now=NOW, dry_run=False, tables=["execution_webhook_events"])
    with sqlite3.connect(str(db)) as c:
        left = {r[0] for r in c.execute("SELECT delivery_id FROM execution_webhook_events")}
    assert left == {"d2", "d3", "d4"}


def test_active_login_lock_is_never_purged(db):
    import asyncio
    from core import auth_store
    asyncio.run(auth_store.get_lock_state("x@y.example"))  # creates the table
    _exec(db, "INSERT INTO login_lockouts VALUES ('old@y.example', 1, 0, ?)", (OLD,))
    _exec(db, "INSERT INTO login_lockouts VALUES ('locked@y.example', 3, ?, ?)", (NOW + 3600, OLD))
    env = {"RETENTION_ENABLED": "true", "RETENTION_LOGIN_LOCKOUT_DAYS": "30"}
    dr.run_retention(db, env=env, now=NOW, dry_run=False, tables=["login_lockouts"])
    with sqlite3.connect(str(db)) as c:
        assert [r[0] for r in c.execute("SELECT email FROM login_lockouts")] == ["locked@y.example"]


def test_invalid_days_refused(db):
    with pytest.raises(dr.RetentionError):
        dr.run_retention(db, env={"RETENTION_TELEMETRY_DAYS": "-1"}, now=NOW)


# ── append-only tables ──────────────────────────────────────────────────────


def test_fresh_database_already_has_the_authorized_trigger(db):
    # PRIV-028 (2026-11-24): init_db() now creates the conditional, authorization-gated
    # trigger directly — a brand-new environment no longer needs apply_trigger_migration
    # run against it by hand. Running retention against a fresh DB therefore behaves the
    # same as after a migration: event_leads purges outright (not archive-required),
    # audit_log reports the already-covered archive_key_missing status (not blocked).
    with sqlite3.connect(str(db)) as c:
        assert dr.delete_guard_state(c, "audit_log") == "authorized"
        assert dr.delete_guard_state(c, "event_leads") == "authorized"
    _lead(db, OLD)
    _audit(db, OLD)
    env = {"RETENTION_ENABLED": "true", "RETENTION_EVENT_LEADS_DAYS": "30",
           "RETENTION_AUDIT_LOG_DAYS": "30"}
    report = dr.run_retention(db, env=env, now=NOW, dry_run=False, tables=["event_leads", "audit_log"])
    assert report["tables"]["event_leads"]["status"] == "purged"
    assert report["tables"]["audit_log"]["status"] == "archive_key_missing"
    # The original old row survives (audit_log itself wasn't purged); a second row is the
    # data_retention_purge entry the event_leads purge above appended.
    assert _n(db, "event_leads") == 0 and _n(db, "audit_log") == 2


def test_migration_requires_approval(db):
    with pytest.raises(dr.RetentionError):
        dr.apply_trigger_migration(db)


def test_migrated_triggers_still_block_ad_hoc_deletes(db):
    _lead(db, OLD)
    _audit(db, OLD)
    dr.apply_trigger_migration(db, approved=True)
    for table in ("event_leads", "audit_log"):
        with pytest.raises(sqlite3.IntegrityError):
            _exec(db, f"DELETE FROM {table}")
    with pytest.raises(sqlite3.IntegrityError):
        _exec(db, "UPDATE audit_log SET event='x'")  # no-update trigger untouched
    # init_db re-run must not resurrect the unconditional trigger.
    import asyncio
    asyncio.run(_database.init_db())
    with sqlite3.connect(str(db)) as c:
        assert dr.delete_guard_state(c, "audit_log") == "authorized"
        assert dr.delete_guard_state(c, "event_leads") == "authorized"


def test_authorization_table_is_append_only(db):
    dr.apply_trigger_migration(db, approved=True)
    _exec(db, "INSERT INTO retention_authorizations (table_name, reason, created_at) "
              "VALUES ('event_leads','retention',1)")
    with pytest.raises(sqlite3.IntegrityError):
        _exec(db, "DELETE FROM retention_authorizations")


def test_event_leads_retention_after_migration(db):
    _lead(db, OLD, "old@x.example")
    _lead(db, RECENT, "new@x.example")
    dr.apply_trigger_migration(db, approved=True)
    env = {"RETENTION_ENABLED": "true", "RETENTION_EVENT_LEADS_DAYS": "180"}
    report = dr.run_retention(db, env=env, now=NOW, dry_run=False, tables=["event_leads"])
    assert report["tables"]["event_leads"]["status"] == "purged"
    with sqlite3.connect(str(db)) as c:
        assert [r[0] for r in c.execute("SELECT work_email FROM event_leads")] == ["new@x.example"]


def test_audit_log_needs_archive_key(db):
    _audit(db, OLD)
    dr.apply_trigger_migration(db, approved=True)
    env = {"RETENTION_ENABLED": "true", "RETENTION_AUDIT_LOG_DAYS": "30"}
    report = dr.run_retention(db, env=env, now=NOW, dry_run=False, tables=["audit_log"])
    assert report["tables"]["audit_log"]["status"] == "archive_key_missing"
    assert _n(db, "audit_log") == 1


def test_audit_log_archived_encrypted_and_verified_before_delete(db, tmp_path):
    for i in range(3):
        _audit(db, OLD + i, f"old{i}")
    _audit(db, RECENT, "recent")
    dr.apply_trigger_migration(db, approved=True)
    key = Fernet.generate_key()
    key_file = tmp_path / "archive.key"
    key_file.write_bytes(key)
    env = {"RETENTION_ENABLED": "true", "RETENTION_AUDIT_LOG_DAYS": "30",
           "RETENTION_ARCHIVE_KEY_FILE": str(key_file)}
    adir = tmp_path / "archives"
    report = dr.run_retention(db, env=env, now=NOW, dry_run=False, tables=["audit_log"], archive_dir=adir)
    t = report["tables"]["audit_log"]
    assert t["status"] == "purged" and t["deleted_rows"] == 3
    # Recent row kept, plus the purge record itself.
    with sqlite3.connect(str(db)) as c:
        events = sorted(r[0] for r in c.execute("SELECT event FROM audit_log"))
    assert events == ["data_retention_purge", "login"]
    # Archive decrypts to exactly the purged rows and is not plaintext on disk.
    enc = adir / t["archive"]["archive_file"]
    assert b"old0" not in enc.read_bytes()
    rows = [json.loads(line) for line in Fernet(key).decrypt(enc.read_bytes()).decode().splitlines()]
    assert [r["resource_id"] for r in rows] == ["old0", "old1", "old2"]
    assert oct(enc.stat().st_mode & 0o777) == "0o600"


def test_audit_purge_stops_at_first_young_row(db, tmp_path):
    # id order and time order disagree: id 2 is recent, so only id 1 may go.
    _audit(db, OLD, "a")
    _audit(db, RECENT, "b")
    _audit(db, OLD, "c")
    dr.apply_trigger_migration(db, approved=True)
    key_file = tmp_path / "k"
    key_file.write_bytes(Fernet.generate_key())
    env = {"RETENTION_ENABLED": "true", "RETENTION_AUDIT_LOG_DAYS": "30",
           "RETENTION_ARCHIVE_KEY_FILE": str(key_file)}
    dr.run_retention(db, env=env, now=NOW, dry_run=False, tables=["audit_log"], archive_dir=tmp_path / "a")
    with sqlite3.connect(str(db)) as c:
        left = [r[0] for r in c.execute("SELECT resource_id FROM audit_log WHERE event='login' ORDER BY id")]
    assert left == ["b", "c"]


# ── erasure requests ───────────────────────────────────────────────────────


def test_erasure_is_dry_run_by_default(db):
    _lead(db, RECENT, "p@x.example")
    r = dr.erase_event_leads("P@x.example", db)
    assert r["status"] == "dry_run" and r["matched_rows"] == 1
    assert _n(db, "event_leads") == 1


def test_erasure_works_on_a_fresh_database_without_a_separate_migration(db):
    # PRIV-028: a fresh DB already carries the authorization-gated trigger, so an
    # erasure request no longer needs apply_trigger_migration run first.
    _lead(db, RECENT, "p@x.example")
    r = dr.erase_event_leads("p@x.example", db, dry_run=False)
    assert r["status"] == "erased" and r["deleted_rows"] == 1
    assert _n(db, "event_leads") == 0


def test_erasure_after_migration_deletes_only_that_person_and_reports_audit_refs(db):
    _lead(db, RECENT, "p@x.example")
    _lead(db, RECENT, "q@x.example")
    _audit(db, RECENT, "p@x.example")  # what EVENT_LEAD_CAPTURED writes today
    dr.apply_trigger_migration(db, approved=True)
    r = dr.erase_event_leads("p@x.example", db, dry_run=False, requested_by="DSAR-1")
    assert r["status"] == "erased" and r["deleted_rows"] == 1
    assert r["audit_references"] == 1
    with sqlite3.connect(str(db)) as c:
        assert [x[0] for x in c.execute("SELECT work_email FROM event_leads")] == ["q@x.example"]
        purge = c.execute("SELECT metadata_json FROM audit_log WHERE event='data_retention_purge'").fetchone()[0]
    assert "p@x.example" not in purge  # the erasure record never re-stores the email


def test_rollback_restores_unconditional_triggers(db):
    dr.apply_trigger_migration(db, approved=True)
    dr.rollback_trigger_migration(db, approved=True)
    with sqlite3.connect(str(db)) as c:
        assert dr.delete_guard_state(c, "audit_log") == "unconditional"
        assert dr.delete_guard_state(c, "event_leads") == "unconditional"


def test_cli_dry_run_runs(db, capsys):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "apply_retention", Path(__file__).resolve().parent.parent / "scripts" / "apply_retention.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(["--db", str(db)]) == 0
    assert "DRY RUN" in capsys.readouterr().out
    assert mod.main(["--print-migration-sql"]) == 0
    assert "retention_authorizations" in capsys.readouterr().out


# ── PRIV-010: lifecycle sweeps (job_history, chat sessions, client docs) ────


def _job_history(path, ts, user_id=1):
    with sqlite3.connect(str(path)) as c:
        if c.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone() is None:
            c.execute("INSERT INTO users (id, email, username, hashed_pw, created_at) VALUES (?,?,?,?,?)",
                      (user_id, f"u{ts}@x.example", "u", "x", ts))
        c.execute("INSERT INTO job_history (job_id, user_id, job_type, status, created_at) "
                  "VALUES (?, ?, 'test_generation', 'complete', ?)", (f"job-{ts}", user_id, ts))


def _chat_session(path, ts):
    with sqlite3.connect(str(path)) as c:
        if c.execute("SELECT 1 FROM users WHERE id=1").fetchone() is None:
            c.execute("INSERT INTO users (id, email, username, hashed_pw, created_at) VALUES (1,?,?,?,?)",
                      (f"chatuser{ts}@x.example", "u", "x", ts))
        c.execute("INSERT INTO copilot_chat_sessions (user_id, title, created_at, updated_at) "
                  "VALUES (1, 'x', ?, ?)", (ts, ts))
        sid = c.execute("SELECT id FROM copilot_chat_sessions ORDER BY id DESC LIMIT 1").fetchone()[0]
        c.execute("INSERT INTO copilot_chat_messages (session_id, role, content, created_at) "
                  "VALUES (?, 'user', 'hi', ?)", (sid, ts))
    return sid


def test_lifecycle_sweep_unconfigured_keeps_everything(db):
    _job_history(db, OLD)
    report = dr.run_lifecycle_sweep(db, dry_run=False, env={"RETENTION_ENABLED": "true"}, now=NOW)
    assert report["tables"]["job_history"]["status"] == "not_configured"
    assert _n(db, "job_history") == 1


def test_lifecycle_sweep_job_history_deletes_old_rows(db):
    _job_history(db, OLD, user_id=1)
    _job_history(db, RECENT, user_id=1)
    env = {"RETENTION_ENABLED": "true", "RETENTION_JOB_HISTORY_DAYS": "90"}
    report = dr.run_lifecycle_sweep(db, dry_run=False, env=env, now=NOW)
    assert report["tables"]["job_history"]["status"] == "purged"
    assert report["tables"]["job_history"]["deleted_rows"] == 1
    assert _n(db, "job_history") == 1
    with sqlite3.connect(str(db)) as c:
        row = c.execute("SELECT metadata_json FROM audit_log WHERE event='data_retention_purge' "
                         "ORDER BY id DESC LIMIT 1").fetchone()
    assert json.loads(row[0])["table"] == "job_history"


def test_lifecycle_sweep_dry_run_by_default_does_not_delete(db):
    _job_history(db, OLD)
    env = {"RETENTION_ENABLED": "true", "RETENTION_JOB_HISTORY_DAYS": "90"}
    report = dr.run_lifecycle_sweep(db, env=env, now=NOW)  # dry_run default True
    assert report["dry_run"] is True
    assert _n(db, "job_history") == 1


def test_lifecycle_sweep_chat_cascades_to_messages(db):
    sid_old = _chat_session(db, OLD)
    sid_new = _chat_session(db, RECENT)
    env = {"RETENTION_ENABLED": "true", "RETENTION_CHAT_DAYS": "90"}
    report = dr.run_lifecycle_sweep(db, dry_run=False, env=env, now=NOW)
    assert report["tables"]["copilot_chat_sessions"]["deleted_rows"] == 1
    assert _n(db, "copilot_chat_sessions", f"id={sid_old}") == 0
    assert _n(db, "copilot_chat_messages", f"session_id={sid_old}") == 0
    assert _n(db, "copilot_chat_sessions", f"id={sid_new}") == 1
    assert _n(db, "copilot_chat_messages", f"session_id={sid_new}") == 1


def test_lifecycle_sweep_client_documents_removes_file(db, tmp_path):
    f = tmp_path / "doc.txt"
    f.write_text("customer content")
    with sqlite3.connect(str(db)) as c:
        c.execute("INSERT INTO copilot_projects (id, user_id, name, created_at) VALUES (1, 1, 'p', 0)")
        c.execute("INSERT INTO users (id, email, username, hashed_pw, created_at) VALUES (1, 'a@b.c','u','x',0)")
        c.execute("INSERT INTO copilot_client_documents (project_id, user_id, name, file_path, uploaded_at) "
                   "VALUES (1, 1, 'doc.txt', ?, ?)", (str(f), OLD))
    env = {"RETENTION_ENABLED": "true", "RETENTION_CLIENT_DOCS_DAYS": "90"}
    report = dr.run_lifecycle_sweep(db, dry_run=False, env=env, now=NOW)
    assert report["tables"]["copilot_client_documents"]["deleted_rows"] == 1
    assert _n(db, "copilot_client_documents") == 0
    assert not f.exists()


# ── PRIV-009: KB expires_at purge ────────────────────────────────────────────


def _kb_with_expiry(tmp_path, monkeypatch, kb_id, expires_at):
    from core.knowledge_base import KnowledgeBase
    monkeypatch.setattr("core.knowledge_base.KB_DIR", tmp_path)
    monkeypatch.setattr("core.knowledge_base.SUBDIR_TG", tmp_path / "test_generation")
    monkeypatch.setattr("core.knowledge_base.SUBDIR_IA", tmp_path / "impact_analysis")
    monkeypatch.setattr("core.knowledge_base.SUBDIR_VA", tmp_path / "video_analysis")
    monkeypatch.setattr("core.knowledge_base.SUBDIR_TR", tmp_path / "training")
    sub = tmp_path / "test_generation"
    sub.mkdir(parents=True, exist_ok=True)
    entry = {"kb_id": kb_id, "entry_type": "test_generation",
             "created_at": "2020-01-01T00:00:00+00:00", "expires_at": expires_at,
             "meta": {}, "summary": {}, "keywords": [], "recommended_actions": [],
             "regression_test_areas": [], "scope_level": "global", "provenance_status": "verified"}
    (sub / f"kb_{kb_id[:8]}_test.json").write_text(json.dumps(entry))
    return KnowledgeBase(), sub / f"kb_{kb_id[:8]}_test.json"


def test_kb_purge_expired_dry_run_reports_without_deleting(tmp_path, monkeypatch):
    expired_at = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 200 * 86400))
    kb, path = _kb_with_expiry(tmp_path, monkeypatch, "11111111-aaaa-bbbb-cccc-111111111111", expired_at)

    report = kb.purge_expired(grace_days=30)
    assert report["dry_run"] is True
    assert report["deleted"] == 0
    assert len(report["matched"]) == 1
    assert path.exists()

    report2 = kb.purge_expired(grace_days=30, dry_run=False)
    assert report2["deleted"] == 1
    assert not path.exists()


def test_kb_purge_expired_respects_grace_period(tmp_path, monkeypatch):
    # Expired only 5 days ago — inside a 30-day grace period
    expired_at = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 5 * 86400))
    kb, path = _kb_with_expiry(tmp_path, monkeypatch, "22222222-aaaa-bbbb-cccc-222222222222", expired_at)

    report = kb.purge_expired(grace_days=30, dry_run=False)
    assert report["deleted"] == 0
    assert path.exists()
