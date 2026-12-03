"""Knowledge graph, copilot chat/ingestion and the release knowledge layer.

SQL text moved verbatim out of core/database.py::init_db() (CR-03). Statement
text and order are pinned by tests/test_schema_snapshot.py; do not reformat.
Each constant is one contiguous run of statements named after its first object.
The exact execution order lives in core/schema/steps.py.
"""

KG_ENTITIES = """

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
"""

COPILOT_CHAT_SESSIONS = """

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
"""

RELEASE_FEATURES = """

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
"""
