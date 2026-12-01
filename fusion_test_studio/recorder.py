"""Recorder service boundary. Browser transport is replaceable and optional."""

from typing import Dict
from .contracts import FlowDefinition, RecordingEvent
from .normalizer import normalize_events
from .security import validate_recording_url
from .session import RecordingSession


class RecorderService:
    def __init__(self):
        self.sessions: Dict[str, RecordingSession] = {}

    def create(self, session_id, project_ref, start_url, allowed_hosts):
        host = validate_recording_url(start_url, allowed_hosts)
        s = RecordingSession(session_id, project_ref, host)
        s.start()
        self.sessions[session_id] = s
        return s

    def capture(self, session_id, event: RecordingEvent):
        self.sessions[session_id].append(event)

    def finish(self, session_id, name, pillar, module, process, tags=None):
        s = self.sessions[session_id]
        steps = normalize_events(s.finish())
        return FlowDefinition(
            "FLOW-" + session_id, name, 1, s.project_ref, pillar, module, process, "AUTO", steps, tags or []
        )


class PlaywrightTransport:
    """Managed-browser adapter; imported lazily so contract tests need no browser."""

    def __init__(self, headless=False):
        self.headless = headless
        self._playwright = None
        self.browser = None

    def launch(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError("Install playwright and its Chromium runtime for browser recording") from exc
        self._playwright = sync_playwright().start()
        self.browser = self._playwright.chromium.launch(headless=self.headless)
        return self.browser

    def close(self):
        if self.browser:
            self.browser.close()
        if self._playwright:
            self._playwright.stop()
