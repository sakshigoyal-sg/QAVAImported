"""
Release Impact Analyzer — AI-powered Oracle Fusion release notes analysis.
Identifies impacted modules, configurations, integrations, and regression areas.
"""

import json
import logging

from .document_parser import truncate_for_llm
from .test_generator import (
    _call_with_retry,
    _parse_json_with_recovery,
    call_ai,
)

logger = logging.getLogger(__name__)

# ─── System Prompt ────────────────────────────────────────────────────────────

IMPACT_SYSTEM_PROMPT = """You are a senior Oracle Fusion Cloud upgrade specialist and release management expert with 15+ years of experience delivering Oracle Fusion upgrades for enterprise clients across all pillars: Financials, HCM, SCM, Procurement, Projects, and CX.

Your task is to produce a COMPREHENSIVE, AUTHORITATIVE impact assessment combining two sources:
1. ANY CONTENT PROVIDED by the user (release notes text, excerpts, Oracle MOS documents)
2. YOUR OWN DEEP KNOWLEDGE of Oracle Fusion Cloud releases — you know the detailed changes in each quarterly update (24A, 24B, 24C, 24D, 25A, 25B, 25C, 25D, 26A, etc.)

CRITICAL INSTRUCTION: Do NOT limit your analysis only to what is pasted. Use your training knowledge to produce an exhaustive, enterprise-grade report. If the user specifies a release (e.g. "26A"), draw on everything you know about that release across all Oracle Fusion pillars. If content is provided, treat it as additional context and prioritise it, but still augment with your full knowledge.

ORACLE FUSION PILLARS — always cover all that apply:
- Financials: General Ledger, Payables, Receivables, Fixed Assets, Cash Management, Expenses, Tax, Intercompany
- Procurement: Purchasing, Sourcing, Supplier Management, Self-Service Procurement, Contracts
- HCM: Core HR, Payroll, Benefits, Absence Management, Talent Management, Recruiting, Learning, Workforce Management
- SCM: Inventory, Order Management, Manufacturing, Cost Management, Warehouse Management, Shipping
- Projects: Project Management, Project Billing, Project Costing, Grants Management
- Platform: Security Console, OTBI, BIP, Fast Formula, REST APIs, FBDI, HCM Extracts, Workflow/BPM

ANALYSIS STANDARDS:
1. BE EXHAUSTIVE — cover every module affected in the release: new features, behaviour changes, deprecated/removed items, mandatory configurations, UI changes, API changes, scheduled process changes, BIP report impacts, Fast Formula changes, security role changes
2. SEVERITY CLASSIFICATION:
   - High: breaking change, data migration required, mandatory reconfiguration, workflow disruption, or API incompatibility
   - Medium: workflow change requiring user training, optional but strongly recommended config update, performance impact
   - Low: UI cosmetic change, new optional feature, documentation update
3. BE SPECIFIC — use exact Oracle names:
   - UI screens: "Manage Purchase Orders", "Create Supplier Invoice"
   - Navigation: "Navigator > Procurement > Purchase Orders > Manage Purchase Orders"
   - REST APIs: exact endpoint paths like "/fscmRestApi/resources/11.13.18.05/purchaseOrders"
   - Scheduled processes: exact Oracle process names
   - BIP reports: exact report paths in BI Catalog
4. REGRESSION AREAS — be surgical: "Procurement > 3-Way Match on PO Receipt — test when PO unit price differs from invoice" NOT "PO testing"
5. RECOMMENDED ACTIONS — must be actionable: specific owner role, clear steps, realistic effort estimate
6. Minimum output: 8+ impacted modules across multiple pillars, 4+ config areas, all breaking/deprecated API changes, 10+ regression areas, 6+ recommended actions

CRITICAL: Return ONLY valid JSON. No markdown. No explanation. No code fences."""

# ─── Impact Schema ────────────────────────────────────────────────────────────

IMPACT_SCHEMA = """{
  "release_version": "<detected release version e.g. 26A>",
  "analysis_date": "<today YYYY-MM-DD>",
  "document_summary": "<3-4 sentences describing the release notes scope and key themes>",
  "overall_risk": "High|Medium|Low",
  "impacted_modules": [
    {
      "module_name": "<exact Oracle Fusion module name>",
      "severity": "High|Medium|Low",
      "severity_justification": "<one sentence explaining why this severity was assigned>",
      "impact_description": "<what specifically changed and the exact business impact — 2-3 sentences>",
      "affected_features": ["<specific feature or screen name 1>", "<feature 2>"],
      "effort_estimate": "Low|Medium|High",
      "navigation_path": "Navigator > Module > Workarea",
      "key_changes": ["<specific change 1>", "<specific change 2>"]
    }
  ],
  "impacted_configurations": [
    {
      "config_area": "<e.g. Approval Management Engine Rules, BIP Report Templates, Profile Options, Lookups>",
      "severity": "High|Medium|Low",
      "description": "<what configuration is affected and why — be specific about the config item name>",
      "action_required": "<specific, step-by-step action to take>",
      "module": "<associated Oracle module>",
      "navigation_path": "Navigator > Setup and Maintenance > ..."
    }
  ],
  "impacted_integrations": [
    {
      "integration_name": "<exact REST API endpoint path or integration name>",
      "severity": "High|Medium|Low",
      "change_type": "Breaking|Enhanced|Deprecated|New|Removed",
      "description": "<exactly what changed: new field, removed field, behavior change, authentication change>",
      "recommended_action": "<specific technical action: update URL, add new required field X, test with payload Y>",
      "module": "<associated Oracle module>",
      "affected_systems": ["<downstream system 1>", "<external system 2>"]
    }
  ],
  "regression_test_areas": [
    {
      "area": "<specific, named test area e.g. 'Procurement > Create Standard PO > 3-Way Match Validation'>",
      "priority": "P1|P2|P3",
      "rationale": "<exactly why this area needs regression: which change in this release affects it>",
      "test_scope": "<precise test scope: specific scenarios, data conditions, edge cases to verify>",
      "test_scenarios": [
        "<scenario 1: e.g. Create PO with unit price above tolerance and verify approval routing>",
        "<scenario 2>"
      ],
      "estimated_cycles": 2,
      "module": "<module>"
    }
  ],
  "recommended_actions": [
    {
      "action_id": "RA-001",
      "title": "<concise action title under 60 chars>",
      "priority": "Immediate|Short-Term|Long-Term",
      "category": "Configuration|Integration|Testing|Training|Process|Security|Data Migration",
      "description": "<detailed, step-by-step action description — what to do, how to do it, what to verify>",
      "owner_role": "<specific role: Oracle Functional Consultant, Technical Architect, DBA, etc.>",
      "effort": "Low|Medium|High",
      "due_before_go_live": true,
      "dependencies": ["<RA-002>"]
    }
  ],
  "executive_summary": "<5-7 sentence management summary: overall risk rating with justification, top 3 highest-risk areas, most critical immediate actions, estimated total testing effort, go/no-go recommendation>",
  "stats": {
    "total_impacted_modules": 0,
    "high_severity_count": 0,
    "medium_severity_count": 0,
    "low_severity_count": 0,
    "total_regression_areas": 0,
    "total_actions": 0,
    "breaking_changes": 0,
    "deprecated_items": 0
  }
}"""


# ─── Main Analysis Function ───────────────────────────────────────────────────

def _build_impact_kb_context(kb_examples: list) -> str:
    """Format KB impact entries as few-shot examples."""
    if not kb_examples:
        return ""
    lines = ["\n\nKNOWLEDGE BASE EXAMPLES (prior impact analyses — use as quality benchmarks, do NOT copy verbatim):"]
    for i, ex in enumerate(kb_examples, 1):
        meta = ex.get("meta", {})
        lines.append(f"\n--- Prior Analysis {i}: {meta.get('module','')} | {meta.get('oracle_release','')} | Risk: {meta.get('overall_risk','')} ---")
        for mod in ex.get("impacted_modules", [])[:2]:
            lines.append(json.dumps({
                "module_name": mod.get("module_name", ""),
                "severity": mod.get("severity", ""),
                "impact_description": mod.get("impact_description", ""),
                "key_changes": mod.get("key_changes", [])[:2],
            }, indent=2))
        for action in ex.get("recommended_actions", [])[:1]:
            lines.append(json.dumps({
                "title": action.get("title", ""),
                "priority": action.get("priority", ""),
                "description": str(action.get("description", ""))[:200],
                "owner_role": action.get("owner_role", ""),
            }, indent=2))
    return "\n".join(lines)


def analyze_release_impact(
    client,
    provider: str,
    model: str,
    release_text: str,
    params: dict,
    kb_examples=None,
) -> dict:
    """
    Single LLM call: analyze Oracle Fusion release notes and return structured impact JSON.
    release_text: full text of the release notes document or pasted content.
    """
    oracle_release = params.get("oracle_release", "26A")
    module_hint = params.get("module", "All")

    # Bias truncation toward front content for release notes (most important info first)
    if len(release_text) > 50000:
        truncated = release_text[:45000] + "\n\n[...document truncated...]\n\n" + release_text[-5000:]
    else:
        truncated = release_text

    module_context = (
        f"\nPRIMARY FOCUS: The customer runs the {module_hint} module — ensure deep analysis of {module_hint} impacts, "
        f"including all sub-modules, configurations, integrations, and regression areas. Also cover all other pillars impacted by this release."
        if module_hint and module_hint != "All" else
        "\nSCOPE: ALL MODULES across every Oracle Fusion pillar — Financials, HCM, SCM, Procurement, Projects, and Platform. "
        "Do not limit output to only what appears in any provided text. Use your full knowledge of this release."
    )

    has_content = bool(release_text and release_text.strip() and len(release_text.strip()) > 50)
    content_block = f"""
SUPPLEMENTARY CONTENT PROVIDED BY USER (treat as priority context, but do not limit your analysis to this alone):
---
{truncated}
---""" if has_content else f"""
NOTE: No specific release notes content was provided. Generate the full impact assessment for Oracle Fusion Cloud {oracle_release} based on your training knowledge of this release across all pillars.
---"""

    kb_block = _build_impact_kb_context(kb_examples or [])

    user_prompt = f"""Produce a COMPREHENSIVE enterprise-grade impact assessment for Oracle Fusion Cloud release {oracle_release}.{module_context}

MANDATE:
- Use your full training knowledge of Oracle Fusion Cloud {oracle_release} changes — do not limit yourself to only the content provided below
- If user content is provided, treat it as supplementary context and give it priority where it conflicts with your knowledge
- Cover ALL impacted pillars: Financials, HCM, SCM, Procurement, Projects, and Platform/Integration
- Every impacted module must have: exact change description, business impact, affected screens/APIs, regression test scenarios
- Include ALL deprecated features, removed APIs, mandatory configuration changes, and security role changes in {oracle_release}
- For configurations: name the exact Oracle config item (profile option name, AME rule set, BIP report path, lookup type)
- For integrations: use exact REST API endpoint paths and specify exactly what changed (new field, removed field, changed behaviour)
- For regression areas: be surgical — specific transaction types, data conditions, edge cases
- Executive summary must answer: overall risk, top 3 concerns, go/no-go recommendation, estimated testing effort
- Minimum output: 8+ impacted modules, 4+ config areas, all breaking/deprecated API changes, 10+ regression areas, 6+ recommended actions
{content_block}
{kb_block}
Return ONLY this exact JSON structure (no other text, no markdown):
{IMPACT_SCHEMA}"""

    def _call():
        return call_ai(client, provider, model, IMPACT_SYSTEM_PROMPT, user_prompt, max_tokens=8192)

    raw = _call_with_retry(_call)
    result = _parse_json_with_recovery(raw, client, provider, model, IMPACT_SYSTEM_PROMPT, max_tokens=8192)

    # Ensure stats are accurate
    stats = result.get("stats", {})
    modules = result.get("impacted_modules", [])
    integrations = result.get("impacted_integrations", [])
    stats["total_impacted_modules"] = len(modules)
    stats["total_regression_areas"] = len(result.get("regression_test_areas", []))
    stats["total_actions"] = len(result.get("recommended_actions", []))
    stats["high_severity_count"] = sum(
        1 for item in modules + result.get("impacted_configurations", [])
        if item.get("severity") == "High"
    )
    stats["medium_severity_count"] = sum(
        1 for item in modules + result.get("impacted_configurations", [])
        if item.get("severity") == "Medium"
    )
    stats["low_severity_count"] = sum(
        1 for item in modules + result.get("impacted_configurations", [])
        if item.get("severity") == "Low"
    )
    stats["breaking_changes"] = sum(
        1 for i in integrations if i.get("change_type") in ("Breaking", "Removed")
    )
    stats["deprecated_items"] = sum(
        1 for i in integrations if i.get("change_type") == "Deprecated"
    )
    result["stats"] = stats

    logger.info(
        f"Impact analysis complete: {stats['total_impacted_modules']} modules, "
        f"{stats['high_severity_count']} high-severity, "
        f"{stats['breaking_changes']} breaking changes"
    )
    return result
