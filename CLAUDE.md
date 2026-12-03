# InfoBeans QAVA — Architecture Guide

> **Agent constitution for Claude Code.** Always loaded. Always active.
> Covers: project structure, module responsibilities, agent system, feature flags,
> branch strategy, hooks, skills, and key data flows.

---

## Quick Start

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill in API keys
python3 app.py              # → http://localhost:8000
python3 run_agent.py --mode manager   # autonomous agent (separate terminal)
```

---

## Running Tests

```bash
.venv/bin/python3 -m pytest tests/test_<area>.py -q   # default: only the tests for what you touched
./dev/verify.py                                     # full gate (~3 min): on request, or before a merge to main
```

Targeted tests are the default (owner decision 2026-09-30); the full gate only on request or before a merge to `main`.
Always use `.venv/bin/python3`. Tests never touch the real database (`portal_test` Postgres + temp SQLite, see
`tests/conftest.py`). Do not run two pytest sessions at once. Lint: `ruff check --config pyproject.toml .` (CI enforces it).
New request bodies use a Pydantic model (`_validated_body`); schema changes are a new step in `core/schema/` plus a regenerated
`tests/test_schema_snapshot.py` snapshot. Full detail: [`docs/reference/testing-and-lint.md`](docs/reference/testing-and-lint.md).

---

## Definition of Done

A development task is not complete until:

1. Requested behavior is implemented.
2. Targeted tests for the touched area pass; the full `./dev/verify.py` only on request or before a merge to `main` (see Running Tests).
3. Relevant tests are added or updated.
4. Any API/schema/architecture change is reflected in CLAUDE.md (and, for
   `core/knowledge_graph/`, in `docs/architecture/knowledge-graph.md`).
5. No unrelated changes are bundled into the diff.
6. Known limitations are stated explicitly, not silently accepted.

This is the canonical definition — every `.claude/skills/*/SKILL.md` file that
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

Condensed map. Per-file detail (history, invariants, known limitations, ADR links) lives in
[`docs/architecture/project-structure.md`](docs/architecture/project-structure.md) — read the
entry there before changing a file, and record new detail there, not here.

```
app.py                 FastAPI composition root and legacy HTTP routes
core/api_routes/       Capability routers (Release Explorer, Telemetry, Estimation, Workflows) included by app.py
run_agent.py           autonomous agent CLI
.claude/skills/        registered skills: product areas + process skills
                       (feature-development, frontend-change, backend-api-change,
                       knowledge-graph-change, database-change)
core/                  business logic, no HTTP
  impact_analyzer.py ★ test_generator.py ★ video_analyzer.py ★ knowledge_base.py ★
  database.py          aiosqlite persistence via repository.py's per-domain router
                       (IDENTITY on Postgres, everything else SQLite)
  release_*.py         calendar, cycle (pilot), whats_new catalog, evidence pack, diff
  release_explorer.py  login-only read access to data/release_explorer/<release>/ (the 26D Release Explorer page)
  event_catalogue.py   PUBLIC (no login) read access to data/event_catalogue/<release>/ — the Oracle AI World
                       event booth's 26D Release Impact page; see docs/architecture/event-26d-impact.md
  configuration_review.py  deterministic BU-vs-reference comparison (country/business rules,
                       approved exceptions); datasets in data/configuration_review/project_{id}.json
  config_platform/     configuration execution platform: store (tables), routes, tool_llm, kg_sync
                       (see docs/architecture/config-execution.md); with design_extraction.py,
                       fusion_environment.py, config_change.py, config_execution.py, config_testing.py,
                       integration_readiness.py, implementation_readiness.py, verification_status.py
  fscr/                Oracle FSCR integration: router-entered sessions behind a tool boundary
  feature_adoption.py  release features vs one project's scope: relevance, effort, impact, tests;
                       data in data/feature_adoption/ (releases/, playbooks.json, project_{id}.json)
  automation_*/flow_*/scenario_*.py   Flow Builder, object repo, Scenario-to-Flow
  otm_scenario_library.py  governed OTM collection (never executable)
  regression_*.py      KG regression prediction + human-approved suite lineage
  evidence_*/assurance_engine.py/capability_gate.py  evidence + sign-off + exec gates
  knowledge_graph/     project-scoped entity graph (see docs/architecture/knowledge-graph.md);
                       producers/release_relationships.py (2026-10-04) writes GOVERNED_GLOBAL
                       CHANGE/MODULE/PROCESS/INTEGRATION/AI_AGENT/RELEASE entities from an
                       already-QC'd external release-relationships file — see
                       scripts/ingest_release_knowledge.py
  release_knowledge.py (2026-10-04) structured home for release_features/durable_oracle_
                       patterns/oracle_navigation_paths/release_image_evidence (schema in
                       core/database.py's init_db(); see analysis/portal_knowledge_schema.md)
  copilot/             RAG copilot: rag/query_engine.py, ingestion/release_ingester.py
                       (26C/26D catalogues still need a force=True re-ingest)
  model_router/ prompt_store/ evaluation/ oracle_intelligence/
  *_output_builder.py  Excel/Word/JSON writers; settings.py, rbac.py, audit.py, auth.py
agent/                 ManagerAgent + sub-agents, tools.py, memory, mesh/
plugins/               Jira, Slack
validation/            output validation, hallucination + applicability gates
orchestration/         DAG workflow engine
evaluation/            benchmark runner + fixtures
generators/            FDD generation/export
fusion_test_studio/    standalone record & playback app (port 8090)
scripts/               CLI utilities, export/import_project.py (demo data bundles)
data/                  reference JSON, release_features/{release}.json,
                       project_exports/ (committed demo bundles),
                       portal.db + .fernet_key (gitignored, NEVER commit the key)
knowledge_base/        generated KB entries (committed)
static/                SPA: index.html, portal.js, style.css, pages/, marketing/
tests/                 pytest suite; live/ self-skips without Fusion env vars
dev/verify.py          full gate (on request / before main merges)
docs/                  DECISIONS.md, KNOWLEDGE_SOURCES.md, architecture/
outputs/ uploads/      generated files (gitignored)
```

---

## Rules that always apply (digest; full text in the reference docs below)

- **Tenancy**: resolve a project claim with `core.scope_context.resolve_scope()`; never read an IDENTITY table (`users`, `organizations`,
  `copilot_projects`, `api_keys`) through a non-IDENTITY connection; Process Map statistics accept an optional verified project ID; KB/KG reads go through the scoped helpers (`core/kb_scoped_queries.py`, `_kg_for_user`).
- **Auth/RBAC**: every new route authenticates; LLM POST routes go in `_LLM_ROUTE_PATTERNS` and need `_REQUIRE_CREATE_JOB`; a new public route must be added to the allow-list in `tests/test_api_authz_matrix.py`.
- **Frontend**: inline handler arguments use `jsArg(x)`, links use `safeHref()`, no native `alert/confirm/prompt` (use `ui-kit.js`); never put the session token in a URL.
- **Outbound calls** go through `core/url_safety.py`; every LLM call goes through `call_ai()` (allow-list, minimisation, cost cap); untrusted text is wrapped with `fence()`.
- **Files**: every `.xlsx` passes `harden_workbook()`, every CSV cell `neutralize_text()`. Never commit `data/.fernet_key`, `.env` or secrets.
- **Oracle knowledge**: never from model memory; only sources in `docs/KNOWLEDGE_SOURCES.md`; resolve names against `data/oracle_taxonomy.json` first (see Knowledge Layer rules below).
- **Honest output**: failures are reported as failures (no "completed, nothing found"); unknown values are `null`/"Not assessed", never invented defaults.
- **Git**: work on `develop`; merge `origin/main` into `develop` before pushing; commit with explicit pathspecs (the working tree holds unrelated changes); push only when asked.

- Implementation readiness reads one scoped snapshot from `core/config_platform/store.py`. Report aggregation and recorded-integration assessment run against those rows after the connection closes.
- Project Health owns its asynchronous render lifecycle in `static/pages/project-health.js`. Place shared card and donut markup in `static/shared-dashboard-cards.js`; keep navigation and authentication in the portal shell.

## Where the detail lives

Load the matching file before changing that area (path-scoped rules in `.claude/rules/` point here automatically).

| Area | Reference |
|---|---|
| Feature flags, operational tunables, backups, retention, logging | [`docs/reference/feature-flags-and-ops.md`](docs/reference/feature-flags-and-ops.md) |
| Auth, RBAC, security headers, uploads, workbooks, VAPT fixes | [`docs/reference/security-controls.md`](docs/reference/security-controls.md) |
| Privacy, pseudonyms, retention, provider allow-list, gateway | [`docs/reference/privacy-data-governance.md`](docs/reference/privacy-data-governance.md) |
| Tenant scope, project membership, scoped KB/KG | [`docs/reference/tenant-scope.md`](docs/reference/tenant-scope.md) |
| Platform services (model router, prompts, plugins, mesh) | [`docs/reference/platform-services.md`](docs/reference/platform-services.md) |
| Automation Studio model and rules | [`docs/reference/automation-studio-rules.md`](docs/reference/automation-studio-rules.md) |
| API routes summary, navigation, sitemap | [`docs/reference/api-routes-and-navigation.md`](docs/reference/api-routes-and-navigation.md) |
| Release knowledge layer, local corpus RAG, verified vs upcoming release | [`docs/reference/release-knowledge-layer.md`](docs/reference/release-knowledge-layer.md) |
| Release Explorer, event booth, configuration execution platform | [`docs/reference/release-explorer-event-config.md`](docs/reference/release-explorer-event-config.md) |
| 2026-11-04 multi-agent review contract changes | [`docs/reference/review-pass-2026-11-04.md`](docs/reference/review-pass-2026-11-04.md) |
| Testing, lint, schema snapshot | [`docs/reference/testing-and-lint.md`](docs/reference/testing-and-lint.md) |
| Agent pipelines, Fusion Test Studio summary, KB entry schema, docker-compose infrastructure, data-flow pointers | [`docs/reference/architecture-notes.md`](docs/reference/architecture-notes.md) |

## Skills, agents and test selection

- `.claude/skills/<name>/SKILL.md` (registered skills; descriptions say when to use) and `.claude/agents/` (read-only reviewers: architecture, security, Oracle accuracy, AI/agent, QA/automation, UX, code, silent failures). Invoke reviewers by risk, with a bounded scope; never all at once. Third-party text: `.claude/THIRD_PARTY_NOTICES.md`.
- `.claude/rules/*.md` load automatically when files matching their `paths:` are touched.
- **Shared context index for both agents: [`docs/engineering/CONTEXT_INDEX.md`](docs/engineering/CONTEXT_INDEX.md)** (pointers only; edit there, not in copies). Both agents are independent leads with the same project context.
- Two agents (Claude Code and Codex) share this file: `AGENTS.md` is a thin adapter, the task board is `/Users/shailesh.goyal/my-project/qava-coordination/` (outside git), worktrees under `/Users/shailesh.goyal/my-project/qava-worktrees/`, one-hop read-only hand-off via `dev/agent_bridge.py`.
- Choose tests with `python3 dev/select_tests.py` (one grouped batch per logical change; `UNMAPPED` means widen). Docs, skill and memory changes need no application tests.

---

## Design System (InfoBeans)

| Token | Value | Usage |
|---|---|---|
| `--ib-red` | `#ea1b3d` | Primary brand, CTA buttons |
| `--ib-charcoal` | `#2f2f39` | Dark surfaces, modal headers |
| `--ib-red-soft` | `#ffd0d8` | Offset drop-shadows |

---

## Python Compatibility

Runtime: **Python 3.12; minimum 3.10** (since 2026-11-13, VAPT-028 / OPS-023 — 3.9 is end-of-life and
`requirements.txt` no longer installs on it; see `security-assessment/python-upgrade-report.md`). Create the
venv with `python3.12 -m venv .venv`, not the macOS system `python3`. House style is unchanged: keep
`Optional[X]`/`Union[X, Y]`/`List`/`Dict` from `typing` rather than `X | None`, for consistency with the
existing code. `vendor/fscr/` keeps its own `.fscr-venv`.

---

## Key Architectural Decisions

**SQLite today for most domains; IDENTITY on PostgreSQL, staged by-domain per ADR-039/049/055.** `core/database.py` routes every connection through `core/repository.py`'s `RepositoryRouter`, keyed by `DatabaseDomain` (IDENTITY/JOBS/AUTOMATION/KNOWLEDGE/SYSTEM). No `DATABASE_URL` swap exists — backend selection is `settings.database_backend_map` (per-domain). As of Packet 1.4 (2026-08-18, ADR-055), `DATABASE_BACKEND_IDENTITY=postgres` in this environment's `.env` — users/organizations/copilot_projects/api_keys read and write PostgreSQL for real, through a thin aiosqlite-compatible shim (`core/repository.py`'s `PostgresConnectionProvider`) so the 15 IDENTITY functions in `core/database.py` needed zero changes. JOBS/AUTOMATION/KNOWLEDGE/SYSTEM remain `"sqlite"`. The shim provides SQL-dialect translation ONLY for the IDENTITY domain's specific query shapes (placeholder translation, `RETURNING id` in place of `lastrowid`) — it is not a general-purpose dialect layer; JOBS/AUTOMATION/KNOWLEDGE would each need their own translation work before cutting over. **Rule (2026-11-04):** never `JOIN`/`SELECT` an IDENTITY table (`users`, `organizations`, `copilot_projects`, `api_keys`) through a non-IDENTITY connection — with `DATABASE_BACKEND_IDENTITY=postgres` that reads a stale SQLite copy (this silently dropped post-cutover users from `/agent/activity` and rejected webhooks for new projects). Fetch the IDENTITY rows with their own call and join in Python.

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
- No chatbot, no generic document explorer, no "ask anything about Oracle" search box. One narrow
  exception (ADR-087): the project-scoped Configuration Assistant, which only plans against the
  project's own design documents, snapshots and the FSCR catalog, and cannot touch Fusion.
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
