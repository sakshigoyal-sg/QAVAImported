"""Append-only and retention triggers (their tables are created by the other groups).

SQL text moved verbatim out of core/database.py::init_db() (CR-03). Statement
text and order are pinned by tests/test_schema_snapshot.py; do not reformat.
Each constant is one contiguous run of statements named after its first object.
The exact execution order lives in core/schema/steps.py.
"""

TRG_RETENTION_AUTH_NO_UPDATE = """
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

TRG_AUDIT_LOG_NO_UPDATE = """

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
"""

TRG_IRSL_NO_UPDATE = """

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
"""

TRG_ROID_NO_UPDATE = """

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
"""

TRG_EVENT_LEADS_NO_UPDATE = """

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
"""

TRG_AOLV_NO_UPDATE = """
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
"""
