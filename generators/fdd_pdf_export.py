"""
FDD PDF Export — builds a PDF from FDD data using reportlab.
Mirrors the DOCX styling spec (H1 #1F3864, H2 #2E75B6, H3 #C55A11, etc.)
"""
import logging
import math
import os
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

from core.export_helpers import as_text
from generators.fdd_normalize import normalize_fdd_data

logger = logging.getLogger(__name__)

_INSUFFICIENT = "Insufficient source material — requires input from stakeholders"

# A single table cell that cannot fit on one page makes reportlab raise LayoutError and loses
# the whole PDF; cap what one cell may print (the Word and Excel files carry the full text).
_MAX_CELL_CHARS = 2500


def _dict_rows(raw: list) -> list:
    """Filter a 'table' field to dict rows only — see fdd_docx_export._dict_rows for
    why: the LLM occasionally returns a plain string list instead of row dicts for an
    empty table, which crashed this exporter on `rt[0].keys()`."""
    return [r for r in (raw or []) if isinstance(r, dict)]


# ── fonts ────────────────────────────────────────────────────────────────────
# reportlab's built-in Helvetica only covers Windows-1252. Anything else ("→" in
# "ERP → WMS", "≥", "₹" for Indian customers, "✓") was silently rendered as a DIFFERENT
# glyph ("fi", "‡", "n", "3"). A Unicode TrueType family is used when the machine has one;
# characters the chosen font still lacks are transliterated, never mis-drawn.

_FONT_FAMILIES = [
    # (regular, bold, italic)
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf"),
    ("/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/dejavu/DejaVuSans-Oblique.ttf"),
    ("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
     "/usr/share/fonts/truetype/noto/NotoSans-Italic.ttf"),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf"),
    ("C:\\Windows\\Fonts\\segoeui.ttf", "C:\\Windows\\Fonts\\segoeuib.ttf", "C:\\Windows\\Fonts\\segoeuii.ttf"),
    ("C:\\Windows\\Fonts\\arial.ttf", "C:\\Windows\\Fonts\\arialbd.ttf", "C:\\Windows\\Fonts\\ariali.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
     "/System/Library/Fonts/Supplemental/Arial Italic.ttf"),
    ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf", "/Library/Fonts/Arial Italic.ttf"),
]

_TRANSLITERATE = {
    "→": "->", "←": "<-", "↔": "<->", "⇒": "=>", "⇐": "<=", "➔": "->", "➜": "->", "▶": ">",
    "≥": ">=", "≤": "<=", "≠": "!=", "≈": "~", "✓": "[x]", "✔": "[x]", "☑": "[x]", "✗": "[ ]", "✘": "[ ]",
    "☐": "[ ]", "•": "-", "●": "-", "▪": "-", "◦": "-", "–": "-", "—": "-", "‑": "-", "−": "-",
    "…": "...", "“": '"', "”": '"', "‘": "'", "’": "'", "\u00a0": " ", "\u200b": "", "\u2009": " ",
    "₹": "INR ", "€": "EUR ", "£": "GBP ", "×": "x", "±": "+/-", "°": " deg", "™": "(TM)", "®": "(R)",
}

_font_cache = {}


def _pdf_fonts():
    """(regular, bold, italic, supports) for the PDF. ``supports(ch)`` says whether the
    regular font can draw ``ch``."""
    if _font_cache:
        return _font_cache["fonts"]
    regular, bold, italic = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"

    def _winansi(ch: str) -> bool:
        try:
            ch.encode("cp1252")
            return True
        except UnicodeEncodeError:
            return False

    supports = _winansi
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        for reg_path, bold_path, italic_path in _FONT_FAMILIES:
            if not (os.path.isfile(reg_path) and os.path.isfile(bold_path) and os.path.isfile(italic_path)):
                continue
            try:
                reg = TTFont("FDD-Regular", reg_path)
                pdfmetrics.registerFont(reg)
                pdfmetrics.registerFont(TTFont("FDD-Bold", bold_path))
                pdfmetrics.registerFont(TTFont("FDD-Italic", italic_path))
                pdfmetrics.registerFontFamily("FDD-Regular", normal="FDD-Regular", bold="FDD-Bold",
                                              italic="FDD-Italic", boldItalic="FDD-Bold")
            except Exception as exc:       # a broken font file must not cost the user the PDF
                logger.warning("FDD PDF: could not load %s (%s); trying the next font", reg_path, exc)
                continue
            glyphs = reg.face.charToGlyph
            regular, bold, italic = "FDD-Regular", "FDD-Bold", "FDD-Italic"
            supports = lambda ch, _g=glyphs: ord(ch) in _g
            break
    except Exception as exc:               # reportlab font machinery unavailable: stay on Helvetica
        logger.warning("FDD PDF: Unicode font setup failed (%s); using Helvetica", exc)
    _font_cache["fonts"] = (regular, bold, italic, supports)
    return _font_cache["fonts"]


def _drawable(text: str) -> str:
    """``text`` with every character the PDF font cannot draw replaced by a readable
    equivalent (or '?'), so nothing is rendered as the wrong glyph."""
    supports = _pdf_fonts()[3]
    out = []
    for ch in text:
        if ch in "\n\t" or supports(ch):
            out.append(ch)
        else:
            out.append(_TRANSLITERATE.get(ch, "?"))
    return "".join(out)


def _esc(value, limit: int = _MAX_CELL_CHARS) -> str:
    """Text safe for a reportlab Paragraph: drawable, XML-escaped (a bare '<' in
    "if qty<5" used to raise and lose the whole PDF), newlines kept as line breaks."""
    text = _drawable(as_text(value))
    if len(text) > limit:
        text = text[:limit].rstrip() + " … (full text in the Word / Excel version)"
        text = _drawable(text)
    return _xml_escape(text).replace("\n", "<br/>")


def _column_widths(headers: list, rows: list, usable_w: float) -> list:
    """Column widths in proportion to how much text each column holds (square-root
    damped, with a floor and a ceiling) instead of equal widths, which made a 'FR ID' column as wide as
    'Description' and the description a tall sliver."""
    n = len(headers)
    weights = []
    for c in range(n):
        longest = len(as_text(headers[c]))
        lengths = [len(as_text(r[c])) for r in rows if c < len(r)]
        typical = (sum(lengths) / len(lengths)) if lengths else 0
        weights.append(math.sqrt(max(longest * 1.2, min(typical, 120), 6)))
    total = sum(weights) or 1.0
    shares = [min(0.55, max(0.08, w / total)) for w in weights]
    norm = sum(shares)
    return [usable_w * s / norm for s in shares]


def build_fdd_pdf(fdd_data: dict, output_dir: str, job_id: str) -> str:
    """Build and save FDD as PDF. Returns the output file path."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.colors import HexColor, white
        from reportlab.lib.units import cm
        from reportlab.lib.enums import TA_CENTER, TA_LEFT
        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
            PageBreak, HRFlowable,
        )
    except ImportError as _err:
        raise ImportError(
            "reportlab is required for PDF export. "
            "Run: pip install reportlab"
        ) from _err

    # Colours
    C_H1  = HexColor("#1F3864")
    C_H2  = HexColor("#2E75B6")
    C_H3  = HexColor("#C55A11")
    C_TH  = HexColor("#2E75B6")   # table header bg
    C_ALT = HexColor("#EBF3FB")   # table row alternate
    C_GRY = HexColor("#606060")
    C_BAN = HexColor("#C05020")

    fdd_data = normalize_fdd_data(fdd_data)   # shape/control-character safety; never adds content
    F_REG, F_BOLD, F_IT, _ = _pdf_fonts()

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = Path(output_dir) / f"FDD_{job_id[:8]}_{ts}.pdf"

    project_name = fdd_data.get("project_name") or "Oracle Fusion Cloud Implementation"
    today        = fdd_data.get("generated_date") or datetime.now().strftime("%d %B %Y")
    sections     = fdd_data.get("sections", {})
    test_cases   = fdd_data.get("test_cases_doc", fdd_data.get("test_cases", []))
    tc_note      = sections.get("8", {}).get("note", "")
    source_files = fdd_data.get("source_files", [])
    banner       = fdd_data.get("generation_banner", "")
    rtm          = fdd_data.get("rtm", {})

    page_w = A4[0]
    margin = 2.54 * cm
    usable_w = page_w - 2 * margin

    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        rightMargin=margin, leftMargin=margin,
        topMargin=margin + 0.5 * cm,
        bottomMargin=margin + 0.5 * cm,
        title=f"{project_name} — FDD",
    )

    base = getSampleStyleSheet()
    sty = {
        "h1":   ParagraphStyle("H1FDD", parent=base["Normal"], fontName=F_BOLD,
                                fontSize=15, textColor=C_H1, spaceBefore=16, spaceAfter=8,
                                leading=20),
        "h2":   ParagraphStyle("H2FDD", parent=base["Normal"], fontName=F_BOLD,
                                fontSize=13, textColor=C_H2, spaceBefore=10, spaceAfter=6,
                                leading=18),
        "h3":   ParagraphStyle("H3FDD", parent=base["Normal"], fontName=F_BOLD,
                                fontSize=11, textColor=C_H3, spaceBefore=8, spaceAfter=4,
                                leading=16),
        "body": ParagraphStyle("BodyFDD", parent=base["Normal"], fontName=F_REG,
                                fontSize=10, textColor=HexColor("#000000"),
                                spaceAfter=5, leading=15),
        "ban":  ParagraphStyle("BanFDD",  parent=base["Normal"], fontName=F_IT,
                                fontSize=9, textColor=C_BAN, spaceAfter=10, leading=14),
        "cap":  ParagraphStyle("CapFDD",  parent=base["Normal"], fontName=F_REG,
                                fontSize=8, textColor=C_GRY, alignment=TA_CENTER, leading=12),
        "title": ParagraphStyle("TitleFDD", parent=base["Normal"], fontName=F_BOLD,
                                 fontSize=20, textColor=C_H1, alignment=TA_CENTER,
                                 spaceBefore=20, spaceAfter=8, leading=28),
        "sub":   ParagraphStyle("SubFDD", parent=base["Normal"], fontName=F_REG,
                                 fontSize=14, textColor=C_H2, alignment=TA_CENTER,
                                 spaceAfter=6, leading=20),
    }

    story = []

    # ─── helpers ──────────────────────────────────────────────────────────────

    def H1(text):
        story.append(HRFlowable(width="100%", thickness=1.5, color=C_H1, spaceAfter=4))
        story.append(Paragraph(_esc(text), sty["h1"]))

    def H2(text):
        story.append(Paragraph(_esc(text), sty["h2"]))

    def H3(text):
        story.append(Paragraph(_esc(text), sty["h3"]))

    def BODY(text):
        if as_text(text).strip():
            story.append(Paragraph(_esc(text), sty["body"]))

    def BULLETS(items):
        for item in ([items] if isinstance(items, str) else (items or [])):
            story.append(Paragraph("&bull; " + _esc(item), sty["body"]))

    def NUMBERED(items):
        for i, item in enumerate([items] if isinstance(items, str) else (items or []), 1):
            story.append(Paragraph(f"{i}. " + _esc(item), sty["body"]))

    th_style = ParagraphStyle("TH", parent=base["Normal"], fontName=F_BOLD, fontSize=9, textColor=white)
    td_style = ParagraphStyle("TD", parent=base["Normal"], fontName=F_REG, fontSize=9)

    def TABLE(headers, rows):
        if not headers:
            return
        n_cols = len(headers)
        rows = [list(r)[:n_cols] for r in (rows or [])]

        # Header row
        tdata = [[Paragraph("<b>" + _esc(h) + "</b>", th_style) for h in headers]]
        # Data rows
        for row in rows:
            tdata.append([Paragraph(_esc(v), td_style) for v in row])

        cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), C_TH),
            ("TEXTCOLOR",  (0, 0), (-1, 0), white),
            ("GRID",       (0, 0), (-1, -1), 0.4, HexColor("#CCCCCC")),
            ("VALIGN",     (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING",  (0, 0), (-1, -1), 5),
        ]
        for r in range(1, len(tdata)):
            if r % 2 == 0:
                cmds.append(("BACKGROUND", (0, r), (-1, r), C_ALT))

        widths = _column_widths(headers, rows, usable_w)
        try:
            t = Table(tdata, colWidths=widths, repeatRows=1, splitInRow=1)
        except TypeError:        # older reportlab without splitInRow
            t = Table(tdata, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle(cmds))
        story.append(t)
        story.append(Spacer(1, 0.3 * cm))

    def SP(h=0.3):
        story.append(Spacer(1, h * cm))

    # ─── header / footer callback ──────────────────────────────────────────────

    def _header_footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont(F_REG, 8)
        canvas.setFillColor(C_GRY)
        # Header
        canvas.drawCentredString(
            page_w / 2, A4[1] - 1.5 * cm,
            _drawable(f"{project_name}  —  Functional Design Document  |  v1.0")[:140],
        )
        # Footer
        canvas.drawCentredString(
            page_w / 2, 1.2 * cm,
            _drawable(f"Page {canvas.getPageNumber()}   |   CONFIDENTIAL — FOR INTERNAL USE ONLY"),
        )
        canvas.restoreState()

    # ─── Title page ───────────────────────────────────────────────────────────
    story.append(Spacer(1, 2 * cm))
    story.append(Paragraph("FUNCTIONAL DESIGN DOCUMENT", sty["title"]))
    story.append(Paragraph(_esc(project_name), sty["sub"]))
    story.append(Spacer(1, 0.3 * cm))
    story.append(Paragraph(_esc(f"Generated: {today}"), sty["cap"]))
    story.append(Spacer(1, 0.5 * cm))
    story.append(Paragraph(_esc(banner, limit=4000), sty["ban"]))
    story.append(PageBreak())

    # ─── Section 1 ────────────────────────────────────────────────────────────
    s1 = sections.get("1", {})
    H1("Section 1 — Document Control")
    H2("1.1  Document Information")
    BODY(s1.get("1.1", {}).get("content", _INSUFFICIENT))
    H2("1.2  Version History")
    vh = _dict_rows(s1.get("1.2", {}).get("table")) or [
        {"Version": "1.0", "Date": today, "Author": "InfoBeans QAVA", "Description": "Initial draft"}
    ]
    if vh:
        hdrs = list(vh[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in vh])
    H2("1.3  Document Purpose")
    BODY(s1.get("1.3", {}).get("content", _INSUFFICIENT))
    H2("1.4  Scope")
    scope = s1.get("1.4", {})
    H3("In Scope"); BULLETS(scope.get("in_scope") or [_INSUFFICIENT])
    H3("Out of Scope"); BULLETS(scope.get("out_of_scope") or ["To be determined"])
    H2("1.5  Session Participants")
    sp = _dict_rows(s1.get("1.5", {}).get("table"))
    if sp:
        hdrs = list(sp[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in sp])
    else:
        BODY(_INSUFFICIENT)
    SP()

    # ─── Section 2 ────────────────────────────────────────────────────────────
    s2 = sections.get("2", {})
    H1("Section 2 — Executive Summary")
    H2("2.1  Project Overview"); BODY(s2.get("2.1", {}).get("content", _INSUFFICIENT))
    H2("2.2  Key Objectives"); BULLETS(s2.get("2.2", {}).get("items") or [_INSUFFICIENT])
    H2("2.3  Solution Overview"); BODY(s2.get("2.3", {}).get("content", _INSUFFICIENT))
    SP()

    # ─── Section 3 ────────────────────────────────────────────────────────────
    s3 = sections.get("3", {})
    H1("Section 3 — Business Process Overview")
    procs = s3.get("processes") or []
    if not procs:
        BODY(_INSUFFICIENT)
    for proc in procs:
        num  = proc.get("number", "3.x")
        name = proc.get("name", "Process")
        H2(f"{num}  {name}")
        H3(f"{num}.1  Description"); BODY(proc.get("description", ""))
        H3(f"{num}.2  Actors and Roles")
        actors = _dict_rows(proc.get("actors_table"))
        if actors:
            hdrs = list(actors[0].keys())
            TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in actors])
        H3(f"{num}.3  Process Trigger"); BODY(proc.get("trigger", ""))
        # Flow Table only — strict superset of the plain "Process Steps" list.
        flow = _dict_rows(proc.get("flow_table"))
        if flow:
            H3(f"{num}.4  Process Flow")
            hdrs = list(flow[0].keys())
            TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in flow])
        else:
            H3(f"{num}.4  Process Steps"); NUMBERED(proc.get("steps") or [])
        H3(f"{num}.5  Expected Outcome"); BODY(proc.get("expected_outcome", ""))
        H3(f"{num}.6  Exceptions"); BULLETS(proc.get("exceptions") or [])
    SP()

    # ─── Section 4 ────────────────────────────────────────────────────────────
    # One dense table instead of a summary table PLUS a full expanded block per FR
    # (same fix as the DOCX exporter — halves the page count for a typical FR list).
    s4 = sections.get("4", {})
    H1("Section 4 — Functional Requirements")
    reqs = s4.get("requirements") or []
    if reqs:
        # Acceptance criteria dropped here (kept in Excel) — see DOCX exporter note.
        TABLE(["FR ID", "Title", "Description", "Business Rule", "Priority"], [
            [
                req.get("id", ""), req.get("title", ""), req.get("description", ""),
                req.get("business_rule", ""), req.get("priority", ""),
            ]
            for req in reqs
        ])
    else:
        BODY(_INSUFFICIENT)
    SP()

    # ─── Section 5 ────────────────────────────────────────────────────────────
    s5 = sections.get("5", {})
    H1("Section 5 — Solution Design")
    H2("5.1  Design Overview"); BODY(s5.get("5.1", {}).get("content", _INSUFFICIENT))
    H2("5.2  Configuration Decisions")
    cfg = _dict_rows(s5.get("5.2", {}).get("table"))
    if cfg:
        hdrs = list(cfg[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in cfg])
    H2("5.3  Customizations and Extensions")
    cust = _dict_rows(s5.get("5.3", {}).get("table"))
    if cust:
        hdrs = list(cust[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in cust])
    H2("5.4  Integration Design")
    integrations = _dict_rows(s5.get("5.4", {}).get("integrations"))
    for intg in integrations:
        H3(f"Integration: {intg.get('name', '')}")
        TABLE(["Attribute", "Value"], [
            ["Systems",     intg.get("systems", "")],
            ["Direction",   intg.get("direction", "")],
            ["Description", intg.get("description", "")],
            ["Frequency",   intg.get("frequency", "")],
        ])
    if not integrations:
        BODY(_INSUFFICIENT)
    SP()

    # ─── Section 6 ────────────────────────────────────────────────────────────
    s6 = sections.get("6", {})
    H1("Section 6 — Data Requirements")
    H2("6.1  Master Data")
    md = _dict_rows(s6.get("6.1", {}).get("table"))
    if md:
        hdrs = list(md[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in md])
    else:
        BODY(_INSUFFICIENT)
    H2("6.2  Transaction Data"); BODY(s6.get("6.2", {}).get("content", _INSUFFICIENT))
    H2("6.3  Migration Considerations")
    BULLETS(s6.get("6.3", {}).get("items") or [_INSUFFICIENT])
    SP()

    # ─── Section 7 ────────────────────────────────────────────────────────────
    s7 = sections.get("7", {})
    H1("Section 7 — Security and Access")
    H2("7.1  User Roles")
    rt = _dict_rows(s7.get("7.1", {}).get("table"))
    if rt:
        hdrs = list(rt[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in rt])
    else:
        BODY(_INSUFFICIENT)
    H2("7.2  Security Considerations")
    BULLETS(s7.get("7.2", {}).get("items") or [_INSUFFICIENT])
    SP()

    # ─── Section 11 ───────────────────────────────────────────────────────────
    s11 = sections.get("11", {})
    H1("Section 11 — Key Design Considerations")
    topics = _dict_rows(s11.get("topics"))
    if topics:
        for t in topics:
            H2(f"{t.get('number', '11.x')}  {t.get('topic', '')}")
            BODY(t.get("description", ""))
            ref = _dict_rows(t.get("reference_table"))
            if ref:
                hdrs = list(ref[0].keys())
                TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in ref])
    else:
        BODY(_INSUFFICIENT)
    SP()

    # ─── Section 12 ───────────────────────────────────────────────────────────
    s12 = sections.get("12", {})
    H1(f"Section 12 — {s12.get('title', 'Reporting')}")
    rows12 = _dict_rows(s12.get("table"))
    if rows12:
        hdrs = list(rows12[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in rows12])
    else:
        BODY(s12.get("note") or _INSUFFICIENT)
    SP()

    # ─── Section 13 ───────────────────────────────────────────────────────────
    s13 = sections.get("13", {})
    H1("Section 13 — Potential Functional Extensions")
    rows13 = _dict_rows(s13.get("table"))
    if rows13:
        hdrs = list(rows13[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in rows13])
    else:
        BODY("No functional extensions identified from source material.")
    SP()

    # ─── Section 8 ────────────────────────────────────────────────────────────
    # One compact table instead of a full card per test case — same fix as DOCX.
    H1("Section 8 — Unit Test Cases")
    if tc_note:
        story.append(Paragraph(_esc(tc_note), sty["ban"]))
    if not test_cases:
        BODY("No test cases generated — functional requirements not found in source material.")
    else:
        TABLE(["TC ID", "Title", "Related FR", "Process Area", "Expected Result"], [
            [
                tc.get("tc_id", ""), tc.get("title", ""), tc.get("related_fr_id", ""),
                tc.get("process_area", ""), tc.get("expected_result", ""),
            ]
            for tc in test_cases
        ])
    SP()

    # ─── RTM ──────────────────────────────────────────────────────────────────
    if rtm:
        story.append(Paragraph(
            "Test Case IDs referenced below cover the full suite (all types); only "
            "positive-path scenarios are printed in this document — see the Excel "
            "workbook for full test case detail.", sty["ban"]))
        H2(f"8.1  Requirements Traceability Matrix — FR Coverage ({rtm.get('fr_coverage_pct', 0)}%)")
        fr_rows = _dict_rows(rtm.get("fr_rows"))
        if fr_rows:
            hdrs = list(fr_rows[0].keys())
            TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in fr_rows])
        else:
            BODY("No functional requirements to trace.")

        H2(f"8.2  Requirements Traceability Matrix — Business Process Coverage ({rtm.get('bp_coverage_pct', 0)}%)")
        bp_rows = _dict_rows(rtm.get("bp_rows"))
        if bp_rows:
            hdrs = list(bp_rows[0].keys())
            TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in bp_rows])
        else:
            BODY("No business processes to trace.")
        SP()

    # ─── Section 9 ────────────────────────────────────────────────────────────
    s9 = sections.get("9", {})
    H1("Section 9 — Open Points and Assumptions")
    H2("9.1  Open Points")
    op = _dict_rows(s9.get("9.1", {}).get("table"))
    if op:
        hdrs = list(op[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in op])
    else:
        BODY("No open points identified from source material.")
    H2("9.2  Assumptions")
    BULLETS(s9.get("9.2", {}).get("items") or ["No assumptions identified."])
    H2("9.3  Risks and Dependencies")
    rd = _dict_rows(s9.get("9.3", {}).get("table"))
    if rd:
        hdrs = list(rd[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in rd])
    H2("9.4  Action Items and Next Steps")
    ai = _dict_rows(s9.get("9.4", {}).get("table"))
    if ai:
        hdrs = list(ai[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in ai])
    else:
        BODY("No action items identified from source material.")
    SP()

    # ─── Section 10 ───────────────────────────────────────────────────────────
    s10 = sections.get("10", {})
    H1("Section 10 — Appendix")
    H2("10.1  Glossary")
    gl = _dict_rows(s10.get("10.1", {}).get("table"))
    if gl:
        TABLE(["Term", "Definition"], [
            [r.get("Term", r.get("term", "")), r.get("Definition", r.get("definition", ""))]
            for r in gl
        ])
    H2("10.2  Reference Documents")
    refs = []
    for f in (source_files or []):
        if f.get("status") in ("failed", "skipped"):
            refs.append(f"{f['filename']}  [could not be processed: {f.get('error', 'unsupported')}]")
        else:
            refs.append(f["filename"])
    BULLETS(refs or ["No reference documents"])

    # ─── Build ────────────────────────────────────────────────────────────────
    doc.build(story, onFirstPage=_header_footer, onLaterPages=_header_footer)
    logger.info("FDD PDF saved: %s", out_path)
    return str(out_path)
