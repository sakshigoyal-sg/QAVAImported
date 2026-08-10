"""
Real Oracle Fusion validation for the Phase 4 execution adapter.

DELIBERATELY ISOLATED from every other test in this repo: everything under
tests/ (sample_run.py, test_excel_counts.py, test_phase4_evidence.py) is
100% offline. This file is the one exception, and it is gated so it can
NEVER fire by accident:

  1. It is under tests/live/, excluded from any default `pytest tests/` or
     `python tests/sample_run.py` run unless explicitly targeted.
  2. Every test is skipped unless RUN_LIVE_FUSION_TESTS=true is set AND
     FUSION_TEST_BASE_URL/USER/PASSWORD are all present.

Run explicitly with:
    RUN_LIVE_FUSION_TESTS=true \\
    FUSION_TEST_BASE_URL=... FUSION_TEST_USER=... FUSION_TEST_PASSWORD=... \\
    python -m pytest tests/live/test_fusion_execution.py -v -s
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

_LIVE_ENABLED = os.environ.get("RUN_LIVE_FUSION_TESTS", "false").lower() in ("1", "true", "yes")
_CREDS_PRESENT = all(os.environ.get(k, "").strip() for k in
                      ("FUSION_TEST_BASE_URL", "FUSION_TEST_USER", "FUSION_TEST_PASSWORD"))

pytestmark = pytest.mark.skipif(
    not (_LIVE_ENABLED and _CREDS_PRESENT),
    reason="Live Fusion tests require RUN_LIVE_FUSION_TESTS=true and FUSION_TEST_BASE_URL/USER/PASSWORD.",
)


def test_playwright_installed():
    """First real check: is the optional dependency actually present? Fails
    loudly with the install command rather than an opaque ImportError deep
    inside the adapter."""
    try:
        import playwright  # noqa: F401
    except ImportError:
        pytest.fail("playwright is not installed — run "
                     "`pip install playwright && playwright install chromium`")


def test_adapter_can_log_in_to_configured_environment():
    """Smoke test: prepare() + validate() against the real configured
    environment, nothing more — proves credentials and connectivity work
    before any real step content is trusted. No test-case content is
    executed here; that belongs to a specific approved test case's own
    run, exercised through the real /execute route in a full end-to-end
    manual validation pass, not asserted generically here."""
    from automation.fusion_playwright_adapter import FusionPlaywrightAdapter

    run_id = str(uuid.uuid4())
    adapter = FusionPlaywrightAdapter(run_id=run_id, artifact_dir=f"/tmp/fusion_live_test_{run_id}")
    try:
        adapter.prepare({})
        result = adapter.validate({})
        assert result.ok, f"Login/validate failed: {result.reason}"
    finally:
        adapter.cleanup()
