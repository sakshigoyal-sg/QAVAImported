# 05 — Repository Gap Analysis

**Verified on `origin/develop` @ `37021bf` and Stepwise 1.0.0.** Legend: **Reuse** as-is · **Change** existing code · **Port** from Fusion Test Studio or Stepwise · **Build** new.

## 1. Inventory

### Isolation, security, platform

| Asset | Location | Verdict | Notes |
|---|---|---|---|
| ScopeContext / `resolve_scope` / `revalidate_or_raise` | `core/scope_context.py:77-129` | **Reuse** | The docstring (lines 22-25) still says `project_members` is "dead". That is stale since G1-1 Step 3; fix the comment |
| Visibility rule (owner or member) | `core/database.py:3250-3267` | **Reuse** | Do not change |
| Membership functions | `core/database.py:3318-3371` | **Reuse** | No management routes or UI yet (G1-1 follow-up) |
| Owner-only `get_project` on mutating routes | `core/database.py:3216`; Flow/object/suite routes `app.py:7606-7796` | **Change** (decision D6) | Members can't author or run today |
| `require_scope` guard | `core/repository_scope.py:49` | **Reuse** | Call it in the new Studio repository functions; it would be the first real adopter |
| Job scope revalidation | `app.py:246`; used at `:721`, `:1119` | **Change** | Missing in `run_execution_job` (`:1323`) and `run_flow_execution_job` (`:1497`); the Studio worker revalidates at claim |
| RBAC permissions | `core/rbac.py:32-44` | **Change** | Add `RECORD_AUTOMATION` |
| Audit log | `core/audit.py` | **Change** | New `AuditEvent` members (see 04 §5) |
| Fernet secrets | `core/database.py:59-70` | **Reuse** | Secrets for `credential_ref` and env-specific sensitive variables |
| Error sanitisation | `app.py:493` | **Reuse** | |
| HMAC source auth pattern | `core/database.py:954`, `app.py:11445` | **Reuse pattern** (R2 runners) | |
| Capability gate L0–L4 | `core/capability_gate.py`, `app.py:1360-1398` | **Reuse** | The Studio shows it as allowed actions, not levels |
| Environment profiles | `core/database.py:532-555`, routes `app.py:6990-7071` | **Change** | Add `recorder_hosts_json`, `login_profile`, `trace_allowed` |
| Fusion connections (FSCR PKCE) | `core/fusion_environment.py`, `core/config_platform/store.py:30` | **Not used** | API-side auth; browser authentication is separate (brief requirement) |
| Evidence retention | none in portal; Studio `prune_evidence` `fusion_test_studio/browser_agent.py:35` | **Port + Build** | Purge job + per-project policy |

### Authoring and test model

| Asset | Location | Verdict | Notes |
|---|---|---|---|
| Flow + version tables, lifecycle | `core/database.py:572-605`; `core/automation_flow_engine.py:51-330` | **Reuse + Change** | Add test identity columns; `steps_json` gains a `qava.step/1` envelope; legacy shape stays valid |
| Flow routes (CRUD, submit/approve/activate, compare, new-draft) | `app.py:7174-7620` | **Reuse** | The Studio UI calls these; add scope and member rules |
| Object repository + append-only locator versions | `core/database.py:661-698`; `core/automation_object_repository.py`; routes `app.py:7669-7745` | **Reuse + Change** | Add `object_type`, `page_context_json`, `needs_review`; duplicate detection |
| Action vocabulary | `automation/executable_step.py:20-23` | **Change** | Add `QAVA_STEP_ACTIONS` + the `qava.step/1` validator; still the single definition |
| Studio contracts (`LocatorCandidate`, `ValueBinding`, `SemanticStep`) | `fusion_test_studio/contracts.py:10-226` | **Port** | Basis of `qava.step/1` |
| Normalizer | `fusion_test_studio/normalizer.py` (80 lines) | **Port + Change** | Output `qava.step/1`; LOV folding; mutating inference; assertion suggestion |
| Locator scoring, row_cell, dynamic-id rule | `fusion_test_studio/locators.py:10-149` | **Port** | Used server-side (scoring) and mirrored in the extension (capture) |
| Healing proposals | `fusion_test_studio/healing.py`, `browser_agent.py:775-875` | **Port** (R2) | Suggestions only, human-approved new locator version |
| Scenario/OTM → flow generation | `app.py:7330`, `:7393`; `core/scenario_to_flow.py` | **Reuse** | AI-generated drafts land in the same tables, so they show in the repository |
| Test cases (KG) | `kg_entities` `TEST_CASE`; `GET …/test-cases` `app.py:6598` | **Reuse** | Source for "Automate an existing test case" |
| Test data | — | **Build** | `test_variables`, `test_variable_env_values` (MVP); datasets (R2). Studio's `data_table` runner pattern (`fusion-test-studio.md:203-215`) informs R2 |
| Flow ↔ test case link | — | **Build** | `automation_flow_test_case_links` |

### Recording

| Asset | Location | Verdict | Notes |
|---|---|---|---|
| Stepwise panel, capture, locators, frames, picker | `stepwise-extension/*.js` (1,375 lines total) | **Port + Change** | See 04 §2.1 table |
| Stepwise local playback, healing, storage, exports | `content.js:168-259`, `app.js:402-807` | **Remove** from product | Exports move server-side (R2) |
| Studio extension (pairing, redaction, row context, DnD) | `fusion_test_studio/browser_extension/content.js` (250 lines), `extension_bridge.py` | **Port** pieces | Pairing flow and redaction patterns; its popup UI is not used |
| Portal recorder receiver | spec only: `fusion_test_studio/portal_bridge/PORTAL_RECEIVER_SPEC.md` | **Build** | `core/automation_studio/recorder_routes.py` + `recorder_sessions`/`recorder_events` |
| CORS for extension | `app.py:2086` | **No change** | Extension host permissions avoid CORS (04 §2.2) |

### Execution

| Asset | Location | Verdict | Notes |
|---|---|---|---|
| `AutomationAdapter` contract | `automation/adapter_base.py:112` | **Reuse** | |
| Studio playback driver | `fusion_test_studio/browser_agent.py:462-949` | **Port** | → `automation/qava_playwright_adapter.py` |
| Portal Fusion adapter | `automation/fusion_playwright_adapter.py` | **Keep for legacy** | Not used by Studio tests |
| Runner verdict logic | `automation/runner.py:97-191` | **Change** | INCONCLUSIVE, NOT_RUN, BLOCKED, CANCELLED, simulated flag |
| Run/step tables | `core/database.py:304-342` | **Change** | `execution_runs`: add `flow_version_id`, `suite_run_id`, `browser`, `runner_id`, `simulated`, `queue_position`; `execution_steps`: add `step_key`, `winning_candidate_index`, `expected_text`, `actual_text`, `cause_label` |
| Flow execution engine | `core/flow_execution_engine.py` | **Change** | Route `qava.step/1` versions to the queue; keep the legacy path |
| Job pipeline | `BackgroundTasks` + in-memory `JOB_STORE` (`app.py:191`) | **Replace for Studio runs** | `execution_queue` + `automation/worker.py` |
| Suites | `core/database.py:349-366`; routes `app.py:7746-7855` | **Change** | Members can be flows; suite runs |
| Playwright dependency | only `fusion_test_studio/requirements.txt` | **Change** | A separate `requirements-worker.txt` (playwright pinned); the web process stays Playwright-free |
| Impact → regression lineage | `core/regression_suite_lineage.py:128,191`; `core/regression_predictor.py:46` | **Reuse** (R2) | Extend selection to flows |

### Frontend

| Asset | Location | Verdict | Notes |
|---|---|---|---|
| SPA shell, `navigateTo`, page-module pattern | `static/index.html`, `static/portal.js`, `static/pages/*.js` (ADR-046) | **Reuse** | New `static/pages/studio-*.js` modules |
| Flow Builder page | `static/pages/flow-builder.js` (1,129 lines) | **Supersede** | Reuse its API calls and race guard (`_fbRequestSeq`); retire its nav entry when the Studio ships |
| Automation Operations page | `static/portal.js:8021` `automationInit` | **Supersede** | It has a known dishonest failure modal (`_categorizeFailure()` hashes the test-case id; CLAUDE.md, "Known trap"), which must not carry over |
| Design tokens | `static/style.css:6-54` | **Reuse** | Add status tokens once |
| Security helpers `jsArg`, `safeHref`, download tokens | `static/portal.js` | **Reuse** | Mandatory |

## 2. Fusion Test Studio — absorb or keep separate?

Fusion Test Studio is a working, well-hardened standalone app with its own DB and API keys. Per CLAUDE.md it is deliberately isolated: no portal imports, no `portal.db`. **The recommendation (decision D1):**
- *Port* its proven modules into the portal's Studio (`contracts`, `normalizer`, `locators`, `healing`, `security`, playback driver) as new files under `core/automation_studio/` and `automation/`. Do not import across the package boundary.
- *Freeze* `fusion_test_studio/` as-is: no new features, kept runnable for existing demos, and marked deprecated in its README once the Studio reaches MVP.

Running two products with two recorders and two DBs would contradict "an integrated product experience". Importing directly would break the isolation it was designed with.

## 3. Defects found during assessment (fix in Stage 1, independent of UI)

| # | Defect | Evidence | Severity |
|---|---|---|---|
| G1 | Run PASSED with zero assertions | `automation/runner.py:155-167` | High (false pass) |
| G2 | Steps after a failure have no result row | `automation/fusion_playwright_adapter.py:105-117` | High (silent skip) |
| G3 | No scope revalidation in execution jobs | `app.py:1323`, `:1497` | High (G1-1 gap) |
| G4 | Members cannot author or run; owner-only `get_project` | `app.py:7637` et al. | Medium (product); needs decision D6 |
| G5 | Stale ScopeContext docstring on `project_members` | `core/scope_context.py:22-25` | Low |
| G6 | Fusion adapter password from process env | `automation/fusion_playwright_adapter.py:54-56` | Medium |
| G7 | Stepwise stores plain-text passwords; `<all_urls>`; `postMessage('*')` | `manifest.json`, `content.js:277`, `app.js:256` | High (must not ship) |
| G8 | Stepwise draft lost-update race | `app.js:40` vs `background.js:6-15` | Medium |
