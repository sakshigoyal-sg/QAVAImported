# Embedding provider: configuration and migration (ADR-099)

LLM provider (chat) and embedding provider are independent. Chat uses `COPILOT_LLM_*` / the request; embeddings use `EMBEDDING_PROVIDER` (default local `all-MiniLM-L6-v2`, 384 dimensions). An `OPENAI_API_KEY` alone never changes embeddings.

**What is enforced (core/copilot/vector_store.py)**
- New collections record `embedding_model` and `embedding_dim` in their metadata. Existing collections have no record; their stored vector dimension is read instead (all four current collections: 384).
- `search` and `upsert_chunks` call `assert_embedding_compatible`: a different recorded model or a different dimension raises `EmbeddingMismatchError`. Search no longer returns "no chunks" for this case.
- The Copilot reports it as `grounding_status = "retrieval_failed"` with the retrieval-failed banner; it is never shown as grounded or as "no sources matched".

**Known limit.** When OpenAI embedding calls fail or the provider is disallowed, `embed_texts` still pads local 384-dim vectors to 1536 (existing behaviour). That passes the dimension check but is not semantically valid against OpenAI-indexed text; it only matters in a deployment that deliberately uses OpenAI embeddings. Replacing the padding with a hard failure is a separate change.

**Deployments that deliberately use OpenAI embeddings (1536)**
1. Set `EMBEDDING_PROVIDER=openai` (and the key) in that environment. Without it the server now embeds locally.
2. Their collections are 1536-dim; a 384-dim local process will fail with `EmbeddingMismatchError` rather than answer ungrounded. That is intended.
3. To change provider on a collection that holds data: do not mix. Create a new collection (or a new Chroma directory via `CHROMA_PERSIST_DIR`) and re-ingest with the new provider, then switch the collection names/directory. Re-indexing the live store is a maintenance-window task with a backup; it was not done here.
