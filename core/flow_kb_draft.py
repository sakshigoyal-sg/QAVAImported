"""
Wave 3 Packet 3.10 (ADR-071, amended ADR-072) — draft a flow's steps from
one or more existing KB test cases, so a user can type a business-process
name or a chained description ("Order to Cash", "Create Requisition",
"create sales order, approve sales order, ship, ship confirm, receive,
create invoice, create AR and general entry") instead of hand-typing every
step. A multi-clause description is split and matched clause-by-clause
(ADR-072) — a whole multi-module process has no single matching KB test
case, so searching it as one string previously fell back to whatever
scored highest on incidental keyword overlap, sometimes something entirely
unrelated to any of the described steps.

Grounding rule, same as every other knowledge-layer feature in this repo
(CLAUDE.md's Knowledge Layer operating rules): never invent step content.
This module only ever reshapes text that already exists in
`kb_tc_index.steps_text` (core/database.py::index_test_cases_sync's own
" | "-joined, "action → expected_result"-per-step encoding) — it does not
call an LLM and does not fabricate a locator, a value, or an outcome that
wasn't already in the matched test case. The one piece of judgment this
module makes is which fixed automation/executable_step.py action a piece
of free-text prose most likely corresponds to — a deterministic keyword
heuristic, not a generative guess — and that guess is always surfaced as a
DRAFT a human must review/edit before the version can ever be submitted
(update_draft_content only accepts writes while status='DRAFT').

Because KB steps carry no real locator (test_generator.py's steps are
prose describing intent, e.g. "Navigate to Suppliers Work Area Overview
page.", never a CSS selector), this module maps `target` to that prose
description verbatim — a placeholder for the human to replace with a real
locator or an Object Repository reference (Packet 3.3), not a working
locator itself. This is intentionally the same posture Packet 3.3's own
object model already established: locator resolution is a human step.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional


# Splits a multi-step business-process description ("create sales order,
# approve sales order, ship, ship confirm, receive, create invoice, create
# AR and general entry") into individual steps. A real end-to-end process
# like Order-to-Cash spans several distinct KB test cases (one per module —
# Order Management, Shipping, Receivables, GL); searching the whole sentence
# as one query has no single matching test case to find and previously fell
# back to whatever scored highest on incidental word overlap, sometimes
# something completely unrelated (a real reported failure). Splitting first
# means each clause gets its own focused, single-topic search.
_CLAUSE_SPLIT_RE = re.compile(r",|;|\band\b", re.IGNORECASE)

# Ordered (keyword, action) pairs — first match wins. Checked against the
# lowercased leading text of a KB step's free-text action description.
# "click" is the deliberate fallback for anything not matched below: it's
# the single most common concrete UI interaction in Oracle Redwood test
# steps, so a wrong guess here is the cheapest one for a human to correct
# during review (change one dropdown), rather than defaulting to something
# that reads as more confident than it is.
_ACTION_KEYWORDS: List[tuple] = [
    ("navigate", "navigate"), ("go to", "navigate"), ("open ", "navigate"),
    ("select", "select"), ("choose", "select"), ("pick ", "select"),
    ("enter", "fill"), ("type ", "fill"), ("input", "fill"), ("fill", "fill"),
    ("search", "search"), ("look up", "search"), ("query", "search"),
    ("wait", "wait_for"),
    ("verify", "assert_text"), ("confirm", "assert_text"), ("check ", "assert_text"),
    ("validate", "assert_text"), ("ensure", "assert_text"), ("assert", "assert_text"),
]

# Within the "assert" keyword family above, prefer assert_visible when the
# expected-result text itself talks about visibility/presence rather than a
# specific value — still a keyword rule, not a generative one.
_VISIBILITY_MARKERS = ("displayed", "visible", "appears", "shown", "loads")

# core.database.search_test_cases_sync scores by plain per-word substring
# overlap against tc_name/process_name/search_blob — no phrase-level bonus,
# no penalty for a test case that's about configuring/enabling a setting
# rather than performing the actual business transaction. That's tuned for
# its other caller (core/knowledge_base.py's KB-reuse decision, which cares
# about topical similarity), but it's the wrong bias for drafting a runnable
# flow: a config/setup test case ("Configure Custom Qualifiers in Customer
# Program Eligibility Rules...") produces steps like "toggle a setting" that
# are worthless as an automation flow, even when it out-scores the real
# "Create Sales Order" case on raw word overlap (e.g. "Sales Orders" in its
# title matches "sales"/"order" too). Re-ranked here, not in the shared
# function, so this bias only applies to flow drafting and never touches
# the KB-reuse decision path.
_CONFIGURATION_MARKERS = (
    "configure", "configuration", "setup", "set up", "enable ", "opt-in", "opt‑in",
    "eligibility rule", "feature management", "toggle", "activate feature",
)


def _is_configuration_flavored(tc_name: str, process_name: str) -> bool:
    probe = f"{tc_name} {process_name}".lower()
    return any(m in probe for m in _CONFIGURATION_MARKERS)


def _rerank_for_flow_drafting(hits: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    """Re-orders search_test_cases_sync's hits for flow-drafting fitness.
    Deterministic, explainable, no scoring model: (1) an exact full-phrase
    match of the query against tc_name goes first — the strongest possible
    signal that this candidate IS the process being asked for; (2) unless
    the query itself is asking about configuration, configuration-flavored
    candidates are pushed to the end rather than dropped (a config test
    case is still a better draft than no draft at all if it's the only
    match). Stable otherwise — preserves search_test_cases_sync's own
    relative ordering within each bucket."""
    query_l = query.strip().lower()
    query_wants_configuration = any(m.strip() in query_l for m in _CONFIGURATION_MARKERS)

    exact_phrase, config_flavored, rest = [], [], []
    for h in hits:
        tc_name_l = (h.get("tc_name") or "").lower()
        proc_l = (h.get("process_name") or "").lower()
        if query_l and query_l in tc_name_l:
            exact_phrase.append(h)
        elif not query_wants_configuration and _is_configuration_flavored(tc_name_l, proc_l):
            config_flavored.append(h)
        else:
            rest.append(h)
    return exact_phrase + rest + config_flavored


# core.database.search_test_cases_sync drops any word of length <= 3 as
# stopword-style noise (see its own `len(w) > 3` filter) — fine for prose,
# but it silently guts a clause like "create AR" down to just "create"
# (AR is 2 chars), losing the one word that actually carried the meaning.
# Expanding well-known standard Oracle abbreviations to their full term
# BEFORE searching keeps the query's real content intact without touching
# the shared search function (used elsewhere with different tuning needs).
# This is normalization of standard terminology, not invented content —
# same "never invent" rule as the rest of this module, just applied to the
# query text instead of the matched result.
_ABBREVIATION_EXPANSIONS = {
    "ar": "accounts receivable", "ap": "accounts payable",
    "gl": "general ledger", "po": "purchase order",
}


def _expand_abbreviations(clause: str) -> str:
    words = clause.split()
    expanded = [_ABBREVIATION_EXPANSIONS.get(w.strip(".,;:").lower(), w) for w in words]
    return " ".join(expanded)


def _map_action(raw_action: str, raw_expected: str) -> str:
    lowered = raw_action.strip().lower()
    for keyword, action in _ACTION_KEYWORDS:
        if keyword in lowered:
            if action == "assert_text" and any(m in raw_expected.lower() for m in _VISIBILITY_MARKERS):
                return "assert_visible"
            return action
    return "click"


def parse_steps_text(steps_text: str) -> List[Dict[str, str]]:
    """Reverses core/database.py::index_test_cases_sync's own encoding
    (`f"{action} → {expected_result}"` entries joined by " | "). Returns
    [] for empty/malformed input rather than raising — a KB row with no
    parseable steps_text just yields an empty draft, not a crash."""
    if not steps_text or not steps_text.strip():
        return []
    parsed = []
    for chunk in steps_text.split(" | "):
        if "→" not in chunk:
            continue
        raw_action, _, raw_expected = chunk.partition("→")
        parsed.append({"raw_action": raw_action.strip(), "raw_expected": raw_expected.strip()})
    return parsed


def _find_one_match(clause: str, module: str, project_id: str) -> Optional[Dict[str, Any]]:
    """Single-clause version of the old whole-query search: best-matching
    KB test case for one focused business action, or None.

    Deliberately does NOT try to avoid repeating a tc_name an earlier
    clause in the same draft already matched — that was tried and reverted
    (see ADR-072): excluding an already-used candidate just pushed weaker
    clauses onto the NEXT-best-scoring candidate, which for a generic
    "approve sales order" query landed on "Cancel Sales Order" — an
    opposite-meaning match that's a worse, subtler failure than an obvious
    duplicate. A duplicate step is honest ("KB has nothing more specific
    for this clause in this module") and easy to spot on review; a
    same-shaped-but-wrong-verb match is not."""
    expanded = _expand_abbreviations(clause)
    # VAPT-006: scope is part of the SQL WHERE (core/kb_scoped_queries.py,
    # STRICT) — only this project's rows plus shared global/infobeans rows,
    # never another tenant's or a quarantined legacy row.
    from core.kb_scoped_queries import STRICT, search_test_cases
    hits = search_test_cases(expanded, module=module, limit=15, project_id=project_id, mode=STRICT)
    if not hits:
        return None
    hits = _rerank_for_flow_drafting(hits, expanded)

    # Walk the re-ranked list for the first candidate with real, parseable
    # steps — a KB entry can have a matching name but no recorded steps
    # (e.g. a summary-only seed row); skipping it for the next candidate is
    # strictly better than either crashing or returning an empty draft.
    for candidate in hits:
        parsed = parse_steps_text(candidate.get("steps_text", ""))
        if parsed:
            return {"tc": candidate, "parsed": parsed}
    return None


def generate_flow_steps_from_kb(query: str, module: str = "",
                                project_id: Optional[object] = None) -> Optional[Dict[str, Any]]:
    """Finds the best-matching existing KB test case(s) for `query` and
    drafts flow steps from their recorded steps. Returns None if nothing
    matches at all — callers must treat that as "no draft available",
    never fall back to inventing content.

    `query` may describe one action ("Create Sales Order") or a chain of
    several ("create sales order, approve sales order, ship, ship confirm,
    receive, create invoice, create AR and general entry") — split into
    clauses on commas/semicolons/"and", each clause is searched and matched
    independently, and matched steps are concatenated in the order the
    clauses were typed. A clause with no match is skipped, not treated as a
    hard failure, so a partially-covered process still drafts what KB
    actually has rather than refusing the whole request.

    Synchronous (matches core.database's other `*_sync` KB-index functions)
    — callers running inside an async route should wrap this in
    asyncio.to_thread if called from a hot path, though the SQLite read
    here is small and fast enough not to require it for a one-shot user
    action."""
    # VAPT-006: `project_id` is the route's already-verified project. No
    # project -> no draft (fail closed, as retrieve_relevant_test_cases does).
    pid = str(project_id).strip() if project_id not in (None, "") else ""
    if not pid:
        return None
    clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(query) if c.strip()]
    if not clauses:
        return None

    matched: List[Dict[str, str]] = []
    steps: List[Dict[str, str]] = []
    for clause in clauses:
        found = _find_one_match(clause, module, pid)
        if not found:
            continue
        tc = found["tc"]
        matched.append({
            "clause": clause, "tc_name": tc.get("tc_name", ""),
            "process_name": tc.get("process_name", ""), "module": tc.get("module", ""),
        })
        steps.extend(
            {
                "action": _map_action(p["raw_action"], p["raw_expected"]),
                "target": p["raw_action"],
                "value": "",
                "expected": p["raw_expected"],
            }
            for p in found["parsed"]
        )

    if not matched:
        return None

    return {
        "matched": matched,
        "matched_tc_name": ", ".join(m["tc_name"] for m in matched),
        "matched_process_name": matched[0]["process_name"],
        "matched_module": matched[0]["module"],
        "steps": steps,
    }
