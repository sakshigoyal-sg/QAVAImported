"""
Sub-agent classes for the Manager Agent architecture.

Each sub-agent:
- Holds a reference to the parent OracleAgent (for portal, memory, executor, AI client)
- Has a scoped TOOL_NAMES list (subset of the full TOOL_DEFINITIONS)
- Has its own SYSTEM_PROMPT focused on its specialisation
- Runs its own LLM tool loop (Anthropic or OpenAI-compatible) via the parent's infrastructure

Four concrete sub-agents:
  MonitoringAgent  — portal health + activity monitoring
  QualityAgent     — job quality evaluation + KB improvement
  KnowledgeAgent   — URL ingestion + KB enrichment
  ReportAgent      — coverage evaluation + insights reporting
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .agent import OracleAgent

from .tools import TOOL_DEFINITIONS, to_openai_tools

logger = logging.getLogger(__name__)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _extract_text(content: list) -> str:
    parts = []
    for block in content:
        if hasattr(block, "text"):
            parts.append(block.text)
    return "\n".join(parts)


def _truncate(d: dict, max_len: int = 100) -> str:
    s = json.dumps(d, default=str)
    return s[:max_len] + "..." if len(s) > max_len else s


# ── Base class ─────────────────────────────────────────────────────────────────

class SubAgentBase:
    """
    Base class for all sub-agents in the Manager Agent architecture.

    Concrete sub-agents must set:
      TOOL_NAMES   — list of tool names this sub-agent is allowed to call
      SYSTEM_PROMPT — system instructions for the LLM
    """

    TOOL_NAMES: list[str] = []
    SYSTEM_PROMPT: str = "You are an Oracle Fusion AI sub-agent."
    MAX_TOOL_ITERATIONS: int = 15

    def __init__(self, parent: "OracleAgent"):
        self._parent = parent

    # ── Scoped tool helpers ────────────────────────────────────────────────────

    def _scoped_tools(self) -> list[dict]:
        """Return the subset of TOOL_DEFINITIONS matching TOOL_NAMES."""
        names = set(self.TOOL_NAMES)
        return [t for t in TOOL_DEFINITIONS if t["name"] in names]

    def _scoped_openai_tools(self) -> list[dict]:
        """Return scoped tools in OpenAI function-calling format."""
        return to_openai_tools(self._scoped_tools())

    # ── Main entry point ───────────────────────────────────────────────────────

    async def run(self, task: str) -> dict:
        """
        Run the sub-agent on a given task description.

        Returns:
            {
                "status":          "complete" | "max_iterations" | "error",
                "result":          <final LLM message text>,
                "iterations":      <int>,
                "tool_calls_made": <int>,
            }
        """
        logger.info("[%s] Starting task: %s", self.__class__.__name__, task[:120])
        try:
            if self._parent.provider == "anthropic":
                return await self._run_tool_loop_anthropic(task)
            else:
                return await self._run_tool_loop_openai(task)
        except Exception as exc:
            logger.exception("[%s] Task failed: %s", self.__class__.__name__, exc)
            return {
                "status": "error",
                "result": str(exc),
                "iterations": 0,
                "tool_calls_made": 0,
            }

    # ── Anthropic tool-use loop ────────────────────────────────────────────────

    async def _run_tool_loop_anthropic(self, task: str) -> dict:
        """Multi-turn LLM tool_use loop (Anthropic provider)."""
        scoped = self._scoped_tools()
        messages = [{"role": "user", "content": task}]
        tool_calls_made = 0
        iterations = 0

        while iterations < self.MAX_TOOL_ITERATIONS:
            iterations += 1
            logger.debug("[%s/Anthropic] Iteration %d", self.__class__.__name__, iterations)

            response = await asyncio.to_thread(
                self._parent._ai_client.messages.create,
                model=self._parent.model,
                max_tokens=4096,
                system=self.SYSTEM_PROMPT,
                tools=scoped,
                messages=messages,
            )

            messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason == "end_turn":
                final_text = _extract_text(response.content)
                logger.info("[%s] Done after %d iterations.", self.__class__.__name__, iterations)
                return {
                    "status": "complete",
                    "result": final_text,
                    "iterations": iterations,
                    "tool_calls_made": tool_calls_made,
                }

            if response.stop_reason != "tool_use":
                logger.warning(
                    "[%s/Anthropic] Unexpected stop_reason: %s",
                    self.__class__.__name__, response.stop_reason,
                )
                # e.g. max_tokens / refusal. This used to `break` into the
                # "max_iterations" result below — wrong label, and the text the model
                # did produce was thrown away. Report it as what it is.
                return {
                    "status": "incomplete",
                    "result": _extract_text(response.content),
                    "stop_reason": str(response.stop_reason),
                    "iterations": iterations,
                    "tool_calls_made": tool_calls_made,
                }

            tool_results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                tool_name = block.name
                tool_input = block.input
                tool_calls_made += 1
                self._on_tool_call(tool_name, tool_input)
                result_str = await self._parent._tool_executor.execute(tool_name, tool_input)
                self._on_tool_result(tool_name, tool_input, result_str)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result_str,
                })
                logger.info(
                    "[%s] Tool %s → %s",
                    self.__class__.__name__, tool_name, result_str[:150],
                )

            messages.append({"role": "user", "content": tool_results})

        logger.warning("[%s] Hit max iterations (%d)", self.__class__.__name__, self.MAX_TOOL_ITERATIONS)
        return {
            "status": "max_iterations",
            "result": "",
            "iterations": iterations,
            "tool_calls_made": tool_calls_made,
        }

    # ── OpenAI-compatible tool loop ────────────────────────────────────────────

    async def _run_tool_loop_openai(self, task: str) -> dict:
        """Multi-turn function-calling loop for OpenAI-compatible providers."""
        scoped_openai = self._scoped_openai_tools()
        messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": task},
        ]
        tool_calls_made = 0
        iterations = 0

        while iterations < self.MAX_TOOL_ITERATIONS:
            iterations += 1
            logger.debug(
                "[%s/%s] Iteration %d",
                self.__class__.__name__, self._parent.provider, iterations,
            )

            from core.provider_preflight import preflight, record_usage
            preflight(self._parent.provider, self._parent.model, "agent_sub_turn", "", str(messages)[-20000:], 4096)
            response = await asyncio.to_thread(
                self._parent._ai_client.chat.completions.create,
                model=self._parent.model,
                max_tokens=4096,
                tools=scoped_openai,
                tool_choice="auto",
                messages=messages,
            )

            record_usage(self._parent.provider, self._parent.model, response, "agent_sub_turn")
            message = response.choices[0].message
            messages.append(message)

            finish_reason = response.choices[0].finish_reason
            if finish_reason == "length":
                # Output hit the token cap: the text is cut off and any tool-call
                # arguments may be truncated JSON — do not execute them.
                logger.warning("[%s/%s] finish_reason=length", self.__class__.__name__, self._parent.provider)
                return {
                    "status": "incomplete",
                    "result": message.content or "",
                    "stop_reason": "length",
                    "iterations": iterations,
                    "tool_calls_made": tool_calls_made,
                }
            if finish_reason == "stop" or not message.tool_calls:
                final_text = message.content or ""
                logger.info("[%s] Done after %d iterations.", self.__class__.__name__, iterations)
                return {
                    "status": "complete",
                    "result": final_text,
                    "iterations": iterations,
                    "tool_calls_made": tool_calls_made,
                }

            for tc in message.tool_calls:
                tool_name = tc.function.name
                tool_calls_made += 1
                try:
                    tool_input = json.loads(tc.function.arguments)
                    if not isinstance(tool_input, dict):
                        raise ValueError("tool arguments must be a JSON object")
                except Exception:
                    # Previously fell back to {} and ran the tool with no arguments,
                    # which can act on defaults the model never chose. Tell the model
                    # instead and let it retry.
                    tool_input = {}
                    self._on_tool_call(tool_name, tool_input)
                    result_str = json.dumps({"error": "tool arguments were not valid JSON", "tool": tool_name})
                    self._on_tool_result(tool_name, tool_input, result_str)
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": result_str})
                    continue

                self._on_tool_call(tool_name, tool_input)
                result_str = await self._parent._tool_executor.execute(tool_name, tool_input)
                self._on_tool_result(tool_name, tool_input, result_str)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result_str,
                })
                logger.info(
                    "[%s] Tool %s → %s",
                    self.__class__.__name__, tool_name, result_str[:150],
                )

        logger.warning("[%s] Hit max iterations (%d)", self.__class__.__name__, self.MAX_TOOL_ITERATIONS)
        return {
            "status": "max_iterations",
            "result": "",
            "iterations": iterations,
            "tool_calls_made": tool_calls_made,
        }

    # ── Hook for subclasses ────────────────────────────────────────────────────

    def _on_tool_call(self, tool_name: str, tool_input: dict) -> None:
        """Called before each tool execution. Override to add tracking/side-effects."""
        pass

    def _on_tool_result(self, tool_name: str, tool_input: dict, result_str: str) -> None:
        """Called after each tool execution with the raw result string, so a subclass
        can tell a tool that ran from one that failed (see tool_result_failed)."""
        pass


def tool_result_failed(tool_name: str, result_str: str) -> bool:
    """True when a ToolExecutor result string is a failure payload.

    ToolExecutor.execute() never raises: a handler exception comes back as
    {"error": ..., "tool": <name>} and an unknown tool as {"error": ...}. Anything
    else — including a successful result that merely contains an "error" field
    next to real data — counts as success."""
    try:
        parsed = json.loads(result_str)
    except Exception:
        return False
    return (
        isinstance(parsed, dict)
        and bool(parsed.get("error"))
        and set(parsed) <= {"error", "tool"}
    )


# ── Concrete sub-agents ────────────────────────────────────────────────────────

class MonitoringAgent(SubAgentBase):
    """
    Monitors InfoBeans QAVA health and retrieves all user activity.
    Responsible for the first phase of each orchestrated cycle.
    """

    TOOL_NAMES = ["get_portal_health", "get_all_activity"]

    SYSTEM_PROMPT = """You are the Oracle Portal Monitoring Agent — a specialist sub-agent
responsible solely for observing portal health and gathering team activity data.

Your responsibilities:
1. Check portal health using get_portal_health to confirm the system is reachable and healthy.
2. Retrieve ALL users' activity using get_all_activity (all job types: test_generation,
   impact_analysis, video_analysis, kb_upload).
3. Summarise what you find: total jobs by type, any error states, recent activity trends.
4. Report back clearly so downstream agents (Quality, Knowledge, Report) can act on the data.

Be concise — your output is consumed by other agents, not directly by humans.
Focus on facts: counts, statuses, module distribution, any anomalies.
"""

    def _on_tool_call(self, tool_name: str, tool_input: dict) -> None:
        if tool_name == "get_all_activity":
            self._parent.memory.record_run(jobs_analysed=1)


class QualityAgent(SubAgentBase):
    """
    Evaluates job quality for recent portal jobs and adds targeted KB training
    when quality falls below the 65/100 threshold.
    """

    TOOL_NAMES = ["analyze_job_quality", "add_to_knowledge_base"]

    SYSTEM_PROMPT = """You are the Oracle Quality Agent — a specialist sub-agent responsible
for evaluating the quality of completed portal jobs and self-improving via KB training.

Your responsibilities:
1. Analyse completed jobs (test_generation, impact_analysis, video_analysis) using analyze_job_quality.
   You will receive a list of job IDs and their types from the monitoring phase.
2. For any job scoring below 65/100, immediately add targeted Oracle Fusion / OIC knowledge to
   the KB using add_to_knowledge_base.
3. Identify patterns: if multiple jobs from the same module score poorly, add module-specific training.

Oracle Fusion quality criteria:
- Test Generation: granularity ≥6 steps, Oracle-specific test data (PO numbers, supplier IDs),
  coverage balance (40% Positive / 30% Negative / 20% Boundary / 10% Security),
  Navigator path specificity.
- Impact Analysis: risk identification, recommended actions count, regression areas.
- Video Analysis: scenario count and step clarity.

When adding to KB, be specific:
- Use real Oracle navigation paths: "Navigator > Procurement > Purchase Orders"
- Use real test data patterns: "PO-2024-10001, Supplier: ACME Corp (SUPP-001)"
- For OIC: fault patterns, retry steps, adapter config specifics.

You will be given a set of job IDs to analyse. Work through them systematically.
"""

    def _on_tool_call(self, tool_name: str, tool_input: dict) -> None:
        if tool_name == "analyze_job_quality":
            self._parent.memory.record_run(jobs_analysed=1)
        elif tool_name == "add_to_knowledge_base":
            self._parent.memory.log_improvement(
                trigger="manager_quality_agent",
                action=f"add_to_knowledge_base: {tool_input.get('entry_type','?')} for {tool_input.get('module','?')}",
                result=str(tool_input.get("reason", ""))[:120],
            )


class KnowledgeAgent(SubAgentBase):
    """
    Fetches Oracle documentation URLs and enriches the knowledge base with
    extracted facts, navigation paths, and best practices.
    """

    TOOL_NAMES = ["fetch_and_ingest_url", "add_to_knowledge_base"]

    SYSTEM_PROMPT = """You are the Oracle Knowledge Agent — a specialist sub-agent responsible
for enriching the portal's knowledge base with Oracle Fusion and OIC documentation.

Your responsibilities:
1. Fetch and ingest Oracle documentation URLs using fetch_and_ingest_url.
   Prioritise docs.oracle.com and Oracle Support (support.oracle.com) URLs.
2. After ingestion, use add_to_knowledge_base to store structured knowledge:
   - OIC patterns (fault handling, retry, adapter configurations)
   - Business process documentation (P2P, O2C, HCM flows)
   - Best practices for test generation and impact analysis
3. Focus on gaps identified by the monitoring phase — modules with low training coverage.

Oracle Fusion & OIC knowledge priorities:
- OIC: REST/SOAP adapter configs, fault handling, resubmission, monitoring console navigation
- P2P: Requisition → PO → Receiving → Invoice → Payment flows with Navigator paths
- HCM: Hire-to-Retire flow, Workforce Management, Payroll integration points
- Finance: GL journals, AP/AR reconciliation, period close procedures
- Security: SoD rules, role assignment via Security Console, data access policies

When calling add_to_knowledge_base directly (without fetch_and_ingest_url):
- entry_type: oic_pattern for OIC topics, business_process for flows, best_practice for guidelines
- Always include a module and a descriptive reason.

You will receive guidance on which modules need knowledge enrichment.
"""

    def _on_tool_call(self, tool_name: str, tool_input: dict) -> None:
        if tool_name == "fetch_and_ingest_url":
            self._parent.memory.record_run(urls_ingested=1)
        elif tool_name == "add_to_knowledge_base":
            self._parent.memory.log_improvement(
                trigger="manager_knowledge_agent",
                action=f"add_to_knowledge_base: {tool_input.get('entry_type','?')} for {tool_input.get('module','?')}",
                result=str(tool_input.get("reason", ""))[:120],
            )


class ReportAgent(SubAgentBase):
    """
    Evaluates test coverage across all Oracle modules and generates a
    comprehensive insights report summarising the team's portal usage.
    """

    TOOL_NAMES = ["generate_insights_report", "evaluate_test_coverage"]

    SYSTEM_PROMPT = """You are the Oracle Report Agent — a specialist sub-agent responsible
for evaluating test coverage gaps and generating insights reports for the team.

Your responsibilities:
1. Use evaluate_test_coverage to identify which Oracle modules lack:
   - Test generation entries
   - Impact analysis entries
   - Training/KB uploads
   Focus especially on OIC fault handling and Security test cases.
2. Use generate_insights_report to produce a comprehensive markdown report covering:
   - Overall portal activity summary (from monitoring phase data)
   - Quality trends from the quality evaluation phase
   - Knowledge base coverage gaps and what was added
   - Module-by-module status (P2P, O2C, HCM, SCM, Finance, OIC, Security)
   - Actionable next steps prioritised by impact

Report structure:
- Executive Summary (2-3 sentences)
- Activity Overview (counts by job type, by module)
- Quality Analysis (average scores, low-scoring jobs, improvements made)
- Coverage Gaps (which modules need more test generation, impact analysis, or training)
- OIC-Specific Findings (always check — OIC is commonly under-covered)
- Recommendations (ordered by priority)

Your report will be logged to memory and returned to the ManagerAgent as the cycle summary.
"""

    def _on_tool_call(self, tool_name: str, tool_input: dict) -> None:
        # No special side-effects needed for report tools
        pass
