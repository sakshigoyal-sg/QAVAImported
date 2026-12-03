"""
Phase 4 (Testing Evidence and Execution Foundation) — unit + offline
integration tests. Fully offline: no real browser, no real Oracle Fusion,
no LLM calls. Uses automation/mock_adapter.py for the execution-loop test.

Run with: python -m pytest tests/test_phase4_evidence.py -v
"""
import sys
import time

import pytest

# repo root is on sys.path via tests/conftest.py

from automation.executable_step import ExecutableStep, ExecutableTest, InvalidActionError, validate_steps
from automation.mock_adapter import MockAdapter
from automation.runner import classify_failure, run_execution
from core.evidence_engine import (
    _aggregate_child_statuses,
    compute_process_evidence_status,
    compute_requirement_evidence_status,
    compute_test_case_evidence_status,
)


# ─── executable_step.py ────────────────────────────────────────────────────

class TestExecutableStepVocabulary:
    def test_valid_action_accepted(self):
        step = ExecutableStep(step_no=1, action="click", target="#submit-btn")
        assert step.action == "click"

    def test_invalid_action_rejected(self):
        with pytest.raises(InvalidActionError):
            ExecutableStep(step_no=1, action="eval_javascript", target="alert(1)")

    def test_free_form_action_rejected(self):
        """The whole point of this vocabulary: nothing outside the fixed
        10-verb set can ever construct a valid ExecutableStep."""
        for bad_action in ("run_script", "ai_click", "drag_and_drop", ""):
            with pytest.raises(InvalidActionError):
                ExecutableStep(step_no=1, action=bad_action, target="x")

    def test_validate_steps_rejects_first_bad_step_without_partial_write(self):
        raw = [
            {"step_no": 1, "action": "navigate", "target": "/home"},
            {"step_no": 2, "action": "not_a_real_action", "target": "#x"},
        ]
        with pytest.raises(InvalidActionError):
            validate_steps(raw)

    def test_round_trip_to_dict_from_dict(self):
        test = ExecutableTest(
            tc_entity_id="tc:1:job:MAN-001",
            steps=[ExecutableStep(step_no=1, action="fill", target="#username", value="svc")],
            environment_binding="FUSION_TEST",
        )
        rehydrated = ExecutableTest.from_dict(test.to_dict())
        assert rehydrated.tc_entity_id == test.tc_entity_id
        assert rehydrated.steps[0].action == "fill"
        assert rehydrated.steps[0].value == "svc"


# ─── automation/runner.py failure classification ───────────────────────────

class TestFailureClassification:
    def test_timeout_classified(self):
        assert classify_failure("Timeout 30000ms exceeded waiting for navigation") == "AUTOMATION_TIMING"

    def test_locator_classified(self):
        assert classify_failure("Error: waiting for selector '#foo' failed") == "AUTOMATION_LOCATOR"

    def test_login_classified(self):
        assert classify_failure("Login did not complete — check credentials/role") == "ACCESS_OR_ROLE"

    def test_unknown_message_falls_back_to_unknown(self):
        """UNKNOWN is a legitimate outcome, not a bug — no rule should ever
        be stretched to force a match for a genuinely novel error."""
        assert classify_failure("something entirely unanticipated happened") == "UNKNOWN"


# ─── automation/runner.py + MockAdapter: the offline execution loop ────────

class TestRunExecutionOffline:
    def _test(self):
        return ExecutableTest(
            tc_entity_id="tc:1:job1:MAN-001",
            steps=[
                ExecutableStep(step_no=1, action="navigate", target="/home"),
                ExecutableStep(step_no=2, action="click", target="#create-po"),
                ExecutableStep(step_no=3, action="assert_visible", target="#confirmation"),
            ],
        )

    def test_all_steps_pass_yields_overall_passed(self, tmp_path):
        result = run_execution("run-1", self._test(), MockAdapter(), str(tmp_path))
        assert result["overall_status"] == "PASSED"
        assert len(result["step_results"]) == 3
        assert all(r.status == "PASSED" for r in result["step_results"])
        assert result["failure_classification"] is None

    def test_step_failure_stops_execution_and_classifies(self, tmp_path):
        result = run_execution("run-2", self._test(), MockAdapter(force_fail_step=2), str(tmp_path))
        assert result["overall_status"] == "FAILED"
        # execution stops at the failing step — step 3 never runs. Since the
        # Phase 0 "defect G2" change (commit e85bae2) the steps after a failure
        # stay visible as SKIPPED ("Not run: an earlier step failed") instead of
        # silently vanishing from the result, so all three steps are reported.
        statuses = [r.status for r in result["step_results"]]
        assert statuses == ["PASSED", "FAILED", "SKIPPED"]
        assert result["step_results"][1].step_no == 2
        assert "Not run" in result["step_results"][2].error_message
        assert result["failure_classification_source"] == "SYSTEM"

    def test_adapter_cleanup_always_called_even_on_exception(self, tmp_path):
        class ExplodingAdapter(MockAdapter):
            def execute(self, steps):
                raise RuntimeError("simulated adapter crash")

        adapter = ExplodingAdapter()
        result = run_execution("run-3", self._test(), adapter, str(tmp_path))
        assert result["overall_status"] == "ERROR"
        assert adapter._prepared is False  # cleanup() reset it


# ─── core/evidence_engine.py ────────────────────────────────────────────────

def _tc_entity(verified=False):
    return {"id": "tc:1:job1:MAN-001", "name": "Create Standard PO",
            "props": {"_meta": {"verified": verified}}}


class TestTestCaseEvidenceStatus:
    def test_no_executions_and_unverified_yields_unverified(self):
        status = compute_test_case_evidence_status(_tc_entity(verified=False), [], False)
        assert status.status == "UNVERIFIED"

    def test_no_executions_but_verified_yields_designed_not_executed(self):
        status = compute_test_case_evidence_status(_tc_entity(verified=True), [], False)
        assert status.status == "DESIGNED_NOT_EXECUTED"

    def test_conflicting_observations_overrides_everything(self):
        rows = [{"result": "pass", "executed_at": time.time()}]
        status = compute_test_case_evidence_status(_tc_entity(), rows, has_conflicting_observations=True)
        assert status.status == "UNKNOWN_REQUIRES_REVIEW"

    def test_most_recent_fail_yields_failed_evidence_even_with_older_pass(self):
        rows = [
            {"result": "pass", "executed_at": time.time() - 100},
            {"result": "fail", "executed_at": time.time()},
        ]
        status = compute_test_case_evidence_status(_tc_entity(), rows, False)
        assert status.status == "FAILED_EVIDENCE"

    def test_fresh_pass_yields_current_passing_evidence(self):
        rows = [{"result": "pass", "executed_at": time.time()}]
        status = compute_test_case_evidence_status(_tc_entity(), rows, False)
        assert status.status == "CURRENT_PASSING_EVIDENCE"

    def test_stale_pass_yields_stale_evidence_not_current_passing(self):
        rows = [{"result": "pass", "executed_at": time.time() - (200 * 86400)}]
        status = compute_test_case_evidence_status(_tc_entity(), rows, False, staleness_days=90)
        assert status.status == "STALE_EVIDENCE"

    def test_blocked_only_yields_partial_evidence(self):
        rows = [{"result": "blocked", "executed_at": time.time()}]
        status = compute_test_case_evidence_status(_tc_entity(), rows, False)
        assert status.status == "PARTIAL_EVIDENCE"


class TestAggregateStatuses:
    def test_no_children_yields_no_designed_coverage(self):
        assert _aggregate_child_statuses([]) == "NO_DESIGNED_COVERAGE"

    def test_any_failed_child_dominates(self):
        assert _aggregate_child_statuses(["CURRENT_PASSING_EVIDENCE", "FAILED_EVIDENCE"]) == "FAILED_EVIDENCE"

    def test_all_passing_children_yields_current_passing(self):
        assert _aggregate_child_statuses(["CURRENT_PASSING_EVIDENCE", "CURRENT_PASSING_EVIDENCE"]) == "CURRENT_PASSING_EVIDENCE"

    def test_conflicting_child_dominates_over_failed(self):
        assert _aggregate_child_statuses(["FAILED_EVIDENCE", "UNKNOWN_REQUIRES_REVIEW"]) == "UNKNOWN_REQUIRES_REVIEW"

    def test_requirement_status_never_disagrees_with_children(self):
        req = {"id": "req:1", "name": "FR-01"}
        status = compute_requirement_evidence_status(req, ["FAILED_EVIDENCE", "CURRENT_PASSING_EVIDENCE"])
        assert status.status == _aggregate_child_statuses(["FAILED_EVIDENCE", "CURRENT_PASSING_EVIDENCE"])

    def test_process_status_carries_execution_summary_as_evidence(self):
        process = {"id": "bp:1", "name": "Order to Cash",
                   "props": {"execution_summary": {"pass_count": 2, "fail_count": 1}}}
        status = compute_process_evidence_status(process, ["FAILED_EVIDENCE"])
        assert status.evidence["execution_summary"] == {"pass_count": 2, "fail_count": 1}


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])


def test_fusion_cleanup_releases_playwright_even_if_the_browser_close_fails():
    from unittest.mock import Mock

    from automation.fusion_playwright_adapter import FusionPlaywrightAdapter

    adapter = object.__new__(FusionPlaywrightAdapter)
    browser = Mock()
    browser.close.side_effect = RuntimeError("fixture browser already disconnected")
    playwright = Mock()
    adapter._page, adapter._browser, adapter._pw = object(), browser, playwright

    with pytest.raises(RuntimeError, match="fixture browser already disconnected"):
        adapter.cleanup()
    adapter.cleanup()
    browser.close.assert_called_once_with()
    playwright.stop.assert_called_once_with()
    assert adapter._page is adapter._browser is adapter._pw is None


def test_adapter_cleanup_failure_preserves_result_and_logs_run_id(tmp_path, caplog):
    from automation.executable_step import ExecutableStep, ExecutableTest
    from automation.mock_adapter import MockAdapter
    from automation.runner import run_execution

    class FailingCleanup(MockAdapter):
        def cleanup(self):
            raise RuntimeError("private browser and path diagnostics")

    definition = ExecutableTest(tc_entity_id="cleanup-test", steps=[
        ExecutableStep(step_no=1, action="assert_text", target="fixture", value="expected"),
    ])
    result = run_execution("cleanup-fixture", definition, FailingCleanup(), str(tmp_path))
    assert result["overall_status"] == "PASSED"
    assert "Execution adapter cleanup failed for run cleanup-fixture (RuntimeError)" in caplog.text
    assert "private browser and path diagnostics" not in caplog.text
