"""
Hybrid Retriever — fuses vector search (semantic) + BM25 (keyword) results.

Feature flag: ENABLE_HYBRID_RETRIEVAL=true (default: false)
Falls back to vector-only if flag is off OR rank_bm25 not installed.

Architecture:
  - Vector search:  uses existing vector_store.search_multi() (no changes to that module)
  - BM25 search:    in-memory index over KB JSON files (no new DB dependency)
  - Fusion:         Reciprocal Rank Fusion (RRF) — standard, parameter-free

External interface:
    retrieve(query_embedding, query_text, n_results) → list[dict]
    (same shape as vector_store.search_multi output — drop-in replacement)
"""
from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

_ENABLED = os.environ.get("ENABLE_HYBRID_RETRIEVAL", "false").lower() in ("1", "true", "yes")
_RRF_K = 60  # standard RRF constant

_KB_ROOT = Path(__file__).parent.parent.parent.parent.parent / "knowledge_base"


# ── BM25 index (lazy, built once from KB JSON files) ──────────────────────────

class _BM25Index:
    """Minimal BM25 over KB JSON files. No external library required."""

    def __init__(self) -> None:
        self._corpus: list[dict] = []  # {id, text, meta}
        self._built = False

    def _tokenize(self, text: str) -> list[str]:
        return text.lower().split()

    def build(self) -> None:
        if self._built:
            return
        docs: list[dict] = []
        for subdir in ["impact_analysis", "test_generation", "video_analysis"]:
            p = _KB_ROOT / subdir
            if not p.exists():
                continue
            for f in p.glob("*.json"):
                try:
                    d = json.loads(f.read_text())
                    text_parts = [
                        d.get("meta", {}).get("module", ""),
                        d.get("meta", {}).get("oracle_release", ""),
                        d.get("requirements", {}).get("process_name", ""),
                        d.get("executive_summary", ""),
                        json.dumps(d.get("regression_test_areas", [])),
                    ]
                    text = " ".join(filter(None, text_parts))
                    docs.append({"id": d.get("kb_id", f.stem), "text": text, "raw": d})
                except Exception:
                    continue
        self._corpus = docs
        # Pre-compute term frequencies
        self._tf: list[dict[str, float]] = []
        self._df: dict[str, int] = {}
        for doc in docs:
            tokens = self._tokenize(doc["text"])
            tf: dict[str, float] = {}
            for t in tokens:
                tf[t] = tf.get(t, 0) + 1
            self._tf.append(tf)
            for t in set(tokens):
                self._df[t] = self._df.get(t, 0) + 1
        self._avgdl = sum(len(self._tokenize(d["text"])) for d in docs) / max(len(docs), 1)
        self._built = True
        logger.debug("[BM25] Built index: %d documents", len(docs))

    def search(self, query: str, n: int = 6) -> list[tuple[str, float]]:
        """Returns list of (doc_id, bm25_score) sorted descending."""
        if not self._built:
            self.build()
        if not self._corpus:
            return []
        k1, b = 1.5, 0.75
        N = len(self._corpus)
        q_tokens = self._tokenize(query)
        scores: list[float] = []
        for i, doc in enumerate(self._corpus):
            dl = sum(self._tf[i].values())
            score = 0.0
            for t in q_tokens:
                if t not in self._tf[i]:
                    continue
                tf_val = self._tf[i][t]
                df_val = self._df.get(t, 0)
                idf = math.log((N - df_val + 0.5) / (df_val + 0.5) + 1)
                norm_tf = tf_val * (k1 + 1) / (tf_val + k1 * (1 - b + b * dl / self._avgdl))
                score += idf * norm_tf
            scores.append(score)
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
        return [(self._corpus[i]["id"], s) for i, s in ranked[:n] if s > 0]


_bm25 = _BM25Index()


# ── RRF fusion ─────────────────────────────────────────────────────────────────

def _rrf_fuse(
    vector_hits: list[dict],
    bm25_hits: list[tuple[str, float]],
) -> list[dict]:
    """Reciprocal Rank Fusion of two ranked lists."""
    scores: dict[str, float] = {}
    id_to_doc: dict[str, dict] = {}

    for rank, doc in enumerate(vector_hits, 1):
        doc_id = doc.get("id") or doc.get("metadata", {}).get("url_hash", str(rank))
        scores[doc_id] = scores.get(doc_id, 0) + 1 / (_RRF_K + rank)
        id_to_doc[doc_id] = doc

    for rank, (doc_id, _) in enumerate(bm25_hits, 1):
        scores[doc_id] = scores.get(doc_id, 0) + 1 / (_RRF_K + rank)
        # BM25-only hits won't have vector doc — create minimal wrapper
        if doc_id not in id_to_doc:
            for entry in _bm25._corpus:
                if entry["id"] == doc_id:
                    id_to_doc[doc_id] = {"id": doc_id, "document": entry["text"][:500], "metadata": {}}
                    break

    fused = sorted(scores.keys(), key=lambda k: scores[k], reverse=True)
    return [id_to_doc[k] for k in fused if k in id_to_doc]


# ── Public interface ───────────────────────────────────────────────────────────

def retrieve(
    query_embedding: list,
    query_text: str,
    n_results: int = 6,
    release_filter: Optional[str] = None,
) -> list[dict]:
    """
    Hybrid retrieval. Drop-in replacement for vector_store.search_multi().

    Args:
        query_embedding: Dense embedding vector
        query_text:      Raw query string (for BM25)
        n_results:       Number of final results
        release_filter:  optional exact oracle_release to restrict results to
                          (passed straight through to search_multi's ChromaDB
                          where-clause) — opt-in, omitting it preserves today's
                          release-agnostic behavior.

    Returns:
        List of chunk dicts (same shape as vector_store.search_multi output)
    """
    # Import here to avoid circular deps + allow fallback if chromadb missing
    try:
        from core.copilot.vector_store import search_multi
        vector_hits = search_multi(query_embedding, n_results=n_results * 2, release_filter=release_filter)
    except Exception as exc:
        logger.warning("[HybridRetriever] Vector search failed: %s — returning empty", exc)
        vector_hits = []

    if not _ENABLED:
        return vector_hits[:n_results]

    # BM25 search
    try:
        _bm25.build()
        bm25_hits = _bm25.search(query_text, n=n_results * 2)
        if release_filter:
            _release_by_id = {
                entry["id"]: (entry.get("raw", {}).get("meta", {}) or {}).get("oracle_release")
                for entry in _bm25._corpus
            }
            bm25_hits = [(doc_id, score) for doc_id, score in bm25_hits
                         if _release_by_id.get(doc_id) == release_filter]
    except Exception as exc:
        logger.warning("[HybridRetriever] BM25 search failed: %s — falling back to vector only", exc)
        return vector_hits[:n_results]

    fused = _rrf_fuse(vector_hits, bm25_hits)
    logger.debug("[HybridRetriever] vector=%d bm25=%d fused=%d", len(vector_hits), len(bm25_hits), len(fused))
    return fused[:n_results]
