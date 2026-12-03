from core.config_review_scope import scope_impact, scope_release_catalog, _matches

LABELS = ["Payables", "Payments", "Cash Management", "Expenses", "Revenue Management", "Fixed Assets"]


def _cat():
    f = lambda i, ai=False, opt=False: {"feature_id": i, "feature_name": "n" + i, "is_ai_related": ai, "opt_in_required": opt}
    return {"available": True, "release": "26D", "modules": {
        "Payables Agent": [f("a", True)], "Assets": [f("b", opt=True)],
        "Billing and Revenue Management": [f("c")], "Payroll Costing": [f("d")],
        "Asset Acquisition, Maintenance, and Lease": [f("e")]},
        "counts": {"total": 5, "opt_in": 1, "mandatory": 4},
        "ai_summary": {"agents": [{"agent_name": "Benefits Agent", "module": "Benefits"}], "agent_count": 1}}


def test_module_matching_keeps_finance_and_drops_other_pillars():
    assert _matches("Payables Agent", LABELS) and _matches("Assets", LABELS)
    assert not _matches("Payroll Costing", LABELS) and not _matches("Asset Acquisition, Maintenance, and Lease", LABELS)


def test_catalog_counts_follow_the_filtered_features():
    out = scope_release_catalog(_cat(), LABELS)
    assert set(out["modules"]) == {"Payables Agent", "Assets"}
    assert out["counts"] == {"total": 2, "opt_in": 1, "mandatory": 1}
    assert [a["agent_name"] for a in out["ai_summary"]["agents"]] == ["na"]


def test_change_ids_narrow_the_catalog_further():
    assert scope_release_catalog(_cat(), LABELS, {"b"})["counts"]["total"] == 1


def test_no_labels_means_no_filtering():
    cat = _cat()
    assert scope_release_catalog(cat, []) is cat


def test_impact_areas_outside_the_scope_are_dropped_and_counts_recomputed():
    impact = {"impacted_areas": [{"area": "Purchase Order Approval", "severity": "HIGH"},
                                 {"area": "AP/AR Approval Routing", "severity": "HIGH"},
                                 {"area": "Period Close", "severity": "MEDIUM"}],
              "impacted_items": [{"process_areas": ["Requisition Approval", "Period Close"]}],
              "recommendations": ["HIGH priority test areas: Purchase Order Approval"]}
    out = scope_impact(impact, LABELS)
    assert [a["area"] for a in out["impacted_areas"]] == ["AP Approval Routing", "Period Close"]
    assert out["high_risk_count"] == 1 and out["impacted_items"][0]["process_areas"] == ["Period Close"]
    assert out["recommendations"] == ["HIGH priority test areas: AP Approval Routing"]
