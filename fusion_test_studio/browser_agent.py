"""Managed InfoBeans Recorder Agent backed by a bundled Playwright browser."""
import json
import re
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from .contracts import RecordingEvent, ValueBinding, flow_from_dict
from .locators import normalize_accessible_role
from .playback import StepResult, run_flow
from .recorder import RecorderService
from .security import (
    SecurityPolicyError,
    classify_value,
    normalize_recording_url,
    sanitize_attributes,
    validate_recording_url,
)


CAPTURE_SCRIPT = r"""
(() => {
  if (document.documentElement.dataset.ibRecorderInstalled === 'true') return;
  document.documentElement.dataset.ibRecorderInstalled = 'true';
  const attrs = el => {
    const out = {};
    for (const key of ['id','name','role','type','data-testid','data-test-id','data-automation-id','data-oj-subid','aria-label','aria-labelledby','placeholder','title','alt','href']) {
      const value = el.getAttribute && el.getAttribute(key);
      if (value) out[key] = value;
    }
    return out;
  };
  const label = el => {
    if (el.labels && el.labels.length) return el.labels[0].innerText.trim();
    return el.getAttribute?.('aria-label') || el.placeholder || '';
  };
  const semanticRole = el => {
    const explicit = el.getAttribute?.('role');
    if (explicit) return explicit;
    const tag = el.tagName.toLowerCase();
    if (tag === 'a') return 'link';
    if (tag === 'select') return 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'input') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (['button','submit','reset','image'].includes(type)) return 'button';
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'range') return 'slider';
      return 'textbox';
    }
    return tag;
  };
  const emit = (kind, el, value) => window.__ibCapture({
    kind, title: document.title, url: location.href,
    role: semanticRole(el),
    name: el.innerText?.trim().slice(0, 200) || el.getAttribute?.('aria-label') || '',
    label: label(el).slice(0, 200), attributes: attrs(el),
    field_type: el.getAttribute?.('type') || '', value
  });
  const emitNavigation = () => window.__ibCapture({
    kind: 'NAVIGATE', title: document.title, url: location.href,
    role: 'page', name: location.hostname, label: location.href,
    attributes: {}, field_type: '', value: null
  });
  for (const method of ['pushState', 'replaceState']) {
    const original = history[method];
    history[method] = function(...args) {
      const result = original.apply(this, args);
      queueMicrotask(emitNavigation);
      return result;
    };
  }
  addEventListener('popstate', emitNavigation);
  document.addEventListener('click', e => {
    const el = e.target.closest('button,a,[role="button"],[role="option"],[role="row"]');
    if (el) emit('CLICK', el, null);
  }, true);
  document.addEventListener('change', e => {
    const el = e.target;
    if (!el.matches('input,textarea,select,[role="combobox"]')) return;
    const kind = el.matches('input[type="file"]') ? 'UPLOAD_FILE' :
      el.matches('select,[role="combobox"]') ? 'SELECT_VALUE' : 'ENTER_TEXT';
    const value = el.matches('input[type="file"]') ?
      Array.from(el.files || []).map(file => file.name).join(', ') :
      el.matches('input[type="checkbox"],input[type="radio"]') ? String(el.checked) : el.value;
    emit(kind, el, value);
  }, true);
})();
"""


class ManagedRecorderAgent:
    """One local recording at a time; browser state never leaves this process."""
    def __init__(self, recorder: Optional[RecorderService] = None):
        self.recorder = recorder or RecorderService()
        self._runtime = self._browser = self._context = self._page = None
        self._pages: List[Any] = []
        self._session_id: Optional[str] = None
        self._allowed_hosts: List[str] = []
        self._policy_violations: List[Dict[str, str]] = []
        self._closing = False
        self._sequence = 0
        self._visited_hosts: List[str] = []
        self._last_completion: Dict[str, Any] = {}
        self._ephemeral_storage_state: Optional[Dict[str, Any]] = None
        self._ephemeral_storage_state_at = 0.0
        self._lock = threading.Lock()

    def start(self, session_id: str, project_ref: str, start_url: str,
              allowed_hosts: List[str], headless: bool = False) -> Dict[str, Any]:
        if self._session_id:
            raise RuntimeError("another recording is already active")
        start_url = normalize_recording_url(start_url)
        validate_recording_url(start_url, allowed_hosts)
        from playwright.sync_api import sync_playwright
        self.recorder.create(session_id, project_ref, start_url, allowed_hosts)
        self._runtime = sync_playwright().start()
        self._browser = self._runtime.chromium.launch(headless=headless)
        self._context = self._browser.new_context()
        self._session_id, self._allowed_hosts, self._sequence = session_id, allowed_hosts, 0
        self._policy_violations, self._visited_hosts, self._closing = [], [], False
        self._context.expose_binding("__ibCapture", lambda source, payload: self._capture(payload, source.get("page")))
        self._context.add_init_script(CAPTURE_SCRIPT)
        self._context.route("**/*", self._route_request)
        self._context.on("page", self._attach_page)
        self._page = self._context.new_page()
        self._attach_page(self._page)
        self._page.goto(start_url)
        self._page.evaluate(CAPTURE_SCRIPT)
        return self.status()

    def _attach_page(self, page) -> None:
        if page in self._pages:
            return
        self._pages.append(page)
        page.on("framenavigated", lambda frame: self._capture_navigation(frame) if frame == page.main_frame else None)

    def _guard_url(self, url: str) -> None:
        if self._closing or not url or url == "about:blank" or url.startswith("chrome-error://"):
            return
        validate_recording_url(url, self._allowed_hosts)

    def _route_request(self, route) -> None:
        request = route.request
        if self._closing or not request.is_navigation_request() or request.frame != request.frame.page.main_frame:
            route.continue_()
            return
        try:
            self._guard_url(request.url)
        except SecurityPolicyError as exc:
            parsed = urlparse(request.url)
            self._policy_violations.append({
                "type": "UNAUTHORIZED_MAIN_FRAME_NAVIGATION",
                "host": parsed.hostname or "unknown",
                "message": str(exc),
            })
            route.abort("blockedbyclient")
            return
        route.continue_()

    def _capture_navigation(self, frame) -> None:
        if self._closing:
            return
        try:
            self._guard_url(frame.url)
        except SecurityPolicyError:
            return
        host = urlparse(frame.url).hostname
        if host and host.casefold() not in self._visited_hosts:
            self._visited_hosts.append(host.casefold())
        self._capture({
            "kind": "NAVIGATE", "title": frame.page.title(), "url": frame.url,
            "role": "page", "name": host or "page", "label": frame.url,
            "attributes": {}, "field_type": "", "value": None,
        }, frame.page)

    @property
    def policy_violations(self) -> List[Dict[str, str]]:
        return list(self._policy_violations)

    def _capture(self, payload: Dict[str, Any], page=None) -> None:
        with self._lock:
            self._sequence += 1
            field_name = payload.get("label") or payload.get("name") or payload.get("field_type") or "field"
            classified = classify_value(field_name, payload.get("value"))
            binding = ValueBinding(**classified) if payload.get("value") is not None else ValueBinding()
            event = RecordingEvent(
                event_id=f"{self._session_id}-{self._sequence}", session_id=self._session_id or "",
                sequence=self._sequence, event_type=payload.get("kind", "CLICK"),
                page_title=str(payload.get("title", ""))[:300], url_pattern=self._safe_url(payload.get("url", "")),
                ui_profile="AUTO", element_role=str(payload.get("role", ""))[:100],
                element_name=str(payload.get("name", ""))[:200], element_label=str(payload.get("label", ""))[:200],
                attributes=sanitize_attributes(payload.get("attributes") or {}), value_binding=binding,
            )
            self.recorder.capture(self._session_id or "", event)

    def status(self) -> Dict[str, Any]:
        active = bool(self._session_id)
        events = self.recorder.sessions[self._session_id].events if active and self._session_id in self.recorder.sessions else []
        return {
            "session_id": self._session_id,
            "status": "RECORDING" if active else "IDLE",
            "browser": "chromium", "event_count": len(events),
            "open_pages": len([page for page in self._pages if not page.is_closed()]) if active else 0,
            "visited_hosts": list(self._visited_hosts),
            "policy_violations": self.policy_violations,
            "approved_hosts": list(self._allowed_hosts) if active else [],
        }

    def _safe_url(self, url: str) -> str:
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.hostname}{parsed.path}" if parsed.hostname else ""

    def finish(self, session_id: str, name: str, pillar: str, module: str, process: str, tags: Optional[List[str]] = None):
        if not self._session_id or session_id != self._session_id:
            raise RuntimeError("no active recording")
        for page in self._pages:
            if not page.is_closed():
                try:
                    page.evaluate("document.activeElement && document.activeElement.blur()")
                except Exception:
                    pass
        self._ephemeral_storage_state = self._context.storage_state()
        self._ephemeral_storage_state_at = time.monotonic()
        self._closing = True
        flow = self.recorder.finish(self._session_id, name, pillar, module, process, tags)
        self._last_completion = {
            "event_count": len(self.recorder.sessions[self._session_id].events),
            "step_count": len(flow.steps), "visited_hosts": list(self._visited_hosts),
            "policy_violations": self.policy_violations,
            "test_data": [
                {"step_id": step.step_id, "object_key": step.object_key,
                 "classification": step.value_binding.classification,
                 "reference": step.value_binding.reference, "value": step.value_binding.value}
                for step in flow.steps if step.value_binding.classification != "NONE"
            ],
        }
        self.close()
        return flow

    def last_completion(self) -> Dict[str, Any]:
        return dict(self._last_completion)

    def playback(self, flow_payload: Dict[str, Any], allowed_hosts: List[str], headless: bool = True) -> Dict[str, Any]:
        if self._session_id:
            raise RuntimeError("finish the active recording before execution")
        flow = flow_from_dict(flow_payload)
        storage_state = self._ephemeral_storage_state if time.monotonic() - self._ephemeral_storage_state_at <= 900 else None
        if storage_state is None:
            self._ephemeral_storage_state = None
        driver = _ManagedBrowserPlaybackDriver(allowed_hosts, headless, storage_state)
        try:
            result = run_flow(flow, driver)
            result["mode"] = "MANAGED_BROWSER"
            result["visited_hosts"] = driver.visited_hosts
            return result
        finally:
            driver.close()

    def close(self) -> None:
        self._closing = True
        try:
            if self._context: self._context.close()
            if self._browser: self._browser.close()
            if self._runtime: self._runtime.stop()
        finally:
            self._runtime = self._browser = self._context = self._page = None
            self._pages = []
            self._session_id = None
            self._allowed_hosts = []


class _ManagedBrowserPlaybackDriver:
    def __init__(self, allowed_hosts: List[str], headless: bool, storage_state: Optional[Dict[str, Any]] = None):
        from playwright.sync_api import sync_playwright
        self.allowed_hosts = allowed_hosts
        self.runtime = sync_playwright().start()
        self.browser = self.runtime.chromium.launch(headless=headless)
        self.context = self.browser.new_context(storage_state=storage_state)
        self.policy_violations: List[str] = []
        self.context.route("**/*", self._route_request)
        self.page = self.context.new_page()
        self.visited_hosts: List[str] = []

    def _route_request(self, route):
        request = route.request
        if not request.is_navigation_request() or request.frame != request.frame.page.main_frame:
            route.continue_();return
        try:validate_recording_url(request.url, self.allowed_hosts)
        except SecurityPolicyError:
            self.policy_violations.append(urlparse(request.url).hostname or "unknown")
            route.abort("blockedbyclient");return
        route.continue_()

    def _locator(self, candidate):
        if candidate.strategy == "test_id": return self.page.get_by_test_id(candidate.value)
        if candidate.strategy == "label": return self.page.get_by_label(candidate.value)
        if candidate.strategy == "role":
            role, name = candidate.value.split(":", 1)
            role = normalize_accessible_role(role)
            return self.page.get_by_role(role, name=name, exact=True)
        if candidate.strategy == "attribute":
            key, value = candidate.value.split("=", 1)
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}", key):
                raise RuntimeError("recorded attribute name is unsafe")
            return self.page.locator(f"[{key}={json.dumps(value)}]")
        if candidate.strategy == "text": return self.page.get_by_text(candidate.value)
        if candidate.strategy in {"css", "xpath"}: return self.page.locator(candidate.value)
        raise RuntimeError("recorded locator strategy is not executable")

    def _resolve_recorded_locator(self, candidates, timeout_seconds=30):
        """Wait for one actionable match without silently choosing ``first()``.

        Responsive applications commonly keep duplicate desktop/mobile elements in
        the DOM and reveal one after a menu animation.  Resolution therefore polls
        the complete locator bundle for a bounded period when every match is still
        hidden.  Multiple visible matches remain an ambiguity and are never chosen
        arbitrarily.
        """
        deadline = time.monotonic() + max(0.1, float(timeout_seconds))
        failures = []
        while True:
            failures = []
            waiting_for_visibility = False
            for candidate_index, candidate in enumerate(candidates):
                try:
                    locator = self._locator(candidate)
                    count = locator.count()
                    if count == 1:
                        return locator, candidate, candidate_index, count
                    visible = [locator.nth(match_index) for match_index in range(count) if locator.nth(match_index).is_visible()]
                    if len(visible) == 1:
                        return visible[0], candidate, candidate_index, count
                    waiting_for_visibility = waiting_for_visibility or count == 0 or (count > 1 and not visible)
                    failures.append(f"{candidate.strategy}:{candidate.value} matched {count} element(s), {len(visible)} visible")
                except Exception as exc:
                    failures.append(f"{candidate.strategy}:{candidate.value} could not resolve ({type(exc).__name__})")
            if not waiting_for_visibility or time.monotonic() >= deadline:
                detail = "; ".join(failures[:5])
                raise RuntimeError(f"no unique recorded locator was available; {detail}")
            self.page.wait_for_timeout(100)

    def execute(self, step) -> StepResult:
        try:
            violations_before = len(self.policy_violations)
            if step.action == "NAVIGATE":
                url = (step.expected or {}).get("url", "")
                validate_recording_url(url, self.allowed_hosts)
                self.page.goto(url)
                host = urlparse(url).hostname or ""
                if host and host not in self.visited_hosts:self.visited_hosts.append(host)
                return StepResult(step.step_id, "PASSED", "navigation", f"Opened {host}")
            locator, candidate_used, candidate_index, original_count = self._resolve_recorded_locator(
                step.locator_candidates, step.timeout_seconds
            )
            binding = step.value_binding.value or ""
            if step.action == "ENTER_TEXT": locator.fill(binding)
            elif step.action == "SELECT_VALUE": locator.select_option(binding)
            elif step.action in {"CLICK", "SELECT_ROW"}: locator.click()
            elif step.action == "ASSERT_VISIBLE": locator.wait_for(state="visible")
            elif step.action == "ASSERT_VALUE":
                if locator.get_attribute("value") != binding:raise AssertionError("recorded value did not match")
            else:raise RuntimeError(f"{step.action} requires a specialized playback adapter")
            if len(self.policy_violations) > violations_before:
                raise SecurityPolicyError(f"navigation to {self.policy_violations[-1]} was blocked")
            recovered = candidate_index > 0 or original_count > 1
            message = "Completed with governed locator recovery; review suggested" if recovered else "Completed"
            return StepResult(step.step_id, "PASSED", f"{candidate_used.strategy}:{candidate_used.value}", message)
        except Exception as exc:
            return StepResult(step.step_id, "FAILED", "", f"{type(exc).__name__}: {str(exc)[:300]}")

    def close(self):
        try:self.context.close();self.browser.close()
        finally:self.runtime.stop()
