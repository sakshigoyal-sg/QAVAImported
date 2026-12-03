"""Feature Adoption routes: project scoping and request validation."""
import asyncio

import pytest

import app


@pytest.fixture
def routes(monkeypatch):
    projects = {
        685: {"id": 685, "name": "Oracle Multi-Pillar Fusion Rollout", "modules_scope": ["SCM", "Finance", "Procurement", "Projects", "Manufacturing"]},
        12: {"id": 12, "name": "Another client", "modules_scope": ["HCM"]},
    }

    async def fake_project(pid, user):
        return projects.get(pid) if pid in user.get("visible", ()) else None

    monkeypatch.setattr(app._db, "get_project_for_user", fake_project)
    return lambda coro: asyncio.run(coro)


USER = {"id": 1, "visible": (685, 12)}


def _shipped():
    from core import release_calendar
    return release_calendar.current_verified_release()["release"]


def test_releases_list_has_a_default(routes):
    data = routes(app.feature_adoption_releases(USER))
    assert [r["release"] for r in data["releases"]][:2] == ["26C", "26D"]
    assert data["default"] == _shipped()      # the last release Oracle has shipped, per the calendar


def test_assessment_defaults_to_the_published_release(routes):
    data = routes(app.feature_adoption_assessment(685, None, USER))
    assert data["release"]["code"] == _shipped()
    assert data["project"]["id"] == 685
    assert data["summary"]["total_features"] == len(data["features"])
    assert [r["release"] for r in data["releases"]] == ["26C", "26D"]


def test_release_selection_changes_the_assessment(routes):
    c = routes(app.feature_adoption_assessment(685, "26C", USER))
    d = routes(app.feature_adoption_assessment(685, "26d", USER))
    # 26D's curated dataset (2026-10-05) is real but deliberately narrower
    # than 26C's — not a placeholder any more, see test_feature_adoption.py.
    assert d["release"]["code"] == "26D" and d["summary"]["provisional"] is False
    assert d["summary"]["total_features"] != c["summary"]["total_features"]


def test_inaccessible_project_is_not_found(routes):
    with pytest.raises(app.HTTPException) as exc:
        routes(app.feature_adoption_assessment(685, None, {"id": 2, "visible": ()}))
    assert exc.value.status_code == 404


def test_unknown_project_is_not_found(routes):
    with pytest.raises(app.HTTPException) as exc:
        routes(app.feature_adoption_assessment(999, None, USER))
    assert exc.value.status_code == 404


@pytest.mark.parametrize("release,status", [("bogus", 422), ("../x", 422), ("29Z", 404)])
def test_bad_release_codes(routes, release, status):
    with pytest.raises(app.HTTPException) as exc:
        routes(app.feature_adoption_assessment(685, release, USER))
    assert exc.value.status_code == status


def test_each_project_is_judged_on_its_own_scope_and_profile(routes):
    mine = routes(app.feature_adoption_assessment(685, "26C", USER))
    other = routes(app.feature_adoption_assessment(12, "26C", USER))
    assert mine["has_profile"] is True and other["has_profile"] is False
    assert other["scope_modules"] == ["HCM"]
    assert all(f["relevance"] == "NOT_RELEVANT" for f in other["features"] if f["module"] != "HCM")
    assert not any(f["relevance"] == "RELEVANT" for f in other["features"])
    assert mine["summary"]["relevant_to_project"] > other["summary"]["relevant_to_project"]



@pytest.mark.parametrize("endpoint", ["catalog", "default_assessment"])
def test_default_view_lists_the_release_catalog_once(routes, monkeypatch, endpoint):
    from core import feature_adoption as fa

    original = fa.list_releases
    calls = []

    def list_releases():
        calls.append(None)
        return original()

    monkeypatch.setattr(fa, "list_releases", list_releases)
    if endpoint == "catalog":
        result = routes(app.feature_adoption_releases(USER))
        assert result["default"] in {row["release"] for row in result["releases"]}
    else:
        result = routes(app.feature_adoption_assessment(685, None, USER))
        assert result["releases"]
    assert len(calls) == 1
