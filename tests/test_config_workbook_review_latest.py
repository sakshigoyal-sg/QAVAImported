"""Saved config workbook review: Release Assurance's Config book tile reopens
the last review linked to a project, scoped to projects the user can see."""
import asyncio
import json

import pytest

import app


@pytest.fixture
def routes(monkeypatch, tmp_path):
    projects = {685: {"id": 685, "name": "Oracle Multi-Pillar Fusion Rollout"}, 12: {"id": 12, "name": "Another client"}}

    async def fake_project(pid, user):
        return projects.get(pid) if pid in user.get("visible", ()) else None

    monkeypatch.setattr(app._db, "get_project_for_user", fake_project)
    monkeypatch.setattr(app, "_CONFIG_WORKBOOK_REVIEW_DIR", tmp_path / "reviews")
    return lambda coro: asyncio.run(coro)


USER = {"id": 1, "visible": (685, 12)}
REVIEW = {
    "success": True,
    "filename": "Order_to_Cash_Financials_Config_Workbook.xlsx",
    "validation": {"completeness_score": 58, "high_risk_tbd_items": [{"parameter": "Tax Determination Rules", "sheet": "Tax"}]},
    "reviewed_at": 1790570866.0,
}


def _body(resp):
    return json.loads(resp.body)


def test_saved_review_is_returned_in_full(routes):
    app._save_config_workbook_review(685, REVIEW)
    data = _body(routes(app.config_workbook_review_latest(685, USER)))
    assert data == REVIEW
    assert data["validation"]["high_risk_tbd_items"][0]["parameter"] == "Tax Determination Rules"


def test_a_newer_review_replaces_the_older_one(routes):
    app._save_config_workbook_review(685, REVIEW)
    app._save_config_workbook_review(685, {**REVIEW, "validation": {"completeness_score": 91, "high_risk_tbd_items": []}})
    data = _body(routes(app.config_workbook_review_latest(685, USER)))
    assert data["validation"]["completeness_score"] == 91


def test_no_saved_review_is_not_found(routes):
    with pytest.raises(app.HTTPException) as exc:
        routes(app.config_workbook_review_latest(685, USER))
    assert exc.value.status_code == 404


def test_reviews_are_kept_per_project(routes):
    app._save_config_workbook_review(685, REVIEW)
    with pytest.raises(app.HTTPException) as exc:
        routes(app.config_workbook_review_latest(12, USER))
    assert exc.value.status_code == 404


def test_project_the_user_cannot_see_is_not_found(routes):
    app._save_config_workbook_review(685, REVIEW)
    with pytest.raises(app.HTTPException) as exc:
        routes(app.config_workbook_review_latest(685, {"id": 2, "visible": ()}))
    assert exc.value.status_code == 404


def test_saved_path_is_built_from_the_integer_id(routes):
    path = app._config_workbook_review_path("685")
    assert path.name == "project_685_latest.json"
    with pytest.raises(ValueError):
        app._config_workbook_review_path("../685")
