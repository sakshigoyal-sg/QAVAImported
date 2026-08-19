"""
Wave 3 Packet 3.10 (ADR-071) — draft a flow's steps from an existing KB
test case, so a user can type a business-process name ("Order to Cash",
"Create Requisition") instead of hand-typing every step.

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

from typing import Any, Dict, List, Optional

import core.database as db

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


def generate_flow_steps_from_kb(query: str, module: str = "") -> Optional[Dict[str, Any]]:
    """Finds the best-matching existing KB test case for `query` (a
    business-process name/description, e.g. "Order to Cash") and drafts
    flow steps from its recorded steps. Returns None if nothing matches —
    callers must treat that as "no draft available", never fall back to
    inventing content. Synchronous (matches core.database's other
    `*_sync` KB-index functions) — callers running inside an async route
    should wrap this in asyncio.to_thread if called from a hot path, though
    the SQLite read here is small and fast enough not to require it for a
    one-shot user action."""
    hits = db.search_test_cases_sync(query, module=module, limit=15)
    if not hits:
        return None
    hits = _rerank_for_flow_drafting(hits, query)

    # Walk the re-ranked list for the first candidate with real, parseable
    # steps — a KB entry can have a matching name but no recorded steps
    # (e.g. a summary-only seed row); skipping it for the next candidate is
    # strictly better than either crashing or returning an empty draft.
    top = None
    parsed: List[Dict[str, str]] = []
    for candidate in hits:
        candidate_parsed = parse_steps_text(candidate.get("steps_text", ""))
        if candidate_parsed:
            top, parsed = candidate, candidate_parsed
            break
    if top is None:
        return None

    steps = [
        {
            "action": _map_action(p["raw_action"], p["raw_expected"]),
            "target": p["raw_action"],
            "value": "",
            "expected": p["raw_expected"],
        }
        for p in parsed
    ]
    return {
        "matched_tc_name": top.get("tc_name", ""),
        "matched_process_name": top.get("process_name", ""),
        "matched_module": top.get("module", ""),
        "steps": steps,
    }
