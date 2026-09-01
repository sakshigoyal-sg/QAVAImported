"""
Wave 3 Packet 3.11 (ADR-073) — Scenario-to-Flow API boundary.

Thin orchestrator: interpret -> retrieve per action -> compose. Does NOT
persist — the caller (an app.py route, Packet D) persists the composed
steps via the existing core/automation_flow_engine.py::update_draft_content,
matching how core/flow_kb_draft.py::generate_flow_steps_from_kb is wired
today. Keeps interpretation/retrieval/composition/persistence logically
separated and independently testable, per the spec's own requirement.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from core.scenario_composer import compose_flow
from core.scenario_interpreter import interpret_scenario
from core.scenario_retrieval import retrieve_for_action


def generate_flow_from_scenario(
    user_text: str,
    project_id: int,
    module_hint: Optional[str] = None,
    release: Optional[str] = None,
    environment_id: Optional[int] = None,
    client: Any = None,
    provider: str = "",
    model: str = "",
) -> Dict[str, Any]:
    """Returns {interpreted, retrieved, outcome, steps, coverage,
    warnings} — everything a caller needs to both persist the draft
    (`steps`) and show the user the full interpretation/provenance
    picture the spec requires. `environment_id` is accepted to match the
    spec's function signature; unused today (no environment-scoped
    retrieval behavior exists yet — retrieval is environment-agnostic,
    KB content is global). `client`/`provider`/`model` are passed straight
    through to gap-filling (core.scenario_composer.attempt_gap_fill) — if
    the caller has no configured AI provider, pass client=None and every
    genuine gap resolves to UNRESOLVED_ORACLE_INPUT_REQUIRED cleanly."""
    interpreted = interpret_scenario(user_text, project_id, module_hint=module_hint, release=release)

    retrieved = [
        retrieve_for_action(action, project_id)
        for action in interpreted["actions"]
    ]

    composed = compose_flow(
        interpreted, retrieved, project_id,
        client=client, provider=provider, model=model, release=release,
    )

    return {
        "interpreted": interpreted,
        "retrieved": retrieved,
        "outcome": composed["outcome"],
        "steps": composed["steps"],
        "coverage": composed["coverage"],
        "warnings": composed["warnings"],
    }
