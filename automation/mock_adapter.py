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

from automation.adapter_base import (
    CONTRACT_VERSION, AutomationAdapter, CapabilityDescriptor, EvidenceBundle, StepResult, ValidationResult,
)
from automation.executable_step import ACTIONS, ExecutableStep

ADAPTER_NAME = "mock_v1"
ADAPTER_VERSION = "1.0.0"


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
        done = {r.step_no for r in results}
        for step in steps:   # Phase 0 defect G2: steps after a failure stay visible
            if step.step_no not in done:
                now = time.time()
                results.append(StepResult(step_no=step.step_no, status="SKIPPED", started_at=now, completed_at=now,
                                          error_message="Not run: an earlier step failed"))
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

    def discover_capabilities(self) -> CapabilityDescriptor:
        """No real browser, no real Oracle connection — reports L0 (this
        adapter never actually reaches Oracle) even though it's used as the
        fallback for real pipeline exercise when ENABLE_FUSION_EXECUTION is
        off. Packet 2.2's capability-ceiling enforcement compares an
        environment's approved ceiling against THIS value, not against
        whatever the global flag implies, so a mock run is never mistaken
        for a real L3 execution at the capability-gate layer."""
        return CapabilityDescriptor(
            adapter_name=ADAPTER_NAME,
            adapter_version=ADAPTER_VERSION,
            contract_version=CONTRACT_VERSION,
            # execute() doesn't branch on action type at all (it force-fails
            # by step number, not action), so it genuinely accepts the full
            # canonical vocabulary — reference the same source of truth
            # fusion_playwright_adapter.py uses (automation/executable_step.py's
            # ACTIONS) rather than a hand-typed list that can drift from it.
            supported_actions=sorted(ACTIONS),
            max_capability_level="L0",
            evidence_types=["observed_message"],
            browser_requirements="",
            supports_debug=True,
            supports_healing=False,
            operational_limits={"max_steps": 500, "timeout_seconds_per_step": 0},
        )
