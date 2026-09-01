"""
Abstract execution-adapter contract (Phase 4, Track B; capability
discovery added Wave 2 Packet 2.1, ADR-041/059).

Zero Oracle-specific code belongs in this file — that is the entire point
of the boundary. automation/fusion_playwright_adapter.py is the one
concrete implementation for this phase; a future adapter (a different
Oracle environment, or in principle a different application entirely)
implements this same contract without touching automation/runner.py.

CONTRACT_VERSION exists so a future second adapter (or a consumer like
Wave 2 Packet 2.2's capability-ceiling enforcement) can detect a shape
mismatch instead of silently miscalling a method that doesn't exist —
bump this whenever an abstract method is added, removed, or has its
required-field shape changed in a way an existing implementation would
need to be touched for.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from automation.executable_step import ExecutableStep

CONTRACT_VERSION = 1

# ADR-043's L0-L4 Oracle-connectivity capability scale — the same vocabulary
# Wave 2 Packet 2.2's environment-profile ceiling and Packet 2.1's per-adapter
# descriptor both speak, so a project's approved ceiling and an adapter's own
# maximum can be compared with a plain string membership/ordering check.
CAPABILITY_LEVELS = ("L0", "L1", "L2", "L3", "L4")


@dataclass
class CapabilityDescriptor:
    """What one adapter instance can actually do — returned by
    discover_capabilities() and validated by automation/runner.py BEFORE
    prepare()/execute() are ever called (a malformed descriptor must fail
    adapter selection, not surface as a confusing mid-run error). Every
    field here is something a caller (the capability-enforcement gate in
    Packet 2.2, or a human reading execution telemetry) needs to decide
    whether this adapter is fit for a given environment/action — this is
    not a free-form bag, callers should be able to rely on every field
    being present and correctly typed once validate_capability_descriptor()
    has passed it."""
    adapter_name: str
    adapter_version: str
    contract_version: int
    supported_actions: List[str]
    max_capability_level: str            # one of CAPABILITY_LEVELS
    evidence_types: List[str]
    browser_requirements: str            # e.g. "chromium" or "" if not browser-based
    supports_debug: bool
    supports_healing: bool               # false for every adapter today — Wave 3 does not change this
    operational_limits: Dict[str, Any] = field(default_factory=dict)


def validate_capability_descriptor(descriptor: Any) -> "ValidationResult":
    """Fails loud and early rather than letting a malformed/missing
    descriptor surface as a confusing failure deep inside a run. Checks
    shape and value validity, not business-rule fitness for a particular
    environment (that's Packet 2.2's job, layered on top of a descriptor
    that has already passed this check)."""
    if not isinstance(descriptor, CapabilityDescriptor):
        return ValidationResult(ok=False, reason=f"discover_capabilities() must return a CapabilityDescriptor, got {type(descriptor).__name__}")
    if not descriptor.adapter_name or not isinstance(descriptor.adapter_name, str):
        return ValidationResult(ok=False, reason="capability descriptor missing a non-empty adapter_name")
    if not descriptor.adapter_version or not isinstance(descriptor.adapter_version, str):
        return ValidationResult(ok=False, reason="capability descriptor missing a non-empty adapter_version")
    if not isinstance(descriptor.contract_version, int) or descriptor.contract_version < 1:
        return ValidationResult(ok=False, reason=f"capability descriptor contract_version must be a positive int, got {descriptor.contract_version!r}")
    if not isinstance(descriptor.supported_actions, list) or not descriptor.supported_actions:
        return ValidationResult(ok=False, reason="capability descriptor must declare a non-empty supported_actions list")
    if descriptor.max_capability_level not in CAPABILITY_LEVELS:
        return ValidationResult(ok=False, reason=f"capability descriptor max_capability_level must be one of {CAPABILITY_LEVELS}, got {descriptor.max_capability_level!r}")
    if not isinstance(descriptor.evidence_types, list):
        return ValidationResult(ok=False, reason="capability descriptor evidence_types must be a list")
    if not isinstance(descriptor.supports_debug, bool) or not isinstance(descriptor.supports_healing, bool):
        return ValidationResult(ok=False, reason="capability descriptor supports_debug/supports_healing must be bool")
    if not isinstance(descriptor.operational_limits, dict):
        return ValidationResult(ok=False, reason="capability descriptor operational_limits must be a dict")
    return ValidationResult(ok=True)


@dataclass
class StepResult:
    step_no: int
    status: str                      # PASSED | FAILED | SKIPPED | ERROR
    started_at: float
    completed_at: float
    error_message: str = ""
    screenshot_path: str = ""
    page_url: str = ""


@dataclass
class ValidationResult:
    ok: bool
    reason: str = ""


@dataclass
class EvidenceBundle:
    trace_path: str = ""
    log_path: str = ""
    page_url: str = ""
    observed_message: str = ""
    data_context: Dict[str, Any] = field(default_factory=dict)


class AutomationAdapter(ABC):
    """One adapter instance corresponds to one execution run's lifecycle:
    prepare → validate → execute → collect_evidence → report_result →
    cleanup, called in that order by automation/runner.py. Never called
    out of order, never called concurrently for the same instance."""

    @abstractmethod
    def prepare(self, context: Dict[str, Any]) -> None:
        """Establish whatever session/connection state execute() needs
        (e.g. log in, navigate to a known starting point). context carries
        environment/credentials resolved by the caller — this method must
        not read raw secrets itself beyond what context supplies."""

    @abstractmethod
    def validate(self, context: Dict[str, Any]) -> ValidationResult:
        """Precondition check (e.g. target environment reachable, expected
        role/access present) BEFORE executing any step. A failed validation
        must short-circuit the run with an ACCESS_OR_ROLE/ENVIRONMENT/
        CONFIGURATION classification, not attempt to execute anyway."""

    @abstractmethod
    def execute(self, steps: List[ExecutableStep]) -> List[StepResult]:
        """Runs each step in order, stopping at the first FAILED/ERROR
        unless a step is explicitly a non-blocking capture. Never invents
        or skips a step outside what was passed in."""

    @abstractmethod
    def collect_evidence(self, run_id: str) -> EvidenceBundle:
        """Assembles the run-level evidence bundle (trace/log/final page/
        observed message) after execute() completes, regardless of overall
        outcome — evidence is collected on failure too."""

    @abstractmethod
    def report_result(self, run_id: str, overall_status: str) -> None:
        """Adapter-side hook for any adapter-specific result reporting
        (e.g. releasing a held test-data lock). Most adapters can no-op
        here — the actual execution_runs/execution_steps persistence is
        automation/runner.py's responsibility, not the adapter's."""

    @abstractmethod
    def cleanup(self) -> None:
        """Tear down whatever prepare() established. Must be safe to call
        even if prepare()/execute() raised partway through."""

    @abstractmethod
    def discover_capabilities(self) -> CapabilityDescriptor:
        """Returns this adapter's capability descriptor. Must be callable
        BEFORE prepare() — automation/runner.py calls this first, validates
        it, and aborts the run without ever calling prepare()/execute() if
        the descriptor is malformed. Implementations should return a
        static/near-static descriptor (no network calls, no side effects)
        since this is a pre-flight check, not part of the execution
        lifecycle itself."""
