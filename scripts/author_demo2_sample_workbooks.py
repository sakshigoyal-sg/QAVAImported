#!/usr/bin/env python3
"""
Demo2 journey — author 2 static, selectable sample config workbooks.

Reuses scripts/seed_release_assurance_cycle.py::_author_config_workbook()'s
exact pattern (openpyxl, "Setup Item | Configuration Value | Module | Status
| Notes" header shape agent/config_workbook_reviewer.py already expects), but
writes to a fixed static path instead of a temp file, so the portal can serve
them for a "pick a sample workbook" UI affordance rather than generating one
fresh per request.

Workbook 1 (Core HR & Payroll) reuses demo2's own config_sheets content
already defined in seed_release_assurance_cycle.py's PRESETS — same content,
not duplicated by hand.

Workbook 2 (Procurement & Payables) is new sample content in the identical
style: realistic client-configuration setup items only (approval hierarchies,
matching tolerances, payment terms) — never an invented Oracle platform fact,
same discipline the existing sample-workbook function already follows.

Usage:
    python3 scripts/author_demo2_sample_workbooks.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "static" / "sample_data"

PROCUREMENT_PAYABLES_SHEETS = {
    "Procurement Setup": [
        ("Approval Hierarchy Configuration", "3-tier: Buyer > Manager > Category Lead", "Confirmed", "Procurement"),
        ("Supplier Qualification Workflow", "Standard onboarding with compliance checks", "Confirmed", "Procurement"),
        ("Purchase Requisition Routing", "Cost-center based auto-routing", "Confirmed", "Procurement"),
        ("Catalog Content Management Rules", "TBD", "Open", "Procurement"),
        ("Sourcing Event Templates", "TBD", "Under Review", "Procurement"),
    ],
    "Payables Setup": [
        ("Invoice Matching Tolerance", "3-way match, 2% variance", "Confirmed", "Payables"),
        ("Payment Terms Configuration", "Net 30 standard, Net 45 for strategic suppliers", "Confirmed", "Payables"),
        ("Withholding Tax Setup", "TBD", "Pending", "Payables"),
    ],
}

# Deliberately the "complex" preloaded workbook: 4 sheets, ~30 rows, spanning
# Order Management -> Receivables -> Financials (GL/Consolidation) -> Tax &
# Intercompany, with realistic cross-module dependencies and several
# high-risk TBD items (multi-currency, tax jurisdiction mapping, intercompany
# elimination) so the resulting impact analysis has real depth to show off.
# All three field-catalog modules used here (Order Management, Receivables,
# Finance) are covered in data/config_field_catalog.json, so completeness
# scoring stays "verified" rather than falling back to "partial/unverified".
ORDER_TO_CASH_FINANCIALS_SHEETS = {
    "Order Management Setup": [
        ("Business Unit Structure", "US Commercial BU, EMEA BU, APAC BU", "Confirmed", "Order Management"),
        ("Order Types", "Standard Sales Order, Return Order, Drop Ship Order", "Confirmed", "Order Management"),
        ("Shipping Rules", "Ship complete per line, backorder allowed", "Confirmed", "Order Management"),
        ("Customer Hierarchy", "3-tier: Parent Account > Bill-To > Ship-To", "Confirmed", "Order Management"),
        ("Pricing Strategy Assignment", "Segment-based price lists by customer class", "Confirmed", "Order Management"),
        ("Hold Codes and Release Rules", "Credit hold, fraud hold — manual release only", "Confirmed", "Order Management"),
        ("Drop Ship Supplier Mapping", "TBD", "Under Review", "Order Management"),
    ],
    "Receivables Setup": [
        ("Customer Master Data Source", "Synced from CRM, no manual creation in Fusion", "Confirmed", "Receivables"),
        ("Payment Method Defaults", "ACH for US, wire for international", "Confirmed", "Receivables"),
        ("Price List Structure", "Segment-based, one price list per customer class", "Confirmed", "Receivables"),
        ("Revenue Category Mapping", "TBD", "Pending", "Receivables"),
        ("Revenue Recognition Rules", "TBD — depends on Revenue Category Mapping", "Open", "Receivables"),
        ("Dunning Letter Cadence", "3-stage: 15/30/45 days past due", "Confirmed", "Receivables"),
        ("Credit Memo Approval Routing", "Amount-based: Collections Analyst then AR Manager", "Confirmed", "Receivables"),
    ],
    "Financials — GL & Consolidation": [
        ("Chart of Accounts Structure", "Company-Cost Center-Account-Product-Intercompany", "Confirmed", "Finance"),
        ("Primary Ledger", "US Primary Ledger, USD, Corporate Accounting Calendar", "Confirmed", "Finance"),
        ("Secondary Ledger (Statutory)", "One per legal entity — local GAAP reporting", "Confirmed", "Finance"),
        ("Accounting Calendar", "Standard 12-month, Jan-Dec fiscal year", "Confirmed", "Finance"),
        ("Multi-Currency Consolidation Rules", "TBD", "Under Review", "Finance"),
        ("Journal Approval Thresholds", "Auto-post under $10,000, manual approval above", "Confirmed", "Finance"),
        ("Period Close Checklist Owner", "Corporate Controller — sign-off required each period", "Confirmed", "Finance"),
    ],
    "Tax & Intercompany": [
        ("Tax Jurisdiction Mapping", "TBD", "Pending", "Finance"),
        ("Tax Determination Rules", "TBD — depends on Tax Jurisdiction Mapping", "Open", "Finance"),
        ("Intercompany Elimination Rules", "TBD", "Under Review", "Finance"),
        ("Intercompany Transaction Routing", "Auto-generated from Chart of Accounts intercompany segment", "Confirmed", "Finance"),
        ("Withholding Tax by Jurisdiction", "Configured for US and Canada only — EU rollout scheduled for a later phase", "Confirmed", "Finance"),
        ("Statutory Reporting Currency", "Local currency per legal entity, USD for consolidation", "Confirmed", "Finance"),
    ],
}


def _author(sheets: dict, out_path: Path) -> None:
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sheet_name, rows in sheets.items():
        ws = wb.create_sheet(sheet_name)
        ws.append(["Setup Item", "Configuration Value", "Module", "Status", "Notes"])
        for parameter, value, status, module in rows:
            ws.append([parameter, value, module, status, ""])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out_path))


def main() -> None:
    from scripts.seed_release_assurance_cycle import PRESETS

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    core_hr_payroll_path = OUT_DIR / "demo2_core_hr_payroll_workbook.xlsx"
    _author(PRESETS["demo2"]["config_sheets"], core_hr_payroll_path)
    print(f"Wrote {core_hr_payroll_path}")

    procurement_payables_path = OUT_DIR / "demo2_procurement_payables_workbook.xlsx"
    _author(PROCUREMENT_PAYABLES_SHEETS, procurement_payables_path)
    print(f"Wrote {procurement_payables_path}")

    order_to_cash_path = OUT_DIR / "demo2_order_to_cash_financials_workbook.xlsx"
    _author(ORDER_TO_CASH_FINANCIALS_SHEETS, order_to_cash_path)
    print(f"Wrote {order_to_cash_path}")


if __name__ == "__main__":
    main()
