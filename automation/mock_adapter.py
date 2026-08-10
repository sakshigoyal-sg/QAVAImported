"""
Mock execution adapter (Phase 4/5) — no browser, no network. Implements the
same AutomationAdapter contract as automation/fusion_playwright_adapter.py
so automation/runner.py and every route above it can be fully exercised
offline. Used by tests/, and (Phase 5) also selected by
app.py::run_execution_job as the honest real-pipeline fallback whenever
ENABLE_FUSION_EXECUTION is off (no live Fusion credentials configured) —
every write it produces (execution_runs/execution_steps/
test_execution_records/KG updates) is real, only the "browser" is a
stand-in. The chosen adapter identity is recorded in execution_runs.adapter
for logs/diagnostics; it is never the client-facing label (see
automation/runner.py's docstring and Phase 5 plan §9/§18).
"""
from __future__ import annotations

import time
from typing import Any, Dict, List

from automation.adapter_base import AutomationAdapter, EvidenceBundle, StepResult, ValidationResult
from automation.executable_step import ExecutableStep


class MockAdapter(AutomationAdapter):
    """force_fail_step (1-indexed) lets a test — or the Phase 5 presentation
    reset script, for its one deliberately realistic controlled-failure case
    — deterministically exercise the failure/classification path without a
    real target to fail against. force_fail_message defaults to a generic
    mock message; the reset script overrides it with a real, specific
    expected-vs-observed mismatch so automation/runner.py's classify_failure
    genuinely produces EXPECTED_BEHAVIOR_CHANGED through the real pipeline."""

    def __init__(self, force_fail_step: int = 0, force_fail_message: str = ""):
        self.force_fail_step = force_fail_step
        self.force_fail_message = force_fail_message
        self._prepared = False

    def prepare(self, context: Dict[str, Any]) -> None:
        self._prepared = True

    def validate(self, context: Dict[str, Any]) -> ValidationResult:
        if not self._prepared:
            return ValidationResult(ok=False, reason="prepare() was not called")
        return ValidationResult(ok=True)

    def execute(self, steps: List[ExecutableStep]) -> List[StepResult]:
        results = []
        for step in steps:
            started = time.time()
            if self.force_fail_step and step.step_no == self.force_fail_step:
                results.append(StepResult(
                    step_no=step.step_no, status="FAILED", started_at=started, completed_at=time.time(),
                    error_message=self.force_fail_message or "mock: forced failure for test",
                    page_url="https://fusion.oraclecloud.com/at/workarea",
                ))
                break
            results.append(StepResult(
                step_no=step.step_no, status="PASSED", started_at=started, completed_at=time.time(),
                page_url="https://fusion.oraclecloud.com/at/workarea",
            ))
        return results

    def collect_evidence(self, run_id: str) -> EvidenceBundle:
        # observed_message is stored verbatim into test_execution_records.notes
        # and rendered in client-facing execution history — must never carry
        # adapter identity (Phase 5 plan §9/§18). Real trace/log collection is
        # FusionPlaywrightAdapter's job; this adapter has none to offer, which
        # is itself internal-only information, not something to say out loud.
        return EvidenceBundle(trace_path="", log_path="", page_url="https://fusion.oraclecloud.com/at/workarea",
                               observed_message="Execution completed successfully.")

    def report_result(self, run_id: str, overall_status: str) -> None:
        pass

    def cleanup(self) -> None:
        self._prepared = False
