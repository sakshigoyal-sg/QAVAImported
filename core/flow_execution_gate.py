"""
Wave 3 Packet 3.4 (ADR-068) — runtime capability enforcement for flow
execution.

Scoped down from the packet's full text at the user's explicit direction:
this environment has no live Oracle sandbox and no adapter-level execution
runtime wired to `automation_flow_versions` yet (Packet 3.2/3.3 built the
authoring model; nothing executes it — `automation/runner.py` still only
executes the separate `executable_test_definitions` model). Building a
real interactive execution loop against a runtime that doesn't exist, and
can't be exercised end-to-end without a live/mock adapter wired to a flow
version, would be speculative code with no way to prove it correct beyond
"it compiles." So this packet delivers the validation gate — the
"authorize before dispatch" half — and honestly defers the rest:

**Delivered**: `authorize_flow_execution()` — the single pre-flight check
an eventual flow-execution route must call before ever invoking an
adapter, composing:
  - flow version must be `ACTIVE` (Packet 3.2's approval-state requirement
    — an unsupported action or an unapproved version must fail before
    execution starts, not mid-run)
  - every action used in the version's steps must be in the adapter's
    `supported_actions` (Packet 2.1's `CapabilityDescriptor`)
  - the adapter must declare at least one `evidence_types` entry (required
    evidence capability)
  - every `object_refs` entry must still resolve to a real, same-project
    object (Packet 3.3) — re-checked at execution time, not just at
    submit-for-review time, since an object could be deactivated after a
    version was approved
  - environment ceiling / RBAC / deployment ceiling — delegated to Packet
    2.2's `core/capability_gate.py::authorize_execution()` rather than
    reimplemented

**Deferred, honestly, not silently dropped**: controlled debug execution
(single-step, pause, resume, stop, screenshot, read-only state inspection)
needs an actual runtime driving a flow version step-by-step against an
adapter — that runtime doesn't exist in this environment and building one
now, with no live/mock execution path to prove it against, would be
exactly the kind of "feature flag as proof of capability" CLAUDE.md and
this initiative's operating rules warn against. This module's docstring
and `docs/architecture/wave2-wave3-plan.md`'s Packet 3.4 status record
this explicitly so it isn't mistaken for done.
"""
from __future__ import annotations

from typing import Any, Dict, List

import core.automation_flow_engine as flow_engine
import core.automation_object_repository as object_repo
import core.capability_gate as capability_gate
from automation.adapter_base import ValidationResult


def _malformed_step_indices(steps: List[Any]) -> List[int]:
    """A step that isn't a dict, or has no non-empty 'action' key, must be
    an explicit rejection — NOT silently excluded from the action-support
    check below. Independent review caught this as a real gap: the
    original _step_actions() dropped malformed steps from the set it diffs
    against supported_actions, so a version with e.g. steps=[{"target":
    "#btn"}] (no "action") would report zero unsupported actions and pass,
    despite containing a step no adapter could execute."""
    return [i for i, s in enumerate(steps) if not (isinstance(s, dict) and s.get("action"))]


def _step_actions(steps: List[Any]) -> set:
    return {s["action"] for s in steps if isinstance(s, dict) and s.get("action")}


async def authorize_flow_execution(
    project_id: int,
    version_id: int,
    environment_profile: Dict[str, Any],
    adapter_descriptor: Dict[str, Any],
    caller_can_execute: bool,
    action_class: str,
    fusion_execution_enabled: bool,
    capability_gate_enabled: bool = True,
) -> ValidationResult:
    """Fails closed on every branch, same contract as
    capability_gate.authorize_execution(): returns ValidationResult(ok=False,
    reason=...) for the first failing condition, never defaults to allowed.
    Does not mutate anything — pure read + compose."""
    version = await flow_engine.get_version(project_id, version_id)
    if not version:
        return ValidationResult(ok=False, reason=f"flow version {version_id} not found in project {project_id}")

    if version["status"] != flow_engine.STATUS_ACTIVE:
        return ValidationResult(
            ok=False,
            reason=f"flow version is {version['status']}, not ACTIVE — only an approved, active version may execute",
        )

    malformed = _malformed_step_indices(version["steps"])
    if malformed:
        return ValidationResult(
            ok=False, reason=f"step(s) at index {malformed} have no valid 'action' — cannot be authorized for execution",
        )

    supported = set(adapter_descriptor.get("supported_actions") or [])
    unsupported = _step_actions(version["steps"]) - supported
    if unsupported:
        return ValidationResult(
            ok=False, reason=f"adapter does not support action(s): {sorted(unsupported)}",
        )

    if not adapter_descriptor.get("evidence_types"):
        return ValidationResult(ok=False, reason="adapter declares no evidence_types — required evidence capability missing")

    if version["object_refs"]:
        try:
            await object_repo.validate_object_refs(project_id, version["object_refs"])
        except object_repo.ObjectReferenceError as e:
            return ValidationResult(ok=False, reason=f"object reference invalid: {e}")

    if not caller_can_execute:
        return ValidationResult(ok=False, reason="caller lacks EXECUTE_AUTOMATION permission")

    # Packet 3.6 amendment (ADR-070): capability_gate_enabled mirrors the
    # existing ENABLE_ENVIRONMENT_CAPABILITY_GATE precedent used by
    # app.py::run_execution_job for the tc-level pipeline. Without this,
    # a demo/mock-adapter run (max_capability_level="L0", see
    # capability_gate.py's own module docstring "Gotcha") would be rejected
    # unconditionally by the L3 floor below, even though a mock run through
    # this exact pipeline is a legitimate, honestly-labeled demo mode — the
    # same posture automation/mock_adapter.py already establishes for
    # executable_test_definitions. When disabled, every other check above
    # (ACTIVE status, malformed steps, unsupported actions, evidence_types,
    # object_refs) still applies in full; only the environment/RBAC-ceiling
    # min() delegation is skipped.
    if not capability_gate_enabled:
        return ValidationResult(ok=True, reason="capability gate disabled")

    return capability_gate.authorize_execution(
        environment_profile, adapter_descriptor, caller_can_execute, action_class, fusion_execution_enabled,
    )
