"""
ManagerAgent — orchestrates four specialist sub-agents in a structured pipeline.

Pipeline per cycle:
  1. MonitoringAgent  (sequential)  — portal health + all activity
  2. QualityAgent + KnowledgeAgent  (parallel, asyncio.gather)
  3. ReportAgent      (sequential)  — coverage evaluation + insights report

The ManagerAgent creates an OracleAgent internally to share:
  - PortalClient (authenticated HTTP session)
  - AgentMemory  (persistent JSON store)
  - ToolExecutor (tool dispatch to portal / evaluator / ingester)
  - AI client    (Anthropic or OpenAI-compatible)
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from .agent import OracleAgent
from .portal_client import PortalClient
from .memory import AgentMemory
from .knowledge_ingester import KnowledgeIngester
from .tools import ToolExecutor
from .sub_agents import MonitoringAgent, QualityAgent, KnowledgeAgent, ReportAgent

# P1: new agents behind feature flag USE_NEW_AGENTS
import os as _os
_USE_NEW_AGENTS = _os.environ.get("USE_NEW_AGENTS", "false").lower() in ("1", "true", "yes")
if _USE_NEW_AGENTS:
    from .orchestrator_agent import OrchestratorAgent
    from .validator_agent import ValidatorAgent

logger = logging.getLogger(__name__)


# ── Task prompts ───────────────────────────────────────────────────────────────

_MONITORING_TASK = (
    "Run a full portal monitoring check.\n\n"
    "Steps:\n"
    "1. Call get_portal_health to confirm the portal is reachable and healthy.\n"
    "2. Call get_all_activity (limit=100) to retrieve ALL users' jobs across all job types "
    "(test_generation, impact_analysis, video_analysis, kb_upload).\n"
    "3. Summarise the findings: total jobs by type, any anomalies, recent activity per module.\n"
    "Return a concise structured summary that downstream agents can act on."
)

_QUALITY_TASK = (
    "Evaluate the quality of recent portal jobs and self-improve via KB training.\n\n"
    "Steps:\n"
    "1. Use analyze_job_quality on completed test_generation, impact_analysis, and "
    "video_analysis jobs from the latest activity data.\n"
    "   - Prioritise jobs that have not been evaluated yet.\n"
    "   - Check at least the 5 most recent jobs of each type.\n"
    "2. For any job scoring below 65/100, call add_to_knowledge_base to add targeted "
    "Oracle Fusion / OIC training content that addresses the specific quality gap.\n"
    "3. Look for cross-job patterns: if multiple HCM jobs score low on test data completeness, "
    "add HCM-specific training. If OIC jobs lack fault-handling test cases, add OIC fault patterns.\n"
    "Report which jobs were evaluated, their scores, and what (if anything) was added to the KB."
)

_KNOWLEDGE_TASK = (
    "Enrich the Oracle knowledge base with targeted documentation.\n\n"
    "Steps:\n"
    "1. Review which Oracle modules have sparse KB coverage (you will receive guidance from "
    "the monitoring phase output).\n"
    "2. Use add_to_knowledge_base to add:\n"
    "   - OIC integration patterns for fault handling, retry, and resubmission\n"
    "   - Business process documentation for any module gaps\n"
    "   - Best practices for test generation and impact analysis\n"
    "3. Focus on modules that scored poorly in the quality phase or have low training coverage.\n"
    "Use real Oracle navigation paths and specific Oracle Fusion data values in all entries.\n"
    "Report what knowledge was added and why."
)

_REPORT_TASK = (
    "Generate a comprehensive portal insights report for the team.\n\n"
    "Steps:\n"
    "1. Call evaluate_test_coverage to identify which Oracle modules lack test generation "
    "entries, impact analysis entries, or training uploads. Pay special attention to OIC.\n"
    "2. Call generate_insights_report (include_recommendations=true) to produce a full "
    "markdown report covering activity summary, quality trends, coverage gaps, and next actions.\n"
    "Return the full report text — it will be logged and displayed to the team."
)


# ── ManagerAgent ───────────────────────────────────────────────────────────────

class ManagerAgent:
    """
    Orchestrates specialist sub-agents in a structured pipeline.

    Parameters mirror OracleAgent.__init__ so callers can swap one for the other.
    """

    def __init__(
        self,
        portal_url: str,
        portal_email: str,
        portal_password: str,
        api_key: str,
        model: str = "claude-opus-4-6",
        provider: str = "anthropic",
        memory_dir: str = "agent_memory",
        memory_scope=None,
    ):
        self.portal_url = portal_url
        self.portal_email = portal_email
        self.portal_password = portal_password
        self.api_key = api_key
        self.model = model
        self.provider = provider.lower()
        self.memory_dir = memory_dir

        # Build a shared OracleAgent instance.  Its portal/memory/executor
        # infrastructure is reused by all sub-agents.
        self._oracle_agent = OracleAgent(
            portal_url=portal_url,
            portal_email=portal_email,
            portal_password=portal_password,
            api_key=api_key,
            model=model,
            provider=provider,
            memory_dir=memory_dir,
            memory_scope=memory_scope,
        )

    # ── Main entry points ──────────────────────────────────────────────────────

    async def run_once(self) -> dict:
        """
        Execute one full orchestrated cycle:
          1. Open a shared PortalClient context (all sub-agents share it)
          2. Run MonitoringAgent
          3. Run QualityAgent + KnowledgeAgent in parallel
          4. Run ReportAgent
          5. Record the run in memory and return a per-agent summary

        Returns:
            {
                "status":          "complete" | "partial" | "error",
                "elapsed_seconds": float,
                "agents": {
                    "monitoring": {...},
                    "quality":    {...},
                    "knowledge":  {...},
                    "report":     {...},
                },
            }
        """
        start = time.time()
        logger.info("[ManagerAgent] Starting orchestrated cycle...")

        agent_results: dict[str, dict] = {}

        async with PortalClient(
            self.portal_url, self.portal_email, self.portal_password
        ) as portal:
            # Wire up shared infrastructure on the inner OracleAgent
            self._oracle_agent._portal = portal
            self._oracle_agent._ingester = KnowledgeIngester(
                self._oracle_agent.memory, portal
            )
            self._oracle_agent._tool_executor = ToolExecutor(self._oracle_agent)

            # ── P1 NEW AGENTS path (USE_NEW_AGENTS=true) ──────────────────────
            if _USE_NEW_AGENTS:
                logger.info("[ManagerAgent] USE_NEW_AGENTS=true — OrchestratorAgent + ValidatorAgent")
                _validator   = ValidatorAgent(self._oracle_agent)
                _orchestrator = OrchestratorAgent(self._oracle_agent)
                _full_goal = (
                    "Run a complete Oracle portal cycle:\n"
                    "1. Check portal health\n"
                    "2. Retrieve all activity\n"
                    "3. Evaluate job quality and add KB training where score < 65\n"
                    "4. Evaluate test coverage gaps\n"
                    "5. Generate a comprehensive insights report\n"
                    "Return a detailed summary of all findings and actions taken."
                )
                _orch_result = await _orchestrator.run_with_replan(_full_goal, _validator)
                agent_results["monitoring"] = _orch_result
                agent_results["quality"]    = {"status": "delegated_to_orchestrator", "tool_calls_made": 0, "iterations": 0, "result": ""}
                agent_results["knowledge"]  = {"status": "delegated_to_orchestrator", "tool_calls_made": 0, "iterations": 0, "result": ""}
                agent_results["report"]     = {"status": _orch_result.get("status", "complete"), "tool_calls_made": 0, "iterations": 0, "result": _orch_result.get("result", "")}
                # Skip original pipeline phases below
                _elapsed_na = round(time.time() - start, 1)
                _total_tc = _orch_result.get("tool_calls_made", 0)
                self._oracle_agent.memory.record_run(jobs_analysed=_total_tc)
                return {
                    "status": _orch_result.get("status", "complete"),
                    "elapsed_seconds": _elapsed_na,
                    "agents": {n: {"status": r.get("status"), "iterations": r.get("iterations", 0), "tool_calls_made": r.get("tool_calls_made", 0), "result_preview": (r.get("result") or "")[:400]} for n, r in agent_results.items()},
                    "report": _orch_result.get("result", ""),
                    "replan_count": _orch_result.get("replan_count", 0),
                    "validation": _orch_result.get("validation", {}),
                }

            # ── Phase 1: Monitoring ────────────────────────────────────────────
            logger.info("[ManagerAgent] Phase 1 — MonitoringAgent")
            monitoring_agent = MonitoringAgent(self._oracle_agent)
            monitoring_result = await monitoring_agent.run(_MONITORING_TASK)
            agent_results["monitoring"] = monitoring_result
            logger.info(
                "[ManagerAgent] MonitoringAgent done: status=%s iterations=%d tool_calls=%d",
                monitoring_result.get("status"),
                monitoring_result.get("iterations", 0),
                monitoring_result.get("tool_calls_made", 0),
            )

            # ── Phase 2: Quality + Knowledge (parallel) ────────────────────────
            logger.info("[ManagerAgent] Phase 2 — QualityAgent + KnowledgeAgent (parallel)")
            quality_agent = QualityAgent(self._oracle_agent)
            knowledge_agent = KnowledgeAgent(self._oracle_agent)

            quality_result, knowledge_result = await asyncio.gather(
                quality_agent.run(_QUALITY_TASK),
                knowledge_agent.run(_KNOWLEDGE_TASK),
                return_exceptions=False,
            )
            agent_results["quality"] = quality_result
            agent_results["knowledge"] = knowledge_result
            logger.info(
                "[ManagerAgent] QualityAgent done: status=%s iterations=%d tool_calls=%d",
                quality_result.get("status"),
                quality_result.get("iterations", 0),
                quality_result.get("tool_calls_made", 0),
            )
            logger.info(
                "[ManagerAgent] KnowledgeAgent done: status=%s iterations=%d tool_calls=%d",
                knowledge_result.get("status"),
                knowledge_result.get("iterations", 0),
                knowledge_result.get("tool_calls_made", 0),
            )

            # ── Phase 3: Report ────────────────────────────────────────────────
            logger.info("[ManagerAgent] Phase 3 — ReportAgent")
            report_agent = ReportAgent(self._oracle_agent)
            report_result = await report_agent.run(_REPORT_TASK)
            agent_results["report"] = report_result
            logger.info(
                "[ManagerAgent] ReportAgent done: status=%s iterations=%d tool_calls=%d",
                report_result.get("status"),
                report_result.get("iterations", 0),
                report_result.get("tool_calls_made", 0),
            )

        # ── Record run in memory ───────────────────────────────────────────────
        total_tool_calls = sum(
            r.get("tool_calls_made", 0) for r in agent_results.values()
        )
        self._oracle_agent.memory.record_run(
            jobs_analysed=total_tool_calls,
            urls_ingested=agent_results["knowledge"].get("tool_calls_made", 0),
        )

        elapsed = round(time.time() - start, 1)
        any_error = any(r.get("status") == "error" for r in agent_results.values())
        all_complete = all(
            r.get("status") in ("complete", "max_iterations")
            for r in agent_results.values()
        )
        overall_status = "error" if any_error else ("complete" if all_complete else "partial")

        logger.info(
            "[ManagerAgent] Cycle complete in %.1fs — status=%s total_tool_calls=%d",
            elapsed, overall_status, total_tool_calls,
        )

        return {
            "status": overall_status,
            "elapsed_seconds": elapsed,
            "agents": {
                name: {
                    "status":          r.get("status"),
                    "iterations":      r.get("iterations", 0),
                    "tool_calls_made": r.get("tool_calls_made", 0),
                    # Truncate result text to keep summary readable
                    "result_preview":  (r.get("result") or "")[:400],
                }
                for name, r in agent_results.items()
            },
            # Expose the full report text at the top level for easy display
            "report": agent_results["report"].get("result", ""),
        }

    async def run_scheduled(self, interval_minutes: int = 30) -> None:
        """
        Run the orchestrated pipeline continuously on a schedule.

        Args:
            interval_minutes: how often to run a full cycle (default 30 min)
        """
        logger.info(
            "[ManagerAgent] Starting scheduled loop every %d minutes", interval_minutes
        )
        run_count = 0
        while True:
            run_count += 1
            logger.info("[ManagerAgent] === Scheduled run #%d ===", run_count)
            try:
                result = await self.run_once()
                logger.info(
                    "[ManagerAgent] Run #%d complete — status=%s elapsed=%.1fs",
                    run_count, result.get("status"), result.get("elapsed_seconds", 0),
                )
                for agent_name, summary in result.get("agents", {}).items():
                    logger.info(
                        "  [%s] status=%s iterations=%d tool_calls=%d",
                        agent_name,
                        summary.get("status"),
                        summary.get("iterations", 0),
                        summary.get("tool_calls_made", 0),
                    )
            except Exception as exc:
                logger.exception("[ManagerAgent] Run #%d failed: %s", run_count, exc)
            await asyncio.sleep(interval_minutes * 60)
