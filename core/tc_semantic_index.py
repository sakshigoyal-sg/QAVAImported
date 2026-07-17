"""
Semantic test-case index — RAG/vector search over the Knowledge Graph's test cases.

Builds and queries a ChromaDB collection (`kg_test_cases`) of all KG test-case
names + metadata. Powers:
  • Scenario Coverage Analysis  — semantic scenario → test-case matching
  • Test Generation retrieval    — semantic "similar TC" reference examples

Design notes:
  • Local sentence-transformer embeddings (no API key) via core/copilot/embeddings.
  • Indexed once; rebuilt on demand via reindex_kg_test_cases().
  • Hybrid scoring at query time: semantic distance + keyword overlap boost,
    so exact-token matches still rank highly (best of both retrieval worlds).
"""

import json
import logging
import re
import sqlite3
from typing import List, Dict, Optional

logger = logging.getLogger(__name__)

# AI-agent keyword markers (kept local to avoid importing the heavy impact_analyzer)
_AI_MARKERS = [
    "ai agent", "ai-agent", "ai agentic", "agentic", "genai", "generative ai",
    "copilot", "co-pilot", "llm", "machine learning", "predictive", "anomaly",
    "intelligent", "ai-powered", "ai powered", "ai-driven", "ai assistant",
    "digital assistant", "autonomous", "touchless", "smart ", "ai advisor",
    "natural language", "ai recommendation", "fusion ai", " ai ",
]

_STOP = {"the", "and", "for", "are", "that", "this", "with", "from", "have",
         "test", "verify", "validate", "check", "ensure", "when", "then"}


def is_ai_based(text: str) -> bool:
    """True if a test-case name/blob references an AI agent or AI capability."""
    t = f" {text.lower()} "
    return any(marker in t for marker in _AI_MARKERS)


def _tokens(text: str) -> set:
    return {w for w in re.sub(r"[^\w\s]", " ", text.lower()).split()
            if len(w) > 3 and w not in _STOP}


def _load_all_kg_test_cases(db_path: str) -> List[Dict]:
    """Read every test_case entity from the KG, joined to its module."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("""
            SELECT tc.id, tc.name, tc.props_json, m.name AS module
            FROM kg_entities tc
            LEFT JOIN kg_edges e   ON e.from_id = tc.id
                AND e.relation IN ('TESTS','belongs_to','BELONGS_TO')
            LEFT JOIN kg_entities m ON m.id = e.to_id AND m.type = 'module'
            WHERE tc.type = 'test_case'
        """).fetchall()
    finally:
        conn.close()

    out = []
    seen_ids = set()
    for idx, r in enumerate(rows):
        props = {}
        try:
            props = json.loads(r["props_json"] or "{}")
        except Exception:
            pass
        name = r["name"] or ""
        # KG may contain the same entity id linked to multiple modules — make unique
        base_id = r["id"]
        uid = base_id
        if uid in seen_ids:
            uid = f"{base_id}#{idx}"
        seen_ids.add(uid)
        out.append({
            "id":       uid,
            "name":     name,
            "module":   r["module"] or props.get("module", ""),
            "type":     props.get("type", props.get("test_type", "")),
            "release":  props.get("release", props.get("oracle_release", "")),
            "ai_based": is_ai_based(name),
        })
    return out


def reindex_kg_test_cases(db_path: str, batch_size: int = 256) -> int:
    """
    (Re)build the semantic test-case collection from the KG. Returns chunk count.
    Safe to call repeatedly — upserts by deterministic id.
    """
    from core.copilot.embeddings import embed_texts
    from core.copilot.vector_store import upsert_chunks, COLLECTION_KG_TC

    tcs = _load_all_kg_test_cases(db_path)
    if not tcs:
        logger.warning("reindex_kg_test_cases: no test cases found in KG")
        return 0

    total = 0
    for i in range(0, len(tcs), batch_size):
        batch = tcs[i:i + batch_size]
        texts = [t["name"] for t in batch]
        embeddings = embed_texts(texts)
        items = [{
            "id":        t["id"],
            "embedding": e,
            "text":      t["name"],
            "metadata":  {
                "module":   t["module"],
                "type":     t["type"] or "",
                "release":  t["release"] or "",
                "ai_based": "yes" if t["ai_based"] else "no",
            },
        } for t, e in zip(batch, embeddings)]
        total += upsert_chunks(COLLECTION_KG_TC, items)

    logger.info("reindex_kg_test_cases: indexed %d test cases", total)
    return total


def upsert_tc_embeddings(test_cases: List[Dict], module: str, release: str = "",
                          kb_entry_id: str = "") -> int:
    """Incrementally embed newly generated test cases into the semantic index
    so the match engine can find them immediately — no full reindex needed.
    Safe no-op on any failure (embeddings unavailable, empty input)."""
    names = [tc.get("tc_name", "") for tc in test_cases
             if tc.get("tc_name") and len(tc.get("tc_name", "")) >= 8]
    if not names:
        return 0
    try:
        from core.copilot.embeddings import embed_texts
        from core.copilot.vector_store import upsert_chunks, COLLECTION_KG_TC
        embeddings = embed_texts(names)
        items = [{
            "id":        f"kb_{kb_entry_id[:8]}_{i}" if kb_entry_id else f"inc_{abs(hash(n)) % 10**10}",
            "embedding": e,
            "text":      n,
            "metadata":  {
                "module":   module or "",
                "type":     "",
                "release":  release or "",
                "ai_based": "yes" if is_ai_based(n) else "no",
            },
        } for i, (n, e) in enumerate(zip(names, embeddings))]
        count = upsert_chunks(COLLECTION_KG_TC, items)
        logger.info("upsert_tc_embeddings: embedded %d new test cases (%s)", count, module)
        return count
    except Exception as e:
        logger.debug("upsert_tc_embeddings skipped: %s", e)
        return 0


def semantic_tc_search(query: str, limit: int = 10,
                       module: Optional[str] = None,
                       min_similarity: float = 0.0) -> List[Dict]:
    """
    Hybrid semantic + keyword search over the KG test-case collection.

    Returns ranked list of {tc_name, module, type, ai_based, score} where score
    is a 0–1 relevance (1 = perfect). Falls back to empty list if the collection
    is unbuilt or embeddings unavailable.
    """
    if not query or not query.strip():
        return []

    try:
        from core.copilot.embeddings import embed_single
        from core.copilot.vector_store import search, COLLECTION_KG_TC
    except Exception as e:
        logger.warning("semantic_tc_search unavailable: %s", e)
        return []

    qvec = embed_single(query)
    # Over-fetch, then re-rank with keyword overlap and optional module filter
    raw = search(COLLECTION_KG_TC, qvec, n_results=max(limit * 4, 40))
    if not raw:
        return []

    q_tokens = _tokens(query)
    scored = []
    for r in raw:
        meta = r.get("metadata", {}) or {}
        name = r.get("text", "")
        # ChromaDB cosine distance → similarity (0..1)
        dist = r.get("distance", 1.0)
        sem = max(0.0, 1.0 - dist)
        # Keyword overlap boost (lighter weight — semantic carries most signal,
        # preventing generic shared tokens from inflating off-topic matches)
        overlap = len(q_tokens & _tokens(name)) / max(1, len(q_tokens))
        score = round(0.82 * sem + 0.18 * overlap, 4)
        if score < min_similarity:
            continue
        if module and module.lower() not in (meta.get("module", "") or "").lower():
            continue
        scored.append({
            "tc_name":  name,
            "module":   meta.get("module", ""),
            "type":     meta.get("type", ""),
            "ai_based": meta.get("ai_based") == "yes",
            "score":    score,
        })

    scored.sort(key=lambda x: -x["score"])
    return scored[:limit]


def get_index_stats() -> Dict:
    """Return chunk count for the KG test-case collection."""
    try:
        from core.copilot.vector_store import get_collection, COLLECTION_KG_TC
        return {"indexed_test_cases": get_collection(COLLECTION_KG_TC).count()}
    except Exception as e:
        logger.warning("get_index_stats failed: %s", e)
        return {"indexed_test_cases": 0}
