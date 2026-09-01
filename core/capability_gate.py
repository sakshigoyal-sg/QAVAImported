"""
Wave 2 Packet 2.2 (ADR-043/060) — the one server-side capability-ceiling
enforcement gate, per ADR-043's own decision ("a client's declared ceiling
... enforcement is one server-side gate, not scattered per-feature checks").

Effective permission for any real Oracle execution attempt is the minimum
of five independent terms:

    min(
        deployment global ceiling,       # ENABLE_FUSION_EXECUTION, mapped onto the L0-L4 scale
        environment's approved ceiling,  # environment_profiles.capability_level
        adapter's own max capability,    # Packet 2.1's CapabilityDescriptor.max_capability_level
        caller RBAC permission,          # boolean gate, not part of the min() itself
        action-specific approval,        # environment_profiles.allowed_action_classes
    )

`ENABLE_FUSION_EXECUTION` continues to gate whether browser execution is
POSSIBLE at all globally, but per ADR-043 is never itself the authorization
decision — it's one term in the min(), mapped conservatively: on, it caps
nothing additional (L4, the highest level, since nothing built here ever
reaches L4 anyway); off, it caps at L2 (below L3's "controlled browser
execution" threshold), so a project with an L3-approved environment still
cannot execute if the deployment-wide flag is off — matches today's
existing behavior where the flag alone already blocks all real execution.

L4 is prohibited outright, always, regardless of what the min() computes —
no L4 write-action path exists anywhere in this codebase (ADR-043's own
scoping), so this gate must never authorize it even if every other term
happened to compute L4.

Gotcha for anyone turning ENABLE_ENVIRONMENT_CAPABILITY_GATE on in a demo/
mock environment: automation/mock_adapter.py's discover_capabilities()
reports max_capability_level="L0" (it never actually reaches Oracle), so
the adapter term in the min() alone caps every mock-adapter run below L3 —
this gate will block ALL execution through the mock adapter regardless of
how permissive the environment profile is. This is intentional (a mock run
should never be mistaken for a real L3 execution at this layer), but it
means the gate can't be exercised end-to-end against real demo data with
ENABLE_FUSION_EXECUTION off — only against a real Fusion adapter, or in
tests that construct the descriptor directly.
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional

from automation.adapter_base import CAPABILITY_LEVELS, ValidationResult


def _rank(level: str) -> int:
    try:
        return CAPABILITY_LEVELS.index(level)
    except ValueError:
        return -1  # unknown level ranks below L0 — never satisfies any floor check


def deployment_ceiling(fusion_execution_enabled: bool) -> str:
    """ENABLE_FUSION_EXECUTION mapped onto the L0-L4 scale — see module
    docstring for why off maps to L2 (below the L3 threshold real browser
    execution needs) rather than L0 (L0/L1/L2 read-only/discovery flows are
    unaffected by this flag, which only ever gated browser execution)."""
    return "L4" if fusion_execution_enabled else "L2"


def authorize_execution(
    environment_profile: Dict[str, Any],
    adapter_descriptor: Dict[str, Any],
    caller_can_execute: bool,
    action_class: str,
    fusion_execution_enabled: bool,
) -> ValidationResult:
    """The one check every real-execution route must call before dispatching
    an adapter. Returns ValidationResult(ok=False, reason=...) for the first
    failing condition — fails closed on every branch (inactive environment,
    expired approval, missing permission, disallowed action class, or an
    effective ceiling below L3), never defaults to allowed."""
    if not caller_can_execute:
        return ValidationResult(ok=False, reason="caller lacks EXECUTE_AUTOMATION permission")

    if not environment_profile.get("is_active"):
        return ValidationResult(ok=False, reason="environment profile is inactive")

    expires_at = environment_profile.get("approval_expires_at")
    if expires_at and time.time() > expires_at:
        return ValidationResult(ok=False, reason="environment profile's approval has expired")

    allowed_classes = environment_profile.get("allowed_action_classes") or []
    if allowed_classes and action_class not in allowed_classes:
        return ValidationResult(
            ok=False,
            reason=f"action class '{action_class}' is not in this environment's allowed_action_classes",
        )

    env_level = environment_profile.get("capability_level", "L0")
    adapter_level = adapter_descriptor.get("max_capability_level", "L0")
    dep_level = deployment_ceiling(fusion_execution_enabled)

    effective = min((dep_level, env_level, adapter_level), key=_rank)

    if effective == "L4":
        return ValidationResult(ok=False, reason="L4 execution is prohibited — no L4 path is built")

    if _rank(effective) < _rank("L3"):
        return ValidationResult(
            ok=False,
            reason=(
                f"effective capability level '{effective}' (min of deployment={dep_level}, "
                f"environment={env_level}, adapter={adapter_level}) is below L3 — "
                "controlled browser execution requires L3"
            ),
        )

    return ValidationResult(ok=True, reason=effective)
