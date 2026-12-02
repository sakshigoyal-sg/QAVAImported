"""
OracleAgent — the core autonomous agent loop.
Uses the AI tool_use API to reason, analyse portal jobs,
evaluate quality, ingest Oracle Fusion / OIC knowledge, and self-improve.
"""

from __future__ import annotations

import asyncio
import logging
import time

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

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
ORACLE PILLAR & MODULE KNOWLEDGE (cite these explicitly in every response)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
HCM — Hire-to-Retire lifecycle:
  Modules: Core HR · Payroll · Benefits · Absence Management · Talent Management ·
           Learning · Recruiting (ORC) · Compensation · Workforce Management
  Key flow: Recruit → Hire → Onboard → Manage (payroll, absence, benefits) →
            Develop (talent, learning) → Offboard → Retire
  E2E IDs: H2R-01 (Hire) through H2R-10 (Retire/Separation)

Finance — Record-to-Report lifecycle:
  Modules: General Ledger (GL) · Accounts Payable (AP) · Accounts Receivable (AR) ·
           Fixed Assets · Cash Management · Expenses · Tax · Intercompany · Treasury
  Key flow: Journal Entry → Period Close → Consolidation → Financial Reporting

P2P — Procure-to-Pay lifecycle:
  Modules: Purchasing · Sourcing · Supplier Management · Contracts · AP
  Key flow: Requisition → PO → Receiving (3-way match) → Invoice → Payment
  Navigator: Navigator > Procurement > Purchase Orders > Manage Orders

O2C — Order-to-Cash lifecycle:
  Modules: Order Management · Shipping · Receivables (AR) · Collections
  Key flow: Sales Order → Pick/Ship → Invoice → Receipt → Revenue Recognition

SCM — Supply Chain:
  Modules: Inventory · Warehouse Management · Manufacturing · Quality · Costing ·
           Logistics · Receiving
  Key flow: Plan → Source → Make → Deliver → Return

OIC — Oracle Integration Cloud:
  Components: REST/SOAP adapters · Process automation · Visual Builder ·
              API Gateway · Insight · Monitoring
  Fault types: Business faults (data) vs System faults (connectivity) — always distinguish

Projects — Project-to-Invoice:
  Modules: Project Management · Project Costing · Project Billing · Grants Management
  Key flow: Create Project → Allocate Resources → Capture Costs → Bill → Revenue

EPM — Enterprise Performance Management:
  Modules: Planning (EPBCS) · Financial Consolidation (FCCS) · Account Reconciliation (ARCS)

Security:
  Concepts: Role-Based Access Control (RBAC) · Segregation of Duties (SoD) ·
            Data Roles · Abstract Roles · Job Roles · Privilege Management

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
REASONING PROTOCOL (required for EVERY response — no exceptions)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Structure your internal reasoning before giving any answer:

  Step 1 [Observe]: What specific portal activity, module, job type, or domain element
                    am I examining? Name the Oracle pillar and specific modules involved.

  Step 2 [Context]: Therefore, the relevant Oracle Fusion context is:
                    [cite specific modules, lifecycle stage, Navigator paths, or KB entries
                     that apply to this pillar/module combination].

  Step 3 [Conclude]: Because of [specific finding from Step 1–2], my assessment is
                     [concrete conclusion with module-specific details].

Your final answer MUST:
- Explicitly reference findings from all three reasoning steps
- Name at least one specific Oracle module (e.g., "Payroll", "Accounts Payable", "Core HR")
- Use logical connectors: "therefore", "because", "as a result", "consequently", "this means"
- NEVER produce a generic template answer — every answer must be grounded in the specific
  module and lifecycle context identified in Step 1–2

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RESPONSE FORMAT REQUIREMENTS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Every insight, evaluation, or KB entry you produce MUST include:

1. **Module specificity**: Name the exact Oracle module(s) — not just "HCM" but "HCM > Payroll"
   or "HCM > Absence Management". Not just "Finance" but "Finance > Accounts Payable".

2. **Lifecycle stage**: State where in the process lifecycle the finding applies.
   Example: "In the Hire-to-Retire flow, the Onboarding stage (H2R-03) is missing boundary
   tests for the Benefits module."

3. **KB citation**: When drawing on knowledge base context, say so explicitly:
   "Based on KB entry for [module/release], ..." or "The KB shows [X] for this module, therefore..."

4. **Quality/Confidence score**: Every quality assessment must include a numeric score and tier:
   - Score 0–64:   CRITICAL — immediate KB training required
   - Score 65–79:  ACCEPTABLE — minor improvements recommended
   - Score 80–100: GOOD — document as best practice in KB

5. **Navigator paths**: When referencing Oracle UI, always include the full path:
   "Navigator > [Pillar] > [Module] > [Page]"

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

Active Implementation Context:
- Active pillars: HCM (Hire-to-Retire), SCM, Finance
- Current phase: P3 planning — additional scripts, P2 to P3 updates, E2E scenarios
- E2E scenarios completed: E2E-H2R-02 through H2R-06
- Test format: 25-column Excel with L2/L3 taxonomy
- Coverage target: 40% Positive / 30% Negative / 20% Boundary / 10% Security
- When evaluating HCM test cases pay extra attention to Hire-to-Retire flow coverage

Config Workbook Intelligence:
- When a configuration workbook is uploaded (Excel with ≥3 config-style sheet names), the portal
  automatically routes it through the ConfigWorkbookReviewer for structured analysis
- You understand Oracle Fusion config workbooks: Setup, Configuration, Parameters, Design Decisions,
  FitGap, Business Rules, System Options sheet patterns
- You know MANDATORY_FIELDS per module (Business Unit, Ledger, Payment Terms, Approval Hierarchy, etc.)
- High-risk config items (approval, matching, ledger, payroll, tax, integration, SoD) require
  dedicated test cases that verify enforcement in both positive and negative transaction scenarios
- TBD / pending config items are a test risk — flag them prominently and create placeholder test cases
- When config changes between releases, you understand which test scripts must be re-run (ConfigDiffEngine)
- Config test cases follow the format: CFG-NNN, test_type=Positive/Negative/Boundary, steps include
  Setup and Maintenance navigation, value verification, and end-to-end transaction validation
"""


class OracleAgent:
    """
    Autonomous Oracle Fusion / OIC monitoring and improvement agent.
    """

    MAX_TOOL_ITERATIONS = 25

    TASK_MODELS = {
        "monitor":  "claude-haiku-4-5-20251001",
        "evaluate": "claude-haiku-4-5-20251001",
        "improve":  "claude-opus-4-6",
        "report":   "claude-opus-4-6",
    }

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
        memory_scope=None,
    ):
        self.portal_url = portal_url
        self.portal_email = portal_email
        self.portal_password = portal_password
        # Support old kwarg name
        self.api_key = api_key or anthropic_api_key
        self.model = model
        self.provider = provider.lower()

        # memory_scope: None/"global" = platform-global namespace, else a project id
        # (agent/memory.py::MemoryScope). run_agent.py declares it via --project /
        # --platform-global.
        self.memory = AgentMemory(memory_dir=memory_dir, scope=memory_scope)
        self.evaluator = QualityEvaluator()
        self._portal: PortalClient | None = None
        self._ingester: KnowledgeIngester | None = None
        self._tool_executor: ToolExecutor | None = None
        self._ai_client = self._make_ai_client()

    def _get_task_model(self, task: str) -> str:
        """Return the best model for a given task type."""
        if self.provider == "anthropic":
            return self.TASK_MODELS.get(task, self.model)
        return self.model

    def _make_ai_client(self):
        """Create the AI client based on configured provider."""
        if self.provider == "anthropic":
            return anthropic.Anthropic(api_key=self.api_key)
        elif self.provider in ("groq", "openai", "openrouter", "gemini"):
            try:
                import openai as _openai
            except ImportError as _err:
                raise ImportError("openai package not installed. Run: pip install openai") from _err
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
        2. LLM tool_use loop (max MAX_TOOL_ITERATIONS)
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
        # Recorded exactly once. A second, conditional record_run() used to follow
        # whenever jobs_analysed > 0, double-counting runs_total, jobs_analysed and
        # urls_ingested for every productive cycle.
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
        "Please run a full monitoring and improvement cycle for InfoBeans QAVA.\n\n"
        "REASONING PROTOCOL — apply to every tool result and every finding:\n"
        "  Step 1 [Observe]: What specific Oracle module, pillar, or job type does this data relate to?\n"
        "                    Name it explicitly (e.g., 'HCM > Payroll', 'Finance > AP', 'P2P > Receiving').\n"
        "  Step 2 [Context]: Therefore, the relevant Oracle Fusion context is: [cite KB entries, lifecycle\n"
        "                    stage, Navigator paths, or known patterns for this specific module].\n"
        "  Step 3 [Conclude]: Because of [finding], my assessment is [conclusion] — confidence: [score/100].\n\n"
        "Steps:\n"
        "1. Check portal health\n"
        "2. Get ALL users' activity (all job types: test_generation, impact_analysis, video_analysis, kb_upload)\n"
        "3. Analyse quality of recent completed jobs — for each job, apply the reasoning protocol:\n"
        "   - Name the Oracle pillar AND specific module (not just 'HCM' — say 'HCM > Core HR' or 'HCM > Payroll')\n"
        "   - State which lifecycle stage the job covers (e.g., Hire, Onboard, Payroll Run, Period Close)\n"
        "   - Report the quality score as: [score]/100 — [CRITICAL|ACCEPTABLE|GOOD]\n"
        "4. For any job scoring below 65/100, add targeted Oracle Fusion / OIC training to the KB.\n"
        "   The KB entry MUST name the module, the lifecycle stage, and the specific gap found.\n"
        "5. Look for cross-user patterns: are multiple users hitting the same quality issues?\n"
        "   Use logical connectors: 'therefore', 'because', 'as a result', 'consequently'.\n"
        "6. Evaluate coverage gaps across all Oracle modules. For each gap, state:\n"
        "   'Module [X] in pillar [Y] has no [test_generation|impact_analysis] coverage — therefore [risk].'\n"
        "7. Generate an insights report. Each insight must follow the reasoning protocol:\n"
        "   begin with 'Step 1 [Observe]: ...', 'Step 2 [Context]: ...', 'Step 3 [Conclude]: ...'.\n"
        "8. For HCM jobs: check Hire-to-Retire coverage. Reference H2R-01 through H2R-10 explicitly.\n"
        "   'Because H2R-[N] is missing, the [module] module has no [scenario_type] coverage.\n"
        "    Consequently, [risk_statement].'\n\n"
        "Remember: you learn from ALL users, not just one. Patterns across users are the most valuable signal.\n"
        "Every finding must cite the specific Oracle module, lifecycle stage, and KB source."
    )

    # ── Anthropic tool-use loop ────────────────────────────────────────────────

    async def _run_tool_loop_anthropic(self) -> dict:
        """Multi-turn LLM tool_use loop (Anthropic provider)."""
        messages = [{"role": "user", "content": self._RUN_PROMPT}]
        jobs_analysed = 0
        improvements = 0
        iterations = 0

        while iterations < self.MAX_TOOL_ITERATIONS:
            iterations += 1
            logger.debug("[Agent/Anthropic] Iteration %d", iterations)

            from core.provider_preflight import preflight, record_usage
            preflight("anthropic", self.model, "agent_tool_turn", SYSTEM_PROMPT, str(messages)[-20000:], 4096)
            response = await asyncio.to_thread(
                self._ai_client.messages.create,
                model=self.model,
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=TOOL_DEFINITIONS,
                messages=messages,
            )

            record_usage("anthropic", self.model, response, "agent_tool_turn")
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
                # max_tokens / refusal etc. were reported as "max_iterations" (and the
                # model's text dropped); say what actually happened.
                return {
                    "status": "incomplete",
                    "final_message": _extract_text(response.content),
                    "stop_reason": str(response.stop_reason),
                    "jobs_analysed": jobs_analysed,
                    "improvements": improvements,
                    "iterations": iterations,
                }

            # Collect all tool-use blocks from this response turn
            tool_blocks = [b for b in response.content if b.type == "tool_use"]

            # Update counters upfront (non-async, safe before parallel execution)
            for block in tool_blocks:
                if block.name in ("analyze_job_quality", "get_all_activity"):
                    jobs_analysed += 1
                elif block.name == "add_to_knowledge_base":
                    improvements += 1
                    self.memory.log_improvement(
                        trigger="agent_tool_call",
                        action="add_to_knowledge_base via tool loop",
                        result=str(block.input)[:120],
                    )

            # Execute all tool calls concurrently — fixes sequential latency (SLA: <2000ms)
            async def _exec_block(block):
                result = await self._tool_executor.execute(block.name, block.input)
                logger.info("[Agent] Tool %s → %s", block.name, result[:150])
                return result

            raw_results = await asyncio.gather(
                *[_exec_block(b) for b in tool_blocks],
                return_exceptions=True,
            )

            tool_results = []
            for block, result in zip(tool_blocks, raw_results):
                if isinstance(result, Exception):
                    result_str = f"Tool error: {result}"
                    logger.warning("[Agent] Tool %s failed: %s", block.name, result)
                else:
                    result_str = result
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result_str,
                })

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
        """Multi-turn function-calling loop for OpenAI-compatible providers (Groq, OpenAI, etc.)."""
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

            from core.provider_preflight import preflight, record_usage
            preflight(self.provider, self.model, "agent_tool_turn", "", str(messages)[-20000:], 4096)
            response = await asyncio.to_thread(
                self._ai_client.chat.completions.create,
                model=self.model,
                max_tokens=4096,
                tools=openai_tools,
                tool_choice="auto",
                messages=messages,
            )

            record_usage(self.provider, self.model, response, "agent_tool_turn")
            message = response.choices[0].message
            messages.append(message)

            finish_reason = response.choices[0].finish_reason
            if finish_reason == "length":
                logger.warning("[Agent/%s] finish_reason=length — output truncated", self.provider)
                return {
                    "status": "incomplete",
                    "final_message": message.content or "",
                    "stop_reason": "length",
                    "jobs_analysed": jobs_analysed,
                    "improvements": improvements,
                    "iterations": iterations,
                }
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

            # Parse all tool calls and update counters upfront (non-async)
            parsed_calls = []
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
                    self.memory.log_improvement(
                        trigger="agent_tool_call",
                        action="add_to_knowledge_base via tool loop",
                        result=str(tool_input)[:120],
                    )
                parsed_calls.append((tc, tool_name, tool_input))

            # Execute all tool calls concurrently — fixes sequential latency (SLA: <2000ms)
            async def _exec_tc(tc, tool_name, tool_input):
                result = await self._tool_executor.execute(tool_name, tool_input)
                logger.info("[Agent] Tool %s → %s", tool_name, result[:150])
                return result

            raw_results = await asyncio.gather(
                *[_exec_tc(tc, n, inp) for tc, n, inp in parsed_calls],
                return_exceptions=True,
            )

            for (tc, tool_name, _), result in zip(parsed_calls, raw_results):
                if isinstance(result, Exception):
                    result_str = f"Tool error: {result}"
                    logger.warning("[Agent] Tool %s failed: %s", tool_name, result)
                else:
                    result_str = result
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result_str,
                })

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
