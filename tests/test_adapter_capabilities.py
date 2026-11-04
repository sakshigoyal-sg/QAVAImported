"""
Wave 2 / Packet 2.1 (ADR-041/059) — proves automation/runner.py validates an
adapter's discover_capabilities() descriptor BEFORE prepare()/execute() are
ever called, and that both real adapters (MockAdapter,
FusionPlaywrightAdapter) return a descriptor that passes that validation.

FusionPlaywrightAdapter is exercised only via discover_capabilities() (a
static, side-effect-free method per its own docstring) — never
prepare()/execute(), which need real playwright + FUSION_TEST_* env vars.
"""
from automation.adapter_base import CapabilityDescriptor, validate_capability_descriptor
from automation.executable_step import ExecutableStep, ExecutableTest
from automation.mock_adapter import MockAdapter
from automation.runner import run_execution


def _test():
    return ExecutableTest(
        tc_entity_id="tc:1:job1:MAN-001",
        steps=[ExecutableStep(step_no=1, action="navigate", target="/home")],
    )


class TestValidateCapabilityDescriptor:
    def test_mock_adapter_descriptor_is_valid(self):
        result = validate_capability_descriptor(MockAdapter().discover_capabilities())
        assert result.ok, result.reason

    def test_fusion_adapter_descriptor_is_valid(self):
        # discover_capabilities() is static/side-effect-free per its own
        # docstring — constructing the class without playwright installed
        # would fail in __init__, so call the method on an unconstructed
        # instance's underlying function directly via a plain object stand-in
        # is unnecessary here since FusionPlaywrightAdapter's __init__ only
        # requires playwright to be importable, which this repo's requirements
        # already list. If playwright isn't installed in this environment,
        # skip rather than fail — this test proves descriptor shape, not
        # environment setup.
        import pytest
        try:
            from automation.fusion_playwright_adapter import FusionPlaywrightAdapter
        except ImportError:
            pytest.skip("playwright not installed in this environment")
        try:
            adapter = FusionPlaywrightAdapter(run_id="r1", artifact_dir="/tmp")
        except ImportError:
            pytest.skip("playwright not installed in this environment")
        result = validate_capability_descriptor(adapter.discover_capabilities())
        assert result.ok, result.reason

    def test_wrong_type_rejected(self):
        result = validate_capability_descriptor({"not": "a descriptor"})
        assert not result.ok

    def test_missing_adapter_name_rejected(self):
        d = CapabilityDescriptor(
            adapter_name="", adapter_version="1.0", contract_version=1,
            supported_actions=["click"], max_capability_level="L0",
            evidence_types=[], browser_requirements="", supports_debug=False, supports_healing=False,
        )
        result = validate_capability_descriptor(d)
        assert not result.ok

    def test_invalid_capability_level_rejected(self):
        d = CapabilityDescriptor(
            adapter_name="x", adapter_version="1.0", contract_version=1,
            supported_actions=["click"], max_capability_level="L99",
            evidence_types=[], browser_requirements="", supports_debug=False, supports_healing=False,
        )
        result = validate_capability_descriptor(d)
        assert not result.ok

    def test_empty_supported_actions_rejected(self):
        d = CapabilityDescriptor(
            adapter_name="x", adapter_version="1.0", contract_version=1,
            supported_actions=[], max_capability_level="L0",
            evidence_types=[], browser_requirements="", supports_debug=False, supports_healing=False,
        )
        result = validate_capability_descriptor(d)
        assert not result.ok


class TestRunnerAbortsOnMalformedDescriptor:
    def test_malformed_descriptor_aborts_before_prepare(self, tmp_path):
        class BadAdapter(MockAdapter):
            def discover_capabilities(self):
                return "not a descriptor"

            def prepare(self, context):
                raise AssertionError("prepare() must never be called after a malformed descriptor")

        result = run_execution("run-bad-1", _test(), BadAdapter(), str(tmp_path))
        assert result["overall_status"] == "ABORTED"
        assert result["failure_classification"] == "CONFIGURATION"
        assert result["step_results"] == []
        assert result["adapter_descriptor"] is None

    def test_discover_capabilities_exception_aborts_before_prepare(self, tmp_path):
        class ExplodingDiscovery(MockAdapter):
            def discover_capabilities(self):
                raise RuntimeError("boom")

            def prepare(self, context):
                raise AssertionError("prepare() must never be called after discover_capabilities() raises")

        result = run_execution("run-bad-2", _test(), ExplodingDiscovery(), str(tmp_path))
        assert result["overall_status"] == "ABORTED"
        assert result["failure_classification"] == "CONFIGURATION"
        # Found by an independent review pass on this packet: this branch
        # originally omitted "failure_classification_source", which app.py's
        # run_execution_job reads unconditionally via result["..."] — a real
        # adapter whose discover_capabilities() raises would have hit an
        # uncaught KeyError here instead of the clean ABORTED/CONFIGURATION
        # path this packet exists to guarantee. Every key run_execution_job
        # reads must be present on every return path, not just the "happy
        # abort" one.
        assert result["failure_classification_source"] == "SYSTEM"
        assert result["page_url"] == ""
        assert result["trace_path"] == ""
        assert result["log_path"] == ""
        assert result["step_results"] == []

    def test_valid_descriptor_run_includes_descriptor_in_result(self, tmp_path):
        result = run_execution("run-good-1", _test(), MockAdapter(), str(tmp_path))
        # A navigate-only test verifies nothing: NOT_VERIFIED, never PASSED (Automation Studio defect G1).
        assert result["overall_status"] == "NOT_VERIFIED"
        assert result["adapter_descriptor"]["adapter_name"] == "mock_v1"
        assert result["adapter_descriptor"]["contract_version"] == 1

    def test_every_early_return_path_has_the_same_key_set_as_the_happy_path(self, tmp_path):
        """Structural guard against the exact bug the review pass found: a
        new early-return branch added later in run_execution() that omits a
        key app.py's run_execution_job reads unconditionally. Every return
        path must expose the same key set as the normal completion path."""
        happy = run_execution("run-keys-happy", _test(), MockAdapter(), str(tmp_path))
        expected_keys = set(happy.keys())

        class BadAdapter(MockAdapter):
            def discover_capabilities(self):
                return "not a descriptor"

        class ExplodingDiscovery(MockAdapter):
            def discover_capabilities(self):
                raise RuntimeError("boom")

        for label, adapter in [("malformed", BadAdapter()), ("exception", ExplodingDiscovery())]:
            result = run_execution(f"run-keys-{label}", _test(), adapter, str(tmp_path))
            assert set(result.keys()) == expected_keys, f"{label} path key set drifted from the happy path"
