# Embedding provider: configuration and migration (ADR-099)

LLM provider (chat) and embedding provider are independent. Chat uses `COPILOT_LLM_*` / the request; embeddings use `EMBEDDING_PROVIDER` (default local `all-MiniLM-L6-v2`, 384 dimensions). An `OPENAI_API_KEY` alone never changes embeddings.

**What is enforced (core/copilot/vector_store.py)**
- New collections record `embedding_model` and `embedding_dim` in their metadata. Existing collections have no record; their stored vector dimension is read instead (all four current collections: 384).
- `search` and `upsert_chunks` call `assert_embedding_compatible`: a different recorded model or a different dimension raises `EmbeddingMismatchError`. Search no longer returns "no chunks" for this case.
- The Copilot reports it as `grounding_status = "retrieval_failed"` with the retrieval-failed banner; it is never shown as grounded or as "no sources matched".

**Provider failure (updated, no padding).** With `EMBEDDING_PROVIDER=openai`, a failed call (after two bounded attempts), a disallowed provider (`ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT`) or a wrong-sized response raises `EmbeddingProviderError`. There is no local fallback and no zero-padding: vectors from different models are not comparable, and no separately maintained local collection exists to fall back to. Copilot reports `retrieval_failed`; indexing jobs fail visibly. In the default local mode a failed encode still yields an all-zero marker vector, which `vector_store` refuses to index or search with.

**Legacy collections.** The four existing collections have no recorded model. `collection_embedding_status` reports `identity_verified: false` with `basis: dimension_only_legacy_unverified_model`: the dimension (384) is checked; the model name is not asserted and no metadata is written to them. Only collections created after this change record `embedding_model` and `embedding_dim`, which are the configured values and, with no fallback, the actual producer.

**Deployments that deliberately use OpenAI embeddings (1536)**
1. Set `EMBEDDING_PROVIDER=openai` (and the key) in that environment. Without it the server now embeds locally.
2. Their collections are 1536-dim; a 384-dim local process will fail with `EmbeddingMismatchError` rather than answer ungrounded. That is intended.
3. To change provider on a collection that holds data: do not mix. Create a new collection (or a new Chroma directory via `CHROMA_PERSIST_DIR`) and re-ingest with the new provider, then switch the collection names/directory. Re-indexing the live store is a maintenance-window task with a backup; it was not done here.
