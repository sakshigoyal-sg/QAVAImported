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
    hits = db.search_test_cases_sync(query, module=module, limit=5)
    if not hits:
        return None
    top = hits[0]
    parsed = parse_steps_text(top.get("steps_text", ""))
    if not parsed:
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
