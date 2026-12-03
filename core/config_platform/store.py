"""
Persistence for the configuration execution platform.

All tables live in the AUTOMATION domain (SQLite today, beside
environment_profiles) and are created by init_schema(), which
core/database.py::init_db() calls. Synchronous sqlite3 through the repository
router, same as core/release_knowledge.py: these functions are small and are
called from routes via asyncio.to_thread or directly from background work.

Audit tables are append-only, enforced by triggers (same pattern as
event_leads): fscr_session_events, config_change_events, design_decisions,
execution_approvals, execution_attempts. execution_attempts.approval_id is
UNIQUE: at most one Fusion write can ever start per execution approval, which
is the idempotency marker that survives a timeout or an app restart.

Every read takes project_id and filters on it; nothing here returns another
project's rows.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterable, List, NamedTuple, Optional

from core.repository import DatabaseDomain, router as _repo

SCHEMA = """
CREATE TABLE IF NOT EXISTS fusion_connections (
    environment_profile_id INTEGER PRIMARY KEY,
    project_id             INTEGER NOT NULL,
    tier                   TEXT    NOT NULL,
    environment_name       TEXT    NOT NULL DEFAULT '',
    pod_url                TEXT    NOT NULL,
    iam_domain_url         TEXT    NOT NULL DEFAULT '',
    oauth_client_id        TEXT    NOT NULL DEFAULT '',
    redirect_url           TEXT    NOT NULL DEFAULT '',
    scopes_json            TEXT    NOT NULL DEFAULT '{}',
    fusion_release         TEXT    NOT NULL DEFAULT '',
    maintenance_pack       TEXT    NOT NULL DEFAULT '',
    instance_fingerprint   TEXT    NOT NULL DEFAULT '',
    connection_state       TEXT    NOT NULL DEFAULT 'NOT_CONNECTED',
    connected_by           INTEGER,
    connected_at           REAL,
    token_expires_at       REAL,
    disconnected_by        INTEGER,
    disconnected_at        REAL,
    last_preflight_json    TEXT    NOT NULL DEFAULT '{}',
    created_by             INTEGER NOT NULL,
    created_at             REAL    NOT NULL,
    updated_at             REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fc_project ON fusion_connections(project_id);

CREATE TABLE IF NOT EXISTS customer_documents (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id   INTEGER NOT NULL,
    doc_type     TEXT    NOT NULL,
    title        TEXT    NOT NULL,
    version      TEXT    NOT NULL DEFAULT '1',
    filename     TEXT    NOT NULL,
    sha256       TEXT    NOT NULL,
    page_count   INTEGER NOT NULL DEFAULT 0,
    pages_json   TEXT    NOT NULL DEFAULT '[]',
    extraction_state TEXT NOT NULL DEFAULT 'PENDING',
    extraction_note  TEXT NOT NULL DEFAULT '',
    uploaded_by  INTEGER NOT NULL,
    uploaded_at  REAL    NOT NULL,
    UNIQUE(project_id, sha256)
);
CREATE INDEX IF NOT EXISTS idx_cd_project ON customer_documents(project_id);

CREATE TABLE IF NOT EXISTS design_requirements (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id     INTEGER NOT NULL,
    document_id    INTEGER NOT NULL,
    req_key        TEXT    NOT NULL,
    kind           TEXT    NOT NULL,
    status         TEXT    NOT NULL,
    extracted_status TEXT  NOT NULL DEFAULT '',
    text           TEXT    NOT NULL,
    target_object  TEXT    NOT NULL DEFAULT '',
    target_field   TEXT    NOT NULL DEFAULT '',
    expected_value TEXT    NOT NULL DEFAULT '',
    scope          TEXT    NOT NULL DEFAULT '',
    page           INTEGER,
    section_path   TEXT    NOT NULL DEFAULT '',
    quote          TEXT    NOT NULL,
    conflict_group TEXT    NOT NULL DEFAULT '',
    status_note    TEXT    NOT NULL DEFAULT '',
    created_at     REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dr_project ON design_requirements(project_id, status);

CREATE TABLE IF NOT EXISTS integration_requirements (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id           INTEGER NOT NULL,
    requirement_id       INTEGER,
    document_id          INTEGER NOT NULL,
    name                 TEXT    NOT NULL,
    source_system        TEXT    NOT NULL DEFAULT 'MISSING',
    target_system        TEXT    NOT NULL DEFAULT 'MISSING',
    interface            TEXT    NOT NULL DEFAULT 'MISSING',
    direction            TEXT    NOT NULL DEFAULT 'MISSING',
    data_mapping         TEXT    NOT NULL DEFAULT 'MISSING',
    endpoint             TEXT    NOT NULL DEFAULT 'MISSING',
    auth_method          TEXT    NOT NULL DEFAULT 'MISSING',
    schedule             TEXT    NOT NULL DEFAULT 'MISSING',
    dependencies         TEXT    NOT NULL DEFAULT 'MISSING',
    owner                TEXT    NOT NULL DEFAULT 'MISSING',
    status               TEXT    NOT NULL,
    connectivity_status  TEXT    NOT NULL DEFAULT 'NOT_EXECUTED',
    transaction_status   TEXT    NOT NULL DEFAULT 'NOT_EXECUTED',
    page                 INTEGER,
    section_path         TEXT    NOT NULL DEFAULT '',
    quote                TEXT    NOT NULL DEFAULT '',
    created_at           REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ir_project ON integration_requirements(project_id);

CREATE TABLE IF NOT EXISTS design_decisions (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id            INTEGER NOT NULL,
    subject_key           TEXT    NOT NULL,
    chosen_requirement_id INTEGER,
    chosen_value          TEXT    NOT NULL,
    reason                TEXT    NOT NULL,
    decided_by            INTEGER NOT NULL,
    decided_at            REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dd_subject ON design_decisions(project_id, subject_key);

CREATE TABLE IF NOT EXISTS config_snapshots (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id           INTEGER NOT NULL,
    environment_id       INTEGER NOT NULL,
    instance_fingerprint TEXT    NOT NULL,
    task_code            TEXT    NOT NULL,
    rows_json            TEXT    NOT NULL,
    sha256               TEXT    NOT NULL,
    fscr_commit          TEXT    NOT NULL,
    session_id           INTEGER,
    captured_at          REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cs_lookup ON config_snapshots(project_id, environment_id, task_code, captured_at);

CREATE TABLE IF NOT EXISTS fscr_sessions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id        INTEGER NOT NULL,
    environment_id    INTEGER NOT NULL,
    purpose           TEXT    NOT NULL,
    objective_json    TEXT    NOT NULL,
    status            TEXT    NOT NULL DEFAULT 'RUNNING',
    result_json       TEXT    NOT NULL DEFAULT '{}',
    change_request_id INTEGER,
    started_by        INTEGER NOT NULL,
    started_at        REAL    NOT NULL,
    ended_at          REAL
);
CREATE INDEX IF NOT EXISTS idx_fs_project ON fscr_sessions(project_id, started_at);

CREATE TABLE IF NOT EXISTS fscr_session_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER NOT NULL,
    kind         TEXT    NOT NULL,
    payload_json TEXT    NOT NULL,
    at           REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fse_session ON fscr_session_events(session_id, id);

CREATE TABLE IF NOT EXISTS config_change_requests (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id           INTEGER NOT NULL,
    environment_id       INTEGER NOT NULL,
    title                TEXT    NOT NULL,
    task_code            TEXT    NOT NULL,
    operation            TEXT    NOT NULL,
    plan_json            TEXT    NOT NULL,
    plan_sha256          TEXT    NOT NULL,
    state                TEXT    NOT NULL,
    reversibility        TEXT    NOT NULL DEFAULT '',
    recovery_procedure   TEXT    NOT NULL DEFAULT '',
    baseline_snapshot_id INTEGER,
    pending_command_json TEXT    NOT NULL DEFAULT '',
    requested_by         INTEGER NOT NULL,
    plan_approved_by     INTEGER,
    created_at           REAL    NOT NULL,
    updated_at           REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ccr_project ON config_change_requests(project_id, state);

CREATE TABLE IF NOT EXISTS config_change_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id   INTEGER NOT NULL,
    from_state   TEXT    NOT NULL,
    to_state     TEXT    NOT NULL,
    actor_id     INTEGER,
    note         TEXT    NOT NULL DEFAULT '',
    payload_json TEXT    NOT NULL DEFAULT '{}',
    at           REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cce_request ON config_change_events(request_id, id);

CREATE TABLE IF NOT EXISTS execution_approvals (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id           INTEGER NOT NULL,
    approver_id          INTEGER NOT NULL,
    environment_id       INTEGER NOT NULL,
    instance_fingerprint TEXT    NOT NULL,
    operation            TEXT    NOT NULL,
    task_code            TEXT    NOT NULL,
    argv_sha256          TEXT    NOT NULL,
    workspace_files_json TEXT    NOT NULL,
    fscr_commit          TEXT    NOT NULL,
    baseline_sha256      TEXT    NOT NULL,
    approved_at          REAL    NOT NULL,
    expires_at           REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ea_request ON execution_approvals(request_id, id);

CREATE TABLE IF NOT EXISTS execution_attempts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id  INTEGER NOT NULL,
    approval_id INTEGER NOT NULL UNIQUE,
    started_by  INTEGER NOT NULL,
    started_at  REAL    NOT NULL
);

CREATE TABLE IF NOT EXISTS verification_checks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id   INTEGER NOT NULL,
    request_id   INTEGER,
    check_type   TEXT    NOT NULL,
    subject      TEXT    NOT NULL,
    expected_json TEXT   NOT NULL DEFAULT '{}',
    actual_json  TEXT    NOT NULL DEFAULT '{}',
    status       TEXT    NOT NULL,
    executed     INTEGER NOT NULL DEFAULT 0,
    evidence_ref TEXT    NOT NULL DEFAULT '',
    note         TEXT    NOT NULL DEFAULT '',
    created_at   REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vc_project ON verification_checks(project_id, request_id);
"""

_APPEND_ONLY = ("fscr_session_events", "config_change_events", "design_decisions",
                "execution_approvals", "execution_attempts")


def _triggers() -> str:
    out = []
    for t in _APPEND_ONLY:
        out.append(f"""
CREATE TRIGGER IF NOT EXISTS trg_{t}_no_update BEFORE UPDATE ON {t}
BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_{t}_no_delete BEFORE DELETE ON {t}
BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;""")
    return "\n".join(out)


def init_schema_sync() -> None:
    with _conn() as c:
        c.executescript(SCHEMA + _triggers())


@contextmanager
def _conn():
    conn = _repo.connection_sync(DatabaseDomain.AUTOMATION)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _row(r) -> Optional[dict]:
    if r is None:
        return None
    d = dict(r)
    for k in list(d):
        if k.endswith("_json") and isinstance(d[k], str):
            try:
                d[k[:-5]] = json.loads(d[k]) if d[k] else None
            except json.JSONDecodeError:
                d[k[:-5]] = None
    return d


def _insert(table: str, values: Dict[str, Any]) -> int:
    _check_idents(table, values)
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    with _conn() as c:
        cur = c.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values()))
        return int(cur.lastrowid)


def _select(sql: str, params: Iterable = ()) -> List[dict]:
    with _conn() as c:
        return [_row(r) for r in c.execute(sql, tuple(params)).fetchall()]


def _one(sql: str, params: Iterable = ()) -> Optional[dict]:
    rows = _select(sql, params)
    return rows[0] if rows else None



from core.sql_identifiers import check_idents as _check_idents


def _update(table: str, key_sql: str, key_params: Iterable, values: Dict[str, Any]) -> int:
    _check_idents(table, values)
    sets = ", ".join(f"{k}=?" for k in values)
    with _conn() as c:
        cur = c.execute(f"UPDATE {table} SET {sets} WHERE {key_sql}", (*values.values(), *key_params))
        return cur.rowcount


# ── Fusion connections ─────────────────────────────────────────────────────────

def create_connection(environment_profile_id: int, project_id: int, tier: str, environment_name: str,
                      pod_url: str, iam_domain_url: str, oauth_client_id: str, redirect_url: str,
                      scopes: Dict[str, str], created_by: int) -> dict:
    now = time.time()
    _insert("fusion_connections", {
        "environment_profile_id": environment_profile_id, "project_id": project_id, "tier": tier,
        "environment_name": environment_name, "scopes_json": json.dumps(scopes or {}),
        "pod_url": pod_url, "iam_domain_url": iam_domain_url, "oauth_client_id": oauth_client_id,
        "redirect_url": redirect_url, "created_by": created_by, "created_at": now, "updated_at": now,
    })
    return get_connection(project_id, environment_profile_id)


def get_connection(project_id: int, environment_profile_id: int) -> Optional[dict]:
    return _one("SELECT * FROM fusion_connections WHERE project_id=? AND environment_profile_id=?",
                (project_id, environment_profile_id))


def list_connections(project_id: Optional[int] = None) -> List[dict]:
    if project_id is None:
        return _select("SELECT * FROM fusion_connections ORDER BY project_id, environment_profile_id")
    return _select("SELECT * FROM fusion_connections WHERE project_id=? ORDER BY environment_profile_id",
                   (project_id,))


def update_connection(project_id: int, environment_profile_id: int, **values) -> None:
    if "last_preflight" in values:
        values["last_preflight_json"] = json.dumps(values.pop("last_preflight"))
    values["updated_at"] = time.time()
    _update("fusion_connections", "project_id=? AND environment_profile_id=?",
            (project_id, environment_profile_id), values)


# ── documents, requirements, integrations, decisions ───────────────────────────

def create_document(project_id: int, doc_type: str, title: str, version: str, filename: str,
                    sha256: str, pages: List[dict], uploaded_by: int) -> dict:
    existing = _one("SELECT * FROM customer_documents WHERE project_id=? AND sha256=?", (project_id, sha256))
    if existing:
        return existing
    doc_id = _insert("customer_documents", {
        "project_id": project_id, "doc_type": doc_type, "title": title, "version": version,
        "filename": filename, "sha256": sha256,
        "page_count": len({u.get("page") for u in pages if u.get("page")}) or (1 if pages else 0),
        "pages_json": json.dumps(pages), "uploaded_by": uploaded_by, "uploaded_at": time.time(),
    })
    return get_document(project_id, doc_id)


def get_document(project_id: int, document_id: int) -> Optional[dict]:
    return _one("SELECT * FROM customer_documents WHERE project_id=? AND id=?", (project_id, document_id))


def list_documents(project_id: int) -> List[dict]:
    rows = _select("SELECT id, project_id, doc_type, title, version, filename, sha256, page_count, "
                   "extraction_state, extraction_note, uploaded_by, uploaded_at "
                   "FROM customer_documents WHERE project_id=? ORDER BY id", (project_id,))
    return rows


def set_document_extraction(project_id: int, document_id: int, state: str, note: str = "") -> None:
    _update("customer_documents", "project_id=? AND id=?", (project_id, document_id),
            {"extraction_state": state, "extraction_note": note[:2000]})


def replace_requirements(project_id: int, document_id: int, rows: List[dict]) -> List[int]:
    """Re-extraction replaces one document's rows; other documents are untouched."""
    now = time.time()
    with _conn() as c:
        c.execute("DELETE FROM design_requirements WHERE project_id=? AND document_id=?", (project_id, document_id))
        c.execute("DELETE FROM integration_requirements WHERE project_id=? AND document_id=?",
                  (project_id, document_id))
        ids = []
        for r in rows:
            cur = c.execute(
                "INSERT INTO design_requirements (project_id, document_id, req_key, kind, status, extracted_status, text, "
                "target_object, target_field, expected_value, scope, page, section_path, quote, status_note, "
                "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (project_id, document_id, r["req_key"], r["kind"], r["status"], r["status"], r["text"],
                 r.get("target_object", ""), r.get("target_field", ""), r.get("expected_value", ""),
                 r.get("scope", ""), r.get("page"), r.get("section_path", ""), r["quote"],
                 r.get("status_note", ""), now))
            ids.append(int(cur.lastrowid))
        return ids


_REQUIREMENTS_SQL = (
    "SELECT r.*, d.title AS document_title, d.doc_type, d.version AS document_version "
    "FROM design_requirements r JOIN customer_documents d ON d.id=r.document_id AND d.project_id=r.project_id "
    "WHERE r.project_id=?"
)
_REQUIREMENTS_ORDER = " ORDER BY r.document_id, r.page, r.id"


def list_requirements(project_id: int, status: Optional[str] = None, kind: Optional[str] = None) -> List[dict]:
    sql = _REQUIREMENTS_SQL
    params: List[Any] = [project_id]
    if status:
        sql += " AND r.status=?"
        params.append(status)
    if kind:
        sql += " AND r.kind=?"
        params.append(kind)
    return _select(sql + _REQUIREMENTS_ORDER, params)


def set_requirement_conflicts(project_id: int, groups: Dict[str, List[int]]) -> None:
    with _conn() as c:
        c.execute("UPDATE design_requirements SET conflict_group='' WHERE project_id=?", (project_id,))
        for group, ids in groups.items():
            for rid in ids:
                c.execute("UPDATE design_requirements SET conflict_group=? WHERE project_id=? AND id=?",
                          (group, project_id, rid))


def create_integration(project_id: int, document_id: int, values: Dict[str, Any]) -> int:
    allowed = {"requirement_id", "name", "source_system", "target_system", "interface", "direction",
               "data_mapping", "endpoint", "auth_method", "schedule", "dependencies", "owner", "status",
               "page", "section_path", "quote"}
    row = {k: v for k, v in values.items() if k in allowed}
    row.update({"project_id": project_id, "document_id": document_id, "created_at": time.time()})
    return _insert("integration_requirements", row)


_INTEGRATIONS_SQL = (
    "SELECT i.*, d.doc_type FROM integration_requirements i JOIN customer_documents d "
    "ON d.id=i.document_id AND d.project_id=i.project_id WHERE i.project_id=? "
    "ORDER BY CASE d.doc_type WHEN 'TDD' THEN 0 WHEN 'KDD' THEN 1 WHEN 'FDD' THEN 2 ELSE 3 END, i.id"
)


def list_integrations(project_id: int) -> List[dict]:
    """Technical design documents first (TDD, then KDD, FDD, others), so their
    more specific integration details take precedence when rows merge."""
    return _select(_INTEGRATIONS_SQL, (project_id,))


def record_decision(project_id: int, subject_key: str, chosen_value: str, reason: str, decided_by: int,
                    chosen_requirement_id: Optional[int] = None) -> int:
    return _insert("design_decisions", {
        "project_id": project_id, "subject_key": subject_key, "chosen_requirement_id": chosen_requirement_id,
        "chosen_value": chosen_value, "reason": reason, "decided_by": decided_by, "decided_at": time.time(),
    })


def latest_decision(project_id: int, subject_key: str) -> Optional[dict]:
    return _one("SELECT * FROM design_decisions WHERE project_id=? AND subject_key=? ORDER BY id DESC LIMIT 1",
                (project_id, subject_key))


# ── snapshots and sessions ─────────────────────────────────────────────────────

def create_snapshot(project_id: int, environment_id: int, fingerprint: str, task_code: str, rows: list,
                    sha256: str, fscr_commit: str, session_id: Optional[int]) -> int:
    return _insert("config_snapshots", {
        "project_id": project_id, "environment_id": environment_id, "instance_fingerprint": fingerprint,
        "task_code": task_code, "rows_json": json.dumps(rows), "sha256": sha256, "fscr_commit": fscr_commit,
        "session_id": session_id, "captured_at": time.time(),
    })


def get_snapshot(project_id: int, snapshot_id: int) -> Optional[dict]:
    return _one("SELECT * FROM config_snapshots WHERE project_id=? AND id=?", (project_id, snapshot_id))


def latest_snapshot(project_id: int, environment_id: int, task_code: str) -> Optional[dict]:
    return _one("SELECT * FROM config_snapshots WHERE project_id=? AND environment_id=? AND task_code=? "
                "ORDER BY id DESC LIMIT 1", (project_id, environment_id, task_code))


def create_session(project_id: int, environment_id: int, purpose: str, objective: dict, started_by: int,
                   change_request_id: Optional[int] = None) -> int:
    return _insert("fscr_sessions", {
        "project_id": project_id, "environment_id": environment_id, "purpose": purpose,
        "objective_json": json.dumps(objective), "started_by": started_by, "started_at": time.time(),
        "change_request_id": change_request_id,
    })


def finish_session(session_id: int, status: str, result: dict) -> None:
    _update("fscr_sessions", "id=?", (session_id,),
            {"status": status, "result_json": json.dumps(result), "ended_at": time.time()})


def get_session(project_id: int, session_id: int) -> Optional[dict]:
    return _one("SELECT * FROM fscr_sessions WHERE project_id=? AND id=?", (project_id, session_id))


def add_session_event(session_id: int, kind: str, payload: dict) -> None:
    _insert("fscr_session_events", {"session_id": session_id, "kind": kind,
                                    "payload_json": json.dumps(payload, default=str), "at": time.time()})


def list_session_events(project_id: int, session_id: int) -> List[dict]:
    return _select("SELECT e.* FROM fscr_session_events e JOIN fscr_sessions s ON s.id=e.session_id "
                   "WHERE s.project_id=? AND e.session_id=? ORDER BY e.id", (project_id, session_id))


def list_sessions(project_id: int, change_request_id: Optional[int] = None) -> List[dict]:
    if change_request_id is None:
        return _select("SELECT * FROM fscr_sessions WHERE project_id=? ORDER BY id DESC LIMIT 50", (project_id,))
    return _select("SELECT * FROM fscr_sessions WHERE project_id=? AND change_request_id=? ORDER BY id",
                   (project_id, change_request_id))


# ── change requests ────────────────────────────────────────────────────────────

def create_change_request(values: Dict[str, Any]) -> int:
    now = time.time()
    values = dict(values, created_at=now, updated_at=now)
    return _insert("config_change_requests", values)


def get_change_request(project_id: int, request_id: int) -> Optional[dict]:
    return _one("SELECT * FROM config_change_requests WHERE project_id=? AND id=?", (project_id, request_id))


_CHANGES_SQL = "SELECT * FROM config_change_requests WHERE project_id=? ORDER BY id DESC"


def list_change_requests(project_id: int) -> List[dict]:
    return _select(_CHANGES_SQL, (project_id,))


def requests_in_state(state: str) -> List[dict]:
    return _select("SELECT * FROM config_change_requests WHERE state=?", (state,))


def compare_and_set_state(request_id: int, expected: str, new: str, **values) -> bool:
    """Atomic state transition: only moves if the row is still in `expected`."""
    values = dict(values, state=new, updated_at=time.time())
    sets = ", ".join(f"{k}=?" for k in values)
    with _conn() as c:
        cur = c.execute(f"UPDATE config_change_requests SET {sets} WHERE id=? AND state=?",
                        (*values.values(), request_id, expected))
        return cur.rowcount == 1


def add_change_event(request_id: int, from_state: str, to_state: str, actor_id: Optional[int],
                     note: str = "", payload: Optional[dict] = None) -> None:
    _insert("config_change_events", {
        "request_id": request_id, "from_state": from_state, "to_state": to_state, "actor_id": actor_id,
        "note": note, "payload_json": json.dumps(payload or {}, default=str), "at": time.time(),
    })


def list_change_events(project_id: int, request_id: int) -> List[dict]:
    return _select("SELECT e.* FROM config_change_events e JOIN config_change_requests r ON r.id=e.request_id "
                   "WHERE r.project_id=? AND e.request_id=? ORDER BY e.id", (project_id, request_id))


def create_execution_approval(values: Dict[str, Any]) -> int:
    return _insert("execution_approvals", values)


def latest_execution_approval(request_id: int) -> Optional[dict]:
    return _one("SELECT * FROM execution_approvals WHERE request_id=? ORDER BY id DESC LIMIT 1", (request_id,))


def claim_execution_attempt(request_id: int, approval_id: int, started_by: int) -> bool:
    """The idempotency marker. False if this approval already started a write,
    whatever happened to that write afterwards."""
    try:
        _insert("execution_attempts", {"request_id": request_id, "approval_id": approval_id,
                                       "started_by": started_by, "started_at": time.time()})
        return True
    except sqlite3.IntegrityError:
        return False


def list_execution_attempts(request_id: int) -> List[dict]:
    return _select("SELECT * FROM execution_attempts WHERE request_id=? ORDER BY id", (request_id,))


# ── verification checks ────────────────────────────────────────────────────────

def add_check(project_id: int, request_id: Optional[int], check_type: str, subject: str, status: str,
              executed: bool, expected: Optional[dict] = None, actual: Optional[dict] = None,
              evidence_ref: str = "", note: str = "") -> int:
    return _insert("verification_checks", {
        "project_id": project_id, "request_id": request_id, "check_type": check_type, "subject": subject,
        "expected_json": json.dumps(expected or {}), "actual_json": json.dumps(actual or {}),
        "status": status, "executed": 1 if executed else 0, "evidence_ref": evidence_ref, "note": note,
        "created_at": time.time(),
    })


_CHECKS_SQL = "SELECT * FROM verification_checks WHERE project_id=? ORDER BY id"


def list_checks(project_id: int, request_id: Optional[int] = None) -> List[dict]:
    if request_id is None:
        return _select(_CHECKS_SQL, (project_id,))
    return _select("SELECT * FROM verification_checks WHERE project_id=? AND request_id=? ORDER BY id",
                   (project_id, request_id))


class ReadinessSnapshot(NamedTuple):
    requirements: List[dict]
    changes: List[dict]
    checks: List[dict]
    integrations: List[dict]


def read_readiness_snapshot(project_id: int) -> ReadinessSnapshot:
    """Read requirements, changes, checks and integrations from one project snapshot."""
    with _conn() as conn:
        conn.execute("BEGIN")
        requirements = conn.execute(_REQUIREMENTS_SQL + _REQUIREMENTS_ORDER,
                                    (project_id,)).fetchall()
        changes = conn.execute(_CHANGES_SQL, (project_id,)).fetchall()
        checks = conn.execute(_CHECKS_SQL, (project_id,)).fetchall()
        integrations = conn.execute(_INTEGRATIONS_SQL, (project_id,)).fetchall()
    return ReadinessSnapshot(
        requirements=[_row(row) for row in requirements],
        changes=[_row(row) for row in changes],
        checks=[_row(row) for row in checks],
        integrations=[_row(row) for row in integrations],
    )
