---
name: copilot-rag
description: Use for the Copilot chat and RAG stack: sessions, ChromaDB collections, vector/hybrid retrieval, query rewriting, reranking, role-based answers, grounding, and the ingestion scheduler (core/copilot/).
---

# Skill: AI Copilot & RAG System

Use this skill when the user asks about the Copilot chat feature, RAG retrieval, ChromaDB, vector search, document ingestion into the copilot (not KB), query rewriting, reranking, hybrid retrieval, role-based responses, or the ingestion scheduler.

---

## Architecture

```
POST /api/copilot/chat  (session-based; create a session first via POST /api/copilot/sessions)
  → intent_classifier.classify()        ← navigation | configuration | concept | best_practice | troubleshooting
  → [ENABLE_QUERY_REWRITING] query_rewriter.rewrite()   ← 3 query variants for better recall
  → [ENABLE_HYBRID_RETRIEVAL] hybrid_retriever.retrieve()   ← vector + BM25 RRF fusion
  → [default] vector_store.query()      ← ChromaDB cosine similarity
  → [ENABLE_RERANKING] reranker.rerank()  ← cross-encoder score sort
  → role_prompts.get_system_prompt(role)  ← role-specific tone/depth
  → LLM answer + citations
```

---

## Feature Flags (all off by default)

| Flag | Effect |
|---|---|
| `ENABLE_QUERY_REWRITING` | Expands query to 3 variants → wider recall |
| `ENABLE_HYBRID_RETRIEVAL` | Adds BM25 keyword search fused via RRF with vector results |
| `ENABLE_RERANKING` | Cross-encoder (MiniLM) sorts retrieved chunks by relevance |
| `RERANKER_MODEL` | `cross-encoder/ms-marco-MiniLM-L-6-v2` (default) |

Enable all three in `.env` for best quality — adds ~1–2s latency.

---

## ChromaDB Collections

| Collection | Contents | Max Tokens |
|---|---|---|
| `global_oracle_knowledge` | YouTube transcripts + Oracle docs (general) | full |
| `global_oracle_redwood` | Redwood UI navigation guides | full |
| `client_{project_id}` | Per-project uploaded documents | role-limited |

**Storage location:** `chroma_db/` (local, gitignored). Set `CHROMA_PERSIST_DIR` to override.

---

## Roles & System Prompts

Role is passed in the API request. Affects tone and depth — see
`core/copilot/rag/role_prompts.py` for the actual prompt bodies. The 5 roles
(as of 2026-08) are: `finance_user`, `functional_consultant`,
`technical_consultant`, `project_manager`, `c_suite` — this is a different
taxonomy from an earlier `executive`/`consultant`/`developer`/`tester` set
that no longer exists; don't reference those old names.

---

## Ingestion — What Goes Into the Copilot

### Automated (scheduler — runs in background when server starts)

```
Full ingestion:    cron INGESTION_CRON_FULL (default: "0 2 * * 0" → Sunday 2am)
  YouTube:         yt-dlp search + youtube-transcript-api → embed → ChromaDB
  Oracle Docs:     oracle_doc_scraper → HTML parse → embed → ChromaDB

Incremental:       cron INGESTION_CRON_INCREMENTAL (default: "0 3 * * *" → daily 3am)
  YouTube:         only new videos (5 per query)
```

### Manual API

```bash
# Trigger full ingestion now
curl -X POST -H "Authorization: Bearer <token>" http://localhost:8000/api/copilot/admin/ingest/trigger

# Check ingestion status
curl -H "Authorization: Bearer <token>" http://localhost:8000/api/copilot/admin/ingest/status

# View ingestion logs
curl -H "Authorization: Bearer <token>" http://localhost:8000/api/copilot/admin/ingest/logs
```

---

## API — Querying the Copilot

```
POST /api/copilot/sessions        → create/resume a chat session (optional project_id)
POST /api/copilot/chat
{
  "session_id": "...",
  "message": "How do I create a 3-way match in Oracle Payables?",
  "role": "functional_consultant"   // optional — affects system prompt, see role_prompts.py
}
```

Response includes:
```json
{
  "answer": "...",
  "sources": [{"title": "...", "url": "...", "relevance": 0.87}],
  "suggestions": ["follow-up question 1", "follow-up question 2"],
  "intent": "configuration"
}
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Empty results | ChromaDB not populated | Trigger manual ingestion via admin API |
| Slow queries (>5s) | Reranker loading model first time | Normal — MiniLM downloads on first use |
| "Collection not found" | chroma_db/ missing | Run server once — it auto-creates on first query |
| Poor answer quality | Query rewriting/hybrid off | Set `ENABLE_QUERY_REWRITING=true`, `ENABLE_HYBRID_RETRIEVAL=true` |
| Wrong role tone | Role not passed in request | Check frontend sends `role` field |

---

## Adding New Documents to Copilot

Documents uploaded via `/api/kb/smart-ingest` go into `knowledge_base/training/` (training KB) — NOT ChromaDB. To ingest arbitrary text into the copilot's vector store:

```python
from core.copilot.embeddings import embed_texts
from core.copilot.vector_store import upsert_chunks, COLLECTION_ORACLE

chunks = [{"id": "doc_001", "embedding": embed_texts(["text"])[0], "text": "text", "metadata": {"source": "manual"}}]
upsert_chunks(COLLECTION_ORACLE, chunks)
```


## Supporting reference

File lists, verification, pitfalls and operational detail: [reference.md](reference.md).

## Embedding identity (ADR-099, 2026-12-02)
- Every stored collection is 384-dim local `all-MiniLM-L6-v2`. OpenAI embeddings (1536-dim) are used only with `EMBEDDING_PROVIDER=openai`; a chat key alone never changes the embedding model.
- `vector_store.get_collection` records `embedding_model` and `embedding_dim` on new collections. `assert_embedding_compatible` refuses to index or search when the recorded model or the stored dimension differs (`EmbeddingMismatchError`); `collection_embedding_status` reports legacy collections as `identity_verified: False` (dimension-only). Nothing is rewritten or rebuilt automatically; a provider change needs a separate compatible collection or a controlled re-index.
- Provider failure raises `EmbeddingProviderError` after two bounded attempts: no local fallback, no padding. The local path still emits a zero marker vector on encode failure, which the store refuses to index or search with.
- `query_engine` maps a mismatch to `grounding_status="retrieval_failed"` with the ungrounded banner. Guidance for OpenAI-embedding deployments: `docs/engineering/embedding-provider-migration.md`.
