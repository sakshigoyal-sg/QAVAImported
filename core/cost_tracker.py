"""
Lightweight cost tracker — in-memory, no external dependencies.

Tracks:
  - tokens per request  (hard-fail if > max_tokens_per_request)
  - daily USD cost      (hard-fail if > max_daily_cost_usd)
  - requests per minute (hard-fail if > rate_limit_rpm)

Resets daily cost at UTC midnight automatically.
Feature flag: always active when imported (settings control limits).

Usage (call BEFORE LLM invocation):
    from core.cost_tracker import cost_tracker, CostLimitError
    try:
        cost_tracker.pre_flight(provider="anthropic", estimated_tokens=4000)
    except CostLimitError as e:
        raise HTTPException(429, str(e))

    # After call completes, record actual usage:
    cost_tracker.record(provider="anthropic", tokens_used=3821)
"""
from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from typing import Deque

logger = logging.getLogger(__name__)


class CostLimitError(RuntimeError):
    """Raised when a cost/rate limit would be breached."""


# ── Per-provider token cost (USD per 1 000 tokens, blended input+output estimate) ──
_COST_PER_1K: dict[str, float] = {
    "anthropic": 0.006,   # claude-sonnet-4 blended (default switched from Opus 2026-07-11)
    "openai":    0.010,
    "gemini":    0.002,
    "groq":      0.001,
    "openrouter":0.002,
    "togetherai":0.002,
    "cerebras":  0.001,
    "oci":       0.005,
}
_DEFAULT_COST_PER_1K = 0.010
# Prompt-cache billing multipliers relative to the base input price (Anthropic).
_CACHE_READ_WEIGHT = 0.1
_CACHE_WRITE_WEIGHT = 1.25


class CostTracker:
    """Thread-safe, single-process cost + rate tracker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._daily_cost_usd: float = 0.0
        self._daily_tokens: int = 0
        self._day_epoch: int = self._utc_day()          # day number since epoch
        self._request_timestamps: Deque[float] = deque()  # for RPM window

    @staticmethod
    def _utc_day() -> int:
        return int(time.time() // 86400)

    def _maybe_reset_day(self) -> None:
        """Reset daily counters at UTC midnight (called under lock)."""
        today = self._utc_day()
        if today != self._day_epoch:
            logger.info(
                "[CostTracker] Daily reset — previous day cost=$%.4f tokens=%d",
                self._daily_cost_usd, self._daily_tokens,
            )
            self._daily_cost_usd = 0.0
            self._daily_tokens = 0
            self._day_epoch = today

    def _prune_rpm_window(self) -> None:
        """Remove timestamps older than 60 s (called under lock)."""
        cutoff = time.time() - 60.0
        while self._request_timestamps and self._request_timestamps[0] < cutoff:
            self._request_timestamps.popleft()

    # ── Public API ─────────────────────────────────────────────────────────

    def pre_flight(self, provider: str, estimated_tokens: int) -> None:
        """
        Check limits BEFORE making an LLM call.
        Raises CostLimitError if any limit would be breached.
        """
        from core.settings import settings  # local import to avoid circular dep

        with self._lock:
            self._maybe_reset_day()
            self._prune_rpm_window()

            # 1. Token-per-request limit
            max_tpr = getattr(settings, "max_tokens_per_request", 8000)
            if estimated_tokens > max_tpr:
                raise CostLimitError(
                    f"Request token estimate {estimated_tokens} exceeds max_tokens_per_request={max_tpr}"
                )

            # 2. Daily cost limit
            rate = _COST_PER_1K.get(provider, _DEFAULT_COST_PER_1K)
            estimated_cost = estimated_tokens * rate / 1000
            max_daily = getattr(settings, "max_daily_cost_usd", 50.0)
            if self._daily_cost_usd + estimated_cost > max_daily:
                raise CostLimitError(
                    f"Daily cost limit ${max_daily} would be exceeded "
                    f"(current=${self._daily_cost_usd:.4f}, request≈${estimated_cost:.4f})"
                )

            # 3. Rate limit (RPM)
            max_rpm = getattr(settings, "rate_limit_rpm", 60)
            if len(self._request_timestamps) >= max_rpm:
                raise CostLimitError(
                    f"Rate limit {max_rpm} req/min exceeded ({len(self._request_timestamps)} in last 60s)"
                )

            # Mark request in flight
            self._request_timestamps.append(time.time())

    def record(self, provider: str, tokens_used: int) -> None:
        """Record actual token usage after a successful LLM call."""
        rate = _COST_PER_1K.get(provider, _DEFAULT_COST_PER_1K)
        cost = tokens_used * rate / 1000
        with self._lock:
            self._maybe_reset_day()
            self._daily_tokens += tokens_used
            self._daily_cost_usd += cost
        logger.debug(
            "[CostTracker] %s — tokens=%d cost=$%.4f | daily_total=$%.4f",
            provider, tokens_used, cost, self._daily_cost_usd,
        )

    def record_llm_call(self, provider: str, model: str, input_tokens: int, output_tokens: int,
                         call_purpose: str = "", duration_ms: int = 0, job_type: str = "",
                         cache_read_tokens: int = 0, cache_write_tokens: int = 0) -> None:
        """
        Phase 0 (API Token Usage audit) — record REAL per-call token usage
        pulled from the provider's own response, instead of the notional
        `record(tokens_used=...)` above which nothing in the codebase ever
        called. Updates the in-memory daily counters (input+output combined,
        for the existing pre_flight/stats consumers) and persists a durable
        row to telemetry_events via core.database — the table already existed
        with input_tokens/output_tokens columns but nothing wrote to it
        (confirmed during the audit: 1 synthetic row total, all zeros).

        Best-effort: a telemetry write failure must never break the LLM call
        it's describing — errors are logged and swallowed, not raised.
        """
        # Anthropic reports prompt-cache tokens SEPARATELY from input_tokens
        # (input_tokens is only the uncached remainder). Every generation call
        # marks the shared system prompt as a cache breakpoint, so on a job
        # where most input is cached, counting input+output alone undercounted
        # both volume and spend — the daily cap/stat would read far too low.
        # Cached reads bill at ~0.1x and cache writes at ~1.25x of the base
        # input price (Anthropic's published multipliers); the per-1K rate below
        # is still a blended ESTIMATE, not an invoice.
        total = input_tokens + output_tokens + cache_read_tokens + cache_write_tokens
        billed_equivalent = (input_tokens + output_tokens
                             + _CACHE_READ_WEIGHT * cache_read_tokens
                             + _CACHE_WRITE_WEIGHT * cache_write_tokens)
        rate = _COST_PER_1K.get(provider, _DEFAULT_COST_PER_1K)
        cost = billed_equivalent * rate / 1000
        with self._lock:
            self._maybe_reset_day()
            self._daily_tokens += total
            self._daily_cost_usd += cost
        logger.debug(
            "[CostTracker] %s/%s (%s) — in=%d out=%d cache_read=%d cache_write=%d cost=$%.4f",
            provider, model, call_purpose or "unspecified",
            input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost,
        )
        try:
            from core.database import record_telemetry_event_sync
            record_telemetry_event_sync(
                event_type="llm_call",
                job_type=job_type or call_purpose,
                provider=provider,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=cost,
                duration_ms=duration_ms,
            )
        except Exception as e:
            logger.debug(f"[CostTracker] telemetry persistence skipped: {e}")

    def stats(self) -> dict:
        with self._lock:
            self._maybe_reset_day()
            return {
                "daily_cost_usd":  round(self._daily_cost_usd, 4),
                "daily_tokens":    self._daily_tokens,
                "rpm_current":     len(self._request_timestamps),
            }


# ── Singleton ──────────────────────────────────────────────────────────────────
cost_tracker = CostTracker()
