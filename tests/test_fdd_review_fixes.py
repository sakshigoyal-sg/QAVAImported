"""FDD generation and exports: LLM shape drift, honest failure reporting, safe documents."""
import asyncio
import io
import json

import pytest
from docx import Document
from openpyxl import load_workbook

from generators import fdd_generator as gen
from generators import fdd_normalize as norm
from generators.fdd_docx_export import build_fdd_docx
from generators.fdd_excel_export import build_fdd_excel
from generators.fdd_pdf_export import build_fdd_pdf


def _data(**over):
    d = {
        "project_name": "Acme <R&D> rollout",
        "generated_date": "04 November 2026",
        "generation_banner": "AUTO-GENERATED from 1 source file(s).",
        "source_files": [{"filename": "a.docx", "status": "ok", "file_type": "DOCX"}],
        "synthesis": {"functional_requirements": [{"id": "FR-001", "title": "t", "description": "d"}],
                      "business_processes": []},
        "sections": {"1": {"1.1": {"content": "Amount < 1000 & status > 2"}}},
        "test_cases": [], "test_cases_doc": [], "rtm": {},
    }
    d.update(over)
    return d


def _pdf_text(path):
    pdfplumber = pytest.importorskip("pdfplumber")
    with pdfplumber.open(path) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages)


def _docx_text(path):
    doc = Document(path)
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            parts.extend(c.text for c in row.cells)
    return "\n".join(parts)


# ── normalisation ────────────────────────────────────────────────────────────

def test_a_string_where_a_list_was_promised_is_one_item_not_one_per_character():
    out = norm.normalize_fdd_data(_data(sections={"1": {"1.4": {"in_scope": "Whole company", "out_of_scope": ["x"]}}}))
    assert out["sections"]["1"]["1.4"]["in_scope"] == ["Whole company"]


def test_a_section_that_is_only_text_becomes_a_placeholder_and_is_reported_missing():
    sections, missing = norm.normalize_sections({"1": "just text", "2": {"2.1": {"content": "ok"}}})
    assert sections["1"] == {"title": "Document Control", "confidence": "LOW"}
    assert "1. Document Control" in missing and "6. Data Requirements" in missing and "2. Executive Summary" not in missing


def test_control_characters_and_cell_shapes_are_cleaned():
    out = norm.normalize_fdd_data(_data(sections={"5": {"5.2": {"table": [
        {"Area": "Pay\x0bment", "Decision": ["a", "b"], "Impact": {"cost": "low"}}, "junk string"]}}}))
    row = out["sections"]["5"]["5.2"]["table"]
    assert row == [{"Area": "Payment", "Decision": "a; b", "Impact": "cost: low"}]


def test_normalisation_is_idempotent_and_does_not_mutate_its_input():
    original = _data(sections={"1": {"1.4": {"in_scope": "x"}}})
    snapshot = json.dumps(original, sort_keys=True)
    once = norm.normalize_fdd_data(original)
    assert json.dumps(original, sort_keys=True) == snapshot
    assert norm.normalize_fdd_data(once) == once


def test_test_case_steps_may_arrive_as_plain_strings():
    tcs = norm.normalize_test_cases([{"tc_id": "T1", "steps": ["open page", {"action": "save", "expected": "saved"}],
                                      "preconditions": "logged in"}, "not a test case", {"title": "no id"}])
    assert tcs[0]["steps"] == [{"step_no": "1", "action": "open page", "expected_result": ""},
                               {"step_no": "2", "action": "save", "expected_result": "saved"}]
    assert tcs[0]["preconditions"] == ["logged in"]
    assert tcs[1]["tc_id"].startswith("TC-AUTO-") and len(tcs) == 2


# ── exports survive hostile shapes ───────────────────────────────────────────

HOSTILE = [
    ("markup_chars", _data()),
    ("arrow_rupee", _data(sections={"5": {"5.4": {"integrations": [
        {"name": "X", "systems": "ERP → WMS", "description": "Fee ₹ 5, qty ≥ 3"}]}}})),
    ("control_char", _data(sections={"1": {"1.1": {"content": "bad\x0bchar \x00 here"}}})),
    ("str_for_list", _data(sections={"1": {"1.4": {"in_scope": "Whole company", "out_of_scope": "Nothing"}}})),
    ("section_is_string", _data(sections={"1": "just text"})),
    ("steps_are_strings", _data(test_cases=[{"tc_id": "T1", "steps": ["do x", "do y"], "preconditions": "login"}])),
    ("formula", _data(test_cases=[{"tc_id": "T1", "title": '=HYPERLINK("http://evil.example","x")', "steps": []}])),
    ("bare_lt_gt", _data(sections={"1": {"1.1": {"content": "if qty<5 then a<b and c>d </para> <b unclosed"}}})),
    ("huge_cell", _data(sections={"4": {"requirements": [{"id": "FR-1", "title": "t", "description": "word " * 4000}]}})),
    ("empty", {}),
]


@pytest.mark.parametrize("name, data", HOSTILE, ids=[n for n, _ in HOSTILE])
@pytest.mark.parametrize("builder", [build_fdd_pdf, build_fdd_docx, build_fdd_excel], ids=["pdf", "docx", "xlsx"])
def test_every_export_builds_from_hostile_llm_output(tmp_path, builder, name, data):
    path = builder(data, str(tmp_path), "abcdef1234")
    assert (tmp_path / path.split("/")[-1]).stat().st_size > 1000


def test_pdf_keeps_angle_brackets_and_does_not_draw_wrong_glyphs(tmp_path):
    path = build_fdd_pdf(_data(sections={"1": {"1.1": {"content": "if qty<5 then a<b and c>d"}},
                                         "5": {"5.4": {"integrations": [{"name": "X", "systems": "ERP → WMS"}]}}}),
                         str(tmp_path), "abcdef1234")
    text = _pdf_text(path)
    assert "if qty<5 then a<b and c>d" in text
    assert "ERP → WMS" in text or "ERP -> WMS" in text
    assert "ERP fi WMS" not in text        # what Helvetica's missing glyph used to turn the arrow into


def test_pdf_prints_a_rupee_sign_or_its_name_never_a_wrong_character(tmp_path):
    path = build_fdd_pdf(_data(sections={"1": {"1.1": {"content": "Fee ₹ 500"}}}), str(tmp_path), "abcdef1234")
    text = _pdf_text(path)
    assert "Fee ₹ 500" in text or "Fee INR 500" in text


def test_pdf_title_page_shows_the_generation_notes(tmp_path):
    banner = "AUTO-GENERATED. 1 generation note(s): audio.mp3 was not used: it could not be transcribed"
    text = _pdf_text(build_fdd_pdf(_data(generation_banner=banner), str(tmp_path), "abcdef1234"))
    assert "audio.mp3 was not used" in text


def test_docx_one_bullet_for_a_string_and_no_control_characters(tmp_path):
    path = build_fdd_docx(_data(sections={"1": {"1.4": {"in_scope": "Whole company"}, "1.1": {"content": "bad\x0bchar"}}}),
                          str(tmp_path), "abcdef1234")
    doc = Document(path)
    bullets = [p.text for p in doc.paragraphs if p.style.name == "List Bullet"]
    assert "Whole company" in bullets and "W" not in bullets
    assert "badchar" in _docx_text(path)


def test_docx_table_header_row_repeats_across_pages(tmp_path):
    rows = [{"FR ID": f"FR-{i}", "Title": "t", "Description": "d"} for i in range(5)]
    path = build_fdd_docx(_data(sections={"5": {"5.2": {"table": rows}}}), str(tmp_path), "abcdef1234")
    xml = Document(path).element.xml
    assert "w:tblHeader" in xml and "w:cantSplit" in xml


def test_excel_is_formula_safe_has_the_steps_and_sized_rows(tmp_path):
    long_title = "A very long test case title " * 12
    tcs = [{"tc_id": "T1", "title": '=HYPERLINK("http://evil.example","x")', "related_fr_id": "FR-001",
            "steps": ["do x", {"action": "do y", "expected_result": "y done"}], "preconditions": "login",
            "expected_result": long_title}]
    path = build_fdd_excel(_data(test_cases=tcs, rtm={
        "fr_rows": [{"FR ID": "FR-001", "Title": "t", "Test Cases": "T1", "Coverage": "Covered"},
                    {"FR ID": "FR-002", "Title": "u", "Test Cases": "NOT COVERED", "Coverage": "GAP"}],
        "bp_rows": [], "fr_coverage_pct": 50.0, "bp_coverage_pct": 0}), str(tmp_path), "abcdef1234")
    wb = load_workbook(path)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                assert c.data_type != "f", f"{ws.title}!{c.coordinate}"
    ws = wb["Test Cases"]
    assert "HYPERLINK" in ws["B2"].value
    assert "1) do x" in ws["G2"].value and "2) do y  → y done" in ws["G2"].value
    assert ws["F2"].value == "login"
    assert ws.row_dimensions[2].height > 60 and ws.freeze_panes == "A2"
    rtm = wb["Traceability Matrix"]
    assert any(c.value == "GAP" and c.font.bold for row in rtm.iter_rows() for c in row)


def test_excel_empty_sheets_say_why_instead_of_being_blank(tmp_path):
    wb = load_workbook(build_fdd_excel(_data(warnings=["Test case generation failed for requirements FR-001."]),
                                       str(tmp_path), "abcdef1234"))
    assert wb["Test Cases"]["A2"].value.startswith("No test cases were generated")
    assert wb["Business Processes"]["A2"].value.startswith("No business processes")
    assert wb["Notes"]["B2"].value == "Test case generation failed for requirements FR-001."


# ── prompt fitting ───────────────────────────────────────────────────────────

def _big_synthesis():
    return {
        "project_context": "ctx",
        "business_processes": [{"id": f"BP-{i}", "name": f"Process {i}", "description": "d" * 400} for i in range(60)],
        "functional_requirements": [{"id": f"FR-{i}", "title": f"Req {i}", "description": "r" * 400} for i in range(60)],
        "stakeholders": [{"name": f"Person {i}"} for i in range(5)],
        "system_roles": [{"name": "HR Specialist", "description": "does HR"}],
        "integrations": [{"name": "UKG", "systems": "UKG -> Oracle"}],
        "open_questions": [{"id": "OQ-1", "question": "Which calendar?"}],
    }


def test_fit_synthesis_keeps_the_late_categories_instead_of_cutting_the_tail():
    """The old code cut the JSON at 35,000 chars, which removed exactly the categories that come last."""
    text, left_out = gen.fit_synthesis(_big_synthesis(), limit=35000)
    assert len(text) <= 35000
    data = json.loads(text)
    assert data["system_roles"] and data["integrations"] and data["open_questions"] and len(data["stakeholders"]) == 5
    assert left_out and set(left_out) <= {"business_processes", "functional_requirements"}
    assert len(data["functional_requirements"]) + left_out.get("functional_requirements", 0) == 60


def test_fit_synthesis_leaves_a_small_synthesis_alone():
    synth = {"business_processes": [{"id": "BP-1"}], "stakeholders": []}
    text, left_out = gen.fit_synthesis(synth)
    assert json.loads(text) == synth and left_out == {}


# ── traceability ─────────────────────────────────────────────────────────────

def test_rtm_matches_requirement_ids_that_differ_only_in_formatting():
    synthesis = {"functional_requirements": [{"id": "FR-001", "title": "A"}, {"id": "FR-002", "title": "B"}],
                 "business_processes": []}
    tcs = [{"tc_id": "TC-1", "related_fr_id": "FR001"}, {"tc_id": "TC-2", "related_fr_id": "fr 001"},
           {"tc_id": "TC-3", "related_fr_id": ""}]
    rtm = gen.build_traceability_matrix(synthesis, tcs)
    assert rtm["fr_rows"][0]["Test Cases"] == "TC-1, TC-2" and rtm["fr_rows"][0]["Coverage"] == "Covered"
    assert rtm["fr_rows"][1]["Coverage"] == "GAP"          # an empty related id covers nothing
    assert rtm["fr_coverage_pct"] == 50.0


def test_rtm_ignores_malformed_entries():
    rtm = gen.build_traceability_matrix({"functional_requirements": ["junk", {"id": "FR-1"}], "business_processes": [None]},
                                        ["junk", {"tc_id": "T", "related_fr_id": "FR-1"}])
    assert [r["Coverage"] for r in rtm["fr_rows"]] == ["Covered"]


# ── source-file handling ─────────────────────────────────────────────────────

def test_image_with_a_text_only_provider_is_skipped_not_passed_on_as_content(tmp_path):
    img = tmp_path / "a.png"
    img.write_bytes(b"\x89PNG....")
    out = gen.extract_file_content(str(img), "a.png", None, "groq", "m")
    assert out["status"] == "skipped" and out["extracted_content"] == "" and "vision-capable" in out["error"]


def test_failed_audio_leaves_no_placeholder_text_and_a_clear_reason(tmp_path, monkeypatch):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"ID3")
    monkeypatch.setattr(gen, "_transcribe_audio", lambda p: (_ for _ in ()).throw(RuntimeError("no key")))
    out = gen.extract_file_content(str(audio), "call.mp3", None, "anthropic", "m")
    assert out["status"] == "skipped" and out["extracted_content"] == ""
    assert "transcribed" in out["error"] and "no key" not in out["error"]


def test_synthesis_ignores_skipped_files_and_its_error_names_the_reasons():
    extracted = [{"filename": "call.mp3", "file_type": "MP3", "extracted_content": "", "status": "skipped",
                  "error": "The audio could not be transcribed"},
                 {"filename": "x.xyz", "file_type": "XYZ", "extracted_content": "[Unsupported]", "status": "skipped",
                  "error": "Unsupported file type: .xyz"}]
    with pytest.raises(ValueError) as exc:
        gen.synthesize_content(None, "anthropic", "m", extracted)
    assert "call.mp3: The audio could not be transcribed" in str(exc.value)


# ── end-to-end with a scripted model ─────────────────────────────────────────

def _sections_reply():
    return {
        "1": {"title": "Document Control", "confidence": "HIGH", "1.1": {"title": "Info", "content": "Doc"},
              "1.4": {"title": "Scope", "in_scope": "Everything", "out_of_scope": []}},
        "2": {"title": "Executive Summary", "confidence": "HIGH", "2.1": {"title": "Overview", "content": "Over"}},
        # sections 3, 4, 5, 6, 7, 9, 10, 11, 13 missing: the reply was cut off at the token limit
    }


def _scripted_call_ai(client, provider, model, system, prompt, max_tokens=4096, **kw):
    if "extract ONLY these categories: project_context" in prompt:
        return json.dumps({"project_context": "Pay", "primary_module": "Payables",
                           "business_processes": [{"id": "BP-001", "name": "Invoice approval", "steps": "one step only",
                                                   "exceptions": ["Over limit"]}],
                           "functional_requirements": [{"id": f"FR-{i:03d}", "title": f"Req {i}"} for i in range(1, 8)],
                           "key_design_considerations": [], "design_decisions": []})
    if "extract ONLY these categories: stakeholders" in prompt:
        return json.dumps({"stakeholders": [{"name": "Dee"}], "system_roles": "AP Clerk", "integrations": [
            {"name": "UKG", "systems": "UKG -> Oracle"}], "open_questions": [], "action_items": [],
            "functional_extensions": [], "glossary_terms": [], "data_requirements": []})
    if "generate FDD sections 1" in prompt:
        return json.dumps(_sections_reply())
    if "Generate unit test cases for these functional requirements" in prompt:
        if "FR-006" in prompt:                        # the second batch fails
            raise RuntimeError("provider exploded")
        return json.dumps([{"tc_id": "TC-FR001-01", "title": "ok", "related_fr_id": "FR001", "test_type": "Positive",
                            "steps": ["open", "save"]}])
    if "integration test cases" in prompt:
        return json.dumps([{"tc_id": "TC-INT01-01", "title": "int", "related_fr_id": "", "test_type": "Positive"}])
    if "edge-case test case" in prompt:
        return "this is not json at all"
    raise AssertionError("unexpected prompt: " + prompt[:80])


def test_generate_fdd_reports_what_went_wrong_and_still_returns_a_complete_document(tmp_path, monkeypatch):
    monkeypatch.setattr(gen, "call_ai", _scripted_call_ai)
    monkeypatch.setattr("core.test_generator.call_ai", _scripted_call_ai)
    monkeypatch.setattr("core.test_generator.time.sleep", lambda s: None)
    import core.knowledge_service as ks
    monkeypatch.setattr(ks, "get_context", lambda **k: (_ for _ in ()).throw(RuntimeError("no KG in tests")))

    src = tmp_path / "notes.txt"
    src.write_text("Invoices over the limit need CFO approval. " * 20)
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"ID3")
    monkeypatch.setattr(gen, "_transcribe_audio", lambda p: (_ for _ in ()).throw(RuntimeError("no key")))

    result = gen.generate_fdd(None, "anthropic", "m",
                              [{"filename": "notes.txt", "path": str(src)}, {"filename": "call.mp3", "path": str(audio)}],
                              {"project_name": "Acme"})
    warnings = result["warnings"]
    text = " | ".join(warnings)
    assert "call.mp3 was not used" in text
    assert "did not return these sections" in text and "3. Business Process Overview" in text
    assert "Test case generation failed for requirements FR-006" in text
    assert "Edge-case test generation" in text
    assert result["stats"]["warnings_count"] == len(warnings)
    assert "generation note(s)" in result["generation_banner"]
    # Shape drift in the model's answers was repaired rather than crashing a later stage.
    assert result["synthesis"]["system_roles"] == [] or isinstance(result["synthesis"]["system_roles"], list)
    assert result["synthesis"]["business_processes"][0]["steps"] == ["one step only"]
    # FR001 (no dash) in the model's test case still covers FR-001 in the traceability matrix.
    assert result["rtm"]["fr_rows"][0]["Coverage"] == "Covered" and result["rtm"]["fr_rows"][5]["Coverage"] == "GAP"
    # All three documents can be built from this partial result.
    for builder in (build_fdd_pdf, build_fdd_docx, build_fdd_excel):
        builder(result, str(tmp_path), "jobjobjob")


def test_too_many_requirements_are_capped_and_the_cap_is_reported(monkeypatch):
    seen = []

    def count_calls(client, provider, model, system, prompt, max_tokens=4096, **kw):
        seen.append(1)
        return "[]"

    monkeypatch.setattr(gen, "call_ai", count_calls)
    issues = []
    reqs = [{"id": f"FR-{i}", "title": "t"} for i in range(100)]
    gen.generate_test_cases_section(None, "anthropic", "m", {"functional_requirements": reqs}, issues=issues)
    assert len(seen) == gen._MAX_FRS_FOR_TEST_CASES // gen._FR_TC_BATCH_SIZE
    assert issues and "first 60 of 100" in issues[0]


# ── routes ───────────────────────────────────────────────────────────────────

def _client_post(path, files, data=None):
    import httpx
    from app import app, get_current_user

    from core.auth import create_access_token

    app.dependency_overrides[get_current_user] = lambda: {"id": 1, "email": "t@example.com", "role": "user"}
    # The route's own auth is overridden above, but the pre-auth request guard (core/request_guard.py) refuses
    # multipart bodies that do not carry a valid session token, before routing - so send a real one.
    headers = {"Authorization": f"Bearer {create_access_token(1, 't@example.com')}"}
    try:
        async def go():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
                return await c.post(path, files=files, data=data or {}, headers=headers)
        return asyncio.run(go())
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_rejected_upload_leaves_no_temp_files_behind(tmp_path, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(app_module, "FDD_MAX_FILE_SIZE_MB", 1)

    async def fake_key(api_key, provider, user_id):
        return "k"

    monkeypatch.setattr(app_module, "_resolve_api_key", fake_key)
    files = [("files", ("a.txt", b"fine content", "text/plain")),
             ("files", ("b.txt", b"x" * (2 * 1024 * 1024), "text/plain"))]       # second file is too large
    resp = _client_post("/fdd/generate", files, {"provider": "anthropic"})
    assert resp.status_code == 413
    assert list(tmp_path.iterdir()) == [], "the first file was left on disk"


def test_too_many_files_are_refused(monkeypatch):
    import app as app_module

    async def fake_key(api_key, provider, user_id):
        return "k"

    monkeypatch.setattr(app_module, "_resolve_api_key", fake_key)
    files = [("files", (f"f{i}.txt", b"x", "text/plain")) for i in range(app_module.FDD_MAX_FILES + 1)]
    resp = _client_post("/fdd/generate", files, {"provider": "anthropic"})
    assert resp.status_code == 422 and "Too many files" in resp.json()["detail"]
