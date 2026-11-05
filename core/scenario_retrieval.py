"""
Wave 3 Packet 3.11 (ADR-073) — per-action asset retrieval + contradiction
guard for Scenario-to-Flow.

For one interpreted scenario action (core/scenario_interpreter.py's
output), finds the best-matching existing KB test case, or reports a real
coverage gap (core/scenario_composer.py handles gap-filling — this module
never invents content, it only searches and validates).

Retrieval order, per the 8-seat architecture review's Decision 2: semantic
search (core/tc_semantic_index.py::semantic_tc_search, hybrid 82% embedding
/ 18% keyword, local, no API key) is tried first when the index is
populated (core/tc_semantic_index.py::get_index_stats() gate — the same
"semantic unavailable -> fall back" pattern core/knowledge_base.py::
find_match_for_requirement already uses), resolved back to the full KB row
via core.database.get_full_tc_by_name_sync. The keyword path
(core.database.search_test_cases_sync) always ALSO runs, independent of
whether semantic succeeded — it's the guaranteed fallback/safety net, not
a last resort only reached on semantic failure. Both candidate pools are
merged and re-ranked through the SAME hard contradiction guard below
before anything is returned as a match.

No new vector DB collection, no new graph DB — per CLAUDE.md's Knowledge
Layer non-goal and the review's Decision 6, this reuses core/tc_semantic_index.py's
existing `kg_test_cases` collection exactly as-is.

Tenant isolation (corrected 2026-11 review): this docstring used to claim
that kb_tc_index and the kg_test_cases collection "carry no project_id column
at all", so nothing here could leak project-owned data. That stopped being true
with G1-1 — kb_tc_index rows carry kb_project_id/kb_scope_level/
kb_provenance_status and every vector carries project_id metadata — and this
module kept returning ANY tenant's steps and test data (the full kb_tc_index
row) into the caller's flow. It now uses core/kb_scoped_queries.py in TENANT
mode: a row/vector owned by a DIFFERENT project is never returned, while
unowned legacy/starter-library content stays available exactly as before
(STRICT mode would hide all of it, since every legacy row is quarantined —
making all flows GAPs is a product decision, not something to slip in here).
Anything that DOES need project scoping beyond that (an automation_objects
reference) is validated downstream in core/scenario_composer.py via the
existing core/automation_object_repository.py::validate_object_refs.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

import core.database as db
from core.flow_kb_draft import _expand_abbreviations, _is_configuration_flavored
from core.knowledge_base import KnowledgeBase

# Deterministic antonym-pair contradiction guard (8-seat review Decision 2
# / spec requirement). No structured field anywhere in the KB/KG schema
# encodes a business-action verb (confirmed during Packet A/B research —
# tc_type is a test-TECHNIQUE classification, Positive/Negative/Boundary,
# not action polarity), so this must be new, deterministic keyword logic —
# the exact pattern core/flow_kb_draft.py's _is_configuration_flavored
# already proved out and shipped this session, extended here to a full
# antonym table rather than one single marker set.
_ANTONYM_PAIRS: Dict[str, set] = {
    "APPROVE": {"CANCEL", "REJECT"}, "REJECT": {"APPROVE"}, "CANCEL": {"APPROVE"},
    "POST": {"REVERSE"}, "REVERSE": {"POST"},
    "CREATE": {"DELETE", "CANCEL"},
    "RECEIVE": {"RETURN"}, "RETURN": {"RECEIVE"},
    "SUBMIT": {"WITHDRAW"}, "WITHDRAW": {"SUBMIT"},
}

# Marker words in a candidate's tc_name/process_name that signal it's
# ABOUT the antonym action — e.g. requested_action=APPROVE, antonym=CANCEL,
# markers=("cancel",) catch "Cancel Sales Order". Kept separate from the
# _ANTONYM_PAIRS keys themselves since a marker can differ from the enum
# spelling (REJECT -> "reject"/"rejected"/"disapprove").
_ANTONYM_MARKERS: Dict[str, tuple] = {
    "CANCEL": ("cancel", "cancelled", "canceled"),
    "REJECT": ("reject", "rejected", "disapprove"),
    "APPROVE": ("approve", "approved"),
    "REVERSE": ("reverse", "reversed", "reversal"),
    "POST": ("post ", "posted", "posting"),
    "DELETE": ("delete", "deleted", "remove"),
    "RETURN": ("return", "returned"),
    "RECEIVE": ("receive", "received", "receipt"),
    "WITHDRAW": ("withdraw", "withdrawn"),
    "SUBMIT": ("submit", "submitted"),
}

MODIFY_THRESHOLD = KnowledgeBase.MODIFY_THRESHOLD  # 0.40 — reused, not reinvented


def contradiction_guard(candidate_tc_name: str, candidate_process_name: str, requested_action: str) -> bool:
    """True if the candidate is SAFE (no detected contradiction) for the
    requested action. False means "reject this candidate outright,
    regardless of its search score" — a wrong-polarity match must never
    be silently accepted just because it scored well on shared nouns
    (the exact, already-documented failure mode in ADR-072: "approve"
    matched "Cancel Sales Order")."""
    antonyms = _ANTONYM_PAIRS.get(requested_action.upper())
    if not antonyms:
        return True
    probe = f"{candidate_tc_name} {candidate_process_name}".lower()
    for antonym in antonyms:
        for marker in _ANTONYM_MARKERS.get(antonym, ()):
            # Word-boundary match, not a naive substring `in` check — the
            # same bug class fixed in core/scenario_interpreter.py this
            # packet (e.g. a plain substring check on "post " would match
            # inside "Outpost Order", a false positive this table must
            # never produce).
            if re.search(r"\b" + re.escape(marker.strip()) + r"\b", probe):
                return False
    return True


def _semantic_candidates(query: str, module: str, project_id=None) -> List[Dict[str, Any]]:
    try:
        from core.tc_semantic_index import get_index_stats, semantic_tc_search
        from core.kb_scoped_queries import get_full_tc_by_name, TENANT
        if get_index_stats().get("indexed_test_cases", 0) <= 0:
            return []
        # Vectors of this project plus unattributed (library-level) ones; never
        # another tenant's.
        allowed = [""] + ([str(project_id)] if project_id not in (None, "") else [])
        hits = semantic_tc_search(query, limit=5, module=module or None,
                                  min_similarity=MODIFY_THRESHOLD, caller_project_id=allowed)
    except Exception:
        # Fails open, same posture as every other semantic_tc_search caller
        # in this codebase — never lets an embedding/ChromaDB hiccup break
        # retrieval, since the keyword path always runs regardless.
        return []
    resolved = []
    for hit in hits:
        full = get_full_tc_by_name(hit["tc_name"], hit.get("module") or module,
                                   project_id=project_id, mode=TENANT)
        if full:
            full = dict(full)
            full["_score"] = hit["score"]
            full["_source"] = "semantic"
            resolved.append(full)
    return resolved


_STOPWORDS = {"the", "and", "for", "are", "that", "this", "with", "from", "have"}


def _content_words(text: str) -> set:
    return {w.lower().strip(".,;:()\"'") for w in text.split()
            if len(w.strip(".,;:()\"'")) > 3 and w.lower() not in _STOPWORDS}


def _keyword_candidates(query: str, module: str, business_object: str, project_id=None) -> List[Dict[str, Any]]:
    """search_test_cases_sync scores by ANY word overlap, including the
    action verb itself ("create"/"approve"/...) — with a large real KB
    this means a query like "create nonexistent widget xyz123" still
    matches "Create Sales Order" purely because both share the verb
    "create", with ZERO evidence the match is actually about the right
    business object. Found via this packet's own test suite: a seeded
    single-TC database made this trivially reproducible, and it's exactly
    the "never silently accept a weak match" failure the spec calls out.
    Fix: require at least one CONTENT word from business_object (not the
    verb) to appear in the candidate's own text — a genuine, if minimal,
    floor. If business_object contributes zero content words at all (rare,
    e.g. a one-word object below the length filter), the floor can't be
    evaluated meaningfully, so it's skipped rather than blocking
    everything."""
    from core.kb_scoped_queries import search_test_cases, TENANT
    hits = search_test_cases(query, module=module, limit=5, project_id=project_id, mode=TENANT)
    required = _content_words(business_object)
    out = []
    for h in hits:
        if required:
            probe = f"{h.get('tc_name', '')} {h.get('search_blob', '')}".lower()
            if not any(w in probe for w in required):
                continue
        h = dict(h)
        h["_score"] = 0.0  # keyword path carries no comparable 0-1 score; treated as a floor-level signal only
        h["_source"] = "keyword"
        out.append(h)
    return out


def retrieve_for_action(action: Dict[str, Any], project_id: int) -> Dict[str, Any]:
    """Returns {status: 'MATCHED'|'GAP', match: dict|None, alternatives:
    [...], reasons: [...]}. `match`, when present, is the full kb_tc_index
    row (steps_text etc.) plus `_score`/`_source`. Never silently accepts
    a weak or contradiction-flagged candidate — those are demoted to
    `alternatives` (visible, not hidden) and the action is reported GAP.

    Known limitation, found while testing this against real data: a
    semantic hit is resolved back to a full row purely by tc_name+module
    (get_full_tc_by_name_sync) — if the ChromaDB `kg_test_cases` collection
    and `kb_tc_index` ever drift out of sync (a stale embedded entry whose
    SQLite row was since deleted, but a DIFFERENT row happens to share its
    name), that resolved row could outrank an objectively better keyword
    match, since keyword candidates carry a fixed 0.0 `_score` and always
    lose a score-based sort to any real semantic score. Not a risk in this
    codebase's actual deployment (both stores are built from the same
    ingestion pipeline and stay in sync), but worth knowing if this
    function's own test suite ever behaves surprisingly against a real,
    populated environment."""
    business_object = action.get("business_object", "")
    verb = action.get("action", "")
    module = action.get("module", "")
    query = _expand_abbreviations(f"{verb} {business_object}".strip())

    semantic = _semantic_candidates(query, module, project_id)
    keyword = _keyword_candidates(query, module, business_object, project_id)

    # Merge: semantic candidates first (real primary signal per Decision 2
    # when available), keyword candidates appended and de-duplicated by
    # tc_name — a keyword hit already surfaced semantically isn't repeated.
    seen_names = set()
    merged: List[Dict[str, Any]] = []
    for c in semantic + keyword:
        name = c.get("tc_name", "")
        if name and name not in seen_names:
            seen_names.add(name)
            merged.append(c)

    reasons: List[str] = []
    safe: List[Dict[str, Any]] = []
    alternatives: List[Dict[str, Any]] = []

    for c in merged:
        tc_name = c.get("tc_name", "")
        process_name = c.get("process_name", "")
        if not contradiction_guard(tc_name, process_name, verb):
            reasons.append(f"'{tc_name}' rejected: contradicts requested action {verb} (opposite-meaning match)")
            alternatives.append(c)
            continue
        if not _is_configuration_flavored(tc_name, process_name):
            safe.append(c)
        elif verb.upper() not in ("CONFIGURE", "VALIDATE"):
            reasons.append(f"'{tc_name}' de-prioritized: configuration/setup case for a transactional action")
            alternatives.append(c)
        else:
            safe.append(c)

    if not safe:
        return {"status": "GAP", "match": None, "alternatives": alternatives, "reasons": reasons or ["no safe candidate found"]}

    # Prefer the highest semantic score among safe candidates; keyword-only
    # (_score=0.0) candidates are only chosen when nothing semantic
    # qualified — this is what makes semantic a real primary signal rather
    # than a tiebreak, while keyword still guarantees SOME answer.
    safe.sort(key=lambda c: c.get("_score", 0.0), reverse=True)
    best = safe[0]
    if best.get("_score", 0.0) < MODIFY_THRESHOLD and best.get("_source") != "keyword":
        alternatives.append(best)
        return {"status": "GAP", "match": None, "alternatives": alternatives, "reasons": reasons + ["best candidate below MODIFY_THRESHOLD"]}

    return {
        "status": "MATCHED",
        "match": best,
        "alternatives": safe[1:] + alternatives,
        "reasons": reasons,
    }
