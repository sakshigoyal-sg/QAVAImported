"""
Structured telemetry for the Oracle AI Engineering Platform.

Records every LLM call, job run, and quality evaluation into
the telemetry_events table. Provides a queryable dashboard API.

Usage:
    from core.telemetry import Telemetry
    t = Telemetry()

    # Context manager for LLM spans:
    with t.span("test_generation", job_type="test_generation",
                module="Finance", provider="anthropic", model="claude-sonnet-4-6",
                user_id=3, project_id="proj-1") as span:
        result = call_llm(...)
        span.set_tokens(input=1200, output=800)
        span.set_quality(0.85)

    # Fire-and-forget event:
    t.record_error("impact_analysis", "Timeout after 120s", user_id=3)
"""
import json
import logging
import sqlite3
import time
from contextlib import contextmanager
from typing import Optional

logger = logging.getLogger(__name__)

_seen_write_failures: set = set()


def _log_write_failure(exc: Exception) -> None:
    """Telemetry writes are best-effort and must never raise, but logging every failure
    at DEBUG hid a constraint violation that discarded all job-completion events. The
    first occurrence of each distinct failure is now a WARNING; repeats stay at DEBUG
    so a persistently broken database cannot flood the log."""
    key = f"{type(exc).__name__}: {exc}"
    if key not in _seen_write_failures and len(_seen_write_failures) < 50:
        _seen_write_failures.add(key)
        logger.warning("Telemetry write failed (repeats of this error are logged at debug): %s", key)
    else:
        logger.debug("Telemetry write failed: %s", key)


class _Span:
    """Mutable context for an in-progress telemetry span."""

    def __init__(self, event_type: str, job_type: str, module: str,
                 provider: str, model: str, user_id: int, project_id: str):
        self.event_type = event_type
        self.job_type   = job_type
        self.module     = module
        self.provider   = provider
        self.model      = model
        self.user_id    = user_id
        self.project_id = project_id
        self._start     = time.time()
        self._input_tok  = 0
        self._output_tok = 0
        self._quality    = None
        self._error      = None
        self._cost_usd   = None

    def set_tokens(self, input: int = 0, output: int = 0) -> None:
        self._input_tok  = input
        self._output_tok = output

    def set_quality(self, score: float) -> None:
        self._quality = max(0.0, min(1.0, score))

    def set_error(self, msg: str) -> None:
        self._error = str(msg)[:500]

    def _estimate_cost(self) -> float:
        """Rough cost estimate based on known provider pricing."""
        pricing = {
            "anthropic": (0.003,  0.015),   # sonnet-level
            "openai":    (0.005,  0.015),
            "groq":      (0.0006, 0.0006),
            "gemini":    (0.00015,0.0006),
            "oci":       (0.0,    0.0),      # enterprise billing
        }
        inp_cost, out_cost = pricing.get(self.provider, (0.002, 0.008))
        return (self._input_tok / 1000 * inp_cost) + (self._output_tok / 1000 * out_cost)

    def to_row(self) -> tuple:
        duration_ms = int((time.time() - self._start) * 1000)
        cost = self._cost_usd if self._cost_usd is not None else self._estimate_cost()
        return (
            self.event_type, self.job_type, self.project_id, self.user_id,
            self.module, self.provider, self.model,
            duration_ms, self._input_tok, self._output_tok,
            cost, self._quality, self._error, time.time(),
        )


class Telemetry:
    """
    Singleton-safe telemetry client. Thread-safe via per-write connections.
    All writes are best-effort — failures never propagate.
    """

    @contextmanager
    def span(self, event_type: str, *, job_type: str = "", module: str = "",
             provider: str = "", model: str = "",
             user_id: int = 0, project_id: str = ""):
        """Context manager for timing LLM calls and jobs."""
        s = _Span(event_type, job_type, module, provider, model, user_id, project_id)
        try:
            yield s
        except Exception as exc:
            s.set_error(str(exc))
            raise
        finally:
            self._write(s)

    def record_job_complete(self, job_type: str, module: str, provider: str, model: str,
                            duration_ms: int, input_tokens: int, output_tokens: int,
                            quality_score: Optional[float], user_id: int = 0, project_id: str = "") -> None:
        self._write_direct(
            "job_complete", job_type, project_id, user_id, module, provider, model,
            duration_ms, input_tokens, output_tokens, None, quality_score, None,
        )

    def record_error(self, event_type: str, error: str, job_type: str = "",
                     user_id: int = 0, project_id: str = "") -> None:
        self._write_direct(
            event_type, job_type, project_id, user_id, "", "", "",
            0, 0, 0, 0.0, None, error[:500],
        )

    def _write(self, span: _Span) -> None:
        try:
            from core.database import DB_PATH
            conn = sqlite3.connect(str(DB_PATH))
            conn.execute("""
                INSERT INTO telemetry_events
                (event_type, job_type, project_id, user_id, module, provider, model,
                 duration_ms, input_tokens, output_tokens, cost_usd, quality_score, error, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, span.to_row())
            conn.commit()
            conn.close()
        except Exception as e:
            _log_write_failure(e)

    def _write_direct(self, event_type: str, job_type: str, project_id: str, user_id: int,
                      module: str, provider: str, model: str, duration_ms: int,
                      input_tokens: int, output_tokens: int, cost_usd: Optional[float],
                      quality_score: Optional[float], error: Optional[str]) -> None:
        try:
            from core.database import DB_PATH
            conn = sqlite3.connect(str(DB_PATH))
            # cost_usd is NOT NULL (DEFAULT 0): an explicit None — which is what
            # record_job_complete() passes, since a job-level event carries no LLM
            # cost of its own (per-call cost is recorded by core/cost_tracker.py) —
            # violated the constraint, and because every write here is best-effort
            # the failure was swallowed: job-completion telemetry was never stored.
            conn.execute("""
                INSERT INTO telemetry_events
                (event_type, job_type, project_id, user_id, module, provider, model,
                 duration_ms, input_tokens, output_tokens, cost_usd, quality_score, error, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (event_type, job_type, project_id, user_id, module, provider, model,
                  duration_ms, input_tokens, output_tokens,
                  0.0 if cost_usd is None else cost_usd,
                  quality_score, error, time.time()))
            conn.commit()
            conn.close()
        except Exception as e:
            _log_write_failure(e)

    async def get_dashboard(self, days: int = 7, project_id: str = "") -> dict:
        """Return telemetry summary for the dashboard API.

        Three aggregate queries on telemetry_events and one on job_history (this
        used to be six and four, each a separate pass over the window). The
        project filter now applies to the job_history counts too — before, a
        project-scoped request mixed that project's LLM cost with every
        project's job counts.
        """
        import aiosqlite
        from core.repository import DatabaseDomain, router as _repo

        cutoff = time.time() - (days * 86400)
        project_filter = "AND project_id = ?" if project_id else ""
        base_params = [cutoff] + ([project_id] if project_id else [])

        async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
            conn.row_factory = aiosqlite.Row

            # LLM-level totals from telemetry_events in a single pass
            async with conn.execute(
                "SELECT SUM(cost_usd), SUM(input_tokens), SUM(output_tokens), AVG(duration_ms), COUNT(*), "
                "       SUM(CASE WHEN error IS NOT NULL THEN 1 ELSE 0 END) "
                f"FROM telemetry_events WHERE created_at > ? {project_filter}",
                base_params
            ) as c:
                row = await c.fetchone()
                total_cost       = round(row[0] or 0, 4)
                total_input_tok  = int(row[1] or 0)
                total_output_tok = int(row[2] or 0)
                avg_latency_ms   = int(row[3] or 0)
                total_events     = int(row[4] or 0)
                tel_error_count  = int(row[5] or 0)

            async with conn.execute(
                f"SELECT provider, SUM(cost_usd) as cost FROM telemetry_events WHERE created_at > ? {project_filter} GROUP BY provider ORDER BY cost DESC",
                base_params
            ) as c:
                cost_by_provider = {r["provider"]: round(r["cost"] or 0, 4) for r in await c.fetchall()}

            # cost and quality per job_type share one grouped pass (cost is only
            # reported for named job types; quality keeps the unnamed bucket, as before)
            cost_by_telemetry: dict = {}
            quality_by_telemetry: dict = {}
            async with conn.execute(
                "SELECT job_type, SUM(cost_usd) AS cost, AVG(quality_score) AS avg_q "
                f"FROM telemetry_events WHERE created_at > ? {project_filter} "
                "GROUP BY job_type ORDER BY cost DESC",
                base_params
            ) as c:
                for r in await c.fetchall():
                    if r["job_type"] != "":
                        cost_by_telemetry[r["job_type"]] = round(r["cost"] or 0, 4)
                    if r["avg_q"] is not None:   # AVG ignores NULL quality scores
                        quality_by_telemetry[r["job_type"]] = round(r["avg_q"], 3)

            # Job counts and failure rate from job_history (the authoritative source).
            # Config errors (invalid API key, rate limit) are excluded from the
            # platform error rate, so they are counted in the same grouped pass.
            job_project_filter = "AND project_id = ?" if project_id else ""
            async with conn.execute(
                "SELECT job_type, COUNT(*) AS cnt, "
                "       SUM(CASE WHEN status='complete' THEN 1 ELSE 0 END) AS done, "
                "       SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS fails, "
                "       SUM(CASE WHEN status='failed' "
                "                 AND (error LIKE '%401%' OR error LIKE '%Invalid API%' OR error LIKE '%invalid_api_key%' "
                "                      OR error LIKE '%429%' OR error LIKE '%Rate limit%' OR error LIKE '%rate_limit%' "
                "                      OR error LIKE '%INVALID_ARGUMENT%' OR error LIKE '%invalid key%') "
                "            THEN 1 ELSE 0 END) AS cfg_fails "
                f"FROM job_history WHERE created_at > ? {job_project_filter} GROUP BY job_type",
                base_params
            ) as c:
                job_rows = await c.fetchall()
            total_jobs    = sum(int(r["done"] or 0) for r in job_rows)
            total_failed  = sum(int(r["fails"] or 0) for r in job_rows)
            config_errors = sum(int(r["cfg_fails"] or 0) for r in job_rows)

        # Build unified by_feature from job_history counts + telemetry cost/quality
        by_feature = {}
        for r in job_rows:
            jt = r["job_type"]
            cnt = int(r["cnt"] or 0)
            cost = cost_by_telemetry.get(jt, 0)
            avg_q = quality_by_telemetry.get(jt)
            by_feature[jt] = {
                "count":       cnt,
                "cost_usd":    cost,
                "avg_quality": round(avg_q * 100) if avg_q is not None else None,
            }

        # Platform error rate excludes API-config failures (bad keys, rate limits)
        platform_failed = total_failed - config_errors
        total_attempted = total_jobs + total_failed
        platform_attempted = total_jobs + platform_failed
        error_rate = round(platform_failed / platform_attempted, 3) if platform_attempted > 0 else \
                     (round(tel_error_count / total_events, 3) if total_events > 0 else 0.0)

        # Overall avg quality from telemetry (0–100 scale for display)
        all_q = [v for v in quality_by_telemetry.values() if v]
        avg_quality_score = round(sum(all_q) / len(all_q) * 100) if all_q else None

        return {
            "period_days":         days,
            "total_jobs":          total_jobs,
            "total_events":        total_events,
            "total_cost_usd":      total_cost,
            "total_input_tokens":  total_input_tok,
            "total_output_tokens": total_output_tok,
            "avg_latency_ms":      avg_latency_ms,
            "avg_quality_score":   avg_quality_score,
            "error_rate":          error_rate,
            "total_failed":        total_failed,
            "config_errors":       config_errors,
            "cost_by_provider":    cost_by_provider,
            "by_feature":          by_feature,
        }
