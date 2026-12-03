"""Identity-adjacent tables: users, platform API keys, projects, project membership.

SQL text moved verbatim out of core/database.py::init_db() (CR-03). Statement
text and order are pinned by tests/test_schema_snapshot.py; do not reformat.
Each constant is one contiguous run of statements named after its first object.
The exact execution order lives in core/schema/steps.py.
"""

PROJECT_MEMBERS = """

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
"""

USERS = """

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
"""

COPILOT_PROJECTS = """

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
"""
