"""
ValidatorAgent — quality scoring gate for OrchestratorAgent outputs.

Feature flag: USE_NEW_AGENTS=true (default: false)

Does NOT make tool calls. It evaluates:
  - Whether required tools were called
  - Whether the result text is substantive (not empty)
  - Whether KB training was added when quality gaps existed
  - Whether a coverage report was produced

Returns a lightweight validation dict (not a full sub-agent result).
This avoids an extra LLM call — validation is rule-based for P1.
Future: swap _evaluate_rules() for an LLM judge (P2+).
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .agent import OracleAgent

logger = logging.getLogger(__name__)

# Minimum tool calls expected in a successful orchestration cycle
_REQUIRED_TOOLS = {"get_portal_health", "get_all_activity"}
_QUALITY_TOOLS  = {"analyze_job_quality", "evaluate_test_coverage"}
_KB_TOOLS       = {"add_to_knowledge_base", "fetch_and_ingest_url"}

_MIN_RESULT_CHARS = 200   # result text must be substantive


class ValidatorAgent:
    """
    Lightweight quality gate. No LLM calls — pure rule evaluation.

    Instantiate once and call evaluate() after each OrchestratorAgent run.
    """

    def __init__(self, parent: "OracleAgent") -> None:
        self._parent = parent

    async def evaluate(
        self,
        execution_log: list[dict],
        agent_result: dict,
    ) -> dict:
        """
        Evaluate orchestration quality.

        Returns:
            {
                "passed":   bool,
                "score":    int (0–100),
                "checks":   {check_name: bool},
                "warnings": [str],
            }
        """
        # A call only counts when it did not fail (entries written by older code carry
        # no "ok" flag and are taken at face value). Before this, a tool that returned
        # {"error": ...} still ticked its check — an unreachable portal scored as
        # "health check done".
        tools_called = {e.get("tool") for e in execution_log if e.get("ok", True) is not False}
        tools_failed = sorted({e.get("tool") for e in execution_log if e.get("ok", True) is False} - {None})
        result_text  = agent_result.get("result") or ""
        warnings: list[str] = []
        checks: dict[str, bool] = {}

        # ── 1. Required tools present ──────────────────────────────────────
        checks["health_check_done"]    = "get_portal_health" in tools_called
        checks["activity_fetched"]     = "get_all_activity" in tools_called
        checks["quality_evaluated"]    = bool(tools_called & _QUALITY_TOOLS)
        checks["kb_enriched"]          = bool(tools_called & _KB_TOOLS)
        checks["report_generated"]     = "generate_insights_report" in tools_called
        checks["result_substantive"]   = len(result_text) >= _MIN_RESULT_CHARS

        # ── 2. Warnings for missing steps ──────────────────────────────────
        if tools_failed:
            warnings.append("Tool call(s) failed and were not credited: " + ", ".join(tools_failed))
        if not checks["health_check_done"]:
            warnings.append("Portal health check was skipped")
        if not checks["activity_fetched"]:
            warnings.append("Activity data was not retrieved — quality checks may be blind")
        if not checks["quality_evaluated"]:
            warnings.append("No job quality evaluation performed")
        if not checks["kb_enriched"]:
            warnings.append("No KB entries added — learning opportunity missed")
        if not checks["result_substantive"]:
            warnings.append(f"Result text too short ({len(result_text)} chars < {_MIN_RESULT_CHARS})")

        # ── 3. Score: each check = equal weight ────────────────────────────
        n = len(checks)
        score = int(sum(checks.values()) / n * 100) if n else 0
        passed = score >= 60  # 4 of the 6 checks (3 of 6 = 50 does not pass)

        if warnings:
            logger.info("[ValidatorAgent] Warnings: %s", warnings)
        logger.info("[ValidatorAgent] Score=%d passed=%s checks=%s", score, passed, checks)

        return {
            "passed":   passed,
            "score":    score,
            "checks":   checks,
            "warnings": warnings,
        }
