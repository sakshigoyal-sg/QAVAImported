"""Whitebox tests for RecorderWorker's backpressure and stuck-call resilience.

Deliberately does not touch Playwright/a real browser -- these tests exercise
the queue/generation mechanics themselves via a fake, injectable "agent" (a
test-only subclass overriding _loop), which is the only seam RecorderWorker
offers since its real _loop always constructs its own ManagedRecorderAgent.
"""

import queue
import time
import unittest
from concurrent.futures import Future, TimeoutError as FutureTimeoutError

from fusion_test_studio.agent_runtime import RecorderWorker, WorkerBusyError


class _StuckAgent:
    def slow(self, seconds):
        time.sleep(seconds)
        return "should never be observed by a caller that already timed out"

    def fast(self):
        return "ok"


class _TestableWorker(RecorderWorker):
    """Same generation/backpressure machinery as the real worker, but the
    loop drives a tiny fake agent instead of ManagedRecorderAgent -- keeps
    this test fast and independent of a real browser."""

    def _loop(self, commands, generation):
        agent = _StuckAgent()
        while True:
            command, args, kwargs, future = commands.get()
            if command == "shutdown":
                future.set_result(True)
                return
            try:
                future.set_result(getattr(agent, command)(*args, **kwargs))
            except BaseException as exc:
                future.set_exception(exc)


class RecorderWorkerTests(unittest.TestCase):
    def test_a_full_queue_raises_worker_busy_error_not_an_unbounded_wait(self):
        worker = RecorderWorker()
        fake_queue = queue.Queue(maxsize=1)
        fake_queue.put(("noop", (), {}, Future()))  # occupies the only slot
        with worker._lock:
            worker._commands = fake_queue
        with self.assertRaises(WorkerBusyError):
            worker.call("status", timeout=1)

    def test_a_call_that_exceeds_its_timeout_replaces_the_generation_so_the_next_call_is_served(self):
        worker = _TestableWorker()
        generation_before = worker.status_snapshot()["generation"]
        with self.assertRaises(FutureTimeoutError):
            worker.call("slow", 5, timeout=0.2)
        snapshot = worker.status_snapshot()
        self.assertEqual(snapshot["generation"], generation_before + 1)
        self.assertIsNotNone(snapshot["last_error"])
        # The next call is served by the fresh generation immediately --
        # it does not queue behind the abandoned, still-sleeping thread.
        self.assertEqual(worker.call("fast", timeout=2), "ok")

    def test_a_second_timeout_against_the_same_already_replaced_generation_does_not_double_replace(self):
        worker = _TestableWorker()
        with self.assertRaises(FutureTimeoutError):
            worker.call("slow", 5, timeout=0.1)
        generation_after_first = worker.status_snapshot()["generation"]
        # Simulate a second caller that had queued against the now-stuck
        # generation before it was replaced -- its own timeout must not
        # spawn yet another generation on top of the already-healthy one.
        worker._on_stuck(generation_after_first - 1, "slow")
        self.assertEqual(worker.status_snapshot()["generation"], generation_after_first)


if __name__ == "__main__":
    unittest.main()
