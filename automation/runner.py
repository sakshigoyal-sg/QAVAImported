"""
Run orchestration (Phase 4, Track B). Given an ExecutableTest and an
adapter instance, calls the adapter's contract methods in the fixed order
(prepare → validate → execute → collect_evidence → report_result →
cleanup), persists execution_runs/execution_steps rows via core/database.py,
and saves step screenshots + the run trace/log under
OUTPUT_DIR/execution_runs/{run_id}/.

Failure classification is rule-based and deterministic — never an LLM call
— matching the plan's "must not invent the result" rule. An AI-suggested
classification can be layered on top later (stays AI_SUGGESTED until a
human confirms it) but this function always computes the SYSTEM baseline.
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import asdict
from typing import Optional

from automation.adapter_base import AutomationAdapter, validate_capability_descriptor
from automation.executable_step import ExecutableTest

logger = logging.getLogger(__name__)

FAILURE_CLASSIFICATION_RULES = (
    # (substring to match in the error message, lowercased) -> classification
    ("timeout", "AUTOMATION_TIMING"),
    ("waiting for selector", "AUTOMATION_LOCATOR"),
    ("no element found", "AUTOMATION_LOCATOR"),
    ("strict mode violation", "AUTOMATION_LOCATOR"),
    ("net::err", "ENVIRONMENT"),
    ("login did not complete", "ACCESS_OR_ROLE"),
    ("not configured", "CONFIGURATION"),
    ("differs from the expected", "EXPECTED_BEHAVIOR_CHANGED"),
    ("expected result", "EXPECTED_BEHAVIOR_CHANGED"),
)


def classify_failure(error_message: str) -> str:
    """Deterministic rule table, first match wins. Falls back to UNKNOWN —
    UNKNOWN is a legitimate, honest outcome, not a bug; it means a human
    needs to look, which is exactly what the status is for."""
    lower = (error_message or "").lower()
    for substring, classification in FAILURE_CLASSIFICATION_RULES:
        if substring in lower:
            return classification
    return "UNKNOWN"


def run_execution(run_id: str, executable_test: ExecutableTest, adapter: AutomationAdapter,
                   artifact_dir: str, context: Optional[dict] = None) -> dict:
    """Synchronous — the caller (app.py's run_execution_job) wraps this in
    asyncio.to_thread, matching every other job runner's existing pattern
    for CPU/IO-bound work. Returns a dict ready to hand to
    core.database.complete_execution_run(**result) plus the raw StepResults
    for the caller to persist via create_execution_step."""
    os.makedirs(artifact_dir, exist_ok=True)
    context = context or {}
    step_results = []
    overall_status = "ERROR"
    failure_classification = None
    page_url = ""
    observed_message = ""
    trace_path = ""
    log_path = ""
    adapter_descriptor = None

    # Wave 2 Packet 2.1 (ADR-041/059): validate the adapter's own declared
    # capabilities BEFORE prepare()/execute() are ever called — a malformed
    # descriptor must fail adapter selection cleanly, not surface as a
    # confusing mid-run error once real side effects (browser launch, login)
    # are already underway.
    try:
        descriptor = adapter.discover_capabilities()
        validation = validate_capability_descriptor(descriptor)
        if not validation.ok:
            return {
                "run_id": run_id, "overall_status": "ABORTED", "page_url": "",
                "observed_message": f"Adapter capability descriptor invalid: {validation.reason}",
                "failure_classification": "CONFIGURATION", "failure_classification_source": "SYSTEM",
                "trace_path": "", "log_path": "", "step_results": [], "adapter_descriptor": None,
            }
        adapter_descriptor = asdict(descriptor)
        logger.info("run_execution: run_id=%s adapter=%s@%s contract_v%s max_level=%s",
                    run_id, descriptor.adapter_name, descriptor.adapter_version,
                    descriptor.contract_version, descriptor.max_capability_level)
    except Exception as e:
        return {
            "run_id": run_id, "overall_status": "ABORTED", "page_url": "",
            "observed_message": f"discover_capabilities() failed: {e}",
            "failure_classification": "CONFIGURATION", "failure_classification_source": "SYSTEM",
            "trace_path": "", "log_path": "", "step_results": [], "adapter_descriptor": None,
        }

    try:
        adapter.prepare(context)
        validation = adapter.validate(context)
        if not validation.ok:
            overall_status = "ABORTED"
            failure_classification = "CONFIGURATION" if "not configured" in validation.reason.lower() else "ACCESS_OR_ROLE"
            observed_message = validation.reason
        else:
            step_results = adapter.execute(executable_test.steps)
            any_failed = any(r.status in ("FAILED", "ERROR") for r in step_results)
            all_ran = len(step_results) == len(executable_test.steps)
            if any_failed:
                overall_status = "FAILED"
                failed_step = next(r for r in step_results if r.status in ("FAILED", "ERROR"))
                failure_classification = classify_failure(failed_step.error_message)
                observed_message = failed_step.error_message
            elif not all_ran:
                overall_status = "ERROR"
                observed_message = "Execution stopped before all steps ran"
            else:
                overall_status = "PASSED"

            evidence = adapter.collect_evidence(run_id)
            page_url = evidence.page_url
            trace_path = evidence.trace_path
            log_path = evidence.log_path
            if overall_status == "PASSED":
                observed_message = evidence.observed_message or observed_message

        adapter.report_result(run_id, overall_status)
    except Exception as e:
        overall_status = "ERROR"
        failure_classification = classify_failure(str(e))
        observed_message = str(e)
    finally:
        try:
            adapter.cleanup()
        except Exception:
            pass  # cleanup must never mask the real outcome computed above

    return {
        "run_id": run_id,
        "overall_status": overall_status,
        "page_url": page_url,
        "observed_message": observed_message,
        "failure_classification": failure_classification,
        "failure_classification_source": "SYSTEM",
        "trace_path": trace_path,
        "log_path": log_path,
        "step_results": step_results,
        "adapter_descriptor": adapter_descriptor,
    }
