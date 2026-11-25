"""Feature Adoption: unknown scope is not a plan; a profile only describes its own project."""
import asyncio

import pytest

import app
from core import feature_adoption as fa

SCOPE = ["Finance", "Procurement", "SCM"]


def test_a_project_with_no_scope_gets_no_invented_effort_total():
    """With no modules in scope every module is assessed, and the project-level total used to read
    '118–294 days' - a plan built on a scope nobody stated."""
    result = fa.analyze("26D", [], {})
    assert result["scope_assumed"] is True
    assert result["summary"]["effort"] is None
    assert "no modules are in scope" in result["summary"]["effort_note"]
    # ... every feature stays "potentially relevant", i.e. unconfirmed, not recommended work
    assert result["summary"]["relevance_counts"][fa.RELEVANT] == 0


def test_a_project_with_a_stated_scope_still_gets_its_total():
    result = fa.analyze("26D", SCOPE, fa.load_project_profile(685, "Oracle Multi-Pillar Fusion Rollout"))
    assert result["scope_assumed"] is False
    assert result["summary"]["effort"] and result["summary"]["effort"]["high"] >= result["summary"]["effort"]["low"] > 0


def test_unrecognised_modules_are_treated_like_no_scope():
    result = fa.analyze("26D", ["Basket Weaving"], {})
    assert result["scope_assumed"] is True and result["summary"]["effort"] is None


def test_assessment_is_deterministic():
    profile = fa.load_project_profile(685, "Oracle Multi-Pillar Fusion Rollout")
    assert fa.analyze("26D", SCOPE, profile) == fa.analyze("26D", SCOPE, profile)


def test_no_feature_carries_guessed_how_to_enable_or_effort_fields():
    """The release dataset must not contain fields the playbook cannot back; effort is derived from the
    area playbook and labelled as planning guidance in the provenance."""
    result = fa.analyze("26D", SCOPE, {})
    for f in result["features"]:
        assert "how_to_enable" not in f and "benefits" not in f
        if f["effort"]:
            assert f["effort"]["low"] <= f["effort"]["high"]
            assert any("not an Oracle statement" in p["source"] for p in f["provenance"])


# ── a profile only applies to the project it describes ───────────────────────

def test_a_profile_is_not_applied_to_a_different_project_with_the_same_id():
    right = fa.load_project_profile(685, "Oracle Multi-Pillar Fusion Rollout")
    assert right and right["project_name"] == "Oracle Multi-Pillar Fusion Rollout"
    assert fa.load_project_profile(685, "  oracle multi-pillar fusion rollout ") == right      # case/space-insensitive
    assert fa.load_project_profile(685, "Some Other Customer Rollout") == {}                      # same id, other project


def test_a_profile_is_still_found_when_no_name_is_known():
    assert fa.load_project_profile(685)                      # callers without a name keep working


def test_the_name_is_the_portable_key_when_the_id_differs():
    profile = fa.load_project_profile(9999, "Oracle Multi-Pillar Fusion Rollout")
    assert profile and profile["project_id"] == 685


# ── errors / routes ──────────────────────────────────────────────────────────

def test_unreadable_data_file_message_does_not_leak_the_path(monkeypatch, tmp_path):
    (tmp_path / "releases").mkdir()
    (tmp_path / "releases" / "26X.json").write_text("{broken")
    monkeypatch.setattr(fa, "DATA_DIR", tmp_path)
    with pytest.raises(fa.FeatureAdoptionError) as exc:
        fa.load_release("26X")
    assert str(tmp_path) not in str(exc.value) and "26X.json" in str(exc.value)


@pytest.fixture
def routes(monkeypatch):
    projects = {
        685: {"id": 685, "name": "Oracle Multi-Pillar Fusion Rollout", "modules_scope": ["Finance", "SCM"]},
        12: {"id": 12, "name": "Another client", "modules_scope": []},
    }

    async def fake_project(pid, user):
        return projects.get(pid)

    monkeypatch.setattr(app._db, "get_project_for_user", fake_project)
    return lambda coro: asyncio.run(coro)


def test_route_reports_the_assumed_scope_without_a_total(routes):
    data = routes(app.feature_adoption_assessment(12, "26D", {"id": 1}))
    assert data["scope_assumed"] is True and data["summary"]["effort"] is None
    assert data["has_profile"] is False


def test_route_maps_a_broken_dataset_to_a_safe_500(routes, monkeypatch, tmp_path):
    (tmp_path / "releases").mkdir()
    (tmp_path / "releases" / "26C.json").write_text("{broken")
    (tmp_path / "playbooks.json").write_text("{}")
    monkeypatch.setattr(fa, "DATA_DIR", tmp_path)
    with pytest.raises(app.HTTPException) as exc:
        routes(app.feature_adoption_assessment(685, "26C", {"id": 1}))
    assert exc.value.status_code == 500 and str(tmp_path) not in str(exc.value.detail)


# ── per-project profile controls (not-relevant features, overrides, scoped view) ──

def _finance_profile(**extra):
    return {"project_name": "x", "areas": {}, "feature_state": {}, **extra}


def test_profile_can_mark_one_feature_not_relevant_with_its_own_reason():
    fid = next(f["id"] for f in fa.load_release("26D")["features"] if f["module"] == "Finance")
    profile = _finance_profile(feature_state={fid: {"state": "UNKNOWN", "not_relevant": True, "note": "Not in the design scope."}})
    row = next(f for f in fa.analyze("26D", ["Finance"], profile)["features"] if f["id"] == fid)
    assert row["relevance"] == fa.NOT_RELEVANT and row["relevance_reason"] == "Not in the design scope."
    assert row["recommendation"] == "No Action"


def test_profile_overrides_replace_text_for_that_project_only():
    feat = next(f for f in fa.load_release("26D")["features"] if f["module"] == "Finance")
    profile = _finance_profile(feature_overrides={feat["id"]: {"description": "Project wording.", "test_areas": ["Close checklist"]}})
    mine = next(f for f in fa.analyze("26D", ["Finance"], profile)["features"] if f["id"] == feat["id"])
    other = next(f for f in fa.analyze("26D", ["Finance"], {})["features"] if f["id"] == feat["id"])
    assert mine["description"] == "Project wording." and mine["test_areas"] == ["Close checklist"]
    assert other["description"] == feat["description"]


def test_hide_out_of_scope_modules_is_opt_in():
    default = fa.analyze("26D", ["Finance"], {})
    scoped = fa.analyze("26D", ["Finance"], _finance_profile(hide_out_of_scope_modules=True))
    assert default["summary"]["relevance_counts"][fa.NOT_RELEVANT] > 0
    assert {f["module"] for f in scoped["features"]} == {"Finance"}
    assert scoped["facets"]["modules"] == ["Finance"]
    assert scoped["summary"]["total_features"] == len(scoped["features"]) < default["summary"]["total_features"]
