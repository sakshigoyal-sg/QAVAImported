"""
Config Workbook Reviewer — parses, validates, and generates test cases
from Oracle Fusion configuration workbooks (Excel format).
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import defaultdict
from pathlib import Path

logger = logging.getLogger(__name__)

# ── Mandatory config fields per Oracle module ──────────────────────────────────
# Sourced from data/config_field_catalog.json (see its _meta for provenance —
# these were empirically tuned against real client workbooks processed by
# this project, not extracted from a single verified Oracle document). Was
# previously hardcoded inline here; externalized so it follows the same
# verified-catalog pattern as data/fdd_role_report_catalog.json (see
# docs/KNOWLEDGE_SOURCES.md, ADR-009 in docs/DECISIONS.md).

_CONFIG_FIELD_CATALOG_PATH = Path(__file__).resolve().parent.parent / "data" / "config_field_catalog.json"
_config_field_catalog: dict | None = None


def _load_config_field_catalog() -> dict:
    global _config_field_catalog
    if _config_field_catalog is None:
        try:
            with open(_CONFIG_FIELD_CATALOG_PATH, "r", encoding="utf-8") as f:
                _config_field_catalog = json.load(f).get("modules", {})
        except Exception as e:
            logger.warning("[ConfigReviewer] Could not load config_field_catalog.json: %s", e)
            _config_field_catalog = {}
    return _config_field_catalog


def _mandatory_fields_map() -> dict[str, list[str]]:
    """Legacy flat shape ({module: [fields]}) derived from the catalog, for
    call sites that don't need the catalog's provenance/note metadata."""
    return {mod: entry.get("fields", []) for mod, entry in _load_config_field_catalog().items()}


MANDATORY_FIELDS: dict[str, list[str]] = _mandatory_fields_map()

# ── Signal keywords for detecting a sheet's Oracle module ──────────────────────

MODULE_SIGNALS: dict[str, list[str]] = {
    "Procurement": ["procurement", "purchase", "requisition", "sourcing", "buyer", "purchase order"],
    "Payables":    ["payables", "invoice", "payment", "3-way match", "withholding", "invoice match"],
    "Order Management": ["order", "ship", "fulfillment", "sales order"],
    "Receivables":       ["receivables", "revenue", "price list", "customer invoice", "autoinvoice"],
    "Core HR":  ["hr", "human capital", "employee", "hire", "workforce", "grade", "position", "job family"],
    "Payroll":  ["payroll", "payslip", "earnings", "deduction", "pay run"],
    "Inventory Management": ["inventory", "warehouse", "subinventory", "locator", "picking", "serial"],
    "Manufacturing":        ["manufacturing", "bom", "routing", "work order", "work definition"],
    "Cost Accounting":      ["cost organization", "cost book", "overhead rate", "cost element",
                             "valuation structure", "cost scenario", "absorption",
                             "subledger", "wip", "cost center", "variance", "journal line"],
    "Absence Management":   ["absence plan", "absence type", "accrual", "eligibility profile",
                             "pto", "leave", "carryover", "vacation", "sick", "loa", "time off",
                             "bereavement", "jury duty"],
    "Finance":  ["general ledger", "gl", "journal", "ledger", "fixed asset", "cash management", "budget"],
    "OIC":      ["integration", "oic", "adapter", "rest", "soap", "connection", "orchestration"],
    "Security": ["security", "role", "privilege", "sod", "segregation", "access"],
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

# A module needs at least this many of its OWN items before its mandatory-
# field list is checked at all — see the note in validate_completeness.
_MIN_ITEMS_FOR_MANDATORY_CHECK = 3

# ── Navigation paths per module for step generation ───────────────────────────

_MODULE_NAV = {
    "Procurement":         "Procurement > Setup > Procurement Configuration",
    "Payables":            "Payables > Setup > Payables Configuration",
    "Order Management":    "Order Management > Setup > Order Management Configuration",
    "Receivables":         "Receivables > Setup > Receivables Configuration",
    "Core HR":             "My Workforce > Setup > Workforce Structures",
    "Payroll":             "My Workforce > Setup > Payroll Configuration",
    "Inventory Management": "Inventory > Setup > Organizations",
    "Manufacturing":       "Manufacturing > Setup > Work Definition",
    "Cost Accounting":     "Costing > Setup > Cost Accounting Configuration",
    "Absence Management":  "My Client Groups > Absence Management > Setup",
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
        except ImportError as _err:
            raise ImportError("openpyxl not installed. Run: pip install openpyxl") from _err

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
                non_empty = sum(1 for c in cells if c)
                if non_empty == 0:
                    continue

                # Config workbooks routinely pack several differently-shaped
                # sub-tables into one sheet, each announced by a lone-cell
                # banner row ("2. Cost Organization Relationships...",
                # "MODULE 1: COST ACCOUNTING — ..."). Without resetting here,
                # everything after the FIRST header gets force-fit into that
                # header's column roles for the rest of the sheet — a later
                # sub-table's "Fiscal Period"/"Reviewed By" columns end up
                # mislabelled as the first table's "parameter"/"value".
                if header_row is not None and non_empty == 1:
                    header_row = None
                    continue

                # Detect header: first (or next, after a reset) row with ≥2 non-empty cells
                if header_row is None:
                    if non_empty >= 2:
                        header_row = [c.lower() for c in cells]
                    continue

                data_rows += 1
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

        # Detect module per sheet (not once for the whole workbook) — a
        # combined workbook can genuinely span multiple pillars, and each
        # item is tagged with its OWN sheet's module so downstream validation,
        # impact mapping, and test-case navigation stay correct per sheet.
        items_by_sheet: dict[str, list[dict]] = defaultdict(list)
        for item in config_items:
            items_by_sheet[item["sheet"]].append(item)
        sheet_modules: dict[str, str] = {
            sn: self._detect_sheet_module(sn, items_by_sheet.get(sn, [])) for sn in sheets
        }
        # Perf/accuracy finding (2026-07-13): a sheet-wide keyword vote still
        # forces every item on a topically-mixed sheet into ONE module —
        # exactly what "Design Decisions" / "Fit-Gap Analysis" sheets are in
        # real config workbooks (a cross-functional list, not a single-pillar
        # one). Many of those sheets already carry their own per-row
        # "Module"/"Process" column (col_map's module_hint, above) — an
        # authoritative, human-entered signal this code was parsing but never
        # actually using. Preferring it per item (falling back to the sheet
        # vote only when the hint is blank or unrecognized) stops unrelated
        # items from being checked against a module's mandatory-field list
        # they were never meant to satisfy — confirmed live: a 4-sheet sample
        # workbook with 39 items and only 3 genuine TBDs still scored 64/100
        # WARNING because two sheets' Security/Order-Management items got
        # judged against Inventory Management-flavored sheet votes (and vice
        # versa) instead of their own declared module.
        for item in config_items:
            item["module"] = (
                self._resolve_module_hint(item.get("module_hint", ""))
                or sheet_modules.get(item["sheet"], "General")
            )

        distinct_modules = sorted({i["module"] for i in config_items} - {"General"}) or ["General"]
        module_detected = (
            distinct_modules[0] if len(distinct_modules) == 1
            else "Mixed: " + ", ".join(distinct_modules)
        )

        result = {
            "success": True,
            "filename": p.name,
            "path": str(p),
            "sheets": sheet_summaries,
            "sheet_names": sheets,
            "config_items": config_items,
            "config_items_count": len(config_items),
            "module_detected": module_detected,
            "sheet_modules": sheet_modules,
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

    def _resolve_module_hint(self, hint: str) -> str | None:
        """Resolve a per-row 'Module'/'Process' column value (e.g. "Order
        Management", "Inventory Management / OIC", "security") to one of the
        known catalog module names, or None if the hint is blank or doesn't
        recognizably match one. Whole-segment matches (splitting on '/' or
        ',' for a compound hint like "Procurement / Inventory Management")
        are preferred over loose substring containment, so a compound hint
        resolves to its first named module rather than whichever known name
        happens to be a substring of the raw text."""
        if not hint or not hint.strip():
            return None
        known = MODULE_SIGNALS.keys()
        for segment in re.split(r"[/,]", hint):
            segment = segment.strip().lower()
            for mod in known:
                if mod.lower() == segment:
                    return mod
        hint_lower = hint.lower()
        for mod in known:
            if mod.lower() in hint_lower:
                return mod
        return None

    def _detect_sheet_module(self, sheet_name: str, sheet_items: list[dict]) -> str:
        """Score ONE sheet's own name + its own items against MODULE_SIGNALS.

        Config workbooks routinely combine multiple pillars in a single file
        (a Cost Accounting sheet next to an Absence Management sheet) — scoring
        the whole workbook as one bucket forces every sheet into a single,
        often-wrong module label, which then poisons mandatory-field checks,
        test-case navigation paths, and impact-area mapping for every sheet
        that isn't the "winning" module. Scoring per sheet fixes that at the
        source."""
        # The sheet name is a deliberate, human-chosen label — far more
        # reliable than one or two incidental keyword hits buried in a
        # handful of short data values, so it's weighted heavily (5x) rather
        # than counted once alongside them. Without this, a sheet like
        # "CA-Cost Elements" could lose the vote to "Manufacturing" on the
        # strength of a single stray value like "Total Manufacturing Cost".
        text = " ".join(
            [sheet_name] * 5 + [i.get("parameter", "") + " " + i.get("value", "") for i in sheet_items]
        ).lower()
        scores = {m: sum(text.count(s) for s in sigs) for m, sigs in MODULE_SIGNALS.items()}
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

        tbd_items = [i for i in items if i.get("is_tbd")]
        high_risk_tbd = [i for i in tbd_items if i.get("is_high_risk")]

        # Mandatory-field check runs PER MODULE present in the workbook, using
        # only that module's own items as the configured set. A combined
        # workbook must not have every sheet checked against one module's
        # field list — that's what flagged "Item Category, Costing Method"
        # (Manufacturing fields) as missing from Absence Management sheets
        # that were never supposed to have them in the first place.
        items_by_module: dict[str, list[dict]] = defaultdict(list)
        for i in items:
            items_by_module[i.get("module", module)].append(i)

        # Phase 2 of the knowledge-layer plan (.claude/plans/crystalline-drifting-sloth.md):
        # a module absent from MANDATORY_FIELDS reads as "nothing missing" —
        # that's silent, not honest. Track which modules actually had a
        # catalog entry to check against vs. which were skipped entirely, so
        # a caller (UI) can distinguish "verified clean" from "never checked."
        catalog = _mandatory_fields_map()
        missing: list[str] = []
        checked_modules: list[str] = []
        unchecked_modules: list[str] = []
        for mod, mod_items in items_by_module.items():
            mandatory = catalog.get(mod, [])
            if not mandatory:
                unchecked_modules.append(mod)
                continue
            # Perf/accuracy finding (2026-07-13): now that module attribution
            # is per-item (see parse_workbook's _resolve_module_hint), a
            # module that's only ever cross-referenced in passing — e.g. one
            # "Chart of Accounts Segment for 3PL Billing" row tagged Finance
            # inside an Inventory Management workbook — got checked against
            # that module's ENTIRE mandatory-field list and inflated
            # "missing" by 5-7 fields for a module this workbook was never
            # meant to configure. A module only earns a completeness check
            # once it has enough of its own items to plausibly BE one of
            # this workbook's real subjects, not just referenced by one.
            if len(mod_items) < _MIN_ITEMS_FOR_MANDATORY_CHECK:
                unchecked_modules.append(mod)
                continue
            checked_modules.append(mod)
            configured = {i["parameter"].lower() for i in mod_items if i.get("parameter")}
            mod_missing = [f for f in mandatory if not any(f.lower() in c for c in configured)]
            if len(items_by_module) > 1:
                missing.extend(f"{f} ({mod})" for f in mod_missing)
            else:
                missing.extend(mod_missing)

        # Score: blend of configured ratio (60%) and issue penalties (40%).
        # Flat per-issue deductions ignored workbook size — an 18-item workbook
        # that was 72% configured scored 15/100, same as a 500-item one with
        # identical gaps. Ratio-based scoring keeps the number meaningful.
        configured_ratio = ((len(items) - len(tbd_items)) / len(items) * 100) if items else 0
        penalties = min(
            len(missing) * 8
            + len(high_risk_tbd) * 6
            + max(len(tbd_items) - len(high_risk_tbd), 0) * 2,
            100,
        )
        score = max(0, round(0.6 * configured_ratio + 0.4 * (100 - penalties)))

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
        if unchecked_modules:
            issues.append(
                f"No mandatory-field catalog entry for: {', '.join(unchecked_modules)} — "
                f"completeness NOT verified for these sheets, not confirmed clean"
            )

        return {
            "module": module,
            "completeness_score": score,
            "total_items": len(items),
            "configured_items": len(items) - len(tbd_items),
            "tbd_count": len(tbd_items),
            "high_risk_tbd_count": len(high_risk_tbd),
            "missing_mandatory_fields": missing,
            "tbd_items": [{"parameter": i["parameter"], "sheet": i["sheet"]} for i in tbd_items],  # uncapped — a completeness report must show every open item, not just the first 20
            "high_risk_tbd_items": [{"parameter": i["parameter"], "sheet": i["sheet"]} for i in high_risk_tbd],
            "issues": issues,
            "field_catalog_matched_modules": checked_modules,
            "field_catalog_unmatched_modules": unchecked_modules,
            "field_check_coverage": "verified" if not unchecked_modules else "partial" if checked_modules else "unverified",
            "status": "PASS" if score >= 80 else "WARNING" if score >= 60 else "FAIL",
        }

    # ── 3. Analyze Release Impact ──────────────────────────────────────────────

    def analyze_release_impact(self, workbook_data: dict, release_notes: str = "", oracle_release: str = "") -> dict:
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
        # Each entry: keyword → {areas: [...], test_focus: str, severity: HIGH|MEDIUM,
        # modules: [...] (optional)}. "modules" scopes the entry to the pillars it
        # actually describes — an "approval" item on a Cost Accounting or Absence
        # Management sheet must NOT map to "Purchase Order Approval"/"Requisition
        # Approval" just because the P2P entry happened to match the keyword first.
        # Entries with no "modules" key are genuinely cross-pillar (BU, legal
        # entity, generic workflow/notification/security concepts).
        _MAP = {
            # Approvals / Workflow
            "approval":       {"areas": ["Purchase Order Approval", "Invoice Approval Workflow",
                                          "Requisition Approval", "AP/AR Approval Routing"],
                               "test_focus": "Test all approval paths, rejection, and escalation routes",
                               "severity": "HIGH", "modules": ["Procurement", "Payables", "Order Management", "Receivables"]},
            "workflow":       {"areas": ["Approval Workflows", "Notification Rules", "Escalation Paths"],
                               "test_focus": "Walk every workflow branch including timeout/escalation",
                               "severity": "HIGH"},
            "notification":   {"areas": ["Email/Bell Notifications", "Alert Rules"],
                               "test_focus": "Verify notifications trigger and reach correct recipients",
                               "severity": "MEDIUM"},

            # P2P
            "matching":       {"areas": ["2-Way / 3-Way Match", "Invoice Matching", "PO Receipt Matching"],
                               "test_focus": "Validate matching tolerances and exception handling at boundary values",
                               "severity": "HIGH", "modules": ["Procurement", "Payables"]},
            "payment terms":  {"areas": ["Supplier Payment Run", "AP Aging", "Discount Capture"],
                               "test_focus": "Confirm due dates and early-pay discount windows calculate correctly",
                               "severity": "HIGH", "modules": ["Payables"]},
            "payment":        {"areas": ["Supplier Payments", "AP Payment Processing", "Bank Reconciliation"],
                               "test_focus": "End-to-end payment cycle including bank file generation",
                               "severity": "HIGH", "modules": ["Payables"]},
            "procurement bu": {"areas": ["Requisition-to-PO Flow", "Procurement BU Assignment"],
                               "test_focus": "Verify BU-level procurement controls and cross-BU requisitions",
                               "severity": "MEDIUM", "modules": ["Procurement"]},
            "supplier":       {"areas": ["Supplier Registration", "Supplier Portal", "AP Transactions"],
                               "test_focus": "Full supplier lifecycle from registration to invoice payment",
                               "severity": "MEDIUM", "modules": ["Procurement", "Payables"]},
            "requisition":    {"areas": ["Self-Service Procurement", "Requisition Approval", "PR-to-PO Conversion"],
                               "test_focus": "Requisition entry, approval, and auto-creation of PO",
                               "severity": "MEDIUM", "modules": ["Procurement"]},
            "tolerance":      {"areas": ["Invoice Matching Tolerances", "Budget Tolerances", "Variance Controls"],
                               "test_focus": "Test boundary values at, above, and below tolerance limits",
                               "severity": "HIGH", "modules": ["Procurement", "Payables", "Finance"]},

            # O2C
            "order type":     {"areas": ["Sales Order Entry", "Order Management", "Revenue Recognition"],
                               "test_focus": "Validate order type rules, pricing, and billing behaviour",
                               "severity": "HIGH", "modules": ["Order Management"]},
            "price list":     {"areas": ["Order Pricing", "Customer Invoicing", "Revenue"],
                               "test_focus": "Verify pricing rules, discounts, and price-list precedence",
                               "severity": "MEDIUM", "modules": ["Order Management", "Receivables"]},
            "shipping":       {"areas": ["Order Fulfillment", "Pick-Pack-Ship", "Logistics Integration"],
                               "test_focus": "End-to-end fulfillment including carrier and shipment confirmation",
                               "severity": "MEDIUM", "modules": ["Order Management", "Inventory Management"]},
            "customer":       {"areas": ["Customer Account", "Credit Management", "AR Transactions"],
                               "test_focus": "Validate credit limit enforcement and customer profile rules",
                               "severity": "MEDIUM", "modules": ["Order Management", "Receivables"]},
            "revenue":        {"areas": ["Revenue Recognition", "Billing Rules", "AR Accounting"],
                               "test_focus": "Verify revenue schedule, billing, and GL posting",
                               "severity": "HIGH", "modules": ["Receivables", "Finance"]},

            # HCM
            "payroll":        {"areas": ["Payroll Processing", "Tax Calculation", "Payslip Generation", "GL Transfer"],
                               "test_focus": "Full payroll cycle including costing and GL posting",
                               "severity": "HIGH", "modules": ["Payroll"]},
            "grade":          {"areas": ["Salary Administration", "Compensation Bands", "Step Progression"],
                               "test_focus": "Verify grade/step salary calculations and progression rules",
                               "severity": "MEDIUM", "modules": ["Core HR", "Payroll"]},
            "department":     {"areas": ["Org Hierarchy", "Workforce Reporting", "Cost Centre Allocation"],
                               "test_focus": "Validate org structure, cost centre assignment, and reporting rollup",
                               "severity": "MEDIUM", "modules": ["Core HR"]},
            "position":       {"areas": ["Position Management", "Headcount Budgeting", "Hiring Controls"],
                               "test_focus": "Verify position-based hiring controls and headcount limits",
                               "severity": "MEDIUM", "modules": ["Core HR"]},
            "benefits":       {"areas": ["Benefits Enrolment", "Eligibility Rules", "Payroll Deductions"],
                               "test_focus": "Test eligibility, enrolment, and payroll deduction accuracy",
                               "severity": "MEDIUM", "modules": ["Core HR", "Payroll", "Absence Management"]},

            # Finance
            "ledger":         {"areas": ["Journal Entry", "GL Reporting", "Period Close", "Consolidation"],
                               "test_focus": "Full accounting cycle, manual journals, and period-end close",
                               "severity": "HIGH", "modules": ["Finance"]},
            "chart of accounts": {"areas": ["Account Coding", "Segment Validation", "Budget", "Financial Reports"],
                               "test_focus": "Verify COA segment combinations, cross-validation rules, and report mapping",
                               "severity": "HIGH", "modules": ["Finance"]},
            "calendar":       {"areas": ["Accounting Periods", "Period Close", "Year-End Processing"],
                               "test_focus": "Period-open/close transitions and date-based transaction processing",
                               "severity": "HIGH", "modules": ["Finance", "Cost Accounting"]},
            "tax":            {"areas": ["Tax Calculation", "Tax Reporting", "AP/AR Tax Lines"],
                               "test_focus": "Tax applicability rules, rates, and statutory reporting",
                               "severity": "HIGH", "modules": ["Finance", "Payables", "Receivables"]},
            "journal":        {"areas": ["Manual Journals", "AutoPost Rules", "Subledger Accounting"],
                               "test_focus": "Verify journal sources, categories, and SLA rule derivation",
                               "severity": "MEDIUM", "modules": ["Finance", "Cost Accounting"]},
            "currency":       {"areas": ["Foreign Currency Revaluation", "Translation", "Multi-Currency AR/AP"],
                               "test_focus": "Multi-currency transactions, revaluation, and gain/loss posting",
                               "severity": "HIGH", "modules": ["Finance"]},
            "budget":         {"areas": ["Budget Entry", "Budget Control", "Funds Availability"],
                               "test_focus": "Budget check on PO/journals and funds reservation flow",
                               "severity": "MEDIUM", "modules": ["Finance", "Procurement"]},

            # Cost Accounting (own bucket — do not fall through to Finance/Manufacturing wording)
            "overhead rate":  {"areas": ["Overhead Absorption", "Cost Rollup", "Variance Accounts"],
                               "test_focus": "Verify overhead absorption calculates correctly and posts to the configured variance accounts",
                               "severity": "HIGH", "modules": ["Cost Accounting"]},
            "cost organization": {"areas": ["Inter-Org Cost Transfers", "Cost Book Valuation"],
                               "test_focus": "Verify inter-org transfer pricing and cost book valuation after config changes",
                               "severity": "HIGH", "modules": ["Cost Accounting"]},
            "valuation structure": {"areas": ["Cost Scenario Management", "Standard Cost Publication"],
                               "test_focus": "Verify cost scenario draft-to-published transition and resulting valuation",
                               "severity": "HIGH", "modules": ["Cost Accounting"]},

            # Absence Management (own bucket)
            "absence":        {"areas": ["Absence Request Entry", "Balance Calculation", "Manager Approval"],
                               "test_focus": "Submit and approve an absence request and verify balance deduction",
                               "severity": "MEDIUM", "modules": ["Absence Management"]},
            "accrual":        {"areas": ["Accrual Rate Calculation", "Carryover Processing"],
                               "test_focus": "Verify accrual rates apply correctly per eligibility band and carryover at period end",
                               "severity": "HIGH", "modules": ["Absence Management"]},
            "eligibility":    {"areas": ["Eligibility Profile Assignment"],
                               "test_focus": "Verify only eligible workers can enrol/request per profile criteria",
                               "severity": "MEDIUM", "modules": ["Absence Management", "Core HR"]},

            # OIC / Integration
            "connection":     {"areas": ["Integration Testing", "API Connectivity", "Adapter Testing"],
                               "test_focus": "Verify connection health, authentication, and error on bad credentials",
                               "severity": "HIGH", "modules": ["OIC"]},
            "endpoint":       {"areas": ["Inbound/Outbound Services", "Data Sync", "API Availability"],
                               "test_focus": "End-to-end integration flows with deliberate error simulation",
                               "severity": "HIGH", "modules": ["OIC"]},
            "timeout":        {"areas": ["Integration Reliability", "Error Handling", "Retry Logic"],
                               "test_focus": "Simulate timeout conditions and verify retry/error notification",
                               "severity": "MEDIUM", "modules": ["OIC"]},
            "integration":    {"areas": ["Integration Monitoring", "Data Sync", "Error Reprocessing"],
                               "test_focus": "Monitor integrations for failures and test reprocessing",
                               "severity": "HIGH", "modules": ["OIC"]},
            "authentication": {"areas": ["OAuth / Basic Auth", "Connection Security", "Token Refresh"],
                               "test_focus": "Verify auth methods and token expiry/refresh scenarios",
                               "severity": "HIGH", "modules": ["OIC", "Security"]},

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
            item_module = item.get("module", module)

            # Check if release notes mention this item
            rn_hit = bool(rn_words and any(w in param_lower for w in rn_words))

            # Find matching map entries — but only ones scoped to this item's
            # own module (or unscoped/universal entries). Without this, an
            # "approval" item on a Cost Accounting or Absence Management sheet
            # would map to "Purchase Order Approval"/"Requisition Approval"
            # just because that entry happened to own the "approval" keyword.
            matched_map = [
                (kw, entry) for kw, entry in _MAP.items()
                if (kw in param_lower or any(kw in w for w in param_lower.split()))
                and (not entry.get("modules") or item_module in entry["modules"])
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
            "Finance":             "Verify period-end close config is unchanged — GL and AP periods must remain open/closed as planned",
            "Procurement":         "Run a complete requisition-to-PO cycle (PR → PO → Approval → Dispatch) after any config change",
            "Payables":            "Run a complete invoice-to-pay cycle (Invoice → 3-Way Match → Approval → Payment) after any config change",
            "Order Management":    "Run an end-to-end order cycle (Order → Pick → Ship → Delivery) after config changes",
            "Receivables":         "Run AutoInvoice and cash application end-to-end after config changes",
            "Core HR":             "Run a new-hire and worker-transfer cycle after any workforce structure config change",
            "Payroll":             "Run a payroll parallel test after any Payroll config change to verify no payslip variance",
            "Inventory Management": "Run a receipt-to-pick cycle and verify subinventory/locator accuracy after config changes",
            "Manufacturing":       "Run a work order from creation to completion, verifying BOM/routing after config changes",
            "Cost Accounting":     "Run a cost rollup and overhead absorption cycle, then verify GL postings match the published cost scenario",
            "Absence Management":  "Submit, approve, and process an absence request end-to-end and verify balance/accrual updates correctly",
            "OIC":      "Trigger each integration and verify data lands correctly in target system",
            "Security": "Run user access certification — verify all roles grant correct and minimum required access",
        }
        # A combined workbook can span several modules — emit one
        # recommendation per distinct module actually present, not just the
        # single workbook-level label (which may itself be a "Mixed: ..." tag).
        distinct_item_modules = sorted({i.get("module", module) for i in items} - {"General"}) or [module]
        for m in distinct_item_modules:
            if m in _module_checks:
                recommendations.append(_module_checks[m])

        recommendations.append(
            "Capture baseline screenshots of key configured values before go-live for regression comparison"
        )

        risk_level = "HIGH" if high_count >= 3 else "MEDIUM" if impacted_areas else "LOW"

        # ── Cross-feature signal (Phase 4b of the knowledge-layer plan) ───────
        # If Release Impact Analyzer already flagged this module as High/Critical
        # severity for a release, surface it here — the two features previously
        # had no way to reference each other's findings since neither resolved
        # module names against a shared vocabulary until Phases 1-3 of this plan.
        cross_feature_signals: list = []
        cross_feature_banner = ""
        try:
            from core.cross_feature_signals import get_pending_high_severity_changes, format_banner
            cross_feature_signals = get_pending_high_severity_changes(module, release=oracle_release)
            cross_feature_banner = format_banner(cross_feature_signals)
        except Exception as e:
            logger.debug("[ConfigReviewer] Cross-feature signal lookup unavailable: %s", e)

        return {
            "module":                 module,
            "overall_risk_level":     risk_level,
            "impacted_items_count":   total_items,
            "high_risk_count":        high_count,
            "impacted_areas":         impacted_areas,
            "impacted_items":         impacted_items,  # uncapped — see note on tbd_items above
            "tbd_risks":              tbd_risks,
            "release_touched":        release_touched,
            "release_notes_provided": bool(release_notes.strip()),
            "recommendations":        recommendations,
            "cross_feature_signals":  cross_feature_signals,
            "cross_feature_banner":   cross_feature_banner,
        }

    # ── 4. Generate Config Test Cases ─────────────────────────────────────────

    def generate_config_test_cases(self, workbook_data: dict) -> list[dict]:
        """
        Generate test cases targeting config items.
        One happy-path TC per sheet, plus individual TCs for high-risk / TBD items.
        Returns list of test case dicts compatible with the portal Excel format.
        """
        items = workbook_data.get("config_items", [])
        workbook_module = workbook_data.get("module_detected", "General")
        filename = workbook_data.get("filename", "Config Workbook")

        by_sheet: dict[str, list] = defaultdict(list)
        for item in items:
            if item.get("parameter"):
                by_sheet[item["sheet"]].append(item)

        test_cases: list[dict] = []
        tc_counter = 1

        for sheet_name, sheet_items in by_sheet.items():
            # Each sheet carries its own detected module (see
            # _detect_sheet_module) — using it here instead of the single
            # workbook-wide module is what keeps navigation paths correct
            # when a workbook combines multiple pillars (Cost Accounting
            # test cases no longer get sent to "Manufacturing > Setup").
            sheet_module = sheet_items[0].get("module", workbook_module) if sheet_items else workbook_module
            high_risk = [i for i in sheet_items if i.get("is_high_risk")]
            tbd = [i for i in sheet_items if i.get("is_tbd")]
            configured = [i for i in sheet_items if not i.get("is_tbd")]
            # A high-risk item still marked TBD has no real value to test
            # enforcement of — "verify current value matches workbook
            # decision: 'TBD'" isn't an executable test. Those items are
            # already covered by the "Pending Config Validation" TBD case
            # below; only configured high-risk items get an enforcement test.
            high_risk_configured = [i for i in high_risk if not i.get("is_tbd")]

            # Sheet names often already end in "Configuration"/"Setup" — strip the
            # suffix so TC names don't read "AP Configuration Configuration".
            base_name = re.sub(r"\s*(configuration|config|setup)\s*$", "", sheet_name,
                               flags=re.IGNORECASE).strip() or sheet_name

            # Happy path: verify all configured values are active
            if configured:
                test_cases.append(self._build_tc(
                    tc_id=f"CFG-{tc_counter:03d}",
                    name=f"Verify {base_name} Configuration — Happy Path",
                    test_type="Positive",
                    module=sheet_module, sheet=sheet_name,
                    items=configured,
                    objective=f"Validate that all {sheet_name} configured values are saved and active in Oracle Fusion",
                    steps=self._steps_verify_config(configured, sheet_module, sheet_name),
                    expected=f"All {sheet_name} configuration values are correctly reflected in Oracle Fusion",
                    source_file=filename,
                ))
                tc_counter += 1

            # High-risk: individual enforcement validation (configured items only)
            for item in high_risk_configured[:3]:
                test_cases.append(self._build_tc(
                    tc_id=f"CFG-{tc_counter:03d}",
                    name=f"Validate High-Risk Config: {item['parameter']}",
                    test_type="Negative",
                    module=sheet_module, sheet=sheet_name,
                    items=[item],
                    objective=f"Verify '{item['parameter']}' is correctly enforced in business transactions",
                    steps=self._steps_high_risk_config(item, sheet_module),
                    expected=(
                        f"System correctly enforces '{item['parameter']}' = "
                        f"'{item.get('value','[TBD]')}' across all relevant transactions"
                    ),
                    source_file=filename,
                ))
                tc_counter += 1

            # TBD: placeholder test to confirm once decisions finalised
            # (covers both regular and high-risk TBD items for this sheet).
            # Every TBD item gets its own named confirm-and-update step pair —
            # truncating to the first 3 in a comma-joined string buried a real
            # open decision on client sign-off, exactly the kind of gap this
            # test case exists to catch.
            if tbd:
                nav = _MODULE_NAV.get(sheet_module, "Navigator > Setup and Maintenance")
                tbd_steps = [
                    {"step_no": 1, "action": "Login to Oracle Fusion as Implementation Consultant", "expected": "Logged in successfully"},
                    {"step_no": 2, "action": f"Navigate to {nav} > {sheet_name}", "expected": "Setup page displayed"},
                ]
                for i, item in enumerate(tbd, len(tbd_steps) + 1):
                    tbd_steps.append({
                        "step_no": i,
                        "action": f"Confirm decision and configure '{item['parameter']}' with the agreed value",
                        "expected": f"'{item['parameter']}' updated from TBD to a confirmed, saved value",
                    })
                tbd_steps.append({
                    "step_no": len(tbd_steps) + 1,
                    "action": "Run a business transaction to verify the config is applied",
                    "expected": "Transaction processes per configured setting",
                })
                test_cases.append(self._build_tc(
                    tc_id=f"CFG-{tc_counter:03d}",
                    name=f"Pending Config Validation — {sheet_name} TBD Items",
                    test_type="Boundary",
                    module=sheet_module, sheet=sheet_name,
                    items=tbd,
                    objective=f"Validate {len(tbd)} TBD configuration item(s) once decisions are finalised",
                    steps=tbd_steps,
                    expected=f"All {len(tbd)} TBD item(s) confirmed and validated in Oracle Fusion",
                    source_file=filename,
                ))
                tc_counter += 1

        logger.info("[ConfigReviewer] Generated %d config test cases (workbook module=%s)",
                    len(test_cases), workbook_module)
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
        """One explicit, individually-named verification step per configured
        item — no cap. A test case whose objective says "validate that ALL
        configured values are active" but whose steps only name the first 4
        and wave the rest through with a generic "run a transaction" catch-all
        is a coverage gap dressed up as a passing test: nothing forces a
        tester to actually check items 5+. Oracle config verification is
        naturally repetitive; a longer explicit step list is the honest
        version of "all", not excessive."""
        nav = _MODULE_NAV.get(module, "Navigator > Setup and Maintenance")
        steps: list[dict] = [
            {"step_no": 1, "action": "Login to Oracle Fusion as System Administrator", "expected": "Logged in successfully"},
            {"step_no": 2, "action": f"Navigate to {nav}", "expected": f"{sheet} configuration page displayed"},
        ]
        for i, item in enumerate(items, 3):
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

        lines += ["---", "_InfoBeans QAVA — Config Workbook Reviewer_"]
        return "\n".join(lines)
