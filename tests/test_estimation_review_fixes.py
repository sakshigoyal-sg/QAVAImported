"""Estimation engine + workbook: validated inputs, consistent breakdowns, derived (not retyped) notes."""
import pytest
from openpyxl import load_workbook

from core import estimation_engine as eng
from core.estimation_engine import EstimationInputError, calculate_estimation
from core.estimation_output_builder import build_estimation_excel

SCOPE = {"Source to Pay": ["Purchasing", "Payables"], "Record to Report": ["Financial Control"]}


# ── input validation ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("kwargs, fragment", [
    ({"coverage": "critical"}, "coverage"),
    ({"team_experience": "guru"}, "team_experience"),
    ({"sme_availability": "sometimes"}, "sme_availability"),
    ({"oic_flows": -1}, "oic_flows"),
    ({"fbdi_objects": -3}, "fbdi_objects"),
    ({"uat_cycles": 0}, "uat_cycles"),
    ({"uat_personas": 0}, "uat_personas"),
    ({"manual_script_count": -5}, "manual_script_count"),
    ({"oic_flows": 5.5}, "oic_flows"),
    ({"oic_flows": True}, "oic_flows"),
])
def test_invalid_options_are_rejected_not_silently_defaulted(kwargs, fragment):
    with pytest.raises(EstimationInputError, match=fragment):
        calculate_estimation({"Source to Pay": ["Purchasing"]}, ["sit", "uat"], **kwargs)


def test_unknown_scope_is_rejected_instead_of_counting_zero_scripts():
    with pytest.raises(EstimationInputError, match="not a known L1"):
        calculate_estimation({"Source to Pay": ["Nope"]}, ["sit"])
    with pytest.raises(EstimationInputError, match="not a known L0"):
        calculate_estimation({"Nonsense": ["Purchasing"]}, ["sit"])


def test_string_instead_of_list_is_rejected_not_iterated_per_character():
    with pytest.raises(EstimationInputError, match="must be a list"):
        calculate_estimation({"Source to Pay": "Purchasing"}, ["sit"])


def test_empty_scope_and_bad_phases_are_rejected():
    with pytest.raises(EstimationInputError):
        calculate_estimation({}, ["sit"])
    with pytest.raises(EstimationInputError):
        calculate_estimation({"Source to Pay": []}, ["sit"])
    with pytest.raises(EstimationInputError):
        calculate_estimation({"Source to Pay": ["Purchasing"]}, [])
    with pytest.raises(EstimationInputError, match="Unknown phase"):
        calculate_estimation({"Source to Pay": ["Purchasing"]}, ["sit", "uatt"])


def test_duplicate_l1_and_phase_order_are_normalised():
    r = calculate_estimation({"Source to Pay": ["Purchasing", "Purchasing"]}, ["uat", "sit", "sit"])
    assert [row["l1"] for row in r["sit"]["l1_breakdown"]] == ["Purchasing"]
    assert r["combined"]["phases"] == ["sit", "uat"]


# ── breakdowns add up ────────────────────────────────────────────────────────

def test_l1_script_rows_sum_to_core_scripts():
    r = calculate_estimation(SCOPE, ["sit"])
    assert sum(x["scripts"] for x in r["sit"]["l1_breakdown"]) == r["sit"]["core_scripts"]


@pytest.mark.parametrize("manual", [1, 7, 100, 333, 1001])
def test_manual_override_is_allocated_exactly(manual):
    r = calculate_estimation(SCOPE, ["sit"], manual_script_count=manual)
    assert r["sit"]["core_scripts"] == manual
    assert sum(x["scripts"] for x in r["sit"]["l1_breakdown"]) == manual
    assert r["combined"]["script_count_mode"] == "manual"


def test_e2e_l1_rows_sum_to_core_scenarios():
    r = calculate_estimation(SCOPE, ["sit", "e2e"], oic_flows=7)
    e2e = r["e2e"]
    assert sum(x["scenarios"] for x in e2e["l1_detail"]) == e2e["core_scenarios"]
    assert e2e["core_scenarios"] + e2e["integration_scenarios"] == e2e["scenarios"]


def test_team_composition_adds_up_to_team_size_even_when_capped():
    # Big scope + data chains: analysts would exceed the 8-person cap.
    scope = {"Source to Pay": ["Purchasing", "Payables", "Sourcing"],
             "Record to Report": ["Financial Control"], "Order to Cash": ["Order Fulfillment", "Receivables"],
             "Hire to Retire": ["Employee Lifecycle", "Rewards Lifecycle"]}
    r = calculate_estimation(scope, ["sit", "e2e", "uat"], oic_flows=40, fbdi_objects=20)
    team = r["combined"]["team_composition"]
    assert sum(t["count"] for t in team) == r["combined"]["team_size"] <= eng.MAX_TEAM_SIZE
    assert any(t["role"] == "Data Specialist" for t in team)


def test_same_inputs_give_identical_results():
    a = calculate_estimation(SCOPE, ["sit", "e2e", "uat"], oic_flows=3)
    b = calculate_estimation(SCOPE, ["sit", "e2e", "uat"], oic_flows=3)
    assert a == b


def test_phase_totals_match_the_combined_total():
    r = calculate_estimation(SCOPE, ["sit", "e2e", "uat"])
    assert r["combined"]["total_days"] == pytest.approx(
        r["sit"]["total_days"] + r["e2e"]["total_days"] + r["uat"]["total_days"], abs=0.11)


def test_result_carries_the_assumptions_it_used():
    r = calculate_estimation(SCOPE, ["sit"], ai_assisted=False, team_experience="new", coverage="critical_path")
    a = r["assumptions"]
    assert a["write_mins_per_script"] == eng.WRITE_MINS_MANUAL and a["write_mode"] == "Manual"
    assert a["experience_multiplier"] == eng.EXPERIENCE_MULTIPLIERS["new"]
    assert a["coverage_multiplier"] == eng.COVERAGE_MULTIPLIERS["critical_path"]
    assert r["inputs"]["manual_script_count"] == 0
    assert r["combined"]["ai_saving_vs_manual_percent"] == 0


def test_uat_exposes_facilitation_days_that_reconcile_with_your_effort():
    u = calculate_estimation(SCOPE, ["uat"])["uat"]
    parts = u["write_days"] + u["adapt_days"] + u["data_id_days"] + u["facilitation_days"] + u["signoff_days"]
    assert u["your_effort_days"] == pytest.approx(parts, abs=0.11)


# ── recalculation for export ─────────────────────────────────────────────────

def test_recalculate_from_result_matches_the_original():
    first = calculate_estimation(SCOPE, ["sit", "e2e", "uat"], oic_flows=2, manual_script_count=250, uat_cycles=2)
    assert eng.recalculate_from_result(first) == first


def test_recalculate_ignores_tampered_figures_and_needs_inputs():
    first = calculate_estimation(SCOPE, ["sit"])
    first["combined"]["total_days"] = 1
    first["sit"]["total_days"] = 1
    again = eng.recalculate_from_result(first)
    assert again["sit"]["total_days"] > 1
    with pytest.raises(EstimationInputError, match="inputs"):
        eng.recalculate_from_result({"combined": {}, "sit": {}})
    with pytest.raises(EstimationInputError):
        eng.recalculate_from_result("not a dict")


# ── workbook ─────────────────────────────────────────────────────────────────

def _texts(path):
    wb = load_workbook(path)
    out = {}
    for ws in wb.worksheets:
        out[ws.title] = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
    return wb, out


def test_workbook_labels_follow_manual_vs_ai_authoring(tmp_path):
    manual = calculate_estimation(SCOPE, ["sit"], ai_assisted=False)
    wb, texts = _texts(build_estimation_excel(manual, str(tmp_path)))
    sit = " | ".join(texts["SIT"])
    assert "Script Writing (Manual)" in sit and "55 min per script" in sit
    assert "AI generates" not in sit and "Script Generation (AI)" not in sit

    ai = calculate_estimation(SCOPE, ["sit"], ai_assisted=True)
    _, texts = _texts(build_estimation_excel(ai, str(tmp_path)))
    sit = " | ".join(texts["SIT"])
    assert "Script Writing (AI-assisted)" in sit and "2 min per script" in sit


def test_workbook_notes_reflect_experience_and_have_an_assumptions_sheet(tmp_path):
    r = calculate_estimation(SCOPE, ["sit", "e2e", "uat"], team_experience="new", sme_availability="poor")
    wb, texts = _texts(build_estimation_excel(r, str(tmp_path)))
    assert wb.sheetnames == ["Summary", "SIT", "E2E", "UAT", "Data Chains", "Assumptions"]
    assert "team-experience factor 1.3" in " | ".join(texts["SIT"])
    assert "SME availability factor 2.2" in " | ".join(texts["UAT"])
    assumptions = " | ".join(texts["Assumptions"])
    assert "planning benchmarks" in assumptions


def test_workbook_ai_saving_is_labelled_as_authoring_only(tmp_path):
    r = calculate_estimation(SCOPE, ["sit"])
    _, texts = _texts(build_estimation_excel(r, str(tmp_path)))
    summary = " | ".join(texts["Summary"])
    assert "AI saving on script-writing time" in summary and "authoring only" in summary
    assert "AI saving vs manual" not in summary


def test_workbook_is_formula_safe_and_has_freeze_panes(tmp_path):
    r = calculate_estimation(SCOPE, ["sit", "e2e", "uat"])
    path = build_estimation_excel(r, str(tmp_path))
    wb = load_workbook(path)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                assert c.data_type != "f", f"unexpected formula at {ws.title}!{c.coordinate}"
    assert wb["SIT"].freeze_panes == "A2"
    assert wb["SIT"].page_setup.orientation == "landscape"


def test_workbook_neutralises_formula_text_from_the_payload(tmp_path):
    r = calculate_estimation(SCOPE, ["sit"])
    r["sit"]["l1_breakdown"][0]["l1"] = '=HYPERLINK("http://evil.example","x")'
    path = build_estimation_excel(r, str(tmp_path))
    ws = load_workbook(path)["SIT"]
    cells = [c for row in ws.iter_rows() for c in row if isinstance(c.value, str) and "HYPERLINK" in c.value]
    assert cells and all(c.data_type != "f" for c in cells)


def test_workbook_survives_a_result_from_an_older_engine(tmp_path):
    r = calculate_estimation(SCOPE, ["sit", "e2e", "uat"])
    for key in ("assumptions",):
        r.pop(key)
    r["uat"].pop("facilitation_days")
    r["e2e"].pop("core_scenarios")
    path = build_estimation_excel(r, str(tmp_path))
    ws = load_workbook(path)["UAT"]
    facil = [row for row in ws.iter_rows(values_only=True) if row[0] == "Test Facilitation"][0]
    assert facil[2] == pytest.approx(r["uat"]["exec_days"] * eng.UAT_FACILITATION, abs=0.11)
