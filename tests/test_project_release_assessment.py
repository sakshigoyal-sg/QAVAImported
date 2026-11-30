"""scripts/build_project_release_assessment.py: deterministic, register-only 26D assessment for project 230."""
import copy
import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_project_release_assessment as b  # noqa: E402

PROJECT = {"name": "Oracle HCM & Finance Transformation", "client_name": "InfoBeans GBU",
           "modules_scope": ["HCM", "Financials"]}
TESTS = [
    {"tc_id": "HTR-0030", "name": "Create and Approve Payroll Transaction", "module": "Global Human Resources", "latest_result": "Passed"},
    {"tc_id": "HTR-0069", "name": "Manage Leave of Absence", "module": "Global Human Resources", "latest_result": "Passed"},
    {"tc_id": "GL-0025", "name": "Expense Policy Inquiry", "module": "General Ledger", "latest_result": "Failed"},
]
REF_KEYS = json.loads((ROOT / "outputs" / "ReleaseImpact_26D_Financials_20261119_233338.json").read_text())["analysis"] \
    if (ROOT / "outputs" / "ReleaseImpact_26D_Financials_20261119_233338.json").exists() else None


@pytest.fixture(scope="module")
def inputs():
    from core.feature_adoption import load_project_profile
    return (b.load_register("26D"), b.load_details("26D"), load_project_profile(230, PROJECT["name"]))


@pytest.fixture(scope="module")
def analysis(inputs):
    reg, det, prof = inputs
    return b.build_analysis(PROJECT, "26D", reg, det, TESTS, prof, as_of="2026-11-30")


def test_top_level_shape_matches_reference_analysis(analysis):
    if REF_KEYS is None:
        pytest.skip("reference 26D Financials output not present")
    assert set(REF_KEYS) <= set(analysis)
    for section in ("impacted_modules", "impacted_configurations", "impacted_integrations", "regression_test_areas",
                    "recommended_actions", "ai_capabilities", "coverage_gaps", "redwood_impacts", "opt_in_tracker"):
        ref_keys = set().union(*[set(e) for e in REF_KEYS[section]])
        got_keys = set().union(*[set(e) for e in analysis[section]])
        assert ref_keys <= got_keys, (section, ref_keys - got_keys)
    assert set(REF_KEYS["stats"]) <= set(analysis["stats"])


def test_every_change_id_is_a_real_register_change(analysis, inputs):
    reg = {r["id"] for r in inputs[0]}
    ids = [c for m in analysis["impacted_modules"] for c in m["change_ids"]]
    assert ids and len(ids) == len(set(ids))
    assert set(ids) <= reg
    assert 25 <= len(ids) <= 40
    assert 8 <= len(analysis["impacted_modules"]) <= 12


def test_only_hcm_and_erp_changes_in_scope(analysis, inputs):
    by_id = {r["id"]: r for r in inputs[0]}
    for m in analysis["impacted_modules"]:
        want = "HCM" if m["pillar"] == "HCM" else "ERP"
        for c in m["change_ids"]:
            assert want in by_id[c]["p"]
            assert by_id[c]["m"] in sum([s[3] for s in b.SCOPE_MAP if s[0] == m["module_name"]], [])
    # No SCM-only / Industries / procurement content.
    assert not any("SCM" in by_id[c]["p"] and "ERP" not in by_id[c]["p"] and "HCM" not in by_id[c]["p"]
                   for m in analysis["impacted_modules"] for c in m["change_ids"])


def test_citations_summaries_and_opt_in_ends_come_from_register(analysis, inputs):
    by_id = {r["id"]: r for r in inputs[0]}
    urls = {r["u"] for r in by_id.values()}
    for m in analysis["impacted_modules"]:
        assert m["source_citation"] in urls
        assert m["citation_tier"] == "SUPPORTED"
    for a in analysis["regression_test_areas"] + analysis["recommended_actions"] + analysis["ai_capabilities"]:
        assert a["source_citation"] in urls
    names = {r["n"] for r in by_id.values()}
    for ai in analysis["ai_capabilities"]:
        assert ai["agent_name"] in names
    ends = {r["n"]: r.get("ox") for r in by_id.values()}
    for o in analysis["opt_in_tracker"]:
        ox = ends[o["feature"]]
        assert (o["opt_in_ends"] == f"Opt In ends with Update {ox}") if ox else o["opt_in_ends"] is None


def test_severity_follows_oracle_impact_class(analysis, inputs):
    by_id = {r["id"]: r for r in inputs[0]}
    for m in analysis["impacted_modules"]:
        sevs = [b.impact_class(by_id[c]) for c in m["change_ids"]]
        assert m["severity"] == max(sevs, key=lambda s: b._SEV_ORDER[s])
        if m["severity"] == "High":
            assert any("larger" in str(by_id[c]["oi"]).lower() for c in m["change_ids"])
    st = analysis["stats"]
    assert st["total_impacted_modules"] == len(analysis["impacted_modules"])
    assert st["high_severity_count"] + st["medium_severity_count"] + st["low_severity_count"] == st["total_impacted_modules"]


def test_coverage_uses_only_given_project_tests(analysis):
    covered = {e["tc_id"] for a in analysis["regression_test_areas"] for e in a["existing_coverage"]}
    assert covered <= {t["tc_id"] for t in TESTS}
    gaps = {g["canonical_module"]: g["status"] for g in analysis["coverage_gaps"]}
    assert gaps["Payables"] == "No project tests"
    assert gaps["Payroll"].startswith("Baseline covered")


def test_deterministic_on_rerun(inputs):
    reg, det, prof = inputs
    a = b.build_analysis(PROJECT, "26D", reg, det, TESTS, prof, as_of="2026-11-30")
    c = b.build_analysis(copy.deepcopy(PROJECT), "26D", copy.deepcopy(reg), det, list(TESTS), prof, as_of="2026-11-30")
    assert json.dumps(a) == json.dumps(c)


def test_write_outputs_is_idempotent(analysis, tmp_path):
    db = tmp_path / "t.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE job_history (id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, user_id INTEGER, job_type TEXT, "
                "status TEXT, progress INTEGER, message TEXT, error TEXT, created_at REAL, completed_at REAL, params_json TEXT, "
                "stats_json TEXT, output_excel_path TEXT, output_json_path TEXT, output_word_path TEXT, output_pdf_path TEXT, "
                "project_id INTEGER)")
    con.commit()
    con.close()
    r1 = b.write_outputs(230, PROJECT, "26D", analysis, 50, str(db), tmp_path / "out")
    r2 = b.write_outputs(230, PROJECT, "26D", analysis, 50, str(db), tmp_path / "out")
    assert r1["job_id"] == r2["job_id"] and r2["updated_existing"] and r1["path"] == r2["path"]
    con = sqlite3.connect(db)
    assert con.execute("SELECT COUNT(*) FROM job_history").fetchone()[0] == 1
    env = json.loads(Path(r1["path"]).read_text())
    assert set(env) == {"meta", "analysis"} and env["meta"]["provider"] == "n/a"
