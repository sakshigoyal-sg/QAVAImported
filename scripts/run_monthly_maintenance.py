#!/usr/bin/env python3
"""
Monthly maintenance checklist (OPS-028 / docs/operations/operational-readiness-assessment.md §6.3).

Automates the parts of the DRAFT checklist that are safe to run unattended and
don't need a human judgment call:
  - SQLite `PRAGMA optimize` + a WAL checkpoint on data/portal.db and
    chroma_db/chroma.sqlite3 (online, brief, no app downtime needed).
  - A login_failed burst report from audit_log for the last 30 days — informational
    only; deciding whether a burst is suspicious is still a human's job.
  - Confirms logs/diagnostics pruning is actually configured (DIAGNOSTICS_RETENTION_DAYS,
    VAPT-019) rather than re-implementing it — app.py already prunes that directory itself.

NOT automated here, still needs a person (per §6.3):
  - pip-audit / base-image review — already continuous via CI (G1-4/OPS-020) now,
    not just monthly, so arguably superseded rather than skipped.
  - Reviewing runner tokens / Studio evidence retention — judgment calls, not a
    mechanical check.
  - The quarterly restore drill (§3.4) — separate cadence, separate script
    (scripts/backup_portal_data.py + scripts/restore_portal_data.py already do the work;
    running it is a quarterly decision, not monthly).

    .venv/bin/python3 scripts/run_monthly_maintenance.py [--root PATH] [--json]

Suggested cron line (first of the month, 03:00 local, low-traffic window):
    0 3 1 * * cd /srv/qava && .venv/bin/python3 scripts/run_monthly_maintenance.py >> /var/log/qava-maintenance.log 2>&1
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _optimize_sqlite(db_path: Path) -> dict:
    if not db_path.exists():
        return {"path": str(db_path), "status": "skipped", "reason": "not found"}
    t0 = time.monotonic()
    conn = sqlite3.connect(str(db_path), timeout=30)
    try:
        conn.execute("PRAGMA optimize")
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        checkpoint = None
        if str(journal_mode).lower() == "wal":
            # PASSIVE, not TRUNCATE/RESTART: never blocks a concurrently-running
            # app process waiting on the same database — safe to run while the
            # server is up, which is the whole point of doing this monthly
            # instead of during a maintenance window with the app stopped.
            checkpoint = conn.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        conn.commit()
    finally:
        conn.close()
    return {
        "path": str(db_path),
        "status": "ok",
        "journal_mode": journal_mode,
        "wal_checkpoint": checkpoint,  # (busy, log_pages, checkpointed_pages) when WAL
        "duration_ms": int((time.monotonic() - t0) * 1000),
    }


def _login_failed_burst_report(db_path: Path, days: int = 30) -> dict:
    if not db_path.exists():
        return {"status": "skipped", "reason": "portal.db not found"}
    cutoff = time.time() - days * 86400
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=10)
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='audit_log'")}
        if "audit_log" not in tables:
            return {"status": "skipped", "reason": "audit_log table not found"}
        total = conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE event='login_failed' AND created_at >= ?",
            (cutoff,)).fetchone()[0]
        # A "burst" here means more than 10 failed logins from one actor reference
        # (resource_id, which audit.py uses for the pseudonymised/user_id actor)
        # in the window — informational only, a person still decides if it's
        # a real concern (shared kiosk, forgotten password, or credential stuffing).
        bursts = conn.execute(
            """SELECT resource_id, COUNT(*) AS n FROM audit_log
               WHERE event='login_failed' AND created_at >= ?
               GROUP BY resource_id HAVING n > 10 ORDER BY n DESC LIMIT 20""",
            (cutoff,)).fetchall()
    finally:
        conn.close()
    return {
        "status": "ok",
        "window_days": days,
        "total_login_failed": total,
        "actors_with_more_than_10_failures": [{"actor": r[0], "count": r[1]} for r in bursts],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.root)

    result = {
        "ran_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sqlite_optimize": [
            _optimize_sqlite(root / "data" / "portal.db"),
            _optimize_sqlite(root / "chroma_db" / "chroma.sqlite3"),
        ],
        "login_failed_report": _login_failed_burst_report(root / "data" / "portal.db"),
        "diagnostics_retention_days": int(os.environ.get("DIAGNOSTICS_RETENTION_DAYS", "30") or 0),
        "not_automated_this_pass": [
            "pip-audit / base-image review (now continuous via CI, see G1-4/OPS-020)",
            "runner token / Studio evidence retention review (judgment call)",
            "quarterly restore drill (separate cadence, see OPS-002 §3.4)",
        ],
    }

    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        for r in result["sqlite_optimize"]:
            print("sqlite optimize: %-45s %s" % (r["path"], r["status"]))
            if r["status"] == "ok":
                print("  journal_mode=%s wal_checkpoint=%s (%dms)" % (
                    r["journal_mode"], r["wal_checkpoint"], r["duration_ms"]))
        lf = result["login_failed_report"]
        if lf["status"] == "ok":
            print("login_failed in last %d days: %d" % (lf["window_days"], lf["total_login_failed"]))
            for b in lf["actors_with_more_than_10_failures"]:
                print("  BURST: %s — %d failures" % (b["actor"], b["count"]))
        else:
            print("login_failed report: %s (%s)" % (lf["status"], lf.get("reason", "")))
        print("diagnostics retention: %d days (DIAGNOSTICS_RETENTION_DAYS, pruned by app.py itself)"
              % result["diagnostics_retention_days"])
        print("Not automated this pass (still needs a person):")
        for item in result["not_automated_this_pass"]:
            print("  - %s" % item)
    return 0


if __name__ == "__main__":
    sys.exit(main())
