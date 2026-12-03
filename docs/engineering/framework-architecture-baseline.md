# QAVA framework architecture baseline

Measured on the accepted `integration/engineering-excellence` commit `12d2502f` and compared with the first cleanup package at `8b6d1a0c`. The [platform review register](../security/code-review-2026-11-26-triage.md) remains the remediation record. The measurement script and its two JSON reports are in the shared coordination handoff evidence.

## Maintained source measurements

The inventory uses Git-tracked Python, JavaScript, TypeScript, CSS and HTML in runtime, test, tool and evaluation source directories. It counts physical lines, including comments and blanks. It excludes generated knowledge, data fixtures, vendor distributions, minified bundles, prototypes, other worktrees and marketing `index.html` pages emitted by `build_site.py`. It retains the source that builds those pages and their maintained assets.

| Measure | Accepted baseline | First package |
| --- | ---: | ---: |
| Maintained source files | 676 | 677 |
| Physical source lines | 241,252 | 241,233 |
| `app.py` lines | 13,816 | 13,797 |
| Identical Python function-body groups, minimum ten lines | 3 | 2 |
| JavaScript Playwright smoke tests discovered | 16 | 16 |

`static/portal.js` has 13,541 lines, `static/style.css` 8,016, `core/database.py` 4,954 and `core/automation_studio/routes.py` 3,285. The AST branch-count proxy puts `core/config_output_builder.py::build_config_excel` at 104, `core/implementation_readiness.py::build_report` at 96 and `app.py::run_generation_job` at 92. The method counts branches and Boolean alternatives in each Python function and excludes nested definitions from the parent score. These scores prioritize review. They do not estimate execution time or prove defects.

| Indicator | Result and interpretation |
| --- | --- |
| Imports | No cycles in the scanned unconditional top-level Python import graph. Relative imports are resolved. Lazy, conditional, dynamic and frontend script dependencies need separate tracing. |
| Errors and global state | 802 broad Python exception handlers, including 74 whose only statement is `pass`. There are 515 top-level assignments of mutable literals. These are review candidates, including intentional constants, fixtures and best-effort fallbacks. |
| Direct provider calls | 26 SDK-shaped call sites. They include gateway implementations, direct-looking RAG and tool-turn paths, and test or script code. A bypass finding requires tracing provider policy, budget, minimization and telemetry at each production caller. |
| CSS and frontend duplication | 83 whitespace-normalized CSS block-body matches spanning the scanned stylesheets. Different selectors, media queries and cascade order can require the same declarations. JavaScript component-level duplication has no reliable baseline yet. |
| Unused code and dependencies | Ruff F401/F841 over the main Python areas produced 15 unused local bindings and zero unused-import findings under the current configuration. Package usage and runtime entry points still need dependency-level verification before removal. No package removals were made. |
| Configuration and repetition | Eight Studio calls and one accessibility sweep used project 685 directly. Project selection now has one fallback. The two uncovered test failures both had a mocked connector with an implicit DSN dependency. Side-by-side DSN shims and repeated route checks merit contract-by-contract review before consolidation. |

## Current boundaries and target direction

| Area | Current ownership and dependency | Incremental direction |
| --- | --- | --- |
| Repository and generated artifacts | The main FastAPI app and standalone Fusion Test Studio share a repository. Maintained scripts, fixtures, generated reference data and generated static pages have different owners and release paths. | Make generator inputs and outputs explicit in each capability's existing docs. Assess runtime and packaging consumers before archiving tracked artifacts. |
| Presentation | The portal is a vanilla-JS SPA. `portal.js` owns legacy navigation and shared state, `static/pages/` holds newer pages, and the shell, workspace navigation and UI kit provide shared behavior. Studio and the marketing site have their own styles. | Extract one page boundary at a time. Pass explicit page inputs and keep route IDs, deep links, focus behavior and token names stable. Consolidate CSS only with computed-style or browser evidence. |
| HTTP and application services | `app.py` registers legacy routes and owns application state and job wiring. Release Explorer, Configuration Execution and Studio already use capability routers. Telemetry now follows the router pattern. | Move covered endpoints by capability and keep the composition root responsible for wiring. Extract job workflow logic only after identifying live state, cancellation and persistence boundaries. |
| Business logic and persistence | Test generation, release impact, readiness and estimation have distinct services. Some workflows still span API handlers, service logic and persistence helpers. `RepositoryRouter` separates Postgres IDENTITY from SQLite domains and `core/schema/` owns migration order. | Preserve repository contracts and tenancy checks. Consolidate repeated database code within one domain with shared lifecycle and SQL semantics. |
| AI models, agents and prompts | `core/test_generator.py::call_ai` is the common gateway. `model_router/` chooses policy, `prompt_store/` versions prompts, and separate agent, workflow and tool-turn runtimes call them or maintain their own dispatch. Inline task prompts also exist. | Review policy, billing, trace attribution and tool call semantics with Claude before moving gateway responsibilities or consolidating prompts and agent dispatch. |
| RAG and knowledge graph | `core/copilot/` owns retrieval, embeddings and generation. `core/knowledge_graph/` owns scoped graph storage and observation ingestion. Some capabilities use both. | Keep retrieval, graph writes and evidence aggregation separate, with explicit scope at the caller. Review suspected gateway exceptions and duplicate work jointly with Claude. |
| Oracle configuration and FSCR | `core/config_platform/routes.py` is the HTTP boundary, `store.py` persists intents and execution state, and `core/fscr/` owns sessions and tools. Configuration assistant tool turns have their own provider adapter. | Preserve the approval and environment boundaries. Extract repeated request handling only when execution and audit semantics match. Coordinate provider and Oracle domain changes with Claude. |
| Automation and reusable workflows | `core/automation_studio/` owns governed orchestration and the Python Playwright driver, `automation/` owns execution adapters, and Fusion Test Studio maintains separate recorder and playback contracts. | Reuse reviewed locator behavior and business steps within those contracts first. Do not merge runners that have different approval, evidence or retry semantics. |
| Shared utilities and cross-cutting services | Settings and environment parsing are centralized in part. Some stores and adapters still read config directly. Authentication, scope, telemetry and logging have reusable entry points and historical caller-specific patterns. | Centralize equivalent behavior at the narrowest shared boundary. Keep public errors stable and log actionable failures without recording sensitive values. |
| Test architecture | Pytest covers runtime, API and local browser journeys. The TypeScript Playwright suite is a separate opt-in developer smoke harness. Test database and file isolation are established in the integration baseline. | Preserve the two test entry points. Use deterministic fixtures, the route authorization matrix and selected tests for each extraction. The current selector overselects for `app.py` and cannot infer coverage for a moved router or the TypeScript suite. |

## Playwright assessment

The TypeScript suite has shared login and Studio navigation functions, with no page-object layer or OMBP-based suite grouping in the seven collected files. Specs mix CSS selectors, direct portal-global calls and UI actions. Accessibility evidence uses explicit opt-in configuration and fixed settling delays. Retries are zero, execution uses Playwright's normal worker scheduling, and the runner collects screenshots on failure with list reporting. The tests share a seeded-project convention and some can write to it, so a worker-isolated project fixture is a prerequisite for increasing parallelism for stateful cases. The old standalone Flow Builder entry point was retired. Package 2 verified that the separate canvas inside Automation Studio still supports the existing React Flow smoke journey.

Use the existing helpers as the first reuse boundary. Introduce reusable page or business-process objects after two supported journeys need the same actions. Migrate selectors to accessible roles and readiness assertions only when the real page exposes a stable role and state. Keep Node smoke tests separate from Redwood execution, where the Python driver already handles frames and ambiguous locators. Establish OMBP group names and Redwood compatibility with reviewed project fixtures and workflow evidence. The local browser helper check exercised navigation argument passing against a simulated page. Full portal smoke, customer automation, and Redwood behavior were outside that check.

## Validation and open work

The two PostgreSQL regressions passed within a 65-test batch with `POSTGRES_PASSWORD` unset and IDENTITY on temporary SQLite. Production PostgreSQL password validation remains in place. The telemetry move passed 92 tests covering the authorization matrix, platform and project access, and scope. The Studio extension cleanup passed a deterministic temporary SQLite check and the extension bridge batch (14 passed, five opt-in extension runtime cases skipped). Playwright discovered the same 16 tests in seven files before and after and a local Chrome check exercised the helper's default/override path without a server.

The broader decomposition, provider-path audit, dependency validation, CSS consolidation and Redwood/OMBP execution verification remain open. No recurring import cycle was demonstrated, so this package used existing contract checks. The test-selection skill should document its TypeScript blind spot, and the test-engineering skill should make the three distinct browser surfaces explicit: portal TypeScript smoke, Python portal browser fixtures, and runtime Oracle automation. Feedback belongs in the shared skills workflow.

## Package 2 — capability boundaries and shared infrastructure

Measured against package 1 tip `afe67acf`. These groups retain the existing FastAPI, SPA, persistence and browser entry points.

| Group | Confirmed problem and implementation | Before → after |
| --- | --- | --- |
| Backend HTTP | Estimation and workflow handlers lived in the composition root. Five endpoints now sit in their own routers. The common safe error and attachment-header functions sit in `core/http_responses.py`. Four scenario and next-generation submission routes share the same ordered track-and-persist operation before scheduling. | `app.py` 13,797 → 13,684 physical lines. Five route decorators moved. Four copies of the submission sequence → one. |
| Portal | Estimation and workbook review state and rendering were embedded in the portal coordinator. Both now live in page modules with private state. The saved workbook review uses a page entry point, and the estimation tables share scoped CSS. | `portal.js` 13,541 → 12,630 lines. Phase-table inline style attributes 69 → 4. |
| Persistence | Five DSN builders read the same settings, only IDENTITY escaped reserved characters, and three services could leak a connection when startup DDL raised. A single DSN builder and schema bootstrap helper now handle these shared contracts. | Five constructions → one. Three connection lifecycles without failed-bootstrap ownership → one shared cleanup path with mocked failure, retry and cancellation tests. |
| Agent transport | GET, POST, DELETE and two upload paths independently retried after 401. Concurrent failures could each reauthenticate. The portal client now uses one request path and refreshes once per rejected session generation. | Five retry loops → one. Two simultaneous rejected requests needed one refresh in the deterministic test. |
| Playwright | Studio project loading relied on a 400 ms sleep and login waited on a locator that could match a hidden sidebar link. A page object now waits for the project option and page render. Tests share the Studio rail locator, tag project-mutating coverage, and support opt-in failure traces. Worker authentication avoids the reproduced 10-per-minute portal login throttle while keeping browser contexts isolated. | One fixed wait removed. All 16 smoke cases retained, with zero retries by default. |
| Skills and repository | The worktree’s authoritative files were readable but absent from native Codex discovery. A tracked relative link exposes the same source through `.agents/skills`. | Zero → 44 discovered QAVA skills on this branch. Isolated tests discovered all 45 skills at Claude commit `439194e5` and all 46 at `11b2c6a9`. |

The backend API characterization passed before extraction and again in the grouped batch. The first post-change Python batch reported 306 passes and one failure in the new browser test’s sidebar readiness check. After switching to the login overlay, the targeted follow-up passed 37 tests, including that browser journey, the agent uploads and the mocked provider-policy checks. Ruff and JavaScript syntax checks passed. The seeded Playwright batch passed 13 cases, skipped the two opt-in accessibility probes and exposed one stale current-page assertion. The corrected assertion passed on its isolated rerun. All 14 enabled cases passed across those runs, including canvas persistence and the Execution Centre timeline.

PostgreSQL environment values should be raw credentials and database names. The DSN builder handles URI encoding, while the existing feature flags, database roles and bootstrap SQL stay the same. The isolated tests exercised failures and retry with mocked PostgreSQL connections; they did not provision or migrate a server.

The coordination handoff records the direct SDK calls in the optional intent-classification fallback, which both portal RAG paths disable. RAG answers and configuration tool turns already account for estimated usage, but the inspected paths do not carry SDK-reported counts into those records. These provider paths and Oracle business components remain with Claude. Portal smoke tags group application tests. Claude’s technical integration skill records OMBP as `no_local_source`, so verified process grouping awaits authorized source and component evidence. The project has no runtime evidence in this package for Redwood, live Oracle or worker-isolated business data. Candidate dependency removals were left in place.

The native skill check verified discovery through the installed CLI. Claude’s integrity checker still needs its sync mode to explicitly accept the canonical symlink. Preserve existing untracked skill copies before bringing the tracked link into their checkout.

## Package 3 — release and Studio boundaries

Compared with the accepted Codex review fixes at `d8adc08b`.

| Area | Measured change |
| --- | --- |
| HTTP composition | Ten operations moved to three capability routers. `app.py` fell from 13,684 to 13,414 lines. The selected OpenAPI operations and two request schemas matched the baseline byte for byte after sorting keys. |
| Portal CSS | 516 lines of Configuration Review and Feature Adoption styling moved out of the shared stylesheet. The shared file fell from 8,016 to 7,500 lines. Computed styles matched in eight Chrome comparisons across desktop, tablet and mobile widths and both motion settings. |
| Release I/O | The 26C/26D catalog route went from four JSON reads to two per request. Default assessment went from five release-data reads to three. The same request's catalog supplies the default and the response. There is no new cross-request cache. |
| Release-cycle persistence | Connection opens for create, unscoped update and verified-scope update changed from 2/2/3 to 1/1/1. A scoped update applies the project predicate in SQL, and the transaction reads back its own write before commit. The benchmark used disposable SQLite. |
| Studio execution | The hosted runner and customer agent share lazy browser preparation and base-host allowlist assembly. Their launch factories retain their deployment-specific network and credential policies. |
| Playwright | Six ad hoc polling assertions became locator assertions in three specs. Five changed journeys passed against a loopback portal and a disposable project. |
| Dependency and architecture checks | Tests check portal asset wiring, authentication and mounting on the moved configuration and adoption routes, shared request-body behavior, the two shared Studio runtime pins and the agent image’s Playwright release. `pip check` passed in the existing environment. |

The measurements count file reads and connection opens directly. Timing was a local 20-invocation spot check and is not a production latency claim. The dependency work checks the current install and cross-runtime pins. A clean image build and fresh package resolution were outside this checkpoint. The provider, knowledge and live Oracle paths did not participate in the validation.

## Package 4 — reporting, lifecycle and execution reliability

Compared with Codex package 3 at `30043be7`. Source measures use the original
baseline rules, including maintained tests and excluding vendor bundles and
generated site pages.

| Area | Change and evidence |
| --- | --- |
| Readiness persistence | Requirements, changes, checks and integrations are read in one explicit project-scoped SQLite transaction. Indexing removes repeated check scans and requirement list comparisons. With 900 changes, 900 requirements and 900 recorded checks, connection opens fell from 5 to 1, SELECTs from 5 to 4, and JSON decodes from 4,500 to 2,700. Report output matched with the generated timestamp excluded. Median time across 11 local calls was 81.0 → 24.55 ms and traced peak allocation was 4.38 → 3.88 MB. A deterministic WAL regression inserts a result through a second connection during the report and verifies which report sees it. |
| Backend complexity | The branch proxy for `build_report` fell from 96 to 1 (largest new report helper 32). `build_config_excel` fell from 104 to 5 (largest sheet writer 26). Four workbook variants matched at the individual XLSX archive-member level, excluding generated core metadata. Existing cell sanitization, sheet order, print layout and formula protection were exercised. |
| Job results | `run_generation_job` counts its published cases and requirement IDs in one traversal instead of eight. Its branch proxy fell from 92 to 76. Publication statistics still take precedence over the pre-merge generation counts. Scope, provider calls, job states and cancellation remain in the existing orchestrator. |
| Portal | `portal.js` fell from 12,630 to 12,286 lines. The two new modules total 392 lines. Project Health owns a render token that invalidates stale project and logout responses. Project Health, Release Assurance and Impact Detail use the shared card or donut renderers. Delayed responses and keyboard suite navigation passed in Chromium. The two matching card-hover rules use one declaration block. Four browser comparisons reproduced the previous computed styles. |
| Error handling | The parser now reports an XLSX dimension-reset failure through its public parse-error boundary. A Studio popup that remains open after a close error stays tracked and the step fails. Phase 4 teardown still stops Playwright if browser close fails, and the runner logs the cleanup failure without overwriting the execution verdict. |
| Packaging | The customer agent contract test stages the Dockerfile's actual COPY inputs. A separate run booted its CLI with only the runtime dependency closure staged from installed packages in isolation. `pip check` passed. Fresh resolution did not obtain the pinned Playwright distribution from the configured index in this environment. Docker was unavailable. |

Maintained source grew from 242,098 to 242,521 lines, including 254 lines of
tests. App composition and the portal shell are smaller, while report helpers
and browser modules account for relocation and the lifecycle guards account
for new behavior. The exact Python duplicate-body metric stayed at two
groups. Parsing 25 portal-shell and page JS files before the change and 27
afterward found zero exact duplicate named-function bodies of at least ten
lines, excluding location and comment metadata. This measure does not cover
renamed variants, arrow functions, markup fragments or embedded site code.

The exception re-count against the package 3 commit found 804 broad handlers,
74 pass-only handlers and 517 literal mutable-global assignments. After this
package the counts were 803, 71 and 517. The structural exception inventory
distinguishes raise, diagnostic, return and remaining branches. The pass-only
sites were reviewed in full and classified for follow-up. Forty-five CSS
candidate groups repeat within a file and 38 span files. The 83-group measure,
which requires three semicolons per block, is unchanged by the shorter hover
merge. Cross-file matches can load under different stylesheets. No mass
consolidation or deletion was warranted. The frontend render token is now
page-owned and existing global fixtures and unrelated mutable runtime stores
were preserved.

The remaining completed work and limits are recorded in the Package 4
coordination handoff. Navigator executable tags and industry coverage still
require approved repository access and verification.
