"""
The one concrete execution adapter for Phase 4 — Oracle Fusion via
Playwright. All Redwood navigation/selector/wait logic lives here and only
here; automation/adapter_base.py and automation/runner.py know nothing
Oracle-specific.

Deliberately narrow, per the Phase 4 plan: one environment, one approved
service account, controlled deterministic actions, no self-healing, no
LLM-driven clicking. Locator drift on a real Redwood upgrade is an accepted
operational cost that surfaces as AUTOMATION_LOCATOR failures for a human
to fix — this adapter does not attempt to auto-recover from it.

Playwright is imported lazily inside __init__, never at module load time,
so importing this file (or automation/ generally) never requires the
`playwright` package to be installed unless ENABLE_FUSION_EXECUTION is
actually true and a real adapter instance is constructed.
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict, List

from automation.adapter_base import (
    CONTRACT_VERSION, AutomationAdapter, CapabilityDescriptor, EvidenceBundle, StepResult, ValidationResult,
)
from automation.executable_step import ACTIONS, ExecutableStep

ADAPTER_NAME = "playwright_fusion_v1"
ADAPTER_VERSION = "1.0.0"


class FusionEnvironmentNotConfigured(RuntimeError):
    pass


class FusionPlaywrightAdapter(AutomationAdapter):
    def __init__(self, run_id: str, artifact_dir: str):
        try:
            from playwright.sync_api import sync_playwright  # lazy, optional dependency
        except ImportError as e:
            raise ImportError(
                "playwright is not installed. Install it with "
                "`pip install playwright && playwright install chromium` "
                "before enabling ENABLE_FUSION_EXECUTION."
            ) from e
        self._sync_playwright = sync_playwright
        self.run_id = run_id
        self.artifact_dir = artifact_dir
        self._pw = None
        self._browser = None
        self._page = None

        self.base_url = os.environ.get("FUSION_TEST_BASE_URL", "").strip()
        self.user = os.environ.get("FUSION_TEST_USER", "").strip()
        self.password = os.environ.get("FUSION_TEST_PASSWORD", "").strip()

    def prepare(self, context: Dict[str, Any]) -> None:
        if not (self.base_url and self.user and self.password):
            raise FusionEnvironmentNotConfigured(
                "FUSION_TEST_BASE_URL / FUSION_TEST_USER / FUSION_TEST_PASSWORD "
                "must all be set — see .env.example."
            )
        self._pw = self._sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True)
        self._page = self._browser.new_page()
        self._page.context.tracing.start(screenshots=True, snapshots=True)
        self._page.goto(self.base_url)
        self._login()

    def _login(self) -> None:
        """Oracle Fusion Redwood standard sign-in form. Narrow by design —
        one account, one flow; a different login shape belongs in a
        different adapter, not a branch inside this one."""
        page = self._page
        page.fill('input[name="username"]', self.user)
        page.fill('input[name="password"]', self.password)
        page.click('button[type="submit"]')
        page.wait_for_load_state("networkidle")

    def validate(self, context: Dict[str, Any]) -> ValidationResult:
        if self._page is None:
            return ValidationResult(ok=False, reason="prepare() was not called")
        if "SignIn" in self._page.url or "login" in self._page.url.lower():
            return ValidationResult(ok=False, reason="Login did not complete — check credentials/role")
        return ValidationResult(ok=True)

    def execute(self, steps: List[ExecutableStep]) -> List[StepResult]:
        results: List[StepResult] = []
        page = self._page
        for step in steps:
            started = time.time()
            try:
                self._run_step(page, step)
                results.append(StepResult(
                    step_no=step.step_no, status="PASSED", started_at=started, completed_at=time.time(),
                    page_url=page.url,
                ))
            except Exception as e:
                # Playwright raises its own TimeoutError alongside plain
                # AssertionError from _run_step's assert_* branches; catching
                # broad Exception here (not bare) keeps this file free of a
                # hard `from playwright._impl import Error` import while
                # automation/runner.py classifies the failure by message
                # substring afterward (timeout vs locator vs assertion).
                screenshot_path = self._capture_screenshot(step.step_no)
                results.append(StepResult(
                    step_no=step.step_no, status="FAILED", started_at=started, completed_at=time.time(),
                    error_message=str(e), screenshot_path=screenshot_path,
                    page_url=page.url if page else "",
                ))
                break
        # Automation Studio Phase 0 defect G2: steps after a failure stay visible.
        done = {r.step_no for r in results}
        now = time.time()
        for step in steps:
            if step.step_no not in done:
                results.append(StepResult(step_no=step.step_no, status="SKIPPED", started_at=now, completed_at=now,
                                          error_message="Not run: an earlier step failed"))
        return results

    def _run_step(self, page, step: ExecutableStep) -> None:
        if step.action == "navigate":
            page.goto(step.target)
        elif step.action == "click":
            page.click(step.target)
        elif step.action == "fill":
            page.fill(step.target, step.value)
        elif step.action == "select":
            page.select_option(step.target, step.value)
        elif step.action == "search":
            page.fill(step.target, step.value)
            page.keyboard.press("Enter")
        elif step.action == "wait_for":
            page.wait_for_selector(step.target)
        elif step.action == "assert_visible":
            if not page.is_visible(step.target):
                raise AssertionError(f"expected visible: {step.target}")
        elif step.action == "assert_text":
            actual = page.inner_text(step.target)
            if step.value not in actual:
                raise AssertionError(f"expected text '{step.value}' in {step.target}, got '{actual}'")
        elif step.action == "assert_value":
            actual = page.input_value(step.target)
            if actual != step.value:
                raise AssertionError(f"expected value '{step.value}' for {step.target}, got '{actual}'")
        elif step.action == "capture":
            self._capture_screenshot(step.step_no)
        # No else: executable_step.py's __post_init__ already rejects any
        # action outside the fixed vocabulary before it ever reaches here.

    def _capture_screenshot(self, step_no: int) -> str:
        path = os.path.join(self.artifact_dir, f"step_{step_no:02d}.png")
        self._page.screenshot(path=path)
        return path

    def collect_evidence(self, run_id: str) -> EvidenceBundle:
        trace_path = os.path.join(self.artifact_dir, "trace.zip")
        self._page.context.tracing.stop(path=trace_path)
        return EvidenceBundle(
            trace_path=trace_path, log_path="", page_url=self._page.url if self._page else "",
            observed_message="", data_context={},
        )

    def report_result(self, run_id: str, overall_status: str) -> None:
        pass

    def cleanup(self) -> None:
        browser, playwright = self._browser, self._pw
        self._page = None
        self._browser = None
        self._pw = None
        try:
            if browser is not None:
                browser.close()
        finally:
            if playwright is not None:
                playwright.stop()

    def discover_capabilities(self) -> CapabilityDescriptor:
        """Static — no network calls, no dependency on prepare() having run
        (per the contract's own requirement that this be callable before
        prepare()). L3 per ADR-043 ("controlled browser execution... maps
        directly to today's ENABLE_FUSION_EXECUTION + this adapter") — this
        module's own docstring already states "no self-healing" and "one
        environment, one approved service account," both reflected below."""
        return CapabilityDescriptor(
            adapter_name=ADAPTER_NAME,
            adapter_version=ADAPTER_VERSION,
            contract_version=CONTRACT_VERSION,
            supported_actions=sorted(ACTIONS),
            max_capability_level="L3",
            evidence_types=["trace", "screenshot", "page_url"],
            browser_requirements="chromium",
            supports_debug=False,
            supports_healing=False,
            operational_limits={"max_steps": 200, "timeout_seconds_per_step": 30},
        )
