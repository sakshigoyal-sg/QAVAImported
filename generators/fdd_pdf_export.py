"""
FDD PDF Export — builds a PDF from FDD data using reportlab.
Mirrors the DOCX styling spec (H1 #1F3864, H2 #2E75B6, H3 #C55A11, etc.)
"""
import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

_INSUFFICIENT = "Insufficient source material — requires input from stakeholders"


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
    except ImportError:
        raise ImportError(
            "reportlab is required for PDF export. "
            "Run: pip install reportlab"
        )

    # Colours
    C_H1  = HexColor("#1F3864")
    C_H2  = HexColor("#2E75B6")
    C_H3  = HexColor("#C55A11")
    C_TH  = HexColor("#2E75B6")   # table header bg
    C_ALT = HexColor("#EBF3FB")   # table row alternate
    C_GRY = HexColor("#606060")
    C_BAN = HexColor("#C05020")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = Path(output_dir) / f"FDD_{job_id[:8]}_{ts}.pdf"

    project_name = fdd_data.get("project_name", "Oracle Fusion Cloud Implementation")
    today        = fdd_data.get("generated_date", datetime.now().strftime("%d %B %Y"))
    sections     = fdd_data.get("sections", {})
    test_cases   = fdd_data.get("test_cases", [])
    source_files = fdd_data.get("source_files", [])
    banner       = fdd_data.get("generation_banner", "")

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
        "h1":   ParagraphStyle("H1FDD", parent=base["Normal"], fontName="Helvetica-Bold",
                                fontSize=15, textColor=C_H1, spaceBefore=16, spaceAfter=8,
                                leading=20),
        "h2":   ParagraphStyle("H2FDD", parent=base["Normal"], fontName="Helvetica-Bold",
                                fontSize=13, textColor=C_H2, spaceBefore=10, spaceAfter=6,
                                leading=18),
        "h3":   ParagraphStyle("H3FDD", parent=base["Normal"], fontName="Helvetica-Bold",
                                fontSize=11, textColor=C_H3, spaceBefore=8, spaceAfter=4,
                                leading=16),
        "body": ParagraphStyle("BodyFDD", parent=base["Normal"], fontName="Helvetica",
                                fontSize=10, textColor=HexColor("#000000"),
                                spaceAfter=5, leading=15),
        "ban":  ParagraphStyle("BanFDD",  parent=base["Normal"], fontName="Helvetica-Oblique",
                                fontSize=9, textColor=C_BAN, spaceAfter=10, leading=14),
        "cap":  ParagraphStyle("CapFDD",  parent=base["Normal"], fontName="Helvetica",
                                fontSize=8, textColor=C_GRY, alignment=TA_CENTER, leading=12),
        "title": ParagraphStyle("TitleFDD", parent=base["Normal"], fontName="Helvetica-Bold",
                                 fontSize=20, textColor=C_H1, alignment=TA_CENTER,
                                 spaceBefore=20, spaceAfter=8, leading=28),
        "sub":   ParagraphStyle("SubFDD", parent=base["Normal"], fontName="Helvetica",
                                 fontSize=14, textColor=C_H2, alignment=TA_CENTER,
                                 spaceAfter=6, leading=20),
    }

    story = []

    # ─── helpers ──────────────────────────────────────────────────────────────

    def H1(text):
        story.append(HRFlowable(width="100%", thickness=1.5, color=C_H1, spaceAfter=4))
        story.append(Paragraph(text, sty["h1"]))

    def H2(text):
        story.append(Paragraph(text, sty["h2"]))

    def H3(text):
        story.append(Paragraph(text, sty["h3"]))

    def BODY(text):
        if str(text or "").strip():
            story.append(Paragraph(str(text), sty["body"]))

    def BULLETS(items):
        for item in (items or []):
            story.append(Paragraph(f"• {str(item)}", sty["body"]))

    def NUMBERED(items):
        for i, item in enumerate(items or [], 1):
            story.append(Paragraph(f"{i}. {str(item)}", sty["body"]))

    def TABLE(headers, rows):
        if not headers:
            return
        n_cols = len(headers)
        col_w  = usable_w / n_cols

        # Header row
        tdata = [[Paragraph(f"<b>{h}</b>",
                             ParagraphStyle("TH", parent=base["Normal"], fontName="Helvetica-Bold",
                                            fontSize=9, textColor=white)) for h in headers]]
        # Data rows
        for row in (rows or []):
            tdata.append([
                Paragraph(str(v or ""),
                          ParagraphStyle("TD", parent=base["Normal"], fontName="Helvetica",
                                         fontSize=9)) for v in row
            ])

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

        t = Table(tdata, colWidths=[col_w] * n_cols, repeatRows=1)
        t.setStyle(TableStyle(cmds))
        story.append(t)
        story.append(Spacer(1, 0.3 * cm))

    def SP(h=0.3):
        story.append(Spacer(1, h * cm))

    # ─── header / footer callback ──────────────────────────────────────────────

    def _header_footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(C_GRY)
        # Header
        canvas.drawCentredString(
            page_w / 2, A4[1] - 1.5 * cm,
            f"{project_name}  —  Functional Design Document  |  v1.0",
        )
        # Footer
        canvas.drawCentredString(
            page_w / 2, 1.2 * cm,
            f"Page {canvas.getPageNumber()}   |   CONFIDENTIAL — FOR INTERNAL USE ONLY",
        )
        canvas.restoreState()

    # ─── Title page ───────────────────────────────────────────────────────────
    story.append(Spacer(1, 2 * cm))
    story.append(Paragraph("FUNCTIONAL DESIGN DOCUMENT", sty["title"]))
    story.append(Paragraph(project_name, sty["sub"]))
    story.append(Spacer(1, 0.3 * cm))
    story.append(Paragraph(f"Generated: {today}", sty["cap"]))
    story.append(Spacer(1, 0.5 * cm))
    story.append(Paragraph(banner, sty["ban"]))
    story.append(PageBreak())

    # ─── Section 1 ────────────────────────────────────────────────────────────
    s1 = sections.get("1", {})
    H1("Section 1 — Document Control")
    H2("1.1  Document Information")
    BODY(s1.get("1.1", {}).get("content", _INSUFFICIENT))
    H2("1.2  Version History")
    vh = s1.get("1.2", {}).get("table") or [
        {"Version": "1.0", "Date": today, "Author": "Oracle AI Assistant", "Description": "Initial draft"}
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
        actors = proc.get("actors_table") or []
        if actors:
            hdrs = list(actors[0].keys())
            TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in actors])
        H3(f"{num}.3  Process Trigger"); BODY(proc.get("trigger", ""))
        H3(f"{num}.4  Process Steps"); NUMBERED(proc.get("steps") or [])
        H3(f"{num}.5  Expected Outcome"); BODY(proc.get("expected_outcome", ""))
        H3(f"{num}.6  Exceptions"); BULLETS(proc.get("exceptions") or [])
    SP()

    # ─── Section 4 ────────────────────────────────────────────────────────────
    s4 = sections.get("4", {})
    H1("Section 4 — Functional Requirements")
    H2("4.1  Requirements Summary")
    st = s4.get("summary_table") or []
    if st:
        TABLE(["FR-ID", "Title", "Priority", "Status"], [
            [r.get("FR-ID", r.get("fr_id", "")), r.get("Title", r.get("title", "")),
             r.get("Priority", ""), r.get("Status", "")] for r in st
        ])
    reqs = s4.get("requirements") or []
    for req in reqs:
        H2(f"4.x  {req.get('id', '')}: {req.get('title', '')}")
        BODY(req.get("description", ""))
        H3("Business Rule"); BODY(req.get("business_rule", ""))
        H3("Acceptance Criteria"); BULLETS(req.get("acceptance_criteria") or [])
        if req.get("dependencies"):
            H3("Dependencies"); BULLETS(req["dependencies"])
    if not reqs:
        BODY(_INSUFFICIENT)
    SP()

    # ─── Section 5 ────────────────────────────────────────────────────────────
    s5 = sections.get("5", {})
    H1("Section 5 — Solution Design")
    H2("5.1  Design Overview"); BODY(s5.get("5.1", {}).get("content", _INSUFFICIENT))
    H2("5.2  Configuration Decisions")
    cfg = s5.get("5.2", {}).get("table") or []
    if cfg:
        hdrs = list(cfg[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in cfg])
    H2("5.3  Customizations and Extensions")
    cust = s5.get("5.3", {}).get("table") or []
    if cust:
        hdrs = list(cust[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in cust])
    H2("5.4  Integration Design")
    for intg in (s5.get("5.4", {}).get("integrations") or []):
        H3(f"Integration: {intg.get('name', '')}")
        TABLE(["Attribute", "Value"], [
            ["Systems",     intg.get("systems", "")],
            ["Direction",   intg.get("direction", "")],
            ["Description", intg.get("description", "")],
            ["Frequency",   intg.get("frequency", "")],
        ])
    if not (s5.get("5.4", {}).get("integrations")):
        BODY(_INSUFFICIENT)
    SP()

    # ─── Section 6 ────────────────────────────────────────────────────────────
    s6 = sections.get("6", {})
    H1("Section 6 — Data Requirements")
    H2("6.1  Master Data")
    md = s6.get("6.1", {}).get("table") or []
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
    rt = s7.get("7.1", {}).get("table") or []
    if rt:
        hdrs = list(rt[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in rt])
    else:
        BODY(_INSUFFICIENT)
    H2("7.2  Security Considerations")
    BULLETS(s7.get("7.2", {}).get("items") or [_INSUFFICIENT])
    SP()

    # ─── Section 8 ────────────────────────────────────────────────────────────
    H1("Section 8 — Unit Test Cases")
    if not test_cases:
        BODY("No test cases generated — functional requirements not found in source material.")
    for tc in test_cases:
        H2(f"{tc.get('tc_id', 'TC-xxx')}:  {tc.get('title', '')}")
        TABLE(["Attribute", "Value"], [
            ["TC ID",         tc.get("tc_id", "")],
            ["Related FR",    tc.get("related_fr_id", "")],
            ["Process Area",  tc.get("process_area", "")],
            ["Test Type",     tc.get("test_type", "")],
            ["Pass Criteria", tc.get("pass_criteria", "")],
        ])
        H3("Preconditions"); BULLETS(tc.get("preconditions") or [])
        H3("Test Steps")
        steps = tc.get("steps") or []
        if steps:
            TABLE(["Step", "Action", "Expected Result"], [
                [str(s.get("step_no", "")), str(s.get("action", "")), str(s.get("expected_result", ""))]
                for s in steps
            ])
        H3("Overall Expected Result"); BODY(tc.get("expected_result", ""))
        SP(0.2)
    SP()

    # ─── Section 9 ────────────────────────────────────────────────────────────
    s9 = sections.get("9", {})
    H1("Section 9 — Open Points and Assumptions")
    H2("9.1  Open Points")
    op = s9.get("9.1", {}).get("table") or []
    if op:
        hdrs = list(op[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in op])
    else:
        BODY("No open points identified from source material.")
    H2("9.2  Assumptions")
    BULLETS(s9.get("9.2", {}).get("items") or ["No assumptions identified."])
    H2("9.3  Risks and Dependencies")
    rd = s9.get("9.3", {}).get("table") or []
    if rd:
        hdrs = list(rd[0].keys())
        TABLE(hdrs, [[r.get(h, "") for h in hdrs] for r in rd])
    SP()

    # ─── Section 10 ───────────────────────────────────────────────────────────
    s10 = sections.get("10", {})
    H1("Section 10 — Appendix")
    H2("10.1  Glossary")
    gl = s10.get("10.1", {}).get("table") or []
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
    logger.info(f"FDD PDF saved: {out_path}")
    return str(out_path)
