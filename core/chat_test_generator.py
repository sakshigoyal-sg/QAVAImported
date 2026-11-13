"""
Scoped, on-demand test-case generation for the conversational test-gen chat.

Unlike core/test_generator.py::generate_test_cases() (the batch orchestrator,
which chunks and dispatches across an ENTIRE extracted requirements set), this
module generates for exactly one requested scope per call — "all FRs",
"one business process", "N more cases of one type for one FR", or "redo this
with feedback" — driven by a single chat turn. It calls
generate_test_cases_for_chunk() directly, once, rather than going through the
batch orchestrator's chunking/dispatch machinery.

KB grounding (reuse against the existing validated library, or few-shot
context from it when nothing reuses cleanly) — see _hydrate_kb_hits below.
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)


import re

# Release-impact-derived KB entries were saved with a leading "[26A] " style
# marker baked into tc_name (e.g. "[26A] General Ledger — Advanced Event
# Model Configuration..."). Strip it from every display name at the export
# boundary and surface it as its own field instead — the release matters for
# internal tracking, not as noise on every reviewer-facing test case title.
_RELEASE_TAG_RE = re.compile(r"^\s*\[(\d{2}[A-D])\]\s*", re.IGNORECASE)

# Below this many parsed steps, a KB entry is too thin to trust either as a
# reuse candidate or as a "write steps like this" grounding example — a
# 1-2-step KB case would just propagate the same collapsed-step problem this
# module exists to fix.
_MIN_KB_STEPS = 3


def _strip_release_tag(tc_name: str):
    """Returns (clean_name, tag_or_none)."""
    if not tc_name:
        return tc_name, None
    m = _RELEASE_TAG_RE.match(tc_name)
    if not m:
        return tc_name, None
    return _RELEASE_TAG_RE.sub("", tc_name, count=1), m.group(1).upper()


def _hydrate_kb_hits(hits: list, project_id: Optional[object] = None) -> list:
    """KnowledgeBase.retrieve_relevant_test_cases() (semantic search) only
    returns shallow metadata — tc_name/module/test_type/relevance, no steps
    at all. This was the real cause of both the missing-detail and the
    collapsed-step symptoms: the chat feature's "kb_reuse" path was handing
    out cases with no step data to reuse, and generate_for_scope/
    generate_without_inventory's fresh-generation calls passed kb_block=""
    unconditionally, so the model never saw a single one of the ~2600 real
    cases in the library as a style/detail reference — it was writing every
    case from nothing.

    get_full_tc_by_name_sync (core/database.py) resolves a hit back to its
    full kb_tc_index row (steps_text, preconditions, expected_result,
    test_data_raw) — the same resolution the batch flow's KB match engine
    (KnowledgeBase.find_match_for_requirement) already does before handing a
    case to the AI. This applies that same resolution here. Hits that don't
    resolve, or resolve too thin to trust (see _MIN_KB_STEPS), are dropped
    rather than kept — nothing usable either to reuse or to ground with.

    Also strips any embedded release tag from tc_name here (see
    _strip_release_tag) — doing it at the hydration boundary means every
    downstream consumer gets a clean name automatically, including the
    few-shot grounding text handed to the model (_build_similar_tc_context
    reads these same dicts directly), so the model isn't shown "[26A] "-
    prefixed examples to imitate in fresh generations either."""
    # VAPT-006: resolve by name INSIDE the caller's scope (kb_scoped_queries,
    # STRICT). The unscoped lookup returned the newest same-named row from
    # ANY tenant (or a quarantined legacy row), so a correctly scoped
    # semantic hit was hydrated with another project's steps and test data.
    # No project -> nothing (fail closed, like retrieve_relevant_test_cases).
    from core.kb_scoped_queries import STRICT, get_full_tc_by_name
    pid = str(project_id).strip() if project_id not in (None, "") else ""
    if not pid:
        return []
    hydrated = []
    for h in hits:
        full = get_full_tc_by_name(h.get("tc_name", ""), h.get("module", ""),
                                   project_id=pid, mode=STRICT)
        if not full or not full.get("steps_text"):
            continue
        step_count = len([p for p in full["steps_text"].split(" | ") if p.strip()])
        if step_count < _MIN_KB_STEPS:
            continue
        clean_name, tag = _strip_release_tag(full.get("tc_name", ""))
        full["tc_name"] = clean_name
        full["release_tag"] = tag or full.get("release", "")
        full["relevance"] = h.get("relevance", 0)
        hydrated.append(full)
    return hydrated


def _full_row_to_tc(full: dict) -> dict:
    """Convert a hydrated kb_tc_index row (raw DB column names: tc_type,
    steps_text) into the normalized tc shape the rest of this module and the
    export builder expect (test_type, steps as a list of step dicts)."""
    from .test_generator import _parse_steps_text
    return {
        "tc_name": full.get("tc_name", ""),
        "test_type": full.get("tc_type", ""),
        "priority": full.get("priority", ""),
        "preconditions": full.get("preconditions", ""),
        "release": full.get("release_tag", ""),
        "steps": _parse_steps_text(full.get("steps_text", "")),
        "module": full.get("module", ""),
        "l2_process": full.get("process_name", ""),
        "coverage_status": "KB_VALIDATED",
    }


def _looks_collapsed(steps: list, tc_name: str) -> bool:
    """True when `steps` isn't a real atomic breakdown — either missing, or
    a single step whose action is just the tc_name (or a comma/"and"-joined
    checklist of business milestones like "Create Order, Complete Shipping,
    Generate Invoice, Apply AR Payment, Verify GL Entry") standing in for
    what should have been 5+ separate steps with field-level detail."""
    if not steps:
        return True
    if len(steps) > 1:
        return False
    only = steps[0]
    action = only.get("action", "") if isinstance(only, dict) else str(only)
    if not action:
        return True
    if action.strip() == (tc_name or "").strip():
        return True
    # 3+ comma/" and "-separated clauses in one action = a milestone list,
    # not one atomic UI action.
    clauses = [c for c in re.split(r",| and ", action) if c.strip()]
    return len(clauses) >= 3


def _synthesize_steps(tc_name: str, detected_module: str) -> list:
    """Last-resort scaffold when the model collapsed a multi-stage flow into
    one line instead of atomic steps (see _looks_collapsed). Splits the
    tc_name/action's business milestones (Oracle test case names are
    typically already a comma/"and"-joined action list, e.g. "Create
    Standard Sales Order, Complete Shipping, Generate Invoice, Apply AR
    Payment, and Verify GL Entry") into one step per milestone, bracketed by
    a real login/navigate opener and a save/verify closer — not as detailed
    as a model that actually names real fields, but real numbered UI steps
    instead of one paragraph-long action."""
    module_label = detected_module if detected_module and detected_module != "AUTO" else "the relevant module"
    clauses = [c.strip() for c in re.split(r",| and ", tc_name or "") if c.strip()] or ["Complete the test scenario"]

    steps = [
        {"action": "Log in to Oracle Fusion Cloud with the role required for this process",
         "expected_result": "Home page loads"},
        {"action": "Click on the Navigator icon",
         "expected_result": "Navigator panel expands"},
        {"action": f"Click on '{module_label}' in the Navigator menu",
         "expected_result": "The module workarea opens"},
    ]
    for clause in clauses:
        steps.append({
            "action": f"{clause} — enter each required field with a specific, realistic value",
            "expected_result": f"{clause} completes and Oracle Fusion displays the corresponding confirmation/status",
        })
    steps.append({"action": "Click 'Save and Close' on the final step",
                  "expected_result": "The record is saved and a confirmation message is displayed"})
    return steps


def _finalize_tc_list(tcs: list, module_prefix: str, detected_module: str) -> list:
    """Guarantee the fields the chat export actually needs are populated,
    regardless of source. Two distinct gaps this closes:

    1. generate_test_cases_for_chunk() (core/test_generator.py) never assigns
       real sequential tc_id values — that renumbering step lives in the
       batch orchestrator generate_test_cases() (its "Re-number sequentially"
       pass), which the chat feature never calls. Without this, tc_id is
       whatever (if anything) the raw LLM JSON happened to contain.
    2. KB-reused cases (generate_without_inventory's kb_reuse path) bypass
       generation entirely and can predate this schema — same guarantees
       apply to them so export never shows blank/inconsistent columns
       depending on which source produced a given case.

    Also normalizes `steps`: a bare one-line chat query gives the model far
    less to elaborate against than a fully-extracted FR (no field_definitions,
    no validation_rules), so it sometimes collapses an entire flow into one
    step instead of the mandated atomic breakdown — confirmed live (2026-07-11)
    on a Sales-Order-to-GL flow: the model returned one "step" reading
    "Successfully Create Standard Sales Order, Complete Shipping, Generate
    Invoice, Apply AR Payment, and Verify GL Entry" instead of decomposing
    it. _looks_collapsed detects this pattern and _synthesize_steps rebuilds
    a real numbered scaffold from it rather than exporting the blob as-is.
    """
    fallback_expected = "The action completes successfully and Oracle Fusion reflects the entered data."
    for i, tc in enumerate(tcs):
        # Defense in depth: _hydrate_kb_hits already strips this for
        # KB-sourced cases, but a freshly-generated case grounded on stripped
        # few-shot examples could still echo a "[26A]"-style tag on its own.
        clean_name, tag = _strip_release_tag(tc.get("tc_name", ""))
        if tag:
            tc["tc_name"] = clean_name
            tc.setdefault("release", tag)
        tc.setdefault("release", "")
        tc["tc_id"] = f"{module_prefix}-{i + 1:03d}"
        if detected_module and detected_module != "AUTO":
            tc["module"] = detected_module
        if not tc.get("test_type"):
            tc["test_type"] = "Positive"
        if not tc.get("priority"):
            tc["priority"] = "P2"
        if not tc.get("preconditions"):
            tc["preconditions"] = [
                "User is logged in to Oracle Fusion Cloud with the role required for this process."
            ]
        steps = tc.get("steps") or []
        if _looks_collapsed(steps, tc.get("tc_name", "")):
            steps = _synthesize_steps(tc.get("tc_name", ""), detected_module)
        norm_steps = []
        for step_idx, step in enumerate(steps):
            if isinstance(step, str):
                step = {"action": step}
            step = dict(step)
            step["step_no"] = step_idx + 1
            if not step.get("expected_result"):
                step["expected_result"] = fallback_expected
            norm_steps.append(step)
        tc["steps"] = norm_steps
    return tcs


def _filter_requirements(requirements: dict, *, process_id: Optional[str] = None,
                          fr_ids: Optional[list] = None) -> dict:
    """Narrow a full extracted requirements dict down to the requested scope.
    Both filters can combine (a process_id AND specific fr_ids within it);
    neither given means "everything" (used by generate_all)."""
    all_frs = requirements.get("functional_requirements", [])
    all_bps = requirements.get("business_processes", [])

    frs = all_frs
    if process_id:
        frs = [fr for fr in frs if fr.get("process_id") == process_id]
    if fr_ids:
        wanted = set(fr_ids)
        frs = [fr for fr in frs if fr.get("id") in wanted]

    fr_process_ids = {fr.get("process_id") for fr in frs}
    bps = [bp for bp in all_bps if bp.get("id") in fr_process_ids] if (process_id or fr_ids) else all_bps

    return {
        "business_processes": bps,
        "functional_requirements": frs,
        "integrations": requirements.get("integrations", []),
        "explicit_test_scenarios": requirements.get("explicit_test_scenarios", []),
        "variant_families": requirements.get("variant_families", []),
    }


def generate_for_scope(
    client, provider: str, model: str, requirements: dict, params: dict,
    *,
    process_id: Optional[str] = None,
    fr_ids: Optional[list] = None,
    test_type: Optional[str] = None,
    count: Optional[int] = None,
    feedback: Optional[str] = None,
    project_config=None,
    allowed_providers: Optional[list] = None,
) -> dict:
    """Generate test cases for one chat-requested scope. Returns the same
    shape generate_test_cases_for_chunk() does:
    {"ok": bool, "tcs": [...], "scenarios": [...], "failed_frs": [...]}.

    process_id / fr_ids narrow which FRs to generate for (both optional —
    neither given means every FR in `requirements`). test_type/count, if
    given, are passed through as an instruction in context_block (steering
    the model toward e.g. "3 Validation cases") rather than a hard filter,
    since the model — not this function — decides how many cases to emit
    per FR. feedback (for "regenerate, too generic") is appended the same
    way, reusing _build_chunk_prompt's existing context_block parameter —
    no new prompt-building code.
    """
    from .project_config import ProjectConfig
    from .test_generator import (
        generate_test_cases_for_chunk, build_system_prompt, _TIGHT_TPM_PROVIDERS,
        _build_similar_tc_context,
    )

    cfg = project_config or ProjectConfig()
    detected_module = requirements.get("module", params.get("module", "AUTO"))
    detected_release = requirements.get("release", params.get("oracle_release", "26B"))
    system_prompt = build_system_prompt(detected_module, detected_release)
    module_prefix = (detected_module[:3] if detected_module and detected_module != "AUTO" else "TC").upper()

    chunk_requirements = _filter_requirements(requirements, process_id=process_id, fr_ids=fr_ids)
    if not chunk_requirements["functional_requirements"]:
        logger.warning("[ChatTestGen] Requested scope matched zero functional requirements")
        return {"ok": False, "tcs": [], "scenarios": [], "failed_frs": []}

    # Ground generation in real cases from the validated library — same
    # signal the batch flow's KB match engine already gives, previously
    # unused here (kb_block was hardcoded to ""). Query text is the actual
    # FR descriptions being generated for, so retrieval targets this scope
    # specifically rather than the whole document.
    query_text = " ".join(
        fr.get("description", "") for fr in chunk_requirements["functional_requirements"]
    )[:1000]
    try:
        from .knowledge_base import KnowledgeBase
        kb = KnowledgeBase()
        hits = kb.retrieve_relevant_test_cases(query_text, module=detected_module, limit=6,
                                                caller_project_id=params.get("project_id"))
        kb_block = _build_similar_tc_context(_hydrate_kb_hits(hits, params.get("project_id")))
    except Exception as e:
        logger.warning("[ChatTestGen] KB grounding lookup failed, generating unaided: %s", e)
        kb_block = ""

    context_block = cfg.context_block or ""
    if test_type or count:
        instruction = "Focus this pass on"
        if count:
            instruction += f" exactly {count}"
        if test_type:
            instruction += f" {test_type}"
        instruction += " test case(s) per requirement above what may already exist."
        context_block = (context_block + "\n\n" + instruction).strip()
    if feedback:
        context_block = (
            context_block
            + "\n\nThe user reviewed a previous version of these cases and gave this feedback — "
              f"address it directly in this regeneration: \"{feedback}\""
        ).strip()

    result = generate_test_cases_for_chunk(
        client, provider, model, chunk_requirements,
        detected_module=detected_module, detected_release=detected_release,
        system_prompt=system_prompt, module_prefix=module_prefix, kb_block=kb_block,
        context_block=context_block,
        test_type_mandate=cfg.test_type_mandate or None,
        allow_tight_tpm=(provider.lower() not in _TIGHT_TPM_PROVIDERS),
        allowed_providers=allowed_providers,
    )
    result["tcs"] = _finalize_tc_list(result.get("tcs", []), module_prefix, detected_module)
    return result


def generate_without_inventory(
    client, provider: str, model: str, query_text: str,
    *,
    test_type: Optional[str] = None,
    module_hint: str = "AUTO",
    allowed_providers: Optional[list] = None,
    caller_project_id: Optional[str] = None,
) -> dict:
    """No document uploaded yet, but the user named a process/requirement
    directly in chat (e.g. "test cases for Order-to-Cash"). Two-tier lookup,
    same "reuse what's real before generating" principle the batch flow
    already applies via its KB match engine — just entered from a bare
    request instead of an extracted FR:

    1. Search the existing validated library first
       (KnowledgeBase.retrieve_relevant_test_cases — real semantic search
       over already-approved cases, same function the batch flow's
       KB-first step is built on), then hydrate hits to their full
       step-by-step detail (_hydrate_kb_hits — the semantic search itself
       only returns shallow metadata). High-confidence matches (score >=
       KnowledgeBase.REUSE_THRESHOLD, the same bar the batch flow's match
       engine uses) are returned as-is — nothing gets regenerated that's
       already validated.
    2. If nothing clears the reuse bar, fall back to a fresh AI pass — but
       still grounded with whatever lower-confidence hits exist as few-shot
       "write steps like this" examples (_build_similar_tc_context), so the
       ~2600 real cases in the library shape step detail/style even when no
       single case is a clean match. Only truly ungrounded when the library
       has nothing related at all. Always explicitly labeled in the
       returned dict (`source: "general_knowledge"`) so the caller can
       disclose it to the user, mirroring this codebase's existing
       "Inferred — verify against Oracle docs" / "LLM-only mode" honesty
       pattern elsewhere (impact_analyzer, Copilot).

    Returns {"ok": bool, "tcs": [...], "scenarios": [], "failed_frs": [],
    "source": "kb_reuse"|"general_knowledge"}.
    """
    from .knowledge_base import KnowledgeBase
    from .test_generator import (
        generate_test_cases_for_chunk, build_system_prompt, _TIGHT_TPM_PROVIDERS,
        _build_similar_tc_context,
    )

    try:
        kb = KnowledgeBase()
        hits = kb.retrieve_relevant_test_cases(query_text, module=module_hint, limit=10,
                                                caller_project_id=caller_project_id)
        if test_type:
            filtered = [h for h in hits if (h.get("test_type") or "").lower() == test_type.lower()]
            hits = filtered or hits
        hydrated = _hydrate_kb_hits(hits, caller_project_id)
    except Exception as e:
        logger.warning("[ChatTestGen] KB search failed, skipping to general-knowledge fallback: %s", e)
        hydrated = []

    reuse_hits = [h for h in hydrated if h.get("relevance", 0) >= KnowledgeBase.REUSE_THRESHOLD]
    if reuse_hits:
        logger.info("[ChatTestGen] Found %d reusable case(s) in the library for %r", len(reuse_hits), query_text)
        for h in reuse_hits:
            kb_entry_id = h.get("kb_entry_id", "")
            if kb_entry_id:
                try:
                    kb.increment_usage_count(kb_entry_id)
                except Exception as _uc_err:
                    logger.debug("[ChatTestGen] usage_count increment skipped: %s", _uc_err)
        module_prefix = (module_hint[:3] if module_hint and module_hint != "AUTO" else "TC").upper()
        tcs = _finalize_tc_list([_full_row_to_tc(h) for h in reuse_hits], module_prefix, module_hint)
        return {"ok": True, "tcs": tcs, "scenarios": [], "failed_frs": [], "source": "kb_reuse"}

    kb_block = _build_similar_tc_context(hydrated) if hydrated else ""
    if hydrated:
        logger.info(
            "[ChatTestGen] No reuse-quality match for %r — grounding generation with %d similar case(s)",
            query_text, len(hydrated),
        )

    logger.info("[ChatTestGen] No library match for %r — falling back to general Oracle Fusion knowledge", query_text)
    system_prompt = build_system_prompt(module_hint, "AUTO")
    context_block = (
        "No source document or requirement specification was provided for this request. "
        "Generate test cases based on standard, well-known Oracle Fusion Cloud best-practice "
        "behavior for the named process — do not invent client-specific configuration, field "
        "names, or navigation paths you are not confident are standard Oracle Fusion Redwood UI. "
        "There is no known Oracle release/version for this request — do not prefix, mention, or "
        "guess a release number (e.g. \"26A:\") in the test case name or description; just "
        "describe the action and expected outcome directly. "
        "Each test case MUST have a 'preconditions' list (exact role name, exact data/config "
        "prerequisite — never empty) and a 'test_type' (Positive/Validation/Boundary/Security). "
        "Break every test case's 'steps' into a MINIMUM of 6 separate atomic step objects — "
        "login, navigate, open the task, enter each field individually, save and verify. Never "
        "collapse the whole flow into a single step; each step object needs its own 'action' and "
        "'expected_result' (the exact resulting screen/message, never blank). Each 'action' must "
        "be a specific, executable instruction, not a summary — e.g. \"Log in as Order Manager at "
        "https://<instance>.oraclecloud.com\", \"Click on the Navigator icon\", \"Click on "
        "'Create Order'\", \"Enter 'CUST-1001' in the Customer field\", \"Click 'Save and Close'\". "
        "Never write vague actions like \"fill in the required fields\" or \"complete the process\". "
        "If the process spans multiple stages (e.g. create order → ship → invoice → apply payment → "
        "post to GL), do NOT write one step per stage — that is still a summary, not steps. Instead "
        "give each stage its OWN full atomic breakdown (navigate to that stage's page, enter each of "
        "its fields individually with a specific value, save, verify the result) before moving to the "
        "next stage, so a 5-stage flow produces 20-30+ steps total, not 5."
    )
    if test_type:
        context_block += f" Focus on {test_type} test cases."

    chunk_requirements = {
        "business_processes": [{"id": "BP-000", "name": query_text[:80]}],
        "functional_requirements": [{
            "id": "FR-000", "process_id": "BP-000",
            "description": query_text, "acceptance_criteria": "",
        }],
    }

    result = generate_test_cases_for_chunk(
        client, provider, model, chunk_requirements,
        detected_module=module_hint, detected_release="AUTO",
        system_prompt=system_prompt, module_prefix="TC", kb_block=kb_block,
        context_block=context_block,
        allow_tight_tpm=(provider.lower() not in _TIGHT_TPM_PROVIDERS),
        allowed_providers=allowed_providers,
    )
    result["tcs"] = _finalize_tc_list(result.get("tcs", []), "TC", module_hint)
    result["source"] = "general_knowledge"
    return result
