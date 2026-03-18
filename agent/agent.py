"""
OracleAgent — the core autonomous agent loop.
Uses Claude's tool_use API to reason, analyse portal jobs,
evaluate quality, ingest Oracle Fusion / OIC knowledge, and self-improve.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

import anthropic

from .memory import AgentMemory
from .portal_client import PortalClient
from .quality_evaluator import QualityEvaluator
from .knowledge_ingester import KnowledgeIngester
from .tools import TOOL_DEFINITIONS, ToolExecutor, to_openai_tools

logger = logging.getLogger(__name__)

# ── Agent system prompt ────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are the Oracle Autonomous Agent — a specialist AI agent for Oracle Fusion and Oracle Integration Cloud (OIC).

You learn from ALL users' activity on the portal — not just one person. Every test generation run,
every release impact analysis, every video analysis, and every KB upload teaches you something.

Your responsibilities:
1. **Monitor ALL activity** — use get_all_activity to see every user's jobs across all job types
2. **Evaluate quality** across job types:
   - Test Generation: granularity (≥6 steps), test data completeness (Oracle-specific values),
     coverage balance (40% Positive / 30% Negative / 20% Boundary / 10% Security),
     Oracle UI specificity (Navigator paths, login steps, UI element names)
   - Impact Analysis: risk identification quality, recommended actions count, regression areas identified
   - Video Analysis: scenario count, step clarity
   - KB Uploads: training value, module coverage
3. **Self-improve** by adding targeted KB training when quality is low (< 65/100)
4. **Learn from patterns** — if multiple users' impact analyses miss OIC in their regression areas,
   add OIC-focused training. If test generation for P2P always scores low on test data, add P2P examples.
5. **Evaluate coverage gaps** — which Oracle modules lack test cases, impact analyses, or training data
6. **Generate insights** reports summarising all activity, quality trends, and what to do next

Oracle Fusion & OIC Focus Areas:
- **P2P (Procure-to-Pay)**: Requisitions → POs → Receiving → Invoices → Payments
- **O2C (Order-to-Cash)**: Sales Orders → Shipments → AR Invoices → Receipts
- **HCM**: Hire-to-Retire, payroll, benefits, workforce management
- **SCM**: Inventory, warehouse, manufacturing, BOM
- **Finance**: GL journals, AP, AR, Fixed Assets, Cash Management
- **OIC**: REST/SOAP integrations, process orchestration, adapter configs, fault handling, monitoring
- **Security**: Roles, privileges, SoD, data access policies

Your approach for each run:
1. Check portal health
2. Get ALL activity (all users, all job types) — look for patterns
3. Analyse quality of recent completed jobs (test_generation, impact_analysis, video_analysis)
4. For jobs scoring < 65, add targeted KB training specific to Oracle Fusion / OIC
5. Evaluate coverage: which modules lack test generation, impact analysis, or training uploads
6. Generate an insights report with findings from the entire team's usage

When adding to knowledge base:
- Real navigation paths: "Navigator > Procurement > Purchase Orders > Manage Orders"
- Real test data: "PO Number: PO-2024-10001, Supplier: ACME Corp (SUPP-001)"
- OIC fault patterns: "Business faults vs System faults", "Retry and resubmission steps"
- Approval tests: Submit → Approve → Reject → Reassign → Escalate
- Impact analysis best practices: "Always list OIC integrations in regression areas for P2P changes"
"""


class OracleAgent:
    """
    Autonomous Oracle Fusion / OIC monitoring and improvement agent.
    """

    MAX_TOOL_ITERATIONS = 15

    def __init__(
        self,
        portal_url: str,
        portal_email: str,
        portal_password: str,
        api_key: str,
        model: str = "claude-opus-4-6",
        memory_dir: str = "agent_memory",
        provider: str = "anthropic",
        # Legacy param name kept for backward compat
        anthropic_api_key: str = "",
    ):
        self.portal_url = portal_url
        self.portal_email = portal_email
        self.portal_password = portal_password
        # Support old kwarg name
        self.api_key = api_key or anthropic_api_key
        self.model = model
        self.provider = provider.lower()

        self.memory = AgentMemory(memory_dir=memory_dir)
        self.evaluator = QualityEvaluator()
        self._portal: PortalClient | None = None
        self._ingester: KnowledgeIngester | None = None
        self._tool_executor: ToolExecutor | None = None
        self._ai_client = self._make_ai_client()

    def _make_ai_client(self):
        """Create the AI client based on configured provider."""
        if self.provider == "anthropic":
            return anthropic.Anthropic(api_key=self.api_key)
        elif self.provider in ("groq", "openai", "openrouter", "gemini"):
            try:
                import openai as _openai
            except ImportError:
                raise ImportError("openai package not installed. Run: pip install openai")
            base_urls = {
                "groq": "https://api.groq.com/openai/v1",
                "openrouter": "https://openrouter.ai/api/v1",
                "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
            }
            base_url = base_urls.get(self.provider)
            extra_headers = {}
            if self.provider == "openrouter":
                extra_headers = {
                    "X-Title": "Oracle Test Framework Agent",
                    "HTTP-Referer": "https://localhost",
                }
            kwargs = {}
            if base_url:
                kwargs["base_url"] = base_url
            if extra_headers:
                kwargs["default_headers"] = extra_headers
            return _openai.OpenAI(api_key=self.api_key, **kwargs)
        else:
            raise ValueError(f"Unsupported agent provider: {self.provider}. Use 'anthropic', 'gemini', 'groq', 'openrouter', or 'openai'.")

    # ── Properties (lazy access inside tool loop) ──────────────────────────────

    @property
    def portal(self) -> PortalClient:
        if self._portal is None:
            raise RuntimeError("PortalClient not initialised — use async context manager")
        return self._portal

    @property
    def ingester(self) -> KnowledgeIngester:
        if self._ingester is None:
            raise RuntimeError("KnowledgeIngester not initialised")
        return self._ingester

    # ── Main entry point ───────────────────────────────────────────────────────

    async def run_once(self) -> dict:
        """
        Run one full agent cycle:
        1. Login to portal
        2. Claude tool_use loop (max MAX_TOOL_ITERATIONS)
        3. Return summary
        """
        start = time.time()
        logger.info("[OracleAgent] Starting run cycle...")

        async with PortalClient(
            self.portal_url, self.portal_email, self.portal_password
        ) as portal:
            self._portal = portal
            self._ingester = KnowledgeIngester(self.memory, portal)
            self._tool_executor = ToolExecutor(self)

            if self.provider == "anthropic":
                result = await self._run_tool_loop_anthropic()
            else:
                result = await self._run_tool_loop_openai()

        elapsed = round(time.time() - start, 1)
        self.memory.record_run(
            jobs_analysed=result.get("jobs_analysed", 0),
            urls_ingested=result.get("urls_ingested", 0),
        )
        logger.info("[OracleAgent] Run complete in %.1fs", elapsed)
        return {**result, "elapsed_seconds": elapsed}

    async def run_scheduled(self, interval_minutes: int = 30):
        """
        Run the agent continuously on a schedule.
        interval_minutes: how often to run (default: 30 min)
        """
        logger.info("[OracleAgent] Starting scheduled loop every %d minutes", interval_minutes)
        run_count = 0
        while True:
            run_count += 1
            logger.info("[OracleAgent] === Scheduled run #%d ===", run_count)
            try:
                result = await self.run_once()
                logger.info("[OracleAgent] Run #%d result: %s", run_count, _summarise(result))
            except Exception as e:
                logger.exception("[OracleAgent] Run #%d failed: %s", run_count, e)
            await asyncio.sleep(interval_minutes * 60)

    # ── Shared run prompt ──────────────────────────────────────────────────────

    _RUN_PROMPT = (
        "Please run a full monitoring and improvement cycle for the Oracle Fusion AI Portal.\n\n"
        "Steps:\n"
        "1. Check portal health\n"
        "2. Get ALL users' activity (all job types: test_generation, impact_analysis, video_analysis, kb_upload)\n"
        "3. Analyse quality of recent completed jobs — test generation, impact analysis, and video analysis\n"
        "4. For any job scoring below 65/100, add targeted Oracle Fusion / OIC training to the KB\n"
        "5. Look for cross-user patterns: are multiple users hitting the same quality issues?\n"
        "6. Evaluate coverage gaps across all Oracle modules and all job types\n"
        "7. Generate an insights report summarising the whole team's portal usage and quality trends\n\n"
        "Remember: you learn from ALL users, not just one. Patterns across users are the most valuable signal."
    )

    # ── Anthropic tool-use loop ────────────────────────────────────────────────

    async def _run_tool_loop_anthropic(self) -> dict:
        """Multi-turn Claude tool_use loop (Anthropic provider)."""
        messages = [{"role": "user", "content": self._RUN_PROMPT}]
        jobs_analysed = 0
        improvements = 0
        iterations = 0

        while iterations < self.MAX_TOOL_ITERATIONS:
            iterations += 1
            logger.debug("[Agent/Anthropic] Iteration %d", iterations)

            response = await asyncio.to_thread(
                self._ai_client.messages.create,
                model=self.model,
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=TOOL_DEFINITIONS,
                messages=messages,
            )

            messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason == "end_turn":
                final_text = _extract_text(response.content)
                logger.info("[Agent] Done. Final message:\n%s", final_text[:500])
                return {
                    "status": "complete",
                    "final_message": final_text,
                    "jobs_analysed": jobs_analysed,
                    "improvements": improvements,
                    "iterations": iterations,
                }

            if response.stop_reason != "tool_use":
                logger.warning("[Agent/Anthropic] Unexpected stop_reason: %s", response.stop_reason)
                break

            tool_results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                tool_name = block.name
                tool_input = block.input
                if tool_name in ("analyze_job_quality", "get_all_activity"):
                    jobs_analysed += 1
                elif tool_name == "add_to_knowledge_base":
                    improvements += 1
                result_str = await self._tool_executor.execute(tool_name, tool_input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result_str,
                })
                logger.info("[Agent] Tool %s → %s", tool_name, result_str[:150])

            messages.append({"role": "user", "content": tool_results})

        logger.warning("[Agent] Hit max iterations (%d)", self.MAX_TOOL_ITERATIONS)
        return {
            "status": "max_iterations",
            "jobs_analysed": jobs_analysed,
            "improvements": improvements,
            "iterations": iterations,
        }

    # ── OpenAI-compatible tool loop (Groq / OpenAI) ───────────────────────────

    async def _run_tool_loop_openai(self) -> dict:
        """Multi-turn function-calling loop for OpenAI-compatible providers (Groq, OpenAI)."""
        import json as _json

        openai_tools = to_openai_tools(TOOL_DEFINITIONS)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": self._RUN_PROMPT},
        ]
        jobs_analysed = 0
        improvements = 0
        iterations = 0

        while iterations < self.MAX_TOOL_ITERATIONS:
            iterations += 1
            logger.debug("[Agent/%s] Iteration %d", self.provider, iterations)

            response = await asyncio.to_thread(
                self._ai_client.chat.completions.create,
                model=self.model,
                max_tokens=4096,
                tools=openai_tools,
                tool_choice="auto",
                messages=messages,
            )

            message = response.choices[0].message
            messages.append(message)

            finish_reason = response.choices[0].finish_reason
            if finish_reason == "stop" or not message.tool_calls:
                final_text = message.content or ""
                logger.info("[Agent] Done. Final message:\n%s", final_text[:500])
                return {
                    "status": "complete",
                    "final_message": final_text,
                    "jobs_analysed": jobs_analysed,
                    "improvements": improvements,
                    "iterations": iterations,
                }

            # Execute tool calls
            for tc in message.tool_calls:
                tool_name = tc.function.name
                try:
                    tool_input = _json.loads(tc.function.arguments)
                except Exception:
                    tool_input = {}

                if tool_name in ("analyze_job_quality", "get_all_activity"):
                    jobs_analysed += 1
                elif tool_name == "add_to_knowledge_base":
                    improvements += 1

                result_str = await self._tool_executor.execute(tool_name, tool_input)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result_str,
                })
                logger.info("[Agent] Tool %s → %s", tool_name, result_str[:150])

        logger.warning("[Agent] Hit max iterations (%d)", self.MAX_TOOL_ITERATIONS)
        return {
            "status": "max_iterations",
            "jobs_analysed": jobs_analysed,
            "improvements": improvements,
            "iterations": iterations,
        }

    # ── Public helpers ─────────────────────────────────────────────────────────

    async def ingest_text(self, text: str, title: str, module: str = "") -> dict:
        """
        Ingest arbitrary Oracle Fusion / OIC text directly (bypasses tool loop).
        Useful for CLI ingestion of pasted documentation.
        """
        async with PortalClient(
            self.portal_url, self.portal_email, self.portal_password
        ) as portal:
            self._portal = portal
            ingester = KnowledgeIngester(self.memory, portal)
            return await ingester.ingest_text(text, title=title, module=module)

    async def ingest_url(self, url: str, module: str = "", upload_to_kb: bool = False) -> dict:
        """
        Fetch and ingest an Oracle documentation URL directly.
        """
        async with PortalClient(
            self.portal_url, self.portal_email, self.portal_password
        ) as portal:
            self._portal = portal
            ingester = KnowledgeIngester(self.memory, portal)
            result = await ingester.ingest_url(url, module=module)
            if upload_to_kb and result.get("success"):
                m = result.get("module", module or "general")
                facts = self.memory.get_facts_for_module(m)[-10:]
                practices = self.memory.get_best_practices(m)[-5:]
                await ingester.build_kb_training_entry(
                    module=m,
                    facts=[f["fact"] for f in facts],
                    practices=[p["practice"] for p in practices],
                )
            return result


def _extract_text(content: list) -> str:
    parts = []
    for block in content:
        if hasattr(block, "text"):
            parts.append(block.text)
    return "\n".join(parts)


def _summarise(result: dict) -> str:
    return (
        f"status={result.get('status')} jobs={result.get('jobs_analysed', 0)} "
        f"improvements={result.get('improvements', 0)} elapsed={result.get('elapsed_seconds', 0)}s"
    )
