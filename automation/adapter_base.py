"""
Abstract execution-adapter contract (Phase 4, Track B).

Zero Oracle-specific code belongs in this file — that is the entire point
of the boundary. automation/fusion_playwright_adapter.py is the one
concrete implementation for this phase; a future adapter (a different
Oracle environment, or in principle a different application entirely)
implements this same contract without touching automation/runner.py.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from automation.executable_step import ExecutableStep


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
