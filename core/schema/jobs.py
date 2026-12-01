"""Jobs, executions, suites, webhooks, release cycles and regression lineage.

SQL text moved verbatim out of core/database.py::init_db() (CR-03). Statement
text and order are pinned by tests/test_schema_snapshot.py; do not reformat.
Each constant is one contiguous run of statements named after its first object.
The exact execution order lives in core/schema/steps.py.
"""

JOB_HISTORY = """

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
"""

TEST_EXECUTION_RECORDS = """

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
"""

PROJECT_RELEASE_CYCLES = """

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
"""

WEBHOOK_SOURCES = """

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
"""
