"""Extra indexes for query shapes that scanned whole tables. All additive.


Indexes for query shapes that were scanning whole tables (found by tracing every
SQL statement the test-suite issues and reading EXPLAIN QUERY PLAN for each; median
timings on a synthetic DB of 300k telemetry / 200k execution-record / 200k audit /
100k webhook / 30k job rows: suite rollup 441 ms -> 0.04 ms, webhook lookup
8.6 ms -> <0.01 ms, audit tail 25 ms -> 0.2 ms, job-window dashboard query
20 ms -> 1.4 ms, whole telemetry dashboard 258 ms -> 45 ms). All additive; building
them once on an existing large DB took ~1 s.
 - job_history/telemetry_events had only (user|project|type, created_at) indexes, so
   every global time-window or "newest N" query (dashboard, get_all_activity) scanned.
 - test_execution_records had no run_id index: the suite rollup joins on it, which
   scanned the whole table (all projects) once per suite on every suites listing.
 - idx_ewe_source_delivery is a PARTIAL unique index (delivery_id != ''); SQLite can
   not prove a bound `delivery_id = ?` implies that predicate, so every webhook
   claim/mark call fell back to a table scan — a plain index serves the lookups.
 - audit_log: tail and resource_id queries sorted the whole (never pruned) table.
 - kg_entities: "entities of a type for a project, newest first" used the type index

SQL text moved verbatim out of core/database.py::init_db() (CR-03). Statement
text and order are pinned by tests/test_schema_snapshot.py; do not reformat.
Each constant is one contiguous run of statements named after its first object.
The exact execution order lives in core/schema/steps.py.
"""

PERF_INDEXES = """
            CREATE INDEX IF NOT EXISTS idx_jh_created ON job_history(created_at);
            CREATE INDEX IF NOT EXISTS idx_te_created ON telemetry_events(created_at);
            CREATE INDEX IF NOT EXISTS idx_ewe_source_delivery_lookup
                ON execution_webhook_events(source_id, delivery_id);
            CREATE INDEX IF NOT EXISTS idx_al_created ON audit_log(created_at);
            CREATE INDEX IF NOT EXISTS idx_al_resource ON audit_log(resource_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_kg_type_project ON kg_entities(type, project_id, created_at);
"""
