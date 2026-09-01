"""
Wave 3 Packet 3.11 (ADR-073) — Scenario Interpreter.

Converts a free-text Oracle business-scenario description ("Create GL
journal and post it", "P2P from requisition to AP invoice") into
structured intent: {scenario_name, process, modules[], actions[...],
assumptions[], unresolved_terms[]}.

Deterministic-first, per the 8-seat architecture review (Decision 3):
normalization, compound-action splitting, business-action-verb extraction,
and process/module resolution against data/oracle_taxonomy.json and
data/oracle_module_registry.json ALWAYS run and are the ground truth. An
optional LLM assist may later refine scenario_name/summary and help
interpret genuinely ambiguous free text, but its output must always be
re-validated through the same deterministic resolver before use — it can
propose, never insert an ungoverned name (CLAUDE.md operating rule 2).
This packet ships the deterministic path only (Packet A's exit proof is
entirely deterministic-only tests); the LLM-assist hook is a documented,
explicit no-op for now — see interpret_scenario()'s docstring.

NEW business-action vocabulary (ScenarioAction) is deliberately separate
from automation/executable_step.py's ACTIONS — that is a closed, lower-
level UI-interaction vocabulary (click/fill/navigate/...) validated at
ExecutableStep construction and used by the real execution runtime
(core/flow_execution_engine.py). ScenarioAction is a business-action
classification (CREATE/APPROVE/POST/...) used only during interpretation,
never passed directly to ExecutableStep.

Known taxonomy caveat, found during this packet's own research and
handled explicitly rather than silently mismatched: data/oracle_taxonomy.json
defines its OWN "P2P" code for "Plan to Perform" — NOT the common industry
meaning "Procure-to-Pay" a user typing "P2P from requisition to AP invoice"
almost certainly means (that scenario's own business objects — requisition,
AP invoice — are procurement vocabulary, not performance-management
vocabulary). Resolving a bare "P2P" token blindly against this taxonomy
would silently assert the wrong process, violating CLAUDE.md operating
rule 2 ("never invent... resolve against the taxonomy first" — resolving
to something the taxonomy technically contains, but that contradicts the
sentence's own evidence, is exactly the "invent a plausible-sounding but
wrong answer" failure that rule exists to prevent). See
_resolve_process()'s handling of the P2P ambiguity below.
"""
from __future__ import annotations

import difflib
import json
import re
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.flow_kb_draft import _ABBREVIATION_EXPANSIONS, _CLAUSE_SPLIT_RE

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Loaded once at import time — both files are small, static, governed
# reference data (Tier 3 per docs/KNOWLEDGE_SOURCES.md), not per-request I/O.
# Defensive try/except matches the established pattern in
# core/impact_analyzer.py's equivalent loader — a restructured/corrupted
# data file must degrade this module to "nothing resolves" (still usable,
# every action just lands in unresolved_terms) rather than taking down
# app startup / test collection at import time.
try:
    with open(_DATA_DIR / "oracle_taxonomy.json", encoding="utf-8") as _f:
        _TAXONOMY: Dict[str, Any] = json.load(_f)
except Exception:
    _TAXONOMY = {}

try:
    with open(_DATA_DIR / "oracle_module_registry.json", encoding="utf-8") as _f:
        _MODULE_REGISTRY: Dict[str, Any] = json.load(_f)
except Exception:
    _MODULE_REGISTRY = {}

_MODULE_ALIAS_INDEX: Dict[str, str] = _MODULE_REGISTRY.get("alias_index", {})
_KNOWN_MODULE_NAMES: List[str] = sorted(_MODULE_REGISTRY.get("modules", {}).keys())

# Process-code -> canonical L0 process name, straight from the taxonomy
# (e.g. "O2C" -> "Order to Cash"). "P2P" is deliberately excluded here —
# see _resolve_process()'s dedicated handling.
_PROCESS_CODES: Dict[str, str] = {
    v.get("code", "").upper(): k for k, v in _TAXONOMY.items() if v.get("code") and k != "Plan to Perform"
}
_PROCESS_NAMES_LOWER: Dict[str, str] = {k.lower(): k for k in _TAXONOMY.keys()}

# Vocabulary for fuzzy typo correction: real governed terms only (L3 leaf
# phrases + module alias keys) — a correction target is never invented,
# only ever a term that already exists in this codebase's own governed data.
_L3_LEAF_WORDS: set = set()
for _l0data in _TAXONOMY.values():
    for _l1data in _l0data.get("l1s", {}).values():
        for _l3list in _l1data.values():
            for _l3 in _l3list:
                _L3_LEAF_WORDS.update(w.lower() for w in re.findall(r"[a-zA-Z]+", _l3))
_CORRECTION_VOCAB: set = _L3_LEAF_WORDS | set(_MODULE_ALIAS_INDEX.keys()) | {
    w for name in _KNOWN_MODULE_NAMES for w in name.lower().split()
}
# Words too short/common to safely fuzzy-correct (a 3-letter word has too
# many equally-plausible near neighbors — "gl" already handled by
# abbreviation expansion, not fuzzy correction).
_MIN_FUZZY_WORD_LEN = 5


class ScenarioAction(str, Enum):
    CREATE = "CREATE"
    SUBMIT = "SUBMIT"
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    CANCEL = "CANCEL"
    POST = "POST"
    REVERSE = "REVERSE"
    SHIP = "SHIP"
    RECEIVE = "RECEIVE"
    INVOICE = "INVOICE"
    PAY = "PAY"
    VALIDATE = "VALIDATE"
    CONFIGURE = "CONFIGURE"
    OTHER = "OTHER"


# Ordered (keyword, action) pairs, first match wins — same style as
# core/flow_kb_draft.py's _ACTION_KEYWORDS, but a DIFFERENT vocabulary
# (business action, not UI interaction) for a different purpose (scenario
# intent extraction, not step-target mapping). More specific/compound
# keywords are listed before shorter ones they contain (e.g. "set up"
# before "set") so the first match is the most specific one.
_ACTION_VERB_KEYWORDS: List[tuple] = [
    ("approve", ScenarioAction.APPROVE),
    ("reject", ScenarioAction.REJECT),
    ("withdraw", ScenarioAction.CANCEL), ("cancel", ScenarioAction.CANCEL),
    ("reverse", ScenarioAction.REVERSE),
    ("post", ScenarioAction.POST),
    ("submit", ScenarioAction.SUBMIT),
    ("ship", ScenarioAction.SHIP),
    ("receive", ScenarioAction.RECEIVE), ("receipt", ScenarioAction.RECEIVE),
    ("invoice", ScenarioAction.INVOICE), ("bill", ScenarioAction.INVOICE),
    ("pay", ScenarioAction.PAY), ("payment", ScenarioAction.PAY),
    ("validate", ScenarioAction.VALIDATE), ("verify", ScenarioAction.VALIDATE), ("check", ScenarioAction.VALIDATE),
    ("set up", ScenarioAction.CONFIGURE), ("setup", ScenarioAction.CONFIGURE), ("configure", ScenarioAction.CONFIGURE),
    ("create", ScenarioAction.CREATE), ("add", ScenarioAction.CREATE), ("generate", ScenarioAction.CREATE),
]

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z']*")


def _fuzzy_correct_word(word: str) -> str:
    """Scoped, narrow typo correction — used ONLY inside module/process
    resolution (_resolve_module/_resolve_process), never applied to the
    general sentence text. This is deliberate: an earlier version of this
    function ran as a blanket pass over every word in the input, and
    "corrected" perfectly-spelled business words like "invoice" to
    "invoices" purely because the exact singular form wasn't itself in
    the narrow taxonomy/alias vocabulary — corrupting business_object/
    action text that must stay verbatim. Confining fuzzy correction to
    the one place it's actually needed (matching "genral ledger" against
    the real alias "general ledger") avoids that failure mode entirely:
    a wrong module-resolution guess is caught by requiring a high cutoff
    and is otherwise harmless (falls through to "no match"), whereas a
    wrong text-level correction silently corrupts what the rest of the
    pipeline reads as the user's own words."""
    core = re.sub(r"[^\w]", "", word).lower()
    if len(core) < _MIN_FUZZY_WORD_LEN or core in _CORRECTION_VOCAB:
        return core
    matches = difflib.get_close_matches(core, _CORRECTION_VOCAB, n=1, cutoff=0.84)
    return matches[0] if matches else core


def _expand_known_abbreviations(text: str) -> str:
    """Same abbreviation table core/flow_kb_draft.py uses for search
    queries, reused here (not duplicated) so "GL"/"AR"/"AP"/"PO" are
    understood the same way everywhere in this codebase. Exact dictionary
    lookup only — never fuzzy — so it's always a safe, lossless expansion."""
    words = text.split()
    return " ".join(_ABBREVIATION_EXPANSIONS.get(w.strip(".,;:").lower(), w) for w in words)


def _word_boundary_search(keyword: str, lowered_text: str) -> Optional[re.Match]:
    """Word-boundary match, not a naive substring `in`/`.find()` check.
    Regression guard for a real bug found while building this module:
    "pay" as a naive substring matched inside "payable" ("accounts
    PAYable"), and separately "oic" (an unrelated module alias, Oracle
    Integration Cloud) matched inside "inv-OIC-e" — both silently wrong.
    `\\b` boundaries make both impossible while still matching multi-word
    keywords like "set up" correctly (the internal space is itself a
    boundary)."""
    return re.search(r"\b" + re.escape(keyword) + r"\b", lowered_text)


def _extract_action_and_object(clause: str, allow_multi_verb: bool = True) -> tuple:
    """Returns (ScenarioAction, business_object_text, all_matched_verbs).

    `allow_multi_verb` controls whether MORE THAN ONE verb keyword found in
    the clause is treated as multiple sequenced actions. This must be
    False for a clause that was never split/merged (a single, originally-
    whole sentence fragment) — independent review found a real bug: a
    business-object NOUN that happens to share text with an action keyword
    ("the AP invoice", "the Payable department") was misread as a SECOND
    action verb, producing a spurious duplicate. True is only safe for a
    clause _split_clauses already identified as compound (built by
    deliberately joining 2+ originally-separate raw clauses, e.g. "create
    submit requisition" from "create and submit requisition") — there,
    multiple verbs really were intended.

    Business_object preserves the ORIGINAL case of the clause (a second
    bug independent review found: the previous version built it from
    clause.lower(), silently destroying identifiers like "Supplier
    XYZ-123"). Verb keywords are still matched case-insensitively and
    stripped via a case-insensitive regex, but everything else in the
    clause is returned exactly as typed."""
    lowered = clause.lower()
    found_verbs: List[tuple] = []  # [(match_start, keyword, ScenarioAction)]
    for keyword, action in _ACTION_VERB_KEYWORDS:
        m = _word_boundary_search(keyword, lowered)
        if m:
            found_verbs.append((m.start(), keyword, action))
    found_verbs.sort(key=lambda t: t[0])

    if not found_verbs:
        return None, clause.strip(), []

    if not allow_multi_verb:
        found_verbs = found_verbs[:1]

    # De-duplicate overlapping matches (e.g. "receive" also containing
    # "receipt"'s prefix) — keep first-encountered per distinct action.
    seen_actions = set()
    ordered_actions = []
    remainder = clause  # original case preserved
    for _idx, keyword, action in found_verbs:
        if action in seen_actions:
            continue
        seen_actions.add(action)
        ordered_actions.append((keyword, action))
        remainder = re.sub(r"\b" + re.escape(keyword) + r"\b", " ", remainder, count=1, flags=re.IGNORECASE)

    business_object = re.sub(r"\s+", " ", remainder).strip(" .,;:")
    return ordered_actions[0][1], business_object, ordered_actions


def _strip_all_verb_keywords(text: str) -> str:
    """Removes EVERY recognized action-verb keyword occurrence (not just
    the first), case-insensitively, returning whatever's left. Used only
    to decide whether an accumulated clause still has zero real business-
    object content during _split_clauses' merge-forward chaining — a
    single-verb-only check (allow_multi_verb=False) can't answer this on
    its own: "Create approve" would report obj="approve" (non-empty) and
    wrongly stop merging, when "approve" is itself just another
    unaccounted verb, not a real object. Never used for the final
    business_object emitted to a caller — that still goes through
    _extract_action_and_object with the correct allow_multi_verb flag."""
    lowered = text.lower()
    remainder = text
    for keyword, _action in _ACTION_VERB_KEYWORDS:
        if _word_boundary_search(keyword, lowered):
            remainder = re.sub(r"\b" + re.escape(keyword) + r"\b", " ", remainder, flags=re.IGNORECASE)
            lowered = remainder.lower()
    return re.sub(r"\s+", " ", remainder).strip(" .,;:")


def _split_clauses(text: str) -> List[tuple]:
    """Splits on commas/semicolons/"and" (core/flow_kb_draft.py's proven
    splitter), returning [(clause_text, is_compound), ...]. Repairs the
    one real failure mode splitting introduces: a bare-verb clause with no
    object ("create" from "create and submit requisition" splitting into
    ["create", "submit requisition"]) is not a usable standalone action —
    it is merged onto the FOLLOWING raw clause(s), chaining through any
    number of consecutive bare-verb fragments, until a clause with a real
    object (or no verb at all, e.g. "purchase order") is reached.

    Independent review found the original version merged blindly on
    "<=2 words", which (a) wrongly absorbed a legitimate, complete 2-word
    clause like "post it" — silently swallowing whatever clause came after
    it (real data loss: "email the finance team" vanished entirely in one
    test case) and (b) didn't chain, so 3+ consecutive bare verbs
    ("create and approve and submit the requisition") produced a
    still-broken result. This version decides "does this clause need
    merging" by actually attempting extraction (allow_multi_verb=False) on
    the ACCUMULATED text at each step: only merge while there is truly no
    business object left after removing whatever verb(s) matched so far —
    "post it" extracts POST with object "it" (non-empty) and stops
    immediately, never touching the next clause."""
    raw_clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(text) if c.strip()]
    repaired: List[tuple] = []
    i = 0
    while i < len(raw_clauses):
        accumulated = raw_clauses[i]
        compound = False
        while i + 1 < len(raw_clauses):
            _action, _obj, verbs = _extract_action_and_object(accumulated, allow_multi_verb=False)
            has_real_object = bool(_strip_all_verb_keywords(accumulated))
            needs_more = (not verbs) or (not has_real_object)
            if not needs_more:
                break
            i += 1
            accumulated = f"{accumulated} {raw_clauses[i]}"
            compound = True
        repaired.append((accumulated, compound))
        i += 1
    return repaired


def _resolve_module(text: str, require_multiword: bool = False) -> Optional[str]:
    """Resolves against data/oracle_module_registry.json's alias_index —
    the canonical, already-governed module-name resolver. Word-boundary
    matching (see _word_boundary_search's docstring for the real bug this
    fixes — a naive substring check on "oic" matched inside "invoice").
    Longest-alias-first so "accounts receivable" matches before a shorter
    alias would. Falls back to a scoped fuzzy per-word correction (see
    _fuzzy_correct_word) only if no exact/substring match is found at all —
    this is what makes "genral ledger" resolve to "General Ledger".

    `require_multiword`, when True, only accepts a multi-word alias/name
    match — a real bug found while wiring this into the full pipeline:
    "sales order" (an Order Management business object) contains the bare
    word "sales", which is ALSO a legitimate single-word module alias (the
    separate CX Sales module) — a naive word-boundary match on "sales"
    alone silently resolved the wrong module. When an explicit
    module_hint is available (interpret_scenario's caller already knows
    the right module — e.g. the Flow Builder page is scoped to it), only
    a genuinely strong multi-word signal should be allowed to override it;
    a common single word that also happens to be a module name should not."""
    lowered = text.lower()

    def _try(candidate_text: str) -> Optional[str]:
        for alias in sorted(_MODULE_ALIAS_INDEX.keys(), key=len, reverse=True):
            if require_multiword and len(alias.split()) == 1:
                continue
            if _word_boundary_search(alias, candidate_text):
                return _MODULE_ALIAS_INDEX[alias]
        for name in _KNOWN_MODULE_NAMES:
            if require_multiword and len(name.split()) == 1:
                continue
            if _word_boundary_search(name.lower(), candidate_text):
                return name
        return None

    found = _try(lowered)
    if found:
        return found

    corrected = " ".join(_fuzzy_correct_word(w) for w in _WORD_RE.findall(text))
    if corrected != lowered:
        return _try(corrected)
    return None


# Business objects whose presence strongly signals procurement (Purchasing/
# Payables) rather than performance/scheduling — used only to safely
# DISAMBIGUATE the P2P code collision below, never to invent a process name
# outside the taxonomy.
_PROCUREMENT_OBJECT_MARKERS = (
    "requisition", "purchase order", "supplier", "receipt", "payable", "invoice",
)


def _resolve_process(full_text: str) -> tuple:
    """Returns (process_name_or_None, assumption_note_or_None).
    Tries, in order: (1) an explicit L0 process name mentioned verbatim
    (e.g. "order to cash"); (2) a known process CODE token (O2C/R2R/S2P/...)
    — EXCEPT "P2P", which this taxonomy defines as "Plan to Perform" but
    which real users overwhelmingly mean as "Procure-to-Pay" (an industry-
    standard term this taxonomy does not contain as its own L0 entry). A
    bare "P2P" is never silently resolved either way — it's flagged as an
    assumption for human confirmation, disambiguated only by whether the
    sentence's own business objects look procurement-shaped."""
    lowered = full_text.lower()

    for name_lower, name in _PROCESS_NAMES_LOWER.items():
        if _word_boundary_search(name_lower, lowered):
            return name, None

    # Process codes like "P2P"/"O2C"/"R2R"/"S2P" contain a digit — a
    # letters-only regex here would never match them at all (a real bug
    # found while building this: it silently made the entire P2P
    # disambiguation path below dead code). Must allow digits.
    upper_tokens = {t.upper() for t in re.findall(r"\b[A-Za-z0-9]{2,5}\b", full_text)}

    if "P2P" in upper_tokens:
        looks_procurement = any(_word_boundary_search(m, lowered) for m in _PROCUREMENT_OBJECT_MARKERS)
        if looks_procurement:
            return None, (
                "'P2P' was mentioned but is ambiguous: this taxonomy's own P2P code means "
                "'Plan to Perform', not the common industry 'Procure-to-Pay' — the scenario's "
                "own wording (requisition/supplier/invoice-shaped) suggests Procure-to-Pay, "
                "which has no exact L0 entry in data/oracle_taxonomy.json (closest: 'Source to "
                "Pay'). Left unresolved rather than guessed — please confirm the intended process."
            )
        return None, (
            "'P2P' was mentioned but is ambiguous between this taxonomy's own 'Plan to Perform' "
            "code and the common industry 'Procure-to-Pay' meaning — left unresolved rather than "
            "guessed; please confirm the intended process."
        )

    for token in upper_tokens:
        if token in _PROCESS_CODES:
            return _PROCESS_CODES[token], None

    return None, None


def interpret_scenario(
    user_text: str,
    project_id: int,
    module_hint: Optional[str] = None,
    release: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministic scenario interpretation — see module docstring for the
    full design and why an LLM is not required for this to return a usable
    result. `project_id`/`release` are accepted for the eventual LLM-assist
    hook and to match the spec's function signature; unused by the
    deterministic path itself (no project-scoped data is read here — see
    core/scenario_retrieval.py for where project scoping actually matters)."""
    # Abbreviation expansion is an exact, lossless dictionary lookup — safe
    # to apply everywhere. Fuzzy typo correction is deliberately NOT run
    # here (see _fuzzy_correct_word's docstring) — it stays scoped inside
    # module/process resolution only, so business_object/action text is
    # always exactly what the user typed (plus known abbreviations spelled
    # out), never silently rewritten toward an unrelated close word.
    normalized = _expand_known_abbreviations(user_text)
    clauses = _split_clauses(normalized)
    raw_clauses = _split_clauses(user_text)  # for original_text, pre-abbreviation-expansion

    actions: List[Dict[str, Any]] = []
    unresolved_terms: List[str] = []
    modules_seen: List[str] = []
    sequence = 1

    for i, (clause, is_compound) in enumerate(clauses):
        raw_clause = raw_clauses[i][0] if i < len(raw_clauses) else clause
        _first_action, business_object, ordered_verbs = _extract_action_and_object(
            clause, allow_multi_verb=is_compound,
        )
        module = _resolve_module(clause, require_multiword=bool(module_hint)) or module_hint
        if module and module not in modules_seen:
            modules_seen.append(module)

        if not ordered_verbs:
            unresolved_terms.append(raw_clause)
            continue

        for _keyword, action in ordered_verbs:
            actions.append({
                "sequence": sequence,
                "action": action.value,
                "business_object": business_object or clause.strip(),
                "module": module or "",
                "original_text": raw_clause,
                "confidence": 0.9 if module else 0.6,
            })
            sequence += 1

    process, process_assumption = _resolve_process(normalized)
    assumptions: List[str] = []
    if process_assumption:
        assumptions.append(process_assumption)
    if not modules_seen and module_hint:
        modules_seen.append(module_hint)
    if not modules_seen:
        assumptions.append("No module could be confidently resolved from the scenario text or module_hint.")

    scenario_name = process or (actions[0]["business_object"].title() if actions else user_text.strip()[:60])

    return {
        "scenario_name": scenario_name,
        "process": process,
        "modules": modules_seen,
        "actions": actions,
        "assumptions": assumptions,
        "unresolved_terms": unresolved_terms,
    }
