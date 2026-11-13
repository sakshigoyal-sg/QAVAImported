"""OPS-015: missed Automation Studio schedule runs must be visible, not silently
dropped, when the worker was not running to claim them.

Isolated temp SQLite DB (monkeypatch core.database.DB_PATH), same pattern as
tests/test_webhook_security.py — never data/portal.db, and the worker process
itself is never started.
"""
import time

import pytest

import core.database as _database
from core.automation_studio import service, store


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "isolated_portal.db")
    store.init_schema_sync()
    yield


def _make_schedule(next_run_at, interval_minutes=10, daily_at=""):
    return store.save_schedule(1, 1, {
        "name": "nightly regression", "suite_id": 1, "environment_id": 1,
        "interval_minutes": interval_minutes, "daily_at": daily_at, "next_run_at": next_run_at,
    })


def test_not_overdue_schedule_reports_no_misses():
    now = time.time()
    sched = _make_schedule(next_run_at=now + 60)
    assert service.missed_run_estimate(sched, now) == 0
    assert service.record_missed_schedules(now) == []


def test_overdue_interval_schedule_counts_missed_runs():
    now = time.time()
    # next_run_at is 95 minutes behind now, interval is 10 min -> 9 whole intervals missed.
    sched = _make_schedule(next_run_at=now - 95 * 60, interval_minutes=10)
    assert service.missed_run_estimate(sched, now) == 9

    found = service.record_missed_schedules(now)
    assert len(found) == 1
    assert found[0]["schedule_id"] == sched["id"]
    assert found[0]["missed"] == 9
    assert found[0]["missed_run_count_total"] == 9

    stored = store.list_schedules(1)[0]
    assert stored["missed_run_count"] == 9


def test_record_missed_schedules_does_not_touch_next_run_at():
    now = time.time()
    sched = _make_schedule(next_run_at=now - 95 * 60, interval_minutes=10)
    service.record_missed_schedules(now)
    stored = store.list_schedules(1)[0]
    assert stored["next_run_at"] == sched["next_run_at"]


def test_missed_run_count_accumulates_across_multiple_checks():
    now = time.time()
    sched = _make_schedule(next_run_at=now - 95 * 60, interval_minutes=10)
    service.record_missed_schedules(now)
    # Simulate the worker going down again and coming back later without the
    # schedule ever being advanced in between.
    later = now + 50 * 60
    service.record_missed_schedules(later)
    stored = store.list_schedules(1)[0]
    assert stored["missed_run_count"] > 9


def test_daily_schedule_missed_estimate_uses_one_day_intervals():
    now = time.time()
    sched = _make_schedule(next_run_at=now - 3 * 86400 - 60, daily_at="02:00", interval_minutes=0)
    assert service.missed_run_estimate(sched, now) == 3


def test_disabled_schedule_is_not_checked():
    now = time.time()
    sched = _make_schedule(next_run_at=now - 95 * 60, interval_minutes=10)
    store.update_schedule(1, sched["id"], {"enabled": 0})
    assert service.record_missed_schedules(now) == []


def test_schedule_without_cadence_is_not_counted_as_missed():
    now = time.time()
    sched = _make_schedule(next_run_at=now - 95 * 60, interval_minutes=0, daily_at="")
    assert service.missed_run_estimate(sched, now) == 0
