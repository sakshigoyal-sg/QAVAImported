"""Managed InfoBeans Recorder Agent backed by a bundled Playwright browser."""

import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from .contracts import RecordingEvent, ROW_CONTEXT_ATTRIBUTE_KEYS, SENSITIVE_ACTIONS, ValueBinding, flow_from_dict
from .locators import normalize_accessible_role
from .logging_config import log
from .playback import StepResult, run_flow
from .recorder import RecorderService
from .security import (
    SecurityPolicyError,
    classify_value,
    normalize_recording_url,
    sanitize_attributes,
    validate_recording_url,
)

# Same env-override convention as api.py's FUSION_STUDIO_DB: default to a
# tempdir subfolder, overridable for deployments that want evidence on a
# durable/shared volume. Screenshots are diagnostic-only evidence, never
# consulted by locator resolution or scoring.
EVIDENCE_ROOT = os.environ.get(
    "FUSION_STUDIO_EVIDENCE_DIR", os.path.join(tempfile.gettempdir(), "fusion-test-studio-evidence")
)


def prune_evidence(retention_days: Optional[int] = None) -> Dict[str, Any]:
    """Deletes per-run evidence directories under EVIDENCE_ROOT whose newest
    screenshot is older than the retention window. Evidence otherwise grows
    forever -- there is no cron for this standalone module (none is invented
    here either), so this is the operator-triggered lever until one exists;
    see the admin-only POST /api/admin/evidence/prune route. Best-effort per
    directory: a permission error or a directory deleted concurrently is
    reported in "errors", never raised, so one bad directory can't abort the
    whole prune."""
    if retention_days is None:
        retention_days = int(os.environ.get("FUSION_STUDIO_EVIDENCE_RETENTION_DAYS", "30"))
    cutoff = time.time() - retention_days * 86400
    deleted: List[str] = []
    kept: List[str] = []
    errors: List[Dict[str, str]] = []
    if os.path.isdir(EVIDENCE_ROOT):
        for name in os.listdir(EVIDENCE_ROOT):
            path = os.path.join(EVIDENCE_ROOT, name)
            if not os.path.isdir(path):
                continue
            try:
                newest = max((entry.stat().st_mtime for entry in os.scandir(path)), default=os.path.getmtime(path))
            except OSError as exc:
                errors.append({"dir": name, "error": str(exc)})
                continue
            if newest < cutoff:
                try:
                    shutil.rmtree(path)
                    deleted.append(name)
                except OSError as exc:
                    errors.append({"dir": name, "error": str(exc)})
            else:
                kept.append(name)
    log.info("evidence_pruned", deleted=len(deleted), kept=len(kept), errors=len(errors), retention_days=retention_days)
    return {"deleted": deleted, "kept": kept, "errors": errors, "retention_days": retention_days}


# Playback-side bound on nested-iframe depth. Capture (content.js/CAPTURE_SCRIPT) and
# contracts.py's FRAME_PATH_RE are already unbounded -- this is the only place depth is
# capped, and the cap is a chosen constant, not a structural Playwright limit (FrameLocator
# chains arbitrarily deep). No known real Oracle Fusion page nests iframes anywhere close to
# this deep; a generous-but-still-bounded cap keeps the fail-closed philosophy (a
# pathological/malformed frame_path still fails clearly) rather than resolving unbounded depth.
MAX_FRAME_DEPTH = 5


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
  const framePath = (() => {
    if (window === window.top) return '';
    const indices = [];
    let w = window;
    try {
      while (w !== window.top) {
        const parent = w.parent;
        const idx = Array.prototype.indexOf.call(parent.frames, w);
        indices.unshift(idx);
        w = parent;
      }
    } catch (_error) { return ''; }
    return indices.join('/');
  })();
  const ancestorContext = el => {
    const out = [];
    let node = el.parentElement, hops = 0;
    while (node && out.length < 3 && hops < 8) {
      hops++;
      const heading = node.querySelector?.(':scope > h1, :scope > h2, :scope > h3');
      const isLandmark = node.getAttribute?.('role') === 'region' || node.getAttribute?.('role') === 'navigation' || node.tagName === 'NAV';
      const labelledBy = isLandmark && node.getAttribute('aria-labelledby');
      const landmarkText = isLandmark ? (node.getAttribute('aria-label') || (labelledBy && document.getElementById(labelledBy)?.innerText) || '') : '';
      const text = (heading?.innerText || landmarkText || '').trim().slice(0, 120);
      if (text) out.push(text);
      node = node.parentElement;
    }
    return out;
  };
  const boundingBox = el => {
    const r = el.getBoundingClientRect?.();
    if (!r) return null;
    return { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height),
             viewport_width: window.innerWidth, viewport_height: window.innerHeight };
  };
  // Same rule as the browser extension's content.js: fails closed (null) unless
  // the row ancestor carries one of the known stable attributes -- a
  // text-derived row key is never used. cell_index counts only direct element
  // children of the row, matching playback's ":scope > *" rule exactly.
  const ROW_CONTEXT_ATTRIBUTE_KEYS = ['data-oj-subid', 'data-testid', 'data-test-id', 'data-automation-id', 'id'];
  const rowContext = el => {
    const row = el.closest?.('tr, [role="row"], [data-oj-subid]');
    if (!row) return null;
    let attribute = null, value = null;
    for (const key of ROW_CONTEXT_ATTRIBUTE_KEYS) {
      const candidate = row.getAttribute(key);
      if (candidate) { attribute = key; value = candidate; break; }
    }
    if (!attribute) return null;
    let cell = el;
    while (cell && cell.parentElement !== row) cell = cell.parentElement;
    if (!cell) return null;
    const cellIndex = Array.prototype.indexOf.call(row.children, cell);
    if (cellIndex < 0) return null;
    return { attribute, value: value.slice(0, 300), cell_index: cellIndex };
  };
  const emit = (kind, el, value) => window.__ibCapture({
    kind, title: document.title, url: location.href,
    role: semanticRole(el),
    name: el.innerText?.trim().slice(0, 200) || el.getAttribute?.('aria-label') || '',
    label: label(el).slice(0, 200), attributes: attrs(el),
    field_type: el.getAttribute?.('type') || '', value,
    frame_path: framePath, ancestor_context: ancestorContext(el), bounding_box: boundingBox(el),
    row_context: rowContext(el)
  });
  const emitNavigation = () => window.__ibCapture({
    kind: 'NAVIGATE', title: document.title, url: location.href,
    role: 'page', name: location.hostname, label: location.href,
    attributes: {}, field_type: '', value: null, frame_path: framePath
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
  // event.composedPath()[0] gives the true innermost originating element even
  // when it lives inside an open shadow root (a document-level listener would
  // otherwise see event.target retargeted to the shadow host). Closed shadow
  // roots remain a documented platform limitation beyond the click target.
  const innermostTarget = e => { const path = e.composedPath?.(); const first = path && path[0]; return (first instanceof Element) ? first : e.target; };
  document.addEventListener('click', e => {
    const target = innermostTarget(e);
    const el = target.closest?.('button,a,[role="button"],[role="option"],[role="row"]');
    if (el) emit('CLICK', el, null);
  }, true);
  document.addEventListener('change', e => {
    const el = innermostTarget(e);
    if (!el.matches?.('input,textarea,select,[role="combobox"]')) return;
    const kind = el.matches('input[type="file"]') ? 'UPLOAD_FILE' :
      el.matches('select,[role="combobox"]') ? 'SELECT_VALUE' : 'ENTER_TEXT';
    const value = el.matches('input[type="file"]') ?
      Array.from(el.files || []).map(file => file.name).join(', ') :
      el.matches('input[type="checkbox"],input[type="radio"]') ? String(el.checked) :
      el.type === 'password' ? null : el.value;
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

    def start(
        self, session_id: str, project_ref: str, start_url: str, allowed_hosts: List[str], headless: bool = False
    ) -> Dict[str, Any]:
        if self._session_id:
            raise RuntimeError("another recording is already active")
        start_url = normalize_recording_url(start_url)
        validate_recording_url(start_url, allowed_hosts)
        from playwright.sync_api import sync_playwright

        try:
            self.recorder.create(session_id, project_ref, start_url, allowed_hosts)
            self._runtime = sync_playwright().start()
            self._browser = self._runtime.chromium.launch(headless=headless)
            self._context = self._browser.new_context()
            self._session_id, self._allowed_hosts, self._sequence = session_id, allowed_hosts, 0
            self._policy_violations, self._visited_hosts, self._closing = [], [], False
            self._context.expose_binding(
                "__ibCapture", lambda source, payload: self._capture(payload, source.get("page"))
            )
            self._context.add_init_script(CAPTURE_SCRIPT)
            self._context.route("**/*", self._route_request)
            self._context.on("page", self._attach_page)
            self._page = self._context.new_page()
            self._attach_page(self._page)
            self._page.goto(start_url)
            self._page.evaluate(CAPTURE_SCRIPT)
        except BaseException:
            # A partial setup failure must never leave self._session_id set --
            # the guard above would then permanently refuse all future
            # recordings for the life of the process. close() already does
            # the exact best-effort teardown + full state reset this needs.
            log.exception("recording_start_failed", session_id=session_id, project=project_ref)
            self.close()
            raise
        log.info("recording_started", session_id=session_id, project=project_ref, url=self._safe_url(start_url))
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
            self._policy_violations.append(
                {
                    "type": "UNAUTHORIZED_MAIN_FRAME_NAVIGATION",
                    "host": parsed.hostname or "unknown",
                    "message": str(exc),
                }
            )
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
        self._capture(
            {
                "kind": "NAVIGATE",
                "title": frame.page.title(),
                "url": frame.url,
                "role": "page",
                "name": host or "page",
                "label": frame.url,
                "attributes": {},
                "field_type": "",
                "value": None,
            },
            frame.page,
        )

    @property
    def policy_violations(self) -> List[Dict[str, str]]:
        return list(self._policy_violations)

    def _capture(self, payload: Dict[str, Any], page=None) -> None:
        with self._lock:
            self._sequence += 1
            field_name = payload.get("label") or payload.get("name") or payload.get("field_type") or "field"
            value = payload.get("value")
            is_password_field = payload.get("field_type") == "password"
            classified = classify_value(field_name, value)
            # A password-type field's value is already nulled at the source
            # (CAPTURE_SCRIPT's change listener) -- classify it anyway so the
            # SENSITIVE_REDACTED signal survives for audit/review even though
            # no value was ever sent. Every other value-less event (a CLICK,
            # a NAVIGATE) is intentionally left ValueBinding() -- classifying
            # those would falsely tag e.g. a "Delete Password" button click.
            binding = ValueBinding(**classified) if (value is not None or is_password_field) else ValueBinding()
            frame_path = str(payload.get("frame_path", ""))[:200]
            if frame_path and not re.fullmatch(r"[0-9]+(?:/[0-9]+)*", frame_path):
                frame_path = ""
            raw_ancestors = payload.get("ancestor_context") or []
            ancestor_context = (
                [str(item)[:200] for item in raw_ancestors][:3] if isinstance(raw_ancestors, list) else []
            )
            raw_box = payload.get("bounding_box")
            bounding_box = None
            if isinstance(raw_box, dict):
                try:
                    bounding_box = {
                        key: float(raw_box[key])
                        for key in ("x", "y", "width", "height", "viewport_width", "viewport_height")
                        if key in raw_box
                        and isinstance(raw_box[key], (int, float))
                        and not isinstance(raw_box[key], bool)
                    } or None
                except (TypeError, ValueError):
                    bounding_box = None
            raw_row = payload.get("row_context")
            row_context = None
            if isinstance(raw_row, dict):
                attribute, value, cell_index = raw_row.get("attribute"), raw_row.get("value"), raw_row.get("cell_index")
                if (
                    attribute in ROW_CONTEXT_ATTRIBUTE_KEYS
                    and isinstance(value, str)
                    and value
                    and isinstance(cell_index, int)
                    and not isinstance(cell_index, bool)
                    and 0 <= cell_index < 200
                ):
                    row_context = {"attribute": attribute, "value": value[:300], "cell_index": cell_index}
            event = RecordingEvent(
                event_id=f"{self._session_id}-{self._sequence}",
                session_id=self._session_id or "",
                sequence=self._sequence,
                event_type=payload.get("kind", "CLICK"),
                page_title=str(payload.get("title", ""))[:300],
                url_pattern=self._safe_url(payload.get("url", "")),
                ui_profile="AUTO",
                element_role=str(payload.get("role", ""))[:100],
                element_name=str(payload.get("name", ""))[:200],
                element_label=str(payload.get("label", ""))[:200],
                attributes=sanitize_attributes(payload.get("attributes") or {}),
                value_binding=binding,
                frame_path=frame_path,
                ancestor_context=ancestor_context,
                bounding_box=bounding_box,
                row_context=row_context,
            )
            self.recorder.capture(self._session_id or "", event)

    def status(self) -> Dict[str, Any]:
        active = bool(self._session_id)
        events = (
            self.recorder.sessions[self._session_id].events
            if active and self._session_id in self.recorder.sessions
            else []
        )
        return {
            "session_id": self._session_id,
            "status": "RECORDING" if active else "IDLE",
            "browser": "chromium",
            "event_count": len(events),
            "open_pages": len([page for page in self._pages if not page.is_closed()]) if active else 0,
            "visited_hosts": list(self._visited_hosts),
            "policy_violations": self.policy_violations,
            "approved_hosts": list(self._allowed_hosts) if active else [],
        }

    def _safe_url(self, url: str) -> str:
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.hostname}{parsed.path}" if parsed.hostname else ""

    def finish(
        self, session_id: str, name: str, pillar: str, module: str, process: str, tags: Optional[List[str]] = None
    ):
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
            "step_count": len(flow.steps),
            "visited_hosts": list(self._visited_hosts),
            "policy_violations": self.policy_violations,
            "test_data": [
                {
                    "step_id": step.step_id,
                    "object_key": step.object_key,
                    "classification": step.value_binding.classification,
                    "reference": step.value_binding.reference,
                    "value": step.value_binding.value,
                }
                for step in flow.steps
                if step.value_binding.classification != "NONE"
            ],
        }
        self.close()
        log.info("recording_finished", session_id=session_id, step_count=len(flow.steps))
        return flow

    def last_completion(self) -> Dict[str, Any]:
        return dict(self._last_completion)

    def playback(
        self,
        flow_payload: Dict[str, Any],
        allowed_hosts: List[str],
        headless: bool = True,
        enable_healing: bool = False,
        production_environment: bool = False,
        approved_for_sensitive_actions: bool = False,
        data_table: Optional[List[Dict[str, str]]] = None,
        browser_type: str = "chromium",
    ) -> Dict[str, Any]:
        if self._session_id:
            raise RuntimeError("finish the active recording before execution")
        flow = flow_from_dict(flow_payload)
        storage_state = (
            self._ephemeral_storage_state if time.monotonic() - self._ephemeral_storage_state_at <= 900 else None
        )
        if storage_state is None:
            self._ephemeral_storage_state = None
        driver = _ManagedBrowserPlaybackDriver(
            allowed_hosts,
            headless,
            storage_state,
            enable_healing=enable_healing,
            production_environment=production_environment,
            browser_type=browser_type,
        )
        log.info("playback_started", flow_id=flow.flow_id, browser=browser_type, step_count=len(flow.steps))
        try:
            result = run_flow(
                flow, driver, approved_for_sensitive_actions=approved_for_sensitive_actions, data_table=data_table
            )
            result["mode"] = "MANAGED_BROWSER"
            result["browser"] = browser_type
            result["visited_hosts"] = driver.visited_hosts
            result["healing_events"] = [self._serialize_healing_proposal(p) for p in result.get("healing_events", [])]
            log.info("playback_finished", flow_id=flow.flow_id, browser=browser_type, status=result.get("status"))
            return result
        except BaseException:
            log.exception("playback_failed", flow_id=flow.flow_id, browser=browser_type)
            raise
        finally:
            driver.close()

    @staticmethod
    def _serialize_healing_proposal(proposal) -> Dict[str, Any]:
        from dataclasses import asdict

        return asdict(proposal)

    def close(self) -> None:
        self._closing = True
        try:
            if self._context:
                self._context.close()
            if self._browser:
                self._browser.close()
            if self._runtime:
                self._runtime.stop()
        finally:
            self._runtime = self._browser = self._context = self._page = None
            self._pages = []
            self._session_id = None
            self._allowed_hosts = []


SUPPORTED_BROWSER_TYPES = {"chromium", "firefox", "webkit"}


class _ManagedBrowserPlaybackDriver:
    def __init__(
        self,
        allowed_hosts: List[str],
        headless: bool,
        storage_state: Optional[Dict[str, Any]] = None,
        enable_healing: bool = False,
        production_environment: bool = False,
        browser_type: str = "chromium",
    ):
        # Playback/execution only -- recording (ManagedRecorderAgent above, and
        # the separate browser-extension path) stays Chromium-only: recording
        # is about building good locators against one reference browser, not
        # about exercising cross-browser compatibility. Nothing in this driver
        # relies on a Chromium-only API -- launch/new_context/route/Locator/
        # FrameLocator are identical across chromium/firefox/webkit in
        # Playwright's sync API.
        if browser_type not in SUPPORTED_BROWSER_TYPES:
            raise ValueError(
                f"unsupported browser_type {browser_type!r}; must be one of {sorted(SUPPORTED_BROWSER_TYPES)}"
            )
        from playwright.sync_api import sync_playwright

        self.allowed_hosts = allowed_hosts
        self.runtime = sync_playwright().start()
        self.browser = getattr(self.runtime, browser_type).launch(headless=headless)
        self.context = self.browser.new_context(storage_state=storage_state)
        self.policy_violations: List[str] = []
        self.context.route("**/*", self._route_request)
        self.page = self.context.new_page()
        self.visited_hosts: List[str] = []
        self.enable_healing = enable_healing
        self.production_environment = production_environment
        self.healing_events: List[Any] = []  # HealingProposal objects, one per rediscovery attempt (any disposition)
        # One evidence subfolder per driver instance (== one case's playback
        # session): a UUID here rather than the eventual manager-assigned
        # run_id, since that id isn't known until after this driver returns
        # (see manager.py's run()/run_case(), which mint it from the result).
        self._evidence_key = uuid.uuid4().hex[:12]

    def _route_request(self, route):
        request = route.request
        if not request.is_navigation_request() or request.frame != request.frame.page.main_frame:
            route.continue_()
            return
        try:
            validate_recording_url(request.url, self.allowed_hosts)
        except SecurityPolicyError:
            self.policy_violations.append(urlparse(request.url).hostname or "unknown")
            route.abort("blockedbyclient")
            return
        route.continue_()

    def _frame_scope(self, frame_path: str):
        """Resolve a recorded frame_path ("" = main frame, "0/2" = frame 2 nested
        inside frame 0) to a Page/FrameLocator scope. Playwright's Page and
        FrameLocator expose the same get_by_*/locator surface, so callers can
        treat the return value uniformly. Depth beyond MAX_FRAME_DEPTH is refused
        outright -- never silently guessed -- since arbitrarily-nested-iframe
        playback needs its own review, not a best-effort chain.
        """
        if not frame_path:
            return self.page
        segments = frame_path.split("/")
        if len(segments) > MAX_FRAME_DEPTH:
            raise RuntimeError(
                f"nested frame depth {len(segments)} beyond {MAX_FRAME_DEPTH} is not supported for playback; step requires manual review"
            )
        scope = self.page
        for segment in segments:
            if not segment.isdigit():
                raise RuntimeError("recorded frame path is invalid")
            scope = scope.frame_locator("iframe").nth(int(segment))
        return scope

    def _frame_object(self, frame_path: str):
        """Resolve frame_path to an actual Playwright Frame (as opposed to
        _frame_scope's Page/FrameLocator) -- needed for .evaluate(), which
        FrameLocator does not expose. Returns None (never raises) on anything
        unresolvable, since this is only ever used by best-effort healing
        rediscovery, not the primary resolution path.
        """
        if not frame_path:
            return self.page.main_frame
        segments = frame_path.split("/")
        if len(segments) > MAX_FRAME_DEPTH:
            return None
        frame = self.page.main_frame
        for segment in segments:
            if not segment.isdigit():
                return None
            children = frame.child_frames
            index = int(segment)
            if index >= len(children):
                return None
            frame = children[index]
        return frame

    def _locator(self, candidate, scope=None):
        scope = self.page if scope is None else scope
        if candidate.strategy == "test_id":
            return scope.get_by_test_id(candidate.value)
        if candidate.strategy == "label":
            return scope.get_by_label(candidate.value)
        if candidate.strategy == "role":
            role, name = candidate.value.split(":", 1)
            role = normalize_accessible_role(role)
            return scope.get_by_role(role, name=name, exact=True)
        if candidate.strategy == "attribute":
            key, value = candidate.value.split("=", 1)
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}", key):
                raise RuntimeError("recorded attribute name is unsafe")
            return scope.locator(f"[{key}={json.dumps(value)}]")
        if candidate.strategy == "text":
            return scope.get_by_text(candidate.value)
        if candidate.strategy == "row_cell":
            key, rest = candidate.value.split("=", 1)
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}", key):
                raise RuntimeError("recorded row attribute name is unsafe")
            row_value, _, index_str = rest.rpartition("::")
            if not index_str.isdigit():
                raise RuntimeError("recorded row cell index is invalid")
            # ":scope > *" (direct element children only) is the SAME rule
            # the capture side uses to compute cell_index -- one canonical
            # counting scheme, never two, so the index always means the same
            # thing on both ends. See contracts.py's ROW_CONTEXT_ATTRIBUTE_KEYS.
            row = scope.locator(f"[{key}={json.dumps(row_value)}]")
            return row.locator(":scope > *").nth(int(index_str))
        if candidate.strategy in {"css", "xpath"}:
            return scope.locator(candidate.value)
        raise RuntimeError("recorded locator strategy is not executable")

    def _resolve_recorded_locator(self, candidates, timeout_seconds=30, frame_path=""):
        """Wait for one actionable match without silently choosing ``first()``.

        Responsive applications commonly keep duplicate desktop/mobile elements in
        the DOM and reveal one after a menu animation.  Resolution therefore polls
        the complete locator bundle for a bounded period when every match is still
        hidden.  Multiple visible matches remain an ambiguity and are never chosen
        arbitrarily.
        """
        scope = self._frame_scope(frame_path)
        deadline = time.monotonic() + max(0.1, float(timeout_seconds))
        failures = []
        while True:
            failures = []
            waiting_for_visibility = False
            for candidate_index, candidate in enumerate(candidates):
                try:
                    locator = self._locator(candidate, scope)
                    count = locator.count()
                    if count == 1:
                        return locator, candidate, candidate_index, count
                    visible = [
                        locator.nth(match_index)
                        for match_index in range(count)
                        if locator.nth(match_index).is_visible()
                    ]
                    if len(visible) == 1:
                        return visible[0], candidate, candidate_index, count
                    waiting_for_visibility = waiting_for_visibility or count == 0 or (count > 1 and not visible)
                    failures.append(
                        f"{candidate.strategy}:{candidate.value} matched {count} element(s), {len(visible)} visible"
                    )
                except Exception as exc:
                    failures.append(f"{candidate.strategy}:{candidate.value} could not resolve ({type(exc).__name__})")
            if not waiting_for_visibility or time.monotonic() >= deadline:
                detail = "; ".join(failures[:5])
                raise RuntimeError(f"no unique recorded locator was available; {detail}")
            self.page.wait_for_timeout(100)

    def _perform_action(self, step, locator, binding) -> None:
        """Dispatch the step's single action against an already-resolved locator.

        Raises on any actionability failure (e.g. Playwright refusing a click
        because a transient overlay currently intercepts the hit-test point);
        the caller is responsible for deciding whether to retry.
        """
        if step.action == "ENTER_TEXT":
            locator.fill(binding, timeout=5000)
        elif step.action == "SELECT_VALUE":
            locator.select_option(binding, timeout=5000)
        # SUBMIT/APPROVE/REJECT/DELETE/CANCEL are governed business actions
        # (readiness_errors() already fail-closed-gates them behind explicit
        # approved_for_sensitive_actions), but mechanically they are still a
        # single click on the recorded control -- no separate adapter needed.
        elif step.action in {"CLICK", "SELECT_ROW"} | SENSITIVE_ACTIONS:
            locator.click(timeout=5000)
        elif step.action == "ASSERT_VISIBLE":
            locator.wait_for(state="visible", timeout=5000)
        elif step.action == "ASSERT_VALUE":
            if locator.get_attribute("value") != binding:
                raise AssertionError("recorded value did not match")
        else:
            raise RuntimeError(f"{step.action} requires a specialized playback adapter")

    def _resolve_and_act(self, step):
        """Resolve the step's locator and perform its action, re-resolving and
        retrying within the step's bounded timeout when the action itself fails
        for a transient actionability reason (e.g. a menu-close backdrop/scrim
        still covering the target, or a reflow shifting it mid-animation).

        This never changes candidate SELECTION — the "never pick .first()" and
        exactly-one-visible-match guarantees inside _resolve_recorded_locator
        are untouched. It only widens the window in which the *action itself*
        (click/fill/etc.) is allowed to succeed once a unique/visible target has
        already been correctly identified, which is a distinct failure mode from
        locator ambiguity (confirmed via live testing against a real responsive
        site: a genuinely unique, visible link whose click still times out
        because a transitional backdrop element intercepts the hit-test point).
        """
        binding = step.value_binding.value or ""
        deadline = time.monotonic() + max(0.1, float(step.timeout_seconds))
        locator = candidate_used = candidate_index = original_count = None
        last_exc: Optional[Exception] = None
        while True:
            remaining = max(0.1, deadline - time.monotonic())
            locator, candidate_used, candidate_index, original_count = self._resolve_recorded_locator(
                step.locator_candidates, remaining, step.frame_path
            )
            try:
                self._perform_action(step, locator, binding)
                return locator, candidate_used, candidate_index, original_count
            except Exception as exc:
                last_exc = exc
                if time.monotonic() >= deadline:
                    raise
                self.page.wait_for_timeout(150)

    def _resolve_and_drag(self, step):
        """Resolve both ends of a DRAG_AND_DROP step within ONE shared
        deadline (step.timeout_seconds total, not doubled), then perform the
        drag via Playwright's native drag_to() -- no manual pointer-event
        simulation, matching how the extension only captures native HTML5
        drag-and-drop. Fails closed naming which side failed; drag_to() is
        never called unless BOTH locators resolved -- no partial drag.

        Healing covers BOTH sides (unlike MULTI_SELECT, which has none): a
        source-resolution failure attempts source-side healing while the
        target is resolved normally; a target-resolution failure attempts
        target-side healing while the source is resolved normally. Either
        attempt only continues this run on a RUNTIME_RECOVERY disposition --
        otherwise the original failure propagates unchanged. Returns a 4th
        value (healed: bool) so execute() can pick the right result message,
        mirroring how the default single-locator path already reports a
        healing recovery differently from a governed candidate recovery.
        """
        deadline = time.monotonic() + max(0.1, float(step.timeout_seconds))
        try:
            remaining = max(0.1, deadline - time.monotonic())
            source, source_candidate, source_index, source_count = self._resolve_recorded_locator(
                step.locator_candidates, remaining, step.frame_path
            )
        except Exception as exc:
            proposal = self._attempt_healing(step, f"drag source could not be resolved: {exc}"[:300], side="source")
            if not proposal or proposal.disposition != "RUNTIME_RECOVERY":
                raise RuntimeError(f"drag source could not be resolved: {exc}") from exc
            scope = self._frame_scope(step.frame_path)
            source = self._locator(proposal.candidate, scope)
            source_candidate, source_index, source_count = proposal.candidate, 0, 1
            remaining = max(0.1, deadline - time.monotonic())
            target, _tc, _ti, _tcount = self._resolve_recorded_locator(
                step.target_locator_candidates, remaining, step.frame_path
            )
            source.drag_to(target, timeout=5000)
            return source_candidate, source_index, source_count, True
        try:
            remaining = max(0.1, deadline - time.monotonic())
            target, _target_candidate, _target_index, _target_count = self._resolve_recorded_locator(
                step.target_locator_candidates, remaining, step.frame_path
            )
        except Exception as exc:
            proposal = self._attempt_healing(step, f"drag target could not be resolved: {exc}"[:300], side="target")
            if not proposal or proposal.disposition != "RUNTIME_RECOVERY":
                raise RuntimeError(f"drag target could not be resolved: {exc}") from exc
            scope = self._frame_scope(step.frame_path)
            healed_target = self._locator(proposal.candidate, scope)
            source.drag_to(healed_target, timeout=5000)
            return source_candidate, source_index, source_count, True
        source.drag_to(target, timeout=5000)
        return source_candidate, source_index, source_count, False

    def _resolve_and_multi_select(self, step):
        """Resolve ALL N locators (first from locator_candidates, the rest
        from additional_targets) in a read-only first pass -- if any single
        one fails, no click has happened yet. Only after every locator
        resolves does a second pass click each one, in order. This two-pass
        split is what makes "no partial selection" structural rather than
        best-effort: a version that clicked as it resolved could leave 2 of 3
        checkboxes checked on a mid-sequence failure, which is worse than no
        selection at all for a caller about to fire a bulk DELETE/APPROVE on
        whatever ended up selected.
        """
        deadline = time.monotonic() + max(0.1, float(step.timeout_seconds))
        bundles = [step.locator_candidates] + list(step.additional_targets)
        resolved = []
        for index, bundle in enumerate(bundles):
            remaining = max(0.1, deadline - time.monotonic())
            try:
                locator, candidate, candidate_index, count = self._resolve_recorded_locator(
                    bundle, remaining, step.frame_path
                )
            except Exception as exc:
                raise RuntimeError(
                    f"multi-select target {index + 1} of {len(bundles)} could not be resolved: {exc}"
                ) from exc
            resolved.append((locator, candidate, candidate_index, count))
        for locator, _candidate, _candidate_index, _count in resolved:
            locator.click(timeout=5000)
        _first_locator, first_candidate, first_index, first_count = resolved[0]
        return first_candidate, first_index, first_count

    # Same interactive-element set the extension/managed-recorder capture
    # scripts already listen on -- reused here so rediscovery yields the same
    # kind of signal build_locator_candidates() was designed for, not a
    # different ad-hoc shape.
    _REDISCOVERY_QUERY = r"""
    () => {
      const ancestorContext = el => {
        const out = [];
        let node = el.parentElement, hops = 0;
        while (node && out.length < 3 && hops < 8) {
          hops++;
          const heading = node.querySelector && node.querySelector(':scope > h1, :scope > h2, :scope > h3');
          const isLandmark = node.getAttribute && (node.getAttribute('role') === 'region' || node.getAttribute('role') === 'navigation' || node.tagName === 'NAV');
          const labelledBy = isLandmark && node.getAttribute('aria-labelledby');
          const landmarkText = isLandmark ? (node.getAttribute('aria-label') || (labelledBy && document.getElementById(labelledBy) && document.getElementById(labelledBy).innerText) || '') : '';
          const text = ((heading && heading.innerText) || landmarkText || '').trim().slice(0, 120);
          if (text) out.push(text);
          node = node.parentElement;
        }
        return out;
      };
      return Array.from(document.querySelectorAll('button,a,[role="button"],[role="option"],[role="row"],input,select,textarea'))
        .slice(0, 400)
        .map(el => {
          const role = el.getAttribute('role') || ({A:'link',BUTTON:'button',SELECT:'combobox',TEXTAREA:'textbox'}[el.tagName]
            || (el.tagName === 'INPUT' ? ({checkbox:'checkbox',radio:'radio',range:'slider',button:'button',submit:'button'}[el.type] || 'textbox') : el.tagName.toLowerCase()));
          const name = (el.innerText || el.getAttribute('aria-label') || el.value || '').trim().slice(0, 200);
          const attrs = {};
          for (const key of ['id','name','data-testid','data-test-id','data-automation-id','data-oj-subid','href','placeholder']) {
            const v = el.getAttribute(key);
            if (v) attrs[key] = v;
          }
          return {role, name, attributes: attrs, ancestor_context: ancestorContext(el)};
        })
        .filter(item => item.name);
    }
    """

    def _attempt_healing(self, step, failed_locator: str, side: str = "source"):
        """Live-DOM rediscovery, only when explicitly opted in. This never
        selects a replacement on its own -- it only builds a candidate list
        from elements CURRENTLY on the page (simple, deterministic text
        containment against the step's own business_description/object_key,
        no ML/fuzzy matching) and hands it to healing.propose_healing(), the
        already-correct governance function that was previously never called
        anywhere. Every attempt (any disposition) is recorded in
        self.healing_events so there is always a durable audit trail, even
        when nothing is auto-continued. Works within the step's own recorded
        frame (depth <=2, same limit as ordinary resolution) -- resolves via
        _frame_object() for the DOM query and _frame_scope() for live
        match-counting, never guessing across frame boundaries.

        side identifies which of a DRAG_AND_DROP step's two locators this
        attempt is for (every other action implicitly has side="source", its
        default) -- threaded straight into the returned proposal so
        manager.py's approval path knows which locator field to append the
        healed candidate into. Plausibility/scoring reuse the step's own
        business_description/object_key/ancestor_context for both sides
        (there is no separate target-side ancestor context captured) --
        target-side healing is therefore a slightly coarser match than
        source-side, a deliberate, documented simplification rather than
        adding a whole new capture field for this pass.
        """
        if not self.enable_healing:
            return None
        from functools import partial
        from .healing import propose_healing
        from .locators import build_locator_candidates, locator_score_with_context, text_similarity

        target_frame = self._frame_object(step.frame_path)
        if target_frame is None:
            return None
        try:
            elements = target_frame.evaluate(self._REDISCOVERY_QUERY) or []
        except Exception:
            return None
        target_text = (step.business_description or "").casefold()
        object_key = (step.object_key or "").casefold()
        # Plausibility, not confidence: this only decides which live elements
        # are worth building candidates for at all -- propose_healing()'s
        # unchanged thresholds still gate the actual RUNTIME_RECOVERY/
        # REVIEW_REQUIRED/REJECTED_LOW_CONFIDENCE decision below. Literal
        # substring containment (kept as an OR, never removed) catches an
        # unchanged label; token-overlap similarity additionally catches a
        # routine rewording ("Submit Order" -> "Submit the Order") that
        # substring containment misses outright.
        _PLAUSIBILITY_THRESHOLD = 0.34

        def _plausibility(name: str) -> float:
            folded = name.casefold()
            if folded in target_text or folded in object_key:
                return 1.0
            return max(text_similarity(name, target_text), text_similarity(name, object_key))

        plausible = sorted(
            (
                item
                for item in elements
                if len(item.get("name", "")) > 1 and _plausibility(item["name"]) >= _PLAUSIBILITY_THRESHOLD
            ),
            key=lambda item: _plausibility(item["name"]),
            reverse=True,
        )[:5]
        if not plausible:
            return None
        try:
            scope = self._frame_scope(step.frame_path)
        except RuntimeError:
            return None
        from dataclasses import replace as _replace

        # Per-candidate ancestor context, keyed by (strategy, value) -- every
        # candidate built from one plausible element shares that element's own
        # recorded-time-comparable ancestor context.
        candidate_ancestor_context: Dict[tuple, List[str]] = {}
        scored_candidates = []
        for item in plausible:
            item_candidates = build_locator_candidates(
                item["role"], item["name"], "", item.get("attributes") or {}, page_url=target_frame.url
            )
            for candidate in item_candidates:
                try:
                    count = self._locator(candidate, scope).count()
                except Exception:
                    continue
                dated = _replace(candidate, match_count=count)
                scored_candidates.append(dated)
                candidate_ancestor_context[(dated.strategy, dated.value)] = item.get("ancestor_context") or []
        if not scored_candidates:
            return None
        scorer = partial(
            lambda candidate, recorded: locator_score_with_context(
                candidate, recorded, candidate_ancestor_context.get((candidate.strategy, candidate.value))
            ),
            recorded=step.ancestor_context,
        )
        proposal = propose_healing(
            step.step_id,
            step.action,
            failed_locator,
            scored_candidates,
            production_environment=self.production_environment,
            scorer=scorer,
            page_url=target_frame.url,
            side=side,
        )
        best_ancestor_context = candidate_ancestor_context.get(
            (proposal.candidate.strategy, proposal.candidate.value), []
        )
        proposal = _replace(proposal, ancestor_context=best_ancestor_context)
        self.healing_events.append(proposal)
        return proposal

    def _capture_evidence(self, step_id: str) -> Optional[str]:
        """Best-effort post-step screenshot for audit evidence. Diagnostic
        only -- a capture failure (page mid-navigation, closed context, etc.)
        must never fail the step itself, so any exception here is swallowed
        and simply yields no evidence for this step. Returns a path relative
        to EVIDENCE_ROOT (never an absolute path -- keeps the stored run JSON
        portable across machines/containers), or None if capture failed.
        """
        try:
            relative = f"{self._evidence_key}/{step_id}.png"
            absolute = os.path.join(EVIDENCE_ROOT, relative)
            os.makedirs(os.path.dirname(absolute), exist_ok=True)
            self.page.screenshot(path=absolute)
            return relative
        except Exception:
            return None

    def execute(self, step) -> StepResult:
        start = time.monotonic()
        try:
            violations_before = len(self.policy_violations)
            if step.action == "NAVIGATE":
                url = (step.expected or {}).get("url", "")
                validate_recording_url(url, self.allowed_hosts)
                self.page.goto(url)
                host = urlparse(url).hostname or ""
                if host and host not in self.visited_hosts:
                    self.visited_hosts.append(host)
                screenshot = self._capture_evidence(step.step_id)
                duration_ms = (time.monotonic() - start) * 1000
                return StepResult(step.step_id, "PASSED", "navigation", f"Opened {host}", screenshot, duration_ms)
            healed_this_step = False
            if step.action == "DRAG_AND_DROP":
                # _resolve_and_drag owns its own healing fallback for BOTH
                # sides (see its docstring) -- a plain propagated failure
                # here still flows to execute()'s outer except as an
                # ordinary FAILED step, same as every other action.
                candidate_used, candidate_index, original_count, healed_this_step = self._resolve_and_drag(step)
            elif step.action == "MULTI_SELECT":
                # Also no healing fallback -- multi-select healing across N
                # independent targets is a larger, separate scope decision,
                # not attempted here. Same outer-except fail path as above.
                candidate_used, candidate_index, original_count = self._resolve_and_multi_select(step)
            else:
                try:
                    candidate_used, candidate_index, original_count = self._resolve_and_act(step)[1:]
                except Exception as exc:
                    proposal = self._attempt_healing(step, str(exc)[:300])
                    if not proposal or proposal.disposition != "RUNTIME_RECOVERY":
                        raise
                    scope = self._frame_scope(step.frame_path)
                    locator = self._locator(proposal.candidate, scope)
                    self._perform_action(step, locator, step.value_binding.value or "")
                    candidate_used, candidate_index, original_count = proposal.candidate, 0, 1
                    healed_this_step = True
            if len(self.policy_violations) > violations_before:
                raise SecurityPolicyError(f"navigation to {self.policy_violations[-1]} was blocked")
            recovered = candidate_index > 0 or original_count > 1
            if healed_this_step:
                message = "Completed via runtime-only healing recovery; review required before next run"
            elif recovered:
                message = "Completed with governed locator recovery; review suggested"
            else:
                message = "Completed"
            screenshot = self._capture_evidence(step.step_id)
            duration_ms = (time.monotonic() - start) * 1000
            return StepResult(
                step.step_id,
                "PASSED",
                f"{candidate_used.strategy}:{candidate_used.value}",
                message,
                screenshot,
                duration_ms,
            )
        except Exception as exc:
            screenshot = self._capture_evidence(step.step_id)
            duration_ms = (time.monotonic() - start) * 1000
            return StepResult(
                step.step_id, "FAILED", "", f"{type(exc).__name__}: {str(exc)[:300]}", screenshot, duration_ms
            )

    def close(self):
        try:
            self.context.close()
            self.browser.close()
        finally:
            self.runtime.stop()
