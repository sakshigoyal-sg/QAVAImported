"""Opt-in acceptance test for the actual unpacked Chrome extension."""

import json
import os
import sqlite3
import tempfile
import unittest
import urllib.request
from pathlib import Path

# The server this suite drives is started externally (dev_server.sh by
# convention), which now requires FUSION_STUDIO_API_KEYS -- dev_server.sh's
# own default dev key ("dev-local-key:admin:dev-user") is used here too, so
# `RUN_EXTENSION_TESTS=true` keeps working against the standard dev launcher
# with no extra setup. Override via FUSION_STUDIO_TEST_API_KEY if the server
# under test was started with a different key.
_TEST_API_KEY = os.environ.get("FUSION_STUDIO_TEST_API_KEY", "dev-local-key")
_AUTH_HEADERS = {"Authorization": f"Bearer {_TEST_API_KEY}"}


def _get(url, timeout=5):
    return urllib.request.urlopen(urllib.request.Request(url, headers=_AUTH_HEADERS), timeout=timeout)


@unittest.skipUnless(os.environ.get("RUN_EXTENSION_TESTS") == "true", "extension runtime test is opt-in")
class ExtensionRuntimeTests(unittest.TestCase):
    def test_real_extension_pairs_records_and_returns_draft(self):
        from playwright.sync_api import sync_playwright

        title = "Extension runtime acceptance"
        db_path = os.environ.get("FUSION_STUDIO_DB", str(Path(tempfile.gettempdir()) / "fusion-test-studio.db"))
        with sqlite3.connect(db_path) as conn:
            stale_recordings = [
                row[0] for row in conn.execute("SELECT id FROM extension_recordings WHERE name=?", (title,))
            ]
            for recording_id in stale_recordings:
                conn.execute("DELETE FROM extension_events WHERE recording_id=?", (recording_id,))
            conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
            conn.execute("DELETE FROM cases WHERE title=? AND project='workspace-project'", (title,))
        request = urllib.request.Request(
            "http://127.0.0.1:8090/api/extension/pairings",
            data=json.dumps({"project": "workspace-project"}).encode(),
            headers={"Content-Type": "application/json", **_AUTH_HEADERS},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            pairing = json.load(response)
        extension = str((Path(__file__).parents[1] / "browser_extension").resolve())

        def cleanup():
            with sqlite3.connect(db_path) as conn:
                recording_ids = [
                    row[0] for row in conn.execute("SELECT id FROM extension_recordings WHERE name=?", (title,))
                ]
                for recording_id in recording_ids:
                    conn.execute("DELETE FROM extension_events WHERE recording_id=?", (recording_id,))
                conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
                conn.execute("DELETE FROM extension_pairings WHERE id=?", (pairing["pairing_id"],))
                conn.execute("DELETE FROM cases WHERE title=? AND project='workspace-project'", (title,))

        self.addCleanup(cleanup)
        with tempfile.TemporaryDirectory() as profile, sync_playwright() as runtime:
            context = runtime.chromium.launch_persistent_context(
                profile,
                headless=False,
                args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
            )
            # Pre-seed the Studio page's stored API key so it never shows its
            # sign-in dialog during this suite -- matches dev_server.sh's
            # default dev key set at the top of this file.
            context.add_init_script(f"try{{localStorage.setItem('fts_api_key','{_TEST_API_KEY}')}}catch(e){{}}")
            try:
                worker = (
                    context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
                )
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
                target.locator("#__infobeans-recorder-overlay").wait_for(state="visible")
                self.assertIn("captured", target.locator("#__infobeans-recorder-overlay").inner_text())
                target.locator("a").click()
                target.locator("#__infobeans-recorder-overlay").wait_for(state="visible")
                target.locator("#__infobeans-recorder-overlay [data-rec-action='finish']").click()
                target.get_by_text("Recording saved", exact=True).wait_for()
                self.assertIn(
                    "Test Manager › Automated Tests › TC-", target.locator("#__infobeans-recorder-overlay").inner_text()
                )
                with _get("http://127.0.0.1:8090/api/cases?project=workspace-project") as response:
                    cases = json.load(response)
                created = [item for item in cases if item["title"] == title]
                self.assertEqual(len(created), 1)
                self.assertEqual(created[0]["status"], "DRAFT")
                self.assertIn("source:browser-extension", created[0]["tags"])
                page_count = len(context.pages)
                target.get_by_role("button", name="Open saved test").click()
                context.wait_for_event("page") if len(context.pages) == page_count else None
                studio = context.pages[-1]
                studio.wait_for_load_state("domcontentloaded")
                self.assertIn(f"case={created[0]['id']}", studio.url)
                studio.locator("#reviewDialog[open]").wait_for()
            finally:
                context.close()

    def test_undo_last_action_and_recording_badge(self):
        """Covers the 2026-09 recording-UX hardening: the toolbar badge
        reflects recording state, and Undo last removes a still-buffered
        (not yet flushed) captured event without touching anything already
        saved server-side."""
        from playwright.sync_api import sync_playwright

        title = "Undo and badge acceptance"
        db_path = os.environ.get("FUSION_STUDIO_DB", str(Path(tempfile.gettempdir()) / "fusion-test-studio.db"))
        with sqlite3.connect(db_path) as conn:
            conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
        request = urllib.request.Request(
            "http://127.0.0.1:8090/api/extension/pairings",
            data=json.dumps({"project": "workspace-project"}).encode(),
            headers={"Content-Type": "application/json", **_AUTH_HEADERS},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            pairing = json.load(response)
        extension = str((Path(__file__).parents[1] / "browser_extension").resolve())

        def cleanup():
            with sqlite3.connect(db_path) as conn:
                recording_ids = [
                    row[0] for row in conn.execute("SELECT id FROM extension_recordings WHERE name=?", (title,))
                ]
                for recording_id in recording_ids:
                    conn.execute("DELETE FROM extension_events WHERE recording_id=?", (recording_id,))
                conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
                conn.execute("DELETE FROM extension_pairings WHERE id=?", (pairing["pairing_id"],))
                conn.execute("DELETE FROM cases WHERE title=? AND project='workspace-project'", (title,))

        self.addCleanup(cleanup)
        with tempfile.TemporaryDirectory() as profile, sync_playwright() as runtime:
            context = runtime.chromium.launch_persistent_context(
                profile,
                headless=False,
                args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
            )
            # Pre-seed the Studio page's stored API key so it never shows its
            # sign-in dialog during this suite -- matches dev_server.sh's
            # default dev key set at the top of this file.
            context.add_init_script(f"try{{localStorage.setItem('fts_api_key','{_TEST_API_KEY}')}}catch(e){{}}")
            try:
                worker = (
                    context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
                )
                extension_id = worker.url.split("/")[2]
                self.assertEqual(
                    worker.evaluate("chrome.action.getBadgeText({})"),
                    "",
                    "badge must be empty before any recording starts",
                )
                popup = context.new_page()
                popup.goto(f"chrome-extension://{extension_id}/popup.html")
                popup.locator("#code").fill(pairing["pairing_code"])
                popup.locator("#pairButton").click()
                popup.locator("#project").get_by_text("Workspace: workspace-project", exact=True).wait_for()
                target = context.new_page()
                target.goto("https://example.com", wait_until="domcontentloaded")
                popup.locator("#name").fill(title)
                popup.locator("#start").click()
                popup.wait_for_timeout(1500)
                self.assertEqual(
                    worker.evaluate("chrome.action.getBadgeText({})"),
                    "REC",
                    "badge must show REC while a recording is active",
                )
                target.bring_to_front()
                target.locator("#__infobeans-recorder-overlay").wait_for(state="visible")
                # A plain in-page button (rather than the page's real link) avoids
                # a real navigation, which would itself add extra captured NAVIGATE
                # events and make the "exactly one click captured" assertion below
                # depend on example.com's page structure rather than this feature.
                target.evaluate(
                    "() => { const b = document.createElement('button'); b.id = '__undo_test_btn'; b.textContent = 'Test action'; document.body.appendChild(b); }"
                )
                target.locator("#__undo_test_btn").click()
                target.locator("#__infobeans-recorder-overlay [data-rec-action='undo']").wait_for(state="visible")
                # The initial auto-captured page-load NAVIGATE event plus this click.
                self.assertIn("2 action", target.locator("#__infobeans-recorder-overlay").inner_text())
                target.locator("#__infobeans-recorder-overlay [data-rec-action='undo']").click()
                target.locator("#__infobeans-recorder-overlay").get_by_text("1 action captured", exact=True).wait_for()
                target.locator("#__infobeans-recorder-overlay [data-rec-action='finish']").click()
                target.get_by_text("Recording saved", exact=True).wait_for()
                self.assertEqual(
                    worker.evaluate("chrome.action.getBadgeText({})"),
                    "",
                    "badge must clear once the recording finishes",
                )
                with _get("http://127.0.0.1:8090/api/cases?project=workspace-project") as response:
                    cases = json.load(response)
                created = [item for item in cases if item["title"] == title]
                self.assertEqual(len(created), 1)
                click_steps = [step for step in created[0]["flow"]["steps"] if step["action"] == "CLICK"]
                self.assertEqual(click_steps, [], "the undone click must never have reached the server as a step")
            finally:
                context.close()

    def test_recorder_overlay_drag_position_persists_per_origin(self):
        """The overlay must stay draggable across re-renders (it re-renders
        on every captured event, which rebuilds its header element) and the
        dragged position must survive a reload on the same origin."""
        from playwright.sync_api import sync_playwright

        title = "Overlay drag acceptance"
        db_path = os.environ.get("FUSION_STUDIO_DB", str(Path(tempfile.gettempdir()) / "fusion-test-studio.db"))
        with sqlite3.connect(db_path) as conn:
            conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
        request = urllib.request.Request(
            "http://127.0.0.1:8090/api/extension/pairings",
            data=json.dumps({"project": "workspace-project"}).encode(),
            headers={"Content-Type": "application/json", **_AUTH_HEADERS},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            pairing = json.load(response)
        extension = str((Path(__file__).parents[1] / "browser_extension").resolve())

        def cleanup():
            with sqlite3.connect(db_path) as conn:
                recording_ids = [
                    row[0] for row in conn.execute("SELECT id FROM extension_recordings WHERE name=?", (title,))
                ]
                for recording_id in recording_ids:
                    conn.execute("DELETE FROM extension_events WHERE recording_id=?", (recording_id,))
                conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
                conn.execute("DELETE FROM extension_pairings WHERE id=?", (pairing["pairing_id"],))
                conn.execute("DELETE FROM cases WHERE title=? AND project='workspace-project'", (title,))

        self.addCleanup(cleanup)
        with tempfile.TemporaryDirectory() as profile, sync_playwright() as runtime:
            context = runtime.chromium.launch_persistent_context(
                profile,
                headless=False,
                args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
            )
            # Pre-seed the Studio page's stored API key so it never shows its
            # sign-in dialog during this suite -- matches dev_server.sh's
            # default dev key set at the top of this file.
            context.add_init_script(f"try{{localStorage.setItem('fts_api_key','{_TEST_API_KEY}')}}catch(e){{}}")
            try:
                worker = (
                    context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
                )
                extension_id = worker.url.split("/")[2]
                popup = context.new_page()
                popup.goto(f"chrome-extension://{extension_id}/popup.html")
                popup.locator("#code").fill(pairing["pairing_code"])
                popup.locator("#pairButton").click()
                popup.locator("#project").get_by_text("Workspace: workspace-project", exact=True).wait_for()
                target = context.new_page()
                target.goto("https://example.com", wait_until="domcontentloaded")
                popup.locator("#name").fill(title)
                popup.locator("#start").click()
                # Give the post-navigate CAPTURE_NAVIGATION round trip time to
                # re-render the overlay at least once before dragging -- this is
                # exactly the re-render that previously silently detached drag.
                popup.wait_for_timeout(1500)
                target.bring_to_front()
                overlay = target.locator("#__infobeans-recorder-overlay")
                overlay.wait_for(state="visible")
                before = overlay.bounding_box()
                head = target.locator("#__infobeans-recorder-overlay .ib-rec-head").bounding_box()
                target.mouse.move(head["x"] + head["width"] / 2, head["y"] + head["height"] / 2)
                target.mouse.down()
                target.mouse.move(200, 150, steps=10)
                target.mouse.up()
                target.wait_for_timeout(300)
                after = overlay.bounding_box()
                self.assertNotEqual((before["x"], before["y"]), (after["x"], after["y"]))
                target.reload(wait_until="domcontentloaded")
                target.wait_for_timeout(1500)
                overlay_reloaded = target.locator("#__infobeans-recorder-overlay")
                overlay_reloaded.wait_for(state="visible")
                reloaded = overlay_reloaded.bounding_box()
                self.assertAlmostEqual(reloaded["x"], after["x"], delta=2)
                self.assertAlmostEqual(reloaded["y"], after["y"], delta=2)
            finally:
                context.close()

    def test_live_action_preview_shows_readable_text_and_escapes_page_content(self):
        """The overlay now shows the last few captured actions in readable
        form (was: only a running count, per the recording-UX review). The
        preview text comes straight from page-authored element labels, so it
        must be HTML-escaped rather than trusted -- confirmed via a real
        element whose accessible name contains markup."""
        from playwright.sync_api import sync_playwright

        title = "Live preview acceptance"
        db_path = os.environ.get("FUSION_STUDIO_DB", str(Path(tempfile.gettempdir()) / "fusion-test-studio.db"))
        with sqlite3.connect(db_path) as conn:
            conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
        request = urllib.request.Request(
            "http://127.0.0.1:8090/api/extension/pairings",
            data=json.dumps({"project": "workspace-project"}).encode(),
            headers={"Content-Type": "application/json", **_AUTH_HEADERS},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            pairing = json.load(response)
        extension = str((Path(__file__).parents[1] / "browser_extension").resolve())

        def cleanup():
            with sqlite3.connect(db_path) as conn:
                recording_ids = [
                    row[0] for row in conn.execute("SELECT id FROM extension_recordings WHERE name=?", (title,))
                ]
                for recording_id in recording_ids:
                    conn.execute("DELETE FROM extension_events WHERE recording_id=?", (recording_id,))
                conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
                conn.execute("DELETE FROM extension_pairings WHERE id=?", (pairing["pairing_id"],))
                conn.execute("DELETE FROM cases WHERE title=? AND project='workspace-project'", (title,))

        self.addCleanup(cleanup)
        with tempfile.TemporaryDirectory() as profile, sync_playwright() as runtime:
            context = runtime.chromium.launch_persistent_context(
                profile,
                headless=False,
                args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
            )
            # Pre-seed the Studio page's stored API key so it never shows its
            # sign-in dialog during this suite -- matches dev_server.sh's
            # default dev key set at the top of this file.
            context.add_init_script(f"try{{localStorage.setItem('fts_api_key','{_TEST_API_KEY}')}}catch(e){{}}")
            try:
                worker = (
                    context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
                )
                extension_id = worker.url.split("/")[2]
                popup = context.new_page()
                popup.goto(f"chrome-extension://{extension_id}/popup.html")
                popup.locator("#code").fill(pairing["pairing_code"])
                popup.locator("#pairButton").click()
                popup.locator("#project").get_by_text("Workspace: workspace-project", exact=True).wait_for()
                target = context.new_page()
                target.goto("https://example.com", wait_until="domcontentloaded")
                popup.locator("#name").fill(title)
                popup.locator("#start").click()
                popup.wait_for_timeout(1500)
                target.bring_to_front()
                target.locator("#__infobeans-recorder-overlay").wait_for(state="visible")
                self.assertIn(
                    "Navigate to example.com",
                    target.locator("#__infobeans-recorder-overlay .ib-rec-recent").inner_text(),
                )
                # A button whose accessible name contains HTML-significant
                # characters must render as literal text, never markup.
                target.evaluate("""() => {
                    const b = document.createElement('button');
                    b.id = '__preview_test_btn';
                    b.textContent = '<b>Bold</b> & "quoted"';
                    document.body.appendChild(b);
                }""")
                target.locator("#__preview_test_btn").click()
                target.locator("#__infobeans-recorder-overlay .ib-rec-recent").get_by_text(
                    'Select <b>Bold</b> & "quoted"', exact=False
                ).wait_for()
                recent_html = target.locator("#__infobeans-recorder-overlay .ib-rec-recent").inner_html()
                self.assertNotIn("<b>Bold</b>", recent_html)
                self.assertIn("&lt;b&gt;Bold&lt;/b&gt;", recent_html)
            finally:
                context.close()

    def test_native_drag_and_drop_is_captured_and_a_cancelled_drag_sends_nothing(self):
        """Covers the drag-and-drop capture unit: a real dragstart->drop
        sequence on a native-draggable element must be captured as one
        DRAG_AND_DROP step carrying both source and target locators, and a
        cancelled drag (dragstart -> dragend, no drop) must send nothing --
        fail-closed, not a half-formed event."""
        from playwright.sync_api import sync_playwright

        title = "Drag and drop acceptance"
        db_path = os.environ.get("FUSION_STUDIO_DB", str(Path(tempfile.gettempdir()) / "fusion-test-studio.db"))
        with sqlite3.connect(db_path) as conn:
            conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
        request = urllib.request.Request(
            "http://127.0.0.1:8090/api/extension/pairings",
            data=json.dumps({"project": "workspace-project"}).encode(),
            headers={"Content-Type": "application/json", **_AUTH_HEADERS},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            pairing = json.load(response)
        extension = str((Path(__file__).parents[1] / "browser_extension").resolve())

        def cleanup():
            with sqlite3.connect(db_path) as conn:
                recording_ids = [
                    row[0] for row in conn.execute("SELECT id FROM extension_recordings WHERE name=?", (title,))
                ]
                for recording_id in recording_ids:
                    conn.execute("DELETE FROM extension_events WHERE recording_id=?", (recording_id,))
                conn.execute("DELETE FROM extension_recordings WHERE name=?", (title,))
                conn.execute("DELETE FROM extension_pairings WHERE id=?", (pairing["pairing_id"],))
                conn.execute("DELETE FROM cases WHERE title=? AND project='workspace-project'", (title,))

        self.addCleanup(cleanup)
        with tempfile.TemporaryDirectory() as profile, sync_playwright() as runtime:
            context = runtime.chromium.launch_persistent_context(
                profile,
                headless=False,
                args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
            )
            # Pre-seed the Studio page's stored API key so it never shows its
            # sign-in dialog during this suite -- matches dev_server.sh's
            # default dev key set at the top of this file.
            context.add_init_script(f"try{{localStorage.setItem('fts_api_key','{_TEST_API_KEY}')}}catch(e){{}}")
            try:
                worker = (
                    context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
                )
                extension_id = worker.url.split("/")[2]
                popup = context.new_page()
                popup.goto(f"chrome-extension://{extension_id}/popup.html")
                popup.locator("#code").fill(pairing["pairing_code"])
                popup.locator("#pairButton").click()
                popup.locator("#project").get_by_text("Workspace: workspace-project", exact=True).wait_for()
                target = context.new_page()
                target.goto("https://example.com", wait_until="domcontentloaded")
                popup.locator("#name").fill(title)
                popup.locator("#start").click()
                popup.wait_for_timeout(1500)
                target.bring_to_front()
                target.locator("#__infobeans-recorder-overlay").wait_for(state="visible")
                target.evaluate("""() => {
                    const source = document.createElement('div');
                    source.id = '__drag_source'; source.draggable = true; source.textContent = 'Card 1';
                    document.body.appendChild(source);
                    const dest = document.createElement('div');
                    dest.id = '__drag_dest'; dest.setAttribute('data-testid', 'column-in-progress');
                    dest.textContent = 'In Progress'; dest.style.minHeight = '40px';
                    document.body.appendChild(dest);
                    dest.addEventListener('dragover', e => e.preventDefault());
                }""")
                before_count = target.locator("#__infobeans-recorder-overlay").inner_text()
                # A cancelled drag (dragstart -> dragend, no drop) must send
                # nothing -- dispatched directly for deterministic control
                # over the no-drop path, which a real OS-level drag can't
                # reliably reproduce headfully in CI.
                target.evaluate("""() => {
                    const source = document.getElementById('__drag_source');
                    source.dispatchEvent(new DragEvent('dragstart', {bubbles: true, cancelable: true, composed: true}));
                    source.dispatchEvent(new DragEvent('dragend', {bubbles: true, cancelable: true, composed: true}));
                }""")
                target.wait_for_timeout(300)
                self.assertEqual(
                    target.locator("#__infobeans-recorder-overlay").inner_text(),
                    before_count,
                    "a cancelled drag (no drop) must not be captured",
                )
                target.locator("#__drag_source").drag_to(target.locator("#__drag_dest"))
                target.locator("#__infobeans-recorder-overlay .ib-rec-recent").get_by_text(
                    "Drag Card 1 to In Progress", exact=False
                ).wait_for()
                target.locator("#__infobeans-recorder-overlay [data-rec-action='finish']").click()
                target.get_by_text("Recording saved", exact=True).wait_for()
                with _get("http://127.0.0.1:8090/api/cases?project=workspace-project") as response:
                    cases = json.load(response)
                created = [item for item in cases if item["title"] == title]
                self.assertEqual(len(created), 1)
                drag_steps = [step for step in created[0]["flow"]["steps"] if step["action"] == "DRAG_AND_DROP"]
                self.assertEqual(len(drag_steps), 1)
                self.assertTrue(drag_steps[0]["target_locator_candidates"])
            finally:
                context.close()


if __name__ == "__main__":
    unittest.main()
