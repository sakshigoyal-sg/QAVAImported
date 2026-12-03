"""Platform tables: audit log, retention authorizations, prompts, telemetry, lead capture.

SQL text moved verbatim out of core/database.py::init_db() (CR-03). Statement
text and order are pinned by tests/test_schema_snapshot.py; do not reformat.
Each constant is one contiguous run of statements named after its first object.
The exact execution order lives in core/schema/steps.py.
"""

RETENTION_AUTHORIZATIONS = """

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
"""

AUDIT_LOG = """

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
"""

PROMPT_VERSIONS = """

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
"""

EVENT_LEADS = """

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
"""

MARKETING_LEADS = """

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
"""
