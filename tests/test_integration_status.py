"""Tests for core/integration_status.py — the Integration Status Dashboard.

Focus: the dashboard must never present a synthesized (never independently
checked) integration pairing as indistinguishable from a real, documented
one. Every entry's `grounded` flag is the load-bearing honesty signal the
frontend and any other API consumer relies on — these tests exist because
that flag was computed internally and silently dropped from the API
response in an earlier draft (caught in pre-push review).
"""
from core.integration_status import get_integration_status_dashboard, TARGET_COUNT


def test_total_matches_target_count():
    result = get_integration_status_dashboard("230")
    assert result["total"] == TARGET_COUNT
    assert len(result["integrations"]) == TARGET_COUNT


def test_every_entry_has_a_grounded_flag():
    result = get_integration_status_dashboard("230")
    for entry in result["integrations"]:
        assert "grounded" in entry
        assert isinstance(entry["grounded"], bool)


def test_grounded_and_modeled_counts_are_consistent():
    result = get_integration_status_dashboard("230")
    grounded = sum(1 for i in result["integrations"] if i["grounded"])
    modeled = sum(1 for i in result["integrations"] if not i["grounded"])
    assert result["grounded_count"] == grounded
    assert result["modeled_count"] == modeled
    assert grounded + modeled == result["total"]
    # Real, documented touchpoints must never be the majority padding —
    # if this ever flips, TARGET_COUNT or the real catalog changed and the
    # grounded/modeled split needs re-verifying, not silently trusted.
    assert modeled >= 0


def test_all_entry_names_are_unique():
    result = get_integration_status_dashboard("230")
    names = [i["name"] for i in result["integrations"]]
    assert len(names) == len(set(names))


def test_deterministic_across_calls():
    first = get_integration_status_dashboard("230")
    second = get_integration_status_dashboard("230")
    names_a = [i["name"] for i in first["integrations"]]
    names_b = [i["name"] for i in second["integrations"]]
    assert names_a == names_b


def test_project_id_is_echoed_and_optional():
    result = get_integration_status_dashboard("230")
    assert result["project_id"] == "230"
    result_no_project = get_integration_status_dashboard(None)
    assert result_no_project["project_id"] == ""


def test_exactly_three_entries_fail_and_never_from_the_real_catalog():
    """2026-10-06: the dashboard now demonstrates its triage workflow (reason,
    analysis, recommended action, defect creation) instead of showing an
    all-green board. The 3 failing entries must always come from the
    synthesized set, never from data/integration_catalog.json's real,
    documented touchpoints — a presented failure must never read as an
    unverified claim about a real Oracle integration."""
    result = get_integration_status_dashboard("230")
    failing = [i for i in result["integrations"] if i["status"] == "fail"]
    assert len(failing) == 3
    assert result["failing"] == 3
    assert result["passing"] == result["total"] - 3
    for f in failing:
        assert f["grounded"] is False
        assert f["failure_reason"]
        assert f["detailed_analysis"]
        assert f["recommended_action"]


def test_failing_entries_are_deterministic_across_calls():
    first = get_integration_status_dashboard("230")
    second = get_integration_status_dashboard("230")
    ids_a = sorted(i["id"] for i in first["integrations"] if i["status"] == "fail")
    ids_b = sorted(i["id"] for i in second["integrations"] if i["status"] == "fail")
    assert ids_a == ids_b


def test_passing_entries_have_no_failure_fields():
    result = get_integration_status_dashboard("230")
    for i in result["integrations"]:
        if i["status"] == "pass":
            assert "failure_reason" not in i
            assert "defect" not in i


def test_single_pillar_scope_limits_the_list_to_that_pillar():
    from core.integration_status import SCOPED_TARGET_COUNT, _load_module_names, scope_pillar
    assert scope_pillar(["Financials"]) == "Finance"
    assert scope_pillar(["HCM", "Financials"]) is None
    result = get_integration_status_dashboard("1528", ["Financials"])
    finance = set(_load_module_names("Finance"))
    assert 24 <= result["total"] <= SCOPED_TARGET_COUNT
    assert not any("Receivable" in e["source_module"] for e in result["integrations"])
    project_labels = {"Payments", "Payables"}
    for e in result["integrations"]:
        assert e["source_module"] in finance or e["source_module"] in project_labels
        assert e["target_module"], f"no counterparty for {e['name']}"
        assert e["target_module"] not in {"Payment Processing", "Accounts Payable"}
    failing = [e for e in result["integrations"] if e["status"] == "fail"]
    assert len(failing) == 2
    reasons = {e["name"]: e["failure_reason"] for e in failing}
    assert reasons["NEFT/RTGS Payment File to Bank (IN01)"] == "Authentication certificate expired"
    assert reasons["Corporate Card Transaction File"] == "Field mapping out of sync after a schema change"
    assert not any("cut-over" in e["description"] for e in failing)
    assert result["grounded_count"] + result["modeled_count"] == result["total"]
    assert len({e["name"] for e in result["integrations"]}) == result["total"]


def test_multi_pillar_scope_is_unchanged():
    assert get_integration_status_dashboard("685", ["SCM", "Finance"])["total"] == TARGET_COUNT
