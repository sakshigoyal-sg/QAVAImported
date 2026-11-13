"""OPS-013: the daily LLM cost cap must survive a process restart.

Runs against an isolated temporary SQLite DB (monkeypatch core.database.DB_PATH),
never data/portal.db — same pattern as tests/test_webhook_security.py.
"""
import importlib

import pytest

import core.database as _database
from core.cost_tracker import CostTracker
import core.cost_tracker_store as cts


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "isolated_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


def test_fresh_tracker_starts_at_zero_with_no_prior_row():
    t = CostTracker()
    stats = t.stats()
    assert stats["daily_cost_usd"] == 0.0
    assert stats["daily_tokens"] == 0


def test_record_persists_and_a_new_tracker_restores_it():
    t1 = CostTracker()
    t1.record(provider="anthropic", tokens_used=1000)
    assert t1.stats()["daily_cost_usd"] > 0

    # Simulate a restart: a brand-new CostTracker instance (as module import would
    # create) must pick up the SAME day's spend from the durable store, not reset to 0.
    t2 = CostTracker()
    assert t2.stats()["daily_cost_usd"] == pytest.approx(t1.stats()["daily_cost_usd"])
    assert t2.stats()["daily_tokens"] == t1.stats()["daily_tokens"]


def test_record_llm_call_also_persists_across_restart():
    t1 = CostTracker()
    t1.record_llm_call(provider="groq", model="x", input_tokens=500, output_tokens=200)
    spent = t1.stats()["daily_cost_usd"]
    assert spent > 0

    t2 = CostTracker()
    assert t2.stats()["daily_cost_usd"] == pytest.approx(spent)


def test_multiple_restarts_accumulate_not_reset():
    t1 = CostTracker()
    t1.record(provider="anthropic", tokens_used=1000)
    t2 = CostTracker()
    t2.record(provider="anthropic", tokens_used=1000)
    t3 = CostTracker()
    assert t3.stats()["daily_tokens"] == 2000


def test_persist_failure_is_logged_and_does_not_raise(monkeypatch, caplog):
    t = CostTracker()

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(cts, "save_today", boom)
    with caplog.at_level("ERROR"):
        t.record(provider="anthropic", tokens_used=10)   # must not raise
    assert any("could not persist" in r.message for r in caplog.records)
    # in-memory counter is unaffected by the persistence failure
    assert t.stats()["daily_tokens"] == 10


def test_load_failure_falls_back_to_zero_and_logs(monkeypatch, caplog):
    def boom(_day):
        raise RuntimeError("db locked")

    monkeypatch.setattr(cts, "load_today", boom)
    with caplog.at_level("ERROR"):
        t = CostTracker()
    assert t.stats()["daily_cost_usd"] == 0.0
    assert any("could not load persisted" in r.message for r in caplog.records)


def test_a_different_utc_day_is_not_restored(monkeypatch):
    t1 = CostTracker()
    t1.record(provider="anthropic", tokens_used=1000)

    # Force the "restart" to look like it happened on a different UTC day.
    monkeypatch.setattr(CostTracker, "_utc_day", staticmethod(lambda: t1._day_epoch + 1))
    t2 = CostTracker()
    assert t2.stats()["daily_tokens"] == 0


def test_save_and_load_today_round_trip_directly():
    cts.save_today(12345, 3.5, 7000)
    row = cts.load_today(12345)
    assert row == {"cost_usd": 3.5, "tokens": 7000}
    assert cts.load_today(99999) is None
