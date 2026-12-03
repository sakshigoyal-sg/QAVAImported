# Basic code review (2026-11-26) — triage and status

Source: `qava_Basic_Code_Review_2026-11-26.xlsx` (55 findings, reviewed against `main`; assessed against `develop`).

## Fixed on develop
CR-09 (shared `core/sql_identifiers.py`), CR-10, CR-11, CR-12 (root trigger files, compose line), CR-13, CR-14, CR-15 (+ chaining),
CR-16 (core/database.py: rollback/ALTER swallows now log), CR-17, CR-18 (255 raises now `from <err>`), CR-19, CR-20 (ingester summaries),
CR-22, CR-26 (`REDIS_KEY_PREFIX`), CR-28 (14 routes validated; extra keys still accepted), CR-30, CR-31, CR-32 (JSON reads; two zip loops remain),
CR-33 (bounded lock map), CR-35, CR-38 (`pyproject.toml`, `.pre-commit-config.yaml`, `requirements-dev.txt`, ruff in CI), CR-39, CR-40,
CR-41 (credentials from `QAVA_E2E_EMAIL`/`QAVA_E2E_PASSWORD`; rotate the old password), CR-44, CR-45, CR-46 (`ZIP_MAX_TOTAL_MB`/`ZIP_MAX_ENTRY_MB`),
CR-50 (`FUSION_STUDIO_EXTENSION_IDS`), CR-51, CR-52, CR-54, CR-07 (`ruff format fusion_test_studio`).

## Already addressed before the review
CR-24 (SEC-003), CR-36 (CI exists), CR-43 (seed passwords only in development), CR-25 (guard outside dev/test), CR-55 (tracked).

## Decided 2026-11-30
- CR-08/48: `core/env.py` is the single ENV reader; a misspelt value stops startup, unset still allowed (warns). **Ops step for the owner: set `ENV=production` on the live host.**
- CR-47: tool errors returned to the model are redacted (`agent/tools.py::safe_tool_error`); full text stays in the log.
- CR-53: agent uploads send `as_draft=true`; `/kb/upload` and `/api/kb/smart-ingest` store them quarantined for review (no project, no global).
- CR-23: skipped (cosmetic; server already enforces access). CR-42: deferred; keys already revoked and rotated. CR-49: deferred as its own project.
- Agent KB upload form mismatch is resolved in the CR-53 follow-up below.

## Owner decisions (not changed)
- CR-41/42: rotate the exposed password; history purge (force-push) is prepared, not run.
- CR-43: seed passwords are deliberate (development only).
- CR-08/48: validate `ENV` at startup and set `ENV=production` on the live host.
- CR-47: generic tool errors to the model; CR-53: quarantine agent-written KB entries.
- CR-49: remove CSP `'unsafe-inline'` (needs inline handlers moved first).
- CR-23: demo2 gating by email needs an `allowed_features` token and a data update on the live demo account.
- CR-34: Redis-backed rate limits before scaling past one worker.
- CR-12 (work/, prototypes/): move out of the repo or archive.

## Deferred structural work (valid, multi-session)
CR-01 (split `app.py` into routers), CR-02 (split `portal.js`), CR-03 (migrations instead of a 1,300-line `init_db`), CR-04/05/06
(break up the very long functions), CR-29 (type hints; mypy configured, advisory), CR-21 (lazy log formatting), CR-27 (named limits),
CR-37 (8 failing tests: see the verification run), CR-10 leftovers (28 unused locals that need a human look).

## Framework refactoring follow-up

CR-01 advanced with the telemetry dashboard extraction into `core/api_routes/`, preserving authentication, project scope, operation name and platform-only access to unscoped aggregates. CR-37's two integration-worktree failures now supply a dummy credential only to the mocked connector tests. The [framework architecture baseline](../engineering/framework-architecture-baseline.md) records measurements and the remaining structural scope.

Package 2 extends CR-01 with Estimation and named Workflows routers and CR-02 with separately owned Estimation and Config Workbook Review pages. CR-24 retains the no-password-fallback policy while centralizing raw-value URI encoding. The connection bootstrap regression tests exercise failure, cancellation and retry. See the [package 2 measurements](../engineering/framework-architecture-baseline.md#package-2--capability-boundaries-and-shared-infrastructure).

## CR-37 and T-001 grouped regression reconciliation

The original grouped run selected against `a69a4f4a` and reported 2,921 passed, 38 failed and one deselected. Earlier isolated results come from the shared coordination evidence. The baseline comparison for the 15 isolated failures used an archive of `a69a4f4a` with local test fixture configuration, without a checked-out baseline. The 23 other failures were not run against that archive.

The final focused run included all 38 IDs in one process with the dedicated Codex test PostgreSQL setting and temporary SQLite, Chroma, KB and output paths. The import test now runs two variants, covering an offline service and a connected service without the assurance schema. The full historical test prefix and unrelated CR-37 verification runs were outside this batch.

| Historical test ID | Grouped | Isolated | Baseline archive | Current | Classification and resolution |
|---|---|---|---|---|---|
| `tests/test_access_review_report.py::test_privileged_users_are_listed_with_role_and_last_login[asyncio]` | FAIL | FAIL | FAIL | PASS | IDENTITY fixture routed to PostgreSQL instead of temporary SQLite · 5bd2bc4e |
| `tests/test_access_review_report.py::test_never_logged_in_accounts_are_flagged[asyncio]` | FAIL | FAIL | FAIL | PASS | IDENTITY fixture routed to PostgreSQL instead of temporary SQLite · 5bd2bc4e |
| `tests/test_access_review_report.py::test_project_membership_is_grouped_with_owner_and_members[asyncio]` | FAIL | FAIL | FAIL | PASS | IDENTITY fixture routed to PostgreSQL instead of temporary SQLite · 5bd2bc4e |
| `tests/test_access_review_report.py::test_report_runs_cleanly_with_no_data[asyncio]` | FAIL | FAIL | FAIL | PASS | IDENTITY fixture routed to PostgreSQL instead of temporary SQLite · 5bd2bc4e |
| `tests/test_f2_page_modules.py::test_page_titles_name_the_page_and_every_sidebar_page_has_one` | FAIL | FAIL | FAIL | PASS | retired anchor inside an HTML comment was counted as a sidebar page · 9e8540bb |
| `tests/test_flow_builder_routes.py::TestLifecycleTransitions::test_full_happy_path_via_routes[asyncio]` | FAIL | FAIL | FAIL | PASS | owner-only route conflicted with the second-person approval rule · a3a85ca8 |
| `tests/test_impact_job_authorization.py::TestJobArtifactAuthorization::test_owner_access[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_job_authorization.py::TestJobArtifactAuthorization::test_same_org_admin_rejected_without_membership[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_job_authorization.py::TestJobArtifactAuthorization::test_same_org_admin_access_through_explicit_membership[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_job_authorization.py::TestJobArtifactAuthorization::test_super_admin_access_through_project[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_job_authorization.py::TestJobArtifactAuthorization::test_ordinary_same_org_non_owner_rejected[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_job_authorization.py::TestJobArtifactAuthorization::test_cross_org_admin_rejected[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_job_authorization.py::TestJobArtifactAuthorization::test_job_without_project_id_remains_owner_only[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_job_authorization.py::TestJobArtifactAuthorization::test_summary_and_download_use_identical_authorization[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_release_review_fixes.py::test_incomplete_analysis_is_not_published_as_the_project_assessment` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_release_review_fixes.py::test_complete_analysis_is_still_linked_and_saved` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_scope_provenance.py::TestRouteToPersistedProvenance::test_F_impact_analyze_persists_scope_provenance[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_scope_provenance.py::TestRouteToPersistedProvenance::test_H_raw_active_modules_secret_and_path_never_persisted[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_scope_provenance.py::TestRouteToPersistedProvenance::test_F_enterprise_impact_behaves_consistently[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_scope_provenance.py::TestRouteToPersistedProvenance::test_enterprise_impact_persists_project_scope_independently[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_impact_scope_provenance.py::TestRouteToPersistedProvenance::test_G_summary_route_survives_simulated_restart[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_kb_eligibility_retrieval.py::test_enforcement_off_returns_everything` | FAIL | FAIL | FAIL | PASS | fixture did not disable module-specific eligibility · 5bd2bc4e |
| `tests/test_knowledge_review_fixes.py::test_cerebras_provider_dispatch_works` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_knowledge_review_fixes.py::test_every_provider_client_is_built_with_a_bounded_timeout` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_knowledge_review_fixes.py::test_kb_create_and_delete_emit_audit_events[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_knowledge_review_fixes.py::test_scenario_build_verifies_the_project_claim_and_reports_a_bad_type[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_navigation_studio_ui.py::test_studio_routes_back_control_and_unsaved_changes[asyncio]` | FAIL | FAIL | FAIL | PASS | retired editor link and stale browser selectors/labels · 9e8540bb |
| `tests/test_otm_scenario_to_flow.py::TestGenerateRoute::test_successful_automation_design_candidate_draft_generation[asyncio]` | FAIL | FAIL | FAIL | PASS | synthetic KB fixture lacked eligible, project-scoped content · 5bd2bc4e |
| `tests/test_otm_scenario_to_flow.py::TestRegenerationContract::test_B_route_returns_409_on_regeneration[asyncio]` | FAIL | FAIL | FAIL | PASS | synthetic KB fixture lacked eligible, project-scoped content · 5bd2bc4e |
| `tests/test_otm_scenario_to_flow.py::TestLineageConflictNarrowing::test_F_route_surfaces_unrelated_integrity_error_as_500_not_409[asyncio]` | FAIL | FAIL | FAIL | PASS | synthetic KB fixture lacked eligible, project-scoped content · 5bd2bc4e |
| `tests/test_platform_review_fixes.py::test_stopping_the_watchdog_also_stops_the_portal_it_started` | FAIL | FAIL | FAIL | PASS | fake portal intercepted the watchdog's interpreter preflight · 5bd2bc4e |
| `tests/test_project_export_import_release_cycle.py::test_import_never_crashes_on_assessment_history_without_postgres[asyncio]` | FAIL | FAIL | FAIL | PASS (both variants) | optional history replay propagated a database error after connect · 28dd448c |
| `tests/test_repository.py::test_router_connection_also_honors_monkeypatched_db_path[asyncio]` | FAIL | FAIL | FAIL | PASS | IDENTITY router test assumed SQLite while PostgreSQL was enabled · 5bd2bc4e |
| `tests/test_secret_hygiene.py::test_working_tree_has_no_unallowlisted_high_confidence_secret` | FAIL | FAIL | FAIL | PASS | secret-shaped examples already corrected on the starting branch · Verified without a scanner exception |
| `tests/test_testgen_review_routes.py::test_scanned_pdf_fails_with_an_actionable_message_in_error_message[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_testgen_review_routes.py::test_unexpected_failure_message_is_friendly_not_a_raw_exception[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_testgen_review_routes.py::test_happy_path_surfaces_generation_warnings_and_filters_the_review_queue[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |
| `tests/test_testgen_review_routes.py::test_cancelled_job_stays_cancelled_and_no_outputs_are_built[asyncio]` | FAIL | PASS | not run | PASS | order-dependent shared budget or per-user request state · 5ef53f56 |

## Follow-up to CR-53

The agent's KB upload now sends the required `entry_type` field, and the upload route handles UTF-8 text drafts. A client-to-route regression test verifies that both JSON and text drafts stay quarantined. Commit `466928be`.

## Engineering stabilization closure (2026-12-02)

Integrated on `integration/engineering-excellence` (unpushed): Codex `5ef53f56`, `81ab174b`, `a3a85ca8`, `9e8540bb`, `0600f088`, `5bd2bc4e`, `28dd448c`, `466928be`, `298bcc02` (re-hashed on the branch) plus Claude's ADR-099 commits (`OpenAI embeddings opt-in`, `vector store validates model and dimension`, `no padding or local fallback`).
Consolidated gate, isolated `portal_test` (temporary SQLite, Chroma, KB, uploads, outputs and evidence), `tests/` excluding `tests/live`, 120 s hang diagnostic, nothing deselected: **2,925 passed, 5 skipped, 2 failed, 813 s**. No hang or faulthandler dump occurred. The two failures (`test_pg_connect_uses_a_bounded_timeout`, `test_import_never_crashes_on_assessment_history_without_postgres[schema_missing]`) failed only because this worktree has no `.env`, so `POSTGRES_PASSWORD` was unset; with the database connection variables supplied through the environment both pass (5 passed). All 38 reconciled IDs and the three baseline regressions are inside the passing set.
The historical SQLite hang did not recur under the corrected (isolated) test environment; its original lock owner was never identified and is recorded as not reproduced, not explained.
Residual items stay open in this register: structural CR items, operational decisions, shared reviewed-KB graph seeding is best-effort, rolled-back historical generations not scanned, Flow Builder reject route owner-only (approve now allows an explicit project-admin), knowledge_base pre-existing Chroma integrity items (14 held duplicates, 26 chunk refs, 5 unreadable embeddings), ADR-096 licence decision, SME validation.
