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
            logger.debug("Telemetry write failed: %s", e)

    def _write_direct(self, event_type: str, job_type: str, project_id: str, user_id: int,
                      module: str, provider: str, model: str, duration_ms: int,
                      input_tokens: int, output_tokens: int, cost_usd: Optional[float],
                      quality_score: Optional[float], error: Optional[str]) -> None:
        try:
            from core.database import DB_PATH
            conn = sqlite3.connect(str(DB_PATH))
            conn.execute("""
                INSERT INTO telemetry_events
                (event_type, job_type, project_id, user_id, module, provider, model,
                 duration_ms, input_tokens, output_tokens, cost_usd, quality_score, error, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (event_type, job_type, project_id, user_id, module, provider, model,
                  duration_ms, input_tokens, output_tokens, cost_usd, quality_score, error, time.time()))
            conn.commit()
            conn.close()
        except Exception as e:
            logger.debug("Telemetry write failed: %s", e)

    async def get_dashboard(self, days: int = 7, project_id: str = "") -> dict:
        """Return telemetry summary for the dashboard API."""
        import aiosqlite
        from core.database import DB_PATH

        cutoff = time.time() - (days * 86400)
        project_filter = "AND project_id = ?" if project_id else ""
        base_params = [cutoff] + ([project_id] if project_id else [])

        async with aiosqlite.connect(DB_PATH) as conn:
            conn.row_factory = aiosqlite.Row

            # Total cost + tokens
            async with conn.execute(
                f"SELECT SUM(cost_usd), SUM(input_tokens), SUM(output_tokens) FROM telemetry_events WHERE created_at > ? {project_filter}",
                base_params
            ) as c:
                row = await c.fetchone()
                total_cost      = round(row[0] or 0, 4)
                total_input_tok = int(row[1] or 0)
                total_output_tok = int(row[2] or 0)

            # Average latency p50 and count
            async with conn.execute(
                f"SELECT AVG(duration_ms), COUNT(*) FROM telemetry_events WHERE created_at > ? {project_filter}",
                base_params
            ) as c:
                row = await c.fetchone()
                avg_latency_ms = int(row[0] or 0)
                total_events   = int(row[1] or 0)

            # Cost by provider
            async with conn.execute(
                f"SELECT provider, SUM(cost_usd) as cost FROM telemetry_events WHERE created_at > ? {project_filter} GROUP BY provider ORDER BY cost DESC",
                base_params
            ) as c:
                cost_by_provider = {r["provider"]: round(r["cost"] or 0, 4) for r in await c.fetchall()}

            # Cost by job_type
            async with conn.execute(
                f"SELECT job_type, SUM(cost_usd) as cost FROM telemetry_events WHERE created_at > ? {project_filter} AND job_type != '' GROUP BY job_type ORDER BY cost DESC",
                base_params
            ) as c:
                cost_by_feature = {r["job_type"]: round(r["cost"] or 0, 4) for r in await c.fetchall()}

            # Quality trends by job_type
            async with conn.execute(
                f"SELECT job_type, AVG(quality_score) as avg_q, COUNT(*) as cnt FROM telemetry_events WHERE created_at > ? {project_filter} AND quality_score IS NOT NULL GROUP BY job_type",
                base_params
            ) as c:
                quality_by_type = {r["job_type"]: {"avg": round(r["avg_q"] or 0, 3), "count": r["cnt"]} for r in await c.fetchall()}

            # Error rate
            async with conn.execute(
                f"SELECT COUNT(*) FROM telemetry_events WHERE created_at > ? {project_filter} AND error IS NOT NULL",
                base_params
            ) as c:
                error_count = (await c.fetchone())[0]

        error_rate = round(error_count / total_events, 3) if total_events > 0 else 0.0

        return {
            "period_days":       days,
            "total_events":      total_events,
            "total_cost_usd":    total_cost,
            "total_input_tokens": total_input_tok,
            "total_output_tokens": total_output_tok,
            "avg_latency_ms":    avg_latency_ms,
            "error_rate":        error_rate,
            "cost_by_provider":  cost_by_provider,
            "cost_by_feature":   cost_by_feature,
            "quality_by_type":   quality_by_type,
        }
