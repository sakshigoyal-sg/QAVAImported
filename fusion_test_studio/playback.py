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
    def execute(self, step: SemanticStep) -> StepResult: ...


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
    return {
        "status": status,
        "readiness_errors": [],
        "steps": [result.__dict__ for result in results],
        "healing_events": healing_events,
    }


# Deliberately an ALLOWlist, not a denylist: "TimeoutError" is Playwright's
# own actionability-timeout exception (type(exc).__name__), the exact same
# signal _resolve_and_act's existing step-level retry already targets --
# never a broader "assume transient unless proven otherwise" heuristic.
# RuntimeError, for instance, covers both a genuinely-ambiguous locator
# (retrying won't help -- the duplicate is real) and structural/config
# errors (invalid frame depth, unsafe attribute name) that retrying would
# just repeat; AssertionError/SecurityPolicyError are real logic/policy
# failures. None of those are retried here.
_TRANSIENT_EXCEPTION_TYPES = {"TimeoutError"}


def _is_transient_failure(step_result: Dict[str, object]) -> bool:
    exception_type = str(step_result.get("message", "")).split(":", 1)[0]
    return step_result.get("status") == "FAILED" and exception_type in _TRANSIENT_EXCEPTION_TYPES


def _run_once_with_retry(steps: List[SemanticStep], driver: PlaybackDriver) -> Dict[str, object]:
    """Run-level retry, deliberately narrow: only ever retries when the run
    failed on its VERY FIRST step. Nothing else in the flow has executed yet
    at that point, so re-running from the top can never double-execute a
    side-effecting step (a SUBMIT that already fired, a row already
    created) -- the risk a broader "retry the whole failed run" would carry.
    A transient failure further into the flow is deliberately never retried
    here; that is what the existing per-action retry inside
    _resolve_and_act already covers, within the single step's own timeout.
    """
    result = _run_once(steps, driver)
    if result["status"] == "FAILED" and len(result["steps"]) == 1 and _is_transient_failure(result["steps"][0]):
        retried = _run_once(steps, driver)
        retried["auto_retried"] = True
        return retried
    return result


def run_flow(
    flow: FlowDefinition,
    driver: PlaybackDriver,
    approved_for_sensitive_actions: bool = False,
    data_table: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, object]:
    errors = readiness_errors(flow, approved_for_sensitive_actions)
    if errors:
        return {"status": "BLOCKED", "readiness_errors": errors, "steps": [], "healing_events": []}
    if not data_table:
        # Unchanged shape/behavior for every existing caller that doesn't
        # pass data_table -- a single run, recorded literals, one flat result.
        return _run_once_with_retry(flow.steps, driver)
    row_results = []
    for row_index, row in enumerate(data_table):
        try:
            resolved_steps = [_resolve_step_for_row(step, row) for step in flow.steps]
        except DataRowError as exc:
            row_results.append(
                {
                    "row_index": row_index,
                    "status": "ERROR",
                    "readiness_errors": [str(exc)],
                    "steps": [],
                    "healing_events": [],
                }
            )
            continue
        row_result = _run_once_with_retry(resolved_steps, driver)
        row_result["row_index"] = row_index
        row_results.append(row_result)
    overall_status = "PASSED" if row_results and all(row["status"] == "PASSED" for row in row_results) else "FAILED"
    return {
        "status": overall_status,
        "readiness_errors": [],
        "rows": row_results,
        "healing_events": [event for row in row_results for event in row.get("healing_events", [])],
    }
