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
│   ├── impact_analyzer.py          ★ Release impact analysis (main workhorse)
│   ├── test_generator.py           ★ AI test-case generation
│   ├── video_analyzer.py           ★ Video-to-test-case extraction
│   ├── knowledge_base.py           ★ KB CRUD (file-based JSON + SQLite metadata)
│   ├── cost_tracker.py             # P0: token + daily cost + RPM tracking singleton
│   ├── debate_engine.py            # P1: multi-model debate (parallel gen → critique → synthesis)
│   ├── document_parser.py          # PDF/Word/text extraction
│   ├── database.py                 # SQLAlchemy models + session factory
│   ├── auth.py                     # JWT helpers
│   ├── settings.py                 # Pydantic settings (reads .env) — all feature flags here
│   ├── logging_config.py           # Structured JSON logging
│   ├── enterprise_provider.py      # OCI GenAI / multi-provider cascade
│   ├── project_config.py           # Per-project config persistence
│   ├── estimation_engine.py        # Effort estimation from requirements
│   ├── jira_exporter.py            # Jira ticket creation
│   │
│   ├── output_builder.py           # Test-case → Excel/Word/JSON
│   ├── impact_output_builder.py    # Impact → Excel/Word/JSON
│   ├── video_output_builder.py     # Video → Excel/JSON
│   ├── config_output_builder.py    # Config workbook → Excel/Word
│   ├── estimation_output_builder.py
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
│       │   └── role_prompts.py
│       └── ingestion/
│           ├── oracle_doc_scraper.py
│           ├── youtube_ingester.py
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
│   └── config_workbook_reviewer.py # AI review of config workbooks
│
├── validation/                     # P0: AI Output Validation layer
│   ├── __init__.py
│   ├── validator.py                # Schema + confidence gate (threshold 0.7)
│   └── hallucination_detector.py   # Rule-based hallucination signals (zero LLM)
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
├── scripts/                        # CLI utilities
│   ├── add_kb_metadata.py          # P1 migration: patches all KB JSON with new fields
│   └── run_benchmark.py            # P2 CLI: runs evaluation framework
│
├── data/                           # Static reference data + database
│   ├── oracle_modules.json         # 51 canonical modules (moved from config/ — do not move again)
│   ├── oracle_taxonomy.json        # L1/L2/L3 process taxonomy
│   ├── portal.db                   # SQLite DB (runtime — gitignored)
│   └── .fernet_key                 # Encryption key (runtime — gitignored, NEVER commit)
│
├── knowledge_base/                 # Generated KB entries (committed — persists training)
│   ├── impact_analysis/            # 31 JSON entries
│   ├── test_generation/            # 54 JSON entries
│   └── video_analysis/             # 2 JSON entries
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

**Currently active (develop branch):** Flags 1–8 all ON.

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

## API Routes

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/auth/register` | Register user |
| `POST` | `/api/auth/login` | Login → JWT |
| `POST` | `/api/jobs/test-generation` | Start test generation |
| `POST` | `/api/jobs/impact-analysis` | Start impact analysis |
| `POST` | `/api/jobs/video-analysis` | Start video analysis |
| `GET` | `/api/jobs/{job_id}` | Poll job status |
| `GET` | `/api/jobs/{job_id}/download/{format}` | Download output |
| `GET` | `/api/activity` | Current user's job history |
| `GET` | `/api/activity/all` | All users' jobs (agent use) |
| `POST` | `/api/knowledge-base` | Add KB entry |
| `GET` | `/api/knowledge-base` | Search KB |
| `POST` | `/api/copilot/query` | RAG copilot |
| `GET` | `/api/cost-stats` | Live cost + rate telemetry (auth required) |
| `POST` | `/api/v1/workflows/run` | Execute named workflow |
| `GET` | `/api/v1/workflows` | List available workflows |
| `GET` | `/api/copilot/projects/{id}/jobs` | Project-scoped analysis-job history (Analysis History tab) |
| `GET` | `/api/releases/{release}/whats-new` | Canonical per-release "What's New" catalog (opt-in/mandatory, AI highlights, effort/how-to/benefits) |
| `GET` | `/api/health` | Health check |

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
Upload PDF → POST /api/jobs/impact-analysis → BackgroundTask
  → document_parser.py → raw text
  → impact_analyzer.analyze_release_impact()
      ├── [ENABLE_DEBATE_MODE=false] single LLM call
      ├── [ENABLE_DEBATE_MODE=true]  debate_engine.get_debate_caller()
      │     Phase 1: Anthropic + Groq generate in parallel
      │     Phase 2: cross-critique (severity inflation, missing AI capabilities, module gaps)
      │     Phase 3: primary model synthesizes → final output + _debate_metadata
      ├── _detect_ai_capabilities()    ← KNOWN_AI_AGENTS_BY_RELEASE fallback
      ├── _validate_module_coverage()  ← 51-module canonical diff
      ├── _check_severity_calibration()
      ├── _build_opt_in_tracker()
      └── _build_redwood_impacts()
  → validate_impact_output()           ← P0 gate
  → impact_output_builder.py → Excel + Word + JSON
  → knowledge_base.save_impact_analysis() → validate_kb_entry() → write JSON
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
POST /api/copilot/query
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

- Use `Optional[X]` not `X | None` (union syntax requires 3.10+)
- Use `Union[X, Y]` not `X | Y` in type aliases
- Use `List[X]`, `Dict[K, V]` from `typing`
- `asyncio.to_thread()` available from 3.9 ✓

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
