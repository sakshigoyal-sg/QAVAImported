"""
Wave 2 / Packet 2.7 (ADR-064) — tests for core/p2p_golden_pack.py.

Two layers: pure-function tests of validate_pack() against synthetic
fixtures (no filesystem/KB dependency), and an integration test that runs
build_pack() against the REAL repo data (knowledge_base/, data/oracle_taxonomy.json,
data/release_features/26C.json) and checks the actual, honest result —
including the one known, documented gap (test-type balance) this packet's
own build run surfaced, rather than a synthetic all-green fixture.
"""
from core.p2p_golden_pack import P2P_MODULES, build_pack, validate_pack


def _minimal_valid_test(tc_id="TC-1", test_type="Positive"):
    return {
        "tc_id": tc_id,
        "tc_name": "Some test",
        "test_type": test_type,
        "taxonomy_l3": ["Source to Pay > Purchasing > Manage Requisitions > Create Requisition"],
        "taxonomy_valid": True,
        "taxonomy_ambiguous": False,
        "navigation_complete": True,
        "ui_status": "redwood_assumed",
        "step_count": 3,
    }


class TestValidatePackStructural:
    def test_empty_pack_is_a_violation(self):
        violations = validate_pack({"tests": [], "gaps": [], "_meta": {}})
        assert any("zero tests" in v for v in violations)

    def test_missing_navigation_is_a_violation(self):
        t = _minimal_valid_test()
        t["navigation_complete"] = False
        pack = {"tests": [t], "gaps": [], "_meta": {"test_type_counts": {"Positive": 1}}}
        violations = validate_pack(pack)
        assert any("navigation" in v for v in violations)

    def test_invalid_taxonomy_is_a_violation(self):
        t = _minimal_valid_test()
        t["taxonomy_valid"] = False
        pack = {"tests": [t], "gaps": [], "_meta": {"test_type_counts": {"Positive": 1}}}
        violations = validate_pack(pack)
        assert any("taxonomy_l3" in v for v in violations)

    def test_ambiguous_taxonomy_is_a_violation(self):
        t = _minimal_valid_test()
        t["taxonomy_ambiguous"] = True
        pack = {"tests": [t], "gaps": [], "_meta": {"test_type_counts": {"Positive": 1}}}
        violations = validate_pack(pack)
        assert any("don't map to the Source to Pay pillar" in v for v in violations)

    def test_missing_ui_status_is_a_violation(self):
        t = _minimal_valid_test()
        t["ui_status"] = ""
        pack = {"tests": [t], "gaps": [], "_meta": {"test_type_counts": {"Positive": 1}}}
        violations = validate_pack(pack)
        assert any("ui_status" in v for v in violations)

    def test_entirely_positive_coverage_is_a_violation(self):
        tests = [_minimal_valid_test(f"TC-{i}", "Positive") for i in range(10)]
        pack = {"tests": tests, "gaps": [], "_meta": {"test_type_counts": {"Positive": 10}}}
        violations = validate_pack(pack)
        assert any("skewed positive" in v for v in violations)

    def test_meaningfully_balanced_coverage_passes(self):
        tests = (
            [_minimal_valid_test(f"TC-P{i}", "Positive") for i in range(7)]
            + [_minimal_valid_test(f"TC-N{i}", "Negative") for i in range(2)]
            + [_minimal_valid_test(f"TC-B{i}", "Boundary") for i in range(1)]
        )
        pack = {"tests": tests, "gaps": [], "_meta": {"test_type_counts": {"Positive": 7, "Negative": 2, "Boundary": 1}}}
        violations = validate_pack(pack)
        assert violations == []

    def test_gap_missing_owner_or_disposition_is_a_violation(self):
        tests = (
            [_minimal_valid_test(f"TC-P{i}", "Positive") for i in range(7)]
            + [_minimal_valid_test(f"TC-N{i}", "Negative") for i in range(2)]
            + [_minimal_valid_test(f"TC-B{i}", "Boundary") for i in range(1)]
        )
        pack = {
            "tests": tests, "_meta": {"test_type_counts": {"Positive": 7, "Negative": 2, "Boundary": 1}},
            "gaps": [{"feature_name": "Some 26C feature", "owner": "", "disposition": ""}],
        }
        violations = validate_pack(pack)
        assert any("missing an owner or disposition" in v for v in violations)


class TestBuildPackAgainstRealRepoData:
    """Proves the curation logic against the actual repo — not a fixture.
    Locks in the current, real, honest state (found by actually running
    this against knowledge_base/) so a future silent regression (e.g. a
    change to the KB schema that breaks navigation_path detection) is
    caught, and so the one known documented gap doesn't quietly change
    shape without someone noticing."""

    def test_build_pack_produces_a_non_empty_curated_pack(self):
        pack = build_pack()
        assert len(pack["tests"]) > 0
        assert pack["_meta"]["source_modules"], "should have found at least one real P2P module in the KB"
        assert set(pack["_meta"]["source_modules"]) <= P2P_MODULES

    def test_every_included_test_passes_its_own_quality_bar(self):
        """The curation filter's own invariant: nothing with a navigation
        gap, invalid taxonomy, or ambiguous pillar mapping should ever end
        up in `tests` — that's the whole point of `excluded_candidates`
        existing as a separate list."""
        pack = build_pack()
        for t in pack["tests"]:
            assert t["navigation_complete"], t["tc_id"]
            assert t["taxonomy_valid"], t["tc_id"]
            assert not t["taxonomy_ambiguous"], t["tc_id"]
            assert t["ui_status"], t["tc_id"]

    def test_real_kb_data_quality_bug_cross_pillar_is_caught_and_excluded(self):
        """AP-001 (an Accounts Payable test case) is tagged in the live KB
        with taxonomy_l3 paths from 'Acquire to Retire' and 'Hire to
        Retire' — pillars unrelated to Payables, and to each other. This
        is a real pre-existing data-quality issue this packet's build run
        surfaced; it must be excluded from the golden pack, not silently
        included."""
        pack = build_pack()
        included_ids = {t["tc_id"] for t in pack["tests"]}
        assert "AP-001" not in included_ids
        excluded_ids = {e["tc_id"] for e in pack["excluded_candidates"]}
        assert "AP-001" in excluded_ids

    def test_real_kb_data_quality_bug_wrong_single_pillar_is_caught_and_excluded(self):
        """AP-003 (also Accounts Payable) is tagged with taxonomy_l3 paths
        that are internally CONSISTENT — both under 'Hire to Retire' — but
        that pillar has nothing to do with Payables. An independent review
        pass on this packet found the original ambiguity-only check
        (spans >1 pillar) let this kind of same-wrong-pillar mistagging
        through silently, since a single wrong pillar isn't 'ambiguous.'
        Fixed to require every tag's pillar to be exactly 'Source to Pay',
        not just internally consistent with itself."""
        pack = build_pack()
        included_ids = {t["tc_id"] for t in pack["tests"]}
        assert "AP-003" not in included_ids
        excluded_ids = {e["tc_id"] for e in pack["excluded_candidates"]}
        assert "AP-003" in excluded_ids

    def test_real_correctly_tagged_multi_l1_test_is_not_falsely_excluded(self):
        """AP-002 has two taxonomy_l3 tags that are both, correctly, under
        the 'Source to Pay' L0 pillar (different L1 subtrees within it) —
        this must NOT be flagged as wrong-pillar just because it has more
        than one tag. Guards against the AP-003 fix being overcorrected
        into rejecting any multi-tag test case."""
        pack = build_pack()
        included_ids = {t["tc_id"] for t in pack["tests"]}
        assert "AP-002" in included_ids

    def test_gaps_are_tracked_with_owner_and_disposition(self):
        pack = build_pack()
        for gap in pack["gaps"]:
            assert gap.get("owner")
            assert gap.get("disposition")

    def test_known_documented_gap_is_the_only_violation(self):
        """Locks in the current honest state: the real KB's P2P coverage is
        genuinely skewed positive (found by actually curating, not
        assumed) — this is a real, tracked limitation (see
        docs/DECISIONS.md ADR-064), not silently hidden. If this test
        starts failing because MORE violations appear, that's a real
        regression to investigate; if it fails because violations dropped
        to zero, the gap-closing generation follow-up succeeded and this
        assertion should be relaxed."""
        pack = build_pack()
        violations = validate_pack(pack)
        assert len(violations) == 1
        assert "skewed positive" in violations[0]
