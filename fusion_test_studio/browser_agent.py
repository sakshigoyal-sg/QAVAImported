"""Managed InfoBeans Recorder Agent backed by a bundled Playwright browser."""
import threading
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from .contracts import RecordingEvent, ValueBinding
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
    for (const key of ['id','name','role','type','data-testid','data-test-id','data-automation-id','aria-label']) {
      const value = el.getAttribute && el.getAttribute(key);
      if (value) out[key] = value;
    }
    return out;
  };
  const label = el => {
    if (el.labels && el.labels.length) return el.labels[0].innerText.trim();
    return el.getAttribute?.('aria-label') || el.placeholder || '';
  };
  const emit = (kind, el, value) => window.__ibCapture({
    kind, title: document.title, url: location.href,
    role: el.getAttribute?.('role') || el.tagName.toLowerCase(),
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
