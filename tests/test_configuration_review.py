"""Configuration Review engine: different must not mean wrong."""
import copy

import pytest

from core import configuration_review as cr

BUS = [
    {"code": "US01", "name": "US Operations", "country": "US", "country_name": "United States", "currency": "USD"},
    {"code": "DE01", "name": "Germany Operations", "country": "DE", "country_name": "Germany", "currency": "EUR"},
    {"code": "IN01", "name": "India Operations", "country": "IN", "country_name": "India", "currency": "INR"},
]


def make_dataset(*items):
    return {"reference_bu": "US01", "business_units": copy.deepcopy(BUS), "items": list(items),
            "comparison_columns": []}


def item(**kw):
    base = {"id": "X1", "category": "Financials", "name": "Thing", "reference_value": "A",
            "bu_values": {"US01": "A", "DE01": "A", "IN01": "A"}}
    base.update(kw)
    return base


def one(dataset, bu="DE01", item_id=None):
    review = cr.analyze(dataset, "US01", [bu])
    rows = [r for r in review["results"] if item_id is None or r["item_id"] == item_id]
    assert len(rows) == 1
    return rows[0]


# ── the ten engine rules ─────────────────────────────────────────────────────

def test_exact_match():
    row = one(make_dataset(item()))
    assert row["status"] == cr.MATCH


def test_country_specific_difference_is_expected():
    ds = make_dataset(item(
        reference_value="US Sales Tax",
        country_rules={"DE": {"expected": ["Germany VAT"], "status": cr.EXPECTED_DIFFERENCE, "reason": "Germany uses VAT."}},
        bu_values={"US01": "US Sales Tax", "DE01": "Germany VAT"}))
    row = one(ds)
    assert row["status"] == cr.EXPECTED_DIFFERENCE
    assert row["rule_source"] == cr.SOURCE_COUNTRY


def test_correct_country_specific_configuration():
    ds = make_dataset(item(
        reference_value="Not applicable", applies_to_countries=["IN"],
        country_rules={"IN": {"expected": ["Configured"], "status": cr.CONFIGURED_CORRECTLY, "reason": "Registration present."}},
        bu_values={"IN01": "Configured"}))
    assert one(ds, "IN01")["status"] == cr.CONFIGURED_CORRECTLY


def test_global_control_violation_is_potential_issue():
    ds = make_dataset(item(
        reference_value="Enabled", bu_values={"US01": "Enabled", "DE01": "Disabled"},
        business_rule={"id": "BR-1", "text": "Must be enabled.", "enforcement": "control"}))
    row = one(ds)
    assert row["status"] == cr.POTENTIAL_ISSUE
    assert row["rule_source"] == cr.SOURCE_BUSINESS and row["rule_id"] == "BR-1"


def test_difference_without_evidence_is_review_recommended():
    ds = make_dataset(item(reference_value="Net 30", bu_values={"US01": "Net 30", "DE01": "Net 90"}))
    row = one(ds)
    assert row["status"] == cr.REVIEW_RECOMMENDED
    assert row["rule_source"] == cr.SOURCE_REFERENCE


def test_standard_business_rule_deviation_is_review_not_issue():
    ds = make_dataset(item(
        reference_value="Net 30", bu_values={"US01": "Net 30", "DE01": "Net 90"},
        business_rule={"id": "BR-2", "text": "Net 30 by default.", "enforcement": "standard"}))
    assert one(ds)["status"] == cr.REVIEW_RECOMMENDED


def test_missing_required_configuration():
    ds = make_dataset(item(required=True, bu_values={"US01": "A", "DE01": None}))
    assert one(ds)["status"] == cr.MISSING


def test_blank_string_is_missing():
    ds = make_dataset(item(required=True, bu_values={"US01": "A", "DE01": "  "}))
    assert one(ds)["status"] == cr.MISSING


def test_approved_exception_is_expected_difference():
    ds = make_dataset(item(
        reference_value="2%", bu_values={"US01": "2%", "DE01": "5%"},
        business_rule={"id": "BR-3", "text": "2% tolerance.", "enforcement": "standard"},
        approved_exceptions=[{"id": "EX-1", "bu": "DE01", "value": "5%", "reason": "Indexed pricing.",
                              "approved_by": "Finance Controller", "approved_on": "2026-03-12"}]))
    row = one(ds)
    assert row["status"] == cr.EXPECTED_DIFFERENCE
    assert row["rule_source"] == cr.SOURCE_EXCEPTION and row["rule_id"] == "EX-1"


def test_approved_exception_is_scoped_to_its_business_unit_and_value():
    exc = [{"id": "EX-1", "bu": "DE01", "value": "5%", "reason": "x"}]
    base = dict(reference_value="2%", approved_exceptions=exc,
                business_rule={"id": "BR-3", "text": "2% tolerance.", "enforcement": "standard"})
    other_bu = make_dataset(item(bu_values={"US01": "2%", "IN01": "5%"}, **base))
    assert one(other_bu, "IN01")["status"] == cr.REVIEW_RECOMMENDED
    stale = make_dataset(item(bu_values={"US01": "2%", "DE01": "9%"}, **base))
    row = one(stale)
    assert row["status"] == cr.REVIEW_RECOMMENDED and "EX-1" in row["reason"]


def test_unknown_when_no_value_supplied():
    ds = make_dataset(item(bu_values={"US01": "A"}))
    assert one(ds)["status"] == cr.UNKNOWN


def test_country_rule_violation_follows_on_violation():
    rule = {"expected": ["EUR"], "status": cr.EXPECTED_DIFFERENCE, "reason": "Germany accounts in EUR."}
    base = dict(reference_value="USD", bu_values={"US01": "USD", "DE01": "GBP"})
    default = make_dataset(item(country_rules={"DE": rule}, **base))
    assert one(default)["status"] == cr.REVIEW_RECOMMENDED
    strict = make_dataset(item(country_rules={"DE": {**rule, "on_violation": cr.POTENTIAL_ISSUE}}, **base))
    assert one(strict)["status"] == cr.POTENTIAL_ISSUE


def test_reference_value_that_breaks_a_country_rule_is_not_a_match():
    ds = make_dataset(item(
        reference_value="USD", bu_values={"US01": "USD", "DE01": "USD"},
        country_rules={"DE": {"expected": ["EUR"], "status": cr.EXPECTED_DIFFERENCE,
                              "reason": "x", "on_violation": cr.POTENTIAL_ISSUE}}))
    assert one(ds)["status"] == cr.POTENTIAL_ISSUE


def test_item_not_applicable_to_a_country_is_skipped():
    ds = make_dataset(item(applies_to_countries=["IN"], bu_values={"IN01": "A"}),
                      item(id="X2", name="Other"))
    review = cr.analyze(ds, "US01", ["DE01", "IN01"])
    pairs = {(r["item_id"], r["bu"]) for r in review["results"]}
    assert ("X1", "DE01") not in pairs and ("X1", "IN01") in pairs


def test_multiple_business_units_are_independent():
    ds = make_dataset(item(reference_value="Enabled",
                           bu_values={"US01": "Enabled", "DE01": "Enabled", "IN01": "Disabled"},
                           business_rule={"id": "BR-1", "text": "Must be enabled.", "enforcement": "control"}))
    by_bu = {r["bu"]: r["status"] for r in cr.analyze(ds, "US01", ["DE01", "IN01"])["results"]}
    assert by_bu == {"DE01": cr.MATCH, "IN01": cr.POTENTIAL_ISSUE}


# ── request validation ───────────────────────────────────────────────────────

def test_no_comparison_units_rejected():
    with pytest.raises(cr.ReviewError, match="at least one"):
        cr.analyze(make_dataset(item()), "US01", [])


def test_invalid_reference_rejected():
    with pytest.raises(cr.ReviewError, match="not a business unit"):
        cr.analyze(make_dataset(item()), "ZZ99", ["DE01"])


def test_unknown_and_self_comparison_rejected():
    ds = make_dataset(item())
    with pytest.raises(cr.ReviewError, match="Unknown"):
        cr.analyze(ds, "US01", ["ZZ99"])
    with pytest.raises(cr.ReviewError, match="itself"):
        cr.analyze(ds, "US01", ["US01"])


def test_empty_result_set_rejected():
    ds = make_dataset(item(applies_to_countries=["IN"], bu_values={"IN01": "A"}))
    with pytest.raises(cr.ReviewError, match="No configuration items"):
        cr.analyze(ds, "US01", ["DE01"])


def test_malformed_dataset_rejected():
    with pytest.raises(cr.ReviewError):
        cr.validate_dataset({"business_units": [], "items": []})
    with pytest.raises(cr.ReviewError, match="Duplicate"):
        cr.validate_dataset(make_dataset(item(), item()))


def test_other_reference_business_unit_rebases_the_baseline():
    ds = make_dataset(item(reference_value="A", bu_values={"US01": "A", "DE01": "B", "IN01": "A"}))
    review = cr.analyze(ds, "DE01", ["IN01"])
    assert review["results"][0]["reference_value"] == "B"
    assert review["results"][0]["status"] == cr.REVIEW_RECOMMENDED


def test_dataset_path_is_numeric_only():
    assert cr.dataset_path("685").name == "project_685.json"
    with pytest.raises(ValueError):
        cr.dataset_path("../../etc/passwd")
    assert cr.load_project_dataset(999999999) is None


# ── summary: one source of truth ─────────────────────────────────────────────

def test_summary_counts_equal_result_counts():
    ds = cr.load_project_dataset(685)
    review = cr.analyze(ds, "US01", ["DE01", "UK01", "IN01"])
    results, s = review["results"], review["summary"]
    assert s["checks_reviewed"] == len(results)
    for status in cr.STATUSES:
        assert s["counts"][status] == sum(1 for r in results if r["status"] == status)
    assert sum(s["counts"].values()) == len(results)
    assert s["aligned"] == s["counts"][cr.MATCH] + s["counts"][cr.CONFIGURED_CORRECTLY]
    assert s["missing_or_incomplete"] == s["counts"][cr.MISSING] + s["counts"][cr.UNKNOWN]
    assert sum(b["checks"] for b in s["per_bu"]) == len(results)
    assert sum(sum(c.values()) for c in s["per_category"].values()) == len(results)
    for action in s["action_center"]:
        assert action["count"] > 0


def test_headline_never_claims_all_clear_when_issues_exist():
    s = cr.analyze(cr.load_project_dataset(685), "US01", ["DE01", "UK01", "IN01"])["summary"]
    text = " ".join(h["text"] for h in s["headline"])
    assert "No issues" not in text
    assert f"{s['potential_issues']} potential issues require attention" in text


def test_headline_all_clear_when_only_expected_differences():
    ds = make_dataset(item())
    s = cr.analyze(ds, "US01", ["DE01"])["summary"]
    assert s["headline"][0]["tone"] == "aligned"


# ── the seeded demonstration dataset ─────────────────────────────────────────

@pytest.fixture(scope="module")
def seeded():
    review = cr.analyze(cr.load_project_dataset(685), "US01", ["DE01", "UK01", "IN01"])
    return {(r["name"], r["bu"]): r for r in review["results"]}, review


@pytest.mark.parametrize("name,bu", [("Tax regime", "DE01"), ("Tax regime", "UK01"), ("Tax regime", "IN01")])
def test_seed_local_tax_is_expected_not_a_defect(seeded, name, bu):
    row = seeded[0][(name, bu)]
    assert row["status"] == cr.EXPECTED_DIFFERENCE
    assert row["rule_source"] == cr.SOURCE_COUNTRY
    assert row["reference_value"] == "US Sales Tax"


def test_seed_currency_differences_are_expected(seeded):
    for bu in ("DE01", "UK01", "IN01"):
        assert seeded[0][("Ledger currency", bu)]["status"] == cr.EXPECTED_DIFFERENCE


def test_seed_known_findings(seeded):
    rows = seeded[0]
    assert rows[("Invoice approval", "IN01")]["status"] == cr.POTENTIAL_ISSUE
    assert rows[("Three-way match", "UK01")]["status"] == cr.POTENTIAL_ISSUE
    assert rows[("Payment terms", "DE01")]["status"] == cr.REVIEW_RECOMMENDED
    assert rows[("Primary payment method", "UK01")]["status"] == cr.MISSING
    assert rows[("GSTIN registration", "IN01")]["status"] == cr.CONFIGURED_CORRECTLY
    assert rows[("Primary payment method", "DE01")]["status"] == cr.EXPECTED_DIFFERENCE
    assert rows[("Invoice price tolerance", "DE01")]["rule_source"] == cr.SOURCE_EXCEPTION


def test_seed_contains_every_finding_type(seeded):
    present = {r["status"] for r in seeded[0].values()}
    assert present == set(cr.STATUSES)


def test_seed_bu_overall_status(seeded):
    overall = {b["code"]: b["overall"] for b in seeded[1]["summary"]["per_bu"]}
    assert overall == {"DE01": "Review", "UK01": "Issue", "IN01": "Issue"}


def test_seed_comparison_table_comes_from_results(seeded):
    table = seeded[1]["summary"]["comparison"]
    assert [c["label"] for c in table["columns"]][:2] == ["Currency", "Tax Configuration"]
    assert table["rows"][0]["is_reference"] and table["rows"][0]["overall"] == "Reference"
    uk = next(r for r in table["rows"] if r["code"] == "UK01")
    three_way = table["columns"].index(next(c for c in table["columns"] if c["label"] == "Three-Way Match"))
    assert uk["cells"][three_way]["value"] == "Disabled" and uk["cells"][three_way]["status"] == cr.POTENTIAL_ISSUE


def test_every_finding_is_explainable(seeded):
    for row in seeded[0].values():
        assert row["reason"] and row["rule_source"] and row["rule_id"] and row["rule_text"]
        if row["status"] in (cr.POTENTIAL_ISSUE, cr.REVIEW_RECOMMENDED, cr.MISSING, cr.UNKNOWN):
            assert row["recommended_action"]


def test_export_is_a_workbook(seeded):
    data = cr.build_report_xlsx(seeded[1], "Demo project")
    assert data[:2] == b"PK"
    from io import BytesIO
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(data))
    assert wb.sheetnames == ["Summary", "Findings", "Business unit comparison"]
    assert wb["Findings"].max_row == len(seeded[0]) + 1


# ── resolve_dataset_id: dataset files aren't portable across environments
# (same demo project can be a different autoincrement id per server) ─────────

def test_resolve_dataset_id_prefers_the_direct_file(tmp_path, monkeypatch):
    # PRIV-016: the direct file must be bound to the project (an unbound file
    # with no alias entry fails closed — see test_configuration_review_binding.py).
    (tmp_path / "project_685.json").write_text(
        '{"_meta": {"binding": {"project_name": "Oracle Multi-Pillar Fusion Rollout"}}}')
    monkeypatch.setattr(cr, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cr, "_ALIAS_PATH", tmp_path / "_project_aliases.json")
    assert cr.resolve_dataset_id(685, "Oracle Multi-Pillar Fusion Rollout") == 685


def test_resolve_dataset_id_falls_back_to_name_alias(tmp_path, monkeypatch):
    (tmp_path / "project_685.json").write_text("{}")
    (tmp_path / "_project_aliases.json").write_text('{"Oracle Multi-Pillar Fusion Rollout": 685}')
    monkeypatch.setattr(cr, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cr, "_ALIAS_PATH", tmp_path / "_project_aliases.json")
    # project id 2 on this environment, but no project_2.json exists here —
    # the alias should resolve it to the real file, project_685.json.
    assert cr.resolve_dataset_id(2, "Oracle Multi-Pillar Fusion Rollout") == 685


def test_resolve_dataset_id_none_when_nothing_matches(tmp_path, monkeypatch):
    monkeypatch.setattr(cr, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cr, "_ALIAS_PATH", tmp_path / "_project_aliases.json")
    assert cr.resolve_dataset_id(999, "Some Other Project") is None
