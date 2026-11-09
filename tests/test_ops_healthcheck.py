"""scripts/ops_healthcheck.py (OPS workstream) — temp SQLite DBs and a local HTTP stub only."""
import importlib
import json
import os
import socket
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
hc = importlib.import_module("ops_healthcheck")

NOW = 1_800_000_000.0


def _db(tmp_path, jobs=(), runs=(), workers=()):
    p = tmp_path / "portal.db"
    c = sqlite3.connect(str(p))
    c.execute("CREATE TABLE job_history (job_id TEXT, status TEXT, created_at REAL)")
    c.execute("CREATE TABLE studio_runs (id INTEGER PRIMARY KEY, status TEXT, lease_expires_at REAL, created_at REAL)")
    c.execute("CREATE TABLE studio_workers (name TEXT, status TEXT, last_seen_at REAL, revoked INTEGER)")
    c.executemany("INSERT INTO job_history VALUES (?,?,?)", jobs)
    c.executemany("INSERT INTO studio_runs (status, lease_expires_at, created_at) VALUES (?,?,?)", runs)
    c.executemany("INSERT INTO studio_workers VALUES (?,?,?,?)", workers)
    c.commit()
    c.close()
    return p


class _Handler(BaseHTTPRequestHandler):
    status_code = 200
    body = {"status": "ok", "version": "test"}

    def do_GET(self):
        self.send_response(self.status_code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(self.body).encode())

    def log_message(self, *a):
        pass


@pytest.fixture
def http_stub():
    servers = []

    def start(code=200, body=None):
        h = type("H", (_Handler,), {"status_code": code, "body": body or _Handler.body})
        srv = HTTPServer(("127.0.0.1", 0), h)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return "http://127.0.0.1:%d" % srv.server_address[1]

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_http_health_pass_and_fail(http_stub):
    assert hc.check_http_health(http_stub(), 2)["status"] == hc.PASS
    assert hc.check_http_health(http_stub(500), 2)["status"] == hc.FAIL
    assert hc.check_http_health(http_stub(200, {"status": "degraded"}), 2)["status"] == hc.FAIL
    assert hc.check_http_health("http://127.0.0.1:%d" % _free_port(), 1)["status"] == hc.FAIL


def test_disk_thresholds(tmp_path):
    assert hc.check_disk(tmp_path, 0.0, 100.0)["status"] == hc.PASS
    assert hc.check_disk(tmp_path, 10 ** 9, 100.0)["status"] == hc.FAIL
    assert hc.check_disk(tmp_path, 0.0, 0.0)["status"] == hc.WARN


def test_sqlite_integrity(tmp_path):
    p = _db(tmp_path)
    assert hc.check_sqlite_integrity(p, False)["status"] == hc.PASS
    assert hc.check_sqlite_integrity(p, True)["status"] == hc.PASS
    assert hc.check_sqlite_integrity(tmp_path / "missing.db", False)["status"] == hc.FAIL
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"not a database at all" * 100)
    assert hc.check_sqlite_integrity(junk, False)["status"] == hc.FAIL


def test_stalled_jobs(tmp_path):
    p = _db(tmp_path, jobs=[("fresh-job", "running", NOW - 60), ("old-job-xx", "queued", NOW - 7200),
                            ("done", "complete", NOW - 99999)])
    r = hc.check_stalled_jobs(p, 3600, 0, now=NOW)
    assert r["status"] == hc.FAIL and r["stalled"] == 1 and r["active"] == 2
    assert r["stalled_job_id_prefixes"] == ["old-job-"]
    assert hc.check_stalled_jobs(p, 3600, 1, now=NOW)["status"] == hc.PASS


def test_studio_runs_and_runners(tmp_path):
    p = _db(tmp_path, runs=[("RUNNING", NOW - 10, NOW - 100), ("QUEUED", None, NOW - 3600)],
            workers=[("ok", "IDLE", NOW - 5, 0), ("gone", "IDLE", NOW - 3600, 0), ("revoked", "ERROR", 0, 1)])
    r = hc.check_studio_runs(p, 30, now=NOW)
    assert r["status"] == hc.FAIL and r["running_lease_expired"] == 1 and r["queued_too_long"] == 1
    w = hc.check_studio_runners(p, 10, now=NOW)
    assert w["status"] == hc.WARN and w["stale"] == ["gone"] and w["error"] == []
    (tmp_path / "clean").mkdir()
    clean = _db(tmp_path / "clean")
    assert hc.check_studio_runs(clean, 30, now=NOW)["status"] == hc.PASS


def test_backup_freshness(tmp_path):
    assert hc.check_backup_freshness(tmp_path, 26)["status"] == hc.FAIL
    d = tmp_path / "qava-backup-20261108T000000Z"
    d.mkdir()
    (d / "manifest.json").write_text("{}")
    assert hc.check_backup_freshness(tmp_path, 26)["status"] == hc.PASS
    old = time.time() - 48 * 3600
    os.utime(str(d / "manifest.json"), (old, old))
    assert hc.check_backup_freshness(tmp_path, 26)["status"] == hc.FAIL


def test_main_exit_codes(tmp_path, http_stub, capsys):
    p = _db(tmp_path)
    base = ["--db", str(p), "--min-free-gb", "0", "--warn-used-pct", "100", "--no-chroma"]
    assert hc.main(base + ["--url", http_stub()]) == 0
    assert hc.main(base + ["--url", "http://127.0.0.1:%d" % _free_port(), "--timeout", "1"]) == 1
    assert hc.main(base + ["--skip-http", "--warn-used-pct", "0"]) == 0
    assert hc.main(base + ["--skip-http", "--warn-used-pct", "0", "--strict"]) == 1
    capsys.readouterr()
    assert hc.main(base + ["--skip-http", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and {r["check"] for r in out["results"]} >= {"disk", "sqlite_integrity", "stalled_jobs"}


def test_healthcheck_opens_db_read_only(tmp_path):
    p = _db(tmp_path)
    before = p.stat().st_mtime_ns
    hc.main(["--db", str(p), "--skip-http", "--min-free-gb", "0", "--no-chroma", "--full-integrity"])
    assert p.stat().st_mtime_ns == before
