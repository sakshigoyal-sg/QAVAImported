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

The TypeScript suite has shared login and Studio navigation functions, with no page-object layer or OMBP-based suite grouping in the seven collected files. Specs mix CSS selectors, direct portal-global calls and UI actions. Accessibility evidence uses explicit opt-in configuration and fixed settling delays. Retries are zero, execution uses Playwright's normal worker scheduling, and the runner collects screenshots on failure with list reporting. The tests share a seeded-project convention and some can write to it, so a worker-isolated project fixture is a prerequisite for increasing parallelism for stateful cases. The React Flow smoke still targets a retired entry point and needs a product decision about what supported editing journey should replace its coverage.

Use the existing helpers as the first reuse boundary. Introduce reusable page or business-process objects after two supported journeys need the same actions. Migrate selectors to accessible roles and readiness assertions only when the real page exposes a stable role and state. Keep Node smoke tests separate from Redwood execution, where the Python driver already handles frames and ambiguous locators. Establish OMBP group names and Redwood compatibility with reviewed project fixtures and workflow evidence. The local browser helper check exercised navigation argument passing against a simulated page. Full portal smoke, customer automation, and Redwood behavior were outside that check.

## Validation and open work

The two PostgreSQL regressions passed within a 65-test batch with `POSTGRES_PASSWORD` unset and IDENTITY on temporary SQLite. Production PostgreSQL password validation remains in place. The telemetry move passed 92 tests covering the authorization matrix, platform and project access, and scope. The Studio extension cleanup passed a deterministic temporary SQLite check and the extension bridge batch (14 passed, five opt-in extension runtime cases skipped). Playwright discovered the same 16 tests in seven files before and after and a local Chrome check exercised the helper's default/override path without a server.

The broader decomposition, provider-path audit, dependency validation, CSS consolidation and Redwood/OMBP execution verification remain open. No recurring import cycle was demonstrated, so this package used existing contract checks. The test-selection skill should document its TypeScript blind spot, and the test-engineering skill should make the three distinct browser surfaces explicit: portal TypeScript smoke, Python portal browser fixtures, and runtime Oracle automation. Feedback belongs in the shared skills workflow.
