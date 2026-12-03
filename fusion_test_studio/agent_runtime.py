"""Thread-affine command runtime for Playwright's synchronous API.

Python threads can't be forcibly killed, so a genuinely wedged Playwright call
(a true hang, not an error) can never be interrupted from the outside. The
design here doesn't try to un-stick it -- it stops routing new work to a
worker that has proven itself stuck. Every call is tagged with the
"generation" of the worker it was queued against; if a caller's wait times
out, the worker checks whether that generation is still the active one and,
if so, replaces it -- a fresh queue/thread/ManagedRecorderAgent is swapped in
atomically, so every *subsequent* call is served immediately. The stuck
thread (and its now-orphaned browser instance) is abandoned rather than
allowed to block the whole app forever. A single wedged call now costs one
abandoned thread, not a permanent outage.
"""

import queue
import threading
import time
from concurrent.futures import Future, TimeoutError as FutureTimeoutError
from typing import Any, Optional
from .browser_agent import ManagedRecorderAgent

MAX_QUEUE_DEPTH = 25


class WorkerBusyError(RuntimeError):
    """Raised when the worker's queue is at capacity -- callers should treat
    this as a 503 "retry shortly", never as a request-level failure."""


class RecorderWorker:
    def __init__(self):
        self._lock = threading.Lock()
        self._generation = 0
        self._last_error: Optional[str] = None
        self._last_error_at: Optional[float] = None
        self._commands: "queue.Queue" = None
        self._thread: Optional[threading.Thread] = None
        self._spawn_generation()

    def _spawn_generation(self):
        commands = queue.Queue(maxsize=MAX_QUEUE_DEPTH)
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._commands = commands
        thread = threading.Thread(
            target=self._loop,
            args=(commands, generation),
            name=f"infobeans-recorder-{generation}",
            daemon=True,
        )
        with self._lock:
            self._thread = thread
        thread.start()

    def _loop(self, commands: "queue.Queue", generation: int):
        agent = ManagedRecorderAgent()
        while True:
            command, args, kwargs, future = commands.get()
            if command == "shutdown":
                agent.close()
                future.set_result(True)
                return
            try:
                future.set_result(getattr(agent, command)(*args, **kwargs))
            except BaseException as exc:
                future.set_exception(exc)

    def call(self, command: str, *args: Any, timeout: int = 120, **kwargs: Any):
        with self._lock:
            commands = self._commands
            generation = self._generation
        future = Future()
        try:
            commands.put_nowait((command, args, kwargs, future))
        except queue.Full as _err:
            raise WorkerBusyError(
                f"the recorder worker is at capacity ({MAX_QUEUE_DEPTH} queued commands); try again shortly"
            ) from _err
        try:
            return future.result(timeout=timeout)
        except FutureTimeoutError:
            self._on_stuck(generation, command)
            raise

    def _on_stuck(self, generation: int, command: str):
        replaced = False
        with self._lock:
            if generation == self._generation:
                self._last_error = f"generation {generation}'s '{command}' call exceeded its timeout and was replaced"
                self._last_error_at = time.time()
                replaced = True
        if replaced:
            self._spawn_generation()

    def status_snapshot(self):
        with self._lock:
            return {
                "generation": self._generation,
                "queue_depth": self._commands.qsize(),
                "last_error": self._last_error,
                "last_error_at": self._last_error_at,
            }
