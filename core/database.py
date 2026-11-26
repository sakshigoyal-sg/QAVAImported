"""
SQLite persistence for users, API keys, and job history.
"""
import asyncio, aiosqlite, json, logging, os, re, time, uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional
from cryptography.fernet import Fernet

from core.repository import DatabaseDomain, router as _repo

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent.parent
DB_PATH = BASE_DIR / "data" / "portal.db"
_FERNET_KEY_PATH = BASE_DIR / "data" / ".fernet_key"

_fernet: Optional[Fernet] = None


def write_secret_file(path: Path, data: bytes) -> None:
    """Write a secret with owner-only permissions (0600) from the first byte,
    never briefly world-readable."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    os.chmod(str(path), 0o600)


def _init_fernet() -> Fernet:
    global _fernet
    if _fernet:
        return _fernet
    env_key = os.environ.get("PORTAL_FERNET_KEY", "").strip().encode()
    if env_key:
        key = env_key
    elif _FERNET_KEY_PATH.exists():
        key = _FERNET_KEY_PATH.read_bytes().strip()
    else:
        # A silently auto-generated key makes every previously stored secret
        # undecryptable without any visible failure, so production refuses.
        if os.environ.get("ENV", "development").lower() == "production":
            raise RuntimeError(
                f"No Fernet key: set PORTAL_FERNET_KEY or restore {_FERNET_KEY_PATH}. "
                "Refusing to generate a new one in production (stored secrets would be lost)."
            )
        key = Fernet.generate_key()
        write_secret_file(_FERNET_KEY_PATH, key)
        logger.error("No Fernet key found — generated a NEW one at %s. Any secret encrypted "
                     "with a previous key can no longer be decrypted. Back this file up.",
                     _FERNET_KEY_PATH)
    _fernet = Fernet(key)
    return _fernet


def encrypt_api_key(raw: str) -> str:
    return _init_fernet().encrypt(raw.encode()).decode()


def decrypt_api_key(enc: str) -> str:
    try:
        return _init_fernet().decrypt(enc.encode()).decode()
    except Exception:
        # Still returns "" (callers treat it as "no saved key"), but no longer
        # silently: a wrong/rotated key would otherwise look like missing data.
        logger.warning("Could not decrypt a stored secret — wrong or rotated Fernet key?")
        return ""


# SEC-040 (2026-11-08): functions in this module that fetch or change a
# project-scoped record by its own id alone (run id, suite id, cycle id, job
# id, membership) accept a keyword-only `scope=`. When a request handler
# passes the ScopeContext it got from core.scope_context.resolve_scope(),
# the query is bound to that verified project, so a
# record id from another project returns None/False (the route's 404). The
# raw, scope-less form is kept for internal callers (background workers,
# release-cycle orchestration) that already hold a server-derived id.
# tests/test_repository_scope_enforcement.py is the ratchet: request-path
# callers in the route modules must pass scope= unless they are on its frozen
# legacy allow-list. See docs/security/database-isolation-review.md.
SCOPED_BY_ID_FUNCTIONS = (
    "get_job_by_id", "get_execution_run", "get_execution_steps", "get_suite_member_definitions",
    "set_suite_last_run", "get_release_cycle_by_id", "update_release_cycle", "get_opt_in_decisions",
    "add_project_member", "remove_project_member", "is_project_member", "list_project_members",
)


def _scope_pid(scope, project_id=None, operation: str = "") -> int:
    from core.repository_scope import require_project_scope
    return require_project_scope(scope, project_id, operation=operation)


# ── Schema migration ledger (OPS-018) ─────────────────────────────────────────
# init_db() applies additive schema steps in place at every start. Each step used
# to be wrapped in `except Exception: pass`, so a locked database or a full disk
# looked the same as "column already exists" and an upgrade could half-apply with
# no trace. _schema_step() now (a) treats only SQLite's own "already there"
# errors as a no-op, (b) logs anything else at ERROR and raises it when
# ENV=production, and (c) records every step it has seen succeed in the
# schema_migrations table, so a database states which steps it carries.
# The ledger is a record, not a gate: every step is still attempted on every
# start, exactly as before, so a restored older database heals itself.

_SCHEMA_LEDGER_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    step_id     TEXT PRIMARY KEY,
    checksum    TEXT NOT NULL,
    outcome     TEXT NOT NULL,
    applied_at  REAL NOT NULL,
    app_version TEXT NOT NULL DEFAULT ''
)
"""
_ALREADY_APPLIED_MARKERS = ("duplicate column name", "already exists")
_SCHEMA_STEP_ID_RES = (
    (re.compile(r"ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(\w+)", re.I), "add_column:{0}.{1}"),
    (re.compile(r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", re.I), "create_index:{0}"),
    (re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", re.I), "create_table:{0}"),
)


def schema_step_id(sql: str) -> str:
    """Stable, readable id for one schema statement (falls back to its hash)."""
    for rx, fmt in _SCHEMA_STEP_ID_RES:
        m = rx.search(sql)
        if m:
            return fmt.format(*m.groups())
    import hashlib
    return "sql:" + hashlib.sha256(" ".join(sql.split()).encode()).hexdigest()[:16]


def is_already_applied_error(exc: BaseException) -> bool:
    """True only for SQLite's 'this schema change is already in place' errors."""
    import sqlite3
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    text = str(exc).lower()
    return any(marker in text for marker in _ALREADY_APPLIED_MARKERS)


def _schema_errors_are_fatal() -> bool:
    return os.environ.get("ENV", "").strip().lower() == "production"


async def _ensure_schema_ledger(conn) -> None:
    await conn.execute(_SCHEMA_LEDGER_DDL)
    await conn.commit()


async def _schema_step(conn, sql: str) -> bool:
    """Apply one additive schema statement and record it. Returns False when the
    statement failed for a reason other than 'already applied' (logged at ERROR;
    raised when ENV=production)."""
    import hashlib
    step_id = schema_step_id(sql)
    try:
        await conn.execute(sql)
        await conn.commit()
        outcome = "ensured" if "IF NOT EXISTS" in sql.upper() else "applied"
    except Exception as exc:
        if is_already_applied_error(exc):
            outcome = "already_present"
        else:
            logger.error("Schema step %s failed: %s: %s", step_id, type(exc).__name__, exc)
            if _schema_errors_are_fatal():
                raise
            return False
    try:
        await conn.execute(
            "INSERT OR IGNORE INTO schema_migrations (step_id, checksum, outcome, applied_at, app_version) "
            "VALUES (?,?,?,?,?)",
            (step_id, hashlib.sha256(" ".join(sql.split()).encode()).hexdigest()[:16], outcome,
             time.time(), _app_version()),
        )
        await conn.commit()
    except Exception as exc:   # the ledger must never stop a start-up
        logger.error("Could not record schema step %s in schema_migrations: %s", step_id, exc)
    return True


def _app_version() -> str:
    try:
        from core.version import APP_VERSION
        return APP_VERSION
    except Exception:
        return ""


async def list_schema_migrations() -> List[dict]:
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        cur = await conn.execute(
            "SELECT step_id, checksum, outcome, applied_at, app_version FROM schema_migrations ORDER BY applied_at, step_id")
        return [dict(zip(("step_id", "checksum", "outcome", "applied_at", "app_version"), r))
                for r in await cur.fetchall()]


async def init_db() -> None:
    """Create tables and indexes. Called at app startup."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    _init_fernet()
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        await _ensure_schema_ledger(conn)
        # Must run BEFORE the executescript below — that script's own
        # `CREATE TABLE IF NOT EXISTS otm_scenario_library_*` statements
        # would otherwise create empty new-named tables first and make the
        # rename below impossible (target name already exists). See
        # _rename_otm_scenario_library_tables_if_needed()'s docstring.
        await _rename_otm_scenario_library_tables_if_needed(conn)
        # Repairs a stale FK reference the rename above could leave behind
        # on a database migrated before its legacy_alter_table fix existed
        # — must run after the rename (needs the new table names) and
        # before the executescript. See the function's own docstring.
        await _repair_otm_scenario_library_stale_fk_references(conn)
        # Runs after the table rename (needs the new table name to exist)
        # but still before the executescript, for the same reason — no
        # functional ordering dependency on the executescript itself.
        await _migrate_otm_scenario_library_collection_key_value(conn)

        await conn.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;

            -- ── Platform: RBAC project membership ─────────────────────────────────────
            CREATE TABLE IF NOT EXISTS project_members (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id  INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role        TEXT    NOT NULL DEFAULT 'analyst',
                invited_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
                joined_at   REAL    NOT NULL,
                UNIQUE(project_id, user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_pm_project ON project_members(project_id);
            CREATE INDEX IF NOT EXISTS idx_pm_user    ON project_members(user_id);

            -- ── Retention authorizations (PRIV-013/PRIV-028, approved 2026-11-23) ──────
            -- The append-only record of which audit_log/event_leads rows were allowed to
            -- be purged, and why. Must exist before the conditional triggers below, which
            -- reference it. Same DDL this pass already applied directly to the live
            -- data/portal.db (core/data_retention.py::RETENTION_AUTHORIZATIONS_DDL) — kept
            -- in that module as the single source of text; duplicated here only because
            -- init_db's schema is one executescript and can't import mid-string.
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

            -- ── Platform: immutable audit log ─────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS audit_log (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                event         TEXT    NOT NULL,
                user_id       INTEGER NOT NULL DEFAULT 0,
                project_id    TEXT    NOT NULL DEFAULT '',
                resource_id   TEXT    NOT NULL DEFAULT '',
                metadata_json TEXT    NOT NULL DEFAULT '{}',
                created_at    REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_al_user    ON audit_log(user_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_al_project ON audit_log(project_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_al_event   ON audit_log(event, created_at DESC);

            -- Wave 2 Packet 2.4 (ADR-061): DB-level append-only enforcement —
            -- same pattern as evidence_metadata's Postgres trigger (ADR-052),
            -- adapted to SQLite. Holds even against a caller that bypasses
            -- core/audit.py's Python functions entirely (a direct script, a
            -- future migration) — the realistic threat model an
            -- application-layer-only "don't call UPDATE/DELETE" convention
            -- doesn't protect against.
            CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_update
            BEFORE UPDATE ON audit_log
            BEGIN
                SELECT RAISE(ABORT, 'audit_log is append-only — rows are never updated');
            END;
            -- PRIV-013 (approved 2026-11-23): a row is deletable only under an authorized,
            -- archived retention run (see retention_authorizations above) — never by an
            -- ad-hoc DELETE. core/data_retention.py::PROPOSED_TRIGGER_MIGRATION_SQL carries
            -- the identical trigger body; this is PRIV-028, applying it to every *new*
            -- database so a fresh environment doesn't need the migration repeated.
            CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_delete
            BEFORE DELETE ON audit_log
            WHEN NOT EXISTS (
                SELECT 1 FROM retention_authorizations a
                WHERE a.table_name = 'audit_log' AND a.reason = 'retention'
                  AND a.archive_sha256 != '' AND OLD.id <= a.max_row_id
            )
            BEGIN
                SELECT RAISE(ABORT, 'audit_log is append-only — rows are deleted only by an archived retention run');
            END;

            -- ── Platform: prompt versioning ────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS prompt_versions (
                id          TEXT    PRIMARY KEY,
                name        TEXT    NOT NULL,
                version     TEXT    NOT NULL DEFAULT 'v1',
                template    TEXT    NOT NULL,
                is_active   INTEGER NOT NULL DEFAULT 0,
                created_by  INTEGER NOT NULL DEFAULT 0,
                created_at  REAL    NOT NULL,
                eval_score  REAL,
                notes       TEXT    NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_pv_name ON prompt_versions(name, is_active);

            -- ── Platform: telemetry events ─────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS telemetry_events (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type    TEXT    NOT NULL,
                job_type      TEXT    NOT NULL DEFAULT '',
                project_id    TEXT    NOT NULL DEFAULT '',
                user_id       INTEGER NOT NULL DEFAULT 0,
                module        TEXT    NOT NULL DEFAULT '',
                provider      TEXT    NOT NULL DEFAULT '',
                model         TEXT    NOT NULL DEFAULT '',
                duration_ms   INTEGER NOT NULL DEFAULT 0,
                input_tokens  INTEGER NOT NULL DEFAULT 0,
                output_tokens INTEGER NOT NULL DEFAULT 0,
                cost_usd      REAL    NOT NULL DEFAULT 0,
                quality_score REAL,
                error         TEXT,
                created_at    REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_te_type    ON telemetry_events(event_type, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_te_project ON telemetry_events(project_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_te_user    ON telemetry_events(user_id, created_at DESC);

            -- ── Phase 1 prep: Knowledge Graph tables ───────────────────────────────────
            CREATE TABLE IF NOT EXISTS kg_entities (
                id          TEXT    PRIMARY KEY,
                type        TEXT    NOT NULL,
                name        TEXT    NOT NULL,
                props_json  TEXT    NOT NULL DEFAULT '{}',
                project_id  TEXT    NOT NULL DEFAULT '',
                created_at  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_kg_type    ON kg_entities(type);
            CREATE INDEX IF NOT EXISTS idx_kg_project ON kg_entities(project_id);

            CREATE TABLE IF NOT EXISTS kg_edges (
                from_id    TEXT NOT NULL,
                to_id      TEXT NOT NULL,
                relation   TEXT NOT NULL,
                weight     REAL NOT NULL DEFAULT 1.0,
                created_at REAL NOT NULL,
                PRIMARY KEY (from_id, to_id, relation)
            );
            CREATE INDEX IF NOT EXISTS idx_kg_edge_from ON kg_edges(from_id, relation);
            CREATE INDEX IF NOT EXISTS idx_kg_edge_to   ON kg_edges(to_id, relation);

            CREATE TABLE IF NOT EXISTS users (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                email        TEXT    NOT NULL UNIQUE,
                username     TEXT    NOT NULL,
                hashed_pw    TEXT    NOT NULL,
                created_at   REAL    NOT NULL,
                last_login   REAL
            );

            -- Per-user self-service API key storage (retired 2026-11-05) used to
            -- be created here. Provider LLM keys are now admin-managed
            -- platform-wide only — see platform_api_keys below and
            -- /api/admin/platform-keys in app.py. An existing DB's legacy
            -- `api_keys` table/rows are removed by
            -- scripts/remove_legacy_user_api_keys.py, not recreated here.
            -- `id` is required even though no application code reads it: every
            -- IDENTITY-domain table needs one because core/repository.py's
            -- Postgres shim blindly appends `RETURNING id` to any plain
            -- INSERT (see _needs_returning_id) — a `provider`-only PRIMARY KEY
            -- makes that `RETURNING id` fail with UndefinedColumnError.
            CREATE TABLE IF NOT EXISTS platform_api_keys (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                provider      TEXT    NOT NULL UNIQUE,
                encrypted_key TEXT    NOT NULL,
                updated_at    REAL    NOT NULL,
                updated_by    INTEGER REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS job_history (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id            TEXT    NOT NULL UNIQUE,
                user_id           INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                job_type          TEXT    NOT NULL,
                status            TEXT    NOT NULL,
                progress          INTEGER NOT NULL DEFAULT 0,
                message           TEXT    NOT NULL DEFAULT '',
                error             TEXT,
                created_at        REAL    NOT NULL,
                completed_at      REAL,
                params_json       TEXT    NOT NULL DEFAULT '{}',
                stats_json        TEXT    NOT NULL DEFAULT '{}',
                output_excel_path TEXT,
                output_json_path  TEXT,
                output_word_path  TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_jh_user ON job_history(user_id, created_at DESC);

            -- ── Copilot: projects ─────────────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS copilot_projects (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name            TEXT    NOT NULL,
                client_name     TEXT    NOT NULL DEFAULT '',
                modules_scope   TEXT    NOT NULL DEFAULT '[]',
                go_live_date    TEXT,
                status          TEXT    NOT NULL DEFAULT 'active',
                created_at      REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_cp_user ON copilot_projects(user_id);

            -- ── Manual test execution records (append-only) ──────────────────────────
            -- One row per recorded run of one test case. Append-only, not a mutable
            -- "current status" field, so real First-run/Last-run and pass/fail history
            -- can be computed (MIN/MAX/GROUP BY over real rows) instead of fabricated.
            -- bp_key holds a knowledge-graph PROCESS entity id (kg_entities.id) once
            -- the test case's node has been ingested (core/knowledge_graph/ingestion.py)
            -- — a plain string, not an FK, since kg_entities isn't SQLite-FK-friendly
            -- (see core/knowledge_graph/graph.py) and a record may be created before
            -- ingestion has run for that job.
            CREATE TABLE IF NOT EXISTS test_execution_records (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id    INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                job_id        TEXT    NOT NULL,
                tc_id         TEXT    NOT NULL,
                tc_name       TEXT    NOT NULL DEFAULT '',
                bp_key        TEXT    NOT NULL DEFAULT '',
                result        TEXT    NOT NULL,
                notes         TEXT    NOT NULL DEFAULT '',
                failure_type  TEXT    NOT NULL DEFAULT '',
                root_cause    TEXT    NOT NULL DEFAULT '',
                executed_by   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                executed_at   REAL    NOT NULL,
                created_at    REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ter_project ON test_execution_records(project_id, executed_at DESC);
            CREATE INDEX IF NOT EXISTS idx_ter_tc      ON test_execution_records(project_id, job_id, tc_id);
            CREATE INDEX IF NOT EXISTS idx_ter_bp      ON test_execution_records(project_id, bp_key);

            -- ── Automated execution: approval gate (Phase 4) ──────────────────────────
            -- A generated test case's free-text steps are never executed directly — a
            -- human must map them into the small fixed action vocabulary
            -- (automation/executable_step.py) and approve the mapping. version bumps
            -- and the prior row flips to SUPERSEDED on re-approval, so there is always
            -- exactly one ACTIVE definition per test case, never a silent overwrite.
            CREATE TABLE IF NOT EXISTS executable_test_definitions (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id          INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                tc_entity_id        TEXT    NOT NULL,
                job_id              TEXT    NOT NULL,
                tc_id               TEXT    NOT NULL,
                steps_json          TEXT    NOT NULL,
                environment_binding TEXT    NOT NULL DEFAULT '',
                version             INTEGER NOT NULL DEFAULT 1,
                status              TEXT    NOT NULL DEFAULT 'ACTIVE',
                approved_by         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                approved_at         REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_etd_tc ON executable_test_definitions(project_id, tc_entity_id, status);

            -- ── Automated execution: runs (Phase 4, append-only evidence) ─────────────
            CREATE TABLE IF NOT EXISTS execution_runs (
                id                          INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id                      TEXT    NOT NULL UNIQUE,
                project_id                  INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                tc_entity_id                TEXT    NOT NULL,
                job_id                      TEXT    NOT NULL,
                tc_id                       TEXT    NOT NULL,
                environment                 TEXT    NOT NULL DEFAULT '',
                oracle_release              TEXT    NOT NULL DEFAULT '',
                adapter                     TEXT    NOT NULL DEFAULT '',
                started_at                  REAL    NOT NULL,
                completed_at                REAL,
                overall_status              TEXT    NOT NULL DEFAULT 'RUNNING',
                triggered_by                INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                data_context_json           TEXT    NOT NULL DEFAULT '{}',
                page_url                    TEXT    NOT NULL DEFAULT '',
                observed_message            TEXT    NOT NULL DEFAULT '',
                failure_classification      TEXT,
                failure_classification_source TEXT  NOT NULL DEFAULT 'SYSTEM',
                trace_path                  TEXT    NOT NULL DEFAULT '',
                log_path                    TEXT    NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_er_project ON execution_runs(project_id, started_at DESC);
            CREATE INDEX IF NOT EXISTS idx_er_tc      ON execution_runs(project_id, tc_entity_id, started_at DESC);

            -- ── Automated execution: per-step results (Phase 4) ────────────────────────
            CREATE TABLE IF NOT EXISTS execution_steps (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id              TEXT    NOT NULL REFERENCES execution_runs(run_id) ON DELETE CASCADE,
                step_no             INTEGER NOT NULL,
                action              TEXT    NOT NULL,
                target_description  TEXT    NOT NULL DEFAULT '',
                status              TEXT    NOT NULL DEFAULT 'PENDING',
                started_at          REAL,
                completed_at        REAL,
                error_message       TEXT    NOT NULL DEFAULT '',
                screenshot_path     TEXT    NOT NULL DEFAULT '',
                page_url            TEXT    NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_es_run ON execution_steps(run_id, step_no);

            -- ── Automation suites (Phase 5) ────────────────────────────────────────────
            -- A suite is just a named, described group of already-approved
            -- executable_test_definitions rows — no new execution semantics, it reuses
            -- the real approve/execute pipeline entirely (see automation/runner.py).
            CREATE TABLE IF NOT EXISTS automation_suites (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id      INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                name            TEXT    NOT NULL,
                description     TEXT    NOT NULL DEFAULT '',
                scope_label     TEXT    NOT NULL DEFAULT '',
                last_run_id     TEXT,
                created_at      REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_asu_project ON automation_suites(project_id);

            CREATE TABLE IF NOT EXISTS automation_suite_members (
                suite_id            INTEGER NOT NULL REFERENCES automation_suites(id) ON DELETE CASCADE,
                test_definition_id  INTEGER NOT NULL REFERENCES executable_test_definitions(id) ON DELETE CASCADE,
                UNIQUE(suite_id, test_definition_id)
            );
            CREATE INDEX IF NOT EXISTS idx_asm_suite ON automation_suite_members(suite_id);

            -- ── Impact-job -> regression-suite lineage (Wave 3 Packet 1G, ADR-085) ────
            -- Durable, immutable record of a human's approval turning a Release
            -- Impact Analysis job's regression predictions into a real
            -- automation_suite. impact_job_id/project_id/approved_by are plain
            -- snapshot columns, NOT foreign keys — job_history lives in the JOBS
            -- domain and copilot_projects/users live in IDENTITY (already
            -- PostgreSQL for IDENTITY today, per ADR-055), so a cross-domain FK
            -- would assume a same-database guarantee this codebase's staged
            -- migration explicitly does not provide. Referential validity for
            -- those three ids is enforced in application code at write time
            -- (core/database.py::create_regression_suite_with_lineage), not by
            -- the schema. automation_suite_id DOES reference automation_suites
            -- (same AUTOMATION domain) but deliberately carries NO ON DELETE
            -- CASCADE — retiring or deleting a suite must never erase the
            -- approval record that produced it; a dangling reference after a
            -- suite deletion is an accepted, intentional trade-off (the lineage
            -- row becomes a pure historical record at that point).
            -- UNIQUE(impact_job_id) is the base idempotency guard; exact
            -- idempotency (same selection -> same suite, different selection ->
            -- 409 identifying the existing suite) is enforced in
            -- core/regression_suite_lineage.py by comparing preview_hash/
            -- selected_ids_hash against this row on a UNIQUE-constraint conflict.
            CREATE TABLE IF NOT EXISTS impact_regression_suite_lineage (
                id                      INTEGER PRIMARY KEY AUTOINCREMENT,
                impact_job_id           TEXT    NOT NULL,
                project_id              INTEGER NOT NULL,
                automation_suite_id     INTEGER NOT NULL REFERENCES automation_suites(id),
                preview_hash            TEXT    NOT NULL,
                selected_ids_hash       TEXT    NOT NULL,
                approval_context_hash   TEXT    NOT NULL DEFAULT '',
                selection_reason_json   TEXT    NOT NULL,
                excluded_json           TEXT    NOT NULL DEFAULT '[]',
                approved_by             INTEGER NOT NULL,
                approved_at             REAL    NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_irsl_job ON impact_regression_suite_lineage(impact_job_id);
            CREATE INDEX IF NOT EXISTS idx_irsl_project ON impact_regression_suite_lineage(project_id);

            -- Immutability enforced at the DB level (mirrors audit_log's
            -- trg_audit_log_no_update/no_delete, same file, above) — holds
            -- even against a caller that bypasses
            -- create_regression_suite_with_lineage() entirely (a direct
            -- script, a future migration), not just an application-layer
            -- "don't call UPDATE/DELETE" convention.
            CREATE TRIGGER IF NOT EXISTS trg_irsl_no_update
            BEFORE UPDATE ON impact_regression_suite_lineage
            BEGIN
                SELECT RAISE(ABORT, 'impact_regression_suite_lineage is append-only — rows are never updated');
            END;
            CREATE TRIGGER IF NOT EXISTS trg_irsl_no_delete
            BEFORE DELETE ON impact_regression_suite_lineage
            BEGIN
                SELECT RAISE(ABORT, 'impact_regression_suite_lineage is append-only — rows are never deleted');
            END;

            -- ── Quarterly release cycle (26D pilot, ADR TBD) ────────────────────────────
            -- One row per (project_id, release) — the per-project state machine the
            -- release-cycle UI (static/pages/release-cycle.js) reads/writes as a project
            -- moves through its quarterly Oracle release: window confirmed -> impact
            -- analyzed -> opt-ins decided -> suite approved -> run -> triaged -> signed off.
            -- date_source distinguishes core/release_calendar.py's computed Cohort A
            -- standard dates from a project's own confirmed pod dates (PUT
            -- .../release-cycles/{r}/dates) — never overwritten silently by a later
            -- standard_window() call once a project has confirmed its own dates.
            -- project_id deliberately carries NO cross-domain foreign key —
            -- copilot_projects is IDENTITY domain (PostgreSQL, ADR-055) while
            -- this table is SYSTEM domain (SQLite); a literal SQLite
            -- REFERENCES here would silently point at a stale legacy SQLite
            -- copy of copilot_projects instead of the real Postgres row, and
            -- its ON DELETE CASCADE would never fire on a real deletion.
            -- Same precedent as impact_regression_suite_lineage.
            CREATE TABLE IF NOT EXISTS project_release_cycles (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id          INTEGER NOT NULL,
                release             TEXT    NOT NULL,
                test_pod_date       TEXT    NOT NULL,
                production_date     TEXT    NOT NULL,
                date_source         TEXT    NOT NULL DEFAULT 'standard_cohort_a',
                confirmed_by        INTEGER,
                confirmed_at        REAL,
                impact_job_id       TEXT,
                suite_id            INTEGER REFERENCES automation_suites(id),
                last_suite_run_id   INTEGER,
                assessment_id       INTEGER,
                status              TEXT    NOT NULL DEFAULT 'SETUP',
                created_at          REAL    NOT NULL,
                updated_at          REAL    NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_prc_project_release
                ON project_release_cycles(project_id, release);

            -- Append-only, same immutability pattern as impact_regression_suite_lineage
            -- above and audit_log — a decision is never edited or removed in place; a
            -- changed mind is a NEW row for the same (release_cycle_id, feature_id),
            -- and the latest row for that pair is the effective decision. This keeps
            -- the full decision history intact for the evidence pack (Phase 6) without
            -- a separate history table.
            -- project_id: same no-cross-domain-FK rule as project_release_cycles
            -- above. release_cycle_id stays a real FK — project_release_cycles
            -- is SQLite too, so that reference is safe and enforceable.
            CREATE TABLE IF NOT EXISTS release_opt_in_decisions (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                release_cycle_id    INTEGER NOT NULL REFERENCES project_release_cycles(id) ON DELETE CASCADE,
                project_id          INTEGER NOT NULL,
                feature_id          TEXT    NOT NULL,
                decision            TEXT    NOT NULL,
                rationale           TEXT    NOT NULL DEFAULT '',
                decided_by          INTEGER NOT NULL,
                decided_at          REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_roid_cycle ON release_opt_in_decisions(release_cycle_id);
            CREATE INDEX IF NOT EXISTS idx_roid_project ON release_opt_in_decisions(project_id);

            CREATE TRIGGER IF NOT EXISTS trg_roid_no_update
            BEFORE UPDATE ON release_opt_in_decisions
            BEGIN
                SELECT RAISE(ABORT, 'release_opt_in_decisions is append-only — rows are never updated');
            END;
            CREATE TRIGGER IF NOT EXISTS trg_roid_no_delete
            BEFORE DELETE ON release_opt_in_decisions
            BEGIN
                SELECT RAISE(ABORT, 'release_opt_in_decisions is append-only — rows are never deleted');
            END;

            -- ── Event lead capture (Oracle AI World 2026-10-25, event_leads) ────────────
            -- Visitor leads from the public, no-login 26D Release Impact event-booth page
            -- (static/marketing/oracle-ai-site/event/26d-impact/). No project/user — this
            -- is pre-sales, not a copilot_projects concept, so SYSTEM domain (SQLite), same
            -- no-cross-domain-FK precedent as project_release_cycles above. Append-only:
            -- a lead is never edited or deleted in place once captured.
            CREATE TABLE IF NOT EXISTS event_leads (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name           TEXT    NOT NULL,
                company             TEXT    NOT NULL,
                work_email          TEXT    NOT NULL,
                industries          TEXT    NOT NULL DEFAULT '[]',
                pillars             TEXT    NOT NULL DEFAULT '[]',
                modules             TEXT    NOT NULL DEFAULT '[]',
                consent             INTEGER NOT NULL,
                shown_change_ids    TEXT    NOT NULL DEFAULT '[]',
                campaign_source     TEXT    NOT NULL DEFAULT 'oracle-ai-world-2026',
                ip_hash             TEXT    NOT NULL DEFAULT '',
                created_at          REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_event_leads_email ON event_leads(work_email);
            CREATE INDEX IF NOT EXISTS idx_event_leads_created ON event_leads(created_at);

            CREATE TRIGGER IF NOT EXISTS trg_event_leads_no_update
            BEFORE UPDATE ON event_leads
            BEGIN
                SELECT RAISE(ABORT, 'event_leads is append-only — rows are never updated');
            END;
            -- PRIV-013/PRIV-028 (see audit_log above): deletable only via an authorized
            -- retention run or a specific erasure-request row, never an ad-hoc DELETE.
            CREATE TRIGGER IF NOT EXISTS trg_event_leads_no_delete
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

            -- ── Marketing site lead capture (2026-11-25, marketing_leads) ──────────────
            -- The public homepage hero's "Work email" field (static/marketing/
            -- oracle-ai-site/). No project/user, same SYSTEM-domain precedent as
            -- event_leads above, but deliberately simpler: one field, no consent/
            -- industry taxonomy, and not append-only (just `notified` gets updated
            -- once the Gmail notification send is attempted).
            CREATE TABLE IF NOT EXISTS marketing_leads (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                work_email      TEXT    NOT NULL,
                source_page     TEXT    NOT NULL DEFAULT 'homepage-hero',
                ip_hash         TEXT    NOT NULL DEFAULT '',
                notified        INTEGER NOT NULL DEFAULT 0,
                created_at      REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_marketing_leads_email ON marketing_leads(work_email);
            CREATE INDEX IF NOT EXISTS idx_marketing_leads_created ON marketing_leads(created_at);

            -- ── Environment profiles (Wave 2 Packet 2.2, ADR-060) ───────────────────────
            -- Project-owned Oracle environment record — the client-declared L0-L4
            -- capability ceiling (ADR-043) lives here, not as a bare field on
            -- copilot_projects, because it needs its own approval/expiry/audit
            -- lifecycle. credential_ref is a REFERENCE only (an id into whatever
            -- secret store is in use) — this table never stores a raw credential
            -- value; see core/capability_gate.py for the enforcement it feeds.
            CREATE TABLE IF NOT EXISTS environment_profiles (
                id                       INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id               INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                organization_id          INTEGER,
                name                     TEXT    NOT NULL,
                environment_type         TEXT    NOT NULL DEFAULT 'test',
                oracle_base_url          TEXT    NOT NULL DEFAULT '',
                oracle_release           TEXT    NOT NULL DEFAULT '',
                credential_ref           TEXT    NOT NULL DEFAULT '',
                capability_level         TEXT    NOT NULL DEFAULT 'L0',
                allowed_adapter          TEXT    NOT NULL DEFAULT '',
                allowed_action_classes_json TEXT NOT NULL DEFAULT '[]',
                approval_owner_id        INTEGER,
                approval_expires_at      REAL,
                connection_test_status   TEXT    NOT NULL DEFAULT 'untested',
                connection_test_at       REAL,
                is_active                INTEGER NOT NULL DEFAULT 1,
                created_by               INTEGER NOT NULL,
                created_at               REAL    NOT NULL,
                updated_by               INTEGER,
                updated_at               REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ep_project ON environment_profiles(project_id, is_active);

            -- ── Automation flows + versions (Wave 3 Packet 3.2, ADR-066) ────────────────
            -- `automation_flows` is the stable identity a version series hangs off of.
            -- `automation_flow_versions` holds the actual authored content — steps,
            -- object/test-data references, environment binding, preconditions,
            -- assertions, recovery policy — as one JSON blob per field, matching the
            -- established pattern (executable_test_definitions.steps_json etc.) rather
            -- than a normalized step table this wave doesn't need yet. AI-generated and
            -- manually authored flows use the exact same rows — no parallel "ai_flows"
            -- table. `credential_ref` inside environment_binding_json is a REFERENCE
            -- only (same discipline as environment_profiles.credential_ref) — never a
            -- raw secret value. Content mutation is enforced at the application layer
            -- (core/automation_flow_engine.py) rather than a DB trigger: a DRAFT row's
            -- content fields may be updated in place (still being authored), but once a
            -- version leaves DRAFT its content is frozen — any further change creates a
            -- new version row referencing this one via previous_version_id, never an
            -- UPDATE of a non-DRAFT row's content.
            CREATE TABLE IF NOT EXISTS automation_flows (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id        INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                name              TEXT    NOT NULL,
                module             TEXT    NOT NULL DEFAULT '',
                created_by        INTEGER NOT NULL,
                created_at        REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_af_project ON automation_flows(project_id);

            CREATE TABLE IF NOT EXISTS automation_flow_versions (
                id                       INTEGER PRIMARY KEY AUTOINCREMENT,
                flow_id                  INTEGER NOT NULL REFERENCES automation_flows(id) ON DELETE CASCADE,
                project_id               INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                version_number           INTEGER NOT NULL,
                status                   TEXT    NOT NULL DEFAULT 'DRAFT',
                previous_version_id      INTEGER REFERENCES automation_flow_versions(id),
                steps_json               TEXT    NOT NULL DEFAULT '[]',
                object_refs_json         TEXT    NOT NULL DEFAULT '[]',
                locator_candidates_json  TEXT    NOT NULL DEFAULT '[]',
                test_data_refs_json      TEXT    NOT NULL DEFAULT '[]',
                environment_binding_json TEXT    NOT NULL DEFAULT '{}',
                preconditions_json       TEXT    NOT NULL DEFAULT '[]',
                assertions_json          TEXT    NOT NULL DEFAULT '[]',
                recovery_policy_json     TEXT    NOT NULL DEFAULT '{}',
                source                   TEXT    NOT NULL DEFAULT 'manual',
                created_by               INTEGER NOT NULL,
                created_at               REAL    NOT NULL,
                submitted_at             REAL,
                approved_by              INTEGER,
                approved_at              REAL,
                activated_at             REAL,
                retired_at               REAL,
                UNIQUE(flow_id, version_number)
            );
            CREATE INDEX IF NOT EXISTS idx_afv_flow ON automation_flow_versions(flow_id, version_number DESC);
            CREATE INDEX IF NOT EXISTS idx_afv_project ON automation_flow_versions(project_id);
            CREATE INDEX IF NOT EXISTS idx_afv_active ON automation_flow_versions(flow_id, status);

            -- Wave 3 Packet 1D (ADR-082) — durable lineage between one
            -- automation_flow_version and the governed library content it
            -- was generated from. UNIQUE(version_id): at most one lineage
            -- row per version — a version is either library-derived or
            -- not, never derived from two sources. `source_kind` is a
            -- discriminator (always 'OTM_SCENARIO_LIBRARY' today) so this
            -- table isn't literally OTM-coupled at the schema level even
            -- though only the OTM Scenario Library writes it in this
            -- packet. project_id is denormalized (also present via the
            -- flow_id/version_id FK chain) so a readiness check can query
            -- this table directly, scoped, without a join back through
            -- automation_flow_versions first.
            CREATE TABLE IF NOT EXISTS automation_flow_version_lineage (
                id                                INTEGER PRIMARY KEY AUTOINCREMENT,
                version_id                        INTEGER NOT NULL UNIQUE REFERENCES automation_flow_versions(id) ON DELETE CASCADE,
                project_id                        INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                flow_id                           INTEGER NOT NULL REFERENCES automation_flows(id) ON DELETE CASCADE,
                source_kind                       TEXT    NOT NULL DEFAULT 'OTM_SCENARIO_LIBRARY',
                collection_id                     INTEGER NOT NULL,
                collection_key                    TEXT    NOT NULL,
                content_hash                      TEXT    NOT NULL,
                canonical_id                      TEXT    NOT NULL,
                scenario_title                    TEXT    NOT NULL,
                source_snapshot_hash              TEXT    NOT NULL DEFAULT '',
                oracle_source_refs_json           TEXT    NOT NULL DEFAULT '[]',
                source_maturity                   TEXT    NOT NULL DEFAULT '',
                ai_functional_review_status       TEXT    NOT NULL DEFAULT '',
                automation_design_classification  TEXT    NOT NULL DEFAULT '',
                generation_outcome                TEXT    NOT NULL DEFAULT '',
                warnings_json                     TEXT    NOT NULL DEFAULT '[]',
                coverage_json                     TEXT    NOT NULL DEFAULT '{}',
                created_by                        INTEGER NOT NULL,
                created_at                        REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_afvl_project ON automation_flow_version_lineage(project_id);
            CREATE INDEX IF NOT EXISTS idx_afvl_collection ON automation_flow_version_lineage(collection_id, canonical_id);

            -- ── Object repository + locator versions (Wave 3 Packet 3.3, ADR-067) ───────
            -- `automation_objects` is the stable identity (semantic name, Oracle
            -- module/page, Redwood/classic applicability, verification state).
            -- `automation_object_locator_versions` holds the actual locator
            -- candidates and is APPEND-ONLY (DB-trigger enforced, same pattern as
            -- audit_log's ADR-061 triggers) — "locator changes create history
            -- rather than overwriting past evidence" per the packet's own exit
            -- proof, so an old run's evidence can still be traced to the locator
            -- that was actually live when it ran. The "current" locator set for an
            -- object is simply its highest version_number row. No automatic
            -- locator rewriting/healing lives here — explicitly out of scope per
            -- the packet text; this table only stores candidates a human or a
            -- discovery process supplied.
            CREATE TABLE IF NOT EXISTS automation_objects (
                id                          INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id                  INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                semantic_name               TEXT    NOT NULL,
                oracle_module               TEXT    NOT NULL DEFAULT '',
                oracle_page                 TEXT    NOT NULL DEFAULT '',
                redwood_applicable          INTEGER NOT NULL DEFAULT 1,
                classic_applicable          INTEGER NOT NULL DEFAULT 0,
                source                      TEXT    NOT NULL DEFAULT 'manual',
                verification_state          TEXT    NOT NULL DEFAULT 'unverified',
                last_verified_release       TEXT    NOT NULL DEFAULT '',
                last_successful_execution_at REAL,
                is_active                   INTEGER NOT NULL DEFAULT 1,
                created_by                  INTEGER NOT NULL,
                created_at                  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ao_project ON automation_objects(project_id, is_active);

            CREATE TABLE IF NOT EXISTS automation_object_locator_versions (
                id                       INTEGER PRIMARY KEY AUTOINCREMENT,
                object_id                INTEGER NOT NULL REFERENCES automation_objects(id) ON DELETE CASCADE,
                project_id               INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                version_number           INTEGER NOT NULL,
                locator_candidates_json  TEXT    NOT NULL DEFAULT '[]',
                fingerprint_metadata_json TEXT   NOT NULL DEFAULT '{}',
                created_by               INTEGER NOT NULL,
                created_at               REAL    NOT NULL,
                UNIQUE(object_id, version_number)
            );
            CREATE INDEX IF NOT EXISTS idx_aolv_object ON automation_object_locator_versions(object_id, version_number DESC);
            CREATE TRIGGER IF NOT EXISTS trg_aolv_no_update
            BEFORE UPDATE ON automation_object_locator_versions
            BEGIN
                SELECT RAISE(ABORT, 'automation_object_locator_versions is append-only — locator changes create a new version, never an update');
            END;
            CREATE TRIGGER IF NOT EXISTS trg_aolv_no_delete
            BEFORE DELETE ON automation_object_locator_versions
            BEGIN
                SELECT RAISE(ABORT, 'automation_object_locator_versions is append-only — rows are never deleted');
            END;

            -- ── OTM Scenario Library (Wave 3 Packet 1C) ────────────────────────────────
            -- Governed, AI-functional-reviewed pilot content — a REFERENCE onto the
            -- existing OTM design-reference library (kb_tc_index, content_class=
            -- 'DESIGN_REFERENCE'), never a copy of it. otm_scenario_library_scenarios stores only a
            -- canonical_id (OTM-prefixed) pointer plus normalized review metadata; the
            -- immutable source content stays exactly where Packet 1A put it. Nothing here
            -- is inserted into kb_tc_index, so the fail-closed eligibility filter and the
            -- three canonical retrieval functions remain completely unaware this table
            -- exists — the same isolation guarantee core/kb_design_references.py already
            -- established, extended rather than re-implemented.
            -- status is 'REGISTERED' or 'ROLLED_BACK' (controlled rollback, Packet 1C
            -- correction pass). The partial unique index below is the actual
            -- collection_key-is-immutable-identity guarantee: at most one REGISTERED
            -- row may exist per collection_key at any time, enforced by SQLite itself,
            -- not just application logic. Deliberately NO composite UNIQUE(collection_
            -- key, content_hash) here — a rollback is a soft status flip (the row stays,
            -- see rollback_scenario_library), so registering the SAME content again
            -- after a rollback must be able to insert a fresh row with that identical
            -- (key, hash) pair; a composite unique constraint would block exactly that
            -- legitimate re-registration. Concurrency safety instead comes from
            -- core/otm_scenario_library.py's BEGIN IMMEDIATE write lock plus this partial
            -- index as a database-enforced backstop.
            CREATE TABLE IF NOT EXISTS otm_scenario_library_collections (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                collection_key  TEXT    NOT NULL,
                content_hash    TEXT    NOT NULL,
                status          TEXT    NOT NULL DEFAULT 'REGISTERED',
                registered_by   INTEGER NOT NULL,
                registered_at   REAL    NOT NULL,
                rolled_back_by  INTEGER,
                rolled_back_at  REAL
            );
            CREATE INDEX IF NOT EXISTS idx_oslc_key ON otm_scenario_library_collections(collection_key);
            -- idx_oslc_key_active (the partial UNIQUE INDEX enforcing "at most one
            -- REGISTERED row per collection_key") is deliberately NOT created here.
            -- An environment that already has the OLD Packet 1C draft's table-level
            -- UNIQUE(collection_key, content_hash) constraint needs that constraint
            -- physically removed (SQLite has no DROP CONSTRAINT — see
            -- _migrate_otm_scenario_library_collections_schema below) before this index can be
            -- safely added; creating it unconditionally here would run against
            -- whichever schema happens to already exist, bypassing that migration's
            -- own validation. It is created at the end of
            -- _migrate_otm_scenario_library_collections_schema(), called further down in this
            -- same function, after any needed rebuild has succeeded.

            -- title/oracle_source_* columns are a SNAPSHOT resolved at registration
            -- time from kb_tc_index.oracle_source_refs for the matching canonical_id
            -- (content_class='DESIGN_REFERENCE') — never a copy of the design-reference
            -- library's mutable step content, only its title/source citation, frozen
            -- alongside source_snapshot_hash so a later library change is detectable
            -- rather than silently reflected. See core/otm_scenario_library.py's
            -- _resolve_source_snapshot().
            CREATE TABLE IF NOT EXISTS otm_scenario_library_scenarios (
                id                             INTEGER PRIMARY KEY AUTOINCREMENT,
                collection_id                  INTEGER NOT NULL REFERENCES otm_scenario_library_collections(id) ON DELETE CASCADE,
                canonical_id                   TEXT    NOT NULL,
                title                          TEXT    NOT NULL DEFAULT '',
                journey_name                   TEXT    NOT NULL DEFAULT '',
                source_maturity                TEXT    NOT NULL,
                ai_functional_review_status    TEXT    NOT NULL,
                business_outcome               TEXT    NOT NULL DEFAULT 'NOT_DOCUMENTED',
                otm_status_group               TEXT    NOT NULL DEFAULT 'NOT_DOCUMENTED',
                otm_status_code                TEXT    NOT NULL DEFAULT 'NOT_DOCUMENTED',
                integration_response           TEXT    NOT NULL DEFAULT 'NOT_DOCUMENTED',
                trigger_text                   TEXT    NOT NULL DEFAULT '',
                evidence_required               TEXT    NOT NULL DEFAULT '',
                configuration_dependencies_json TEXT   NOT NULL DEFAULT '[]',
                version_dependency              TEXT,
                automation_design_classification TEXT  NOT NULL,
                blocking_reason                 TEXT,
                oracle_source_refs_json         TEXT    NOT NULL DEFAULT '[]',
                oracle_source_url               TEXT,
                oracle_source_title             TEXT,
                source_release                  TEXT,
                source_validation_status        TEXT    NOT NULL DEFAULT 'NOT_DOCUMENTED',
                source_snapshot_hash            TEXT,
                UNIQUE(collection_id, canonical_id)
            );
            CREATE INDEX IF NOT EXISTS idx_osls_collection ON otm_scenario_library_scenarios(collection_id);
            CREATE INDEX IF NOT EXISTS idx_osls_classification ON otm_scenario_library_scenarios(collection_id, automation_design_classification);

            CREATE TABLE IF NOT EXISTS otm_scenario_library_journey_steps (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                collection_id  INTEGER NOT NULL REFERENCES otm_scenario_library_collections(id) ON DELETE CASCADE,
                step_order     INTEGER NOT NULL,
                step_label     TEXT    NOT NULL,
                scenario_ref   TEXT,
                step_type      TEXT    NOT NULL DEFAULT 'SCENARIO',
                UNIQUE(collection_id, step_order)
            );
            CREATE INDEX IF NOT EXISTS idx_osljs_collection ON otm_scenario_library_journey_steps(collection_id, step_order);

            -- project_id is NOT NULL and referenced by convention only (copilot_projects
            -- lives in the IDENTITY domain, currently PostgreSQL — the same cross-domain
            -- non-enforced convention automation_flows/automation_objects already use for
            -- this exact reason). Isolation is structural: every read/write is scoped by
            -- this column in its WHERE clause, and the app.py route layer independently
            -- verifies project ownership before calling in, matching automation_flow_engine.
            -- ON DELETE CASCADE above is declarative only — PRAGMA foreign_keys=ON is not
            -- set on every connection (ADR-047, a pre-existing, documented gap across this
            -- whole file), so core/otm_scenario_library.py's rollback function deletes
            -- dependent rows explicitly rather than relying on cascade.
            CREATE TABLE IF NOT EXISTS otm_scenario_library_project_overlays (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id     INTEGER NOT NULL,
                org_id         INTEGER,
                collection_id  INTEGER NOT NULL REFERENCES otm_scenario_library_collections(id) ON DELETE CASCADE,
                overlay_json   TEXT    NOT NULL DEFAULT '{}',
                updated_by     INTEGER NOT NULL,
                updated_at     REAL    NOT NULL,
                UNIQUE(project_id, collection_id)
            );
            CREATE INDEX IF NOT EXISTS idx_oslpo_project ON otm_scenario_library_project_overlays(project_id, collection_id);

            -- Project-specific journey DRAFT (Packet 1C correction pass) — the global
            -- otm_scenario_library_journey_steps rows are never edited; this table holds one
            -- project's customized copy (add/remove/replace/reorder), initialized from
            -- the frozen global journey and reset-able back to it. steps_json is the
            -- whole ordered list — a JSON blob, not normalized rows, because ordering
            -- and step identity only ever need to be read/written as one atomic unit
            -- per project, and this avoids a second UNIQUE(project_id, collection_id,
            -- step_order) surface to keep consistent under reorder.
            -- revision is the optimistic-concurrency token (Packet 1C correction
            -- pass): every mutation must supply the revision it last read and the
            -- write is a single conditional UPDATE ... WHERE revision=? — SQLite's
            -- serialized-writer model makes that one statement an atomic
            -- compare-and-swap with no separate locking needed. Starts at 1 the
            -- instant a project's draft is first materialized (see
            -- core/otm_scenario_library.py); reads before that return revision=0.
            -- is_customized is an explicit persisted field (not inferred from row
            -- existence) because reset() no longer deletes the row — see
            -- core/otm_scenario_library.py::reset_project_journey_draft(). revision is
            -- monotonic for the lifetime of a project's draft: once a row exists it
            -- never returns to 0, including across reset.
            CREATE TABLE IF NOT EXISTS otm_scenario_library_project_journey_drafts (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id     INTEGER NOT NULL,
                org_id         INTEGER,
                collection_id  INTEGER NOT NULL REFERENCES otm_scenario_library_collections(id) ON DELETE CASCADE,
                steps_json     TEXT    NOT NULL DEFAULT '[]',
                is_customized  INTEGER NOT NULL DEFAULT 0,
                revision       INTEGER NOT NULL DEFAULT 1,
                created_by     INTEGER NOT NULL,
                created_at     REAL    NOT NULL,
                updated_by     INTEGER NOT NULL,
                updated_at     REAL    NOT NULL,
                UNIQUE(project_id, collection_id)
            );
            CREATE INDEX IF NOT EXISTS idx_osljd_project ON otm_scenario_library_project_journey_drafts(project_id, collection_id);

            -- Ownership ledger for this collection's Knowledge Graph projection
            -- (core/otm_scenario_library.py's project_into_knowledge_graph()).
            -- Records ONLY the graph entities this collection generation
            -- exclusively created (the 28 E2E_SCENARIO entities) — never the
            -- shared MODULE entity or the 88 TEST_CASE entities, which are
            -- reused/shared graph content that must survive this collection's
            -- rollback. Rollback deletes exactly the entity_ids listed here for
            -- its collection_id, via KnowledgeGraph.remove_entities(), then
            -- deletes these ledger rows — never guesses ownership from entity
            -- content or naming.
            CREATE TABLE IF NOT EXISTS otm_scenario_library_graph_projections (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                collection_id  INTEGER NOT NULL REFERENCES otm_scenario_library_collections(id) ON DELETE CASCADE,
                entity_id      TEXT    NOT NULL,
                entity_type    TEXT    NOT NULL,
                created_at     REAL    NOT NULL,
                UNIQUE(collection_id, entity_id)
            );
            CREATE INDEX IF NOT EXISTS idx_oslgp_collection ON otm_scenario_library_graph_projections(collection_id);

            -- ── Copilot: chat sessions ────────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS copilot_chat_sessions (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                project_id  INTEGER REFERENCES copilot_projects(id) ON DELETE SET NULL,
                title       TEXT    NOT NULL DEFAULT 'New Conversation',
                created_at  REAL    NOT NULL,
                updated_at  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_cs_user ON copilot_chat_sessions(user_id, updated_at DESC);

            -- ── Copilot: chat messages ────────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS copilot_chat_messages (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id       INTEGER NOT NULL REFERENCES copilot_chat_sessions(id) ON DELETE CASCADE,
                role             TEXT    NOT NULL,
                content          TEXT    NOT NULL,
                sources_json     TEXT    NOT NULL DEFAULT '[]',
                nav_steps_json   TEXT    NOT NULL DEFAULT 'null',
                feedback         TEXT,
                user_role        TEXT    NOT NULL DEFAULT 'user',
                created_at       REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_cm_session ON copilot_chat_messages(session_id, created_at ASC);

            -- ── Copilot: knowledge sources (ingestion tracking) ───────────────────────
            CREATE TABLE IF NOT EXISTS copilot_knowledge_sources (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                source_type     TEXT    NOT NULL,
                url             TEXT    NOT NULL UNIQUE,
                url_hash        TEXT    NOT NULL UNIQUE,
                title           TEXT    NOT NULL DEFAULT '',
                channel         TEXT    NOT NULL DEFAULT '',
                module_tag      TEXT    NOT NULL DEFAULT '',
                ui_type         TEXT    NOT NULL DEFAULT 'classic',
                content_type    TEXT    NOT NULL DEFAULT 'general',
                oracle_release  TEXT    NOT NULL DEFAULT '',
                chunk_count     INTEGER NOT NULL DEFAULT 0,
                status          TEXT    NOT NULL DEFAULT 'pending',
                error_msg       TEXT,
                ingested_at     REAL,
                created_at      REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ks_module ON copilot_knowledge_sources(module_tag);
            CREATE INDEX IF NOT EXISTS idx_ks_status ON copilot_knowledge_sources(status);

            -- ── Copilot: ingestion run logs ───────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS copilot_ingestion_logs (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                run_type            TEXT    NOT NULL,
                sources_found       INTEGER NOT NULL DEFAULT 0,
                sources_ingested    INTEGER NOT NULL DEFAULT 0,
                chunks_created      INTEGER NOT NULL DEFAULT 0,
                redwood_items       INTEGER NOT NULL DEFAULT 0,
                errors              INTEGER NOT NULL DEFAULT 0,
                duration_seconds    REAL    NOT NULL DEFAULT 0,
                summary_json        TEXT    NOT NULL DEFAULT '{}',
                started_at          REAL    NOT NULL,
                completed_at        REAL
            );

            -- ── Copilot: client documents (per project) ───────────────────────────────
            CREATE TABLE IF NOT EXISTS copilot_client_documents (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id  INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name        TEXT    NOT NULL,
                doc_type    TEXT    NOT NULL DEFAULT 'general',
                file_path   TEXT    NOT NULL,
                chunk_count INTEGER NOT NULL DEFAULT 0,
                uploaded_at REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_cd_project ON copilot_client_documents(project_id);

            -- ── Execution webhook: source registry (Wave 0 / Packet 0.1 v2, ADR-047) ──
            -- Replaces a single global shared secret. Each row is one authorized
            -- sender, scoped to exactly one project + provider — authorization comes
            -- from THIS row's server-side config, never from a value the caller
            -- supplies in the request body. Provisioned via scripts/create_webhook_source.py,
            -- not an API route (no admin UI in Wave 0). secret_encrypted uses the same
            -- Fernet key as encrypt_api_key/decrypt_api_key. previous_secret_* supports
            -- rotation with a grace window instead of a hard cutover.
            CREATE TABLE IF NOT EXISTS webhook_sources (
                id                          INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id                   TEXT    NOT NULL UNIQUE,
                project_id                  INTEGER NOT NULL REFERENCES copilot_projects(id) ON DELETE CASCADE,
                provider                    TEXT    NOT NULL,
                secret_encrypted            TEXT    NOT NULL,
                previous_secret_encrypted   TEXT,
                previous_secret_expires_at  REAL,
                status                      TEXT    NOT NULL DEFAULT 'active',
                created_by                  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at                  REAL    NOT NULL,
                last_used_at                REAL
            );
            CREATE INDEX IF NOT EXISTS idx_ws_project ON webhook_sources(project_id);

            -- ── Execution webhook: delivery lifecycle + audit record (ADR-047) ────────
            -- One row per delivery attempt that passed signature verification (auth
            -- failures are never written here — see app.py's _webhook_reject docstring
            -- for why: an unauthenticated caller must not be able to grow this table).
            -- state is RECEIVED -> PROCESSING -> PROCESSED | FAILED, plus REJECTED for
            -- payloads that fail schema/lookup validation before processing starts.
            -- Idempotency is (source_id, delivery_id) — delivery_id is the provider's
            -- own stable event ID, not derived from the timestamp, so a retry with a
            -- fresh timestamp is still recognized as the same event. Only a PROCESSED
            -- row short-circuits a retry as a duplicate; FAILED/PROCESSING rows are
            -- retried for real (see app.py::execution_webhook).
            CREATE TABLE IF NOT EXISTS execution_webhook_events (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id       TEXT    NOT NULL DEFAULT '',
                delivery_id     TEXT    NOT NULL DEFAULT '',
                provider        TEXT    NOT NULL DEFAULT '',
                project_id      INTEGER,
                tc_id           TEXT    NOT NULL DEFAULT '',
                run_id          TEXT    NOT NULL DEFAULT '',
                result          TEXT    NOT NULL DEFAULT '',
                state           TEXT    NOT NULL DEFAULT 'RECEIVED',
                reject_reason   TEXT    NOT NULL DEFAULT '',
                error_message   TEXT    NOT NULL DEFAULT '',
                retry_count     INTEGER NOT NULL DEFAULT 0,
                received_at     REAL    NOT NULL,
                processed_at    REAL,
                kg_applied      INTEGER NOT NULL DEFAULT 0,
                kb_applied      INTEGER NOT NULL DEFAULT 0
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_ewe_source_delivery
                ON execution_webhook_events(source_id, delivery_id) WHERE delivery_id != '';
            CREATE INDEX IF NOT EXISTS idx_ewe_received ON execution_webhook_events(received_at DESC);
            CREATE INDEX IF NOT EXISTS idx_ewe_project  ON execution_webhook_events(project_id, received_at DESC);

            -- ── Release knowledge layer (portal_knowledge_schema.md) ───────────────────
            -- Structured home for the already-QC'd external Oracle release register
            -- (`change_register.json`), the durable cross-release pattern doc, verified
            -- Redwood navigation paths, and the image-evidence layer. Populated by
            -- core/release_knowledge.py's loaders, never by hand. One row per
            -- (release, change_id) — re-ingesting the same release is an upsert, not a
            -- duplicate-row insert, keyed on the UNIQUE index below.
            CREATE TABLE IF NOT EXISTS release_features (
                id                              INTEGER PRIMARY KEY AUTOINCREMENT,
                release                         TEXT    NOT NULL,
                change_id                       TEXT    NOT NULL,
                oracle_feature_id               TEXT    NOT NULL DEFAULT '',
                feature_name                    TEXT    NOT NULL DEFAULT '',
                pillar                          TEXT    NOT NULL DEFAULT '',
                module                          TEXT    NOT NULL DEFAULT '',
                product_area                    TEXT    NOT NULL DEFAULT '',
                oracle_impact_classification    TEXT    NOT NULL DEFAULT '',
                oracle_enablement_classification TEXT   NOT NULL DEFAULT '',
                our_customer_impact             TEXT    NOT NULL DEFAULT '',
                testing_priority                TEXT    NOT NULL DEFAULT '',
                testing_coverage                TEXT    NOT NULL DEFAULT '',
                security_kind                   TEXT    NOT NULL DEFAULT '',
                integration_change               TEXT   NOT NULL DEFAULT '',
                redwood_ui_change_kind          TEXT    NOT NULL DEFAULT '',
                ai_related                      INTEGER NOT NULL DEFAULT 0,
                agentic_ai                      INTEGER NOT NULL DEFAULT 0,
                generative_ai                   INTEGER NOT NULL DEFAULT 0,
                confidence                      TEXT    NOT NULL DEFAULT '',
                source_files                    TEXT    NOT NULL DEFAULT '',
                oracle_reference                TEXT    NOT NULL DEFAULT '',
                full_row_json                   TEXT    NOT NULL DEFAULT '{}',
                ingested_at                     REAL    NOT NULL,
                ingestion_source                TEXT    NOT NULL DEFAULT ''
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_rf_release_change
                ON release_features(release, change_id);
            CREATE INDEX IF NOT EXISTS idx_rf_module  ON release_features(module);
            CREATE INDEX IF NOT EXISTS idx_rf_feature  ON release_features(oracle_feature_id);

            -- Durable, cross-release Oracle Fusion patterns (permanent_oracle_fusion_
            -- knowledge.json) — explicitly NOT release-scoped. category matches that
            -- file's top-level keys so a re-ingest can replace one category cleanly.
            CREATE TABLE IF NOT EXISTS durable_oracle_patterns (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                category        TEXT    NOT NULL,
                name            TEXT    NOT NULL,
                description     TEXT    NOT NULL DEFAULT '',
                evidence_example TEXT   NOT NULL DEFAULT '',
                durable         INTEGER NOT NULL DEFAULT 1,
                derived_from    TEXT    NOT NULL DEFAULT '',
                ingested_at     REAL    NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_dop_category_name
                ON durable_oracle_patterns(category, name);

            -- Verified Oracle Redwood navigation paths — populated only from genuine
            -- Navigation-Resolver-extracted evidence (core/nav_resolver.py), never
            -- invented. See portal_retrieval_architecture.md's Knowledge Domain
            -- Detection step: an exact hit here should outrank a fresh RAG retrieval.
            CREATE TABLE IF NOT EXISTS oracle_navigation_paths (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                module              TEXT    NOT NULL DEFAULT '',
                work_area           TEXT    NOT NULL DEFAULT '',
                task                TEXT    NOT NULL DEFAULT '',
                page                TEXT    NOT NULL DEFAULT '',
                action              TEXT    NOT NULL DEFAULT '',
                redwood_equivalent  TEXT    NOT NULL DEFAULT '',
                source_url          TEXT    NOT NULL DEFAULT '',
                confidence          TEXT    NOT NULL DEFAULT 'LOW',
                release_introduced  TEXT    NOT NULL DEFAULT '',
                observation_count   INTEGER NOT NULL DEFAULT 1,
                first_observed_at   REAL    NOT NULL,
                last_observed_at    REAL    NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_onp_path
                ON oracle_navigation_paths(work_area, task, page, action);

            -- Image-evidence layer, linked to release_features by (release, change_id)
            -- — never embedded/vectorized (portal_knowledge_architecture_assessment.md
            -- §10). Preserves the existing 707-of-2262 evidence-value-driven selection;
            -- this table does not add new inspections, only persists the existing ones.
            CREATE TABLE IF NOT EXISTS release_image_evidence (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                release             TEXT    NOT NULL,
                change_id           TEXT    NOT NULL,
                image_path          TEXT    NOT NULL DEFAULT '',
                inspected           INTEGER NOT NULL DEFAULT 0,
                legible             TEXT    NOT NULL DEFAULT '',
                adds_detail         TEXT    NOT NULL DEFAULT '',
                contradiction_found INTEGER NOT NULL DEFAULT 0,
                finding_text        TEXT    NOT NULL DEFAULT '',
                ingested_at         REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_rie_change ON release_image_evidence(release, change_id);
        """)
        await conn.commit()

        # Indexes for query shapes that were scanning whole tables (found by tracing every
        # SQL statement the test-suite issues and reading EXPLAIN QUERY PLAN for each; median
        # timings on a synthetic DB of 300k telemetry / 200k execution-record / 200k audit /
        # 100k webhook / 30k job rows: suite rollup 441 ms -> 0.04 ms, webhook lookup
        # 8.6 ms -> <0.01 ms, audit tail 25 ms -> 0.2 ms, job-window dashboard query
        # 20 ms -> 1.4 ms, whole telemetry dashboard 258 ms -> 45 ms). All additive; building
        # them once on an existing large DB took ~1 s.
        #  - job_history/telemetry_events had only (user|project|type, created_at) indexes, so
        #    every global time-window or "newest N" query (dashboard, get_all_activity) scanned.
        #  - test_execution_records had no run_id index: the suite rollup joins on it, which
        #    scanned the whole table (all projects) once per suite on every suites listing.
        #  - idx_ewe_source_delivery is a PARTIAL unique index (delivery_id != ''); SQLite can
        #    not prove a bound `delivery_id = ?` implies that predicate, so every webhook
        #    claim/mark call fell back to a table scan — a plain index serves the lookups.
        #  - audit_log: tail and resource_id queries sorted the whole (never pruned) table.
        #  - kg_entities: "entities of a type for a project, newest first" used the type index
        #    only and sorted every entity of that type.
        await conn.executescript("""
            CREATE INDEX IF NOT EXISTS idx_jh_created ON job_history(created_at);
            CREATE INDEX IF NOT EXISTS idx_te_created ON telemetry_events(created_at);
            CREATE INDEX IF NOT EXISTS idx_ewe_source_delivery_lookup
                ON execution_webhook_events(source_id, delivery_id);
            CREATE INDEX IF NOT EXISTS idx_al_created ON audit_log(created_at);
            CREATE INDEX IF NOT EXISTS idx_al_resource ON audit_log(resource_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_kg_type_project ON kg_entities(type, project_id, created_at);
        """)
        await conn.commit()

        # Safe migration: add role column to users if not present
        await _schema_step(conn, "ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")

        # Safe migration: client_name + allowed_features for scoped client demo views.
        # allowed_features is a comma-separated list of nav data-page values
        # (e.g. "testgen,impact,config"); empty string means "all features" (default,
        # preserves existing behavior for every pre-existing user).
        await _schema_step(conn, "ALTER TABLE users ADD COLUMN client_name TEXT NOT NULL DEFAULT ''")
        await _schema_step(conn, "ALTER TABLE users ADD COLUMN allowed_features TEXT NOT NULL DEFAULT ''")

        # Safe migration: theme_variant for scoped client demo views (Phase 8) —
        # "" (default) means the InfoBeans theme every account has always had;
        # a named variant (currently only "opkey") switches static/style.css's
        # :root[data-brand="..."] token override on, client-side, via
        # _applyThemeVariant() in portal.js. Empty default preserves existing
        # behavior for every pre-existing user, same pattern as allowed_features.
        await _schema_step(conn, "ALTER TABLE users ADD COLUMN theme_variant TEXT NOT NULL DEFAULT ''")

        # Safe migration: job_history never tracked PDF outputs (FDD generator
        # produces a PDF export that had no column to persist to, so it silently
        # dropped out of history/downloads after any server restart).
        await _schema_step(conn, "ALTER TABLE job_history ADD COLUMN output_pdf_path TEXT")

        # Safe migration: optional link from a job to a copilot_projects row, so a
        # test-generation job's extracted knowledge can be ingested into that
        # project's graph (core/knowledge_graph/ingestion.py) instead of being a
        # disconnected one-off. NULL for the common case today (no project chosen).
        await _schema_step(conn, 
                "ALTER TABLE job_history ADD COLUMN project_id INTEGER REFERENCES copilot_projects(id)"
            )
        await _schema_step(conn, 
                "CREATE INDEX IF NOT EXISTS idx_jh_project ON job_history(project_id, created_at DESC)"
            )

        # Safe migration: session_type discriminator lets copilot_chat_sessions
        # host both the existing RAG Q&A copilot ('qa', the default — every
        # existing/future row from that flow is unaffected) and the new
        # conversational test-gen chat ('test_gen'), reusing the same
        # session-list/history/feedback plumbing instead of forking new tables.
        await _schema_step(conn, "ALTER TABLE copilot_chat_sessions ADD COLUMN session_type TEXT NOT NULL DEFAULT 'qa'")

        # Safe migration: payload_json is a generic structured-data column for
        # a chat message — the existing sources_json/nav_steps_json columns
        # are RAG-Q&A-specific (citations, navigation breadcrumbs). The test-gen
        # chat stores its extracted requirement inventory and generated test
        # cases here instead, keyed by a "kind" field in the JSON itself.
        await _schema_step(conn, "ALTER TABLE copilot_chat_messages ADD COLUMN payload_json TEXT NOT NULL DEFAULT 'null'")

        # Safe migration: source distinguishes a human-clicked Pass/Fail/Blocked
        # (Phase 3) from a real automated run (Phase 4) — both append into this
        # SAME table so evidence rollups have one source of truth instead of two
        # parallel tables. run_id links an automated row to its execution_runs
        # detail (screenshots/steps/trace); NULL for manual rows.
        await _schema_step(conn, "ALTER TABLE test_execution_records ADD COLUMN source TEXT NOT NULL DEFAULT 'manual'")
        await _schema_step(conn, "ALTER TABLE test_execution_records ADD COLUMN run_id TEXT")
        # run_id is joined on by the suite rollup (get_automation_suites) and the
        # execution-history LEFT JOIN; without this index each suite listing scanned the
        # whole table across all projects (389 ms at 200k rows -> 0.03 ms). Created after
        # the ALTER above because the column does not exist yet on a fresh database when
        # the main CREATE TABLE batch runs.
        await _schema_step(conn, "CREATE INDEX IF NOT EXISTS idx_ter_run ON test_execution_records(run_id)")

        # Safe migration: an approved definition can optionally carry a deliberate
        # step-level mismatch (Phase 5 §12's realistic controlled-failure scenario —
        # e.g. FIN-AP-014's expected-vs-observed validation-text divergence). NULL/0
        # for every normal definition; MockAdapter only forces a failure when
        # force_fail_step is non-zero, so this is inert everywhere except the one
        # seeded row the presentation reset script sets it on.
        await _schema_step(conn, "ALTER TABLE executable_test_definitions ADD COLUMN force_fail_step INTEGER NOT NULL DEFAULT 0")
        await _schema_step(conn, "ALTER TABLE executable_test_definitions ADD COLUMN force_fail_message TEXT NOT NULL DEFAULT ''")

        # Safe migration: suite_run_id groups the individual per-test execution_runs
        # rows that were all triggered by one "Run Suite" action (Phase 5) — the
        # backend still starts one real execution per test (unchanged pipeline), this
        # column just lets the frontend re-group child runs under their parent suite
        # run for progress/results rendering. NULL for every pre-existing / single-
        # test-run row.
        await _schema_step(conn, "ALTER TABLE execution_runs ADD COLUMN suite_run_id TEXT")
        await _schema_step(conn, 
                "CREATE INDEX IF NOT EXISTS idx_er_suite_run ON execution_runs(suite_run_id)"
            )

        # Safe migration: suite_id (Packet UX-1 Part 2, Automation Operations) — unlike
        # suite_run_id above (a random per-batch id, overwritten on the suite's next run
        # with no history retained), this column persists which automation_suites row a
        # run belongs to for the LIFE of the row, so a real pass-rate-over-time trend can
        # be queried later without reconstructing suite membership from scratch each time.
        # NULL for every pre-existing row and every non-suite (single-test) run; only runs
        # queued via POST .../automation-suites/{id}/run set it going forward — there is no
        # way to backfill which suite a historical run belonged to, so trend queries only
        # ever cover runs from this migration onward, and must show an honest "not enough
        # run history yet" state rather than a fabricated backfilled trend.
        await _schema_step(conn, "ALTER TABLE execution_runs ADD COLUMN suite_id INTEGER")
        await _schema_step(conn, 
                "CREATE INDEX IF NOT EXISTS idx_er_suite_id ON execution_runs(suite_id, started_at DESC)"
            )

        # Safe migration: release_phase (Phase 9) — 'pre_release' or 'post_release',
        # resolved once at run-creation time from the project's go_live_date (never
        # recomputed on read, so an old run's phase never silently flips after
        # go-live passes). NULL for a run whose project has no go_live_date set,
        # or for any pre-existing row — the Release Assurance cycle view shows
        # those as "not applicable" rather than guessing.
        await _schema_step(conn, "ALTER TABLE execution_runs ADD COLUMN release_phase TEXT")
        await _schema_step(conn, 
                "CREATE INDEX IF NOT EXISTS idx_er_release_phase ON execution_runs(release_phase)"
            )

        # Safe migration: release_cycle_id (Quarterly Release Cycle pilot,
        # 2026-09-27) — same additive pattern as suite_id above: NULL for
        # every pre-existing row and every run not queued through a release
        # cycle; only copilot_run_automation_suite's release_cycle_id param
        # sets it going forward. Lets a cycle's "Run" step show only the runs
        # that actually belong to it, and lets derive_execution_mode() and
        # get_suite_failure_triage() be filtered to one cycle later without
        # reconstructing membership from timestamps.
        await _schema_step(conn, "ALTER TABLE execution_runs ADD COLUMN release_cycle_id INTEGER")
        await _schema_step(conn, 
                "CREATE INDEX IF NOT EXISTS idx_er_release_cycle_id ON execution_runs(release_cycle_id)"
            )

        # Safe migration: organizations (Part A, 2026-08-11) — org-level project
        # visibility for org_admin/super_admin, replacing the flat single-owner-only
        # rule. users.org_id and copilot_projects.org_id are both nullable: a user/
        # project with no org keeps today's owner-only behavior exactly. See
        # docs/DECISIONS.md for the org-level-grouping-over-project_members choice.
        await _schema_step(conn, """
                CREATE TABLE IF NOT EXISTS organizations (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    name        TEXT    NOT NULL UNIQUE,
                    created_at  REAL    NOT NULL
                )
            """)
        await _schema_step(conn, "ALTER TABLE users ADD COLUMN org_id INTEGER REFERENCES organizations(id)")
        await _schema_step(conn, "ALTER TABLE copilot_projects ADD COLUMN org_id INTEGER REFERENCES organizations(id)")
        await _schema_step(conn, "CREATE INDEX IF NOT EXISTS idx_cp_org ON copilot_projects(org_id)")
        await _schema_step(conn, "CREATE INDEX IF NOT EXISTS idx_users_org ON users(org_id)")

        # Safe migration: kg_applied / kb_applied (ADR-047/048 follow-up) —
        # track whether THIS delivery's KG counter mutation, and separately
        # its KB confidence-update step, already landed, independent of the
        # row's own PROCESSED/FAILED state. Without kg_applied, a delivery
        # that mutates the KG successfully and then fails later (e.g. the
        # separate KB step) gets marked FAILED and retried from the top —
        # re-running the KG increment a second time and double-counting an
        # execution that only happened once. Without kb_applied, the mirror
        # bug hits the KB side instead: _update_kb_confidence_for_webhook's
        # blend (`0.7*old + 0.3*new`) is NOT idempotent — old is read fresh
        # from the KB file each call, so a retry that re-runs an
        # already-succeeded KB blend (e.g. because mark_webhook_event_processed
        # itself then failed) blends the already-blended value a second time,
        # silently drifting the stored confidence. See claim_webhook_event's
        # and app.py::execution_webhook's docstrings for how both flags are used.
        await _schema_step(conn, "ALTER TABLE execution_webhook_events ADD COLUMN kg_applied INTEGER NOT NULL DEFAULT 0")
        await _schema_step(conn, "ALTER TABLE execution_webhook_events ADD COLUMN kb_applied INTEGER NOT NULL DEFAULT 0")

        # Safe migration: OTM Scenario Library correction pass (Wave 3 Packet 1C) —
        # rollback tracking + scenario title/Oracle-source-snapshot columns, added
        # after the table already existed in some environments (CREATE TABLE IF
        # NOT EXISTS does not retroactively add columns to an existing table).
        for _otm_alter in (
            "ALTER TABLE otm_scenario_library_collections ADD COLUMN rolled_back_by INTEGER",
            "ALTER TABLE otm_scenario_library_collections ADD COLUMN rolled_back_at REAL",
            "ALTER TABLE otm_scenario_library_scenarios ADD COLUMN title TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE otm_scenario_library_scenarios ADD COLUMN oracle_source_refs_json TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE otm_scenario_library_scenarios ADD COLUMN oracle_source_url TEXT",
            "ALTER TABLE otm_scenario_library_scenarios ADD COLUMN oracle_source_title TEXT",
            "ALTER TABLE otm_scenario_library_scenarios ADD COLUMN source_release TEXT",
            "ALTER TABLE otm_scenario_library_scenarios ADD COLUMN source_validation_status TEXT NOT NULL DEFAULT 'NOT_DOCUMENTED'",
            "ALTER TABLE otm_scenario_library_scenarios ADD COLUMN source_snapshot_hash TEXT",
            "ALTER TABLE otm_scenario_library_project_journey_drafts ADD COLUMN revision INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE otm_scenario_library_project_journey_drafts ADD COLUMN is_customized INTEGER NOT NULL DEFAULT 1",
        ):
            await _schema_step(conn, _otm_alter)

        # Structural migration (not a simple ADD COLUMN — see function docstring):
        # removes the OLD Packet 1C draft's table-level UNIQUE(collection_key,
        # content_hash) constraint from otm_scenario_library_collections where present, then
        # creates the partial UNIQUE INDEX idx_oslc_key_active. Must run AFTER the
        # ALTER TABLE loop above so rolled_back_by/rolled_back_at already exist on
        # any pre-existing table before this rebuilds it. Fails loudly (raises) on
        # any row-count mismatch rather than silently leaving a bad schema in place.
        await _migrate_otm_scenario_library_collections_schema(conn)

        # Packet 1G follow-up review, requirement #1 — a partial UNIQUE
        # INDEX enforcing "at most one ACTIVE executable_test_definitions
        # row per (project_id, tc_entity_id)" at the schema level. See the
        # function's own docstring for why this fails closed (skips
        # creating the index) rather than auto-repairing pre-existing
        # duplicates.
        await _migrate_executable_test_definitions_active_unique_index(conn)

        # Packet 1G follow-up review, requirement #2 — KG edge provenance.
        # ADD COLUMN ... DEFAULT 'UNCLASSIFIED' means every pre-existing edge
        # (created before this migration, by any path — including direct
        # producer writes and any future manual/script insert that bypasses
        # add_edge()) starts UNCLASSIFIED, never auto-promoted to
        # GOVERNED_GLOBAL or backfilled from its endpoints' current
        # project_id — a historical edge's provenance genuinely isn't known
        # here, and guessing it would be exactly the "blank silently means
        # global" mistake this fix exists to remove. See
        # core/knowledge_graph/graph.py::add_edge()/_get_neighbors() for how
        # this column is populated for NEW edges and enforced during
        # project-scoped traversal.
        await _migrate_kg_edges_provenance_columns(conn)

        # Third correction pass, same packet — the edge-scope fix above still
        # let two BLANK-project-id entities be treated as an implicitly
        # "governed global" pair (project_id='' is also the legacy/default
        # value a producer gets simply by omitting tenant identity, not proof
        # of deliberate governance). Entities now carry their OWN explicit
        # scope classification too, so "blank" and "explicitly governed
        # global" are no longer conflated at either the entity or the edge
        # level. See core/knowledge_graph/graph.py::add_entity()/
        # find_or_create()/_derive_edge_scope() for how this is populated
        # and enforced.
        await _migrate_kg_entities_scope_column(conn)

        # Third follow-up review, requirement #3 — see the function's own
        # docstring: a real, already-deployed database's
        # impact_regression_suite_lineage table predates the
        # approval_context_hash column and needs an explicit ADD COLUMN,
        # since CREATE TABLE IF NOT EXISTS never retroactively alters an
        # existing table.
        await _migrate_impact_regression_suite_lineage_approval_context_hash(conn)

        # G2-4 (2026-11-23): time-bound support access — a project_members row
        # may now carry an expiry, so a support grant can be time-boxed instead
        # of permanent. NULL (the default, and every pre-existing row) means
        # "no expiry", unchanged behaviour. core.database.add_project_member's
        # new optional `expires_at` sets it; core.database.sweep_expired_project_members
        # (called from app.py::cleanup_old_jobs, same loop as the other
        # periodic sweeps) revokes rows past their expiry.
        await _schema_step(conn, "ALTER TABLE project_members ADD COLUMN expires_at REAL")
        await _schema_step(
            conn, "CREATE INDEX IF NOT EXISTS idx_pm_expires ON project_members(expires_at) "
                  "WHERE expires_at IS NOT NULL")

        # REMOVED (2026-07-27): "first registered user becomes super_admin" auto-
        # promotion. This silently handed super_admin to whoever ended up with the
        # lowest user id — on a fresh DB that's the first self-registration, and
        # even after seeding real accounts it stayed a standing landmine (delete
        # the seeded super_admin, or run any migration that inserts a row before
        # them, and the next lowest-id 'user' row gets silently promoted on next
        # boot). Roles are now assigned explicitly and only by
        # scripts/seed_users.py — self-registration always gets the 'user' role
        # (see create_user's default) and /auth/register is closed for this
        # internal deployment (app.py::auth_register).

        await asyncio.to_thread(init_kb_index)
    # Configuration execution platform tables (docs/architecture/config-execution.md)
    from core.config_platform.store import init_schema_sync
    await asyncio.to_thread(init_schema_sync)
    # QAVA Automation Studio tables (core/automation_studio/store.py)
    from core.automation_studio.store import init_schema_sync as _studio_schema
    await asyncio.to_thread(_studio_schema)
    # G2-4: project_members.expires_at on the real IDENTITY backend — when
    # that's Postgres (DATABASE_BACKEND_IDENTITY=postgres), the SQLite-side
    # ALTER TABLE above never touches it, since IDENTITY reads/writes route
    # through core.repository's PostgresConnectionProvider instead. Best-effort:
    # IDENTITY being briefly unreachable at startup must not block the whole
    # app from booting — every project_members call already tolerates a
    # missing/NULL expires_at (treated as "no expiry").
    await _ensure_project_members_expiry_column_on_identity_backend()
    logger.info("Database initialised at %s", DB_PATH)


async def _ensure_project_members_expiry_column_on_identity_backend() -> None:
    """G2-4 (2026-11-23), best-effort additive migration for the IDENTITY
    domain's real backend. On SQLite this is a harmless no-op repeat of the
    ALTER TABLE already applied via _schema_step above (caught as
    'duplicate column' by the same is_already_applied_error check init_db's
    SQLite path uses). On Postgres it's the only place this column is ever
    added, since PostgresConnectionProvider has no equivalent of
    core/database.py's SQLite executescript."""
    from core.settings import settings
    backend = settings.database_backend_map.get(DatabaseDomain.IDENTITY.value, "sqlite")
    try:
        async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
            if backend == "postgres":
                await conn.execute("ALTER TABLE project_members ADD COLUMN IF NOT EXISTS expires_at DOUBLE PRECISION")
                await conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_pm_expires ON project_members(expires_at) "
                    "WHERE expires_at IS NOT NULL")
            else:
                try:
                    await conn.execute("ALTER TABLE project_members ADD COLUMN expires_at REAL")
                except Exception as exc:
                    if not is_already_applied_error(exc):
                        raise
                await conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_pm_expires ON project_members(expires_at) "
                    "WHERE expires_at IS NOT NULL")
            await conn.commit()
    except Exception as exc:
        logger.error("project_members.expires_at migration (G2-4) skipped: %s: %s", type(exc).__name__, exc)
        if _schema_errors_are_fatal():
            raise


# Old (internal-only, never-released) table names -> new canonical names.
# The feature has not been released, so no permanent compatibility aliasing
# is kept — see the packet instruction this migration implements.
_OTM_SCENARIO_LIBRARY_TABLE_RENAMES = (
    ("otm_pilot_collections", "otm_scenario_library_collections"),
    ("otm_pilot_scenarios", "otm_scenario_library_scenarios"),
    ("otm_pilot_journey_steps", "otm_scenario_library_journey_steps"),
    ("otm_pilot_project_overlays", "otm_scenario_library_project_overlays"),
    ("otm_pilot_project_journey_drafts", "otm_scenario_library_project_journey_drafts"),
)
# Old index names left behind by a straight ALTER TABLE RENAME (SQLite does
# not rename indexes along with their table) — dropped so the new-named
# CREATE INDEX IF NOT EXISTS statements further down don't leave a
# redundant duplicate index sitting alongside the real one.
_OTM_SCENARIO_LIBRARY_STALE_INDEXES = (
    "idx_opc_key", "idx_opc_key_active", "idx_ops_collection", "idx_ops_classification",
    "idx_opjs_collection", "idx_opo_project", "idx_opjd_project",
)


async def _rename_otm_scenario_library_tables_if_needed(conn) -> None:
    """One-time, idempotent, transactional rename from the original
    internal `otm_pilot_*` table names to the canonical `otm_scenario_
    library_*` names (product terminology correction — the capability had
    not been released, so no compatibility aliasing is kept for the old
    names). A plain `ALTER TABLE ... RENAME TO ...` preserves every row,
    its `id`, and all data exactly — SQLite updates internal references
    automatically; this is not a rebuild-and-copy like the composite-
    constraint migration below, since renaming carries no cascade-delete
    risk (no DROP TABLE is involved). No-ops immediately (a) if an old
    table doesn't exist (fresh install, or already renamed), or (b) if the
    NEW name already exists (already renamed — never overwrites a
    newer table by renaming over it). Wrapped in one transaction: any
    failure rolls back every rename attempted so far in this call, never
    leaving some tables renamed and others not."""
    to_rename = []
    for old_name, new_name in _OTM_SCENARIO_LIBRARY_TABLE_RENAMES:
        old_exists = await (await conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (old_name,)
        )).fetchone()
        if not old_exists:
            continue
        new_exists = await (await conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (new_name,)
        )).fetchone()
        if new_exists:
            continue  # already renamed in a prior run — never overwrite
        to_rename.append((old_name, new_name))

    if not to_rename:
        return

    logger.warning(
        "renaming %d old otm_pilot_* table(s) to their canonical otm_scenario_library_* "
        "names (product terminology correction): %s", len(to_rename), to_rename,
    )
    # legacy_alter_table can only be changed outside a pending transaction,
    # same constraint as PRAGMA foreign_keys (see
    # _migrate_otm_scenario_library_collections_schema below). With it ON
    # (this environment's sqlite3 build defaults to ON — confirmed by
    # direct test, not the commonly-assumed OFF-since-3.25 default),
    # `ALTER TABLE ... RENAME TO` does NOT rewrite the `REFERENCES
    # otm_pilot_collections(...)` clause baked into OTHER tables' stored
    # schema text when otm_pilot_collections itself is renamed — leaving a
    # foreign key that points at a table name which no longer exists. That
    # defect was found live in this environment (a fresh INSERT under
    # PRAGMA foreign_keys=ON failed with "no such table:
    # main.otm_pilot_collections") and is repaired for the already-migrated
    # case by _repair_otm_scenario_library_stale_fk_references() below; this
    # PRAGMA toggle prevents the same defect on a first-time migration run
    # in any other environment.
    await conn.execute("PRAGMA legacy_alter_table=OFF")
    try:
        try:
            await conn.execute("BEGIN")
            for old_name, new_name in to_rename:
                await conn.execute(f"ALTER TABLE {old_name} RENAME TO {new_name}")
            for idx_name in _OTM_SCENARIO_LIBRARY_STALE_INDEXES:
                await conn.execute(f"DROP INDEX IF EXISTS {idx_name}")
            await conn.execute("COMMIT")
        except Exception:
            try:
                await conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
    finally:
        await conn.execute("PRAGMA legacy_alter_table=ON")
    logger.warning("otm_pilot_* -> otm_scenario_library_* table rename complete: %d table(s) renamed", len(to_rename))


# The two child tables whose FOREIGN KEY clause can be left pointing at the
# pre-rename `otm_pilot_collections` name by the defect explained in
# _rename_otm_scenario_library_tables_if_needed() above (any database
# migrated before that function's legacy_alter_table fix was added).
_OTM_SCENARIO_LIBRARY_STALE_FK_TABLES = (
    (
        "otm_scenario_library_scenarios",
        """
        CREATE TABLE otm_scenario_library_scenarios__fkfix (
            id                             INTEGER PRIMARY KEY AUTOINCREMENT,
            collection_id                  INTEGER NOT NULL REFERENCES otm_scenario_library_collections(id) ON DELETE CASCADE,
            canonical_id                   TEXT    NOT NULL,
            journey_name                   TEXT    NOT NULL DEFAULT '',
            source_maturity                TEXT    NOT NULL,
            ai_functional_review_status    TEXT    NOT NULL,
            business_outcome               TEXT    NOT NULL DEFAULT 'NOT_DOCUMENTED',
            otm_status_group               TEXT    NOT NULL DEFAULT 'NOT_DOCUMENTED',
            otm_status_code                TEXT    NOT NULL DEFAULT 'NOT_DOCUMENTED',
            integration_response           TEXT    NOT NULL DEFAULT 'NOT_DOCUMENTED',
            trigger_text                   TEXT    NOT NULL DEFAULT '',
            evidence_required              TEXT    NOT NULL DEFAULT '',
            configuration_dependencies_json TEXT    NOT NULL DEFAULT '[]',
            version_dependency             TEXT,
            automation_design_classification TEXT  NOT NULL,
            blocking_reason                TEXT,
            title                          TEXT    NOT NULL DEFAULT '',
            oracle_source_refs_json        TEXT    NOT NULL DEFAULT '[]',
            oracle_source_url              TEXT,
            oracle_source_title            TEXT,
            source_release                 TEXT,
            source_validation_status       TEXT    NOT NULL DEFAULT 'NOT_DOCUMENTED',
            source_snapshot_hash           TEXT,
            UNIQUE(collection_id, canonical_id)
        )
        """,
        (
            "CREATE INDEX IF NOT EXISTS idx_osls_collection ON otm_scenario_library_scenarios(collection_id)",
            "CREATE INDEX IF NOT EXISTS idx_osls_classification ON otm_scenario_library_scenarios(collection_id, automation_design_classification)",
        ),
    ),
    (
        "otm_scenario_library_journey_steps",
        """
        CREATE TABLE otm_scenario_library_journey_steps__fkfix (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            collection_id  INTEGER NOT NULL REFERENCES otm_scenario_library_collections(id) ON DELETE CASCADE,
            step_order     INTEGER NOT NULL,
            step_label     TEXT    NOT NULL,
            scenario_ref   TEXT,
            step_type      TEXT    NOT NULL DEFAULT 'SCENARIO',
            UNIQUE(collection_id, step_order)
        )
        """,
        (
            "CREATE INDEX IF NOT EXISTS idx_osljs_collection ON otm_scenario_library_journey_steps(collection_id, step_order)",
        ),
    ),
)


async def _repair_otm_scenario_library_stale_fk_references(conn) -> None:
    """One-time, idempotent, transactional repair for a database migrated
    by an earlier version of _rename_otm_scenario_library_tables_if_needed()
    that predates its legacy_alter_table fix: on such a database,
    otm_scenario_library_scenarios/journey_steps still carry a `REFERENCES
    otm_pilot_collections(...)` clause pointing at a table name that no
    longer exists, which fails any INSERT made under `PRAGMA
    foreign_keys=ON` with "no such table: main.otm_pilot_collections" —
    confirmed live in this environment. Detected by checking each table's
    stored schema text for the stale table name; no-ops (does not even
    open a transaction) once repaired. Rebuild-and-swap, not a plain
    rename — a FOREIGN KEY clause cannot be altered by ALTER TABLE — all
    data and every row's id are preserved exactly, verified before the
    swap commits."""
    to_repair = []
    for table_name, create_sql, index_sqls in _OTM_SCENARIO_LIBRARY_STALE_FK_TABLES:
        row = await (await conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
        )).fetchone()
        if row is None:
            continue  # table doesn't exist yet (fresh install) — nothing to repair
        if "otm_pilot_collections" not in (row[0] or ""):
            continue  # already correct
        to_repair.append((table_name, create_sql, index_sqls))

    if not to_repair:
        return

    logger.warning(
        "repairing %d otm_scenario_library table(s) with a stale otm_pilot_collections "
        "foreign-key reference left by a pre-fix rename migration: %s",
        len(to_repair), [t[0] for t in to_repair],
    )
    original_fk_row = await (await conn.execute("PRAGMA foreign_keys")).fetchone()
    original_fk = original_fk_row[0] if original_fk_row else 0
    try:
        await conn.commit()  # PRAGMA foreign_keys cannot change inside a pending transaction
        await conn.execute("PRAGMA foreign_keys=OFF")
        for table_name, create_sql, index_sqls in to_repair:
            before_count_row = await (await conn.execute(f"SELECT COUNT(*) FROM {table_name}")).fetchone()
            before_count = before_count_row[0]

            await conn.execute("BEGIN")
            await conn.execute(f"DROP TABLE IF EXISTS {table_name}__fkfix")
            await conn.execute(create_sql)
            # Column list is discovered from the OLD table's actual current
            # columns at repair time, not the static list above — so this
            # repairs correctly even against a table whose column set has
            # legitimately evolved (an added/renamed column) since the
            # stale-FK defect was introduced, rather than silently dropping
            # or erroring on a column the static list didn't anticipate.
            # Intersected with the new table's columns so a column present
            # in the old table but not (yet) in `create_sql` above is
            # skipped rather than failing the INSERT.
            old_cols = {r[1] for r in await (await conn.execute(f"PRAGMA table_info({table_name})")).fetchall()}
            new_cols_ordered = [
                r[1] for r in await (await conn.execute(f"PRAGMA table_info({table_name}__fkfix)")).fetchall()
            ]
            copy_cols = [c for c in new_cols_ordered if c in old_cols]
            col_list = ", ".join(copy_cols)
            await conn.execute(
                f"INSERT INTO {table_name}__fkfix ({col_list}) SELECT {col_list} FROM {table_name}"
            )

            after_count_row = await (await conn.execute(f"SELECT COUNT(*) FROM {table_name}__fkfix")).fetchone()
            after_count = after_count_row[0]
            if after_count != before_count:
                raise RuntimeError(
                    f"{table_name} FK-reference repair row count mismatch: "
                    f"before={before_count} after={after_count} — rolling back"
                )

            await conn.execute(f"DROP TABLE {table_name}")
            await conn.execute(f"ALTER TABLE {table_name}__fkfix RENAME TO {table_name}")
            for index_sql in index_sqls:
                await conn.execute(index_sql)
            await conn.execute("COMMIT")

        fk_check = await (await conn.execute("PRAGMA foreign_key_check")).fetchall()
        stale_remaining = [r for r in fk_check if r[0] in {t[0] for t in to_repair}]
        if stale_remaining:
            raise RuntimeError(
                f"otm_scenario_library FK-reference repair left {len(stale_remaining)} "
                f"foreign-key violation(s) unresolved: {stale_remaining[:5]}"
            )
    except Exception:
        for table_name, _create_sql, _index_sqls in to_repair:
            try:
                await conn.execute(f"DROP TABLE IF EXISTS {table_name}__fkfix")
            except Exception:
                pass
        try:
            await conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        await conn.execute(f"PRAGMA foreign_keys={'ON' if original_fk else 'OFF'}")
    logger.warning(
        "otm_scenario_library stale foreign-key reference repair complete: %d table(s) rebuilt",
        len(to_repair),
    )


# Old (internal-only, never-released) collection_key VALUE -> new canonical
# value. Distinct from the table-name migration above: the table rename
# preserves every row's data untouched, but the collection_key column's
# *value* on those rows still reads the old internal identifier, which
# would make get_scenario_library()'s new default-key lookup (core/
# otm_scenario_library.py::COLLECTION_KEY) find nothing for an existing,
# already-registered collection.
_OTM_SCENARIO_LIBRARY_OLD_COLLECTION_KEY = "otm_dhl_pilot_28"
_OTM_SCENARIO_LIBRARY_NEW_COLLECTION_KEY = "otm_global_3pl_operations"


async def _migrate_otm_scenario_library_collection_key_value(conn) -> None:
    """One-time, idempotent, transactional data migration of the
    collection_key column's value on every existing
    otm_scenario_library_collections row (REGISTERED and ROLLED_BACK
    alike) from the old internal key to the new canonical one. Preserves
    collection history exactly — same row ids, statuses, timestamps,
    content_hash, and every dependent scenarios/journey_steps/
    project_overlays/project_journey_drafts row (all keyed by
    collection_id, never by collection_key, so they are untouched by this
    update). No-ops if the table doesn't exist yet (fresh install — the
    schema below is created with the new key already) or if no row still
    carries the old value (already migrated)."""
    table_exists = await (await conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='otm_scenario_library_collections'"
    )).fetchone()
    if not table_exists:
        return
    stale = await (await conn.execute(
        "SELECT COUNT(*) FROM otm_scenario_library_collections WHERE collection_key=?",
        (_OTM_SCENARIO_LIBRARY_OLD_COLLECTION_KEY,),
    )).fetchone()
    stale_count = stale[0] if stale else 0
    if not stale_count:
        return

    logger.warning(
        "migrating %d otm_scenario_library_collections row(s) from old collection_key "
        "%r to canonical %r", stale_count,
        _OTM_SCENARIO_LIBRARY_OLD_COLLECTION_KEY, _OTM_SCENARIO_LIBRARY_NEW_COLLECTION_KEY,
    )
    try:
        await conn.execute("BEGIN")
        await conn.execute(
            "UPDATE otm_scenario_library_collections SET collection_key=? WHERE collection_key=?",
            (_OTM_SCENARIO_LIBRARY_NEW_COLLECTION_KEY, _OTM_SCENARIO_LIBRARY_OLD_COLLECTION_KEY),
        )
        await conn.execute("COMMIT")
    except Exception:
        try:
            await conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    logger.warning(
        "otm_scenario_library_collections collection_key migration complete: %d row(s) updated",
        stale_count,
    )


_OTM_SCENARIO_LIBRARY_DEPENDENT_TABLES = (
    "otm_scenario_library_scenarios", "otm_scenario_library_journey_steps",
    "otm_scenario_library_project_overlays", "otm_scenario_library_project_journey_drafts",
    "otm_scenario_library_graph_projections",
)


async def _migrate_kg_entities_scope_column(conn) -> None:
    """Wave 3 Packet 1G, second follow-up review requirement #1 — entities
    get the same explicit tri-state classification edges already have:
    'PROJECT' | 'GOVERNED_GLOBAL' | 'UNCLASSIFIED'. Without this, a blank
    project_id ('' — the value both a genuinely shared reference entity AND
    a producer that simply forgot to pass tenant identity end up with) was
    the only signal available, and the edge-scope fix could only ever ask
    "are both endpoints blank," never "are both endpoints DELIBERATELY
    governed-global." Every pre-existing entity (created before this
    migration, by any path) defaults to 'UNCLASSIFIED' via ADD COLUMN ...
    DEFAULT — never auto-promoted or backfilled to 'GOVERNED_GLOBAL', same
    fail-closed discipline as the edge-provenance migration above. A
    producer that genuinely intends a shared reference entity (MODULE,
    RELEASE — see core/knowledge_graph/graph.py::seed_from_kb_entry and
    core/otm_scenario_library.py's Transportation Management registration)
    must now say so explicitly via add_entity(governed_global=True); the
    entity is reclassified on its next write (add_entity's ON CONFLICT path
    recomputes entity_scope every time, not just on first insert)."""
    async with conn.execute("PRAGMA table_info(kg_entities)") as cur:
        cols = {r[1] for r in await cur.fetchall()}
    if "entity_scope" not in cols:
        await conn.execute(
            "ALTER TABLE kg_entities ADD COLUMN entity_scope TEXT NOT NULL DEFAULT 'UNCLASSIFIED'"
        )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_kg_entity_scope ON kg_entities(entity_scope)"
    )
    await conn.commit()


async def _migrate_impact_regression_suite_lineage_approval_context_hash(conn) -> None:
    """Third follow-up review, requirement #3 (found via the required live
    browser walkthrough, not the isolated-temp-DB automated suite) —
    approval_context_hash was added to impact_regression_suite_lineage's
    CREATE TABLE statement (approve_regression_suite()'s exact-idempotency
    check on name/description/selection), but CREATE TABLE IF NOT EXISTS
    is a no-op against a table that already exists from before that
    column was added — every real, already-deployed database (this
    project's own data/portal.db included) still has the OLD five-hash-
    column shape, so every approval attempt hit a bare `sqlite3.
    OperationalError: table impact_regression_suite_lineage has no column
    named approval_context_hash` (a 500, not a controlled error). Every
    automated test creates its schema fresh via the CREATE TABLE statement
    (which already includes the column), so this gap was invisible to the
    whole suite — exactly the class of bug the third follow-up review's
    item #3 (real browser check) exists to catch. DEFAULT '' matches the
    CREATE TABLE column's own default; a pre-existing lineage row's
    approval_context_hash reads as empty (never a value it wasn't actually
    approved under), which only ever makes the idempotent-replay hash
    comparison in approve_regression_suite() correctly treat it as
    non-matching — never a false idempotent hit."""
    async with conn.execute("PRAGMA table_info(impact_regression_suite_lineage)") as cur:
        cols = {r[1] for r in await cur.fetchall()}
    if "approval_context_hash" not in cols:
        await conn.execute(
            "ALTER TABLE impact_regression_suite_lineage ADD COLUMN approval_context_hash TEXT NOT NULL DEFAULT ''"
        )
        await conn.commit()


async def _migrate_kg_edges_provenance_columns(conn) -> None:
    """Wave 3 Packet 1G follow-up review, requirement #2 — adds two columns
    to kg_edges so an edge's own provenance can be enforced during
    project-scoped traversal, not inferred from its endpoints at query
    time (the endpoint-only 'e.project_id=? OR e.project_id=""' join this
    packet's earlier pass added to _get_neighbors() is necessary but not
    sufficient — two entities that are BOTH legitimately global, e.g. two
    taxonomy nodes, can still be linked by an edge that was actually
    written as an artifact of one specific project's ingestion, and a
    project-id-only join has no way to tell that apart from a genuinely
    governed cross-project relationship).

    edge_scope: 'PROJECT' | 'GOVERNED_GLOBAL' | 'UNCLASSIFIED'.
    edge_project_id: the owning project_id when edge_scope='PROJECT',
        else ''.

    Both default to the fail-closed state (edge_scope='UNCLASSIFIED',
    edge_project_id='') via ADD COLUMN ... DEFAULT — see the call site's
    comment for why pre-existing edges are never backfilled/guessed."""
    # Plain tuples here (no row_factory guaranteed on this bootstrap
    # connection) — index [1] is PRAGMA table_info's `name` column
    # (cid, name, type, notnull, dflt_value, pk), matching this file's
    # other bootstrap-connection PRAGMA reads (see line ~1629's comment).
    async with conn.execute("PRAGMA table_info(kg_edges)") as cur:
        cols = {r[1] for r in await cur.fetchall()}
    if "edge_scope" not in cols:
        await conn.execute(
            "ALTER TABLE kg_edges ADD COLUMN edge_scope TEXT NOT NULL DEFAULT 'UNCLASSIFIED'"
        )
    if "edge_project_id" not in cols:
        await conn.execute(
            "ALTER TABLE kg_edges ADD COLUMN edge_project_id TEXT NOT NULL DEFAULT ''"
        )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_kg_edge_scope ON kg_edges(edge_scope, edge_project_id)"
    )
    await conn.commit()


# Wave 3 Packet 1G, second follow-up review requirement #2 — module-level,
# in-process readiness flag for the ACTIVE-uniqueness invariant. Defaults
# False (fail closed): a process that hasn't run init_db() yet, or whose
# migration explicitly could not establish the guarantee, must never be
# treated as ready. Set True ONLY by _migrate_executable_test_definitions_
# active_unique_index() on genuine success. Checked by
# regression_suite_invariant_ready() — the gate app.py's regression-suite
# preview/approve routes call before doing any work, per the review's
# explicit instruction: "Do not allow regression-suite approval while this
# invariant is unavailable."
_REGRESSION_SUITE_ACTIVE_UNIQUE_INDEX_READY = False


def regression_suite_invariant_ready() -> bool:
    """True only if idx_etd_project_tc_active was confirmed created this
    startup (or is confirmed to already exist) — see the module-level flag's
    docstring. A caller about to preview/approve a regression suite must
    check this and fail closed (503, not a silent proceed) when False."""
    return _REGRESSION_SUITE_ACTIVE_UNIQUE_INDEX_READY


async def _migrate_executable_test_definitions_active_unique_index(conn) -> None:
    """Wave 3 Packet 1G follow-up review, requirement #1 — creates a
    partial UNIQUE INDEX enforcing at most one ACTIVE
    executable_test_definitions row per (project_id, tc_entity_id).
    create_executable_test_definition() already tries to maintain this
    invariant procedurally (flip the prior row to SUPERSEDED, then insert
    the new ACTIVE one), but that is two separate statements, not a
    schema-enforced guarantee — a crash or a race between two concurrent
    approvals for the same test case could leave two ACTIVE rows behind
    with nothing to catch it. This index is what makes
    create_regression_suite_with_lineage()'s "the ACTIVE definition for
    this test case" a well-defined, singular concept in the first place.

    Fails closed on pre-existing duplicates: if the database already has
    any (project_id, tc_entity_id) pair with more than one ACTIVE row
    (real, if unlikely, given the above), this does NOT arbitrarily pick a
    winner and supersede the rest — that would silently invalidate a
    definition some suite or execution record already depends on. It logs
    every affected pair at CRITICAL and skips creating the index, leaving
    the database exactly as it was (no new guarantee, but no data
    mutation and no startup crash) until an operator resolves the
    duplicates manually through the normal approval path and restarts.

    Second follow-up review requirement #2 — startup itself is never
    aborted here (a duplicate-data condition affecting one narrow feature
    is not judged severe enough to take down the entire portal), but
    proceeding silently WAS fail-open: nothing downstream distinguished
    'the invariant holds' from 'the invariant could not be established.'
    This function now sets the module-level `_REGRESSION_SUITE_ACTIVE_
    UNIQUE_INDEX_READY` flag — True only on confirmed success, False (the
    default) on every failure path — and app.py's regression-suite
    preview/approve routes check `regression_suite_invariant_ready()`
    before doing any work, returning 503 with a clear remediation message
    instead of silently proceeding without the guarantee."""
    global _REGRESSION_SUITE_ACTIVE_UNIQUE_INDEX_READY
    # Plain tuples here — same reason as the entity/edge-provenance
    # migrations above: this bootstrap connection has no row_factory
    # guaranteed. (Real-world note: with no duplicates, `dupes` is empty
    # and the dict-style access below never ran — that's exactly why this
    # was never caught until a test exercised the actual-duplicate path.)
    async with conn.execute("""
        SELECT project_id, tc_entity_id, COUNT(*) AS c
        FROM executable_test_definitions
        WHERE status='ACTIVE'
        GROUP BY project_id, tc_entity_id
        HAVING COUNT(*) > 1
    """) as cur:
        dupes = await cur.fetchall()
    if dupes:
        pairs = [(d[0], d[1]) for d in dupes]
        logger.critical(
            "executable_test_definitions has %d (project_id, tc_entity_id) pair(s) with more than "
            "one ACTIVE row — the Packet 1G partial UNIQUE INDEX (idx_etd_project_tc_active) was NOT "
            "created this startup. This migration deliberately does not auto-repair duplicates "
            "(arbitrarily picking a winner could silently invalidate a definition an existing suite "
            "or execution record depends on). Resolve manually — supersede every duplicate but one via "
            "the normal create_executable_test_definition() approval path — then restart. Regression-"
            "suite preview/approval is DISABLED (503) until this is resolved. Affected "
            "(project_id, tc_entity_id) pairs (up to 20 shown): %s",
            len(dupes), pairs[:20],
        )
        _REGRESSION_SUITE_ACTIVE_UNIQUE_INDEX_READY = False
        return
    try:
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_etd_project_tc_active "
            "ON executable_test_definitions(project_id, tc_entity_id) WHERE status='ACTIVE'"
        )
        await conn.commit()
        _REGRESSION_SUITE_ACTIVE_UNIQUE_INDEX_READY = True
    except Exception as e:
        logger.critical(
            "Failed to create idx_etd_project_tc_active: %s. Regression-suite preview/approval is "
            "DISABLED (503) until this is resolved.", e,
        )
        _REGRESSION_SUITE_ACTIVE_UNIQUE_INDEX_READY = False


async def _migrate_otm_scenario_library_collections_schema(conn) -> None:
    """One-time, idempotent structural migration for environments that still
    have the ORIGINAL Wave 3 Packet 1C draft's otm_scenario_library_collections
    table-level UNIQUE(collection_key, content_hash) constraint.
    `CREATE TABLE IF NOT EXISTS` does not retroactively remove a constraint
    from a table that already exists, and SQLite has no `ALTER TABLE ...
    DROP CONSTRAINT` — the only way to remove a table-level constraint is
    the classic rebuild-and-swap: create a corrected table, copy every row
    (with its original `id` preserved, since dependent tables'
    `collection_id` values reference that id and must keep resolving),
    then drop the old table and rename the new one into place. No-ops
    immediately if the table doesn't exist yet (fresh install) or already
    lacks the old constraint (already migrated).

    **Data-loss defect found and fixed in an earlier version of this
    function** (recorded in ADR-080): this connection has
    `PRAGMA foreign_keys=ON` (set at the very top of init_db()'s own
    executescript). With FK enforcement on, `DROP TABLE
    otm_scenario_library_collections` performs an implicit cascading DELETE of every
    row first — and because `otm_scenario_library_scenarios`/`journey_steps`/
    `project_overlays`/`project_journey_drafts` all declare
    `ON DELETE CASCADE` against `otm_scenario_library_collections(id)`, that silently
    wiped every one of THEIR rows too, for every collection, not just the
    one being migrated. This was observed destroying live registered
    content during verification, not caught by tests, because the test
    harness's connection never had FK enforcement on and so never
    exercised the cascade path. Fixed by: (a) toggling
    `PRAGMA foreign_keys=OFF` around the DROP/RENAME — a `try/finally`
    always restores it to whatever it was BEFORE this function touched it,
    even if any step raises; (b) wrapping DROP+RENAME+index-creation in an
    explicit transaction that is only COMMITted after full post-swap
    validation passes — any failure ROLLBACKs, restoring the original
    table exactly (the "old schema recoverable if the swap cannot
    complete" requirement) rather than leaving a partially-migrated
    database; (c) real, not merely logged, post-swap verification: exact
    row counts for the parent table AND all four dependent tables (not just
    one), confirmation that every dependent row's `collection_id` still
    resolves to a real parent id, and `PRAGMA foreign_key_check` — any
    mismatch or violation raises RuntimeError rather than continuing."""
    exists_row = await (await conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='otm_scenario_library_collections'"
    )).fetchone()
    if not exists_row:
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_oslc_key_active "
            "ON otm_scenario_library_collections(collection_key) WHERE status='REGISTERED'"
        )
        await conn.commit()
        return

    has_old_constraint = False
    idx_rows = await (await conn.execute("PRAGMA index_list('otm_scenario_library_collections')")).fetchall()
    for idx in idx_rows:
        # Plain tuples here (no row_factory guaranteed): (seq, name, unique, origin, partial)
        idx_name, is_unique, origin = idx[1], idx[2], idx[3]
        if not is_unique or origin != "u" or not idx_name.startswith("sqlite_autoindex_otm_scenario_library_collections_"):
            continue
        info_rows = await (await conn.execute(f"PRAGMA index_info('{idx_name}')")).fetchall()
        cols = {r[2] for r in info_rows}  # column name is index 2
        if cols == {"collection_key", "content_hash"}:
            has_old_constraint = True
            break

    if not has_old_constraint:
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_oslc_key_active "
            "ON otm_scenario_library_collections(collection_key) WHERE status='REGISTERED'"
        )
        await conn.commit()
        return

    logger.warning(
        "otm_scenario_library_collections has the old Packet 1C draft's composite "
        "UNIQUE(collection_key, content_hash) constraint — running one-time "
        "structural migration to remove it"
    )

    # Self-contained: ensure rolled_back_by/rolled_back_at exist on the
    # SOURCE table before copying from it, rather than depending on the
    # caller having already run the ADD COLUMN block above in the same
    # invocation — an old-enough draft schema predates both changes
    # together, and this function should migrate correctly on its own no
    # matter what already ran before it.
    for _col_alter in (
        "ALTER TABLE otm_scenario_library_collections ADD COLUMN rolled_back_by INTEGER",
        "ALTER TABLE otm_scenario_library_collections ADD COLUMN rolled_back_at REAL",
    ):
        await _schema_step(conn, _col_alter)

    # ── Capture "before" state: exact counts + which collection_ids each
    # dependent table actually references — BEFORE touching the parent
    # table at all. ──────────────────────────────────────────────────────
    before_counts = {}
    row = await (await conn.execute("SELECT COUNT(*) FROM otm_scenario_library_collections")).fetchone()
    before_counts["otm_scenario_library_collections"] = row[0]
    before_dependent_ids = {}
    for table in _OTM_SCENARIO_LIBRARY_DEPENDENT_TABLES:
        row = await (await conn.execute(f"SELECT COUNT(*) FROM {table}")).fetchone()
        before_counts[table] = row[0]
        id_rows = await (await conn.execute(f"SELECT DISTINCT collection_id FROM {table}")).fetchall()
        before_dependent_ids[table] = {r[0] for r in id_rows}

    await conn.execute("DROP TABLE IF EXISTS otm_scenario_library_collections__migrated")
    await conn.execute("""
        CREATE TABLE otm_scenario_library_collections__migrated (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            collection_key  TEXT    NOT NULL,
            content_hash    TEXT    NOT NULL,
            status          TEXT    NOT NULL DEFAULT 'REGISTERED',
            registered_by   INTEGER NOT NULL,
            registered_at   REAL    NOT NULL,
            rolled_back_by  INTEGER,
            rolled_back_at  REAL
        )
    """)
    await conn.execute("""
        INSERT INTO otm_scenario_library_collections__migrated
            (id, collection_key, content_hash, status, registered_by, registered_at,
             rolled_back_by, rolled_back_at)
        SELECT id, collection_key, content_hash, status, registered_by, registered_at,
               rolled_back_by, rolled_back_at
        FROM otm_scenario_library_collections
    """)

    copy_row = await (await conn.execute("SELECT COUNT(*) FROM otm_scenario_library_collections__migrated")).fetchone()
    if copy_row[0] != before_counts["otm_scenario_library_collections"]:
        await conn.execute("DROP TABLE otm_scenario_library_collections__migrated")
        await conn.commit()
        raise RuntimeError(
            f"otm_scenario_library_collections migration row-count mismatch during copy: "
            f"{before_counts['otm_scenario_library_collections']} row(s) before, {copy_row[0]} row(s) after copy — "
            f"aborting before touching the live table; old table left completely untouched."
        )

    original_fk_row = await (await conn.execute("PRAGMA foreign_keys")).fetchone()
    original_fk = original_fk_row[0] if original_fk_row else 0

    try:
        # PRAGMA foreign_keys can only be changed outside a pending
        # transaction — commit first (this only commits the harmless
        # __migrated copy above; the live otm_scenario_library_collections table is
        # still completely untouched at this point).
        await conn.commit()
        await conn.execute("PRAGMA foreign_keys=OFF")
        await conn.execute("BEGIN")
        await conn.execute("DROP TABLE otm_scenario_library_collections")
        await conn.execute("ALTER TABLE otm_scenario_library_collections__migrated RENAME TO otm_scenario_library_collections")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_oslc_key ON otm_scenario_library_collections(collection_key)")
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_oslc_key_active "
            "ON otm_scenario_library_collections(collection_key) WHERE status='REGISTERED'"
        )

        # ── Real post-swap verification, still inside the open (uncommitted)
        # transaction — any failure below raises, which is caught further
        # down and turned into a ROLLBACK, restoring the original table
        # exactly rather than leaving a partially-migrated database. ──────
        after_counts = {}
        row = await (await conn.execute("SELECT COUNT(*) FROM otm_scenario_library_collections")).fetchone()
        after_counts["otm_scenario_library_collections"] = row[0]
        for table in _OTM_SCENARIO_LIBRARY_DEPENDENT_TABLES:
            row = await (await conn.execute(f"SELECT COUNT(*) FROM {table}")).fetchone()
            after_counts[table] = row[0]

        mismatches = {t: (before_counts[t], after_counts[t]) for t in before_counts if before_counts[t] != after_counts[t]}
        if mismatches:
            raise RuntimeError(
                f"otm_scenario_library_collections migration row-count mismatch after swap "
                f"(table: (before, after)): {mismatches} — rolling back, old schema will be restored."
            )

        new_collection_ids = {
            r[0] for r in await (await conn.execute("SELECT id FROM otm_scenario_library_collections")).fetchall()
        }
        for table, ids_before in before_dependent_ids.items():
            orphaned = ids_before - new_collection_ids
            if orphaned:
                raise RuntimeError(
                    f"otm_scenario_library_collections migration broke {table}'s collection_id references: "
                    f"{sorted(orphaned)} no longer resolve to a parent collection — "
                    f"rolling back, old schema will be restored."
                )

        # Row counts matching and every pre-migration id still resolving is
        # NOT sufficient on its own: a dependent row could have been
        # silently re-pointed from one VALID collection_id to another
        # VALID one (row count unchanged, no orphan, no FK violation) and
        # neither check above would catch it. Require the post-migration
        # distinct collection_id set for each dependent table to be
        # EXACTLY equal to what was captured before migration started.
        for table, ids_before in before_dependent_ids.items():
            id_rows_after = await (await conn.execute(f"SELECT DISTINCT collection_id FROM {table}")).fetchall()
            ids_after = {r[0] for r in id_rows_after}
            if ids_after != ids_before:
                raise RuntimeError(
                    f"otm_scenario_library_collections migration changed {table}'s referenced collection_id set: "
                    f"before={sorted(ids_before)} after={sorted(ids_after)} — "
                    f"rolling back, old schema will be restored."
                )

        fk_violations = await (await conn.execute("PRAGMA foreign_key_check")).fetchall()
        if fk_violations:
            raise RuntimeError(
                f"otm_scenario_library_collections migration produced {len(fk_violations)} foreign-key "
                f"violation(s): {fk_violations} — rolling back, old schema will be restored."
            )

        await conn.execute("COMMIT")
    except Exception:
        try:
            await conn.execute("ROLLBACK")
        except Exception:
            pass
        try:
            await conn.execute("DROP TABLE IF EXISTS otm_scenario_library_collections__migrated")
            await conn.commit()
        except Exception:
            pass
        raise
    finally:
        # Restored unconditionally — success or failure — and only after
        # any COMMIT/ROLLBACK above, since the pragma cannot change inside
        # a pending transaction.
        try:
            await conn.execute(f"PRAGMA foreign_keys={'ON' if original_fk else 'OFF'}")
        except Exception:
            pass

    logger.warning(
        "otm_scenario_library_collections migration complete and verified: %d collection row(s), "
        "%s dependent-table row(s) all preserved exactly (counts matched, every "
        "collection_id resolves, zero foreign_key_check violations)",
        after_counts["otm_scenario_library_collections"],
        {t: after_counts[t] for t in _OTM_SCENARIO_LIBRARY_DEPENDENT_TABLES},
    )


# ── Organization operations ───────────────────────────────────────────────────

async def ensure_organization(name: str) -> int:
    """Idempotent lookup-or-insert of an org by name. Returns its id. Used by
    seeding (core/seed_accounts.py) to resolve a stable org_id per boot."""
    name = name.strip()
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        # Insert-if-absent then read: the old SELECT-then-INSERT let two processes starting
        # together (several workers seeding accounts at boot) both miss the row and the
        # loser crashed on organizations.name's UNIQUE constraint.
        await conn.execute(
            "INSERT INTO organizations (name, created_at) VALUES (?,?) ON CONFLICT(name) DO NOTHING",
            (name, time.time()),
        )
        await conn.commit()
        async with conn.execute("SELECT id FROM organizations WHERE name=?", (name,)) as cur:
            row = await cur.fetchone()
        return row["id"]


# ── User operations ───────────────────────────────────────────────────────────

async def create_user(email: str, username: str, hashed_pw: str,
                       client_name: str = "", allowed_features: str = "") -> dict:
    now = time.time()
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "INSERT INTO users (email, username, hashed_pw, created_at, client_name, allowed_features) "
            "VALUES (?,?,?,?,?,?)",
            (email.lower().strip(), username.strip(), hashed_pw, now,
             client_name.strip(), allowed_features.strip())
        )
        await conn.commit()
        user_id = cur.lastrowid
    return {"id": user_id, "email": email, "username": username,
            "client_name": client_name, "allowed_features": allowed_features}


async def create_user_with_role(email: str, username: str, hashed_pw: str, role: str,
                                 allowed_features: str = "", theme_variant: str = "",
                                 org_id: Optional[int] = None, update_password: bool = True) -> dict:
    """Internal-only account provisioning — deliberately a separate function
    from create_user() rather than an optional `role` param there, so the
    public /auth/register path (which calls create_user()) has no code path
    that can ever set a role, even in theory. Used only by
    scripts/seed_users.py. Upserts on email: re-running the seed script is
    always safe and idempotent.

    ``update_password=False`` keeps an existing account's password hash
    untouched (the hash is used only when the account is created). Startup
    seeding passes False unless an explicit ``*_PASSWORD`` variable asks for
    a rotation, so a restart can never revert a changed password (VAPT-001)."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        existing = await conn.execute("SELECT id FROM users WHERE email=?", (email.lower().strip(),))
        row = await existing.fetchone()
        if row and not update_password:
            await conn.execute(
                "UPDATE users SET username=?, role=?, allowed_features=?, theme_variant=?, org_id=? WHERE id=?",
                (username.strip(), role, allowed_features.strip(), theme_variant.strip(), org_id, row["id"]),
            )
            await conn.commit()
            user_id = row["id"]
        elif row:
            await conn.execute(
                "UPDATE users SET username=?, hashed_pw=?, role=?, allowed_features=?, theme_variant=?, org_id=? WHERE id=?",
                (username.strip(), hashed_pw, role, allowed_features.strip(), theme_variant.strip(), org_id, row["id"]),
            )
            await conn.commit()
            user_id = row["id"]
        else:
            cur = await conn.execute(
                "INSERT INTO users (email, username, hashed_pw, role, created_at, client_name, allowed_features, theme_variant, org_id) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (email.lower().strip(), username.strip(), hashed_pw, role, now, "", allowed_features.strip(), theme_variant.strip(), org_id),
            )
            await conn.commit()
            user_id = cur.lastrowid
    return {"id": user_id, "email": email.lower().strip(), "username": username, "role": role,
            "allowed_features": allowed_features, "theme_variant": theme_variant, "org_id": org_id}


async def get_user_by_email(email: str) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT id, email, username, hashed_pw, role, created_at, last_login, "
            "client_name, allowed_features, theme_variant, org_id FROM users WHERE email=?",
            (email.lower().strip(),)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def get_user_by_id(user_id: int) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT id, email, username, role, created_at, last_login, "
            "client_name, allowed_features, theme_variant, org_id FROM users WHERE id=?",
            (user_id,)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def get_user_password_hash(user_id: int) -> Optional[str]:
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        async with conn.execute("SELECT hashed_pw FROM users WHERE id=?", (user_id,)) as cur:
            row = await cur.fetchone()
            return row[0] if row else None


async def update_user_password(user_id: int, hashed_pw: str) -> None:
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute("UPDATE users SET hashed_pw=? WHERE id=?", (hashed_pw, user_id))
        await conn.commit()


async def update_last_login(user_id: int) -> None:
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute("UPDATE users SET last_login=? WHERE id=?", (time.time(), user_id))
        await conn.commit()


# ── Platform API key operations (admin-managed, not per-user) ──────────────────
# LLM provider keys are a platform-wide setting a super_admin configures once
# (see /api/admin/platform-keys in app.py), never a value a regular user stores.

async def upsert_platform_api_key(provider: str, raw_key: str, updated_by: int) -> None:
    if not raw_key or not raw_key.strip():
        return
    enc = encrypt_api_key(raw_key.strip())
    now = time.time()
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute("""
            INSERT INTO platform_api_keys (provider, encrypted_key, updated_at, updated_by)
            VALUES (?,?,?,?)
            ON CONFLICT(provider) DO UPDATE SET
                encrypted_key = excluded.encrypted_key,
                updated_at    = excluded.updated_at,
                updated_by    = excluded.updated_by
        """, (provider, enc, now, updated_by))
        await conn.commit()


async def delete_platform_api_key(provider: str) -> None:
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute("DELETE FROM platform_api_keys WHERE provider=?", (provider,))
        await conn.commit()


async def get_platform_api_keys() -> dict:
    """Returns {provider: decrypted_key} for every admin-configured provider."""
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT provider, encrypted_key FROM platform_api_keys"
        ) as cur:
            rows = await cur.fetchall()
    result = {}
    for row in rows:
        result[row["provider"]] = decrypt_api_key(row["encrypted_key"])
    return result


async def list_platform_api_key_status() -> dict:
    """Returns {provider: {"configured": bool, "updated_at": float|None}} — no secret material."""
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT provider, updated_at FROM platform_api_keys"
        ) as cur:
            rows = await cur.fetchall()
    return {row["provider"]: {"configured": True, "updated_at": row["updated_at"]} for row in rows}


# ── Job history operations ────────────────────────────────────────────────────

async def upsert_job(job, user_id: int) -> None:
    """Persist a job to history. Accepts the in-memory Job dataclass."""
    try:
        params = dict(getattr(job, "params", {}) or {})
        params.pop("api_key", None)  # never store the raw API key
        stats = dict(getattr(job, "stats", {}) or {})

        async with _repo.connection(DatabaseDomain.JOBS) as conn:
            await conn.execute("""
                INSERT INTO job_history
                    (job_id, user_id, job_type, status, progress, message, error,
                     created_at, completed_at, params_json, stats_json,
                     output_excel_path, output_json_path, output_word_path, output_pdf_path,
                     project_id)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status            = excluded.status,
                    progress          = excluded.progress,
                    message           = excluded.message,
                    error             = excluded.error,
                    completed_at      = excluded.completed_at,
                    stats_json        = excluded.stats_json,
                    output_excel_path = excluded.output_excel_path,
                    output_json_path  = excluded.output_json_path,
                    output_word_path  = excluded.output_word_path,
                    output_pdf_path   = excluded.output_pdf_path,
                    project_id        = excluded.project_id
            """, (
                job.job_id,
                user_id,
                getattr(job, "job_type", "unknown").value if hasattr(getattr(job, "job_type", None), "value") else str(getattr(job, "job_type", "")),
                getattr(job, "status", "unknown").value if hasattr(getattr(job, "status", None), "value") else str(getattr(job, "status", "")),
                getattr(job, "progress", 0),
                getattr(job, "message", ""),
                getattr(job, "error", None),
                getattr(job, "created_at", time.time()),
                time.time(),
                json.dumps(params, default=str),
                json.dumps(stats, default=str),
                getattr(job, "output_excel_path", None),
                getattr(job, "output_json_path", None),
                getattr(job, "output_word_path", None),
                getattr(job, "output_pdf_path", None),
                getattr(job, "project_id", None),
            ))
            await conn.commit()
    except Exception as e:
        logger.warning("upsert_job failed for %s: %s", getattr(job, "job_id", "?"), e)
        return

    # Wave 1 Packet 1.5 (ADR-056): best-effort removal of the durable job
    # envelope (core/job_queue.py) once a job reaches a terminal state.
    # Gated on status — some routes call upsert_job twice (once at creation
    # with status=queued, once at completion), and the envelope must survive
    # until the real terminal write, or a process kill between those two
    # calls would wrongly look "already accounted for" to the startup
    # orphan-recovery scan.
    status_str = (
        job.status.value if hasattr(getattr(job, "status", None), "value") else str(getattr(job, "status", ""))
    )
    if status_str in ("complete", "failed"):
        try:
            from core.job_queue import mark_job_done
            await mark_job_done(job.job_id)
        except Exception as e:
            logger.warning("upsert_job: mark_job_done failed for %s: %s", job.job_id, e)


async def insert_orphaned_job_history(job_id: str, user_id: int, job_type: str,
                                        params: dict, error_message: str) -> None:
    """Wave 1 Packet 1.5 (ADR-056): backfill a job_history row for a job that
    was killed mid-execution (process died before any upsert_job() call ever
    ran for it) — called only from app.py's startup orphan-recovery pass,
    using the durable envelope's payload_json (core/job_queue.py) as the
    only source of truth for what this job even was. Without this, such a
    job has zero rows anywhere and silently vanishes from /history.

    ADR-091: a row that already exists in a non-terminal state (routes such
    as /scenario/generate upsert a 'queued' row at creation) is upgraded to
    'failed'; before, ON CONFLICT DO NOTHING left it 'queued' in /history
    forever. A real terminal row ('complete'/'failed') is never overwritten."""
    try:
        now = time.time()
        async with _repo.connection(DatabaseDomain.JOBS) as conn:
            await conn.execute("""
                INSERT INTO job_history
                    (job_id, user_id, job_type, status, progress, message, error,
                     created_at, completed_at, params_json, stats_json)
                VALUES (?,?,?,'failed',0,?,?,?,?,?,'{}')
                ON CONFLICT(job_id) DO UPDATE SET
                    status       = 'failed',
                    message      = excluded.message,
                    error        = excluded.error,
                    completed_at = excluded.completed_at
                WHERE job_history.status NOT IN ('complete', 'failed')
            """, (
                job_id, user_id, job_type, error_message, error_message,
                now, now, json.dumps(params, default=str),
            ))
            await conn.commit()
    except Exception as e:
        logger.warning("insert_orphaned_job_history failed for %s: %s", job_id, e)


# ADR-091: params_json key marking a job whose durable PostgreSQL envelope
# could not be written (app.py::_track_job). upsert_job() never updates
# params_json, so the marker survives every later status update.
ENVELOPE_FALLBACK_MARKER = "_durable_envelope_fallback"


async def insert_job_history_recovery_marker(job, user_id: int) -> bool:
    """ADR-091: SQLite fallback for a job whose durable envelope write failed.
    Inserts a non-terminal job_history row tagged with ENVELOPE_FALLBACK_MARKER
    so fail_marked_orphaned_job_history() can mark it 'failed' at the next
    startup if the process dies mid-job. Leaves any existing row alone.
    Returns True once the row is committed (or already existed)."""
    try:
        params = dict(getattr(job, "params", {}) or {})
        params.pop("api_key", None)
        params[ENVELOPE_FALLBACK_MARKER] = True
        job_type = job.job_type.value if hasattr(job.job_type, "value") else str(job.job_type)
        status = job.status.value if hasattr(job.status, "value") else str(job.status)
        async with _repo.connection(DatabaseDomain.JOBS) as conn:
            await conn.execute("""
                INSERT INTO job_history
                    (job_id, user_id, job_type, status, progress, message, error,
                     created_at, completed_at, params_json, stats_json, project_id)
                VALUES (?,?,?,?,0,'',NULL,?,NULL,?,'{}',?)
                ON CONFLICT(job_id) DO NOTHING
            """, (job.job_id, user_id, job_type, status, getattr(job, "created_at", time.time()),
                  json.dumps(params, default=str), getattr(job, "project_id", None)))
            await conn.commit()
        return True
    except Exception as e:
        logger.error("insert_job_history_recovery_marker failed for %s: %s", getattr(job, "job_id", "?"), e)
        return False


async def fail_marked_orphaned_job_history(error_message: str) -> List[str]:
    """ADR-091: startup-only. Marks 'failed' every still-non-terminal
    job_history row carrying ENVELOPE_FALLBACK_MARKER. At startup nothing can
    be running yet, so each one was killed with its previous process. Rows
    without the marker are never touched. Returns the job_ids it failed."""
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        async with conn.execute(
            "SELECT job_id FROM job_history WHERE status NOT IN ('complete', 'failed') "
            "AND json_extract(params_json, '$." + ENVELOPE_FALLBACK_MARKER + "') = 1"
        ) as cur:
            ids = [r[0] for r in await cur.fetchall()]
        now = time.time()
        for jid in ids:
            await conn.execute(
                "UPDATE job_history SET status='failed', message=?, error=?, completed_at=? "
                "WHERE job_id=? AND status NOT IN ('complete', 'failed')",
                (error_message, error_message, now, jid),
            )
        await conn.commit()
    return ids


async def fail_unmarked_orphaned_job_history(error_message: str) -> List[str]:
    """OPS-006: catch-all startup reconciliation.

    fail_marked_orphaned_job_history() above only ever catches a job whose
    row carries ENVELOPE_FALLBACK_MARKER — set at job-start time by
    insert_job_history_recovery_marker(), which itself only exists since
    ADR-091. Any job_history row left 'queued'/'running' by a process that
    died BEFORE ADR-091 shipped (or by any other path that upserts a
    non-terminal row without going through _track_job — e.g. a bug, or code
    added later that forgets to) carries no marker and was never reclaimed by
    either that function or the durable-envelope path: it sits there forever.
    That gap is exactly how `job_history` row `e56c5a42…` stayed 'queued'
    since 2026-07-02 (about 3,064 hours observed) — it predates ADR-091.

    Since JOB_STORE is an in-memory dict wiped on every process start, EVERY
    job_history row still non-terminal at startup (this runs before any job
    can be created this process) is categorically orphaned, marker or not —
    there is no other process it could still belong to. This widens the
    startup sweep to all of them, not just marked ones. Returns the job_ids
    it failed."""
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        async with conn.execute(
            "SELECT job_id FROM job_history WHERE status NOT IN ('complete', 'failed')"
        ) as cur:
            ids = [r[0] for r in await cur.fetchall()]
        now = time.time()
        for jid in ids:
            await conn.execute(
                "UPDATE job_history SET status='failed', message=?, error=?, completed_at=? "
                "WHERE job_id=? AND status NOT IN ('complete', 'failed')",
                (error_message, error_message, now, jid),
            )
        await conn.commit()
    return ids


async def get_job_by_id(job_id: str, *, scope=None) -> Optional[dict]:
    """Look up a single persisted job by ID — the durable counterpart to the
    in-memory JOB_STORE (app.py). Needed because JOB_STORE is wiped on every
    server restart, but a completed job's output paths are already durably
    stored here via upsert_job() and the actual files still exist on disk;
    without this, /download/{job_id} 404s on any job older than the current
    process even though nothing about the job or file actually changed.

    With ``scope`` (SEC-040), only a job of the scope's verified project is
    returned; a job of another project, or with no project, reads as None."""
    sql = """
            SELECT job_id, user_id, job_type, status, output_excel_path,
                   output_json_path, output_word_path, output_pdf_path,
                   params_json, stats_json, project_id
            FROM job_history WHERE job_id = ?"""
    params: tuple = (job_id,)
    if scope is not None:
        sql += " AND project_id = ?"
        params = (job_id, _scope_pid(scope, operation="get_job_by_id"))
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(sql, params) as cur:
            row = await cur.fetchone()
    return dict(row) if row else None


async def _user_labels_by_id(user_ids) -> dict:
    """{user_id: (email, username)} for the given ids, read through the IDENTITY
    domain. Ids that no longer resolve are simply absent. Chunked so the IN list
    stays far below SQLite's bound-variable limit."""
    ids = sorted({int(i) for i in user_ids if i is not None})
    labels: dict = {}
    if not ids:
        return labels
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            placeholders = ",".join("?" for _ in chunk)
            async with conn.execute(
                f"SELECT id, email, username FROM users WHERE id IN ({placeholders})", tuple(chunk)
            ) as cur:
                for row in await cur.fetchall():
                    labels[row["id"]] = (row["email"], row["username"])
    return labels


async def get_all_activity(limit: int = 200, job_type: str = "") -> list:
    """Return job history across ALL users — for agent/admin use."""
    import os as _os
    type_filter = "WHERE jh.job_type = ?" if job_type else ""
    params = (job_type, limit) if job_type else (limit,)
    # users live in the IDENTITY domain (PostgreSQL once DATABASE_BACKEND_IDENTITY=postgres),
    # job_history in JOBS (SQLite) — a SQL JOIN across them would read the stale local
    # users copy and silently drop every job whose user exists only in PostgreSQL.
    # Resolve the user labels through the IDENTITY domain instead.
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(f"""
            SELECT jh.job_id, jh.user_id, jh.job_type, jh.status, jh.progress, jh.message, jh.error,
                   jh.created_at, jh.completed_at, jh.params_json, jh.stats_json,
                   jh.output_excel_path, jh.output_json_path, jh.output_word_path, jh.output_pdf_path,
                   jh.project_id
            FROM job_history jh
            {type_filter}
            ORDER BY jh.created_at DESC
            LIMIT ?
        """, params) as cur:
            rows = await cur.fetchall()
    user_labels = await _user_labels_by_id({r["user_id"] for r in rows})
    result = []
    for r in rows:
        user_email, user_name = user_labels.get(r["user_id"], (None, None))
        params_d = json.loads(r["params_json"] or "{}")
        stats_d  = json.loads(r["stats_json"]  or "{}")
        completed_at = r["completed_at"] or time.time()
        elapsed = round(completed_at - r["created_at"], 1)
        result.append({
            "job_id":          r["job_id"],
            "job_type":        r["job_type"],
            "status":          r["status"],
            "progress":        r["progress"],
            "message":         r["message"],
            "error":           r["error"],
            "created_at":      r["created_at"],
            "completed_at":    r["completed_at"],
            "elapsed_seconds": elapsed,
            "stats":           stats_d,
            "params":          params_d,
            "user_email":      user_email,
            "user_name":       user_name,
            "project_id":      r["project_id"],
            "has_excel": bool(r["output_excel_path"] and _os.path.exists(r["output_excel_path"])),
            "has_json":  bool(r["output_json_path"]  and _os.path.exists(r["output_json_path"])),
            "has_word":  bool(r["output_word_path"]  and _os.path.exists(r["output_word_path"])),
            "has_pdf":   bool(r["output_pdf_path"]    and _os.path.exists(r["output_pdf_path"])),
        })
    return result


# ── KB Test Case Index (per-TC FTS) ───────────────────────────────────────────
import sqlite3 as _sqlite3

def _kb_sync_conn():
    conn = _repo.connection_sync(DatabaseDomain.KNOWLEDGE)
    conn.row_factory = _sqlite3.Row
    return conn


def record_telemetry_event_sync(event_type: str, provider: str = "", model: str = "",
                                 input_tokens: int = 0, output_tokens: int = 0,
                                 cost_usd: float = 0.0, duration_ms: int = 0,
                                 job_type: str = "", project_id: str = "", user_id: int = 0,
                                 module: str = "", quality_score: float = None,
                                 error: str = None) -> None:
    """
    Phase 0 (API Token Usage audit) — the telemetry_events table has existed
    since before this change with input_tokens/output_tokens columns, but
    nothing in the codebase ever inserted a real row into it (confirmed
    during the audit: 1 synthetic test row, all-zero token fields). This is
    the first real writer, called from core.cost_tracker.record_llm_call
    after every LLM call that successfully reports usage.
    """
    import time as _time
    conn = _kb_sync_conn()
    try:
        conn.execute("""
            INSERT INTO telemetry_events
            (event_type, job_type, project_id, user_id, module, provider, model,
             duration_ms, input_tokens, output_tokens, cost_usd, quality_score, error, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (event_type, job_type, project_id, user_id, module, provider, model,
              duration_ms, input_tokens, output_tokens, cost_usd, quality_score, error, _time.time()))
        conn.commit()
    finally:
        conn.close()


def init_kb_index() -> None:
    """Create kb_tc_index table. Synchronous — called via asyncio.to_thread from init_db."""
    conn = _kb_sync_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS kb_tc_index (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            kb_entry_id     TEXT    NOT NULL,
            module          TEXT    NOT NULL DEFAULT '',
            release         TEXT    NOT NULL DEFAULT '',
            process_name    TEXT    NOT NULL DEFAULT '',
            tc_name         TEXT    NOT NULL DEFAULT '',
            tc_type         TEXT    NOT NULL DEFAULT '',
            priority        TEXT    NOT NULL DEFAULT '',
            preconditions   TEXT    NOT NULL DEFAULT '',
            steps_text      TEXT    NOT NULL DEFAULT '',
            expected_result TEXT    NOT NULL DEFAULT '',
            test_data_raw   TEXT    NOT NULL DEFAULT '',
            source_filename TEXT    NOT NULL DEFAULT '',
            search_blob     TEXT    NOT NULL DEFAULT '',
            created_at      REAL    NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_kbidx_module ON kb_tc_index(module);
        CREATE INDEX IF NOT EXISTS idx_kbidx_entry  ON kb_tc_index(kb_entry_id);
        -- get_full_tc_by_name_sync() looks a hit up by tc_name once per semantic result
        -- (33 ms -> <0.01 ms at 25k rows); the "newest N" retrievals ORDER BY created_at.
        CREATE INDEX IF NOT EXISTS idx_kbidx_tc_name ON kb_tc_index(tc_name);
        CREATE INDEX IF NOT EXISTS idx_kbidx_created ON kb_tc_index(created_at);
    """)
    conn.commit()
    # Safe migration: add feature_tags column (JSON array of taxonomy feature_ids)
    # so impact analysis can look up existing tests by exact feature match
    # instead of only free-text similarity.
    try:
        conn.execute("ALTER TABLE kb_tc_index ADD COLUMN feature_tags TEXT NOT NULL DEFAULT '[]'")
        conn.commit()
    except Exception:
        pass  # Column already exists
    # Safe migration: business_context_values (JSON array) — lets the KB match
    # engine (core/knowledge_base.py::find_match_for_requirement) check whether
    # a semantically-similar existing case actually applies to the SAME
    # implementation context (e.g. "3PL/WMS controlled facility") before
    # treating it as a verbatim reuse, instead of reusing it purely on topic
    # similarity regardless of org context. Rows indexed before this migration
    # have '[]' here — treated as context-unknown, never blindly reused.
    try:
        conn.execute("ALTER TABLE kb_tc_index ADD COLUMN business_context_values TEXT NOT NULL DEFAULT '[]'")
        conn.commit()
    except Exception:
        pass  # Column already exists
    # Safe migration: execution_system — closes the Phase 4 dedup gap where
    # core/knowledge_base.py::_differs_by_context could only compare
    # business_context_value, since this column didn't exist to compare
    # execution_system against. Rows indexed before this migration have ''
    # here — treated as unknown, same as an empty business_context_values.
    try:
        conn.execute("ALTER TABLE kb_tc_index ADD COLUMN execution_system TEXT NOT NULL DEFAULT ''")
        conn.commit()
    except Exception:
        pass  # Column already exists
    # Safe migration: eligibility lifecycle (Wave 3 Packet 1A, ADR-076).
    # DEFAULT 'PENDING_REVIEW' is deliberate — fail closed. New/legacy rows
    # are NOT retrievable until core/kb_eligibility.py explicitly classifies
    # them ELIGIBLE. Retrieval filtering itself stays inert until
    # settings.enforce_kb_eligibility is turned on (see search_test_cases_sync
    # / get_full_tc_by_name_sync / find_tests_by_feature_tags_sync below) —
    # this migration alone changes no observable behavior.
    try:
        conn.execute(
            "ALTER TABLE kb_tc_index ADD COLUMN eligibility_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW'"
        )
        conn.commit()
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE kb_tc_index ADD COLUMN eligibility_reason TEXT")
        conn.commit()
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE kb_tc_index ADD COLUMN eligibility_synced_at TEXT")
        conn.commit()
    except Exception:
        pass
    # G1-1 Step 1 — tenant-scope columns, additive and orthogonal to
    # eligibility_status above (same relationship as content_class below:
    # eligibility governs review-approval state, these columns govern WHICH
    # project/customer/global tier the row belongs to). DEFAULT
    # 'quarantined' is deliberate fail-closed: every row indexed before this
    # migration has no real project provenance (confirmed in the G1-1 audit
    # — zero existing KB entries carry project_id), so it must never surface
    # as project/customer-scoped content for ANY caller until a human
    # migration explicitly reclassifies it. New rows (post Step 1) are
    # stamped explicitly by index_test_cases_sync's own parameters instead
    # of relying on this column default. Columns are prefixed kb_ to stay
    # unambiguous next to any other project-shaped column added later.
    try:
        conn.execute("ALTER TABLE kb_tc_index ADD COLUMN kb_project_id TEXT")
        conn.commit()
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE kb_tc_index ADD COLUMN kb_scope_level TEXT NOT NULL DEFAULT 'project'")
        conn.commit()
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE kb_tc_index ADD COLUMN kb_provenance_status TEXT NOT NULL DEFAULT 'quarantined'")
        conn.commit()
    except Exception:
        pass
    # New tables for the durable review-sync operation log and the exact
    # per-run migration snapshot used for rollback — see core/kb_eligibility.py.
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS kb_review_sync_operations (
            operation_id   TEXT PRIMARY KEY,
            kb_entry_id    TEXT NOT NULL,
            operation_type TEXT NOT NULL,             -- APPROVE | REJECT
            state          TEXT NOT NULL DEFAULT 'PENDING',  -- PENDING | COMPLETED | FAILED
            requested_by   TEXT NOT NULL,
            requested_at   TEXT NOT NULL DEFAULT (datetime('now')),
            last_error     TEXT,
            retry_count    INTEGER NOT NULL DEFAULT 0,
            completed_at   TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_kb_sync_ops_entry ON kb_review_sync_operations(kb_entry_id);
        CREATE INDEX IF NOT EXISTS idx_kb_sync_ops_state ON kb_review_sync_operations(state);

        CREATE TABLE IF NOT EXISTS kb_eligibility_migration_snapshot (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id       TEXT NOT NULL,
            tc_index_id  INTEGER NOT NULL,
            old_status   TEXT,
            old_reason   TEXT,
            captured_at  TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_kb_elig_snapshot_run ON kb_eligibility_migration_snapshot(run_id);
    """)
    conn.commit()

    # Safe migration: design-reference lineage/classification columns
    # (core/kb_design_references.py). These are ADDITIVE and orthogonal to
    # eligibility_status/eligibility_reason above — content_class is what
    # distinguishes design-reference rows from normal KB content;
    # eligibility_status still governs the fail-closed retrieval gate for
    # ALL rows uniformly (a design-reference row is always PENDING_REVIEW
    # there too, so it's automatically excluded from every existing gated
    # retrieval function with zero changes to those functions).
    _dr_columns = [
        ("content_class", "TEXT"),
        ("maturity", "TEXT"),
        ("verification_level", "TEXT"),
        ("source_grounding", "TEXT"),
        ("ui_profile", "TEXT"),
        ("automation_ready", "INTEGER NOT NULL DEFAULT 0"),
        ("environment_verified", "INTEGER NOT NULL DEFAULT 0"),
        ("oracle_source_refs", "TEXT"),
        ("related_verified_case_id", "TEXT"),
        ("similarity_score", "REAL"),
        ("overlap_classification", "TEXT"),
        ("scenario_id", "TEXT"),
        ("case_id", "TEXT"),
        ("source_document_hash", "TEXT"),
        ("source_document_version", "TEXT"),
        ("ingestion_run_id", "TEXT"),
        ("ingestion_timestamp", "TEXT"),
    ]
    for col_name, col_type in _dr_columns:
        try:
            conn.execute(f"ALTER TABLE kb_tc_index ADD COLUMN {col_name} {col_type}")
            conn.commit()
        except Exception:
            pass
    conn.executescript("""
        CREATE INDEX IF NOT EXISTS idx_kbidx_content_class ON kb_tc_index(content_class);

        CREATE TABLE IF NOT EXISTS kb_design_reference_ingestions (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id          TEXT NOT NULL UNIQUE,
            source_filename TEXT NOT NULL,
            source_hash     TEXT NOT NULL,
            source_version  TEXT,
            supersedes      TEXT,
            scenario_count  INTEGER,
            case_count      INTEGER,
            step_count      INTEGER,
            status          TEXT NOT NULL DEFAULT 'completed',
            ingested_at     TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_kb_dr_ingest_hash ON kb_design_reference_ingestions(source_hash);
    """)
    conn.commit()
    # Safe migration: UNIQUE constraint on source_hash, added after the table
    # above so existing installs (pre-dating this constraint) migrate cleanly.
    # This is the actual concurrent-apply guard: two ingestion processes can
    # both pass the SELECT-based idempotency check (core/kb_design_references.py
    # ::get_ingestion_status) in the same race window, but only one of their
    # INSERTs into this table can win — the loser gets sqlite3.IntegrityError,
    # which core/kb_design_references.py::record_ingestion_run re-raises for
    # the caller (scripts/ingest_otm_design_reference_library.py::apply_ingestion)
    # to treat as "someone else just finished this ingestion" rather than
    # writing a second, duplicate set of rows.
    try:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_kb_dr_ingest_hash_unique "
            "ON kb_design_reference_ingestions(source_hash)"
        )
        conn.commit()
    except Exception:
        pass  # A prior duplicate-hash row from before this constraint existed; leave as-is, don't fail startup.
    conn.close()


def _is_quality_tc(tc: dict) -> bool:
    """Return True only if a TC has meaningful, non-garbage content."""
    name = str(tc.get("tc_name", "") or "").strip()
    steps = tc.get("steps", [])
    expected = str(tc.get("expected_result", "") or tc.get("expected_final_outcome", "") or "").strip()
    # Manually-authored KB entries often carry the expected result on the final
    # step instead of a top-level field — that still counts as a real outcome.
    if not expected and isinstance(steps, list) and steps:
        last = steps[-1]
        if isinstance(last, dict):
            expected = str(last.get("expected_result", "") or "").strip()

    # Name must be a real name (not a placeholder)
    if len(name) < 8:
        return False
    if re.match(r'^(test[\s\-_]*case|tc)[\s\-#_]*\d*\.?$', name.lower()):
        return False

    # Must have at least 2 steps
    if not isinstance(steps, list) or len(steps) < 2:
        return False

    # Expected result must be meaningful
    if len(expected) < 15:
        return False

    # Steps must have real action content
    step_content = " ".join(
        str(s.get("action", "") or s) for s in steps[:5]
        if isinstance(s, (dict, str))
    )
    if len(step_content.strip()) < 25:
        return False

    return True


def index_test_cases_sync(kb_entry_id: str, module: str, release: str,
                           process_name: str, test_cases: list, source_filename: str,
                           project_id: Optional[str] = None, scope_level: str = "project",
                           provenance_status: str = "quarantined") -> int:
    """Index individual test cases for retrieval. Quality-filtered. Returns count indexed.
    Each tc dict may carry a "feature_tags" list (taxonomy feature_ids) assigned
    at generation time — persisted so impact analysis can find it by exact tag.
    Each tc dict may also carry "business_context_value" (Implementation-Aware
    Test Case Generation, Phase 1) — persisted so the KB match engine can later
    check implementation-context compatibility before reusing this case verbatim
    (Phase 2).

    G1-1 Step 1: project_id/scope_level/provenance_status are stamped
    explicitly here at write time (not left to the column's fail-closed
    default, which exists only to quarantine pre-Step-1 legacy rows) — the
    caller (core/knowledge_base.py) already knows these from the KB entry
    it just built. core/knowledge_base.py::_row_in_scope() is the read-side
    gate that checks them; nothing in this function filters on read."""
    import time
    now = time.time()
    conn = _kb_sync_conn()
    count = 0
    for tc in test_cases:
        if not _is_quality_tc(tc):
            continue
        steps = tc.get("steps", [])
        if isinstance(steps, list):
            steps_text = " | ".join(
                f"{s.get('action', '')} → {s.get('expected_result', '')}"
                for s in steps if isinstance(s, dict)
            )
        else:
            steps_text = str(steps or "")

        tc_name        = str(tc.get("tc_name", "") or "")
        preconditions  = str(tc.get("preconditions", "") or "")
        expected       = str(tc.get("expected_result", "") or tc.get("expected_final_outcome", "") or "")
        test_data      = str(tc.get("test_data_raw", "") or tc.get("test_data", "") or "")
        tc_type        = str(tc.get("test_type", "") or "")
        priority       = str(tc.get("priority", "") or "")
        proc           = process_name or ""
        feature_tags   = tc.get("feature_tags") or []
        if not isinstance(feature_tags, list):
            feature_tags = []
        bcv = tc.get("business_context_value")
        business_context_values = [bcv] if bcv else []
        execution_system = str(tc.get("execution_system", "") or "")

        search_blob = " ".join(filter(None, [
            tc_name, proc, steps_text, preconditions, expected, module, release
        ])).lower()

        conn.execute("""
            INSERT INTO kb_tc_index
            (kb_entry_id, module, release, process_name, tc_name, tc_type, priority,
             preconditions, steps_text, expected_result, test_data_raw, source_filename,
             search_blob, created_at, feature_tags, business_context_values, execution_system,
             kb_project_id, kb_scope_level, kb_provenance_status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (kb_entry_id, module, release, proc, tc_name, tc_type, priority,
              preconditions, steps_text, expected, test_data, source_filename,
              search_blob, now, json.dumps(feature_tags), json.dumps(business_context_values),
              execution_system, project_id, scope_level, provenance_status))
        count += 1
    conn.commit()
    conn.close()
    return count


# Unconditional exclusion of design-reference content from the 3 canonical
# retrieval functions below (core/kb_design_references.py). Deliberately
# separate from core/kb_eligibility.py::eligibility_sql_filter() — that
# function stays completely unaware of content_class (contract-tested in
# tests/test_kb_design_references.py::test_eligibility_sql_filter_unaware_of_content_class)
# so eligibility enforcement and design-reference exclusion are two
# independent gates, not one gate implementing both. This clause is applied
# regardless of settings.enforce_kb_eligibility or
# settings.kb_eligibility_enforced_modules — a design-reference row must
# never surface here even if global/module-scoped enforcement is off,
# misconfigured, or reset, since these rows also happen to default to
# eligibility_status='PENDING_REVIEW' (belt-and-suspenders, not the sole
# guard).
_DESIGN_REF_EXCLUSION = " AND (content_class IS NULL OR content_class <> 'DESIGN_REFERENCE')"


def search_test_cases_sync(query_text: str, module: str = "", limit: int = 10) -> list:
    """Score and return top-N test cases matching query_text. Pure Python scoring — no FTS quirks.

    UNSCOPED (VAPT-006): ignores tenant scope and quarantine. Production code
    must use the core/kb_scoped_queries.py sibling with the caller's verified
    scope; tests/test_vapt_batch2_isolation.py forbids calling this outside
    core/database.py, core/kb_scoped_queries.py, scripts/ and tests/."""
    if not query_text or not query_text.strip():
        return []

    # Build query word set — skip short/common words
    stop = {"the","and","for","are","that","this","with","from","have","been",
            "will","when","then","into","onto","upon"}
    words = {w.lower().strip('.,;:()"\' ') for w in query_text.split()
             if len(w.strip('.,;:()"\' ')) > 3 and w.lower() not in stop}
    if not words:
        return []

    # Wave 3 Packet 1A (ADR-076): eligibility filter is applied INSIDE the
    # SQL WHERE clause, before ORDER BY/LIMIT — a quarantined row must never
    # consume a result slot that would otherwise go to an eligible one.
    # eligibility_sql_filter() covers both global enforcement
    # (settings.enforce_kb_eligibility) and module-scoped enforcement
    # (settings.kb_eligibility_enforced_modules) — a no-op fragment when
    # neither is active (see core/kb_eligibility.py). Applied to BOTH the
    # module-scoped query and the <5-rows widen-to-all-modules fallback, so
    # the fallback can't reintroduce quarantined/enforced-module content.
    from core.kb_eligibility import eligibility_sql_filter
    _elig, _elig_params = eligibility_sql_filter()

    conn = _kb_sync_conn()
    try:
        if module and module not in ("AUTO", "All", "Other", ""):
            rows = conn.execute(
                f"SELECT * FROM kb_tc_index WHERE module=?{_elig}{_DESIGN_REF_EXCLUSION} "
                f"ORDER BY created_at DESC LIMIT 2000",
                [module] + _elig_params
            ).fetchall()
            if len(rows) < 5:
                rows = conn.execute(
                    f"SELECT * FROM kb_tc_index WHERE 1=1{_elig}{_DESIGN_REF_EXCLUSION} "
                    f"ORDER BY created_at DESC LIMIT 2000",
                    _elig_params
                ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT * FROM kb_tc_index WHERE 1=1{_elig}{_DESIGN_REF_EXCLUSION} "
                f"ORDER BY created_at DESC LIMIT 2000",
                _elig_params
            ).fetchall()
    except Exception as e:
        logger.warning(f"KB index search failed: {e}")
        return []
    finally:
        conn.close()

    scored = []
    for r in rows:
        tc_name_l = (r["tc_name"] or "").lower()
        proc_l    = (r["process_name"] or "").lower()
        blob_l    = (r["search_blob"] or "").lower()
        score = 0
        for w in words:
            if w in tc_name_l:   score += 4
            elif w in proc_l:    score += 3
            elif w in blob_l:    score += 1
        if score > 0:
            scored.append((score, dict(r)))

    scored.sort(key=lambda x: -x[0])
    return [r for _, r in scored[:limit]]


def get_full_tc_by_name_sync(tc_name: str, module: str = "") -> Optional[dict]:
    """Resolve a semantic-search hit (tc_name + module) back to its full-detail
    record in kb_tc_index (steps_text, preconditions, expected_result, test_data_raw).
    Returns None if not indexed with full detail (e.g. never went through
    index_test_cases_sync / the backfill script).

    UNSCOPED (VAPT-006): ignores tenant scope and quarantine. Production code
    must use the core/kb_scoped_queries.py sibling with the caller's verified
    scope; tests/test_vapt_batch2_isolation.py forbids calling this outside
    core/database.py, core/kb_scoped_queries.py, scripts/ and tests/."""
    if not tc_name:
        return None
    # Wave 3 Packet 1A (ADR-076): same gated eligibility filter as
    # search_test_cases_sync (global OR module-scoped). A semantic hit
    # resolving to a non-eligible row returns None here, same as "not
    # indexed" — every existing caller's `if full:` no-match handling
    # already produces the correct GAP with zero caller-side changes.
    from core.kb_eligibility import eligibility_sql_filter
    _elig, _elig_params = eligibility_sql_filter()
    conn = _kb_sync_conn()
    try:
        if module:
            row = conn.execute(
                f"SELECT * FROM kb_tc_index WHERE tc_name=? AND module=?{_elig}{_DESIGN_REF_EXCLUSION} "
                f"ORDER BY created_at DESC LIMIT 1",
                [tc_name, module] + _elig_params,
            ).fetchone()
            if row:
                return dict(row)
        row = conn.execute(
            f"SELECT * FROM kb_tc_index WHERE tc_name=?{_elig}{_DESIGN_REF_EXCLUSION} "
            f"ORDER BY created_at DESC LIMIT 1",
            [tc_name] + _elig_params,
        ).fetchone()
        return dict(row) if row else None
    except Exception as e:
        logger.debug(f"get_full_tc_by_name_sync failed: {e}")
        return None
    finally:
        conn.close()


def find_tests_by_feature_tags_sync(module: str, feature_ids: list, limit: int = 20) -> list:
    """Exact lookup of existing test cases tagged with any of feature_ids —
    used by release impact analysis to map a change directly to the tests
    that cover it, instead of a semantic-similarity guess. Returns
    [] if no feature_ids given or none match (an empty result IS the signal
    that this is a coverage gap, not a bug).

    UNSCOPED (VAPT-006): ignores tenant scope and quarantine. Production code
    must use the core/kb_scoped_queries.py sibling with the caller's verified
    scope; tests/test_vapt_batch2_isolation.py forbids calling this outside
    core/database.py, core/kb_scoped_queries.py, scripts/ and tests/."""
    feature_ids = [f for f in (feature_ids or []) if f]
    if not feature_ids:
        return []
    # Wave 3 Packet 1A (ADR-076): same gated eligibility filter (global OR
    # module-scoped), applied before ORDER BY/LIMIT — release-impact
    # mapping must not surface a quarantined/enforced-module test case as
    # "existing coverage".
    from core.kb_eligibility import eligibility_sql_filter
    _elig, _elig_params = eligibility_sql_filter()
    conn = _kb_sync_conn()
    try:
        clauses = " OR ".join(["feature_tags LIKE ?"] * len(feature_ids))
        params = [f'%"{fid}"%' for fid in feature_ids] + _elig_params
        query = f"SELECT * FROM kb_tc_index WHERE ({clauses}){_elig}{_DESIGN_REF_EXCLUSION}"
        if module and module not in ("AUTO", "All", "Other", ""):
            query += " AND module=?"
            params.append(module)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.debug(f"find_tests_by_feature_tags_sync failed: {e}")
        return []
    finally:
        conn.close()


def delete_kb_entry_index(kb_entry_id: str) -> None:
    """Remove indexed TCs for a KB entry."""
    conn = _kb_sync_conn()
    conn.execute("DELETE FROM kb_tc_index WHERE kb_entry_id=?", (kb_entry_id,))
    conn.commit()
    conn.close()


def count_indexed_test_cases() -> int:
    """Return total number of indexed individual test cases."""
    try:
        conn = _kb_sync_conn()
        count = conn.execute("SELECT COUNT(*) FROM kb_tc_index").fetchone()[0]
        conn.close()
        return count
    except Exception:
        return 0


def get_indexed_entry_ids() -> set:
    """Return set of kb_entry_ids already in the index."""
    try:
        conn = _kb_sync_conn()
        rows = conn.execute("SELECT DISTINCT kb_entry_id FROM kb_tc_index").fetchall()
        conn.close()
        return {r[0] for r in rows}
    except Exception:
        return set()


def retrain_from_kb_json_dirs(kb_dirs: list) -> int:
    """
    Scan KB JSON directories for entries not yet indexed. Quality-filter and index any new TCs.
    Returns count of newly indexed TCs.

    Avoids garbage/hallucination by applying _is_quality_tc() before indexing.
    Skips entries already in the index (idempotent).
    """
    from pathlib import Path as _Path

    already_indexed = get_indexed_entry_ids()
    total_new = 0

    for kb_dir in kb_dirs:
        p = _Path(str(kb_dir))
        if not p.exists():
            continue
        for jf in sorted(p.glob("*.json")):
            try:
                data = json.loads(jf.read_text(encoding="utf-8"))
            except Exception as _e:
                logger.debug(f"Retrain: skipping unreadable {jf.name}: {_e}")
                continue

            kb_id = data.get("kb_id") or str(jf.stem)
            if kb_id in already_indexed:
                continue  # already done

            tcs = data.get("test_cases", [])
            if not tcs:
                continue

            meta   = data.get("meta", {})
            module  = (meta.get("module") or data.get("module") or "").strip()
            release = (meta.get("oracle_release") or data.get("release") or "").strip()
            process = (data.get("requirements", {}).get("process_name") or
                       meta.get("process_name") or "").strip()

            indexed = index_test_cases_sync(kb_id, module, release, process, tcs, jf.name)
            if indexed:
                total_new += indexed
                logger.info(f"Auto-retrain: indexed {indexed} TCs from {jf.name}")

    return total_new


async def get_jobs_for_project(project_id: int, job_type: Optional[str] = None,
                               limit: int = 100) -> list:
    """Project-scoped job history. Reads job_history by project_id (via the
    existing idx_jh_project index, written on every job but never read by
    project_id until now). Same row shape as get_history_for_user so the
    frontend can reuse its rendering."""
    q = ["""
        SELECT job_id, job_type, status, progress, message, error,
               created_at, completed_at, params_json, stats_json,
               output_excel_path, output_json_path, output_word_path, output_pdf_path
        FROM job_history
        WHERE project_id = ?
    """]
    params: list = [project_id]
    if job_type:
        q.append("AND job_type = ?")
        params.append(job_type)
    q.append("ORDER BY created_at DESC LIMIT ?")
    params.append(limit)
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(" ".join(q), tuple(params)) as cur:
            rows = await cur.fetchall()

    import os as _os
    result = []
    for r in rows:
        params_d = json.loads(r["params_json"] or "{}")
        stats = json.loads(r["stats_json"] or "{}")
        completed_at = r["completed_at"] or time.time()
        elapsed = round(completed_at - r["created_at"], 1)
        result.append({
            "job_id":          r["job_id"],
            "job_type":        r["job_type"],
            "status":          r["status"],
            "progress":        r["progress"],
            "message":         r["message"],
            "error":           r["error"],
            "created_at":      r["created_at"],
            "completed_at":    r["completed_at"],
            "elapsed_seconds": elapsed,
            "stats":           stats,
            "params":          params_d,
            "has_excel": bool(r["output_excel_path"] and _os.path.exists(r["output_excel_path"])),
            "has_json":  bool(r["output_json_path"]  and _os.path.exists(r["output_json_path"])),
            "has_word":  bool(r["output_word_path"]  and _os.path.exists(r["output_word_path"])),
            "has_pdf":   bool(r["output_pdf_path"]    and _os.path.exists(r["output_pdf_path"])),
        })
    return result


async def get_history_for_user(user_id: int, limit: int = 200) -> list:
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("""
            SELECT job_id, job_type, status, progress, message, error,
                   created_at, completed_at, params_json, stats_json,
                   output_excel_path, output_json_path, output_word_path, output_pdf_path,
                   project_id
            FROM job_history
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (user_id, limit)) as cur:
            rows = await cur.fetchall()

    import os as _os
    result = []
    for r in rows:
        params = json.loads(r["params_json"] or "{}")
        stats  = json.loads(r["stats_json"]  or "{}")
        completed_at = r["completed_at"] or time.time()
        elapsed = round(completed_at - r["created_at"], 1)
        result.append({
            "job_id":          r["job_id"],
            "job_type":        r["job_type"],
            "status":          r["status"],
            "progress":        r["progress"],
            "message":         r["message"],
            "error":           r["error"],
            "created_at":      r["created_at"],
            "completed_at":    r["completed_at"],
            "elapsed_seconds": elapsed,
            "stats":           stats,
            "params":          params,
            "project_id":      r["project_id"],
            "has_excel": bool(r["output_excel_path"] and _os.path.exists(r["output_excel_path"])),
            "has_json":  bool(r["output_json_path"]  and _os.path.exists(r["output_json_path"])),
            "has_word":  bool(r["output_word_path"]  and _os.path.exists(r["output_word_path"])),
            "has_pdf":   bool(r["output_pdf_path"]    and _os.path.exists(r["output_pdf_path"])),
        })
    return result


# ── Copilot: project operations ───────────────────────────────────────────────

async def create_project(user_id: int, name: str, client_name: str, modules_scope: list,
                         go_live_date: str = None, org_id: Optional[int] = None) -> dict:
    now = time.time()
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "INSERT INTO copilot_projects (user_id, name, client_name, modules_scope, go_live_date, created_at, org_id) VALUES (?,?,?,?,?,?,?)",
            (user_id, name, client_name, json.dumps(modules_scope), go_live_date, now, org_id)
        )
        await conn.commit()
        return {"id": cur.lastrowid, "name": name, "client_name": client_name,
                "modules_scope": modules_scope, "org_id": org_id}


async def get_projects(user_id: int) -> list:
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM copilot_projects WHERE user_id=? ORDER BY created_at DESC", (user_id,)
        ) as cur:
            rows = await cur.fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["modules_scope"] = json.loads(d.get("modules_scope") or "[]")
                result.append(d)
            return result


async def get_project(project_id: int, user_id: int) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM copilot_projects WHERE id=? AND user_id=?", (project_id, user_id)
        ) as cur:
            row = await cur.fetchone()
            if not row:
                return None
            d = dict(row)
            d["modules_scope"] = json.loads(d.get("modules_scope") or "[]")
            return d


async def get_project_by_id(project_id: int) -> Optional[dict]:
    """Existence-only lookup, no ownership/visibility check — for
    repository-boundary validation (e.g.
    create_regression_suite_with_lineage's cross-domain context check,
    Wave 3 Packet 1G follow-up review requirement #6), never for anything
    that must respect who's asking. Callers that need to authorize a
    specific user's access must use get_project()/get_project_for_user()
    instead — this function proves only "a project with this id exists,"
    nothing about who may see or act on it."""
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT * FROM copilot_projects WHERE id=?", (project_id,)) as cur:
            row = await cur.fetchone()
            if not row:
                return None
            d = dict(row)
            d["modules_scope"] = json.loads(d.get("modules_scope") or "[]")
            return d


def _project_visibility_where(current_user: dict):
    """Shared visibility rule for get_project_for_user / get_visible_projects,
    so the two never drift. Returns (mode, params_tuple).

    - super_admin: everything, org-independent.
    - everyone else (including org_admin): owner OR explicit project_members
      row for that (project, user). Same-org admin access alone is NOT
      sufficient — closed in G1-1 Step 3 (2026-11-04): org-level visibility
      previously granted here (ADR-034) let any org_admin read another
      project's private KB/chat/job/embedding data just by org_id matching,
      contradicting the approved v3 access model. See CLAUDE.md's
      Tenant-Scope Enforcement section and docs/DECISIONS.md's ADR-034 for
      the superseded rule and why this reverses it."""
    role = current_user.get("role", "user")
    user_id = current_user["id"]
    if role == "super_admin":
        return "super_admin", ()
    return "owner_or_member", (user_id, user_id)


async def get_project_for_user(project_id: int, current_user: dict) -> Optional[dict]:
    """Visibility-aware single-project read for GET routes. Supplements
    get_project() (which stays owner-only for mutating routes). See
    _project_visibility_where for the rule."""
    mode, extra = _project_visibility_where(current_user)
    if mode == "super_admin":
        query, params = "SELECT * FROM copilot_projects WHERE id=?", (project_id,)
    else:  # owner_or_member
        query = (
            "SELECT * FROM copilot_projects WHERE id=? AND (user_id=? OR EXISTS ("
            "SELECT 1 FROM project_members WHERE project_id=copilot_projects.id AND user_id=? "
            "AND (expires_at IS NULL OR expires_at > ?)))"
        )
        params = (project_id, extra[0], extra[1], time.time())
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(query, params) as cur:
            row = await cur.fetchone()
            if not row:
                return None
            d = dict(row)
            d["modules_scope"] = json.loads(d.get("modules_scope") or "[]")
            return d


async def get_visible_projects(current_user: dict) -> list:
    """List variant of get_project_for_user — identical visibility rule."""
    mode, extra = _project_visibility_where(current_user)
    if mode == "super_admin":
        query, params = "SELECT * FROM copilot_projects ORDER BY created_at DESC", ()
    else:  # owner_or_member
        query = (
            "SELECT * FROM copilot_projects WHERE (user_id=? OR EXISTS ("
            "SELECT 1 FROM project_members WHERE project_id=copilot_projects.id AND user_id=? "
            "AND (expires_at IS NULL OR expires_at > ?))) "
            "ORDER BY created_at DESC"
        )
        params = (extra[0], extra[1], time.time())
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(query, params) as cur:
            rows = await cur.fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["modules_scope"] = json.loads(d.get("modules_scope") or "[]")
                result.append(d)
            return result


PROJECT_MEMBER_ROLES = ("viewer", "analyst", "project_admin")


async def add_project_member(
    project_id: int, user_id: int, role: str = "analyst", invited_by: Optional[int] = None, *,
    scope=None, expires_at: Optional[float] = None,
) -> dict:
    """G1-1 Step 3 — grant explicit project access. Idempotent: re-adding an
    existing member updates role/invited_by/joined_at rather than erroring,
    via the table's UNIQUE(project_id, user_id) constraint.

    With ``scope`` (SEC-040; every request handler must pass it), the scope's
    verified project must be ``project_id`` and ``role`` must be one of
    PROJECT_MEMBER_ROLES — the stored role is not interpreted yet, but a
    free-text value such as "super_admin" must never be recorded from a
    request.

    ``expires_at`` (G2-4, 2026-11-23): optional Unix timestamp. None (the
    default) is a permanent grant, unchanged behaviour. A caller re-adding an
    existing member without passing ``expires_at`` CLEARS any previous expiry
    (matches the existing idempotent-overwrite semantics for role/invited_by
    — this is a full re-grant, not a partial patch) — a support grant must be
    re-issued with its own expiry each time, never silently made permanent by
    an unrelated update that forgot to pass one."""
    if scope is not None:
        _scope_pid(scope, project_id, operation="add_project_member")
        if role not in PROJECT_MEMBER_ROLES:
            raise ValueError(f"role must be one of {PROJECT_MEMBER_ROLES}")
    joined_at = time.time()
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute(
            "INSERT INTO project_members (project_id, user_id, role, invited_by, joined_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(project_id, user_id) DO UPDATE SET "
            "role=excluded.role, invited_by=excluded.invited_by, joined_at=excluded.joined_at, "
            "expires_at=excluded.expires_at",
            (project_id, user_id, role, invited_by, joined_at, expires_at),
        )
        await conn.commit()
    from core.audit import AuditEvent, audit_log
    audit_log(
        AuditEvent.PROJECT_MEMBER_ADDED, invited_by or 0, project_id=str(project_id),
        resource_id=str(user_id), metadata={"role": role, "expires_at": expires_at},
    )
    return {
        "project_id": project_id, "user_id": user_id, "role": role, "invited_by": invited_by,
        "joined_at": joined_at, "expires_at": expires_at,
    }


async def remove_project_member(project_id: int, user_id: int, removed_by: Optional[int] = None, *,
                                scope=None) -> bool:
    """G1-1 Step 3 — revoke explicit project access. Returns whether a row
    was actually removed. With ``scope`` (SEC-040), the scope's verified
    project must be ``project_id``."""
    if scope is not None:
        _scope_pid(scope, project_id, operation="remove_project_member")
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        cur = await conn.execute(
            "DELETE FROM project_members WHERE project_id=? AND user_id=?", (project_id, user_id)
        )
        await conn.commit()
        removed = cur.rowcount > 0
    if removed:
        from core.audit import AuditEvent, audit_log
        audit_log(
            AuditEvent.PROJECT_MEMBER_REMOVED, removed_by or 0, project_id=str(project_id),
            resource_id=str(user_id),
        )
    return removed


async def get_project_member_role(project_id: int, user_id: int) -> Optional[str]:
    """The role on a user's project_members row, or None when there is no row
    or its G2-4 expiry has passed."""
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        async with conn.execute(
            "SELECT role FROM project_members WHERE project_id=? AND user_id=? "
            "AND (expires_at IS NULL OR expires_at > ?)", (project_id, user_id, time.time())
        ) as cur:
            row = await cur.fetchone()
            return (row[0] or "") if row else None


async def attach_effective_role(project: dict, user: dict) -> dict:
    """VAPT-008: set ``project["_effective_role"]`` to the role ``user`` acts
    with inside ``project`` (see core.rbac.effective_project_role) and return
    the project. Call on a project already proven visible to the user."""
    from core.rbac import effective_project_role
    account_role = (user or {}).get("role", "user")
    is_owner = project.get("user_id") == (user or {}).get("id")
    member_role = None
    if account_role != "super_admin" and not is_owner:
        member_role = await get_project_member_role(project["id"], (user or {}).get("id") or 0)
    project["_effective_role"] = effective_project_role(account_role, member_role, is_owner)
    return project


async def is_project_member(project_id: int, user_id: int, *, scope=None) -> bool:
    """G1-1 Step 3 — existence check for a project_members row. Used by
    tests/callers that need a direct answer rather than the full
    owner-or-member query inlined in get_project_for_user/get_visible_projects.
    With ``scope`` (SEC-040), the scope's verified project must be ``project_id``.
    A row past its G2-4 expiry counts as absent."""
    if scope is not None:
        _scope_pid(scope, project_id, operation="is_project_member")
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        async with conn.execute(
            "SELECT 1 FROM project_members WHERE project_id=? AND user_id=? "
            "AND (expires_at IS NULL OR expires_at > ?)", (project_id, user_id, time.time())
        ) as cur:
            return await cur.fetchone() is not None


async def list_project_members(project_id: int, *, scope=None) -> list:
    """G1-1 Step 3 — list a project's explicit members. Used by the Automation
    Studio governance page (core/automation_studio/routes.py), which passes
    ``scope`` (SEC-040): the scope's verified project must be ``project_id``.
    Includes rows past their G2-4 expiry (not yet swept) so a reviewer can
    see them — access checks (get_project_member_role/is_project_member/
    get_project_for_user/get_visible_projects) already exclude them."""
    if scope is not None:
        _scope_pid(scope, project_id, operation="list_project_members")
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM project_members WHERE project_id=? ORDER BY joined_at", (project_id,)
        ) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]


async def sweep_expired_project_members() -> int:
    """G2-4 (2026-11-23): delete every project_members row past its
    expires_at. Access checks already exclude an expired-but-not-yet-swept
    row in real time (see get_project_member_role/is_project_member/
    get_project_for_user/get_visible_projects) — this just reclaims the rows
    so list_project_members and the UI don't accumulate stale expired grants
    forever. Call periodically (app.py::cleanup_old_jobs, same loop as the
    other periodic sweeps). Returns the number of rows removed."""
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        cur = await conn.execute(
            "DELETE FROM project_members WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (time.time(),),
        )
        await conn.commit()
        removed = cur.rowcount or 0
    if removed:
        from core.audit import AuditEvent, audit_log
        audit_log(AuditEvent.PROJECT_MEMBER_REMOVED, 0, resource_id="", metadata={"swept_expired": removed})
    return removed


# ── Manual test execution records ───────────────────────────────────────────

async def create_execution_record(project_id: int, job_id: str, tc_id: str, tc_name: str,
                                    bp_key: str, result: str, notes: str, executed_by: int,
                                    executed_at: Optional[float] = None,
                                    failure_type: str = "", root_cause: str = "",
                                    source: str = "manual", run_id: Optional[str] = None) -> dict:
    """source='manual' (default, Phase 3 human-clicked Pass/Fail/Blocked) or
    'automated' (Phase 4 real execution run, run_id points at execution_runs.run_id
    for full step/screenshot/trace detail). Both append into this same table so
    get_execution_summary_for_project has one source of truth for evidence."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("""
            INSERT INTO test_execution_records
                (project_id, job_id, tc_id, tc_name, bp_key, result, notes,
                 failure_type, root_cause, executed_by, executed_at, created_at, source, run_id)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (project_id, job_id, tc_id, tc_name, bp_key, result, notes,
              failure_type, root_cause, executed_by, executed_at or now, now, source, run_id))
        await conn.commit()
        return {
            "id": cur.lastrowid, "project_id": project_id, "job_id": job_id, "tc_id": tc_id,
            "tc_name": tc_name, "bp_key": bp_key, "result": result, "notes": notes,
            "failure_type": failure_type, "root_cause": root_cause,
            "executed_by": executed_by, "executed_at": executed_at or now,
            "source": source, "run_id": run_id,
        }


async def get_execution_records(project_id: int, job_id: str = "", tc_id: str = "",
                                  bp_key: str = "", source: str = "",
                                  suite_run_id: str = "", release_phase: str = "",
                                  limit: int = 500, offset: int = 0) -> list:
    """LEFT JOINs execution_runs (via test_execution_records.run_id, set only for
    source='automated' rows) so callers get environment/oracle_release/adapter/
    suite_run_id/release_phase inline without a second N+1 lookup per row (Phase 5
    Run History / Execution History renderers need exactly this). Manual rows
    simply carry NULLs for the joined columns — existing callers reading only the
    base test_execution_records fields are unaffected."""
    q = """
        SELECT t.*, r.environment AS run_environment, r.oracle_release AS run_release,
               r.adapter AS run_adapter, r.suite_run_id AS run_suite_run_id,
               r.release_phase AS run_release_phase,
               r.started_at AS run_started_at, r.completed_at AS run_completed_at,
               r.suite_id AS run_suite_id, r.data_context_json AS run_data_context
        FROM test_execution_records t
        LEFT JOIN execution_runs r ON r.run_id = t.run_id
        WHERE t.project_id=?
    """
    params: list = [project_id]
    if job_id:
        q += " AND t.job_id=?"
        params.append(job_id)
    if tc_id:
        q += " AND t.tc_id=?"
        params.append(tc_id)
    if bp_key:
        q += " AND t.bp_key=?"
        params.append(bp_key)
    if source:
        q += " AND t.source=?"
        params.append(source)
    if suite_run_id:
        q += " AND r.suite_run_id=?"
        params.append(suite_run_id)
    if release_phase:
        q += " AND r.release_phase=?"
        params.append(release_phase)
    q += " ORDER BY t.executed_at DESC LIMIT ? OFFSET ?"
    params.append(limit)
    params.append(offset)
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(q, params) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]


async def count_execution_records(project_id: int, job_id: str = "", tc_id: str = "",
                                    bp_key: str = "", source: str = "",
                                    suite_run_id: str = "", release_phase: str = "") -> int:
    """Total-row companion to get_execution_records() for pagination —
    same filters, no LIMIT/OFFSET, single COUNT(*)."""
    q = "SELECT COUNT(*) FROM test_execution_records t WHERE t.project_id=?"
    params: list = [project_id]
    if job_id:
        q += " AND t.job_id=?"
        params.append(job_id)
    if tc_id:
        q += " AND t.tc_id=?"
        params.append(tc_id)
    if bp_key:
        q += " AND t.bp_key=?"
        params.append(bp_key)
    if source:
        q += " AND t.source=?"
        params.append(source)
    if suite_run_id:
        q += """ AND EXISTS (SELECT 1 FROM execution_runs r
                              WHERE r.run_id = t.run_id AND r.suite_run_id=?)"""
        params.append(suite_run_id)
    if release_phase:
        q += """ AND EXISTS (SELECT 1 FROM execution_runs r
                              WHERE r.run_id = t.run_id AND r.release_phase=?)"""
        params.append(release_phase)
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        async with conn.execute(q, params) as cur:
            row = await cur.fetchone()
            return row[0] if row else 0


async def get_execution_summary_for_project(project_id: int) -> dict:
    """Per-bp_key rollup: {bp_key: {first_run, last_run, pass_count, fail_count,
    blocked_count, executed_count, manual: {...same 4 counts}, automated: {...same
    4 counts}}}. One aggregation query, real numbers only — no bp_key means the
    record predates that test case's graph ingestion and is grouped under ""
    (caller's choice whether to surface that bucket). Top-level shape is
    unchanged from Phase 3 (existing callers reading pass_count/fail_count/etc
    directly still work); manual/automated are additive nested breakdowns so a
    caller can tell whether "current passing evidence" came from a human click
    or a real execution run."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("""
            SELECT bp_key,
                   MIN(executed_at) AS first_run,
                   MAX(executed_at) AS last_run,
                   SUM(CASE WHEN result='pass' THEN 1 ELSE 0 END) AS pass_count,
                   SUM(CASE WHEN result='fail' THEN 1 ELSE 0 END) AS fail_count,
                   SUM(CASE WHEN result='blocked' THEN 1 ELSE 0 END) AS blocked_count,
                   COUNT(*) AS executed_count,
                   SUM(CASE WHEN source='manual'    AND result='pass'    THEN 1 ELSE 0 END) AS manual_pass_count,
                   SUM(CASE WHEN source='manual'    AND result='fail'    THEN 1 ELSE 0 END) AS manual_fail_count,
                   SUM(CASE WHEN source='manual'    AND result='blocked' THEN 1 ELSE 0 END) AS manual_blocked_count,
                   SUM(CASE WHEN source='manual'                         THEN 1 ELSE 0 END) AS manual_executed_count,
                   SUM(CASE WHEN source='automated' AND result='pass'    THEN 1 ELSE 0 END) AS automated_pass_count,
                   SUM(CASE WHEN source='automated' AND result='fail'    THEN 1 ELSE 0 END) AS automated_fail_count,
                   SUM(CASE WHEN source='automated' AND result='blocked' THEN 1 ELSE 0 END) AS automated_blocked_count,
                   SUM(CASE WHEN source='automated'                      THEN 1 ELSE 0 END) AS automated_executed_count,
                   MAX(CASE WHEN source='automated' THEN executed_at END) AS automated_last_run
            FROM test_execution_records
            WHERE project_id=?
            GROUP BY bp_key
        """, (project_id,)) as cur:
            rows = await cur.fetchall()
            result = {}
            for r in rows:
                d = dict(r)
                d["manual"] = {
                    "pass_count": d.pop("manual_pass_count"), "fail_count": d.pop("manual_fail_count"),
                    "blocked_count": d.pop("manual_blocked_count"), "executed_count": d.pop("manual_executed_count"),
                }
                d["automated"] = {
                    "pass_count": d.pop("automated_pass_count"), "fail_count": d.pop("automated_fail_count"),
                    "blocked_count": d.pop("automated_blocked_count"), "executed_count": d.pop("automated_executed_count"),
                    "last_run": d.pop("automated_last_run"),
                }
                result[d["bp_key"]] = d
            return result


# ── Automated execution runs (Phase 4) ─────────────────────────────────────────

async def create_executable_test_definition(project_id: int, tc_entity_id: str, job_id: str,
                                              tc_id: str, steps: list, environment_binding: str,
                                              approved_by: int, force_fail_step: int = 0,
                                              force_fail_message: str = "") -> dict:
    """Supersedes any prior ACTIVE definition for the same test case (version
    bump, not overwrite — the old row stays queryable as SUPERSEDED evidence
    of what was previously approved). force_fail_step/force_fail_message are
    normally 0/"" (real pass-through run); the Phase 5 presentation reset
    script is the only caller that sets them, for its one deliberately
    realistic controlled-failure test case."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        # Take the write lock BEFORE reading the prior ACTIVE row. With the default
        # deferred transaction two concurrent approvals of the same test case both
        # read the same prior version, then the loser's INSERT of a second ACTIVE
        # row violated the one-ACTIVE-per-test-case unique index (an IntegrityError
        # surfaced to the user) or, where that index could not be created, left two
        # ACTIVE rows. Same BEGIN IMMEDIATE pattern as create_regression_suite_with_lineage.
        await conn.execute("BEGIN IMMEDIATE")
        prior = await conn.execute(
            "SELECT id, version FROM executable_test_definitions "
            "WHERE project_id=? AND tc_entity_id=? AND status='ACTIVE'",
            (project_id, tc_entity_id),
        )
        prior_row = await prior.fetchone()
        next_version = (prior_row["version"] + 1) if prior_row else 1
        if prior_row:
            await conn.execute(
                "UPDATE executable_test_definitions SET status='SUPERSEDED' WHERE id=?",
                (prior_row["id"],),
            )
        cur = await conn.execute("""
            INSERT INTO executable_test_definitions
                (project_id, tc_entity_id, job_id, tc_id, steps_json, environment_binding,
                 version, status, approved_by, approved_at, force_fail_step, force_fail_message)
            VALUES (?,?,?,?,?,?,?,'ACTIVE',?,?,?,?)
        """, (project_id, tc_entity_id, job_id, tc_id, json.dumps(steps), environment_binding,
              next_version, approved_by, now, force_fail_step, force_fail_message))
        await conn.commit()
        return {
            "id": cur.lastrowid, "project_id": project_id, "tc_entity_id": tc_entity_id,
            "job_id": job_id, "tc_id": tc_id, "steps": steps, "environment_binding": environment_binding,
            "version": next_version, "status": "ACTIVE", "approved_by": approved_by, "approved_at": now,
            "force_fail_step": force_fail_step, "force_fail_message": force_fail_message,
        }


async def get_active_executable_test_definition(project_id: int, tc_entity_id: str) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM executable_test_definitions WHERE project_id=? AND tc_entity_id=? AND status='ACTIVE'",
            (project_id, tc_entity_id),
        ) as cur:
            row = await cur.fetchone()
            if not row:
                return None
            d = dict(row)
            d["steps"] = json.loads(d.pop("steps_json"))
            return d


async def get_executable_test_definition_by_id(project_id: int, definition_id: int) -> Optional[dict]:
    """One executable_test_definitions row by its own id, steps_json parsed -
    backs the Automation Operations suite inspector's per-test detail view
    (Tests tab -> one test's real steps/test data). project_id-scoped so a
    caller can never fetch another project's definition by guessing an id."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM executable_test_definitions WHERE id=? AND project_id=?",
            (definition_id, project_id),
        ) as cur:
            row = await cur.fetchone()
            if not row:
                return None
            d = dict(row)
            d["steps"] = json.loads(d.pop("steps_json"))
            return d


async def get_active_definition_tc_entity_ids(project_id: int) -> set:
    """Every tc_entity_id with a currently-ACTIVE executable_test_definitions
    row for this project — the Test Repository / Automation Dashboard's
    'Automated' flag is exactly membership in this set, so it always matches
    the same approval-gate truth the execute route itself checks."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        async with conn.execute(
            "SELECT DISTINCT tc_entity_id FROM executable_test_definitions WHERE project_id=? AND status='ACTIVE'",
            (project_id,),
        ) as cur:
            rows = await cur.fetchall()
            return {r[0] for r in rows}


async def create_webhook_source(source_id: str, project_id: int, provider: str,
                                  secret: str, created_by: int) -> dict:
    """Provision one webhook source — the row IS the authorization: its
    project_id/provider are what a valid signature authorizes, never a value
    read from the request body. secret is encrypted at rest via the same
    Fernet key as encrypt_api_key. Raises ValueError if project_id doesn't
    exist, aiosqlite.IntegrityError if source_id is already taken.

    The project-existence check is explicit here rather than relying on the
    schema's own FK constraint: PRAGMA foreign_keys=ON is set only on
    init_db()'s own connection (a SQLite pragma is per-connection, not
    persisted to the file), and every function in this module — including
    this one — opens its own fresh connection via core/repository.py's
    RepositoryRouter (still a plain aiosqlite connection today, one per
    call, no shared session), so the declared FK is not actually enforced
    at runtime. That's a pre-existing gap across this whole file, not
    something to silently paper over in one function; flagged in
    docs/DECISIONS.md (ADR-047) as a real, separate finding."""
    now = time.time()
    # copilot_projects is an IDENTITY-domain table (PostgreSQL once
    # DATABASE_BACKEND_IDENTITY=postgres); the AUTOMATION connection below can
    # only see the stale local SQLite copy, which would reject every project
    # created after the cutover. Check existence through the IDENTITY domain.
    if not await get_project_by_id(project_id):
        raise ValueError(f"project_id {project_id} does not exist")
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            "INSERT INTO webhook_sources (source_id, project_id, provider, secret_encrypted, status, created_by, created_at) "
            "VALUES (?, ?, ?, ?, 'active', ?, ?)",
            (source_id, project_id, provider, encrypt_api_key(secret), created_by, now),
        )
        await conn.commit()
        return {"id": cur.lastrowid, "source_id": source_id, "project_id": project_id, "provider": provider}


async def get_webhook_source(source_id: str) -> Optional[dict]:
    """Returns the source row with both secrets decrypted (current +
    previous, if a rotation is in its grace window), or None if unknown,
    disabled, or its project no longer exists. Caller (app.py) tries the
    current secret first, then the previous one if not expired — never
    trusts anything from the request itself for authorization.

    Checks the project's existence explicitly rather than relying on the
    schema's ON DELETE CASCADE: as create_webhook_source's docstring
    explains, FK enforcement isn't actually active on this connection (or
    any other in this module) since the pragma is per-connection and only
    ever set inside init_db(). Without this check, a deleted project would
    leave its webhook_sources row still 'active' and still authenticating.
    The check goes through the IDENTITY domain (get_project_by_id) rather
    than a SQL JOIN: copilot_projects lives in PostgreSQL once
    DATABASE_BACKEND_IDENTITY=postgres, so a JOIN on this SQLite connection
    only sees a stale local copy and rejected every post-cutover project."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT * FROM webhook_sources WHERE source_id=? AND status='active'", (source_id,)
        )
        row = await cur.fetchone()
    if not row:
        return None
    if not await get_project_by_id(row["project_id"]):
        return None
    d = dict(row)
    d["secret"] = decrypt_api_key(d["secret_encrypted"])
    d["previous_secret"] = (
        decrypt_api_key(d["previous_secret_encrypted"])
        if d.get("previous_secret_encrypted") else None
    )
    return d


async def rotate_webhook_source_secret(source_id: str, new_secret: str, grace_period_seconds: int) -> bool:
    """Current secret becomes the previous secret (valid for grace_period_seconds
    more), new_secret becomes current. Returns False if source_id doesn't exist."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("SELECT secret_encrypted FROM webhook_sources WHERE source_id=?", (source_id,))
        row = await cur.fetchone()
        if not row:
            return False
        await conn.execute(
            "UPDATE webhook_sources SET secret_encrypted=?, previous_secret_encrypted=?, previous_secret_expires_at=? "
            "WHERE source_id=?",
            (encrypt_api_key(new_secret), row["secret_encrypted"], time.time() + grace_period_seconds, source_id),
        )
        await conn.commit()
        return True


async def touch_webhook_source(source_id: str) -> None:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("UPDATE webhook_sources SET last_used_at=? WHERE source_id=?", (time.time(), source_id))
        await conn.commit()


async def claim_webhook_event(source_id: str, delivery_id: str, provider: str, project_id: int,
                                tc_id: str, run_id: str, result: str,
                                stale_processing_seconds: int = 300) -> dict:
    """The idempotency + lifecycle gate. Tries to insert a new PROCESSING row
    for (source_id, delivery_id). On success: {"claimed": True, "retry": False,
    "kg_applied": False, "kb_applied": False} — caller should perform the
    mutation and then call mark_webhook_event_processed or
    mark_webhook_event_failed. On a duplicate:
      - existing state PROCESSED -> {"claimed": False} — caller returns an
        idempotent success without re-mutating.
      - existing state FAILED, or PROCESSING older than stale_processing_seconds
        (a prior attempt crashed before reaching a terminal state) ->
        {"claimed": True, "retry": True, "kg_applied": <bool>, "kb_applied":
        <bool>} — caller re-attempts the mutation for real. kg_applied
        reflects whether THIS delivery's KG counter increment already landed
        on a prior attempt (set via mark_webhook_event_kg_applied) — if True,
        the caller must skip re-incrementing the KG counters on this retry.
        kb_applied is the same idea for the separate KB confidence-update
        step (set via mark_webhook_event_kb_applied) — that blend is NOT
        idempotent (it reads the KB's current confidence fresh each call), so
        skipping it when already applied isn't just an optimization, it's
        required for correctness (see app.py::execution_webhook and this
        file's kg_applied/kb_applied migration comment).
      - existing state PROCESSING and still fresh -> {"claimed": False, "in_flight": True}
        — a concurrent delivery of the same event is already being handled;
        caller returns 409 rather than racing it."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        try:
            await conn.execute(
                "INSERT INTO execution_webhook_events "
                "(source_id, delivery_id, provider, project_id, tc_id, run_id, result, state, received_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'PROCESSING', ?)",
                (source_id, delivery_id, provider, project_id, tc_id, run_id, result, now),
            )
            await conn.commit()
            return {"claimed": True, "retry": False, "kg_applied": False, "kb_applied": False}
        except aiosqlite.IntegrityError:
            pass  # (source_id, delivery_id) already exists — fall through to the retry/duplicate logic below

        cur = await conn.execute(
            "SELECT state, received_at, kg_applied, kb_applied FROM execution_webhook_events "
            "WHERE source_id=? AND delivery_id=?",
            (source_id, delivery_id),
        )
        existing = await cur.fetchone()
        if existing is None:
            # Lost a race with a concurrent insert between the failed INSERT above and this
            # SELECT — treat as in-flight, same as the fresh-PROCESSING case below.
            return {"claimed": False, "in_flight": True}

        if existing["state"] == "PROCESSED":
            return {"claimed": False}

        if existing["state"] in ("FAILED", "PROCESSING"):
            # The reclaim itself must be atomic, not just the initial insert: the
            # WHERE clause re-checks state at UPDATE time (not the SELECT above),
            # so if two concurrent retries both saw state='FAILED' in their own
            # SELECT, only the one whose UPDATE actually runs first flips the row
            # (and its own WHERE match) — the second UPDATE re-evaluates against
            # the now-fresh 'PROCESSING'/received_at the first one just set, so
            # its WHERE no longer matches and rowcount is 0. Without this, two
            # concurrent reclaims of the same FAILED delivery would both get
            # retry=True and both re-run the mutation.
            stale_cutoff = now - stale_processing_seconds
            cur2 = await conn.execute(
                "UPDATE execution_webhook_events SET state='PROCESSING', retry_count=retry_count+1, received_at=? "
                "WHERE source_id=? AND delivery_id=? AND (state='FAILED' OR (state='PROCESSING' AND received_at<?))",
                (now, source_id, delivery_id, stale_cutoff),
            )
            await conn.commit()
            if cur2.rowcount > 0:
                # kg_applied/kb_applied are read from the SELECT above, not
                # re-read after the UPDATE — the UPDATE only touches
                # state/retry_count/received_at, and only this row's own
                # single owner (serialized by the PROCESSING state itself)
                # can ever set either flag, so the values this call just won
                # the race to reclaim are still current.
                return {
                    "claimed": True, "retry": True,
                    "kg_applied": bool(existing["kg_applied"]),
                    "kb_applied": bool(existing["kb_applied"]),
                }
            # Lost the reclaim race — re-check the current state rather than assume
            # in_flight, since the winner may have already finished (PROCESSED).
            cur3 = await conn.execute(
                "SELECT state FROM execution_webhook_events WHERE source_id=? AND delivery_id=?",
                (source_id, delivery_id),
            )
            final_row = await cur3.fetchone()
            if final_row and final_row["state"] == "PROCESSED":
                return {"claimed": False}
            return {"claimed": False, "in_flight": True}

        return {"claimed": False, "in_flight": True}


async def mark_webhook_event_kg_applied(source_id: str, delivery_id: str) -> None:
    """Records that THIS delivery's KG counter mutation has landed — called
    immediately after the (now-raising, see graph.py's KGWriteError) KG write
    returns successfully, before the separate KB confidence-update step runs.
    If a later step then fails and the event is retried, claim_webhook_event's
    kg_applied flag tells the caller not to redo the KG increment."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute(
            "UPDATE execution_webhook_events SET kg_applied=1 WHERE source_id=? AND delivery_id=?",
            (source_id, delivery_id),
        )
        await conn.commit()


async def mark_webhook_event_kb_applied(source_id: str, delivery_id: str) -> None:
    """Records that THIS delivery's KB confidence-update step has run —
    called after that step completes (whether or not it actually found a
    kb_entry_id/existing entry to blend into; the point is the step was
    attempted for this delivery, not that a write specifically happened).
    Unlike the KG counter increment, the KB blend
    (`0.7*old_confidence + 0.3*pass_rate`) is NOT idempotent — old_confidence
    is read fresh from the KB file on every call, so re-running an
    already-succeeded blend on retry would blend the already-blended value a
    second time. If mark_webhook_event_processed itself then fails and the
    event is retried, claim_webhook_event's kb_applied flag tells the caller
    to skip this step entirely rather than re-run it."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute(
            "UPDATE execution_webhook_events SET kb_applied=1 WHERE source_id=? AND delivery_id=?",
            (source_id, delivery_id),
        )
        await conn.commit()


async def mark_webhook_event_processed(source_id: str, delivery_id: str) -> None:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute(
            "UPDATE execution_webhook_events SET state='PROCESSED', processed_at=? WHERE source_id=? AND delivery_id=?",
            (time.time(), source_id, delivery_id),
        )
        await conn.commit()


async def mark_webhook_event_failed(source_id: str, delivery_id: str, error_message: str) -> None:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute(
            "UPDATE execution_webhook_events SET state='FAILED', error_message=?, processed_at=? "
            "WHERE source_id=? AND delivery_id=?",
            (error_message[:2000], time.time(), source_id, delivery_id),
        )
        await conn.commit()


async def record_webhook_rejection(source_id: str, provider: str, project_id: Optional[int],
                                     reject_reason: str) -> None:
    """A payload that failed schema/lookup validation AFTER signature
    verification succeeded — i.e. from an authenticated but misbehaving
    source, never from an unauthenticated caller (see claim_webhook_event's
    docstring on why auth failures never reach this table). delivery_id is
    intentionally left '' here since a malformed payload may not have parsed
    one yet; the partial unique index excludes empty delivery_id so repeated
    rejections from the same source never collide."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute(
            "INSERT INTO execution_webhook_events "
            "(source_id, provider, project_id, state, reject_reason, received_at) "
            "VALUES (?, ?, ?, 'REJECTED', ?, ?)",
            (source_id, provider, project_id, reject_reason, time.time()),
        )
        await conn.commit()


async def create_execution_run(run_id: str, project_id: int, tc_entity_id: str, job_id: str,
                                 tc_id: str, environment: str, oracle_release: str, adapter: str,
                                 triggered_by: int, release_phase: Optional[str] = None) -> dict:
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("""
            INSERT INTO execution_runs
                (run_id, project_id, tc_entity_id, job_id, tc_id, environment, oracle_release,
                 adapter, started_at, overall_status, triggered_by, release_phase)
            VALUES (?,?,?,?,?,?,?,?,?,'RUNNING',?,?)
        """, (run_id, project_id, tc_entity_id, job_id, tc_id, environment, oracle_release,
              adapter, now, triggered_by, release_phase))
        await conn.commit()
    return {"run_id": run_id, "project_id": project_id, "tc_entity_id": tc_entity_id,
            "started_at": now, "overall_status": "RUNNING", "release_phase": release_phase}


async def set_run_suite_run_id(run_id: str, suite_run_id: str) -> None:
    """Tags one execution_runs row with its parent suite run immediately after
    creation — complete_execution_run() only ever rewrites terminal-status
    columns, so this value survives untouched to completion."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("UPDATE execution_runs SET suite_run_id=? WHERE run_id=?", (suite_run_id, run_id))
        await conn.commit()


async def set_run_suite_id(run_id: str, suite_id: int) -> None:
    """Tags one execution_runs row with the automation_suites row it belongs to,
    persisting past what suite_run_id/automation_suites.last_run_id retain (see the
    suite_id migration note above) so get_suite_pass_rate_trend() can find every
    historical run for a suite, not just its most recent one."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("UPDATE execution_runs SET suite_id=? WHERE run_id=?", (suite_id, run_id))
        await conn.commit()


async def complete_execution_run(run_id: str, overall_status: str, page_url: str = "",
                                   observed_message: str = "", failure_classification: Optional[str] = None,
                                   failure_classification_source: str = "SYSTEM",
                                   trace_path: str = "", log_path: str = "",
                                   data_context: Optional[dict] = None) -> None:
    """Terminal update for one run — execution_runs stays append-only across
    DIFFERENT runs (a new run_id per execution), but each run's own row is
    legitimately mutated exactly once here to record its outcome."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("""
            UPDATE execution_runs SET
                completed_at=?, overall_status=?, page_url=?, observed_message=?,
                failure_classification=?, failure_classification_source=?,
                trace_path=?, log_path=?, data_context_json=?
            WHERE run_id=?
        """, (time.time(), overall_status, page_url, observed_message, failure_classification,
              failure_classification_source, trace_path, log_path,
              json.dumps(data_context or {}), run_id))
        await conn.commit()


async def get_execution_run(run_id: str, *, scope=None) -> Optional[dict]:
    """With ``scope`` (SEC-040), a run of another project reads as None."""
    sql, params = "SELECT * FROM execution_runs WHERE run_id=?", (run_id,)
    if scope is not None:
        sql += " AND project_id=?"
        params = (run_id, _scope_pid(scope, operation="get_execution_run"))
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(sql, params) as cur:
            row = await cur.fetchone()
            if not row:
                return None
            d = dict(row)
            d["data_context"] = json.loads(d.pop("data_context_json") or "{}")
            return d


async def create_execution_step(run_id: str, step_no: int, action: str, target_description: str,
                                  status: str, started_at: float, completed_at: float,
                                  error_message: str = "", screenshot_path: str = "",
                                  page_url: str = "") -> None:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("""
            INSERT INTO execution_steps
                (run_id, step_no, action, target_description, status, started_at,
                 completed_at, error_message, screenshot_path, page_url)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (run_id, step_no, action, target_description, status, started_at,
              completed_at, error_message, screenshot_path, page_url))
        await conn.commit()


async def get_execution_steps(run_id: str, *, scope=None) -> list:
    """With ``scope`` (SEC-040), steps of a run in another project read as []."""
    sql, params = "SELECT * FROM execution_steps WHERE run_id=? ORDER BY step_no", (run_id,)
    if scope is not None:
        sql = ("SELECT s.* FROM execution_steps s JOIN execution_runs r ON r.run_id = s.run_id "
               "WHERE s.run_id=? AND r.project_id=? ORDER BY s.step_no")
        params = (run_id, _scope_pid(scope, operation="get_execution_steps"))
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]


# ── Automation suites (Phase 5) ─────────────────────────────────────────────────

async def create_automation_suite(project_id: int, name: str, description: str,
                                    scope_label: str, test_definition_ids: list) -> dict:
    """test_definition_ids: executable_test_definitions.id values (must already be
    ACTIVE — caller's responsibility, same trust boundary as create_execution_run
    reusing an already-approved definition)."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "INSERT INTO automation_suites (project_id, name, description, scope_label, created_at) "
            "VALUES (?,?,?,?,?)",
            (project_id, name, description, scope_label, now),
        )
        suite_id = cur.lastrowid
        for td_id in test_definition_ids:
            await conn.execute(
                "INSERT OR IGNORE INTO automation_suite_members (suite_id, test_definition_id) VALUES (?,?)",
                (suite_id, td_id),
            )
        await conn.commit()
        return {"id": suite_id, "project_id": project_id, "name": name,
                "description": description, "scope_label": scope_label, "created_at": now}


async def get_automation_suites(project_id: int) -> list:
    """Each suite row gets test_count (live member count) and, when the suite has
    been run at least once (last_run_id set), a real pass/fail/blocked rollup for
    that specific run via test_execution_records.run_id -> execution_runs.suite_run_id
    — not an all-time rollup, so 'Latest Result' reflects the most recent run only."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_suites WHERE project_id=? ORDER BY created_at", (project_id,)
        ) as cur:
            suites = [dict(r) for r in await cur.fetchall()]
        for suite in suites:
            async with conn.execute(
                "SELECT COUNT(*) AS c FROM automation_suite_members WHERE suite_id=?", (suite["id"],)
            ) as cur:
                row = await cur.fetchone()
                suite["test_count"] = row["c"] if row else 0
            suite["last_run"] = None
            suite["last_result"] = None
            suite["execution_evidence"] = "NOT_YET_RUN"
            if suite.get("last_run_id"):
                async with conn.execute("""
                    SELECT SUM(CASE WHEN t.result='pass' THEN 1 ELSE 0 END) AS passed,
                           SUM(CASE WHEN t.result='fail' THEN 1 ELSE 0 END) AS failed,
                           SUM(CASE WHEN t.result='blocked' THEN 1 ELSE 0 END) AS blocked,
                           COUNT(*) AS total, MAX(t.executed_at) AS last_run
                    FROM test_execution_records t
                    JOIN execution_runs r ON r.run_id = t.run_id
                    WHERE r.suite_run_id = ?
                """, (suite["last_run_id"],)) as cur2:
                    rollup = await cur2.fetchone()
                    if rollup and rollup["total"]:
                        suite["last_run"] = rollup["last_run"]
                        suite["last_result"] = {
                            "passed": rollup["passed"] or 0, "failed": rollup["failed"] or 0,
                            "blocked": rollup["blocked"] or 0, "total": rollup["total"],
                        }
                suite["execution_evidence"] = await _derive_execution_evidence(
                    conn, suite["last_run_id"], str(project_id)
                )
        return suites


_EVIDENCE_REQUIRED_ADAPTER = "playwright_fusion_v1"


def _environment_approved_for_evidence(profile: Optional[dict]) -> bool:
    """Third follow-up review item #2 — an independently hash-verified
    execution artifact still does not prove the run happened against an
    environment anyone actually approved for real Oracle execution. Mirrors
    core.capability_gate.authorize_execution's own is_active/
    approval_expires_at checks (never a parallel, independently-drifting
    policy) and adds two things that gate doesn't need for its own purpose:
    an explicit approval_owner_id requirement (a profile can be created,
    left is_active=1 with no expiry, and never actually be approved by
    anyone — capability_gate's expiry check alone would pass that), and an
    exact allowed_adapter match against the one real adapter this codebase
    runs (an environment provisioned for a blank/different adapter must
    never back evidence for a playwright_fusion_v1 run just because it
    happens to be active and unexpired)."""
    if not profile:
        return False
    if not profile.get("is_active"):
        return False
    if not profile.get("approval_owner_id"):
        return False
    expires_at = profile.get("approval_expires_at")
    if expires_at and time.time() > expires_at:
        return False
    if profile.get("allowed_adapter") != _EVIDENCE_REQUIRED_ADAPTER:
        return False
    return True


async def _derive_execution_evidence(conn, suite_run_id: str, project_id: str = "") -> str:
    """Packet 1G requirement #11, tightened twice by follow-up review
    requirement #4 (both passes) — the original version treated "real
    adapter + a non-blank trace_path" as sufficient for
    REAL_EXECUTION_EVIDENCE. First tightening added terminal-status and a
    non-blank execution_steps.screenshot_path requirement. Second
    tightening: a non-blank trace_path/screenshot_path is STILL only a
    database column reference — it does not prove the referenced file
    exists, is unmodified, or was ever governed evidence. This function now
    additionally requires genuine verification through
    core.evidence_service (Wave 2 Packet 2.6/ADR-062's content-addressed,
    hash-verified evidence store) before ever returning
    REAL_EXECUTION_EVIDENCE: every run must have at least one verified
    evidence_metadata row (artifact exists on disk AND its SHA-256 matches
    the hash recorded at write time). If the evidence-metadata service is
    disabled (ENABLE_EVIDENCE_METADATA_SERVICE=false, the default — no
    verifiable record exists anywhere for ANY run in that case) or a run
    has no verified evidence row, this now returns REAL_EXECUTION_ATTEMPT
    — a real, terminal, PASSED run IS real signal, but its artifact
    reference is not independently verified, and the state name/label
    must say so rather than implying confirmed evidence it cannot back up.

    NOT_YET_RUN: no run rows at all.
    MOCK_SIMULATION: every contributing run used the mock adapter (never
      counted as validation evidence, no matter how many tests it ran or
      what they reported).
    UNKNOWN_ADAPTER_NOT_EVIDENCE: mixed adapters (some mock, some real), or
      an adapter string this function doesn't recognize — fails closed
      rather than guessing which one to trust.
    REAL_EXECUTION_ATTEMPT: every run used the real adapter, but at least
      one of: not yet terminal, no trace_path/screenshot_path recorded, OR
      the evidence-metadata service is disabled / could not verify an
      artifact for every run — a recorded evidence REFERENCE whose
      artifact verification is not established.
    REAL_EXECUTION_FAILURE: every run used the real adapter and every run
      IS terminal, but at least one run's overall_status is FAILED, ERROR,
      or ABORTED — this is real, meaningful evidence (the release-impacted
      path was actually exercised against Oracle Fusion and did not pass),
      kept explicitly distinct from REAL_EXECUTION_EVIDENCE so a failure is
      never silently folded into a state whose name implies success.
    REAL_EXECUTION_EVIDENCE: every run used the real adapter, every run is
      terminal with overall_status='PASSED', every run has a non-blank
      trace_path, every run has a non-blank execution_steps.screenshot_path,
      every run has at least one evidence_metadata row that
      core.evidence_service.verify_evidence() confirms — artifact present
      on disk, hash matches — right now, not merely at write time, AND
      every run's environment_profiles row (matched by
      execution_runs.environment, the same lookup app.py::run_execution_job
      uses to resolve a real environment binding) is active, has been
      explicitly approved (approval_owner_id set) and not expired, and has
      allowed_adapter='playwright_fusion_v1' — a hash-verified artifact
      alone does not prove the run happened against an approved
      environment/profile (third follow-up review item #2); any missing or
      unapproved environment mapping falls back to REAL_EXECUTION_ATTEMPT,
      same as an unverified artifact."""
    async with conn.execute(
        "SELECT run_id, adapter, trace_path, completed_at, overall_status, environment "
        "FROM execution_runs WHERE suite_run_id=?",
        (suite_run_id,),
    ) as cur:
        rows = await cur.fetchall()
    return await _classify_execution_rows(conn, [dict(r) for r in rows], project_id,
                                           label=suite_run_id)


async def _classify_execution_rows(conn, rows: list, project_id: str = "", label: str = "") -> str:
    """The exact 6-state rule set documented on `_derive_execution_evidence()` above,
    factored out so it can be applied to an arbitrary row set — a whole suite-run
    batch (the original caller) or a single execution_runs row (one test's latest
    run, used by `get_suite_evidence_distribution()` to classify suite members
    individually rather than as one all-or-nothing batch verdict). Behavior for the
    original batch call site is unchanged: this is the same logic, not a rewrite."""
    if not rows:
        return "NOT_YET_RUN"
    adapters = {r["adapter"] for r in rows}
    if adapters == {"mock_v1"}:
        return "MOCK_SIMULATION"
    if adapters != {"playwright_fusion_v1"}:
        return "UNKNOWN_ADAPTER_NOT_EVIDENCE"

    if any(r["completed_at"] is None or r["overall_status"] == "RUNNING" for r in rows):
        return "REAL_EXECUTION_ATTEMPT"
    if any(r["overall_status"] in ("FAILED", "ERROR", "ABORTED") for r in rows):
        return "REAL_EXECUTION_FAILURE"
    if any(r["overall_status"] != "PASSED" for r in rows):
        return "REAL_EXECUTION_ATTEMPT"  # unrecognized terminal status — fails closed, not treated as evidence
    if not all((r["trace_path"] or "").strip() for r in rows):
        return "REAL_EXECUTION_ATTEMPT"

    run_ids = [r["run_id"] for r in rows]
    placeholders = ",".join("?" for _ in run_ids)
    async with conn.execute(
        f"SELECT run_id, COUNT(*) AS c FROM execution_steps "
        f"WHERE run_id IN ({placeholders}) AND screenshot_path != '' GROUP BY run_id",
        tuple(run_ids),
    ) as cur2:
        with_artifacts = {r["run_id"] for r in await cur2.fetchall()}
    if not all(rid in with_artifacts for rid in run_ids):
        return "REAL_EXECUTION_ATTEMPT"  # completed + passed, but no step artifact column populated

    # Real independent verification — never trust the columns alone.
    from core.settings import settings
    if not settings.enable_evidence_metadata_service or not project_id:
        return "REAL_EXECUTION_ATTEMPT"  # no verifiable record can exist — never claim confirmed evidence
    try:
        from core.evidence_service import get_evidence_for_run, verify_evidence
        for rid in run_ids:
            records = await get_evidence_for_run(rid, project_id)
            if not records:
                return "REAL_EXECUTION_ATTEMPT"
            verified_any = False
            for rec in records:
                if await verify_evidence(rec["evidence_id"]):
                    verified_any = True
                    break
            if not verified_any:
                return "REAL_EXECUTION_ATTEMPT"
    except Exception as e:
        logger.warning("_classify_execution_rows: evidence verification failed for %s: %s", label, e)
        return "REAL_EXECUTION_ATTEMPT"  # verification itself failing must never be read as confirmed evidence

    # Third follow-up review item #2 — artifact integrity alone is not
    # release-validation evidence: every run must ALSO resolve to an
    # active, explicitly-approved, unexpired environment profile whose
    # permitted adapter matches. A verified artifact with no/unapproved
    # environment mapping is still only REAL_EXECUTION_ATTEMPT.
    try:
        project_id_int = int(project_id)
    except (TypeError, ValueError):
        return "REAL_EXECUTION_ATTEMPT"
    for r in rows:
        env_name = (r["environment"] or "").strip()
        if not env_name:
            return "REAL_EXECUTION_ATTEMPT"  # no environment mapping recorded for this run
        profile = await get_environment_profile_by_name(project_id_int, env_name)
        if not _environment_approved_for_evidence(profile):
            return "REAL_EXECUTION_ATTEMPT"
    return "REAL_EXECUTION_EVIDENCE"


async def get_automation_suite(project_id: int, suite_id: int) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_suites WHERE id=? AND project_id=?", (suite_id, project_id)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


# Groups automation/runner.py::classify_failure()'s real, deterministic
# per-run classification (FAILURE_CLASSIFICATION_RULES) into the 3 triage
# buckets an operator actually acts on differently. UNKNOWN and any future
# classification this map doesn't recognize fall into "Needs review" —
# never silently folded into one of the 2 named buckets just to avoid an
# empty-looking group.
_FAILURE_CAUSE_GROUPS = {
    "AUTOMATION_LOCATOR": "Mapping issue",
    "AUTOMATION_TIMING": "Mapping issue",
    "ENVIRONMENT": "Environment mismatch",
    "ACCESS_OR_ROLE": "Access or role",
    "CONFIGURATION": "Configuration gap",
    "EXPECTED_BEHAVIOR_CHANGED": "Real failure",
}
_FAILURE_CAUSE_FALLBACK = "Needs review"


async def get_suite_failure_triage(project_id: int, suite_id: int) -> dict:
    """Groups the suite's LAST run's failed/errored/aborted executions by likely
    cause, using the real failure_classification recorded per run
    (automation/runner.py::classify_failure — never a fabricated classifier).
    Returns {"suite_run_id": ..., "groups": [{"cause": ..., "count": ..., "runs": [...]}]}
    or {"suite_run_id": None, "groups": []} if the suite has never run or its last
    run had no failures."""
    suite = await get_automation_suite(project_id, suite_id)
    if not suite or not suite.get("last_run_id"):
        return {"suite_run_id": None, "groups": []}
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("""
            SELECT run_id, tc_id, tc_entity_id, overall_status, failure_classification, observed_message
            FROM execution_runs
            WHERE suite_run_id=? AND overall_status IN ('FAILED','ERROR','ABORTED')
        """, (suite["last_run_id"],)) as cur:
            failed = [dict(r) for r in await cur.fetchall()]
    grouped: dict = {}
    for r in failed:
        cause = _FAILURE_CAUSE_GROUPS.get(r["failure_classification"] or "", _FAILURE_CAUSE_FALLBACK)
        grouped.setdefault(cause, []).append(r)
    groups = [{"cause": cause, "count": len(runs), "runs": runs} for cause, runs in grouped.items()]
    groups.sort(key=lambda g: -g["count"])
    return {"suite_run_id": suite["last_run_id"], "groups": groups}


async def get_suite_evidence_distribution(project_id: int, suite_id: int) -> dict:
    """Classifies each member test's contribution to the suite's LAST run
    INDIVIDUALLY (via _classify_execution_rows on a single-row list), unlike
    get_automation_suites()'s suite["execution_evidence"] which is one all-or-
    nothing verdict across the whole batch. Returns a real distribution across
    the 6 states, e.g. {"REAL_EXECUTION_EVIDENCE": 6, "REAL_EXECUTION_ATTEMPT": 2,
    "MOCK_SIMULATION": 1} — never a fabricated/illustrative count."""
    suite = await get_automation_suite(project_id, suite_id)
    if not suite or not suite.get("last_run_id"):
        return {"suite_run_id": None, "total": 0, "distribution": {}}
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT run_id, adapter, trace_path, completed_at, overall_status, environment "
            "FROM execution_runs WHERE suite_run_id=?",
            (suite["last_run_id"],),
        ) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
        distribution: dict = {}
        for row in rows:
            state = await _classify_execution_rows(conn, [row], str(project_id), label=row["run_id"])
            distribution[state] = distribution.get(state, 0) + 1
    return {"suite_run_id": suite["last_run_id"], "total": len(rows), "distribution": distribution}


_MOCK_EVIDENCE_STATES = {"MOCK_SIMULATION"}
_REAL_EVIDENCE_STATES = {"REAL_EXECUTION_EVIDENCE", "REAL_EXECUTION_ATTEMPT", "REAL_EXECUTION_FAILURE"}


def derive_execution_mode(evidence_distribution: dict) -> str:
    """A truthful Simulated/Live/Mixed badge from the evidence a run actually
    produced (get_suite_evidence_distribution's `distribution` dict), never
    from ENABLE_FUSION_EXECUTION alone — once a real environment is
    attached, runs show Live with no code change here, because the
    classification is entirely evidence-driven. Returns 'NOT_YET_RUN' when
    the distribution is empty (no run yet)."""
    states = set(k for k, v in (evidence_distribution or {}).items() if v)
    has_mock = bool(states & _MOCK_EVIDENCE_STATES)
    has_real = bool(states & _REAL_EVIDENCE_STATES)
    if has_mock and has_real:
        return "MIXED"
    if has_real:
        return "LIVE"
    if has_mock:
        return "SIMULATED"
    return "NOT_YET_RUN"


async def get_suite_pass_rate_trend(project_id: int, suite_id: int, limit: int = 10) -> dict:
    """Real pass-rate-over-time, scoped to runs tagged with this suite via the
    suite_id column (set_run_suite_id — see its migration note above). Only
    covers runs queued through POST .../automation-suites/{id}/run AFTER that
    migration landed; older suite runs have suite_id=NULL and are invisible to
    this query. Returns {"points": [{"suite_run_id","started_at","passed","failed",
    "blocked","total","pass_rate"}], "has_sufficient_history": bool} — the caller
    must render an honest "not enough run history yet" state when
    has_sufficient_history is False rather than drawing a 1-point trend line."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("""
            SELECT suite_run_id, MIN(started_at) AS started_at,
                   SUM(CASE WHEN overall_status='PASSED' THEN 1 ELSE 0 END) AS passed,
                   SUM(CASE WHEN overall_status IN ('FAILED','ERROR','ABORTED') THEN 1 ELSE 0 END) AS failed,
                   SUM(CASE WHEN overall_status NOT IN ('PASSED','FAILED','ERROR','ABORTED') THEN 1 ELSE 0 END) AS blocked,
                   COUNT(*) AS total
            FROM execution_runs
            WHERE project_id=? AND suite_id=? AND suite_run_id IS NOT NULL
            GROUP BY suite_run_id
            ORDER BY started_at DESC
            LIMIT ?
        """, (project_id, suite_id, limit)) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    points = [
        {**r, "pass_rate": round(r["passed"] / r["total"], 4) if r["total"] else None}
        for r in reversed(rows)  # oldest first, for a left-to-right trend line
    ]
    return {"points": points, "has_sufficient_history": len(points) >= 2}


async def get_suite_member_definitions(suite_id: int, *, scope=None) -> list:
    """Each member's full executable_test_definitions row (steps_json parsed) —
    the caller iterates this to fire one real /execute per member, same as a
    single-test run today.

    With ``scope`` (SEC-040), both the suite and each member definition must
    belong to the scope's verified project; anything else reads as []."""
    sql = """
            SELECT d.* FROM executable_test_definitions d
            JOIN automation_suite_members m ON m.test_definition_id = d.id
            WHERE m.suite_id = ? AND d.status='ACTIVE'"""
    params: tuple = (suite_id,)
    if scope is not None:
        pid = _scope_pid(scope, operation="get_suite_member_definitions")
        sql += " AND d.project_id = ? AND m.suite_id IN (SELECT id FROM automation_suites WHERE project_id = ?)"
        params = (suite_id, pid, pid)
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(sql, params) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
            for r in rows:
                r["steps"] = json.loads(r.pop("steps_json"))
            return rows


async def sync_suite_members(suite_id: int, test_definition_ids: list) -> None:
    """Replaces a suite's membership wholesale. Needed because approving a
    test case always creates a NEW executable_test_definitions version and
    supersedes the old one (create_executable_test_definition) — re-running
    the Phase 5 presentation reset script without this would leave existing
    suites pointing at now-SUPERSEDED definition ids forever."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("DELETE FROM automation_suite_members WHERE suite_id=?", (suite_id,))
        for td_id in test_definition_ids:
            await conn.execute(
                "INSERT OR IGNORE INTO automation_suite_members (suite_id, test_definition_id) VALUES (?,?)",
                (suite_id, td_id),
            )
        await conn.commit()


async def set_suite_last_run(suite_id: int, suite_run_id: str, *, scope=None) -> bool:
    """Returns whether a suite row was updated. With ``scope`` (SEC-040), only a
    suite of the scope's verified project is touched."""
    sql, params = "UPDATE automation_suites SET last_run_id=? WHERE id=?", (suite_run_id, suite_id)
    if scope is not None:
        sql += " AND project_id=?"
        params = (suite_run_id, suite_id, _scope_pid(scope, operation="set_suite_last_run"))
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(sql, params)
        await conn.commit()
        return (cur.rowcount or 0) > 0


async def set_run_release_cycle_id(run_id: str, release_cycle_id: int) -> None:
    """Same additive-tagging pattern as set_run_suite_id — tags one execution_runs
    row with the project_release_cycles row it was run for. Called by
    copilot_run_automation_suite when its release_cycle_id param is set; NULL
    (never called) for any run outside a release cycle."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute(
            "UPDATE execution_runs SET release_cycle_id=? WHERE run_id=?", (release_cycle_id, run_id)
        )
        await conn.commit()


async def get_execution_runs_for_release_cycle(release_cycle_id: int) -> list:
    """Every execution_runs row tagged with this cycle (set_run_release_cycle_id),
    newest first — backs the evidence pack's Runs sheet. Empty for a cycle
    whose suite has never been run with a release_cycle_id, or for any run
    from before this migration."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM execution_runs WHERE release_cycle_id=? ORDER BY started_at DESC",
            (release_cycle_id,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]
        await conn.commit()


# ── Quarterly release cycle (project_release_cycles / release_opt_in_decisions) ──
# Pilot-gated in app.py via ENABLE_RELEASE_CYCLE + RELEASE_CYCLE_PILOT_PROJECT_IDS
# — these functions themselves are generic and unaware of the pilot allow-list;
# the gate is enforced once, at the route layer, same as every other feature flag
# in this codebase (core/settings.py's own documented convention).

async def get_release_cycle(project_id: int, release: str) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM project_release_cycles WHERE project_id=? AND release=?",
            (project_id, release),
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def get_release_cycle_by_id(cycle_id: int, *, scope=None) -> Optional[dict]:
    """With ``scope`` (SEC-040), a cycle of another project reads as None."""
    sql, params = "SELECT * FROM project_release_cycles WHERE id=?", (cycle_id,)
    if scope is not None:
        sql += " AND project_id=?"
        params = (cycle_id, _scope_pid(scope, operation="get_release_cycle_by_id"))
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(sql, params) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def create_release_cycle(project_id: int, release: str, test_pod_date: str,
                                 production_date: str, date_source: str = "standard_cohort_a") -> dict:
    now = time.time()
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "INSERT INTO project_release_cycles "
            "(project_id, release, test_pod_date, production_date, date_source, status, created_at, updated_at) "
            "VALUES (?,?,?,?,?,'SETUP',?,?)",
            (project_id, release, test_pod_date, production_date, date_source, now, now),
        )
        await conn.commit()
        return await get_release_cycle_by_id(cur.lastrowid)


# Every column a caller may update through this generic setter — a fail-closed
# allowlist (ValueError on anything else) rather than accepting an arbitrary
# dict of column names, since this writes directly into an f-string SET clause.
_RELEASE_CYCLE_UPDATABLE_FIELDS = {
    "test_pod_date", "production_date", "date_source", "confirmed_by", "confirmed_at",
    "impact_job_id", "suite_id", "last_suite_run_id", "assessment_id", "status",
}


async def update_release_cycle(cycle_id: int, *, scope=None, **fields) -> Optional[dict]:
    """With ``scope`` (SEC-040), only a cycle of the scope's verified project is
    updated; for any other cycle id nothing is written and None is returned."""
    unknown = set(fields) - _RELEASE_CYCLE_UPDATABLE_FIELDS
    if unknown:
        raise ValueError(f"Not an updatable project_release_cycles column: {sorted(unknown)}")
    if scope is not None and not await get_release_cycle_by_id(cycle_id, scope=scope):
        return None
    if not fields:
        return await get_release_cycle_by_id(cycle_id, scope=scope)
    fields["updated_at"] = time.time()
    set_clause = ", ".join(f"{k}=?" for k in fields)
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        await conn.execute(
            f"UPDATE project_release_cycles SET {set_clause} WHERE id=?",
            (*fields.values(), cycle_id),
        )
        await conn.commit()
    return await get_release_cycle_by_id(cycle_id, scope=scope)


_OPT_IN_DECISIONS = {"Adopt", "Defer", "Not applicable"}


async def create_opt_in_decision(release_cycle_id: int, project_id: int, feature_id: str,
                                   decision: str, rationale: str, decided_by: int) -> dict:
    """Append-only insert — release_opt_in_decisions has DB-level triggers that
    reject UPDATE/DELETE outright (see the table's own comment in init_db).
    A changed mind is a new row for the same (release_cycle_id, feature_id);
    get_opt_in_decisions() below resolves the effective (latest) one."""
    if decision not in _OPT_IN_DECISIONS:
        raise ValueError(f"decision must be one of {sorted(_OPT_IN_DECISIONS)}, got {decision!r}")
    now = time.time()
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "INSERT INTO release_opt_in_decisions "
            "(release_cycle_id, project_id, feature_id, decision, rationale, decided_by, decided_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (release_cycle_id, project_id, feature_id, decision, rationale, decided_by, now),
        )
        await conn.commit()
        async with conn.execute(
            "SELECT * FROM release_opt_in_decisions WHERE id=?", (cur.lastrowid,)
        ) as cur2:
            return dict(await cur2.fetchone())


async def get_opt_in_decisions(release_cycle_id: int, *, scope=None) -> list:
    """The EFFECTIVE decision per feature_id — the most recent row for each,
    never averaged or merged across a changed mind. Use
    get_opt_in_decision_history() for the full append-only audit trail.
    With ``scope`` (SEC-040), only decisions of the scope's verified project."""
    sql = "SELECT * FROM release_opt_in_decisions WHERE release_cycle_id=?"
    params: tuple = (release_cycle_id,)
    if scope is not None:
        sql += " AND project_id=?"
        params = (release_cycle_id, _scope_pid(scope, operation="get_opt_in_decisions"))
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(sql + " ORDER BY decided_at", params) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    latest_by_feature: dict = {}
    for row in rows:
        latest_by_feature[row["feature_id"]] = row  # later rows overwrite — rows are ordered oldest-first
    return list(latest_by_feature.values())


# ── Event lead capture (Oracle AI World 2026-10-25, event_leads) ────────────────

async def create_event_lead(full_name: str, company: str, work_email: str, industries: list,
                              pillars: list, modules: list, consent: bool, shown_change_ids: list,
                              campaign_source: str, ip_hash: str) -> dict:
    """Append-only insert — event_leads has DB-level triggers that reject
    UPDATE/DELETE outright (see the table's own comment in init_db)."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "INSERT INTO event_leads "
            "(full_name, company, work_email, industries, pillars, modules, consent, "
            " shown_change_ids, campaign_source, ip_hash, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (full_name, company, work_email, json.dumps(industries), json.dumps(pillars),
             json.dumps(modules), int(bool(consent)), json.dumps(shown_change_ids),
             campaign_source, ip_hash, now),
        )
        await conn.commit()
        async with conn.execute(
            "SELECT * FROM event_leads WHERE id=?", (cur.lastrowid,)
        ) as cur2:
            return dict(await cur2.fetchone())


async def find_recent_duplicate_lead(work_email: str, since: float) -> Optional[dict]:
    """A submission for the same email within the dedup window, or None — lets the
    route treat a double-tap as the same lead instead of creating a second row."""
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM event_leads WHERE work_email=? AND created_at>=? "
            "ORDER BY created_at DESC LIMIT 1",
            (work_email, since),
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def get_event_leads(since: float = 0) -> list:
    """All captured leads, oldest first — used by the privileged CSV export route."""
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM event_leads WHERE created_at>=? ORDER BY created_at",
            (since,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


# ── Marketing site lead capture (2026-11-25, marketing_leads) ──────────────────

async def create_marketing_lead(work_email: str, source_page: str, ip_hash: str) -> dict:
    now = time.time()
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "INSERT INTO marketing_leads (work_email, source_page, ip_hash, created_at) "
            "VALUES (?,?,?,?)",
            (work_email, source_page, ip_hash, now),
        )
        await conn.commit()
        async with conn.execute(
            "SELECT * FROM marketing_leads WHERE id=?", (cur.lastrowid,)
        ) as cur2:
            return dict(await cur2.fetchone())


async def find_recent_duplicate_marketing_lead(work_email: str, since: float) -> Optional[dict]:
    """Same double-tap dedup pattern as find_recent_duplicate_lead (event booth)."""
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM marketing_leads WHERE work_email=? AND created_at>=? "
            "ORDER BY created_at DESC LIMIT 1",
            (work_email, since),
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def mark_marketing_lead_notified(lead_id: int) -> None:
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        await conn.execute("UPDATE marketing_leads SET notified=1 WHERE id=?", (lead_id,))
        await conn.commit()


async def get_marketing_leads(since: float = 0) -> list:
    """All captured homepage leads, oldest first."""
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM marketing_leads WHERE created_at>=? ORDER BY created_at",
            (since,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_opt_in_decision_history(release_cycle_id: int) -> list:
    """Every decision ever recorded for this cycle, oldest first — the full
    audit trail for the evidence pack (Phase 6), unlike get_opt_in_decisions()'s
    latest-only view."""
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM release_opt_in_decisions WHERE release_cycle_id=? ORDER BY decided_at",
            (release_cycle_id,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def count_active_executable_definitions(project_id: int) -> int:
    """Used by core/release_cycle.py::compute_setup_checklist() — a plain
    existence check (>0), not the per-tc_entity_id resolution
    find_active_executable_definitions_for_tc_entities() below does."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        async with conn.execute(
            "SELECT COUNT(*) FROM executable_test_definitions WHERE project_id=? AND status='ACTIVE'",
            (project_id,),
        ) as cur:
            row = await cur.fetchone()
            return row[0] if row else 0


# ── Impact-job -> regression-suite lineage (Wave 3 Packet 1G, ADR-085) ──────

async def find_active_executable_definitions_for_tc_entities(
    project_id: int, tc_entity_ids: list,
) -> dict:
    """The repository-boundary resolution point (Packet 1G requirement #3
    and #5): turns a list of KG tc_entity_ids into the subset that has an
    ACTIVE executable_test_definitions row IN THIS PROJECT — the
    `project_id=?` predicate is in the SQL itself, not a filter applied
    after a broader read, so a tc_entity_id belonging to another project
    can never resolve here regardless of what a caller passes in. Returns
    {tc_entity_id: {id, version, tc_id, job_id}} — only entries that
    actually resolved; a tc_entity_id with no matching row is simply
    absent from the returned dict (the caller classifies that as
    "no active automation," never as an error)."""
    if not tc_entity_ids:
        return {}
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        placeholders = ",".join("?" for _ in tc_entity_ids)
        async with conn.execute(f"""
            SELECT id, tc_entity_id, version, tc_id, job_id
            FROM executable_test_definitions
            WHERE project_id=? AND status='ACTIVE' AND tc_entity_id IN ({placeholders})
        """, (project_id, *tc_entity_ids)) as cur:
            rows = await cur.fetchall()
    return {r["tc_entity_id"]: {"id": r["id"], "version": r["version"],
                                 "tc_id": r["tc_id"], "job_id": r["job_id"]} for r in rows}


async def get_regression_suite_lineage(impact_job_id: str, project_id: int) -> Optional[dict]:
    """Follow-up review requirement #7 — scoped by BOTH impact_job_id AND
    project_id, not impact_job_id alone. impact_job_id is already globally
    UNIQUE (at most one lineage row can exist for it across every project,
    by construction), so this project_id check can never change which row
    matches — it exists as a defense-in-depth guard: if a row somehow
    exists under a DIFFERENT project_id than the caller is scoped to
    (impossible today given how the row is created, but never assumed),
    this returns None exactly as if no row existed, rather than the
    caller's own project_id match check being the only thing standing
    between a coding mistake and a cross-project lineage leak."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM impact_regression_suite_lineage WHERE impact_job_id=? AND project_id=?",
            (impact_job_id, project_id),
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


class StalePreviewError(ValueError):
    """Raised by create_regression_suite_with_lineage() when a selected
    tc_entity_id no longer resolves to an ACTIVE executable definition in
    this project at commit time — the reviewer's approval targeted a
    preview that is no longer accurate. No rows are left behind."""


class UnvalidatedRegressionSuiteContextError(ValueError):
    """Second follow-up review requirement #6 — raised by
    create_regression_suite_with_lineage() when project_id, impact_job_id,
    or approved_by does not resolve to a real row through its OWN
    repository, checked here at the persistence boundary itself rather
    than trusted as pre-validated by whichever caller happens to invoke
    this function. impact_regression_suite_lineage deliberately carries no
    cross-domain FK (job_history is JOBS, copilot_projects/users are
    IDENTITY — ADR-085's own stated reason), so this function-level check
    is the only enforcement of "these ids are real" that does not depend
    on the current HTTP route's own authorization already having run."""


async def _validate_regression_suite_write_context(project_id: int, impact_job_id: str, approved_by: int) -> None:
    """Cross-domain existence/consistency checks, read-only, run BEFORE
    the AUTOMATION-domain write transaction opens (so a failure here never
    holds that connection/lock at all). Never trusts the HTTP route to
    have already done this — a future caller (a script, a batch job, a
    different mesh capability) that reaches this function without going
    through app.py's _load_authorized_completed_impact_job must still be
    stopped from persisting a lineage row against a project, job, or
    approver that does not genuinely exist or does not genuinely match."""
    project = await get_project_by_id(project_id)
    if not project:
        raise UnvalidatedRegressionSuiteContextError(f"project_id {project_id} does not exist.")

    job = await get_job_by_id(impact_job_id)
    if not job or job.get("job_type") != "impact_analysis":
        raise UnvalidatedRegressionSuiteContextError(f"impact_job_id {impact_job_id!r} is not a real impact-analysis job.")
    if job.get("status") != "complete":
        raise UnvalidatedRegressionSuiteContextError(f"impact_job_id {impact_job_id!r} has not completed.")
    if job.get("project_id") != project_id:
        raise UnvalidatedRegressionSuiteContextError(
            f"impact_job_id {impact_job_id!r} does not belong to project_id {project_id}."
        )

    approver = await get_user_by_id(approved_by)
    if not approver:
        raise UnvalidatedRegressionSuiteContextError(f"approved_by user id {approved_by} does not exist.")


async def create_regression_suite_with_lineage(
    project_id: int, impact_job_id: str, name: str, description: str,
    selected_tc_entity_ids: list, reviewed_definitions: dict,
    preview_hash: str, selected_ids_hash: str, approval_context_hash: str,
    selection_reason_json: str, excluded_json: str, approved_by: int,
) -> dict:
    """Packet 1G requirement #6, tightened by the follow-up review's
    requirement #1 — ONE transaction, opened with BEGIN IMMEDIATE (not
    aiosqlite's default deferred transaction) so the ACTIVE-definition
    re-read below is taken under the write lock, closing a race where a
    concurrent create_executable_test_definition() call could flip the
    ACTIVE row between this function's read and its write.

    `reviewed_definitions` is the EXACT {tc_entity_id: {"id": int,
    "version": int}} snapshot the reviewer's preview showed (passed by
    core/regression_suite_lineage.py, itself freshly re-derived — never the
    original stale preview object). Re-resolving to whichever definition
    happens to be ACTIVE right now is NOT sufficient on its own: a
    definition can be superseded and immediately re-approved (a brand-new
    ACTIVE row, same tc_entity_id, id+version both changed) between preview
    and commit, and a plain "is there an ACTIVE row" check would silently
    accept the NEW one — a materially different definition than what the
    reviewer actually reviewed. Every resolved row's id AND version must
    exactly equal the reviewed snapshot; any mismatch (superseded,
    re-approved, or genuinely gone) rolls back the whole transaction and
    raises StalePreviewError — no suite, no members, no lineage row
    survives a partial or substituted match.

    Second follow-up review requirement #6 — before any of the above,
    validates project_id/impact_job_id/approved_by each resolve through
    their OWN repository (see _validate_regression_suite_write_context) —
    this guarantee no longer depends solely on the calling HTTP route
    having already checked it.

    Raises aiosqlite.IntegrityError (uncaught here — the caller,
    core/regression_suite_lineage.py, is responsible for catching it and
    deciding idempotent-200 vs conflict-409 by comparing hashes against the
    now-existing row) if impact_job_id's UNIQUE constraint is hit.

    Deliberately does NOT set `PRAGMA foreign_keys=ON` on this connection
    (found and fixed during the third follow-up review's required live
    browser walkthrough — item #3 — which is exactly the kind of gap an
    automated suite running against an isolated, identity=sqlite temp DB
    can't surface). automation_suites.project_id declares
    `REFERENCES copilot_projects(id)`, a table that predates ADR-055's
    IDENTITY cutover to real PostgreSQL: with the flag on, every insert
    here is checked against the LOCAL, permanently-empty SQLite
    copilot_projects table (real projects live only in Postgres now) and
    fails with a bare FOREIGN KEY constraint IntegrityError for every real
    project in this environment — a 500, not a controlled error. The
    invariants that PRAGMA would have protected are already enforced at
    the application layer: project/job/approver existence by
    _validate_regression_suite_write_context() just above, and exact
    executable-definition id+version match by the mismatched-check right
    below, inside this SAME transaction. See impact_regression_suite_lineage's
    own schema comment, which already avoids any cross-domain FK for
    precisely this reason — this fix brings automation_suites' write path
    in line with that same awareness rather than introducing a new
    special case."""
    await _validate_regression_suite_write_context(project_id, impact_job_id, approved_by)
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA busy_timeout=8000")
        try:
            await conn.execute("BEGIN IMMEDIATE")

            placeholders = ",".join("?" for _ in selected_tc_entity_ids)
            async with conn.execute(f"""
                SELECT id, tc_entity_id, version FROM executable_test_definitions
                WHERE project_id=? AND status='ACTIVE' AND tc_entity_id IN ({placeholders})
            """, (project_id, *selected_tc_entity_ids)) as cur:
                resolved_rows = await cur.fetchall()
            resolved_by_tc = {r["tc_entity_id"]: {"id": r["id"], "version": r["version"]} for r in resolved_rows}

            mismatched = []
            for tc in selected_tc_entity_ids:
                reviewed = reviewed_definitions.get(tc)
                current = resolved_by_tc.get(tc)
                if not reviewed or not current:
                    mismatched.append(tc)
                elif current["id"] != reviewed["id"] or current["version"] != reviewed["version"]:
                    mismatched.append(tc)
            if mismatched:
                # Rollback happens once, in the single except-Exception clause
                # below (StalePreviewError propagates through it too) — no
                # need for a second rollback call here.
                raise StalePreviewError(
                    f"{len(mismatched)} selected test case(s) no longer match the ACTIVE executable "
                    f"definition (id/version) the reviewer's preview showed — the preview is stale."
                )

            cur = await conn.execute(
                "INSERT INTO automation_suites (project_id, name, description, scope_label, created_at) "
                "VALUES (?,?,?,?,?)",
                (project_id, name, description, "regression_suite", now),
            )
            suite_id = cur.lastrowid
            for defn in resolved_by_tc.values():
                await conn.execute(
                    "INSERT OR IGNORE INTO automation_suite_members (suite_id, test_definition_id) VALUES (?,?)",
                    (suite_id, defn["id"]),
                )
            await conn.execute("""
                INSERT INTO impact_regression_suite_lineage
                    (impact_job_id, project_id, automation_suite_id, preview_hash,
                     selected_ids_hash, approval_context_hash, selection_reason_json,
                     excluded_json, approved_by, approved_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)
            """, (impact_job_id, project_id, suite_id, preview_hash, selected_ids_hash,
                  approval_context_hash, selection_reason_json, excluded_json, approved_by, now))
            await conn.execute("COMMIT")
        except Exception:
            # Covers StalePreviewError (mismatch check above) AND
            # aiosqlite.IntegrityError (UNIQUE(impact_job_id) conflict) with
            # one rollback each — `raise` re-raises the original exception
            # type either way, so callers still distinguish them by type.
            try:
                await conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
    return {"suite_id": suite_id, "project_id": project_id, "impact_job_id": impact_job_id,
            "member_count": len(resolved_by_tc), "created_at": now}


# ── Environment profiles (Wave 2 Packet 2.2, ADR-060) ──────────────────────────

async def create_environment_profile(
    project_id: int, organization_id: Optional[int], name: str, environment_type: str,
    oracle_base_url: str, oracle_release: str, credential_ref: str, capability_level: str,
    allowed_adapter: str, allowed_action_classes: list, created_by: int,
) -> dict:
    """capability_level must already be validated by the caller (route layer)
    against automation.adapter_base.CAPABILITY_LEVELS — this function doesn't
    re-validate, matching this module's convention of route-layer validation
    for enum-shaped fields (see create_project_config and similar)."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            """
            INSERT INTO environment_profiles
            (project_id, organization_id, name, environment_type, oracle_base_url, oracle_release,
             credential_ref, capability_level, allowed_adapter, allowed_action_classes_json,
             is_active, created_by, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,1,?,?,?)
            """,
            (project_id, organization_id, name, environment_type, oracle_base_url, oracle_release,
             credential_ref, capability_level, allowed_adapter, json.dumps(allowed_action_classes),
             created_by, now, now),
        )
        await conn.commit()
        profile_id = cur.lastrowid
    return await get_environment_profile(project_id, profile_id)


async def get_environment_profile(project_id: int, profile_id: int) -> Optional[dict]:
    """Scoped by BOTH project_id and id in the WHERE clause — same
    tenant-isolation convention as get_automation_suite — never a lookup by
    id alone, so a caller can't retrieve another project's environment
    profile by guessing/incrementing an id."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM environment_profiles WHERE id=? AND project_id=?", (profile_id, project_id)
        ) as cur:
            row = await cur.fetchone()
            if not row:
                return None
            d = dict(row)
            d["allowed_action_classes"] = json.loads(d.pop("allowed_action_classes_json") or "[]")
            return d


async def list_environment_profiles(project_id: int, active_only: bool = True) -> list:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        q = "SELECT * FROM environment_profiles WHERE project_id=?"
        params: list = [project_id]
        if active_only:
            q += " AND is_active=1"
        q += " ORDER BY created_at DESC"
        async with conn.execute(q, params) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
        for r in rows:
            r["allowed_action_classes"] = json.loads(r.pop("allowed_action_classes_json") or "[]")
        return rows


async def approve_environment_profile(project_id: int, profile_id: int, approval_owner_id: int,
                                       approval_expires_at: Optional[float]) -> Optional[dict]:
    """Sets the approval owner/expiry. Does NOT change is_active or
    capability_level — approval is a separate act from creation, matching
    the plan's field list ('Approval owner', 'Approval expiry/review date'
    as distinct from the ceiling itself)."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            "UPDATE environment_profiles SET approval_owner_id=?, approval_expires_at=?, updated_by=?, updated_at=? "
            "WHERE id=? AND project_id=?",
            (approval_owner_id, approval_expires_at, approval_owner_id, time.time(), profile_id, project_id),
        )
        await conn.commit()
        if cur.rowcount == 0:
            return None
    return await get_environment_profile(project_id, profile_id)


async def set_environment_profile_active(project_id: int, profile_id: int, is_active: bool,
                                          updated_by: int) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            "UPDATE environment_profiles SET is_active=?, updated_by=?, updated_at=? WHERE id=? AND project_id=?",
            (1 if is_active else 0, updated_by, time.time(), profile_id, project_id),
        )
        await conn.commit()
        if cur.rowcount == 0:
            return None
    return await get_environment_profile(project_id, profile_id)


async def get_environment_profile_by_name(project_id: int, name: str) -> Optional[dict]:
    """Exact, case-insensitive match on name within one project — used by
    app.py::run_execution_job to resolve the ExecutableTest's
    environment_binding string (e.g. 'FUSION_TEST') to a real profile row.
    Returns the most recently created ACTIVE match if more than one row
    happens to share a name (shouldn't happen via the create route, which
    doesn't enforce uniqueness today, but this keeps the read deterministic
    rather than dependent on scan order — same precedent as
    find_entity_by_prop's ORDER BY tie-break)."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM environment_profiles WHERE project_id=? AND LOWER(name)=LOWER(?) AND is_active=1 "
            "ORDER BY created_at DESC LIMIT 1",
            (project_id, name),
        ) as cur:
            row = await cur.fetchone()
            if not row:
                return None
            d = dict(row)
            d["allowed_action_classes"] = json.loads(d.pop("allowed_action_classes_json") or "[]")
            return d


async def record_environment_connection_test(project_id: int, profile_id: int, status: str) -> bool:
    """Returns False (rowcount==0) if profile_id doesn't exist within
    project_id — matches this file's established pattern (see
    approve_environment_profile/set_environment_profile_active) of checking
    rowcount rather than silently no-oping on a cross-project/nonexistent id."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            "UPDATE environment_profiles SET connection_test_status=?, connection_test_at=? WHERE id=? AND project_id=?",
            (status, time.time(), profile_id, project_id),
        )
        await conn.commit()
        return cur.rowcount > 0


# ── Automation flows + versions (Wave 3 Packet 3.2, ADR-066) ───────────────────
# Thin persistence layer only — lifecycle rules (allowed status transitions,
# "content freezes once DRAFT is left", RBAC-gated approval) live in
# core/automation_flow_engine.py, which is the only intended caller of the
# write functions below (mirrors core/assurance_engine.py's split from its
# own DDL/CRUD in this same file).

_ROW_JSON_FIELDS = (
    "steps_json", "object_refs_json", "locator_candidates_json",
    "test_data_refs_json", "environment_binding_json",
    "preconditions_json", "assertions_json", "recovery_policy_json",
)


def _flow_version_row_to_dict(row: dict) -> dict:
    d = dict(row)
    for jf in _ROW_JSON_FIELDS:
        key = jf[: -len("_json")]
        raw = d.pop(jf, None)
        d[key] = json.loads(raw) if raw is not None else ({} if jf.endswith(("binding_json", "policy_json")) else [])
    return d


async def create_automation_flow(project_id: int, name: str, module: str, created_by: int) -> dict:
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            "INSERT INTO automation_flows (project_id, name, module, created_by, created_at) VALUES (?,?,?,?,?)",
            (project_id, name, module, created_by, now),
        )
        await conn.commit()
        return {"id": cur.lastrowid, "project_id": project_id, "name": name, "module": module,
                "created_by": created_by, "created_at": now}


async def get_automation_flow(project_id: int, flow_id: int) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_flows WHERE id=? AND project_id=?", (flow_id, project_id)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def list_automation_flows(project_id: int) -> list:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_flows WHERE project_id=? ORDER BY created_at DESC", (project_id,)
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def insert_flow_version(
    flow_id: int, project_id: int, version_number: int, previous_version_id: Optional[int],
    steps: list, object_refs: list, locator_candidates: list, test_data_refs: list,
    environment_binding: dict, preconditions: list, assertions: list, recovery_policy: dict,
    source: str, created_by: int,
) -> dict:
    """Always inserts status='DRAFT' — status only ever advances via
    update_flow_version_status (core/automation_flow_engine.py enforces the
    allowed-transition graph before calling this)."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            """
            INSERT INTO automation_flow_versions
            (flow_id, project_id, version_number, status, previous_version_id,
             steps_json, object_refs_json, locator_candidates_json, test_data_refs_json,
             environment_binding_json, preconditions_json, assertions_json, recovery_policy_json,
             source, created_by, created_at)
            VALUES (?,?,?,'DRAFT',?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (flow_id, project_id, version_number, previous_version_id,
             json.dumps(steps), json.dumps(object_refs), json.dumps(locator_candidates),
             json.dumps(test_data_refs), json.dumps(environment_binding), json.dumps(preconditions),
             json.dumps(assertions), json.dumps(recovery_policy), source, created_by, now),
        )
        await conn.commit()
        version_id = cur.lastrowid
    return await get_flow_version(project_id, version_id)


async def get_flow_version(project_id: int, version_id: int) -> Optional[dict]:
    """Scoped by project_id — same tenant-isolation convention as
    get_environment_profile; a caller can't retrieve another project's
    version by guessing/incrementing an id."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_flow_versions WHERE id=? AND project_id=?", (version_id, project_id)
        ) as cur:
            row = await cur.fetchone()
            return _flow_version_row_to_dict(dict(row)) if row else None


async def list_flow_versions(project_id: int, flow_id: int) -> list:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_flow_versions WHERE flow_id=? AND project_id=? ORDER BY version_number DESC",
            (flow_id, project_id),
        ) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    return [_flow_version_row_to_dict(r) for r in rows]


async def get_active_flow_version(project_id: int, flow_id: int) -> Optional[dict]:
    """At most one ACTIVE version should exist per flow — enforced by
    core/automation_flow_engine.py::activate_version retiring the prior
    ACTIVE row before this insert-only table gets a new one. Returns None
    if none is active (never yet activated, or fully retired)."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_flow_versions WHERE flow_id=? AND project_id=? AND status='ACTIVE' "
            "ORDER BY version_number DESC LIMIT 1",
            (flow_id, project_id),
        ) as cur:
            row = await cur.fetchone()
            return _flow_version_row_to_dict(dict(row)) if row else None


async def update_flow_version_status(
    project_id: int, version_id: int, new_status: str, actor_id: int,
    timestamp_field: Optional[str] = None,
) -> Optional[dict]:
    """Pure status-field update — the transition-legality check (is
    old_status -> new_status allowed) happens in
    core/automation_flow_engine.py before this is ever called; this
    function trusts its caller and just persists the result, matching the
    split already used for environment_profiles' approve/deactivate pair.
    `timestamp_field` (submitted_at/approved_at/activated_at/retired_at) is
    set to now() when given; approved_by is set to actor_id only when
    new_status == 'APPROVED'."""
    now = time.time()
    set_clauses = ["status=?"]
    params: list = [new_status]
    if timestamp_field:
        set_clauses.append(f"{timestamp_field}=?")
        params.append(now)
    if new_status == "APPROVED":
        set_clauses.append("approved_by=?")
        params.append(actor_id)
    params.extend([version_id, project_id])
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            f"UPDATE automation_flow_versions SET {', '.join(set_clauses)} WHERE id=? AND project_id=?",
            params,
        )
        await conn.commit()
        if cur.rowcount == 0:
            return None
    return await get_flow_version(project_id, version_id)


async def update_draft_version_content(
    project_id: int, version_id: int,
    steps: Optional[list] = None, object_refs: Optional[list] = None,
    locator_candidates: Optional[list] = None, test_data_refs: Optional[list] = None,
    environment_binding: Optional[dict] = None, preconditions: Optional[list] = None,
    assertions: Optional[list] = None, recovery_policy: Optional[dict] = None,
) -> Optional[dict]:
    """Only ever called by core/automation_flow_engine.py after it has
    confirmed the target row's status is still 'DRAFT' — enforced there,
    not here, matching this module's established caller-trusts-engine split
    (see update_flow_version_status). The WHERE clause additionally requires
    status='DRAFT' as a second, defense-in-depth layer so a race between a
    status-transition call and a content-update call can't silently mutate
    a version that left DRAFT a moment earlier."""
    field_map = {
        "steps_json": steps, "object_refs_json": object_refs,
        "locator_candidates_json": locator_candidates, "test_data_refs_json": test_data_refs,
        "environment_binding_json": environment_binding, "preconditions_json": preconditions,
        "assertions_json": assertions, "recovery_policy_json": recovery_policy,
    }
    set_clauses = []
    params: list = []
    for col, value in field_map.items():
        if value is not None:
            set_clauses.append(f"{col}=?")
            params.append(json.dumps(value))
    if not set_clauses:
        return await get_flow_version(project_id, version_id)
    params.extend([version_id, project_id])
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            f"UPDATE automation_flow_versions SET {', '.join(set_clauses)} "
            f"WHERE id=? AND project_id=? AND status='DRAFT'",
            params,
        )
        await conn.commit()
        if cur.rowcount == 0:
            return None
    return await get_flow_version(project_id, version_id)


# ── Flow-version scenario lineage (Wave 3 Packet 1D, ADR-082) ──────────────────
# Thin persistence layer only — see core/flow_scenario_lineage.py for the rules
# (when a row is written, the readiness-evaluation logic built on top of it).

_LINEAGE_ROW_JSON_FIELDS = ("oracle_source_refs_json", "warnings_json", "coverage_json")


def _lineage_row_to_dict(row: dict) -> dict:
    d = dict(row)
    for jf in _LINEAGE_ROW_JSON_FIELDS:
        key = jf[: -len("_json")]
        raw = d.pop(jf, None)
        try:
            d[key] = json.loads(raw) if raw else ({} if jf == "coverage_json" else [])
        except Exception:
            d[key] = {} if jf == "coverage_json" else []
    return d


async def _insert_lineage_row(
    conn, version_id: int, project_id: int, flow_id: int, collection_id: int, collection_key: str,
    content_hash: str, canonical_id: str, scenario_title: str, source_snapshot_hash: str,
    oracle_source_refs: list, source_maturity: str, ai_functional_review_status: str,
    automation_design_classification: str, generation_outcome: str, warnings: list,
    coverage: dict, created_by: int, source_kind: str = "OTM_SCENARIO_LIBRARY",
):
    """Executes the lineage INSERT on an ALREADY-OPEN connection and does
    NOT commit — the caller controls the transaction boundary so this can
    be composed atomically with another write on the same connection (see
    update_draft_steps_with_lineage / insert_flow_version_with_lineage_copy
    below — Packet 1D correctness fix: a generated-but-unlineaged version,
    or a cloned version missing the lineage its base had, could previously
    exist if the process died between two separately-committed writes).
    UNIQUE(version_id) at the schema level means a second insert for the
    same version_id raises aiosqlite.IntegrityError — callers are expected
    to either pre-check get_flow_version_lineage() or let this propagate
    (ADR-082 Option A: regeneration against an already-lineaged version is
    rejected outright, never silently overwrites)."""
    now = time.time()
    cur = await conn.execute(
        """
        INSERT INTO automation_flow_version_lineage
        (version_id, project_id, flow_id, source_kind, collection_id, collection_key,
         content_hash, canonical_id, scenario_title, source_snapshot_hash,
         oracle_source_refs_json, source_maturity, ai_functional_review_status,
         automation_design_classification, generation_outcome, warnings_json,
         coverage_json, created_by, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (version_id, project_id, flow_id, source_kind, collection_id, collection_key,
         content_hash, canonical_id, scenario_title, source_snapshot_hash,
         json.dumps(oracle_source_refs), source_maturity, ai_functional_review_status,
         automation_design_classification, generation_outcome, json.dumps(warnings),
         json.dumps(coverage), created_by, now),
    )
    return cur.lastrowid


async def insert_flow_version_lineage(
    version_id: int, project_id: int, flow_id: int, collection_id: int, collection_key: str,
    content_hash: str, canonical_id: str, scenario_title: str, source_snapshot_hash: str,
    oracle_source_refs: list, source_maturity: str, ai_functional_review_status: str,
    automation_design_classification: str, generation_outcome: str, warnings: list,
    coverage: dict, created_by: int, source_kind: str = "OTM_SCENARIO_LIBRARY",
) -> dict:
    """Standalone single-purpose insert (own connection, own commit) — used
    by test fixtures and any direct/manual lineage-attach call. Production
    generation goes through update_draft_steps_with_lineage instead, which
    makes the steps-write and this insert one atomic operation; this
    function alone is NOT atomic with any other write."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        try:
            row_id = await _insert_lineage_row(
                conn, version_id=version_id, project_id=project_id, flow_id=flow_id,
                collection_id=collection_id, collection_key=collection_key, content_hash=content_hash,
                canonical_id=canonical_id, scenario_title=scenario_title,
                source_snapshot_hash=source_snapshot_hash, oracle_source_refs=oracle_source_refs,
                source_maturity=source_maturity, ai_functional_review_status=ai_functional_review_status,
                automation_design_classification=automation_design_classification,
                generation_outcome=generation_outcome, warnings=warnings, coverage=coverage,
                created_by=created_by, source_kind=source_kind,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    return await get_flow_version_lineage_by_row_id(row_id)


async def update_draft_steps_with_lineage(
    project_id: int, version_id: int, steps: list, lineage_fields: dict,
) -> Optional[dict]:
    """Packet 1D correctness fix (independent-review finding #1): atomically
    UPDATEs a DRAFT version's steps AND INSERTs its lineage row in ONE
    transaction — single connection, single commit. Previously these were
    two separately-committed calls (update_draft_version_content, then
    insert_flow_version_lineage); a crash or lineage-insert failure between
    them could leave OTM-derived steps persisted with no lineage row, which
    silently bypasses every Packet 1D readiness gate (evaluate_readiness
    returns {"applicable": False} for a version with no lineage).

    Returns None if the version was not DRAFT at update time (lost a race
    — same contract as update_draft_version_content; the WHERE status=
    'DRAFT' clause is the defense-in-depth layer). Raises
    aiosqlite.IntegrityError if a lineage row already exists for this
    version_id — ADR-082 Option A: a second generation request against an
    already-lineaged version is rejected outright; because both statements
    share one uncommitted transaction, the steps UPDATE rolls back too, so
    a rejected regeneration can never leave the version's steps changed."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        try:
            cur = await conn.execute(
                "UPDATE automation_flow_versions SET steps_json=? WHERE id=? AND project_id=? AND status='DRAFT'",
                (json.dumps(steps), version_id, project_id),
            )
            if cur.rowcount == 0:
                await conn.rollback()
                return None
            await _insert_lineage_row(conn, version_id=version_id, **lineage_fields)
        except Exception:
            await conn.rollback()
            raise
        await conn.commit()
    return await get_flow_version(project_id, version_id)


async def insert_flow_version_with_lineage_copy(
    flow_id: int, project_id: int, version_number: int, previous_version_id: Optional[int],
    steps: list, object_refs: list, locator_candidates: list, test_data_refs: list,
    environment_binding: dict, preconditions: list, assertions: list, recovery_policy: dict,
    source: str, created_by: int, lineage_fields: Optional[dict] = None,
) -> dict:
    """Packet 1D correctness fix (independent-review finding #4): atomically
    INSERTs the new cloned version row AND (when the base version carried
    lineage) INSERTs its copied lineage row — one connection, one commit.
    lineage_fields=None means the base version had no lineage: a complete
    no-op for the lineage half, so a manually-authored/KB-drafted flow's
    clone is unaffected. Called from core/automation_flow_engine.py::
    create_new_draft_from itself (not just the app.py route) so ANY caller
    of that function gets lineage preservation for free — see
    core/flow_scenario_lineage.py::build_lineage_fields_for_copy for the
    field mapping."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        try:
            cur = await conn.execute(
                """
                INSERT INTO automation_flow_versions
                (flow_id, project_id, version_number, status, previous_version_id,
                 steps_json, object_refs_json, locator_candidates_json, test_data_refs_json,
                 environment_binding_json, preconditions_json, assertions_json, recovery_policy_json,
                 source, created_by, created_at)
                VALUES (?,?,?,'DRAFT',?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (flow_id, project_id, version_number, previous_version_id,
                 json.dumps(steps), json.dumps(object_refs), json.dumps(locator_candidates),
                 json.dumps(test_data_refs), json.dumps(environment_binding), json.dumps(preconditions),
                 json.dumps(assertions), json.dumps(recovery_policy), source, created_by, now),
            )
            version_id = cur.lastrowid
            if lineage_fields is not None:
                await _insert_lineage_row(conn, version_id=version_id, **lineage_fields)
        except Exception:
            await conn.rollback()
            raise
        await conn.commit()
    return await get_flow_version(project_id, version_id)


async def get_flow_version_lineage_by_row_id(row_id: int) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_flow_version_lineage WHERE id=?", (row_id,)
        ) as cur:
            row = await cur.fetchone()
            return _lineage_row_to_dict(dict(row)) if row else None


async def get_flow_version_lineage(project_id: int, version_id: int) -> Optional[dict]:
    """Scoped by project_id — same tenant-isolation convention as
    get_flow_version. A caller can't read another project's lineage row by
    guessing/incrementing a version_id."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_flow_version_lineage WHERE version_id=? AND project_id=?",
            (version_id, project_id),
        ) as cur:
            row = await cur.fetchone()
            return _lineage_row_to_dict(dict(row)) if row else None


# ── Object repository + locator versions (Wave 3 Packet 3.3, ADR-067) ──────────
# Thin persistence layer only — see core/automation_object_repository.py for the
# rules (append-only locator versioning, validate_object_refs). Mirrors the
# automation_flow_* split above.

async def create_automation_object(
    project_id: int, semantic_name: str, oracle_module: str, oracle_page: str,
    redwood_applicable: bool, classic_applicable: bool, source: str, created_by: int,
) -> dict:
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            """
            INSERT INTO automation_objects
            (project_id, semantic_name, oracle_module, oracle_page, redwood_applicable,
             classic_applicable, source, is_active, created_by, created_at)
            VALUES (?,?,?,?,?,?,?,1,?,?)
            """,
            (project_id, semantic_name, oracle_module, oracle_page,
             1 if redwood_applicable else 0, 1 if classic_applicable else 0, source, created_by, now),
        )
        await conn.commit()
        object_id = cur.lastrowid
    return await get_automation_object(project_id, object_id)


async def get_automation_object(project_id: int, object_id: int) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_objects WHERE id=? AND project_id=?", (object_id, project_id)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def list_automation_objects(project_id: int, active_only: bool = True) -> list:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        q = "SELECT * FROM automation_objects WHERE project_id=?"
        params: list = [project_id]
        if active_only:
            q += " AND is_active=1"
        q += " ORDER BY semantic_name ASC"
        async with conn.execute(q, params) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def set_object_verification_state(project_id: int, object_id: int, state: str, release: str) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            "UPDATE automation_objects SET verification_state=?, last_verified_release=? WHERE id=? AND project_id=?",
            (state, release, object_id, project_id),
        )
        await conn.commit()
        if cur.rowcount == 0:
            return None
    return await get_automation_object(project_id, object_id)


async def record_object_successful_execution(project_id: int, object_id: int) -> bool:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            "UPDATE automation_objects SET last_successful_execution_at=? WHERE id=? AND project_id=?",
            (time.time(), object_id, project_id),
        )
        await conn.commit()
        return cur.rowcount > 0


async def insert_object_locator_version(
    object_id: int, project_id: int, version_number: int,
    locator_candidates: list, fingerprint_metadata: dict, created_by: int,
) -> dict:
    """Always an INSERT — automation_object_locator_versions is append-only
    (DB-trigger enforced), so there is no corresponding update function."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute(
            """
            INSERT INTO automation_object_locator_versions
            (object_id, project_id, version_number, locator_candidates_json,
             fingerprint_metadata_json, created_by, created_at)
            VALUES (?,?,?,?,?,?,?)
            """,
            (object_id, project_id, version_number, json.dumps(locator_candidates),
             json.dumps(fingerprint_metadata), created_by, now),
        )
        await conn.commit()
        version_id = cur.lastrowid
    return await get_object_locator_version(project_id, version_id)


async def get_object_locator_version(project_id: int, version_id: int) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_object_locator_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        ) as cur:
            row = await cur.fetchone()
            if not row:
                return None
            d = dict(row)
            d["locator_candidates"] = json.loads(d.pop("locator_candidates_json") or "[]")
            d["fingerprint_metadata"] = json.loads(d.pop("fingerprint_metadata_json") or "{}")
            return d


async def get_current_object_locators(project_id: int, object_id: int) -> Optional[dict]:
    """Highest version_number row for this object — the 'current' locator
    set. Returns None if the object has never had locators set."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_object_locator_versions WHERE object_id=? AND project_id=? "
            "ORDER BY version_number DESC LIMIT 1",
            (object_id, project_id),
        ) as cur:
            row = await cur.fetchone()
            if not row:
                return None
            d = dict(row)
            d["locator_candidates"] = json.loads(d.pop("locator_candidates_json") or "[]")
            d["fingerprint_metadata"] = json.loads(d.pop("fingerprint_metadata_json") or "{}")
            return d


async def list_object_locator_versions(project_id: int, object_id: int) -> list:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM automation_object_locator_versions WHERE object_id=? AND project_id=? "
            "ORDER BY version_number DESC",
            (object_id, project_id),
        ) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    for r in rows:
        r["locator_candidates"] = json.loads(r.pop("locator_candidates_json") or "[]")
        r["fingerprint_metadata"] = json.loads(r.pop("fingerprint_metadata_json") or "{}")
    return rows


# ── Copilot: chat operations ──────────────────────────────────────────────────

async def create_chat_session(user_id: int, project_id: Optional[int], title: str = "New Conversation",
                               session_type: str = "qa") -> dict:
    now = time.time()
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "INSERT INTO copilot_chat_sessions (user_id, project_id, title, session_type, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (user_id, project_id, title, session_type, now, now)
        )
        await conn.commit()
        # project_id included so callers (e.g. G1-1 Step 1's KB tenant-scope
        # gate in app.py's /api/test-chat/message) don't have to re-fetch the
        # row just to learn what they themselves just inserted.
        return {"id": cur.lastrowid, "project_id": project_id, "title": title,
                "session_type": session_type, "created_at": now}


async def get_chat_sessions(user_id: int, limit: int = 50, session_type: Optional[str] = None) -> list:
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        if session_type:
            query = "SELECT * FROM copilot_chat_sessions WHERE user_id=? AND session_type=? ORDER BY updated_at DESC LIMIT ?"
            params = (user_id, session_type, limit)
        else:
            query = "SELECT * FROM copilot_chat_sessions WHERE user_id=? ORDER BY updated_at DESC LIMIT ?"
            params = (user_id, limit)
        async with conn.execute(query, params) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_chat_messages(session_id: int, limit: int = 100) -> list:
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM copilot_chat_messages WHERE session_id=? ORDER BY created_at ASC LIMIT ?",
            (session_id, limit)
        ) as cur:
            rows = await cur.fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["sources"] = json.loads(d.get("sources_json") or "[]")
                d["navigation_steps"] = json.loads(d.get("nav_steps_json") or "null")
                d["payload"] = json.loads(d.get("payload_json") or "null")
                result.append(d)
            return result


async def save_chat_message(session_id: int, role: str, content: str,
                             sources: list = None, nav_steps=None, user_role: str = "user",
                             payload: dict = None) -> dict:
    now = time.time()
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            """INSERT INTO copilot_chat_messages
               (session_id, role, content, sources_json, nav_steps_json, payload_json, user_role, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (session_id, role, content,
             json.dumps(sources or []), json.dumps(nav_steps), json.dumps(payload), user_role, now)
        )
        await conn.execute(
            "UPDATE copilot_chat_sessions SET updated_at=?, title=CASE WHEN title='New Conversation' THEN ? ELSE title END WHERE id=?",
            (now, content[:60] + ("\u2026" if len(content) > 60 else ""), session_id)
        )
        await conn.commit()
        return {"id": cur.lastrowid, "role": role, "content": content, "payload": payload, "created_at": now}


async def update_message_feedback(message_id: int, feedback: str, user_id: Optional[int] = None) -> bool:
    """Set thumbs-up/down feedback on a copilot message. With ``user_id``, only a message in one of
    that user's own chat sessions is updated. Returns whether a row was updated."""
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        if user_id is None:
            cur = await conn.execute("UPDATE copilot_chat_messages SET feedback=? WHERE id=?", (feedback, message_id))
        else:
            cur = await conn.execute(
                "UPDATE copilot_chat_messages SET feedback=? WHERE id=? AND session_id IN "
                "(SELECT id FROM copilot_chat_sessions WHERE user_id=?)",
                (feedback, message_id, user_id),
            )
        await conn.commit()
        return (cur.rowcount or 0) > 0


# ── Copilot: knowledge source tracking ───────────────────────────────────────

async def upsert_knowledge_source(url: str, url_hash: str, source_type: str, title: str,
                                   channel: str, module_tag: str, ui_type: str,
                                   content_type: str, oracle_release: str) -> int:
    """Insert or ignore a knowledge source. Returns the row id."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        await conn.execute("""
            INSERT OR IGNORE INTO copilot_knowledge_sources
            (url, url_hash, source_type, title, channel, module_tag, ui_type,
             content_type, oracle_release, status, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,'pending',?)
        """, (url, url_hash, source_type, title, channel, module_tag, ui_type,
              content_type, oracle_release, now))
        await conn.commit()
        async with conn.execute("SELECT id FROM copilot_knowledge_sources WHERE url_hash=?", (url_hash,)) as cur:
            row = await cur.fetchone()
            return row["id"] if row else 0


async def mark_source_ingested(source_id: int, chunk_count: int) -> None:
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        await conn.execute(
            "UPDATE copilot_knowledge_sources SET status='ingested', chunk_count=?, ingested_at=? WHERE id=?",
            (chunk_count, time.time(), source_id)
        )
        await conn.commit()


async def mark_source_failed(source_id: int, error_msg: str) -> None:
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        await conn.execute(
            "UPDATE copilot_knowledge_sources SET status='failed', error_msg=? WHERE id=?",
            (error_msg[:500], source_id)
        )
        await conn.commit()


async def get_ingested_url_hashes() -> set:
    """Return set of all already-ingested URL hashes for deduplication."""
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        async with conn.execute(
            "SELECT url_hash FROM copilot_knowledge_sources WHERE status='ingested'"
        ) as cur:
            return {r[0] for r in await cur.fetchall()}


async def log_ingestion_run(run_type: str, sources_found: int, sources_ingested: int,
                             chunks_created: int, redwood_items: int, errors: int,
                             duration_seconds: float, summary: dict) -> None:
    now = time.time()
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        await conn.execute("""
            INSERT INTO copilot_ingestion_logs
            (run_type, sources_found, sources_ingested, chunks_created, redwood_items,
             errors, duration_seconds, summary_json, started_at, completed_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (run_type, sources_found, sources_ingested, chunks_created, redwood_items,
              errors, duration_seconds, json.dumps(summary), now - duration_seconds, now))
        await conn.commit()


async def get_ingestion_logs(limit: int = 20) -> list:
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM copilot_ingestion_logs ORDER BY started_at DESC LIMIT ?", (limit,)
        ) as cur:
            rows = await cur.fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["summary"] = json.loads(d.get("summary_json") or "{}")
                result.append(d)
            return result


async def get_knowledge_sources(limit: int = 200, module: str = None, status: str = None) -> list:
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        q = "SELECT * FROM copilot_knowledge_sources WHERE 1=1"
        params = []
        if module:
            q += " AND module_tag=?"; params.append(module)
        if status:
            q += " AND status=?"; params.append(status)
        q += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        async with conn.execute(q, params) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_all_users() -> list:
    """Admin: return all registered users with role info."""
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT id, email, username, role, created_at, last_login FROM users ORDER BY created_at ASC"
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def update_user_role(user_id: int, role: str) -> None:
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
        await conn.commit()


async def get_copilot_stats() -> dict:
    """Admin stats for the copilot dashboard."""
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        stats = {}
        async with conn.execute("SELECT COUNT(*) FROM copilot_knowledge_sources WHERE status='ingested'") as c:
            stats["sources_ingested"] = (await c.fetchone())[0]
        async with conn.execute("SELECT SUM(chunk_count) FROM copilot_knowledge_sources WHERE status='ingested'") as c:
            stats["total_chunks"] = (await c.fetchone())[0] or 0
        async with conn.execute("SELECT COUNT(*) FROM copilot_chat_sessions") as c:
            stats["total_sessions"] = (await c.fetchone())[0]
        async with conn.execute("SELECT COUNT(*) FROM copilot_chat_messages WHERE role='user'") as c:
            stats["total_messages"] = (await c.fetchone())[0]
        async with conn.execute("SELECT COUNT(*) FROM copilot_ingestion_logs") as c:
            stats["ingestion_runs"] = (await c.fetchone())[0]
        async with conn.execute(
            "SELECT started_at FROM copilot_ingestion_logs ORDER BY started_at DESC LIMIT 1"
        ) as c:
            row = await c.fetchone()
            stats["last_ingestion"] = row[0] if row else None
        return stats
