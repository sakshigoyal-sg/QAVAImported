"""Feature Adoption engine: relevance, effort, impact, recommendation, counts."""
import json
import re

import pytest

from core import feature_adoption as fa

SCOPE = ["Finance", "SCM", "Procurement", "Projects", "Manufacturing"]


@pytest.fixture(scope="module")
def playbooks():
    return fa.load_playbooks()


@pytest.fixture(scope="module")
def profile685():
    return fa.load_project_profile(685)


@pytest.fixture(scope="module")
def r26c(profile685):
    return fa.analyze("26C", SCOPE, profile685)


def feat(**kw):
    base = {"id": "T-1", "name": "Test feature", "description": "A test feature.", "module": "Finance", "area": "Payables",
            "change_type": "new", "value": "moderate", "source": "oracle_release_documentation",
            "config_steps": ["Do the thing."], "test_areas": ["Test the thing."]}
    base.update(kw)
    return base


def profile(area_key="Finance::Payables", **area):
    return {"areas": {area_key: {"coverage": "mapped", **area}}}


def assess(playbooks, scope=("Finance",), prof=None, **kw):
    return fa.assess_feature(feat(**kw), list(scope), prof if prof is not None else profile(), playbooks)


# ── 1-2. release selection and retrieval ─────────────────────────────────────

def test_releases_are_data_and_default_is_published():
    codes = [r["release"] for r in fa.list_releases()]
    assert {"26C", "26D"} <= set(codes)
    # The default follows the calendar (the last release Oracle has shipped), not a fixed code.
    from core import release_calendar
    assert fa.default_release() == release_calendar.current_verified_release()["release"]


def test_26c_and_26d_are_both_published_with_real_curated_content():
    # 2026-10-05: 26D's dataset was rebuilt from the real ingested
    # data/release_features/26D.json register (643 features/5 pillars) once
    # that register existed; it's no longer the pre-ingestion "provisional
    # planning watchlist" placeholder. It stays a curated subset (same
    # curation depth as 26C), not all 643 features.
    by = {r["release"]: r for r in fa.list_releases()}
    assert by["26C"]["status"] == "published" and by["26C"]["feature_count"] >= 40
    assert by["26D"]["status"] == "published" and by["26D"]["feature_count"] > 0


def test_features_are_retrieved_by_release(r26c, profile685):
    r26d = fa.analyze("26D", SCOPE, profile685)
    assert r26c["release"]["code"] == "26C" and r26d["release"]["code"] == "26D"
    assert all(f["id"].startswith("26C-") for f in r26c["features"])
    assert all(f["id"].startswith("26D-") for f in r26d["features"])


def test_bad_and_unknown_release_codes():
    with pytest.raises(fa.InvalidRelease):
        fa.load_release("../etc/passwd")
    with pytest.raises(fa.ReleaseNotFound):
        fa.load_release("29Z")


def test_26d_features_are_sourced_from_oracle_documentation_not_invented(profile685):
    # 26D is no longer a placeholder watchlist (see test above); its features
    # must trace to the real ingested register, same contract as 26C.
    r = fa.analyze("26D", SCOPE, profile685)
    assert r["summary"]["provisional"] is False
    for f in r["features"]:
        assert f["source"] == "oracle_release_documentation"
        # NOT_RELEVANT/ALREADY_ADOPTED features correctly have their guidance
        # cleared by assess_feature/_recommend (see core/feature_adoption.py) —
        # only check real guidance is present where it's actually shown.
        if f["relevance"] not in (fa.NOT_RELEVANT, fa.ALREADY_ADOPTED):
            assert f["config_steps"] and f["test_areas"]


# ── 3-7. relevance ───────────────────────────────────────────────────────────

def test_in_scope_and_mapped_area_is_relevant(playbooks):
    f = assess(playbooks)
    assert f["relevance"] == fa.RELEVANT
    assert "Payables is mapped" in f["relevance_reason"]


def test_module_outside_scope_is_never_relevant(playbooks):
    f = assess(playbooks, scope=("HCM",), prof=profile())  # profile says mapped, scope says no
    assert f["relevance"] == fa.NOT_RELEVANT
    assert "not part of the current implementation scope" in f["relevance_reason"]
    assert f["effort"] is None and f["impact"] is None and f["recommendation"] == "No Action"


def test_unmapped_area_in_scope_is_potentially_relevant(playbooks):
    f = assess(playbooks, prof={"areas": {"Finance::Payables": {"coverage": "not_mapped"}}})
    assert f["relevance"] == fa.POTENTIALLY_RELEVANT
    assert "not currently mapped" in f["relevance_reason"]


def test_no_profile_makes_in_scope_features_potentially_relevant(playbooks):
    f = assess(playbooks, prof={})
    assert f["relevance"] == fa.POTENTIALLY_RELEVANT
    assert "no process mapping on record" in f["relevance_reason"]
    assert f["current_state"] == "UNKNOWN"


def test_area_the_project_does_not_use_is_not_relevant(playbooks):
    prof = {"areas": {"Finance::Payables": {"coverage": "not_used", "scope_note": "Payables is out of scope."}}}
    f = assess(playbooks, prof=prof)
    assert f["relevance"] == fa.NOT_RELEVANT and f["relevance_reason"] == "Payables is out of scope."


def test_already_adopted_from_feature_state(playbooks):
    prof = {**profile(), "feature_state": {"T-1": {"state": "ALREADY_ADOPTED", "note": "Enabled in the current configuration."}}}
    f = assess(playbooks, prof=prof)
    assert f["relevance"] == fa.ALREADY_ADOPTED and f["recommendation"] == "No Action"
    assert f["effort"] is None


def test_requires_review_state_gives_review_required(playbooks):
    prof = {**profile(), "feature_state": {"T-1": {"state": "REQUIRES_REVIEW", "note": "Two integrations overlap."}}}
    f = assess(playbooks, prof=prof)
    assert f["relevance"] == fa.REVIEW_REQUIRED and f["recommendation"] == "Review First"


def test_module_names_are_normalised(playbooks):
    assert fa.normalize_scope(["Financials", "supply chain", "Bogus", "finance"], playbooks) == ["Finance", "SCM"]


# ── 8. effort ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("lo,hi,band", [(0, 0, None), (0.5, 1, "< 1 day"), (1, 2, "1–2 days"), (3, 5, "3–5 days"), (4, 8, "5–10 days"), (8, 14, "10+ days")])
def test_effort_bands(lo, hi, band):
    assert fa.effort_band(lo, hi) == band


def test_effort_breakdown_adds_up_to_the_total(playbooks):
    f = assess(playbooks, value="high")
    e = f["effort"]
    assert e["low"] == sum(b["low"] for b in e["breakdown"]) and e["high"] == sum(b["high"] for b in e["breakdown"])
    assert e["band"] == fa.effort_band(e["low"], e["high"])


def test_effort_is_deterministic(playbooks):
    assert assess(playbooks)["effort"] == assess(playbooks)["effort"]


def test_dependencies_and_overlap_add_effort(playbooks):
    plain = assess(playbooks, value="high")["effort"]
    busy = assess(playbooks, value="high", prof=profile(integrations=["A", "B"], extensions=["X"], current_state="EXISTING_EQUIVALENT"))["effort"]
    assert busy["high"] > plain["high"] and busy["low"] > plain["low"]


def test_narrow_changes_cost_less_than_broad_ones(playbooks):
    assert assess(playbooks, value="incremental")["effort"]["high"] < assess(playbooks, value="high")["effort"]["high"]


# ── 9. impact ────────────────────────────────────────────────────────────────

def test_integrations_raise_integration_impact(playbooks):
    none = assess(playbooks)["impact_levels"]["integration"]
    three = assess(playbooks, prof=profile(integrations=["A", "B", "C"]))["impact_levels"]["integration"]
    assert none in ("None", "Low") and three == "High"


def test_an_extension_is_flagged_as_overlap(playbooks):
    f = assess(playbooks, prof=profile(extensions=["Custom approval rule"]))
    assert f["impact_levels"]["extensions"] == "Medium" and "overlap" in f["flags"]
    assert any("Custom approval rule" in p["text"] for p in f["possible_impact"] if p["label"] == "Extensions")


def test_narrow_features_do_not_inherit_high_area_defaults(playbooks):
    f = assess(playbooks, module="SCM", area="B2B Messaging", value="incremental", scope=("SCM",), prof=profile("SCM::B2B Messaging"))
    assert f["impact_levels"]["security"] in ("None", "Low")


def test_unknown_impact_is_not_reported_as_none(playbooks):
    f = assess(playbooks)
    texts = {p["label"]: p["text"] for p in f["possible_impact"]}
    assert texts["Integrations"] == "No known impact identified from current project information."


def test_risk_critical_is_not_casual(r26c):
    assert not any(f["risk"] and f["risk"]["level"] == "Critical" for f in r26c["features"])
    assert all(f["risk"]["reason"] for f in r26c["features"] if f["risk"])


# ── 10. recommendation ───────────────────────────────────────────────────────

def test_existing_equivalent_configuration_becomes_review_first(playbooks):
    f = assess(playbooks, prof=profile(current_state="EXISTING_EQUIVALENT", state_note="A custom rule covers this."))
    assert f["relevance"] == fa.RELEVANT and f["recommendation"] == "Review First"
    assert f["current_state_note"] == "A custom rule covers this."


def test_relevant_low_risk_feature_can_be_adopted(playbooks):
    f = assess(playbooks, value="high", area="Purchasing", module="Procurement", scope=("Procurement",), prof=profile("Procurement::Purchasing"))
    assert f["recommendation"] in ("Adopt", "Review First")
    assert f["recommendation_reason"]


def test_newness_alone_never_recommends_adoption(r26c):
    for f in r26c["features"]:
        if f["relevance"] in (fa.NOT_RELEVANT, fa.ALREADY_ADOPTED):
            assert f["recommendation"] == "No Action"


def test_potentially_relevant_low_impact_is_monitored(playbooks):
    f = assess(playbooks, value="incremental", prof={"areas": {"Finance::Payables": {"coverage": "not_mapped"}}})
    assert f["relevance"] == fa.POTENTIALLY_RELEVANT and f["recommendation"] == "Monitor"


def test_retired_features_are_reviewed_first(playbooks):
    f = assess(playbooks, change_type="removed")
    assert f["recommendation"] == "Review First"


def test_opt_in_is_stated_and_nothing_is_called_mandatory(r26c):
    blob = json.dumps(r26c).lower()
    assert "mandatory" not in blob and "oracle recommends" not in blob


# ── 11. filters ──────────────────────────────────────────────────────────────

def test_filters_operate_on_the_same_dataset(r26c):
    fs = r26c["features"]
    rel = fa.filter_features(fs, {"relevance": [fa.RELEVANT]})
    assert rel and all(f["relevance"] == fa.RELEVANT for f in rel)
    both = fa.filter_features(fs, {"relevance": [fa.RELEVANT], "module": ["SCM"]})
    assert both and all(f["module"] == "SCM" for f in both) and len(both) < len(rel)
    assert len(fa.filter_features(fs, {})) == len(fs)


def test_filter_by_impact_effort_recommendation_flag(r26c):
    fs = r26c["features"]
    assert all(f["impact"] == "High" for f in fa.filter_features(fs, {"impact": "High"}))
    band = next(f["effort_band"] for f in fs if f["effort_band"])
    assert all(f["effort_band"] == band for f in fa.filter_features(fs, {"effort_band": [band]}))
    assert all(f["recommendation"] == "Review First" for f in fa.filter_features(fs, {"recommendation": ["Review First"]}))
    assert all("overlap" in f["flags"] for f in fa.filter_features(fs, {"flag": "overlap"}))


def test_search_covers_name_module_area_description_and_reason(r26c):
    fs = r26c["features"]
    assert fa.filter_features(fs, {"query": "supplier qualification"})
    assert all(f["module"] == "HCM" for f in fa.filter_features(fs, {"query": "hcm"}) if "hcm" in f["module"].lower() and "hcm" not in f["name"].lower())
    assert fa.filter_features(fs, {"query": "not part of the current implementation scope"})
    assert fa.filter_features(fs, {"query": "zzzzzz-no-such"}) == []


# ── 12. dashboard counts ─────────────────────────────────────────────────────

def test_summary_counts_equal_the_features(r26c):
    s, fs = r26c["summary"], r26c["features"]
    assert s["total_features"] == len(fs)
    assert sum(s["relevance_counts"].values()) == len(fs)
    for key, n in s["relevance_counts"].items():
        assert n == sum(1 for f in fs if f["relevance"] == key)
    assert s["relevant_to_project"] == s["relevance_counts"]["RELEVANT"] + s["relevance_counts"]["REVIEW_REQUIRED"]
    assert s["high_impact"] == sum(1 for f in fs if f["impact"] == "High")
    assert s["recommended_for_review"] == sum(1 for f in fs if f["recommendation"] == "Review First")
    assert sum(s["recommendation_counts"].values()) == len(fs)
    assert sum(sum(m.values()) for m in s["by_module"].values()) == len(fs)


def test_effort_total_counts_only_work_that_will_be_planned(r26c):
    planned = [f for f in r26c["features"] if f["effort"] and f["recommendation"] != "No Action"]
    assert r26c["summary"]["effort"]["low"] == round(sum(f["effort"]["low"] for f in planned))
    assert all(f["effort"] is None for f in r26c["features"] if f["relevance"] in (fa.NOT_RELEVANT, fa.ALREADY_ADOPTED))


def test_action_counts_match_their_filters(r26c):
    # The count is shown as a separate UI badge next to the label (not
    # embedded in the label text) to avoid rendering the number twice.
    assert r26c["actions"]
    for a in r26c["actions"]:
        assert a["count"] == len(fa.filter_features(r26c["features"], a["filter"])) > 0


def test_summary_total_is_independent_of_relevance_to_the_project(r26c, profile685):
    narrow = fa.analyze("26C", ["Finance"], profile685)
    assert narrow["summary"]["total_features"] == r26c["summary"]["total_features"]
    assert narrow["summary"]["relevant_to_project"] < r26c["summary"]["relevant_to_project"]


# ── 13. detail content ───────────────────────────────────────────────────────

def test_relevant_features_carry_full_detail(r26c):
    actionable = [f for f in r26c["features"] if f["relevance"] in fa.ACTIONABLE]
    assert actionable
    for f in actionable:
        assert f["config_steps"] and f["test_areas"] and f["test_scope"] and f["processes"]
        assert {s["category"] for s in f["test_scope"]} == {"Functional", "Regression", "Negative", "Security", "Integration", "End-to-end", "User acceptance"}
        assert f["effort"]["breakdown"] and f["effort"]["main_drivers"]
        assert f["impact"] in ("Low", "Medium", "High") and f["risk"]["level"] in fa.RISK_LEVELS
        assert f["provenance"]


def test_not_relevant_features_carry_no_adoption_work(r26c):
    for f in (x for x in r26c["features"] if x["relevance"] == fa.NOT_RELEVANT):
        assert f["config_steps"] == [] and f["test_scope"] == [] and f["priority"] == "none"


# ── 14. isolation of project data ────────────────────────────────────────────

def test_profile_belongs_to_one_project_only():
    assert fa.has_profile(685) and not fa.has_profile(12)
    assert fa.load_project_profile(12) == {}


def test_a_project_without_a_profile_does_not_inherit_another_projects_facts(profile685):
    mine = fa.analyze("26C", SCOPE, profile685)
    other = fa.analyze("26C", SCOPE, fa.load_project_profile(12))
    assert other["has_profile"] is False
    assert other["summary"]["relevance_counts"]["ALREADY_ADOPTED"] == 0
    assert mine["summary"]["relevance_counts"]["ALREADY_ADOPTED"] > 0
    assert other["summary"]["relevance_counts"]["RELEVANT"] == 0


def test_profile_ids_cannot_escape_the_data_directory():
    with pytest.raises((ValueError, TypeError)):
        fa.has_profile("../../etc/passwd")


# ── dataset integrity ────────────────────────────────────────────────────────

def test_every_relevance_status_appears_in_the_seed(r26c):
    assert all(n > 0 for n in r26c["summary"]["relevance_counts"].values())
    assert set(f["recommendation"] for f in r26c["features"]) >= {"Adopt", "Review First", "Consider", "No Action"}
    assert len({f["effort_band"] for f in r26c["features"] if f["effort_band"]}) >= 3


def test_validation_rejects_bad_datasets(playbooks):
    good = {"features": [feat()]}
    fa.validate_release(good, playbooks)
    with pytest.raises(fa.FeatureAdoptionError):
        fa.validate_release({"features": []}, playbooks)
    with pytest.raises(fa.FeatureAdoptionError):
        fa.validate_release({"features": [feat(area="Nowhere")]}, playbooks)
    with pytest.raises(fa.FeatureAdoptionError):
        fa.validate_release({"features": [feat(), feat()]}, playbooks)
    with pytest.raises(fa.FeatureAdoptionError):
        fa.validate_release({"features": [feat(value="huge")]}, playbooks)
    with pytest.raises(fa.FeatureAdoptionError):
        fa.validate_profile({"areas": {"Finance::Payables": {"coverage": "sometimes"}}})


def test_seed_data_has_no_placeholder_wording():
    for path in (fa.DATA_DIR).rglob("*.json"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\b(demo|dummy|mock|lorem)\b", text, re.I), path.name


def test_empty_scope_assesses_every_module_and_says_so():
    from core import feature_adoption as fa
    release = fa.list_releases()[0]["release"]
    for scope in ([], ["Not A Module"]):
        r = fa.analyze(release, scope, None)
        assert r["scope_assumed"] is True
        assert r["summary"]["relevance_counts"]["NOT_RELEVANT"] == 0
    assert fa.analyze(release, ["HCM"], None)["scope_assumed"] is False
