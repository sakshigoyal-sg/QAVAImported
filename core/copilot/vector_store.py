"""
Vector store abstraction for the Oracle Fusion Copilot.
Supports ChromaDB (local dev) and Pinecone (production) via USE_LOCAL_VECTOR_DB env flag.
Depends on: core/settings.py (for env vars), chromadb package.
"""
import hashlib
import logging
import os
import threading
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ── Collection names ──────────────────────────────────────────────────────────
COLLECTION_ORACLE    = "global_oracle_knowledge"   # YouTube + Oracle docs
COLLECTION_REDWOOD   = "global_oracle_redwood"     # Redwood-specific navigation
COLLECTION_CLIENT    = "client_{project_id}"       # Per-project client docs
COLLECTION_KG_TC     = "kg_test_cases"             # Semantic index of all KG test cases

# ── Config ────────────────────────────────────────────────────────────────────
USE_LOCAL    = os.environ.get("USE_LOCAL_VECTOR_DB", "true").lower() != "false"
CHROMA_DIR   = os.environ.get("CHROMA_PERSIST_DIR", str(Path(__file__).parent.parent.parent / "chroma_db"))

_chroma_client = None
_chroma_lock = threading.Lock()


def _get_chroma():
    global _chroma_client
    if _chroma_client is None:
        # Double-checked under a lock: get_context() runs retrievers on worker
        # threads, so two first calls could otherwise both construct a client.
        with _chroma_lock:
            if _chroma_client is None:
                import chromadb
                Path(CHROMA_DIR).mkdir(parents=True, exist_ok=True)
                _chroma_client = chromadb.PersistentClient(path=CHROMA_DIR)
                logger.info("ChromaDB initialised at %s", CHROMA_DIR)
    return _chroma_client


def _is_degenerate_vector(vec) -> bool:
    """True for an embedding that carries no information — empty, or all zeros.
    embeddings.embed_texts() returns zero vectors when the local model raises;
    a zero vector has undefined cosine similarity, so indexing one pollutes the
    collection with a chunk that can never be retrieved correctly, and
    searching with one returns arbitrary neighbours dressed up as matches."""
    try:
        return vec is None or len(vec) == 0 or not any(vec)
    except TypeError:
        return True


class EmbeddingMismatchError(RuntimeError):
    """The query/index vectors do not match what the collection stores (ADR-099).
    Raised instead of returning no chunks, so retrieval cannot look like "nothing matched"."""


def _current_embedding_identity() -> tuple:
    from core.copilot import embeddings as _emb
    model = _emb.OPENAI_MODEL if _emb._USE_OPENAI else _emb.LOCAL_MODEL_NAME
    return model, _emb.EMBEDDING_DIM


def _stored_dimension(col):
    """Dimension of the vectors already in the collection, None if empty or unreadable. Not cached: a stale answer after a re-index would be worse than one small read."""
    name = getattr(col, "name", None)
    try:
        got = col.get(limit=1, include=["embeddings"])
        embs = got.get("embeddings")
        if embs is not None and len(embs) > 0:
            return len(embs[0])
    except Exception as e:  # unreadable store: let the query itself surface the failure
        logger.warning("Could not read stored embedding dimension of %s: %s", name, e)
    return None


def assert_embedding_compatible(col, vector) -> None:
    """Raise EmbeddingMismatchError if `vector` cannot be searched in / written to `col`.
    Checks recorded model identity (collections created after ADR-099 carry it) and the stored dimension."""
    model, dim = _current_embedding_identity()
    meta = getattr(col, "metadata", None) or {}
    recorded = meta.get("embedding_model")
    if recorded and recorded != model:
        raise EmbeddingMismatchError(
            f"collection {getattr(col, 'name', '?')} was built with embedding model {recorded!r} but this process uses {model!r}; "
            "re-index into a new collection with the intended provider (ADR-099), do not mix")
    stored = _stored_dimension(col)
    if stored is not None and len(vector) != stored:
        raise EmbeddingMismatchError(
            f"collection {getattr(col, 'name', '?')} stores {stored}-dimension vectors but this process produces {len(vector)} "
            f"({model}); set EMBEDDING_PROVIDER to match the collection or re-index it (ADR-099)")


def collection_embedding_status(col) -> dict:
    """What is actually known about a collection's vectors. `identity_verified` is True only when the collection
    recorded the model that built it; legacy collections (created before ADR-099) have a readable dimension but no
    provenance, and none is invented for them."""
    meta = getattr(col, "metadata", None) or {}
    recorded = meta.get("embedding_model")
    return {"model": recorded or None, "stored_dimension": _stored_dimension(col),
            "identity_verified": bool(recorded),
            "basis": "recorded_model" if recorded else "dimension_only_legacy_unverified_model"}


def get_collection(name: str):
    """Get or create a ChromaDB collection. New collections record the embedding model and dimension."""
    client = _get_chroma()
    model, dim = _current_embedding_identity()
    return client.get_or_create_collection(
        name=name,
        metadata={"hnsw:space": "cosine", "embedding_model": model, "embedding_dim": dim}
    )


def url_hash(url: str) -> str:
    """Deterministic unique key for deduplication."""
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def upsert_chunks(collection_name: str, chunks: list[dict]) -> int:
    """
    Upsert chunks into vector store.
    Each chunk: {id, embedding, text, metadata}
    Returns number of chunks upserted.
    """
    if not chunks:
        return 0
    # Never index a degenerate (empty / all-zero) embedding — see
    # _is_degenerate_vector. Skipped chunks are logged, not silently counted.
    usable = [c for c in chunks if not _is_degenerate_vector(c.get("embedding"))]
    if len(usable) != len(chunks):
        logger.warning("upsert_chunks(%s): skipped %d/%d chunk(s) with a degenerate embedding "
                       "(embedding backend failed?)", collection_name, len(chunks) - len(usable), len(chunks))
    if not usable:
        return 0
    chunks = usable
    col = get_collection(collection_name)
    assert_embedding_compatible(col, chunks[0]["embedding"])
    ids        = [c["id"]        for c in chunks]
    embeddings = [c["embedding"] for c in chunks]
    documents  = [c["text"]      for c in chunks]
    metadatas  = [c["metadata"]  for c in chunks]
    col.upsert(ids=ids, embeddings=embeddings, documents=documents, metadatas=metadatas)
    return len(chunks)


def search(collection_name: str, query_embedding: list, n_results: int = 6,
           filters: Optional[dict] = None) -> list[dict]:
    """
    Semantic search. Returns list of {text, metadata, distance, id}.
    Filters: ChromaDB where clause e.g. {"module": "AP"} or {"ui_type": "redwood"}.
    """
    if _is_degenerate_vector(query_embedding):
        # A zero query vector (embedding failure) has no defined neighbours.
        logger.warning("Vector search in %s skipped: degenerate query embedding", collection_name)
        return []
    col = get_collection(collection_name)
    try:
        count = col.count()
        if count == 0:
            return []
        assert_embedding_compatible(col, query_embedding)
        n_results = min(n_results, count)
        kwargs = dict(
            query_embeddings=[query_embedding],
            n_results=n_results,
            include=["documents", "metadatas", "distances"]
        )
        if filters:
            kwargs["where"] = filters
        result = col.query(**kwargs)
        out = []
        for i, doc in enumerate(result["documents"][0]):
            out.append({
                "text":     doc,
                "metadata": result["metadatas"][0][i],
                "distance": result["distances"][0][i],
                "id":       result["ids"][0][i],
            })
        return out
    except EmbeddingMismatchError:
        raise  # never degrade to "no chunks": the caller reports a retrieval failure
    except Exception as e:
        logger.warning("Vector search error in %s: %s", collection_name, e)
        return []


def search_multi(query_embedding: list, n_results: int = 6,
                 module_filter: Optional[str] = None,
                 prefer_redwood: bool = True,
                 release_filter: Optional[str] = None) -> list[dict]:
    """
    Search both oracle and redwood collections, merge and rank results.
    Redwood results are boosted (lower distance penalty).

    Note: module_filter is NOT applied to COLLECTION_ORACLE because oracle_docs
    metadata uses full module names ("General Ledger") while the query engine
    detects abbreviated codes ("GL"). Semantic similarity handles relevance.

    release_filter: when set, restricts COLLECTION_ORACLE to chunks tagged
    with this exact oracle_release (release_ingester.py/oracle_readiness_ingester.py
    both tag chunks this way). Opt-in only — omitting it preserves today's
    behavior (release-agnostic semantic search) for every existing caller.
    A chunk with no oracle_release metadata at all (e.g. product-doc guides)
    is excluded when this filter is set, trading breadth for release precision
    — only pass this when the caller genuinely needs release-scoped results.
    """
    results = []

    # Always search Redwood collection — these get priority boost
    redwood = search(COLLECTION_REDWOOD, query_embedding, n_results=4)
    for r in redwood:
        r["_boosted"] = True
        r["_source_collection"] = "redwood"
        r["distance"] *= 0.7  # boost: 30% closer
    results.extend(redwood)

    # General oracle knowledge — no module filter; semantic similarity handles
    # relevance. release_filter is the one exception, applied as a real
    # ChromaDB where-clause when the caller opts in.
    oracle_filters = {"oracle_release": release_filter} if release_filter else None
    oracle = search(COLLECTION_ORACLE, query_embedding, n_results=n_results, filters=oracle_filters)
    for r in oracle:
        r["_boosted"] = False
        r["_source_collection"] = "oracle"
    results.extend(oracle)

    # Sort by adjusted distance (lower = better)
    results.sort(key=lambda x: x["distance"])
    return results[:n_results]


def delete_source_chunks(url_hash_val: str) -> None:
    """Remove all chunks for a given source URL hash (for re-ingestion)."""
    for col_name in [COLLECTION_ORACLE, COLLECTION_REDWOOD]:
        try:
            col = get_collection(col_name)
            col.delete(where={"url_hash": url_hash_val})
        except Exception as e:
            logger.warning("Could not delete chunks from %s: %s", col_name, e)


def get_collection_stats() -> dict:
    """Return chunk counts per collection."""
    stats = {}
    for name in [COLLECTION_ORACLE, COLLECTION_REDWOOD]:
        try:
            stats[name] = get_collection(name).count()
        except Exception:
            stats[name] = 0
    return stats
