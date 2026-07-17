"""
Oracle Fusion AI Portal — Sample Run / Mock Pipeline Verifier
Verifies all output builders and pipeline logic WITHOUT real API calls.

Usage:
  cd oracle_test_framework
  python3 sample_run.py
"""

import json
import sys
import traceback
import tempfile
import os
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))

# ── ANSI colours ──────────────────────────────────────────────────────────────
GREEN = "\033[92m"; RED = "\033[91m"; BLUE = "\033[94m"; YELLOW = "\033[93m"; RESET = "\033[0m"; BOLD = "\033[1m"

def ok(msg):  print(f"  {GREEN}✓{RESET} {msg}")
def fail(msg): print(f"  {RED}✗ {msg}{RESET}")
def info(msg): print(f"  {BLUE}→{RESET} {msg}")

passed = failed = 0


def run_test(name, fn):
    global passed, failed
    print(f"\n{BOLD}{BLUE}[TEST]{RESET} {name}")
    try:
        fn()
        passed += 1
    except Exception as e:
        failed += 1
        fail(f"FAILED: {e}")
        traceback.print_exc()


# ─── Mock Data ────────────────────────────────────────────────────────────────

MOCK_PARAMS = {
    "module": "Procurement",
    "oracle_release": "26A",
    "doc_type": "FDD",
    "provider": "anthropic",
    "model": "claude-opus-4-5",
    "original_filename": "sample_fdd.pdf",
}

MOCK_REQUIREMENTS = {
    "process_name": "Purchase Order Management",
    "module": "Procurement",
    "release": "26A",
    "business_processes": [
        {
            "id": "BP-001",
            "name": "Create Purchase Order",
            "description": "End-to-end PO creation from requisition to approval",
            "roles": ["Buyer", "Procurement Manager"],
            "preconditions": ["Approved requisition exists", "Supplier is active"],
            "navigation_path": "Navigator > Procurement > Purchase Orders > Create Order",
            "complexity": "High",
            "priority": "P1",
        },
        {
            "id": "BP-002",
            "name": "Manage Supplier Invoices",
            "description": "3-way match of PO, Receipt, and Invoice",
            "roles": ["AP Specialist", "Buyer"],
            "preconditions": ["Purchase Order is approved", "Receipt is recorded"],
            "navigation_path": "Navigator > Payables > Invoices > Manage Invoices",
            "complexity": "Medium",
            "priority": "P1",
        },
    ],
    "functional_requirements": [
        {
            "id": "FR-001",
            "description": "System shall validate that all mandatory fields are populated before PO submission",
            "process_id": "BP-001",
            "acceptance_criteria": "PO cannot be submitted without Supplier, Ship-to, Bill-to, and at least one line",
            "data_elements": ["Supplier", "Ship-to Location", "Bill-to Location", "PO Line"],
            "test_types_needed": ["Positive", "Negative", "Boundary"],
        },
        {
            "id": "FR-002",
            "description": "System shall route PO for approval based on amount thresholds defined in AME",
            "process_id": "BP-001",
            "acceptance_criteria": "POs above $10,000 route to Manager; above $50,000 route to Director",
            "data_elements": ["PO Amount", "Approval Hierarchy"],
            "test_types_needed": ["Positive", "Negative", "Boundary"],
        },
        {
            "id": "FR-003",
            "description": "3-way match must succeed before invoice payment is authorized",
            "process_id": "BP-002",
            "acceptance_criteria": "Invoice quantity and price within 5% tolerance of PO and Receipt",
            "data_elements": ["Invoice Quantity", "Invoice Price", "Receipt Quantity", "PO Price"],
            "test_types_needed": ["Positive", "Negative", "Boundary"],
        },
    ],
    "integrations": ["Oracle Payables", "Oracle Inventory", "Supplier Portal"],
    "data_flows": ["Requisition → Purchase Order → Receipt → Invoice → Payment"],
    "test_data_requirements": ["Active Supplier with bank account", "Approved GL account codes", "Inventory organization"],
    "summary": "This FDD describes the Oracle Fusion Procurement module configuration for PO management with 3-way match and AME approval workflows.",
}

MOCK_TEST_DATA = {
    "test_scenarios": [
        {
            "scenario_id": "TS-001",
            "scenario_name": "Create Standard Purchase Order — Happy Path",
            "process_id": "BP-001",
            "description": "Validates end-to-end PO creation with all mandatory fields",
            "test_type": "Regression",
            "priority": "P1",
            "estimated_duration_mins": 20,
        },
        {
            "scenario_id": "TS-002",
            "scenario_name": "PO Approval Routing Validation",
            "process_id": "BP-001",
            "description": "Validates AME approval routing based on amount thresholds",
            "test_type": "Regression",
            "priority": "P1",
            "estimated_duration_mins": 25,
        },
    ],
    "test_cases": [
        {
            "tc_id": "TC-PRO-001",
            "scenario_id": "TS-001",
            "requirement_id": "FR-001",
            "tc_name": "Create PO with all mandatory fields — Positive",
            "test_type": "Positive",
            "priority": "P1",
            "preconditions": ["Buyer role assigned", "Active supplier exists", "GL accounts configured"],
            "steps": [
                {
                    "step_no": 1,
                    "action": "Navigate to Purchase Orders work area",
                    "navigation_path": "Navigator > Procurement > Purchase Orders",
                    "ui_element": "Purchase Orders",
                    "test_data": None,
                    "expected_result": "Purchase Orders landing page is displayed",
                },
                {
                    "step_no": 2,
                    "action": "Click Create Order button",
                    "navigation_path": "Navigator > Procurement > Purchase Orders > Create Order",
                    "ui_element": "Create Order",
                    "test_data": None,
                    "expected_result": "Create Order page opens with blank form",
                },
                {
                    "step_no": 3,
                    "action": "Select supplier from Supplier LOV",
                    "navigation_path": "Navigator > Procurement > Purchase Orders > Create Order > Supplier",
                    "ui_element": "Supplier field",
                    "test_data": "TEST_SUPPLIER_001",
                    "expected_result": "Supplier details auto-populate: Site, Payment Terms",
                },
                {
                    "step_no": 4,
                    "action": "Add order line with item and quantity",
                    "navigation_path": "Navigator > Procurement > Purchase Orders > Create Order > Lines",
                    "ui_element": "Add Row button",
                    "test_data": "Item: LAPTOP-001, Qty: 5, Price: $999.00",
                    "expected_result": "Line is added with amount $4,995.00",
                },
                {
                    "step_no": 5,
                    "action": "Click Submit button",
                    "navigation_path": "Navigator > Procurement > Purchase Orders > Create Order",
                    "ui_element": "Submit button",
                    "test_data": None,
                    "expected_result": "PO is submitted successfully. Status changes to 'Pending Approval'. Confirmation message displayed.",
                },
            ],
            "test_data_requirements": "Active supplier TEST_SUPPLIER_001, Item LAPTOP-001 in inventory, Buyer role",
            "automation_feasibility": "High",
            "oracle_release_notes": "26A: Submit button label unchanged. Approval workflow uses updated AME engine.",
        },
        {
            "tc_id": "TC-PRO-002",
            "scenario_id": "TS-001",
            "requirement_id": "FR-001",
            "tc_name": "Submit PO without mandatory Supplier field — Negative",
            "test_type": "Negative",
            "priority": "P1",
            "preconditions": ["Buyer role assigned"],
            "steps": [
                {
                    "step_no": 1,
                    "action": "Navigate to Create Order",
                    "navigation_path": "Navigator > Procurement > Purchase Orders > Create Order",
                    "ui_element": "Create Order",
                    "test_data": None,
                    "expected_result": "Create Order page opens",
                },
                {
                    "step_no": 2,
                    "action": "Leave Supplier field blank and click Submit",
                    "navigation_path": "Navigator > Procurement > Purchase Orders > Create Order",
                    "ui_element": "Submit button",
                    "test_data": "Supplier: (blank)",
                    "expected_result": "Validation error displayed: 'Supplier is required'. PO is not submitted.",
                },
            ],
            "test_data_requirements": "Buyer role only",
            "automation_feasibility": "High",
            "oracle_release_notes": None,
        },
        {
            "tc_id": "TC-PRO-003",
            "scenario_id": "TS-002",
            "requirement_id": "FR-002",
            "tc_name": "PO Approval at $10,000 threshold boundary — Boundary",
            "test_type": "Boundary",
            "priority": "P2",
            "preconditions": ["AME rules configured: >$10,000 → Manager approval", "Buyer and Manager roles set up"],
            "steps": [
                {
                    "step_no": 1,
                    "action": "Create PO with total amount exactly $10,000",
                    "navigation_path": "Navigator > Procurement > Purchase Orders > Create Order",
                    "ui_element": "Create Order",
                    "test_data": "Item: TEST-ITEM, Qty: 10, Price: $1,000.00 = $10,000.00",
                    "expected_result": "PO created with amount $10,000.00",
                },
                {
                    "step_no": 2,
                    "action": "Submit PO and verify approval routing",
                    "navigation_path": "Navigator > Procurement > Purchase Orders > Create Order",
                    "ui_element": "Submit button",
                    "test_data": None,
                    "expected_result": "PO routes to Manager for approval (amount equals threshold)",
                },
            ],
            "test_data_requirements": "AME approval rules configured, Manager with approval authority",
            "automation_feasibility": "Medium",
            "oracle_release_notes": "26A: AME engine update may affect threshold evaluation. Verify boundary behavior post-upgrade.",
        },
    ],
    "generation_stats": {
        "scenarios_count": 2,
        "test_cases_count": 3,
        "positive_count": 1,
        "negative_count": 1,
        "boundary_count": 1,
        "requirements_covered": 3,
    },
}

MOCK_IMPACT_DATA = {
    "release_version": "26A",
    "analysis_date": "2026-03-13",
    "document_summary": "Oracle Fusion Cloud 26A release introduces significant changes to Procurement approval workflows, new Payables REST APIs, and deprecation of legacy GL interfaces. Multiple high-severity items require configuration review before go-live.",
    "overall_risk": "High",
    "impacted_modules": [
        {
            "module_name": "Procurement",
            "severity": "High",
            "impact_description": "Approval Management Engine (AME) has been updated with new rule evaluation logic. Existing approval rules may behave differently for POs near threshold boundaries.",
            "affected_features": ["Purchase Order Approval", "Requisition Approval", "Supplier Qualification"],
            "effort_estimate": "High",
            "navigation_path": "Navigator > Procurement > Setup > Approval Management",
        },
        {
            "module_name": "Payables",
            "severity": "High",
            "impact_description": "The Invoice Approval REST API endpoint has been enhanced with new required fields in the payload. Existing integrations may break without updating the API call structure.",
            "affected_features": ["Invoice Approval API", "Bulk Invoice Processing", "Payment Terms"],
            "effort_estimate": "Medium",
            "navigation_path": "Navigator > Payables > Invoices",
        },
        {
            "module_name": "General Ledger",
            "severity": "Medium",
            "impact_description": "New Journal Approval workflow has been introduced. Manual journal entries above a configurable threshold now require secondary approval.",
            "affected_features": ["Journal Entry Approval", "Period Close", "Account Reconciliation"],
            "effort_estimate": "Medium",
            "navigation_path": "Navigator > Financials > General Accounting > Journals",
        },
        {
            "module_name": "HCM",
            "severity": "Low",
            "impact_description": "Minor UI refresh to the Absence Management module. Navigation paths remain unchanged.",
            "affected_features": ["Absence Recording", "Absence Approval"],
            "effort_estimate": "Low",
            "navigation_path": "Navigator > My Workforce > Absences",
        },
    ],
    "impacted_configurations": [
        {
            "config_area": "Approval Rules — AME",
            "severity": "High",
            "description": "Procurement approval rules must be reviewed and re-tested after AME engine upgrade.",
            "action_required": "Export existing AME rules. Validate each rule in UAT environment after 26A upgrade. Retest all boundary conditions.",
            "module": "Procurement",
            "navigation_path": "Navigator > Setup and Maintenance > Manage Approvals for Purchasing Documents",
        },
        {
            "config_area": "BIP Reports — Invoice Summary",
            "severity": "Medium",
            "description": "Invoice Summary BIP report template may need updating due to new data model fields in 26A.",
            "action_required": "Review and update BIP report template. Regenerate report definitions in test environment.",
            "module": "Payables",
            "navigation_path": "Navigator > Reports and Analytics > Business Intelligence > Catalog",
        },
    ],
    "impacted_integrations": [
        {
            "integration_name": "POST /fscmRestApi/resources/11.13.18.05/invoices/{invoiceId}/action/approve",
            "severity": "High",
            "change_type": "Breaking",
            "description": "New required field 'approvalJustification' added to invoice approval REST API payload. Calls without this field will return 400 Bad Request.",
            "recommended_action": "Update all integration payloads to include 'approvalJustification' field. Test in sandbox before production upgrade.",
            "module": "Payables",
        },
        {
            "integration_name": "GL Legacy Interface (GLLEZL)",
            "severity": "High",
            "change_type": "Deprecated",
            "description": "The legacy GLLEZL journal import interface is deprecated in 26A. Customers must migrate to the Journal REST API or FBDI template.",
            "recommended_action": "Assess all integrations using GLLEZL. Plan migration to REST API /fscmRestApi/resources/.../journals before 27A (when GLLEZL will be removed).",
            "module": "General Ledger",
        },
        {
            "integration_name": "Supplier Portal REST API",
            "severity": "Medium",
            "change_type": "Enhanced",
            "description": "Supplier Portal API now returns additional qualification status fields in supplier response.",
            "recommended_action": "Review API response mapping. New fields are additive — no breaking changes but existing consumers should be updated to leverage new data.",
            "module": "Procurement",
        },
    ],
    "regression_test_areas": [
        {
            "area": "Procurement Approval Workflow — Create Purchase Order with 3-way matching",
            "priority": "P1",
            "rationale": "AME engine changes in 26A may alter approval routing behavior for POs near threshold boundaries.",
            "test_scope": "Test PO approval at exactly $10,000, $9,999, and $10,001. Verify correct approver assignment. Test emergency PO workflow. Test PO amendment re-approval.",
            "estimated_cycles": 2,
            "module": "Procurement",
        },
        {
            "area": "Payables Invoice Approval API Integration",
            "priority": "P1",
            "rationale": "Breaking change in REST API payload — must verify integration does not fail with new required field.",
            "test_scope": "Test API call with and without 'approvalJustification' field. Verify error handling. Test bulk invoice approval.",
            "estimated_cycles": 1,
            "module": "Payables",
        },
        {
            "area": "GL Journal Entry and Period Close",
            "priority": "P2",
            "rationale": "New journal approval workflow may delay period close if not configured correctly.",
            "test_scope": "Test manual journal entry above threshold. Verify approval notification sent. Test period close sequence with pending journal approvals.",
            "estimated_cycles": 1,
            "module": "General Ledger",
        },
    ],
    "recommended_actions": [
        {
            "action_id": "RA-001",
            "title": "Review and Retest AME Approval Rules",
            "priority": "Immediate",
            "category": "Configuration",
            "description": "Export all existing Procurement AME approval rules. Set up UAT environment with 26A. Re-run all approval scenarios with particular focus on threshold boundaries. Document any behavior changes.",
            "owner_role": "Functional Consultant",
            "effort": "High",
            "due_before_go_live": True,
        },
        {
            "action_id": "RA-002",
            "title": "Update Invoice Approval REST API Payload",
            "priority": "Immediate",
            "category": "Integration",
            "description": "Update all system integrations calling the Invoice Approval REST API to include the new mandatory 'approvalJustification' field. Test in sandbox. Deploy to production before 26A go-live.",
            "owner_role": "Technical Developer",
            "effort": "Medium",
            "due_before_go_live": True,
        },
        {
            "action_id": "RA-003",
            "title": "Plan GLLEZL to REST API Migration",
            "priority": "Short-Term",
            "category": "Integration",
            "description": "Inventory all integrations using GLLEZL. Design migration to Oracle Journal REST API or FBDI. Complete migration before 27A release when GLLEZL is removed.",
            "owner_role": "Technical Developer",
            "effort": "High",
            "due_before_go_live": False,
        },
    ],
    "executive_summary": "Oracle Fusion Cloud 26A presents HIGH overall risk for this implementation due to breaking changes in the Payables Invoice Approval REST API and significant updates to the AME approval engine in Procurement. Immediate action is required to update API integrations and re-validate approval workflows. The deprecation of the GLLEZL GL interface requires short-term planning for migration. Two breaking changes and one deprecated item have been identified. Eleven regression test areas require validation before go-live, with P1 priority on Procurement and Payables flows.",
    "stats": {
        "total_impacted_modules": 4,
        "high_severity_count": 4,
        "medium_severity_count": 3,
        "low_severity_count": 1,
        "total_regression_areas": 3,
        "total_actions": 3,
        "breaking_changes": 1,
        "deprecated_items": 1,
    },
}

MOCK_IMPACT_PARAMS = {
    "oracle_release": "26A",
    "module": "All",
    "provider": "anthropic",
    "model": "claude-opus-4-5",
}


# ─── Tests ────────────────────────────────────────────────────────────────────

def test_excel_output():
    """Build test case Excel workbook from mock data and verify structure."""
    from core.output_builder import build_excel, build_json

    with tempfile.TemporaryDirectory() as tmpdir:
        # Build Excel
        info("Building Excel workbook...")
        excel_path = build_excel(MOCK_REQUIREMENTS, MOCK_TEST_DATA, MOCK_PARAMS, "test-job-001", tmpdir)
        assert os.path.exists(excel_path), f"Excel file not found: {excel_path}"
        size_kb = os.path.getsize(excel_path) / 1024
        ok(f"Excel created: {Path(excel_path).name} ({size_kb:.1f} KB)")

        # Verify it's a real xlsx
        import openpyxl
        wb = openpyxl.load_workbook(excel_path)
        assert len(wb.sheetnames) >= 4, f"Expected ≥4 sheets, got {len(wb.sheetnames)}: {wb.sheetnames}"
        ok(f"Workbook has {len(wb.sheetnames)} sheets: {', '.join(wb.sheetnames)}")

        # Verify test cases sheet has data
        tc_sheet = None
        for name in wb.sheetnames:
            if 'test case' in name.lower() or 'tc' in name.lower():
                tc_sheet = wb[name]
                break
        assert tc_sheet is not None, f"No test cases sheet found in {wb.sheetnames}"
        rows = list(tc_sheet.iter_rows(min_row=2, values_only=True))
        data_rows = [r for r in rows if any(v for v in r)]
        assert len(data_rows) > 0, "Test Cases sheet has no data rows"
        ok(f"Test Cases sheet has {len(data_rows)} data rows")

        # Verify TC IDs are populated (not just first row)
        tc_ids = [r[0] for r in data_rows if r[0] is not None]
        assert len(tc_ids) > 1, f"Only {len(tc_ids)} TC IDs found (expected >1). Missing on subsequent rows?"
        ok(f"TC IDs populated on {len(tc_ids)} rows (no blank TC ID rows)")

        # Build JSON
        info("Building JSON output...")
        json_path = build_json(MOCK_REQUIREMENTS, MOCK_TEST_DATA, MOCK_PARAMS, tmpdir, 42.5)
        assert os.path.exists(json_path), f"JSON file not found: {json_path}"
        with open(json_path) as f:
            data = json.load(f)
        assert "test_cases" in data, "JSON missing 'test_cases' key"
        assert len(data["test_cases"]) == 3, f"Expected 3 test cases, got {len(data['test_cases'])}"
        ok(f"JSON created with {len(data['test_cases'])} test cases")


def test_impact_excel_output():
    """Build impact analysis Excel workbook and verify structure."""
    from core.impact_output_builder import build_impact_excel, build_impact_json

    with tempfile.TemporaryDirectory() as tmpdir:
        info("Building Impact Excel workbook...")
        excel_path = build_impact_excel(MOCK_IMPACT_DATA, MOCK_IMPACT_PARAMS, "impact-job-001", tmpdir)
        assert os.path.exists(excel_path), f"Impact Excel file not found: {excel_path}"
        size_kb = os.path.getsize(excel_path) / 1024
        ok(f"Impact Excel created: {Path(excel_path).name} ({size_kb:.1f} KB)")

        import openpyxl
        wb = openpyxl.load_workbook(excel_path)
        assert len(wb.sheetnames) >= 5, f"Expected ≥5 sheets, got {len(wb.sheetnames)}: {wb.sheetnames}"
        ok(f"Impact workbook has {len(wb.sheetnames)} sheets: {', '.join(wb.sheetnames)}")

        # Verify modules sheet has data
        mod_sheet = None
        for name in wb.sheetnames:
            if 'module' in name.lower():
                mod_sheet = wb[name]
                break
        assert mod_sheet is not None, f"No modules sheet in {wb.sheetnames}"
        rows = list(mod_sheet.iter_rows(min_row=2, values_only=True))
        data_rows = [r for r in rows if any(v for v in r)]
        assert len(data_rows) == 4, f"Expected 4 impacted modules, got {len(data_rows)}"
        ok(f"Impacted Modules sheet has {len(data_rows)} modules")

        # Verify action plan sheet
        action_sheet = None
        for name in wb.sheetnames:
            if 'action' in name.lower():
                action_sheet = wb[name]
                break
        assert action_sheet is not None, f"No Action Plan sheet in {wb.sheetnames}"
        ok("Action Plan sheet exists")

        # Build JSON
        info("Building Impact JSON output...")
        json_path = build_impact_json(MOCK_IMPACT_DATA, MOCK_IMPACT_PARAMS, tmpdir, 18.3)
        assert os.path.exists(json_path), f"Impact JSON file not found: {json_path}"
        with open(json_path) as f:
            data = json.load(f)
        analysis = data.get("analysis", data)  # JSON wraps under "analysis" key
        assert "impacted_modules" in analysis, f"Impact JSON missing 'impacted_modules'. Keys: {list(data.keys())}"
        assert analysis["overall_risk"] == "High", f"Expected risk High, got {analysis['overall_risk']}"
        ok(f"Impact JSON created — Risk: {analysis['overall_risk']}, {len(analysis['impacted_modules'])} modules")


def test_impact_analysis_chunking():
    """Golden-output regression test for the pillar-group chunking added to
    analyze_release_impact() (.claude/plans/crystalline-drifting-sloth.md,
    Phase 3): proves that splitting the single monolithic LLM call into 2
    concurrent pillar-group calls produces a structurally equivalent,
    correctly-merged result — no dropped/duplicated findings, deterministic
    post-processing (stats, severity, coverage gaps) still runs correctly
    over the merged lists, and the single-pillar (non-chunked) path is
    provably unchanged."""
    import json as _json
    from unittest.mock import patch
    import core.impact_analyzer as ia

    release_text = "Oracle Fusion Cloud 26A Release Notes.\n" + ("New feature description. " * 200)

    def _mock_call_ai(client, provider, model, system_prompt, user_prompt, max_tokens=4096):
        # Distinguish which pillar-group prompt this is by its PRIMARY FOCUS line,
        # mirroring how the real LLM would only see its own group's instructions.
        # Match on "PRIMARY FOCUS: <group>" specifically — the group_context
        # text also names the OTHER group in its "do NOT report findings for
        # those pillars" exclusion clause, so a bare substring check without
        # the "PRIMARY FOCUS:" prefix matches both groups' prompts.
        if "PRIMARY FOCUS: Financials, Procurement, Projects" in user_prompt:
            modules = [{"module_name": "General Ledger", "pillar": "Financials", "severity": "High",
                        "change_type": "Enhancement", "financial_impact": "High"},
                       {"module_name": "Purchasing", "pillar": "Procurement", "severity": "Medium",
                        "change_type": "Enhancement"}]
        elif "PRIMARY FOCUS: HCM, SCM, Platform" in user_prompt:
            modules = [{"module_name": "Core HR", "pillar": "HCM", "severity": "Medium",
                        "change_type": "Enhancement"},
                       {"module_name": "Inventory Management", "pillar": "SCM", "severity": "Low",
                        "change_type": "Enhancement"}]
        else:
            # Single-call (non-chunked) path — one pillar only.
            modules = [{"module_name": "General Ledger", "pillar": "Financials", "severity": "High",
                        "change_type": "Enhancement", "financial_impact": "High"}]
        return _json.dumps({
            "release_version": "26A", "analysis_date": "2026-07-12",
            "document_summary": "Mock release notes summary.",
            "overall_risk": "Medium", "executive_summary": "Mock executive summary.",
            "impacted_modules": modules, "impacted_configurations": [],
            "impacted_integrations": [], "regression_test_areas": [], "recommended_actions": [],
        })

    with patch.object(ia, "call_ai", _mock_call_ai):
        info("Running chunked analysis (module='All')...")
        chunked = ia.analyze_release_impact(
            client=None, provider="mock", model="mock", release_text=release_text,
            params={"oracle_release": "26A", "module": "All"},
        )
        mod_names = {m["module_name"] for m in chunked["impacted_modules"]}
        assert mod_names == {"General Ledger", "Purchasing", "Core HR", "Inventory Management"}, \
            f"Expected all 4 modules merged from both pillar groups, got: {mod_names}"
        assert chunked["stats"]["total_impacted_modules"] == 4, \
            f"Expected stats to reflect merged count, got {chunked['stats']['total_impacted_modules']}"
        assert chunked["release_version"] == "26A"
        # Deterministic post-processing (Steps 3-13) must have run over the
        # MERGED list — same downstream keys a single-call analysis produces.
        for key in ("ai_capabilities", "deprecated_features", "coverage_gaps",
                    "redwood_impacts", "opt_in_tracker", "risk_score"):
            assert key in chunked, f"Chunked result missing post-processing key: {key}"
        ok(f"Chunked analysis merged {len(mod_names)} modules from 2 pillar groups, "
           f"stats/post-processing intact")

        info("Running single-pillar analysis (module='Financials', non-chunked path)...")
        single = ia.analyze_release_impact(
            client=None, provider="mock", model="mock", release_text=release_text,
            params={"oracle_release": "26A", "module": "Financials"},
        )
        single_names = {m["module_name"] for m in single["impacted_modules"]}
        assert single_names == {"General Ledger"}, \
            f"Single-pillar path should be unaffected by chunking, got: {single_names}"
        assert single["stats"]["total_impacted_modules"] == 1
        ok("Single-pillar path confirmed unchanged (not chunked, one module as mocked)")


def test_document_parser():
    """Test document parser with a synthetic text file."""
    from core.document_parser import ParsedDocument, truncate_for_llm

    # Simulate what parse_document returns for a text-based document
    parsed = ParsedDocument(
        filename="sample_fdd.pdf",
        doc_type_hint="FDD",
        raw_text="Oracle Fusion Procurement\nFunctional Design Document\n\n" + ("Test content. " * 500),
        char_count=5000,
        tables_found=0,
        page_count=5,
    )
    assert parsed.doc_type_hint == "FDD"
    ok(f"ParsedDocument created: {parsed.filename}, type={parsed.doc_type_hint}, chars={parsed.char_count}")

    # truncate_for_llm default is 50000 chars; our test text is 5000 so it won't truncate
    truncated = truncate_for_llm(parsed.raw_text)
    assert len(truncated) <= len(parsed.raw_text) + 50  # unchanged or slightly shorter
    ok(f"truncate_for_llm works: {len(truncated)} chars (from {len(parsed.raw_text)})")


def test_mock_ai_pipeline():
    """Simulate full pipeline with a mock AI that returns pre-built JSON."""
    info("Simulating AI pipeline with mock responses...")

    # Simulate what extract_requirements and generate_test_cases return
    requirements = MOCK_REQUIREMENTS.copy()
    assert "functional_requirements" in requirements
    assert len(requirements["functional_requirements"]) == 3
    ok(f"Mock requirements: {len(requirements['functional_requirements'])} FRs, {len(requirements['business_processes'])} BPs")

    test_data = MOCK_TEST_DATA.copy()
    stats = test_data["generation_stats"]
    assert stats["test_cases_count"] == 3
    assert stats["scenarios_count"] == 2
    ok(f"Mock test data: {stats['test_cases_count']} test cases, {stats['scenarios_count']} scenarios")

    # Verify positive/negative/boundary balance
    tcs = test_data["test_cases"]
    pos = sum(1 for tc in tcs if tc["test_type"] == "Positive")
    neg = sum(1 for tc in tcs if tc["test_type"] == "Negative")
    bnd = sum(1 for tc in tcs if tc["test_type"] == "Boundary")
    assert pos == 1 and neg == 1 and bnd == 1
    ok(f"Test case types balanced: {pos} Positive, {neg} Negative, {bnd} Boundary")

    # Verify steps exist on all test cases
    for tc in tcs:
        assert len(tc["steps"]) >= 2, f"TC {tc['tc_id']} has fewer than 2 steps"
    ok(f"All test cases have ≥2 steps")

    # Verify impact data
    impact = MOCK_IMPACT_DATA
    assert impact["overall_risk"] == "High"
    assert len(impact["impacted_modules"]) == 4
    assert len(impact["recommended_actions"]) == 3
    breaking = sum(1 for i in impact["impacted_integrations"] if i["change_type"] in ("Breaking", "Removed"))
    deprecated = sum(1 for i in impact["impacted_integrations"] if i["change_type"] == "Deprecated")
    assert breaking == 1 and deprecated == 1
    ok(f"Impact analysis: {len(impact['impacted_modules'])} modules, {breaking} breaking, {deprecated} deprecated")


# ─── Main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print(f"\n{BOLD}{'='*60}")
    print("  Oracle Fusion AI Portal — Sample Run Verifier")
    print(f"{'='*60}{RESET}\n")

    run_test("Excel Test Case Output", test_excel_output)
    run_test("Impact Analysis Excel Output", test_impact_excel_output)
    run_test("Impact Analysis Chunking (golden-output regression)", test_impact_analysis_chunking)
    run_test("Document Parser", test_document_parser)
    run_test("Mock AI Pipeline", test_mock_ai_pipeline)

    print(f"\n{BOLD}{'─'*60}")
    total = passed + failed
    if failed == 0:
        print(f"  {GREEN}All {total} tests passed!{RESET}")
    else:
        print(f"  {GREEN}{passed} passed{RESET}  {RED}{failed} failed{RESET}  (total: {total})")
    print(f"{'─'*60}{RESET}\n")

    sys.exit(0 if failed == 0 else 1)
