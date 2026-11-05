"""core.release_diff.compare_releases() — 2026-10-05 fix.

The function's "summary" used to come out empty ("No significant documented
differences detected...") for 26C vs 26D even though 26D genuinely has 643
structured features vs 26C's 51, because the only signals it read from
(oracle_docs chapter coverage, the web-crawl ingestion-state file) are a
separate, slower pipeline that hadn't populated for 26D — the real,
already-ingested structured feature catalog was never consulted at all.
These tests use real repo fixtures (data/release_features/26C.json and
26D.json, data/discovered_agents_26D.json) rather than mocks, since the bug
was specifically about ignoring data that already exists on disk.
"""
from core.release_diff import compare_releases, _feature_catalog_diff


def test_feature_catalog_diff_available_for_26c_vs_26d():
    diff = _feature_catalog_diff("26C", "26D")
    assert diff["available"] is True
    assert diff["counts"]["26D"]["total"] > diff["counts"]["26C"]["total"]


def test_feature_catalog_diff_flags_module_granularity_mismatch_for_26c_vs_26d():
    # 2026-10-06: 26C's catalog groups features into ~6 coarse pillar buckets
    # (the retired web-crawl path), while 26D's (built from the structured
    # register, see CLAUDE.md 2026-10-05) uses ~150+ fine-grained module
    # names. Naively diffing those two name sets used to claim every one of
    # 26C's pillar names was "dropped" and every one of 26D's module names
    # was "new" — a false content-regression signal, not a real comparison.
    diff = _feature_catalog_diff("26C", "26D")
    assert diff["module_granularity_mismatch"] is True
    assert diff["modules_new_in_b"] == []
    assert diff["modules_dropped_from_a"] == []
    assert "granularity" in diff["module_granularity_note"]


def test_compare_releases_summary_is_not_empty_for_26c_vs_26d():
    result = compare_releases("26C", "26D")
    assert "No significant documented differences" not in result["summary"]
    assert "643 feature" in result["summary"] or "feature(s)" in result["summary"]


def test_compare_releases_summary_never_embeds_a_raw_list_repr():
    # Regression for the bug this fix introduced and caught before shipping:
    # using the discovered-agents LIST instead of its length in the summary
    # f-string silently serialized hundreds of KB of dict reprs into
    # "summary" instead of a short human sentence.
    result = compare_releases("26C", "26D")
    assert len(result["summary"]) < 2000
    assert "'agent_name'" not in result["summary"]


def test_compare_releases_falls_back_gracefully_with_no_feature_catalog():
    result = compare_releases("01A", "01B")
    assert result["feature_catalog"]["available"] is False
    # 2026-11 honesty fix: with NOTHING ingested for either release the summary used
    # to claim "no significant differences" — an absence of data presented as an
    # absence of change. It now says the comparison could not be made.
    assert result["summary"] == "Not enough ingested data to compare these two releases yet — see the notes."
