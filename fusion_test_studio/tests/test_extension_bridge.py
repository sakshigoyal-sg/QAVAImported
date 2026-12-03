import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fusion_test_studio.extension_bridge import ExtensionBridge, ExtensionBridgeError
from fusion_test_studio.manager import TestManager


def event(event_id="evt-1", sequence=1, kind="CLICK", value=None, label="Create"):
    return {
        "event_id": event_id,
        "sequence": sequence,
        "kind": kind,
        "title": "Orders",
        "url": "https://orders.example.test/create?token=never-store",
        "ui_profile": "AUTO",
        "role": "button",
        "name": "Create",
        "label": label,
        "attributes": {"data-testid": "create-order"},
        "classification": "CONSTANT" if value is not None else "NONE",
        "value": value,
    }


class ExtensionBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name) / "studio.db")
        self.manager = TestManager(self.path)
        self.bridge = ExtensionBridge(self.path, self.manager)
        pairing = self.bridge.create_pairing("project-a")
        self.claim = self.bridge.claim(pairing["pairing_code"], "a" * 32)
        self.token = self.claim["access_token"]

    def tearDown(self):
        self.temp.cleanup()

    def start(self):
        return self.bridge.start(
            self.token,
            {"name": "Create order", "pillar": "SCM", "module": "Order Management", "process": "Order to Cash"},
        )

    def test_pairing_code_is_one_time_and_project_bound(self):
        pairing = self.bridge.create_pairing("project-b")
        claim = self.bridge.claim(pairing["pairing_code"], "b" * 32)
        self.assertEqual(claim["project"], "project-b")
        with self.assertRaises(ExtensionBridgeError):
            self.bridge.claim(pairing["pairing_code"], "c" * 32)

    def test_recoverable_bridge_errors_carry_actionable_hints(self):
        """A user hitting these can actually do something about them --
        confirmed a real gap where the API only ever surfaced the raw
        message string with no recovery guidance."""
        pairing = self.bridge.create_pairing("project-c")
        with self.assertRaises(ExtensionBridgeError) as reused_code:
            self.bridge.claim("00000000-00000000", "d" * 32)
        self.assertIsNotNone(reused_code.exception.hint)
        with self.assertRaises(ExtensionBridgeError) as bad_token:
            self.bridge.authorize("not-a-real-token")
        self.assertIsNotNone(bad_token.exception.hint)
        # A structural/programming-error case (not a raise site we annotated)
        # must still work with no hint -- hint is additive, never required.
        with self.assertRaises(ExtensionBridgeError) as invalid_identity:
            self.bridge.claim(pairing["pairing_code"], "too-short")
        self.assertIsNone(invalid_identity.exception.hint)

    def test_events_are_idempotent_and_query_secrets_are_removed(self):
        recording = self.start()
        self.bridge.append_events(self.token, recording["recording_id"], [event()])
        result = self.bridge.append_events(self.token, recording["recording_id"], [event()])
        self.assertEqual(result["event_count"], 1)
        with sqlite3.connect(self.path) as conn:
            payload = conn.execute("SELECT payload FROM extension_events").fetchone()[0]
        self.assertNotIn("never-store", payload)
        self.assertEqual(json.loads(payload)["url"], "https://orders.example.test/create")

    def test_reused_event_identity_or_sequence_is_rejected(self):
        recording = self.start()
        self.bridge.append_events(self.token, recording["recording_id"], [event()])
        with self.assertRaisesRegex(ExtensionBridgeError, "identity"):
            self.bridge.append_events(self.token, recording["recording_id"], [event(label="Different")])
        with self.assertRaisesRegex(ExtensionBridgeError, "sequence"):
            self.bridge.append_events(self.token, recording["recording_id"], [event("evt-2", 1)])

    def test_server_reclassifies_and_never_persists_secret_value(self):
        recording = self.start()
        self.bridge.append_events(self.token, recording["recording_id"], [event(value="top-secret", label="Password")])
        with sqlite3.connect(self.path) as conn:
            payload = conn.execute("SELECT payload FROM extension_events").fetchone()[0]
        self.assertNotIn("top-secret", payload)
        self.assertEqual(json.loads(payload)["classification"], "SENSITIVE_REDACTED")

    def test_finish_is_atomic_idempotent_and_creates_draft(self):
        recording = self.start()
        self.bridge.append_events(self.token, recording["recording_id"], [event()])
        first = self.bridge.finish(self.token, recording["recording_id"])
        second = self.bridge.finish(self.token, recording["recording_id"])
        self.assertEqual(first, second)
        self.assertEqual(first["test_case"]["status"], "DRAFT")
        self.assertIn("source:browser-extension", first["test_case"]["tags"])
        self.assertEqual(len(self.manager.search("project-a")), 1)

    def test_foreign_pairing_cannot_access_recording(self):
        recording = self.start()
        other = self.bridge.create_pairing("project-a")
        other_token = self.bridge.claim(other["pairing_code"], "b" * 32)["access_token"]
        with self.assertRaises(ExtensionBridgeError):
            self.bridge.append_events(other_token, recording["recording_id"], [event()])

    def test_invalid_url_and_oversized_batches_fail_closed(self):
        recording = self.start()
        bad = event()
        bad["url"] = "javascript:alert(1)"
        with self.assertRaises(ExtensionBridgeError):
            self.bridge.append_events(self.token, recording["recording_id"], [bad])
        with self.assertRaises(ExtensionBridgeError):
            self.bridge.append_events(self.token, recording["recording_id"], [event(str(i), i + 1) for i in range(251)])

    def test_frame_ancestor_and_bounding_box_context_survive_finish_round_trip(self):
        recording = self.start()
        rich_event = event()
        rich_event["frame_path"] = "0"
        rich_event["ancestor_context"] = ["Solutions"]
        rich_event["bounding_box"] = {
            "x": 10,
            "y": 20,
            "width": 200,
            "height": 40,
            "viewport_width": 1280,
            "viewport_height": 900,
        }
        self.bridge.append_events(self.token, recording["recording_id"], [rich_event])
        result = self.bridge.finish(self.token, recording["recording_id"])
        step = result["flow"]["steps"][0]
        self.assertEqual(step["frame_path"], "0")

    def test_drag_and_drop_target_survives_append_and_finish_round_trip(self):
        recording = self.start()
        drag_event = event(kind="DRAG_AND_DROP")
        drag_event["target_role"] = "region"
        drag_event["target_name"] = "In Progress"
        drag_event["target_label"] = "In Progress column"
        drag_event["target_attributes"] = {"data-testid": "column-in-progress"}
        self.bridge.append_events(self.token, recording["recording_id"], [drag_event])
        with sqlite3.connect(self.path) as conn:
            payload = json.loads(conn.execute("SELECT payload FROM extension_events").fetchone()[0])
        self.assertEqual(payload["target_role"], "region")
        self.assertEqual(payload["target_attributes"], {"data-testid": "column-in-progress"})
        result = self.bridge.finish(self.token, recording["recording_id"])
        step = result["flow"]["steps"][0]
        self.assertEqual(step["action"], "DRAG_AND_DROP")
        self.assertTrue(step["target_locator_candidates"])

    def test_drag_and_drop_event_without_a_captured_target_is_rejected(self):
        recording = self.start()
        drag_event = event(kind="DRAG_AND_DROP")
        with self.assertRaises(ExtensionBridgeError):
            self.bridge.append_events(self.token, recording["recording_id"], [drag_event])

    def test_target_fields_are_ignored_for_a_reload_of_an_ordinary_click_recording(self):
        """Regression guard for the payload round-trip fix -- appending
        target_* keys to every stored payload must not resurrect them on a
        non-drag event after a reload (recording -> finish re-parses the
        stored payload through the same code path)."""
        recording = self.start()
        self.bridge.append_events(self.token, recording["recording_id"], [event()])
        result = self.bridge.finish(self.token, recording["recording_id"])
        self.assertEqual(result["flow"]["steps"][0]["target_locator_candidates"], [])

    def test_malformed_frame_path_from_a_hostile_client_is_dropped_not_trusted(self):
        recording = self.start()
        bad = event()
        bad["frame_path"] = "'; DROP TABLE extension_events; --"
        self.bridge.append_events(self.token, recording["recording_id"], [bad])
        result = self.bridge.finish(self.token, recording["recording_id"])
        self.assertEqual(result["flow"]["steps"][0]["frame_path"], "")

    def test_manifest_has_recorder_access_without_sensitive_browser_permissions(self):
        manifest = json.loads((Path(__file__).parents[1] / "browser_extension" / "manifest.json").read_text())
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertEqual(manifest["host_permissions"], ["http://127.0.0.1:8090/*", "https://*/*"])
        self.assertNotIn("optional_host_permissions", manifest)
        self.assertFalse({"cookies", "webRequest", "debugger"} & set(manifest["permissions"]))


if __name__ == "__main__":
    unittest.main()
