"""The current-cycle route must clear ANALYZING once its impact job has ended.

The auto-trigger sets status=ANALYZING and nothing else used to clear it, so
the Release Window card read "Analyzing…" forever after the job finished.
"""
import asyncio

import pytest

import app
import core.release_calendar as release_calendar
import core.release_cycle as release_cycle


@pytest.fixture
def route(monkeypatch):
    writes = []
    state = {"cycle": {"id": 7, "release": "26C", "status": "ANALYZING", "impact_job_id": "job-1"}, "job": None}

    async def fake_update(cycle_id, **fields):
        writes.append(fields)
        return {**state["cycle"], **fields}

    async def fake_get_job(_job_id):
        return state["job"]

    async def fake_get_project(_pid, _user):
        return {"id": 685}

    async def fake_cycle(_pid, _release=None):
        return dict(state["cycle"])

    async def fake_checklist(_pid, _release):
        return {"analysis_ready": False, "checks": []}

    async def no_load(*_a, **_k):
        raise app.HTTPException(404)

    monkeypatch.setattr(app, "_release_cycle_enabled", lambda _pid: True)
    monkeypatch.setattr(app._db, "get_project_for_user", fake_get_project)
    monkeypatch.setattr(app._db, "update_release_cycle", fake_update)
    monkeypatch.setattr(app._db, "get_job_by_id", fake_get_job)
    monkeypatch.setattr(app, "_load_authorized_completed_impact_job", no_load)
    monkeypatch.setattr(release_cycle, "get_or_create_cycle", fake_cycle)
    monkeypatch.setattr(release_cycle, "compute_setup_checklist", fake_checklist)
    monkeypatch.setattr(release_calendar, "active_release", lambda: {"release": "26D"})

    def call(job_status):
        state["job"] = {"status": job_status}
        return asyncio.run(app.release_cycle_current(685, app.BackgroundTasks(), {"id": 1})), writes

    return call


@pytest.mark.parametrize("job_status,expected", [("complete", "ANALYZED"), ("failed", "ANALYSIS_FAILED")])
def test_finished_job_moves_cycle_off_analyzing(route, job_status, expected):
    data, writes = route(job_status)
    assert data["cycle"]["status"] == expected
    assert writes == [{"status": expected}]


def test_running_job_keeps_analyzing(route):
    data, writes = route("analyzing")
    assert data["cycle"]["status"] == "ANALYZING"
    assert writes == []
