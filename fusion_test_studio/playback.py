"""Fail-closed playback readiness and deterministic adapter-independent evidence."""

from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Protocol

from .contracts import FlowDefinition, SemanticStep, SENSITIVE_ACTIONS


class DataRowError(RuntimeError):
    """A VARIABLE-classified step references a data-row column a given row
    doesn't provide. Fails that row closed -- the recorded literal is never
    silently substituted in as a fallback -- but never aborts the rest of a
    data-driven run's remaining rows."""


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


def _resolve_step_for_row(step: SemanticStep, row: Dict[str, str]) -> SemanticStep:
    """ValueBinding.classification == VARIABLE has existed since the initial
    hardening pass but nothing ever resolved it -- a step recorded as
    "data-driven" always replayed its recorded literal regardless. reference
    is the variable name; fails closed (DataRowError) if this row doesn't
    supply it, rather than silently falling back to the recorded literal."""
    binding = step.value_binding
    if binding.classification != "VARIABLE":
        return step
    variable_name = binding.reference
    if variable_name not in row:
        raise DataRowError(f"{step.step_id}: data row is missing required variable '{variable_name}'")
    return replace(step, value_binding=replace(binding, value=str(row[variable_name])))


def _run_once(steps: List[SemanticStep], driver: PlaybackDriver) -> Dict[str, object]:
    start = len(getattr(driver, "healing_events", []))
    results: List[StepResult] = []
    for step in steps:
        result = driver.execute(step)
        results.append(result)
        if result.status != "PASSED":
            break
    healing_events = list(getattr(driver, "healing_events", []))[start:]
    status = "PASSED" if results and all(result.status == "PASSED" for result in results) else "FAILED"
    return {"status": status, "readiness_errors": [], "steps": [result.__dict__ for result in results],
            "healing_events": healing_events}


def run_flow(flow: FlowDefinition, driver: PlaybackDriver, approved_for_sensitive_actions: bool = False,
             data_table: Optional[List[Dict[str, str]]] = None) -> Dict[str, object]:
    errors = readiness_errors(flow, approved_for_sensitive_actions)
    if errors:
        return {"status": "BLOCKED", "readiness_errors": errors, "steps": [], "healing_events": []}
    if not data_table:
        # Unchanged shape/behavior for every existing caller that doesn't
        # pass data_table -- a single run, recorded literals, one flat result.
        return _run_once(flow.steps, driver)
    row_results = []
    for row_index, row in enumerate(data_table):
        try:
            resolved_steps = [_resolve_step_for_row(step, row) for step in flow.steps]
        except DataRowError as exc:
            row_results.append({"row_index": row_index, "status": "ERROR", "readiness_errors": [str(exc)],
                                 "steps": [], "healing_events": []})
            continue
        row_result = _run_once(resolved_steps, driver)
        row_result["row_index"] = row_index
        row_results.append(row_result)
    overall_status = "PASSED" if row_results and all(row["status"] == "PASSED" for row in row_results) else "FAILED"
    return {"status": overall_status, "readiness_errors": [], "rows": row_results,
            "healing_events": [event for row in row_results for event in row.get("healing_events", [])]}

