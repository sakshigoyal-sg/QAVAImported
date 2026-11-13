"""
E2E Scenario Builder

Constructs end-to-end test scenarios spanning multiple Oracle Fusion modules.
Every scenario is a logical chain of business steps (e.g. P2P: Requisition →
PO → Receiving → Invoice → Payment) with test cases sourced from the KB and
AI-generated additional coverage for gaps.

Platform services used (all mandatory per Shared Services Contract):
  - KnowledgeGraph    — TC retrieval by module + traversal
  - ModelRouter       — task-aware LLM dispatch (TaskType.TEST_GENERATION)
  - PromptStore       — "e2e_scenario_system" prompt (versioned, rollback-safe)
  - Telemetry         — span around every AI call
  - audit_log         — every scenario generation is audit-logged
  - EvaluationEngine  — auto-score the generated scenario

Scenario types and their module chains:
  P2P  (Procure-to-Pay):   Purchasing → Receiving → Accounts Payable → Cash Management → General Ledger
  H2R  (Hire-to-Retire):   Recruiting → Global Human Resources → Benefits → Compensation → Payroll → General Ledger
  O2C  (Order-to-Cash):    Order Management → Inventory Management → Accounts Receivable → Cash Management → General Ledger
  R2R  (Record-to-Report): Accounts Payable → Accounts Receivable → Fixed Assets → General Ledger → Intercompany Processing → Financial Consolidation → Financial Reporting
  S2P  (Source-to-Pay):    Sourcing → Supplier Management → Procurement Contracts → Purchasing → Receiving → Accounts Payable → Cash Management → General Ledger
"""
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Callable, Any

from core.knowledge_graph import KnowledgeGraph, EntityType, Relation
from core.knowledge_graph.graph import GLOBAL_ONLY_SCOPE
from core.knowledge_graph.ingestion import submit_observations
from core.knowledge_graph.producers.e2e_scenario import build_observation_batch as build_e2e_scenario_batch
from core.model_router import ModelRouter, TaskType
from core.prompt_store import PromptStore
from core.evaluation import EvaluationEngine

logger = logging.getLogger(__name__)


# ── Scenario type definitions ─────────────────────────────────────────────────

E2E_CHAINS: Dict[str, Dict] = {
    "P2P": {
        "name": "Procure-to-Pay",
        "modules": [
            "Purchasing",
            "Receiving",
            "Accounts Payable",
            "Cash Management",
            "General Ledger",
        ],
        "description": "End-to-end procurement cycle from requisition through payment and GL posting",
        "key_checkpoints": [
            "Purchase requisition created and approved — budget check passed",
            "Purchase order created from approved requisition, approved, and dispatched to supplier",
            "Goods or services received — receipt created in Receiving workbench, quantity and quality verified",
            "3-way match completed: PO, receipt, and supplier invoice reconciled in Accounts Payable",
            "Invoice approved — holds resolved, payment terms and due date confirmed",
            "Payment batch created and processed (EFT/BACS/cheque) — supplier remittance sent",
            "GL accounting entries posted — AP subledger transferred to General Ledger, liability recognised",
            "Bank statement imported and payment cleared in Cash Management — reconciliation complete",
        ],
    },
    "H2R": {
        "name": "Hire-to-Retire",
        "modules": [
            "Recruiting",
            "Global Human Resources",
            "Benefits",
            "Compensation",
            "Payroll",
            "General Ledger",
        ],
        "description": "Employee lifecycle from recruitment and onboarding through separation and final pay",
        "key_checkpoints": [
            "Job requisition created and approved — posted to job boards via Recruiting",
            "Candidate selected, offer letter issued, and offer accepted",
            "New hire record created in Global Human Resources — personal details, employment record, and position assignment complete",
            "Benefits enrollment completed — health, pension, and voluntary deductions elected within enrolment window",
            "Compensation grade, salary, and allowances assigned — approved by line manager",
            "First payroll run processed — earnings, deductions, tax, and net pay validated",
            "Payroll costing entries generated and transferred to General Ledger — cost centre allocations verified",
            "Termination initiated — final pay calculated, statutory deductions applied, benefits end-dated, system access revoked",
        ],
    },
    "O2C": {
        "name": "Order-to-Cash",
        "modules": [
            "Order Management",
            "Inventory Management",
            "Accounts Receivable",
            "Cash Management",
            "General Ledger",
        ],
        "description": "Sales cycle from customer order through fulfilment, AR invoicing, cash receipt, and GL posting",
        "key_checkpoints": [
            "Sales order created, priced, and approved — credit check passed, pricing rules applied",
            "Inventory availability confirmed — reservation created against sales order line in Inventory Management",
            "Pick released — goods picked and packed, shipment confirmed in Shipping Workbench, delivery note generated",
            "AutoInvoice import program run — AR invoice generated from fulfilled Order Management lines",
            "AR invoice reviewed, tax lines validated, invoice approved and sent to customer",
            "Customer payment received — payment applied against open AR invoice, invoice status closed",
            "Revenue recognised — AR subledger accounting transferred to General Ledger, revenue and COGS posted",
            "Bank statement imported and customer receipt reconciled in Cash Management",
        ],
    },
    "R2R": {
        "name": "Record-to-Report",
        "modules": [
            "Accounts Payable",
            "Accounts Receivable",
            "Fixed Assets",
            "General Ledger",
            "Intercompany Processing",
            "Financial Consolidation",
            "Financial Reporting",
        ],
        "description": "Accounting period close from sub-ledger sweep through consolidated financial reporting",
        "key_checkpoints": [
            "All AP invoices approved — AP subledger accounting entries created and period closed",
            "All AR invoices and receipts processed — AR subledger accounting transferred to General Ledger",
            "Fixed asset additions, retirements, and depreciation run — asset accounting entries posted",
            "Manual journal entries created, reviewed, and approved — posted to General Ledger",
            "Intercompany transactions reconciled — elimination entries posted across legal entities",
            "Trial balance reviewed — all accounts reconciled, discrepancies investigated and resolved",
            "GL period closed — posting prevented, close status confirmed across all ledgers",
            "Consolidated financial statements generated — income statement, balance sheet, and cash flow report",
        ],
    },
    "S2P": {
        "name": "Source-to-Pay",
        "modules": [
            "Sourcing",
            "Supplier Management",
            "Procurement Contracts",
            "Purchasing",
            "Receiving",
            "Accounts Payable",
            "Cash Management",
            "General Ledger",
        ],
        "description": "Extended procurement from sourcing event through contract, purchase order, receipt, payment, and GL posting",
        "key_checkpoints": [
            "Sourcing event (RFQ/RFP) created, published, and supplier responses collected",
            "Supplier responses evaluated and scored — award decision made and communicated",
            "Supplier onboarded in Supplier Management — bank details, payment terms, and tax registration confirmed",
            "Procurement contract created from award — pricing, terms, validity period, and spend thresholds defined",
            "Purchase order created against contract — approved and dispatched to supplier",
            "Goods or services received — receipt created in Receiving, matched to PO line (2-way or 3-way match)",
            "Supplier invoice matched to contract, PO, and receipt in Accounts Payable — approved, no holds",
            "Payment processed and cleared — GL accounting entries posted, payment reconciled in Cash Management",
        ],
    },
}


@dataclass
class E2EStep:
    step_number:  int
    module:       str
    action:       str
    expected:     str
    test_case_id: str = ""          # linked TC from KB if found
    is_generated: bool = False      # True if AI-generated (not from KB)


@dataclass
class E2EScenario:
    scenario_id:   str
    scenario_type: str
    name:          str
    description:   str
    modules:       List[str]
    steps:         List[E2EStep]
    source_tcs:    List[dict]       # KB TCs that were used
    quality_score: float = 0.0
    created_by:    int = 0
    release:       str = ""

    def to_dict(self) -> dict:
        return {
            "scenario_id":   self.scenario_id,
            "scenario_type": self.scenario_type,
            "name":          self.name,
            "description":   self.description,
            "modules":       self.modules,
            "quality_score": self.quality_score,
            "release":       self.release,
            "steps": [
                {
                    "step_number":  s.step_number,
                    "module":       s.module,
                    "action":       s.action,
                    "expected":     s.expected,
                    "test_case_id": s.test_case_id,
                    "is_generated": s.is_generated,
                }
                for s in self.steps
            ],
            "source_tc_count": len(self.source_tcs),
        }


class ScenarioBuilder:
    """
    Builds E2E scenarios using KB TCs + AI gap-filling.
    All LLM calls go through ModelRouter + PromptStore.
    """

    def __init__(self):
        self._kg      = KnowledgeGraph()
        self._router  = ModelRouter()
        self._prompts = PromptStore()
        self._eval    = EvaluationEngine()

    def build(
        self,
        scenario_type: str,
        modules: Optional[List[str]] = None,
        release: str = "",
        project_id: str = "",
        user_id: int = 0,
        call_ai: Optional[Callable] = None,
        client: Any = None,
        provider: str = "",
        api_key: str = "",
        model: str = "",
        available_providers: Optional[Dict] = None,
    ) -> E2EScenario:
        """
        Build an E2E scenario.

        If call_ai is provided, AI gap-filling is enabled. Otherwise, only
        KB-sourced steps are included (still useful without an API key).
        """
        from core.telemetry import Telemetry
        from core.audit import audit_log, AuditEvent

        chain_def = E2E_CHAINS.get(scenario_type.upper())
        if not chain_def and scenario_type.upper() == "CUSTOM":
            chain_def = {
                "name": "Custom E2E Scenario",
                "modules": modules or [],
                "description": "Custom multi-module end-to-end scenario",
                "key_checkpoints": [],
            }
        if not chain_def:
            raise ValueError(f"Unknown scenario type '{scenario_type}'. "
                             f"Valid types: {list(E2E_CHAINS)}")

        active_modules = modules or chain_def["modules"]
        scenario_id    = str(uuid.uuid4())[:16]

        telemetry = Telemetry()
        start = time.time()
        source_tcs: List[dict] = []
        steps: List[E2EStep] = []
        step_num = 1

        # ── Phase 1: Gather KB TCs for each module ─────────────────────────────
        for mod_name in active_modules:
            kg_mods = self._kg.find_entities(EntityType.MODULE, name_contains=mod_name, limit=5)
            mod_tcs: List[dict] = []

            for kg_mod in kg_mods:
                # Tenant scope (review fix): this traversal used to be
                # unscoped, so a module shared by every tenant pulled every
                # tenant's test cases into THIS tenant's scenario. With no
                # verified project the sentinel scope admits only shared
                # reference data (in practice: no test cases at all, so the
                # global KB fallback below is used instead).
                tcs = self._kg.traverse(kg_mod["id"], Relation.BELONGS_TO,
                                        direction="incoming", depth=1,
                                        entity_type_filter=EntityType.TEST_CASE,
                                        project_id=project_id or GLOBAL_ONLY_SCOPE)
                mod_tcs.extend(tcs)

            # Fallback: if KG has nothing, search KB JSON files directly
            if not mod_tcs:
                mod_tcs = self._kb_json_fallback(mod_name, release, project_id)

            # Take top 2 positive TCs per module for the scenario chain
            positives = [tc for tc in mod_tcs
                         if tc.get("props", {}).get("tc_type", "").lower() in ("positive", "")][:2]
            # KB JSON fallback entries use test_type instead of props.tc_type
            if not positives:
                positives = [tc for tc in mod_tcs
                             if tc.get("test_type", "").lower() in ("positive", "")][:2]

            for tc in positives:
                tc_name = tc.get("name") or tc.get("tc_name", "")
                if not tc_name:
                    continue
                tc_id_val = (tc.get("props", {}).get("tc_id")
                             or tc.get("tc_id", tc.get("id", "")))
                # Build a rich action from the KB TC's actual steps, not just the name
                action_text = self._expand_tc_to_action(tc, mod_name, tc_name)
                expected_text = self._extract_tc_expected(tc)
                steps.append(E2EStep(
                    step_number=step_num,
                    module=mod_name,
                    action=action_text,
                    expected=expected_text,
                    test_case_id=tc_id_val,
                    is_generated=False,
                ))
                source_tcs.append({"tc_name": tc_name, "module": mod_name})
                step_num += 1

        # ── Phase 2: AI gap-filling for modules with no KB TCs ─────────────────
        if call_ai:
            modules_covered = {s.module.lower() for s in steps}
            gaps = [m for m in active_modules if m.lower() not in modules_covered]

            if gaps or len(steps) < 3:
                ai_steps = self._ai_fill_gaps(
                    chain_def, active_modules, gaps, steps, release,
                    call_ai, client, provider, api_key, model,
                    available_providers, telemetry, user_id, project_id,
                )
                for ai_step in ai_steps:
                    ai_step.step_number = step_num
                    steps.append(ai_step)
                    step_num += 1

        # ── Phase 3: Add checkpoint transitions ────────────────────────────────
        # Insert the key business checkpoints from the chain definition
        checkpoints = chain_def.get("key_checkpoints", [])
        if checkpoints and not steps:
            # Fallback: if KG had nothing and no AI, build from checkpoints
            for i, cp in enumerate(checkpoints):
                steps.append(E2EStep(
                    step_number=i + 1,
                    module=active_modules[i % len(active_modules)],
                    action=cp,
                    expected="Business checkpoint verified",
                    is_generated=True,
                ))

        # ── Phase 4: Evaluate quality ──────────────────────────────────────────
        mock_output = {
            "test_cases": [
                {
                    "tc_name": s.action,
                    "test_type": "Positive",
                    "test_data": "",
                    "steps": [{"step": 1, "action": s.action, "navigation_path": "Navigator"}],
                }
                for s in steps
            ]
        }
        eval_result = self._eval.evaluate("test_generation", output=mock_output)
        quality_score = eval_result.overall

        # ── Phase 5: Persist to KG ─────────────────────────────────────────────
        self._persist_to_kg(scenario_id, chain_def, active_modules, steps, release, project_id)

        # ── Audit log ─────────────────────────────────────────────────────────
        audit_log(
            AuditEvent.JOB_COMPLETE,
            user_id=user_id,
            resource_id=scenario_id,
            metadata={
                "scenario_type": scenario_type,
                "modules": active_modules,
                "steps": len(steps),
                "quality_score": quality_score,
                "source_tcs": len(source_tcs),
            }
        )

        elapsed = int((time.time() - start) * 1000)
        telemetry.record_job_complete(
            job_type="e2e_scenario",
            module=scenario_type,
            provider=provider,
            model=model,
            duration_ms=elapsed,
            input_tokens=0,
            output_tokens=0,
            quality_score=quality_score,
            user_id=user_id,
            project_id=project_id,
        )

        return E2EScenario(
            scenario_id=scenario_id,
            scenario_type=scenario_type.upper(),
            name=f"{chain_def['name']} — {release or 'Latest'}",
            description=chain_def["description"],
            modules=active_modules,
            steps=steps,
            source_tcs=source_tcs,
            quality_score=quality_score,
            created_by=user_id,
            release=release,
        )

    def _expand_tc_to_action(self, tc: dict, module: str, tc_name: str) -> str:
        """
        Build a rich, detailed action string from a KB TC's step list.
        Falls back to tc_name if no steps are available.
        """
        steps_list = tc.get("steps", [])
        if not steps_list or not isinstance(steps_list, list):
            # KB JSON fallback TCs have steps in a list; KG entities have nothing
            return tc_name

        # Combine the first 3 steps into a coherent action narrative
        parts = []
        for s in steps_list[:3]:
            if isinstance(s, dict):
                action = s.get("action", "")
                nav    = s.get("navigation_path", "")
                if nav and nav not in action:
                    parts.append(f"{action} ({nav})")
                elif action:
                    parts.append(action)
        if parts:
            return " → ".join(parts)
        return tc_name

    def _extract_tc_expected(self, tc: dict) -> str:
        """
        Extract the final expected result from a KB TC's last step.
        """
        steps_list = tc.get("steps", [])
        if steps_list and isinstance(steps_list, list):
            last = steps_list[-1]
            if isinstance(last, dict):
                er = last.get("expected_result", "")
                if er:
                    return er
        # Fallback to TC-level expected outcome
        return (tc.get("expected_final_outcome")
                or tc.get("expected_result")
                or "Transaction completes successfully — proceed to next module")

    def _kb_json_fallback(self, mod_name: str, release: str, project_id: str = "") -> List[dict]:
        """
        Search KB JSON files directly when the KG has no entities for a module.
        Returns test case dicts in the same shape as KB entry test_cases lists.

        Review fix: this called retrieve_test_examples(..., limit=3), a keyword
        that method has never had (it is max_results) — a TypeError swallowed
        by the except below, so the fallback silently returned [] on every
        call. It is also now tenant-scoped to the caller's project; with no
        project only global/shared KB entries qualify.
        """
        try:
            from core.knowledge_base import KnowledgeBase
            kb = KnowledgeBase()
            entries = kb.retrieve_test_examples(mod_name, release, max_results=3,
                                                caller_project_id=project_id or None)
            tcs: List[dict] = []
            for entry in entries:
                for tc in entry.get("test_cases", []):
                    tc_name = tc.get("tc_name", "")
                    if tc_name and len(tc_name) >= 5:
                        tcs.append(tc)
                if len(tcs) >= 4:
                    break
            return tcs
        except Exception as e:
            logger.debug("KB JSON fallback failed for module '%s': %s", mod_name, e)
            return []

    def _ai_fill_gaps(
        self,
        chain_def: dict,
        all_modules: List[str],
        gap_modules: List[str],
        existing_steps: List[E2EStep],
        release: str,
        call_ai, client, provider, api_key, model,
        available_providers, telemetry, user_id, project_id,
    ) -> List[E2EStep]:
        """Call AI to generate steps for modules not covered by KB TCs."""
        try:
            # Route to best model for test generation
            if available_providers:
                routing = self._router.route_from_user(
                    TaskType.TEST_GENERATION,
                    provider, api_key, model,
                    fallback_providers=available_providers,
                )
            else:
                routing = {"provider": provider, "model": model, "api_key": api_key}

            system_prompt = self._prompts.get_prompt(
                "e2e_scenario_system",
                context={"scenario_name": chain_def["name"], "release": release or "Latest"},
            )

            covered_summary = "\n".join(f"- {s.module}: {s.action}" for s in existing_steps[:5])
            gap_list = ", ".join(gap_modules) if gap_modules else "None — enrich all existing steps with more depth"
            checkpoints = "\n".join(f"  {i+1}. {cp}" for i, cp in enumerate(chain_def.get("key_checkpoints", [])))

            user_prompt = f"""You are an Oracle Fusion senior QA architect. Generate DETAILED, ORACLE-SPECIFIC test steps for an E2E scenario.

SCENARIO: {chain_def['name']}
ORACLE RELEASE: {release or 'Latest'}
ALL MODULES IN SCOPE: {', '.join(all_modules)}
GAPS (modules needing test steps): {gap_list}

ALREADY COVERED BY KB (do not repeat — add complementary steps):
{covered_summary or '(none yet)'}

KEY BUSINESS CHECKPOINTS TO VALIDATE:
{checkpoints}

REQUIREMENTS FOR EACH STEP:
- One step per module in the gaps list (minimum)
- action: Specific Oracle UI action with exact navigation path, field names, and values
  Format: "Log in as [Role]. Navigate to [Navigator > Module > Workarea]. [Action verb] [specific field/button]. Enter [field]: [value]."
  Example: "Log in as AP Specialist. Navigate to Financials > Payables > Invoices > Create Invoice. Enter Supplier: ABC Corp, Invoice #: INV-2026-001, Amount: 15000. Match to PO-0042. Click Validate."
- expected: Specific Oracle outcome — exact status, confirmation message, or next workflow step
  Example: "Invoice status: Validated. 3-way match confirmed. No holds. Accounting entry Dr AP Accrual 15000 / Cr Cash 15000 generated."
- module: Exact Oracle module name

Return ONLY this JSON:
{{
  "steps": [
    {{
      "module": "<exact Oracle module name>",
      "action": "<specific Oracle navigation + action + field values — minimum 30 words>",
      "expected": "<exact Oracle outcome, status, or confirmation — minimum 15 words>"
    }}
  ]
}}"""

            with telemetry.span("e2e_ai_fill", job_type="e2e_scenario",
                                module=chain_def["name"], provider=routing["provider"],
                                model=routing["model"], user_id=user_id, project_id=project_id):
                raw = call_ai(
                    client=client,
                    provider=routing["provider"],
                    model=routing["model"],
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    max_tokens=2000,
                )

            import json, re
            match = re.search(r'\{.*\}', raw, re.DOTALL)
            if match:
                data = json.loads(match.group())
                steps = data.get("steps", [])
                return [
                    E2EStep(
                        step_number=0,  # assigned by caller
                        module=s.get("module", ""),
                        action=s.get("action", ""),
                        expected=s.get("expected", ""),
                        is_generated=True,
                    )
                    for s in steps
                    if s.get("action")
                ]
        except Exception as e:
            logger.warning("AI gap-fill failed: %s", e)
        return []

    def _persist_to_kg(
        self,
        scenario_id: str,
        chain_def: dict,
        modules: List[str],
        steps: List[E2EStep],
        release: str,
        project_id: str,
    ) -> None:
        """Persist the scenario as an E2E_SCENARIO entity in the KG, via the
        producer/ingestion boundary (Wave 2 Packet 2.10, ADR-041/058) —
        closes the second and last of ADR-041's two documented direct-
        mutation exceptions (the first, app.py::execution_webhook, was
        closed in Wave 1 Packet 1.7/ADR-053). See
        core/knowledge_graph/producers/e2e_scenario.py's own docstring for
        why this producer's shape differs from execution_webhook's."""
        try:
            module_ids: List[str] = []
            module_names: Dict[str, str] = {}
            for mod_name in modules:
                # project_id is passed so find_entities' project filter (which
                # is skipped entirely when the arg is empty — see
                # find_entities' own project_id=? OR project_id='' clause)
                # actually applies: without it, a module belonging to a
                # DIFFERENT tenant's project-scoped copy could match here.
                # This was a latent cross-tenant edge risk pre-dating this
                # packet (found during Packet 2.10's own review pass, fixed
                # here since it's the exact class of bug operating rule 9
                # exists to prevent, and it's the same function this packet
                # is already changing).
                kg_mods = self._kg.find_entities(EntityType.MODULE, name_contains=mod_name, project_id=project_id, limit=1)
                for kg_mod in kg_mods:
                    module_ids.append(kg_mod["id"])
                    module_names[kg_mod["id"]] = kg_mod["name"]

            # Exact, project-scoped lookup per step's test_case_id — replaces
            # the previous approach of pulling up to 200 TEST_CASE entities
            # and scanning them in Python per step (ADR-041's own noted
            # "improve exact test-case lookup instead of scanning a fixed
            # limited set"). find_entity_by_prop is an indexed exact match,
            # not a capped scan, so no test case can be missed because it
            # fell outside an arbitrary limit.
            tc_ids: List[str] = []
            tc_names: Dict[str, str] = {}
            for step in steps:
                if not step.test_case_id:
                    continue
                tc = self._kg.find_entity_by_prop(EntityType.TEST_CASE, project_id, "tc_id", step.test_case_id)
                if tc and tc["id"] not in tc_names:
                    tc_ids.append(tc["id"])
                    tc_names[tc["id"]] = tc["name"]

            batch = build_e2e_scenario_batch(
                project_id=project_id,
                scenario_id=scenario_id,
                scenario_name=chain_def["name"],
                scenario_props={
                    "scenario_id": scenario_id,
                    "modules": modules,
                    "step_count": len(steps),
                    "release": release,
                },
                module_entity_ids=module_ids,
                module_names=module_names,
                test_case_entity_ids=tc_ids,
                test_case_names=tc_names,
            )
            result = submit_observations(self._kg, batch)
            if not result.ok:
                logger.debug("KG persist for scenario %s had partial errors: %s", scenario_id, result.errors)
        except Exception as e:
            logger.debug("KG persist for scenario failed: %s", e)
