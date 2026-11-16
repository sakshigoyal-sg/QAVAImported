# InfoBeans QAVA — Architecture Guide

> **Agent constitution for Codex.** Always loaded. Always active.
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
4. Any API/schema/architecture change is reflected in AGENTS.md (and, for
   `core/knowledge_graph/`, in `docs/architecture/knowledge-graph.md`).
5. No unrelated changes are bundled into the diff.
6. Known limitations are stated explicitly, not silently accepted.

This is the canonical definition — every `.Codex/skills/*.md` file that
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

**Hooks enforce this** — direct push to `main` is blocked by `.Codex/settings.json`.

---

## Project Structure

```
oracle_test_framework/
│
├── app.py                          # FastAPI server — all HTTP routes
├── run_agent.py                    # CLI launcher for autonomous agent
├── AGENTS.md                       # This file — agent constitution (Layer 1)
├── docker-compose.yml              # Redis + PostgreSQL + Qdrant
├── requirements.txt
├── VERSION                         # Semver (1.4.0)
│
├── .Codex/                        # Codex configuration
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
│   ├── impact_analyzer.py          ★ Release impact analysis (main workhorse)
│   ├── test_generator.py           ★ AI test-case generation
│   ├── video_analyzer.py           ★ Video-to-test-case extraction
│   ├── knowledge_base.py           ★ KB CRUD (file-based JSON + SQLite metadata)
│   ├── knowledge_service.py        # Shared cross-feature grounding lookups
│   ├── cost_tracker.py             # P0: token + daily cost + RPM tracking singleton
│   ├── debate_engine.py            # P1: multi-model debate (parallel gen → critique → synthesis)
│   ├── document_parser.py          # PDF/Word/text extraction
│   ├── database.py                 # SQLAlchemy models + session factory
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
│   ├── evidence_engine.py          # Aggregates KG evidence → test/requirement/process status
│   ├── l3_gap_closer.py            # Taxonomy L3 coverage gap-closing generation
│   ├── nav_resolver.py             # ENABLE_NAV_RESOLVER — retrieval-grounded Redwood navigation
│   ├── process_map.py              # Per-job requirements/test-case process map
│   ├── readiness_engine.py         # 5-dimension 0–100 readiness score
│   ├── regression_predictor.py     # KG traversal + semantic regression-impact prediction
│   ├── release_diff.py             # Release-over-release structural diff (older path)
│   ├── release_whats_new.py        # Per-release "What's New" catalog reader — see Data Flows
│   ├── scenario_builder.py         # P2P/H2R/O2C/R2R/S2P/CUSTOM end-to-end scenario builder
│   ├── seed_accounts.py            # Fixed internal-account provisioning (super_admin, demo1/2)
│   ├── source_catalog.py           # Governed Oracle-docs source catalog (SourceCatalog)
│   ├── taxonomy_coverage.py        # L0/L1/L2/L3 taxonomy coverage engine
│   ├── tc_semantic_index.py        # Semantic test-case index (embedding-based KB-first match)
│   │
│   ├── output_builder.py           # Test-case → Excel/Word/JSON
│   ├── impact_output_builder.py    # Impact → Excel/Word/JSON
│   ├── video_output_builder.py     # Video → Excel/JSON
│   ├── config_output_builder.py    # Config workbook → Excel/Word
│   ├── estimation_output_builder.py
│   │
│   ├── knowledge_graph/            # Project-scoped entity graph — see docs/architecture/knowledge-graph.md
│   │   ├── graph.py                # Atomic upsert (add_entity/add_edge), traverse/find_entities
│   │   ├── entity_types.py / relations.py
│   │   ├── identity.py             # resolve_identity() — dedup, read-only
│   │   ├── ingestion.py            # submit_observations() — the one write path producers use
│   │   ├── evidence_queries.py     # Pure gap-finding query functions
│   │   ├── project_process_map.py  # Graph-native cross-job process map
│   │   └── producers/              # test_generation, execution_run, execution_feedback, video_discovery
│   │
│   ├── oracle_intelligence/        # Release Intelligence (compare_releases, feature taxonomy)
│   │   ├── release_engine.py       # OracleReleaseIntelligence.compare_releases()
│   │   ├── feature_taxonomy.py     # FeatureTaxonomy — register()/match() feature_id resolution
│   │   └── release_delta.py
│   │
│   ├── model_router/               # Task-type → model routing policy (wired into app.py, not AGENTS.md-documented before 2026-08-12)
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
│           ├── release_ingester.py # Oracle release readiness-doc ingestion + structured feature extraction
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
│   └── mesh/                       # AgentMesh — capability-index peer-to-peer agent dispatch (wired into app.py, not AGENTS.md-documented before 2026-08-12)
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
│   └── style.css                   # InfoBeans design system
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

Not centralized in `core/settings.py` — read directly via `os.environ` in their
own modules instead: `ENABLE_QUERY_REWRITING` (`hybrid_retriever.py`... actually
`query_rewriter.py`), `ENABLE_HYBRID_RETRIEVAL` (`hybrid_retriever.py`),
`ENABLE_RERANKING` (`reranker.py`). Functionally identical to the others —
just don't assume every flag lives in `settings.py` when grepping for one.

**Currently active (develop branch):** most P0/P1 flags ON, plus `ENABLE_EVIDENCE_ENGINE` (defaults true). Verify against `.env` for the exact current set rather than trusting this line — it drifts.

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

### Portal product shell and Release Assurance workspace (Packet UX-1)

Every production page sits inside the shared product shell defined by
`static/pages/product-shell.js` and `static/style.css`. The shell provides the
current workspace/page label, project/release/environment context controls,
and an authorization-aware command palette. Sidebar sections are organized by
customer workflow: Overview, Design & Build, Release Assurance, Knowledge &
Insight, Execution, and Platform. Keep page-specific behavior in its existing
module; the shell is navigation/context chrome and is never an authorization
boundary. Initialize it after `_applyFeatureScope()` so scoped accounts show
the page they actually land on.

The existing Release Intelligence (`page-platform-intel`), Taxonomy Coverage
(`page-taxonomy-coverage`), and Automation (`page-automation`) surfaces form
one customer journey in the frontend: release decision → business-process
coverage → automation operations. They share the `assurance-page` and
`assurance-journey` primitives in `static/style.css`; keep their underlying
API contracts and evidence semantics independent.

UI composition must not manufacture unavailable product evidence. In
particular, customer applicability still comes from Impact Analysis, taxonomy
coverage is not a project-scoped taxonomy/KG bridge, and automation execution
evidence must retain the fail-closed states established in ADR-085. Any future
process map, recommendation, or live-run visualization must use governed data
or display an explicit unavailable/unassessed state.

| Token | Value | Usage |
|---|---|---|
| `--ib-red` | `#ea1b3d` | Primary brand, CTA buttons |
| `--ib-charcoal` | `#2f2f39` | Dark surfaces, modal headers |
| `--ib-red-soft` | `#ffd0d8` | Offset drop-shadows |
| Shadow | `8px 8px 0 var(--ib-red-soft)` | Cards, modals |
| Border radius | `4px` cards / `2px` buttons | Geometric, not rounded |

---

## Python Compatibility

**Runtime: Python 3.12, minimum 3.10** (3.9 is end-of-life; `requirements.txt` no longer installs on it).
The rules below are now house style, kept for consistency, not a compatibility need.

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

**SQLite** — zero infrastructure, single-server deployment. Swap via `DATABASE_URL`.

**JSON KB files** — short, structured, <1000 entries. Fast full-text search. ChromaDB added for semantic search via `core/copilot/`.

**ManagerAgent over single loop** — Quality + Knowledge run in parallel. Each sub-agent has tight scope and focused prompt → more reliable tool use.

**Severity calibration** — LLMs inflate severity. Two-pass rules engine (force → upgrade → downgrade with `force_locked`) + calibration warning prevents alert fatigue.

**Validation never crashes** — `validate_*` functions always return `ValidationResult`, never raise. Failures are logged and surfaced in result as `_validation_errors`.

**Redis is best-effort** — JSON is always the source of truth. Redis failure is silent. JSON persistence is never skipped.

## Knowledge Layer — Non-Goals & Operating Rules

Full plan: `.Codex/plans/crystalline-drifting-sloth.md`. Full source list:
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

---

## Wave 3 Packet 1C — OTM Scenario Library (added 2026-08-23)

> This section documents `core/otm_scenario_library.py` for Codex. It is
> appended standalone rather than woven into the Project Structure tree
> above because this copy of the file has drifted from `CLAUDE.md` on
> unrelated prior content — that drift is out of scope for this packet and
> is not repaired here.

**Five tables** (`core/database.py`, `DatabaseDomain.AUTOMATION`, SQLite):
`otm_scenario_library_collections` (one row per registration generation — see
Registration/rollback below), `otm_scenario_library_scenarios` (28 rows per active
generation — canonical_id, title, review metadata, Oracle source
snapshot), `otm_scenario_library_journey_steps` (10 rows per active generation — the
frozen conceptual journey), `otm_scenario_library_project_overlays`
(project-scoped environment values), `otm_scenario_library_project_journey_drafts`
(project-scoped journey customization + `revision` optimistic-concurrency
token).

**Immutable global collection.** `otm_scenario_library_scenarios` and
`otm_scenario_library_journey_steps` are written once at registration and never
UPDATEd afterward — no function in `core/otm_scenario_library.py` modifies
them post-insert. `otm_scenario_library_scenarios.canonical_id` is a POINTER (an
OTM-prefixed string) onto rows already ingested into `kb_tc_index` with
`content_class='DESIGN_REFERENCE'` (Wave 3 Packet 1A) — never a copy, and
nothing here ever writes to `kb_tc_index`, so the fail-closed eligibility
filter and the three canonical retrieval functions stay completely
unaware this registry exists.

**Source snapshots.** At registration time, `_resolve_source_snapshot()`
reads `kb_tc_index.oracle_source_refs` for each canonical_id, validates
EVERY reference's URL through `validate_oracle_source_url()` (HTTPS only,
hostname must exactly equal an entry in `TRUSTED_ORACLE_HOSTNAMES` —
`docs.oracle.com` today — no embedded credentials, no control characters,
must parse as an absolute URL), and snapshots only the first TRUSTED
reference as `oracle_source_url`/`oracle_source_title` (an untrusted
reference is still recorded inside the full `oracle_source_refs` list,
annotated `trusted: False`, but never surfaced as the primary/clickable
field). `source_snapshot_hash` (sha256 over the annotated ref list) makes
a later change to the design-reference library's citations detectable
rather than silently reflected. Registration REJECTS outright if a
`SOURCE_VERIFIED` scenario has no trusted reference remaining;
`DESIGN_ONLY` scenarios are exempt (an absent source is expected there).
The frontend (`static/pages/flow-builder.js`) renders a clickable link
only when `oracle_source_url` is non-null — it never independently
re-derives trust, it just obeys the API's signal.

**Project overlays** (`otm_scenario_library_project_overlays`) — `PUT` is FULL
REPLACEMENT, never merge: a field blank or omitted from the request is
REMOVED from storage. Validated through
`core.otm_scenario_library.validate_overlay_strict()`, the SINGLE canonical
implementation called by both `save_project_overlay()` (the service layer)
and `app.py`'s `OtmScenarioLibraryOverlayUpdate` Pydantic model (the HTTP layer) —
allowlisted fields only, plain strings only, trimmed, 200 chars/value,
4000 UTF-8 *bytes* total (`len(value.encode('utf-8'))`, not character
count), 3-letter currency codes, and credential/token-shaped values
rejected. `auth_profile` is documented as a reference identifier only,
never a credential.

**Project journey drafts + revision control**
(`otm_scenario_library_project_journey_drafts`) — add/remove/replace/reorder/reset
over the frozen global journey; the global rows are never written.
`revision` starts at 0 ONLY when no draft row has ever existed for a
project (reads synthesize the frozen baseline on the fly) and every
mutation requires the caller's last-read `expected_revision`. Each
mutation is one atomic SQL statement — a conditional `INSERT` (revision
0→1) or `UPDATE ... WHERE revision=?` (every later revision, `reset`
included) — SQLite's serialized-writer model makes this a true
compare-and-swap: two concurrent calls with the same `expected_revision`
can never both succeed, and the loser gets `DraftRevisionConflictError`
(mapped to HTTP 409), never a silently discarded change. Step identity
needs no generated ids: a `SCENARIO` step's key is its own `canonical_id`
(duplicates rejected), the sole `DEMO_ORCHESTRATION_ONLY` step's key is
the constant `LINK_STEP_KEY`.

**`reset` is a revision-INCREMENTING mutation, never a return to
revision 0.** An earlier version deleted the draft row on reset, which
made revision non-monotonic and opened an ABA hazard (a stale client's
`expected_revision=0` could spuriously "match" a genuinely different
post-reset state). `reset_project_journey_draft()` now performs the same
CAS `UPDATE ... WHERE revision=?` as every other mutation: it sets
`steps_json` back to the frozen baseline and the persisted `is_customized`
column to `0`, but still increments `revision` — including when called
again on an already-baseline draft, since it is still a real, applied
mutation, not a pure read. Once a draft row exists for a project, its
revision never returns to 0. `is_customized` is an explicit persisted
column (not inferred from row existence) for exactly this reason — a
just-reset row still exists, just no longer holds customized content.

**Authorization policy** — every project-scoped route (overlay AND
journey draft) follows the same two rules as every other project-scoped
route in this codebase: reads use `get_project_for_user` (org-visibility —
`org_admin` sees any same-org project, `super_admin` sees everything),
writes use `get_project` (owner-only). `ORG_ADMIN_CAN_EDIT_PROJECT_OVERLAY
= False` states this explicitly — an org_admin can view a colleague's
overlay/draft but never edit it.

**Registration and rollback.** `register_scenario_library()` is idempotent
(same content re-registers as a no-op) and concurrency-safe (`BEGIN
IMMEDIATE` + `PRAGMA busy_timeout`, plus a partial `UNIQUE INDEX
idx_oslc_key_active ON otm_scenario_library_collections(collection_key) WHERE
status='REGISTERED'` as a database-enforced backstop — at most one
REGISTERED generation per key, ever). `rollback_scenario_library()` is
admin-only, requires the EXACT `(collection_key, content_hash)` pair and
an explicit `confirm=True`, deletes dependent scenario/step/overlay/draft
rows explicitly (SQLite's declared `ON DELETE CASCADE` is not relied on —
`PRAGMA foreign_keys=ON` is not reliably set on every connection in this
codebase), soft-marks the collection `ROLLED_BACK` (never hard-deleted, so
it stays a permanent audit record and the key becomes free for a fresh
registration), is idempotent, and never touches a different collection.
An environment with the ORIGINAL Packet 1C draft's table-level
`UNIQUE(collection_key, content_hash)` constraint gets it removed via
`core/database.py::_migrate_otm_scenario_library_collections_schema()` — a
rebuild-and-swap (SQLite has no `DROP CONSTRAINT`) that preserves every
row's `id` and status. It is foreign-key-safe: `PRAGMA foreign_keys` is
captured and toggled off only around an explicit transaction wrapping the
drop/rename (an earlier version, run with FK enforcement on, let
`DROP TABLE`'s implicit CASCADE silently wipe every dependent table's
rows — a real, observed data-loss defect, see ADR-080's 2026-08-23
amendment), and the pragma is restored via `try/finally` regardless of
outcome. Post-swap verification is real: exact row counts for the parent
AND all four dependent tables, confirmation every dependent
`collection_id` still resolves to a preserved parent id, and
`PRAGMA foreign_key_check` — any mismatch or violation raises
`RuntimeError` and rolls back to the pre-migration schema exactly, rather
than silently leaving a bad or partially-migrated one in place.

**Non-executability invariant.** `is_scenario_executable()` always
returns `False`, regardless of `automation_design_classification` — that
field describes design-time candidacy for a future packet, never a
present capability. No execute/run route exists anywhere for this
collection, and the frontend never renders a Run/Automate control for it.

**API route families** (`app.py`): `POST /api/admin/otm-scenario-library/register`,
`GET /api/admin/otm-scenario-library/inspect-dependents`, `POST
/api/admin/otm-scenario-library/rollback` (admin-only, `MANAGE_INGESTION`); `GET
/api/copilot/projects/{id}/otm-scenario-library` (the full collection + this
project's overlay + journey draft); `GET`/`PUT
/api/copilot/projects/{id}/otm-scenario-library/overlay`; `GET`/`POST`/`PATCH`/
`DELETE`/`PUT /api/copilot/projects/{id}/otm-scenario-library/journey-draft/*` (every
mutation route requires `expected_revision` in its request and maps a
`DraftRevisionConflictError` to HTTP 409).

---

## Wave 3 Packet 1D — OTM Scenario Library to Draft Flow (added 2026-08-26, ADR-082)

Bridges the governed 28-scenario OTM Scenario Library above to the
existing Scenario-to-Flow pipeline (Packet 3.11) — no new retrieval
engine, composer, flow engine, Knowledge Graph path, or execution
adapter. New route: `POST /api/copilot/projects/{id}/flow-versions/{version_id}/generate-from-otm-scenario`
(body `{canonical_id}`, not free text).

**Readiness gate** (`core/otm_scenario_library.py::classify_scenario_readiness()`)
— the sole allow/block/warn decision, checked by the route BEFORE any
retrieval/generation work runs: hard-blocks `BLOCKED_NEEDS_EVIDENCE`/
`NOT_A_CANDIDATE`/a blocked functional-review status/missing
title-trigger-outcome (409, with the scenario's own governed
`blocking_reason`); allows `ENVIRONMENT_MAPPING_REQUIRED`/`SPLIT_SCOPE`
through with an explicit warning appended to the response.
`build_scenario_query_text()` composes ONLY already-governed scenario
fields into free text for the existing `generate_flow_from_scenario()` —
never Oracle source URLs, which stay provenance metadata.

**Durable lineage** (`core/flow_scenario_lineage.py`, new
`automation_flow_version_lineage` table, `UNIQUE(version_id)`) — every
generated draft's collection/scenario/classification/coverage/warnings
are persisted, not just returned in the API response (which would vanish
on reload). `persist_generated_version()` is the production path: writes
the generated steps AND the lineage row in ONE transaction (one
connection, one commit) via `core/database.py::update_draft_steps_with_lineage`
— a lineage-insert failure rolls the steps write back too, so an
OTM-derived version can never exist with steps but no lineage.
Regenerating against an already-lineaged version is rejected outright
(`LineageAlreadyExistsError`, 409) rather than silently replacing steps —
narrowly translated only when a lineage row is confirmed to already exist
post-rollback, so an unrelated integrity failure surfaces as a real error
instead of a misleading 409. Cloning (`create_new_draft_from`) similarly
writes the new version and its copied lineage atomically via
`core/database.py::insert_flow_version_with_lineage_copy()` — lineage
preservation lives in that service function itself, not only in the
`new-draft` HTTP route, so any direct caller gets it too.
`record_lineage()`/`copy_lineage_if_exists()` remain as standalone,
non-atomic single-purpose inserts for tests/manual use only.

**Readiness boundary** — `core/automation_flow_engine.py::submit_for_review`/
`activate_version` each call `flow_scenario_lineage.evaluate_readiness()`
and raise the new `LibraryReadinessNotMetError` (422 on submit, 409 on
activate) ONLY when a version carries lineage AND fails a check. A
manually-authored or KB-drafted version (no lineage row) is completely
unaffected — `evaluate_readiness()` returns `{"applicable": False}`
immediately for those. Fails closed on step content: a step's `steps`
list is always coerced to a list of dicts first (`_coerce_steps()` —
a non-list, or a non-object item, is never trusted, and never crashes);
a step missing or carrying wrong-typed `review_required`/
`needs_locator_resolution`/`source_type`/`confidence` is NEVER treated as
reviewed or locator-resolved regardless of what it literally says; and an
empty step list is never submission-ready even if the lineage row's
generation-time coverage says `unresolved=0` — that snapshot is never
used as proof current steps exist. Returns separate
`submit_blocking_reasons`/`activate_blocking_reasons` — a submit failure
never cites an activation-only requirement (locator gaps, object refs,
environment binding), and activation requires BOTH `ready_for_submit` AND
`ready_for_activate` (re-checked live, since a version can be edited
again after approval via `create_new_draft_from`). Activate additionally
requires zero locator-resolution gaps, valid object references (at least
one bound reference for any version with a browser-UI step —
`NON_LOCATOR_ACTION_TYPES` is the explicit, currently-empty allowlist for
a future non-UI/API step type), and an environment binding
(`{"profile_name": "..."}` on the version's existing but
previously-unused `environment_binding_json` field — this packet is the
first real reader of it) resolving to an `is_active`+approved
`environment_profiles` row. `is_scenario_executable()` and the original
library scenarios remain untouched — a derived flow only becomes
executable by independently clearing the existing lifecycle plus these
checks.

---

## Wave 3 Packet 1E — Impact Analysis Detail Page (added 2026-08-31, ADR-083)

A completed Release Impact Analysis job can now be reviewed as a durable,
read-only page in the portal — `static/pages/impact-detail.js`, reached via
"View Details" on a completed `impact_analysis` job in Job History or a
project's Analysis History tab — not just downloaded as Excel/Word/JSON.
Data source is the already-persisted analysis JSON
(`GET /download/{job_id}?format=json`) plus a new durable summary route,
`GET /api/jobs/{job_id}/summary` — no change to how `analyze_release_impact()`
computes or returns anything.

**Authorization** (`app.py::_authorize_job_artifact_read()`) — the one
shared rule both `GET /api/jobs/{job_id}/summary` and `GET /download/{job_id}`
use: the job's owner may always read it; if the job has a `project_id`, any
user who can view that project via `core.database.get_project_for_user()`
(same-org `org_admin`, or `super_admin`) may also read it, matching the
visibility a project's Analysis History listing already grants; a job with
no `project_id` stays owner-only with no admin bypass. `_assert_job_owner()`
is unchanged and still the sole check for every job-mutation route
(cancel/retry/approve/...) — this new rule is scoped to artifact reads only.

**Scope-provenance model** — `app.py::_compute_scope_provenance()` captures,
per request, which modules came from the user's typed `active_modules`
field vs. an uploaded config workbook, persisted under the analysis JSON's
`scope_provenance` key: `{user_selected_modules, user_selected_unverified_labels,
workbook_detected_modules, workbook_detected_unverified_labels}`. Every
candidate is routed through `core.knowledge_service.resolve_module()` (the
governed Oracle module/alias registry already used elsewhere) — only a
name the registry resolves becomes a "verified module"; anything else
shape-safe becomes an explicit "unverified label," never presented as a
confirmed Oracle module; anything path-shaped or credential/secret-shaped
is dropped outright. The existing `active_modules` string used for the
actual analysis, and `active_modules_source`/`_classify_impact_confidence`,
are unchanged. The frontend's six-state scope label
(`_iaDetailScopeState()` in `static/pages/impact-detail.js`) is derived
only from this field plus the pre-existing `client_context.active_modules_source`
— a KB-coverage proxy is never labeled "customer configuration," and a
pre-packet job with no `scope_provenance` recorded shows a "legacy, source
unknown" state rather than being mislabeled generic.

**Update (Wave 3 Packet 1F, ADR-084)** — a project's own
`copilot_projects.modules_scope` is now read as a third, independent
provenance source (`project_selected_modules`/`project_selected_unverified_labels`
— these exact names, never `project_derived_modules`). It is fetched from
the SAME already-authorized project record `/impact/analyze` and
`/enterprise/impact` already resolve via `get_project(project_id,
current_user["id"])` at request time — never a second, independent,
unscoped lookup by `project_id` alone. See the Packet 1F section below for
the full evidence model this feeds.

### Wave 3 Packet 1F — per-finding evidence classification (ADR-084)

Extends Packet 1E's *input*-scope discipline to *output*-finding
classification. Every finding in `impacted_modules`/`impacted_configurations`/
`impacted_integrations` gets a `finding["evidence"]` block, computed by
`core.impact_analyzer._classify_finding_evidence()`/`_apply_evidence_classification()`
in one pass after citation grounding completes — additive, alongside the
frozen, unchanged legacy `impact_confidence` field (still drives Excel/Word
exports; the two are never derived from each other).

**Four independent axes per finding**:
- `resolution_status` — `RESOLVED_MODULE` / `RESOLVED_PILLAR` / `UNRESOLVED`
  (how precisely the finding's own module text resolved against
  `core.knowledge_service.resolve_module()`, independent of customer scope).
- `match_strength` — `MODULE_SCOPE_MATCH` / `PILLAR_SCOPE_MATCH` / `NO_MATCH`
  (overlap against the three verified scope-provenance sources).
- `applicability_status` — `REVIEW_REQUIRED` / `POTENTIAL` (derived from the
  two axes above; a finding can never reach `REVIEW_REQUIRED` from
  `NO_MATCH` alone).
- `integration.status` — `NOT_REQUIRED` / `PLATFORM_CATALOG_MATCH` /
  `REQUIRED_NOT_CONFIRMED`.

**Structurally unreachable states** — `RESOLVED_CONFIG`, `DIRECT_CONFIG_MATCH`,
`CONFIRMED_IMPACT`, `NOT_APPLICABLE`, and `integration.CUSTOMER_CONFIRMED`
are all defined in the schema (Option B, forward compatibility) but no code
path in this packet ever produces them — each would require a governed
evidence input (exact configuration-match records, an affirmative
exclusion record, or a customer/project integration-confirmation record)
that does not exist anywhere in this codebase today. The "Confirmed
Customer Impact" and "Not Applicable" portal buckets are therefore expected
to render empty for every job this packet produces — an honest state, not
a bug.

**Three independent scope-provenance sources** feed `match_strength`:
`user_selected_modules` (typed into the form), `workbook_detected_modules`
(parsed from an uploaded config workbook), `project_selected_modules`
(the project's own `modules_scope`, read-only, added this packet). Only the
verified-module lists ever participate in a match — the parallel
`*_unverified_labels` lists can never produce a match or appear in
`decision_reason`/`customer_scope_evidence` (binding security rule, tested
explicitly).

**`RegressionPredictor` security boundary — updated by Wave 3 Packet 1G
(ADR-085)**. `RegressionPredictor`'s KG traversal is no longer unscoped —
see the "Wave 3 Packet 1G" section below. `core.impact_analyzer` now calls
`core.regression_predictor.RegressionPredictor` exactly once per job (never
once per finding), but only when the job carries a real `project_id`:
`_apply_evidence_classification(..., project_id=...)` calls
`RegressionPredictor().predict(..., project_id=str(project_id))` once and
indexes the result by lowercased module name into
`regression_candidates_by_module`; `_linked_regression_tests_for_finding()`
is then a pure O(1) dict lookup per finding, not a new KG call.
`finding["evidence"]["linked_regression_tests"]` carries real
`tc_entity_id`/`tc_id`/`tc_name`/`risk_score`/`reason`/`source` candidates
for a project-scoped job whose module resolved to at least one candidate;
it stays exactly the frozen Packet 1F stub
(`{"available": false, "reason": "PROJECT_SCOPING_REQUIRED"}`) only when the
job has no `project_id` at all — the same condition that already leaves
`project_selected_modules` empty in `scope_provenance` — or when the
`RegressionPredictor` call itself raises (caught and logged, never
propagated to fail the whole analysis). This is safe to expose in the
downloadable job JSON now specifically because `RegressionPredictor`'s KG
traversal is structurally, not just UI-, scoped to the job's own
`project_id`.

**Platform-catalog-is-not-customer-confirmation rule** — `integration.status`
checks `core.integration_status.get_integration_status_dashboard()`'s
platform-wide (not per-project) catalog, `grounded=true` rows only.
`PLATFORM_CATALOG_MATCH` requires BOTH a canonical module match AND a
conservative exact normalized integration-name match
(`_normalize_integration_name()` — case-folding and whitespace collapsing
only, never fuzzy/semantic) against that same catalog row — a module-only
match was an Oracle-SME-confirmed overclaim (the same module can carry many
catalog touchpoints; matching on module alone would mark an unrelated
integration for that module as if the specific one were documented). A
`impacted_modules` finding's free-text `integration_impact` flag can never
establish that exact touchpoint identity, so it always resolves to
`REQUIRED_NOT_CONFIRMED`, never `PLATFORM_CATALOG_MATCH`. Even when matched,
`PLATFORM_CATALOG_MATCH` proves the touchpoint is real and documented at
platform level — never that the customer implemented it or that it's
currently healthy.

## Wave 3 Packet 1G — project-scoped regression prediction + regression-suite path (added 2026-09-02, ADR-085)

Closes a real, previously-exploitable tenant-isolation gap:
`RegressionPredictor.predict()` traversed the Knowledge Graph without ever
threading `project_id` through, and `graph.py::traverse()` had no
`project_id` parameter at all. Also adds the human-reviewed path from a
completed Release Impact Analysis job to a real, executable
`automation_suite`. Committed at `8004151`.

**SQL-level project isolation — entities and edges, not a post-hoc filter.**
`core/knowledge_graph/graph.py::traverse()`/`_get_neighbors()` now accept
`project_id` and apply it as a SQL join predicate on **every hop** (never a
filter applied after the fact to already-fetched rows), plus a fail-closed
check that the start entity itself belongs to `{project_id, GOVERNED_GLOBAL}`
before traversing at all — a foreign start entity returns `[]` immediately.
`kg_entities` gained an `entity_scope` column (`PROJECT` / `GOVERNED_GLOBAL`
/ `UNCLASSIFIED`), computed by `add_entity()` from `project_id` plus an
explicit `governed_global` opt-in flag — a blank `project_id` alone is
**never** enough to make an entity globally visible; a producer must pass
`governed_global=True` (as `seed_from_kb_entry()`'s MODULE/RELEASE entities
and the OTM Scenario Library's Transportation Management module now do).
`kg_edges` gained matching `edge_scope`/`edge_project_id` columns, populated
by `add_edge()` itself from its two endpoints' *current* scope — an edge is
`GOVERNED_GLOBAL` only when **both** endpoints are explicitly governed
global; a genuinely cross-project edge is refused outright (`KGWriteError`);
every pre-existing/`UNCLASSIFIED` edge is excluded entirely from
project-scoped traversal, fail-closed, never treated as governed-global.
`project_id=""` (the default) preserves prior unscoped behavior byte-for-byte
for every caller that hasn't opted in — see
`docs/architecture/knowledge-graph.md`'s "Global vs. project-scoped
entities" section for the full mechanism.

**Required `project_id` contract for regression prediction.**
`core/regression_predictor.py::RegressionPredictor.predict()` takes a
required (no-default) `project_id` and threads it into every
`core.knowledge_graph.graph.KnowledgeGraph` call — a caller that forgets to
pass one now fails at the call site (`TypeError`), never silently reads
unscoped. A falsy `project_id` at runtime still fails closed to an empty
report (never raises), matching this codebase's "validation never crashes"
convention. Response fields were renamed for clarity: `at_risk` →
`candidate_tests`, `safe` → `lower_priority`, `coverage_score` →
`module_match_coverage`; every candidate now carries an immutable
`tc_entity_id` (the KG entity id — never `tc_id`/`tc_name`, which are free
text and unsafe as a suite-membership identity). `core/impact_analyzer.py`
now calls this exactly once per job when `project_id` is available — see the
updated "No-`RegressionPredictor` security boundary" note above.

**Authorized regression-suite preview; owner-only approval.**
`POST /api/copilot/projects/{id}/impact-jobs/{job_id}/regression-suite/preview`
(`core/regression_suite_lineage.py::build_preview()`, persists nothing) uses
org-visibility authorization (`core.database.get_project_for_user`'s rule —
same-org `org_admin`, or `super_admin`, or the owner), while
`POST .../regression-suite/approve` stays strictly owner-scoped
(`core.database.get_project`). The preview response additionally carries a
server-derived `can_approve`/`approval_restriction_reason` pair, computed by
the exact same owner-scoped policy the approval route enforces
(`app.py::_regression_suite_can_approve()`) — the frontend's Create
Regression Suite button is gated on this field, not on role alone, closing a
gap where an org-visible non-owner saw an enabled button that 404'd on
click. This is presentation guidance only: the approve route re-derives and
enforces ownership itself regardless of what the frontend sends, and a
forged/extra field in the approve request body is rejected outright
(`RegressionSuiteApprove`'s `extra="forbid"`).

**Immutable suite lineage, preview/approval hashes, stale-preview
protection.** `create_regression_suite_with_lineage()`
(`core/database.py`) is one atomic `BEGIN IMMEDIATE` transaction that
inserts the `automation_suite`, its members, and a new
`impact_regression_suite_lineage` row together — a failure at any point
rolls back all three, never a partial suite. The lineage table is
append-only by DB trigger (`trg_irsl_no_update`/`trg_irsl_no_delete`), so
this holds even against a caller that bypasses the ORM-level function
entirely. `approve_regression_suite()` checks for an existing lineage row
FIRST: an exact retry (same `preview_hash` **and** the same
`approval_context_hash` — name + description + selected ids, so a changed
name/description on an otherwise-identical selection correctly 409s instead
of being silently discarded) returns the original suite (HTTP 200, not 201)
without rebuilding anything; a preview that has genuinely changed since it
was shown raises `StalePreviewMismatchError` (HTTP 409, "refresh and review
again"); a different selection already approved for the same job raises
`RegressionSuiteAlreadyExistsError` (HTTP 409, pointing at what exists). A
definition that was superseded between preview and commit (re-approved with
a new id/version for the same `tc_entity_id`) is caught by an inner,
same-transaction re-resolution against the exact `{id, version}` snapshot
the reviewer actually reviewed, not merely "whichever definition is ACTIVE
right now" — raises `StalePreviewError`, rolling back the whole transaction.

**Environment-approved execution-evidence classification.**
`core/database.py::_derive_execution_evidence()` computes a suite's evidence
state from `execution_runs`/`execution_steps`, never persisted as its own
column. `REAL_EXECUTION_EVIDENCE` requires, for every contributing run: the
real adapter (`playwright_fusion_v1`), a terminal `overall_status='PASSED'`,
a non-blank `trace_path`, a verified per-step `screenshot_path`, an
independently hash-verified `evidence_metadata` row via
`core.evidence_service.verify_evidence()` (artifact exists on disk, hash
matches — checked now, not merely at write time), **and** resolution (via
`get_environment_profile_by_name`) to an `environment_profiles` row that is
active, explicitly approved (`approval_owner_id` set — distinct from merely
`is_active`), unexpired, and whose `allowed_adapter` matches. Any one of
these missing falls back to `REAL_EXECUTION_ATTEMPT` — "a recorded evidence
reference whose artifact verification is not established" — never silently
upgraded. A still-`RUNNING` or completed-but-`FAILED`/`ERROR`/`ABORTED` real
run is its own distinct `REAL_EXECUTION_FAILURE` state, never blended into
either "evidence" or a bare "attempt." An unrecognized/missing state renders
a visible "Unknown — not evidence" badge in the UI, never an empty one.

**Current limitations (documented in ADR-085; not resolved by this
packet):**
- `graph.py::find_entities()` still does **not** enforce project isolation
  itself — the `project_id` filter is opt-in per caller. Only `traverse()`
  gained the structural, non-opt-out fix. A caller of `find_entities` that
  omits `project_id` still gets an unscoped read, same as before this
  packet.
- No type-level guard distinguishes "this `EntityType` is allowed to be
  global" from "this one must always carry a real `project_id`" — that
  distinction lives only in producer discipline (a producer that
  accidentally writes a project-scoped entity type with a blank
  `project_id` and no `governed_global=True` makes it `UNCLASSIFIED`, not
  silently global, but still wrong data).
- `impact_regression_suite_lineage` carries no cross-domain DB-level foreign
  key to `job_history` (JOBS domain) or `copilot_projects`/`users` (IDENTITY
  domain, PostgreSQL) — this codebase's staged multi-backend migration does
  not provide a same-database guarantee across domains. Those ids are
  snapshot columns, validated in application code at write time
  (`core.database._validate_regression_suite_write_context()`) instead of by
  FK.
- `executable_test_definitions`, `automation_suites`, and
  `impact_regression_suite_lineage` are AUTOMATION domain, but AUTOMATION's
  schema is still created via the SYSTEM-domain bootstrap connection in
  `init_db()`, not its own domain-scoped bootstrap — this depends on
  AUTOMATION and SYSTEM sharing the same physical SQLite database file, and
  must be separated before AUTOMATION could ever move to a different
  backend than SYSTEM.
- `execution_evidence` is deliberately **not** wired into
  `core/readiness_engine.py` this packet — that engine doesn't read
  `execution_runs` at all today, and adding the integration without
  carrying this same mock/real/environment-approved distinction into the
  readiness score would be a new overclaiming risk.
- Regression-suite **execution** is unchanged and separate: creating a
  suite via the approve route never runs it — running remains the existing
  `POST .../automation-suites/{suite_id}/run` action, requiring an explicit
  human step.

**Known dev-only residue: one orphaned `TEMP-PACKET1G-QA` lineage row.**
The third follow-up review round's browser-acceptance walkthrough (see
`docs/DECISIONS.md` ADR-085) seeded temporary data on the real dev
`data/portal.db`/PostgreSQL IDENTITY database to drive the actual UI
end-to-end, then cleaned it up. Every row was deleted except one
`impact_regression_suite_lineage` row: `impact_job_id
1a5349db-50f8-434d-ba38-fedf2ee59c39`, `project_id 673`,
`automation_suite_id 9` — all three referring to a project, job, and suite
that no longer exist (the project, its users, and the suite were all
deleted as part of cleanup). This row **cannot be deleted through supported
behavior**: `impact_regression_suite_lineage` carries a DB-level
`trg_irsl_no_delete` trigger by design (the same append-only guarantee this
packet's stale-preview/idempotency protection depends on everywhere else),
and the correct response to that is to leave it, not to disable or bypass
the trigger. The row is inert — the table carries no cross-domain foreign
key to the now-deleted `project_id`/`job_id` (see "Current limitations"
above), so nothing can ever join back to it, and its ids can never be
reissued to a real project/job/suite. It must **never** be treated as
customer or product evidence, and must never be used as a template for
production data — it exists solely as residue of this packet's own
acceptance testing.
