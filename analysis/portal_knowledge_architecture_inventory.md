# Portal knowledge architecture inventory

Inspected by reading the actual implementation, not inferring from filenames or docstrings. File:line references throughout are to `/Users/shailesh.goyal/my-project/oracle_test_framework` unless otherwise noted. Source: this session's own codebase inspection (two dedicated passes), cross-checked against `docs/architecture/knowledge-graph.md` and `docs/architecture/data-flows.md` where those already exist.

## 1. `core/knowledge_graph/` — the knowledge graph

**Storage:** SQLite, same file as the rest of the app (`data/portal.db`), two tables (`kg_entities`, `kg_edges`), accessed via a plain sync `sqlite3` connection (`graph.py:54-77`). Not in-memory, not JSON, not a separate graph database. ChromaDB is explicitly a *different* layer: "ChromaDB remains the semantic search layer — the graph adds structural traversal on top" (`graph.py:4-6`).

**Entity types** (`entity_types.py:4-16`, 11): `MODULE, PROCESS, TEST_CASE, REQUIREMENT, RELEASE, CHANGE, AI_AGENT, INTEGRATION, KB_ENTRY, E2E_SCENARIO, EXECUTION_RUN`.

**Relation types** (`relations.py:4-17`, 13): `BELONGS_TO, TESTS, AFFECTED_BY, REQUIRES, TRIGGERS, DEPRECATED_BY, REPLACED_BY, PART_OF, INTRODUCED_IN, USES, TRAINED_FROM, PRECEDES, EXECUTED`.

**Scope model:** a tri-state `entity_scope` computed at write time (`graph.py:92-178`): `project_id` set → `PROJECT`; blank + `governed_global=True` → `GOVERNED_GLOBAL` (reserved for platform-wide entities such as `MODULE`/`RELEASE`); blank + `governed_global=False` (default) → `UNCLASSIFIED`, fail-closed. Edge scope is derived from both endpoints, never caller-supplied. **This is explicitly a project-scoped runtime graph with an escape hatch for genuinely global reference entities — not a static, cross-release Oracle-domain catalogue.** That distinction, reached independently in the earlier 26D audit, is confirmed here at the code level.

**Ingestion is funneled through one entry point:** `submit_observations()` (`ingestion.py:102-177`). Producers under `producers/` (`test_generation.py`, `video_discovery.py`, `e2e_scenario.py`, `execution_feedback.py`, `execution_run.py`, `execution_webhook.py`) each build an `ObservationBatch` and hand it off; they perform no direct `add_entity`/`add_edge` calls themselves (that direct-write pattern was closed out as a known exception in ADR-053/058). Identity resolution is **exact/near-exact normalized-name matching**, not embeddings (`identity.py:9-11, 21-46`) — a deliberate standing decision.

**What triggers a write** (real call sites in `app.py`): test-generation job completion (`:1003-1007`, `:3388-3392`), video-analysis job completion (`:1223-1227`), automated execution-run completion (`:1364-1396`, both `execution_run` and `execution_feedback` producers fire together), manual execution record creation (`:5484-5531`), and inbound execution webhooks (`:11007-11051`, idempotent via `claim_webhook_event`).

**What reads it:** the process-map route (`:5366-5368` → `project_process_map.py`), Test Case Repository routes (`:6167, :6239` → `evidence_queries.find_test_cases_for_project`), `/api/knowledge-graph/*` dashboard routes (`:9058-9108`, `:9475-9476`), and — the one bridge into the four main portal features — `core/knowledge_service.py:473-480`'s `_query_knowledge_graph`, whose own comment states the graph "predates this facade and was never connected to it" until that function was added. Also consumed by `impact_analyzer.py`, `regression_predictor.py`, `evidence_engine.py`, `readiness_engine.py`, `release_cycle.py`, `oracle_intelligence/release_engine.py`.

**Query/aggregation split is real and enforced in code**, matching `docs/architecture/knowledge-graph.md`: `evidence_queries.py` is pure, deterministic SQL (14 functions, no LLM, no scoring) answering "which entities match condition X"; `evidence_engine.py` is the only place that decides what a gap *means* and rolls status up the test_case → requirement → process hierarchy.

## 2. `core/copilot/` — RAG / retrieval

**Embeddings** (`embeddings.py:1-17, 47-75`): local `sentence-transformers all-MiniLM-L6-v2` (384-dim) by default; OpenAI `text-embedding-3-small` (1536-dim) only if `OPENAI_API_KEY` is set, with a fallback-to-local-then-zero-pad path if that call fails twice.

**Chunking** (`embeddings.py:97-112`): naive fixed-size character-window chunking (≈2,700-char windows, ≈450-char overlap, token counts approximated as `chars/4.5`) — no sentence or semantic-boundary awareness.

**Per-chunk metadata** (`ingestion/release_ingester.py:608-625`): `url, url_hash, title, breadcrumb, module, oracle_release, content_type, source_type, chunk_index, ingested_at`.

**ChromaDB collections** (`vector_store.py:14-19`): `global_oracle_knowledge` (Oracle docs + release notes + YouTube), `global_oracle_redwood` (Redwood-specific, boosted 30% in `search_multi`), `client_{project_id}` (per-project), `kg_test_cases` (semantic index over KG test-case entities, built via `tc_semantic_index.py`, rebuildable through `POST /api/knowledge-graph/reindex`).

**Query engine** (`rag/query_engine.py::answer_query`, `:465-647`): calls `vector_store.search_multi` directly, merges in the project's own `client_{id}` collection, then one LLM call with retrieved chunks as context. **Confirmed by grep: query rewriting, hybrid BM25+vector retrieval, and reranking are never imported or called by this file.**

**The three advertised RAG-enhancement flags, verified by wiring, not just existence:**
- `ENABLE_QUERY_REWRITING` (`rag/query_rewriter.py`) — module exists, is never imported anywhere else in the codebase. **Dead.**
- `ENABLE_HYBRID_RETRIEVAL` (`rag/hybrid_retriever.py`) — imported, but only by `knowledge_service.py:449`'s `_semantic_retrieve`, which serves the four non-chat features (Test Case Generator, Impact Analyzer, Config Workbook Reviewer, FDD Generator). **Not used by Copilot chat itself.**
- `ENABLE_RERANKING` (`rag/reranker.py`) — never imported outside its own file. **Dead**, regardless of flag state.
- `knowledge_service.py`'s own docstring claims Copilot "keeps its own richer pipeline (reranking, query rewriting, intent classification)" (`:22-23`) — intent classification is real (`rag/intent_classifier.py`, used in `query_engine.py:493,509`); reranking and query rewriting are **not**, anywhere. This is a documentation/reality gap, flagged as a finding in `portal_knowledge_gaps.md`.

**Release ingestion** (`ingestion/release_ingester.py::ingest_release`, `:483-633`): BFS-crawls Oracle Cloud Readiness pages per release, extracts AI agents and structured features (one LLM call per page, not per module — a documented fix against truncation), chunks+embeds into `global_oracle_knowledge`, and separately writes flat KB JSON entries and `data/discovered_agents_{release}.json`.

## 3. Navigation Resolver (`core/nav_resolver.py`)

Gated by `ENABLE_NAV_RESOLVER`, resolvable per-module via `data/oracle_module_registry.json` (`test_generator.py:2588-2613`). **No structured navigation dataset exists** (no module → task → page → action table anywhere). Mechanism is retrieval-then-constrained-synthesis:
1. Query `knowledge_service.get_context(feature="nav_resolution", ...)` — the same ChromaDB+KG+taxonomy facade every feature uses; there is no dedicated nav store.
2. Zero qualifying chunks → a hardcoded `_UNVERIFIED_RESULT` is returned **without calling an LLM** (`:36-55`) — a deliberate no-evidence rule.
3. Chunks found → candidate nav-step sequences are extracted (`ui_type=="redwood"` chunks with a `navigation_path` field, or regex fallback), then exactly one LLM call is made, constrained to restate only what's traceable to the evidence block (`:214-292`).
4. Confidence is a **deterministic bucket on retrieval signal alone** (`_bucket_confidence`, `:95-105`): HIGH needs a Redwood-tagged chunk *and* cosine distance ≥0.75; MEDIUM ≥0.5; else LOW/UNVERIFIED. Not an LLM self-rating, and not similarity against a fixed known-good dataset (no such dataset exists — the "similarity" is just distance on whatever got retrieved).

## 4. Test Generator (`core/test_generator.py`)

Three knowledge sources feed test generation, and neither `core/knowledge_graph/` nor `data/oracle_taxonomy.json` is a **direct** dependency (confirmed: zero literal references to either in this file):
1. **Flat-file KB few-shot matching** (`knowledge_base.py::find_matches_for_requirements`, `:2899-2906`) — exact matches reused as-is, partial matches adapted by the LLM, gaps generated fresh. Keyword/structural scoring, not RAG.
2. **`knowledge_service.get_context(feature="test_generation", ...)`** (`:2970-2980`) — the facade that internally resolves taxonomy → ChromaDB (via hybrid_retriever) → static catalogs → KB few-shot, in that order. This is the *only* path by which the KG or taxonomy reach test generation, and only when the facade's internal KG query happens to fire.
3. **Navigation Resolver enrichment**, gated by `ENABLE_NAV_RESOLVER` (`:2773, :3356`), itself routed through the same facade.

The KG's relationship with test-gen is overwhelmingly one-directional today: test-gen writes to the KG via producers far more than it reads from it directly.

## 5. `data/oracle_taxonomy.json` and `data/entity_registry.json`

**`oracle_taxonomy.json`** (1,688 lines): a dict keyed by 14 Oracle end-to-end business flows (e.g. `"Order to Cash"`, `"Source to Pay"`), each `{code, standard, l1s: {<L1 process area>: {<L2 business process>: [<L3 activities>]}}}` — a 3-level nested taxonomy, no ids/edges. Not graph-shaped.

**`entity_registry.json`** (73 lines): `_meta` (provenance: sourced from `impact_analyzer.py`'s `ORACLE_CANONICAL_MODULES`, explicit "do not add from general knowledge" governance note), `modules` (45 modules → 8 pillars), `entity_types` (10 structural category names — `BusinessObject, Configuration, FSMTask, RESTAPI, SecurityRole, TestScenario, Release, RedwoodComponent, OrganizationalContext`, plus `BusinessProcess` — explicitly "structural categories, not instance data").

## 6. `data/release_features/` — 26D absence, confirmed precisely

Only `26B.json` and `26C.json` exist. `26C.json` (`{_meta, modules: {<ModuleName>: [<feature>]}}`, 51 features across 6 coarse modules) is a far thinner, differently-shaped dataset than `change_register.json` (see `portal_knowledge_asset_matrix.md` for the full field comparison — overlap is minimal; an adapter, not a direct read, would be needed to feed `change_register.json`'s shape into this pipeline).

**Important, newly-confirmed finding:** `data/feature_adoption/releases/26D.json` exists but is an explicit placeholder/watchlist — its own `_meta.source` states *"Oracle has not published 26D readiness content into this portal's catalogue... they are not Oracle features."* Every entry is `change_type: "watch"`. **26D readiness has not been ingested anywhere in the portal** — the only real, QC'd 26D structured data in existence is the external `change_register.json` audited in the prior phase, which lives outside this repo.

## 7. MCP / Oracle API / Agent Studio integration

Grepped case-insensitively for `agent_studio`, `oracle_api`, `mcp` across `core/`, `app.py`, and the repo (excluding worktrees/tests). **Zero real code hits.** The only match anywhere is a line of marketing-page copy (`static/marketing/oracle-ai-site/pages.py:318`, `<code>MCP server</code>`) — not a module, not a flag, not a client. **There is no MCP server, Oracle API client, or Agent Studio integration anywhere in this codebase, not even unwired.** A clean absence, not a partially-built one — important for calibrating §15's AI/agentic-knowledge design against what is real today.

## 8. `core/model_router/` and `core/prompt_store/`

**`model_router/`**: real, wired into `app.py`, `scenario_builder.py`, `agent/mesh/base_agent.py`. `policy.py` defines one static `RoutingPolicy` per `TaskType` (`TEST_GENERATION, IMPACT_ANALYSIS, FDD, VIDEO_ANALYSIS, EMBEDDING, EVALUATION, CHAT, ...`) with an ordered `preferred_providers` list, quality/cost/latency weights, and an optional per-call cost cap. Routing is by declared task type through a static weighted-preference table — not a dynamic learned router.

**`prompt_store/`**: single module, same three call sites as `model_router`, functioning as a versioned prompt-template lookup keyed by task/feature — live, not dead code.

## Summary posture for the assessment

The portal already has real, working structural pieces (a scoped KG with a disciplined producer/ingestion pattern, a working if unenhanced RAG pipeline, a deterministically-gated Navigation Resolver, static taxonomy/entity-registry files) — but they are **weakly joined**: the KG and taxonomy reach test generation only transitively through one facade call; two of three advertised RAG enhancements are dead code; there is no navigation path dataset at all; and 26D — the release this whole assessment phase is downstream of — has no real ingested content in the portal yet. This shapes every recommendation in `portal_knowledge_architecture_assessment.md`.
