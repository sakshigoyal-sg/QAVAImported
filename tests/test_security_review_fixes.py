"""
Regression tests for the 2026-11-04 security / robustness review. Each test pins one
confirmed defect and fails on the pre-fix code:

  login lockout race            concurrent guesses all got a free password check
  pre-auth request guard        multipart parsed before auth; no body-size limit
  anonymous POST budget drain   unauthenticated requests used the shared LLM budget
  event-lead CSV                formula injection from anonymous visitors
  job housekeeping              stall detector never matched; loops died silently
  /agent/activity               500 on mixed timestamp types; cross-user leak
  seed accounts                 committed default passwords used in production
  config write approval         project owner could approve L4 with no expiry
  FSCR classifier               argparse abbreviations / negations / short options
  config execution              requests stranded in PREPARING / EXECUTING
  tool_llm                      no timeouts
"""
import asyncio
import io
import json
import sys
import time
import uuid
import zipfile
from pathlib import Path

import httpx
import pytest

import app as app_module
import core.database as _database
import core.settings as _settings
from app import app
from core import auth_store
from core.auth import create_access_token, hash_password
from core.database import create_project, create_user_with_role, init_db
from core.request_guard import RequestGuardMiddleware


# ── shared helpers ────────────────────────────────────────────────────────────

@pytest.fixture()
def isolated_db(monkeypatch, tmp_path):
    """Sync fixture on purpose (see tests/test_api_authz_matrix.py)."""
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "review_fixes.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setenv("FSCR_TOKEN_ROOT", str(tmp_path / "tokens"))
    asyncio.run(init_db())
    # SEC-114's per-IP login limiter is a module-level dict shared by every
    # test in the process; the ASGI test transport presents every request as
    # 127.0.0.1, so reset it per test (same pattern as _user_request_times
    # elsewhere) rather than let unrelated tests' /auth/login calls accumulate.
    monkeypatch.setattr(app_module, "_login_ip_attempt_times", {})


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                             base_url="http://test")


async def _user(role="user"):
    email = f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    u = await create_user_with_role(email, email.split("@")[0], hash_password("Correct-Horse-1"), role)
    return u, {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


# ═════════════════════════════ login lockout ═════════════════════════════════

@pytest.mark.anyio
async def test_concurrent_wrong_guesses_get_at_most_three_password_checks(isolated_db, monkeypatch):
    """Before: get_lock_state -> verify -> record_failed_login let every in-flight guess
    through. Now the attempt is counted atomically first."""
    u, _ = await _user()
    checked = []
    real = app_module.verify_password

    def counting(plain, hashed):
        checked.append(plain)
        return real(plain, hashed)

    monkeypatch.setattr(app_module, "verify_password", counting)
    # This test is about the per-account lockout under concurrency, not
    # SEC-114's per-IP throttle (which would otherwise also trip on 15 rapid
    # requests from the test transport's single fake IP).
    monkeypatch.setattr(app_module, "_LOGIN_IP_RATE_LIMIT_PER_MIN", 1000)
    async with _client() as c:
        rs = await asyncio.gather(*[c.post("/auth/login", json={"email": u["email"], "password": f"wrong-{i}"})
                                    for i in range(15)])
        # the right password is refused while locked, and nothing was verified for it
        ok = await c.post("/auth/login", json={"email": u["email"], "password": "Correct-Horse-1"})
    assert len(checked) <= 3, f"{len(checked)} password checks happened for one locked-out account"
    assert sum(r.status_code == 423 for r in rs) >= 12
    assert ok.status_code == 423 and len(checked) <= 3


@pytest.mark.anyio
async def test_reserve_login_attempt_counts_then_locks_and_never_extends(isolated_db):
    email = "lock-me@test.local"
    seen = [await auth_store.reserve_login_attempt(email) for _ in range(3)]
    assert [s["allowed"] for s in seen] == [True, True, True]
    assert [s["remaining"] for s in seen] == [2, 1, 0]
    assert [s["locked"] for s in seen] == [False, False, True]
    first_lock = seen[-1]["locked_until"]
    again = await auth_store.reserve_login_attempt(email)
    assert again["allowed"] is False and again["locked"] is True
    assert again["locked_until"] == first_lock          # an active lock is not extended by more guesses
    await auth_store.clear_failed_logins(email)
    assert (await auth_store.reserve_login_attempt(email))["allowed"] is True


@pytest.mark.anyio
async def test_a_correct_third_attempt_signs_in_and_clears_the_counter(isolated_db):
    u, _ = await _user()
    async with _client() as c:
        for _i in range(2):
            assert (await c.post("/auth/login", json={"email": u["email"], "password": "bad"})).status_code == 401
        ok = await c.post("/auth/login", json={"email": u["email"], "password": "Correct-Horse-1"})
        assert ok.status_code == 200
        assert (await auth_store.get_lock_state(u["email"]))["failed_count"] == 0
        assert ok.headers.get("cache-control") == "no-store"


# ═════════════════════════════ request guard ═════════════════════════════════

_MALFORMED_MULTIPART = {"content-type": "multipart/form-data; boundary=x"}


@pytest.mark.anyio
async def test_anonymous_multipart_is_refused_before_the_body_is_parsed(isolated_db):
    async with _client() as c:
        r = await c.post("/upload", content=b"garbage-not-multipart", headers=_MALFORMED_MULTIPART)
    # Unguarded, FastAPI parsed the body first and answered 400 "error parsing the body".
    assert r.status_code == 401 and r.json()["detail"] == "Not authenticated"


@pytest.mark.anyio
async def test_signed_in_multipart_is_still_parsed(isolated_db):
    _, h = await _user()
    async with _client() as c:
        r = await c.post("/upload", content=b"garbage-not-multipart", headers={**h, **_MALFORMED_MULTIPART})
    assert r.status_code == 400          # reached FastAPI's own multipart parser


@pytest.mark.anyio
async def test_studio_paths_with_their_own_tokens_are_not_blocked_by_the_guard(isolated_db):
    async with _client() as c:
        r = await c.post("/api/studio/agent/claim", content=b"x", headers=_MALFORMED_MULTIPART)
    assert r.json().get("detail") != "Not authenticated"      # the guard did not answer; the route did


@pytest.mark.anyio
async def test_anonymous_download_token_does_not_unlock_multipart(isolated_db):
    u, _ = await _user()
    from core.auth import create_download_token
    tok = create_download_token(u["id"], u["email"])
    async with _client() as c:
        r = await c.post("/upload", content=b"x", headers={**_MALFORMED_MULTIPART, "Authorization": f"Bearer {tok}"})
    assert r.status_code == 401


async def _run_asgi(inner, headers, chunks, path="/x", method="POST", **mw):
    guarded = RequestGuardMiddleware(inner, **mw)
    queue = list(chunks)
    sent = []

    async def receive():
        if queue:
            body = queue.pop(0)
            return {"type": "http.request", "body": body, "more_body": bool(queue)}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": method, "path": path, "raw_path": path.encode(), "query_string": b"",
             "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()], "scheme": "http",
             "http_version": "1.1", "server": ("t", 80), "client": ("1.1.1.1", 1), "root_path": ""}
    await guarded(scope, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], body, sent


async def _reading_app(scope, receive, send):
    """Stand-in for FastAPI: reads the whole body, then answers 200 (or, on a disconnect, still
    tries to answer - which the guard must replace with its 413)."""
    while True:
        m = await receive()
        if m["type"] == "http.disconnect" or not m.get("more_body"):
            break
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


@pytest.mark.anyio
async def test_declared_oversize_body_is_413_without_reading_it():
    status, body, _ = await _run_asgi(_reading_app, {"content-type": "application/json", "content-length": "5000"},
                                      [b"x"], max_anon_kb=1)
    assert status == 413 and b"too large" in body


@pytest.mark.anyio
async def test_streamed_oversize_body_without_content_length_is_413():
    chunks = [b"a" * 600, b"b" * 600, b"c" * 600]          # 1800 B against a 1 KB ceiling, no Content-Length
    status, body, sent = await _run_asgi(_reading_app, {"content-type": "application/json"}, chunks, max_anon_kb=1)
    assert status == 413
    assert sum(m["type"] == "http.response.start" for m in sent) == 1      # exactly one response was sent


@pytest.mark.anyio
async def test_body_within_the_ceiling_passes_through_and_get_is_untouched():
    status, body, _ = await _run_asgi(_reading_app, {"content-type": "application/json"}, [b"x" * 100], max_anon_kb=1)
    assert (status, body) == (200, b"ok")
    status, _, _ = await _run_asgi(_reading_app, {"content-length": "999999999"}, [], method="GET", max_anon_kb=1)
    assert status == 200


@pytest.mark.anyio
async def test_signed_in_json_gets_the_larger_ceiling(isolated_db):
    _, h = await _user()
    big = str(2 * 1024 * 1024)                       # 2 MB: over the anonymous 256 KB, under the 32 MB JSON limit
    async with _client() as c:
        anon = await c.post("/auth/login", headers={"content-length": big, "content-type": "application/json"},
                            content=b"{}")
    assert anon.status_code == 413
    status, _, _ = await _run_asgi(_reading_app, {**h, "content-type": "application/json", "content-length": big},
                                   [b"x"], max_anon_kb=256, max_json_mb=32)
    assert status == 200


# ═════════════════════════════ rate / cost gate ══════════════════════════════

@pytest.mark.anyio
async def test_anonymous_posts_do_not_consume_the_global_llm_budget(isolated_db, monkeypatch):
    from core.cost_tracker import cost_tracker
    monkeypatch.setattr(app_module, "_user_request_times", {})
    before = cost_tracker.stats()["rpm_current"]
    async with _client() as c:
        for _i in range(25):
            await c.post("/impact/analyze")                 # no token: 401 from the route
    assert cost_tracker.stats()["rpm_current"] == before


@pytest.mark.anyio
async def test_signed_in_requests_are_still_gated_per_user(isolated_db, monkeypatch):
    monkeypatch.setattr(app_module, "_PER_USER_RPM", 2)
    monkeypatch.setattr(app_module, "_user_request_times", {})
    from core.cost_tracker import cost_tracker
    monkeypatch.setattr(cost_tracker, "pre_flight", lambda *a, **k: None)
    _, h = await _user()
    async with _client() as c:
        codes = [(await c.post("/impact/analyze", headers=h)).status_code for _ in range(3)]
    assert codes[2] == 429 and 429 not in codes[:2]


@pytest.mark.anyio
async def test_cost_gate_only_surfaces_the_controlled_cost_limit_message(isolated_db, monkeypatch):
    """Before: `except Exception as _ce: if "limit" in str(_ce).lower(): ...` would leak ANY
    exception's raw text to the client as long as its message happened to contain "limit" -
    not just the real, controlled CostLimitError. An unrelated internal error must now pass
    straight through to the route (and ultimately a 5xx / normal error path), never surface
    its own message in a 429."""
    from core.cost_tracker import cost_tracker, CostLimitError
    monkeypatch.setattr(app_module, "_user_request_times", {})
    _, h = await _user()

    monkeypatch.setattr(cost_tracker, "pre_flight",
                        lambda *a, **k: (_ for _ in ()).throw(CostLimitError("Daily cost limit of $50 reached.")))
    async with _client() as c:
        resp = await c.post("/impact/analyze", headers=h)
    assert resp.status_code == 429
    assert resp.json()["detail"] == "Daily cost limit of $50 reached."

    monkeypatch.setattr(app_module, "_user_request_times", {})
    monkeypatch.setattr(cost_tracker, "pre_flight",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("internal socket limit of 42 hit")))
    async with _client() as c:
        resp = await c.post("/impact/analyze", headers=h)
    assert resp.status_code != 429
    assert "internal socket limit" not in resp.text


def test_close_gaps_route_is_inside_the_cost_gate():
    assert app_module._is_llm_route("/api/taxonomy/coverage/close-gaps")


# ═════════════════════════════ CSV / uploads ═════════════════════════════════

def test_csv_safe_neutralises_formula_prefixes():
    from core.security_utils import csv_safe
    for dangerous in ("=HYPERLINK(\"http://evil\",\"x\")", "+cmd|' /C calc'!A0", "-2+3", "@SUM(A1)", "\t=1+1", "\r=1"):
        assert csv_safe(dangerous) == "'" + dangerous
    for fine in ("Acme Corp", "a=b", "", None, 42, 3.5):
        assert csv_safe(fine) == fine


@pytest.mark.anyio
async def test_event_lead_export_cannot_carry_a_live_formula(isolated_db):
    _, sa = await _user("super_admin")
    await _database.create_event_lead(
        full_name='=HYPERLINK("http://evil.example/x","click")', company="+1+1", work_email="v@acme.example",
        industries=[], pillars=[], modules=[], consent=True, shown_change_ids=[], campaign_source="t", ip_hash="h")
    async with _client() as c:
        r = await c.get("/api/event/26d-impact/leads/export", headers=sa)
    assert r.status_code == 200
    lines = r.text.splitlines()
    assert "'=HYPERLINK" in lines[1] and ",=HYPERLINK" not in lines[1]
    assert "'+1+1" in lines[1]


def _zip_bytes(entries) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            z.writestr(name, data)
    return buf.getvalue()


def test_zip_bomb_check():
    from core import security_utils as su
    su.check_zip_bomb(b"%PDF-1.4 not a zip")                              # non-zip: untouched
    su.check_zip_bomb(b"PK\x03\x04 truncated garbage")                    # unreadable zip: the parser reports it
    su.check_zip_bomb(_zip_bytes([("word/document.xml", "<w/>" * 1000)]))  # an ordinary docx-sized archive
    with pytest.raises(su.UnsafeUploadError):
        su.check_zip_bomb(_zip_bytes([(f"f{i}.txt", "x") for i in range(su.MAX_ZIP_ENTRIES + 1)]))


def test_zip_bomb_ratio_and_size_limits(monkeypatch):
    from core import security_utils as su
    bomb = _zip_bytes([("big.xml", b"\0" * (12 * 1024 * 1024))])           # 12 MiB of zeros -> ~12 KB
    monkeypatch.setattr(su, "MAX_ZIP_RATIO", 100)
    with pytest.raises(su.UnsafeUploadError, match="ratio"):
        su.check_zip_bomb(bomb)
    monkeypatch.setattr(su, "MAX_ZIP_RATIO", 10**9)
    monkeypatch.setattr(su, "MAX_ZIP_ENTRY_UNCOMPRESSED", 1024 * 1024)
    with pytest.raises(su.UnsafeUploadError, match="unsafe size"):
        su.check_zip_bomb(bomb)
    monkeypatch.setattr(su, "MAX_ZIP_ENTRY_UNCOMPRESSED", 10**12)
    monkeypatch.setattr(su, "MAX_ZIP_TOTAL_UNCOMPRESSED", 1024 * 1024)
    with pytest.raises(su.UnsafeUploadError, match="total"):
        su.check_zip_bomb(bomb)


@pytest.mark.anyio
async def test_write_temp_file_refuses_a_zip_bomb(monkeypatch, tmp_path):
    from fastapi import HTTPException
    from core import security_utils as su
    monkeypatch.setattr(app_module, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(su, "MAX_ZIP_TOTAL_UNCOMPRESSED", 1024)
    with pytest.raises(HTTPException) as exc:
        await app_module._write_temp_file("report.xlsx", _zip_bytes([("xl/sheet1.xml", b"x" * 5000)]))
    assert exc.value.status_code == 422 and list(tmp_path.iterdir()) == []
    path = await app_module._write_temp_file("plain.csv", b"a,b\n1,2\n")
    assert Path(path).read_bytes() == b"a,b\n1,2\n"


# ═════════════════════════════ job housekeeping ══════════════════════════════

def _job(status, age, log_age=None, user=1):
    j = app_module.Job(job_id=uuid.uuid4().hex, params={"user_id": user})
    j.status = status
    j.created_at = time.time() - age
    if log_age is not None:
        j.log = [{"ts": time.time() - log_age, "level": "info", "message": "step"}]
    return j


def test_stalled_job_detection_uses_inactivity_not_age_and_real_statuses():
    S = app_module.JobStatus
    now = time.time()
    fresh_log_old_job = _job(S.GENERATING, age=7200, log_age=30)      # long but alive: keep
    silent = _job(S.ANALYZING, age=7200, log_age=5000)                # no log for > 1h: stalled
    never_logged = _job(S.QUEUED, age=7200)                           # created 2h ago, no log: stalled
    done = _job(S.COMPLETE, age=99999, log_age=99999)
    failed = _job(S.FAILED, age=99999)
    young = _job(S.PARSING, age=10)
    jobs = {j.job_id: j for j in (fresh_log_old_job, silent, never_logged, done, failed, young)}
    stalled = set(app_module._stalled_job_ids(jobs, now, 3600))
    assert stalled == {silent.job_id, never_logged.job_id}


def test_sweep_stale_uploads_only_touches_old_temp_files(tmp_path):
    old = time.time() - 3 * 86400
    names = {
        "stale_upload": f"{uuid.uuid4()}_fdd.docx", "stale_copilot": "cp_12_ab12cd34.pdf",
        "fresh_upload": f"{uuid.uuid4()}_fresh.docx", "other_file": "notes.txt",
    }
    for key, name in names.items():
        (tmp_path / name).write_bytes(b"x")
        if key.startswith("stale") or key == "other_file":
            import os
            os.utime(tmp_path / name, (old, old))
    (tmp_path / "studio" / "7").mkdir(parents=True)
    (tmp_path / "studio" / "7" / f"{uuid.uuid4()}_keep.png").write_bytes(b"x")
    removed = app_module._sweep_stale_uploads(tmp_path, time.time(), 86400)
    assert removed == 2
    left = {p.name for p in tmp_path.iterdir()}
    assert names["fresh_upload"] in left and names["other_file"] in left and "studio" in left
    assert names["stale_upload"] not in left and names["stale_copilot"] not in left
    assert any((tmp_path / "studio" / "7").iterdir())


@pytest.mark.anyio
async def test_supervise_restarts_a_crashed_loop_and_stops_when_it_returns():
    runs = []

    async def flaky():
        runs.append(1)
        if len(runs) < 3:
            raise RuntimeError("boom")

    await asyncio.wait_for(app_module._supervise(flaky, "flaky", restart_delay=0.01), 5)
    assert len(runs) == 3


def test_activity_timestamps_sort_across_floats_and_iso_strings():
    ts = app_module._activity_ts
    assert ts(1700000000.5) == 1700000000.5
    assert ts("2026-10-27T17:41:05.768454+00:00") > ts(1700000000.0)
    assert ts("2026-10-27T17:41:05Z") == ts("2026-10-27T17:41:05+00:00")
    assert ts(None) == ts("") == ts("not a date") == 0.0
    assert sorted([1.0, "2026-01-01T00:00:00+00:00", 5.0], key=ts, reverse=True)[0] == "2026-01-01T00:00:00+00:00"


@pytest.mark.anyio
async def test_agent_activity_no_longer_500s_and_hides_other_users(isolated_db):
    a, _ = await _user()
    _, hb = await _user()
    _, sa = await _user("super_admin")
    jid = uuid.uuid4().hex
    app_module.JOB_STORE[jid] = app_module.Job(job_id=jid, params={"user_id": a["id"]})
    try:
        async with _client() as c:
            as_b = await c.get("/agent/activity", headers=hb)
            as_admin = await c.get("/agent/activity", headers=sa)
    finally:
        app_module.JOB_STORE.pop(jid, None)
    assert as_b.status_code == 200 and as_admin.status_code == 200
    assert jid not in {x["job_id"] for x in as_b.json()["activity"]}
    assert jid in {x["job_id"] for x in as_admin.json()["activity"]}


@pytest.mark.anyio
async def test_telemetry_project_filter_is_scope_checked(isolated_db):
    owner, _ = await _user("org_admin")
    _, hb = await _user()
    project = await create_project(owner["id"], "A", "Client A", ["HCM"])
    async with _client() as c:
        other = await c.get(f"/api/telemetry/dashboard?project_id={project['id']}", headers=hb)
        none = await c.get("/api/telemetry/dashboard?project_id=not-a-number", headers=hb)
    assert other.status_code == 404 and none.status_code == 404


@pytest.mark.anyio
async def test_telemetry_without_project_id_is_platform_admin_only(isolated_db):
    """Omitting project_id used to return the platform-wide aggregate (every tenant's
    cost/latency/error data) to any signed-in user. Now it is gated to privileged users;
    a non-privileged caller must scope the request to a project they can see."""
    _, hb = await _user()  # plain "user" role, not privileged
    admin, ab = await _user("super_admin")
    async with _client() as c:
        denied = await c.get("/api/telemetry/dashboard", headers=hb)
        allowed = await c.get("/api/telemetry/dashboard", headers=ab)
    assert denied.status_code == 403
    assert allowed.status_code == 200


@pytest.mark.anyio
async def test_test_data_catalog_is_scoped_to_the_owning_clients_project(isolated_db):
    """The catalog is keyed by client_name alone with no project_id column -
    before this fix, any signed-in user could read/write/delete another
    tenant's reference-value catalog just by knowing its client_name."""
    owner, ob = await _user()
    stranger, sb = await _user()
    admin, ab = await _user("super_admin")
    await create_project(owner["id"], "Acme Rollout", "Acme Corp", ["HCM"])

    async with _client() as c:
        owner_read = await c.get("/api/project-config/test-data-catalog?client_name=Acme Corp", headers=ob)
        stranger_read = await c.get("/api/project-config/test-data-catalog?client_name=Acme Corp", headers=sb)
        stranger_write = await c.post("/api/project-config/test-data-catalog",
                                       json={"client_name": "Acme Corp", "catalog": {"Supplier": ["Evil Co"]}},
                                       headers=sb)
        stranger_delete = await c.delete("/api/project-config/test-data-catalog?client_name=Acme Corp", headers=sb)
        admin_read = await c.get("/api/project-config/test-data-catalog?client_name=Acme Corp", headers=ab)

    assert owner_read.status_code == 200
    assert stranger_read.status_code == 404
    assert stranger_write.status_code == 404
    assert stranger_delete.status_code == 404
    assert admin_read.status_code == 200


# ═════════════════════════════ seed accounts ═════════════════════════════════

def test_production_never_seeds_accounts_with_the_committed_default_password(isolated_db, monkeypatch):
    from core import seed_accounts
    monkeypatch.setenv("ENV", "production")
    for acct in seed_accounts.CORE_ACCOUNTS:
        monkeypatch.delenv(acct["password_env"], raising=False)
    monkeypatch.setenv("DEMO1_PASSWORD", "A-Real-Rotated-Secret-1")
    asyncio.run(seed_accounts.ensure_core_accounts())

    async def emails():
        return {a["email"]: await _database.get_user_by_email(a["email"]) for a in seed_accounts.CORE_ACCOUNTS}

    users = asyncio.run(emails())
    assert users["demo1@infobeans.com"] is not None            # the one with an explicit secret
    assert users["shailesh.goyal@infobeans.com"] is None       # super_admins without one: not created
    assert users["oracleadmin@infobeans.com"] is None and users["demo2@infobeans.com"] is None


def test_development_still_seeds_the_default_accounts(isolated_db, monkeypatch):
    from core import seed_accounts
    monkeypatch.setenv("ENV", "development")
    asyncio.run(seed_accounts.ensure_core_accounts())
    assert asyncio.run(_database.get_user_by_email("shailesh.goyal@infobeans.com")) is not None


def test_unset_env_never_seeds_committed_default_passwords(isolated_db, monkeypatch):
    """VAPT-001: ENV unset used to mean "development", so a server that forgot
    ENV=production got super_admins with passwords committed to git."""
    from core import seed_accounts
    monkeypatch.delenv("ENV", raising=False)
    for acct in seed_accounts.CORE_ACCOUNTS:
        monkeypatch.delenv(acct["password_env"], raising=False)
    asyncio.run(seed_accounts.ensure_core_accounts())
    for acct in seed_accounts.CORE_ACCOUNTS:
        assert asyncio.run(_database.get_user_by_email(acct["email"])) is None


def test_restart_never_reverts_a_changed_password_to_the_default(isolated_db, monkeypatch):
    """VAPT-001: ensure_core_accounts() used to re-apply the committed default on every start."""
    from core import seed_accounts
    from core.auth import hash_password, verify_password
    monkeypatch.setenv("ENV", "development")
    for acct in seed_accounts.CORE_ACCOUNTS:
        monkeypatch.delenv(acct["password_env"], raising=False)
    asyncio.run(seed_accounts.ensure_core_accounts())
    email = "shailesh.goyal@infobeans.com"
    user = asyncio.run(_database.get_user_by_email(email))
    changed = hash_password("Changed-By-Admin-42")

    async def _set_hash():
        from core.database import _repo, DatabaseDomain
        async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
            await conn.execute("UPDATE users SET hashed_pw=? WHERE id=?", (changed, user["id"]))
            await conn.commit()
    asyncio.run(_set_hash())

    asyncio.run(seed_accounts.ensure_core_accounts())          # simulated restart
    after = asyncio.run(_database.get_user_by_email(email))
    assert verify_password("Changed-By-Admin-42", after["hashed_pw"])

    # An explicitly set variable still rotates it, as documented.
    monkeypatch.setenv("SUPERADMIN_PASSWORD", "Explicit-Rotation-77")
    asyncio.run(seed_accounts.ensure_core_accounts())
    rotated = asyncio.run(_database.get_user_by_email(email))
    assert verify_password("Explicit-Rotation-77", rotated["hashed_pw"])


@pytest.mark.anyio
async def test_demo_accounts_cannot_change_platform_keys_prompts_or_export_leads(isolated_db):
    """VAPT-004: demo1/demo2 are project_admin by role but pass require_privileged(),
    so they could replace or delete every tenant's LLM provider key, rewrite the shared
    system prompts and export every event-booth lead. These are super_admin-only now."""
    demo = await create_user_with_role("demo1@infobeans.com", "demo1",
                                       hash_password("Correct-Horse-1"), "project_admin")
    hd = {"Authorization": f"Bearer {create_access_token(demo['id'], demo['email'])}"}
    _, hs = await _user("super_admin")
    calls = [
        ("GET", "/api/admin/platform-keys", None),
        ("POST", "/api/admin/platform-keys", {"provider": "groq", "api_key": "x" * 24}),
        ("DELETE", "/api/admin/platform-keys/groq", None),
        ("GET", "/api/event/26d-impact/leads/export", None),
        ("POST", "/api/prompts/scenario_builder/versions", {"template": "attacker text"}),
        ("POST", "/api/prompts/scenario_builder/activate/nope", None),
        ("POST", "/api/prompts/scenario_builder/rollback", None),
    ]
    async with _client() as c:
        for method, path, data in calls:
            kw = {"data": data} if path.endswith("platform-keys") and data else ({"json": data} if data else {})
            r = await c.request(method, path, headers=hd, **kw)
            assert r.status_code == 403, (method, path, r.status_code, r.text[:200])
        # A super_admin still reaches them (not 401/403).
        assert (await c.get("/api/admin/platform-keys", headers=hs)).status_code == 200
        assert (await c.get("/api/event/26d-impact/leads/export", headers=hs)).status_code == 200
        r = await c.post("/api/prompts/scenario_builder/versions", headers=hs, json={"template": "ok"})
        assert r.status_code == 201, r.text[:200]


# ═════════════════════════════ config platform ═══════════════════════════════

def test_non_numeric_approval_expiry_fails_closed_instead_of_raising():
    from core.capability_gate import authorize_config_action, authorize_execution
    profile = {"is_active": 1, "approval_owner_id": 1, "capability_level": "L4", "approval_expires_at": "tomorrow",
               "allowed_action_classes": []}
    conn = {"tier": "DEV", "instance_fingerprint": "fp"}
    r = authorize_config_action(profile, conn, "config_write", True, True)
    assert not r.ok and "expired" in r.reason
    r = authorize_execution(dict(profile, capability_level="L3"), {"max_capability_level": "L3"}, True, "x", True)
    assert not r.ok and "expired" in r.reason
    assert authorize_config_action(dict(profile, approval_expires_at=time.time() + 60), conn, "config_write",
                                   True, True).ok


@pytest.mark.anyio
async def test_write_approval_needs_a_platform_admin_and_a_bounded_expiry(isolated_db):
    from core.config_platform.routes import write_approval_problem
    admin, _ = await _user("super_admin")
    tenant_admin, _ = await _user("project_admin")       # what POST .../environments/{id}/approve lets through
    soon = time.time() + 30 * 86400
    ok = {"approval_owner_id": admin["id"], "approval_expires_at": soon}
    assert await write_approval_problem(ok) is None
    assert "expiry" in await write_approval_problem(dict(ok, approval_expires_at=None))
    assert "expiry" in await write_approval_problem(dict(ok, approval_expires_at="never"))
    assert "expiry" in await write_approval_problem(dict(ok, approval_expires_at=True))
    assert "maximum" in await write_approval_problem(dict(ok, approval_expires_at=time.time() + 4000 * 86400))
    assert "platform administrator" in await write_approval_problem(dict(ok, approval_owner_id=tenant_admin["id"]))
    assert "platform administrator" in await write_approval_problem(dict(ok, approval_owner_id=999999))


@pytest.mark.anyio
async def test_connection_approval_rejects_a_non_numeric_day_count_with_422(isolated_db):
    _, sa = await _user("super_admin")
    async with _client() as c:
        r = await c.post("/api/config-platform/projects/1/connections/1/approve", headers=sa, json={"days": "abc"})
        t = await c.post("/api/config-platform/projects/1/snapshots", headers=sa, json={"environment_id": "x"})
    assert r.status_code == 422
    assert t.status_code in (404, 422)        # unknown project 404 is also acceptable; never a 500


def test_tool_llm_turns_have_timeouts(monkeypatch):
    from core.config_platform import tool_llm
    seen = {}

    class FakeMessages:
        def create(self, **kw):
            seen["create"] = kw
            return type("R", (), {"content": [], "stop_reason": "end_turn"})()

    class FakeAnthropic:
        def __init__(self, **kw):
            seen["ctor"] = kw
            self.messages = FakeMessages()

    fake = type(sys)("anthropic")
    fake.Anthropic = FakeAnthropic
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    tool_llm._anthropic_turn("k", "m", "sys", [], [], 100)
    assert seen["ctor"]["timeout"] == tool_llm.TURN_TIMEOUT_S and seen["ctor"]["max_retries"] <= 1
    assert 0 < tool_llm.TURN_TIMEOUT_S <= 600


# ═════════════════════════════ FSCR tool boundary ════════════════════════════
# The vendored FSCR scripts are argparse programs; the classifier used to match flag
# names by exact spelling. These reuse the fake FSCR tree from test_fscr_session_tools.

from test_fscr_session_tools import CLASSES, _ctx, _route_to_loader, _write, fscr  # noqa: E402,F401
from core.fscr import session_tools as st  # noqa: E402

LOADER_SCRIPT = "core/data-loader/scripts/upload_and_initiate.py"
REST_SCRIPT = "core/fusion-api/rest-api-client/scripts/fusion_rest_client.py"
RUNBOOK = "core/project-mgmt/project-workspace-initializer/scripts/create_project_runbook.py"


def _routed(fscr, **kw):
    ctx, calls, events, pending = _ctx(fscr, **kw)
    _route_to_loader(ctx)
    return ctx, calls, events, pending


@pytest.mark.parametrize("flag", ["--approve-up", "--approve", "--approve-upl=1", "--no-approve-upload"])
def test_abbreviated_or_negated_side_effect_flags_are_refused(fscr, flag):
    ctx, calls, _events, pending = _routed(fscr, write_allowed=True)
    with pytest.raises(st.ToolRefused, match="abbreviation or negation"):
        st.run_script(ctx, LOADER_SCRIPT, [flag])
    assert calls == [] and pending == []        # not run, and not even recorded as a pending command


def test_the_exact_side_effect_flag_is_still_recorded_not_run(fscr):
    ctx, calls, _events, pending = _routed(fscr, write_allowed=True)
    out = st.run_script(ctx, LOADER_SCRIPT, ["--approve-upload"])
    assert out["status"] == "APPROVAL_REQUIRED" and calls == [] and len(pending) == 1


@pytest.mark.parametrize("flag", ["--acc", "--access", "--token-c", "--force", "--prop", "--propert"])
def test_abbreviations_of_denied_flags_are_refused_for_every_script(fscr, flag):
    ctx, calls, *_ = _routed(fscr, write_allowed=True)
    with pytest.raises(st.ToolRefused):
        st.run_script(ctx, "core/data-loader/scripts/not_reviewed.py", [flag, "v"])
    assert calls == []


def test_dry_run_demotion_needs_the_bare_flag():
    spec = CLASSES["scripts"][RUNBOOK]
    assert st.classify(RUNBOOK, ["--dry-run"], CLASSES)[0] == "preview"
    assert st.classify(RUNBOOK, [], CLASSES)[0] == "side_effect"
    assert st.classify(RUNBOOK, ["--dry-run", "false"], CLASSES)[0] == "side_effect"
    assert st.classify(RUNBOOK, ["--dry-run=false"], CLASSES)[0] == "side_effect"
    with pytest.raises(st.ToolRefused):
        st._refuse_evasive_arguments(spec, ["--dry-run", "--no-dry-run"], CLASSES)
    with pytest.raises(st.ToolRefused):
        st._refuse_evasive_arguments(spec, ["--dry"], CLASSES)


def test_short_options_are_refused_for_scripts_with_classification_rules():
    for script, args in ((LOADER_SCRIPT, ["-y"]), (REST_SCRIPT, ["-X", "DELETE"])):
        spec = CLASSES["scripts"][script]
        with pytest.raises(st.ToolRefused, match="short option"):
            st._refuse_evasive_arguments(spec, args, CLASSES)
    # negative numbers and long options are not "short options"
    st._refuse_evasive_arguments(CLASSES["scripts"][REST_SCRIPT], ["--limit", "-1", "/hcmRestApi/x"], CLASSES)


def test_a_write_verb_anywhere_on_the_command_line_is_a_side_effect():
    assert st.classify(REST_SCRIPT, ["--method", "GET", "/hcmRestApi/x"], CLASSES)[0] == "read"
    assert st.classify(REST_SCRIPT, ["--method", "delete", "/hcmRestApi/x"], CLASSES)[0] == "side_effect"
    assert st.classify(REST_SCRIPT, ["--meth=post", "/hcmRestApi/x"], CLASSES)[0] == "side_effect"
    assert st.classify(REST_SCRIPT, ["/hcmRestApi/x", "PATCH"], CLASSES)[0] == "side_effect"


def test_subcommand_is_detected_after_a_value_taking_option():
    real = st.load_script_classes()
    hook = "core/data-loader/task-hook/scripts/task_hook.py"
    assert st.classify(hook, ["approve-data-load-preview"], real)[0] == "side_effect"
    # positional[0] used to be "x" here, so the approval step ran as a harmless "preview"
    assert st.classify(hook, ["--project", "x", "approve-data-load-preview"], real)[0] == "side_effect"
    assert st.classify(hook, ["--project", "x", "show-state"], real)[0] == "preview"


def test_path_arguments_outside_the_workspace_must_be_existing_inputs(fscr):
    ctx, *_ = _ctx(fscr, write_allowed=True)
    _write(fscr, "core/data-loader/templates/template.json", "{}")
    st._validate_args(ctx, ["--template", "core/data-loader/templates/template.json"])        # existing input: fine
    for bad in ("core/data-loader/new_output.json",                                           # would create a file in the checkout
                "router/implementation-router/SKILL.md",                                      # the router
                "core/data-loader/SKILL.md"):                                                 # a skill manifest
        with pytest.raises(st.ToolRefused):
            st._validate_args(ctx, ["--output", str(fscr / bad)])
    st._validate_args(ctx, ["--output", "state/new-file.json"])                               # inside the workspace: fine


# ═════════════════════════════ config execution robustness ═══════════════════

from test_config_change import APPROVER, REQUESTER, FusionMock, _plan, _setup, _to_execution_approved  # noqa: E402
from core import config_change as cc  # noqa: E402
from core import config_execution as cx  # noqa: E402
from core.config_platform import store  # noqa: E402
from core.fscr import session as fscr_session  # noqa: E402


@pytest.fixture()
def cfg_env(monkeypatch, tmp_path):
    """Same isolation as tests/test_config_change.py, but sync."""
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "cfg.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setenv("FSCR_TOKEN_ROOT", str(tmp_path / "tokens"))
    fscr_root = tmp_path / "fscr"
    (fscr_root / "core/data-loader/scripts").mkdir(parents=True)
    (fscr_root / "core/data-loader/scripts/upload_and_initiate.py").write_text("")
    monkeypatch.setenv("FSCR_ROOT", str(fscr_root))
    asyncio.run(_database.init_db())


def _plan_approved(mock):
    ids = _setup()
    req = cc.create_request(1, 5, "Create FSS-IN", _plan(ids), REQUESTER)
    snap = mock.snapshot(1, store.get_connection(1, 5), REQUESTER)
    req, res = cc.propose(req, REQUESTER, store.get_snapshot(1, snap["snapshot_id"]))
    assert res["blockers"] == []
    return cc.approve_plan(req, APPROVER)


def test_a_crashed_preparation_does_not_strand_the_request_in_preparing(cfg_env, monkeypatch):
    mock = FusionMock(monkeypatch)
    req = _plan_approved(mock)

    def boom(*a, **k):
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(fscr_session, "run_session", boom)
    out = cx.prepare(req, REQUESTER)
    assert out["state"] == "PLAN_APPROVED"                       # PREPARING has no manual way out
    events = store.list_change_events(1, req["id"])
    assert "failed unexpectedly (RuntimeError)" in events[-1]["note"] and "nothing was run" in events[-1]["note"]
    assert cx.prepare(out, REQUESTER) is not None                # and it can simply be prepared again


def test_restart_moves_a_request_stuck_in_preparing_back_to_plan_approved(cfg_env, monkeypatch):
    mock = FusionMock(monkeypatch)
    req = _plan_approved(mock)
    stuck = cc.transition(req, "PREPARING", REQUESTER, "preparing through FSCR")
    assert stuck["state"] == "PREPARING"
    assert cx.recover_interrupted_executions() == 0              # return value still counts EXECUTING only
    after = store.get_change_request(1, req["id"])
    assert after["state"] == "PLAN_APPROVED"
    assert "restarted during preparation" in store.list_change_events(1, req["id"])[-1]["note"]


def test_failure_while_recording_the_result_leaves_outcome_unknown_not_executing(cfg_env, monkeypatch):
    mock = FusionMock(monkeypatch)
    req = _to_execution_approved(mock, _setup())

    def cannot_record(*a, **k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(cx, "_record_execution_result", cannot_record)
    with pytest.raises(RuntimeError):
        cx.execute(req, APPROVER, runner=mock.runner)
    after = store.get_change_request(1, req["id"])
    assert after["state"] == "OUTCOME_UNKNOWN"                   # was stuck in EXECUTING until the next restart
    assert len(mock.calls) == 1                                  # the write ran exactly once
    with pytest.raises(cc.ChangeError):                          # and there is no way to run it again
        cx.execute(after, APPROVER, runner=mock.runner)
    assert len(mock.calls) == 1


def test_failure_inside_the_crash_handler_also_leaves_outcome_unknown(cfg_env, monkeypatch):
    mock = FusionMock(monkeypatch)
    req = _to_execution_approved(mock, _setup())
    real_finish = store.finish_session

    def runner_crash(argv, **kw):
        raise OSError("disk gone")

    def finish_fails(*a, **k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(store, "finish_session", finish_fails)
    with pytest.raises(RuntimeError):
        cx.execute(req, APPROVER, runner=runner_crash)
    monkeypatch.setattr(store, "finish_session", real_finish)
    assert store.get_change_request(1, req["id"])["state"] == "OUTCOME_UNKNOWN"


# ═════════════════════════════ agent URL fetch: redirects ════════════════════

import socket  # noqa: E402

from agent import knowledge_ingester as ki  # noqa: E402


@pytest.fixture()
def fetcher(monkeypatch):
    """KnowledgeIngester._fetch_text over an in-memory transport (MOCK network). Returns
    fetch(url) -> text, with .routes and .requested attached. Every hostname resolves to a
    PUBLIC address so only the redirect policy under test decides the outcome."""
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))])
    requested = []
    routes = {}

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        status, headers, body = routes.get(str(request.url), (200, {}, "<html>fallback page</html>"))
        return httpx.Response(status, headers=headers, content=body.encode() if isinstance(body, str) else body)

    real = httpx.AsyncClient
    monkeypatch.setattr(ki.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    ing = ki.KnowledgeIngester(memory=None)

    def run(url):
        return asyncio.run(ing._fetch_text(url))

    run.routes, run.requested = routes, requested
    return run


def test_redirect_from_an_approved_host_to_an_internal_address_is_not_followed(fetcher):
    fetcher.routes["https://docs.oracle.com/go"] = (302, {"location": "http://169.254.169.254/latest/meta-data/"}, "")
    fetcher.routes["http://169.254.169.254/latest/meta-data/"] = (200, {}, "SECRET-IAM-CREDENTIALS")
    assert fetcher("https://docs.oracle.com/go") == ""
    assert fetcher.requested == ["https://docs.oracle.com/go"]       # the metadata URL was never requested


def test_redirect_to_an_unapproved_public_host_is_refused_when_the_fetch_started_on_an_approved_one(fetcher):
    fetcher.routes["https://docs.oracle.com/go"] = (301, {"location": "https://evil.example.com/page"}, "")
    assert fetcher("https://docs.oracle.com/go") == ""
    assert fetcher.requested == ["https://docs.oracle.com/go"]


def test_redirects_inside_approved_hosts_still_work_and_html_is_stripped(fetcher):
    fetcher.routes["https://docs.oracle.com/a"] = (301, {"location": "/b"}, "")
    fetcher.routes["https://docs.oracle.com/b"] = (200, {}, "<html><script>x()</script><p>Create a <b>supplier</b></p></html>")
    assert fetcher("https://docs.oracle.com/a") == "Create a supplier"
    assert fetcher.requested[-2:] == ["https://docs.oracle.com/a", "https://docs.oracle.com/b"]


def test_a_redirect_loop_gives_up(fetcher):
    fetcher.routes["https://docs.oracle.com/a"] = (302, {"location": "/a"}, "")
    assert fetcher("https://docs.oracle.com/a") == ""
    assert len(fetcher.requested) == 6                                 # first request + 5 hops


def test_an_ad_hoc_fetch_from_an_unlisted_host_may_not_hop_to_a_private_one(fetcher):
    fetcher.routes["https://blog.example.net/p"] = (302, {"location": "http://127.0.0.1:6379/"}, "")
    assert fetcher("https://blog.example.net/p") == ""
    assert fetcher.requested == ["https://blog.example.net/p"]


def test_the_response_body_is_read_with_a_cap(fetcher):
    fetcher.routes["https://docs.oracle.com/big"] = (200, {}, "<p>" + "word " * 2_000_000 + "</p>")
    text = fetcher("https://docs.oracle.com/big")
    assert 0 < len(text) <= 50000


# ═════════════════════════════ audit coverage ════════════════════════════════

@pytest.mark.anyio
async def test_logout_revokes_the_token_and_is_audited(isolated_db):
    from core.audit import get_audit_log
    u, h = await _user()
    async with _client() as c:
        assert (await c.post("/auth/logout", headers=h)).status_code == 200
        assert (await c.get("/auth/me", headers=h)).status_code == 401
        await c.post("/auth/logout")                       # no token: a harmless no-op, not audited
    rows = await get_audit_log(event_type="logout", limit=20)
    assert [r["user_id"] for r in rows] == [u["id"]]
