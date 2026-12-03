"""
Embedding generation for the Oracle Fusion Copilot.
Primary: local sentence-transformers (all-MiniLM-L6-v2, 384-dim, no API key needed).
OpenAI text-embedding-3-small only when EMBEDDING_PROVIDER=openai is set explicitly (and OPENAI_API_KEY is present). Having an OpenAI key for chat
completions is NOT enough: every stored collection is 384-dim local vectors (checked 2026-12-01), and a 1536-dim query against them returns nothing
(vector_store logs the dimension error and returns no chunks, so Copilot silently answers ungrounded). See ADR-099.
"""
import logging
import os
import threading
import time

logger = logging.getLogger(__name__)

# Use OpenAI if key available, otherwise local model
_USE_OPENAI       = (os.environ.get("EMBEDDING_PROVIDER", "").strip().lower() == "openai"
                     and bool(os.environ.get("OPENAI_API_KEY", "").strip()))
LOCAL_MODEL_NAME  = os.environ.get("LOCAL_EMBEDDING_MODEL", "all-MiniLM-L6-v2")
OPENAI_MODEL      = os.environ.get("EMBEDDING_MODEL", "text-embedding-3-small")
OPENAI_EMBEDDING_DIM = 1536   # text-embedding-3-small
EMBEDDING_DIM     = OPENAI_EMBEDDING_DIM if _USE_OPENAI else 384
_MAX_BATCH        = 64
_RETRY_ATTEMPTS   = 2
_RETRY_DELAY      = 1.0

_openai_client = None
_local_model   = None
_local_model_lock = threading.Lock()


def embeddings_available() -> bool:
    """Always true — local model is always available as fallback."""
    return True


def _get_local_model():
    global _local_model
    if _local_model is None:
        # Serialised: knowledge_service runs several retrievers on worker
        # threads, and two simultaneous first calls each loaded their own ~90 MB
        # copy of the model (and raced on the global).
        with _local_model_lock:
            if _local_model is None:
                from sentence_transformers import SentenceTransformer
                _local_model = SentenceTransformer(LOCAL_MODEL_NAME)
                logger.info("Loaded local embedding model: %s (dim=%d)", LOCAL_MODEL_NAME, _local_model.get_sentence_embedding_dimension())
    return _local_model


def _get_openai_client():
    global _openai_client
    if _openai_client is None:
        from openai import OpenAI
        _openai_client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    return _openai_client


class EmbeddingProviderError(RuntimeError):
    """The configured embedding provider could not produce valid vectors (ADR-099).
    Raised instead of substituting another model: vectors from different models are not comparable,
    so a fallback (or zero-padding) would silently corrupt retrieval or the index."""


def _embed_with_openai(texts: list) -> list:
    """OpenAI embeddings with bounded retries (transient errors only). Any failure, a disallowed provider,
    or a wrong-sized vector raises EmbeddingProviderError; there is no local fallback and no padding."""
    # G1-2/G1-6 (2026-11-24): every customer-content dispatch passes the provider allow-list and data minimisation.
    from core.enterprise_provider import is_provider_allowed_for_customer_content
    if not is_provider_allowed_for_customer_content("openai"):
        raise EmbeddingProviderError(
            "EMBEDDING_PROVIDER=openai but OpenAI is not an allowed provider for customer content "
            "(ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT). Not falling back to the local model: its vectors are not "
            "comparable with OpenAI-indexed collections (ADR-099).")
    from core.data_minimization import minimize_text
    texts = [minimize_text(t) for t in texts]
    client = _get_openai_client()
    results = []
    for i in range(0, len(texts), _MAX_BATCH):
        batch = texts[i:i + _MAX_BATCH]
        last = None
        for attempt in range(_RETRY_ATTEMPTS):
            try:
                response = client.embeddings.create(model=OPENAI_MODEL, input=batch)
                vecs = [item.embedding for item in response.data]
                break
            except Exception as e:
                last = e
                if attempt < _RETRY_ATTEMPTS - 1:
                    time.sleep(_RETRY_DELAY * (2 ** attempt))
        else:
            raise EmbeddingProviderError(f"OpenAI embeddings failed after {_RETRY_ATTEMPTS} attempts: {last}") from last
        if len(vecs) != len(batch) or any(len(v) != OPENAI_EMBEDDING_DIM for v in vecs):
            raise EmbeddingProviderError(
                f"OpenAI returned vectors that are not {OPENAI_EMBEDDING_DIM}-dimensional or not one per text "
                f"(model {OPENAI_MODEL}); refusing to index or search with them")
        results.extend(vecs)
    return results


def embed_texts(texts: list) -> list:
    """
    Embed a list of texts. Returns list of float vectors.
    Uses local sentence-transformers by default (no API key needed).
    """
    if not texts:
        return []

    # G1-2/G1-6 (2026-11-24): this was the one real customer-content dispatch
    # point that bypassed both gates core.test_generator.call_ai() already
    # enforces for every LLM call — embed_texts() sent raw text straight to
    # OpenAI whenever OPENAI_API_KEY was set, with no provider allow-list
    # check and no data minimization. Every caller (knowledge_service,
    # tc_semantic_index, vector_store, ingestion) shares this one function, so
    # fixing it here closes the gap for all of them at once, the same
    # "one chokepoint" approach call_ai() and debate_engine._call_provider()
    # already use.
    if _USE_OPENAI:
        return _embed_with_openai(texts)
    model = _get_local_model()
    all_vecs = []
    for i in range(0, len(texts), _MAX_BATCH):
        batch = texts[i:i + _MAX_BATCH]
        try:
            vecs = model.encode(batch, show_progress_bar=False)
            # Convert numpy float32 → plain Python floats for ChromaDB compatibility
            all_vecs.extend([[float(x) for x in v] for v in vecs])
        except Exception as e:
            # All-zero vectors are the existing "no embedding" marker: vector_store refuses to index or search with them
            # (retrieval then reports retrieval_failed / no sources), so they never enter a collection.
            logger.error("Local embedding failed: %s", e)
            all_vecs.extend([[0.0] * EMBEDDING_DIM for _ in batch])
    return all_vecs


def embed_single(text: str) -> list:
    """Embed a single query string."""
    results = embed_texts([text[:4000]])
    return results[0] if results else [0.0] * EMBEDDING_DIM


def chunk_text(text: str, chunk_size: int = 600, overlap: int = 100) -> list:
    """Split text into overlapping chunks."""
    char_size = int(chunk_size * 4.5)
    char_over = int(overlap * 4.5)
    chunks    = []
    start     = 0
    text_len  = len(text)
    while start < text_len:
        end   = min(start + char_size, text_len)
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= text_len:
            break
        start = end - char_over
    return chunks
