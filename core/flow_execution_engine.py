"""
Wave 3 Packet 3.6 (ADR-070) — execution runtime for automation_flow_versions.

Packet 3.4 (ADR-068) built the pre-flight authorization gate but explicitly
deferred an actual runtime: "nothing executes it — automation/runner.py
still only executes the separate executable_test_definitions model." This
module is that runtime's business-logic half (app.py owns the job/HTTP
half, matching the same split as every other job type).

Deliberately the smallest pipeline that closes the gap (CLAUDE.md's
Knowledge Layer operating rule #4, applied here to automation): it does NOT
introduce a parallel execution model. A flow version's `steps` are already
shaped exactly like automation/executable_step.py's ExecutableStep dicts
(step_no/action/target/value/expected — enforced by
automation_flow_engine.py's own step validation), so this module converts
them into an ExecutableTest and hands them to the EXISTING
automation/runner.py::run_execution() — the same adapter contract, the same
failure classification, the same execution_runs/execution_steps tables the
tc-level pipeline already uses. No new DB tables. A flow-version run is
tagged with a synthetic tc_entity_id ("flow_version:{flow_id}:{version_id}")
so it's distinguishable from a tc-level run without a schema migration.

Adapter selection follows the exact rule app.py::run_execution_job already
established: real FusionPlaywrightAdapter when ENABLE_FUSION_EXECUTION is
on, otherwise MockAdapter. With no live Oracle sandbox in this environment
(see docs/DECISIONS.md ADR-068/070), every flow execution here runs through
MockAdapter today — real DB rows, real step-by-step pass/fail evaluation,
real evidence-engine classification, only the browser is a stand-in. This
is the intentional "buildable now, honest about what it is" demo mode:
nothing here is a placeholder for what happens when a real adapter is
wired in later — it is the identical pipeline a real adapter will run
through, per automation/adapter_base.py's whole point of existing.
"""
from __future__ import annotations

import logging
import time
import uuid
from dataclasses import asdict
from typing import Any, Dict, Optional

import core.automation_flow_engine as flow_engine
import core.database as db
from core.flow_execution_gate import authorize_flow_execution
from core.settings import settings

logger = logging.getLogger(__name__)


def flow_version_tc_entity_id(flow_id: int, version_id: int) -> str:
    """The synthetic tc_entity_id every flow-version execution_runs row
    carries — never a real tc_entity_id, always this exact prefix, so a
    caller can tell a flow-version run apart from a tc-level run by
    inspecting execution_runs.tc_entity_id alone."""
    return f"flow_version:{flow_id}:{version_id}"


async def execute_flow_version(
    project_id: int,
    version_id: int,
    run_id: str,
    triggered_by: int,
    environment: str = "DEMO",
) -> Dict[str, Any]:
    """Authorizes, then runs, one ACTIVE automation_flow_version. Returns a
    dict shaped like automation/runner.py::run_execution()'s return value
    plus flow_id/version_number, ready for the caller to persist via
    core.database.complete_execution_run(). Raises ValueError only for
    caller-programming-error cases (unknown version) that a route should
    turn into a 404 before ever reaching here — every reachable-at-runtime
    failure (gate rejection, adapter error) is returned, never raised, so
    a background job always has a terminal result to persist."""
    version = await flow_engine.get_version(project_id, version_id)
    if not version:
        raise ValueError(f"flow version {version_id} not found in project {project_id}")

    adapter_name = "playwright_fusion_v1" if settings.enable_fusion_execution else "mock_v1"
    artifact_dir = str(settings.output_dir / "execution_runs" / run_id)

    if settings.enable_fusion_execution:
        from automation.fusion_playwright_adapter import FusionPlaywrightAdapter
        adapter = FusionPlaywrightAdapter(run_id=run_id, artifact_dir=artifact_dir)
    else:
        from automation.mock_adapter import MockAdapter
        adapter = MockAdapter()

    descriptor = adapter.discover_capabilities()

    environment_profile: Dict[str, Any] = {}
    if settings.enable_environment_capability_gate:
        environment_profile = await db.get_environment_profile_by_name(project_id, environment) or {}

    gate_result = await authorize_flow_execution(
        project_id=project_id,
        version_id=version_id,
        environment_profile=environment_profile,
        adapter_descriptor=asdict(descriptor),
        caller_can_execute=True,  # the route's EXECUTE_AUTOMATION Depends() already ran before this was scheduled
        action_class="default",
        fusion_execution_enabled=settings.enable_fusion_execution,
        capability_gate_enabled=settings.enable_environment_capability_gate,
    )
    if not gate_result.ok:
        # Same audit posture as app.py::run_execution_job's own capability-gate
        # rejection branch — a blocked execution attempt is exactly the kind
        # of event core/audit.py's own docstring calls out ("mutating/
        # sensitive actions"). Best-effort: audit_log() never raises.
        from core.audit import AuditEvent, audit_log
        audit_log(AuditEvent.PERMISSION_DENIED, user_id=triggered_by, project_id=str(project_id),
                  resource_id=run_id, metadata={"reason": gate_result.reason, "flow_id": version["flow_id"],
                                                 "version_id": version_id})
        return {
            "run_id": run_id, "flow_id": version["flow_id"], "version_id": version_id,
            "overall_status": "ABORTED", "page_url": "", "observed_message": gate_result.reason,
            "failure_classification": "CONFIGURATION", "failure_classification_source": "SYSTEM",
            "trace_path": "", "log_path": "", "step_results": [], "adapter_descriptor": None,
            "adapter_name": adapter_name,
        }

    from automation.executable_step import ExecutableStep, ExecutableTest
    from automation.runner import run_execution

    # A flow version's steps (core/automation_flow_engine.py) carry
    # action/target/value/expected but never step_no — sequence is
    # positional (list order), unlike executable_test_definitions rows
    # which are authored with an explicit step_no. Assign 1-indexed
    # step_no here rather than trusting any stray "step_no" key a caller
    # might have put in the raw dict, so numbering always matches actual
    # execution order.
    steps = [
        ExecutableStep(step_no=i, action=s["action"], target=s.get("target", ""),
                        value=s.get("value", ""), expected=s.get("expected", ""))
        for i, s in enumerate(version["steps"], start=1)
    ]
    executable_test = ExecutableTest(
        tc_entity_id=flow_version_tc_entity_id(version["flow_id"], version_id),
        steps=steps,
        environment_binding=environment,
    )

    result = run_execution(
        run_id=run_id, executable_test=executable_test, adapter=adapter,
        artifact_dir=artifact_dir, context={}, project_id=str(project_id),
    )
    result["flow_id"] = version["flow_id"]
    result["version_id"] = version_id
    result["adapter_name"] = adapter_name
    # Exposed so the caller (app.py's run_flow_execution_job) can persist
    # each execution_steps row with the real action/target it ran, without
    # re-fetching the version or re-parsing version["steps"] itself.
    result["steps"] = [s.to_dict() for s in steps]
    return result
