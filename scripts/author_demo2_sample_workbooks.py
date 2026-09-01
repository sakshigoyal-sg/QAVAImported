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


if __name__ == "__main__":
    main()
