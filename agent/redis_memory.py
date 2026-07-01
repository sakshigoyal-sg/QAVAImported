"""
Redis hybrid memory layer — sits alongside AgentMemory (JSON).

Feature flag: ENABLE_REDIS=true (default: false)
TTL:          REDIS_TTL_SECONDS (default: 86400 = 24h)
URL:          REDIS_URL (default: redis://localhost:6379)
Key prefix:   dev:agent:* | prod:agent:*  (driven by ENV setting)

This module is a pure ADD-ON. If Redis is unavailable or the flag is off,
all operations are silent no-ops and AgentMemory (JSON) continues unchanged.

Usage (from AgentMemory._save):
    from agent.redis_memory import redis_layer
    redis_layer.push_state(self._state)

Usage (on startup load):
    state = redis_layer.pull_state()   # None if not available
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)

_ENABLED = os.environ.get("ENABLE_REDIS", "false").lower() in ("1", "true", "yes")
_REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379")
_TTL = int(os.environ.get("REDIS_TTL_SECONDS", 86400))
_ENV_PREFIX = os.environ.get("ENV", "development")[:4]  # "dev:" or "prod:"
_KEY = f"{_ENV_PREFIX}:agent:state"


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

    def push_state(self, state: dict) -> None:
        """Write full agent state to Redis with TTL. Silent no-op if unavailable."""
        if not self._available or self._client is None:
            return
        try:
            self._client.setex(_KEY, _TTL, json.dumps(state, default=str))
            logger.debug("[RedisMemory] State pushed (%d bytes)", len(json.dumps(state, default=str)))
        except Exception as exc:
            logger.warning("[RedisMemory] push_state failed: %s", exc)

    def pull_state(self) -> Optional[dict]:
        """Read agent state from Redis. Returns None if not available or key missing."""
        if not self._available or self._client is None:
            return None
        try:
            raw = self._client.get(_KEY)
            if raw is None:
                return None
            state = json.loads(raw)
            logger.info("[RedisMemory] State loaded from Redis (TTL remaining: %ds)",
                        self._client.ttl(_KEY))
            return state
        except Exception as exc:
            logger.warning("[RedisMemory] pull_state failed: %s", exc)
            return None

    def set_key(self, key: str, value: Any) -> None:
        """Write a single scoped key. No-op if unavailable."""
        if not self._available or self._client is None:
            return
        full_key = f"{_ENV_PREFIX}:agent:{key}"
        try:
            self._client.setex(full_key, _TTL, json.dumps(value, default=str))
        except Exception as exc:
            logger.warning("[RedisMemory] set_key(%s) failed: %s", key, exc)

    def get_key(self, key: str) -> Optional[Any]:
        """Read a single scoped key. Returns None if unavailable or missing."""
        if not self._available or self._client is None:
            return None
        full_key = f"{_ENV_PREFIX}:agent:{key}"
        try:
            raw = self._client.get(full_key)
            return json.loads(raw) if raw else None
        except Exception as exc:
            logger.warning("[RedisMemory] get_key(%s) failed: %s", key, exc)
            return None

    @property
    def is_available(self) -> bool:
        return self._available


# ── Singleton ──────────────────────────────────────────────────────────────────
redis_layer = _RedisLayer()
