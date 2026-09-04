"""Thread-affine command runtime for Playwright's synchronous API."""
import queue
import threading
from concurrent.futures import Future
from typing import Any
from .browser_agent import ManagedRecorderAgent


class RecorderWorker:
    def __init__(self):
        self._commands = queue.Queue()
        self._thread = threading.Thread(target=self._loop, name="infobeans-recorder", daemon=True)
        self._thread.start()

    def _loop(self):
        agent = ManagedRecorderAgent()
        while True:
            command, args, kwargs, future = self._commands.get()
            if command == "shutdown":
                agent.close(); future.set_result(True); return
            try:
                future.set_result(getattr(agent, command)(*args, **kwargs))
            except BaseException as exc:
                future.set_exception(exc)

    def call(self, command: str, *args: Any, timeout: int = 120, **kwargs: Any):
        future = Future()
        self._commands.put((command, args, kwargs, future))
        return future.result(timeout=timeout)

