# copilot-rag: supporting reference

Loaded on demand from SKILL.md.

## Key Files

| File | Role |
|---|---|
| `core/copilot/rag/query_engine.py` | Main orchestration — `answer_query()` |
| `core/copilot/rag/query_rewriter.py` | 3-variant expansion (ENABLE_QUERY_REWRITING) |
| `core/copilot/rag/hybrid_retriever.py` | BM25 + vector RRF fusion (ENABLE_HYBRID_RETRIEVAL) |
| `core/copilot/rag/reranker.py` | Cross-encoder reranking (ENABLE_RERANKING) |
| `core/copilot/rag/intent_classifier.py` | 5-class intent detection |
| `core/copilot/rag/role_prompts.py` | Role-specific system prompts |
| `core/copilot/vector_store.py` | ChromaDB wrapper — DO NOT change external interface |
| `core/copilot/embeddings.py` | Embedding model — sentence-transformers |
| `core/copilot/ingestion/scheduler.py` | APScheduler cron jobs |
| `core/copilot/ingestion/youtube_ingester.py` | YouTube → transcript → embed |
| `core/copilot/ingestion/oracle_doc_scraper.py` | Oracle docs HTML → embed |

---
