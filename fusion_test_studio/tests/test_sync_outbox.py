import tempfile
import unittest
from fusion_test_studio.sync_outbox import SyncOutbox


class SyncOutboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.outbox = SyncOutbox(self.tmp.name + "/outbox.db")
        self.delivery = {"delivery_id": "delivery-1", "project_id": 7, "payload": "draft"}

    def tearDown(self):
        self.tmp.cleanup()

    def test_failed_delivery_remains_retryable_with_same_id(self):
        self.outbox.enqueue(self.delivery)
        self.outbox.flush(lambda payload: (_ for _ in ()).throw(ConnectionError()))
        pending = self.outbox.pending()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["attempt_count"], 1)
        result = self.outbox.flush(lambda payload: {"status": "DRAFT_CREATED", "test_case_id": "TC-1"})
        self.assertEqual(result[0]["test_case_id"], "TC-1")
        self.assertEqual(self.outbox.pending(), [])

    def test_same_delivery_is_idempotently_enqueued(self):
        self.outbox.enqueue(self.delivery)
        self.outbox.enqueue(self.delivery)
        self.assertEqual(len(self.outbox.pending()), 1)

    def test_changed_payload_cannot_reuse_delivery_id(self):
        self.outbox.enqueue(self.delivery)
        with self.assertRaises(ValueError):
            self.outbox.enqueue({**self.delivery, "payload": "changed"})
