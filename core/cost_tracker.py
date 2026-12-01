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
from typing import Deque, Optional

logger = logging.getLogger(__name__)


class CostLimitError(RuntimeError):
    """Raised when a cost/rate limit would be breached."""


class DailyBudgetExhausted(CostLimitError):
    """An LLM call was refused at the call site because it would push the
    day's spend past MAX_DAILY_COST_USD. Never retry it on another provider:
    the limit is platform-wide, so every provider would refuse as well."""


class CallTooLarge(CostLimitError):
    """A single LLM call's token estimate exceeds the per-call cap
    (MAX_TOKENS_PER_CALL). Retrying elsewhere sends the same oversize prompt."""


def per_call_token_cap() -> int:
    """Per-LLM-call token ceiling enforced at the call site
    (core/test_generator.py::call_ai), estimated as input chars/4 plus the
    caller's requested output ceiling.

    Deliberately NOT MAX_TOKENS_PER_REQUEST: that setting (8000 in .env) is the
    request-start estimate the cost_and_rate_gate middleware checks, and every
    real generation call already exceeds it (output floors of 16000, 28K-char
    extraction windows), so enforcing it per call would fail every job.
    Default 100000 sits above every current legitimate call and stops runaway
    prompts; an operator can lower it via MAX_TOKENS_PER_CALL."""
    try:
        return max(1000, int(os.environ.get("MAX_TOKENS_PER_CALL", "100000") or 100000))
    except ValueError:
        return 100000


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
    """Thread-safe, single-process cost + rate tracker.

    OPS-013: the daily (utc_day, cost_usd, tokens) counters are also
    persisted to SQLite (SYSTEM domain, table `daily_cost_counters`) and
    reloaded at construction, so a watchdog-triggered restart (start_server.sh
    restarts app.py on every exit) does not quietly reset the day's spend to
    $0 and let MAX_DAILY_COST_USD be exceeded across restarts. Persistence is
    best-effort: a DB failure is logged and never blocks an LLM call, but it
    must not look like a successful reset either — see `_persist()`'s
    docstring for exactly what "best-effort" means here."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._daily_cost_usd: float = 0.0
        self._daily_tokens: int = 0
        self._day_epoch: int = self._utc_day()          # day number since epoch
        self._request_timestamps: Deque[float] = deque()  # for RPM window
        # Set when a call-site check refused a call for the daily cap; job
        # checkpoints then treat the day's budget as exhausted (fail closed)
        # even if real spend is a few cents under the cap. Reset daily.
        self._daily_cap_refused: bool = False
        self._persist_ok: bool = True
        self._load_persisted()

    @staticmethod
    def _utc_day() -> int:
        return int(time.time() // 86400)

    # ── Persistence (OPS-013) ───────────────────────────────────────────────

    def _load_persisted(self) -> None:
        """Called once, at construction, before the lock is ever contended."""
        try:
            from core.cost_tracker_store import load_today
            row = load_today(self._utc_day())
        except Exception as exc:
            logger.error("[CostTracker] could not load persisted daily spend (starting from $0): %s", exc)
            return
        if row is not None:
            self._daily_cost_usd = float(row.get("cost_usd") or 0.0)
            self._daily_tokens = int(row.get("tokens") or 0)
            logger.info(
                "[CostTracker] Restored today's spend from a previous process: cost=$%.4f tokens=%d",
                self._daily_cost_usd, self._daily_tokens,
            )

    def _persist(self) -> None:
        """Write-through after every state change (called under self._lock).

        Best-effort per the brief: a write failure is logged at WARNING/ERROR
        and never raised — it must never block the LLM call it accompanies.
        It must also never look like the counter was reset: on failure the
        in-memory counters (the source of truth for this process) are left
        exactly as they were, and only the next successful write updates the
        durable row. A process that restarts while writes are failing loses
        only the delta since the last successful write, not the whole day."""
        if not self._persist_ok:
            return
        try:
            from core.cost_tracker_store import save_today
            save_today(self._day_epoch, self._daily_cost_usd, self._daily_tokens)
        except Exception as exc:
            logger.error("[CostTracker] could not persist daily spend (in-memory counter is unaffected): %s", exc)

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
            self._daily_cap_refused = False
            self._persist()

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
            self._persist()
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
            self._persist()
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
            logger.debug("[CostTracker] telemetry persistence skipped: %s", e)

    # ── In-job budget checkpoints (SEC-080) ───────────────────────────────
    # pre_flight() above runs once per request in app.py's cost_and_rate_gate
    # middleware, i.e. at job START. A long job (multi-chunk test generation,
    # chunked impact analysis, video batches, FDD stages, a batch of files)
    # then made dozens of calls with no further check, so MAX_DAILY_COST_USD
    # could be overrun by an arbitrary amount. These two methods are for the
    # job's own checkpoints and for the LLM call site respectively. Neither
    # consumes an RPM slot: the request already paid that at the middleware.

    def budget_exhausted(self) -> Optional[str]:
        """Return a user-readable reason when the daily cost cap has been
        reached by real recorded spend (or a call was already refused for it
        today), else None. Cheap; safe to poll between chunks."""
        from core.settings import settings
        max_daily = float(getattr(settings, "max_daily_cost_usd", 50.0))
        with self._lock:
            self._maybe_reset_day()
            spent = self._daily_cost_usd
            refused = self._daily_cap_refused
        if spent >= max_daily or refused:
            return (f"The platform's daily AI cost limit (${max_daily:g}) has been reached "
                    f"(spent ${spent:.2f} today). The job was stopped before making further AI calls; "
                    f"re-run it after the limit resets at 00:00 UTC or after an administrator raises it.")
        return None

    def check_call_budget(self, provider: str, estimated_tokens: int) -> None:
        """Per-LLM-call guard for the call site. Raises CallTooLarge when one
        call's estimate exceeds per_call_token_cap(), DailyBudgetExhausted when
        it would push the day's spend past MAX_DAILY_COST_USD. Unlike
        pre_flight it does not record a request in the RPM window (the request
        already paid that at the middleware)."""
        from core.settings import settings
        cap = per_call_token_cap()
        if estimated_tokens > cap:
            raise CallTooLarge(
                f"AI call token estimate {estimated_tokens} exceeds the per-call limit of {cap} tokens")
        rate = _COST_PER_1K.get((provider or "").lower(), _DEFAULT_COST_PER_1K)
        estimated_cost = estimated_tokens * rate / 1000
        max_daily = float(getattr(settings, "max_daily_cost_usd", 50.0))
        with self._lock:
            self._maybe_reset_day()
            spent = self._daily_cost_usd
            if spent + estimated_cost > max_daily:
                self._daily_cap_refused = True
                raise DailyBudgetExhausted(
                    f"Daily AI cost limit ${max_daily:g} reached "
                    f"(spent ${spent:.2f} today; this call would add about ${estimated_cost:.2f})")

    @staticmethod
    def estimate_call_tokens(system_prompt: str, user_prompt: str, max_output_tokens: int) -> int:
        """Rough upper bound for one call: ~4 chars per input token + the
        requested output ceiling."""
        chars = len(system_prompt or "") + len(user_prompt or "")
        return chars // 4 + int(max_output_tokens or 0)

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
