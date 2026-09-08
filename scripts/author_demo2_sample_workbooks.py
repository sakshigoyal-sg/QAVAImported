#!/usr/bin/env python3
"""
Demo2 journey — author 3 static, selectable sample config workbooks.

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

Workbook 3 (Order to Cash & Financials — Global Multi-BU, see
ORDER_TO_CASH_FINANCIALS_SHEETS below) is the deliberately "serious" one: a
real multi-business-unit global rollout, not a single row waving at three
regions.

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

# Deliberately the "serious" preloaded workbook (2026-09-08, per client
# feedback that the original 4-sheet/27-item version "will not fly" for a
# real demo — needed at least one genuinely multi-BU setup, not a single row
# waving at three business units). 5 sheets, ~65 rows: a real global rollout
# across 3 operating units / 7 legal entities (US; EMEA = UK+Germany+France;
# APAC = India+Australia+Singapore), each with its own legal entity, ledger,
# order-management, and receivables configuration — not one shared row per
# topic. Several genuine high-risk TBD items survive (tax jurisdiction
# mapping, ledger/legal-entity setup lag, approval routing) so the resulting
# impact analysis has real depth, without being so sparse it fabricates
# complexity.
# All three field-catalog modules used here (Order Management, Receivables,
# Finance) are covered in data/config_field_catalog.json, so completeness
# scoring stays "verified" rather than falling back to "partial/unverified" —
# every mandatory field (Business Unit, Customer, Order Type, Shipping Rules,
# Payment Method, Price List, Revenue Category, Ledger, Legal Entity, Chart
# of Accounts, Calendar, Currency, Accounting Period, Journal Source) appears
# literally in at least one Setup Item name below.
ORDER_TO_CASH_FINANCIALS_SHEETS = {
    "BU & Legal Entity Structure": [
        ("US Commercial BU — Legal Entity", "Acme US Inc. — Delaware C-Corp", "Confirmed", "Finance"),
        ("US Commercial BU — Primary Ledger", "US Primary Ledger, USD, Corporate Accounting Calendar", "Confirmed", "Finance"),
        ("EMEA BU — Legal Entity (UK)", "Acme UK Ltd. — London", "Confirmed", "Finance"),
        ("EMEA BU — Legal Entity (Germany)", "Acme Germany GmbH — Munich", "Confirmed", "Finance"),
        ("EMEA BU — Legal Entity (France)", "Acme France SAS — Paris", "Confirmed", "Finance"),
        ("EMEA BU — Secondary Ledgers", "UK Statutory (GBP), Germany Statutory (EUR), France Statutory (EUR)", "Confirmed", "Finance"),
        ("APAC BU — Legal Entity (India)", "Acme India Private Limited — Bengaluru", "Confirmed", "Finance"),
        ("APAC BU — Legal Entity (Australia)", "Acme Australia Pty Ltd — Sydney", "Confirmed", "Finance"),
        ("APAC BU — Legal Entity (Singapore)", "TBD — entity incorporation in progress, expected Q1", "Under Review", "Finance"),
        ("APAC BU — Secondary Ledgers", "India Statutory (INR), Australia Statutory (AUD) — Singapore pending entity setup", "Under Review", "Finance"),
    ],
    "Order Mgmt Setup — by BU": [
        ("US Commercial BU — Business Unit Definition", "Mapped to Acme US Inc. legal entity, USD functional currency", "Confirmed", "Order Management"),
        ("US Commercial BU — Order Types", "Standard Sales Order, Return Order, Drop Ship Order", "Confirmed", "Order Management"),
        ("US Commercial BU — Shipping Rules", "Ship complete per line, backorder allowed", "Confirmed", "Order Management"),
        ("US Commercial BU — Customer Hierarchy", "3-tier: Parent Account > Bill-To > Ship-To", "Confirmed", "Order Management"),
        ("US Commercial BU — Hold Codes and Release Rules", "Credit hold, fraud hold — manual release only", "Confirmed", "Order Management"),
        ("EMEA BU — Business Unit Definition", "Single Operating Unit spanning UK/Germany/France legal entities", "Confirmed", "Order Management"),
        ("EMEA BU — Order Types", "Standard Sales Order, EU Intercompany Transfer Order", "Confirmed", "Order Management"),
        ("EMEA BU — Shipping Rules", "Partial ship allowed, Incoterms-driven", "Confirmed", "Order Management"),
        ("EMEA BU — Customer Hierarchy", "2-tier: Bill-To > Ship-To — no parent-account rollup in EMEA", "Confirmed", "Order Management"),
        ("EMEA BU — VAT Invoice Sequencing", "TBD — depends on country-specific fiscal requirements", "Under Review", "Order Management"),
        ("APAC BU — Business Unit Definition", "Single Operating Unit spanning India/Australia/Singapore legal entities", "Confirmed", "Order Management"),
        ("APAC BU — Order Types", "Standard Sales Order, Export Order (India SEZ)", "Confirmed", "Order Management"),
        ("APAC BU — Shipping Rules", "Ship complete per order, no backorders", "Confirmed", "Order Management"),
        ("APAC BU — Customer Hierarchy", "3-tier: Parent Account > Bill-To > Ship-To", "Confirmed", "Order Management"),
        ("APAC BU — GST/Export Documentation", "TBD — India GST e-invoicing mandate not yet mapped", "Pending", "Order Management"),
        ("Global — Drop Ship Supplier Mapping", "TBD", "Under Review", "Order Management"),
        ("Global — Pricing Strategy Assignment", "Segment-based price lists by customer class, region-specific price lists per BU", "Confirmed", "Order Management"),
    ],
    "Receivables Setup — by BU": [
        ("US Commercial BU — Business Unit Definition", "AR Business Unit tied to US Commercial Operating Unit", "Confirmed", "Receivables"),
        ("US Commercial BU — Customer Master Data Source", "Synced from CRM, no manual creation in Fusion", "Confirmed", "Receivables"),
        ("US Commercial BU — Payment Method Defaults", "ACH for domestic, wire for strategic accounts", "Confirmed", "Receivables"),
        ("US Commercial BU — Price List Structure", "Segment-based, one price list per customer class", "Confirmed", "Receivables"),
        ("US Commercial BU — Dunning Letter Cadence", "3-stage: 15/30/45 days past due", "Confirmed", "Receivables"),
        ("US Commercial BU — Credit Memo Approval Routing", "Amount-based: Collections Analyst then AR Manager", "Confirmed", "Receivables"),
        ("EMEA BU — Business Unit Definition", "AR Business Unit tied to EMEA Operating Unit, GBP/EUR dual-currency", "Confirmed", "Receivables"),
        ("EMEA BU — Payment Method Defaults", "SEPA Direct Debit (Germany/France), BACS (UK)", "Confirmed", "Receivables"),
        ("EMEA BU — Price List Structure", "Country-specific price lists, VAT-inclusive", "Confirmed", "Receivables"),
        ("EMEA BU — Revenue Category Mapping", "TBD", "Pending", "Receivables"),
        ("EMEA BU — Revenue Recognition Rules", "TBD — depends on Revenue Category Mapping", "Open", "Receivables"),
        ("EMEA BU — Dunning Letter Cadence", "TBD — must reflect country-specific late-payment regulation, especially France", "Under Review", "Receivables"),
        ("APAC BU — Business Unit Definition", "AR Business Unit tied to APAC Operating Unit, multi-currency (INR/AUD/SGD)", "Confirmed", "Receivables"),
        ("APAC BU — Payment Method Defaults", "NEFT/RTGS (India), BPAY (Australia), GIRO (Singapore)", "Confirmed", "Receivables"),
        ("APAC BU — Price List Structure", "Segment-based, one price list per customer class", "Confirmed", "Receivables"),
        ("APAC BU — Revenue Category Mapping", "Standard product/service split, aligned to global chart of accounts", "Confirmed", "Receivables"),
        ("APAC BU — Credit Memo Approval Routing", "TBD", "Pending", "Receivables"),
    ],
    "Financials — GL & Consolidation": [
        ("Chart of Accounts Structure", "Company-Cost Center-Account-Product-Intercompany", "Confirmed", "Finance"),
        ("Primary Ledger", "US Primary Ledger, USD, Corporate Accounting Calendar", "Confirmed", "Finance"),
        ("Secondary Ledgers (Statutory)", "One per legal entity: UK, Germany, France, India, Australia — Singapore pending", "Under Review", "Finance"),
        ("Accounting Calendar", "Standard 12-month, Jan-Dec fiscal year — India entity uses Apr-Mar statutory calendar", "Confirmed", "Finance"),
        ("Accounting Period Structure", "Monthly periods, 13th period reserved for audit adjustments", "Confirmed", "Finance"),
        ("Journal Source Configuration", "Auto-generated sources per subledger: AR, AP, Payroll, Manual", "Confirmed", "Finance"),
        ("Journal Approval Thresholds", "Auto-post under $10,000 USD-equivalent, manual approval above", "Confirmed", "Finance"),
        ("Multi-Currency Consolidation Rules", "TBD", "Under Review", "Finance"),
        ("Currency Translation & Revaluation Rules", "TBD — depends on Multi-Currency Consolidation Rules", "Open", "Finance"),
        ("Consolidation Elimination Entity", "Global Consolidation Ledger — eliminates US/EMEA/APAC intercompany balances", "Confirmed", "Finance"),
        ("Period Close Checklist Owner", "Corporate Controller — sign-off required each period, per-legal-entity sub-checklist", "Confirmed", "Finance"),
    ],
    "Tax & Intercompany by Country": [
        ("Tax Jurisdiction Mapping — US", "Sales & Use Tax, state-by-state nexus", "Confirmed", "Finance"),
        ("Tax Jurisdiction Mapping — UK", "VAT standard rate 20%, Making Tax Digital compliant", "Confirmed", "Finance"),
        ("Tax Jurisdiction Mapping — Germany", "VAT (Umsatzsteuer) 19%, standard", "Confirmed", "Finance"),
        ("Tax Jurisdiction Mapping — France", "TBD — depends on French e-invoicing mandate rollout timeline", "Under Review", "Finance"),
        ("Tax Jurisdiction Mapping — India", "TBD — GST multi-slab, e-invoicing mandatory", "Pending", "Finance"),
        ("Tax Jurisdiction Mapping — Australia", "GST flat 10%", "Confirmed", "Finance"),
        ("Tax Jurisdiction Mapping — Singapore", "GST 9% — pending legal entity incorporation", "Confirmed", "Finance"),
        ("Tax Determination Rules", "TBD — depends on Tax Jurisdiction Mapping across all 7 jurisdictions", "Open", "Finance"),
        ("Withholding Tax by Jurisdiction", "Configured for US and Canada only — EU/APAC rollout scheduled for a later phase", "Confirmed", "Finance"),
        ("Intercompany Elimination Rules", "TBD", "Under Review", "Finance"),
        ("Intercompany Transaction Routing", "Auto-generated from Chart of Accounts intercompany segment, cross-BU US-EMEA-APAC", "Confirmed", "Finance"),
        ("Statutory Reporting Currency", "Local currency per legal entity, USD for global consolidation", "Confirmed", "Finance"),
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
