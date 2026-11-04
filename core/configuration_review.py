"""Configuration Review: deterministic comparison of business units against a
reference business unit.

The principle is *different does not mean wrong*. A plain value diff would
flag Germany VAT against US sales tax as a defect. Instead every
(configuration item, business unit) pair is classified through an explicit
precedence of explanations, and each finding carries the rule that produced it:

    missing / unknown evidence
      -> approved exception              (EXPECTED_DIFFERENCE, "Approved Exception")
      -> country rule                    (EXPECTED_DIFFERENCE / CONFIGURED_CORRECTLY /
                                          a violation, "Country Rule")
      -> equals the reference value      (MATCH)
      -> global business rule            (POTENTIAL_ISSUE for a control,
                                          REVIEW_RECOMMENDED for a standard)
      -> nothing explains the difference (REVIEW_RECOMMENDED, "Reference Configuration")

No LLM, no ML, no I/O beyond reading the project's dataset file. Everything the
dashboard shows (counts, comparison table, findings, action centre, export) is
derived from the one ``analyze()`` result, so there is a single source of truth.

Datasets are project-scoped files: ``data/configuration_review/project_{id}.json``.
A project with no file has no Configuration Review.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "configuration_review"

MATCH = "MATCH"
EXPECTED_DIFFERENCE = "EXPECTED_DIFFERENCE"
CONFIGURED_CORRECTLY = "CONFIGURED_CORRECTLY"
REVIEW_RECOMMENDED = "REVIEW_RECOMMENDED"
POTENTIAL_ISSUE = "POTENTIAL_ISSUE"
MISSING = "MISSING"
UNKNOWN = "UNKNOWN"

STATUSES = (MATCH, EXPECTED_DIFFERENCE, CONFIGURED_CORRECTLY, REVIEW_RECOMMENDED,
            POTENTIAL_ISSUE, MISSING, UNKNOWN)
ALIGNED_STATUSES = (MATCH, CONFIGURED_CORRECTLY)
# Most urgent first: drives result ordering and a business unit's overall status.
_SEVERITY_ORDER = {POTENTIAL_ISSUE: 0, MISSING: 1, REVIEW_RECOMMENDED: 2, UNKNOWN: 3,
                   EXPECTED_DIFFERENCE: 4, CONFIGURED_CORRECTLY: 5, MATCH: 6}

SOURCE_REFERENCE = "Reference Configuration"
SOURCE_COUNTRY = "Country Rule"
SOURCE_BUSINESS = "Business Rule"
SOURCE_EXCEPTION = "Approved Exception"

_ACTION_DEFAULTS = {
    POTENTIAL_ISSUE: "Review this configuration and confirm whether the deviation is intentional.",
    REVIEW_RECOMMENDED: "Confirm whether this difference is an approved business exception.",
    MISSING: "Review the setup for this business unit and add the missing configuration.",
    UNKNOWN: "Provide the current value so this item can be reviewed.",
}


class ReviewError(ValueError):
    """Bad request or dataset. Messages are safe to show to the user."""


# ── dataset ──────────────────────────────────────────────────────────────────

def dataset_path(project_id: int) -> Path:
    # int() keeps the filename a plain number; nothing user-controlled reaches the path.
    return DATA_DIR / f"project_{int(project_id)}.json"


def has_dataset(project_id: int) -> bool:
    return dataset_path(project_id).is_file()


_ALIAS_PATH = DATA_DIR / "_project_aliases.json"


def _load_aliases() -> Dict[str, int]:
    if not _ALIAS_PATH.is_file():
        return {}
    try:
        return json.loads(_ALIAS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def resolve_dataset_id(project_id: int, project_name: str = "") -> Optional[int]:
    """The numeric id whose project_{id}.json actually holds this project's
    Configuration Review dataset. Tries the project's own id first (the
    normal, portable case) and only consults _project_aliases.json (a
    name -> dataset-id map) when that direct file is missing — needed
    because autoincrement project ids are assigned per environment, not
    carried over with the data export: the same demo project can be id 685
    in one environment and id 2 in another, while the dataset file committed
    to git is only ever named after one of them.
    """
    if has_dataset(project_id):
        return project_id
    if not project_name:
        return None
    alias_id = _load_aliases().get(project_name)
    if alias_id is not None and has_dataset(alias_id):
        return int(alias_id)
    return None


def load_project_dataset(project_id: int) -> Optional[dict]:
    path = dataset_path(project_id)
    if not path.is_file():
        return None
    try:
        dataset = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReviewError(f"Configuration dataset could not be read: {exc}") from exc
    validate_dataset(dataset)
    return dataset


def validate_dataset(dataset: Any) -> None:
    if not isinstance(dataset, dict):
        raise ReviewError("Configuration dataset is malformed.")
    bus = dataset.get("business_units")
    if not isinstance(bus, list) or not bus:
        raise ReviewError("Configuration dataset has no business units.")
    codes = [b.get("code") for b in bus]
    if any(not c for c in codes) or len(set(codes)) != len(codes):
        raise ReviewError("Business unit codes must be present and unique.")
    if dataset.get("reference_bu") not in codes:
        raise ReviewError("The dataset's default reference business unit is not in its business unit list.")
    items = dataset.get("items")
    if not isinstance(items, list) or not items:
        raise ReviewError("Configuration dataset has no configuration items.")
    seen = set()
    for item in items:
        for field in ("id", "category", "name", "reference_value"):
            if not item.get(field):
                raise ReviewError(f"A configuration item is missing '{field}'.")
        if item["id"] in seen:
            raise ReviewError(f"Duplicate configuration item id '{item['id']}'.")
        seen.add(item["id"])


def dataset_overview(dataset: dict) -> dict:
    """What the selection screen needs: business units and the review's scope."""
    items = dataset["items"]
    categories: Dict[str, int] = {}
    for item in items:
        categories[item["category"]] = categories.get(item["category"], 0) + 1
    return {
        "reference_bu": dataset["reference_bu"],
        "business_units": [_bu_public(b) for b in dataset["business_units"]],
        "item_count": len(items),
        "categories": [{"name": k, "count": v} for k, v in categories.items()],
        "country_profiles": dataset.get("country_profiles", {}),
    }


def _bu_public(bu: dict) -> dict:
    return {k: bu.get(k) for k in ("code", "name", "country", "country_name", "currency")}


# ── classification ───────────────────────────────────────────────────────────

def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().lower()


def _blank(value: Any) -> bool:
    return value is None or str(value).strip() == ""


def _display(value: Any) -> str:
    return "Not configured" if _blank(value) else str(value)


def _finding(item: dict, bu: dict, current: Any, expected: Any, status: str,
             reason: str, source: str, rule_id: str, rule_text: str) -> dict:
    action = item.get("recommended_action") or _ACTION_DEFAULTS.get(status, "")
    if status in (MATCH, EXPECTED_DIFFERENCE, CONFIGURED_CORRECTLY):
        action = ""
    return {
        "id": f"{item['id']}:{bu['code']}",
        "item_id": item["id"],
        "category": item["category"],
        "name": item["name"],
        "bu": bu["code"],
        "bu_name": bu.get("name", ""),
        "country": bu.get("country_name") or bu.get("country", ""),
        "reference_value": item["reference_value"],
        "current_value": _display(current),
        "expected_value": _display(expected),
        "status": status,
        "reason": reason,
        "rule_source": source,
        "rule_id": rule_id,
        "rule_text": rule_text,
        "why_it_matters": item.get("why_it_matters", ""),
        "recommended_action": action,
    }


def classify(item: dict, bu: dict, reference_bu: str) -> Optional[dict]:
    """Classify one item for one business unit. None when the item does not apply."""
    applies = item.get("applies_to_countries")
    if applies and bu.get("country") not in applies:
        return None

    values = item.get("bu_values") or {}
    reference = item["reference_value"]
    country = bu.get("country")
    bu_label = f"{bu['code']} ({bu.get('country_name') or country})"

    # 1. Evidence. A key that is absent means we were never given the value; an
    # explicit blank means the configuration is there to be set and is empty.
    if bu["code"] not in values:
        found = _finding(item, bu, None, reference, UNKNOWN,
                        f"No current value is available for {item['name']} in {bu['code']}, "
                        "so it cannot be assessed.",
                        SOURCE_REFERENCE, f"REF-{item['id']}", "A value is needed to compare against the reference.")
        found["current_value"] = "Not provided"
        return found
    current = values[bu["code"]]
    if _blank(current):
        want = item.get("required", True)
        rule = (item.get("business_rule") or {}).get("text") or "A value is required for this configuration."
        return _finding(item, bu, current, reference, MISSING if want else UNKNOWN,
                        f"{item['name']} has no value in {bu['code']}.",
                        SOURCE_BUSINESS if item.get("business_rule") else SOURCE_REFERENCE,
                        (item.get("business_rule") or {}).get("id", f"REF-{item['id']}"), rule)

    # 2. Approved exception for exactly this business unit and value.
    exception_note = ""
    for exc in item.get("approved_exceptions") or []:
        if exc.get("bu") != bu["code"]:
            continue
        if _norm(exc.get("value")) == _norm(current):
            who = f" Approved by {exc['approved_by']}" if exc.get("approved_by") else " Approved"
            when = f" on {exc['approved_on']}" if exc.get("approved_on") else ""
            return _finding(item, bu, current, exc.get("value"), EXPECTED_DIFFERENCE,
                            f"{exc.get('reason', 'An approved exception covers this value.')}{who}{when}.",
                            SOURCE_EXCEPTION, exc.get("id", "EXC"),
                            f"Approved exception {exc.get('id', '')} covers {bu['code']} at {exc.get('value')}.".replace("  ", " "))
        exception_note = (f" Approved exception {exc.get('id', '')} covers {exc.get('value')}, "
                          "which no longer matches the current value.")

    # 3. Country rule.
    crule = (item.get("country_rules") or {}).get(country)
    if crule:
        expected = crule.get("expected") or []
        rule_id = f"CR-{country}-{item['id']}"
        if _norm(current) in {_norm(v) for v in expected}:
            if _norm(current) == _norm(reference):
                return _finding(item, bu, current, reference, MATCH,
                                "Matches the reference configuration.", SOURCE_REFERENCE,
                                f"REF-{item['id']}", "Value equals the reference configuration.")
            status = crule.get("status", EXPECTED_DIFFERENCE)
            return _finding(item, bu, current, " / ".join(expected), status,
                            crule.get("reason", "Consistent with the business unit's country."),
                            SOURCE_COUNTRY, rule_id,
                            crule.get("reason", "Country-specific configuration."))
        violation = crule.get("on_violation", REVIEW_RECOMMENDED)
        return _finding(item, bu, current, " / ".join(expected), violation,
                        f"{bu_label} is expected to use {' / '.join(expected)} for {item['name']}, "
                        f"but it is set to {current}.{exception_note}",
                        SOURCE_COUNTRY, rule_id, crule.get("reason", "Country-specific configuration."))

    # 4. Equals the reference.
    rule = item.get("business_rule") or {}
    if _norm(current) == _norm(reference):
        return _finding(item, bu, current, reference, MATCH, "Matches the reference configuration.",
                        SOURCE_BUSINESS if rule else SOURCE_REFERENCE,
                        rule.get("id", f"REF-{item['id']}"),
                        rule.get("text", "Value equals the reference configuration."))

    # 5. Differs, with a global business rule behind the reference value.
    if rule:
        if rule.get("enforcement", "standard") == "control":
            return _finding(item, bu, current, reference, POTENTIAL_ISSUE,
                            f"{rule['text']} {bu['code']} is set to {current}, the reference is {reference}.{exception_note}",
                            SOURCE_BUSINESS, rule["id"], rule["text"])
        return _finding(item, bu, current, reference, REVIEW_RECOMMENDED,
                        f"{item['name']} is {current} where the reference is {reference}, "
                        f"and no country-specific rule explains the difference.{exception_note}",
                        SOURCE_BUSINESS, rule["id"], rule["text"])

    # 6. Differs and nothing explains it.
    return _finding(item, bu, current, reference, REVIEW_RECOMMENDED,
                    f"{item['name']} is {current} where the reference is {reference}, "
                    f"and no country rule or approved exception explains the difference.{exception_note}",
                    SOURCE_REFERENCE, f"REF-{item['id']}", "Compared against the reference configuration.")


# ── analysis ─────────────────────────────────────────────────────────────────

def analyze(dataset: dict, reference_bu: Optional[str] = None,
            compare_bus: Optional[List[str]] = None) -> dict:
    validate_dataset(dataset)
    by_code = {b["code"]: b for b in dataset["business_units"]}
    reference_bu = reference_bu or dataset["reference_bu"]
    if reference_bu not in by_code:
        raise ReviewError(f"'{reference_bu}' is not a business unit in this review.")
    if not compare_bus:
        raise ReviewError("Select at least one business unit to compare against the reference.")
    compare_bus = list(dict.fromkeys(compare_bus))  # de-dupe, keep order
    unknown = [c for c in compare_bus if c not in by_code]
    if unknown:
        raise ReviewError(f"Unknown business unit: {', '.join(unknown)}.")
    if reference_bu in compare_bus:
        raise ReviewError("The reference business unit cannot be compared against itself.")

    # The reference configuration is only the baseline when its own value is the
    # one stated on the item; make a different reference BU the baseline.
    items = dataset["items"]
    if reference_bu != dataset["reference_bu"]:
        items = _rebase_items(items, reference_bu)

    results = []
    for code in compare_bus:
        for item in items:
            finding = classify(item, by_code[code], reference_bu)
            if finding:
                results.append(finding)
    if not results:
        raise ReviewError("No configuration items apply to the selected business units.")
    bu_order = {c: i for i, c in enumerate(compare_bus)}
    results.sort(key=lambda r: (_SEVERITY_ORDER[r["status"]], bu_order[r["bu"]], r["category"], r["name"]))

    return {
        "reference": _bu_public(by_code[reference_bu]),
        "compared": [_bu_public(by_code[c]) for c in compare_bus],
        "results": results,
        "summary": summarize(results, dataset, reference_bu, compare_bus, items),
    }


def _rebase_items(items: List[dict], reference_bu: str) -> List[dict]:
    rebased = []
    for item in items:
        values = item.get("bu_values") or {}
        if reference_bu in values and not _blank(values[reference_bu]):
            item = {**item, "reference_value": values[reference_bu]}
        rebased.append(item)
    return rebased


def bu_overall_status(counts: Dict[str, int]) -> str:
    if counts.get(POTENTIAL_ISSUE) or counts.get(MISSING):
        return "Issue"
    if counts.get(REVIEW_RECOMMENDED) or counts.get(UNKNOWN):
        return "Review"
    return "Aligned"


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def summarize(results: List[dict], dataset: dict, reference_bu: str,
              compare_bus: List[str], items: Optional[List[dict]] = None) -> dict:
    """Every number the UI shows. Computed from ``results`` only."""
    by_code = {b["code"]: b for b in dataset["business_units"]}
    counts = {s: 0 for s in STATUSES}
    for r in results:
        counts[r["status"]] += 1

    per_bu = []
    for code in compare_bus:
        bu_counts = {s: 0 for s in STATUSES}
        for r in results:
            if r["bu"] == code:
                bu_counts[r["status"]] += 1
        per_bu.append({**_bu_public(by_code[code]), "counts": bu_counts,
                       "checks": sum(bu_counts.values()), "overall": bu_overall_status(bu_counts)})

    per_category: Dict[str, Dict[str, int]] = {}
    for r in results:
        cat = per_category.setdefault(r["category"], {s: 0 for s in STATUSES})
        cat[r["status"]] += 1

    items = items if items is not None else dataset["items"]
    item_ids = {r["item_id"] for r in results}
    aligned = sum(counts[s] for s in ALIGNED_STATUSES)
    incomplete = counts[MISSING] + counts[UNKNOWN]
    issues, review, expected = counts[POTENTIAL_ISSUE], counts[REVIEW_RECOMMENDED], counts[EXPECTED_DIFFERENCE]

    headline = []
    if issues:
        headline.append({"tone": "issue", "text": f"{issues} potential {_plural(issues, 'issue requires', 'issues require')} attention"})
    if incomplete:
        headline.append({"tone": "missing", "text": f"{incomplete} {_plural(incomplete, 'item is', 'items are')} missing or incomplete"})
    if review:
        headline.append({"tone": "review", "text": f"{review} {_plural(review, 'item needs', 'items need')} review"})
    if expected:
        headline.append({"tone": "expected", "text": f"{expected} {_plural(expected, 'difference is', 'differences are')} expected"})
    if not (issues or incomplete or review):
        headline.insert(0, {"tone": "aligned", "text": "No issues or items needing review were found"})

    comparison = _comparison_table(results, dataset, reference_bu, compare_bus)

    return {
        "checks_reviewed": len(results),
        "items_reviewed": len(item_ids),
        "business_units_compared": len(compare_bus),
        "counts": counts,
        "aligned": aligned,
        "expected_differences": expected,
        "review_recommended": review,
        "potential_issues": issues,
        "missing_or_incomplete": incomplete,
        "headline": headline,
        "per_bu": per_bu,
        "per_category": per_category,
        "comparison": comparison,
        "action_center": _action_center(counts),
    }


def _comparison_table(results: List[dict], dataset: dict, reference_bu: str, compare_bus: List[str]) -> dict:
    columns = dataset.get("comparison_columns") or []
    by_key = {(r["item_id"], r["bu"]): r for r in results}
    items_by_id = {i["id"]: i for i in dataset["items"]}
    ref = next(b for b in dataset["business_units"] if b["code"] == reference_bu)

    def cell(item_id: str, code: str) -> dict:
        found = by_key.get((item_id, code))
        if found:
            return {"value": found["current_value"], "status": found["status"], "finding_id": found["id"]}
        item = items_by_id.get(item_id)
        raw = ((item or {}).get("bu_values") or {}).get(code)
        return {"value": _display(raw) if code in ((item or {}).get("bu_values") or {}) else "Not applicable",
                "status": None, "finding_id": None}

    rows = [{**_bu_public(ref), "is_reference": True, "overall": "Reference",
             "cells": [cell(c["item_id"], reference_bu) for c in columns]}]
    overall = {b["code"]: b["overall"] for b in summarize_overall(results, compare_bus)}
    by_code = {b["code"]: b for b in dataset["business_units"]}
    for code in compare_bus:
        rows.append({**_bu_public(by_code[code]), "is_reference": False, "overall": overall[code],
                     "cells": [cell(c["item_id"], code) for c in columns]})
    return {"columns": [{"item_id": c["item_id"], "label": c["label"]} for c in columns], "rows": rows}


def summarize_overall(results: List[dict], compare_bus: List[str]) -> List[dict]:
    out = []
    for code in compare_bus:
        counts: Dict[str, int] = {}
        for r in results:
            if r["bu"] == code:
                counts[r["status"]] = counts.get(r["status"], 0) + 1
        out.append({"code": code, "overall": bu_overall_status(counts)})
    return out


def _action_center(counts: Dict[str, int]) -> List[dict]:
    """Each action carries the status filter that lists the items behind it."""
    actions = [
        {"key": "issues", "label": "Review potential issues", "count": counts[POTENTIAL_ISSUE],
         "filter": POTENTIAL_ISSUE, "tone": "issue"},
        {"key": "review", "label": "Confirm configuration differences", "count": counts[REVIEW_RECOMMENDED],
         "filter": REVIEW_RECOMMENDED, "tone": "review"},
        {"key": "missing", "label": "Review missing configuration", "count": counts[MISSING] + counts[UNKNOWN],
         "filter": "INCOMPLETE", "tone": "missing"},
        {"key": "expected", "label": "Confirm country-specific differences", "count": counts[EXPECTED_DIFFERENCE],
         "filter": EXPECTED_DIFFERENCE, "tone": "expected"},
    ]
    return [a for a in actions if a["count"]]


# ── export ───────────────────────────────────────────────────────────────────

_STATUS_LABEL = {
    MATCH: "Match", EXPECTED_DIFFERENCE: "Expected difference", CONFIGURED_CORRECTLY: "Configured correctly",
    REVIEW_RECOMMENDED: "Review recommended", POTENTIAL_ISSUE: "Potential issue", MISSING: "Missing", UNKNOWN: "Unknown",
}


def status_label(status: str) -> str:
    return _STATUS_LABEL.get(status, status)


def build_report_xlsx(review: dict, project_name: str = "") -> bytes:
    """A plain three-sheet workbook of the same result the dashboard shows."""
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    summary = review["summary"]
    wb = Workbook()
    head_fill = PatternFill("solid", fgColor="2F2F39")
    head_font = Font(bold=True, color="FFFFFF")

    def write_table(ws, header, rows, widths):
        ws.append(header)
        for c in ws[ws.max_row]:
            c.fill, c.font = head_fill, head_font
            c.alignment = Alignment(vertical="center", wrap_text=True)
        for row in rows:
            ws.append(row)
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(vertical="top", wrap_text=True)
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "Summary"
    ref = review["reference"]
    ws.append(["Configuration Review"])
    ws["A1"].font = Font(bold=True, size=14)
    if project_name:
        ws.append(["Project", project_name])
    ws.append(["Reference", f"{ref['code']} - {ref['name']}"])
    ws.append(["Compared", ", ".join(c["code"] for c in review["compared"])])
    ws.append([])
    ws.append(["Configuration checks reviewed", summary["checks_reviewed"]])
    ws.append(["Aligned", summary["aligned"]])
    ws.append(["Expected differences", summary["expected_differences"]])
    ws.append(["Review recommended", summary["review_recommended"]])
    ws.append(["Potential issues", summary["potential_issues"]])
    ws.append(["Missing / incomplete", summary["missing_or_incomplete"]])
    ws.append([])
    ws.append(["Business unit", "Country", "Checks", "Aligned", "Expected", "Review", "Issues", "Missing / incomplete", "Overall"])
    for c in ws[ws.max_row]:
        c.fill, c.font = head_fill, head_font
    for b in summary["per_bu"]:
        k = b["counts"]
        ws.append([b["code"], b["country_name"], b["checks"], k[MATCH] + k[CONFIGURED_CORRECTLY],
                   k[EXPECTED_DIFFERENCE], k[REVIEW_RECOMMENDED], k[POTENTIAL_ISSUE], k[MISSING] + k[UNKNOWN], b["overall"]])
    ws.column_dimensions["A"].width = 34
    for col in "BCDEFGHI":
        ws.column_dimensions[col].width = 16

    write_table(
        wb.create_sheet("Findings"),
        ["Business unit", "Category", "Configuration", "Status", "Current value", "Reference value",
         "Expected value", "Reason", "Source", "Rule", "Recommended action"],
        [[r["bu"], r["category"], r["name"], status_label(r["status"]), r["current_value"], r["reference_value"],
          r["expected_value"], r["reason"], r["rule_source"], r["rule_id"], r["recommended_action"]]
         for r in review["results"]],
        [14, 16, 26, 22, 24, 24, 24, 60, 22, 18, 50],
    )

    table = summary["comparison"]
    write_table(
        wb.create_sheet("Business unit comparison"),
        ["Business unit", "Country", "Currency"] + [c["label"] for c in table["columns"]] + ["Overall"],
        [[r["code"], r["country_name"], r["currency"]] + [c["value"] for c in r["cells"]] + [r["overall"]]
         for r in table["rows"]],
        [14, 18, 10] + [20] * len(table["columns"]) + [12],
    )
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── Target vs actual (configuration platform readback, 2026-11-01) ────────────
#
# The comparisons above check one business unit against a reference. After an
# approved Fusion change, the question is different: does what Fusion now holds
# match the approved target? compare_target_to_actual() answers that per field
# with the shared verification statuses (core/verification_status.py). Values
# are compared after trimming, case-folding and date normalisation only: no
# fuzzy match, so a near miss is a FAIL, not a PASS.

_TARGET_FIELD_ALIASES = {
    "name": ("name", "departmentname", "organizationname"),
    "effectivestartdate": ("effectivestartdate", "effectivedate", "startdate"),
    "setcode": ("setcode", "referencedatasetcode", "setname"),
    "location": ("location", "locationcode", "locationname"),
}


def _canon(v) -> str:
    s = re.sub(r"\s+", " ", str(v if v is not None else "")).strip().lower()
    m = re.match(r"^(\d{4})[/-](\d{2})[/-](\d{2})", s)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else s


def _actual_value(row: dict, field: str):
    flat = {re.sub(r"[^a-z]", "", str(k).lower()): v for k, v in (row or {}).items()}
    key = re.sub(r"[^a-z]", "", field.lower())
    for alias in _TARGET_FIELD_ALIASES.get(key, (key,)):
        if alias in flat:
            return True, flat[alias]
    return False, None


def compare_target_to_actual(target: dict, actual_row) -> list:
    """[{field, expected, actual, status, note}] with status PASS / FAIL /
    NEEDS_MANUAL_VALIDATION (the field was not in what Fusion returned)."""
    out = []
    for field, expected in (target or {}).items():
        if actual_row is None:
            out.append({"field": field, "expected": expected, "actual": None, "status": "FAIL",
                        "note": "record not found in Fusion"})
            continue
        present, actual = _actual_value(actual_row, field)
        if not present:
            out.append({"field": field, "expected": expected, "actual": None,
                        "status": "NEEDS_MANUAL_VALIDATION", "note": "field not returned by the readback"})
        else:
            ok = _canon(actual) == _canon(expected)
            out.append({"field": field, "expected": expected, "actual": actual,
                        "status": "PASS" if ok else "FAIL", "note": "" if ok else "value differs"})
    return out
