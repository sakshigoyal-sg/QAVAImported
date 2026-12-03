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

import hashlib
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
            SELECT tc.id, tc.name, tc.props_json, tc.project_id AS project_id, m.name AS module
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
            # G1-1 Step 2 — carries the KG entity's own project_id through to
            # the vector-store metadata so semantic_tc_search can scope
            # results (closes the Step 1 known gap: this collection
            # previously had no project/scope field at all).
            "project_id": r["project_id"] or "",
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
                "module":     t["module"],
                "type":       t["type"] or "",
                "release":    t["release"] or "",
                "ai_based":   "yes" if t["ai_based"] else "no",
                "project_id": t["project_id"] or "",
            },
        } for t, e in zip(batch, embeddings)]
        total += upsert_chunks(COLLECTION_KG_TC, items)

    logger.info("reindex_kg_test_cases: indexed %d test cases", total)
    return total


def upsert_tc_embeddings(test_cases: List[Dict], module: str, release: str = "",
                          kb_entry_id: str = "", project_id: str = "") -> int:
    """Incrementally embed newly generated test cases into the semantic index
    so the match engine can find them immediately — no full reindex needed.
    Safe no-op on any failure (embeddings unavailable, empty input).

    `project_id` (G1-1 Step 2): the KB entry's own project_id, so these
    incrementally-indexed test cases carry the same tenant-scope metadata
    reindex_kg_test_cases() writes for the full rebuild. Blank/omitted
    (the default) marks the row as unattributed — semantic_tc_search excludes
    unattributed rows for any caller that passes its own caller_project_id,
    same fail-closed rule Step 1 established for the JSON/SQL KB stores."""
    names = [tc.get("tc_name", "") for tc in test_cases
             if tc.get("tc_name") and len(tc.get("tc_name", "")) >= 8]
    if not names:
        return 0
    try:
        from core.copilot.embeddings import embed_texts
        from core.copilot.vector_store import upsert_chunks, COLLECTION_KG_TC
        embeddings = embed_texts(names)
        items = [{
            # Review fix: the no-kb_entry id used Python's per-process-salted
            # hash(), so the same name got a NEW id after every restart
            # (duplicate vectors piling up), and two tenants embedding the
            # same name shared one id — the second tenant's upsert silently
            # overwrote the first's project_id metadata. Now stable across
            # restarts and distinct per project/module.
            "id":        (f"kb_{kb_entry_id[:8]}_{i}" if kb_entry_id
                          else "inc_" + hashlib.new("sha1", 
                              f"{project_id}|{module}|{n}".encode("utf-8")).hexdigest()[:20]),
            "embedding": e,
            "text":      n,
            "metadata":  {
                "module":     module or "",
                "type":       "",
                "release":    release or "",
                "ai_based":   "yes" if is_ai_based(n) else "no",
                "project_id": project_id or "",
                "kb_entry_id": kb_entry_id or "",
            },
        } for i, (n, e) in enumerate(zip(names, embeddings))]
        count = upsert_chunks(COLLECTION_KG_TC, items)
        logger.info("upsert_tc_embeddings: embedded %d new test cases (%s)", count, module)
        return count
    except Exception as e:
        logger.debug("upsert_tc_embeddings skipped: %s", e)
        return 0


def delete_tc_embeddings(kb_entry_id: str) -> int:
    """Remove the incrementally-embedded vectors of one KB entry.

    Review fix: KnowledgeBase.delete_entry() removed the JSON file and the SQL
    index rows but left these vectors behind, so a deleted entry's test-case
    names kept coming back from semantic search as "reference examples" (and a
    deleted tenant entry stayed retrievable). Vectors written since this fix
    carry kb_entry_id metadata; older ones are addressed by their deterministic
    id (kb_<first 8 chars>_<n>). Best effort — returns the number of id slots
    addressed, never raises."""
    if not kb_entry_id:
        return 0
    try:
        from core.copilot.vector_store import get_collection, COLLECTION_KG_TC
        col = get_collection(COLLECTION_KG_TC)
        try:
            col.delete(where={"kb_entry_id": kb_entry_id})
        except Exception as e:
            logger.debug("delete_tc_embeddings: metadata delete skipped: %s", e)
        prefix = kb_entry_id[:8]
        legacy_ids = [f"kb_{prefix}_{i}" for i in range(0, 300)]
        col.delete(ids=legacy_ids)
        return len(legacy_ids)
    except Exception as e:
        logger.debug("delete_tc_embeddings skipped: %s", e)
        return 0


def semantic_tc_search(query: str, limit: int = 10,
                       module: Optional[str] = None,
                       min_similarity: float = 0.0,
                       caller_project_id: Optional[object] = None) -> List[Dict]:
    """
    Hybrid semantic + keyword search over the KG test-case collection.

    Returns ranked list of {tc_name, module, type, ai_based, score} where score
    is a 0–1 relevance (1 = perfect). Falls back to empty list if the collection
    is unbuilt or embeddings unavailable.

    `caller_project_id` (G1-1 Step 2): a single project_id string, or a list/
    set of project_ids (the caller's full DB-recorded visible set — e.g. an
    org_admin visible across several projects). When provided, excludes any
    indexed test case whose stored project_id metadata doesn't match one of
    them — including rows with no project_id at all (pre-Step-2 indexed
    content, or content from a caller that didn't pass project_id),
    fail-closed per the same rule Step 1 applied to the JSON/SQL KB stores.
    Omitted (None, the default) preserves the prior unscoped behavior for
    existing callers that haven't been threaded through yet (KG-internal/
    global callers).
    """
    allowed_project_ids = None
    if caller_project_id is not None:
        allowed_project_ids = (
            {str(p) for p in caller_project_id}
            if isinstance(caller_project_id, (list, set, tuple))
            else {str(caller_project_id)}
        )
        if not allowed_project_ids:
            return []          # a caller who may see no project sees nothing (fail-closed)
    if not query or not query.strip():
        return []

    try:
        from core.copilot.embeddings import embed_single
        from core.copilot.vector_store import search, COLLECTION_KG_TC
    except Exception as e:
        logger.warning("semantic_tc_search unavailable: %s", e)
        return []

    qvec = embed_single(query)
    # Tenant filter is pushed INTO the vector query (review fix). It used to be
    # applied only after the global top-K came back, so a tenant whose cases
    # were not among the K nearest vectors of ALL tenants got an empty result
    # even though it had relevant cases — silently disabling reuse for small
    # projects. The post-filter below stays as defence in depth.
    where = None
    # A blank id means "unattributed vectors" — and older vectors have NO
    # project_id key at all, which a Chroma `where` cannot match. Callers that
    # include "" (library-level dedup, Scenario-to-Flow) therefore keep the
    # post-filter below as their only filter; real project ids are pushed down.
    if allowed_project_ids is not None and "" not in allowed_project_ids:
        ids = sorted(allowed_project_ids)
        where = {"project_id": ids[0]} if len(ids) == 1 else {"project_id": {"$in": ids}}
    # Over-fetch, then re-rank with keyword overlap and optional module filter
    raw = search(COLLECTION_KG_TC, qvec, n_results=max(limit * 4, 40), filters=where)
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
        if allowed_project_ids is not None and meta.get("project_id", "") not in allowed_project_ids:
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
