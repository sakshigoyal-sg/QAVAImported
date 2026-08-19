"""
Wave 3 Packet 3.11 (ADR-073) — flow composition, provenance, and gap
handling for Scenario-to-Flow.

Takes core/scenario_interpreter.py's structured intent plus one
core/scenario_retrieval.py::retrieve_for_action() result per action, and
assembles one ordered, provenance-tagged DRAFT flow. Preserves the user's
requested action order exactly (spec requirement). Never invents a
locator: a matched KB step's own prose target is carried through verbatim
(same posture core/flow_kb_draft.py already established), and generated
steps go through the same deterministic action-verb mapper
(core/flow_kb_draft.py::_map_action) as any other KB-sourced step.

Gap-filling only ever goes through the existing grounded generation path
(core/test_generator.py::generate_test_cases_for_chunk) — never a fresh,
unscoped LLM call, and never general internet fetch. `attempt_gap_fill`
accepts an already-constructed AI `client`; if none is supplied (the
caller has no configured provider — Packet D's app.py route is
responsible for resolving the user's actual saved provider/API key and
passing a real client through), it returns UNRESOLVED_ORACLE_INPUT_REQUIRED
immediately, without ever attempting network I/O. This keeps this module
fully unit-testable without any live LLM dependency, matching the "AI
provider unavailable still returns safe output" acceptance criterion.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from core.flow_kb_draft import _map_action, parse_steps_text
from core.knowledge_base import KnowledgeBase

logger = logging.getLogger(__name__)

REUSE_THRESHOLD = KnowledgeBase.REUSE_THRESHOLD  # 0.80 — reused, not reinvented

OUTCOME_COMPLETE = "COMPLETE_DRAFT"
OUTCOME_PARTIAL = "PARTIAL_DRAFT"
OUTCOME_NO_SAFE_DRAFT = "NO_SAFE_DRAFT"

SOURCE_KB_REUSE = "KB_REUSE"
SOURCE_GROUNDED_AI = "GROUNDED_AI"
SOURCE_MANUAL = "MANUAL"


def _steps_from_kb_match(match: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Converts a matched kb_tc_index row's steps_text into flow-step
    dicts, tagged with provenance. Never invents a locator — target is
    the KB step's own prose, labelled for human resolution, same posture
    core/flow_kb_draft.py already established for the precursor feature."""
    parsed = parse_steps_text(match.get("steps_text", ""))
    score = match.get("_score", 0.0) or 0.0
    review_required = score < REUSE_THRESHOLD or match.get("_source") == "keyword"
    steps = []
    for p in parsed:
        steps.append({
            "action": _map_action(p["raw_action"], p["raw_expected"]),
            "target": p["raw_action"],
            "value": "",
            "expected": p["raw_expected"],
            "needs_locator_resolution": True,
            "source_type": SOURCE_KB_REUSE,
            "source_id": match.get("kb_entry_id", ""),
            "source_test_case": match.get("tc_name", ""),
            "confidence": score,
            "review_required": review_required,
        })
    return steps


def attempt_gap_fill(
    action: Dict[str, Any],
    project_id: int,
    client: Any = None,
    provider: str = "",
    model: str = "",
    release: Optional[str] = None,
) -> Dict[str, Any]:
    """Returns {status: 'GROUNDED_AI'|'UNRESOLVED_ORACLE_INPUT_REQUIRED',
    steps: [...], citations: [...]}. Wraps
    core/test_generator.py::generate_test_cases_for_chunk for exactly one
    unresolved action, scoped to a single synthetic functional requirement
    built from the action's own original_text — never a fresh, unscoped
    generation call, and never a source outside the existing grounded
    pipeline's own knowledge_service.get_context() (already Tier 1-3
    sourced per docs/KNOWLEDGE_SOURCES.md)."""
    if client is None:
        return {"status": "UNRESOLVED_ORACLE_INPUT_REQUIRED", "steps": [], "citations": [],
                "reason": "no AI provider configured"}

    try:
        from core.test_generator import build_system_prompt, generate_test_cases_for_chunk
        module = action.get("module", "") or "AUTO"
        detected_release = release or "AUTO"
        chunk_requirements = {
            "functional_requirements": [{
                "id": f"SCN-{action.get('sequence', 1)}",
                "description": action.get("original_text", action.get("business_object", "")),
            }],
            "business_processes": [],
        }
        result = generate_test_cases_for_chunk(
            client, provider, model, chunk_requirements,
            detected_module=module, detected_release=detected_release,
            system_prompt=build_system_prompt(module, detected_release),
            module_prefix=module[:3].upper() if module else "SCN",
            kb_block="",
        )
    except Exception as e:
        logger.warning("attempt_gap_fill: generation failed for action %r: %s", action, e)
        return {"status": "UNRESOLVED_ORACLE_INPUT_REQUIRED", "steps": [], "citations": [],
                "reason": f"generation failed: {e}"}

    tcs = (result or {}).get("tcs") or []
    if not result or not result.get("ok") or not tcs:
        return {"status": "UNRESOLVED_ORACLE_INPUT_REQUIRED", "steps": [], "citations": [],
                "reason": "grounded generation produced no usable test case"}

    tc = tcs[0]
    steps = []
    for s in tc.get("steps", []):
        raw_action = s.get("action") or s.get("navigation_path") or ""
        raw_expected = s.get("expected_result") or ""
        steps.append({
            "action": _map_action(raw_action, raw_expected),
            "target": s.get("ui_element") or raw_action,
            "value": s.get("test_data_value", ""),
            "expected": raw_expected,
            "needs_locator_resolution": True,
            "source_type": SOURCE_GROUNDED_AI,
            "source_id": tc.get("tc_id", ""),
            "source_test_case": tc.get("tc_name", ""),
            "confidence": 0.5,
            "review_required": True,
        })
    return {"status": "GROUNDED_AI", "steps": steps, "citations": [tc.get("oracle_notes", "")] if tc.get("oracle_notes") else []}


def _is_near_duplicate_step(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Conservative dedup check: only True for an exact (case/whitespace-
    normalized) match of the step's own target prose. Never removes a
    step that differs in target/value even slightly — a false negative
    (keeping a real duplicate) is a minor cosmetic cost; a false positive
    (dropping a step that wasn't actually a duplicate) would silently
    corrupt the flow, which this module's whole design exists to avoid."""
    norm_a = " ".join(a.get("target", "").split()).lower()
    norm_b = " ".join(b.get("target", "").split()).lower()
    return bool(norm_a) and norm_a == norm_b


def compose_flow(
    interpreted: Dict[str, Any],
    retrieved_per_action: List[Dict[str, Any]],
    project_id: int,
    client: Any = None,
    provider: str = "",
    model: str = "",
    release: Optional[str] = None,
) -> Dict[str, Any]:
    """Returns {outcome, steps, coverage, warnings}. `retrieved_per_action`
    must be the same length and order as `interpreted["actions"]` — one
    core/scenario_retrieval.py::retrieve_for_action() result per action."""
    actions = interpreted.get("actions", [])
    steps: List[Dict[str, Any]] = []
    warnings: List[str] = list(interpreted.get("unresolved_terms", []))
    safely_matched = 0
    grounded_generated = 0
    unresolved = 0
    confidences: List[float] = []

    for action, retrieval in zip(actions, retrieved_per_action):
        match = retrieval.get("match") if retrieval.get("status") == "MATCHED" else None
        new_steps = _steps_from_kb_match(match) if match else []

        if match and new_steps:
            safely_matched += 1
            confidences.append(match.get("_score", 0.0) or 0.0)
        else:
            # Either never matched, or matched a KB row whose steps_text
            # was empty/unparseable (independent review found this: a
            # MATCHED-but-zero-steps case previously still counted as
            # safely_matched and produced a silently-incomplete
            # COMPLETE_DRAFT with no warning) — both must go through the
            # same gap-fill/unresolved path, never counted as safe.
            gap_result = attempt_gap_fill(action, project_id, client=client, provider=provider,
                                           model=model, release=release)
            if gap_result["status"] == "GROUNDED_AI":
                new_steps = gap_result["steps"]
                grounded_generated += 1
                confidences.append(0.5)
            else:
                new_steps = []
                unresolved += 1
                reason = gap_result.get("reason", "unresolved")
                if match and not new_steps:
                    reason = "matched a KB test case but it has no parseable steps"
                warnings.append(
                    f"No safe match or grounded generation for action "
                    f"{action.get('action', '')} \"{action.get('business_object', '')}\" "
                    f"({reason})"
                )

        # Independent review (Packet E's final cross-packet check) found a
        # real gap: coverage/outcome were computed above purely from
        # whether a match/generation was FOUND, before dedup ran — so if
        # dedup then silently absorbed every one of this action's steps
        # (because they happened to be textually identical to whatever
        # the immediately preceding action's last step was), the action
        # still counted as "safely matched" with zero visible trace in
        # the final output and no warning. Track what this action
        # actually contributed to `steps` and flag it if that's nothing,
        # without changing outcome/coverage semantics (the match/
        # generation genuinely was real — this is a transparency note,
        # not a re-classification to unresolved).
        contributed = 0
        for s in new_steps:
            if steps and _is_near_duplicate_step(steps[-1], s):
                continue
            steps.append(s)
            contributed += 1
        if new_steps and contributed == 0:
            warnings.append(
                f"Action {action.get('action', '')} \"{action.get('business_object', '')}\" matched "
                f"content, but every one of its steps was identical to the immediately preceding "
                f"step and was merged in — no distinct step for this action appears in the draft."
            )

    total_requested = len(actions)
    if total_requested == 0 or (safely_matched == 0 and grounded_generated == 0):
        outcome = OUTCOME_NO_SAFE_DRAFT
    elif unresolved > 0:
        outcome = OUTCOME_PARTIAL
    else:
        outcome = OUTCOME_COMPLETE

    overall_confidence = round(sum(confidences) / len(confidences), 4) if confidences else 0.0

    return {
        "outcome": outcome,
        "steps": steps,
        "coverage": {
            "total_requested": total_requested,
            "safely_matched": safely_matched,
            "grounded_generated": grounded_generated,
            "unresolved": unresolved,
            "overall_confidence": overall_confidence,
        },
        "warnings": warnings,
    }
