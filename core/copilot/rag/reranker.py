"""
Reranker — cross-encoder style relevance scoring post-retrieval.

Feature flag: ENABLE_RERANKING=true (default: false)

Two modes (auto-selected based on available packages):
  A. sentence-transformers cross-encoder (GPU/CPU, higher quality)
  B. Lexical overlap fallback (zero extra deps, always available)

Interface (drop-in post-filter):
    rerank(query, chunks, top_k) → list[dict]  (reordered, top_k items)

The reranker runs AFTER hybrid_retriever or vector_store — it never fetches
more chunks, only reorders and trims the existing candidate set.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any

logger = logging.getLogger(__name__)

_ENABLED = os.environ.get("ENABLE_RERANKING", "false").lower() in ("1", "true", "yes")
_MODEL   = os.environ.get("RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")

# Lazy-loaded cross-encoder
_cross_encoder: Any = None
_ce_tried = False


def _load_cross_encoder() -> bool:
    global _cross_encoder, _ce_tried
    if _ce_tried:
        return _cross_encoder is not None
    _ce_tried = True
    try:
        from sentence_transformers import CrossEncoder  # type: ignore
        _cross_encoder = CrossEncoder(_MODEL)
        logger.info("[Reranker] Cross-encoder loaded: %s", _MODEL)
        return True
    except Exception as exc:
        logger.info("[Reranker] Cross-encoder unavailable (%s) — using lexical fallback", exc)
        return False


# ── Lexical fallback scorer ────────────────────────────────────────────────────

def _lexical_score(query: str, text: str) -> float:
    """Token overlap ratio — fast, zero-dependency relevance proxy."""
    q_tokens = set(re.findall(r"\w{3,}", query.lower()))
    t_tokens = set(re.findall(r"\w{3,}", text.lower()))
    if not q_tokens:
        return 0.0
    return len(q_tokens & t_tokens) / len(q_tokens)


def _get_chunk_text(chunk: dict) -> str:
    return chunk.get("document") or chunk.get("text") or chunk.get("content") or ""


# ── Public interface ───────────────────────────────────────────────────────────

def rerank(query: str, chunks: list[dict], top_k: int = 6) -> list[dict]:
    """
    Reorder *chunks* by relevance to *query*, return top *top_k*.

    Args:
        query:   User query string
        chunks:  Candidate chunks from retriever (list of dicts)
        top_k:   How many to return after reranking

    Returns:
        Reordered, trimmed list of chunk dicts (original dicts, not copies)
    """
    if not _ENABLED or not chunks or not query.strip():
        return chunks[:top_k]

    if _load_cross_encoder() and _cross_encoder is not None:
        # Cross-encoder path
        try:
            pairs = [(query, _get_chunk_text(c)) for c in chunks]
            scores = _cross_encoder.predict(pairs)
            ranked = sorted(zip(scores, chunks), key=lambda x: x[0], reverse=True)
            result = [c for _, c in ranked[:top_k]]
            logger.debug("[Reranker] Cross-encoder reranked %d → %d", len(chunks), len(result))
            return result
        except Exception as exc:
            logger.warning("[Reranker] Cross-encoder predict failed: %s — lexical fallback", exc)

    # Lexical fallback
    scored = [(  _lexical_score(query, _get_chunk_text(c)), c) for c in chunks]
    scored.sort(key=lambda x: x[0], reverse=True)
    result = [c for _, c in scored[:top_k]]
    logger.debug("[Reranker] Lexical reranked %d → %d", len(chunks), len(result))
    return result
