"""Self-contained in-memory token-bucket rate limiter.

Mirrors the main portal's RATE_LIMIT_RPM concept, scoped to this module --
no shared Redis dependency, since this is a single-process app by design
(the RecorderWorker itself only makes sense with exactly one process). Keyed
by the authenticated actor's API key when present, falling back to the
client's remote address for the handful of pre-auth routes (extension
pairing status/claim).
"""

import os
import threading
import time
from typing import Dict, Tuple

RATE_LIMIT_RPM = int(os.environ.get("FUSION_STUDIO_RATE_LIMIT_RPM", "120"))
_WINDOW_SECONDS = 60.0


class _Bucket:
    __slots__ = ("tokens", "updated_at")

    def __init__(self, tokens: float, updated_at: float):
        self.tokens = tokens
        self.updated_at = updated_at


class RateLimiter:
    def __init__(self, rpm: int = RATE_LIMIT_RPM):
        self.rpm = rpm
        self._buckets: Dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> Tuple[bool, int]:
        """Returns (allowed, retry_after_seconds). A disabled limiter
        (rpm <= 0) always allows -- an explicit opt-out, not a silent one."""
        if self.rpm <= 0:
            return True, 0
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = self._buckets[key] = _Bucket(tokens=float(self.rpm), updated_at=now)
            elapsed = now - bucket.updated_at
            bucket.tokens = min(float(self.rpm), bucket.tokens + elapsed * (self.rpm / _WINDOW_SECONDS))
            bucket.updated_at = now
            if bucket.tokens >= 1.0:
                bucket.tokens -= 1.0
                return True, 0
            retry_after = max(1, int((1.0 - bucket.tokens) * (_WINDOW_SECONDS / self.rpm)))
            return False, retry_after
