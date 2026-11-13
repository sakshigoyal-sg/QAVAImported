"""
Output Builder — Generates Excel workbook and JSON export from test case data.
Oracle branding: Red #C50034, Blue #1E3C78
"""

import json
import os
import re
from datetime import datetime
from pathlib import Path

from core.excel_safety import harden_workbook
from core.export_helpers import strip_internal_fields

# ─── Constants ────────────────────────────────────────────────────────────────

ORACLE_RED = "C50034"
ORACLE_BLUE = "1E3C78"
ORACLE_ORANGE = "E8520A"
ORACLE_LIGHT_GRAY = "F5F5F5"
ORACLE_PINK_ALT = "FFE8EE"
ORACLE_BLUE_ALT = "E8F0FF"
INFOBEANS = "InfoBeans Technologies"


def _today_str() -> str:
    return datetime.now().strftime("%d-%b-%Y")


def _now_iso() -> str:
    return datetime.now().isoformat()


def _safe(value, default="") -> str:
    if value is None or str(value).lower() in ("null", "none", ""):
        return default
    return str(value)


_WORD_MAX_CASES = 200   # Word report size cap; the report now says so when it applies


def _clip(text: str, limit: int) -> str:
    """Shorten `text` to `limit` characters with a visible ellipsis."""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _precondition_items(pre) -> list:
    """Preconditions as a list of bullet strings, whether they came as a list or
    as one '; '-joined / newline-separated string."""
    if pre is None:
        return []
    if isinstance(pre, str):
        return [p.strip() for p in re.split(r"[;\n]+", pre) if p.strip()]
    if isinstance(pre, (list, tuple)):
        return [str(p).strip() for p in pre if p not in (None, "") and str(p).strip()]
    return [str(pre)]


def _preconditions_text(pre) -> str:
    """Preconditions arrive as a list (AI-generated cases) or one string
    (KB-reused / starter-library cases) — and a list may hold non-strings.
    '; '.join(list_of_dicts) raised TypeError; iterating a string yielded one
    'item' per character (a bullet per letter in the Word report)."""
    if pre is None:
        return ""
    if isinstance(pre, str):
        return pre
    if isinstance(pre, (list, tuple)):
        return "; ".join(str(p) for p in pre if p not in (None, ""))
    return str(pre)


# Characters an OOXML (xlsx/docx) file cannot carry: C0 controls other than
# tab/newline/CR, lone surrogates, U+FFFE/U+FFFF. LLM text copied from a PDF
# routinely contains a stray form-feed (\x0c); openpyxl raises
# IllegalCharacterError on assignment and python-docx/lxml raise ValueError —
# either one failed the whole job at the BUILDING stage, AFTER all the LLM
# spend, with nothing downloadable.
_ILLEGAL_XML_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")
_XLSX_CELL_LIMIT = 32767   # Excel's hard per-cell character limit
_TRUNCATION_MARK = " … [truncated]"


def _xml_safe(text) -> str:
    return _ILLEGAL_XML_CHARS.sub("", str(text))


def _xl(value):
    """Make a value safe to write into a worksheet cell: illegal characters
    removed and over-long text cut with a VISIBLE marker (openpyxl cut at 32,767
    silently; a formula-looking string is neutralised later by
    core.excel_safety.harden_workbook, applied before every save)."""
    if isinstance(value, str):
        value = _ILLEGAL_XML_CHARS.sub("", value)
        if len(value) > _XLSX_CELL_LIMIT:
            value = value[: _XLSX_CELL_LIMIT - len(_TRUNCATION_MARK)] + _TRUNCATION_MARK
    return value


def _file_part(value, default="Oracle", max_len=40) -> str:
    """A value the user or the model supplied (module, release, doc type), made
    safe to embed in an output file name. The raw f-string let a module such as
    "../../x" or "Order Mgmt/Shipping" escape the output directory or fail the
    save with FileNotFoundError after the whole job had run."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "")).strip("._")
    return cleaned[:max_len] or default


def _est_row_height(cells, widths: dict, line_pt: float = 12.0, pad: float = 4.0,
                    min_h: float = 18.0, max_h: float = 330.0) -> float:
    """Row height (points) tall enough for the wrapped text of `cells`
    ((1-based column, value) pairs). Rows used a fixed 40pt, so any action or
    expected result longer than ~3 wrapped lines was cut off until the user
    resized every row by hand."""
    most_lines = 1
    for col, val in cells:
        if val is None or val == "":
            continue
        per_line = max(int(widths.get(col, 12) * 1.05), 5)
        lines = sum(max(1, -(-len(part) // per_line)) for part in str(val).split("\n"))
        most_lines = max(most_lines, lines)
    return min(max_h, max(min_h, most_lines * line_pt + pad))


# Priority -> (cell fill, font colour). Generated cases use P1/P2/P3; imported
# KB cases may say Critical/High/Medium/Low. The old styling only recognised the
# literal word "Critical", which the generator never produces — so nothing was
# ever coloured.
_PRIORITY_STYLE = {
    "critical": ("FFD6D6", "9B1C1C"), "p0": ("FFD6D6", "9B1C1C"),
    "p1": ("FFD6D6", "9B1C1C"), "high": ("FFD6D6", "9B1C1C"),
    "p2": ("FFF1CC", "8A5A00"), "medium": ("FFF1CC", "8A5A00"),
    "p3": ("DFF3E3", "1A5C2E"), "low": ("DFF3E3", "1A5C2E"),
}


def _style_priority_cell(cell, priority) -> None:
    """Colour a priority cell by level (red P1/Critical/High, amber P2/Medium,
    green P3/Low). Unknown values are left unstyled — never guessed."""
    style = _PRIORITY_STYLE.get(str(priority or "").strip().lower())
    if not style:
        return
    from openpyxl.styles import Font, PatternFill
    cell.fill = PatternFill("solid", fgColor=style[0])
    cell.font = Font(size=9, bold=True, color=style[1])


def _recompute_stats(stats: dict, all_test_cases: list) -> dict:
    """
    Production Readiness plan, Step 2 finding: `generation_stats` (embedded in
    `test_data` by core/test_generator.py::generate_test_cases()) is computed
    BEFORE app.py's KB-first merge appends kb_sourced_tcs to
    test_data["test_cases"] — so counts like test_cases_count/positive_count/
    requirements_covered are stale pre-merge numbers. app.py's own job.stats
    (shown in the portal UI) was already fixed to override these from the
    final merged list; this does the same for the actual Excel/JSON FILES,
    which read test_data["generation_stats"] independently and were still
    showing the stale numbers even after that fix (confirmed live: a JSON
    export showed test_cases_count=74 while the file's own test_cases list
    had 153 entries).
    """
    stats = dict(stats)
    stats["test_cases_count"]     = len(all_test_cases)
    stats["positive_count"]       = sum(1 for tc in all_test_cases if tc.get("test_type") == "Positive")
    stats["negative_count"]       = sum(1 for tc in all_test_cases if tc.get("test_type") == "Validation")
    stats["boundary_count"]       = sum(1 for tc in all_test_cases if tc.get("test_type") == "Boundary")
    stats["security_count"]       = sum(1 for tc in all_test_cases if tc.get("test_type") == "Security")
    stats["integration_count"]    = sum(1 for tc in all_test_cases if tc.get("test_type") == "Integration")
    stats["reconciliation_count"] = sum(1 for tc in all_test_cases if tc.get("test_type") == "Reconciliation")
    stats["resilience_count"]     = sum(1 for tc in all_test_cases if tc.get("test_type") == "Resilience")
    stats["requirements_covered"] = len(set(tc.get("requirement_id", "") for tc in all_test_cases if tc.get("requirement_id")))
    return stats


def _coverage_pct_label(items: list, core_tcs: list, is_integration: bool = False) -> str:
    """Closure phase, 2026-07-22 — cheap, deterministic coverage KPI computed
    from data already extracted (business_rules/validation_rules,
    integrations[]), not a new extraction/classification pass. For business
    rules: % of rule-bearing FRs with at least one generated core case. For
    integrations: % of named integrations referenced by at least one core
    case's execution_system or tc_name (best-effort text match — integrations
    aren't FR-id-linked in the schema, so exact linkage isn't available)."""
    if not items:
        return "N/A (no business rules extracted)" if not is_integration else "N/A (no integrations extracted)"
    if is_integration:
        covered = 0
        for integ in items:
            name = str(integ.get("system", "") if isinstance(integ, dict) else integ).strip().lower()
            if name and any(name in str(tc.get("execution_system", "")).lower()
                             or name in str(tc.get("tc_name", "")).lower() for tc in core_tcs):
                covered += 1
    else:
        covered_ids = {tc.get("requirement_id", "") for tc in core_tcs if tc.get("requirement_id")}
        covered = sum(1 for fr in items if fr.get("id", "") in covered_ids)
    pct = round(100 * covered / len(items))
    return f"{pct}% ({covered}/{len(items)})"


# ─── Excel Builder ────────────────────────────────────────────────────────────

def build_excel(requirements: dict, test_data: dict, params: dict, job_id: str, output_dir: str) -> str:
    """Build a professional 5-sheet Excel workbook. Returns file path."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()

    # Style helpers
    red_fill = PatternFill("solid", fgColor=ORACLE_RED)
    blue_fill = PatternFill("solid", fgColor=ORACLE_BLUE)
    orange_fill = PatternFill("solid", fgColor=ORACLE_ORANGE)
    gray_fill = PatternFill("solid", fgColor=ORACLE_LIGHT_GRAY)
    pink_fill = PatternFill("solid", fgColor=ORACLE_PINK_ALT)
    blue_alt_fill = PatternFill("solid", fgColor=ORACLE_BLUE_ALT)
    white_fill = PatternFill("solid", fgColor="FFFFFF")
    green_fill = PatternFill("solid", fgColor="1A7A3C")
    dark_red_fill = PatternFill("solid", fgColor="8B1A1A")
    dark_gold_fill = PatternFill("solid", fgColor="7A5C1A")
    peach_fill = PatternFill("solid", fgColor="FFF3E8")
    critical_fill = PatternFill("solid", fgColor="FFD6D6")

    thin = Border(
        left=Side(style="thin", color="CCCCCC"),
        right=Side(style="thin", color="CCCCCC"),
        top=Side(style="thin", color="CCCCCC"),
        bottom=Side(style="thin", color="CCCCCC"),
    )

    def hdr(cell, fill=None, size=9, bold=True):
        cell.fill = fill or red_fill
        cell.font = Font(bold=bold, size=size, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin

    def dat(cell, fill=None, size=9, bold=False, align="left"):
        if fill:
            cell.fill = fill
        cell.font = Font(size=size, bold=bold)
        cell.alignment = Alignment(horizontal=align, vertical="top", wrap_text=True)
        cell.border = thin

    def set_col_widths(ws, widths: dict):
        for col, width in widths.items():
            ws.column_dimensions[get_column_letter(col)].width = width

    stats = test_data.get("generation_stats", {})
    # Dedup by content (tc_name + test_type + requirement_id), not tc_id —
    # tc_id is assigned sequentially by position after all chunks/KB-reuse/
    # custom cases are merged, so two entries with identical content (e.g.
    # a case that landed in the merged list twice) would still get distinct
    # tc_ids and pass a tc_id-only dedup. Every sheet below must reflect only
    # what was actually generated, not an inflated count from an upstream
    # merge duplicate.
    _seen_tc = set()
    test_cases = []
    for tc in test_data.get("test_cases", []):
        key = (str(tc.get("tc_name", "")).strip().lower(), tc.get("test_type", ""), tc.get("requirement_id", ""))
        if key in _seen_tc:
            continue
        _seen_tc.add(key)
        test_cases.append(tc)

    # Production Readiness plan, Step 1 — split the customer implementation
    # suite from generic "Optional Standard Oracle Fusion Coverage" (KB-first
    # library entries, kb_reuse_mode=OPTIONAL_STANDARD_FUSION) instead of
    # interleaving them in one flat list. Confirmed live: a 103-case suite
    # was ~50% KB-first content with no FDD requirement_id — leaving a
    # reviewer to infer from a tag column which rows are actually about
    # their implementation, rather than seeing the split explicitly.
    optional_tcs = [tc for tc in test_cases if tc.get("kb_reuse_mode") == "OPTIONAL_STANDARD_FUSION"]
    core_tcs = [tc for tc in test_cases if tc.get("kb_reuse_mode") != "OPTIONAL_STANDARD_FUSION"]
    stats = _recompute_stats(stats, test_cases)

    scenarios = test_data.get("test_scenarios", [])
    module = params.get("module", "Oracle")
    release = params.get("oracle_release", "26A")
    doc_type = params.get("doc_type", "FDD")
    source_file = params.get("filename", "")
    process_name = requirements.get("process_name", module + " Process")

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 1: Summary Dashboard
    # ─────────────────────────────────────────────────────────────────────────
    ws1 = wb.active
    ws1.title = "Summary"

    ws1.merge_cells("A1:J1")
    c = ws1["A1"]
    c.value = "ORACLE FUSION CLOUD — TEST CASE GENERATION REPORT"
    c.fill = red_fill
    c.font = Font(bold=True, size=14, color="FFFFFF")
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[1].height = 32

    ws1.merge_cells("A2:J2")
    c = ws1["A2"]
    c.value = _xl(process_name)
    c.font = Font(bold=True, size=11, color=ORACLE_BLUE)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[2].height = 22

    # Stats cards row — every category _recompute_stats tracks gets its own
    # tile so the row always sums to Total Test Cases. Previously only
    # Positive/Validation/Boundary were shown, silently dropping Security/
    # Integration/Reconciliation/Resilience cases from the visible total
    # (invisible on documents with none of those, but confirmed live on a
    # 47-case run where the 3 visible tiles summed to 41, not 47).
    dark_purple_fill = PatternFill("solid", fgColor="4A2E6B")
    dark_teal_fill = PatternFill("solid", fgColor="1A5C5C")
    stat_labels = ["Total Scenarios", "Total Test Cases", "Positive", "Validation", "Boundary",
                   "Security", "Integration", "Reconciliation", "Resilience", "Req. Covered"]
    stat_values = [
        stats.get("scenarios_count", len(scenarios)),
        stats.get("test_cases_count", len(test_cases)),
        stats.get("positive_count", 0),
        stats.get("negative_count", 0),
        stats.get("boundary_count", 0),
        stats.get("security_count", 0),
        stats.get("integration_count", 0),
        stats.get("reconciliation_count", 0),
        stats.get("resilience_count", 0),
        stats.get("requirements_covered", 0),
    ]
    dark_brown_fill = PatternFill("solid", fgColor="6B4A2E")
    fills = [red_fill, blue_fill, green_fill, dark_red_fill, dark_gold_fill,
             orange_fill, dark_purple_fill, dark_teal_fill, dark_brown_fill, blue_fill]
    set_col_widths(ws1, {i: 15 for i in range(3, 11)})

    ws1.row_dimensions[4].height = 20
    ws1.row_dimensions[5].height = 35
    for col_idx, (label, value, fill) in enumerate(zip(stat_labels, stat_values, fills), 1):
        lc = ws1.cell(row=4, column=col_idx, value=label)
        lc.fill = fill
        lc.font = Font(bold=True, size=9, color="FFFFFF")
        lc.alignment = Alignment(horizontal="center", vertical="center")
        lc.border = thin

        vc = ws1.cell(row=5, column=col_idx, value=value)
        vc.fill = fill
        vc.font = Font(bold=True, size=20, color="FFFFFF")
        vc.alignment = Alignment(horizontal="center", vertical="center")
        vc.border = thin

    # Details table
    details = [
        ("Project", process_name),
        ("Module", module),
        ("Oracle Release", release),
        ("Document Type", doc_type),
        ("Source Document", source_file),
        ("Generated Date", _today_str()),
        ("Generated By", f"{INFOBEANS} — Oracle Fusion Test Case Framework"),
        ("Total Test Steps", str(sum(len(tc.get("steps", [])) for tc in test_cases))),
        ("Automation Ready", str(sum(1 for tc in test_cases if tc.get("automation_feasibility") == "High"))),
        ("Test Case Suite", (
            f"{len(core_tcs)} implementation-specific (Test Cases sheet)"
            + (f" + {len(optional_tcs)} optional standard Oracle Fusion coverage "
               f"(Optional Standard Coverage sheet)" if optional_tcs else "")
        )),
        ("Business Rule Coverage", _coverage_pct_label(
            [fr for fr in requirements.get("functional_requirements", []) or []
             if isinstance(fr, dict) and (fr.get("business_rules") or fr.get("validation_rules"))],
            core_tcs,
        )),
        ("Integration Coverage", _coverage_pct_label(
            requirements.get("integrations", []) or [], core_tcs, is_integration=True,
        )),
        ("Summary", requirements.get("summary", "")[:300]),
    ]

    # Honest completeness / quality notes — an Excel-only consumer never sees the
    # portal's partial-failure banner, so the workbook itself must say when the
    # suite is incomplete or contains cases that need a human look.
    verdicts = [tc.get("quality_gate_verdict") for tc in test_cases if tc.get("quality_gate_verdict")]
    if verdicts:
        details.insert(-1, ("Quality Gate", (
            f"{verdicts.count('CONFIRMED')} confirmed, {verdicts.count('PLAUSIBLE')} plausible, "
            f"{verdicts.count('UNKNOWN_REQUIRES_REVIEW')} need review "
            f"(see the 'Quality Gate Verdict' column)")))
    warning_lines = [str(w) for w in (stats.get("warnings") or []) if w]
    if warning_lines:
        details.insert(-1, ("Generation Warnings", "\n".join(f"• {w}" for w in warning_lines)))

    for row_num, (label, value) in enumerate(details, start=7):
        lc = ws1.cell(row=row_num, column=1, value=label)
        lc.fill = gray_fill
        lc.font = Font(bold=True, size=9)
        lc.border = thin
        lc.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

        ws1.merge_cells(f"B{row_num}:F{row_num}")
        vc = ws1.cell(row=row_num, column=2, value=_xl(value))
        vc.font = Font(size=9, bold=(label == "Generation Warnings"),
                       color=("9B1C1C" if label == "Generation Warnings" else None))
        vc.border = thin
        vc.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        if label == "Generation Warnings":
            # merged B:F is ~110 width units wide; merged cells never auto-fit
            ws1.row_dimensions[row_num].height = _est_row_height([(2, value)], {2: 110})
        else:
            ws1.row_dimensions[row_num].height = 18 if label != "Summary" else 40

    set_col_widths(ws1, {1: 25, 2: 40, 3: 15, 4: 15, 5: 15, 6: 15})

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 2: Test Scenarios
    # ─────────────────────────────────────────────────────────────────────────
    ws2 = wb.create_sheet("Test Scenarios")
    ws2.freeze_panes = "A2"

    s_headers = ["Scenario ID", "Scenario Name", "Process", "Test Type", "Priority",
                 "Description", "# Test Cases", "Est. Duration (mins)", "Status"]
    s_widths = {1: 14, 2: 35, 3: 25, 4: 16, 5: 10, 6: 55, 7: 12, 8: 18, 9: 16}

    for col_idx, header in enumerate(s_headers, 1):
        hdr(ws2.cell(row=1, column=col_idx, value=header))
    ws2.row_dimensions[1].height = 28
    set_col_widths(ws2, s_widths)

    # Build scenario → test case count map
    sc_tc_count = {}
    for tc in test_cases:
        sid = tc.get("scenario_id", "")
        sc_tc_count[sid] = sc_tc_count.get(sid, 0) + 1

    for row_idx, sc in enumerate(scenarios, 2):
        if not isinstance(sc, dict):
            continue
        fill = white_fill if row_idx % 2 == 0 else blue_alt_fill
        row_data = [
            sc.get("scenario_id", ""),
            sc.get("scenario_name", ""),
            sc.get("process_id", ""),
            sc.get("test_type", ""),
            sc.get("priority", ""),
            sc.get("description", ""),
            sc_tc_count.get(sc.get("scenario_id", ""), 0),
            # No invented default: a scenario the model gave no estimate for
            # shows blank, not a made-up "15".
            sc.get("estimated_duration_mins", ""),
            "Not Started",
        ]
        for col_idx, val in enumerate(row_data, 1):
            cell = ws2.cell(row=row_idx, column=col_idx, value=_xl(val))
            dat(cell, fill=fill)
            if col_idx == 5:
                _style_priority_cell(cell, val)
        ws2.row_dimensions[row_idx].height = _est_row_height(list(enumerate(row_data, 1)), s_widths, min_h=24.0)
    if scenarios:
        ws2.auto_filter.ref = f"A1:{get_column_letter(len(s_headers))}{len(scenarios) + 1}"

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 3: Test Cases (Main Sheet) — customer implementation suite only.
    # KB-first "Optional Standard Oracle Fusion Coverage" cases get their own
    # sheet below (Production Readiness plan, Step 1) instead of being
    # interleaved here, so this sheet is never diluted with generic,
    # non-FDD-grounded content.
    # ─────────────────────────────────────────────────────────────────────────
    tc_headers = [
        "TC ID", "Scenario ID", "Pillar", "Req. ID", "Test Case Name", "Module",
        "L2 Process", "Test Type", "Priority", "Preconditions",
        "Step No.", "Action", "Navigation Path", "UI Element",
        "Test Data", "Expected Result", "Actual Result",
        "Pass / Fail", "Executed By", "Execution Date", "Comments",
        "Client-Specific", "3PL Applicable", "Coverage Status",
        "Business Context Type", "Business Context Value", "Implementation Applicability",
        "Oracle Fusion Validity", "Traceability Type", "Execution System",
        "KB Reuse Mode", "Synthetic Test Data", "Test Data Source", "Quality Gate Verdict",
    ]
    tc_widths = {
        1: 14, 2: 13, 3: 16, 4: 12, 5: 35, 6: 16, 7: 25, 8: 22, 9: 10, 10: 35,
        11: 8, 12: 45, 13: 45, 14: 28, 15: 28, 16: 45,
        17: 25, 18: 12, 19: 18, 20: 16, 21: 25,
        22: 16, 23: 15, 24: 16,
        25: 22, 26: 24, 27: 22, 28: 18, 29: 16, 30: 22,
        31: 18, 32: 16, 33: 18, 34: 20,
    }
    # Additive-only: only appended when at least one test case in this job
    # actually carries navigation-resolver fields (ENABLE_NAV_RESOLVER) — jobs
    # generated with the flag off keep today's exact column set.
    _has_nav_fields = any(tc.get("navigation_confidence") for tc in test_cases)
    if _has_nav_fields:
        tc_headers = tc_headers + ["Navigation Confidence", "Navigation Source",
                                    "Navigation Drift", "Navigation Conflict"]
        tc_widths[35] = 18
        tc_widths[36] = 16
        tc_widths[37] = 14
        tc_widths[38] = 16

    def _write_test_cases_sheet(ws, tcs: list) -> None:
        """Shared writer for the Test Cases sheet and the Optional Standard
        Coverage sheet — same columns, same formatting, different TC list."""
        ws.freeze_panes = "A2"
        for col_idx, header in enumerate(tc_headers, 1):
            hdr(ws.cell(row=1, column=col_idx, value=header))
        ws.row_dimensions[1].height = 28
        set_col_widths(ws, tc_widths)

        current_row = 2
        for tc_idx, tc in enumerate(tcs):
            steps = tc.get("steps", [])
            if not steps:
                steps = [{"step_no": 1, "action": tc.get("tc_name", ""), "navigation_path": "",
                          "ui_element": "", "test_data": "", "expected_result": ""}]

            is_critical = tc.get("priority", "") == "Critical"
            # Critical-priority cases must stand out from the routine alternating stripe —
            # otherwise a reader scanning hundreds of rows has no way to spot the ones
            # that actually gate go-live without reading the Priority column cell by cell.
            fill = critical_fill if is_critical else (white_fill if tc_idx % 2 == 0 else pink_fill)
            preconditions = _preconditions_text(tc.get("preconditions"))

            for step_idx, step in enumerate(steps):
                # Normalize: KB-sourced steps may be plain strings
                if isinstance(step, str):
                    step = {"step_no": step_idx + 1, "action": step, "expected_result": ""}
                row_data = [
                    tc.get("tc_id", "") if step_idx == 0 else "",
                    tc.get("scenario_id", "") if step_idx == 0 else "",
                    tc.get("pillar", "Functional") if step_idx == 0 else "",
                    tc.get("requirement_id", "") if step_idx == 0 else "",
                    tc.get("tc_name", "") if step_idx == 0 else "",
                    module if step_idx == 0 else "",
                    tc.get("l2_process", "") if step_idx == 0 else "",
                    tc.get("test_type", "") if step_idx == 0 else "",
                    tc.get("priority", "") if step_idx == 0 else "",
                    preconditions if step_idx == 0 else "",
                    # Numbered by position: the model's own step_no is sometimes
                    # duplicated (every step "1") or a string.
                    step_idx + 1,
                    _safe(step.get("action")),
                    _safe(step.get("navigation_path")),
                    _safe(step.get("ui_element")),
                    _safe(step.get("test_data")),
                    _safe(step.get("expected_result")),
                    "", "", "", "", "",  # blank execution columns
                    tc.get("client_specific", "NO") if step_idx == 0 else "",
                    tc.get("tpl_applicable", "NO") if step_idx == 0 else "",
                    tc.get("coverage_status", "OK") if step_idx == 0 else "",
                    tc.get("business_context_type", "") if step_idx == 0 else "",
                    tc.get("business_context_value", "") if step_idx == 0 else "",
                    tc.get("implementation_applicability", "") if step_idx == 0 else "",
                    tc.get("oracle_fusion_validity", "") if step_idx == 0 else "",
                    tc.get("traceability_type", "") if step_idx == 0 else "",
                    tc.get("execution_system", "") if step_idx == 0 else "",
                    tc.get("kb_reuse_mode", "") if step_idx == 0 else "",
                    ("YES" if tc.get("synthetic_test_data") else "NO") if step_idx == 0 else "",
                    tc.get("test_data_source", "") if step_idx == 0 else "",
                    tc.get("quality_gate_verdict", "") if step_idx == 0 else "",
                ]
                if _has_nav_fields:
                    row_data += [
                        tc.get("navigation_confidence", "") if step_idx == 0 else "",
                        tc.get("navigation_source", "") if step_idx == 0 else "",
                        ("YES" if tc.get("navigation_drift") else "") if step_idx == 0 else "",
                        ("YES" if tc.get("navigation_conflict") else "") if step_idx == 0 else "",
                    ]
                for col_idx, val in enumerate(row_data, 1):
                    cell = ws.cell(row=current_row, column=col_idx, value=_xl(val))
                    dat(cell, fill=fill)
                    if col_idx == 9 and step_idx == 0:
                        _style_priority_cell(cell, tc.get("priority"))
                ws.row_dimensions[current_row].height = _est_row_height(
                    list(enumerate(row_data, 1)), tc_widths, min_h=28.0)
                current_row += 1

    ws3 = wb.create_sheet("Test Cases")
    _write_test_cases_sheet(ws3, core_tcs)

    if optional_tcs:
        ws3b = wb.create_sheet("Optional Standard Coverage")
        _write_test_cases_sheet(ws3b, optional_tcs)

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 4: Test Data Guide
    # ─────────────────────────────────────────────────────────────────────────
    ws5 = wb.create_sheet("Test Data Guide")
    ws5.freeze_panes = "A2"

    td_headers = ["TC ID", "Test Case Name", "Test Type", "Data Requirements",
                  "Valid Values / Examples", "Invalid Values (for Validation)", "Automation Notes"]
    td_widths = {1: 14, 2: 35, 3: 13, 4: 40, 5: 35, 6: 35, 7: 35}

    for col_idx, header in enumerate(td_headers, 1):
        hdr(ws5.cell(row=1, column=col_idx, value=header), fill=orange_fill)
    ws5.row_dimensions[1].height = 28
    set_col_widths(ws5, td_widths)

    for td_row, tc in enumerate(test_cases, 2):
        fill = white_fill if td_row % 2 == 0 else peach_fill
        test_type = tc.get("test_type", "")
        # Bug fix, 2026-07-23: steps carry their value under "test_data_value"
        # (TEST_CASES_SCHEMA), not "test_data" — that key only exists on the
        # test case itself, as a dict, not "test_data_requirements" (which
        # doesn't exist on a test case at all). Both mismatches left this
        # sheet silently blank for every case. Confirmed live on a real
        # 47-case run before this fix.
        # (isinstance guard: KB-sourced steps can be plain strings — the Test
        # Cases sheet normalises those, this sheet called .get() on them)
        step_values = "; ".join(
            _safe(s.get("test_data_value")) for s in (tc.get("steps") or [])
            if isinstance(s, dict) and s.get("test_data_value")
        )
        tc_data = tc.get("test_data", {})
        data_requirements = "; ".join(f"{k}: {v}" for k, v in tc_data.items() if v) if isinstance(tc_data, dict) else _safe(tc_data)
        valid_examples = step_values or data_requirements
        row_data = [
            tc.get("tc_id", ""),
            tc.get("tc_name", ""),
            test_type,
            data_requirements,
            valid_examples if test_type != "Validation" else "N/A (validation test)",
            valid_examples if test_type == "Validation" else "N/A (positive test)",
            _safe(tc.get("oracle_notes")),
        ]
        for col_idx, val in enumerate(row_data, 1):
            dat(ws5.cell(row=td_row, column=col_idx, value=_xl(val)), fill=fill)
        ws5.row_dimensions[td_row].height = _est_row_height(list(enumerate(row_data, 1)), td_widths, min_h=24.0)
    if test_cases:
        ws5.auto_filter.ref = f"A1:{get_column_letter(len(td_headers))}{len(test_cases) + 1}"

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 5: Traceability Matrix — Requirement → Implementation Applicability
    #   → Test Case IDs. Scoped to test-generation (separate from and not
    #   reusing the FDD Generator's own Traceability Matrix sheet in
    #   generators/fdd_excel_export.py, which is FR/BP-coverage-percentage
    #   based, not applicability-based).
    # ─────────────────────────────────────────────────────────────────────────
    ws6 = wb.create_sheet("Traceability Matrix")
    ws6.freeze_panes = "A2"

    rtm_headers = [
        "Req. ID", "Requirement", "Business Context Type", "Business Context Value",
        "Implementation Applicability", "Oracle Fusion Validity", "Execution System",
        "Test Case IDs", "Test Case Count",
    ]
    rtm_widths = {1: 12, 2: 45, 3: 20, 4: 22, 5: 22, 6: 16, 7: 20, 8: 30, 9: 12}

    for col_idx, header in enumerate(rtm_headers, 1):
        hdr(ws6.cell(row=1, column=col_idx, value=header), fill=blue_fill)
    ws6.row_dimensions[1].height = 28
    set_col_widths(ws6, rtm_widths)

    # Core suite only — Optional Standard Coverage cases have no requirement_id
    # by construction and would only ever collapse into a noisy "(unlinked)"
    # row here; traceability is meaningless for content not derived from this
    # document's own requirements.
    by_req: dict = {}
    for tc in core_tcs:
        req_id = tc.get("requirement_id", "") or "(unlinked)"
        entry = by_req.setdefault(req_id, {
            "business_context_type": tc.get("business_context_type", ""),
            "business_context_value": tc.get("business_context_value", ""),
            "implementation_applicability": tc.get("implementation_applicability", ""),
            "oracle_fusion_validity": tc.get("oracle_fusion_validity", ""),
            "execution_system": tc.get("execution_system", ""),
            "tc_ids": [],
        })
        if tc.get("tc_id"):
            entry["tc_ids"].append(tc["tc_id"])

    frs_all = [fr for fr in (requirements.get("functional_requirements") or []) if isinstance(fr, dict)]
    req_text_by_id = {fr.get("id", ""): fr.get("description", "") for fr in frs_all}

    rtm_row = 2
    for req_id, entry in sorted(by_req.items()):
        fill = white_fill if rtm_row % 2 == 0 else blue_alt_fill
        row_data = [
            req_id,
            req_text_by_id.get(req_id, ""),
            entry["business_context_type"],
            entry["business_context_value"],
            entry["implementation_applicability"],
            entry["oracle_fusion_validity"],
            entry["execution_system"],
            ", ".join(entry["tc_ids"]),
            len(entry["tc_ids"]),
        ]
        for col_idx, val in enumerate(row_data, 1):
            dat(ws6.cell(row=rtm_row, column=col_idx, value=_xl(val)), fill=fill)
        ws6.row_dimensions[rtm_row].height = _est_row_height(list(enumerate(row_data, 1)), rtm_widths, min_h=24.0)
        rtm_row += 1

    # Requirements with NO generated case. A traceability matrix that lists only
    # what is covered cannot show a gap — yet the portal's "completed with gaps"
    # message and warning banner tell the user to "check the Traceability Matrix
    # for uncovered requirements". They are listed last, flagged and counted 0.
    uncovered = [fr for fr in frs_all if fr.get("id") and fr.get("id") not in by_req]
    for fr in uncovered:
        row_data = [fr.get("id"), fr.get("description", ""), "", "", "", "", "",
                    "NOT COVERED — no test case was generated for this requirement", 0]
        for col_idx, val in enumerate(row_data, 1):
            cell = ws6.cell(row=rtm_row, column=col_idx, value=_xl(val))
            dat(cell, fill=critical_fill, bold=(col_idx in (1, 8)))
        ws6.row_dimensions[rtm_row].height = _est_row_height(list(enumerate(row_data, 1)), rtm_widths, min_h=24.0)
        rtm_row += 1
    if rtm_row > 2:
        ws6.auto_filter.ref = f"A1:{get_column_letter(len(rtm_headers))}{rtm_row - 1}"

    # Save
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{_file_part(module)}_{_file_part(release, 'rel', 12)}_{_file_part(doc_type, 'doc', 20)}_{timestamp}_TestCases.xlsx"
    filepath = os.path.join(output_dir, filename)
    # LLM/user text beginning with "=" is stored by openpyxl as a live formula;
    # neutralise anything that is not a plain in-workbook computation.
    harden_workbook(wb)
    wb.save(filepath)
    return filepath


# ─── Chat Test-Gen Excel Builder ───────────────────────────────────────────────
# Deliberately separate from build_excel() above, not a shared code path. The
# batch flow's 5-sheet workbook (Test Scenarios, release-versioned Summary,
# post-execution tracking columns, Traceability Matrix, Test Data Guide) is
# built around a document-driven job with real FR/scenario counts and a known
# release. Chat-generated cases (KB-reuse or general-knowledge, no document,
# no scenario concept, no release) don't have that data, which is what made
# reusing build_excel() produce a workbook with a "0" scenario count next to
# a real test-case count, an "AUTO" release field, and mostly-blank execution
# columns. This builder only emits what the chat feature actually has.
def build_excel_chat(requirements: dict, test_data: dict, params: dict, job_id: str, output_dir: str) -> str:
    """Build a simplified 2-sheet Excel workbook for the conversational
    test-gen chat: Summary + Test Cases with detailed steps. No Test
    Scenarios sheet, no Oracle Release field, no blank post-execution
    tracking columns. Returns file path."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()

    red_fill = PatternFill("solid", fgColor=ORACLE_RED)
    blue_fill = PatternFill("solid", fgColor=ORACLE_BLUE)
    gray_fill = PatternFill("solid", fgColor=ORACLE_LIGHT_GRAY)
    pink_fill = PatternFill("solid", fgColor=ORACLE_PINK_ALT)
    white_fill = PatternFill("solid", fgColor="FFFFFF")
    green_fill = PatternFill("solid", fgColor="1A7A3C")
    dark_red_fill = PatternFill("solid", fgColor="8B1A1A")
    dark_gold_fill = PatternFill("solid", fgColor="7A5C1A")

    thin = Border(
        left=Side(style="thin", color="CCCCCC"),
        right=Side(style="thin", color="CCCCCC"),
        top=Side(style="thin", color="CCCCCC"),
        bottom=Side(style="thin", color="CCCCCC"),
    )

    def hdr(cell, fill=None, size=9, bold=True):
        cell.fill = fill or red_fill
        cell.font = Font(bold=bold, size=size, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin

    def dat(cell, fill=None, size=9, bold=False, align="left"):
        if fill:
            cell.fill = fill
        cell.font = Font(size=size, bold=bold)
        cell.alignment = Alignment(horizontal=align, vertical="top", wrap_text=True)
        cell.border = thin

    def set_col_widths(ws, widths: dict):
        for col, width in widths.items():
            ws.column_dimensions[get_column_letter(col)].width = width

    stats = test_data.get("generation_stats", {})
    test_cases = test_data.get("test_cases", [])
    module = params.get("module", "Oracle")
    process_name = requirements.get("process_name") or module

    # ── Sheet 1: Summary ──
    ws1 = wb.active
    ws1.title = "Summary"

    ws1.merge_cells("A1:D1")
    c = ws1["A1"]
    c.value = "ORACLE FUSION CLOUD — TEST CASES"
    c.fill = red_fill
    c.font = Font(bold=True, size=14, color="FFFFFF")
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[1].height = 32

    ws1.merge_cells("A2:D2")
    c = ws1["A2"]
    c.value = _xl(process_name)
    c.font = Font(bold=True, size=11, color=ORACLE_BLUE)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[2].height = 22

    stat_labels = ["Total Test Cases", "Positive", "Validation", "Boundary"]
    stat_values = [
        stats.get("test_cases_count", len(test_cases)),
        stats.get("positive_count", 0),
        stats.get("negative_count", 0),
        stats.get("boundary_count", 0),
    ]
    fills = [blue_fill, green_fill, dark_red_fill, dark_gold_fill]

    ws1.row_dimensions[4].height = 20
    ws1.row_dimensions[5].height = 35
    for col_idx, (label, value, fill) in enumerate(zip(stat_labels, stat_values, fills), 1):
        lc = ws1.cell(row=4, column=col_idx, value=label)
        lc.fill = fill
        lc.font = Font(bold=True, size=9, color="FFFFFF")
        lc.alignment = Alignment(horizontal="center", vertical="center")
        lc.border = thin

        vc = ws1.cell(row=5, column=col_idx, value=value)
        vc.fill = fill
        vc.font = Font(bold=True, size=20, color="FFFFFF")
        vc.alignment = Alignment(horizontal="center", vertical="center")
        vc.border = thin

    details = [
        ("Module", module),
        ("Generated Date", _today_str()),
        ("Generated By", f"{INFOBEANS} — Oracle Fusion Test Case Framework"),
    ]
    for row_num, (label, value) in enumerate(details, start=7):
        lc = ws1.cell(row=row_num, column=1, value=label)
        lc.fill = gray_fill
        lc.font = Font(bold=True, size=9)
        lc.border = thin
        lc.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

        ws1.merge_cells(f"B{row_num}:D{row_num}")
        vc = ws1.cell(row=row_num, column=2, value=_xl(value))
        vc.font = Font(size=9)
        vc.border = thin
        vc.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        ws1.row_dimensions[row_num].height = 18

    set_col_widths(ws1, {1: 22, 2: 45, 3: 15, 4: 15})

    # ── Sheet 2: Test Cases (detailed steps, no post-execution tracking columns) ──
    ws2 = wb.create_sheet("Test Cases")
    ws2.freeze_panes = "A2"

    tc_headers = [
        "TC ID", "Test Case Name", "Test Type",
        "Preconditions", "Steps", "Test Data", "Expected Result", "Release",
    ]
    tc_widths = {1: 14, 2: 38, 3: 14, 4: 35, 5: 60, 6: 30, 7: 45, 8: 10}

    for col_idx, header in enumerate(tc_headers, 1):
        hdr(ws2.cell(row=1, column=col_idx, value=header))
    ws2.row_dimensions[1].height = 28
    set_col_widths(ws2, tc_widths)

    current_row = 2
    for tc_idx, tc in enumerate(test_cases):
        steps = tc.get("steps", [])
        if not steps:
            steps = [{"step_no": 1, "action": tc.get("tc_name", ""), "test_data": "", "expected_result": ""}]

        fill = white_fill if tc_idx % 2 == 0 else pink_fill
        preconditions = _preconditions_text(tc.get("preconditions"))

        for step_idx, step in enumerate(steps):
            if isinstance(step, str):
                step = {"step_no": step_idx + 1, "action": step, "expected_result": ""}
            # Navigation path/UI element (when the model provided them) are
            # folded into the single "Steps" cell rather than kept as their
            # own mostly-empty columns — this feature's steps already read as
            # one atomic instruction each (e.g. "Click Navigator > Order
            # Management > Create Order"), so a separate nav-path column was
            # duplicate rather than additive. The step number is prefixed
            # into the text itself ("1. Log in as...") since there's no
            # dedicated Step No. column.
            step_desc = _safe(step.get("action"))
            nav = _safe(step.get("navigation_path"))
            if nav:
                step_desc = f"{step_desc} ({nav})" if step_desc else nav
            step_no = step_idx + 1          # by position, not the model's (sometimes repeated) step_no
            step_desc = f"{step_no}. {step_desc}" if step_desc else f"{step_no}."
            row_data = [
                tc.get("tc_id", "") if step_idx == 0 else "",
                tc.get("tc_name", "") if step_idx == 0 else "",
                tc.get("test_type", "") if step_idx == 0 else "",
                preconditions if step_idx == 0 else "",
                step_desc,
                _safe(step.get("test_data")),
                _safe(step.get("expected_result")),
                # Release tag lives here only — kept off the test case name
                # itself (see core/chat_test_generator.py::_strip_release_tag)
                # so reviewers don't see "[26A] " noise on every title.
                tc.get("release", "") if step_idx == 0 else "",
            ]
            for col_idx, val in enumerate(row_data, 1):
                dat(ws2.cell(row=current_row, column=col_idx, value=_xl(val)), fill=fill)
            ws2.row_dimensions[current_row].height = _est_row_height(
                list(enumerate(row_data, 1)), tc_widths, min_h=28.0)
            current_row += 1

    # Save
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{_file_part(module)}_TestChat_{timestamp}_TestCases.xlsx"
    filepath = os.path.join(output_dir, filename)
    harden_workbook(wb)       # formula-injection guard (see core.excel_safety)
    wb.save(filepath)
    return filepath


# ─── JSON Builder ─────────────────────────────────────────────────────────────

def build_json(requirements: dict, test_data: dict, params: dict, output_dir: str, elapsed_seconds: float = 0) -> str:
    """Build structured JSON export. Returns file path."""
    stats = _recompute_stats(test_data.get("generation_stats", {}), test_data.get("test_cases", []))
    stats["elapsed_seconds"] = round(elapsed_seconds, 2)

    output = {
        "meta": {
            "generated_by": "Oracle Fusion Test Case Framework",
            "generated_by_company": INFOBEANS,
            "generated_at": _now_iso(),
            "oracle_release": params.get("oracle_release", "26A"),
            "module": params.get("module", ""),
            "source_document": params.get("filename", ""),
            "doc_type": params.get("doc_type", "FDD"),
            "provider": params.get("provider", "anthropic"),
            "model": params.get("model", ""),
            "version": "1.0.0",
            # Phase 1 (Implementation-Aware Test Case Generation) — surfaced here
            # too, not just inside "analysis", so consumers that only read "meta"
            # (e.g. the audit tool, dashboards) don't have to know to look deeper.
            "business_context_type": requirements.get("business_context_type", ""),
            "business_context_values": requirements.get("business_context_values", []),
        },
        # SEC-081: never the full source document (_raw_text / _doc_sections)
        # or internal diagnostics in a customer-facing export.
        "analysis": strip_internal_fields(requirements),
        "test_scenarios": test_data.get("test_scenarios", []),
        # "test_cases" stays the full combined list (backward compatible for
        # existing consumers, e.g. scripts/audit_test_suite.py). Production
        # Readiness plan, Step 1 additionally surfaces the same
        # OPTIONAL_STANDARD_FUSION subset the Excel builder now splits into
        # its own sheet, so JSON consumers can make the same distinction
        # without re-deriving it from kb_reuse_mode themselves.
        "test_cases": test_data.get("test_cases", []),
        "optional_standard_coverage": [
            tc for tc in test_data.get("test_cases", [])
            if tc.get("kb_reuse_mode") == "OPTIONAL_STANDARD_FUSION"
        ],
        "statistics": strip_internal_fields(stats),
    }

    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    module = params.get("module", "Oracle")
    release = params.get("oracle_release", "26A")
    doc_type = params.get("doc_type", "FDD")
    filename = f"{_file_part(module)}_{_file_part(release, 'rel', 12)}_{_file_part(doc_type, 'doc', 20)}_{timestamp}_TestCases.json"
    filepath = os.path.join(output_dir, filename)

    with open(filepath, "w", encoding="utf-8") as f:
        # default=str: one non-JSON value (a set, a datetime) must not lose the
        # whole export after the generation has already been paid for.
        json.dump(output, f, indent=2, ensure_ascii=False, default=str)

    return filepath


# ─── Word Builder ──────────────────────────────────────────────────────────────

def build_word(requirements: dict, test_data: dict, params: dict, job_id: str, output_dir: str) -> str:
    """Build a formatted Word (.docx) test case report. Returns file path."""
    from docx import Document
    from docx.shared import Pt, RGBColor, Inches
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document()

    # ── Page margins ──
    for section in doc.sections:
        section.top_margin = Inches(0.75)
        section.bottom_margin = Inches(0.75)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)

    RED = RGBColor(0xC5, 0x00, 0x34)
    BLUE = RGBColor(0x1E, 0x3C, 0x78)
    DARK = RGBColor(0x22, 0x22, 0x33)
    GRAY = RGBColor(0x55, 0x55, 0x66)

    stats = test_data.get("generation_stats", {})
    test_cases = test_data.get("test_cases", [])
    scenarios = test_data.get("test_scenarios", [])
    module = params.get("module", "Oracle")
    release = params.get("oracle_release", "26A")
    doc_type = params.get("doc_type", "FDD")
    source_file = params.get("filename", "")
    process_name = requirements.get("process_name", module + " Process")

    def _heading(text, level=1, color=None):
        p = doc.add_heading(_xml_safe(text), level=level)
        for run in p.runs:
            run.font.color.rgb = color or (RED if level == 1 else BLUE)
            run.font.size = Pt(16 if level == 1 else 13 if level == 2 else 11)
        p.paragraph_format.space_before = Pt(14 if level == 1 else 10)
        p.paragraph_format.space_after = Pt(4)
        return p

    def _para(text, bold=False, italic=False, color=None, size=10, indent=0):
        p = doc.add_paragraph()
        run = p.add_run(_xml_safe(text))
        run.bold = bold
        run.italic = italic
        run.font.size = Pt(size)
        run.font.color.rgb = color or DARK
        p.paragraph_format.space_after = Pt(2)
        if indent:
            p.paragraph_format.left_indent = Inches(indent)
        return p

    def _kv(label, value):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        run_label = p.add_run(_xml_safe(f"{label}: "))
        run_label.bold = True
        run_label.font.size = Pt(9.5)
        run_label.font.color.rgb = GRAY
        run_val = p.add_run(_xml_safe(value))
        run_val.font.size = Pt(9.5)
        run_val.font.color.rgb = DARK

    def _table_row(table, cells, bold=False, header=False):
        row = table.add_row()
        for i, (cell_obj, val) in enumerate(zip(row.cells, cells)):
            cell_obj.text = _xml_safe(val)
            for para in cell_obj.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(8.5)
                    run.bold = bold or header
                    if header:
                        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        if header:
            from docx.oxml.ns import qn
            from docx.oxml import OxmlElement
            trPr = row._tr.get_or_add_trPr()
            shd = OxmlElement('w:shd')
            shd.set(qn('w:fill'), 'C50034')
            shd.set(qn('w:color'), 'auto')
            shd.set(qn('w:val'), 'clear')
            trPr.append(shd)
        return row

    # ── Title ──
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("ORACLE FUSION CLOUD — TEST CASE GENERATION REPORT")
    run.bold = True
    run.font.size = Pt(18)
    run.font.color.rgb = RED

    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = sub.add_run(f"{process_name}  |  {module} Module  |  Release {release}")
    r.font.size = Pt(11)
    r.font.color.rgb = BLUE
    sub.paragraph_format.space_after = Pt(8)

    doc.add_paragraph()  # spacer

    # ── Summary Stats ──
    _heading("Report Summary", level=2)
    _kv("Module", module)
    _kv("Oracle Release", release)
    _kv("Document Type", doc_type)
    _kv("Source Document", source_file)
    _kv("Generated Date", _today_str())
    _kv("Generated By", f"{INFOBEANS} — Oracle Fusion Test Case Framework")
    _kv("Total Test Scenarios", str(stats.get("scenarios_count", len(scenarios))))
    _kv("Total Test Cases", str(stats.get("test_cases_count", len(test_cases))))
    _kv("Positive Tests", str(stats.get("positive_count", 0)))
    _kv("Validation Tests", str(stats.get("negative_count", 0)))
    _kv("Boundary Tests", str(stats.get("boundary_count", 0)))
    _kv("Security Tests", str(stats.get("security_count", 0)))
    _kv("Integration Tests", str(stats.get("integration_count", 0)))
    if stats.get("reconciliation_count"):
        _kv("Reconciliation Tests", str(stats["reconciliation_count"]))
    if stats.get("resilience_count"):
        _kv("Resilience Tests", str(stats["resilience_count"]))

    for w in (stats.get("warnings") or []):
        _para(f"\u26a0 {w}", bold=True, size=9.5, color=RED)

    summary_text = requirements.get("summary", "")
    if summary_text:
        doc.add_paragraph()
        _heading("Process Overview", level=2)
        _para(summary_text, size=9.5, color=DARK)

    # ── Test Scenarios ──
    if scenarios:
        doc.add_paragraph()
        _heading("Test Scenarios", level=2)

        tbl = doc.add_table(rows=0, cols=5)
        tbl.style = "Table Grid"
        _table_row(tbl, ["Scenario ID", "Scenario Name", "Test Type", "Priority", "Description"], header=True)

        for sc in scenarios:
            if not isinstance(sc, dict):
                continue
            _table_row(tbl, [
                _safe(sc.get("scenario_id")),
                _safe(sc.get("scenario_name")),
                _safe(sc.get("test_type")),
                _safe(sc.get("priority")),
                _clip(_safe(sc.get("description")), 200),
            ])

    # ── Test Cases ──
    doc.add_paragraph()
    _heading("Test Cases", level=1)

    if len(test_cases) > _WORD_MAX_CASES:
        _para(f"Note: this report shows the first {_WORD_MAX_CASES} of {len(test_cases)} test cases to keep the "
              f"document a usable size. The Excel and JSON downloads contain all {len(test_cases)}.",
              bold=True, size=9.5, color=RED)

    for tc_idx, tc in enumerate(test_cases[:_WORD_MAX_CASES]):
        if not isinstance(tc, dict):
            continue
        doc.add_paragraph()
        _heading(f"[{tc.get('tc_id', f'TC-{tc_idx+1}')}] {tc.get('tc_name', '')}", level=3)

        # Metadata row
        meta_p = doc.add_paragraph()
        meta_p.paragraph_format.space_after = Pt(4)
        for label, val in [
            ("Type", tc.get("test_type", "")),
            ("Priority", tc.get("priority", "")),
            ("Pillar", tc.get("pillar", "")),
            ("Module", tc.get("module", module)),
            ("Sub-Module", tc.get("sub_module", "")),
            ("Status", tc.get("status", "Not Executed")),
        ]:
            if val:
                r_lbl = meta_p.add_run(f"  {label}: ")
                r_lbl.bold = True
                r_lbl.font.size = Pt(8.5)
                r_lbl.font.color.rgb = GRAY
                r_val = meta_p.add_run(f"{val}  ")
                r_val.font.size = Pt(8.5)
                r_val.font.color.rgb = DARK

        # Summary
        if tc.get("summary"):
            _para(tc["summary"], italic=True, size=9, color=GRAY)

        # Preconditions
        preconds = _precondition_items(tc.get("preconditions"))
        if preconds:
            _para("Preconditions:", bold=True, size=9)
            for pc in preconds:
                _para(f"• {pc}", size=8.5, indent=0.2)

        # Steps table
        steps = tc.get("steps") or []
        if steps:
            _para("Test Steps:", bold=True, size=9)
            tbl2 = doc.add_table(rows=0, cols=4)
            tbl2.style = "Table Grid"
            _table_row(tbl2, ["Step", "Action", "Test Data", "Expected Result"], header=True)
            for step_i, step in enumerate(steps):
                if isinstance(step, str):
                    step = {"step_no": step_i + 1, "action": step, "expected_result": ""}
                if not isinstance(step, dict):
                    continue
                # _safe(): a JSON null action / expected_result used to raise
                # "'NoneType' object is not subscriptable" and fail the job at the
                # BUILDING stage. Step numbers by position, long text clipped
                # with a visible ellipsis instead of mid-word.
                _table_row(tbl2, [
                    str(step_i + 1),
                    _clip(_safe(step.get("action")), 600),
                    _safe(step.get("test_data_value") or step.get("test_data")),
                    _clip(_safe(step.get("expected_result")), 600),
                ])

        # Expected outcome
        if tc.get("expected_final_outcome"):
            doc.add_paragraph()
            _para("Expected Final Outcome:", bold=True, size=9)
            _para(tc["expected_final_outcome"], size=9, indent=0.2)

    # ── Footer ──
    doc.add_paragraph()
    footer_p = doc.add_paragraph()
    footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer_p.paragraph_format.space_before = Pt(20)
    r = footer_p.add_run(f"Generated by {INFOBEANS} | QAVA | {_today_str()}")
    r.italic = True
    r.font.size = Pt(8)
    r.font.color.rgb = GRAY

    # ── Save ──
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{_file_part(module)}_{_file_part(release, 'rel', 12)}_{_file_part(doc_type, 'doc', 20)}_{timestamp}_TestCases.docx"
    filepath = os.path.join(output_dir, filename)
    doc.save(filepath)
    return filepath
