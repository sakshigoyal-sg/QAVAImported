"""
Config Workbook Reviewer — parses, validates, and generates test cases
from Oracle Fusion configuration workbooks (Excel format).
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from pathlib import Path

logger = logging.getLogger(__name__)

# ── Mandatory config fields per Oracle module ──────────────────────────────────

MANDATORY_FIELDS: dict[str, list[str]] = {
    "P2P": [
        "Business Unit", "Supplier", "Payment Terms", "Approval Hierarchy",
        "Matching Policy", "Procurement BU", "Requisitioning BU",
    ],
    "O2C": [
        "Business Unit", "Customer", "Order Type", "Payment Method",
        "Shipping Rules", "Price List", "Revenue Category",
    ],
    "HCM": [
        "Business Unit", "Legal Entity", "Payroll", "Grade",
        "Department", "Location", "Job", "Position",
    ],
    "SCM": [
        "Organization", "Subinventory", "Item Category", "UOM",
        "Costing Method", "Locator", "Picking Rules",
    ],
    "Finance": [
        "Ledger", "Legal Entity", "Chart of Accounts", "Calendar",
        "Currency", "Accounting Period", "Journal Source",
    ],
    "OIC": [
        "Connection URL", "Authentication", "Endpoint", "Timeout",
        "Retry Policy", "Error Notification", "Tracking Fields",
    ],
    "Security": [
        "Role Name", "Privilege", "Data Security Policy",
        "Business Unit Access", "Segregation of Duties",
    ],
}

# ── Sheet name signatures that identify a config workbook ─────────────────────

CONFIG_SHEET_SIGNATURES = [
    "setup", "configuration", "config", "parameters", "settings",
    "business rules", "system options", "design decisions", "fitgap",
    "fit-gap", "fit gap", "master data", "configuration decisions",
    "decisions", "options",
]

# ── High-risk config keywords — these items are critical to re-test on change ─

HIGH_RISK_KEYWORDS = [
    "approval", "matching", "payment terms", "ledger", "chart of accounts",
    "business unit", "legal entity", "payroll", "tax", "integration",
    "workflow", "notification", "tolerance", "sod", "segregation",
    "security", "data access", "role", "privilege",
]

# ── Navigation paths per module for step generation ───────────────────────────

_MODULE_NAV = {
    "P2P":      "Procurement > Setup > Procurement Configuration",
    "O2C":      "Order Management > Setup > Order Management Configuration",
    "HCM":      "My Workforce > Setup > Workforce Structures",
    "SCM":      "Inventory > Setup > Organizations",
    "Finance":  "General Ledger > Setup > Ledger Configuration",
    "OIC":      "OIC Console > Integrations > Connections",
    "Security": "Navigator > Tools > Security Console",
}


def is_config_workbook(sheet_names: list[str]) -> bool:
    """Return True if ≥3 sheet names match config workbook signatures."""
    matched = sum(
        1 for name in sheet_names
        if any(sig in name.lower().strip() for sig in CONFIG_SHEET_SIGNATURES)
    )
    return matched >= 3


class ConfigWorkbookReviewer:
    """Parse, validate, and generate test cases from Oracle Fusion config workbooks."""

    def __init__(self, memory=None):
        self.memory = memory  # AgentMemory, optional

    # ── 1. Parse ───────────────────────────────────────────────────────────────

    def parse_workbook(self, path: str) -> dict:
        """
        Parse an Oracle Fusion config workbook (Excel) into structured data.
        Returns dict: filename, sheets, config_items, module_detected, parsed_at.
        Each config_item: {sheet, row, parameter, value, notes, status, module_hint,
                           is_tbd, is_high_risk}
        """
        try:
            import openpyxl
        except ImportError:
            raise ImportError("openpyxl not installed. Run: pip install openpyxl")

        p = Path(path)
        if not p.exists():
            return {"success": False, "error": f"File not found: {path}"}

        wb = openpyxl.load_workbook(str(p), read_only=True, data_only=True)
        sheets = list(wb.sheetnames)

        config_items: list[dict] = []
        sheet_summaries: list[dict] = []

        for sheet_name in sheets:
            ws = wb[sheet_name]
            header_row: list[str] | None = None
            data_rows = 0

            for row_idx, row in enumerate(ws.iter_rows(values_only=True), 1):
                cells = [str(c).strip() if c is not None else "" for c in row]
                if not any(cells):
                    continue

                # Detect header: first non-empty row with ≥2 non-empty cells
                if header_row is None:
                    if sum(1 for c in cells if c) >= 2:
                        header_row = [c.lower() for c in cells]
                        continue

                data_rows += 1
                if header_row:
                    item = self._row_to_config_item(sheet_name, row_idx, cells, header_row)
                    if item:
                        config_items.append(item)

            sheet_summaries.append({
                "name": sheet_name,
                "row_count": data_rows,
                "has_header": header_row is not None,
                "columns": header_row or [],
            })

        wb.close()

        module_detected = self._detect_module(sheets, config_items)

        result = {
            "success": True,
            "filename": p.name,
            "path": str(p),
            "sheets": sheet_summaries,
            "sheet_names": sheets,
            "config_items": config_items,
            "config_items_count": len(config_items),
            "module_detected": module_detected,
            "is_config_workbook": is_config_workbook(sheets),
            "parsed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        logger.info("[ConfigReviewer] Parsed %s: %d items, module=%s",
                    p.name, len(config_items), module_detected)
        return result

    def _row_to_config_item(
        self, sheet: str, row_idx: int, cells: list[str], header: list[str]
    ) -> dict | None:
        """Map a spreadsheet row to a structured config item using header detection.

        Strategy:
        1. Try keyword matching on header column names.
        2. Fall back to positional: col-0 = parameter, col-1 = value.
        """
        if not any(cells):
            return None

        col_map: dict[str, int] = {}
        for i, h in enumerate(header):
            if i >= len(cells):
                break
            h = h.lower().strip()
            if any(kw in h for kw in ["parameter", "setup item", "config item", "configuration item",
                                        "field", "attribute", "feature", "option", "setting", "task",
                                        "setup task", "requirement", "question"]):
                col_map.setdefault("parameter", i)
            elif any(kw in h for kw in ["value", "decision", "answer", "selection", "configured",
                                          "configuration value", "proposed", "agreed", "client decision"]):
                col_map.setdefault("value", i)
            elif any(kw in h for kw in ["notes", "comment", "description", "explanation", "remark",
                                          "justification", "rationale"]):
                col_map.setdefault("notes", i)
            elif any(kw in h for kw in ["status", "complete", "done", "tbd", "confirmed", "sign-off",
                                          "approval", "reviewed"]):
                col_map.setdefault("status", i)
            elif any(kw in h for kw in ["module", "area", "process", "functional", "workstream"]):
                col_map.setdefault("module_hint", i)

        def _get(key: str, fallback: int) -> str:
            idx = col_map.get(key, fallback)
            return cells[idx].strip() if 0 <= idx < len(cells) else ""

        parameter = _get("parameter", 0)
        value     = _get("value", 1)
        notes     = _get("notes", 2)
        status    = _get("status", 3)
        module_hint = _get("module_hint", -1)

        # Skip rows that are clearly not config data
        _SKIP = {"none", "n/a", "#", "parameter", "field", "config item", "setup item",
                 "configuration item", "question", "task", "item", "s.no", "sr no", "no.", ""}
        if not parameter or parameter.lower() in _SKIP:
            return None
        # Skip numeric-only "parameter" cells (row numbers)
        if parameter.replace(".", "").isdigit():
            return None

        combined = (value + " " + status).lower()
        tbd_keywords = ["tbd", "to be decided", "to be confirmed", "tbc", "pending",
                        "???", "n/a", "not decided", "under review", "open"]
        is_tbd = (
            any(kw in combined for kw in tbd_keywords)
            or not value.strip()
        )
        is_high_risk = any(kw in parameter.lower() for kw in HIGH_RISK_KEYWORDS)

        return {
            "sheet": sheet,
            "row": row_idx,
            "parameter": parameter,
            "value": value if value.strip() else "TBD",
            "notes": notes,
            "status": status,
            "module_hint": module_hint,
            "is_tbd": is_tbd,
            "is_high_risk": is_high_risk,
        }

    def _detect_module(self, sheet_names: list[str], config_items: list[dict]) -> str:
        """Score content to detect the primary Oracle module."""
        MODULE_SIGNALS = {
            "P2P":      ["procurement", "purchase", "supplier", "invoice", "payment", "requisition", "payables"],
            "O2C":      ["order", "customer", "shipment", "receivables", "revenue", "fulfillment"],
            "HCM":      ["hr", "human capital", "payroll", "employee", "hire", "workforce", "benefits"],
            "SCM":      ["inventory", "warehouse", "manufacturing", "item", "bom", "serial", "subinventory"],
            "Finance":  ["general ledger", "gl", "journal", "ledger", "fixed asset", "cash management", "budget"],
            "OIC":      ["integration", "oic", "adapter", "rest", "soap", "connection", "orchestration"],
            "Security": ["security", "role", "privilege", "sod", "segregation", "access"],
        }
        all_text = " ".join(
            list(sheet_names) + [i.get("parameter", "") + " " + i.get("value", "") for i in config_items]
        ).lower()
        scores = {m: sum(all_text.count(s) for s in sigs) for m, sigs in MODULE_SIGNALS.items()}
        best = max(scores, key=scores.get)
        return best if scores[best] > 0 else "General"

    # ── 2. Validate Completeness ───────────────────────────────────────────────

    def validate_completeness(self, workbook_data: dict) -> dict:
        """
        Validate config workbook against MANDATORY_FIELDS for the detected module.
        Returns: completeness_score, missing_fields, tbd_items, high_risk_tbd, issues, status.
        """
        module = workbook_data.get("module_detected", "General")
        items = workbook_data.get("config_items", [])

        configured = {i["parameter"].lower() for i in items if i.get("parameter")}
        tbd_items = [i for i in items if i.get("is_tbd")]
        high_risk_tbd = [i for i in tbd_items if i.get("is_high_risk")]

        mandatory = MANDATORY_FIELDS.get(module, [])
        missing = [f for f in mandatory if not any(f.lower() in c for c in configured)]

        # Score: deduct for missing mandatory and TBD items
        deductions = len(missing) * 10 + len(high_risk_tbd) * 8 + min(len(tbd_items) - len(high_risk_tbd), 10) * 3
        score = max(0, 100 - deductions)

        issues = []
        if missing:
            issues.append(f"{len(missing)} mandatory field(s) not found: {', '.join(missing[:5])}")
        if high_risk_tbd:
            issues.append(
                f"{len(high_risk_tbd)} high-risk item(s) still TBD: "
                + ", ".join(i["parameter"] for i in high_risk_tbd[:3])
            )
        if tbd_items:
            issues.append(f"{len(tbd_items)} total TBD item(s) — {len(high_risk_tbd)} high-risk")

        return {
            "module": module,
            "completeness_score": score,
            "total_items": len(items),
            "configured_items": len(items) - len(tbd_items),
            "tbd_count": len(tbd_items),
            "high_risk_tbd_count": len(high_risk_tbd),
            "missing_mandatory_fields": missing,
            "tbd_items": [{"parameter": i["parameter"], "sheet": i["sheet"]} for i in tbd_items[:20]],
            "high_risk_tbd_items": [{"parameter": i["parameter"], "sheet": i["sheet"]} for i in high_risk_tbd],
            "issues": issues,
            "status": "PASS" if score >= 80 else "WARNING" if score >= 60 else "FAIL",
        }

    # ── 3. Analyze Release Impact ──────────────────────────────────────────────

    def analyze_release_impact(self, workbook_data: dict, release_notes: str = "") -> dict:
        """
        Derive impacted business process areas from the config workbook content.

        Always produces meaningful output — maps each config item to the downstream
        Oracle process areas that must be tested as a result of that configuration.
        Release notes (optional) add an extra layer: items mentioned in the release
        notes are escalated to HIGH risk with a "release-touched" tag.

        Returns:
            impacted_areas    — grouped list of process areas to test (with severity)
            impacted_items    — per-item detail with mapped areas and risk
            tbd_risks         — items still TBD that block a definitive impact call
            release_touched   — items specifically mentioned in release notes (if any)
            recommendations   — actionable test-focus recommendations
            overall_risk_level, high_risk_count, impacted_items_count
        """
        items  = workbook_data.get("config_items", [])
        module = workbook_data.get("module_detected", "General")
        rn_lower   = release_notes.lower() if release_notes else ""
        rn_words   = set(w for w in rn_lower.split() if len(w) > 3)

        # ── Config → process area lookup ──────────────────────────────────────
        # Each entry: keyword → {areas: [...], test_focus: str, severity: HIGH|MEDIUM}
        _MAP = {
            # Approvals / Workflow
            "approval":       {"areas": ["Purchase Order Approval", "Invoice Approval Workflow",
                                          "Requisition Approval", "AP/AR Approval Routing"],
                               "test_focus": "Test all approval paths, rejection, and escalation routes",
                               "severity": "HIGH"},
            "workflow":       {"areas": ["Approval Workflows", "Notification Rules", "Escalation Paths"],
                               "test_focus": "Walk every workflow branch including timeout/escalation",
                               "severity": "HIGH"},
            "notification":   {"areas": ["Email/Bell Notifications", "Alert Rules"],
                               "test_focus": "Verify notifications trigger and reach correct recipients",
                               "severity": "MEDIUM"},

            # P2P
            "matching":       {"areas": ["2-Way / 3-Way Match", "Invoice Matching", "PO Receipt Matching"],
                               "test_focus": "Validate matching tolerances and exception handling at boundary values",
                               "severity": "HIGH"},
            "payment terms":  {"areas": ["Supplier Payment Run", "AP Aging", "Discount Capture"],
                               "test_focus": "Confirm due dates and early-pay discount windows calculate correctly",
                               "severity": "HIGH"},
            "payment":        {"areas": ["Supplier Payments", "AP Payment Processing", "Bank Reconciliation"],
                               "test_focus": "End-to-end payment cycle including bank file generation",
                               "severity": "HIGH"},
            "procurement bu": {"areas": ["Requisition-to-PO Flow", "Procurement BU Assignment"],
                               "test_focus": "Verify BU-level procurement controls and cross-BU requisitions",
                               "severity": "MEDIUM"},
            "supplier":       {"areas": ["Supplier Registration", "Supplier Portal", "AP Transactions"],
                               "test_focus": "Full supplier lifecycle from registration to invoice payment",
                               "severity": "MEDIUM"},
            "requisition":    {"areas": ["Self-Service Procurement", "Requisition Approval", "PR-to-PO Conversion"],
                               "test_focus": "Requisition entry, approval, and auto-creation of PO",
                               "severity": "MEDIUM"},
            "tolerance":      {"areas": ["Invoice Matching Tolerances", "Budget Tolerances", "Variance Controls"],
                               "test_focus": "Test boundary values at, above, and below tolerance limits",
                               "severity": "HIGH"},

            # O2C
            "order type":     {"areas": ["Sales Order Entry", "Order Management", "Revenue Recognition"],
                               "test_focus": "Validate order type rules, pricing, and billing behaviour",
                               "severity": "HIGH"},
            "price list":     {"areas": ["Order Pricing", "Customer Invoicing", "Revenue"],
                               "test_focus": "Verify pricing rules, discounts, and price-list precedence",
                               "severity": "MEDIUM"},
            "shipping":       {"areas": ["Order Fulfillment", "Pick-Pack-Ship", "Logistics Integration"],
                               "test_focus": "End-to-end fulfillment including carrier and shipment confirmation",
                               "severity": "MEDIUM"},
            "customer":       {"areas": ["Customer Account", "Credit Management", "AR Transactions"],
                               "test_focus": "Validate credit limit enforcement and customer profile rules",
                               "severity": "MEDIUM"},
            "revenue":        {"areas": ["Revenue Recognition", "Billing Rules", "AR Accounting"],
                               "test_focus": "Verify revenue schedule, billing, and GL posting",
                               "severity": "HIGH"},

            # HCM
            "payroll":        {"areas": ["Payroll Processing", "Tax Calculation", "Payslip Generation", "GL Transfer"],
                               "test_focus": "Full payroll cycle including costing and GL posting",
                               "severity": "HIGH"},
            "grade":          {"areas": ["Salary Administration", "Compensation Bands", "Step Progression"],
                               "test_focus": "Verify grade/step salary calculations and progression rules",
                               "severity": "MEDIUM"},
            "department":     {"areas": ["Org Hierarchy", "Workforce Reporting", "Cost Centre Allocation"],
                               "test_focus": "Validate org structure, cost centre assignment, and reporting rollup",
                               "severity": "MEDIUM"},
            "position":       {"areas": ["Position Management", "Headcount Budgeting", "Hiring Controls"],
                               "test_focus": "Verify position-based hiring controls and headcount limits",
                               "severity": "MEDIUM"},
            "benefits":       {"areas": ["Benefits Enrolment", "Eligibility Rules", "Payroll Deductions"],
                               "test_focus": "Test eligibility, enrolment, and payroll deduction accuracy",
                               "severity": "MEDIUM"},

            # Finance
            "ledger":         {"areas": ["Journal Entry", "GL Reporting", "Period Close", "Consolidation"],
                               "test_focus": "Full accounting cycle, manual journals, and period-end close",
                               "severity": "HIGH"},
            "chart of accounts": {"areas": ["Account Coding", "Segment Validation", "Budget", "Financial Reports"],
                               "test_focus": "Verify COA segment combinations, cross-validation rules, and report mapping",
                               "severity": "HIGH"},
            "calendar":       {"areas": ["Accounting Periods", "Period Close", "Year-End Processing"],
                               "test_focus": "Period-open/close transitions and date-based transaction processing",
                               "severity": "HIGH"},
            "tax":            {"areas": ["Tax Calculation", "Tax Reporting", "AP/AR Tax Lines"],
                               "test_focus": "Tax applicability rules, rates, and statutory reporting",
                               "severity": "HIGH"},
            "journal":        {"areas": ["Manual Journals", "AutoPost Rules", "Subledger Accounting"],
                               "test_focus": "Verify journal sources, categories, and SLA rule derivation",
                               "severity": "MEDIUM"},
            "currency":       {"areas": ["Foreign Currency Revaluation", "Translation", "Multi-Currency AR/AP"],
                               "test_focus": "Multi-currency transactions, revaluation, and gain/loss posting",
                               "severity": "HIGH"},
            "budget":         {"areas": ["Budget Entry", "Budget Control", "Funds Availability"],
                               "test_focus": "Budget check on PO/journals and funds reservation flow",
                               "severity": "MEDIUM"},

            # OIC / Integration
            "connection":     {"areas": ["Integration Testing", "API Connectivity", "Adapter Testing"],
                               "test_focus": "Verify connection health, authentication, and error on bad credentials",
                               "severity": "HIGH"},
            "endpoint":       {"areas": ["Inbound/Outbound Services", "Data Sync", "API Availability"],
                               "test_focus": "End-to-end integration flows with deliberate error simulation",
                               "severity": "HIGH"},
            "timeout":        {"areas": ["Integration Reliability", "Error Handling", "Retry Logic"],
                               "test_focus": "Simulate timeout conditions and verify retry/error notification",
                               "severity": "MEDIUM"},
            "integration":    {"areas": ["Integration Monitoring", "Data Sync", "Error Reprocessing"],
                               "test_focus": "Monitor integrations for failures and test reprocessing",
                               "severity": "HIGH"},
            "authentication": {"areas": ["OAuth / Basic Auth", "Connection Security", "Token Refresh"],
                               "test_focus": "Verify auth methods and token expiry/refresh scenarios",
                               "severity": "HIGH"},

            # Security
            "role":           {"areas": ["User Access Testing", "Role-Based Navigation", "Menu Visibility"],
                               "test_focus": "Verify role assignments grant correct access and deny unauthorised actions",
                               "severity": "HIGH"},
            "privilege":      {"areas": ["Function Security", "Page/Button Availability", "Task Access"],
                               "test_focus": "Positive and negative access tests for each privilege",
                               "severity": "HIGH"},
            "sod":            {"areas": ["Segregation of Duties", "Audit Compliance", "SOX Controls"],
                               "test_focus": "Simulate SOD conflict scenarios and verify detection/blocking",
                               "severity": "HIGH"},
            "data security":  {"areas": ["Row-Level Security", "Data Access Sets", "BU Visibility"],
                               "test_focus": "Verify users can only view and act on authorised data",
                               "severity": "HIGH"},
            "data access":    {"areas": ["Data Access Set", "Ledger Access", "BU/OU Security"],
                               "test_focus": "Cross-user data access validation per access set definition",
                               "severity": "HIGH"},

            # General
            "business unit":  {"areas": ["BU-Level Configurations", "Cross-BU Transactions", "BU Reporting"],
                               "test_focus": "Test all BU-specific rules and cross-BU scenarios",
                               "severity": "HIGH"},
            "legal entity":   {"areas": ["Intercompany Transactions", "Legal Employer", "Statutory Reporting"],
                               "test_focus": "Intercompany flows and legal entity-specific reporting",
                               "severity": "HIGH"},
            "organisation":   {"areas": ["Operating Unit / BU", "Org Structures", "Inventory Org"],
                               "test_focus": "Validate org assignment and cross-org transaction rules",
                               "severity": "MEDIUM"},
        }

        # ── Step 1: Map each config item to process areas ─────────────────────
        impacted_items: list[dict] = []
        area_set: dict[str, dict] = {}   # area_name → {severity, sources, test_focus}
        tbd_risks: list[dict] = []
        release_touched: list[dict] = []

        for item in items:
            param_lower = item.get("parameter", "").lower()
            value_lower = item.get("value", "").lower()
            is_hr  = item.get("is_high_risk", False)
            is_tbd = item.get("is_tbd", False)

            # Check if release notes mention this item
            rn_hit = bool(rn_words and any(w in param_lower for w in rn_words))

            # Find all matching map entries
            matched_map = [
                (kw, entry) for kw, entry in _MAP.items()
                if kw in param_lower or any(kw in w for w in param_lower.split())
            ]

            if is_tbd:
                tbd_risks.append({
                    "parameter": item["parameter"],
                    "sheet": item["sheet"],
                    "note": "Value not decided — cannot fully assess impact until confirmed",
                })

            if not matched_map and not is_hr:
                continue

            # Use map entry if found, else generic high-risk fallback
            if matched_map:
                kw, entry = matched_map[0]
                process_areas = entry["areas"]
                test_focus    = entry["test_focus"]
                severity      = "HIGH" if (is_hr or entry["severity"] == "HIGH" or rn_hit) else "MEDIUM"
            else:
                process_areas = [f"{item['sheet']} Configuration Validation"]
                test_focus    = f"Verify '{item['parameter']}' is correctly enforced in business transactions"
                severity      = "HIGH"

            if rn_hit:
                severity = "HIGH"
                release_touched.append({
                    "parameter": item["parameter"],
                    "current_value": item.get("value", "TBD"),
                    "sheet": item["sheet"],
                })

            # Accumulate process areas
            for area in process_areas:
                if area not in area_set:
                    area_set[area] = {"severity": severity, "sources": [], "test_focus": test_focus}
                else:
                    if severity == "HIGH":
                        area_set[area]["severity"] = "HIGH"
                area_set[area]["sources"].append(item["parameter"])

            impacted_items.append({
                "parameter":     item["parameter"],
                "current_value": item.get("value", "TBD"),
                "sheet":         item["sheet"],
                "risk":          severity,
                "process_areas": process_areas,
                "test_focus":    test_focus,
                "release_touched": rn_hit,
                "is_tbd":        is_tbd,
            })

        # ── Step 2: Build ranked area list ────────────────────────────────────
        impacted_areas = sorted(
            [
                {
                    "area":       area,
                    "severity":   meta["severity"],
                    "test_focus": meta["test_focus"],
                    "driven_by":  list(dict.fromkeys(meta["sources"]))[:4],
                }
                for area, meta in area_set.items()
            ],
            key=lambda x: (0 if x["severity"] == "HIGH" else 1, x["area"]),
        )

        high_count  = sum(1 for a in impacted_areas if a["severity"] == "HIGH")
        total_items = len(impacted_items)

        # ── Step 3: Build recommendations ─────────────────────────────────────
        recommendations: list[str] = []

        if release_touched:
            recommendations.append(
                f"{len(release_touched)} config item(s) are directly mentioned in the release notes "
                f"and must be re-validated: "
                + ", ".join(i["parameter"] for i in release_touched[:4])
            )

        high_areas = [a["area"] for a in impacted_areas if a["severity"] == "HIGH"][:5]
        if high_areas:
            recommendations.append(
                "HIGH priority test areas: " + "; ".join(high_areas)
            )

        if tbd_risks:
            recommendations.append(
                f"{len(tbd_risks)} TBD item(s) must be decided before final impact can be assessed: "
                + ", ".join(i["parameter"] for i in tbd_risks[:3])
            )

        # Module-specific mandatory checks
        _module_checks = {
            "Finance":  "Verify period-end close config is unchanged — GL and AP periods must remain open/closed as planned",
            "P2P":      "Run a complete procure-to-pay cycle (PR → PO → GR → Invoice → Payment) after any config change",
            "O2C":      "Run an end-to-end order-to-cash cycle (Order → Pick → Ship → Invoice → Receipt) after config changes",
            "HCM":      "Run a payroll parallel test after any HCM config change to verify no payslip variance",
            "OIC":      "Trigger each integration and verify data lands correctly in target system",
            "Security": "Run user access certification — verify all roles grant correct and minimum required access",
        }
        if module in _module_checks:
            recommendations.append(_module_checks[module])

        recommendations.append(
            "Capture baseline screenshots of key configured values before go-live for regression comparison"
        )

        risk_level = "HIGH" if high_count >= 3 else "MEDIUM" if impacted_areas else "LOW"

        return {
            "module":                 module,
            "overall_risk_level":     risk_level,
            "impacted_items_count":   total_items,
            "high_risk_count":        high_count,
            "impacted_areas":         impacted_areas,
            "impacted_items":         impacted_items[:40],
            "tbd_risks":              tbd_risks[:20],
            "release_touched":        release_touched,
            "release_notes_provided": bool(release_notes.strip()),
            "recommendations":        recommendations,
        }

    # ── 4. Generate Config Test Cases ─────────────────────────────────────────

    def generate_config_test_cases(self, workbook_data: dict) -> list[dict]:
        """
        Generate test cases targeting config items.
        One happy-path TC per sheet, plus individual TCs for high-risk / TBD items.
        Returns list of test case dicts compatible with the portal Excel format.
        """
        items = workbook_data.get("config_items", [])
        module = workbook_data.get("module_detected", "General")
        filename = workbook_data.get("filename", "Config Workbook")

        by_sheet: dict[str, list] = defaultdict(list)
        for item in items:
            if item.get("parameter"):
                by_sheet[item["sheet"]].append(item)

        test_cases: list[dict] = []
        tc_counter = 1

        for sheet_name, sheet_items in by_sheet.items():
            high_risk = [i for i in sheet_items if i.get("is_high_risk")]
            tbd = [i for i in sheet_items if i.get("is_tbd")]
            configured = [i for i in sheet_items if not i.get("is_tbd")]

            # Happy path: verify all configured values are active
            if configured:
                test_cases.append(self._build_tc(
                    tc_id=f"CFG-{tc_counter:03d}",
                    name=f"Verify {sheet_name} Configuration — Happy Path",
                    test_type="Positive",
                    module=module, sheet=sheet_name,
                    items=configured[:5],
                    objective=f"Validate that all {sheet_name} configured values are saved and active in Oracle Fusion",
                    steps=self._steps_verify_config(configured, module, sheet_name),
                    expected=f"All {sheet_name} configuration values are correctly reflected in Oracle Fusion",
                    source_file=filename,
                ))
                tc_counter += 1

            # High-risk: individual enforcement validation
            for item in high_risk[:3]:
                test_cases.append(self._build_tc(
                    tc_id=f"CFG-{tc_counter:03d}",
                    name=f"Validate High-Risk Config: {item['parameter']}",
                    test_type="Negative",
                    module=module, sheet=sheet_name,
                    items=[item],
                    objective=f"Verify '{item['parameter']}' is correctly enforced in business transactions",
                    steps=self._steps_high_risk_config(item, module),
                    expected=(
                        f"System correctly enforces '{item['parameter']}' = "
                        f"'{item.get('value','[TBD]')}' across all relevant transactions"
                    ),
                    source_file=filename,
                ))
                tc_counter += 1

            # TBD: placeholder test to confirm once decisions finalised
            if tbd:
                test_cases.append(self._build_tc(
                    tc_id=f"CFG-{tc_counter:03d}",
                    name=f"Pending Config Validation — {sheet_name} TBD Items",
                    test_type="Boundary",
                    module=module, sheet=sheet_name,
                    items=tbd[:3],
                    objective=f"Validate {len(tbd)} TBD configuration item(s) once decisions are finalised",
                    steps=[
                        {"step_no": 1, "action": "Login to Oracle Fusion as Implementation Consultant", "expected": "Logged in successfully"},
                        {"step_no": 2, "action": f"Navigate to Setup and Maintenance > {sheet_name}", "expected": "Setup page displayed"},
                        {"step_no": 3, "action": f"Confirm values for: {', '.join(i['parameter'] for i in tbd[:3])}", "expected": "Values confirmed with client"},
                        {"step_no": 4, "action": "Update each TBD value with agreed configuration setting", "expected": "Values saved successfully"},
                        {"step_no": 5, "action": "Run a business transaction to verify the config is applied", "expected": "Transaction processes per configured setting"},
                    ],
                    expected=f"All {len(tbd)} TBD item(s) confirmed and validated in Oracle Fusion",
                    source_file=filename,
                ))
                tc_counter += 1

        logger.info("[ConfigReviewer] Generated %d config test cases (module=%s)", len(test_cases), module)
        return test_cases

    def _build_tc(
        self, tc_id, name, test_type, module, sheet, items,
        objective, steps, expected, source_file,
    ) -> dict:
        return {
            "tc_id": tc_id,
            "tc_name": name,
            "module": module,
            "sub_module": sheet,
            "l2_process": sheet,
            "test_type": test_type,
            "priority": "P1" if test_type == "Negative" else "P2",
            "objective": objective,
            "preconditions": (
                "Oracle Fusion Setup and Maintenance access granted. "
                "Config workbook decisions finalised and signed off."
            ),
            "steps": steps,
            "expected_result": expected,
            "test_data": {
                "source": source_file,
                "config_items": [{"parameter": i["parameter"], "value": i.get("value", "TBD")} for i in items],
            },
            "automation_feasibility": "Manual",
            "source": "config_workbook_review",
        }

    def _steps_verify_config(self, items: list, module: str, sheet: str) -> list[dict]:
        nav = _MODULE_NAV.get(module, "Navigator > Setup and Maintenance")
        steps: list[dict] = [
            {"step_no": 1, "action": "Login to Oracle Fusion as System Administrator", "expected": "Logged in successfully"},
            {"step_no": 2, "action": f"Navigate to {nav}", "expected": f"{sheet} configuration page displayed"},
        ]
        for i, item in enumerate(items[:4], 3):
            steps.append({
                "step_no": i,
                "action": (
                    f"Locate '{item['parameter']}' and verify value is set to "
                    f"'{item.get('value','[configured value]')}'"
                ),
                "expected": f"'{item['parameter']}' displays correct configured value",
            })
        steps.append({
            "step_no": len(steps) + 1,
            "action": "Run a sample business transaction to confirm the configuration is applied end-to-end",
            "expected": "Transaction processes correctly per the configured settings",
        })
        return steps

    def _steps_high_risk_config(self, item: dict, module: str) -> list[dict]:
        return [
            {"step_no": 1, "action": "Login to Oracle Fusion as System Administrator", "expected": "Logged in successfully"},
            {"step_no": 2, "action": "Navigate to Setup and Maintenance > Search Tasks", "expected": "Task search displayed"},
            {"step_no": 3, "action": f"Search for '{item['parameter']}' configuration task and open it", "expected": "Configuration task opened"},
            {"step_no": 4, "action": f"Verify current value matches workbook decision: '{item.get('value','[TBD]')}'", "expected": "Value matches workbook specification"},
            {"step_no": 5, "action": "Attempt a business transaction that exercises this configuration rule", "expected": "System correctly applies the configuration rule"},
            {"step_no": 6, "action": "Attempt a transaction that VIOLATES this configuration rule", "expected": "System rejects or warns correctly per configuration"},
            {"step_no": 7, "action": "Review audit trail to confirm the rule was enforced", "expected": "Audit log confirms configuration was applied"},
        ]

    # ── 5. Build Report ────────────────────────────────────────────────────────

    def build_config_report(
        self,
        workbook_data: dict,
        validation: dict | None = None,
        impact: dict | None = None,
    ) -> str:
        """Build a markdown Config Review report."""
        ts = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
        filename = workbook_data.get("filename", "Unknown")
        module = workbook_data.get("module_detected", "General")
        item_count = workbook_data.get("config_items_count", 0)
        sheets = workbook_data.get("sheet_names", [])

        lines = [
            "# Oracle Fusion Configuration Workbook Review",
            f"_File: {filename} | Module: {module} | Generated: {ts}_",
            "",
            "---",
            "",
            "## 1. Workbook Overview",
            "",
            f"- **File**: {filename}",
            f"- **Module**: {module}",
            f"- **Sheets**: {', '.join(list(sheets)[:8])}",
            f"- **Total Config Items**: {item_count}",
            f"- **Config Workbook Detected**: {'Yes' if workbook_data.get('is_config_workbook') else 'No (< 3 matching sheet names)'}",
            "",
        ]

        if validation:
            score = validation.get("completeness_score", 0)
            status = validation.get("status", "UNKNOWN")
            icon = "✅" if status == "PASS" else "⚠️" if status == "WARNING" else "❌"
            lines += [
                "## 2. Completeness Validation",
                "",
                f"**Completeness Score: {score}/100 {icon} {status}**",
                "",
                "| Metric | Value |",
                "|--------|-------|",
                f"| Total Items | {validation.get('total_items', 0)} |",
                f"| Configured | {validation.get('configured_items', 0)} |",
                f"| TBD / Pending | {validation.get('tbd_count', 0)} |",
                f"| High-Risk TBD | {validation.get('high_risk_tbd_count', 0)} |",
                "",
            ]
            missing = validation.get("missing_mandatory_fields", [])
            if missing:
                lines += [f"**Missing Mandatory Fields ({len(missing)}):**", ""]
                lines += [f"- {f}" for f in missing]
                lines.append("")
            for issue in validation.get("issues", []):
                lines.append(f"- {issue}")
            high_risk_tbd = validation.get("high_risk_tbd_items", [])
            if high_risk_tbd:
                lines += ["", "**High-Risk TBD Items (resolve before UAT):**", ""]
                for item in high_risk_tbd[:8]:
                    lines.append(f"- `{item['parameter']}` (Sheet: {item['sheet']})")
                lines.append("")

        if impact:
            risk = impact.get("overall_risk_level", "UNKNOWN")
            risk_icon = "🔴" if risk == "HIGH" else "🟡" if risk == "MEDIUM" else "🟢"
            rn_note = " _(Release Notes Applied)_" if impact.get("release_notes_provided") else ""
            lines += [
                "## 3. Impacted Areas & Release Impact Analysis",
                "",
                f"**Overall Risk Level: {risk_icon} {risk}**{rn_note}",
                "",
                f"- Config Items Mapped: {impact.get('impacted_items_count', 0)}",
                f"- High-Priority Areas: {impact.get('high_risk_count', 0)}",
                f"- TBD Items (impact unknown): {len(impact.get('tbd_risks', []))}",
                "",
            ]

            high_areas = [a for a in impact.get("impacted_areas", []) if a.get("severity") == "HIGH"]
            med_areas  = [a for a in impact.get("impacted_areas", []) if a.get("severity") != "HIGH"]

            if high_areas:
                lines += ["**⚠️ HIGH Priority — Test These Areas:**", ""]
                lines += ["| Process Area | Test Focus |", "|-------------|-----------|"]
                for a in high_areas[:8]:
                    lines.append(f"| **{a['area']}** | {a['test_focus']} |")
                lines.append("")

            if med_areas:
                lines += ["**📋 Medium Priority Areas:**", ""]
                for a in med_areas[:6]:
                    lines.append(f"- {a['area']} — {a['test_focus']}")
                lines.append("")

            tbd_risks = impact.get("tbd_risks", [])
            if tbd_risks:
                lines += ["**⏳ TBD Items — Impact Unknown Until Decided:**", ""]
                for t in tbd_risks[:6]:
                    lines.append(f"- `{t['parameter']}` (Sheet: {t['sheet']})")
                lines.append("")

            lines += ["**Recommendations:**", ""]
            for rec in impact.get("recommendations", []):
                lines.append(f"- {rec}")
            lines.append("")

        lines += ["---", "_Oracle Fusion AI Portal — Config Workbook Reviewer_"]
        return "\n".join(lines)
