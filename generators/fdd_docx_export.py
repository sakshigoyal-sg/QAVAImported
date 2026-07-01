"""
FDD DOCX Export — builds a formatted Word document from FDD data.
Styling per spec:
  H1: Bold 16pt #1F3864  (page break before, except first)
  H2: Bold 14pt #2E75B6
  H3: Bold 12pt #C55A11
  Body: 11pt #000000
  Table header: #2E75B6 bg, white bold text
  Table rows: alternate white / #EBF3FB
  Margins: 2.54 cm all sides
  Header: project title + version | Footer: page number + confidentiality
"""
import logging
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

logger = logging.getLogger(__name__)

# Colour constants
_H1  = RGBColor(0x1F, 0x38, 0x64)
_H2  = RGBColor(0x2E, 0x75, 0xB6)
_H3  = RGBColor(0xC5, 0x5A, 0x11)
_BLK = RGBColor(0x00, 0x00, 0x00)
_GRY = RGBColor(0x60, 0x60, 0x60)
_TBL_HDR_HEX = "2E75B6"
_TBL_ALT_HEX = "EBF3FB"

_INSUFFICIENT = "Insufficient source material — requires input from stakeholders"


# ─── Low-level helpers ─────────────────────────────────────────────────────────

def _cell_bg(cell, hex_color: str):
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), hex_color)
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:val"), "clear")
    tcPr.append(shd)


def _page_num_field(run):
    """Append a PAGE field XML to a run."""
    for tag, text in [("w:fldChar", None), ("w:instrText", " PAGE "), ("w:fldChar", None)]:
        el = OxmlElement(tag)
        if tag == "w:fldChar":
            el.set(qn("w:fldCharType"), "begin" if not run._r.findall(qn("w:fldChar")) else "end")
        if text:
            el.text = text
        run._r.append(el)


def _h1_para(doc: Document, text: str, first: bool = False):
    para = doc.add_heading(text, level=1)
    para.clear()
    run = para.add_run(text)
    run.bold = True
    run.font.size = Pt(16)
    run.font.color.rgb = _H1
    if not first:
        para.paragraph_format.page_break_before = True
    para.paragraph_format.space_before = Pt(14)
    para.paragraph_format.space_after = Pt(8)
    return para


def _h2_para(doc: Document, text: str):
    para = doc.add_heading(text, level=2)
    para.clear()
    run = para.add_run(text)
    run.bold = True
    run.font.size = Pt(14)
    run.font.color.rgb = _H2
    para.paragraph_format.space_before = Pt(10)
    para.paragraph_format.space_after = Pt(6)


def _h3_para(doc: Document, text: str):
    para = doc.add_heading(text, level=3)
    para.clear()
    run = para.add_run(text)
    run.bold = True
    run.font.size = Pt(12)
    run.font.color.rgb = _H3
    para.paragraph_format.space_before = Pt(8)
    para.paragraph_format.space_after = Pt(4)


def _body(doc: Document, text):
    if not str(text or "").strip():
        return
    para = doc.add_paragraph(str(text))
    para.paragraph_format.space_after = Pt(6)
    for run in para.runs:
        run.font.size = Pt(11)
        run.font.color.rgb = _BLK


def _bullets(doc: Document, items: list):
    for item in (items or []):
        para = doc.add_paragraph(str(item), style="List Bullet")
        para.paragraph_format.space_after = Pt(3)
        for run in para.runs:
            run.font.size = Pt(11)


def _numbered(doc: Document, items: list):
    for item in (items or []):
        para = doc.add_paragraph(str(item), style="List Number")
        para.paragraph_format.space_after = Pt(3)
        for run in para.runs:
            run.font.size = Pt(11)


def _table(doc: Document, headers: list, rows: list):
    if not headers:
        return
    tbl = doc.add_table(rows=1, cols=len(headers))
    tbl.style = "Table Grid"

    # Header row
    hdr_cells = tbl.rows[0].cells
    for i, h in enumerate(headers):
        hdr_cells[i].text = ""
        run = hdr_cells[i].paragraphs[0].add_run(str(h))
        run.bold = True
        run.font.size = Pt(10)
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        _cell_bg(hdr_cells[i], _TBL_HDR_HEX)

    # Data rows
    for r_idx, row_data in enumerate(rows or []):
        tr = tbl.add_row()
        bg = _TBL_ALT_HEX if r_idx % 2 == 1 else "FFFFFF"
        for c_idx, val in enumerate(row_data):
            cell = tr.cells[c_idx]
            cell.text = str(val or "")
            if cell.paragraphs and cell.paragraphs[0].runs:
                cell.paragraphs[0].runs[0].font.size = Pt(10)
            if bg != "FFFFFF":
                _cell_bg(cell, bg)

    doc.add_paragraph()


def _header_footer(doc: Document, project_name: str, version: str = "1.0"):
    section = doc.sections[0]

    # Header
    hdr = section.header
    hdr.is_linked_to_previous = False
    hp = hdr.paragraphs[0] if hdr.paragraphs else hdr.add_paragraph()
    hp.clear()
    run = hp.add_run(f"{project_name}  —  Functional Design Document  |  v{version}")
    run.font.size = Pt(9)
    run.font.color.rgb = _GRY
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # Footer
    ftr = section.footer
    ftr.is_linked_to_previous = False
    fp = ftr.paragraphs[0] if ftr.paragraphs else ftr.add_paragraph()
    fp.clear()
    r1 = fp.add_run("Page ")
    r1.font.size = Pt(9)
    r1.font.color.rgb = _GRY

    # PAGE field
    fldChar_begin = OxmlElement("w:fldChar")
    fldChar_begin.set(qn("w:fldCharType"), "begin")
    instrText = OxmlElement("w:instrText")
    instrText.text = " PAGE "
    fldChar_end = OxmlElement("w:fldChar")
    fldChar_end.set(qn("w:fldCharType"), "end")
    r1._r.append(fldChar_begin)
    r1._r.append(instrText)
    r1._r.append(fldChar_end)

    r2 = fp.add_run("   |   CONFIDENTIAL — FOR INTERNAL USE ONLY")
    r2.font.size = Pt(9)
    r2.font.color.rgb = RGBColor(0x90, 0x90, 0x90)
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER


# ─── Section builders ──────────────────────────────────────────────────────────

def _build_s1(doc, s1, today):
    _h2_para(doc, "1.1  Document Information")
    _body(doc, s1.get("1.1", {}).get("content", _INSUFFICIENT))

    _h2_para(doc, "1.2  Version History")
    vh = s1.get("1.2", {}).get("table") or [
        {"Version": "1.0", "Date": today, "Author": "Oracle AI Assistant", "Description": "Initial draft"}
    ]
    if vh:
        hdrs = list(vh[0].keys())
        _table(doc, hdrs, [[r.get(h, "") for h in hdrs] for r in vh])

    _h2_para(doc, "1.3  Document Purpose")
    _body(doc, s1.get("1.3", {}).get("content", _INSUFFICIENT))

    _h2_para(doc, "1.4  Scope")
    scope = s1.get("1.4", {})
    _h3_para(doc, "In Scope")
    _bullets(doc, scope.get("in_scope") or [_INSUFFICIENT])
    _h3_para(doc, "Out of Scope")
    _bullets(doc, scope.get("out_of_scope") or ["To be determined"])


def _build_s2(doc, s2):
    _h2_para(doc, "2.1  Project Overview")
    _body(doc, s2.get("2.1", {}).get("content", _INSUFFICIENT))
    _h2_para(doc, "2.2  Key Objectives")
    _bullets(doc, s2.get("2.2", {}).get("items") or [_INSUFFICIENT])
    _h2_para(doc, "2.3  Solution Overview")
    _body(doc, s2.get("2.3", {}).get("content", _INSUFFICIENT))


def _build_s3(doc, s3):
    procs = s3.get("processes") or []
    if not procs:
        _body(doc, _INSUFFICIENT)
        return
    for proc in procs:
        num = proc.get("number", "3.x")
        name = proc.get("name", "Process")
        _h2_para(doc, f"{num}  {name}")

        _h3_para(doc, f"{num}.1  Description")
        _body(doc, proc.get("description", ""))

        _h3_para(doc, f"{num}.2  Actors and Roles")
        actors = proc.get("actors_table") or []
        if actors:
            hdrs = list(actors[0].keys())
            _table(doc, hdrs, [[r.get(h, "") for h in hdrs] for r in actors])

        _h3_para(doc, f"{num}.3  Process Trigger")
        _body(doc, proc.get("trigger", ""))

        _h3_para(doc, f"{num}.4  Process Steps")
        _numbered(doc, proc.get("steps") or [])

        _h3_para(doc, f"{num}.5  Expected Outcome")
        _body(doc, proc.get("expected_outcome", ""))

        _h3_para(doc, f"{num}.6  Exceptions and Variations")
        _bullets(doc, proc.get("exceptions") or [])


def _build_s4(doc, s4):
    _h2_para(doc, "4.1  Requirements Summary")
    st = s4.get("summary_table") or []
    if st:
        hdrs = ["FR-ID", "Title", "Priority", "Status"]
        _table(doc, hdrs, [
            [r.get("FR-ID", r.get("fr_id", "")), r.get("Title", r.get("title", "")),
             r.get("Priority", ""), r.get("Status", "")] for r in st
        ])

    reqs = s4.get("requirements") or []
    for req in reqs:
        _h2_para(doc, f"4.x  {req.get('id', '')}: {req.get('title', '')}")
        _body(doc, req.get("description", ""))
        _h3_para(doc, "Business Rule")
        _body(doc, req.get("business_rule", ""))
        _h3_para(doc, "Acceptance Criteria")
        _bullets(doc, req.get("acceptance_criteria") or [])
        if req.get("dependencies"):
            _h3_para(doc, "Dependencies")
            _bullets(doc, req["dependencies"])

    if not reqs:
        _body(doc, _INSUFFICIENT)


def _build_s5(doc, s5):
    _h2_para(doc, "5.1  Design Overview")
    _body(doc, s5.get("5.1", {}).get("content", _INSUFFICIENT))

    _h2_para(doc, "5.2  Configuration Decisions")
    cfg = s5.get("5.2", {}).get("table") or []
    if cfg:
        hdrs = list(cfg[0].keys())
        _table(doc, hdrs, [[r.get(h, "") for h in hdrs] for r in cfg])

    _h2_para(doc, "5.3  Customizations and Extensions")
    cust = s5.get("5.3", {}).get("table") or []
    if cust:
        hdrs = list(cust[0].keys())
        _table(doc, hdrs, [[r.get(h, "") for h in hdrs] for r in cust])

    _h2_para(doc, "5.4  Integration Design")
    for intg in (s5.get("5.4", {}).get("integrations") or []):
        _h3_para(doc, f"Integration: {intg.get('name', '')}")
        _table(doc, ["Attribute", "Value"], [
            ["Systems",     intg.get("systems", "")],
            ["Direction",   intg.get("direction", "")],
            ["Description", intg.get("description", "")],
            ["Frequency",   intg.get("frequency", "")],
        ])
    if not (s5.get("5.4", {}).get("integrations")):
        _body(doc, _INSUFFICIENT)


def _build_s6(doc, s6):
    _h2_para(doc, "6.1  Master Data")
    md = s6.get("6.1", {}).get("table") or []
    if md:
        hdrs = list(md[0].keys())
        _table(doc, hdrs, [[r.get(h, "") for h in hdrs] for r in md])
    else:
        _body(doc, _INSUFFICIENT)

    _h2_para(doc, "6.2  Transaction Data")
    _body(doc, s6.get("6.2", {}).get("content", _INSUFFICIENT))

    _h2_para(doc, "6.3  Migration Considerations")
    _bullets(doc, s6.get("6.3", {}).get("items") or [_INSUFFICIENT])


def _build_s7(doc, s7):
    _h2_para(doc, "7.1  User Roles")
    rt = s7.get("7.1", {}).get("table") or []
    if rt:
        hdrs = list(rt[0].keys())
        _table(doc, hdrs, [[r.get(h, "") for h in hdrs] for r in rt])
    else:
        _body(doc, _INSUFFICIENT)

    _h2_para(doc, "7.2  Security Considerations")
    _bullets(doc, s7.get("7.2", {}).get("items") or [_INSUFFICIENT])


def _build_s8(doc, test_cases):
    if not test_cases:
        _body(doc, "No test cases generated — functional requirements not found in source material.")
        return
    for tc in test_cases:
        _h2_para(doc, f"{tc.get('tc_id', 'TC-xxx')}:  {tc.get('title', '')}")

        _table(doc, ["Attribute", "Value"], [
            ["TC ID",         tc.get("tc_id", "")],
            ["Title",         tc.get("title", "")],
            ["Related FR",    tc.get("related_fr_id", "")],
            ["Process Area",  tc.get("process_area", "")],
            ["Test Type",     tc.get("test_type", "")],
            ["Pass Criteria", tc.get("pass_criteria", "")],
        ])

        _h3_para(doc, "Preconditions")
        _bullets(doc, tc.get("preconditions") or [])

        _h3_para(doc, "Test Steps")
        steps = tc.get("steps") or []
        if steps:
            _table(doc, ["Step", "Action", "Expected Result"], [
                [str(s.get("step_no", "")), str(s.get("action", "")), str(s.get("expected_result", ""))]
                for s in steps
            ])

        _h3_para(doc, "Overall Expected Result")
        _body(doc, tc.get("expected_result", ""))


def _build_s9(doc, s9):
    _h2_para(doc, "9.1  Open Points")
    op = s9.get("9.1", {}).get("table") or []
    if op:
        hdrs = list(op[0].keys())
        _table(doc, hdrs, [[r.get(h, "") for h in hdrs] for r in op])
    else:
        _body(doc, "No open points identified from source material.")

    _h2_para(doc, "9.2  Assumptions")
    _bullets(doc, s9.get("9.2", {}).get("items") or ["No assumptions identified."])

    _h2_para(doc, "9.3  Risks and Dependencies")
    rd = s9.get("9.3", {}).get("table") or []
    if rd:
        hdrs = list(rd[0].keys())
        _table(doc, hdrs, [[r.get(h, "") for h in hdrs] for r in rd])


def _build_s10(doc, s10, source_files):
    _h2_para(doc, "10.1  Glossary")
    gl = s10.get("10.1", {}).get("table") or []
    if gl:
        _table(doc, ["Term", "Definition"], [
            [r.get("Term", r.get("term", "")), r.get("Definition", r.get("definition", ""))]
            for r in gl
        ])

    _h2_para(doc, "10.2  Reference Documents")
    refs = []
    for f in (source_files or []):
        if f.get("status") in ("failed", "skipped"):
            refs.append(f"{f['filename']}  [could not be processed: {f.get('error', 'unsupported')}]")
        else:
            refs.append(f["filename"])
    _bullets(doc, refs or ["No reference documents"])


# ─── Public API ────────────────────────────────────────────────────────────────

def build_fdd_docx(fdd_data: dict, output_dir: str, job_id: str) -> str:
    """Build and save FDD as DOCX. Returns the output file path."""
    doc = Document()

    # Set margins (2.54 cm on all sides)
    for sec in doc.sections:
        sec.top_margin    = Cm(2.54)
        sec.bottom_margin = Cm(2.54)
        sec.left_margin   = Cm(2.54)
        sec.right_margin  = Cm(2.54)

    project_name = fdd_data.get("project_name", "Oracle Fusion Cloud Implementation")
    today        = fdd_data.get("generated_date", datetime.now().strftime("%d %B %Y"))
    sections     = fdd_data.get("sections", {})
    test_cases   = fdd_data.get("test_cases", [])
    source_files = fdd_data.get("source_files", [])

    _header_footer(doc, project_name)

    # ── Title page ────────────────────────────────────────────────────────────
    tp = doc.add_paragraph()
    tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = tp.add_run("FUNCTIONAL DESIGN DOCUMENT")
    r.bold = True; r.font.size = Pt(22); r.font.color.rgb = _H1

    doc.add_paragraph()
    sp = doc.add_paragraph()
    sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r2 = sp.add_run(project_name)
    r2.font.size = Pt(16); r2.font.color.rgb = _H2

    doc.add_paragraph()
    dp = doc.add_paragraph()
    dp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r3 = dp.add_run(f"Generated: {today}")
    r3.font.size = Pt(12); r3.font.color.rgb = _GRY

    doc.add_paragraph()
    bp = doc.add_paragraph()
    br = bp.add_run(fdd_data.get("generation_banner", ""))
    br.italic = True; br.font.size = Pt(10)
    br.font.color.rgb = RGBColor(0xC0, 0x50, 0x20)

    doc.add_page_break()

    # ── Sections ──────────────────────────────────────────────────────────────
    _h1_para(doc, "Section 1 — Document Control", first=True)
    _build_s1(doc, sections.get("1", {}), today)

    _h1_para(doc, "Section 2 — Executive Summary")
    _build_s2(doc, sections.get("2", {}))

    _h1_para(doc, "Section 3 — Business Process Overview")
    _build_s3(doc, sections.get("3", {}))

    _h1_para(doc, "Section 4 — Functional Requirements")
    _build_s4(doc, sections.get("4", {}))

    _h1_para(doc, "Section 5 — Solution Design")
    _build_s5(doc, sections.get("5", {}))

    _h1_para(doc, "Section 6 — Data Requirements")
    _build_s6(doc, sections.get("6", {}))

    _h1_para(doc, "Section 7 — Security and Access")
    _build_s7(doc, sections.get("7", {}))

    _h1_para(doc, "Section 8 — Unit Test Cases")
    _build_s8(doc, test_cases)

    _h1_para(doc, "Section 9 — Open Points and Assumptions")
    _build_s9(doc, sections.get("9", {}))

    _h1_para(doc, "Section 10 — Appendix")
    _build_s10(doc, sections.get("10", {}), source_files)

    # ── Save ──────────────────────────────────────────────────────────────────
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = Path(output_dir) / f"FDD_{job_id[:8]}_{ts}.docx"
    doc.save(str(out_path))
    logger.info(f"FDD DOCX saved: {out_path}")
    return str(out_path)
