# Oracle Fusion AI Portal — Architecture Guide

> **Agent constitution for Claude Code.** Always loaded. Always active.
> Covers: project structure, module responsibilities, agent system, feature flags,
> branch strategy, hooks, skills, and key data flows.

---

## Quick Start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill in API keys
python3 app.py              # → http://localhost:8000
python3 run_agent.py --mode manager   # autonomous agent (separate terminal)
```

---

## Running Tests

```bash
./dev/verify.py     # the completion gate — must exit 0 before any change is "done"
```

Wraps `pytest tests/` (`test_excel_counts.py` + `test_phase4_evidence.py` +
`test_project_isolation.py`; `tests/live/` self-skips without Oracle Fusion
env vars) and `tests/sample_run.py` (mock-pipeline smoke test), using
`.venv/bin/python3` explicitly — system `python3`/`python` are not guaranteed
to be the right interpreter. **Before considering any change complete, run
`./dev/verify` — it must exit 0.** See `docs/ENGINEERING_BASELINE.md` for the
real baseline (55 passed, 0 failed, 2 skipped as of 2026-08-11) this
reproduces/beats, and its own docstring for what's deliberately not wired in
(`scripts/audit_test_suite.py`, `scripts/build_module_registry.py` — neither
fits a zero-argument repo-wide gate; see the reasoning there).

---

## Definition of Done

A development task is not complete until:

1. Requested behavior is implemented.
2. `./dev/verify` passes (exit 0).
3. Relevant tests are added or updated.
4. Any API/schema/architecture change is reflected in CLAUDE.md (and, for
   `core/knowledge_graph/`, in `docs/architecture/knowledge-graph.md`).
5. No unrelated changes are bundled into the diff.
6. Known limitations are stated explicitly, not silently accepted.

This is the canonical definition — every `.claude/skills/*.md` file that
mentions "Definition of Done" points back here rather than restating it.

---

## Branch Strategy

| Branch | Role | Rule |
|---|---|---|
| `main` | **Production** | Only receives merges from `develop` — never commit directly |
| `develop` | **All work** | Default branch for all features, fixes, experiments |

```bash
git checkout develop        # always work here
git push origin develop     # push work
# When confirmed → merge to main via PR/MR
```

**Hooks enforce this** — direct push to `main` is blocked by `.claude/settings.json`.

---

## Project Structure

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
│   ├── regression_predictor.py     # KG traversal + semantic regression-impact prediction. Wave 3 Packet 1G (ADR-085) — `project_id` is now REQUIRED (no default) and threaded into every `core.knowledge_graph.graph.KnowledgeGraph` call; `traverse()`/`find_entities()` themselves enforce project scope at the SQL level on every hop (not a post-hoc filter) via `core/knowledge_graph/graph.py`'s `_get_neighbors()`. Response fields renamed for clarity: `at_risk`→`candidate_tests`, `safe`→`lower_priority`, `coverage_score`→`module_match_coverage`; every candidate carries an immutable `tc_entity_id` (the KG entity id — never `tc_id`/`tc_name` for suite-membership identity). Fails closed to an empty report when `project_id` is falsy
│   ├── regression_suite_lineage.py # Wave 3 Packet 1G (ADR-085) — the human-reviewed path from a completed Release Impact Analysis job's regression predictions to a real `automation_suite`. `build_preview()` persists nothing; resolves `RegressionPredictor` candidates against project-scoped ACTIVE `executable_test_definitions` (`core/database.py::find_active_executable_definitions_for_tc_entities()`, the repository-boundary function) and returns a `preview_hash` covering candidate ids/reasons/executable-definition id+version. `approve_regression_suite()` re-derives the preview fresh and requires the caller's `preview_hash` to still match (`StalePreviewMismatchError` → 409 otherwise); the actual suite/members/lineage insert is one atomic transaction (`core/database.py::create_regression_suite_with_lineage()`, mirroring `flow_scenario_lineage.py`'s pattern) that RE-RESOLVES every selected id again at commit time (`StalePreviewError` on mismatch — closes the TOCTOU window). New `impact_regression_suite_lineage` table (`UNIQUE(impact_job_id)` + content-hash idempotency — identical retry returns the same suite, a different selection for the same job raises `RegressionSuiteAlreadyExistsError` → 409) deliberately carries NO cross-domain foreign keys (job_history is JOBS domain, copilot_projects/users are IDENTITY — already split-backend per ADR-055) and no `ON DELETE CASCADE` on its `automation_suite_id` reference (suite deletion must never erase the approval record). Routes: `POST/GET .../impact-jobs/{job_id}/regression-suite/{preview,approve}` and `GET .../regression-suite` in `app.py`, gated by `Permission.APPROVE_AUTOMATION` + the durable `_load_authorized_completed_impact_job()` helper (never JOB_STORE) — rejects a job with no `project_id`, a job whose `project_id` doesn't match the URL's, or a job not owned by the caller. Never auto-runs the created suite — running remains the separate, unchanged `POST .../automation-suites/{suite_id}/run`. Frontend: `static/pages/regression-suite-review.js` (new page, reached via a "Build/Review Regression Suite" button on the Impact Analysis Detail page)
│   ├── release_calendar.py         # Quarterly Release Cycle pilot (2026-09-27) — Oracle's standard Cohort A cadence (quarter->month, first/third-Friday rule) read from `data/release_calendar.json`; `active_release()`/`standard_window()`/`readiness_ingestion_status()`. Stores the RULE, never a typed-in date for a specific year; a project's own confirmed dates are recorded separately (see `project_release_cycles` below), never by editing this module
│   ├── release_cycle.py            # Quarterly Release Cycle pilot — joins release_calendar.py's dates + release_whats_new.py's real catalogue + a project's configured scope into one `project_release_cycles` row. `get_or_create_cycle()`, `compute_setup_checklist()` (6 real checks, reusing `core/evidence_engine.py::get_release_assurance_attention_items`'s environment-approval rule rather than reimplementing it), `should_auto_analyze()` (fails closed unless `release_whats_new.get_release_catalog()` shows a REAL ingested catalogue — never trusts the ingestion-state flag alone, which can disagree: confirmed live, 26D's state file claims "ingested" but `data/release_features/26D.json` doesn't exist), `render_release_text()` (deterministic text from the real catalogue, never re-scraped), `signoff_gate()` (real blockers: undecided opt-ins, untriaged real failures, a non-Live last run — each flagged `overridable` or not). Auto-analyze triggers ONLY the analysis step (via the existing, unchanged `run_impact_job`, forced to `provider=groq/model=openai/gpt-oss-120b` — the confirmed-working combination while Anthropic is capped) — building/approving/running a suite and sign-off all stay explicit human actions, matching the marketing site's own "approved by a human" claim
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

---

## Feature Flags (all in .env)

| Flag | Default | Layer | What it does |
|---|---|---|---|
| `ENABLE_AI_VALIDATION` | false | P0 | Schema + confidence gate on all LLM outputs |
| `AI_VALIDATION_CONFIDENCE` | 0.7 | P0 | Minimum confidence score (0.0–1.0) |
| `ENABLE_REDIS` | false | P0 | Hybrid agent memory (Redis TTL + JSON fallback) |
| `REDIS_URL` | redis://localhost:6379 | P0 | Redis connection string |
| `MAX_TOKENS_PER_REQUEST` | 8000 | P0 | Hard token cap per LLM call |
| `MAX_DAILY_COST_USD` | 50 | P0 | Hard daily spend cap |
| `RATE_LIMIT_RPM` | 60 | P0 | Max job requests per minute (global) |
| `USE_NEW_AGENTS` | false | P1 | OrchestratorAgent + ValidatorAgent loop |
| `ENABLE_DEBATE_MODE` | false | P1 | Multi-model debate: parallel gen → cross-critique → synthesis |
| `DEBATE_PROVIDERS` | groq | P1 | Comma-separated secondary providers for debate (primary auto-included) |
| `ENABLE_QUERY_REWRITING` | false | P2 | 3-variant RAG query expansion |
| `ENABLE_HYBRID_RETRIEVAL` | false | P2 | Vector + BM25 RRF fusion |
| `ENABLE_RERANKING` | false | P2 | Cross-encoder post-reranking |
| `RERANKER_MODEL` | cross-encoder/ms-marco-MiniLM-L-6-v2 | P2 | Reranker model |
| `ENABLE_NAV_RESOLVER` | false | P2 | Resolve+verify Oracle Fusion Redwood navigation via retrieval (`core/nav_resolver.py`) before test-case generation, instead of letting the generator invent it |
| `ENABLE_EVIDENCE_ENGINE` | **true** | P4 | `core/evidence_engine.py` aggregation — Project Dashboard's attention queue depends on this |
| `ENABLE_FUSION_EXECUTION` | false | P4 | Real Oracle Fusion browser execution vs `automation/mock_adapter.py` |
| `ENABLE_EVIDENCE_AI_SUMMARY` | false | P4 | LLM-generated summary layered on top of evidence-engine aggregation |
| `ENABLE_ENVIRONMENT_CAPABILITY_GATE` | false | Wave 2 | `core/capability_gate.py`'s L0–L4 execution-authorization gate (ADR-060) |
| `ENABLE_EVIDENCE_METADATA_SERVICE` | false | Wave 2 | `core/evidence_service.py`'s content-addressed evidence writes (ADR-062) |
| `ENABLE_ASSURANCE_STATE_MACHINE` | false | Wave 2 | `core/assurance_engine.py`'s event-sourced approval state machine (ADR-063) |
| `ENABLE_RELEASE_CYCLE` | false | Pilot | Quarterly Release Cycle feature (`core/release_cycle.py`) — gated additionally by `RELEASE_CYCLE_PILOT_PROJECT_IDS` below |
| `RELEASE_CYCLE_PILOT_PROJECT_IDS` | (empty) | Pilot | Comma-separated project ids allowed to see the Release Cycle feature; every route 404s for any other project even when `ENABLE_RELEASE_CYCLE=true`. Currently `685` (demo1) only |

Not centralized in `core/settings.py` — read directly via `os.environ` in their
own modules instead: `ENABLE_QUERY_REWRITING` (`hybrid_retriever.py`... actually
`query_rewriter.py`), `ENABLE_HYBRID_RETRIEVAL` (`hybrid_retriever.py`),
`ENABLE_RERANKING` (`reranker.py`). Functionally identical to the others —
just don't assume every flag lives in `settings.py` when grepping for one.

**Currently active (develop branch):** most P0/P1 flags ON, plus `ENABLE_EVIDENCE_ENGINE` (defaults true), `ENABLE_ASSURANCE_STATE_MACHINE`, `ENABLE_RELEASE_CYCLE` (pilot, project 685 only). Verify against `.env` for the exact current set rather than trusting this line — it drifts.

---

## Agent Architecture

### Classic Pipeline (USE_NEW_AGENTS=false)

```
ManagerAgent
  ├─ Phase 1 ──────────── MonitoringAgent   (portal health + all activity)
  ├─ Phase 2 (parallel) ─ QualityAgent      (score jobs, add KB if score < 65/100)
  │                        KnowledgeAgent   (fetch Oracle docs, enrich KB)
  └─ Phase 3 ──────────── ReportAgent       (coverage gaps + markdown report)
```

### New Pipeline (USE_NEW_AGENTS=true)

```
ManagerAgent
  └─ OrchestratorAgent (all 7 tools, MAX_TOOL_ITERATIONS=25)
       Goal → Plan → Execute → ValidatorAgent → Replan (max 2x)

ValidatorAgent (rule-based, no LLM):
  6 checks → score 0–100 → pass if ≥ 60
  [health_check_done, activity_fetched, quality_evaluated,
   kb_enriched, report_generated, result_substantive]
```

All agents share: `PortalClient` · `AgentMemory` · `ToolExecutor` · AI client

---

## Platform Services Layer

**Undocumented here until 2026-08-12** — a fresh drift audit found this whole
layer was added (commit `3ef7152`, 2026-07-08, "platform services scaffolding")
and genuinely wired into `app.py`'s startup and live routes, but never made it
into this file. It predates/parallels the simpler per-feature architecture
documented elsewhere in this file; treat both as real and current.

- **`core/model_router/`** — `ModelRouter` (`router.py`) routes by `TaskType`
  against `policy.py`'s `DEFAULT_POLICIES`. Routes: `/api/model-router/*`.
- **`core/prompt_store/`** — `PromptStore` (`store.py`), versioned system
  prompts, seeded via `seed_default_prompts()` at startup. Routes: `/api/prompts/*`.
- **`plugins/`** (top-level, not under `core/`) — `PluginRegistry`
  (`registry.py`), `Capability` ABC (`base.py`), built-in `jira/` and `slack/`
  plugins loaded via `load_builtin_plugins()` at startup. Routes: `/api/plugins/*`.
- **`agent/mesh/`** — `AgentMesh` (`mesh.py`, `get_default_mesh()`),
  `MeshAgent` ABC (`base_agent.py`), capability-index peer-to-peer dispatch
  (`protocol.py`'s `AgentCapability`/`AgentMessage`). Built-in agents:
  `knowledge_mesh_agent.py`, `quality_mesh_agent.py`,
  `release_intelligence_agent.py`. Routes: `/api/agents/mesh*`.
- **`core/audit.py`** / **`core/rbac.py`** — audit-log writes and the 5-role
  permission model (`viewer < analyst < project_admin < org_admin <
  super_admin`, see `core/rbac.py`, 79 lines). Routes: `/api/audit`.

If you're extending this layer, check for an existing capability/route first —
`grep -rn "class.*Capability\|@app\..*model-router\|@app\..*plugins" app.py core/model_router core/prompt_store plugins agent/mesh` —
this file's own drift here is exactly the kind of gap that makes rediscovery
via grep necessary rather than trusting a doc.

---

## Fusion Test Studio (`fusion_test_studio/`)

**Undocumented here until 2026-09-05** — another real drift gap, same shape as
Platform Services Layer above: `fusion_test_studio/` is a substantial (29
files) standalone record-and-playback test-management module, built and
merged (`ba64823` "Merge standalone Fusion Test Studio" through later Packet
work), with zero prior mention in this file despite the Definition of Done
requiring architecture changes to be documented here.

**Deliberately isolated from the main portal** — its own `README.md` states
it explicitly: no imports from the Oracle AI Portal, no writes to
`data/portal.db` (`manager.py`/`sync_outbox.py` both hard-reject any DB path
ending in `portal.db`). Its own SQLite file defaults to
`<tempdir>/fusion-test-studio.db`, overridable via `FUSION_STUDIO_DB`. Its own
FastAPI app (`fusion_test_studio/api.py:app`) runs on a separate port (8090
by convention) via `uvicorn fusion_test_studio.api:app --port 8090` — no
watchdog/restart script exists for it (unlike the main portal's
`start_server.sh`), and it is never mounted into or imported by the main
`app.py`.

**Pipeline**: browser-extension or managed-Chromium recording
(`extension_bridge.py` / `browser_agent.py::ManagedRecorderAgent`) → semantic
normalization (`normalizer.py`, DOM events → `SemanticStep`s with ranked
`LocatorCandidate`s) → governed DRAFT→READY approval (`manager.py::TestManager`,
every step's `review_required` must be explicitly cleared before `approve_case()`
succeeds; `run_case()` refuses execution unless `READY`) → managed-browser
Playwright playback (`browser_agent.py::_ManagedBrowserPlaybackDriver`) →
suites/plans/immutable evidence reports (`reports` table has DB-level
`RAISE(ABORT,...)` triggers on UPDATE/DELETE).

**Locator resolution** (`_resolve_recorded_locator`, `browser_agent.py`) polls
a bounded timeout across the full ranked candidate bundle and succeeds only on
a unique match or exactly-one-currently-visible match — it never falls back to
`.first()` on genuine ambiguity (2+ simultaneously visible matches → fails
closed with a `RuntimeError` naming every candidate's match/visibility count).
Fixed (commit `c3ca33d`) for responsive UIs that keep duplicate desktop/mobile
DOM copies of the same element, revealing one after a menu animation.

**2026-09 hardening pass** (verified live against a real production defect,
RUN-1d81329f4306/step_005, and a real responsive site) added, all additive/
backward-compatible:
- **Action-retry hardening** (`_resolve_and_act`/`_perform_action`) — once a
  locator is uniquely resolved, the action itself (click/fill/etc.) is
  retried within the step's bounded timeout on a transient actionability
  failure (e.g. a menu-close backdrop/scrim still covering the target) — a
  distinct failure mode from locator ambiguity, found via live testing.
- **Frame identity** — `RecordingEvent`/`SemanticStep.frame_path` (ordered
  frame-index path, e.g. `"0/2"`), captured via `allFrames:true` extension
  injection, resolved at playback via chained `page.frame_locator(...)` up to
  depth 2 (fails closed with a clear error beyond that — never guessed).
- **Shadow-DOM-aware capture** — `event.composedPath()[0]` instead of
  `event.target` in both the extension's `content.js` and the managed
  recorder's `CAPTURE_SCRIPT`, fixing attribution for elements inside open
  shadow roots (closed roots remain a documented, platform-level limitation).
- **Ancestor-landmark context** (`RecordingEvent`/`SemanticStep.ancestor_context`,
  bounded to 3 entries) — used only as a deterministic, capped tie-break
  scoring bonus (`locators.py::locator_score_with_context`), never a
  standalone selector strategy; `locator_score()` itself is untouched.
- **Bounding-box/visibility snapshot** — captured but deliberately
  diagnostic-only (never fed into playback resolution or scoring — a
  different viewport at playback time makes recorded pixel positions
  incomparable to record time).
- **Normalized absolute-href candidate** — added alongside (never replacing)
  the raw recorded `href` literal, so relative/absolute drift between
  recording and playback doesn't break resolution.
- **Governed self-healing, now actually wired** — `healing.py::propose_healing()`
  previously existed but was never called anywhere outside its own tests.
  Now: when `_resolve_recorded_locator` exhausts its bounded wait and
  `ENABLE_LOCATOR_HEALING`/`FUSION_STUDIO_ENABLE_LOCATOR_HEALING` is on
  (off by default — zero behavior change unless opted in), one live-DOM
  rediscovery pass runs (`_attempt_healing`, simple deterministic text
  containment against the step's own `business_description`/`object_key` —
  no ML/fuzzy matching), and the result is handed to `propose_healing()`.
  `RUNTIME_RECOVERY` (confidence ≥0.95 and a live-unique match) may continue
  *that run only* — the step's stored candidates are never mutated by a
  runtime-only recovery. Every proposal (any disposition) is durably
  persisted to a new `locator_healing_events` table
  (`manager.py::record_healing_event()`/`pending_healing_events()`/
  `review_healing_event()`). A human approving a `REVIEW_REQUIRED` proposal
  (`POST /api/healing-events/{id}/review`, Studio UI: Healing Centre) causes
  the healed candidate to be **appended** (never replacing) the step's
  `locator_candidates` — preserving the original as locator history — and
  demotes the case `READY→DRAFT` if needed, re-arming `review_required` so a
  human must explicitly re-run `approve_case()`. A case can never silently
  return to `READY` after a healing approval. Rediscovery works within the
  step's own recorded frame too (`_frame_object()`/`_frame_scope()`, same
  depth-≤2 limit as ordinary resolution) — not main-frame-only.
- **Sensitive-action execution, previously entirely unreachable** — `SUBMIT`/
  `APPROVE`/`REJECT`/`DELETE`/`CANCEL` steps are correctly fail-closed-gated
  by `playback.py::readiness_errors()` behind an explicit
  `approved_for_sensitive_actions` flag, but that flag was never passed
  `True` anywhere in the codebase, and `_perform_action` had no handler for
  any of the five actions — so a governed, fully-approved sensitive-action
  test case could never actually execute even once. Fixed: `_perform_action`
  now treats them as a click on the recorded control (they are mechanically
  a click; the governance is the separate readiness gate, unchanged).
  `approved_for_sensitive_actions` is threaded end-to-end —
  `ManagedRecorderAgent.playback()` → `POST /api/cases/{id}/execute` and
  `POST /api/plans/{id}/runs`' new `confirm_sensitive_actions` query
  param/body field (default `False` — no behavior change unless the caller
  explicitly opts in per execution). `GET /api/cases/{id}/readiness` also
  gained `has_sensitive_actions` so a caller (UI) can decide whether to
  prompt for confirmation before executing.

`static/studio.js`'s run flow checks `GET .../readiness?confirm_sensitive_actions=true`'s
new `has_sensitive_actions` field before executing and prompts for an explicit
confirmation if the test contains one, only then passing
`confirm_sensitive_actions=true` to the execute call.

**Known limitations, this pass**: closed-shadow-DOM traversal beyond the
click-target fix itself; iframe nesting depth >2 (capture records the full
path, playback fails closed with a reviewable error, for both ordinary
resolution and healing rediscovery); no visual/pixel diffing; `page_url`/
ancestor-context never influence scoring outside the opt-in
healing-rediscovery path.

**2026-09 record & playback UX hardening pass** — a full 3-agent UX
evaluation (recording flow, review/playback flow, real-Oracle-Fusion locator
reliability) found the *engine* (above) had pulled ahead of the surrounding
*product experience*. Nine additive, backward-compatible units closed the
highest-leverage gaps:
- **Screenshot evidence, previously nonexistent** — the UI already claimed
  "Evidence policy: Recorded runs only," but `StepResult` had no screenshot/
  timing field at all. `StepResult` gained `screenshot_path`/`duration_ms`
  (both `Optional`, default `None`); every playback step (pass or fail) now
  gets a best-effort `page.screenshot()` into a per-driver-instance folder
  under `EVIDENCE_ROOT` (tempdir default, `FUSION_STUDIO_EVIDENCE_DIR`
  override), served via a new path-traversal-checked `GET
  /api/evidence/{relative_path}` route.
- **Review/run UX now uses data the backend already computed** —
  `static/studio.js`'s run results render a full per-step table (status/
  message/duration/screenshot) instead of only the first failure; the review
  screen shows a live readiness checklist computed from the in-memory draft
  as steps are checked off (not only a pre-run `confirm()` gate); a "Mark all
  steps reviewed" bulk action; Healing Centre shows a real before/after
  locator diff plus where it was found. This also surfaced a real gap:
  `HealingProposal.page_url`/`ancestor_context` existed on
  `record_healing_event()`'s signature but nothing ever populated them —
  fixed by adding them to `HealingProposal` itself (additive/defaulted) and
  threading them from `_attempt_healing`'s live rediscovery through to
  storage.
- **Actionable error hints** — `ExtensionBridgeError` gained an optional
  `hint` field for the small, enumerable set of recoverable causes (expired
  pairing code, unauthorized session, recording unavailable, event limit,
  empty recording). Wire-compatible: `HTTPException` detail stays a plain
  string unless a hint is attached, in which case it becomes
  `{message, hint}`; both frontend error paths (`studio.js`'s `apiJson`, the
  extension's `service-worker.js api()`) combine them into one string,
  unchanged when there's no hint.
- **Recording overlay: undo, drag, badge** — capture is now debounced 600ms
  before flushing to the server (was: flushed immediately), giving a real
  window for a new `DELETE_LAST_EVENT` message to pop a misclick before it's
  ever sent (only ever pops a still-buffered event — an already-flushed one
  is corrected via the existing post-hoc Studio review edit, never
  retroactively deleted). The overlay is now draggable, position persisted
  per-origin in `chrome.storage.local`. `chrome.action.setBadgeText` shows
  "REC" while recording, clearing on finish. All three verified against the
  real unpacked extension via Playwright (`launch_persistent_context` +
  `--load-extension`, the existing opt-in `RUN_EXTENSION_TESTS` harness) —
  including a real bug caught live: the drag listener was only bound on the
  overlay's first creation, but its `innerHTML` (and therefore its header
  element) is rebuilt on every re-render, so dragging silently stopped
  working after the very next captured action; fixed by rebinding every
  render, matching how every other overlay button handler already works.
- **Live action preview during recording** — the overlay shows the last 3
  captured actions in readable form ("Navigate to example.com", "Select
  Submit Order") instead of only a running count, using the same phrasing
  table as `normalizer.py::ACTION_DESCRIPTIONS`. Only the target's name/
  label is ever shown, never an entered value. This is the first place
  page-authored text is rendered into the overlay's `innerHTML`, so it's now
  HTML-escaped — a real XSS surface the count-only overlay never had,
  verified via a live element with markup in its accessible name.
- **Healing rediscovery survives routine label rewording** —
  `_attempt_healing`'s plausibility filter required a live element's ENTIRE
  name to appear as a literal substring of the recorded
  `business_description`/`object_key`; a one-word rewording ("Submit Order"
  → "Submit the Order") broke matching outright, with zero audit trail.
  `locators.py::text_similarity()` adds deterministic, bounded token-overlap
  (Jaccard) plausibility — explicitly **not** ML/embedding-based or fuzzy
  edit-distance — as an OR alongside (never replacing) exact substring
  containment. `propose_healing()`'s confidence thresholds are completely
  unchanged; this only widens what gets a chance to be scored.
- **Row/cell-aware locator strategy** — addresses the ADF/Redwood
  dynamic-row-id gap: a cell's own control (an inline Edit/Delete link) often
  has no stable identity, and every row repeats the same control with an
  identical accessible name, making role/text candidates genuinely
  ambiguous, not just low-confidence. A new `row_cell` candidate activates
  when the recorded element sits inside a row ancestor (`tr`,
  `[role="row"]`, or `[data-oj-subid]`) that itself carries a known stable
  attribute (`data-oj-subid`/`data-testid`/`data-test-id`/
  `data-automation-id`/`id`) — scoped to that attribute plus the target's
  position among the row's direct children. Fails closed by design: a
  text-derived row key (e.g. a customer name) is deliberately never used,
  since row text legitimately differs between recording and playback
  environments. `RecordingEvent`/`SemanticStep.row_context` (additive,
  validated, defaulted `None`) threaded identically through the extension,
  managed-recorder, and normalizer paths. Verified both via a Playwright
  fixture (three identically-named "Edit" buttons across three table rows,
  genuinely ambiguous via role/text alone, correctly disambiguated via
  `row_cell`) and live through the real extension end-to-end.
- **Data-driven (parameterized) execution, previously a name with no
  engine** — `ValueBinding.classification == "VARIABLE"` existed since the
  initial hardening pass but nothing resolved it. `playback.py::run_flow()`
  gained an optional `data_table` param: each `VARIABLE` step's value is
  looked up by its `reference` from the current row, and the flow runs once
  per row against the same browser session. A row missing a referenced
  variable fails that row closed (`status: "ERROR"`) without aborting the
  rest of the run. Every caller that omits `data_table` gets the exact same
  single-flat-result shape as before; the data-driven path returns a new
  top-level `rows` list instead, so the two shapes are never ambiguous.
  Wired into `POST /api/plans/{id}/runs`' `RunIn.data_table` (capped at 200
  rows) — deliberately not the single-case ad-hoc execute route, which takes
  query params only and has no natural home for a row-list body.
- **Bounded run-level retry, narrowly scoped** — extends the existing
  step-level action-retry (within `_resolve_and_act`) with a run-level retry
  for a Playwright `TimeoutError` on the run's **very first step only**,
  labeled `auto_retried` in the result. Deliberately narrow as a safety
  constraint: nothing else has executed yet at that point, so a retry can
  never double-execute a side-effecting step already completed further into
  the flow (a `SUBMIT` that already fired, a row already created) — a
  transient failure later in the flow is never retried at the run level.
  Classification is an ALLOWlist (`{"TimeoutError"}`), not a denylist:
  `RuntimeError` covers both a genuinely-ambiguous locator (retrying won't
  help) and structural/config errors that retrying would just repeat;
  `AssertionError`/`SecurityPolicyError` are real logic/policy failures,
  never retried at any position.

**Known limitations, this pass**: no drag-and-drop or multi-select step
type **(closed — see the 2026-09 drag-and-drop & multi-select pass below)**
(both common in Fusion — Kanban-style approval boards, multi-row bulk
actions — neither has an `ALLOWED_ACTIONS` entry); no visual/pixel
regression diffing (still, as above); closed-shadow-DOM traversal and
iframe depth >2 (still, as above); no cross-browser or parallel execution
(Playwright/Chromium only, single-threaded); no CI/scheduling integration
(standalone FastAPI app, no webhook/cron trigger); no environment-variable
substitution wired at the contract level (the `ENVIRONMENT_VALUE`
classification exists but nothing resolves it, unlike `VARIABLE` above); the
row-context attribute allowlist doesn't filter out a dynamic-looking row
`id` the way `locators.py::DYNAMIC_ID_RE` does for a plain element `id` — a
dynamic row key just wastes one candidate-resolution attempt rather than
causing incorrect behavior, but isn't as robust as it could be. All logged
as real gaps from the UX evaluation, not attempted in this pass to keep it
scoped — see `.claude/plans/crystalline-drifting-sloth.md` for the full
evaluation and the explicit backlog.

**2026-09 drag-and-drop & multi-select step-type pass** — the first backlog
item from the UX hardening pass above. Both step types were previously
impossible to record or play back at all (`ALLOWED_ACTIONS` had no entry for
either). Seven additive units:

- **Schema** — `SemanticStep` gains `target_locator_candidates` (the
  `DRAG_AND_DROP` drop target; `locator_candidates` continues to mean the
  drag source) and `additional_targets` (a list of locator-candidate bundles,
  one per `MULTI_SELECT` element after the first). `RecordingEvent` gains a
  `target_role`/`target_name`/`target_label`/`target_attributes` quartet used
  only by `DRAG_AND_DROP` capture. Every field defaults empty, so existing
  single-target steps and stored flows round-trip unchanged; a fail-closed
  cross-check rejects the new fields being populated on the wrong action.
- **Extension capture** (`content.js`) — new `dragstart`/`drop`/`dragend`
  listeners paired via a single module-scoped slot (HTML5 drag is
  one-at-a-time per spec). A cancelled drag (`dragstart` → `dragend`, no
  `drop`) sends nothing — fail-closed. Captures **native HTML5
  drag-and-drop only** (a `draggable` element plus native events); Oracle
  Redwood's `oj-list-view`/table row-reorder generally use native DnD, but a
  custom pointer/mousedown-based drag simulation is not captured — a known,
  documented gap, not attempted via pointer-event simulation. `MULTI_SELECT`
  has no dedicated capture: it's synthesized post-hoc (see below), so
  `content.js` needed no new listener for it.
- **Playback** (`browser_agent.py`) — `_resolve_and_drag()` resolves source
  then target within one shared step timeout (not doubled), naming which
  side failed on error, and never calls Playwright's native `drag_to()`
  unless both resolved. `_resolve_and_multi_select()` resolves **all** N
  locators in a read-only first pass before clicking any of them — a
  resolution failure partway through means zero clicks happened, never a
  partial selection (worse than none for a caller about to fire a bulk
  DELETE/APPROVE on whatever ended up selected).
- **Healing, both sides of a drag** — `HealingProposal`/`propose_healing()`
  gain a `side` param (`"source"` default, `"target"` for a drop-target
  failure) — audit/routing metadata only, never affects confidence or
  disposition. `_resolve_and_drag()` owns its own healing fallback for
  either side; `manager.py`'s `locator_healing_events` table gains a `side`
  column (migrated, defaulted `'source'`) and `review_healing_event()`
  branches on it to append an approved candidate into the correct locator
  field (`locator_candidates` vs. `target_locator_candidates`), never the
  wrong one. `MULTI_SELECT` gets no healing wrapping at all — a larger,
  separate scope decision not attempted here (see backlog below).
- **Multi-select is a post-hoc Studio merge, not live-captured** — during
  recording, each checkbox click is an ordinary `CLICK` step (zero
  extension changes for capture). In Studio review, selecting 2+ contiguous
  `CLICK` steps and clicking "Combine into multi-select"
  (`TestManager.combine_into_multi_select()`, `POST
  /api/cases/{case_id}/combine-multi-select`) merges them into one
  `MULTI_SELECT` step, demoting `READY`→`DRAFT` the same way healing
  approval already does. Deliberately **terminal**: a selection containing
  any non-`CLICK` step — including an existing `MULTI_SELECT` step — is
  rejected outright; to change a selection, delete and re-combine from
  scratch rather than adding a second, incremental-mutation code path. The
  Studio checkbox/button gating is convenience only; the manager call is
  the actual enforcement, same principle `readiness_errors()` already
  applies to the Run button.

**Known limitations, this pass**: multi-select healing is out of scope
(drag-and-drop healing covers both sides, but a multi-select's several
independent targets are not — logged, not attempted); drag-and-drop capture
is native-HTML5-only, a custom pointer-based drag simulation is not
captured; a `MULTI_SELECT` merge cannot be extended or un-merged in place
(delete and re-combine instead); every other backlog item from the 2026-09
UX hardening pass above **(iframe depth and cross-browser playback closed —
see the pass immediately below; closed-shadow-DOM and the ADF locator
library backlog items were investigated and dropped — see the same pass)**
(visual/pixel regression diffing, parallel execution, CI integration,
environment-variable substitution) remains open and unattempted.

**2026-09 iframe depth, closed-shadow investigation, and cross-browser
playback pass** — three of four originally-requested backlog items; the
fourth (full ADF component-aware locator library) was investigated and
dropped before any code was written — see below.

- **Iframe depth cap raised, 2 → `MAX_FRAME_DEPTH = 5`** — the "2" turned
  out to be an arbitrary constant on the *playback side only*
  (`browser_agent.py`'s `_frame_scope()`/`_frame_object()`); capture
  (`content.js`, `CAPTURE_SCRIPT`) and `contracts.py`'s `FRAME_PATH_RE`
  already recorded/accepted arbitrary depth, and nothing in Playwright's
  `FrameLocator` structurally breaks past depth 2 — confirmed by raising the
  cap and resolving a real 3-level-nested-iframe fixture that previously
  failed. `MAX_FRAME_DEPTH` is a named module constant now, not a bare
  literal, kept bounded (not unbounded) to preserve the existing
  fail-closed behavior for a pathological or malformed `frame_path`.
- **Closed-shadow-DOM: investigated, corrected, and dropped — not just
  "hard," genuinely undetectable.** The original plan for this item assumed
  `composedPath()[0]` still exposes the true element inside a *closed*
  shadow root (only `.shadowRoot` being access-restricted). Direct testing
  against real Chromium disproved this: for a closed root, **both**
  `event.target` and `composedPath()[0]` retarget to the shadow host —
  identical to how a plain element with no shadow root at all looks from
  outside. There is no standard DOM API that distinguishes "this host just
  silently ate a click meant for its closed-shadow internals" from "this
  was an ordinary non-interactive click" — closed mode is designed to make
  exactly that distinction unavailable. A heuristic (e.g. custom-element-tag
  detection) was considered and explicitly rejected — it would produce
  false positives on ordinary non-interactive clicks, conflicting with this
  tool's consistent no-fuzzy-matching standard for anything user-facing.
  Today's actual behavior (the host usually doesn't match capture selectors,
  so nothing is captured, silently) is already the least-bad available
  outcome; no code change was made. Do not re-attempt a
  `composedPath()`/`getRootNode()`-based detection approach in a future
  pass — it has been tried and conclusively disproven, not merely
  deprioritized.
- **Cross-browser playback (Firefox/WebKit), scoped to execution only** —
  `_ManagedBrowserPlaybackDriver` gained a `browser_type` param
  (`"chromium"` default) launching via `getattr(runtime, browser_type)`;
  nothing in the driver relied on a Chromium-only API, confirmed by running
  real recorded-click playback against all three engines. Deliberately
  **not** applied to `ManagedRecorderAgent`'s own recording path (still
  Chromium-only, matching the also-Chrome-only extension recording path) —
  recording is about building good locators against one reference browser,
  not exercising cross-browser compatibility. Threaded through as an
  execution-time parameter (`POST .../execute`'s `browser` query param,
  `RunIn.browser`), the same pattern `headless` already uses — not a new
  `contracts.py` schema field, since browser choice is a property of one
  run, not of the recorded test itself.
- **Full ADF component-aware locator library — dropped before
  implementation.** Research found no real Oracle ADF/Redwood/OJET
  component taxonomy anywhere in this repo (`data/oracle_taxonomy.json` is
  a business-process taxonomy, not a UI-component one), and no
  currently-documented locator pain point left unaddressed beyond what
  `row_cell` (dynamic rows) and the drag-and-drop pass (native-only
  capture) already cover — no LOV-popup/tab-strip/accordion/date-picker gap
  is named anywhere in code comments or this file. Building a "library"
  without a real Oracle document to ground new component types in would
  mean inventing behavior — the opposite of how every existing locator
  strategy here was built. If a real, named Oracle Redwood component starts
  causing locator failures, scope a strategy for that specific component
  the same way `row_cell` was built (a new candidate in
  `build_locator_candidates()`, scored to fit the existing stability/
  uniqueness/readability weighting) — not a speculative general "library."

**Known limitations, this pass**: parallel execution (today every run
funnels through one single-threaded background `RecorderWorker` holding
one shared `ManagedRecorderAgent` instance, fully serialized — a
worker-pool restructure, not a small change, deliberately deferred to its
own future pass rather than bundled here) and a Studio UI browser-select
control (cross-browser playback is API/engine-only this pass) both remain
open. Closed-shadow-DOM and the ADF locator library are not "open" in the
usual sense — see above, both were actively investigated and found not
worth attempting, not merely skipped for time.

**2026-09 enterprise hardening pass** — three parallel research passes
(reliability/concurrency, security/multi-tenancy, observability/UX) audited
the whole record/playback pipeline against what a real QA/engineering org
running this daily against production Oracle Fusion environments actually
needs, cross-checked against every prior pass above so nothing already
fixed was re-flagged. Found: **zero authentication anywhere** (`project`
was a client-supplied free-text string with no tenant binding — anyone
reaching port 8090 could read/execute/approve/publish anything), no audit
trail, a plaintext-credential gap unique to the managed-recorder's capture
path, an unbounded worker queue with no backpressure, a genuinely-hung
Playwright call capable of wedging the single shared worker forever with no
recovery, zero logging in any production code path, a hardcoded `/health`
stub, unbounded evidence-screenshot growth, and no cap on `flow.steps`.
Closed with ten additive units:

- **Auth & RBAC** (`fusion_test_studio/auth.py`, new) — a self-contained
  API-key + 3-tier role model (`viewer < operator < admin`), deliberately
  *not* JWT/session-based: this standalone module has no user directory of
  its own, and `DESIGN.md` already names bridging to the main portal's
  `core/auth.py`/`core/rbac.py` as deliberate future integration work, not
  something to improvise here. `FUSION_STUDIO_API_KEYS` (`key:role:actor_name`
  triples, comma-separated) is parsed once at import; **fails closed** — every
  gated route returns 401 if the variable is unset, matching the existing
  `if not ALLOWED_RECORDING_HOSTS: raise HTTPException(503,...)` philosophy
  rather than silently allowing everything through. `require_role(min_role)`
  is a FastAPI dependency on every route in `api.py` except `GET /health`
  and the extension's own pairing-derived bearer-token routes (`claim`/
  `append_events`/`finish` — already single-use/expiring/scoped, a different,
  already-reasonable device-auth mechanism, not a human operator).
  `POST /api/extension/pairings` (creating a pairing code, a human/Studio
  action) is now operator-gated, closing the "anyone can mint a pairing for
  any project" hole. `ReportIn.approved_by`/`HealingReviewIn.reviewer` stay
  in the request models for wire compatibility, but the value actually
  **stored** is always the authenticated actor's name, never the
  client-supplied string.
- **Audit trail** (`manager.py`) — new append-only `audit_log` table (same
  `RAISE(ABORT,...)` immutability-trigger pattern as `reports`):
  `record_audit_event()`/`audit_events()`, called from `api.py` after every
  state-changing route (case create/update/approve/combine, execute/run,
  healing review, publish, evidence prune). `GET /api/audit?project=...`
  (admin-only) lists a project's trail.
- **Credential-capture parity fix** (`browser_agent.py`'s `CAPTURE_SCRIPT`)
  — the managed-recorder's own `change` listener now nulls an
  `input[type="password"]`'s value at the source, exactly matching the
  browser extension's `content.js`, which already did this. `_capture()`
  still classifies the field `SENSITIVE_REDACTED` from `field_type` even
  though no value was ever sent, so the audit signal survives — only the
  plaintext leak is closed, not the reviewability of "this step touched a
  secret."
- **Worker resilience** (`agent_runtime.py`, rewritten) — `RecorderWorker`
  gains a **generation** concept. Python threads can't be forcibly killed,
  so a genuinely wedged Playwright call can never be interrupted; the fix
  stops routing new work to a worker that has proven itself stuck rather
  than trying to un-stick it. Bounded `queue.Queue(maxsize=25)`; `call()`
  raises `WorkerBusyError` (→ 503) on `queue.Full` instead of an unbounded
  wait. On a `concurrent.futures.TimeoutError`, the worker checks whether
  the generation that call was queued against is still active and, if so,
  atomically swaps in a fresh queue/thread/`ManagedRecorderAgent` — every
  *subsequent* call is served immediately by the new generation. The old,
  stuck thread (and its now-orphaned browser instance) is abandoned rather
  than allowed to block the whole app forever. Not true parallelism — a
  single wedged call now costs one abandoned thread, not a permanent
  outage. `status_snapshot()` (`{generation, queue_depth, last_error,
  last_error_at}`) backs the real `/health` below.
- **Clean state on a partial recording-start failure** (`browser_agent.py`)
  — `ManagedRecorderAgent.start()` now resets fully (via the existing
  `close()`) on any setup-time exception; previously a partial failure left
  `self._session_id` set, and the existing "another recording is already
  active" guard then permanently locked out all future recording for the
  life of the process.
- **Structured logging + real health** (`fusion_test_studio/logging_config.py`,
  new) — a self-contained JSON logger (deliberately not importing
  `core.logging_config`, matching this module's existing intentional
  isolation from the main portal), same `ts/level/logger/msg` line shape as
  the portal's production format. Logged at recording start/finish/error,
  playback start/finish/error, and every busy/timeout path below. `GET
  /health` now returns `{"status": "ok"|"degraded", "db": bool, "worker":
  {...}}` — a real DB reachability check plus the worker's
  `status_snapshot()` — instead of a hardcoded literal. A global
  `@app.exception_handler(Exception)` guarantees every unanticipated
  exception still returns `{"detail": {"message": "internal error",
  "error_id": "..."}}`, never a raw traceback, logged with the same
  `error_id` for correlation.
- **Evidence retention & payload limits** — `browser_agent.py::prune_evidence()`
  deletes per-run screenshot directories older than
  `FUSION_STUDIO_EVIDENCE_RETENTION_DAYS` (default 30); `POST
  /api/admin/evidence/prune` (admin-only) triggers it on demand, audited.
  `contracts.py`'s `FlowDefinition.validate()` gained `MAX_STEPS_PER_FLOW =
  500` — a named, generous bound (no real Fusion flow approaches this),
  fail-closed the same way every other bound in that module already works.
- **Rate limiting** (`fusion_test_studio/ratelimit.py`, new) — a small
  in-memory token-bucket (no shared Redis — this is correctly a
  single-process app, since `RecorderWorker` itself only makes sense with
  exactly one), keyed by the authenticated actor's key (IP for the few
  pre-auth routes). `FUSION_STUDIO_RATE_LIMIT_RPM` (default 120); exceeding
  it returns 429.
- **SQLite concurrency tuning** (`manager.py`) — `PRAGMA journal_mode=WAL`
  (set once at `__init__`) and `PRAGMA busy_timeout=15000` (up from the 5s
  driver default) reduce (not eliminate) `database is locked` risk under
  concurrent writers hitting `combine_into_multi_select`/
  `review_healing_event`'s `BEGIN IMMEDIATE` sections;
  `sqlite3.OperationalError` is now also caught at the specific routes that
  can raise it, alongside `WorkerBusyError`/`concurrent.futures.TimeoutError`
  (a `_BUSY_EXCEPTIONS` tuple in `api.py`) → a clear 503, not an
  unstructured 500.
- **Studio UI carries the new auth requirement** — `static/studio.js` gates
  app bootstrap on `ensureApiKey()`, a real `<dialog>` (reusing the same
  pattern every other Studio dialog already uses, never a blocking native
  `prompt()`) that stores the entered key in `localStorage` and attaches
  `Authorization: Bearer <key>` to every request via a `fetchApi()` wrapper.
  `dev_server.sh` exports its own clearly-labeled local dev key so local
  iteration needs no extra setup; a real deployment always sets its own
  `FUSION_STUDIO_API_KEYS`. The opt-in real-extension test harness
  (`test_extension_runtime.py`) pre-seeds `localStorage` via
  `context.add_init_script()` so it never hits the sign-in dialog, and its
  raw `urllib.request` calls to `/api/extension/pairings` now carry the
  same dev key.

**Known limitations, this pass**: still one process / one `RecorderWorker`
— hardened against a single stuck call, not immune to genuine load (a real
capacity ceiling remains; true horizontal/multi-process execution is
unchanged from the prior pass's own backlog). No portal SSO/JWT bridge —
this pass's API-key/role model is this module's own boundary, a deliberate
scope decision (see `DESIGN.md`), not a shortcut around building real
shared identity. No frontend pagination/search UI for 500+ cases (the
backend already supports `q`/`tag` search — wiring it into the UI, plus
list pagination, is a separate frontend effort). No case export/import
wiring (`package.py`/`integration.py` already have signed export primitives
with zero routes/UI calling them) and no case version history/diff
(`revision` remains optimistic-concurrency-only, no prior-revision
storage) — both real, separately-scoped features, not attempted here.

---

## API Routes

**This table is illustrative, not exhaustive** — `app.py` has ~150 routes as of
2026-08-12 across many feature areas. When you need the exact current set for
an area, `grep -n "@app.\(get\|post\|put\|delete\)" app.py` rather than trusting
this table for anything beyond the routes each row names. Verified against a
fresh grep on 2026-08-12; the paths below (no stale `/api/jobs/*` or `/api/activity`
guesses) are correct as of that date.

| Method | Path | Description |
|---|---|---|
| `POST` | `/auth/register` | Register user (self-registration is closed for this internal deployment) |
| `POST` | `/auth/login` | Login → JWT |
| `POST` | `/upload` | Start test generation (multipart: file, module, oracle_release, provider, model, doc_type) |
| `POST` | `/scenario/generate` | Start end-to-end scenario generation (P2P/H2R/O2C/etc.) |
| `POST` | `/impact/analyze` | Start release impact analysis |
| `POST` | `/enterprise/impact` | Enterprise-provider variant of impact analysis |
| `POST` | `/video/upload` | Start video-to-test-case analysis |
| `GET` | `/status/{job_id}` | Poll job status |
| `GET` | `/download/{job_id}` | Download job output (format via query param) |
| `GET` | `/history` | Current user's job history |
| `GET` | `/agent/activity` | All users' jobs (agent use) |
| `GET` | `/kb/entries`, `/kb/upload`, `/kb/stats` | KB CRUD/search (not `/api/knowledge-base` — that route does not exist) |
| `POST` | `/api/copilot/sessions` | Create/resume a copilot chat session |
| `POST` | `/api/copilot/chat` | RAG copilot query (session-based; not `/api/copilot/query` — that route does not exist) |
| `GET` | `/api/cost-stats` | Live cost + rate telemetry (auth required) |
| `POST` | `/api/v1/workflows/run` | Execute named workflow |
| `GET` | `/api/v1/workflows` | List available workflows |
| `GET` | `/api/copilot/projects` | Org-visibility-aware project list (`get_visible_projects`) |
| `GET`/`POST` | `/api/copilot/projects/{id}/...` | Large route family — process-map, executions, test-cases, automation-suites, upload, jobs (Analysis History tab); see `backend-api-change.md` skill and `docs/architecture/knowledge-graph.md` before adding to it |
| `GET` | `/api/copilot/projects/{id}/automation-suites/{suite_id}/operations` | Packet UX-1 Part 2 Packet A (2026-09) — Automation Operations inspector data for one suite: `failure_triage` (real `automation/runner.py` `failure_classification`, bucketed into Mapping issue/Environment mismatch/Real failure/Needs review via `core/database.py::get_suite_failure_triage()`), `evidence_distribution` (each suite member's LAST run classified individually via `_classify_execution_rows()` — not one shared batch verdict like `get_automation_suites()`'s `execution_evidence` field), `pass_rate_trend` (`get_suite_pass_rate_trend()`, only over runs tagged with the new `execution_runs.suite_id` column — see below), and `members` (trimmed `get_suite_member_definitions()` rows — tc_id/environment_binding/version/status only, steps_json dropped). Deliberately a separate route from the list route (4 extra queries per suite, only needed once an inspector is opened). Frontend: `static/portal.js`'s `automationInspectorOpen()` renders this across a 6-tab panel (Overview/Tests/Evidence/Failure Triage/Run History/Actions) — Overview/Tests/Actions render from data already in hand (the cached suite row + this route's `members`), no fabricated "recommended action" or live-progress ticker (none exists — see the Automation Operations non-goals below). The suites list itself is grouped by `scope_label` (the only real grouping dimension `automation_suites` has — there is no release/process column) |
| `GET` | `/api/copilot/projects/{id}/environments` | `active_only` query param now defaults `true` (unchanged contract) but the frontend's new Automation Operations readiness panel passes `?active_only=false` to also see inactive/never-approved profiles, rendered as real blockers (`_automationRenderEnvironmentReadiness()` in `portal.js`) |

**Known limitation, Packet A (2026-09):** `static/portal.js`'s pre-existing top-level
"View Failures" modal (`automationFailuresModalOpen`, fed by `getLastRunFailures()`/
`_categorizeFailure()`) still assigns each failure a category via a deterministic
**hash of the test-case id** — a stable-looking but fabricated categorization, not
`automation/runner.py`'s real `failure_classification` column. The NEW per-suite
"Failure Triage" tab in the suite operations inspector (added this packet) uses the
real column and is honest. The two are not yet reconciled — the old modal was left
as-is to keep this packet's diff scoped to the suite inspector, not a rewrite of the
existing top-of-page failures modal. Do not treat the old modal's categories as real
when working nearby; replacing `_categorizeFailure()` with the real per-run
classification is legitimate, scoped follow-up work, not done here.
| `GET`/`POST`/`PATCH` | `/api/copilot/projects/{id}/flows`, `/flow-versions/*`, `/objects/*` | Wave 3 Packet 3.5 (ADR-069) — Flow Builder: create/list/get flows; get/patch/submit/approve/reject/activate/new-draft flow versions + version compare; create/list/get objects + locator updates. Thin HTTP layer over `core/automation_flow_engine.py`/`core/automation_object_repository.py` — `CREATE_JOB` gates authoring, `APPROVE_AUTOMATION` gates approve/reject/activate |
| `POST` | `/api/admin/otm-scenario-library/register`, `/rollback`; `GET` `/inspect-dependents` | Wave 3 Packet 1C (ADR-080) — admin-only (`MANAGE_INGESTION`) idempotent registration / confirmed rollback / dependents-report for the governed OTM Scenario Library ("Global 3PL and Transportation Operations") collection. No project scope — registers the shared collection once. Registration also idempotently projects Transportation Management into the existing Knowledge Graph — see `core/otm_scenario_library.py` above |
| `GET` | `/api/copilot/projects/{id}/otm-scenario-library` | Org-visibility-checked read of the 28-scenario collection (titles + Oracle source snapshots) + frozen conceptual journey + this project's overlay + journey draft. No Run/Automate action exists here — nothing in this collection is executable |
| `GET`/`PUT` | `/api/copilot/projects/{id}/otm-scenario-library/overlay` | Owner-only write, org-visible read. `PUT` is FULL REPLACEMENT — an omitted/blank field is cleared, never preserved by merge. Strict Pydantic validation (known fields only, string values, length/payload caps, secret-pattern rejection) |
| `GET`/`POST`/`PATCH`/`DELETE`/`PUT` | `/api/copilot/projects/{id}/otm-scenario-library/journey-draft/*` | Owner-only writes, org-visible read. Project-scoped journey customization (add/remove/replace/reorder/reset) over the frozen global journey — the global `otm_scenario_library_journey_steps` rows are never written by these routes |
| `GET` | `/api/copilot/projects/{id}/release-cycles/current` | Quarterly Release Cycle pilot (2026-09-27) — get-or-create the cycle for the currently active release, auto-triggering a real impact-analysis job (`core/release_cycle.py::should_auto_analyze`) the first time setup is complete and the release has real published content. Pilot-gated: 404 for any project not in `RELEASE_CYCLE_PILOT_PROJECT_IDS` |
| `PUT` | `/api/copilot/projects/{id}/release-cycles/{release}/dates` | Owner-only project-confirmed date override, replacing `core/release_calendar.py`'s standard Cohort A guess |
| `GET`/`PUT` | `/api/copilot/projects/{id}/release-cycles/{release}/opt-in-decisions` | Real catalogue opt-in features + effective (latest) decision per feature. `PUT` is append-only (`release_opt_in_decisions`), audited |
| `GET`/`POST` | `/api/copilot/projects/{id}/release-cycles/{release}/sign-off`, `/sign-off/{action}` | Wraps `core/assurance_engine.py`'s DRAFT→EVIDENCE_PENDING→VALIDATED→APPROVED state machine. Before VALIDATED, `core/release_cycle.py::signoff_gate()` must report ready, or every blocker must be overridable with a non-blank `override_reason` (recorded on the assessment row). `Permission.APPROVE_AUTOMATION`, requires `ENABLE_ASSURANCE_STATE_MACHINE` |
| `GET` | `/api/copilot/projects/{id}/release-cycles/{release}/evidence-pack` | Downloads the real Excel evidence pack (`core/release_evidence_pack.py`) — Cycle/Findings/Opt-in Decisions/Suite Lineage/Runs/Triage/Sign-off History, no PDF builder |
| `POST` | `/api/copilot/projects/{id}/flow-versions/{version_id}/execute` | Wave 3 Packet 3.6 (ADR-070) — runs one ACTIVE flow version through `core/flow_execution_engine.py` (MockAdapter today). `EXECUTE_AUTOMATION` permission, owner-only project check, background job pattern identical to the tc-level `/execute` route |
| `POST` | `/api/copilot/projects/{id}/flow-versions/{version_id}/generate-draft-steps` | Wave 3 Packet 3.10 (ADR-071) — drafts a DRAFT version's steps from a matching KB test case (`core/flow_kb_draft.py`). `CREATE_JOB` permission, owner-only, DRAFT-only (409 otherwise) |
| `POST` | `/api/copilot/projects/{id}/flow-versions/{version_id}/generate-from-scenario` | Wave 3 Packet 3.11 (ADR-073) — full Scenario-to-Flow pipeline: interpret → retrieve (semantic+keyword, contradiction-guarded) → compose (provenance-tagged, gap-filled only with an AI client the caller supplies). Same `CREATE_JOB` permission/owner-only/DRAFT-only enforcement as `generate-draft-steps` |
| `POST` | `/api/copilot/projects/{id}/flow-versions/{version_id}/generate-from-otm-scenario` | Wave 3 Packet 1D (ADR-082) — bridges the governed OTM Scenario Library to the SAME Scenario-to-Flow pipeline above: body is `{canonical_id}`, not free text. Gated by `classify_scenario_readiness()` (409 with the governed reason if blocked); KB-only (no provider/api_key field). Persists lineage + returns a computed readiness result. Same `CREATE_JOB`/owner-only/DRAFT-only enforcement, checked before any retrieval/generation work runs |
| `GET` | `/api/copilot/projects/{id}/release-assurance` | Release Assurance dashboard on the Oracle Release Analysis page (`portal.js::_iaRenderCycleStages`). `impact_analysis` is built by `app.py::_summarize_impact_for_assurance()` from the linked job's saved analysis JSON only: `job_id`, `analysis_date`, `severity_counts` (per impacted module), `top_modules` (6, highest severity first), `regression_areas_count`, `opt_in_count`, `ai_capabilities_count`, `breaking_changes` — added 2026-09-30, additive to the older `overall_risk`/`impacted_modules` fields. `latest_run` (same rollup shape as `pre_release`/`post_release`, plus `executed_at`) is the project's most recent automated suite run regardless of release phase, so the dashboard shows a real last run even when no go-live date exists to bucket runs into pre/post-release. The dashboard reuses the Health Dashboard's `pd-kpi`/`pd-dc`/donut components; `--hd-*` colors are shared via the `.pd-health-dashboard, .ra-dash` selector |
| `GET` | `/api/copilot/projects/{id}/integration-status` | ADR-081 — Integration Status Dashboard (`core/integration_status.py`): 23 real + synthesized-to-86 integration touchpoints, every entry carries `grounded` (real vs. modeled) |
| `GET` | `/api/releases` | List release codes with a What's New catalog on disk |
| `GET` | `/api/releases/{release}/whats-new` | Canonical per-release "What's New" catalog (opt-in/mandatory, AI highlights, effort/how-to/benefits) |
| `GET`/`POST` | `/api/knowledge-graph/*` | Entity/edge queries, coverage heatmap |
| `GET` | `/api/intelligence/releases`, `/api/intelligence/compare`, `/api/intelligence/download` | Release Intelligence (`core/oracle_intelligence/`) |
| `GET`/`POST` | `/api/scenarios/*` | End-to-end scenario builder |
| `GET`/`POST` | `/api/taxonomy/*` | L0-L3 taxonomy coverage engine |
| `GET`/`POST` | `/api/agents/mesh*` | AgentMesh capability dispatch (`agent/mesh/`) |
| `GET`/`POST` | `/api/audit`, `/api/telemetry/*` | Audit log, telemetry span queries |
| `GET`/`POST` | `/api/prompts/*` | PromptStore CRUD (`core/prompt_store/`) |
| `GET`/`POST` | `/api/model-router/*` | ModelRouter policy queries (`core/model_router/`) |
| `GET`/`POST` | `/api/plugins/*` | PluginRegistry — Jira/Slack (`plugins/`) |
| `GET`/`POST` | `/api/readiness/*`, `/api/regression/*` | ReadinessEngine, RegressionPredictor |
| `POST` | `/fdd/generate` | FDD generation |
| `POST` | `/batch/*` | Batch job processing |
| `GET` | `/health` | Health check (not `/api/health`) |

---

## KB Entry Schema (P1 — post-migration)

```json
{
  "kb_id":             "uuid",
  "entry_type":        "test_generation | impact_analysis | video_analysis",
  "created_at":        "ISO datetime",
  "oracle_version":    "26A",
  "confidence":        0.8,
  "verified_by_human": false,
  "expires_at":        "created_at + 90 days",
  "usage_count":       0,
  "source":            "auto_save",
  "meta":              { "module": "...", "oracle_release": "..." }
}
```

Migration: `python3 scripts/add_kb_metadata.py` (idempotent).

---

## Data Flows

### Release Impact Analysis

```
Upload PDF → POST /impact/analyze → BackgroundTask
  → document_parser.py → raw text
  → impact_analyzer.analyze_release_impact()
      ├── [ENABLE_DEBATE_MODE=false] single LLM call
      ├── [ENABLE_DEBATE_MODE=true]  debate_engine.get_debate_caller()
      │     Phase 1: Anthropic + Groq generate in parallel
      │     Phase 2: cross-critique (severity inflation, missing AI capabilities, module gaps)
      │     Phase 3: primary model synthesizes → final output + _debate_metadata
      ├── _detect_ai_capabilities()    ← KNOWN_AI_AGENTS_BY_RELEASE fallback
      ├── _validate_module_coverage()  ← canonical module diff (data/oracle_module_registry.json)
      ├── _check_severity_calibration()
      ├── _build_opt_in_tracker()
      └── _build_redwood_impacts()
  → validate_impact_output()           ← P0 gate
  → impact_output_builder.py → Excel + Word + JSON
  → knowledge_base.save_impact_analysis() → validate_kb_entry() → write JSON
```

### Release "What's New" Catalog (`core/release_whats_new.py`)

```
GET /api/releases/{release}/whats-new
  → get_release_catalog(release, module, opt_in_only, ai_only)
      → _load_release_file()  ← data/release_features/{release}.json
                                 (built once at ingestion time by
                                  release_ingester.py::_extract_structured_features(),
                                  never re-derived per impact-analysis job)
      → filters by module/opt_in/ai_only
      → get_release_ai_summary()  ← merges KNOWN_AI_AGENTS_BY_RELEASE + is_ai_related features
  → frontend modal (whatsNewOpen/whatsNewOpenLatest in portal.js)

Grounding rule: effort/how_to_enable/how_to_use/benefits are null unless the
source Oracle readiness doc actually stated them — never fabricated from
general LLM knowledge. See data/release_features/{release}.json's own
_meta.extension_policy.
```

### Multi-Model Debate Flow (`core/debate_engine.py`)

```
get_debate_caller(call_ai, client, provider, model, response_type)
  → returns _debate_aware_call (same signature as call_ai — drop-in)

_debate_aware_call(client, provider, model, system_prompt, user_prompt, max_tokens)
  Phase 1 — ThreadPoolExecutor: all providers generate in parallel
  Phase 2 — ThreadPoolExecutor: round-robin cross-critique
    reviewer[i] critiques response[(i+1) % n]
    domain prompt: test_generation | impact_analysis | generic
  Phase 3 — primary model synthesizes all responses + critiques
  → returns synthesized string (parsed downstream by existing _parse_json_with_recovery)

Metadata surfaced in result:
  _debate_metadata.agreement_score   ← Jaccard token overlap (0–1)
  _debate_metadata.key_disagreements ← extracted severity conflicts + missing items
  _debate_metadata.elapsed_seconds   ← total debate wall time

Graceful degradation:
  < 2 providers → returns call_ai unchanged (zero overhead)
  provider call fails → continues with successful responses
  debate fails entirely → falls back to single call_ai call
```

### Autonomous Agent Cycle

```
run_agent.py --mode manager → ManagerAgent.run_once()
  → [USE_NEW_AGENTS=true]  OrchestratorAgent.run_with_replan()
                             → ValidatorAgent.evaluate() → replan if score < 60
  → [USE_NEW_AGENTS=false] 3-phase classic pipeline
  → AgentMemory._save() → JSON (atomic) + Redis push (best-effort)
```

### RAG Copilot Query

```
POST /api/copilot/chat  (session-based — create/resume via POST /api/copilot/sessions)
  → query_rewriter.rewrite()        ← ENABLE_QUERY_REWRITING
  → hybrid_retriever.retrieve()     ← ENABLE_HYBRID_RETRIEVAL (vector + BM25 RRF)
  → reranker.rerank()               ← ENABLE_RERANKING (cross-encoder)
  → query_engine.answer_query()     → LLM answer + citations
```

---

## Design System (InfoBeans)

| Token | Value | Usage |
|---|---|---|
| `--ib-red` | `#ea1b3d` | Primary brand, CTA buttons |
| `--ib-charcoal` | `#2f2f39` | Dark surfaces, modal headers |
| `--ib-red-soft` | `#ffd0d8` | Offset drop-shadows |
| Shadow | `8px 8px 0 var(--ib-red-soft)` | Cards, modals |
| Border radius | `4px` cards / `2px` buttons | Geometric, not rounded |

---

## Python Compatibility

**Target: Python 3.9+**

- Use `Optional[X]` not `X | None` (union syntax requires 3.10+ to evaluate at
  runtime — see the one sanctioned exception below)
- Use `Union[X, Y]` not `X | Y` in type aliases
- Use `List[X]`, `Dict[K, V]` from `typing`
- `asyncio.to_thread()` available from 3.9 ✓
- **Exception:** `core/logging_config.py` uses `X | None` PEP 604 syntax but
  is safe on 3.9 because it has `from __future__ import annotations` (PEP 563)
  at the top of the file, which defers all annotation evaluation to strings —
  confirmed by direct test (`def f(x: str | None = None)` fails with
  `TypeError` on this repo's actual `.venv` 3.9.6 interpreter *without* that
  import, succeeds with it). Don't copy the `X | None` style into a new file
  unless it also carries `from __future__ import annotations` — prefer
  `Optional[X]` for new code regardless, to stay consistent with the rest of
  the codebase.

---

## Adding a New Sub-Agent

1. Extend `SubAgentBase` in `agent/sub_agents.py`
2. Set `TOOL_NAMES` (subset of `TOOL_DEFINITIONS` in `agent/tools.py`)
3. Write focused `SYSTEM_PROMPT`
4. Override `_on_tool_call()` for memory side-effects
5. Wire into `agent/manager_agent.py`

```python
class MyAgent(SubAgentBase):
    TOOL_NAMES = ["tool_a", "tool_b"]
    SYSTEM_PROMPT = "You are..."
    def _on_tool_call(self, tool_name, tool_input):
        if tool_name == "tool_a":
            self._parent.memory.record_run(jobs_analysed=1)
```

## Adding a New Tool

1. Add to `TOOL_DEFINITIONS` in `agent/tools.py`
2. Add `elif tool_name == "your_tool":` in `ToolExecutor.execute()`
3. Add tool name to relevant sub-agent's `TOOL_NAMES`

## Adding a New Workflow

1. Add builder function in `orchestration/workflow_loader.py`
2. Register in `_REGISTRY` dict
3. Available immediately at `POST /api/v1/workflows/run`

---

## Infrastructure (docker-compose.yml)

```bash
docker compose up -d redis      # P0: agent memory cache (port 6379)
docker compose up -d postgres   # P2: drop-in SQLite → PostgreSQL
docker compose up -d qdrant     # P2: vector DB for RAG (port 6333)
docker compose up -d            # all three
```

---

## Key Architectural Decisions

**SQLite today for most domains; IDENTITY on PostgreSQL, staged by-domain per ADR-039/049/055.** `core/database.py` routes every connection through `core/repository.py`'s `RepositoryRouter`, keyed by `DatabaseDomain` (IDENTITY/JOBS/AUTOMATION/KNOWLEDGE/SYSTEM). No `DATABASE_URL` swap exists — backend selection is `settings.database_backend_map` (per-domain). As of Packet 1.4 (2026-08-18, ADR-055), `DATABASE_BACKEND_IDENTITY=postgres` in this environment's `.env` — users/organizations/copilot_projects/api_keys read and write PostgreSQL for real, through a thin aiosqlite-compatible shim (`core/repository.py`'s `PostgresConnectionProvider`) so the 15 IDENTITY functions in `core/database.py` needed zero changes. JOBS/AUTOMATION/KNOWLEDGE/SYSTEM remain `"sqlite"`. The shim provides SQL-dialect translation ONLY for the IDENTITY domain's specific query shapes (placeholder translation, `RETURNING id` in place of `lastrowid`) — it is not a general-purpose dialect layer; JOBS/AUTOMATION/KNOWLEDGE would each need their own translation work before cutting over.

**JSON KB files** — short, structured, <1000 entries. Fast full-text search. ChromaDB added for semantic search via `core/copilot/`.

**ManagerAgent over single loop** — Quality + Knowledge run in parallel. Each sub-agent has tight scope and focused prompt → more reliable tool use.

**Severity calibration** — LLMs inflate severity. Two-pass rules engine (force → upgrade → downgrade with `force_locked`) + calibration warning prevents alert fatigue.

**Validation never crashes** — `validate_*` functions always return `ValidationResult`, never raise. Failures are logged and surfaced in result as `_validation_errors`.

**Redis is best-effort** — JSON is always the source of truth. Redis failure is silent. JSON persistence is never skipped.

## Knowledge Layer — Non-Goals & Operating Rules

Full plan: `.claude/plans/crystalline-drifting-sloth.md`. Full source list:
[`docs/KNOWLEDGE_SOURCES.md`](docs/KNOWLEDGE_SOURCES.md). Decision log:
[`docs/DECISIONS.md`](docs/DECISIONS.md).

**Non-goals — explicitly out of scope unless raised and approved:**
- No general-purpose "Oracle Intelligence Platform" — every capability must trace to one of
  the four portal features (FDD Generator, Test Case Generator, Config Workbook Reviewer,
  Release Impact Analyzer) or the future-capability watchlist in the plan.
- No new vector DB collections, no new graph database — reuse the ChromaDB collections that
  already exist under `core/copilot/vector_store.py`.
- No chatbot, no generic document explorer, no "ask anything about Oracle" search box.
- No ingestion from any source outside `docs/KNOWLEDGE_SOURCES.md`, ever, regardless of how
  relevant it looks. Oracle Help Center search is navigation only, never a source.
- No feature redesign — knowledge-layer work only adds grounding to existing flows.

**Operating rules:**
1. Ingest only from `docs/KNOWLEDGE_SOURCES.md`'s approved tier table. No new root source
   without logging the decision in `docs/DECISIONS.md` first.
2. Never invent entity or process names — resolve against `data/oracle_taxonomy.json` first;
   new entity types not covered by it go in `data/entity_registry.json`, not inline.
3. Any static verified catalog (pattern: `data/fdd_role_report_catalog.json`) must carry a
   `_meta.extension_policy` and never be populated from general/training LLM knowledge —
   only from a confirmed real Oracle document.
4. Build only the smallest pipeline that closes the current feature's knowledge gap. Shared
   assets (`core/knowledge_service.py`, `oracle_taxonomy.json`, `entity_registry.json`) are the
   exception — build those correctly and reusably since every feature depends on them.
5. Every non-trivial architectural decision gets a row in `docs/DECISIONS.md`, including the
   reasoning and alternatives considered — not just the outcome.
6. One feature at a time, per the plan's phase order. Do not redesign other features while
   working a phase.
7. No phase is done without a before/after comparison on `evaluation/` fixtures (accuracy,
   hallucination score, citation/provenance coverage, token cost) — see the plan's
   Verification section.
