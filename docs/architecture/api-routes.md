# API Routes (full reference)

> Moved verbatim from CLAUDE.md on 2026-10-01 to cut per-session token load. CLAUDE.md keeps a short index; this file is the full reference — update it alongside the code.

**This table is illustrative, not exhaustive** — `app.py` has ~150 routes as of
2026-08-12 across many feature areas. When you need the exact current set for
an area, `grep -n "@app.\(get\|post\|put\|delete\)" app.py` rather than trusting
this table for anything beyond the routes each row names. Verified against a
fresh grep on 2026-08-12; the paths below (no stale `/api/jobs/*` or `/api/activity`
guesses) are correct as of that date.

| Method | Path | Description |
|---|---|---|
| `POST` | `/auth/register` | Register user (self-registration is closed for this internal deployment) |
| `POST` | `/auth/login` | Login → JWT (12h, `PORTAL_TOKEN_EXPIRE_HOURS`). 3 consecutive failures lock the email for 24h (401 with attempts left, then 423); unknown emails behave identically. Unlock early: `scripts/unlock_account.py` |
| `POST` | `/auth/logout` | Revokes the presented token (jti stored in `revoked_tokens`, `core/auth_store.py`) |
| `POST` | `/auth/download-token` | 5-minute, GET-only token for browser downloads. The only token `?token=` accepts; session tokens are refused in URLs |
| `POST` | `/upload` | Start test generation (multipart: file, module, oracle_release, provider, model, doc_type) |
| `POST` | `/scenario/generate` | Start end-to-end scenario generation (P2P/H2R/O2C/etc.) |
| `POST` | `/impact/analyze` | Start release impact analysis |
| `POST` | `/enterprise/impact` | Enterprise-provider variant of impact analysis |
| `POST` | `/video/upload` | Start video-to-test-case analysis |
| `GET` | `/status/{job_id}` | Poll job status |
| `GET` | `/download/{job_id}` | Download job output (format via query param) |
| `GET` | `/history` | Current user's job history |
| `GET` | `/agent/activity` | All users' jobs (agent use) |
| `GET` | `/kb/entries`, `/kb/upload`, `/kb/stats` | KB CRUD/search (not `/api/knowledge-base` — that route does not exist). Writes (`DELETE /kb/entries/{id}`, `/kb/upload`, `/api/kb/smart-ingest`, `/api/kb/{id}/approve|reject`) are restricted to `core/rbac.py::is_privileged_user` (super_admins + the demo1/demo2 accounts) |
| `POST` | `/api/copilot/sessions` | Create/resume a copilot chat session |
| `POST` | `/api/copilot/chat` | RAG copilot query (session-based; not `/api/copilot/query` — that route does not exist) |
| `GET` | `/api/cost-stats` | Live cost + rate telemetry (auth required) |
| `POST` | `/api/v1/workflows/run` | Execute named workflow |
| `GET` | `/api/v1/workflows` | List available workflows |
| `GET` | `/api/copilot/projects` | Org-visibility-aware project list (`get_visible_projects`) |
| `GET`/`POST` | `/api/copilot/projects/{id}/...` | Large route family — process-map, executions, test-cases, automation-suites, upload, jobs (Analysis History tab); see `backend-api-change.md` skill and `docs/architecture/knowledge-graph.md` before adding to it |
| `GET` | `/api/copilot/projects/{id}/automation-suites/{suite_id}/operations` | Packet UX-1 Part 2 Packet A (2026-09) — Automation Operations inspector data for one suite: `failure_triage` (real `automation/runner.py` `failure_classification`, bucketed into Mapping issue/Environment mismatch/Real failure/Needs review via `core/database.py::get_suite_failure_triage()`), `evidence_distribution` (each suite member's LAST run classified individually via `_classify_execution_rows()` — not one shared batch verdict like `get_automation_suites()`'s `execution_evidence` field), `pass_rate_trend` (`get_suite_pass_rate_trend()`, only over runs tagged with the new `execution_runs.suite_id` column — see below), and `members` (trimmed `get_suite_member_definitions()` rows — tc_id/environment_binding/version/status only, steps_json dropped). Deliberately a separate route from the list route (4 extra queries per suite, only needed once an inspector is opened). Frontend: `static/portal.js`'s `automationInspectorOpen()` renders this across a 6-tab panel (Overview/Tests/Evidence/Failure Triage/Run History/Actions) — Overview/Tests/Actions render from data already in hand (the cached suite row + this route's `members`), no fabricated "recommended action" or live-progress ticker (none exists — see the Automation Operations non-goals below). The suites list itself is grouped by `scope_label` (the only real grouping dimension `automation_suites` has — there is no release/process column) |
| `GET` | `/api/copilot/projects/{id}/environments` | `active_only` query param now defaults `true` (unchanged contract) but the frontend's new Automation Operations readiness panel passes `?active_only=false` to also see inactive/never-approved profiles, rendered as real blockers (`_automationRenderEnvironmentReadiness()` in `portal.js`) |

**Resolved 2026-11-04 (was: Known limitation, Packet A):** the top-level "View Failures" modal and the
Project Dashboard attention queue no longer derive a category from a hash of the test-case id. They show
the execution record's real `failure_type` / notes, or "Not yet classified"; the per-suite Failure
Triage tab (real `failure_classification`) is unchanged.
| `GET`/`POST`/`PATCH` | `/api/copilot/projects/{id}/flows`, `/flow-versions/*`, `/objects/*` | Wave 3 Packet 3.5 (ADR-069) — Flow Builder: create/list/get flows; get/patch/submit/approve/reject/activate/new-draft flow versions + version compare; create/list/get objects + locator updates. Thin HTTP layer over `core/automation_flow_engine.py`/`core/automation_object_repository.py` — `CREATE_JOB` gates authoring, `APPROVE_AUTOMATION` gates approve/reject/activate |
| `POST` | `/api/admin/otm-scenario-library/register`, `/rollback`; `GET` `/inspect-dependents` | Wave 3 Packet 1C (ADR-080) — admin-only (`MANAGE_INGESTION`) idempotent registration / confirmed rollback / dependents-report for the governed OTM Scenario Library ("Global 3PL and Transportation Operations") collection. No project scope — registers the shared collection once. Registration also idempotently projects Transportation Management into the existing Knowledge Graph — see `core/otm_scenario_library.py` above |
| `GET` | `/api/copilot/projects/{id}/otm-scenario-library` | Org-visibility-checked read of the 28-scenario collection (titles + Oracle source snapshots) + frozen conceptual journey + this project's overlay + journey draft. No Run/Automate action exists here — nothing in this collection is executable |
| `GET`/`PUT` | `/api/copilot/projects/{id}/otm-scenario-library/overlay` | Owner-only write, org-visible read. `PUT` is FULL REPLACEMENT — an omitted/blank field is cleared, never preserved by merge. Strict Pydantic validation (known fields only, string values, length/payload caps, secret-pattern rejection) |
| `GET`/`POST`/`PATCH`/`DELETE`/`PUT` | `/api/copilot/projects/{id}/otm-scenario-library/journey-draft/*` | Owner-only writes, org-visible read. Project-scoped journey customization (add/remove/replace/reorder/reset) over the frozen global journey — the global `otm_scenario_library_journey_steps` rows are never written by these routes |
| `GET` | `/api/configuration-review/projects` | Configuration Review — the caller's visible projects that have a `data/configuration_review/project_{id}.json` dataset (drives whether the sidebar entry shows) |
| `GET` | `/api/copilot/projects/{id}/configuration-review` | Business units, categories and item count for the selection screen. 404 for a project with no dataset or one the caller cannot see |
| `POST` | `/api/copilot/projects/{id}/configuration-review/run` | Body `{reference, compare[]}` → `{reference, compared, results[], summary}` from `core/configuration_review.py::analyze`. 422 (plain-language message) for no BUs, an unknown/invalid reference, or comparing a BU with itself |
| `POST` | `/api/copilot/projects/{id}/configuration-review/export` | Same body; returns the review as a 3-sheet `.xlsx` (Summary, Findings, Business unit comparison) |
| `GET` | `/api/feature-adoption/releases` | Feature Adoption — releases with a dataset (`data/feature_adoption/releases/{release}.json`) and the default (newest published). 26D is `provisional`: planning watchlist, not Oracle content. |
| `GET` | `/api/copilot/projects/{id}/feature-adoption?release=26C` | Assessment of one release for one project: `{project, releases, release, scope_modules, has_profile, features[], summary, actions[], facets}` from `core/feature_adoption.py::analyze`. Works for any visible project (relevance from `modules_scope`, refined by an optional `data/feature_adoption/project_{id}.json` profile). 404 for an inaccessible project or a release with no data, 422 for a malformed release code. |
| `GET` | `/api/copilot/projects/{id}/config-workbook-review/latest` | The last `/api/review-config` result run with this `project_id`, in full (validation incl. `high_risk_tbd_items`, impact, test cases). Saved to `outputs/config_workbook_reviews/project_{id}_latest.json` (gitignored) only when the caller can see the project. Release Assurance's Config book tile opens it; a review run before saving existed is re-run once from the same preloaded workbook. 404 when none is saved or the project is not visible. |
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
| `GET`/`POST` | `/api/knowledge-graph/*` | Entity/edge queries, coverage heatmap. Privileged users see the whole graph; everyone else gets `KnowledgeGraph(visible_project_ids=…)`: their visible projects' entities plus global Oracle reference entities (module/process/release/change/ai_agent/integration/pillar). `POST …/reindex` is privileged-only |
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
| `GET` | `/api/release-explorer/{release}` | Release Explorer list rows (26D only), any authenticated user |
| `GET` | `/api/release-explorer/{release}/changes/{change_id}` | One change in full: Oracle's text, matched tests, analysis |
| `GET` | `/api/release-explorer/{release}/changes/{change_id}/images/{name}` | Oracle's screenshot (webp), fetched with the session header |
| `GET` | `/api/event/26d-impact/catalogue` | Public (no login), event booth's 26D catalogue — see docs/architecture/event-26d-impact.md |
| `GET` | `/api/event/26d-impact/industry-relevance` | Public (no login), InfoBeans' industry relevance notes for the event page |
| `POST` | `/api/event/26d-impact/leads` | Public (no login), event booth lead capture — rate-limited, deduped |
| `GET` | `/api/event/26d-impact/leads/export` | Privileged login required — CSV of captured event leads |

## Contract changes 2026-11-04 (multi-agent review pass)

See CLAUDE.md "Multi-agent review pass (2026-11-04)" for the full list. Routes and payloads:
`POST /api/copilot/projects/{id}/release-cycles/{release}/reanalyze` (re-run a failed/partial cycle);
impact results gain `analysis_status`/`analysis_complete`/`failed_groups`/`summary_lines`/`next_steps`;
`/status/{job_id}` gains `error_message`; batch upload returns `skipped`, `/batch/*` and `/api/batch/{id}/status`
are owner-only (404 for others); `POST /api/copilot/messages/{id}/feedback` is owner-only (404 otherwise);
copilot chat gains `grounded`/`grounding_status` and may return `sources: []`; `GET /agent/activity` is
per-owner for non-admins; estimation answers 422 on unknown input; `GET /api/telemetry/dashboard?project_id=`
is scope-checked. Anonymous multipart is refused with 401 and bodies are capped (413) by `core/request_guard.py`.

## Automation Studio: environments and runners (2026-11-06, Phase 1)

All under `/api/studio/projects/{project_id}` (router in `core/automation_studio/routes.py`). Every route checks project visibility; writes need `MANAGE_AUTOMATION_ENVIRONMENTS` unless noted. No response ever carries a password: `has_password` only.

| Route | Contract |
|---|---|
| `GET /environments`, `GET /environments/{id}` | List and retrieve. Each environment has `enabled` (activated or not), `status` (`NOT_CHECKED`, `REACHABLE` or `UNREACHABLE`), `last_check`, `last_run` and `adapter`. |
| `POST /environments`, `PUT /environments/{id}` | Register and edit. `tier` is `DEV`, `TEST`, `UAT`, `SANDBOX` or `PROD`. A `PUT` without `password` keeps the stored one. |
| `PUT /environments/{id}/state` `{enabled}` | Activate or deactivate. A deactivated environment is kept and listed, but recording, test, suite and sign-in-check runs are refused with 422. Runs already queued for it are BLOCKED when a runner claims them. |
| `GET /environments/{id}/dependencies` | Lists what still uses the environment: `active_runs`, `suites`, `schedules`, `recordings` and `agents`, plus a `blocking` list in plain language. |
| `DELETE /environments/{id}` | Refused with **409** `{detail, dependencies}` while anything above is non-empty. Otherwise it is soft-removed: the password is erased and past runs and evidence are kept. |
| `POST /environments/{id}/check` | A connection check from the QAVA server. It follows redirects only to approved HTTPS hosts. The `check` result has `category` (`ok` or `connection`), `reason` (`DNS`, `REFUSED`, `TIMEOUT`, `TLS`, `NETWORK`, `PROTOCOL` or `SERVER_ERROR`), `message`, `http_status`, `elapsed_ms` and `sign_in` (`required` for 401/403, `form` when a password field is present, `not_seen` or `unknown`). It never signs in: authentication is checked only by `POST /environments/{id}/sign-in-check`, which is a real browser run. |
| `GET /workers` | Lists runners. `state` is one of `STARTING`, `ONLINE`, `BUSY`, `OFFLINE` or `ERROR`, and `online` is true for ONLINE or BUSY. The response also carries `health` (the runner's own browser self-test: `ok`, `browser`, `version`, `launch_ms`, `installed`, `error`, `checked_at`) and `health_check_pending`. |
| `POST /workers/{id}/health-check` (`RUN_AUTOMATION`) | Asks the runner to launch and close a real browser on its next poll. Returns 409 if the runner is offline. |
| `GET /pulse` | Adds `runners_error`. `runners_online` counts only runners whose self-test passed. |
| Agent API | `POST /api/studio/agent/heartbeat` accepts `status: ERROR` and `capabilities.health`, and returns `health_check_requested`. `POST /api/studio/agent/claim` returns `{run: null, health_check_failed: true}` to an agent whose last self-test failed. |

## Automation Studio: authoring (2026-11-06, Phase 2)

| Route | Contract |
|---|---|
| `PUT /recorder/sessions/{id}/edits` `{edits}` (`AUTHOR_AUTOMATION`) | Edit, remove and reorder the steps of an open recording from the Studio before saving. It uses the same edit document (`order`, `removed`, `overrides`) and safety rules as the extension's side panel (`normalizer.validate_edits` / `apply_edits`); raw events are never changed. Bad edits return 422; a closed recording returns 409. It returns the same body as `GET /recorder/sessions/{id}`. |
| `GET /recorder/sessions/{id}` | Each step's `element` carries `fragility` (`STABLE`, `WATCH`, `FRAGILE` or `BROKEN`), and `warnings` names any element QAVA could not identify (BROKEN) or found only weak locators for (FRAGILE). Nothing is guessed at run time. `edits` returns the current edit document. |
| `GET /tests?sort=&order=` | `sort` is one of `updated` (default), `created`, `name`, `key`, `state` or `last_run`; anything else returns 422. `order` is `asc` or `desc`: names, keys and states default to ascending, dates and last run to newest first. |
| `GET /tests/{id}` | Adds `suites` (the suites the test belongs to), `recent_runs` (the last 10, with version, environment and status) and `delete_blockers`. |
| `DELETE /tests/{id}` (`AUTHOR_AUTOMATION`) | Soft delete (`studio_tests.deleted_at`), allowed only for a test that has never run, was never submitted or approved, is in no suite, and is not used as a component. Otherwise it returns **409** `{detail, blockers}` and the test should be retired instead. Versions and events are kept: they are append-only by trigger. A deleted test is hidden everywhere, and its key is never reused. |
| `POST /objects` | Returns the existing object, with `existing: true`, when one with the same application, page and best locator already exists, so the Flow Builder's "Save to Object Repository" reuses objects rather than duplicating them. |

## Automation Studio: test intelligence (2026-11-10, Phase 3)

Logic in `core/automation_studio/intelligence.py`; routes in `routes.py`. Reads need project visibility; writes need `AUTHOR_AUTOMATION` unless noted. Every discovered item carries `source_ref {source_id, line, quote}`. Nothing here approves a test or edits an approved one. The optional AI paths use the platform's configured providers (`core/config_platform/tool_llm.py`): every AI item must cite a verbatim source quote (documents) or an evidence id (runs), and uncited items are dropped and counted. With no provider, discovery falls back to rules with `stats.ai_status = "unavailable"` and `ai_reason`; test-case generation and run AI analysis return **503**. `discovery/run`, `test-cases/generate` and `runs/{id}/analysis/ai` are in `app.py::_LLM_ROUTE_PATTERNS`.

| Route | Contract |
|---|---|
| `POST /discovery/run` `{source_ids, mode}` | As before, plus: each process gets `module` (Oracle Fusion module from its wording), `functional_area` (Oracle process taxonomy L1) and `meta.gaps`. Requirements and business rules are stored (`studio_requirements`, `REQ-nnnn`, fingerprinted, so a re-run adds no duplicates and keeps review state). An identical process found again is reused, not duplicated. Returns `discovery` (summary: `modules`, `functional_areas`, `roles`, `integrations` (with `missing` details), `reports`, `extensions`, `dependencies`, `assumptions`, `unclear`) and `stats` (`requirements_new`, `requirements_existing`, `processes_reused`). Headings such as "Business Rules", "Integrations" and "Open Questions" are no longer read as processes. |
| `GET /discoveries`, `GET /discoveries/{id}` | Discovery runs, newest first. |
| `GET /ai/status` | `{available, providers, reason}` (provider names only). |
| `GET /requirements?kind=&process_id=&status=`, `GET /requirements/{id}` | With linked `tests` (version linked at and current version). Detail also has `test_cases` and `removed_links` (history). |
| `PUT /requirements/{id}` `{text, kind, module, process_id}` | An edit returns the requirement to `NEEDS_REVIEW`; the original quote is kept. |
| `POST /requirements/{id}/review` `{status}` | `APPROVED`, `REJECTED` or `NEEDS_REVIEW`. |
| `POST /requirements/{id}/links` `{test_id}`, `DELETE /requirements/{id}/links/{test_id}` | Manual traceability. Links are by test id, so they survive new test versions; unlinking keeps the row (`removed_at`). |
| `GET /coverage` | From stored links only: `COVERED` (an approved linked test), `PARTIAL` (approved, but an expected negative/boundary/integration test type is not linked), `PLANNED` (drafts only), `NOT_COVERED`. With `by_module`, `by_process`, `processes_without_tests`, `duplicate_coverage`, `duplicate_designs` and `basis`. |
| `GET/POST/PUT /processes/{id}/process-flow` | The business process flow (`flow_json` on the process): start, activities (inputs, expected outputs, validations), decisions with alternate paths, exception paths, gaps the source does not describe, end. `POST` generates it (409 if it was edited, unless `force`); `PUT` saves an edited flow after validation (one start, at least one end, valid connections, everything reachable), with `version` and `edited`. |
| `POST /processes/{id}/generate-flow` | Now builds the automation draft from the business flow when one exists (decisions become a record placeholder plus a decision note; alternate paths become notes), tags it `type:end_to_end` and links the process's step-level requirements (`origin: process_flow`). |
| `POST /test-cases/generate` `{process_id, mode}` | The process must be APPROVED (409 otherwise). With no `process_id`, it uses approved requirements that are not part of a process. Produces PROPOSED test cases (`studio_test_designs`, `TD-nnnn`): end to end (tagged `regression`), alternate/negative/exception paths, boundaries (values derived from the stated threshold, with an assumption to confirm), and requirement-level cases. Expected results are quoted from the source or left empty and listed in `missing_info`. Duplicates and overlaps with other cases and existing tests are flagged. Re-generating returns the existing rows. |
| `GET /test-cases`, `GET /test-cases/{id}`, `PUT /test-cases/{id}`, `POST /test-cases/{id}/review` | An edit returns the case to PROPOSED. Saved cases cannot be edited here (409). |
| `POST /test-cases/save` `{ids, application}` | Only APPROVED cases (409 otherwise). Each one becomes a DRAFT test (`origin: generated`, `review_status: NEEDS_REVIEW`, tag `type:<type>`) with one record placeholder per step and a check placeholder per expected result, so it cannot be approved until it is recorded. Its requirements are linked (`origin: generated`). |
| `POST /regression-selection` | Adds `source_id` (a release or change document) and `test_ids` (the reviewer's selection for `create_suite`). Returns `impacted_requirements`, `impacted_processes` and `impacted_modules`, each with shared terms and the change line, and `recommended` tests with `reasons` and `via` (requirement, process, test metadata). Nothing is run. |
| `GET /runs/{id}/analysis` | Failure analysis of a finished run from its recorded evidence (`E1…`: step message, expected/actual, locators tried with fragility, screenshot, last passed step, logs, environment, data set). `failure_class` is `LOCATOR`, `APPLICATION`, `TEST_DATA`, `ENVIRONMENT`, `CONNECTIVITY`, `ACCESS`, `RUNNER`, `TEST_DESIGN` or `UNKNOWN`. It also returns `confidence_level`, `uncertainty` and `alternatives`, and `confirmed: false` always. |
| `POST /runs/{id}/analysis/ai` (`RUN_AUTOMATION`) | AI hypotheses over the same evidence. Each must cite evidence ids; `dropped_uncited` counts the rest. 409 for a run that did not fail. |
| `GET /healing` | Each suggestion has `review`: `explanation`, current vs proposed locator health, `affected_tests` (with `approved`), `change_mode`, and, once accepted, `verification` (`VERIFIED`, `NOT_VERIFIED`, `FAILED_AFTER_CHANGE` or `NOT_YET_VERIFIED`, from later runs that used the element). |
| `POST /healing/{id}/accept` `{confirm_approved_tests}` | 409 when the object is used by approved tests and the confirmation is missing, or when there is no alternative locator. Accepting returns `verification: NOT_YET_VERIFIED`. |

## Automation Studio: API connections, added steps and integrations (2026-11-15)

All under `/api/studio/projects/{id}` (`core/automation_studio/routes.py`). Design and limits:
[`automation-studio/20-unified-automation-as-built.md`](automation-studio/20-unified-automation-as-built.md).

| Route | Permission | Notes |
|---|---|---|
| `GET /connections` | project visibility | Every API connection of the project with its environment |
| `GET /environments/{env}/connections` | project visibility | |
| `POST /environments/{env}/connections`, `PUT …/{conn}`, `DELETE …/{conn}` | manage environments | Address validated like an environment URL; credential is a project secret name; credential headers refused |
| `POST /environments/{env}/connections/{conn}/try` | author | Sends one request, returns the redacted exchange. Never PROD; data-changing methods need `confirm_data_change` |
| `GET /integrations` | project visibility | Documented integrations with latest result and linked tests |
| `PUT /tests/{test}/integrations` | author | `{subjects: []}`; runs of the test are then recorded against them |
| `PUT /recorder/sessions/{s}/edits` and `PUT /api/studio/recorder/edits` | unchanged | Edit document accepts `inserted` (element-free steps only) |
| `GET /runs/{run}/live` | author | `{open, expires_at}`: whether the runner still holds the failed run's browser (live pick) |
| `POST /runs/{run}/live-picks` | author | `{kind: snapshot｜click｜close, x, y}`; 409 when the window is closed or a request is pending; audited |
| `GET /runs/{run}/live-picks/{pick}` | author | `{status, result}`; a click returns `{healing_id, option}` or `{error}` |
| `POST /healing/{id}/accept` | author | Body now takes `option` (index) for a `pick_element` suggestion |

`GET /api/copilot/projects/{id}/integration-status` now returns `source` (`project`, `demo` or `none`),
`unverified` and `message`; see `core/integration_dashboard.py`.
