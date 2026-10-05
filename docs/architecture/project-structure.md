# Project Structure (full annotated reference)

> Moved verbatim from CLAUDE.md on 2026-10-01 to cut per-session token load. CLAUDE.md keeps a condensed version; this file is the full reference — update it alongside the code.

```
oracle_test_framework/
│
├── app.py                          # FastAPI server — all HTTP routes
├── run_agent.py                    # CLI launcher for autonomous agent
├── CLAUDE.md                       # This file — agent constitution (Layer 1)
├── docker-compose.yml              # Redis + PostgreSQL + Qdrant
├── requirements.txt
├── VERSION                         # Semver (1.4.0)
│
├── .claude/                        # Claude Code configuration
│   ├── settings.json               # Hooks (syntax check, branch guard, stop summary)
│   └── skills/                     # On-demand context skills (Layer 2)
│       ├── run-agent.md
│       ├── impact-analysis.md
│       ├── test-generation.md
│       ├── evaluate-quality.md
│       ├── kb-ingestion.md
│       ├── debate-engine.md
│       ├── providers-models.md
│       ├── copilot-rag.md
│       ├── cost-monitoring.md
│       ├── config-workbook.md
│       ├── fdd-generation.md
│       ├── frontend-portal.md
│       ├── release-ingestion.md
│       ├── estimation.md
│       ├── video-analysis.md
│       ├── workflow-engine.md
│       ├── feature-development.md  # process skill: how to sequence any new feature
│       ├── frontend-change.md      # process skill: safe static/ changes
│       ├── backend-api-change.md   # process skill: safe app.py route changes
│       ├── knowledge-graph-change.md  # process skill: safe core/knowledge_graph/ changes
│       └── database-change.md      # process skill: safe core/database.py migrations
│
├── core/                           # Pure business logic — no HTTP, no agents
│   ├── impact_analyzer.py          ★ Release impact analysis (main workhorse). Wave 3 Packet 1F (ADR-084) added a per-finding `evidence` block — `resolution_status`/`match_strength`/`applicability_status`/`integration.status`, four independent axes, computed by `_classify_finding_evidence()`/`_apply_evidence_classification()` — additive alongside the frozen, unchanged legacy `impact_confidence` field. `RESOLVED_CONFIG`/`DIRECT_CONFIG_MATCH`/`CONFIRMED_IMPACT`/`NOT_APPLICABLE`/`integration.CUSTOMER_CONFIRMED` are defined but deliberately unreachable this packet — no exact-governed-configuration-evidence input or governed-exclusion-record/customer-integration-record exists in this codebase yet (Option B, deferred). `RegressionPredictor` is never called; `linked_regression_tests` is always a static `{"available": false, "reason": "PROJECT_SCOPING_REQUIRED"}` stub (Packet 1G owns building real project-scoping first)
│   ├── test_generator.py           ★ AI test-case generation
│   ├── video_analyzer.py           ★ Video-to-test-case extraction
│   ├── knowledge_base.py           ★ KB CRUD (file-based JSON + SQLite metadata)
│   ├── knowledge_service.py        # Shared cross-feature grounding lookups
│   ├── cost_tracker.py             # P0: token + daily cost + RPM tracking singleton
│   ├── debate_engine.py            # P1: multi-model debate (parallel gen → critique → synthesis)
│   ├── document_parser.py          # PDF/Word/text extraction
│   ├── database.py                 # aiosqlite persistence; connections route through core/repository.py's domain-aware RepositoryRouter (Wave 1 Packet 1.1, ADR-049). IDENTITY domain cut over to PostgreSQL in this environment (Packet 1.4, ADR-055) via a compatibility shim in core/repository.py — the 15 IDENTITY functions here are unchanged; JOBS/AUTOMATION/KNOWLEDGE/SYSTEM remain on SQLite. Packet UX-1 Part 2 Packet A (2026-09) added `execution_runs.suite_id` (nullable INTEGER, additive migration alongside the pre-existing `suite_run_id`) — unlike `suite_run_id`/`automation_suites.last_run_id` (only the MOST RECENT run is retained, overwritten on the suite's next run), `suite_id` persists for the row's life, set by `set_run_suite_id()` at suite-run creation time (`app.py`'s `copilot_run_automation_suite`). This is what makes a real `get_suite_pass_rate_trend()` possible — but only for runs queued AFTER this migration; there is no way to backfill which suite an older run belonged to, so the trend honestly reports "not enough run history yet" rather than fabricating one from partial data. `_derive_execution_evidence()`'s 6-state rule set (unchanged, still the one all-or-nothing verdict `get_automation_suites()`'s `execution_evidence` field uses) was refactored — not rewritten — into a shared `_classify_execution_rows()` helper so `get_suite_evidence_distribution()` can apply the identical rules to ONE run at a time (a real per-test distribution, e.g. "6 verified · 2 attempt-only · 1 mock", instead of one shared verdict for the whole suite). `get_suite_failure_triage()` groups a suite's last run's real failures by `automation/runner.py`'s actual `failure_classification` column (never a fabricated/hash-based category — see the note on the old `_categorizeFailure()` heuristic below). Quarterly Release Cycle pilot (2026-09-27) added `execution_runs.release_cycle_id` (same additive/nullable pattern as `suite_id`, set by `set_run_release_cycle_id()`), `derive_execution_mode()` (a truthful Simulated/Live/Mixed badge computed from `get_suite_evidence_distribution()`'s real evidence, never from `ENABLE_FUSION_EXECUTION` alone), and the CRUD for `project_release_cycles`/`release_opt_in_decisions` (both tables themselves pre-existed, unused, from an earlier session) — see `core/release_cycle.py`
│   ├── repository.py                # ConnectionProvider/SQLiteConnectionProvider + DatabaseDomain/RepositoryRouter — the connection-factory + per-domain backend-selection seam ADR-039's staged PostgreSQL migration builds on (ADR-049)
│   ├── repository_scope.py         # Wave 1 Packet 1.8 (ADR-054) — require_scope()/UnscopedRepositoryCallError, an enforcement primitive not yet wired into any call site (no domain has an operation-level repository yet — see the ADR)
│   ├── durable_jobs.py             # Wave 1 Packet 1.3 (ADR-051) — PostgreSQL-only jobs table DDL + atomic-claim SQL (CLAIM_SQL/RECLAIM_STALE_SQL); CLAIM_SQL/RECLAIM_STALE_SQL themselves remain unused (built for a future multi-worker deployment) — Packet 1.5 uses the DDL only, via core/job_queue.py
│   ├── job_queue.py                 # Wave 1 Packet 1.5 (ADR-056) — durable job envelope (mark_job_running/mark_job_done/reclaim_orphaned_jobs) over durable_jobs.py's table, best-effort, gated behind ENABLE_DURABLE_JOB_QUEUE. app.py's JOB_STORE dict remains the live progress/log store — unchanged; this only prevents a process-killed-mid-job from silently vanishing from /history
│   ├── evidence_metadata.py        # Wave 1 Packet 1.6 (ADR-052) — append-only evidence_metadata table (DB-level trigger enforced), no producer wired yet
│   ├── automation_flow_engine.py   # Wave 3 Packet 3.2 (ADR-066) — versioned automation-flow model (automation_flows/automation_flow_versions, AUTOMATION domain): DRAFT→IN_REVIEW→APPROVED→ACTIVE→RETIRED lifecycle, content frozen off DRAFT, rollback = new version referencing an old one, never an in-place revert. submit_for_review() validates object_refs against automation_object_repository.py. Routes/RBAC wired in Packet 3.5 (ADR-069) — see `/api/copilot/projects/{id}/flows`/`flow-versions`/`objects` in API Routes below
│   ├── automation_object_repository.py # Wave 3 Packet 3.3 (ADR-067) — reusable UI-object model (automation_objects/automation_object_locator_versions, AUTOMATION domain); locator_versions is append-only (DB-trigger enforced) so an old run's evidence still reflects the locator live when it ran. No automatic locator rewriting — storage + validation only
│   ├── otm_scenario_library.py       # Wave 3 Packet 1C (ADR-080) — OTM Scenario Library: the governed "Global 3PL and Transportation Operations" collection (otm_scenario_library_collections/scenarios/journey_steps/project_overlays/project_journey_drafts/graph_projections, AUTOMATION domain). Registers the frozen 28-scenario baseline as a REFERENCE onto Packet 1A's design-reference library (canonical_id pointers only, never a copy); resolves + snapshots each scenario's title/Oracle-source citation at registration time. Global collection is immutable once REGISTERED; project customization lives only in otm_scenario_library_project_journey_drafts (add/remove/replace/reorder/reset) and otm_scenario_library_project_overlays (PUT = full replacement, never merge). register_scenario_library() is idempotent + concurrency-safe (BEGIN IMMEDIATE + a partial UNIQUE INDEX on collection_key WHERE status='REGISTERED'); rollback_scenario_library() is the only path that retires a generation (confirm=True required, soft status flip, dependent rows explicitly deleted — PRAGMA foreign_keys=ON is not reliably set per-connection here, ADR-047). is_scenario_executable() is hardcoded False — nothing in this collection is executable; no execute/run route exists for it anywhere. **Knowledge Graph projection** (same section, added 2026-08-23): registration also idempotently projects into the EXISTING core/knowledge_graph — resolves/creates the canonical `Transportation Management` MODULE entity (pillar Supply Chain Management, same coverage API and module views used for SCM/HCM/Financials — no separate OTM graph or coverage engine), links the 88 `ELIGIBLE` Transportation Management KB test cases via the existing seed_from_kb_entry()/module-to-test-case relation (174 quarantined + 500 design-reference cases are never projected), and projects the 28 scenarios as E2E_SCENARIO entities tagged graph_maturity="DESIGN_STAGE"/graph_execution_status="NOT_EXECUTABLE" so they never inflate reviewed test-case coverage. Every graph entity id a collection generation owns is recorded in otm_scenario_library_graph_projections; rollback_scenario_library_graph_projection() deletes only those owned ids via KnowledgeGraph.remove_entities() (the graph's one deliberate hard-delete exception), never the shared module or the 88 test-case entities other collections/generations may also reference. **Scenario-to-Flow bridge** (Wave 3 Packet 1D, ADR-082, added 2026-08-26): `get_scenario()` (exact lookup), `classify_scenario_readiness()` (sole allow/block/warn decision — hard-blocks BLOCKED_NEEDS_EVIDENCE/NOT_A_CANDIDATE/blocked review status/missing title-trigger-outcome with the scenario's own governed reason; allows ENVIRONMENT_MAPPING_REQUIRED/SPLIT_SCOPE with a warning), and `build_scenario_query_text()` (composes ONLY governed scenario fields — never Oracle source URLs) feed the existing `core/scenario_to_flow.py::generate_flow_from_scenario()` unchanged, via the new `POST .../flow-versions/{id}/generate-from-otm-scenario` route. See `core/flow_scenario_lineage.py`
│   ├── flow_execution_gate.py      # Wave 3 Packet 3.4 (ADR-068) — authorize_flow_execution(): pre-flight gate composing 2.1/2.2/3.2/3.3 checks before an execution route dispatches an adapter. `capability_gate_enabled` param (Packet 3.6, ADR-070) lets a caller skip the environment/RBAC-ceiling delegation (which would otherwise reject every MockAdapter run — adapter reports L0, floor is L3) while every other check, including RBAC, still applies. Debug-mode execution deliberately NOT built — no execution runtime exists yet to drive it against
│   ├── flow_scenario_lineage.py    # Wave 3 Packet 1D (ADR-082) — durable, project-scoped lineage between one automation_flow_version and the governed library content it was generated from (new `automation_flow_version_lineage` table, UNIQUE(version_id), `source_kind` discriminator — generic at the schema level though only the OTM Scenario Library writes it today). Post-approval correctness pass (same ADR): `persist_generated_version()` is now the production path — atomically writes generated steps + lineage in ONE transaction via `core/database.py::update_draft_steps_with_lineage` (one connection, one commit; a lineage-insert failure rolls the steps write back too), and raises `LineageAlreadyExistsError` (ADR-082 Option A) if the version already has lineage — regeneration is rejected outright, never a silent step replacement. `record_lineage()`/`copy_lineage_if_exists()` remain as standalone (non-atomic) single-purpose inserts for tests/manual use only; production cloning goes through `core/automation_flow_engine.py::create_new_draft_from`, which now builds lineage fields itself and calls `core/database.py::insert_flow_version_with_lineage_copy()` so the clone and its lineage copy are also one transaction — lineage preservation lives in that service function, not only in the `new-draft` HTTP route. `evaluate_readiness()` is the one place library-derived readiness is computed — `{applicable: False}` immediately for any version with no lineage row; otherwise recomputes step-level counts from the version's CURRENT content every time, fail-closed: a step with missing/invalid `review_required`/`needs_locator_resolution`/`source_type`/`confidence` (`_step_governance_errors()`) is NEVER treated as reviewed or locator-resolved, and non-UI/API step exemption from locator resolution is an explicit `NON_LOCATOR_ACTION_TYPES` allowlist (empty today), never inferred from a missing field. Returns separate `submit_blocking_reasons`/`activate_blocking_reasons` — a submit failure never cites an activation-only requirement, and `ready_for_activate = ready_for_submit and not activate_blocking_reasons` (activation re-checks submit-readiness too, since a version can be edited again post-approval). A UI-step version with an empty `object_refs` is never activation-ready. Called from `core/automation_flow_engine.py::submit_for_review`/`activate_version` (conditional — a no-op unless `applicable`) and from the `generate-from-otm-scenario` route's response
│   ├── flow_kb_draft.py            # Wave 3 Packet 3.10 (ADR-071/072) — generate_flow_steps_from_kb(): drafts a DRAFT flow version's steps from existing KB test case(s) matching a business-process query, splitting a multi-clause description ("create sales order, approve it, ship confirm") and matching each clause independently. Deterministic keyword mapping only (no LLM call). Route: `/flow-versions/{id}/generate-draft-steps` below. Superseded incrementally by scenario_interpreter.py/scenario_retrieval.py's more capable pipeline (Packet 3.11) — this module stays live and is reused (not duplicated) by that pipeline for shared helpers
│   ├── scenario_interpreter.py     # Wave 3 Packet 3.11 (ADR-073) — interpret_scenario(): deterministic NL scenario parsing into {process, modules[], actions[], assumptions[], unresolved_terms[]}. New ScenarioAction business-action enum, deliberately separate from automation/executable_step.py::ACTIONS. Resolves against data/oracle_taxonomy.json + data/oracle_module_registry.json only — never invents a process/module name. No LLM required
│   ├── scenario_retrieval.py       # Wave 3 Packet 3.11 (ADR-073) — retrieve_for_action(): merges core/tc_semantic_index.py semantic search (primary signal when available) with core.database.search_test_cases_sync keyword fallback (guaranteed safety net, now with a minimum content-word floor so it can't match purely on a shared verb), gated through a new deterministic antonym-pair contradiction_guard() (approve≠cancel, post≠reverse, create≠delete, receive≠return, submit≠withdraw) — closes the gap ADR-072 named as future work
│   ├── scenario_composer.py        # Wave 3 Packet 3.11 (ADR-073) — compose_flow()/attempt_gap_fill(): orders/dedups matched KB steps, tags every step with provenance (source_type/source_id/confidence/review_required), fills genuine gaps ONLY via the existing core/test_generator.py::generate_test_cases_for_chunk (never a fresh unscoped LLM call) — returns UNRESOLVED_ORACLE_INPUT_REQUIRED immediately if no AI client is supplied. Outcome: COMPLETE_DRAFT/PARTIAL_DRAFT/NO_SAFE_DRAFT
│   ├── scenario_to_flow.py         # Wave 3 Packet 3.11 (ADR-073) — generate_flow_from_scenario(): thin orchestrator wiring interpret→retrieve→compose. Does not persist — the app.py route persists via the existing update_draft_content, same pattern as flow_kb_draft.py
│   ├── flow_execution_engine.py    # Wave 3 Packet 3.6 (ADR-070) — execute_flow_version(): the execution runtime 3.4 deferred. Authorizes via flow_execution_gate.py, then runs an ACTIVE automation_flow_version's steps through the EXISTING automation/runner.py::run_execution() (MockAdapter today; FusionPlaywrightAdapter when ENABLE_FUSION_EXECUTION is on) — reuses execution_runs/execution_steps via a synthetic tc_entity_id (`flow_version:{flow_id}:{version_id}`), no schema migration. Route: `/flow-versions/{id}/execute` below. Does NOT wire into the Knowledge Graph or test_execution_records (both tc_entity-centric)
│   ├── evidence_service.py         # Wave 2 Packet 2.6 (ADR-062) — content-addressed evidence writes (SHA-256 hash filename) over evidence_metadata.py's table; write_evidence_sync detects an already-running event loop and offloads to a thread pool instead of asyncio.run(). Gated behind ENABLE_EVIDENCE_METADATA_SERVICE
│   ├── assurance_engine.py         # Wave 2 Packet 2.5 (ADR-063) — event-sourced assurance_assessments state machine (DRAFT/EVIDENCE_PENDING/VALIDATED/APPROVED/SUPERSEDED/NEEDS_REVIEW/REJECTED); every transition is a new version row, never an UPDATE. Gated behind ENABLE_ASSURANCE_STATE_MACHINE
│   ├── capability_gate.py          # Wave 2 Packet 2.2 (ADR-060) — authorize_execution(): min(deployment_ceiling, environment_ceiling, adapter_ceiling) capability-level check. Gated behind ENABLE_ENVIRONMENT_CAPABILITY_GATE
│   ├── p2p_golden_pack.py          # Wave 2 Packet 2.7 (ADR-064) — curates a P2P Redwood/26C golden test pack from already-generated KB test cases; never invents content (see module docstring)
│   ├── integration_status.py       # ADR-081 — per-project Integration Status Dashboard: 23 real touchpoints from data/integration_catalog.json + a deterministic (non-random) synthesized fill to a target of 86, using only real module names from data/oracle_module_registry.json. No live connectivity check exists — every entry is `status="pass"` by construction. Every entry also carries a `grounded` boolean (real vs. synthesized) that MUST be surfaced by any consumer (route: `/api/copilot/projects/{id}/integration-status`; frontend: the Integrations tab renders a distinct "Modeled" badge for `grounded=false` rows) — dropping this flag before the API response was a real pre-push review finding, not a hypothetical
│   ├── auth.py                     # JWT helpers
│   ├── rbac.py                     # 5 roles, permission checks (79 lines, deliberately simple)
│   ├── audit.py                    # Audit-log writes for mutating/sensitive actions
│   ├── settings.py                 # Plain `_Settings` class (os.environ.get, deliberately not pydantic-settings — see the file's own comment) reading .env — most feature flags here (a few RAG flags are read directly via os.environ in their own modules — see Feature Flags table)
│   ├── logging_config.py           # Structured JSON logging
│   ├── enterprise_provider.py      # OCI GenAI / multi-provider cascade
│   ├── project_config.py           # Per-project config persistence
│   ├── estimation_engine.py        # Effort estimation from requirements
│   ├── jira_exporter.py            # Jira ticket creation
│   ├── batch_processor.py          # Concurrent job batching (max 3 parallel)
│   ├── call_trace.py               # Per-job LLM call trace binding (diagnostics)
│   ├── chat_router.py              # Test Chat: classify_intent()
│   ├── chat_test_generator.py      # Test Chat: generate_for_scope()
│   ├── cross_feature_signals.py    # Impact-analysis findings ↔ existing test-case mapping
│   ├── evidence_engine.py          # Aggregates KG evidence → test/requirement/process status. `get_project_attention_queue()` (sync, run via `asyncio.to_thread`) is unchanged — test-case/requirement level only. Packet UX-1 Part 2 Packet C (2026-09) added `get_release_assurance_attention_items()` (async, separate function — the two can't be merged internally since one is sync/KG-backed and the other async/`core.database`-backed) covering the release-assurance half: real `environment_profiles` blockers (same inactive/unapproved/expiring-in-14-days rule as Automation Operations' readiness panel, Packet A — one rule, not two) and real `SUITE_EXECUTION_FAILURE` items (a suite whose last real run's `execution_evidence` is `REAL_EXECUTION_FAILURE` — never a mock-adapter failure). `app.py`'s `GET .../attention-queue` route is the one place both lists are fetched (`asyncio.gather`) and merged, sorted by the shared `_SEVERITY_RANK` table (still the single ordering decision — `ENVIRONMENT_BLOCKED`/`SUITE_EXECUTION_FAILURE` rank ahead of every test-case status, since a suite/environment blocker affects every test that depends on it). This is Packet C's actual scope: Release Command Centre's own prototype vision (evidence inspector, regression funnel, next-action) turned out to already be built — split across `impact-detail.js`, `regression-suite-review.js`, and `platform-intel`'s existing next-action banner — so Packet C adds the one genuinely missing real piece instead of duplicating what already exists
│   ├── l3_gap_closer.py            # Taxonomy L3 coverage gap-closing generation
│   ├── nav_resolver.py             # ENABLE_NAV_RESOLVER — retrieval-grounded Redwood navigation
│   ├── process_map.py              # Per-job requirements/test-case process map
│   ├── readiness_engine.py         # 5-dimension 0–100 readiness score
│   ├── regression_predictor.py     # KG traversal + semantic regression-impact prediction. Wave 3 Packet 1G (ADR-085) — `project_id` is now REQUIRED (no default) and threaded into every `core.knowledge_graph.graph.KnowledgeGraph` call; `traverse()`/`find_entities()` themselves enforce project scope at the SQL level on every hop (not a post-hoc filter) via `core/knowledge_graph/graph.py`'s `_get_neighbors()`. Response fields renamed for clarity: `at_risk`→`candidate_tests`, `safe`→`lower_priority`, `coverage_score`→`module_match_coverage`; every candidate carries an immutable `tc_entity_id` (the KG entity id — never `tc_id`/`tc_name` for suite-membership identity). Fails closed to an empty report when `project_id` is falsy (2026-10-03) Findings are labelled by feature, so each one is also resolved to governed Oracle modules from its navigation path, ` - ` name segments and evidence `release_feature_label`, by exact name or alias in `data/oracle_module_registry.json` only (no substring hits, pillar names skipped). Test cases are found by BELONGS_TO edge or by their `module` property (`find_entities_by_prop`, exact project only), since script-linked cases often have no edges. Semantic candidates are picked round-robin across findings so one large module cannot fill `top_n`; `module_resolution` reports per finding which Oracle module matched, the project tests found and the candidates picked (shown on Regression Suite Review).
│   ├── regression_suite_lineage.py # Wave 3 Packet 1G (ADR-085) — the human-reviewed path from a completed Release Impact Analysis job's regression predictions to a real `automation_suite`. `build_preview()` persists nothing; resolves `RegressionPredictor` candidates against project-scoped ACTIVE `executable_test_definitions` (`core/database.py::find_active_executable_definitions_for_tc_entities()`, the repository-boundary function) and returns a `preview_hash` covering candidate ids/reasons/executable-definition id+version. `approve_regression_suite()` re-derives the preview fresh and requires the caller's `preview_hash` to still match (`StalePreviewMismatchError` → 409 otherwise); the actual suite/members/lineage insert is one atomic transaction (`core/database.py::create_regression_suite_with_lineage()`, mirroring `flow_scenario_lineage.py`'s pattern) that RE-RESOLVES every selected id again at commit time (`StalePreviewError` on mismatch — closes the TOCTOU window). New `impact_regression_suite_lineage` table (`UNIQUE(impact_job_id)` + content-hash idempotency — identical retry returns the same suite, a different selection for the same job raises `RegressionSuiteAlreadyExistsError` → 409) deliberately carries NO cross-domain foreign keys (job_history is JOBS domain, copilot_projects/users are IDENTITY — already split-backend per ADR-055) and no `ON DELETE CASCADE` on its `automation_suite_id` reference (suite deletion must never erase the approval record). Routes: `POST/GET .../impact-jobs/{job_id}/regression-suite/{preview,approve}` and `GET .../regression-suite` in `app.py`, gated by `Permission.APPROVE_AUTOMATION` + the durable `_load_authorized_completed_impact_job()` helper (never JOB_STORE) — rejects a job with no `project_id`, a job whose `project_id` doesn't match the URL's, or a job not owned by the caller. Never auto-runs the created suite — running remains the separate, unchanged `POST .../automation-suites/{suite_id}/run`. Frontend: `static/pages/regression-suite-review.js` (new page, reached via a "Build/Review Regression Suite" button on the Impact Analysis Detail page)
│   ├── release_calendar.py         # Quarterly Release Cycle pilot (2026-09-27) — Oracle's standard Cohort A cadence (quarter->month, first/third-Friday rule) read from `data/release_calendar.json`; `active_release()`/`standard_window()`/`readiness_ingestion_status()`. Stores the RULE, never a typed-in date for a specific year; a project's own confirmed dates are recorded separately (see `project_release_cycles` below), never by editing this module
│   ├── release_cycle.py            # Quarterly Release Cycle pilot — joins release_calendar.py's dates + release_whats_new.py's real catalogue + a project's configured scope into one `project_release_cycles` row. `get_or_create_cycle()`, `compute_setup_checklist()` (6 real checks, reusing `core/evidence_engine.py::get_release_assurance_attention_items`'s environment-approval rule rather than reimplementing it), `should_auto_analyze()` (fails closed unless `release_whats_new.get_release_catalog()` shows a REAL ingested catalogue — never trusts the ingestion-state flag alone, which can disagree: confirmed live, 26D's state file claims "ingested" but `data/release_features/26D.json` doesn't exist), `render_release_text()` (deterministic text from the real catalogue, never re-scraped), `signoff_gate()` (real blockers: undecided opt-ins, untriaged real failures, a non-Live last run — each flagged `overridable` or not). Auto-analyze triggers ONLY the analysis step (via the existing, unchanged `run_impact_job`, forced to `provider=groq/model=openai/gpt-oss-120b` — the confirmed-working combination while Anthropic is capped) — building/approving/running a suite and sign-off all stay explicit human actions, matching the marketing site's own "approved by a human" claim
│   ├── configuration_review.py     # Configuration Review (2026-10-03) — deterministic business-unit comparison against a reference BU, no LLM/ML. Principle: different does not mean wrong. `classify()` walks an explicit precedence per (item, BU): missing/unknown evidence → approved exception (EXPECTED_DIFFERENCE) → country rule (EXPECTED_DIFFERENCE / CONFIGURED_CORRECTLY / `on_violation`, default REVIEW_RECOMMENDED) → equals reference (MATCH) → global business rule (`control` → POTENTIAL_ISSUE, `standard` → REVIEW_RECOMMENDED) → unexplained (REVIEW_RECOMMENDED). Every finding carries `rule_source` (Reference Configuration / Country Rule / Business Rule / Approved Exception), `rule_id` and `rule_text`. `analyze()` returns `{results, summary}`; `summarize()` is the ONE source of every number the UI shows (KPIs, comparison table, action centre, headline), so the dashboard cannot disagree with the findings. Datasets are project-scoped files, `data/configuration_review/project_{id}.json` (seeded: project 685, 4 BUs, 19 items, 52 checks) — a project with no file has no feature and every route 404s. `build_report_xlsx()` backs the export. Known limits: country rules are simplified product rules, not the full Oracle localization catalogue; the dataset is seeded, not read from a live Oracle environment; review state (reviewed/action created/dismissed) is UI-level only (localStorage), no workflow engine. Frontend: `static/pages/config-review.js` (the 60-second progress view is a real timer over a request fired at the start); the sidebar entry is hidden until `GET /api/configuration-review/projects` returns a project, and feature-scoped accounts also need `config-review` in `users.allowed_features` (added for demo1)
│   ├── feature_adoption.py         # Feature Adoption (2026-10-04) — what a release's new features mean for one project; deterministic, no LLM. Data: `data/feature_adoption/releases/{release}.json` (26C = 40 features from the ingested Oracle readiness catalogue, merged and assigned to areas; 26D = provisional planning watchlist, never presented as Oracle content), `playbooks.json` (per module/area effort, impact and process assumptions), optional `project_{id}.json` implementation profile. Relevance: scope → already adopted → area not used → requires review → mapped (RELEVANT) → else POTENTIALLY_RELEVANT. Effort is a range per driver mapped to a band; impact, risk, test scope, recommendation and priority are derived with stated reasons. `matches`/`filter_features` define the filter schema the page mirrors. Review state (marked, adopted, action, dismissed) is UI-only localStorage. Known limit: project facts are seeded for project 685 only; other projects get scope-only relevance.
│   ├── release_evidence_pack.py     # Quarterly Release Cycle pilot — openpyxl workbook (Cycle/Findings/Opt-in Decisions/Suite Lineage/Runs/Triage/Sign-off History sheets), built entirely from other modules' already-computed real data; no PDF builder exists, matching the plan's own stated scope
│   ├── release_diff.py             # Release-over-release structural diff (older path)
│   ├── release_whats_new.py        # Per-release "What's New" catalog reader — see Data Flows
│   ├── scenario_builder.py         # P2P/H2R/O2C/R2R/S2P/CUSTOM end-to-end scenario builder
│   ├── seed_accounts.py            # Fixed internal-account provisioning (super_admin, demo1/2)
│   ├── source_catalog.py           # Governed Oracle-docs source catalog (SourceCatalog)
│   ├── taxonomy_coverage.py        # L0/L1/L2/L3 taxonomy coverage engine — global/platform-wide, NOT project-scoped (no taxonomy↔Knowledge Graph bridge exists). Packet UX-1 Part 2 Packet B (2026-09) added a second, genuinely project-scoped section to `static/index.html`'s Business Process Coverage page below this global tree — it does NOT extend this engine; it surfaces two already-real per-project sources instead: `core/knowledge_graph/project_process_map.py`'s existing graph-native process map (same data `pmOpenForProject()` already rendered elsewhere in a modal — reused, not reimplemented) and `core/otm_scenario_library.py`'s real `classification_totals`. Deliberately NOT a branching Pillar→Module tree (would need the taxonomy↔KG bridge, which doesn't exist) and NOT a "18 of 24 governed scenarios covered" figure (no such denominator exists in the OTM library data — confirmed by a fresh grounding pass this packet, correcting an earlier prototype assumption). `static/portal.js::_taxCovProjectSelected()` renders both sources plainly, with a `pmOpenForProject()` button reusing the existing full-graph modal rather than re-rendering the SVG inline
│   ├── tc_semantic_index.py        # Semantic test-case index (embedding-based KB-first match)
│   │
│   ├── output_builder.py           # Test-case → Excel/Word/JSON
│   ├── impact_output_builder.py    # Impact → Excel/Word/JSON
│   ├── video_output_builder.py     # Video → Excel/JSON
│   ├── config_output_builder.py    # Config workbook → Excel/Word
│   ├── estimation_output_builder.py
│   │
│   ├── knowledge_graph/            # Project-scoped entity graph — see docs/architecture/knowledge-graph.md
│   │   ├── graph.py                # Atomic upsert (add_entity/add_edge, raise KGWriteError on genuine write failure — never swallowed), traverse/find_entities, find_entity_by_prop/find_entities_by_prop (exact project-scoped lookup, no global fallback — for write paths, see docs/architecture/knowledge-graph.md). Wave 3 Packet 1G (ADR-085) — traverse()/_get_neighbors() now accept project_id, structurally excluding foreign-project entities AND edges on every hop (not a post-hoc filter); add_edge() derives kg_edges.edge_scope/edge_project_id (PROJECT/GOVERNED_GLOBAL/UNCLASSIFIED) from its endpoints' own project_id, never a caller-supplied value, and refuses a genuinely cross-project edge outright (KGWriteError). Pre-existing/UNCLASSIFIED edges fail closed — excluded from project-scoped traversal, never treated as governed-global. See docs/architecture/knowledge-graph.md
│   │   ├── entity_types.py / relations.py
│   │   ├── identity.py             # resolve_identity() — dedup, read-only
│   │   ├── ingestion.py            # submit_observations() — the one write path producers use
│   │   ├── evidence_queries.py     # Pure gap-finding query functions
│   │   ├── project_process_map.py  # Graph-native cross-job process map
│   │   └── producers/              # test_generation, execution_run, execution_feedback, video_discovery, execution_webhook (Wave 1 Packet 1.7, ADR-053)
│   │
│   ├── oracle_intelligence/        # Release Intelligence (compare_releases, feature taxonomy)
│   │   ├── release_engine.py       # OracleReleaseIntelligence.compare_releases()
│   │   ├── feature_taxonomy.py     # FeatureTaxonomy — register()/match() feature_id resolution
│   │   └── release_delta.py
│   │
│   ├── model_router/               # Task-type → model routing policy (wired into app.py, not CLAUDE.md-documented before 2026-08-12)
│   │   ├── router.py               # ModelRouter
│   │   ├── policy.py               # DEFAULT_POLICIES per TaskType
│   │   ├── registry.py / task_types.py
│   │
│   ├── prompt_store/                # Versioned system-prompt storage
│   │   └── store.py                # PromptStore, seed_default_prompts()
│   │
│   ├── evaluation/                  # Rule-based job-completion evaluators (P1, distinct from top-level evaluation/)
│   │   └── engine.py
│   │
│   └── copilot/                    # RAG AI Copilot
│       ├── embeddings.py
│       ├── vector_store.py         # ChromaDB wrapper (DO NOT change external interface)
│       ├── rag/
│       │   ├── query_engine.py     # RAG orchestration
│       │   ├── query_rewriter.py   # P2: 3-variant query expansion (ENABLE_QUERY_REWRITING)
│       │   ├── hybrid_retriever.py # P2: vector + BM25 RRF fusion (ENABLE_HYBRID_RETRIEVAL)
│       │   ├── reranker.py         # P2: cross-encoder reranking (ENABLE_RERANKING)
│       │   ├── intent_classifier.py
│       │   ├── navigation_extractor.py
│       │   └── role_prompts.py     # 5 roles: finance_user, functional_consultant, technical_consultant, project_manager, c_suite
│       └── ingestion/
│           ├── oracle_doc_scraper.py
│           ├── youtube_ingester.py
│           ├── release_ingester.py # Oracle release readiness-doc ingestion + structured feature extraction. **2026-09-29 fix**: `_extract_structured_features()` used to run ONCE PER MODULE over every one of that module's fetched pages concatenated together and then hard-truncated to 6000 chars — live-verified this silently dropped almost everything whenever a module had more than one catalogued source. Confirmed against real Oracle pages: Financials 26C alone has 46 features per Oracle's own TOC, but the entire "Finance" module (Financials+Self-Service Fin+Risk Mgmt, 3 sources) had only 11 in `data/release_features/26C.json`; Payroll 26C alone has exactly 10, which was the ENTIRE "HCM" module total across 5 combined sources — Absence/Time & Labor/Recruiting/Global HR contributed zero. Extraction now runs PER FETCHED PAGE (accumulated in `ingest_release()`'s `structural` dict as each page is fetched, not after the crawl in one merged-then-truncated call), with the per-call cap raised from 6000→20000 chars (now bounding one real page, not a whole module). `_save_structural_features()` now de-dupes rows by `feature_id`, since the same feature can legitimately appear across two chained pages. `_MAX_PAGES_PER_SOURCE` raised 15→25 as a supporting mitigation for large pillars (not proven sufficient alone — needs a real re-ingestion run to confirm). **Not yet done**: 26C/26D still need re-ingestion with `force=True` to regenerate their catalogues under the fixed pipeline — `data/release_features/26C.json`'s "51 features" is the OLD, undercounted number until that re-run happens; every downstream consumer (opt-in tracker, `should_auto_analyze`, the marketing site's "51 features" line) is reading that stale catalogue until then. See `tests/test_release_ingester_structured_features.py`
│           └── scheduler.py
│
├── agent/                          # Autonomous agent system
│   ├── agent.py                    # OracleAgent — single-agent base loop
│   ├── manager_agent.py            # ManagerAgent — pipeline orchestrator
│   ├── sub_agents.py               # MonitoringAgent, QualityAgent, KnowledgeAgent, ReportAgent
│   ├── orchestrator_agent.py       # P1: OrchestratorAgent (Goal→Plan→Execute→Validate)
│   ├── validator_agent.py          # P1: ValidatorAgent (6-check quality gate)
│   ├── tools.py                    # Tool definitions + ToolExecutor dispatch
│   ├── portal_client.py            # Authenticated HTTP session to portal API
│   ├── memory.py                   # AgentMemory — JSON persistence + Redis hybrid write
│   ├── redis_memory.py             # P0: Redis layer (TTL=24h, env-prefixed, graceful fallback)
│   ├── quality_evaluator.py        # Rubric-based job quality scoring (4 dimensions)
│   ├── knowledge_ingester.py       # URL fetch → KB storage pipeline
│   ├── report_builder.py           # Markdown insights report generator
│   ├── config_diff_engine.py       # Config workbook diff/change detection
│   ├── config_workbook_reviewer.py # AI review of config workbooks
│   ├── document_memory_agent.py    # Cross-session document-context memory agent
│   ├── kb_review_agent.py          # Weekly automated KB quality review agent
│   └── mesh/                       # AgentMesh — capability-index peer-to-peer agent dispatch (wired into app.py, not CLAUDE.md-documented before 2026-08-12)
│       ├── mesh.py                 # AgentMesh, get_default_mesh()
│       ├── base_agent.py           # MeshAgent ABC
│       ├── protocol.py             # AgentCapability, AgentMessage
│       ├── knowledge_mesh_agent.py / quality_mesh_agent.py / release_intelligence_agent.py
│
├── plugins/                        # External-integration plugin pattern (Jira, Slack) — wired into app.py
│   ├── base.py                     # Capability ABC
│   ├── registry.py                 # PluginRegistry, plugin_registry, load_builtin_plugins()
│   ├── jira/
│   └── slack/
│
├── validation/                     # P0: AI Output Validation layer
│   ├── __init__.py
│   ├── validator.py                # Schema + confidence gate (threshold 0.7)
│   ├── hallucination_detector.py   # Rule-based hallucination signals (zero LLM)
│   └── applicability_quality_gate.py # Filters findings not applicable to the client's active modules
│
├── orchestration/                  # P2: Workflow Engine (DAG)
│   ├── __init__.py
│   ├── workflow_engine.py          # task / parallel / condition node types
│   └── workflow_loader.py          # 3 built-in workflows + registry
│
├── evaluation/                     # P2: Evaluation Framework
│   ├── __init__.py
│   ├── runner.py                   # Batch evaluator — loads fixtures, writes results
│   ├── fixtures/                   # Gold-standard reference samples (JSON)
│   ├── results/                    # Evaluation run outputs (gitignored)
│   └── metrics/
│       └── correctness.py          # BERTScore / token-F1 / hallucination / token cost
│
├── generators/                     # FDD generation
│   ├── fdd_generator.py
│   ├── fdd_excel_export.py
│   ├── fdd_docx_export.py
│   └── fdd_pdf_export.py
│
├── scripts/                        # CLI utilities — 29 scripts as of 2026-08-12, not enumerated
│   │                                here (they churn often); representative ones:
│   ├── add_kb_metadata.py          # P1 migration: patches all KB JSON with new fields
│   ├── run_benchmark.py            # P2 CLI: runs evaluation framework
│   ├── build_module_registry.py    # Builds data/oracle_module_registry.json (impact-analysis's canonical module list)
│   ├── backfill_release_feature_fields.py # Enriches existing release_features/*.json with effort/how-to/benefits — never adds net-new features
│   ├── migrate_kb_to_graph.py      # One-time KB → Knowledge Graph backfill
│   └── seed_*.py / reset_demo_presentation.py # Demo/presentation data seeding (client-facing branch use only — see feedback memory on develop/demo session split)
│
├── data/                           # Static reference data + database
│   ├── oracle_modules.json         # test_generator.py's module context (nav paths/roles/test-data notes per pillar) — a DIFFERENT, older file from oracle_module_registry.json below; the two were never reconciled
│   ├── oracle_module_registry.json # impact_analyzer.py's canonical module→pillar map (118 functional modules as of 2026-08; reconciled from the older entity_registry.json — see core/impact_analyzer.py::_load_canonical_modules())
│   ├── oracle_taxonomy.json        # L1/L2/L3 process taxonomy
│   ├── release_features/{release}.json # Structured per-release feature catalog — backs release_whats_new.py
│   ├── portal.db                   # SQLite DB (runtime — gitignored)
│   └── .fernet_key                 # Encryption key (runtime — gitignored, NEVER commit — a PRIOR version of this file was committed to git history and is still unpurged, see project memory)
│
├── knowledge_base/                 # Generated KB entries (committed — persists training)
│   ├── impact_analysis/            # ~97 JSON entries
│   ├── test_generation/            # ~438 JSON entries
│   ├── video_analysis/             # 2 JSON entries
│   ├── e2e_flows/ / test_steps/ / review_queue/ / oracle_readiness/ / oracle_docs/ # newer subdirs, not yet individually documented here
│
├── agent_memory/
│   ├── agent_state.json            # Persistent agent memory (committed)
│   └── agent.log                   # Runtime log (gitignored)
│
├── static/                         # Frontend SPA
│   ├── index.html                  # Main portal
│   ├── portal.js                   # All frontend JS
│   ├── style.css                   # InfoBeans design system
│   ├── landing.html
│   └── landing-v2.html
│
├── tests/
│   ├── conftest.py                 # Shared sys.path setup for pytest
│   ├── sample_run.py               # Mock-pipeline smoke test (run via ./dev/verify)
│   ├── test_excel_counts.py        # Excel output row count assertions
│   ├── test_phase4_evidence.py     # Execution/evidence layer unit + integration tests
│   ├── test_project_isolation.py   # Cross-tenant data leakage regression test (v1)
│   └── live/
│       └── test_fusion_execution.py  # Real Oracle Fusion integration (env-gated, skipped by default)
│
├── dev/
│   └── verify.py                   # Unified verification gate — ./dev/verify, must exit 0
│
├── docs/
│   ├── DECISIONS.md                # Architecture decision log (running ADR table)
│   ├── KNOWLEDGE_SOURCES.md        # Approved knowledge-ingestion source tiers
│   ├── ACCEPTANCE_CHECKLIST.md     # Verified-claim audit of platform capabilities
│   ├── ENGINEERING_BASELINE.md     # Point-in-time test/tooling baseline (2026-08-11)
│   └── architecture/
│       └── knowledge-graph.md      # core/knowledge_graph/ — entities, producers, invariants
│
├── outputs/                        # Generated files (gitignored)
└── uploads/                        # User uploads (gitignored)
```
