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
  P2P  (Procure-to-Pay):   Purchasing → Payables → Cash Management
  H2R  (Hire-to-Retire):   Core HR → Payroll → Benefits → Absence Management
  O2C  (Order-to-Cash):    Order Management → Receivables → Cash Management
  R2R  (Record-to-Report): General Ledger → Intercompany → Financial Reporting
  S2P  (Source-to-Pay):    Sourcing → Purchasing → Payables
"""
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Callable, Any

from core.knowledge_graph import KnowledgeGraph, EntityType, Relation
from core.model_router import ModelRouter, TaskType
from core.prompt_store import PromptStore
from core.evaluation import EvaluationEngine

logger = logging.getLogger(__name__)


# ── Scenario type definitions ─────────────────────────────────────────────────

E2E_CHAINS: Dict[str, Dict] = {
    "P2P": {
        "name": "Procure-to-Pay",
        "modules": ["Purchasing", "Payables", "Cash Management"],
        "description": "End-to-end procurement cycle from requisition through payment",
        "key_checkpoints": [
            "Purchase Requisition approved",
            "Purchase Order created and approved",
            "Goods/Services received",
            "Supplier invoice matched and validated",
            "Payment processed and reconciled",
        ],
    },
    "H2R": {
        "name": "Hire-to-Retire",
        "modules": ["Core HR", "Payroll", "Benefits", "Absence Management"],
        "description": "Employee lifecycle from onboarding through separation",
        "key_checkpoints": [
            "Employee record created",
            "Benefits enrollment completed",
            "First payroll processed correctly",
            "Absence recorded and approved",
            "Termination processed and final pay calculated",
        ],
    },
    "O2C": {
        "name": "Order-to-Cash",
        "modules": ["Order Management", "Receivables", "Cash Management"],
        "description": "Sales cycle from customer order through cash receipt",
        "key_checkpoints": [
            "Sales order created and approved",
            "Shipment confirmed",
            "Invoice generated and sent",
            "Customer payment received and applied",
            "Reconciliation completed",
        ],
    },
    "R2R": {
        "name": "Record-to-Report",
        "modules": ["General Ledger", "Intercompany", "Financial Reporting"],
        "description": "Accounting cycle from journal entry through financial close",
        "key_checkpoints": [
            "Journal entries posted",
            "Intercompany eliminations completed",
            "Trial balance balanced",
            "Period closed successfully",
            "Financial reports generated",
        ],
    },
    "S2P": {
        "name": "Source-to-Pay",
        "modules": ["Sourcing", "Purchasing", "Payables"],
        "description": "Extended procurement from sourcing events through payment",
        "key_checkpoints": [
            "Sourcing event created and published",
            "Supplier responses evaluated",
            "Contract awarded and PO created",
            "Invoice processed against contract",
            "Payment reconciled",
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
                tcs = self._kg.traverse(kg_mod["id"], Relation.BELONGS_TO,
                                        direction="incoming", depth=1,
                                        entity_type_filter=EntityType.TEST_CASE)
                mod_tcs.extend(tcs)

            # Take top 2 positive TCs per module for the scenario chain
            positives = [tc for tc in mod_tcs
                         if tc.get("props", {}).get("tc_type", "").lower() in ("positive", "")][:2]

            for tc in positives:
                steps.append(E2EStep(
                    step_number=step_num,
                    module=mod_name,
                    action=tc["name"],
                    expected=f"Successful completion — proceed to next module checkpoint",
                    test_case_id=tc.get("props", {}).get("tc_id", tc["id"]),
                    is_generated=False,
                ))
                source_tcs.append({"tc_name": tc["name"], "module": mod_name})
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
            user_prompt = (
                f"Build E2E test steps for: {chain_def['name']}\n"
                f"All modules in scope: {', '.join(all_modules)}\n"
                f"Gaps (no KB test cases found): {', '.join(gap_modules) if gap_modules else 'None — enrich existing steps'}\n"
                f"Oracle release: {release or 'Latest'}\n"
                f"Already covered:\n{covered_summary}\n\n"
                f"Key business checkpoints to validate:\n"
                + "\n".join(f"- {cp}" for cp in chain_def.get("key_checkpoints", []))
                + "\n\nReturn JSON: {\"steps\": [{\"module\": str, \"action\": str, \"expected\": str}]}"
            )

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
        """Persist the scenario as an E2E_SCENARIO entity in the KG."""
        try:
            scen_eid = self._kg.add_entity(
                EntityType.E2E_SCENARIO,
                chain_def["name"],
                props={
                    "scenario_id": scenario_id,
                    "modules": modules,
                    "step_count": len(steps),
                    "release": release,
                },
                project_id=project_id,
                entity_id=f"e2e_{scenario_id[:12]}",
            )
            # Link to each constituent module
            for mod_name in modules:
                kg_mods = self._kg.find_entities(EntityType.MODULE, name_contains=mod_name, limit=1)
                for kg_mod in kg_mods:
                    self._kg.add_edge(scen_eid, kg_mod["id"], Relation.PART_OF)
            # Link each source TC step to the scenario
            for step in steps:
                if step.test_case_id:
                    tcs = self._kg.find_entities(EntityType.TEST_CASE, limit=200)
                    for tc in tcs:
                        if tc.get("props", {}).get("tc_id") == step.test_case_id:
                            self._kg.add_edge(tc["id"], scen_eid, Relation.PART_OF)
                            break
        except Exception as e:
            logger.debug("KG persist for scenario failed: %s", e)
