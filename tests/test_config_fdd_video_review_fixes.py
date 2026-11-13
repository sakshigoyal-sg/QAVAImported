"""Review-pass fixes for Configuration Review and the Config Workbook review route.

Per-area companions: test_estimation_review_fixes.py, test_fdd_review_fixes.py,
test_video_review_fixes.py, test_readiness_review_fixes.py.
"""
import asyncio
import copy
import io
from datetime import date

import pytest
from openpyxl import Workbook, load_workbook

import app
from core import configuration_review as cr

BUS = [
    {"code": "US01", "name": "US Operations", "country": "US", "country_name": "United States", "currency": "USD"},
    {"code": "DE01", "name": "Germany Operations", "country": "DE", "country_name": "Germany", "currency": "EUR"},
    {"code": "IN01", "name": "India Operations", "country": "IN", "country_name": "India", "currency": "INR"},
]


def make_dataset(*items, columns=None):
    return {"reference_bu": "US01", "business_units": copy.deepcopy(BUS), "items": list(items),
            "comparison_columns": columns or []}


def item(**kw):
    base = {"id": "X1", "category": "Financials", "name": "Thing", "reference_value": "A",
            "bu_values": {"US01": "A", "DE01": "A", "IN01": "A"}}
    base.update(kw)
    return base


def row(dataset, bu="DE01", item_id=None, reference="US01"):
    review = cr.analyze(dataset, reference, [bu])
    rows = [r for r in review["results"] if item_id is None or r["item_id"] == item_id]
    assert len(rows) == 1
    return rows[0]


# ── target vs actual (Fusion readback) ───────────────────────────────────────

def test_a_name_that_only_starts_like_a_date_is_not_a_date():
    """"2026-01-15-Dept A" and "2026-01-15-Dept B" used to both normalise to 2026-01-15 and PASS."""
    out = cr.compare_target_to_actual({"Name": "2026-01-15-Dept A"}, {"DepartmentName": "2026-01-15-Dept B"})
    assert out[0]["status"] == "FAIL"


@pytest.mark.parametrize("target, actual", [
    ("2026-01-15", "2026-01-15T00:00:00.000+00:00"),
    ("2026-01-15", "2026/01/15"),
    ("2026-01-15", "2026-01-15 00:00:00"),
    ("Finance  Ops", "finance ops"),
])
def test_real_dates_and_case_whitespace_still_match(target, actual):
    out = cr.compare_target_to_actual({"EffectiveStartDate": target}, {"EffectiveStartDate": actual})
    assert out[0]["status"] == "PASS"


def test_a_different_date_fails():
    out = cr.compare_target_to_actual({"EffectiveStartDate": "2026-01-15"}, {"effectiveStartDate": "2026-01-16T00:00:00Z"})
    assert out[0]["status"] == "FAIL"


def test_numbered_fields_are_not_collapsed_into_one():
    """Level1 / Level2 both flattened to 'level' (last one won), so Level1 compared against Level2's value."""
    out = cr.compare_target_to_actual({"Level1": "A", "Level2": "B"}, {"Level1": "A", "Level2": "B"})
    assert [o["status"] for o in out] == ["PASS", "PASS"]
    out = cr.compare_target_to_actual({"Level1": "A"}, {"Level2": "B"})
    assert out[0]["status"] == "NEEDS_MANUAL_VALIDATION"


def test_missing_record_and_missing_field():
    assert cr.compare_target_to_actual({"Name": "X"}, None)[0]["status"] == "FAIL"
    assert cr.compare_target_to_actual({"Name": "X"}, {"Other": 1})[0]["status"] == "NEEDS_MANUAL_VALIDATION"


# ── value equality ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("a, b, same", [
    ("30", "30.0", True), ("Net 30", "net  30", True), ("1,000", "1000", True), ("5%", "5 %", False),
    ("007", "7", False), ("001", "1", False), ("1,5", "15", False), ("Enabled", "Disabled", False),
    ("nan", "nan", True), (30, "30", True),
])
def test_value_equality(a, b, same):
    assert cr._same(a, b) is same


def test_numeric_formatting_difference_is_not_a_finding():
    ds = make_dataset(item(reference_value="30", bu_values={"US01": "30", "DE01": "30.0"}))
    assert row(ds)["status"] == cr.MATCH


def test_identifier_with_leading_zeros_is_still_a_difference():
    ds = make_dataset(item(reference_value="001", bu_values={"US01": "001", "DE01": "1"}))
    assert row(ds)["status"] == cr.REVIEW_RECOMMENDED


# ── approved exceptions ──────────────────────────────────────────────────────

def _exception_item(**exc):
    base = {"id": "EX-1", "bu": "DE01", "value": "5%", "reason": "Indexed pricing.", "approved_by": "Controller",
            "approved_on": "2026-03-12"}
    base.update(exc)
    return item(reference_value="2%", bu_values={"US01": "2%", "DE01": "5%"}, approved_exceptions=[base])


def test_approved_exception_explains_the_difference():
    r = row(make_dataset(_exception_item()))
    assert r["status"] == cr.EXPECTED_DIFFERENCE and r["rule_source"] == cr.SOURCE_EXCEPTION


def test_an_expired_exception_no_longer_explains_the_difference():
    ds = make_dataset(_exception_item(expires_on="2026-06-30"))
    r = cr.classify(ds["items"][0], ds["business_units"][1], "US01", today=date(2026, 11, 4))
    assert r["status"] == cr.REVIEW_RECOMMENDED
    assert "expired on 2026-06-30" in r["reason"]
    # ... and it still applies on the day before it expires.
    r = cr.classify(ds["items"][0], ds["business_units"][1], "US01", today=date(2026, 6, 30))
    assert r["status"] == cr.EXPECTED_DIFFERENCE


def test_an_exception_for_another_business_unit_or_value_does_not_apply():
    ds = make_dataset(_exception_item(bu="IN01"))
    assert row(ds)["status"] == cr.REVIEW_RECOMMENDED
    ds = make_dataset(_exception_item(value="9%"))
    r = row(ds)
    assert r["status"] == cr.REVIEW_RECOMMENDED and "no longer matches" in r["reason"]


def test_unreadable_expiry_date_is_a_dataset_error():
    with pytest.raises(cr.ReviewError, match="expires_on"):
        cr.validate_dataset(make_dataset(_exception_item(expires_on="next spring")))


# ── country rules / wording ──────────────────────────────────────────────────

def test_country_rule_violation_reads_actionably():
    ds = make_dataset(item(
        reference_value="US Sales Tax", bu_values={"US01": "US Sales Tax", "DE01": "US Sales Tax"},
        country_rules={"DE": {"expected": ["Germany VAT"], "on_violation": "POTENTIAL_ISSUE", "reason": "Germany uses VAT."}}))
    r = row(ds)
    assert r["status"] == cr.POTENTIAL_ISSUE
    assert "DE01 (Germany) is expected to use Germany VAT for Thing, but it is set to US Sales Tax." in r["reason"]
    assert r["recommended_action"]


def test_control_rule_text_without_a_full_stop_does_not_run_into_the_next_sentence():
    ds = make_dataset(item(
        reference_value="Enabled", bu_values={"US01": "Enabled", "DE01": "Disabled"},
        business_rule={"id": "BR-1", "text": "Approval must stay enabled", "enforcement": "control"}))
    r = row(ds)
    assert "Approval must stay enabled. DE01 is set to Disabled" in r["reason"]


def test_a_bare_string_for_expected_is_one_value_not_a_list_of_characters():
    ds = make_dataset(item(reference_value="VAT", bu_values={"US01": "VAT", "DE01": "EUR"},
                           country_rules={"DE": {"expected": ["EUR"], "status": cr.EXPECTED_DIFFERENCE}}))
    ds["items"][0]["country_rules"]["DE"]["expected"] = "EUR"   # bypass load-time validation
    review = cr.classify(ds["items"][0], ds["business_units"][1], "US01")
    assert review["status"] == cr.EXPECTED_DIFFERENCE


@pytest.mark.parametrize("bad_rule, fragment", [
    ({"DE": {"expected": "EUR"}}, "non-empty 'expected' list"),
    ({"DE": {"expected": []}}, "non-empty 'expected' list"),
    ({"DE": {"expected": ["EUR"], "on_violation": "WORSE"}}, "unknown on_violation"),
    ({"DE": "EUR"}, "non-empty 'expected' list"),
])
def test_malformed_country_rules_fail_at_load_not_at_run_time(bad_rule, fragment):
    with pytest.raises(cr.ReviewError, match=fragment):
        cr.validate_dataset(make_dataset(item(country_rules=bad_rule)))


def test_malformed_business_rule_and_exceptions_are_rejected():
    with pytest.raises(cr.ReviewError, match="business_rule needs"):
        cr.validate_dataset(make_dataset(item(business_rule={"text": "no id"})))
    with pytest.raises(cr.ReviewError, match="enforcement"):
        cr.validate_dataset(make_dataset(item(business_rule={"id": "B", "text": "t", "enforcement": "strict"})))
    with pytest.raises(cr.ReviewError, match="approved exception"):
        cr.validate_dataset(make_dataset(item(approved_exceptions=[{"value": "x"}])))


def test_the_committed_demo_dataset_still_validates():
    dataset = cr.load_project_dataset(685)
    assert dataset and len(dataset["items"]) >= 10


# ── business unit with nothing to check ──────────────────────────────────────

def test_a_business_unit_no_check_applied_to_is_not_called_aligned():
    ds = make_dataset(
        item(id="T1", applies_to_countries=["DE"], reference_value="Registered", bu_values={"DE01": "Registered"}))
    review = cr.analyze(ds, "US01", ["DE01", "IN01"])
    overall = {b["code"]: b["overall"] for b in review["summary"]["per_bu"]}
    assert overall == {"DE01": "Aligned", "IN01": "Not assessed"}
    assert not any(h["tone"] == "aligned" for h in review["summary"]["headline"])
    assert any("IN01" in h["text"] for h in review["summary"]["headline"])
    table_rows = {r["code"]: r["overall"] for r in review["summary"]["comparison"]["rows"]}
    assert table_rows["IN01"] == "Not assessed"


# ── a different reference business unit ──────────────────────────────────────

def test_rebased_comparison_says_when_the_new_reference_has_no_value():
    ds = make_dataset(
        item(id="A", reference_value="X", bu_values={"US01": "X", "DE01": "Y", "IN01": "Z"}),
        item(id="B", reference_value="Q", bu_values={"US01": "Q", "DE01": "R"}))
    r = row(ds, "DE01", "B", reference="IN01")
    assert r["status"] == cr.REVIEW_RECOMMENDED
    assert "IN01 has no value for this item" in r["reason"] and "(Q)" in r["reason"]
    # The item the new reference does have a value for is compared against that value.
    a = row(ds, "DE01", "A", reference="IN01")
    assert a["reference_value"] == "Z" and "no value for this item" not in a["reason"]


# ── export ───────────────────────────────────────────────────────────────────

def test_report_workbook_is_formula_safe_and_carries_why_it_matters():
    ds = make_dataset(item(
        name='=HYPERLINK("http://evil.example","Open")', reference_value="Enabled",
        bu_values={"US01": "Enabled", "DE01": "=cmd|' /C calc'!A0"}, why_it_matters="Controls spend."))
    review = cr.analyze(ds, "US01", ["DE01"])
    project = '=HYPERLINK("http://evil.example","Acme")'
    wb = load_workbook(io.BytesIO(cr.build_report_xlsx(review, project)))
    findings = wb["Findings"]
    header = [c.value for c in findings[1]]
    assert "Why it matters" in header and "Recommended action" in header
    for ws in wb.worksheets:
        for r in ws.iter_rows():
            for c in r:
                assert c.data_type != "f", f"{ws.title}!{c.coordinate} is a formula"
    texts = [str(c.value) for r in findings.iter_rows() for c in r if c.value]
    assert any("HYPERLINK" in t for t in texts)          # preserved as inert text, not dropped
    assert any("Controls spend." in t for t in texts)
    assert wb["Summary"]["B2"].value == project            # project name kept verbatim, as text


def test_unreadable_dataset_message_does_not_leak_the_server_path(monkeypatch, tmp_path):
    monkeypatch.setattr(cr, "DATA_DIR", tmp_path)
    (tmp_path / "project_7.json").write_text("{not json")
    with pytest.raises(cr.ReviewError) as exc:
        cr.load_project_dataset(7)
    assert str(tmp_path) not in str(exc.value) and "project_7" not in str(exc.value)


# ── routes ───────────────────────────────────────────────────────────────────

@pytest.fixture
def routes(monkeypatch):
    async def fake_project(pid, _user):
        return {"id": pid, "name": "Demo project"} if pid in (685, 12) else None

    monkeypatch.setattr(app._db, "get_project_for_user", fake_project)
    return lambda coro: asyncio.run(coro)


def test_broken_dataset_is_a_server_error_with_a_safe_message(routes, monkeypatch, tmp_path):
    monkeypatch.setattr(cr, "DATA_DIR", tmp_path)
    (tmp_path / "project_685.json").write_text("{broken")
    with pytest.raises(app.HTTPException) as exc:
        routes(app.configuration_review_run(
            685, app.ConfigurationReviewRequest(reference="US01", compare=["DE01"]), {"id": 1}))
    assert exc.value.status_code == 500 and str(tmp_path) not in str(exc.value.detail)


def _xlsx_bytes():
    wb = Workbook()
    wb.active["A1"] = "x"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_review_config_refuses_a_project_the_caller_cannot_see_before_writing_anything(routes, monkeypatch):
    """The compact summary used to be saved into ANY project's Release Assurance record before
    the visibility check ran."""
    import core.project_config as pc
    from starlette.datastructures import UploadFile

    saved = []
    monkeypatch.setattr(pc, "save_presentation_config", lambda pid, cfg: saved.append((pid, cfg)))
    upload = UploadFile(file=io.BytesIO(_xlsx_bytes()), filename="Config.xlsx")
    with pytest.raises(app.HTTPException) as exc:
        routes(app.review_config_workbook(
            file=upload, previous_file=None, module="", oracle_release="26C", release_notes="",
            generate_tests="false", project_id=999, current_user={"id": 1}))
    assert exc.value.status_code == 404
    assert saved == []


def test_review_config_error_text_never_reaches_the_response(routes, monkeypatch, tmp_path):
    """excel_error / word_error used to carry '<ExceptionType>: <message>'."""
    import json
    from starlette.datastructures import UploadFile

    def boom(*a, **k):
        raise RuntimeError("secret path /srv/outputs/x")

    monkeypatch.setattr(app, "build_config_excel", boom)
    monkeypatch.setattr(app, "build_config_word", boom)
    monkeypatch.setattr(app, "OUTPUT_DIR", tmp_path)
    wb = Workbook()
    ws = wb.active
    ws.title = "Configuration"
    ws.append(["Parameter", "Value"])
    ws.append(["Ledger Currency", "USD"])
    buf = io.BytesIO()
    wb.save(buf)
    upload = UploadFile(file=io.BytesIO(buf.getvalue()), filename="Config.xlsx")
    resp = routes(app.review_config_workbook(
        file=upload, previous_file=None, module="Financials", oracle_release="26C", release_notes="",
        generate_tests="false", project_id=None, current_user={"id": 1}))
    payload = json.loads(resp.body)
    assert payload["excel_error"] and payload["word_error"]
    assert "secret path" not in payload["excel_error"] and "RuntimeError" not in payload["word_error"]


# ── Config Workbook Review outputs (core/config_output_builder.py) ───────────

def _config_inputs(n_cases=60):
    workbook_data = {
        "module_detected": "Financials", "filename": '=cmd|" /C calc"!A0.xlsx', "sheet_names": ["Configuration"],
        "config_items": [
            {"sheet": "Ledger\x0b", "parameter": "Primary Ledger", "value": '=HYPERLINK("http://evil.example","x")',
             "status": "Configured", "notes": "n " * 300, "is_tbd": False, "is_high_risk": True},
            {"sheet": "Tax", "parameter": "Tax Regime", "value": "", "is_tbd": True, "is_high_risk": True},
        ],
    }
    validation = {"completeness_score": 50, "status": "WARNING", "total_items": 2, "configured_items": 1, "tbd_count": 1,
                  "high_risk_tbd_count": 1, "issues": ["A long issue sentence. " * 40],
                  "missing_mandatory_fields": ["Tax Regime"],
                  "high_risk_tbd_items": [{"parameter": "Tax Regime", "sheet": "Tax"}]}
    test_cases = [{"tc_id": f"T{i}", "tc_name": f"Case {i}", "module": "Financials", "sub_module": "Tax",
                   "test_type": "Positive", "priority": "Critical", "objective": "Check\x00 it",
                   "preconditions": ["logged in", "role assigned"],
                   "steps": ["a stray string", {"step_no": 1, "action": "Open page " * 40, "expected": "Page opens"}],
                   "expected_result": "ok", "source": "CONFIG CHANGE"} for i in range(n_cases)]
    impact = {"overall_risk_level": "HIGH",
              "impacted_areas": [{"area": "Tax", "severity": "HIGH", "test_focus": "RETEST " + "x " * 120,
                                  "driven_by": ["Tax Regime"]}],
              "tbd_risks": [{"parameter": f"P{i}", "sheet": "S", "note": "n"} for i in range(14)],
              "recommendations": ["Do the thing " * 30]}
    return workbook_data, validation, test_cases, impact


def test_config_excel_survives_hostile_values_and_is_formula_safe(tmp_path):
    from core.config_output_builder import build_config_excel
    path = build_config_excel(*_config_inputs(), str(tmp_path))
    wb = load_workbook(path)
    for ws in wb.worksheets:
        for r in ws.iter_rows():
            for c in r:
                assert c.data_type != "f", f"{ws.title}!{c.coordinate}"
    items = wb["Config Items"]
    assert items["B2"].value == "Primary Ledger" and items["A2"].value == "Ledger"      # control char removed
    assert "HYPERLINK" in items["C2"].value
    assert items.row_dimensions[2].height > 60, "a 600-character note must not be clipped to one line"
    cases = wb["Config Test Cases"]
    assert cases.row_dimensions[2].height > 60
    assert cases["I2"].value == "logged in; role assigned"                              # list -> text, not a crash
    assert cases.page_setup.orientation == "landscape"


def test_config_word_survives_hostile_values_and_says_when_it_truncates(tmp_path):
    from docx import Document
    from core.config_output_builder import build_config_word
    path = build_config_word(*_config_inputs(), str(tmp_path))
    doc = Document(path)
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "The first 50 of 60 test cases are listed here" in text
    assert "and 4 more TBD item(s)" in text
    assert "\x00" not in text
