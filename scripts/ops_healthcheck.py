#!/usr/bin/env python3
"""
External health check for the QAVA portal — for cron, systemd timers or an external monitor.

    .venv/bin/python3 scripts/ops_healthcheck.py                    # human-readable
    .venv/bin/python3 scripts/ops_healthcheck.py --json             # machine-readable
    */5 * * * * cd /srv/qava && .venv/bin/python3 scripts/ops_healthcheck.py --quiet || <alert command>

    # OPS-008: post to an alert channel on failure instead of (or in addition to) relying on a
    # cron exit code. Validated with core.url_safety before any request is made — refuses a
    # private/loopback/metadata/link-local target the same way the app's own outbound webhooks do.
    OPS_ALERT_WEBHOOK=https://hooks.example.com/... .venv/bin/python3 scripts/ops_healthcheck.py --quiet
    .venv/bin/python3 scripts/ops_healthcheck.py --quiet --alert-webhook https://hooks.example.com/...

    # Suggested cron line (runs every 5 minutes; --quiet keeps cron mail down to failures only):
    */5 * * * * cd /srv/qava && .venv/bin/python3 scripts/ops_healthcheck.py --quiet

Exit code: 0 = every check passed (warnings allowed), 1 = at least one FAIL (or a WARN with --strict).
Standard library only for every check; every database access is read-only (mode=ro), nothing is
written anywhere. --alert-webhook additionally imports core.url_safety (this repo's package, not a
third-party one) to validate the webhook URL before POSTing to it with urllib (still no requests/httpx
dependency) — only reached when that flag or OPS_ALERT_WEBHOOK is actually set.

Checks
  http_health      GET <url>/health returns 200 with status "ok" within --timeout. Note /health itself is
                   static (it does not touch the DB), which is why the checks below exist.
  disk             free space on the volume holding the DB: FAIL below --min-free-gb, WARN at --warn-used-pct.
  sqlite_integrity PRAGMA quick_check (or integrity_check with --full-integrity) on data/portal.db, plus
                   chroma_db/chroma.sqlite3 (when checking the default DB) and any --extra-db.
  stalled_jobs     job_history rows still queued/running longer than JOB_STALL_SECONDS (default 3600).
                   The in-process stall reaper only fails jobs it still holds in memory; a row left behind
                   by a crash/restart stays 'queued' forever unless the durable job queue is on.
  studio_runs      Automation Studio runs RUNNING with an expired lease, or QUEUED longer than
                   --queued-max-minutes (the worker is a separate process; nothing runs without it).
  studio_runners   registered, non-revoked runners in ERROR state or not seen for --runner-stale-minutes
                   (WARN — a runner can be stopped on purpose).
  backup_freshness newest qava-backup-* manifest under --backup-dir is younger than --backup-max-age-hours
                   (only when --backup-dir is given).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
PASS, WARN, FAIL = "PASS", "WARN", "FAIL"


def _result(name: str, status: str, detail: str, **data) -> Dict:
    return {"check": name, "status": status, "detail": detail, **data}


def check_http_health(url: str, timeout: float) -> Dict:
    t = time.monotonic()
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/health", timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8") or "{}")
            ms = round((time.monotonic() - t) * 1000)
            if r.status == 200 and body.get("status") == "ok":
                return _result("http_health", PASS, "200 ok in %d ms" % ms, latency_ms=ms)
            return _result("http_health", FAIL, "HTTP %s body status=%r" % (r.status, body.get("status")), latency_ms=ms)
    except urllib.error.HTTPError as e:
        return _result("http_health", FAIL, "HTTP %s" % e.code)
    except Exception as e:  # connection refused, timeout, bad JSON
        return _result("http_health", FAIL, "%s: %s" % (type(e).__name__, e))


def check_disk(path: Path, min_free_gb: float, warn_used_pct: float) -> Dict:
    p = path if path.exists() else path.parent
    u = shutil.disk_usage(str(p))
    free_gb = u.free / 1024 ** 3
    used_pct = 100.0 * (u.total - u.free) / u.total if u.total else 0.0
    data = {"free_gb": round(free_gb, 1), "used_pct": round(used_pct, 1)}
    if free_gb < min_free_gb:
        return _result("disk", FAIL, "%.1f GB free (< %.1f GB)" % (free_gb, min_free_gb), **data)
    if used_pct >= warn_used_pct:
        return _result("disk", WARN, "%.1f%% used, %.1f GB free" % (used_pct, free_gb), **data)
    return _result("disk", PASS, "%.1f%% used, %.1f GB free" % (used_pct, free_gb), **data)


def _ro(db: Path) -> sqlite3.Connection:
    return sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True, timeout=10)


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def check_sqlite_integrity(db: Path, full: bool) -> Dict:
    if not db.exists():
        return _result("sqlite_integrity", FAIL, "database not found: %s" % db)
    t = time.monotonic()
    try:
        conn = _ro(db)
        try:
            rows = conn.execute("PRAGMA integrity_check" if full else "PRAGMA quick_check").fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _result("sqlite_integrity", FAIL, "cannot open: %s" % e)
    ms = round((time.monotonic() - t) * 1000)
    if rows == [("ok",)]:
        return _result("sqlite_integrity", PASS, "%s ok in %d ms" % ("integrity_check" if full else "quick_check", ms))
    return _result("sqlite_integrity", FAIL, "; ".join(str(r[0]) for r in rows[:5]))


def check_stalled_jobs(db: Path, stall_seconds: float, allow: int, now: Optional[float] = None) -> Dict:
    now = now or time.time()
    try:
        conn = _ro(db)
    except sqlite3.Error as e:
        return _result("stalled_jobs", FAIL, "cannot open DB: %s" % e)
    try:
        if not _has_table(conn, "job_history"):
            return _result("stalled_jobs", PASS, "no job_history table")
        rows = conn.execute("SELECT job_id, status, created_at FROM job_history "
                            "WHERE status IN ('queued','running','processing') AND created_at < ?",
                            (now - stall_seconds,)).fetchall()
        active = conn.execute("SELECT COUNT(*) FROM job_history WHERE status IN ('queued','running','processing')").fetchone()[0]
    finally:
        conn.close()
    ids = [r[0][:8] for r in rows]
    oldest_h = round((now - min(r[2] for r in rows)) / 3600, 1) if rows else 0
    data = {"stalled": len(rows), "active": active, "stalled_job_id_prefixes": ids[:10], "oldest_hours": oldest_h}
    if len(rows) > allow:
        return _result("stalled_jobs", FAIL, "%d job(s) unfinished past %ds (oldest %.1f h): %s"
                       % (len(rows), stall_seconds, oldest_h, ", ".join(ids[:5])), **data)
    return _result("stalled_jobs", PASS, "%d active, %d stalled (allowed %d)" % (active, len(rows), allow), **data)


def check_studio_runs(db: Path, queued_max_minutes: float, now: Optional[float] = None) -> Dict:
    now = now or time.time()
    conn = _ro(db)
    try:
        if not _has_table(conn, "studio_runs"):
            return _result("studio_runs", PASS, "no studio_runs table")
        expired = conn.execute("SELECT COUNT(*) FROM studio_runs WHERE status='RUNNING' AND lease_expires_at IS NOT NULL "
                               "AND lease_expires_at < ?", (now,)).fetchone()[0]
        old_q = conn.execute("SELECT COUNT(*) FROM studio_runs WHERE status='QUEUED' AND created_at < ?",
                             (now - queued_max_minutes * 60,)).fetchone()[0]
    finally:
        conn.close()
    data = {"running_lease_expired": expired, "queued_too_long": old_q}
    if expired or old_q:
        return _result("studio_runs", FAIL, "%d RUNNING with expired lease, %d QUEUED > %d min (is a worker running? "
                       "python -m core.automation_studio.worker)" % (expired, old_q, queued_max_minutes), **data)
    return _result("studio_runs", PASS, "no expired leases or stuck queue", **data)


def check_studio_runners(db: Path, stale_minutes: float, now: Optional[float] = None) -> Dict:
    now = now or time.time()
    conn = _ro(db)
    try:
        if not _has_table(conn, "studio_workers"):
            return _result("studio_runners", PASS, "no studio_workers table")
        rows = conn.execute("SELECT name, status, last_seen_at FROM studio_workers WHERE COALESCE(revoked,0)=0").fetchall()
    finally:
        conn.close()
    err = [r[0] for r in rows if (r[1] or "").upper() == "ERROR"]
    stale = [r[0] for r in rows if not r[2] or now - float(r[2]) > stale_minutes * 60]
    data = {"registered": len(rows), "error": err, "stale": stale}
    if err or stale:
        return _result("studio_runners", WARN, "%d registered; ERROR: %s; not seen > %d min: %s"
                       % (len(rows), err or "-", stale_minutes, stale or "-"), **data)
    return _result("studio_runners", PASS, "%d registered, all recently seen" % len(rows), **data)


def check_backup_freshness(backup_dir: Path, max_age_hours: float, now: Optional[float] = None) -> Dict:
    now = now or time.time()
    manifests = sorted(backup_dir.glob("qava-backup-*/manifest.json"), key=lambda p: p.stat().st_mtime)
    if not manifests:
        return _result("backup_freshness", FAIL, "no qava-backup-*/manifest.json under %s" % backup_dir)
    newest = manifests[-1]
    age_h = (now - newest.stat().st_mtime) / 3600
    data = {"newest": newest.parent.name, "age_hours": round(age_h, 1)}
    if age_h > max_age_hours:
        return _result("backup_freshness", FAIL, "newest backup %s is %.1f h old (> %.0f h)"
                       % (newest.parent.name, age_h, max_age_hours), **data)
    return _result("backup_freshness", PASS, "newest backup %s, %.1f h old" % (newest.parent.name, age_h), **data)


def send_alert_webhook(url: str, payload: Dict, timeout: float = 10.0) -> Dict:
    """OPS-008: POST `payload` to `url` after validating it with
    core.url_safety.validate_outbound_url (rejects private/loopback/link-local/
    metadata targets — the webhook is operator-supplied, same trust level as
    the app's own notify_webhook). A short-lived cron invocation, not a
    long-held connection, so the simple resolve-then-request check is used
    here rather than core.url_safety.resolve_pinned_target's DNS-rebinding-
    proof connect (that machinery exists for the long-running server process;
    see CLAUDE.md's "Outbound URLs" section). Returns a dict describing the
    attempt; never raises."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    try:
        from core.url_safety import validate_outbound_url
        safe_url = validate_outbound_url(url, label="OPS_ALERT_WEBHOOK")
    except Exception as e:
        return {"sent": False, "reason": "refused by url_safety: %s" % e}
    try:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(safe_url, data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return {"sent": True, "status": r.status}
    except Exception as e:
        return {"sent": False, "reason": "request failed: %s" % e}


def run_checks(args) -> List[Dict]:
    db = Path(args.db)
    results = []
    if not args.skip_http:
        results.append(check_http_health(args.url, args.timeout))
    results.append(check_disk(db, args.min_free_gb, args.warn_used_pct))
    results.append(check_sqlite_integrity(db, args.full_integrity))
    extra = [Path(p) for p in (args.extra_db or [])]
    if not args.no_chroma and (ROOT / "chroma_db" / "chroma.sqlite3").exists() and args.db == str(ROOT / "data" / "portal.db"):
        extra.append(ROOT / "chroma_db" / "chroma.sqlite3")
    for p in extra:
        r = check_sqlite_integrity(p, args.full_integrity)
        r["check"] = "sqlite_integrity"
        r["detail"] = "%s: %s" % (p.name, r["detail"])
        results.append(r)
    if db.exists():
        for fn, a in ((check_stalled_jobs, (db, args.stall_seconds, args.allow_stalled)),
                      (check_studio_runs, (db, args.queued_max_minutes)),
                      (check_studio_runners, (db, args.runner_stale_minutes))):
            try:
                results.append(fn(*a))
            except sqlite3.Error as e:
                results.append(_result(fn.__name__.replace("check_", ""), FAIL, "query failed: %s" % e))
    if args.backup_dir:
        results.append(check_backup_freshness(Path(args.backup_dir), args.backup_max_age_hours))
    return results


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="QAVA portal health check (exit 1 on failure).")
    ap.add_argument("--url", default=os.environ.get("QAVA_URL", "http://localhost:8000"))
    ap.add_argument("--db", default=str(ROOT / "data" / "portal.db"))
    ap.add_argument("--timeout", type=float, default=5.0)
    ap.add_argument("--skip-http", action="store_true")
    ap.add_argument("--min-free-gb", type=float, default=2.0)
    ap.add_argument("--warn-used-pct", type=float, default=90.0)
    ap.add_argument("--full-integrity", action="store_true")
    ap.add_argument("--extra-db", action="append", help="another SQLite file to integrity-check (repeatable)")
    ap.add_argument("--no-chroma", action="store_true",
                    help="skip the default integrity check of chroma_db/chroma.sqlite3 (live default --db only)")
    ap.add_argument("--stall-seconds", type=float, default=float(os.environ.get("JOB_STALL_SECONDS", 3600)))
    ap.add_argument("--allow-stalled", type=int, default=0, help="tolerate this many known stalled job rows")
    ap.add_argument("--queued-max-minutes", type=float, default=30.0)
    ap.add_argument("--runner-stale-minutes", type=float, default=10.0)
    ap.add_argument("--backup-dir", default="")
    ap.add_argument("--backup-max-age-hours", type=float, default=26.0)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="print only non-PASS results")
    ap.add_argument("--strict", action="store_true", help="treat WARN as failure")
    ap.add_argument("--alert-webhook", default=os.environ.get("OPS_ALERT_WEBHOOK", ""),
                    help="POST a JSON summary here on failure (default: $OPS_ALERT_WEBHOOK). "
                         "Validated with core.url_safety before any request is made.")
    args = ap.parse_args(argv)

    results = run_checks(args)
    failed = any(r["status"] == FAIL for r in results) or (args.strict and any(r["status"] == WARN for r in results))
    if failed and args.alert_webhook:
        alert = send_alert_webhook(args.alert_webhook, {
            "ok": False, "checked_at": time.time(),
            "failed_checks": [r for r in results if r["status"] == FAIL or (args.strict and r["status"] == WARN)],
            "results": results,
        })
        if not alert.get("sent") and not args.quiet:
            print("ALERT WEBHOOK NOT SENT: %s" % alert.get("reason"))
    if args.json:
        print(json.dumps({"ok": not failed, "checked_at": time.time(), "results": results}, indent=2))
    else:
        for r in results:
            if not args.quiet or r["status"] != PASS:
                print("%-4s %-17s %s" % (r["status"], r["check"], r["detail"]))
        if not args.quiet:
            print("OVERALL: %s" % ("FAIL" if failed else "OK"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
