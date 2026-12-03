"""Persistence for QAVA Automation Studio.

Tables live in the AUTOMATION domain (SQLite) and are created by
``init_schema_sync()``, called from core/database.py::init_db(). Same
synchronous-sqlite pattern as core/config_platform/store.py.

Isolation rule: every read and write takes ``project_id`` and filters on it.
There is no function here that returns rows across projects, except the
worker's queue claim (``claim_next_run``), whose caller must revalidate the
run's project scope before executing anything.

Append-only: ``studio_test_versions`` and ``studio_object_versions`` reject
UPDATE/DELETE via triggers. ``studio_run_steps`` is insert-only after a run
finishes (a trigger refuses changes once the parent run is terminal).

Secrets (environment credentials and project secrets) are stored Fernet
encrypted with core.database.encrypt_api_key and are never returned by any
read function in this module; ``resolve_secret`` is the single decrypting
read, called only by the execution path.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets as _secrets
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterable, List, Optional

from core.repository import DatabaseDomain, router as _repo

TERMINAL_RUN_STATES = ("PASSED", "FAILED", "NOT_VERIFIED", "BLOCKED", "CANCELLED")

SCHEMA = """
CREATE TABLE IF NOT EXISTS studio_environments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    application_type TEXT NOT NULL,
    tier TEXT NOT NULL DEFAULT 'TEST',
    base_url TEXT NOT NULL,
    tenant TEXT NOT NULL DEFAULT '',
    allowed_hosts_json TEXT NOT NULL DEFAULT '[]',
    auth_type TEXT NOT NULL DEFAULT 'form_login',
    login_profile_json TEXT NOT NULL DEFAULT '{}',
    credential_mode TEXT NOT NULL DEFAULT 'stored',
    credential_username TEXT NOT NULL DEFAULT '',
    credential_secret_enc TEXT NOT NULL DEFAULT '',
    oidc_json TEXT NOT NULL DEFAULT '{}',
    runner_provider TEXT NOT NULL DEFAULT 'local',
    status TEXT NOT NULL DEFAULT 'NOT_CHECKED',
    last_check_json TEXT NOT NULL DEFAULT '{}',
    is_fixture INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_se_project ON studio_environments(project_id);

CREATE TABLE IF NOT EXISTS studio_secrets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    value_enc TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(project_id, name)
);

-- API connections of an environment: where an "api_request" step may call.
-- The credential is a REFERENCE to a studio_secrets name, never a value.
CREATE TABLE IF NOT EXISTS studio_connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    environment_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'rest',
    base_url TEXT NOT NULL,
    auth_type TEXT NOT NULL DEFAULT 'none',
    username TEXT NOT NULL DEFAULT '',
    secret_name TEXT NOT NULL DEFAULT '',
    token_url TEXT NOT NULL DEFAULT '',
    scopes_json TEXT NOT NULL DEFAULT '[]',
    api_key_header TEXT NOT NULL DEFAULT '',
    headers_json TEXT NOT NULL DEFAULT '{}',
    description TEXT NOT NULL DEFAULT '',
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(project_id, environment_id, name)
);
CREATE INDEX IF NOT EXISTS idx_sconn_env ON studio_connections(project_id, environment_id);

-- Which documented integrations (core.integration_readiness subjects) a test verifies.
CREATE TABLE IF NOT EXISTS studio_integration_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    test_id INTEGER NOT NULL,
    subject TEXT NOT NULL,
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(project_id, test_id, subject)
);
CREATE INDEX IF NOT EXISTS idx_sil_project ON studio_integration_links(project_id, subject);

-- Live pick: after a run failed on an ambiguous element the runner keeps its browser open for a short, bounded
-- window. A 'session' row says the window is open; 'snapshot' / 'click' / 'close' rows are requests from the
-- person fixing the step, answered by the runner (result_json). Nothing here outlives the window.
CREATE TABLE IF NOT EXISTS studio_live_picks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    project_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    x REAL,
    y REAL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    result_json TEXT NOT NULL DEFAULT '{}',
    requested_by INTEGER,
    created_at REAL NOT NULL,
    expires_at REAL,
    done_at REAL
);
CREATE INDEX IF NOT EXISTS idx_slp_run ON studio_live_picks(run_id, id);

CREATE TABLE IF NOT EXISTS studio_tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    test_key TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'test',
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    application_type TEXT NOT NULL DEFAULT 'generic_web',
    folder TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    priority TEXT NOT NULL DEFAULT 'MEDIUM',
    state TEXT NOT NULL DEFAULT 'DRAFT',
    origin TEXT NOT NULL DEFAULT 'manual',
    review_status TEXT NOT NULL DEFAULT 'HUMAN_AUTHORED',
    source_refs_json TEXT NOT NULL DEFAULT '[]',
    process_id INTEGER,
    latest_version INTEGER NOT NULL DEFAULT 0,
    approved_version INTEGER,
    is_system INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(project_id, test_key)
);
CREATE INDEX IF NOT EXISTS idx_st_project ON studio_tests(project_id, kind);

CREATE TABLE IF NOT EXISTS studio_test_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_id INTEGER NOT NULL,
    project_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    definition_json TEXT NOT NULL,
    change_note TEXT NOT NULL DEFAULT '',
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(test_id, version)
);

CREATE TABLE IF NOT EXISTS studio_test_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_id INTEGER NOT NULL,
    project_id INTEGER NOT NULL,
    event TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    user_id INTEGER NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS studio_objects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    application_type TEXT NOT NULL DEFAULT 'generic_web',
    name TEXT NOT NULL,
    page TEXT NOT NULL DEFAULT '',
    object_type TEXT NOT NULL DEFAULT 'element',
    candidates_json TEXT NOT NULL DEFAULT '[]',
    frame_path TEXT NOT NULL DEFAULT '',
    fingerprint_json TEXT NOT NULL DEFAULT '{}',
    sensitive INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    needs_review INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_so_project ON studio_objects(project_id);

CREATE TABLE IF NOT EXISTS studio_object_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    object_id INTEGER NOT NULL,
    project_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    candidates_json TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(object_id, version)
);

CREATE TABLE IF NOT EXISTS studio_datasets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    columns_json TEXT NOT NULL DEFAULT '[]',
    rows_json TEXT NOT NULL DEFAULT '[]',
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(project_id, name)
);

CREATE TABLE IF NOT EXISTS studio_suites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    members_json TEXT NOT NULL DEFAULT '[]',
    parallelism INTEGER NOT NULL DEFAULT 1,
    stop_on_failure INTEGER NOT NULL DEFAULT 0,
    browsers_json TEXT NOT NULL DEFAULT '["chromium"]',
    environment_id INTEGER,
    tags_json TEXT NOT NULL DEFAULT '[]',
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS studio_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'test',
    test_id INTEGER,
    test_version INTEGER,
    suite_id INTEGER,
    parent_run_id INTEGER,
    environment_id INTEGER,
    dataset_id INTEGER,
    browser TEXT NOT NULL DEFAULT 'chromium',
    runner_provider TEXT NOT NULL DEFAULT 'local',
    worker_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'QUEUED',
    verdict_reason TEXT NOT NULL DEFAULT '',
    requested_by INTEGER NOT NULL,
    trigger TEXT NOT NULL DEFAULT 'manual',
    priority INTEGER NOT NULL DEFAULT 5,
    depends_on_run_ids_json TEXT NOT NULL DEFAULT '[]',
    lease_expires_at REAL,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    is_fixture_environment INTEGER NOT NULL DEFAULT 0,
    summary_json TEXT NOT NULL DEFAULT '{}',
    rca_json TEXT NOT NULL DEFAULT '{}',
    evidence_dir TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL
);
CREATE INDEX IF NOT EXISTS idx_sr_project ON studio_runs(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_sr_queue ON studio_runs(status, priority, created_at);

CREATE TABLE IF NOT EXISTS studio_run_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    project_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    node_id TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '',
    iteration TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    expected TEXT NOT NULL DEFAULT '',
    actual TEXT NOT NULL DEFAULT '',
    is_assertion INTEGER NOT NULL DEFAULT 0,
    mutating INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    winning_candidate TEXT NOT NULL DEFAULT '',
    winning_index INTEGER,
    candidates_report_json TEXT NOT NULL DEFAULT '[]',
    object_id INTEGER,
    screenshot TEXT NOT NULL DEFAULT '',
    started_at REAL,
    duration_ms INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_srs_run ON studio_run_steps(run_id, seq);

CREATE TABLE IF NOT EXISTS studio_run_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    project_id INTEGER NOT NULL,
    level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS studio_schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    suite_id INTEGER NOT NULL,
    environment_id INTEGER NOT NULL,
    interval_minutes INTEGER NOT NULL DEFAULT 0,
    daily_at TEXT NOT NULL DEFAULT '',
    next_run_at REAL,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_id INTEGER,
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS studio_workers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'agent',
    token_hash TEXT NOT NULL DEFAULT '',
    capabilities_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'NEVER_SEEN',
    last_seen_at REAL,
    current_run_id INTEGER,
    created_by INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS studio_recorder_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    environment_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    test_id INTEGER,
    name TEXT NOT NULL DEFAULT '',
    pairing_code TEXT NOT NULL,
    token_hash TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'WAITING_FOR_EXTENSION',
    allowed_hosts_json TEXT NOT NULL DEFAULT '[]',
    application_type TEXT NOT NULL DEFAULT 'generic_web',
    last_seq INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    finished_at REAL
);

CREATE TABLE IF NOT EXISTS studio_recorder_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    project_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    received_at REAL NOT NULL,
    UNIQUE(session_id, seq)
);

CREATE TABLE IF NOT EXISTS studio_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    filename TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL,
    text TEXT NOT NULL,
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(project_id, sha256)
);

CREATE TABLE IF NOT EXISTS studio_processes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    domain TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    steps_json TEXT NOT NULL DEFAULT '[]',
    scenarios_json TEXT NOT NULL DEFAULT '[]',
    actors_json TEXT NOT NULL DEFAULT '[]',
    source_ids_json TEXT NOT NULL DEFAULT '[]',
    confidence REAL NOT NULL DEFAULT 0,
    generated_by TEXT NOT NULL DEFAULT 'rules',
    review_status TEXT NOT NULL DEFAULT 'NEEDS_REVIEW',
    reviewed_by INTEGER,
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS studio_healing (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    object_id INTEGER,
    test_id INTEGER,
    run_id INTEGER,
    node_id TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'locator',
    current_json TEXT NOT NULL DEFAULT '[]',
    proposed_json TEXT NOT NULL DEFAULT '[]',
    evidence_json TEXT NOT NULL DEFAULT '{}',
    confidence REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'PROPOSED',
    decided_by INTEGER,
    decided_at REAL,
    created_at REAL NOT NULL
);

-- Phase 3 test intelligence (2026-11-10). One row per discovery run: what was
-- found across the selected documents (modules, roles, integrations, reports,
-- extensions, dependencies, unclear or missing information), each item citing
-- its source line.
CREATE TABLE IF NOT EXISTS studio_discoveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    source_ids_json TEXT NOT NULL DEFAULT '[]',
    mode TEXT NOT NULL DEFAULT 'rules',
    summary_json TEXT NOT NULL DEFAULT '{}',
    stats_json TEXT NOT NULL DEFAULT '{}',
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sdisc_project ON studio_discoveries(project_id, id);

-- Requirements and business rules found in a document. The original quote is
-- kept even after a person edits the wording.
CREATE TABLE IF NOT EXISTS studio_requirements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    req_key TEXT NOT NULL,
    source_id INTEGER,
    process_id INTEGER,
    discovery_id INTEGER,
    kind TEXT NOT NULL DEFAULT 'requirement',
    text TEXT NOT NULL,
    module TEXT NOT NULL DEFAULT '',
    functional_area TEXT NOT NULL DEFAULT '',
    conditions_json TEXT NOT NULL DEFAULT '[]',
    source_ref_json TEXT NOT NULL DEFAULT '{}',
    meta_json TEXT NOT NULL DEFAULT '{}',
    fingerprint TEXT NOT NULL,
    generated_by TEXT NOT NULL DEFAULT 'rules',
    review_status TEXT NOT NULL DEFAULT 'NEEDS_REVIEW',
    reviewed_by INTEGER,
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(project_id, fingerprint),
    UNIQUE(project_id, req_key)
);
CREATE INDEX IF NOT EXISTS idx_sreq_project ON studio_requirements(project_id, process_id);

-- Generated test cases awaiting review. Saving an approved one creates a DRAFT
-- test in the repository (test_id); the design row is kept as the record of
-- what was generated and from which source lines.
CREATE TABLE IF NOT EXISTS studio_test_designs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    design_key TEXT NOT NULL,
    process_id INTEGER,
    name TEXT NOT NULL,
    module TEXT NOT NULL DEFAULT '',
    test_type TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'MEDIUM',
    requirement_ids_json TEXT NOT NULL DEFAULT '[]',
    preconditions_json TEXT NOT NULL DEFAULT '[]',
    test_data_json TEXT NOT NULL DEFAULT '[]',
    steps_json TEXT NOT NULL DEFAULT '[]',
    dependencies_json TEXT NOT NULL DEFAULT '[]',
    source_refs_json TEXT NOT NULL DEFAULT '[]',
    assumptions_json TEXT NOT NULL DEFAULT '[]',
    missing_info_json TEXT NOT NULL DEFAULT '[]',
    overlaps_json TEXT NOT NULL DEFAULT '[]',
    tags_json TEXT NOT NULL DEFAULT '[]',
    duplicate_of INTEGER,
    fingerprint TEXT NOT NULL,
    generated_by TEXT NOT NULL DEFAULT 'rules',
    status TEXT NOT NULL DEFAULT 'PROPOSED',
    edited INTEGER NOT NULL DEFAULT 0,
    test_id INTEGER,
    reviewed_by INTEGER,
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(project_id, fingerprint),
    UNIQUE(project_id, design_key)
);
CREATE INDEX IF NOT EXISTS idx_std_project ON studio_test_designs(project_id, process_id);

-- Requirement <-> test traceability. Links are by test id, so they survive new
-- versions of the test; removing a link keeps the row (removed_at) for history.
CREATE TABLE IF NOT EXISTS studio_trace_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    requirement_id INTEGER NOT NULL,
    test_id INTEGER NOT NULL,
    origin TEXT NOT NULL DEFAULT 'manual',
    test_version INTEGER,
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    removed_by INTEGER,
    removed_at REAL
);
CREATE INDEX IF NOT EXISTS idx_stl_project ON studio_trace_links(project_id, requirement_id);
"""

_TRIGGERS = [
    ("trg_stv_noupd", "BEFORE UPDATE ON studio_test_versions", "studio_test_versions is append-only"),
    ("trg_stv_nodel", "BEFORE DELETE ON studio_test_versions", "studio_test_versions is append-only"),
    ("trg_sov_noupd", "BEFORE UPDATE ON studio_object_versions", "studio_object_versions is append-only"),
    ("trg_sov_nodel", "BEFORE DELETE ON studio_object_versions", "studio_object_versions is append-only"),
    ("trg_ste_noupd", "BEFORE UPDATE ON studio_test_events", "studio_test_events is append-only"),
]


def init_schema_sync() -> None:
    with _conn() as c:
        c.executescript(SCHEMA)
        for name, when, msg in _TRIGGERS:
            c.execute(f"CREATE TRIGGER IF NOT EXISTS {name} {when} BEGIN SELECT RAISE(ABORT, '{msg}'); END;")
        c.execute(
            "CREATE TRIGGER IF NOT EXISTS trg_srs_frozen BEFORE UPDATE ON studio_run_steps "
            "WHEN (SELECT status FROM studio_runs WHERE id=OLD.run_id) IN "
            "('PASSED','FAILED','NOT_VERIFIED','BLOCKED','CANCELLED') "
            "BEGIN SELECT RAISE(ABORT, 'steps of a finished run are immutable'); END;")
        # additive columns for databases created before they existed
        for table, col, ddl in _ADDED_COLUMNS:
            have = {r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
            if col not in have:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


_ADDED_COLUMNS = [
    # VAPT-023: last editor of a process / requirement (may not approve it)
    ("studio_processes", "updated_by", "INTEGER"),
    ("studio_requirements", "updated_by", "INTEGER"),
    # recorder side-panel edits (reorder/remove/override), applied after normalisation
    ("studio_recorder_sessions", "edits_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("studio_recorder_sessions", "paused", "INTEGER NOT NULL DEFAULT 0"),
    # environment switched off by an admin: kept, listed, editable, but no new
    # recording or run may use it (``active`` stays the removed/not-removed flag)
    ("studio_environments", "enabled", "INTEGER NOT NULL DEFAULT 1"),
    # a deleted test: hidden everywhere, its versions and events kept (both are
    # append-only by trigger), its key never reused (keys count every row)
    ("studio_tests", "deleted_at", "REAL"),
    # Phase 3: a process's Oracle/business module, the discovery run that found
    # it, and its editable business process flow (separate from any test)
    ("studio_processes", "module", "TEXT NOT NULL DEFAULT ''"),
    ("studio_processes", "functional_area", "TEXT NOT NULL DEFAULT ''"),
    ("studio_processes", "discovery_id", "INTEGER"),
    ("studio_processes", "flow_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("studio_processes", "meta_json", "TEXT NOT NULL DEFAULT '{}'"),
    # VAPT-032: runner tokens expire. NULL on a row created before the column
    # existed means "not stamped yet": worker_token_lookup() stamps it with a
    # full TTL the first time the token is seen, so no existing runner is locked out.
    ("studio_workers", "token_issued_at", "REAL"),
    ("studio_workers", "token_expires_at", "REAL"),
    # OPS-015: running total of schedule firings missed while no worker was
    # running to claim them (service.record_missed_schedules, called at worker
    # start) — visible, never silently dropped.
    ("studio_schedules", "missed_run_count", "INTEGER NOT NULL DEFAULT 0"),
    # unified model: window alias or a redacted API request/response of one step
    ("studio_run_steps", "detail_json", "TEXT"),
]


@contextmanager
def _conn():
    conn = _repo.connection_sync(DatabaseDomain.AUTOMATION)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


_JSON_COLS = {"allowed_hosts_json", "login_profile_json", "last_check_json", "oidc_json", "tags_json",
              "source_refs_json", "definition_json", "detail_json", "candidates_json", "fingerprint_json",
              "columns_json", "rows_json", "members_json", "browsers_json", "summary_json", "rca_json",
              "depends_on_run_ids_json", "candidates_report_json", "capabilities_json", "steps_json",
              "scenarios_json", "actors_json", "source_ids_json", "current_json", "proposed_json", "evidence_json",
              "edits_json", "stats_json", "flow_json", "meta_json", "conditions_json", "source_ref_json",
              "requirement_ids_json", "preconditions_json", "test_data_json", "dependencies_json", "assumptions_json",
              "missing_info_json", "overlaps_json", "scopes_json", "headers_json", "result_json"}
_HIDDEN_COLS = {"credential_secret_enc", "value_enc", "token_hash"}
_BOOL_COLS = {"is_fixture", "active", "is_system", "needs_review", "sensitive", "enabled", "revoked",
              "cancel_requested", "is_assertion", "mutating", "is_fixture_environment", "stop_on_failure", "paused",
              "edited"}


def _row(r) -> Optional[dict]:
    if r is None:
        return None
    d = dict(r)
    for k in list(d):
        if k in _HIDDEN_COLS:
            d.pop(k)
            continue
        if k in _BOOL_COLS and d[k] is not None:
            d[k] = bool(d[k])
            continue
        if k in _JSON_COLS:
            try:
                d[k[:-5]] = json.loads(d.pop(k) or "null")
            except (TypeError, ValueError):
                d[k[:-5]] = None
    return d


def _j(v: Any) -> str:
    return json.dumps(v if v is not None else None, ensure_ascii=False)



from core.sql_identifiers import check_idents as _check_idents


def _insert(table: str, values: Dict[str, Any]) -> int:
    _check_idents(table, values)
    cols = ", ".join(values)
    with _conn() as c:
        cur = c.execute(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(values))})", list(values.values()))
        return int(cur.lastrowid)


def _select(sql: str, params: Iterable = ()) -> List[dict]:
    with _conn() as c:
        return [_row(r) for r in c.execute(sql, list(params)).fetchall()]


def _one(sql: str, params: Iterable = ()) -> Optional[dict]:
    rows = _select(sql, params)
    return rows[0] if rows else None


def _update(table: str, where: str, params: Iterable, values: Dict[str, Any]) -> int:
    if not values:
        return 0
    _check_idents(table, values)
    sets = ", ".join(f"{k}=?" for k in values)
    with _conn() as c:
        return c.execute(f"UPDATE {table} SET {sets} WHERE {where}", list(values.values()) + list(params)).rowcount


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _enc(raw: str) -> str:
    from core.database import encrypt_api_key
    return encrypt_api_key(raw)


def _dec(enc: str) -> str:
    from core.database import decrypt_api_key
    return decrypt_api_key(enc) or ""


# ── Environments ─────────────────────────────────────────────────────────────

ENV_FIELDS = ("name", "application_type", "tier", "base_url", "tenant", "allowed_hosts", "auth_type",
              "login_profile", "credential_mode", "credential_username", "oidc", "runner_provider", "is_fixture")


def create_environment(project_id: int, user_id: int, data: dict, password: Optional[str] = None) -> dict:
    now = time.time()
    eid = _insert("studio_environments", {
        "project_id": project_id, "name": data["name"], "application_type": data["application_type"],
        "tier": data.get("tier", "TEST"), "base_url": data["base_url"], "tenant": data.get("tenant", ""),
        "allowed_hosts_json": _j(data.get("allowed_hosts") or []), "auth_type": data.get("auth_type", "form_login"),
        "login_profile_json": _j(data.get("login_profile") or {}),
        "credential_mode": data.get("credential_mode", "stored"),
        "credential_username": data.get("credential_username", ""),
        "credential_secret_enc": _enc(password) if password else "",
        "oidc_json": _j(data.get("oidc") or {}), "runner_provider": data.get("runner_provider", "local"),
        "is_fixture": 1 if data.get("is_fixture") else 0,
        "created_by": user_id, "created_at": now, "updated_at": now})
    return get_environment(project_id, eid)


def update_environment(project_id: int, env_id: int, data: dict, password: Optional[str] = None) -> Optional[dict]:
    vals: Dict[str, Any] = {}
    for k in ENV_FIELDS:
        if k in data:
            col = k + "_json" if k in ("allowed_hosts", "login_profile", "oidc") else k
            vals[col] = _j(data[k]) if col.endswith("_json") else (1 if data[k] else 0) if k == "is_fixture" else data[k]
    if password is not None:
        vals["credential_secret_enc"] = _enc(password) if password else ""
    if vals:
        vals["updated_at"] = time.time()
        vals["status"] = "NOT_CHECKED"
        _update("studio_environments", "project_id=? AND id=?", (project_id, env_id), vals)
    return get_environment(project_id, env_id)


def get_environment(project_id: int, env_id: int) -> Optional[dict]:
    with _conn() as c:
        r = c.execute("SELECT * FROM studio_environments WHERE project_id=? AND id=? AND active=1",
                      (project_id, env_id)).fetchone()
    if not r:
        return None
    d = _row(r)
    d["has_password"] = bool(r["credential_secret_enc"])
    return d


def list_environments(project_id: int) -> List[dict]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM studio_environments WHERE project_id=? AND active=1 ORDER BY name",
                         (project_id,)).fetchall()
    out = []
    for r in rows:
        d = _row(r)
        d["has_password"] = bool(r["credential_secret_enc"])
        out.append(d)
    return out


def deactivate_environment(project_id: int, env_id: int) -> bool:
    return _update("studio_environments", "project_id=? AND id=?", (project_id, env_id),
                   {"active": 0, "credential_secret_enc": "", "updated_at": time.time()}) > 0


def set_environment_enabled(project_id: int, env_id: int, enabled: bool) -> bool:
    return _update("studio_environments", "project_id=? AND id=? AND active=1", (project_id, env_id),
                   {"enabled": 1 if enabled else 0, "updated_at": time.time()}) > 0


def environment_dependencies(project_id: int, env_id: int) -> Dict[str, List[dict]]:
    """What still uses this environment. Removal is refused while anything here
    is non-empty; finished runs are history and never block it."""
    with _conn() as c:
        runs = [dict(r) for r in c.execute(
            "SELECT id, status FROM studio_runs WHERE project_id=? AND environment_id=? AND status IN ('QUEUED','RUNNING') "
            "ORDER BY id", (project_id, env_id)).fetchall()]
        suites = [dict(r) for r in c.execute(
            "SELECT id, name FROM studio_suites WHERE project_id=? AND environment_id=? ORDER BY name",
            (project_id, env_id)).fetchall()]
        schedules = [dict(r) for r in c.execute(
            "SELECT id, name FROM studio_schedules WHERE project_id=? AND environment_id=? AND enabled=1 ORDER BY name",
            (project_id, env_id)).fetchall()]
        recordings = [dict(r) for r in c.execute(
            "SELECT id, status FROM studio_recorder_sessions WHERE project_id=? AND environment_id=? "
            "AND status IN ('WAITING_FOR_EXTENSION','RECORDING') AND expires_at > ? ORDER BY id",
            (project_id, env_id, time.time())).fetchall()]
    agents = [{"id": w["id"], "name": w["name"]} for w in list_workers(project_id)
              if w.get("kind") != "local" and env_id in ((w.get("capabilities") or {}).get("environment_ids") or [])]
    return {"active_runs": runs, "suites": suites, "schedules": schedules, "recordings": recordings, "agents": agents}


def set_environment_status(project_id: int, env_id: int, status: str, check: dict) -> None:
    _update("studio_environments", "project_id=? AND id=?", (project_id, env_id),
            {"status": status, "last_check_json": _j(check), "updated_at": time.time()})


def environment_password(project_id: int, env_id: int) -> str:
    """Execution-path only. Never return this from an API route."""
    with _conn() as c:
        r = c.execute("SELECT credential_secret_enc FROM studio_environments WHERE project_id=? AND id=? AND active=1",
                      (project_id, env_id)).fetchone()
    return _dec(r[0]) if r and r[0] else ""


# ── Integration links (a test verifies a documented integration) ─────────────

def list_integration_links(project_id: int, test_id: Optional[int] = None) -> List[dict]:
    if test_id is None:
        return _select("SELECT * FROM studio_integration_links WHERE project_id=? ORDER BY id", (project_id,))
    return _select("SELECT * FROM studio_integration_links WHERE project_id=? AND test_id=? ORDER BY id",
                   (project_id, test_id))


def set_integration_links(project_id: int, test_id: int, user_id: int, subjects: List[str]) -> List[dict]:
    now = time.time()
    with _conn() as c:
        c.execute("DELETE FROM studio_integration_links WHERE project_id=? AND test_id=?", (project_id, test_id))
        for s in dict.fromkeys(subjects):
            c.execute("INSERT INTO studio_integration_links (project_id, test_id, subject, created_by, created_at) "
                      "VALUES (?,?,?,?,?)", (project_id, test_id, s, user_id, now))
    return list_integration_links(project_id, test_id)


# ── API connections ──────────────────────────────────────────────────────────

_CONN_FIELDS = ("name", "kind", "base_url", "auth_type", "username", "secret_name", "token_url", "api_key_header",
                "description")


def list_connections(project_id: int, env_id: Optional[int] = None) -> List[dict]:
    if env_id is None:
        return _select("SELECT * FROM studio_connections WHERE project_id=? ORDER BY environment_id, name", (project_id,))
    return _select("SELECT * FROM studio_connections WHERE project_id=? AND environment_id=? ORDER BY name",
                   (project_id, env_id))


def get_connection(project_id: int, conn_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_connections WHERE project_id=? AND id=?", (project_id, conn_id))


def connection_by_name(project_id: int, env_id: int, name: str) -> Optional[dict]:
    return _one("SELECT * FROM studio_connections WHERE project_id=? AND environment_id=? AND name=?",
                (project_id, env_id, name))


def save_connection(project_id: int, env_id: int, user_id: int, data: dict, conn_id: Optional[int] = None) -> dict:
    now = time.time()
    vals = {k: str(data.get(k) or "") for k in _CONN_FIELDS}
    vals.update({"scopes_json": _j(data.get("scopes") or []), "headers_json": _j(data.get("headers") or {}),
                 "updated_at": now})
    if conn_id:
        _update("studio_connections", "project_id=? AND environment_id=? AND id=?", (project_id, env_id, conn_id), vals)
        return get_connection(project_id, conn_id)
    vals.update({"project_id": project_id, "environment_id": env_id, "created_by": user_id, "created_at": now})
    return get_connection(project_id, _insert("studio_connections", vals))


def delete_connection(project_id: int, env_id: int, conn_id: int) -> bool:
    with _conn() as c:
        return c.execute("DELETE FROM studio_connections WHERE project_id=? AND environment_id=? AND id=?",
                         (project_id, env_id, conn_id)).rowcount > 0


# ── Project secrets ──────────────────────────────────────────────────────────

def put_secret(project_id: int, user_id: int, name: str, value: str, description: str = "") -> dict:
    now = time.time()
    with _conn() as c:
        c.execute("INSERT INTO studio_secrets (project_id, name, value_enc, description, created_by, created_at, updated_at) "
                  "VALUES (?,?,?,?,?,?,?) ON CONFLICT(project_id, name) DO UPDATE SET value_enc=excluded.value_enc, "
                  "description=excluded.description, updated_at=excluded.updated_at",
                  (project_id, name, _enc(value), description, user_id, now, now))
    return {"name": name, "description": description, "updated_at": now}


def list_secrets(project_id: int) -> List[dict]:
    return _select("SELECT id, name, description, created_by, created_at, updated_at FROM studio_secrets "
                   "WHERE project_id=? ORDER BY name", (project_id,))


def delete_secret(project_id: int, name: str) -> bool:
    with _conn() as c:
        return c.execute("DELETE FROM studio_secrets WHERE project_id=? AND name=?", (project_id, name)).rowcount > 0


def resolve_secret(project_id: int, name: str) -> Optional[str]:
    """Execution-path only."""
    with _conn() as c:
        r = c.execute("SELECT value_enc FROM studio_secrets WHERE project_id=? AND name=?", (project_id, name)).fetchone()
    return _dec(r[0]) if r else None


# ── Tests and components ─────────────────────────────────────────────────────

def _next_key(project_id: int, kind: str) -> str:
    prefix = "CMP" if kind == "component" else "TC"
    with _conn() as c:
        n = c.execute("SELECT COUNT(*) FROM studio_tests WHERE project_id=? AND kind=?", (project_id, kind)).fetchone()[0]
    return f"{prefix}-{n + 1:04d}"


def create_test(project_id: int, user_id: int, name: str, definition: dict, *, kind: str = "test",
                description: str = "", folder: str = "", tags: Optional[list] = None, priority: str = "MEDIUM",
                origin: str = "manual", review_status: str = "HUMAN_AUTHORED", source_refs: Optional[list] = None,
                process_id: Optional[int] = None, is_system: bool = False, change_note: str = "Created") -> dict:
    now = time.time()
    for _ in range(5):
        try:
            tid = _insert("studio_tests", {
                "project_id": project_id, "test_key": _next_key(project_id, kind), "kind": kind, "name": name,
                "description": description, "application_type": definition.get("application", "generic_web"),
                "folder": folder, "tags_json": _j(tags or []), "priority": priority, "origin": origin,
                "review_status": review_status, "source_refs_json": _j(source_refs or []), "process_id": process_id,
                "is_system": 1 if is_system else 0, "created_by": user_id, "created_at": now, "updated_at": now})
            break
        except sqlite3.IntegrityError:
            time.sleep(0.01)
    else:
        raise RuntimeError("could not allocate a test key")
    add_version(project_id, tid, user_id, definition, change_note)
    log_test_event(project_id, tid, user_id, "CREATED", {"origin": origin})
    return get_test(project_id, tid)


def add_version(project_id: int, test_id: int, user_id: int, definition: dict, change_note: str = "") -> int:
    with _conn() as c:
        row = c.execute("SELECT latest_version, state FROM studio_tests WHERE project_id=? AND id=?",
                        (project_id, test_id)).fetchone()
        if not row:
            raise KeyError("test not found")
        v = int(row[0]) + 1
        c.execute("INSERT INTO studio_test_versions (test_id, project_id, version, definition_json, change_note, "
                  "created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                  (test_id, project_id, v, _j(definition), change_note, user_id, time.time()))
        # Editing an approved test produces a new DRAFT version; the approved
        # version stays runnable until the new one is approved.
        c.execute("UPDATE studio_tests SET latest_version=?, application_type=?, updated_at=?, "
                  "state=CASE WHEN state='RETIRED' THEN state ELSE 'DRAFT' END WHERE project_id=? AND id=?",
                  (v, definition.get("application", "generic_web"), time.time(), project_id, test_id))
    return v


def get_test(project_id: int, test_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_tests WHERE project_id=? AND id=? AND deleted_at IS NULL", (project_id, test_id))


def list_tests(project_id: int, kind: Optional[str] = None, q: str = "", state: str = "", folder: str = "",
               application: str = "") -> List[dict]:
    sql, p = "SELECT * FROM studio_tests WHERE project_id=? AND deleted_at IS NULL", [project_id]
    if kind:
        sql += " AND kind=?"; p.append(kind)
    if q:
        sql += " AND (name LIKE ? OR test_key LIKE ? OR description LIKE ? OR tags_json LIKE ?)"
        p += [f"%{q}%"] * 4
    if state:
        sql += " AND state=?"; p.append(state)
    if folder:
        sql += " AND folder=?"; p.append(folder)
    if application:
        sql += " AND application_type=?"; p.append(application)
    return _select(sql + " ORDER BY updated_at DESC", p)


def update_test_meta(project_id: int, test_id: int, values: dict) -> Optional[dict]:
    allowed = {"name", "description", "folder", "priority", "tags"}
    vals = {("tags_json" if k == "tags" else k): (_j(v) if k == "tags" else v) for k, v in values.items() if k in allowed}
    if vals:
        vals["updated_at"] = time.time()
        _update("studio_tests", "project_id=? AND id=?", (project_id, test_id), vals)
    return get_test(project_id, test_id)


def set_test_state(project_id: int, test_id: int, state: str, approved_version: Optional[int] = None,
                   review_status: Optional[str] = None) -> None:
    vals: Dict[str, Any] = {"state": state, "updated_at": time.time()}
    if approved_version is not None:
        vals["approved_version"] = approved_version
    if review_status:
        vals["review_status"] = review_status
    _update("studio_tests", "project_id=? AND id=?", (project_id, test_id), vals)


def get_version(project_id: int, test_id: int, version: Optional[int] = None) -> Optional[dict]:
    if version is None:
        t = get_test(project_id, test_id)
        if not t:
            return None
        version = t["latest_version"]
    return _one("SELECT * FROM studio_test_versions WHERE project_id=? AND test_id=? AND version=?",
                (project_id, test_id, version))


def test_delete_blockers(project_id: int, test_id: int) -> List[str]:
    """Why a test may not be deleted (empty = it may). A test with history, an
    approval, or anything that depends on it is retired instead, never deleted."""
    t = get_test(project_id, test_id)
    if not t:
        return []
    out = []
    if t["is_system"]:
        out.append("it is a built-in component")
    if t["approved_version"] or t["state"] in ("APPROVED", "IN_REVIEW"):
        out.append("it has been submitted for review or approved")
    with _conn() as c:
        n_runs = c.execute("SELECT COUNT(*) FROM studio_runs WHERE project_id=? AND test_id=?",
                           (project_id, test_id)).fetchone()[0]
    if n_runs:
        out.append(f"it has execution history ({n_runs} run{'s' if n_runs != 1 else ''})")
    suites = suites_containing(project_id, test_id)
    if suites:
        out.append("it is a member of suite(s) " + ", ".join(s["name"] for s in suites[:5]))
    users = tests_using_component(project_id, test_id) if t["kind"] == "component" else []
    if users:
        out.append("it is used by " + ", ".join(u["test_key"] for u in users[:5]))
    return out


def delete_test(project_id: int, test_id: int, user_id: int) -> bool:
    """Soft delete (see test_delete_blockers, which the caller checks first)."""
    n = _update("studio_tests", "project_id=? AND id=? AND deleted_at IS NULL", (project_id, test_id),
                {"deleted_at": time.time(), "updated_at": time.time()})
    if n:
        log_test_event(project_id, test_id, user_id, "DELETED")
    return n > 0


def suites_containing(project_id: int, test_id: int) -> List[dict]:
    return [{"id": s["id"], "name": s["name"]} for s in list_suites(project_id)
            if any(int(m.get("test_id", 0)) == test_id for m in (s.get("members") or []))]


def list_versions(project_id: int, test_id: int) -> List[dict]:
    return _select("SELECT id, test_id, version, change_note, created_by, created_at FROM studio_test_versions "
                   "WHERE project_id=? AND test_id=? ORDER BY version DESC", (project_id, test_id))


def log_test_event(project_id: int, test_id: int, user_id: int, event: str, detail: Optional[dict] = None) -> None:
    _insert("studio_test_events", {"test_id": test_id, "project_id": project_id, "event": event,
                                   "detail_json": _j(detail or {}), "user_id": user_id, "created_at": time.time()})


def list_test_events(project_id: int, test_id: int) -> List[dict]:
    return _select("SELECT * FROM studio_test_events WHERE project_id=? AND test_id=? ORDER BY id DESC",
                   (project_id, test_id))


def recent_test_events(project_id: int, limit: int = 12) -> List[dict]:
    """Latest authoring activity across the project (Overview's activity feed)."""
    return _select("SELECT e.*, t.test_key, t.name AS test_name, t.kind AS test_kind FROM studio_test_events e "
                   "JOIN studio_tests t ON t.id=e.test_id AND t.project_id=e.project_id "
                   "WHERE e.project_id=? ORDER BY e.id DESC LIMIT ?", (project_id, int(limit)))


def tests_using_component(project_id: int, component_id: int) -> List[dict]:
    out = []
    for t in list_tests(project_id):
        v = get_version(project_id, t["id"])
        if v and f'"component_id": {component_id}' in json.dumps(v["definition"]):
            out.append({"id": t["id"], "test_key": t["test_key"], "name": t["name"], "kind": t["kind"]})
    return out


# ── Object repository ────────────────────────────────────────────────────────

def create_object(project_id: int, user_id: int, name: str, candidates: list, *, page: str = "",
                  object_type: str = "element", application_type: str = "generic_web", frame_path: str = "",
                  fingerprint: Optional[dict] = None, sensitive: bool = False) -> dict:
    now = time.time()
    oid = _insert("studio_objects", {
        "project_id": project_id, "application_type": application_type, "name": name, "page": page,
        "object_type": object_type, "candidates_json": _j(candidates), "frame_path": frame_path,
        "fingerprint_json": _j(fingerprint or {}), "sensitive": 1 if sensitive else 0, "version": 1,
        "created_by": user_id, "created_at": now, "updated_at": now})
    _insert("studio_object_versions", {"object_id": oid, "project_id": project_id, "version": 1,
                                       "candidates_json": _j(candidates), "reason": "Captured",
                                       "created_by": user_id, "created_at": now})
    return get_object(project_id, oid)


def find_object(project_id: int, application_type: str, page: str, candidates: list) -> Optional[dict]:
    """Duplicate detection: same page and same best locator."""
    if not candidates:
        return None
    best = candidates[0]
    for o in _select("SELECT * FROM studio_objects WHERE project_id=? AND application_type=? AND page=?",
                     (project_id, application_type, page)):
        if o["candidates"] and o["candidates"][0].get("strategy") == best.get("strategy") \
                and o["candidates"][0].get("value") == best.get("value"):
            return o
    return None


def get_object(project_id: int, object_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_objects WHERE project_id=? AND id=?", (project_id, object_id))


def list_objects(project_id: int, q: str = "") -> List[dict]:
    if q:
        return _select("SELECT * FROM studio_objects WHERE project_id=? AND (name LIKE ? OR page LIKE ?) ORDER BY page, name",
                       (project_id, f"%{q}%", f"%{q}%"))
    return _select("SELECT * FROM studio_objects WHERE project_id=? ORDER BY page, name", (project_id,))


def new_object_version(project_id: int, object_id: int, user_id: int, candidates: list, reason: str) -> Optional[dict]:
    o = get_object(project_id, object_id)
    if not o:
        return None
    v = int(o["version"]) + 1
    now = time.time()
    _insert("studio_object_versions", {"object_id": object_id, "project_id": project_id, "version": v,
                                       "candidates_json": _j(candidates), "reason": reason,
                                       "created_by": user_id, "created_at": now})
    _update("studio_objects", "project_id=? AND id=?", (project_id, object_id),
            {"candidates_json": _j(candidates), "version": v, "needs_review": 0, "updated_at": now})
    return get_object(project_id, object_id)


def update_object_meta(project_id: int, object_id: int, values: dict) -> Optional[dict]:
    vals = {k: v for k, v in values.items() if k in ("name", "page", "object_type")}
    if "sensitive" in values:
        vals["sensitive"] = 1 if values["sensitive"] else 0
    if vals:
        vals["updated_at"] = time.time()
        _update("studio_objects", "project_id=? AND id=?", (project_id, object_id), vals)
    return get_object(project_id, object_id)


def flag_object(project_id: int, object_id: int) -> None:
    _update("studio_objects", "project_id=? AND id=?", (project_id, object_id), {"needs_review": 1})


def list_object_versions(project_id: int, object_id: int) -> List[dict]:
    return _select("SELECT * FROM studio_object_versions WHERE project_id=? AND object_id=? ORDER BY version DESC",
                   (project_id, object_id))


def objects_used_by(project_id: int) -> Dict[int, List[dict]]:
    from core.automation_studio.model import referenced_objects
    out: Dict[int, List[dict]] = {}
    for t in list_tests(project_id):
        v = get_version(project_id, t["id"])
        if not v:
            continue
        for oid in referenced_objects(v["definition"] or {}):
            out.setdefault(oid, []).append({"id": t["id"], "test_key": t["test_key"], "name": t["name"]})
    return out


# ── Test data ────────────────────────────────────────────────────────────────

def save_dataset(project_id: int, user_id: int, name: str, columns: list, rows: list, description: str = "",
                 dataset_id: Optional[int] = None) -> dict:
    now = time.time()
    if dataset_id:
        _update("studio_datasets", "project_id=? AND id=?", (project_id, dataset_id),
                {"name": name, "columns_json": _j(columns), "rows_json": _j(rows), "description": description,
                 "updated_at": now})
        return get_dataset(project_id, dataset_id)
    did = _insert("studio_datasets", {"project_id": project_id, "name": name, "description": description,
                                      "columns_json": _j(columns), "rows_json": _j(rows),
                                      "created_by": user_id, "created_at": now, "updated_at": now})
    return get_dataset(project_id, did)


def get_dataset(project_id: int, dataset_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_datasets WHERE project_id=? AND id=?", (project_id, dataset_id))


def list_datasets(project_id: int) -> List[dict]:
    return _select("SELECT * FROM studio_datasets WHERE project_id=? ORDER BY name", (project_id,))


def delete_dataset(project_id: int, dataset_id: int) -> bool:
    with _conn() as c:
        return c.execute("DELETE FROM studio_datasets WHERE project_id=? AND id=?", (project_id, dataset_id)).rowcount > 0


# ── Suites ───────────────────────────────────────────────────────────────────

def save_suite(project_id: int, user_id: int, data: dict, suite_id: Optional[int] = None) -> dict:
    now = time.time()
    vals = {"name": data["name"], "description": data.get("description", ""),
            "members_json": _j(data.get("members") or []), "parallelism": max(1, min(8, int(data.get("parallelism") or 1))),
            "stop_on_failure": 1 if data.get("stop_on_failure") else 0,
            "browsers_json": _j(data.get("browsers") or ["chromium"]), "environment_id": data.get("environment_id"),
            "tags_json": _j(data.get("tags") or []), "updated_at": now}
    if suite_id:
        _update("studio_suites", "project_id=? AND id=?", (project_id, suite_id), vals)
        return get_suite(project_id, suite_id)
    vals.update({"project_id": project_id, "created_by": user_id, "created_at": now})
    return get_suite(project_id, _insert("studio_suites", vals))


def get_suite(project_id: int, suite_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_suites WHERE project_id=? AND id=?", (project_id, suite_id))


def list_suites(project_id: int) -> List[dict]:
    return _select("SELECT * FROM studio_suites WHERE project_id=? ORDER BY name", (project_id,))


def delete_suite(project_id: int, suite_id: int) -> bool:
    with _conn() as c:
        return c.execute("DELETE FROM studio_suites WHERE project_id=? AND id=?", (project_id, suite_id)).rowcount > 0


# ── Runs (the execution queue) ───────────────────────────────────────────────

def enqueue_run(project_id: int, user_id: int, *, kind: str, test_id: Optional[int] = None,
                test_version: Optional[int] = None, suite_id: Optional[int] = None,
                parent_run_id: Optional[int] = None, environment_id: Optional[int] = None,
                dataset_id: Optional[int] = None, browser: str = "chromium", runner_provider: str = "local",
                trigger: str = "manual", depends_on: Optional[list] = None, status: str = "QUEUED",
                is_fixture: bool = False) -> dict:
    rid = _insert("studio_runs", {
        "project_id": project_id, "kind": kind, "test_id": test_id, "test_version": test_version,
        "suite_id": suite_id, "parent_run_id": parent_run_id, "environment_id": environment_id,
        "dataset_id": dataset_id, "browser": browser, "runner_provider": runner_provider, "status": status,
        "requested_by": user_id, "trigger": trigger, "depends_on_run_ids_json": _j(depends_on or []),
        "is_fixture_environment": 1 if is_fixture else 0, "created_at": time.time()})
    return get_run(project_id, rid)


def get_run(project_id: int, run_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_runs WHERE project_id=? AND id=?", (project_id, run_id))


def get_run_unscoped(run_id: int) -> Optional[dict]:
    """Worker-side only: the caller must revalidate the run's project scope."""
    return _one("SELECT * FROM studio_runs WHERE id=?", (run_id,))


def list_runs(project_id: int, limit: int = 100, test_id: Optional[int] = None, suite_id: Optional[int] = None,
              parent_run_id: Optional[int] = None, top_level_only: bool = False) -> List[dict]:
    sql, p = "SELECT * FROM studio_runs WHERE project_id=?", [project_id]
    if test_id:
        sql += " AND test_id=?"; p.append(test_id)
    if suite_id:
        sql += " AND suite_id=?"; p.append(suite_id)
    if parent_run_id:
        sql += " AND parent_run_id=?"; p.append(parent_run_id)
    elif top_level_only:
        sql += " AND parent_run_id IS NULL"
    return _select(sql + " ORDER BY id DESC LIMIT ?", p + [int(limit)])


def claim_next_run(worker_id: str, providers: Iterable[str] = ("local",), lease_seconds: int = 120,
                   project_id: Optional[int] = None, environment_ids: Optional[Iterable[int]] = None) -> Optional[dict]:
    """Atomically take the oldest runnable QUEUED test run. Suite parent runs
    are not claimed (their state is derived from children). A run whose
    dependencies have not PASSED waits; if a dependency ended in any other
    terminal state the run is BLOCKED rather than executed.

    ``environment_ids`` restricts a customer agent to the environments it was
    registered for (an empty list means: none)."""
    providers = list(providers)
    env_ids = None if environment_ids is None else [int(x) for x in environment_ids]
    if env_ids is not None and not env_ids:
        return None
    now = time.time()
    blocked_parents: List[tuple] = []
    try:
        return _claim(worker_id, providers, lease_seconds, project_id, now, blocked_parents, env_ids)
    finally:
        for pid, parent in blocked_parents:
            refresh_parent(pid, parent)


def _claim(worker_id, providers, lease_seconds, project_id, now, blocked_parents, env_ids=None) -> Optional[dict]:
    with _conn() as c:
        c.execute("BEGIN IMMEDIATE")
        sql = ("SELECT * FROM studio_runs WHERE status='QUEUED' AND kind='test' AND runner_provider IN (%s)"
               % ",".join("?" * len(providers)))
        params: List[Any] = list(providers)
        if project_id is not None:
            sql += " AND project_id=?"; params.append(project_id)
        if env_ids is not None:
            sql += " AND environment_id IN (%s)" % ",".join("?" * len(env_ids)); params += env_ids
        rows = c.execute(sql + " ORDER BY priority, id LIMIT 50", params).fetchall()
        for r in rows:
            if r["parent_run_id"]:
                p = c.execute("SELECT summary_json, status FROM studio_runs WHERE id=?", (r["parent_run_id"],)).fetchone()
                limit = int((json.loads(p[0] or "{}") or {}).get("parallelism") or 1) if p else 1
                running = c.execute("SELECT COUNT(*) FROM studio_runs WHERE parent_run_id=? AND status='RUNNING'",
                                    (r["parent_run_id"],)).fetchone()[0]
                if running >= limit:
                    continue
            deps = json.loads(r["depends_on_run_ids_json"] or "[]")
            if deps:
                states = [x[0] for x in c.execute(
                    f"SELECT status FROM studio_runs WHERE id IN ({','.join('?' * len(deps))})", deps).fetchall()]
                if any(s in TERMINAL_RUN_STATES and s != "PASSED" for s in states):
                    c.execute("UPDATE studio_runs SET status='BLOCKED', verdict_reason=?, finished_at=? WHERE id=?",
                              ("Not run: a test this one depends on did not pass", now, r["id"]))
                    if r["parent_run_id"]:
                        blocked_parents.append((r["project_id"], r["parent_run_id"]))
                    continue
                if not all(s == "PASSED" for s in states):
                    continue
            got = c.execute("UPDATE studio_runs SET status='RUNNING', worker_id=?, started_at=?, lease_expires_at=? "
                            "WHERE id=? AND status='QUEUED'", (worker_id, now, now + lease_seconds, r["id"])).rowcount
            if got:
                return _row(c.execute("SELECT * FROM studio_runs WHERE id=?", (r["id"],)).fetchone())
    return None


def heartbeat(run_id: int, worker_id: str, lease_seconds: int = 120) -> bool:
    """Extend the lease; returns False if the run was cancelled or taken away."""
    with _conn() as c:
        r = c.execute("SELECT status, worker_id, cancel_requested FROM studio_runs WHERE id=?", (run_id,)).fetchone()
        if not r or r[0] != "RUNNING" or r[1] != worker_id:
            return False
        c.execute("UPDATE studio_runs SET lease_expires_at=? WHERE id=?", (time.time() + lease_seconds, run_id))
        return not r[2]


def expire_stale_leases() -> int:
    """A run whose worker stopped heartbeating is BLOCKED, never re-run
    automatically: it may have been part-way through a data-changing step."""
    now = time.time()
    with _conn() as c:
        return c.execute("UPDATE studio_runs SET status='BLOCKED', verdict_reason='The runner stopped responding during "
                         "this run. It was not re-run automatically because steps may have changed data.', "
                         "finished_at=? WHERE status='RUNNING' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?",
                         (now, now)).rowcount


def request_cancel(project_id: int, run_id: int) -> Optional[dict]:
    now = time.time()
    with _conn() as c:
        c.execute("UPDATE studio_runs SET status='CANCELLED', verdict_reason='Cancelled before it started', finished_at=? "
                  "WHERE project_id=? AND (id=? OR parent_run_id=?) AND status='QUEUED'", (now, project_id, run_id, run_id))
        c.execute("UPDATE studio_runs SET cancel_requested=1 WHERE project_id=? AND (id=? OR parent_run_id=?) "
                  "AND status='RUNNING'", (project_id, run_id, run_id))
    refresh_parent(project_id, run_id)
    return get_run(project_id, run_id)


def finish_run(run_id: int, status: str, reason: str, summary: dict, evidence_dir: str = "") -> None:
    if status not in TERMINAL_RUN_STATES:
        raise ValueError(status)
    _update("studio_runs", "id=? AND status NOT IN ('PASSED','FAILED','NOT_VERIFIED','BLOCKED','CANCELLED')", (run_id,),
            {"status": status, "verdict_reason": reason, "summary_json": _j(summary), "evidence_dir": evidence_dir,
             "finished_at": time.time(), "lease_expires_at": None})
    r = get_run_unscoped(run_id)
    if r and r.get("parent_run_id"):
        refresh_parent(r["project_id"], r["parent_run_id"])


def set_run_rca(project_id: int, run_id: int, rca: dict) -> None:
    _update("studio_runs", "project_id=? AND id=?", (project_id, run_id), {"rca_json": _j(rca)})


def refresh_parent(project_id: int, parent_id: int) -> None:
    """A suite run's status is derived from its child runs only."""
    parent = get_run(project_id, parent_id)
    if not parent or parent["kind"] != "suite":
        return
    kids = list_runs(project_id, limit=1000, parent_run_id=parent_id)
    if not kids:
        return
    states = [k["status"] for k in kids]
    counts = {s: states.count(s) for s in set(states)}
    if all(s in TERMINAL_RUN_STATES for s in states):
        if counts.get("CANCELLED") == len(states):
            st = "CANCELLED"
        elif counts.get("FAILED"):
            st = "FAILED"
        elif counts.get("BLOCKED") or counts.get("CANCELLED"):
            st = "BLOCKED"
        elif counts.get("NOT_VERIFIED"):
            st = "NOT_VERIFIED"
        else:
            st = "PASSED"
        reason = ", ".join(f"{v} {k.lower().replace('_', ' ')}" for k, v in sorted(counts.items()))
        _update("studio_runs", "id=?", (parent_id,), {"status": st, "verdict_reason": reason,
                                                       "summary_json": _j({"counts": counts}),
                                                       "finished_at": time.time()})
    else:
        _update("studio_runs", "id=? AND status NOT IN ('PASSED','FAILED','NOT_VERIFIED','BLOCKED','CANCELLED')",
                (parent_id,), {"status": "RUNNING" if counts.get("RUNNING") or any(s in TERMINAL_RUN_STATES for s in states)
                               else "QUEUED", "summary_json": _j({"counts": counts}),
                               "started_at": parent.get("started_at") or time.time()})


def add_run_step(run_id: int, project_id: int, rec: dict) -> int:
    vals = {k: rec.get(k) for k in ("seq", "node_id", "path", "iteration", "action", "description", "status", "message",
                                     "expected", "actual", "attempts", "winning_candidate", "winning_index",
                                     "object_id", "screenshot", "started_at", "duration_ms")}
    vals = {k: (v if v is not None else ("" if k not in ("winning_index", "object_id", "started_at") else None))
            for k, v in vals.items()}
    vals["duration_ms"] = int(vals.get("duration_ms") or 0)
    vals["attempts"] = int(vals.get("attempts") or 0)
    vals.update({"run_id": run_id, "project_id": project_id, "is_assertion": 1 if rec.get("is_assertion") else 0,
                 "mutating": 1 if rec.get("mutating") else 0,
                 "candidates_report_json": _j(rec.get("candidates_report") or [])})
    detail = rec.get("detail")
    if isinstance(detail, dict) and detail:
        from core.automation_studio.redaction import scrub_text
        raw = scrub_text(_j(detail))
        vals["detail_json"] = raw if len(raw) <= 64000 else _j({"kind": detail.get("kind", ""), "truncated": True})
    return _insert("studio_run_steps", vals)


def list_run_steps(project_id: int, run_id: int) -> List[dict]:
    return _select("SELECT * FROM studio_run_steps WHERE project_id=? AND run_id=? ORDER BY seq", (project_id, run_id))


def add_run_log(run_id: int, project_id: int, message: str, level: str = "info") -> None:
    from core.automation_studio.redaction import scrub_text
    _insert("studio_run_logs", {"run_id": run_id, "project_id": project_id, "level": level,
                                "message": scrub_text(message)[:2000], "created_at": time.time()})


def list_run_logs(project_id: int, run_id: int) -> List[dict]:
    return _select("SELECT * FROM studio_run_logs WHERE project_id=? AND run_id=? ORDER BY id", (project_id, run_id))


# ── Schedules ────────────────────────────────────────────────────────────────

def save_schedule(project_id: int, user_id: int, data: dict) -> dict:
    sid = _insert("studio_schedules", {
        "project_id": project_id, "name": data["name"], "suite_id": data["suite_id"],
        "environment_id": data["environment_id"], "interval_minutes": int(data.get("interval_minutes") or 0),
        "daily_at": data.get("daily_at") or "", "next_run_at": data.get("next_run_at"),
        "enabled": 1, "created_by": user_id, "created_at": time.time()})
    return _one("SELECT * FROM studio_schedules WHERE id=?", (sid,))


def list_schedules(project_id: int) -> List[dict]:
    return _select("SELECT * FROM studio_schedules WHERE project_id=? ORDER BY name", (project_id,))


def due_schedules(now: float) -> List[dict]:
    return _select("SELECT * FROM studio_schedules WHERE enabled=1 AND next_run_at IS NOT NULL AND next_run_at <= ?", (now,))


def all_enabled_schedules() -> List[dict]:
    """Every enabled schedule regardless of next_run_at — OPS-015's missed-run
    check needs to see one that is overdue by more than one interval, not just
    "due now" (due_schedules() above is still what run_due_schedules() itself
    uses to decide what to actually enqueue)."""
    return _select("SELECT * FROM studio_schedules WHERE enabled=1 AND next_run_at IS NOT NULL")


def update_schedule(project_id: int, schedule_id: int, values: dict) -> None:
    _update("studio_schedules", "project_id=? AND id=?", (project_id, schedule_id), values)


def delete_schedule(project_id: int, schedule_id: int) -> bool:
    with _conn() as c:
        return c.execute("DELETE FROM studio_schedules WHERE project_id=? AND id=?", (project_id, schedule_id)).rowcount > 0


# ── Workers / agents ─────────────────────────────────────────────────────────

RUNNER_TOKEN_TTL_DAYS_DEFAULT = 90


def runner_token_ttl_seconds() -> float:
    """VAPT-032: lifetime of a runner (agent) token. STUDIO_RUNNER_TOKEN_TTL_DAYS,
    default 90; a missing, unparseable or non-positive value falls back to the default."""
    try:
        days = float(os.environ.get("STUDIO_RUNNER_TOKEN_TTL_DAYS", "") or RUNNER_TOKEN_TTL_DAYS_DEFAULT)
    except ValueError:
        days = RUNNER_TOKEN_TTL_DAYS_DEFAULT
    if days <= 0:
        days = RUNNER_TOKEN_TTL_DAYS_DEFAULT
    return days * 86400.0


def register_worker(name: str, kind: str, project_id: Optional[int], user_id: int, capabilities: dict) -> tuple:
    token = "qwa_" + _secrets.token_urlsafe(32)
    now = time.time()
    wid = _insert("studio_workers", {"project_id": project_id, "name": name, "kind": kind,
                                     "token_hash": _hash(token), "capabilities_json": _j(capabilities),
                                     "created_by": user_id, "created_at": now,
                                     "token_issued_at": now, "token_expires_at": now + runner_token_ttl_seconds()})
    return _one("SELECT * FROM studio_workers WHERE id=?", (wid,)), token


def rotate_worker_token(project_id: int, worker_id: int, user_id: int) -> Optional[tuple]:
    """VAPT-032: replace a runner's token (the old one stops working at once)
    and restart its lifetime. The rotating user becomes the runner's
    accountable registrant. Returns (worker, new_token) or None."""
    token = "qwa_" + _secrets.token_urlsafe(32)
    now = time.time()
    n = _update("studio_workers", "id=? AND project_id=? AND revoked=0 AND kind IN ('agent','cloud')",
                (worker_id, project_id),
                {"token_hash": _hash(token), "token_issued_at": now,
                 "token_expires_at": now + runner_token_ttl_seconds(), "created_by": user_id})
    if not n:
        return None
    return _one("SELECT * FROM studio_workers WHERE id=?", (worker_id,)), token


def worker_token_lookup(token: str) -> tuple:
    """(worker, status) for a runner token; status is "ok", "expired" or
    "unknown" (worker is None unless "ok"). A row whose expiry was never stamped
    (created before VAPT-032) is treated as issued now and given a full lifetime."""
    if not token:
        return None, "unknown"
    now = time.time()
    with _conn() as c:
        r = c.execute("SELECT * FROM studio_workers WHERE token_hash=? AND revoked=0 AND token_hash!=''",
                      (_hash(token),)).fetchone()
        if r is None:
            return None, "unknown"
        if r["token_expires_at"] is None:
            c.execute("UPDATE studio_workers SET token_issued_at=COALESCE(token_issued_at, ?), token_expires_at=? "
                      "WHERE id=? AND token_expires_at IS NULL", (now, now + runner_token_ttl_seconds(), r["id"]))
            r = c.execute("SELECT * FROM studio_workers WHERE id=?", (r["id"],)).fetchone()
    if float(r["token_expires_at"]) <= now:
        return None, "expired"
    return _row(r), "ok"


def worker_by_token(token: str) -> Optional[dict]:
    return worker_token_lookup(token)[0]


def approval_parties(project_id: int, test_id: int, version: int) -> Dict[str, Optional[int]]:
    """VAPT-023: who may NOT approve this version: its author (the person who
    saved it, i.e. the last editor) and whoever submitted it for review."""
    v = _one("SELECT created_by FROM studio_test_versions WHERE project_id=? AND test_id=? AND version=?",
             (project_id, test_id, version))
    sub = _one("SELECT user_id FROM studio_test_events WHERE project_id=? AND test_id=? AND event='SUBMIT' "
               "ORDER BY id DESC LIMIT 1", (project_id, test_id))
    return {"last_edited_by": (v or {}).get("created_by"), "submitted_by": (sub or {}).get("user_id")}


def touch_worker(worker_id: int, status: str, current_run_id: Optional[int] = None,
                 reported: Optional[dict] = None) -> None:
    vals: Dict[str, Any] = {"last_seen_at": time.time(), "status": status, "current_run_id": current_run_id}
    if reported is not None:
        # what the agent says about itself (version, browsers, host); never the
        # server-side assignment (environment_ids), which only an admin sets
        w = _one("SELECT capabilities_json FROM studio_workers WHERE id=?", (worker_id,)) or {}
        caps = dict(w.get("capabilities") or {})
        caps["reported"] = {k: reported[k] for k in ("version", "browsers", "hostname", "platform", "python", "playwright",
                                                     "concurrency") if k in reported}
        vals["capabilities_json"] = _j(caps)
    _update("studio_workers", "id=?", (worker_id,), vals)


def touch_worker_seen(worker_id: int) -> None:
    """Liveness only (status untouched): used while a long browser self-test runs."""
    _update("studio_workers", "id=?", (worker_id,), {"last_seen_at": time.time()})


def set_worker_health(worker_id: int, health: dict) -> None:
    """The runner's own browser self-test result (see worker.browser_self_test)."""
    w = _one("SELECT capabilities_json FROM studio_workers WHERE id=?", (worker_id,)) or {}
    caps = dict(w.get("capabilities") or {})
    caps["health"] = health
    if isinstance(health.get("installed"), dict):
        # report the engines actually installed, not a hard-coded list
        caps["browsers"] = [k for k, v in health["installed"].items() if v]
    if (health.get("checked_at") or 0) >= (caps.get("health_requested_at") or 0):
        caps.pop("health_requested_at", None)
    _update("studio_workers", "id=?", (worker_id,), {"capabilities_json": _j(caps)})


def request_worker_health_check(project_id: int, worker_id: int) -> Optional[dict]:
    """Ask a runner this project can see to launch and close a browser now. The
    runner does it on its next poll and reports the result; QAVA never infers it."""
    w = _one("SELECT * FROM studio_workers WHERE id=? AND (project_id IS NULL OR project_id=?) AND revoked=0",
             (worker_id, project_id))
    if not w:
        return None
    caps = dict(w.get("capabilities") or {})
    caps["health_requested_at"] = time.time()
    _update("studio_workers", "id=?", (worker_id,), {"capabilities_json": _j(caps)})
    return _one("SELECT * FROM studio_workers WHERE id=?", (worker_id,))


def worker_health_requested(worker_id: int) -> bool:
    w = _one("SELECT capabilities_json FROM studio_workers WHERE id=?", (worker_id,)) or {}
    caps = w.get("capabilities") or {}
    return bool(caps.get("health_requested_at")) and (caps.get("health_requested_at") or 0) > ((caps.get("health") or {}).get("checked_at") or 0)


def set_worker_environments(project_id: int, worker_id: int, environment_ids: List[int]) -> bool:
    w = _one("SELECT capabilities_json FROM studio_workers WHERE id=? AND project_id=?", (worker_id, project_id))
    if not w:
        return False
    caps = dict(w.get("capabilities") or {})
    caps["environment_ids"] = [int(x) for x in environment_ids]
    return _update("studio_workers", "id=? AND project_id=?", (worker_id, project_id), {"capabilities_json": _j(caps)}) > 0


def upsert_local_worker(name: str, capabilities: dict) -> dict:
    w = _one("SELECT * FROM studio_workers WHERE kind='local' AND name=?", (name,))
    if w:
        # STARTING until its browser self-test reports (see worker.run_forever)
        _update("studio_workers", "id=?", (w["id"],), {"capabilities_json": _j(capabilities), "last_seen_at": time.time(),
                                                      "status": "STARTING"})
        return _one("SELECT * FROM studio_workers WHERE id=?", (w["id"],))
    wid = _insert("studio_workers", {"project_id": None, "name": name, "kind": "local", "capabilities_json": _j(capabilities),
                                     "status": "STARTING", "last_seen_at": time.time(), "created_at": time.time()})
    return _one("SELECT * FROM studio_workers WHERE id=?", (wid,))


def list_workers(project_id: int) -> List[dict]:
    return _select("SELECT * FROM studio_workers WHERE (project_id IS NULL OR project_id=?) AND revoked=0 "
                   "ORDER BY kind, name", (project_id,))


def revoke_worker(project_id: int, worker_id: int) -> bool:
    return _update("studio_workers", "id=? AND project_id=?", (worker_id, project_id), {"revoked": 1, "status": "REVOKED"}) > 0


# ── Recorder sessions ────────────────────────────────────────────────────────

def create_recorder_session(project_id: int, environment_id: int, user_id: int, name: str, allowed_hosts: list,
                            application_type: str, test_id: Optional[int] = None, ttl: int = 7200) -> dict:
    code = "-".join(_secrets.token_hex(2).upper() for _ in range(3))
    now = time.time()
    sid = _insert("studio_recorder_sessions", {
        "project_id": project_id, "environment_id": environment_id, "user_id": user_id, "test_id": test_id,
        "name": name, "pairing_code": code, "allowed_hosts_json": _j(allowed_hosts),
        "application_type": application_type, "created_at": now, "expires_at": now + ttl})
    return get_recorder_session(project_id, sid)


def get_recorder_session(project_id: int, session_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_recorder_sessions WHERE project_id=? AND id=?", (project_id, session_id))


def list_recorder_sessions(project_id: int, limit: int = 20) -> List[dict]:
    return _select("SELECT * FROM studio_recorder_sessions WHERE project_id=? ORDER BY id DESC LIMIT ?", (project_id, limit))


def claim_recorder_session(pairing_code: str) -> Optional[tuple]:
    """Exchange a one-time pairing code for a session token. The code works once."""
    token = "qrs_" + _secrets.token_urlsafe(32)
    now = time.time()
    with _conn() as c:
        r = c.execute("SELECT * FROM studio_recorder_sessions WHERE pairing_code=? AND status='WAITING_FOR_EXTENSION' "
                      "AND expires_at > ?", ((pairing_code or "").strip().upper(), now)).fetchone()
        if not r:
            return None
        c.execute("UPDATE studio_recorder_sessions SET status='RECORDING', token_hash=?, pairing_code=? WHERE id=?",
                  (_hash(token), "USED-" + _secrets.token_hex(6), r["id"]))
        r = c.execute("SELECT * FROM studio_recorder_sessions WHERE id=?", (r["id"],)).fetchone()
    return _row(r), token


def recorder_session_by_token(token: str) -> Optional[dict]:
    with _conn() as c:
        r = c.execute("SELECT * FROM studio_recorder_sessions WHERE token_hash=? AND status='RECORDING' AND expires_at > ?",
                      (_hash(token or ""), time.time())).fetchone()
    return _row(r)


def add_recorder_events(session: dict, events: List[dict]) -> dict:
    """Idempotent by sequence number: a re-sent event is ignored, never duplicated."""
    accepted = dup = 0
    with _conn() as c:
        for e in events:
            try:
                c.execute("INSERT INTO studio_recorder_events (session_id, project_id, seq, payload_json, received_at) "
                          "VALUES (?,?,?,?,?)", (session["id"], session["project_id"], int(e["seq"]), _j(e), time.time()))
                accepted += 1
            except sqlite3.IntegrityError:
                dup += 1
        last = c.execute("SELECT COALESCE(MAX(seq),0) FROM studio_recorder_events WHERE session_id=?",
                         (session["id"],)).fetchone()[0]
        c.execute("UPDATE studio_recorder_sessions SET last_seq=? WHERE id=?", (last, session["id"]))
    return {"accepted": accepted, "duplicates": dup, "last_seq": last}


def list_recorder_events(project_id: int, session_id: int) -> List[dict]:
    rows = _select("SELECT seq, payload_json, received_at FROM studio_recorder_events WHERE project_id=? AND session_id=? "
                   "ORDER BY seq", (project_id, session_id))
    with _conn() as c:
        raw = c.execute("SELECT payload_json FROM studio_recorder_events WHERE project_id=? AND session_id=? ORDER BY seq",
                        (project_id, session_id)).fetchall()
    return [json.loads(r[0]) for r in raw] if rows or raw else []


def set_recorder_edits(project_id: int, session_id: int, edits: dict) -> None:
    _update("studio_recorder_sessions", "project_id=? AND id=? AND status='RECORDING'", (project_id, session_id),
            {"edits_json": _j(edits)})


def set_recorder_paused(project_id: int, session_id: int, paused: bool) -> None:
    _update("studio_recorder_sessions", "project_id=? AND id=? AND status='RECORDING'", (project_id, session_id),
            {"paused": 1 if paused else 0})


def finish_recorder_session(project_id: int, session_id: int, status: str = "FINISHED",
                            test_id: Optional[int] = None) -> None:
    vals: Dict[str, Any] = {"status": status, "finished_at": time.time(), "token_hash": ""}
    if test_id:
        vals["test_id"] = test_id
    _update("studio_recorder_sessions", "project_id=? AND id=?", (project_id, session_id), vals)


# ── Discovery ────────────────────────────────────────────────────────────────

def add_source(project_id: int, user_id: int, title: str, kind: str, text: str, filename: str = "") -> dict:
    sha = hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest()
    existing = _one("SELECT * FROM studio_sources WHERE project_id=? AND sha256=?", (project_id, sha))
    if existing:
        return existing
    sid = _insert("studio_sources", {"project_id": project_id, "title": title, "kind": kind, "filename": filename,
                                     "sha256": sha, "text": text, "created_by": user_id, "created_at": time.time()})
    return _one("SELECT * FROM studio_sources WHERE id=?", (sid,))


def list_sources(project_id: int) -> List[dict]:
    return _select("SELECT id, project_id, title, kind, filename, sha256, created_by, created_at, length(text) AS chars "
                   "FROM studio_sources WHERE project_id=? ORDER BY id DESC", (project_id,))


def get_source(project_id: int, source_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_sources WHERE project_id=? AND id=?", (project_id, source_id))


def save_process(project_id: int, user_id: int, data: dict, process_id: Optional[int] = None) -> dict:
    now = time.time()
    vals = {"name": data["name"], "domain": data.get("domain", ""), "description": data.get("description", ""),
            "steps_json": _j(data.get("steps") or []), "scenarios_json": _j(data.get("scenarios") or []),
            "actors_json": _j(data.get("actors") or []), "source_ids_json": _j(data.get("source_ids") or []),
            "confidence": float(data.get("confidence") or 0), "generated_by": data.get("generated_by", "rules"),
            "review_status": data.get("review_status", "NEEDS_REVIEW"), "updated_at": now,
            "module": data.get("module") or "", "functional_area": data.get("functional_area") or "",
            "meta_json": _j(data.get("meta") or {})}
    if data.get("discovery_id"):
        vals["discovery_id"] = int(data["discovery_id"])
    if process_id:
        vals["updated_by"] = user_id
        _update("studio_processes", "project_id=? AND id=?", (project_id, process_id), vals)
        return get_process(project_id, process_id)
    vals.update({"project_id": project_id, "created_by": user_id, "created_at": now})
    return get_process(project_id, _insert("studio_processes", vals))


def get_process(project_id: int, process_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_processes WHERE project_id=? AND id=?", (project_id, process_id))


def list_processes(project_id: int) -> List[dict]:
    return _select("SELECT * FROM studio_processes WHERE project_id=? ORDER BY domain, name", (project_id,))


def set_process_review(project_id: int, process_id: int, status: str, user_id: int) -> None:
    _update("studio_processes", "project_id=? AND id=?", (project_id, process_id),
            {"review_status": status, "reviewed_by": user_id, "updated_at": time.time()})


def delete_process(project_id: int, process_id: int) -> bool:
    with _conn() as c:
        return c.execute("DELETE FROM studio_processes WHERE project_id=? AND id=?", (project_id, process_id)).rowcount > 0


# ── Healing proposals ────────────────────────────────────────────────────────

def add_healing(project_id: int, data: dict) -> dict:
    hid = _insert("studio_healing", {
        "project_id": project_id, "object_id": data.get("object_id"), "test_id": data.get("test_id"),
        "run_id": data.get("run_id"), "node_id": data.get("node_id", ""), "kind": data.get("kind", "locator"),
        "current_json": _j(data.get("current") or []), "proposed_json": _j(data.get("proposed") or []),
        "evidence_json": _j(data.get("evidence") or {}), "confidence": float(data.get("confidence") or 0),
        "created_at": time.time()})
    return _one("SELECT * FROM studio_healing WHERE id=?", (hid,))


def list_healing(project_id: int, status: str = "") -> List[dict]:
    if status:
        return _select("SELECT * FROM studio_healing WHERE project_id=? AND status=? ORDER BY id DESC", (project_id, status))
    return _select("SELECT * FROM studio_healing WHERE project_id=? ORDER BY id DESC", (project_id,))


def get_healing(project_id: int, healing_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_healing WHERE project_id=? AND id=?", (project_id, healing_id))


def decide_healing(project_id: int, healing_id: int, status: str, user_id: int) -> None:
    _update("studio_healing", "project_id=? AND id=? AND status='PROPOSED'", (project_id, healing_id),
            {"status": status, "decided_by": user_id, "decided_at": time.time()})


# ── Phase 3: discovery runs, requirements, generated test cases, traceability ─

def set_process_flow(project_id: int, process_id: int, flow: dict) -> Optional[dict]:
    _update("studio_processes", "project_id=? AND id=?", (project_id, process_id),
            {"flow_json": _j(flow or {}), "updated_at": time.time()})
    return get_process(project_id, process_id)


def add_discovery(project_id: int, user_id: int, source_ids: list, mode: str, summary: dict, stats: dict) -> dict:
    did = _insert("studio_discoveries", {"project_id": project_id, "source_ids_json": _j(source_ids), "mode": mode,
                                         "summary_json": _j(summary), "stats_json": _j(stats),
                                         "created_by": user_id, "created_at": time.time()})
    return get_discovery(project_id, did)


def get_discovery(project_id: int, discovery_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_discoveries WHERE project_id=? AND id=?", (project_id, discovery_id))


def list_discoveries(project_id: int, limit: int = 20) -> List[dict]:
    return _select("SELECT * FROM studio_discoveries WHERE project_id=? ORDER BY id DESC LIMIT ?", (project_id, int(limit)))


def _next_seq_key(table: str, col: str, project_id: int, prefix: str) -> str:
    with _conn() as c:
        n = c.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id=?", (project_id,)).fetchone()[0]
    return f"{prefix}-{n + 1:04d}"


def upsert_requirement(project_id: int, user_id: int, data: dict) -> dict:
    """Insert a discovered requirement, or return the existing one with the same
    fingerprint (re-running discovery never duplicates or resets a reviewed one)."""
    fp = data["fingerprint"]
    existing = _one("SELECT * FROM studio_requirements WHERE project_id=? AND fingerprint=?", (project_id, fp))
    if existing:
        existing["existing"] = True
        return existing
    now = time.time()
    for _ in range(5):
        try:
            rid = _insert("studio_requirements", {
                "project_id": project_id, "req_key": _next_seq_key("studio_requirements", "req_key", project_id, "REQ"),
                "source_id": data.get("source_id"), "process_id": data.get("process_id"),
                "discovery_id": data.get("discovery_id"), "kind": data.get("kind", "requirement"),
                "text": data["text"][:2000], "module": data.get("module") or "",
                "functional_area": data.get("functional_area") or "", "conditions_json": _j(data.get("conditions") or []),
                "source_ref_json": _j(data.get("source_ref") or {}), "meta_json": _j(data.get("meta") or {}),
                "fingerprint": fp, "generated_by": data.get("generated_by", "rules"),
                "created_by": user_id, "created_at": now, "updated_at": now})
            return get_requirement(project_id, rid)
        except sqlite3.IntegrityError:
            existing = _one("SELECT * FROM studio_requirements WHERE project_id=? AND fingerprint=?", (project_id, fp))
            if existing:
                existing["existing"] = True
                return existing
            time.sleep(0.01)
    raise RuntimeError("could not allocate a requirement key")


def get_requirement(project_id: int, requirement_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_requirements WHERE project_id=? AND id=?", (project_id, requirement_id))


def list_requirements(project_id: int, kind: str = "", process_id: Optional[int] = None, status: str = "") -> List[dict]:
    sql, p = "SELECT * FROM studio_requirements WHERE project_id=?", [project_id]
    if kind:
        sql += " AND kind=?"; p.append(kind)
    if process_id:
        sql += " AND process_id=?"; p.append(int(process_id))
    if status:
        sql += " AND review_status=?"; p.append(status)
    return _select(sql + " ORDER BY id", p)


def update_requirement(project_id: int, requirement_id: int, values: dict,
                       user_id: Optional[int] = None) -> Optional[dict]:
    vals: Dict[str, Any] = {}
    for k in ("text", "kind", "module", "functional_area"):
        if k in values and values[k] is not None:
            vals[k] = str(values[k])[:2000]
    if "process_id" in values:
        vals["process_id"] = values["process_id"]
    if vals:
        vals.update({"review_status": "NEEDS_REVIEW", "updated_at": time.time()})
        if user_id is not None:
            vals["updated_by"] = user_id
        _update("studio_requirements", "project_id=? AND id=?", (project_id, requirement_id), vals)
    return get_requirement(project_id, requirement_id)


def set_requirement_review(project_id: int, requirement_id: int, status: str, user_id: int) -> None:
    _update("studio_requirements", "project_id=? AND id=?", (project_id, requirement_id),
            {"review_status": status, "reviewed_by": user_id, "updated_at": time.time()})


def add_design(project_id: int, user_id: int, data: dict) -> dict:
    """A generated test case. Same fingerprint already generated -> the existing
    row is returned (marked ``existing``), never a second copy."""
    fp = data["fingerprint"]
    existing = _one("SELECT * FROM studio_test_designs WHERE project_id=? AND fingerprint=?", (project_id, fp))
    if existing:
        existing["existing"] = True
        return existing
    now = time.time()
    for _ in range(5):
        try:
            did = _insert("studio_test_designs", {
                "project_id": project_id, "design_key": _next_seq_key("studio_test_designs", "design_key", project_id, "TD"),
                "process_id": data.get("process_id"), "name": data["name"][:200], "module": data.get("module") or "",
                "test_type": data["test_type"], "priority": data.get("priority", "MEDIUM"),
                "requirement_ids_json": _j(data.get("requirement_ids") or []),
                "preconditions_json": _j(data.get("preconditions") or []), "test_data_json": _j(data.get("test_data") or []),
                "steps_json": _j(data.get("steps") or []), "dependencies_json": _j(data.get("dependencies") or []),
                "source_refs_json": _j(data.get("source_refs") or []), "assumptions_json": _j(data.get("assumptions") or []),
                "missing_info_json": _j(data.get("missing_info") or []), "overlaps_json": _j(data.get("overlaps") or []),
                "tags_json": _j(data.get("tags") or []), "duplicate_of": data.get("duplicate_of"), "fingerprint": fp,
                "generated_by": data.get("generated_by", "rules"), "created_by": user_id, "created_at": now,
                "updated_at": now})
            return get_design(project_id, did)
        except sqlite3.IntegrityError:
            existing = _one("SELECT * FROM studio_test_designs WHERE project_id=? AND fingerprint=?", (project_id, fp))
            if existing:
                existing["existing"] = True
                return existing
            time.sleep(0.01)
    raise RuntimeError("could not allocate a test case key")


def get_design(project_id: int, design_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_test_designs WHERE project_id=? AND id=?", (project_id, design_id))


def list_designs(project_id: int, process_id: Optional[int] = None, status: str = "") -> List[dict]:
    sql, p = "SELECT * FROM studio_test_designs WHERE project_id=?", [project_id]
    if process_id:
        sql += " AND process_id=?"; p.append(int(process_id))
    if status:
        sql += " AND status=?"; p.append(status)
    return _select(sql + " ORDER BY id", p)


_DESIGN_EDITABLE = {"name": None, "module": None, "test_type": None, "priority": None, "requirement_ids": "requirement_ids_json",
                    "preconditions": "preconditions_json", "test_data": "test_data_json", "steps": "steps_json",
                    "dependencies": "dependencies_json", "assumptions": "assumptions_json",
                    "missing_info": "missing_info_json"}


def update_design(project_id: int, design_id: int, values: dict) -> Optional[dict]:
    vals: Dict[str, Any] = {}
    for k, col in _DESIGN_EDITABLE.items():
        if k in values and values[k] is not None:
            vals[col or k] = _j(values[k]) if col else values[k]
    if vals:
        # an edit sends the case back for review
        vals.update({"edited": 1, "status": "PROPOSED", "updated_at": time.time()})
        _update("studio_test_designs", "project_id=? AND id=? AND status!='SAVED'", (project_id, design_id), vals)
    return get_design(project_id, design_id)


def set_design_status(project_id: int, design_id: int, status: str, user_id: int, test_id: Optional[int] = None) -> None:
    vals: Dict[str, Any] = {"status": status, "reviewed_by": user_id, "updated_at": time.time()}
    if test_id:
        vals["test_id"] = test_id
    _update("studio_test_designs", "project_id=? AND id=?", (project_id, design_id), vals)


def link_requirement(project_id: int, requirement_id: int, test_id: int, user_id: int, origin: str = "manual",
                     test_version: Optional[int] = None) -> dict:
    existing = _one("SELECT * FROM studio_trace_links WHERE project_id=? AND requirement_id=? AND test_id=? "
                    "AND removed_at IS NULL", (project_id, requirement_id, test_id))
    if existing:
        existing["existing"] = True
        return existing
    lid = _insert("studio_trace_links", {"project_id": project_id, "requirement_id": requirement_id, "test_id": test_id,
                                         "origin": origin, "test_version": test_version, "created_by": user_id,
                                         "created_at": time.time()})
    return _one("SELECT * FROM studio_trace_links WHERE id=?", (lid,))


def unlink_requirement(project_id: int, requirement_id: int, test_id: int, user_id: int) -> bool:
    return _update("studio_trace_links", "project_id=? AND requirement_id=? AND test_id=? AND removed_at IS NULL",
                   (project_id, requirement_id, test_id), {"removed_by": user_id, "removed_at": time.time()}) > 0


def list_links(project_id: int, requirement_id: Optional[int] = None, test_id: Optional[int] = None,
               include_removed: bool = False) -> List[dict]:
    sql, p = "SELECT * FROM studio_trace_links WHERE project_id=?", [project_id]
    if requirement_id:
        sql += " AND requirement_id=?"; p.append(int(requirement_id))
    if test_id:
        sql += " AND test_id=?"; p.append(int(test_id))
    if not include_removed:
        sql += " AND removed_at IS NULL"
    return _select(sql + " ORDER BY id", p)


def run_steps_since(project_id: int, since: float, object_id: Optional[int] = None, node_id: str = "") -> List[dict]:
    """Step results recorded after ``since`` for one object or one inline step
    (healing verification). Joined to finished runs only."""
    sql = ("SELECT s.*, r.test_id AS run_test_id, r.status AS run_status, r.finished_at AS run_finished_at "
           "FROM studio_run_steps s JOIN studio_runs r ON r.id=s.run_id "
           "WHERE s.project_id=? AND r.project_id=? AND r.finished_at IS NOT NULL AND r.created_at > ?")
    p: List[Any] = [project_id, project_id, since]
    if object_id:
        sql += " AND s.object_id=?"; p.append(int(object_id))
    elif node_id:
        sql += " AND s.node_id=?"; p.append(node_id)
    else:
        return []
    return _select(sql + " ORDER BY s.run_id DESC, s.seq", p)


# ── live pick (runner keeps a failed browser open briefly so a person can point at the right element) ──

def open_live_session(run_id: int, project_id: int, expires_at: float) -> int:
    return _insert("studio_live_picks", {"run_id": run_id, "project_id": project_id, "kind": "session",
                                         "status": "OPEN", "created_at": time.time(), "expires_at": expires_at})


def extend_live_session(run_id: int, expires_at: float) -> None:
    _update("studio_live_picks", "run_id=? AND kind='session' AND status='OPEN'", (run_id,), {"expires_at": expires_at})


def close_live_session(run_id: int) -> None:
    _update("studio_live_picks", "run_id=? AND kind='session' AND status='OPEN'", (run_id,),
            {"status": "CLOSED", "done_at": time.time()})
    # anything still waiting for an answer will never get one
    _update("studio_live_picks", "run_id=? AND kind!='session' AND status='PENDING'", (run_id,),
            {"status": "FAILED", "result_json": _j({"error": "The live window closed."}), "done_at": time.time()})


def live_session(run_id: int) -> Optional[dict]:
    r = _one("SELECT * FROM studio_live_picks WHERE run_id=? AND kind='session' ORDER BY id DESC LIMIT 1", (run_id,))
    if r and r["status"] == "OPEN" and (r.get("expires_at") or 0) > time.time():
        return r
    return None


def add_live_request(run_id: int, project_id: int, kind: str, user_id: int, x: Optional[float] = None,
                     y: Optional[float] = None) -> int:
    return _insert("studio_live_picks", {"run_id": run_id, "project_id": project_id, "kind": kind, "x": x, "y": y,
                                         "requested_by": user_id, "created_at": time.time()})


def pending_live_requests(run_id: int) -> List[dict]:
    return _select("SELECT * FROM studio_live_picks WHERE run_id=? AND kind!='session' AND status='PENDING' "
                   "ORDER BY id", (run_id,))


def finish_live_request(request_id: int, status: str, result: dict) -> None:
    _update("studio_live_picks", "id=?", (request_id,),
            {"status": status, "result_json": _j(result), "done_at": time.time()})


def get_live_request(project_id: int, run_id: int, request_id: int) -> Optional[dict]:
    return _one("SELECT * FROM studio_live_picks WHERE project_id=? AND run_id=? AND id=? AND kind!='session'",
                (project_id, run_id, request_id))


def count(table: str, project_id: int, where: str = "", params: Iterable = ()) -> int:
    if table not in {"studio_tests", "studio_runs", "studio_objects", "studio_suites", "studio_datasets",
                     "studio_processes", "studio_healing", "studio_environments", "studio_sources",
                     "studio_requirements", "studio_test_designs", "studio_trace_links", "studio_discoveries"}:
        raise ValueError(table)
    with _conn() as c:
        return int(c.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id=?{(' AND ' + where) if where else ''}",
                             [project_id] + list(params)).fetchone()[0])
