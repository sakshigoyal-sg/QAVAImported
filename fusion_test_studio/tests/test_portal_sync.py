import time
import unittest
from fusion_test_studio.portal_sync import PairingContext, PortalSyncClient, PortalSyncError, build_recording_delivery


def pairing(project=7, token="t" * 40):
    return PairingContext("session-1", project, "http://127.0.0.1:8000", token, int(time.time()) + 300, "TEST", "TC-1")


class PortalSyncTests(unittest.TestCase):
    def test_pull_and_push_remain_project_bound(self):
        calls = []

        def transport(method, url, headers, body):
            calls.append((method, url, headers, body))
            return {"status": "DRAFT_CREATED", "test_case_id": "TC-1", "flow_version_id": 8}

        p = pairing()
        client = PortalSyncClient(p, transport)
        client.pull_context()
        delivery = build_recording_delivery(p, {"steps": []}, {"title": "Recorded"}, b"k" * 32, "delivery-1")
        result = client.push_draft(delivery)
        self.assertEqual(result["status"], "DRAFT_CREATED")
        self.assertTrue(all("session-1" in call[1] for call in calls))
        self.assertTrue(all(call[2]["Authorization"].startswith("Bearer ") for call in calls))

    def test_cross_project_delivery_is_rejected_before_transport(self):
        client = PortalSyncClient(pairing(), lambda *args: self.fail("transport must not run"))
        delivery = build_recording_delivery(pairing(project=8), {}, {}, b"k" * 32)
        with self.assertRaises(PortalSyncError):
            client.push_draft(delivery)

    def test_expired_pairing_rejected(self):
        expired = PairingContext("s", 1, "https://portal.example.com", "x" * 32, 1, "TEST")
        with self.assertRaises(PortalSyncError):
            expired.validate()

    def test_remote_http_portal_rejected(self):
        bad = PairingContext("s", 1, "http://portal.example.com", "x" * 32, int(time.time()) + 10, "TEST")
        with self.assertRaises(PortalSyncError):
            bad.validate()

    def test_delivery_is_draft_only_and_stable_for_retry(self):
        first = build_recording_delivery(pairing(), {"steps": [1]}, {"title": "T"}, b"k" * 32, "same")
        second = build_recording_delivery(pairing(), {"steps": [1]}, {"title": "T"}, b"k" * 32, "same")
        self.assertEqual(first, second)
        self.assertEqual(first["import_disposition"], "DRAFT_ONLY")
