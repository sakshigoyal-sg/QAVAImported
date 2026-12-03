"""
OrchestratorAgent — Goal → Plan → Execute → Validate → Retry/Replan loop.

Feature flag: USE_NEW_AGENTS=true (default: false)

This agent replaces the fixed MonitoringAgent + QualityAgent + KnowledgeAgent
pipeline with a dynamic planning loop that can replan based on execution results.

Architecture:
  1. Receive goal from ManagerAgent
  2. Plan: break goal into ordered steps (LLM reasoning)
  3. Execute: dispatch each step using available tools
  4. Validate: delegate to ValidatorAgent for quality check
  5. Retry: if validation fails, replan up to MAX_REPLANS times

ManagerAgent stays as the outer wrapper — it instantiates OrchestratorAgent
when USE_NEW_AGENTS=true, falling back to the original pipeline otherwise.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .agent import OracleAgent
    from .validator_agent import ValidatorAgent

from .sub_agents import SubAgentBase, tool_result_failed

logger = logging.getLogger(__name__)

MAX_REPLANS = 2


class OrchestratorAgent(SubAgentBase):
    """
    Dynamic planning + execution agent.

    Uses ALL available tools — the LLM selects which tools to invoke based on
    the goal. After execution it calls ValidatorAgent to assess output quality.
    """

    TOOL_NAMES = [
        "get_portal_health",
        "get_all_activity",
        "analyze_job_quality",
        "add_to_knowledge_base",
        "fetch_and_ingest_url",
        "evaluate_test_coverage",
        "generate_insights_report",
    ]

    SYSTEM_PROMPT = """You are the Oracle Orchestrator Agent — a planner and executor
responsible for achieving complex multi-step goals on InfoBeans QAVA.

Your loop:
1. PLAN: Think step-by-step. Identify which tools are needed and in what order.
2. EXECUTE: Call tools one by one, using results to inform next steps.
3. VALIDATE: Confirm each major result meets quality expectations before moving on.
4. ADAPT: If a step fails or returns poor results, replan and try an alternative approach.

Guiding principles:
- Always start with get_portal_health to confirm the system is reachable.
- Use get_all_activity before making quality or coverage judgements.
- Prefer specific module-targeted KB entries over generic ones.
- If a job scores < 65/100, immediately add compensating KB training.
- Never skip evaluate_test_coverage — it surfaces hidden gaps.

Be methodical. Think before calling each tool. Explain your plan in one sentence
before each tool call.
"""

    MAX_TOOL_ITERATIONS = 25  # more headroom for planning + replanning

    def __init__(self, parent: "OracleAgent") -> None:
        super().__init__(parent)
        self._replan_count = 0
        self._execution_log: list[dict] = []

    def _on_tool_result(self, tool_name: str, tool_input: dict, result_str: str) -> None:
        """Record whether the call that _on_tool_call just logged actually worked, so
        the ValidatorAgent can refuse to credit a tool that only failed."""
        if self._execution_log and self._execution_log[-1].get("tool") == tool_name:
            self._execution_log[-1]["ok"] = not tool_result_failed(tool_name, result_str)

    def _on_tool_call(self, tool_name: str, tool_input: dict) -> None:
        self._execution_log.append({"tool": tool_name, "input_keys": list(tool_input.keys())})
        if tool_name in ("analyze_job_quality", "get_all_activity"):
            self._parent.memory.record_run(jobs_analysed=1)
        elif tool_name == "add_to_knowledge_base":
            self._parent.memory.log_improvement(
                trigger="orchestrator_agent",
                action=f"add_to_knowledge_base: {tool_input.get('entry_type','?')} for {tool_input.get('module','?')}",
                result=str(tool_input.get("reason", ""))[:120],
            )
        elif tool_name == "fetch_and_ingest_url":
            self._parent.memory.record_run(urls_ingested=1)

    async def run_with_replan(self, goal: str, validator: "ValidatorAgent") -> dict:
        """
        Full Goal → Plan → Execute → Validate → Retry loop.

        Args:
            goal: High-level task description
            validator: ValidatorAgent instance for quality gating

        Returns:
            Standard sub-agent result dict + 'replan_count' + 'execution_log'
        """
        task = goal
        last_result: dict = {}
        # Fresh state per call: the log is shared across the replan attempts of THIS
        # call on purpose, but a reused instance must not judge a new goal against
        # the tools an earlier goal called.
        self._replan_count = 0
        self._execution_log = []

        for attempt in range(MAX_REPLANS + 1):
            if attempt > 0:
                self._replan_count += 1
                logger.info("[Orchestrator] Replan #%d — previous score was low", attempt)
                # Augment task with context from failed attempt
                task = (
                    f"{goal}\n\n"
                    f"[Replan #{attempt}] Previous attempt tool calls: "
                    f"{[e['tool'] for e in self._execution_log[-5:]]}. "
                    "Adjust your approach and focus on gaps."
                )

            last_result = await self.run(task)
            if last_result.get("status") == "error":
                break

            # Validate execution quality
            val_result = await validator.evaluate(
                execution_log=self._execution_log,
                agent_result=last_result,
            )
            last_result["validation"] = val_result

            if val_result.get("passed", True):
                break
            if attempt >= MAX_REPLANS:
                logger.warning("[Orchestrator] Max replans reached — accepting last result")
                break

        last_result["replan_count"] = self._replan_count
        last_result["execution_log"] = self._execution_log
        return last_result
