import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PortalBridgeTests(unittest.TestCase):
    def test_bridge_does_not_call_local_api_cross_origin(self):
        source = (ROOT / "portal_bridge" / "record-test-entry.js").read_text()
        self.assertNotIn("fetch(", source)
        self.assertIn("127.0.0.1:8090/?action=record", source)

    def test_ui_never_sends_an_authorization_allowlist(self):
        source = (ROOT / "static" / "studio.js").read_text()
        self.assertNotIn("allowed_hosts", source)
        self.assertIn("status:draft", source)
        self.assertIn("/approve", source)

    def test_no_inline_event_handlers(self):
        markup = (ROOT / "static" / "index.html").read_text().casefold()
        self.assertNotIn("onclick=", markup)
        self.assertNotIn("onchange=", markup)

    def test_all_visible_workspace_primary_actions_are_wired(self):
        source = (ROOT / "static" / "studio.js").read_text()
        for action in ("cases", "suites", "plans", "automation", "runs", "reports"):
            self.assertIn(f"{action}:", source)
        self.assertIn("openWorkspaceAction(currentView)", source)
