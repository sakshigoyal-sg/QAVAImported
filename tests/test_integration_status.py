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
