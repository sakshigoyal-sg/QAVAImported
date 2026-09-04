"""Fail-closed playback readiness and deterministic adapter-independent evidence."""

from dataclasses import dataclass
from typing import Dict, List, Optional, Protocol

from .contracts import FlowDefinition, SemanticStep, SENSITIVE_ACTIONS


@dataclass(frozen=True)
class StepResult:
    step_id: str
    status: str
    locator_used: str = ""
    message: str = ""
    # Diagnostic-only evidence, never load-bearing for pass/fail: a driver
    # that never captures either (e.g. the unittest fixture driver) leaves
    # both None and every existing caller/test keeps working unchanged.
    screenshot_path: Optional[str] = None
    duration_ms: Optional[float] = None


class PlaybackDriver(Protocol):
    def execute(self, step: SemanticStep) -> StepResult:
        ...


def readiness_errors(flow: FlowDefinition, approved_for_sensitive_actions: bool = False) -> List[str]:
    errors: List[str] = []
    try:
        flow.validate()
    except ValueError as exc:
        return [str(exc)]
    for step in flow.steps:
        if step.review_required:
            errors.append(f"{step.step_id}: review is still required")
        if step.action in SENSITIVE_ACTIONS and not approved_for_sensitive_actions:
            errors.append(f"{step.step_id}: sensitive action requires explicit approval")
    return errors


def run_flow(flow: FlowDefinition, driver: PlaybackDriver, approved_for_sensitive_actions: bool = False) -> Dict[str, object]:
    errors = readiness_errors(flow, approved_for_sensitive_actions)
    if errors:
        return {"status": "BLOCKED", "readiness_errors": errors, "steps": [], "healing_events": []}
    results: List[StepResult] = []
    healing_events = list(getattr(driver, "healing_events", []))
    for step in flow.steps:
        result = driver.execute(step)
        results.append(result)
        healing_events = list(getattr(driver, "healing_events", []))
        if result.status != "PASSED":
            return {"status": "FAILED", "readiness_errors": [], "steps": [result.__dict__ for result in results],
                    "healing_events": healing_events}
    return {"status": "PASSED", "readiness_errors": [], "steps": [result.__dict__ for result in results],
            "healing_events": healing_events}

