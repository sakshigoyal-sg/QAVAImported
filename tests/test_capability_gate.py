"""
Wave 2 / Packet 2.2 (ADR-043/060) — core/capability_gate.py's
authorize_execution(), the one server-side effective-permission calculation:

    min(deployment ceiling, environment ceiling, adapter ceiling)

gated additionally by RBAC permission, active/expiry state, and
action-class allowlist. Pure-function tests, no DB/app dependency.
"""
import time

from core.capability_gate import authorize_execution, deployment_ceiling


def _env(capability_level="L3", is_active=True, approval_expires_at=None, allowed_action_classes=None):
    return {
        "capability_level": capability_level,
        "is_active": is_active,
        "approval_expires_at": approval_expires_at,
        "allowed_action_classes": allowed_action_classes or [],
    }


def _adapter(max_capability_level="L3"):
    return {"max_capability_level": max_capability_level}


class TestDeploymentCeiling:
    def test_flag_on_maps_to_l4(self):
        assert deployment_ceiling(True) == "L4"

    def test_flag_off_maps_to_l2(self):
        assert deployment_ceiling(False) == "L2"


class TestAuthorizeExecution:
    def test_l1_environment_cannot_execute_even_with_global_flag_on(self):
        """Literal exit-proof case: an L1/L2 environment cannot trigger
        browser execution even if ENABLE_FUSION_EXECUTION is enabled."""
        result = authorize_execution(
            environment_profile=_env(capability_level="L1"),
            adapter_descriptor=_adapter("L3"),
            caller_can_execute=True, action_class="default",
            fusion_execution_enabled=True,
        )
        assert not result.ok

    def test_l3_environment_executes_only_through_l3_capable_adapter(self):
        """An L3 environment with a mock (L0) adapter still fails — the
        adapter's own ceiling is a real term in the min(), not bypassed by
        a high environment ceiling."""
        result = authorize_execution(
            environment_profile=_env(capability_level="L3"),
            adapter_descriptor=_adapter("L0"),
            caller_can_execute=True, action_class="default",
            fusion_execution_enabled=True,
        )
        assert not result.ok

    def test_l3_environment_with_l3_adapter_and_flag_on_succeeds(self):
        result = authorize_execution(
            environment_profile=_env(capability_level="L3"),
            adapter_descriptor=_adapter("L3"),
            caller_can_execute=True, action_class="default",
            fusion_execution_enabled=True,
        )
        assert result.ok

    def test_l3_environment_blocked_when_global_flag_off(self):
        """Deployment ceiling maps off->L2, below L3 — the existing global
        on/off behavior is preserved even with everything else approved."""
        result = authorize_execution(
            environment_profile=_env(capability_level="L3"),
            adapter_descriptor=_adapter("L3"),
            caller_can_execute=True, action_class="default",
            fusion_execution_enabled=False,
        )
        assert not result.ok

    def test_missing_rbac_permission_fails_closed(self):
        result = authorize_execution(
            environment_profile=_env(capability_level="L3"),
            adapter_descriptor=_adapter("L3"),
            caller_can_execute=False, action_class="default",
            fusion_execution_enabled=True,
        )
        assert not result.ok
        assert "permission" in result.reason.lower()

    def test_inactive_environment_fails_closed(self):
        result = authorize_execution(
            environment_profile=_env(capability_level="L3", is_active=False),
            adapter_descriptor=_adapter("L3"),
            caller_can_execute=True, action_class="default",
            fusion_execution_enabled=True,
        )
        assert not result.ok
        assert "inactive" in result.reason.lower()

    def test_expired_approval_fails_closed(self):
        result = authorize_execution(
            environment_profile=_env(capability_level="L3", approval_expires_at=time.time() - 3600),
            adapter_descriptor=_adapter("L3"),
            caller_can_execute=True, action_class="default",
            fusion_execution_enabled=True,
        )
        assert not result.ok
        assert "expired" in result.reason.lower()

    def test_future_approval_expiry_does_not_fail(self):
        result = authorize_execution(
            environment_profile=_env(capability_level="L3", approval_expires_at=time.time() + 3600),
            adapter_descriptor=_adapter("L3"),
            caller_can_execute=True, action_class="default",
            fusion_execution_enabled=True,
        )
        assert result.ok

    def test_disallowed_action_class_fails_closed(self):
        result = authorize_execution(
            environment_profile=_env(capability_level="L3", allowed_action_classes=["read_only"]),
            adapter_descriptor=_adapter("L3"),
            caller_can_execute=True, action_class="write",
            fusion_execution_enabled=True,
        )
        assert not result.ok

    def test_empty_allowed_action_classes_means_unrestricted(self):
        result = authorize_execution(
            environment_profile=_env(capability_level="L3", allowed_action_classes=[]),
            adapter_descriptor=_adapter("L3"),
            caller_can_execute=True, action_class="anything",
            fusion_execution_enabled=True,
        )
        assert result.ok

    def test_l4_is_always_prohibited_even_if_every_term_is_l4(self):
        """No L4 execution path is built anywhere — this must reject even
        in the pathological case where every individual ceiling says L4."""
        result = authorize_execution(
            environment_profile=_env(capability_level="L4"),
            adapter_descriptor=_adapter("L4"),
            caller_can_execute=True, action_class="default",
            fusion_execution_enabled=True,
        )
        assert not result.ok
        assert "l4" in result.reason.lower()
