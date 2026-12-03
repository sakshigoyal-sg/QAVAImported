"""
Redis hybrid memory layer — sits alongside AgentMemory (JSON).

Feature flag: ENABLE_REDIS=true (default: false)
TTL:          REDIS_TTL_SECONDS (default: 86400 = 24h)
URL:          REDIS_URL (default: redis://localhost:6379)
Keys:         <env>:agent:state:global | <env>:agent:state:project:<id>

This module is a pure ADD-ON. If Redis is unavailable or the flag is off,
all operations are silent no-ops and AgentMemory (JSON) continues unchanged.

Usage (from AgentMemory._save / _load), always with the memory's namespace:
    from agent.redis_memory import redis_layer
    redis_layer.push_state(self._state, "project:685")
    state = redis_layer.pull_state("project:685")   # None if not available
"""
from __future__ import annotations

import json
import logging
import os
from core.env import env_value
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)

_ENABLED = os.environ.get("ENABLE_REDIS", "false").lower() in ("1", "true", "yes")
_REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379")
_TTL = int(os.environ.get("REDIS_TTL_SECONDS", 86400))
_ENV_PREFIX = os.environ.get("REDIS_KEY_PREFIX") or env_value("development")[:4]  # explicit REDIS_KEY_PREFIX wins
_KEY = f"{_ENV_PREFIX}:agent:state"
_NAMESPACE_RE = re.compile(r"^(global|project:[1-9][0-9]{0,17})$")


class _RedisLayer:
    """Wraps redis-py with lazy init and transparent fallback."""

    def __init__(self) -> None:
        self._client: Optional[Any] = None
        self._available: bool = False
        if _ENABLED:
            self._init()

    def _init(self) -> None:
        try:
            import redis  # type: ignore
            r = redis.from_url(_REDIS_URL, decode_responses=True, socket_connect_timeout=2)
            r.ping()
            self._client = r
            self._available = True
            logger.info("[RedisMemory] Connected to %s (key=%s TTL=%ds)", _REDIS_URL, _KEY, _TTL)
        except Exception as exc:
            logger.warning("[RedisMemory] Unavailable — falling back to JSON only. Reason: %s", exc)
            self._available = False

    # ── Public API ─────────────────────────────────────────────────────────
    #
    # Every read and write names its namespace ("global" or "project:<id>", see
    # agent/memory.py::MemoryScope) and lands on its own key, so one project's
    # snapshot can never be pulled into another namespace. The pre-isolation
    # single key (<env>:agent:state) is no longer read or written; it simply
    # expires with its TTL. The old unscoped set_key/get_key helpers (zero
    # callers) were removed rather than left as an unscoped side door.

    @staticmethod
    def key_for(namespace: str) -> str:
        """Redis key of one memory namespace. Raises ValueError for anything that is
        not exactly "global" or "project:<positive integer>"."""
        if not isinstance(namespace, str) or not _NAMESPACE_RE.match(namespace):
            raise ValueError(f"invalid agent memory namespace: {namespace!r}")
        return f"{_KEY}:{namespace}"

    def push_state(self, state: dict, namespace: str) -> None:
        """Write one namespace's state to Redis with TTL. Silent no-op if unavailable."""
        key = self.key_for(namespace)
        if not self._available or self._client is None:
            return
        try:
            payload = json.dumps(state, default=str)
            self._client.setex(key, _TTL, payload)
            logger.debug("[RedisMemory] State pushed to %s (%d bytes)", key, len(payload))
        except Exception as exc:
            logger.warning("[RedisMemory] push_state(%s) failed: %s", namespace, exc)

    def pull_state(self, namespace: str) -> Optional[dict]:
        """Read one namespace's state. None if unavailable, missing or not an object."""
        key = self.key_for(namespace)
        if not self._available or self._client is None:
            return None
        try:
            raw = self._client.get(key)
            if raw is None:
                return None
            state = json.loads(raw)
            if not isinstance(state, dict):
                return None
            logger.info("[RedisMemory] State %s loaded from Redis", namespace)
            return state
        except Exception as exc:
            logger.warning("[RedisMemory] pull_state(%s) failed: %s", namespace, exc)
            return None

    @property
    def is_available(self) -> bool:
        return self._available


# ── Singleton ──────────────────────────────────────────────────────────────────
redis_layer = _RedisLayer()
