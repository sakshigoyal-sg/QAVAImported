"""Environment profiles, automation flows, object repository, OTM scenario library.

SQL text moved verbatim out of core/database.py::init_db() (CR-03). Statement
text and order are pinned by tests/test_schema_snapshot.py; do not reformat.
Each constant is one contiguous run of statements named after its first object.
The exact execution order lives in core/schema/steps.py.
"""

ENVIRONMENT_PROFILES = """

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
"""

OTM_SCENARIO_LIBRARY_COLLECTIONS = """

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
"""
