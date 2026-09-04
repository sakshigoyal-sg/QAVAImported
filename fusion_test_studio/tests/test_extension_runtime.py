"""Opt-in acceptance test for the actual unpacked Chrome extension."""
import json
import os
import sqlite3
import tempfile
import unittest
import urllib.request
from pathlib import Path


@unittest.skipUnless(os.environ.get("RUN_EXTENSION_TESTS") == "true", "extension runtime test is opt-in")
class ExtensionRuntimeTests(unittest.TestCase):
    def test_real_extension_pairs_records_and_returns_draft(self):
        from playwright.sync_api import sync_playwright

        title = "Extension runtime acceptance"
        db_path = os.environ.get("FUSION_STUDIO_DB", str(Path(tempfile.gettempdir()) / "fusion-test-studio.db"))
        with sqlite3.connect(db_path) as conn:
            stale_recordings = [row[0] for row in conn.execute("SELECT id FROM extension_recordings WHERE name=?", (title,))]
            for recording_id in stale_recordings:
                conn.execute("DELETE FROM extension_events WHERE recording_id=?", (recording_id,))
            conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
            conn.execute("DELETE FROM cases WHERE title=? AND project='workspace-project'", (title,))
        request = urllib.request.Request(
            "http://127.0.0.1:8090/api/extension/pairings",
            data=json.dumps({"project": "workspace-project"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            pairing = json.load(response)
        extension = str((Path(__file__).parents[1] / "browser_extension").resolve())
        def cleanup():
            with sqlite3.connect(db_path) as conn:
                recording_ids = [row[0] for row in conn.execute("SELECT id FROM extension_recordings WHERE name=?", (title,))]
                for recording_id in recording_ids:
                    conn.execute("DELETE FROM extension_events WHERE recording_id=?", (recording_id,))
                conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
                conn.execute("DELETE FROM extension_pairings WHERE id=?", (pairing["pairing_id"],))
                conn.execute("DELETE FROM cases WHERE title=? AND project='workspace-project'", (title,))
        self.addCleanup(cleanup)
        with tempfile.TemporaryDirectory() as profile, sync_playwright() as runtime:
            context = runtime.chromium.launch_persistent_context(
                profile, headless=False,
                args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
            )
            try:
                worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
                extension_id = worker.url.split("/")[2]
                popup = context.new_page()
                popup.goto(f"chrome-extension://{extension_id}/popup.html")
                popup.locator("#code").fill(pairing["pairing_code"])
                popup.locator("#pairButton").click()
                popup.locator("#project").get_by_text("Workspace: workspace-project", exact=True).wait_for()
                self.assertIn("workspace-project", popup.locator("#project").inner_text())
                target = context.new_page()
                target.goto("https://example.com", wait_until="domcontentloaded")
                popup.locator("#name").fill(title)
                popup.locator("#start").click()
                popup.wait_for_timeout(1500)
                self.assertFalse(popup.locator("#finish").is_hidden(), popup.locator("#status").inner_text())
                target.bring_to_front()
                target.locator("a").click()
                target.wait_for_timeout(300)
                popup.locator("#finish").click()
                popup.locator("#status").get_by_text("Draft", exact=False).wait_for()
                with urllib.request.urlopen("http://127.0.0.1:8090/api/cases?project=workspace-project", timeout=5) as response:
                    cases = json.load(response)
                created = [item for item in cases if item["title"] == title]
                self.assertEqual(len(created), 1)
                self.assertEqual(created[0]["status"], "DRAFT")
                self.assertIn("source:browser-extension", created[0]["tags"])
            finally:
                context.close()


if __name__ == "__main__":
    unittest.main()
