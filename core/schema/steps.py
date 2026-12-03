"""The ordered list of schema steps init_db() runs (CR-03).

Order is the contract: it is the order the statements ran in when init_db() was
one function, and tests/test_schema_snapshot.py pins the resulting sqlite_master
and schema_migrations ledger. Table SQL lives in the domain modules beside this
file; additive ALTER/INDEX migrations and the structural migration hooks are
listed below, with their original explanatory comments.

Step kinds (core/schema/runner.py): Script = executescript + commit, Alter = an
additive statement recorded in the schema_migrations ledger through
core.database._schema_step, Hook = a named async function core.database
supplies (the structural migrations that need Python logic).
"""
from . import (
    automation,
    identity,
    indexes,
    jobs,
    knowledge,
    pragmas,
    system,
    triggers,
)
from .runner import Alter, Hook, Script

# Must run BEFORE the table scripts: those scripts' own
# `CREATE TABLE IF NOT EXISTS otm_scenario_library_*` statements would otherwise
# create empty new-named tables first and make the rename impossible (target
# name already exists). See _rename_otm_scenario_library_tables_if_needed().
PRE_TABLE_HOOKS = (
    Hook("rename_otm_scenario_library_tables_if_needed"),
    # Repairs a stale FK reference the rename above could leave behind on a
    # database migrated before its legacy_alter_table fix existed. Must run
    # after the rename (needs the new table names) and before the table scripts.
    Hook("repair_otm_scenario_library_stale_fk_references"),
    # Runs after the table rename (needs the new table name to exist) but still
    # before the table scripts; no functional ordering dependency on them itself.
    Hook("migrate_otm_scenario_library_collection_key_value"),
)

OTM_SCENARIO_LIBRARY_ALTERS = tuple(
    Alter(sql)
    for sql in (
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
            )
)

TABLE_STEPS = (
    Script("pragmas.pragmas", pragmas.PRAGMAS),
    Script("identity.project_members", identity.PROJECT_MEMBERS),
    Script("system.retention_authorizations", system.RETENTION_AUTHORIZATIONS),
    Script("triggers.trg_retention_auth_no_update", triggers.TRG_RETENTION_AUTH_NO_UPDATE),
    Script("system.audit_log", system.AUDIT_LOG),
    Script("triggers.trg_audit_log_no_update", triggers.TRG_AUDIT_LOG_NO_UPDATE),
    Script("system.prompt_versions", system.PROMPT_VERSIONS),
    Script("knowledge.kg_entities", knowledge.KG_ENTITIES),
    Script("identity.users", identity.USERS),
    Script("jobs.job_history", jobs.JOB_HISTORY),
    Script("identity.copilot_projects", identity.COPILOT_PROJECTS),
    Script("jobs.test_execution_records", jobs.TEST_EXECUTION_RECORDS),
    Script("triggers.trg_irsl_no_update", triggers.TRG_IRSL_NO_UPDATE),
    Script("jobs.project_release_cycles", jobs.PROJECT_RELEASE_CYCLES),
    Script("triggers.trg_roid_no_update", triggers.TRG_ROID_NO_UPDATE),
    Script("system.event_leads", system.EVENT_LEADS),
    Script("triggers.trg_event_leads_no_update", triggers.TRG_EVENT_LEADS_NO_UPDATE),
    Script("system.marketing_leads", system.MARKETING_LEADS),
    Script("automation.environment_profiles", automation.ENVIRONMENT_PROFILES),
    Script("triggers.trg_aolv_no_update", triggers.TRG_AOLV_NO_UPDATE),
    Script("automation.otm_scenario_library_collections", automation.OTM_SCENARIO_LIBRARY_COLLECTIONS),
    Script("knowledge.copilot_chat_sessions", knowledge.COPILOT_CHAT_SESSIONS),
    Script("jobs.webhook_sources", jobs.WEBHOOK_SOURCES),
    Script("knowledge.release_features", knowledge.RELEASE_FEATURES),
    Script("indexes.perf_indexes", indexes.PERF_INDEXES),
)

# Additive column/index migrations and structural migrations, in their original order.
MIGRATION_STEPS = (
    # Safe migration: add role column to users if not present
    Alter("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'"),

    # Safe migration: client_name + allowed_features for scoped client demo views.
    # allowed_features is a comma-separated list of nav data-page values
    # (e.g. "testgen,impact,config"); empty string means "all features" (default,
    # preserves existing behavior for every pre-existing user).
    Alter("ALTER TABLE users ADD COLUMN client_name TEXT NOT NULL DEFAULT ''"),
    Alter("ALTER TABLE users ADD COLUMN allowed_features TEXT NOT NULL DEFAULT ''"),

    # Safe migration: theme_variant for scoped client demo views (Phase 8) —
    # "" (default) means the InfoBeans theme every account has always had;
    # a named variant (currently only "opkey") switches static/style.css's
    # :root[data-brand="..."] token override on, client-side, via
    # _applyThemeVariant() in portal.js. Empty default preserves existing
    # behavior for every pre-existing user, same pattern as allowed_features.
    Alter("ALTER TABLE users ADD COLUMN theme_variant TEXT NOT NULL DEFAULT ''"),

    # Safe migration: job_history never tracked PDF outputs (FDD generator
    # produces a PDF export that had no column to persist to, so it silently
    # dropped out of history/downloads after any server restart).
    Alter("ALTER TABLE job_history ADD COLUMN output_pdf_path TEXT"),

    # Safe migration: optional link from a job to a copilot_projects row, so a
    # test-generation job's extracted knowledge can be ingested into that
    # project's graph (core/knowledge_graph/ingestion.py) instead of being a
    # disconnected one-off. NULL for the common case today (no project chosen).
    Alter("ALTER TABLE job_history ADD COLUMN project_id INTEGER REFERENCES copilot_projects(id)"),
    Alter("CREATE INDEX IF NOT EXISTS idx_jh_project ON job_history(project_id, created_at DESC)"),

    # Safe migration: session_type discriminator lets copilot_chat_sessions
    # host both the existing RAG Q&A copilot ('qa', the default — every
    # existing/future row from that flow is unaffected) and the new
    # conversational test-gen chat ('test_gen'), reusing the same
    # session-list/history/feedback plumbing instead of forking new tables.
    Alter("ALTER TABLE copilot_chat_sessions ADD COLUMN session_type TEXT NOT NULL DEFAULT 'qa'"),

    # Safe migration: payload_json is a generic structured-data column for
    # a chat message — the existing sources_json/nav_steps_json columns
    # are RAG-Q&A-specific (citations, navigation breadcrumbs). The test-gen
    # chat stores its extracted requirement inventory and generated test
    # cases here instead, keyed by a "kind" field in the JSON itself.
    Alter("ALTER TABLE copilot_chat_messages ADD COLUMN payload_json TEXT NOT NULL DEFAULT 'null'"),

    # Safe migration: source distinguishes a human-clicked Pass/Fail/Blocked
    # (Phase 3) from a real automated run (Phase 4) — both append into this
    # SAME table so evidence rollups have one source of truth instead of two
    # parallel tables. run_id links an automated row to its execution_runs
    # detail (screenshots/steps/trace); NULL for manual rows.
    Alter("ALTER TABLE test_execution_records ADD COLUMN source TEXT NOT NULL DEFAULT 'manual'"),
    Alter("ALTER TABLE test_execution_records ADD COLUMN run_id TEXT"),
    # run_id is joined on by the suite rollup (get_automation_suites) and the
    # execution-history LEFT JOIN; without this index each suite listing scanned the
    # whole table across all projects (389 ms at 200k rows -> 0.03 ms). Created after
    # the ALTER above because the column does not exist yet on a fresh database when
    # the main CREATE TABLE batch runs.
    Alter("CREATE INDEX IF NOT EXISTS idx_ter_run ON test_execution_records(run_id)"),

    # Safe migration: an approved definition can optionally carry a deliberate
    # step-level mismatch (Phase 5 §12's realistic controlled-failure scenario —
    # e.g. FIN-AP-014's expected-vs-observed validation-text divergence). NULL/0
    # for every normal definition; MockAdapter only forces a failure when
    # force_fail_step is non-zero, so this is inert everywhere except the one
    # seeded row the presentation reset script sets it on.
    Alter("ALTER TABLE executable_test_definitions ADD COLUMN force_fail_step INTEGER NOT NULL DEFAULT 0"),
    Alter("ALTER TABLE executable_test_definitions ADD COLUMN force_fail_message TEXT NOT NULL DEFAULT ''"),

    # Safe migration: suite_run_id groups the individual per-test execution_runs
    # rows that were all triggered by one "Run Suite" action (Phase 5) — the
    # backend still starts one real execution per test (unchanged pipeline), this
    # column just lets the frontend re-group child runs under their parent suite
    # run for progress/results rendering. NULL for every pre-existing / single-
    # test-run row.
    Alter("ALTER TABLE execution_runs ADD COLUMN suite_run_id TEXT"),
    Alter("CREATE INDEX IF NOT EXISTS idx_er_suite_run ON execution_runs(suite_run_id)"),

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
    Alter("ALTER TABLE execution_runs ADD COLUMN suite_id INTEGER"),
    Alter("CREATE INDEX IF NOT EXISTS idx_er_suite_id ON execution_runs(suite_id, started_at DESC)"),

    # Safe migration: release_phase (Phase 9) — 'pre_release' or 'post_release',
    # resolved once at run-creation time from the project's go_live_date (never
    # recomputed on read, so an old run's phase never silently flips after
    # go-live passes). NULL for a run whose project has no go_live_date set,
    # or for any pre-existing row — the Release Assurance cycle view shows
    # those as "not applicable" rather than guessing.
    Alter("ALTER TABLE execution_runs ADD COLUMN release_phase TEXT"),
    Alter("CREATE INDEX IF NOT EXISTS idx_er_release_phase ON execution_runs(release_phase)"),

    # Safe migration: release_cycle_id (Quarterly Release Cycle pilot,
    # 2026-09-27) — same additive pattern as suite_id above: NULL for
    # every pre-existing row and every run not queued through a release
    # cycle; only copilot_run_automation_suite's release_cycle_id param
    # sets it going forward. Lets a cycle's "Run" step show only the runs
    # that actually belong to it, and lets derive_execution_mode() and
    # get_suite_failure_triage() be filtered to one cycle later without
    # reconstructing membership from timestamps.
    Alter("ALTER TABLE execution_runs ADD COLUMN release_cycle_id INTEGER"),
    Alter("CREATE INDEX IF NOT EXISTS idx_er_release_cycle_id ON execution_runs(release_cycle_id)"),

    # Safe migration: organizations (Part A, 2026-08-11) — org-level project
    # visibility for org_admin/super_admin, replacing the flat single-owner-only
    # rule. users.org_id and copilot_projects.org_id are both nullable: a user/
    # project with no org keeps today's owner-only behavior exactly. See
    # docs/DECISIONS.md for the org-level-grouping-over-project_members choice.
    Alter("""
                CREATE TABLE IF NOT EXISTS organizations (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    name        TEXT    NOT NULL UNIQUE,
                    created_at  REAL    NOT NULL
                )
            """),
    Alter("ALTER TABLE users ADD COLUMN org_id INTEGER REFERENCES organizations(id)"),
    Alter("ALTER TABLE copilot_projects ADD COLUMN org_id INTEGER REFERENCES organizations(id)"),
    Alter("CREATE INDEX IF NOT EXISTS idx_cp_org ON copilot_projects(org_id)"),
    Alter("CREATE INDEX IF NOT EXISTS idx_users_org ON users(org_id)"),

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
    Alter("ALTER TABLE execution_webhook_events ADD COLUMN kg_applied INTEGER NOT NULL DEFAULT 0"),
    Alter("ALTER TABLE execution_webhook_events ADD COLUMN kb_applied INTEGER NOT NULL DEFAULT 0"),

    # Safe migration: OTM Scenario Library correction pass (Wave 3 Packet 1C) —
    # rollback tracking + scenario title/Oracle-source-snapshot columns, added
    # after the table already existed in some environments (CREATE TABLE IF
    # NOT EXISTS does not retroactively add columns to an existing table).
    *OTM_SCENARIO_LIBRARY_ALTERS,

    # Structural migration (not a simple ADD COLUMN — see function docstring):
    # removes the OLD Packet 1C draft's table-level UNIQUE(collection_key,
    # content_hash) constraint from otm_scenario_library_collections where present, then
    # creates the partial UNIQUE INDEX idx_oslc_key_active. Must run AFTER the
    # ALTER TABLE loop above so rolled_back_by/rolled_back_at already exist on
    # any pre-existing table before this rebuilds it. Fails loudly (raises) on
    # any row-count mismatch rather than silently leaving a bad schema in place.
    Hook("migrate_otm_scenario_library_collections_schema"),

    # Packet 1G follow-up review, requirement #1 — a partial UNIQUE
    # INDEX enforcing "at most one ACTIVE executable_test_definitions
    # row per (project_id, tc_entity_id)" at the schema level. See the
    # function's own docstring for why this fails closed (skips
    # creating the index) rather than auto-repairing pre-existing
    # duplicates.
    Hook("migrate_executable_test_definitions_active_unique_index"),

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
    Hook("migrate_kg_edges_provenance_columns"),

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
    Hook("migrate_kg_entities_scope_column"),

    # Third follow-up review, requirement #3 — see the function's own
    # docstring: a real, already-deployed database's
    # impact_regression_suite_lineage table predates the
    # approval_context_hash column and needs an explicit ADD COLUMN,
    # since CREATE TABLE IF NOT EXISTS never retroactively alters an
    # existing table.
    Hook("migrate_impact_regression_suite_lineage_approval_context_hash"),

    # G2-4 (2026-11-23): time-bound support access — a project_members row
    # may now carry an expiry, so a support grant can be time-boxed instead
    # of permanent. NULL (the default, and every pre-existing row) means
    # "no expiry", unchanged behaviour. core.database.add_project_member's
    # new optional `expires_at` sets it; core.database.sweep_expired_project_members
    # (called from app.py::cleanup_old_jobs, same loop as the other
    # periodic sweeps) revokes rows past their expiry.
    Alter("ALTER TABLE project_members ADD COLUMN expires_at REAL"),
    Alter("CREATE INDEX IF NOT EXISTS idx_pm_expires ON project_members(expires_at) "
                  "WHERE expires_at IS NOT NULL"),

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

    Hook("init_kb_index"),
)

# Run after the main connection is closed: other stores that own their tables,
# and the Postgres IDENTITY-side column (best-effort, never blocks start-up).
POST_CONNECTION_HOOKS = (
    # Configuration execution platform tables (docs/architecture/config-execution.md)
    Hook("config_platform_schema"),
    # QAVA Automation Studio tables (core/automation_studio/store.py)
    Hook("automation_studio_schema"),
    # G2-4: project_members.expires_at on the real IDENTITY backend. When that is
    # Postgres, the SQLite-side ALTER above never touches it. Best-effort: IDENTITY
    # being briefly unreachable at startup must not block the app booting.
    Hook("project_members_expiry_on_identity_backend"),
)

CONNECTED_STEPS = PRE_TABLE_HOOKS + TABLE_STEPS + MIGRATION_STEPS
