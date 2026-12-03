"""scripts/run_monthly_maintenance.py (OPS-028) — runs against a throwaway tree in tmp_path."""
import importlib
import sqlite3
import sys
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
maint = importlib.import_module("run_monthly_maintenance")


def _make_portal_db(root: Path) -> Path:
    (root / "data").mkdir(parents=True, exist_ok=True)
    db_path = root / "data" / "portal.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""CREATE TABLE audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT, user_id INTEGER DEFAULT 0,
        project_id TEXT DEFAULT '', resource_id TEXT DEFAULT '', metadata_json TEXT DEFAULT '{}',
        created_at REAL)""")
    now = time.time()
    for i in range(15):
        conn.execute("INSERT INTO audit_log (event, resource_id, created_at) VALUES (?,?,?)",
                     ("login_failed", "attacker@example.com", now - i))
    conn.execute("INSERT INTO audit_log (event, resource_id, created_at) VALUES (?,?,?)",
                 ("login_failed", "ordinary.user@example.com", now))
    conn.commit()
    conn.close()
    return db_path


def test_sqlite_optimize_runs_cleanly_on_a_wal_database(tmp_path):
    db_path = _make_portal_db(tmp_path)
    result = maint._optimize_sqlite(db_path)
    assert result["status"] == "ok"
    assert result["journal_mode"] == "wal"
    assert result["wal_checkpoint"] is not None


def test_sqlite_optimize_skips_a_missing_database(tmp_path):
    result = maint._optimize_sqlite(tmp_path / "data" / "nope.db")
    assert result["status"] == "skipped"


def test_login_failed_burst_report_flags_the_actor_over_the_threshold(tmp_path):
    db_path = _make_portal_db(tmp_path)
    report = maint._login_failed_burst_report(db_path, days=30)
    assert report["status"] == "ok"
    assert report["total_login_failed"] == 16
    actors = {b["actor"]: b["count"] for b in report["actors_with_more_than_10_failures"]}
    assert actors == {"attacker@example.com": 15}
    assert "ordinary.user@example.com" not in actors


def test_login_failed_burst_report_skips_when_table_or_db_missing(tmp_path):
    (tmp_path / "data").mkdir()
    empty_db = tmp_path / "data" / "portal.db"
    sqlite3.connect(str(empty_db)).close()
    report = maint._login_failed_burst_report(empty_db)
    assert report["status"] == "skipped"
    assert maint._login_failed_burst_report(tmp_path / "data" / "nope.db")["status"] == "skipped"


def test_main_runs_end_to_end_without_raising(tmp_path, capsys):
    _make_portal_db(tmp_path)
    rc = maint.main(["--root", str(tmp_path), "--json"])
    assert rc == 0
    out = capsys.readouterr().out
    assert '"sqlite_optimize"' in out
    assert '"login_failed_report"' in out
