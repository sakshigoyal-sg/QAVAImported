"""
One status vocabulary for every verification the configuration platform
records (core/config_platform/store.py::verification_checks), fixed in Phase 1
so Phases 3-5 plug into it instead of inventing their own.

Phase 2 writes only `config_readback`. Phase 3 maps automation/runner.py
results onto this contract through runner_status_to_check(); it does not add
a second test engine.

The rule the readiness reporting applies (process_readiness): a configuration
readback PASS proves the setup exists as approved. It is never proof that a
business process works. A process is VALIDATED only by an executed functional
or e2e PASS, with no FAIL among its checks.
"""
from __future__ import annotations

from typing import Iterable, Mapping

PASS = "PASS"
FAIL = "FAIL"
BLOCKED = "BLOCKED"
NOT_EXECUTED = "NOT_EXECUTED"
NEEDS_MANUAL_VALIDATION = "NEEDS_MANUAL_VALIDATION"
STATUSES = (PASS, FAIL, BLOCKED, NOT_EXECUTED, NEEDS_MANUAL_VALIDATION)

CHECK_TYPES = (
    "config_readback",
    "functional",
    "regression",
    "e2e",
    "integration_connectivity",
    "integration_transaction",
)
PROCESS_PROOF_TYPES = ("functional", "e2e")

# Integration readiness vocabulary (Phase 1 sets only the first three from
# documents; the rest need Phase 4's live checks). Connectivity and
# transaction results are separate fields, so a passing connectivity check
# can never imply that mapping and end-to-end transactions work.
INTEGRATION_STATUSES = (
    "DOCUMENTED",
    "DESIGN_INFORMATION_MISSING",
    "MANUAL_ACTION_REQUIRED",
    "CONFIGURED_NOT_TESTED",
    "CONFIGURED_AND_VERIFIED",
    "MISSING_ENDPOINT",
    "MISSING_CREDENTIALS",
    "MAPPING_INCOMPLETE",
    "EXTERNAL_SYSTEM_UNAVAILABLE",
    "BLOCKED",
)

_RUNNER_MAP = {"PASSED": PASS, "FAILED": FAIL, "ERROR": FAIL, "ABORTED": BLOCKED}


def runner_status_to_check(runner_status: str, executed_against_live: bool) -> str:
    """automation/runner.py statuses onto this contract. A mock-adapter result
    is never a PASS: it becomes NOT_EXECUTED against Fusion."""
    if not executed_against_live:
        return NOT_EXECUTED
    return _RUNNER_MAP.get((runner_status or "").upper(), NEEDS_MANUAL_VALIDATION)


def validate(check_type: str, status: str, executed: bool) -> None:
    if check_type not in CHECK_TYPES:
        raise ValueError(f"unknown check_type {check_type!r}")
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}")
    if status in (PASS, FAIL) and not executed:
        raise ValueError("PASS or FAIL requires a check that actually executed")


def process_readiness(checks: Iterable[Mapping]) -> str:
    """CONFIGURED_NOT_PROCESS_TESTED / VALIDATED / FAILED / BLOCKED / NOT_STARTED."""
    checks = list(checks)
    if any(c["status"] == FAIL and c.get("executed") for c in checks):
        return "FAILED"
    if any(c["status"] == BLOCKED for c in checks):
        return "BLOCKED"
    proof = [c for c in checks if c["check_type"] in PROCESS_PROOF_TYPES and c.get("executed")]
    if proof and all(c["status"] == PASS for c in proof):
        return "VALIDATED"
    if any(c["check_type"] == "config_readback" and c["status"] == PASS and c.get("executed") for c in checks):
        return "CONFIGURED_NOT_PROCESS_TESTED"
    return "NOT_STARTED"
