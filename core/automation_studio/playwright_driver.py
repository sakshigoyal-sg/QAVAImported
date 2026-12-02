"""Real browser driver for the Studio engine (Playwright, sync API).

Runs only inside a worker or customer agent process, never in the web server.
Ported from fusion_test_studio/browser_agent.py's _ManagedBrowserPlaybackDriver:

- a fresh browser context per run (no shared cookies between runs);
- main-frame navigation outside the environment's approved hosts is aborted
  and the step is BLOCKED;
- a locator candidate is used only if it resolves to exactly one element, or
  exactly one *visible* element; more than one visible match is an ambiguity
  failure, never ``.first()``;
- non-mutating actions may be re-attempted within the step timeout when the
  element is not yet actionable; mutating actions are dispatched once;
- fields filled from a secret are masked in every later screenshot;
- when every recorded candidate fails, a rediscovery pass looks for one
  similar element and returns it as a *suggestion* for a human to approve. It
  is never used to continue the run.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
import hashlib
from urllib.parse import unquote, urljoin, urlparse

from core.automation_studio.engine import Driver, LazyDriver, ResolvedStep, RunBlocked, StepOutcome
from core.automation_studio.locators import is_dynamic_id, normalize_role, text_similarity
from core.automation_studio.model import DIALOG_VALUE_RE, MAIN_WINDOW, SCROLL_VALUE_RE, WINDOW_ACTIONS
from core.automation_studio.redaction import host_allowed

SUPPORTED_BROWSERS = ("chromium", "firefox", "webkit", "msedge", "chrome")
_ATTR_KEY_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_:-]{0,63}$")
MAX_FRAME_DEPTH = 4
# A frame path is a "/"-separated list of frame steps. A step is a position (the Nth iframe, the
# original form, still understood) or an identity: name:<x>, title:<x> or src:<url path>, value
# percent-encoded. An identity survives a page that reorders or re-creates its frames.
_FRAME_ID_RE = re.compile(r"^(name|title|src):(.+)$", re.S)
MAX_DOWNLOAD_MB = 50


def create_run_driver(factory, *, environment: dict, browser: str, evidence_dir: Path,
                      idle_script: str, login_profile: dict, username: str,
                      password_provider, upload_root: Optional[Path], log) -> LazyDriver:
    """Share run setup while the caller owns credentials and network policy."""
    base_url = environment["base_url"]
    allowed_hosts = list(environment.get("allowed_hosts") or [])
    host = urlparse(base_url).hostname
    if host and host not in allowed_hosts:
        allowed_hosts.append(host)
    return LazyDriver(lambda: factory(
        base_url=base_url, allowed_hosts=allowed_hosts, evidence_dir=evidence_dir,
        browser=browser, idle_script=idle_script, login_profile=login_profile,
        username=username, password_provider=password_provider, upload_root=upload_root, log=log,
    ))


class _FrameProblem(RuntimeError):
    """A frame step cannot be resolved to exactly one frame."""

_REDISCOVER_JS = r"""() => Array.from(document.querySelectorAll(
  'button,a,[role="button"],[role="link"],[role="option"],[role="tab"],[role="menuitem"],input,select,textarea'))
  .slice(0, 500).filter(el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; })
  .map(el => {
    let label = '';
    if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) label = l.innerText.trim(); }
    if (!label && el.getAttribute('aria-label')) label = el.getAttribute('aria-label');
    return {tag: el.tagName.toLowerCase(), role: el.getAttribute('role') || '', type: el.getAttribute('type') || '',
            text: (el.innerText || el.value || '').trim().slice(0, 120), label: (label || '').slice(0, 120),
            testid: el.getAttribute('data-testid') || '', name: el.getAttribute('name') || '',
            placeholder: el.getAttribute('placeholder') || '', title: el.getAttribute('title') || ''};
  })"""


_NET_ERR = re.compile(r"net::(ERR_[A-Z_]+)")
_NET_ERR_TEXT = {
    "ERR_NAME_NOT_RESOLVED": "the host name could not be resolved (DNS)",
    "ERR_NAME_RESOLUTION_FAILED": "the host name could not be resolved (DNS)",
    "ERR_CONNECTION_REFUSED": "the host refused the connection",
    "ERR_CONNECTION_TIMED_OUT": "the connection timed out",
    "ERR_TIMED_OUT": "the connection timed out",
    "ERR_ADDRESS_UNREACHABLE": "the address is unreachable from this runner",
    "ERR_INTERNET_DISCONNECTED": "this runner has no network",
    "ERR_CONNECTION_RESET": "the connection was reset",
    "ERR_CONNECTION_CLOSED": "the connection was closed",
    "ERR_CERT_": "the server's certificate is not trusted",
    "ERR_SSL_": "the secure connection failed",
    "ERR_PROXY_": "the proxy failed",
}


_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def host_is_public(host: str) -> bool:
    """VAPT-026: may a QAVA-hosted browser request this host? Every address the
    name resolves to must be globally routable (core.url_safety._is_public, the
    same allow-list the server-side connection check uses). A name that does not
    resolve is allowed through: the browser cannot reach it either. Escape
    hatches (both default off, the same ones environment validation honours):
    STUDIO_ALLOW_PRIVATE_TARGETS=true allows everything; STUDIO_ALLOW_LOOPBACK_HTTP=true
    allows loopback only (local fixture apps).

    Known limit: the browser resolves the name again when it connects, so a
    DNS answer that changes between this check and the connection is not caught."""
    import ipaddress
    import os
    import socket
    from core.url_safety import _BLOCKED_HOSTNAMES, _is_public
    host = (host or "").strip("[]").casefold()
    if not host:
        return False
    if os.environ.get("STUDIO_ALLOW_PRIVATE_TARGETS", "false").lower() == "true":
        return True
    if os.environ.get("STUDIO_ALLOW_LOOPBACK_HTTP", "false").lower() == "true" and host in _LOOPBACK_HOSTS:
        return True
    if host in _BLOCKED_HOSTNAMES:
        return False
    try:
        return _is_public(ipaddress.ip_address(host))
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError, ValueError, OSError):
        return True
    try:
        return all(_is_public(ipaddress.ip_address(i[4][0].split("%")[0])) for i in infos)
    except ValueError:
        return False


class PlaywrightDriver(Driver):
    def __init__(self, *, base_url: str, allowed_hosts: List[str], evidence_dir: Path, browser: str = "chromium",
                 headless: bool = True, idle_script: str = "", login_profile: Optional[Dict[str, dict]] = None,
                 username: str = "", password_provider=None, upload_root: Optional[Path] = None,
                 viewport: Optional[Dict[str, int]] = None, log=None, block_private_network: bool = False):
        if browser not in SUPPORTED_BROWSERS:
            raise ValueError(f"unsupported browser {browser!r}")
        from playwright.sync_api import sync_playwright
        self.base_url = base_url.rstrip("/")
        self.allowed_hosts = list(allowed_hosts) or [urlparse(base_url).hostname or ""]
        self.evidence_dir = Path(evidence_dir)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.idle_script = idle_script
        self.login_profile = login_profile or {}
        self.username = username
        self._password_provider = password_provider
        self.upload_root = Path(upload_root) if upload_root else None
        self.log = log or (lambda m: None)
        self.violations: List[str] = []
        # VAPT-026: with block_private_network (the QAVA-hosted runner), every
        # http(s) request the browser makes is refused when its host resolves to
        # a non-public address. Verdicts are cached for the life of this run.
        self.block_private_network = bool(block_private_network)
        self._net_verdicts: Dict[str, bool] = {}
        self.private_violations: List[str] = []
        self._masks_by_page: Dict[int, List[Any]] = {}
        self._shots = 0
        self._pw = sync_playwright().start()
        try:
            if browser in ("msedge", "chrome"):
                self.browser = self._pw.chromium.launch(headless=headless, channel=browser)
            else:
                self.browser = getattr(self._pw, browser).launch(headless=headless)
        except Exception:
            self._pw.stop()
            raise
        self.context = self.browser.new_context(viewport=viewport or {"width": 1440, "height": 900},
                                                ignore_https_errors=False, accept_downloads=True)
        self.context.route("**/*", self._route)
        # Windows and tabs. ``self.page`` is always the CURRENT window: every locator,
        # wait and screenshot acts on it. "main" is the first page; a page the
        # application opens waits in ``_unclaimed`` until a wait_for_window step
        # names it (or a switch_window step asks for it by its automatic alias).
        # Browser dialogs: an alert is accepted (OK is its only answer); a confirm, prompt or leave-page
        # prompt is answered only when a "handle_dialog" step armed an answer, otherwise it is cancelled
        # and the step fails (a silent "cancel" would hide a wrong answer). Downloads are saved only when
        # a "download" step asked for one.
        self._armed_dialog: Optional[dict] = None
        self._dialog_events: List[dict] = []
        self._expect_download = False
        self._unexpected_downloads: List[str] = []
        self._downloads = 0
        self._windows: Dict[str, Any] = {}
        self._unclaimed: List[Any] = []
        self._current = MAIN_WINDOW
        self._opened = 1
        self.context.on("page", self._on_page)
        self.page = self.context.new_page()

    @property
    def _masks(self) -> List[Any]:
        return self._masks_by_page.setdefault(id(getattr(self, "page", None)), [])

    @_masks.setter
    def _masks(self, value: List[Any]) -> None:
        self._masks_by_page[id(getattr(self, "page", None))] = value

    # ── windows ──
    def _on_dialog(self, dialog) -> None:
        kind, msg = dialog.type, dialog.message or ""
        armed, self._armed_dialog = self._armed_dialog, None
        ev = {"type": kind, "message": msg[:300], "armed": bool(armed)}
        try:
            if armed:
                want = (armed.get("message_contains") or "").strip()
                if want and want.casefold() not in msg.casefold():
                    dialog.dismiss()
                    ev.update(answer="dismissed", problem=f"The dialog said '{msg[:120]}', which does not contain '{want[:80]}'")
                elif armed["accept"]:
                    dialog.accept(armed.get("text") if kind == "prompt" and armed.get("text") is not None else "")
                    ev["answer"] = "accepted" + (" with text" if kind == "prompt" and armed.get("text") else "")
                else:
                    dialog.dismiss()
                    ev["answer"] = "dismissed"
            elif kind == "alert":
                dialog.accept()
                ev["answer"] = "accepted"
            else:
                dialog.dismiss()
                ev.update(answer="dismissed", problem=f"A {kind.replace('beforeunload', 'leave-page')} dialog appeared "
                          f"('{msg[:120]}') and QAVA cancelled it because the test has no 'Answer browser dialog' step "
                          "for it. Add one before the step that opens it")
        except Exception as e:      # the page went away while the dialog was open
            ev["answer"] = f"not answered ({type(e).__name__})"
        self._dialog_events.append(ev)

    def _on_download(self, download) -> None:
        if self._expect_download:
            return
        self._unexpected_downloads.append(download.suggested_filename[:120])
        try:
            download.cancel()
        except Exception:
            pass

    def _on_page(self, page) -> None:
        page.on("dialog", self._on_dialog)
        page.on("download", self._on_download)
        if not self._windows:
            self._windows[MAIN_WINDOW] = page
            return
        self._unclaimed.append(page)

    def _auto_alias(self) -> str:
        self._opened += 1
        return f"window_{self._opened}"

    def _use(self, alias: str, page) -> None:
        self._current, self.page = alias, page
        try:
            page.bring_to_front()
        except Exception:
            pass

    def _drop_closed(self) -> None:
        self._unclaimed = [p for p in self._unclaimed if not p.is_closed()]
        for alias in [a for a, p in self._windows.items() if a != MAIN_WINDOW and p.is_closed()]:
            self._windows.pop(alias)
        if self._current != MAIN_WINDOW and self._current not in self._windows:
            # the application closed the window we were on (a popup that closes itself)
            self.log(f"Window '{self._current}' was closed by the application; continuing in the main window")
            self._use(MAIN_WINDOW, self._windows[MAIN_WINDOW])

    def _wait_for_window(self, step: ResolvedStep) -> StepOutcome:
        alias = (step.value or "").strip() or None
        deadline = time.monotonic() + max(1.0, step.timeout_seconds)
        while True:
            self._drop_closed()
            if self._unclaimed:
                page = self._unclaimed.pop(0)
                break
            if time.monotonic() >= deadline:
                return StepOutcome(ok=False, screenshot=self.screenshot("no-window"),
                                   message=f"The new window did not open within {int(step.timeout_seconds)} seconds")
            self.page.wait_for_timeout(100)
        name = alias or self._auto_alias()
        if alias:
            self._opened += 1
        if name in self._windows and not self._windows[name].is_closed():
            return StepOutcome(ok=False, message=f"A window named '{name}' is already open; give this one another name")
        self._windows[name] = page
        self._use(name, page)
        try:
            page.wait_for_load_state("domcontentloaded", timeout=int(step.timeout_seconds * 1000))
        except Exception:
            pass
        self._check_policy()
        self._idle()
        return self._ok(step, message=f"New window '{name}' opened", actual=page.url)

    def _switch_window(self, step: ResolvedStep) -> StepOutcome:
        alias = (step.value or "").strip() or MAIN_WINDOW
        self._drop_closed()
        page = self._windows.get(alias)
        if page is None and self._unclaimed:
            # a window nobody waited for: it can still be reached by its automatic name
            pending = {f"window_{self._opened + 1 + i}": p for i, p in enumerate(self._unclaimed)}
            if alias in pending:
                page = pending[alias]
                self._unclaimed.remove(page)
                self._opened += 1
                self._windows[alias] = page
        if page is None:
            known = ", ".join(sorted(self._windows)) or MAIN_WINDOW
            return StepOutcome(ok=False, message=f"There is no window named '{alias}' (open windows: {known})")
        self._use(alias, page)
        return self._ok(step, message=f"Switched to window '{alias}'", actual=page.url)

    def _close_window(self, step: ResolvedStep) -> StepOutcome:
        self._drop_closed()
        named = (step.value or "").strip()
        if named and named != MAIN_WINDOW:
            if named not in self._windows:
                # the application already closed it (a dialog that closes itself on Save)
                return self._ok(step, message=f"Window '{named}' was already closed")
            if named != self._current:
                self._use(named, self._windows[named])
        if self._current == MAIN_WINDOW:
            return StepOutcome(ok=False, message="The main window cannot be closed; switch to another window first")
        closing = self._current
        try:
            self.page.close()
        except Exception:
            if not self.page.is_closed():
                raise
        self._windows.pop(closing, None)
        self._use(MAIN_WINDOW, self._windows[MAIN_WINDOW])
        return self._ok(step, message=f"Closed window '{closing}'; back in the main window")

    # ── policy ──
    def _route(self, route):
        req = route.request
        try:
            is_main = req.is_navigation_request() and req.frame == req.frame.page.main_frame
        except Exception:
            is_main = False
        if is_main and not host_allowed(req.url, self.allowed_hosts):
            self.violations.append(urlparse(req.url).hostname or "unknown")
            return route.abort("blockedbyclient")
        if self.block_private_network and not self._public_target(req.url):
            self.private_violations.append(urlparse(req.url).hostname or "unknown")
            return route.abort("blockedbyclient")
        return route.continue_()

    def _public_target(self, url: str) -> bool:
        """True when *url* may be requested by the QAVA-hosted runner (VAPT-026).
        Only http(s) requests leave the machine; data:, blob: and about: do not."""
        try:
            parts = urlparse(url)
        except ValueError:
            return False
        if parts.scheme not in ("http", "https"):
            return True
        host = (parts.hostname or "").casefold()
        if host not in self._net_verdicts:
            self._net_verdicts[host] = host_is_public(host)
        return self._net_verdicts[host]

    def _check_policy(self) -> None:
        if self.violations:
            host = self.violations[-1]
            self.violations.clear()
            raise RunBlocked(f"Navigation to '{host}' was blocked: it is not an approved host for this environment")
        if self.private_violations:
            host = self.private_violations[-1]
            self.private_violations.clear()
            raise RunBlocked(f"A request to '{host}' was blocked: it resolves to a private or internal network "
                             "address, which QAVA-hosted runners may not reach. Use a customer-hosted runner for "
                             "applications on a private network.")

    def _idle(self, timeout: float = 10.0) -> bool:
        if not self.idle_script:
            return True
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if self.page.evaluate(self.idle_script):
                    return True
            except Exception:
                pass
            self.page.wait_for_timeout(150)
        self.log("Application did not report idle within the wait limit; continuing with element checks")
        return False

    # ── locators ──
    def _scope(self, frame_path: str):
        """The page, or the frame a recorded frame path names. A step that names a frame by identity
        (name, title or address) must find exactly one such frame: QAVA never guesses between two."""
        if not frame_path:
            return self.page
        parts = frame_path.split("/")
        if len(parts) > MAX_FRAME_DEPTH:
            raise RuntimeError("recorded frame path is not supported")
        scope = self.page
        for p in parts:
            if p.isdigit():
                scope = scope.frame_locator("iframe").nth(int(p))
                continue
            m = _FRAME_ID_RE.match(p)
            if not m:
                raise RuntimeError("recorded frame path is not supported")
            kind, raw = m.group(1), unquote(m.group(2))
            esc = raw.replace("\\", "\\\\").replace('"', '\\"')
            css = {"name": f':is(iframe,frame)[name="{esc}"]', "title": f':is(iframe,frame)[title="{esc}"]',
                   "src": f':is(iframe,frame)[src*="{esc}"]'}[kind]
            n = scope.locator(css).count()
            if n > 1:
                raise _FrameProblem(f"Frame {kind} '{raw[:80]}' matches {n} frames on the page; QAVA will not guess which one")
            scope = scope.frame_locator(css)
        return scope

    def _frame_missing(self, frame_path: str) -> str:
        """Why a frame path finds nothing, or '' when its frames are all there."""
        try:
            scope = self.page
            for p in (frame_path or "").split("/") if frame_path else []:
                m = _FRAME_ID_RE.match(p)
                css = "iframe" if p.isdigit() else (
                    f':is(iframe,frame)[{m.group(1) if m.group(1) != "src" else "src*"}="{unquote(m.group(2))}"]' if m else "")
                n = scope.locator(css).count() if css else 0
                if p.isdigit() and n <= int(p):
                    return f"The page has {n} frame(s); the step recorded frame number {int(p) + 1}"
                if not p.isdigit() and n == 0:
                    return f"No frame with {m.group(1)} '{unquote(m.group(2))[:80]}' is on the page"
                scope = scope.frame_locator(css).nth(int(p)) if p.isdigit() else scope.frame_locator(css)
        except Exception:
            return ""
        return ""

    def _locator(self, c: dict, scope):
        s, v = c.get("strategy"), str(c.get("value", ""))
        if s == "test_id":
            return scope.get_by_test_id(v)
        if s == "label":
            return scope.get_by_label(v, exact=True)
        if s == "placeholder":
            return scope.get_by_placeholder(v, exact=True)
        if s == "role":
            role, _, name = v.partition(":")
            return _by_role(scope, role, name)
        if s == "attribute":
            k, _, val = v.partition("=")
            if not _ATTR_KEY_RE.match(k):
                raise RuntimeError("unsafe attribute name")
            return scope.locator(f"[{k}={json.dumps(val)}]")
        if s == "text":
            f = _flex(v)
            return scope.get_by_text(v, exact=True) if isinstance(f, str) else scope.get_by_text(f)
        if s == "text_contains":
            return scope.get_by_text(v)          # a part of the text, any case: for text that carries a volatile value
        if s == "row_cell":
            k, _, rest = v.partition("=")
            row_val, _, idx = rest.rpartition("::")
            if not _ATTR_KEY_RE.match(k) or not idx.isdigit():
                raise RuntimeError("invalid row locator")
            return scope.locator(f"[{k}={json.dumps(row_val)}]").locator(":scope > *").nth(int(idx))
        if s == "within":
            # a stable container (test id or id) around a role locator: "[data-testid="x"]::link:Pricing"
            css, _, inner = v.partition("::")
            if not _WITHIN_CSS_RE.match(css):
                raise RuntimeError("unsafe container selector")
            role, _, name = inner.partition(":")
            return _by_role(scope.locator(css), role, name)
        if s == "nth":
            # "link:Get started::1/3": the 2nd of exactly 3. If the page no longer has exactly 3, nothing matches,
            # so QAVA fails instead of silently clicking a different one.
            inner, _, pos = v.rpartition("::")
            idx, _, total = pos.partition("/")
            if not (idx.isdigit() and total.isdigit()):
                raise RuntimeError("invalid position locator")
            role, _, name = inner.partition(":")
            base = _by_role(scope, role, name)
            if base.count() != int(total):
                return scope.locator(":not(*)")
            return base.nth(int(idx))
        if s == "landmark":
            land, _, inner = v.partition("::")
            land_role, _, land_name = land.partition(":")
            role, _, name = inner.partition(":")
            container = (scope.get_by_role(land_role, name=land_name, exact=True) if land_name
                        else scope.get_by_role(land_role))
            return _by_role(container, role, name)
        if s in ("css", "xpath"):
            return scope.locator(v if s == "css" else f"xpath={v}")
        raise RuntimeError(f"locator strategy {s!r} is not executable")

    def _resolve(self, candidates: List[dict], frame_path: str, timeout: float):
        if not candidates:
            raise LookupError("no locator recorded for this step")
        deadline = time.monotonic() + max(0.2, timeout)
        while True:
            try:
                scope = self._scope(frame_path)
            except _FrameProblem:
                if time.monotonic() >= deadline:        # two frames can exist for a moment while a page rebuilds one
                    raise
                self.page.wait_for_timeout(150)
                continue
            report, waiting = [], False
            for i, c in enumerate(candidates):
                try:
                    loc = self._locator(c, scope)
                    n = loc.count()
                    if n == 1:
                        report.append({**c, "matches": 1, "visible": None})
                        return loc, i, c, report
                    vis = [loc.nth(k) for k in range(min(n, 20)) if loc.nth(k).is_visible()]
                    report.append({**c, "matches": n, "visible": len(vis)})
                    if len(vis) == 1:
                        return vis[0], i, c, report
                    waiting = waiting or n == 0 or not vis
                except Exception as e:
                    report.append({**c, "matches": None, "error": type(e).__name__})
            if not waiting or time.monotonic() >= deadline:
                raise _Unresolved(report)
            self.page.wait_for_timeout(150)

    # ── interface ──
    def condition(self, kind: str, candidates: List[dict], frame_path: str) -> bool:
        try:
            self._resolve(candidates, frame_path, 2.0)
            return True
        except _Unresolved:
            return False

    def screenshot(self, label: str, full_page: bool = False) -> str:
        self._shots += 1
        name = f"{self._shots:03d}-{re.sub(r'[^a-z0-9-]+', '-', label.lower())[:40]}.jpg"
        try:
            self.page.screenshot(path=str(self.evidence_dir / name), type="jpeg", quality=70,
                                 mask=self._masks or None, mask_color="#111111", full_page=full_page)
            return name
        except Exception:
            return ""

    def close(self) -> None:
        for fn in (self.context.close, self.browser.close, self._pw.stop):
            try:
                fn()
            except Exception:
                pass

    def perform(self, step: ResolvedStep, allow_retry: bool) -> StepOutcome:
        if step.action not in WINDOW_ACTIONS:
            self._drop_closed()
        outcome = self._settle_dialogs(step, self._perform(step, allow_retry))
        if self.private_violations:
            self._check_policy()      # VAPT-026: a blocked private-network request stops the run with its reason
        if self.violations and self._current != MAIN_WINDOW:
            self._check_policy()      # a popup that left the approved hosts stops the run at once
        if outcome.detail is None and (self._opened > 1 or self._unclaimed or step.action in WINDOW_ACTIONS):
            outcome.detail = {"kind": "window", "window": self._current}
        elif outcome.detail is not None and self._current != MAIN_WINDOW:
            outcome.detail.setdefault("window", self._current)
        return outcome

    def _settle_dialogs(self, step: ResolvedStep, outcome: StepOutcome) -> StepOutcome:
        """Attach the browser dialogs (and refused downloads) this step caused to its record, and fail the
        step when a dialog was cancelled because nobody told QAVA how to answer it, or an answer that was
        armed never got its dialog."""
        if self._armed_dialog and step.action != "handle_dialog":
            if outcome.ok:
                deadline = time.monotonic() + min(5.0, max(0.5, step.timeout_seconds))
                while self._armed_dialog and time.monotonic() < deadline:
                    self.page.wait_for_timeout(100)
            if self._armed_dialog:
                self._armed_dialog = None
                if outcome.ok:
                    outcome.ok = False
                    outcome.message = "The test expected a browser dialog, but none appeared"
                    outcome.diagnosis = {"kind": "dialog_missing", "text": outcome.message}
                    outcome.screenshot = outcome.screenshot or self.screenshot("no-dialog")
        events, self._dialog_events = self._dialog_events, []
        if events:
            detail = dict(outcome.detail or {})
            detail.update(kind=detail.get("kind") or "dialog", dialogs=events)
            outcome.detail = detail
            bad = next((e["problem"] for e in events if e.get("problem")), "")
            if bad and outcome.ok:
                outcome.ok = False
                outcome.message = bad
                outcome.diagnosis = {"kind": "dialog_unanswered", "text": bad}
                outcome.screenshot = outcome.screenshot or self.screenshot("dialog")
        if self._unexpected_downloads:
            names, self._unexpected_downloads = self._unexpected_downloads, []
            detail = dict(outcome.detail or {})
            detail["cancelled_downloads"] = names
            outcome.detail = detail
            outcome.message = (outcome.message + f" (a download of '{names[0]}' was cancelled: the test has no Download step for it)").strip()
        return outcome

    def _scroll(self, step: ResolvedStep) -> StepOutcome:
        raw = (step.value or "down").strip()
        if not SCROLL_VALUE_RE.match(raw):
            raise RuntimeError("scroll takes down, up, top or bottom, optionally with pixels (for example down:600)")
        way, _, px = raw.partition(":")
        args = [way, int(px or 0)]
        if step.candidates:
            loc, *_ = self._resolve(step.candidates, step.frame_path, step.timeout_seconds)
            pos = loc.evaluate(_SCROLL_JS, args)
        else:
            pos = self.page.evaluate(f"(a) => ({_SCROLL_JS})(null, a)", args)
        self.page.wait_for_timeout(250)      # a virtual list draws its rows after the scroll
        return self._ok(step, message=f"Scrolled {raw}", actual=str(pos))

    def _perform(self, step: ResolvedStep, allow_retry: bool) -> StepOutcome:
        a = step.action
        try:
            if a == "handle_dialog":
                v = step.value or ""
                if not DIALOG_VALUE_RE.match(v):
                    raise RuntimeError("answer a browser dialog with accept or dismiss")
                mode, sep, text = v.partition(":")
                self._armed_dialog = {"accept": mode == "accept", "text": text if (mode == "accept" and sep) else None,
                                      "message_contains": str((step.params or {}).get("message_contains") or "")}
                return StepOutcome(ok=True, message=f"Will {mode} the next browser dialog")
            if a == "scroll":
                return self._scroll(step)
            if a == "sign_in":
                return self._sign_in(step)
            if a == "navigate":
                url = urljoin(self.base_url + "/", step.value or "")
                if not host_allowed(url, self.allowed_hosts):
                    raise RunBlocked(f"'{urlparse(url).hostname}' is not an approved host for this environment")
                self._goto(url, int(step.timeout_seconds * 2000))
                self._check_policy()
                self._idle()
                return self._ok(step, actual=self.page.url)
            if a == "wait_for_window":
                return self._wait_for_window(step)
            if a == "switch_window":
                return self._switch_window(step)
            if a == "close_window":
                return self._close_window(step)
            if a == "wait_idle":
                ok = self._idle(step.timeout_seconds)
                return self._ok(step, message="Page settled" if ok else "Page kept reporting busy; continued")
            if a == "wait_seconds":
                secs = max(0.0, min(60.0, float(step.value or 1)))
                self.page.wait_for_timeout(int(secs * 1000))
                return self._ok(step, message=f"Waited {secs:g}s")
            if a == "screenshot":
                return StepOutcome(ok=True, message="Screenshot captured", screenshot=self.screenshot("capture"))
            if a == "set_variable":
                return self._ok(step, message="Variable set")
            if a == "assert_url":
                actual = self.page.url
                ok = _matches(actual, step.expected or "", step.match)
                return self._result(step, ok, actual, f"Page URL {'matched' if ok else 'did not match'}")
            if a == "press_key" and not step.candidates:
                self.page.keyboard.press(step.value or "Enter")
                self._idle()
                return self._ok(step)
            return self._element_action(step, allow_retry)
        except RunBlocked:
            raise
        except _Unresolved as u:
            return self._unresolved(step, u.report)
        except _FrameProblem as e:
            return StepOutcome(ok=False, message=str(e), screenshot=self.screenshot("frame"),
                               diagnosis={"kind": "frame_ambiguous", "text": str(e)})
        except Exception as e:
            diag = _explain(e)
            return StepOutcome(ok=False, message=diag["text"] if diag else _clean(e), diagnosis=diag,
                               screenshot=self.screenshot("error"))

    # ── helpers ──
    def _goto(self, url: str, timeout_ms: int) -> None:
        """Navigate; a network failure is the environment's problem, not the
        test's: it BLOCKs the run with a "Connection problem" reason that stays
        distinct from a sign-in problem."""
        try:
            self.page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        except Exception as e:
            m = _NET_ERR.search(str(e))
            if m and m.group(1) != "ERR_BLOCKED_BY_CLIENT":     # BLOCKED_BY_CLIENT = our own host policy
                code = m.group(1)
                why = next((t for k, t in _NET_ERR_TEXT.items() if code.startswith(k)), "the network request failed")
                raise RunBlocked(f"Connection problem: could not reach {urlparse(url).hostname}: {why} ({code})") from e
            raise

    def _ok(self, step: ResolvedStep, message: str = "Done", actual: str = "") -> StepOutcome:
        return StepOutcome(ok=True, message=message, actual=actual,
                           screenshot=self.screenshot(step.action) if step.capture else "")

    def _result(self, step, ok: bool, actual: str, msg: str, **kw) -> StepOutcome:
        return StepOutcome(ok=ok, message=msg, actual=actual,
                           screenshot=self.screenshot(step.action) if (step.capture or not ok) else "", **kw)

    def _element_action(self, step: ResolvedStep, allow_retry: bool) -> StepOutcome:
        a = step.action
        if a == "assert_hidden":
            deadline = time.monotonic() + step.timeout_seconds
            while True:
                try:
                    self._resolve(step.candidates, step.frame_path, 0.2)
                    present = True
                except _Unresolved:
                    present = False
                if not present or time.monotonic() > deadline:
                    return self._result(step, not present, "not shown" if not present else "still shown",
                                        "Element is not shown" if not present else "Element is still shown")
                self.page.wait_for_timeout(200)
        if a == "assert_count":
            loc = self._locator(step.candidates[0], self._scope(step.frame_path))
            n = loc.count()
            ok = str(n) == str(step.expected).strip()
            return self._result(step, ok, str(n), f"Found {n} matching element(s)")
        allow_retry = allow_retry and a != "download"     # a second click would start a second download
        deadline = time.monotonic() + step.timeout_seconds
        attempts = 0
        while True:
            attempts += 1
            loc, idx, cand, report = self._resolve(step.candidates, step.frame_path, max(0.2, deadline - time.monotonic()))
            try:
                out = self._do(step, loc)
                out.attempts, out.winning_index = attempts, idx
                out.winning_candidate = f"{cand['strategy']}:{cand['value']}"
                out.candidates_report = report
                return out
            except AssertionError as e:
                if time.monotonic() >= deadline or not allow_retry:
                    return StepOutcome(ok=False, message=str(e), actual=getattr(e, "actual", ""), attempts=attempts,
                                       winning_index=idx, winning_candidate=f"{cand['strategy']}:{cand['value']}",
                                       candidates_report=report, screenshot=self.screenshot("check-failed"))
            except Exception as e:
                if self._current != MAIN_WINDOW and self.page.is_closed() and a in ("click", "double_click", "press_key"):
                    # the action closed its own window (a dialog's Done / Save and close): that is the action working
                    return StepOutcome(ok=True, message="Done; the window closed", attempts=attempts, winning_index=idx,
                                       winning_candidate=f"{cand['strategy']}:{cand['value']}", candidates_report=report)
                diag = _explain(e)
                why = diag["text"] if diag else _clean(e)
                if not allow_retry:
                    return StepOutcome(ok=False, attempts=attempts, winning_index=idx, diagnosis=diag,
                                       message=(f"{why} — not retried because this step changes data" if a != "download" else why),
                                       candidates_report=report, screenshot=self.screenshot("error"))
                if time.monotonic() >= deadline:
                    return StepOutcome(ok=False, message=why, attempts=attempts, candidates_report=report, diagnosis=diag,
                                       screenshot=self.screenshot("error"))
            self.page.wait_for_timeout(200)

    def _do(self, step: ResolvedStep, loc) -> StepOutcome:
        a, v = step.action, step.value or ""
        if a == "click":
            loc.click(timeout=5000)
        elif a == "double_click":
            loc.dblclick(timeout=5000)
        elif a == "right_click":
            loc.click(button="right", timeout=5000)
        elif a == "scroll_into_view":
            loc.scroll_into_view_if_needed(timeout=5000)
        elif a == "drag_drop":
            try:
                dest, *_ = self._resolve(step.to_candidates, step.to_frame_path, 5.0)
            except _Unresolved as u:
                raise RuntimeError("The drop target was not found: " + "; ".join(
                    f"{r.get('strategy')}:{r.get('value')} → {r.get('matches')}" for r in u.report[:3])) from u
            loc.drag_to(dest, timeout=5000)
        elif a == "download":
            return self._download(step, loc)
        elif a == "fill":
            loc.fill(v, timeout=5000)
            if step.value_is_secret:
                self._masks.append(loc)
        elif a == "clear":
            loc.fill("", timeout=5000)
        elif a == "select":
            many = [x.strip() for x in v.split("|")] if "|" in v else []
            try:
                multiple = bool(many) and loc.evaluate("e => !!e.multiple")
            except Exception:
                multiple = False
            if multiple:                       # <select multiple>: "A|B|C" picks all three
                try:
                    loc.select_option(label=many, timeout=3000)
                except Exception:
                    loc.select_option(many, timeout=3000)
            else:
                try:
                    loc.select_option(label=v, timeout=3000)
                except Exception:
                    loc.select_option(v, timeout=3000)
        elif a == "check":
            loc.check(timeout=5000)
        elif a == "uncheck":
            loc.uncheck(timeout=5000)
        elif a == "hover":
            loc.hover(timeout=5000)
        elif a == "press_key":
            loc.press(v or "Enter", timeout=5000)
        elif a == "upload_file":
            if not self.upload_root:
                raise RuntimeError("file upload is not configured for this runner")
            root = self.upload_root.resolve()
            paths = []
            for name in [x for x in v.split("|") if x.strip()] or [v]:      # "a.pdf|b.pdf" attaches both
                path = (self.upload_root / Path(name.strip()).name).resolve()
                if not str(path).startswith(str(root)) or not path.is_file():
                    raise RuntimeError(f"upload file '{Path(name.strip()).name}' is not in the project's test files")
                paths.append(str(path))
            loc.set_input_files(paths if len(paths) > 1 else paths[0], timeout=5000)
        elif a in ("wait_visible", "assert_visible"):
            loc.wait_for(state="visible", timeout=5000)
            if a == "assert_visible":
                return self._result(step, True, "visible", "Element is visible")
        elif a == "wait_hidden":
            loc.wait_for(state="hidden", timeout=int(step.timeout_seconds * 1000))
        elif a == "assert_enabled":
            if not loc.is_enabled():
                raise _check_failed("Element is disabled", "disabled")
            return self._result(step, True, "enabled", "Element is enabled")
        elif a == "assert_text":
            actual = (loc.inner_text(timeout=5000) or "").strip()
            if not _matches(actual, step.expected or "", step.match):
                raise _check_failed(f"Text did not {_mverb(step.match)} the expected value", actual)
            return self._result(step, True, actual, "Text matched")
        elif a == "assert_value":
            actual = loc.input_value(timeout=5000)
            if not _matches(actual, step.expected or "", step.match):
                raise _check_failed(f"Field value did not {_mverb(step.match)} the expected value", actual)
            return self._result(step, True, actual, "Field value matched")
        elif a == "extract_text":
            try:
                txt = loc.input_value(timeout=2000)
            except Exception:
                txt = (loc.inner_text(timeout=5000) or "").strip()
            return StepOutcome(ok=True, message=f"Saved to {step.variable}", actual=txt[:500], extracted=txt)
        else:
            raise RuntimeError(f"action {a!r} is not supported by the browser runner")
        self._check_policy()
        if a in ("click", "double_click", "press_key", "select"):
            self._idle()
        return self._ok(step, message="Done")

    def _download(self, step: ResolvedStep, loc) -> StepOutcome:
        """Click the element and keep the file it downloads. The file is saved next to the run's evidence and
        recorded by name, size and SHA-256; it is never opened or run."""
        params = step.params or {}
        cap_mb = min(200.0, float(params.get("max_mb") or MAX_DOWNLOAD_MB))
        want = str(params.get("filename_contains") or "").strip()
        self._expect_download = True
        try:
            with self.page.expect_download(timeout=int(step.timeout_seconds * 1000)) as info:
                loc.click(timeout=5000)
            d = info.value
            name = d.suggested_filename or "download"
            if want and want.casefold() not in name.casefold():
                raise _check_failed(f"The file was named '{name[:80]}', which does not contain '{want[:80]}'", name)
            failure = d.failure()
            if failure:
                raise RuntimeError(f"The download failed: {failure}")
            self._downloads += 1
            dest = self.evidence_dir / f"download-{self._downloads:02d}-{re.sub(r'[^A-Za-z0-9._-]+', '_', name)[:80]}"
            d.save_as(str(dest))
        finally:
            self._expect_download = False
        size = dest.stat().st_size
        if size > cap_mb * 1024 * 1024:
            dest.unlink()
            raise RuntimeError(f"The file is {size / 1048576:.1f} MB, over the {cap_mb:g} MB limit for this step; it was not kept")
        sha = hashlib.sha256()
        with open(dest, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                sha.update(chunk)
        self._check_policy()
        out = self._ok(step, message=f"Downloaded {name[:80]} ({size} bytes)", actual=name)
        out.extracted = name
        out.detail = {"kind": "download", "filename": name[:200], "bytes": size, "sha256": sha.hexdigest(),
                      "saved_as": dest.name}
        return out

    def _sign_in(self, step: ResolvedStep) -> StepOutcome:
        prof = self.login_profile
        if not all(prof.get(k, {}).get("candidates") for k in ("username", "password", "submit")):
            raise RunBlocked("The environment has no sign-in field locators configured")
        password = self._password_provider() if self._password_provider else ""
        if not self.username or not password:
            raise RunBlocked("Sign-in problem: the environment has no stored test credentials for this runner")
        start = prof.get("start_path") or ""
        self._goto(urljoin(self.base_url + "/", start), 45000)
        self._check_policy()
        self._idle()
        try:
            user_loc, *_ = self._resolve(prof["username"]["candidates"], "", 20)
            user_loc.fill(self.username, timeout=5000)
            pw_loc, *_ = self._resolve(prof["password"]["candidates"], "", 10)
            pw_loc.fill(password, timeout=5000)
            self._masks.append(pw_loc)
            sub, *_ = self._resolve(prof["submit"]["candidates"], "", 10)
            sub.click(timeout=5000)
        except _Unresolved as u:
            raise RunBlocked("Sign-in problem: the sign-in page did not match the environment's sign-in profile ("
                             + "; ".join(f"{r.get('strategy')}:{r.get('value')} → {r.get('matches')}" for r in u.report[:3])
                             + ")") from u
        try:
            self.page.wait_for_load_state("domcontentloaded", timeout=30000)
        except Exception:
            pass
        self._idle(20)
        # Sign-in is confirmed when the password field has gone away.
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if not pw_loc.is_visible():
                    break
            except Exception:
                break
            self.page.wait_for_timeout(250)
        else:
            raise RunBlocked("Sign-in problem: the sign-in page was still shown after submitting (wrong credentials, "
                             "MFA or a changed sign-in page)")
        self._masks = [m for m in self._masks if m is not pw_loc]
        return StepOutcome(ok=True, message=f"Signed in as {self.username}", actual=self.page.url,
                           screenshot=self.screenshot("signed-in"))

    def _unresolved(self, step: ResolvedStep, report: List[dict]) -> StepOutcome:
        amb = [r for r in report if (r.get("visible") or 0) > 1]
        pick = self._pick_options(step, amb[0]) if amb else None
        if amb and pick:
            msg = (f"Ambiguous: '{amb[0]['strategy']}:{amb[0]['value']}' matched {amb[0]['visible']} visible elements. "
                   "QAVA never guesses between them. Pick the element the test means in Object Repository.")
        elif amb:
            msg = (f"Ambiguous: '{amb[0]['strategy']}:{amb[0]['value']}' matched {amb[0]['visible']} visible elements. "
                   "QAVA never guesses between them; make the locator more specific (e.g. anchor it to a row).")
        else:
            msg = "Element not found with any recorded locator: " + "; ".join(
                f"{r.get('strategy')}:{r.get('value')} → {r.get('matches')}" for r in report[:4])
        diag = self._diagnose_missing(step, report, bool(amb))
        if diag and not amb:
            msg = diag["text"] + " (" + msg + ")"
        out = StepOutcome(ok=False, message=msg[:600], candidates_report=report, diagnosis=diag,
                          screenshot=(pick or {}).get("screenshot") or self.screenshot("not-found"))
        out.pick = pick  # type: ignore[attr-defined]
        out.suggestion = self._rediscover(step) if not amb else None  # type: ignore[attr-defined]
        return out

    def _diagnose_missing(self, step: ResolvedStep, report: List[dict], ambiguous: bool) -> Optional[dict]:
        """Say why nothing could be used: several matches, matches that are hidden, a frame that is not
        there, a page that is not the one the step was recorded on, or simply no match."""
        try:
            if ambiguous:
                n = max((r.get("visible") or 0) for r in report)
                return {"kind": "ambiguous", "text": f"The locator matches {n} visible elements and QAVA will not guess between them"}
            hidden = [r for r in report if (r.get("matches") or 0) > 0 and not (r.get("visible") or 0)]
            if hidden:
                return {"kind": "hidden", "text": f"The element is on the page ({hidden[0]['matches']} match) but is not visible. "
                        "A menu, tab or section that should be open may still be closed"}
            why = self._frame_missing(step.frame_path)
            if why:
                return {"kind": "frame_not_found", "text": why}
            rp = step.recorded_page or {}
            cur_path = urlparse(self.page.url).path.rstrip("/") or "/"
            cur_title = " ".join((self.page.title() or "").split())
            was_path = (rp.get("path") or "").rstrip("/") or ("/" if rp.get("path") is not None and rp.get("path") != "" else "")
            was_title = " ".join(str(rp.get("title") or "").split())
            if (was_path and was_path != cur_path) or (was_title and cur_title and was_title.casefold() != cur_title.casefold()):
                return {"kind": "page_differs",
                        "text": f"This page ('{cur_title[:60]}', {cur_path[:60]}) is not the one this step was recorded on "
                                f"('{was_title[:60]}', {was_path[:60] or '/'}). The page may have changed, shown another layout, "
                                "or an earlier step led somewhere else"}
            hint = ""
            try:       # an empty custom component with no visible shadow root may be hiding a CLOSED root
                tags = self.page.evaluate("""() => [...new Set([...document.querySelectorAll('*')].filter(e => e.tagName.includes('-')
                    && !e.shadowRoot && !e.children.length && !(e.textContent || '').trim()).map(e => e.tagName.toLowerCase()))].slice(0, 3)""")
                if tags:
                    hint = (f". The page has component(s) whose inside QAVA cannot see ({', '.join(tags)}); if the element is in one "
                            "of them it is behind a closed shadow root, which the browser keeps out of reach")
            except Exception:
                pass
            return {"kind": "not_found", "text": f"None of the recorded locators matched anything on this page ({cur_path[:60]}){hint}"}
        except Exception:
            return None

    def _pick_options(self, step: ResolvedStep, amb: dict, max_options: int = 4) -> Optional[dict]:
        """For an ambiguous role locator, offer the matches as choices a person can pick from.

        Each match gets the most stable locator that finds exactly that element on the live page
        (see ``_anchor_for``), so picking one can never be a guess. The matches are numbered on a
        full-page screenshot taken now, while the page is still in the failed state.
        """
        if step.frame_path or amb.get("strategy") != "role" or ":" not in str(amb.get("value", "")):
            return None
        inner = str(amb["value"])
        scope = self._scope(step.frame_path)
        try:
            loc = self._locator(amb, scope)
            n = min(loc.count(), 12)
        except Exception:
            return None
        options: List[dict] = []
        seen = set()
        for k in range(n):
            if len(options) >= max_options:
                break
            try:
                el = loc.nth(k).element_handle()
                if el is None or not el.is_visible():
                    continue
                found = self._anchor_for(el, inner, scope)
                info = el.evaluate(_PICK_INFO_JS) or {}
            except Exception:
                continue
            if not found or found[0]["value"] in seen:
                continue
            cand, anchor, near = found
            seen.add(cand["value"])
            options.append({"index": len(options) + 1, "label": (info.get("label") or "")[:80],
                            "anchor": anchor, "near": near[:60], "candidate": cand, "rect": info.get("rect")})
        if not options:
            return None
        full = self._full_page_ok()
        self._mark([{"n": o["index"], **o["rect"]} for o in options if o.get("rect")])
        try:
            shot = self.screenshot("pick-element", full_page=full)
            w, h = self.page.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
        except Exception:
            shot, w, h = "", 0, 0
        finally:
            self._unmark()
        # rect (page pixels) and page size let the editor make the screenshot itself clickable
        return {"options": options, "screenshot": shot, "full_page": full, "page": {"width": w, "height": h}}

    def _full_page_ok(self) -> bool:
        """Browsers refuse very tall screenshots; fall back to the visible screen beyond this."""
        try:
            return self.page.evaluate("() => document.documentElement.scrollHeight") <= 12000
        except Exception:
            return False

    def _anchor_for(self, target, inner: str, scope) -> Optional[tuple]:
        """The most stable locator that finds exactly ``target`` (an element handle): ``(candidate, where, near)``.

        Tried in order, nearest container first: a container with an accessible name, an unnamed landmark
        (nav, header, footer, list...), a stable test id or id, and last "the Nth of exactly N". Each one is
        checked on the live page: it must find this very element and no other, or it is not offered.
        """
        try:
            levels = target.evaluate(_ANCESTRY_JS) or []
        except Exception:
            levels = []
        # (rank, distance, candidate, label): the best kind of anchor first, the nearest container within a kind.
        # Rank 0 a named container, 1 a page landmark, 2 a test id, 3 an id, 4 a generic unnamed container.
        tries: List[tuple] = []
        for dist, a in enumerate(levels):
            role, name = a.get("role") or "", _pick_clean(a.get("name") or "")
            if role and name:
                tries.append((0, dist, {"strategy": "landmark", "value": f"{role}:{name}::{inner}"},
                              f"in the {role} \"{name}\""))
            if role:
                tries.append((1 if role in _STRONG_LANDMARKS else 4, dist,
                              {"strategy": "landmark", "value": f"{role}::{inner}"}, f"in the {role}"))
            if a.get("test_attr"):
                tries.append((2, dist, {"strategy": "within", "value": f"[{a['test_attr']}=\"{a['test_value']}\"]::{inner}"},
                              f"in {a['test_attr']} \"{a['test_value']}\""))
            if a.get("id") and not is_dynamic_id(a["id"]):
                tries.append((3, dist, {"strategy": "within", "value": f"#{a['id']}::{inner}"}, f"in #{a['id']}"))
        tries.sort(key=lambda t: (t[0], t[1]))
        for _, _, cand, label in tries:
            if self._finds_only(cand, scope, target):
                return cand, label, ""
        # Nothing in the page's structure separates this element from the others: use its position, guarded
        # by the number of repeats so a page that gains or loses one fails instead of picking another.
        try:
            base = self._locator({"strategy": "role", "value": inner}, scope)
            total = base.count()
            for i in range(min(total, 30)):
                if scope.evaluate("([a, b]) => a === b", [base.nth(i).element_handle(), target]):
                    near = (target.evaluate(_PICK_INFO_JS) or {}).get("near") or ""
                    ordinal = {0: "1st", 1: "2nd", 2: "3rd"}.get(i, f"{i + 1}th")
                    cand = {"strategy": "nth", "value": f"{inner}::{i}/{total}"}
                    return (cand, f"{ordinal} of {total}", near) if self._finds_only(cand, scope, target) else None
        except Exception:
            return None
        return None

    def _finds_only(self, cand: dict, scope, target) -> bool:
        try:
            loc = self._locator(cand, scope)
            if loc.count() != 1:
                return False
            return bool(self.page.evaluate("([a, b]) => a === b", [loc.element_handle(), target]))
        except Exception:
            return False

    # ── live pick: the runner keeps this browser open briefly after an ambiguous failure ──
    def live_snapshot(self) -> dict:
        """A full-page screenshot of the page as it is now, and its size (the pixels a click is measured in)."""
        full = self._full_page_ok()
        shot = self.screenshot("live", full_page=full)
        try:
            w, h = self.page.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
        except Exception:
            w, h = 0, 0
        vp = self.page.viewport_size or {"width": 1280, "height": 800}
        return {"screenshot": shot, "full_page": full,
                "viewport": {"width": vp["width"], "height": vp["height"]},
                "page": {"width": w or vp["width"], "height": h or vp["height"]}}

    def live_pick(self, x: float, y: float) -> dict:
        """The element at a point of the snapshot, as a locator that finds exactly that element.

        ``x``/``y`` are page coordinates (pixels of the full-page snapshot). Returns ``{"option": {...}}`` or
        ``{"error": "..."}``. Nothing is guessed: the locator is checked on the live page and must find this
        very element, and only this one.
        """
        try:
            pt = self.page.evaluate("""([x, y]) => { const vh = window.innerHeight;
                const sy = Math.max(0, Math.min(y - vh / 2, document.documentElement.scrollHeight - vh));
                window.scrollTo(0, sy); return [x - window.scrollX, y - window.scrollY]; }""", [x, y])
            top = self.page.evaluate_handle("([x, y]) => document.elementFromPoint(x, y)", pt).as_element()
            if top is None:
                return {"error": "There is no element at that point."}
            target = top.evaluate_handle(_INTERACTIVE_JS).as_element()
            info = target.evaluate(_ELEMENT_ROLE_JS)
        except Exception:
            return {"error": "That point could not be read. Take a new snapshot and try again."}
        if info.get("secret"):
            return {"error": "Password fields are not offered."}
        role, name = info.get("role") or "", " ".join(str(info.get("name") or "").split())
        if not role or not name:
            return {"error": "That element has no role or name QAVA can use. Click a button, link or field with a label."}
        inner = f"{role}:{name}"
        found = self._anchor_for(target, inner, self.page)
        if found:
            try:
                rect = (target.evaluate(_PICK_INFO_JS) or {}).get("rect")
            except Exception:
                rect = None
            return {"option": {"index": 1, "label": name[:80], "anchor": found[1], "near": found[2][:60],
                               "candidate": found[0], "rect": rect}}
        return {"error": "QAVA could not build a locator that finds only that element. Pick another one."}

    def _mark(self, items: List[dict]) -> None:
        try:
            self.page.evaluate(_MARK_JS, items)
        except Exception:
            pass

    def _unmark(self) -> None:
        try:
            self.page.evaluate("() => document.getElementById('qava-pick-overlay')?.remove()")
        except Exception:
            pass

    def _rediscover(self, step: ResolvedStep) -> Optional[dict]:
        if step.frame_path:
            return None
        want = " ".join([step.description] + [str(c.get("value", "")).split(":", 1)[-1] for c in step.candidates])
        try:
            elements = self.page.evaluate(_REDISCOVER_JS)
        except Exception:
            return None
        scored = []
        for el in elements:
            text = el.get("label") or el.get("text") or el.get("placeholder") or el.get("title") or ""
            sim = text_similarity(want, text)
            if sim >= 0.34:
                scored.append((sim, el, text))
        scored.sort(key=lambda t: -t[0])
        if not scored or (len(scored) > 1 and scored[1][0] >= scored[0][0] - 0.05):
            return None   # nothing similar, or two equally similar elements: no suggestion rather than a guess
        sim, el, text = scored[0]
        cands = []
        if el.get("testid"):
            cands.append({"strategy": "test_id", "value": el["testid"]})
        role = el.get("role") or normalize_role(el.get("tag", ""), {"type": el.get("type", "")})
        if role and text:
            cands.append({"strategy": "role", "value": f"{role}:{text}"})
        if el.get("label"):
            cands.append({"strategy": "label", "value": el["label"]})
        if el.get("name"):
            cands.append({"strategy": "attribute", "value": f"name={el['name']}"})
        return {"candidates": cands, "confidence": round(sim, 2), "observed": el} if cands else None


def _flex(text: str):
    """A multi-word name or text, matched the way a person reads it.

    The recorder reads visible text, where two neighbouring elements ("Estimated cost" and "₹95,000") are
    separated by a space or line break; the page's own text has nothing between them. An exact string never
    matches the second form, so words may be separated by any amount of whitespace, including none. A single
    word stays an exact string.
    """
    words = str(text).split()
    if len(words) < 2:
        return text
    return re.compile(r"^\s*" + r"\s*".join(re.escape(w) for w in words) + r"\s*$")


def _by_role(scope, role: str, name: str = ""):
    r = normalize_role(role)
    if not name:
        return scope.get_by_role(r)
    n = _flex(name)
    return scope.get_by_role(r, name=n, exact=True) if isinstance(n, str) else scope.get_by_role(r, name=n)


# A container selector a "within" locator may use: [data-testid="x"] style attributes or #id, nothing else.
_WITHIN_CSS_RE = re.compile(r'^(#[A-Za-z][\w:.-]{0,79}|\[(data-testid|data-test-id|data-automation-id|id)="[\w:. -]{1,80}"\])$')

_ANCESTRY_JS = r"""(el) => {
  // Containers around the element, nearest first, with what a locator can use to tell them apart.
  const implicit = {NAV: 'navigation', HEADER: 'banner', FOOTER: 'contentinfo', ASIDE: 'complementary', MAIN: 'main',
    UL: 'list', OL: 'list', LI: 'listitem', TR: 'row', TABLE: 'table', DIALOG: 'dialog', ARTICLE: 'article',
    SECTION: 'region', FORM: 'form'};
  const needsName = new Set(['region', 'form']);      // exposed as a landmark only when they have a name
  const out = [];
  let n = el.parentElement;
  for (let i = 0; i < 9 && n && n !== document.body && n !== document.documentElement; i++, n = n.parentElement) {
    let role = (n.getAttribute('role') || implicit[n.tagName] || '').trim();
    let name = (n.getAttribute('aria-label') || '').trim();
    const by = n.getAttribute('aria-labelledby');
    if (!name && by) name = by.split(/\s+/).map((id) => (document.getElementById(id) || {}).innerText || '').join(' ').trim();
    if (needsName.has(role) && !name) role = '';
    const tattr = ['data-testid', 'data-test-id', 'data-automation-id'].find((a) => n.getAttribute(a));
    out.push({role, name: name.slice(0, 120), test_attr: tattr || '', test_value: tattr ? n.getAttribute(tattr).slice(0, 80) : '',
              id: (n.id || '').slice(0, 80)});
  }
  return out;
}"""

_STRONG_LANDMARKS = {"navigation", "banner", "contentinfo", "main", "complementary", "dialog", "search"}

_PICK_INFO_JS = r"""(el) => {
  const r = el.getBoundingClientRect();
  const label = ((el.innerText || el.getAttribute('aria-label') || el.value || '').trim().split('\n')[0] || '').slice(0, 80);
  // The nearest words around the element that are not its own label: how a person tells repeats apart.
  let near = '', n = el.parentElement;
  for (let i = 0; i < 8 && n && n !== document.body && !near; i++, n = n.parentElement) {
    const t = ((n.innerText || '').trim().split('\n').map((x) => x.trim()).find((x) => x && x !== label) || '');
    if (t) near = t.length > 50 ? t.slice(0, 50).trim() + '…' : t;
  }
  return {label, near, rect: {x: r.left + window.scrollX, y: r.top + window.scrollY, width: r.width, height: r.height}};
}"""

_MARK_JS = r"""(items) => {
  document.getElementById('qava-pick-overlay')?.remove();
  const wrap = document.createElement('div');
  wrap.id = 'qava-pick-overlay';
  wrap.style.cssText = 'position:absolute;left:0;top:0;width:0;height:0;pointer-events:none;z-index:2147483647';
  for (const it of items) {
    const box = document.createElement('div');
    box.style.cssText = `position:absolute;left:${it.x}px;top:${it.y}px;width:${it.width}px;height:${it.height}px;` +
      'outline:3px solid #ea1b3d;background:rgba(234,27,61,.08)';
    const tag = document.createElement('div');
    tag.textContent = String(it.n);
    tag.style.cssText = `position:absolute;left:${it.x}px;top:${Math.max(0, it.y - 16)}px;background:#ea1b3d;color:#fff;` +
      'font:700 14px sans-serif;padding:1px 7px;border-radius:10px';
    wrap.append(box, tag);
  }
  document.body.append(wrap);
}"""

_INTERACTIVE_JS = r"""(el) => el.closest('a[href],button,input,select,textarea,summary,[role=button],[role=link],' +
  '[role=menuitem],[role=tab],[role=option],[role=checkbox],[role=radio],[role=combobox],[role=textbox]') || el"""

_ELEMENT_ROLE_JS = r"""(el) => {
  const tag = el.tagName.toLowerCase();
  const type = (el.getAttribute('type') || '').toLowerCase();
  const isBtn = tag === 'button' || (tag === 'input' && ['button', 'submit', 'reset'].includes(type));
  let role = (el.getAttribute('role') || '').trim();
  if (!role) {
    if (tag === 'a' && el.hasAttribute('href')) role = 'link';
    else if (isBtn) role = 'button';
    else if (tag === 'select') role = 'combobox';
    else if (tag === 'textarea') role = 'textbox';
    else if (tag === 'input' && type === 'checkbox') role = 'checkbox';
    else if (tag === 'input' && type === 'radio') role = 'radio';
    else if (tag === 'input') role = 'textbox';
  }
  let name = (el.getAttribute('aria-label') || '').trim();
  if (!name && el.labels && el.labels.length) name = (el.labels[0].innerText || '').trim();
  if (!name) {
    const own = (el.innerText || (tag === 'input' && isBtn ? el.value : '') || el.getAttribute('placeholder') || el.getAttribute('title') || '').trim();
    name = (own.split('\n')[0] || '').slice(0, 80);
  }
  return {role, name, secret: tag === 'input' && type === 'password'};
}"""


def _pick_clean(text: str) -> str:
    """Anchor names go into a ``role:name::inner`` locator, so ``::`` must not appear in them."""
    return " ".join(str(text).replace("::", " ").split())


class _Unresolved(Exception):
    def __init__(self, report: List[dict]):
        super().__init__("unresolved")
        self.report = report


def _check_failed(msg: str, actual: str) -> AssertionError:
    e = AssertionError(msg)
    e.actual = actual  # type: ignore[attr-defined]
    return e


def _matches(actual: str, expected: str, mode: str) -> bool:
    # Line breaks and runs of spaces in the page's text are not part of what a person reads ("Estimated cost" and
    # "₹95,000" are two elements, so the page text has a line break where the recording has a space).
    a, e = " ".join((actual or "").split()), " ".join((expected or "").split())
    if mode == "contains":
        return e.casefold() in a.casefold()
    if mode == "regex":
        try:
            return re.search((expected or "").strip(), (actual or "").strip()) is not None or re.search(e, a) is not None
        except re.error:
            return False
    return a == e


def _mverb(mode: str) -> str:
    return {"contains": "contain", "regex": "match"}.get(mode, "equal")


_SCROLL_JS = r"""(el, a) => {
  const t = el || document.scrollingElement || document.documentElement;
  const h = el ? el.clientHeight : window.innerHeight;
  const px = a[1] || Math.round(h * 0.8);
  if (a[0] === 'top') t.scrollTop = 0;
  else if (a[0] === 'bottom') t.scrollTop = t.scrollHeight;
  else t.scrollTop += (a[0] === 'down' ? px : -px);
  return Math.round(t.scrollTop);
}"""


def _explain(e: Exception) -> Optional[dict]:
    """Turn a Playwright action error into the plain reason: covered, hidden, disabled, replaced."""
    t = str(e)
    if "intercepts pointer events" in t:
        m = re.search(r"-\s*(<[^\n]{0,110}?)\s*(?:>[^\n]*)?intercepts pointer events", t)
        who = f" ({m.group(1)[:90]}...)" if m else ""
        return {"kind": "covered", "text": "Another element is covering the target and would take the click"
                + who + ". A dialog, overlay or loading spinner is probably still showing"}
    if "element is not enabled" in t:
        return {"kind": "disabled", "text": "The element is on the page but disabled, so it cannot be used yet"}
    if "element is not visible" in t or ("waiting for element to be visible" in t and "Timeout" in t):
        return {"kind": "hidden", "text": "The element is on the page but not visible, so it cannot be used"}
    if "not attached to the DOM" in t or "detached" in t.lower():
        return {"kind": "replaced", "text": "The page replaced the element while the step was running"}
    if "outside of the viewport" in t:
        return {"kind": "offscreen", "text": "The element is outside the visible area and could not be scrolled into view"}
    return None


def _clean(e: Exception) -> str:
    msg = str(e).split("\n")[0]
    return f"{type(e).__name__}: {msg}"[:400]


def browser_self_test(browser: str = "chromium", headless: Optional[bool] = None) -> dict:
    """Launch a real browser on this machine, render a page, run script in it and
    close it. This is the runner's health: nothing here is inferred from the
    runner merely being up. Also reports which browser engines are installed."""
    t0 = time.monotonic()
    hl = headless if headless is not None else os.environ.get("STUDIO_HEADLESS", "true").lower() != "false"
    out: dict = {"browser": browser, "headless": hl, "ok": False, "installed": {}}
    pw = br = None
    try:
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        for engine in ("chromium", "firefox", "webkit"):
            try:
                out["installed"][engine] = os.path.exists(getattr(pw, engine).executable_path)
            except Exception:
                out["installed"][engine] = False
        br = getattr(pw, browser).launch(headless=hl)
        out["version"] = br.version
        page = br.new_page()
        page.set_content("<title>QAVA runner check</title><p id='qava'>ready</p>")
        if page.evaluate("document.getElementById('qava').textContent") != "ready":
            raise RuntimeError("the browser did not render the test page")
        page.close()
        out["ok"] = True
    except ImportError:
        out["error"] = "Playwright is not installed on this runner (pip install -r requirements-worker.txt)"
    except Exception as e:
        msg = (str(e).strip().splitlines() or [type(e).__name__])[0][:300]
        if "Executable doesn't exist" in str(e):
            msg = f"{browser} is not installed on this runner (python -m playwright install {browser})"
        out["error"] = msg
    finally:
        for fn in ((br.close if br else None), (pw.stop if pw else None)):
            try:
                if fn:
                    fn()
            except Exception:
                pass
    out["launch_ms"] = int((time.monotonic() - t0) * 1000)
    out["checked_at"] = time.time()
    return out


