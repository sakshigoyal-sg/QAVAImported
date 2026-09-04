import os
import unittest


@unittest.skipUnless(os.environ.get("RUN_PLAYWRIGHT_TESTS") == "true", "managed browser test is opt-in")
class BrowserRuntimeTests(unittest.TestCase):
    def test_managed_chromium_interaction_and_evidence(self):
        from fusion_test_studio.browser_check import check_browser_runtime
        result = check_browser_runtime()
        self.assertTrue(result["ready"])
        self.assertTrue(result["screenshot_capture"])
        self.assertEqual(result["accessibility_locator"], "label+role")

