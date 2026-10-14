# Portal target retrieval flow

Modified from the task template's generic example to match what `knowledge_service.py` already does, extended rather than replaced — per the assessment's "reuse the one facade" decision.

## Current flow (confirmed by code reading, `knowledge_service.py`)

```
Feature call (test_generation / impact_analysis / config_review / fdd / nav_resolution)
     ↓
knowledge_service.get_context(feature, module, query, release)
     ↓
1. Resolve against data/oracle_taxonomy.json + data/entity_registry.json (exact/structured)
     ↓
2. _query_knowledge_graph()  — the one bridge into core/knowledge_graph/
     ↓
3. _semantic_retrieve() → hybrid_retriever (BM25 + vector RRF) IF ENABLE_HYBRID_RETRIEVAL,
   else vector_store.search_multi() directly
     ↓
4. Static catalogs (data/*.json reference files)
     ↓
5. core/knowledge_base.py few-shot matching (test-gen specific)
     ↓
LLM call, grounded in whatever the above returned
```

Copilot chat (`core/copilot/rag/query_engine.py`) runs a **separate, narrower** path that does not go through `knowledge_service.py` at all: `vector_store.search_multi` → merge `client_{id}` collection → intent classification → one LLM call. Query rewriting and reranking are not actually in this path despite being documented as part of it (inventory §2).

## Target flow

```
User/feature query
     ↓
Intent Detection (existing: core/copilot/rag/intent_classifier.py — reuse for Copilot;
                   feature-call path already has implicit intent via which function is calling)
     ↓
Knowledge Domain Detection (new, thin: is this query about a specific feature_id/module
     → structured-first; about a navigation path → NavigationPath exact lookup first;
     about a business process → graph traversal first; otherwise → RAG)
     ↓
Exact / Structured Retrieval (new: release-feature table keyed by change_id/module;
     existing: oracle_taxonomy.json / entity_registry.json resolution — unchanged)
     ↓
Graph Traversal (existing: core/knowledge_graph/ evidence_queries.py + traverse(),
     extended with the new CHANGE-relationship producer from the assessment)
     ↓
Semantic Retrieval (existing: vector_store.search_multi, extended to also index
     release-note prose and durable-pattern descriptions — not the structured fields)
     ↓
Evidence Ranking (existing pattern in nav_resolver.py's confidence bucketing —
     generalize: rank by source tier (§5 of the assessment) before relevance score,
     never the reverse)
     ↓
Oracle Source Validation (existing no-evidence-rule pattern from nav_resolver.py,
     generalized: zero Tier 1/2 evidence → return explicit low-confidence/unverified
     result, do not let the LLM call proceed on Tier 5 knowledge alone)
     ↓
LLM Reasoning (existing call sites, unchanged — richer, tiered-and-ranked context)
     ↓
Confidence / Evidence Check (existing: classifier_confidence-style field already
     produced by test_generator.py et al. — standardize it as a required output
     field across all four features, not just some)
     ↓
Answer, with source tier and citation attached
```

## What's genuinely new vs. what's just reused

**New (thin additions):**
- Knowledge Domain Detection — a dispatch step before `knowledge_service.get_context`'s existing priority chain, routing obviously-structured queries (a feature id, a module name) straight to the structured table/graph instead of always falling through to vector retrieval.
- Evidence Ranking by source tier — currently implicit (whatever `search_multi` returns, in similarity order); make tier-then-relevance explicit.
- A standardized confidence/evidence-check output field across all four features (today it exists ad hoc, e.g. `classifier_confidence` in test-gen, the Navigation Resolver's own bucket — not uniform).

**Reused, not rebuilt:**
- `knowledge_service.py` as the single facade — this flow does not add a second fusion layer.
- `intent_classifier.py` — already real, already used by Copilot; extend its use to feature calls too rather than writing a second classifier.
- The no-evidence-rule / confidence-bucketing pattern from `nav_resolver.py` — generalized as the house style for every Tier-1/2-dependent feature, not reinvented per feature.
- `evidence_queries.py` + `graph.py::traverse()` — unchanged; the new producer (assessment §14) only adds data for them to traverse, not new traversal logic.

**Deliberately left as a known, stated gap:** query rewriting and reranking stay dead code unless a future phase decides Copilot chat specifically needs them (see `portal_knowledge_gaps.md` — flagged as Medium, not Critical, since the four main portal features don't route through Copilot's query engine at all).
