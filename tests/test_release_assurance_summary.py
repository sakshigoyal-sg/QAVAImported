"""Release Assurance dashboard's impact summary — every field must come from the
job's own saved analysis JSON (app.py::_summarize_impact_for_assurance)."""
import app as _app


def _analysis():
    return {
        "release_version": "26C",
        "analysis_date": "2026-09-28T09:41:08",
        "overall_risk": "High",
        "impacted_modules": [
            {"module_name": "Receivables", "pillar": "Financials", "severity": "Low", "risk_score": 90},
            {"module_name": "Payables", "pillar": "Financials", "severity": "High", "risk_score": 40},
            {"module_name": "Projects - Change Orders", "pillar": "Projects", "severity": "High", "risk_score": 70},
            {"module_name": "Inventory", "pillar": "SCM", "severity": "Medium"},
            {"module_name": "", "severity": "High"},
        ],
        "regression_test_areas": [{}, {}, {}],
        "opt_in_tracker": [{}, {}],
        "stats": {"ai_capabilities_count": 30, "breaking_changes": 3},
    }


def test_counts_and_ordering_come_from_the_saved_analysis():
    out = _app._summarize_impact_for_assurance(_analysis(), "job-1")
    assert out["job_id"] == "job-1"
    assert out["impacted_module_count"] == 4  # the unnamed row is dropped, as before
    assert out["severity_counts"] == {"Low": 1, "High": 2, "Medium": 1}
    assert [m["module_name"] for m in out["top_modules"]] == [
        "Projects - Change Orders", "Payables", "Inventory", "Receivables",
    ]
    assert out["regression_areas_count"] == 3
    assert out["opt_in_count"] == 2          # falls back to the tracker length
    assert out["ai_capabilities_count"] == 30
    assert out["breaking_changes"] == 3


def test_missing_optional_sections_do_not_invent_values():
    out = _app._summarize_impact_for_assurance({"impacted_modules": []}, "job-2")
    assert out["impacted_module_count"] == 0
    assert out["severity_counts"] == {}
    assert out["top_modules"] == []
    assert out["opt_in_count"] == 0
    assert out["breaking_changes"] is None
