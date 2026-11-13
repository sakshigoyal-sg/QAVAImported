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

Review fixes (2026-11):
  * Tenant scope. The BM25 corpus was built from EVERY tenant's KB entries,
    quarantined legacy ones included, with no scope check, and BM25-only hits
    were returned to the caller. Each indexed document now carries the entry's
    scope fields and a hit is returned only if
    core.knowledge_base.KnowledgeBase._entry_in_scope allows it for the
    caller's project. With no project, only global/infobeans non-quarantined
    entries qualify (fail-closed, same rule as every other KB read).
  * BM25-only hits used a "document" key while every consumer reads "text", so
    they contributed an empty string to the prompt yet still counted as grounding
    ("chunks=N"). They now carry their text under "text" and honest metadata.
  * The index was built once per process and never refreshed, so KB entries
    saved afterwards were invisible until a restart; it is now rebuilt when the
    directory signature changes (checked at most every 60 s), under a lock.
"""
from __future__ import annotations

import logging
import math
import os
import threading
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_ENABLED = os.environ.get("ENABLE_HYBRID_RETRIEVAL", "false").lower() in ("1", "true", "yes")
_RRF_K = 60  # standard RRF constant

_KB_ROOT = Path(__file__).parent.parent.parent.parent / "knowledge_base"
_SUBDIRS = ["impact_analysis", "test_generation", "video_analysis"]
_REFRESH_CHECK_SECONDS = 60.0


def _entry_visible(scope: dict, caller_project_id: Optional[str]) -> bool:
    """Same rule as KnowledgeBase._entry_in_scope, on the stored scope fields."""
    from core.knowledge_base import KnowledgeBase
    return KnowledgeBase()._entry_in_scope(scope, caller_project_id)


# ── BM25 index (lazy, rebuilt when the KB directories change) ────────────────

class _BM25Index:
    """Minimal BM25 over KB JSON files. No external library required."""

    def __init__(self) -> None:
        self._corpus: list[dict] = []  # {id, text, scope, release, module}
        self._by_id: dict[str, dict] = {}
        self._tf: list[dict[str, float]] = []
        self._df: dict[str, int] = {}
        self._avgdl = 1.0
        self._built = False
        self._signature: tuple = ()
        self._checked_at = 0.0
        self._lock = threading.Lock()

    def _tokenize(self, text: str) -> list[str]:
        return text.lower().split()

    @staticmethod
    def _dir_signature() -> tuple:
        """(file count, newest mtime) across the indexed directories — cheap
        (one scandir per dir) and changes whenever an entry is added, removed or
        rewritten."""
        count, newest = 0, 0
        for sub in _SUBDIRS:
            try:
                with os.scandir(_KB_ROOT / sub) as it:
                    for e in it:
                        if e.name.endswith(".json"):
                            count += 1
                            try:
                                newest = max(newest, e.stat().st_mtime_ns)
                            except OSError:
                                pass
            except (FileNotFoundError, NotADirectoryError):
                continue
        return (count, newest)

    def ensure_fresh(self) -> None:
        now = time.monotonic()
        if self._built and now - self._checked_at < _REFRESH_CHECK_SECONDS:
            return
        with self._lock:
            now = time.monotonic()
            if self._built and now - self._checked_at < _REFRESH_CHECK_SECONDS:
                return
            sig = self._dir_signature()
            self._checked_at = now
            if self._built and sig == self._signature:
                return
            self._build(sig)

    def build(self) -> None:
        """Kept for API compatibility: build if never built, else refresh if stale."""
        self.ensure_fresh()

    def _build(self, signature: tuple) -> None:
        from core.kb_index import CACHE
        docs: list[dict] = []
        for subdir in _SUBDIRS:
            for path, d in CACHE.entries(_KB_ROOT / subdir):
                try:
                    meta = d.get("meta", {}) or {}
                    text_parts = [
                        meta.get("module", ""),
                        meta.get("oracle_release", ""),
                        (d.get("requirements", {}) or {}).get("process_name", ""),
                        d.get("executive_summary", ""),
                        str(d.get("regression_test_areas", [])) if d.get("regression_test_areas") else "",
                    ]
                    text = " ".join(str(p) for p in text_parts if p)
                    docs.append({
                        "id": d.get("kb_id", path.stem),
                        "text": text,
                        "release": meta.get("oracle_release"),
                        "module": meta.get("module", ""),
                        "scope": {
                            "provenance_status": d.get("provenance_status", "quarantined"),
                            "scope_level": d.get("scope_level", "project"),
                            "project_id": d.get("project_id"),
                        },
                    })
                except Exception:
                    continue
        tf_list: list[dict[str, float]] = []
        df: dict[str, int] = {}
        for doc in docs:
            tokens = self._tokenize(doc["text"])
            tf: dict[str, float] = {}
            for t in tokens:
                tf[t] = tf.get(t, 0) + 1
            tf_list.append(tf)
            for t in set(tokens):
                df[t] = df.get(t, 0) + 1
        # Publish the new index in one step so a concurrent search never sees a
        # corpus/tf mismatch.
        self._corpus = docs
        self._by_id = {d["id"]: d for d in docs}
        self._tf = tf_list
        self._df = df
        self._avgdl = (sum(len(self._tokenize(d["text"])) for d in docs) / max(len(docs), 1)) or 1.0
        self._signature = signature
        self._built = True
        logger.debug("[BM25] Built index: %d documents", len(docs))

    def doc(self, doc_id: str) -> Optional[dict]:
        return self._by_id.get(doc_id)

    def search(self, query: str, n: int = 6, caller_project_id: Optional[str] = None,
               release_filter: Optional[str] = None) -> list[tuple[str, float]]:
        """Returns list of (doc_id, bm25_score) sorted descending, restricted to
        entries `caller_project_id` may read (and, optionally, one release)."""
        self.ensure_fresh()
        corpus, tf_list, df_map, avgdl = self._corpus, self._tf, self._df, self._avgdl
        if not corpus:
            return []
        k1, b = 1.5, 0.75
        N = len(corpus)
        q_tokens = self._tokenize(query)
        scores: list[tuple[int, float]] = []
        for i, doc in enumerate(corpus):
            if release_filter and doc.get("release") != release_filter:
                continue
            if not _entry_visible(doc["scope"], caller_project_id):
                continue
            tf = tf_list[i]
            dl = sum(tf.values())
            score = 0.0
            for t in q_tokens:
                if t not in tf:
                    continue
                tf_val = tf[t]
                df_val = df_map.get(t, 0)
                idf = math.log((N - df_val + 0.5) / (df_val + 0.5) + 1)
                norm_tf = tf_val * (k1 + 1) / (tf_val + k1 * (1 - b + b * dl / avgdl))
                score += idf * norm_tf
            if score > 0:
                scores.append((i, score))
        scores.sort(key=lambda x: x[1], reverse=True)
        return [(corpus[i]["id"], s) for i, s in scores[:n]]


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
        # BM25-only hits have no vector doc — wrap the indexed KB entry. The text
        # goes under "text" (what every consumer reads; it used to be "document",
        # which silently rendered as an empty excerpt) with metadata that says
        # plainly this is an internal KB entry, not an Oracle document.
        if doc_id not in id_to_doc:
            entry = _bm25.doc(doc_id)
            if entry:
                module = entry.get("module") or ""
                release = entry.get("release") or ""
                id_to_doc[doc_id] = {
                    "id": doc_id,
                    "text": entry["text"][:500],
                    "distance": 1.0,
                    "metadata": {
                        "source_type": "kb_entry",
                        "title": f"Knowledge Base entry ({module} {release})".replace("  ", " ").replace(" )", ")"),
                        "module": module,
                    },
                }

    fused = sorted(scores.keys(), key=lambda k: scores[k], reverse=True)
    return [id_to_doc[k] for k in fused if k in id_to_doc]


# ── Public interface ───────────────────────────────────────────────────────────

def retrieve(
    query_embedding: list,
    query_text: str,
    n_results: int = 6,
    release_filter: Optional[str] = None,
    caller_project_id: Optional[str] = None,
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
        caller_project_id: the caller's verified project, if any. Scopes the BM25
                          (KB entry) side; the vector side searches shared Oracle
                          reference collections only. With none, only global KB
                          entries can surface.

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
        bm25_hits = _bm25.search(query_text, n=n_results * 2, caller_project_id=caller_project_id,
                                 release_filter=release_filter)
    except Exception as exc:
        logger.warning("[HybridRetriever] BM25 search failed: %s — falling back to vector only", exc)
        return vector_hits[:n_results]

    fused = _rrf_fuse(vector_hits, bm25_hits)
    logger.debug("[HybridRetriever] vector=%d bm25=%d fused=%d", len(vector_hits), len(bm25_hits), len(fused))
    return fused[:n_results]
