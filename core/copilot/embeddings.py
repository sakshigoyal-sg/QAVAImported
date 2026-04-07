"""
Embedding generation for the Oracle Fusion Copilot.
Uses OpenAI text-embedding-3-small (cost-effective, high quality).
Depends on: openai package (already in requirements), OPENAI_API_KEY env var.
"""
import logging
import os
import time
from typing import Optional

logger = logging.getLogger(__name__)

EMBEDDING_MODEL  = os.environ.get("EMBEDDING_MODEL", "text-embedding-3-small")
EMBEDDING_DIM    = 1536
_MAX_BATCH       = 100   # OpenAI batch limit
_RETRY_ATTEMPTS  = 3
_RETRY_DELAY     = 2.0

_openai_client = None


def embeddings_available() -> bool:
    """Return True if an OpenAI API key is configured for embeddings."""
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


def _get_client():
    global _openai_client
    if _openai_client is None:
        from openai import OpenAI
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError(
                "OPENAI_API_KEY not set — required for embeddings. "
                "Add it to .env to enable knowledge-base search."
            )
        _openai_client = OpenAI(api_key=api_key)
    return _openai_client


def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    Embed a list of texts. Returns list of float vectors.
    Automatically batches large inputs. Retries on rate limit.
    """
    if not texts:
        return []
    client   = _get_client()
    results  = []
    for i in range(0, len(texts), _MAX_BATCH):
        batch = texts[i:i + _MAX_BATCH]
        for attempt in range(_RETRY_ATTEMPTS):
            try:
                response = client.embeddings.create(model=EMBEDDING_MODEL, input=batch)
                results.extend([item.embedding for item in response.data])
                break
            except Exception as e:
                if attempt < _RETRY_ATTEMPTS - 1:
                    wait = _RETRY_DELAY * (2 ** attempt)
                    logger.warning("Embedding attempt %d failed: %s. Retrying in %.1fs", attempt + 1, e, wait)
                    time.sleep(wait)
                else:
                    logger.error("Embedding failed after %d attempts: %s", _RETRY_ATTEMPTS, e)
                    # Return zero vectors as fallback — prevents pipeline crash
                    results.extend([[0.0] * EMBEDDING_DIM for _ in batch])
    return results


def embed_single(text: str) -> list[float]:
    """Embed a single query string. Used at query time."""
    results = embed_texts([text[:8000]])  # Clip to avoid token limit
    return results[0] if results else [0.0] * EMBEDDING_DIM


def chunk_text(text: str, chunk_size: int = 600, overlap: int = 100) -> list[str]:
    """
    Split text into overlapping token-approximate chunks.
    Uses word-level splitting (1 word ≈ 1.3 tokens).
    """
    words      = text.split()  # noqa: F841 — kept for future token-count extension
    char_size  = int(chunk_size * 4.5)   # rough chars per chunk
    char_over  = int(overlap * 4.5)
    chunks     = []
    start      = 0
    text_len   = len(text)
    while start < text_len:
        end   = min(start + char_size, text_len)
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= text_len:
            break
        start = end - char_over
    return chunks
