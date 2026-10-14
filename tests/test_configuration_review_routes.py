"""Configuration Review routes: project scoping and request validation."""
import asyncio

import pytest

import app


@pytest.fixture
def routes(monkeypatch):
    async def fake_project(pid, _user):
        return {"id": pid, "name": "Demo project"} if pid in (685, 12) else None

    async def fake_visible(_user):
        return [{"id": 685, "name": "A"}, {"id": 12, "name": "B"}]

    monkeypatch.setattr(app._db, "get_project_for_user", fake_project)
    monkeypatch.setattr(app._db, "get_visible_projects", fake_visible)
    return lambda coro: asyncio.run(coro)


def body(**kw):
    return app.ConfigurationReviewRequest(**{"reference": "US01", "compare": ["DE01", "UK01", "IN01"], **kw})


def test_projects_lists_only_those_with_a_dataset(routes):
    assert routes(app.configuration_review_projects({"id": 1})) == [{"id": 685, "name": "A"}]


def test_project_without_dataset_is_not_found(routes):
    with pytest.raises(app.HTTPException) as exc:
        routes(app.configuration_review_run(12, body(), {"id": 1}))
    assert exc.value.status_code == 404


def test_inaccessible_project_is_not_found(routes):
    with pytest.raises(app.HTTPException) as exc:
        routes(app.configuration_review_overview(999, {"id": 1}))
    assert exc.value.status_code == 404


def test_overview_lists_business_units(routes):
    data = routes(app.configuration_review_overview(685, {"id": 1}))
    assert [b["code"] for b in data["business_units"]] == ["US01", "DE01", "UK01", "IN01"]
    assert data["reference_bu"] == "US01"


def test_run_returns_the_analysis(routes):
    data = routes(app.configuration_review_run(685, body(), {"id": 1}))
    assert data["summary"]["checks_reviewed"] == len(data["results"])


@pytest.mark.parametrize("kw", [{"compare": []}, {"reference": "ZZ99"}, {"compare": ["US01"]}, {"compare": ["XX"]}])
def test_bad_requests_are_422(routes, kw):
    with pytest.raises(app.HTTPException) as exc:
        routes(app.configuration_review_run(685, body(**kw), {"id": 1}))
    assert exc.value.status_code == 422


def test_export_returns_a_workbook(routes):
    resp = routes(app.configuration_review_export(685, body(), {"id": 1}))
    assert resp.body[:2] == b"PK"
    assert "ConfigurationReview_US01" in resp.headers["content-disposition"]
