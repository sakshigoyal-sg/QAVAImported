"""Unit tests for the enterprise-hardening pass pieces that don't need a
real browser or the FastAPI app: the flow step-count cap, evidence
retention/pruning, and the rate limiter's token-bucket behavior."""

import os
import tempfile
import time
import unittest

from fusion_test_studio.contracts import ContractError, FlowDefinition, MAX_STEPS_PER_FLOW
from fusion_test_studio.normalizer import normalize_events
from fusion_test_studio.ratelimit import RateLimiter
from fusion_test_studio.tests.test_tm0 import event


class FlowStepCapTests(unittest.TestCase):
    def test_a_flow_within_the_cap_validates(self):
        steps = normalize_events([event(seq=i) for i in range(1, MAX_STEPS_PER_FLOW + 1)])
        flow = FlowDefinition(
            "flow-cap-ok", "At the cap", 1, "project-1", "SCM", "Procurement", "P2P", "REDWOOD", steps
        )
        flow.validate()  # must not raise

    def test_a_flow_beyond_the_cap_is_rejected(self):
        steps = normalize_events([event(seq=i) for i in range(1, MAX_STEPS_PER_FLOW + 2)])
        flow = FlowDefinition(
            "flow-cap-over", "Over the cap", 1, "project-1", "SCM", "Procurement", "P2P", "REDWOOD", steps
        )
        with self.assertRaises(ContractError):
            flow.validate()


class EvidenceRetentionTests(unittest.TestCase):
    def test_prune_evidence_deletes_only_directories_past_the_retention_window(self):
        import fusion_test_studio.browser_agent as browser_agent

        root = tempfile.mkdtemp(prefix="fts-evidence-retention-")
        original_root = browser_agent.EVIDENCE_ROOT
        browser_agent.EVIDENCE_ROOT = root
        try:
            old_dir = os.path.join(root, "old-run")
            new_dir = os.path.join(root, "new-run")
            os.makedirs(old_dir)
            os.makedirs(new_dir)
            with open(os.path.join(old_dir, "step_001.png"), "wb") as f:
                f.write(b"x")
            with open(os.path.join(new_dir, "step_001.png"), "wb") as f:
                f.write(b"x")
            old_time = time.time() - 40 * 86400
            os.utime(os.path.join(old_dir, "step_001.png"), (old_time, old_time))
            os.utime(old_dir, (old_time, old_time))

            result = browser_agent.prune_evidence(retention_days=30)

            self.assertIn("old-run", result["deleted"])
            self.assertIn("new-run", result["kept"])
            self.assertFalse(os.path.isdir(old_dir))
            self.assertTrue(os.path.isdir(new_dir))
        finally:
            browser_agent.EVIDENCE_ROOT = original_root

    def test_prune_evidence_is_a_no_op_and_never_raises_when_the_root_does_not_exist(self):
        import fusion_test_studio.browser_agent as browser_agent

        original_root = browser_agent.EVIDENCE_ROOT
        browser_agent.EVIDENCE_ROOT = os.path.join(tempfile.gettempdir(), "fts-evidence-root-that-does-not-exist")
        try:
            result = browser_agent.prune_evidence(retention_days=30)
            self.assertEqual(result["deleted"], [])
            self.assertEqual(result["errors"], [])
        finally:
            browser_agent.EVIDENCE_ROOT = original_root


class RateLimiterTests(unittest.TestCase):
    def test_allows_up_to_the_configured_burst_then_rejects(self):
        limiter = RateLimiter(rpm=2)
        allowed_first, _ = limiter.allow("actor-a")
        allowed_second, _ = limiter.allow("actor-a")
        allowed_third, retry_after = limiter.allow("actor-a")
        self.assertTrue(allowed_first)
        self.assertTrue(allowed_second)
        self.assertFalse(allowed_third)
        self.assertGreater(retry_after, 0)

    def test_different_keys_have_independent_buckets(self):
        limiter = RateLimiter(rpm=1)
        allowed_a, _ = limiter.allow("actor-a")
        allowed_b, _ = limiter.allow("actor-b")
        self.assertTrue(allowed_a)
        self.assertTrue(allowed_b)

    def test_a_non_positive_rpm_disables_the_limiter_explicitly(self):
        limiter = RateLimiter(rpm=0)
        for _ in range(50):
            allowed, _ = limiter.allow("actor-a")
            self.assertTrue(allowed)


if __name__ == "__main__":
    unittest.main()
