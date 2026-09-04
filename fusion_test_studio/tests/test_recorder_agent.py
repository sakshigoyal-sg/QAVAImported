import os
import unittest

from fusion_test_studio.browser_agent import CAPTURE_SCRIPT, ManagedRecorderAgent


@unittest.skipUnless(os.environ.get("RUN_PLAYWRIGHT_TESTS") == "true", "managed recorder test is opt-in")
class RecorderAgentTests(unittest.TestCase):
    def test_browser_actions_become_secret_safe_draft_steps(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start("session-e2e", "project-a", "https://example.com", ["example.com"], headless=True)
            agent._page.set_content(
                '<label>Supplier<input aria-label="Supplier"></label>'
                '<label>Password<input type="password" aria-label="Password"></label>'
                '<button data-testid="submit-po">Submit</button>'
            )
            agent._page.evaluate(CAPTURE_SCRIPT)
            agent._page.get_by_label("Supplier").fill("Synthetic Supplier")
            agent._page.get_by_label("Supplier").press("Tab")
            agent._page.get_by_label("Password").fill("NeverPersistThis")
            agent._page.get_by_label("Password").press("Tab")
            agent._page.get_by_role("button", name="Submit").click()
            agent._page.wait_for_timeout(100)
            flow = agent.finish("session-e2e", "Create PO", "SCM", "Procurement", "P2P")
            serialized = str(flow.to_dict())
            self.assertGreaterEqual(len(flow.steps), 3)
            self.assertNotIn("NeverPersistThis", serialized)
            self.assertIn("Synthetic Supplier", serialized)
            self.assertEqual(flow.project_ref, "project-a")
        finally:
            agent.close()

    def test_wrong_session_cannot_finish_recording(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start("session-a", "project-a", "https://example.com", ["example.com"], headless=True)
            with self.assertRaises(RuntimeError):
                agent.finish("session-b", "Flow", "SCM", "Orders", "O2C")
        finally:
            agent.close()

    def test_finish_is_safe_after_blocked_navigation(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start("session-policy", "project-a", "https://example.com", ["example.com"], headless=True)
            agent._page.set_content('<button aria-label="Save">Save</button>')
            agent._page.evaluate(CAPTURE_SCRIPT)
            agent._page.get_by_role("button", name="Save").click()
            with self.assertRaises(Exception):
                agent._page.goto("https://example.org/not-approved")
            self.assertEqual(agent.policy_violations[0]["type"], "UNAUTHORIZED_MAIN_FRAME_NAVIGATION")
            self.assertEqual(agent.policy_violations[0]["host"], "example.org")
            flow = agent.finish("session-policy", "Safe finish", "SCM", "Orders", "O2C")
            self.assertGreaterEqual(len(flow.steps), 1)
        finally:
            agent.close()

    def test_www_and_apex_redirect_hosts_can_both_be_approved(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start(
                "session-hosts", "project-a", "https://example.com",
                ["example.com", "www.example.com"], headless=True,
            )
            agent._guard_url("https://www.example.com/redirected")
            agent._guard_url("https://example.com/final")
            agent.close()
        finally:
            agent.close()
