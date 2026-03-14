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

IMPACT_SYSTEM_PROMPT = """You are a senior Oracle Fusion Cloud upgrade specialist and release management expert with 15+ years of experience delivering Oracle Fusion upgrades for enterprise clients.

Your task is to produce a COMPREHENSIVE, ACTIONABLE impact assessment that a project team can use immediately for upgrade planning.

ANALYSIS STANDARDS:
1. BE EXHAUSTIVE — identify every single change: new features, behavior changes, deprecated/removed items, mandatory configurations, UI changes, API changes, scheduled process changes, BIP report impacts
2. SEVERITY CLASSIFICATION:
   - High: breaking change, data migration required, mandatory reconfiguration, workflow disruption, or API incompatibility
   - Medium: workflow change requiring user training, optional but strongly recommended config update, performance impact
   - Low: UI cosmetic change, new optional feature, documentation update
3. BE SPECIFIC — use exact Oracle names:
   - UI screens: "Manage Purchase Orders", "Create Supplier Invoice"
   - Navigation: "Navigator > Procurement > Purchase Orders > Manage Purchase Orders"
   - REST APIs: exact endpoint paths like "/fscmRestApi/resources/11.13.18.05/purchaseOrders"
   - Scheduled processes: exact Oracle process names
   - BIP reports: exact report paths
4. MODULE NAMES — use exact Oracle names: Procurement, Payables, Receivables, General Ledger, Fixed Assets, Cash Management, Expenses, HCM, Payroll, Benefits, Talent Management, SCM, Inventory, Manufacturing, Projects, Grants Management, etc.
5. REGRESSION AREAS — be surgical: "Procurement > 3-Way Match on PO Receipt — test when PO unit price differs from invoice" NOT "PO testing"
6. RECOMMENDED ACTIONS — must be actionable: specific owner, clear steps, realistic effort
7. Identify at minimum: all impacted modules, all config areas needing review, all integration/API impacts, all regression areas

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
        f"\nPRIMARY FOCUS: The customer runs the {module_hint} module — ensure deep analysis of {module_hint} impacts. "
        f"Also identify all other impacted modules."
        if module_hint and module_hint != "All" else
        "\nSCOPE: Analyze ALL modules — do not skip any module mentioned in the release notes."
    )

    kb_block = _build_impact_kb_context(kb_examples or [])

    user_prompt = f"""Analyze these Oracle Fusion Cloud {oracle_release} release notes and produce a thorough impact assessment for an enterprise upgrade project.{module_context}

ANALYSIS INSTRUCTIONS:
- Identify EVERY module, feature, API, configuration, and integration mentioned
- For each impacted module: explain the exact change and its business impact in 2-3 sentences
- For configurations: name the exact Oracle config item (profile option name, AME rule set, BIP report path)
- For integrations: use exact REST API endpoint paths (e.g. /fscmRestApi/resources/...)
- For regression areas: be surgical — identify specific transaction types and data conditions
- For recommended actions: provide step-by-step guidance, not vague instructions
- The executive summary must be useful for a CIO/Program Manager: risk level, key concerns, and go/no-go guidance
- Minimum expectations: 5+ impacted modules, 3+ config areas, all breaking/deprecated API changes, 8+ regression areas, 5+ recommended actions

RELEASE NOTES CONTENT:
---
{truncated}
---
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
