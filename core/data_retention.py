"""Time-based data retention for tables that otherwise grow forever (PRIV-013, PRIV-014).

Safe by default, on three levels:

1. **Dry run is the default.** ``run_retention()`` only counts unless called
   with ``dry_run=False`` *and* ``RETENTION_ENABLED=true``.
2. **Every policy is off until configured.** A table is only eligible once its
   ``RETENTION_*_DAYS`` env var is set to a positive number. No retention
   period is hard-coded: the periods are a Legal / data-owner decision
   (see docs/security/privacy-data-governance-tracker.md, PRIV-013/014).
3. **Append-only tables stay append-only.** ``audit_log`` and ``event_leads``
   carry ``BEFORE DELETE ... RAISE(ABORT)`` triggers (core/database.py
   init_db). This module never drops or edits a trigger. Until the approved
   migration in ``PROPOSED_TRIGGER_MIGRATION_SQL`` is applied, those tables
   are reported as ``blocked_by_trigger``. After it, a delete is allowed only
   for rows covered by a row in the append-only ``retention_authorizations``
   table, which this module writes immediately before deleting:
     * ``audit_log`` — only rows older than the configured period, only after
       they were exported to an encrypted archive that was read back and
       verified (row count + sha256), and only as one contiguous id range.
     * ``event_leads`` — older than the configured period, or one person's
       rows on an erasure request (``erase_event_leads``).
   Every real purge also appends a ``data_retention_purge`` audit_log row.

SQLite only: every table here lives in the SQLITE-backed SYSTEM/GOVERNANCE/JOBS
domains (core/repository.py). The module refuses to run if any of those
domains has been switched to another backend, rather than silently purging
a stale local copy.

Usage: ``scripts/apply_retention.py`` (dry run unless ``--execute``).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

DAY = 86400.0
_BATCH = 5000

# ── policies ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class RetentionPolicy:
    table: str
    time_column: str
    env_var: str
    # Extra SQL restricting which old rows may go (e.g. only finished webhook
    # deliveries). Uses named parameter :now only.
    extra_where: str = ""
    # Append-only table guarded by a no-DELETE trigger.
    protected: bool = False
    # Rows must be exported to a verified encrypted archive before deletion.
    archive_required: bool = False
    contains_personal_data: bool = False
    note: str = ""


POLICIES: Dict[str, RetentionPolicy] = {p.table: p for p in (
    RetentionPolicy(
        "telemetry_events", "created_at", "RETENTION_TELEMETRY_DAYS",
        contains_personal_data=True,
        note="LLM usage/cost per user_id + project; error text may echo provider messages. "
             "Cost dashboards and the daily-cost cap only need recent rows."),
    RetentionPolicy(
        "execution_webhook_events", "received_at", "RETENTION_WEBHOOK_EVENTS_DAYS",
        extra_where="state IN ('PROCESSED','FAILED','REJECTED')",
        note="Delivery lifecycle/idempotency record. In-flight rows (RECEIVED/PROCESSING) are "
             "never purged. A provider retry older than the period would be processed again."),
    RetentionPolicy(
        "copilot_ingestion_logs", "started_at", "RETENTION_INGESTION_LOGS_DAYS",
        extra_where="completed_at IS NOT NULL",
        note="Ingestion run statistics; no personal data."),
    RetentionPolicy(
        "login_lockouts", "last_failed_at", "RETENTION_LOGIN_LOCKOUT_DAYS",
        extra_where="locked_until <= :now",
        contains_personal_data=True,
        note="Holds every email (including mistyped/unknown ones) that failed a login. "
             "Active locks are never purged."),
    RetentionPolicy(
        "event_leads", "created_at", "RETENTION_EVENT_LEADS_DAYS",
        protected=True, contains_personal_data=True,
        note="Event booth leads (work email, optional name/company, ip_hash). "
             "Append-only trigger; needs the approved migration."),
    RetentionPolicy(
        "audit_log", "created_at", "RETENTION_AUDIT_LOG_DAYS",
        protected=True, archive_required=True, contains_personal_data=True,
        note="Security audit trail; LOGIN/LOGIN_FAILED/EVENT_LEAD_CAPTURED rows carry emails. "
             "Archived (encrypted, verified) before deletion; append-only trigger."),
)}

_SQLITE_DOMAINS = ("system", "governance", "jobs")


class RetentionError(RuntimeError):
    """Refusal with a message safe to print."""


# ── trigger migration (APPROVAL REQUIRED — never applied automatically) ──────

RETENTION_AUTHORIZATIONS_DDL = """
CREATE TABLE IF NOT EXISTS retention_authorizations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    table_name      TEXT    NOT NULL CHECK (table_name IN ('audit_log', 'event_leads')),
    reason          TEXT    NOT NULL CHECK (reason IN ('retention', 'erasure_request')),
    max_row_id      INTEGER,
    row_id          INTEGER,
    archive_sha256  TEXT    NOT NULL DEFAULT '',
    authorized_by   TEXT    NOT NULL DEFAULT '',
    created_at      REAL    NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trg_retention_auth_no_update
BEFORE UPDATE ON retention_authorizations
BEGIN
    SELECT RAISE(ABORT, 'retention_authorizations is append-only');
END;
CREATE TRIGGER IF NOT EXISTS trg_retention_auth_no_delete
BEFORE DELETE ON retention_authorizations
BEGIN
    SELECT RAISE(ABORT, 'retention_authorizations is append-only');
END;
"""

# Same trigger NAMES as init_db, so init_db's `CREATE TRIGGER IF NOT EXISTS`
# does not re-create the unconditional version on the next start.
PROPOSED_TRIGGER_MIGRATION_SQL = "BEGIN;\n" + RETENTION_AUTHORIZATIONS_DDL + """
DROP TRIGGER IF EXISTS trg_audit_log_no_delete;
CREATE TRIGGER trg_audit_log_no_delete
BEFORE DELETE ON audit_log
WHEN NOT EXISTS (
    SELECT 1 FROM retention_authorizations a
    WHERE a.table_name = 'audit_log' AND a.reason = 'retention'
      AND a.archive_sha256 != '' AND OLD.id <= a.max_row_id
)
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only — rows are deleted only by an archived retention run');
END;
DROP TRIGGER IF EXISTS trg_event_leads_no_delete;
CREATE TRIGGER trg_event_leads_no_delete
BEFORE DELETE ON event_leads
WHEN NOT EXISTS (
    SELECT 1 FROM retention_authorizations a
    WHERE a.table_name = 'event_leads'
      AND ((a.reason = 'retention' AND OLD.id <= a.max_row_id)
        OR (a.reason = 'erasure_request' AND a.row_id = OLD.id))
)
BEGIN
    SELECT RAISE(ABORT, 'event_leads is append-only — rows are deleted only by retention or an erasure request');
END;
COMMIT;
"""

# Restores init_db's original unconditional triggers. Leaves
# retention_authorizations in place (it is the permanent record of what was
# purged and why). Deleted rows are NOT restored by this — the audit archives
# (and normal DB backups) are the recovery path.
TRIGGER_ROLLBACK_SQL = """
BEGIN;
DROP TRIGGER IF EXISTS trg_audit_log_no_delete;
CREATE TRIGGER trg_audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only — rows are never deleted');
END;
DROP TRIGGER IF EXISTS trg_event_leads_no_delete;
CREATE TRIGGER trg_event_leads_no_delete
BEFORE DELETE ON event_leads
BEGIN
    SELECT RAISE(ABORT, 'event_leads is append-only — rows are never deleted');
END;
COMMIT;
"""


def apply_trigger_migration(db_path: Path, *, approved: bool = False) -> None:
    """Apply PROPOSED_TRIGGER_MIGRATION_SQL. Destructive schema change —
    requires ``approved=True`` (Shailesh's explicit sign-off). Tests use temp DBs."""
    if not approved:
        raise RetentionError("Trigger migration needs explicit approval (approved=True).")
    with sqlite3.connect(str(db_path)) as conn:
        conn.executescript(PROPOSED_TRIGGER_MIGRATION_SQL)


def rollback_trigger_migration(db_path: Path, *, approved: bool = False) -> None:
    if not approved:
        raise RetentionError("Trigger rollback needs explicit approval (approved=True).")
    with sqlite3.connect(str(db_path)) as conn:
        conn.executescript(TRIGGER_ROLLBACK_SQL)


# ── helpers ──────────────────────────────────────────────────────────────────


def _env_true(env: Mapping[str, str], key: str) -> bool:
    return str(env.get(key, "")).strip().lower() in ("1", "true", "yes", "on")


def configured_days(policy: RetentionPolicy, env: Optional[Mapping[str, str]] = None) -> Optional[float]:
    env = os.environ if env is None else env
    raw = str(env.get(policy.env_var, "")).strip()
    if not raw:
        return None
    try:
        days = float(raw)
    except ValueError as _err:
        raise RetentionError(f"{policy.env_var} must be a number of days") from _err
    if days <= 0:
        raise RetentionError(f"{policy.env_var} must be positive")
    return days


def _default_db_path() -> Path:
    from core import database as _db
    return Path(_db.DB_PATH)


def _check_backends() -> None:
    try:
        from core.settings import settings
        m = settings.database_backend_map
    except Exception:  # settings unavailable (isolated tooling): nothing to check
        return
    bad = [d for d in _SQLITE_DOMAINS if m.get(d, "sqlite") != "sqlite"]
    if bad:
        raise RetentionError(f"Retention supports SQLite only; domain(s) {bad} use another backend")


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def delete_guard_state(conn: sqlite3.Connection, table: str) -> str:
    """'none' (no delete trigger), 'unconditional' (init_db's original — blocks
    every delete), or 'authorized' (the migrated, authorization-gated trigger)."""
    rows = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='trigger' AND tbl_name=? AND sql LIKE '%BEFORE DELETE%'",
        (table,)).fetchall()
    if not rows:
        return "none"
    if all("retention_authorizations" in (r[0] or "") for r in rows):
        return "authorized"
    return "unconditional"


def _where(policy: RetentionPolicy) -> str:
    w = f"{policy.time_column} < :cutoff"
    if policy.extra_where:
        w += f" AND ({policy.extra_where})"
    return w


def _count(conn, sql: str, params: dict) -> int:
    return int(conn.execute(sql, params).fetchone()[0])


def _audit(conn: sqlite3.Connection, metadata: dict) -> None:
    """Record a purge in audit_log on the same connection/transaction."""
    if not _table_exists(conn, "audit_log"):
        return
    conn.execute(
        "INSERT INTO audit_log (event, user_id, project_id, resource_id, metadata_json, created_at) "
        "VALUES (?,?,?,?,?,?)",
        ("data_retention_purge", 0, "", metadata.get("table", ""), json.dumps(metadata, sort_keys=True),
         time.time()))


# ── audit archive ────────────────────────────────────────────────────────────


def _load_archive_fernet(env: Mapping[str, str]):
    """Archive key: RETENTION_ARCHIVE_KEY_FILE (a Fernet key file, 0600).
    Deliberately separate from data/.fernet_key so an archive can be handed to
    whoever holds the legal hold without also handing over every platform secret."""
    from cryptography.fernet import Fernet
    path = str(env.get("RETENTION_ARCHIVE_KEY_FILE", "")).strip()
    if not path:
        raise RetentionError("RETENTION_ARCHIVE_KEY_FILE is not set; audit_log cannot be archived")
    key = Path(path).read_bytes().strip()
    return Fernet(key)


def archive_audit_rows(conn: sqlite3.Connection, max_row_id: int, out_dir: Path, fernet) -> dict:
    """Export audit_log rows with id <= max_row_id to an encrypted JSONL file,
    read it back, decrypt and verify (count + plaintext sha256). Returns a
    manifest; raises RetentionError if verification fails (nothing is deleted)."""
    cur = conn.execute(
        "SELECT id, event, user_id, project_id, resource_id, metadata_json, created_at "
        "FROM audit_log WHERE id <= ? ORDER BY id", (max_row_id,))
    cols = [c[0] for c in cur.description]
    lines = [json.dumps(dict(zip(cols, r)), sort_keys=True, ensure_ascii=False) for r in cur.fetchall()]
    plaintext = ("\n".join(lines) + "\n").encode("utf-8") if lines else b""
    count = len(lines)
    if count == 0:
        raise RetentionError("nothing to archive")
    min_id = json.loads(lines[0])["id"]
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    base = out_dir / f"audit_log_{min_id}-{max_row_id}_{stamp}"
    enc_path = base.with_suffix(".jsonl.enc")
    token = fernet.encrypt(plaintext)
    fd = os.open(str(enc_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(token)
    plain_sha = hashlib.sha256(plaintext).hexdigest()
    # Verify from disk, not from memory.
    back = fernet.decrypt(enc_path.read_bytes())
    if hashlib.sha256(back).hexdigest() != plain_sha or back.count(b"\n") != count:
        raise RetentionError("archive verification failed; nothing deleted")
    manifest = {
        "table": "audit_log", "min_id": min_id, "max_id": int(max_row_id), "row_count": count,
        "plaintext_sha256": plain_sha,
        "ciphertext_sha256": hashlib.sha256(token).hexdigest(),
        "archive_file": enc_path.name, "created_at": time.time(),
    }
    man_path = base.with_suffix(".manifest.json")
    fd = os.open(str(man_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(manifest, fh, indent=2)
    return manifest


# ── main entry point ─────────────────────────────────────────────────────────


def _batched_delete(conn, policy: RetentionPolicy, params: dict, id_cap: Optional[int] = None) -> int:
    where = _where(policy)
    if id_cap is not None:
        where = f"({where}) AND id <= :id_cap"
        params = dict(params, id_cap=id_cap)
    key = "rowid"
    total = 0
    while True:
        cur = conn.execute(
            f"DELETE FROM {policy.table} WHERE {key} IN "
            f"(SELECT {key} FROM {policy.table} WHERE {where} LIMIT {_BATCH})", params)
        n = cur.rowcount or 0
        total += n
        if n < _BATCH:
            return total


def run_retention(db_path: Optional[Path] = None, *, dry_run: bool = True,
                  env: Optional[Mapping[str, str]] = None, now: Optional[float] = None,
                  tables: Optional[List[str]] = None, archive_dir: Optional[Path] = None,
                  authorized_by: str = "scripts/apply_retention.py") -> dict:
    """Apply (or, by default, only count) every configured retention policy.

    Returns ``{"dry_run", "enabled", "tables": {table: {...}}}``. Per table:
    ``status`` is one of not_configured, table_missing, dry_run, disabled,
    blocked_by_trigger, archive_key_missing, nothing_to_do, purged; plus
    ``total_rows``, ``eligible_rows``, ``deleted_rows``, ``cutoff``.
    """
    env = os.environ if env is None else env
    now = time.time() if now is None else float(now)
    db_path = Path(db_path) if db_path else _default_db_path()
    enabled = _env_true(env, "RETENTION_ENABLED")
    execute = (not dry_run) and enabled
    if execute:
        _check_backends()
    report: dict = {"dry_run": not execute, "enabled": enabled, "db": db_path.name, "tables": {}}
    selected = [POLICIES[t] for t in (tables or POLICIES)]
    conn = sqlite3.connect(str(db_path), isolation_level=None)  # explicit BEGIN/COMMIT
    try:
        for policy in selected:
            entry: dict = {"env_var": policy.env_var, "personal_data": policy.contains_personal_data}
            report["tables"][policy.table] = entry
            if not _table_exists(conn, policy.table):
                entry["status"] = "table_missing"
                continue
            entry["total_rows"] = _count(conn, f"SELECT COUNT(*) FROM {policy.table}", {})
            days = configured_days(policy, env)
            if days is None:
                entry["status"] = "not_configured"
                continue
            cutoff = now - days * DAY
            params = {"cutoff": cutoff, "now": now}
            entry.update(days=days, cutoff=cutoff)
            entry["eligible_rows"] = _count(
                conn, f"SELECT COUNT(*) FROM {policy.table} WHERE {_where(policy)}", params)
            guard = delete_guard_state(conn, policy.table) if policy.protected else "none"
            entry["delete_guard"] = guard
            entry["deleted_rows"] = 0
            if not execute:
                entry["status"] = "dry_run" if dry_run else "disabled"
                if policy.protected and guard == "unconditional":
                    entry["would_be_blocked_by_trigger"] = True
                continue
            if entry["eligible_rows"] == 0:
                entry["status"] = "nothing_to_do"
                continue
            if policy.protected and guard == "unconditional":
                entry["status"] = "blocked_by_trigger"
                continue
            entry.update(_purge(conn, policy, params, now, env, archive_dir, authorized_by, db_path))
        return report
    finally:
        conn.close()


def _purge(conn, policy, params, now, env, archive_dir, authorized_by, db_path) -> dict:
    out: dict = {}
    try:
        conn.execute("BEGIN IMMEDIATE")
        id_cap = None
        if policy.protected:
            # Contiguous id range only: every row with id <= id_cap is older than
            # the cutoff, so the authorization can be a single max_row_id.
            first_young = conn.execute(
                f"SELECT MIN(id) FROM {policy.table} WHERE {policy.time_column} >= :cutoff", params).fetchone()[0]
            max_old = conn.execute(
                f"SELECT MAX(id) FROM {policy.table} WHERE {policy.time_column} < :cutoff", params).fetchone()[0]
            id_cap = max_old if first_young is None else min(max_old or 0, first_young - 1)
            if not id_cap:
                conn.rollback()
                return {"status": "nothing_to_do"}
            archive_sha = ""
            if policy.archive_required:
                try:
                    fernet = _load_archive_fernet(env)
                except (RetentionError, OSError, ValueError) as exc:
                    conn.rollback()
                    return {"status": "archive_key_missing", "detail": str(exc)}
                adir = archive_dir or (db_path.parent / "retention_archives")
                manifest = archive_audit_rows(conn, id_cap, adir, fernet)
                archive_sha = manifest["plaintext_sha256"]
                out["archive"] = manifest
            conn.execute(
                "INSERT INTO retention_authorizations (table_name, reason, max_row_id, row_id, "
                "archive_sha256, authorized_by, created_at) VALUES (?,?,?,?,?,?,?)",
                (policy.table, "retention", id_cap, None, archive_sha, authorized_by, now))
        deleted = _batched_delete(conn, policy, params, id_cap)
        _audit(conn, {"table": policy.table, "deleted_rows": deleted, "cutoff": params["cutoff"],
                      "max_row_id": id_cap, "archive_sha256": out.get("archive", {}).get("plaintext_sha256", "")})
        conn.commit()
        out.update(status="purged", deleted_rows=deleted)
        logger.info("[retention] %s: deleted %d row(s) older than cutoff", policy.table, deleted)
        return out
    except Exception:
        conn.rollback()
        raise


# ── event lead erasure (data-subject request) ────────────────────────────────


def erase_event_leads(work_email: str, db_path: Optional[Path] = None, *, dry_run: bool = True,
                      requested_by: str = "") -> dict:
    """Erase one person's event_leads rows on request. Dry run by default.
    Blocked until the approved trigger migration is applied.

    Reports ``audit_references``: audit_log rows that still carry this email
    (EVENT_LEAD_CAPTURED stores it as resource_id). Those are NOT erased here —
    audit records follow the audit_log policy; whether a DSAR must reach them
    is a Legal decision (PRIV-022)."""
    email = (work_email or "").strip().lower()
    if not email or "@" not in email:
        raise RetentionError("a work email is required")
    db_path = Path(db_path) if db_path else _default_db_path()
    conn = sqlite3.connect(str(db_path), isolation_level=None)  # explicit BEGIN/COMMIT
    try:
        ids = [r[0] for r in conn.execute(
            "SELECT id FROM event_leads WHERE lower(work_email)=? ORDER BY id", (email,)).fetchall()]
        audit_refs = 0
        if _table_exists(conn, "audit_log"):
            audit_refs = _count(conn, "SELECT COUNT(*) FROM audit_log WHERE lower(resource_id)=:e "
                                      "OR lower(metadata_json) LIKE :like",
                                {"e": email, "like": f'%"{email}"%'})
        guard = delete_guard_state(conn, "event_leads")
        report = {"matched_rows": len(ids), "deleted_rows": 0, "delete_guard": guard,
                  "audit_references": audit_refs, "dry_run": dry_run,
                  "email_sha256_prefix": hashlib.sha256(email.encode()).hexdigest()[:12]}
        if dry_run or not ids:
            report["status"] = "dry_run" if dry_run else "nothing_to_do"
            return report
        if guard == "unconditional":
            report["status"] = "blocked_by_trigger"
            return report
        _check_backends()
        conn.execute("BEGIN IMMEDIATE")
        now = time.time()
        if guard == "authorized":
            conn.executemany(
                "INSERT INTO retention_authorizations (table_name, reason, max_row_id, row_id, "
                "archive_sha256, authorized_by, created_at) VALUES ('event_leads','erasure_request',NULL,?,'',?,?)",
                [(i, requested_by or "erasure_request", now) for i in ids])
        conn.executemany("DELETE FROM event_leads WHERE id=?", [(i,) for i in ids])
        # Never write the email itself into the append-only audit log.
        _audit(conn, {"table": "event_leads", "reason": "erasure_request", "deleted_rows": len(ids),
                      "email_sha256_prefix": report["email_sha256_prefix"]})
        conn.commit()
        report.update(status="erased", deleted_rows=len(ids))
        return report
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


# ── Lifecycle sweeps for the not-yet-protected stores (PRIV-010) ─────────────
#
# job_history, copilot_chat_sessions/_messages and copilot_client_documents
# are plain mutable tables (no append-only trigger), but unlike POLICIES above
# a straight batched DELETE on them is not enough:
#   * copilot_chat_sessions has copilot_chat_messages children. This module's
#     own sqlite3 connections never turn PRAGMA foreign_keys on (core/database.py
#     does, for the app's own connections, but a standalone retention run must
#     not assume that), so the declared ON DELETE CASCADE would not fire here —
#     messages are deleted explicitly, in the same transaction, before their
#     session row.
#   * copilot_client_documents' own row carries a local file_path to remove.
# Each is gated by its own env var (unset = keep, same convention as POLICIES),
# and still needs RETENTION_ENABLED + dry_run=False to actually delete, for the
# same "three levels of safe by default" reasons as run_retention() above.
#
# Known gap, stated rather than silently accepted: the actual per-project
# client-document text today lives in ChromaDB (``client_{project_id}``
# collection, chunks tagged ``source_type=client_doc`` + ``ingested_at`` —
# see app.py::_ingest_client_doc_bg), not in copilot_client_documents, which
# nothing currently inserts into (confirmed: no INSERT against that table
# exists anywhere in this codebase today). This sweep purges whatever rows
# that table does hold (so it is correct the day something starts writing to
# it) but does NOT reach back into ChromaDB to find or delete the matching
# chunks, since there is no document id stored anywhere to join them by.
# Closing that gap needs either a document id written into chunk metadata at
# ingest time, or a decision to stop using copilot_client_documents and sweep
# ChromaDB directly by ingested_at — a product decision, not made here.

_LIFECYCLE_ENV_VARS = {
    "job_history": "RETENTION_JOB_HISTORY_DAYS",
    "copilot_chat_sessions": "RETENTION_CHAT_DAYS",
    "copilot_client_documents": "RETENTION_CLIENT_DOCS_DAYS",
}


def _lifecycle_days(table: str, env: Mapping[str, str]) -> Optional[float]:
    raw = str(env.get(_LIFECYCLE_ENV_VARS[table], "")).strip()
    if not raw:
        return None
    try:
        days = float(raw)
    except ValueError as _err:
        raise RetentionError(f"{_LIFECYCLE_ENV_VARS[table]} must be a number of days") from _err
    if days <= 0:
        raise RetentionError(f"{_LIFECYCLE_ENV_VARS[table]} must be positive")
    return days


def run_lifecycle_sweep(db_path: Optional[Path] = None, *, dry_run: bool = True,
                        env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> dict:
    """Sweep job_history, copilot_chat_sessions(+messages) and
    copilot_client_documents(+file) per their own RETENTION_*_DAYS var.
    Same dry-run/RETENTION_ENABLED gating as run_retention(); returns
    ``{"dry_run", "enabled", "tables": {table: {...}}}``."""
    env = os.environ if env is None else env
    now = time.time() if now is None else float(now)
    db_path = Path(db_path) if db_path else _default_db_path()
    enabled = _env_true(env, "RETENTION_ENABLED")
    execute = (not dry_run) and enabled
    if execute:
        _check_backends()
    report: dict = {"dry_run": not execute, "enabled": enabled, "db": db_path.name, "tables": {}}
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        for table in _LIFECYCLE_ENV_VARS:
            entry: dict = {"env_var": _LIFECYCLE_ENV_VARS[table], "personal_data": True}
            report["tables"][table] = entry
            if not _table_exists(conn, table):
                entry["status"] = "table_missing"
                continue
            days = _lifecycle_days(table, env)
            if days is None:
                entry["status"] = "not_configured"
                continue
            cutoff = now - days * DAY
            entry.update(days=days, cutoff=cutoff)
            if table == "copilot_chat_sessions":
                ids = [r[0] for r in conn.execute(
                    "SELECT id FROM copilot_chat_sessions WHERE updated_at < ?", (cutoff,)).fetchall()]
            elif table == "copilot_client_documents":
                rows = conn.execute(
                    "SELECT id, file_path FROM copilot_client_documents WHERE uploaded_at < ?", (cutoff,)).fetchall()
                ids = [r[0] for r in rows]
                entry["file_paths"] = [r[1] for r in rows]
            else:
                ids = [r[0] for r in conn.execute(
                    "SELECT id FROM job_history WHERE created_at < ?", (cutoff,)).fetchall()]
            entry["eligible_rows"] = len(ids)
            entry["deleted_rows"] = 0
            if not execute:
                entry["status"] = "dry_run" if dry_run else "disabled"
                continue
            if not ids:
                entry["status"] = "nothing_to_do"
                continue
            deleted = _sweep_lifecycle_table(conn, table, ids, entry.get("file_paths"))
            _audit(conn, {"table": table, "deleted_rows": deleted, "cutoff": cutoff})
            conn.commit()
            entry.update(status="purged", deleted_rows=deleted)
            logger.info("[retention] %s: deleted %d row(s) older than cutoff", table, deleted)
        return report
    finally:
        conn.close()


def _sweep_lifecycle_table(conn: sqlite3.Connection, table: str, ids: List, file_paths: Optional[List] = None) -> int:
    conn.execute("BEGIN IMMEDIATE")
    try:
        for i in range(0, len(ids), _BATCH):
            chunk = ids[i:i + _BATCH]
            placeholders = ",".join("?" * len(chunk))
            if table == "copilot_chat_sessions":
                conn.execute(f"DELETE FROM copilot_chat_messages WHERE session_id IN ({placeholders})", chunk)
            conn.execute(f"DELETE FROM {table} WHERE id IN ({placeholders})", chunk)
        if table == "copilot_client_documents" and file_paths:
            for fp in file_paths:
                if not fp:
                    continue
                try:
                    Path(fp).unlink(missing_ok=True)
                except OSError:
                    pass
        return len(ids)
    except Exception:
        conn.rollback()
        raise
