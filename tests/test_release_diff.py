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
    assert diff["modules_new_in_b"]  # 26D has modules 26C's catalog never had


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
    assert result["summary"] == "No significant documented differences detected between the two releases yet."
