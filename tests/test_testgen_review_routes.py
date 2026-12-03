"""Route-level regression tests for the test-generation job paths in app.py
(upload validation, friendly failures, cooperative cancel, stall reaper, batch).

Same isolated temp-DB pattern as tests/test_impact_job_authorization.py — never
touches data/portal.db — and every LLM / builder call is stubbed.
"""
import asyncio
import io
import threading
import time
import uuid
import zipfile

import httpx
import pytest

import app as _app
import core.database as _database
import core.settings as _settings
from core.database import create_user_with_role, init_db

pytestmark = pytest.mark.anyio

_BLANK_PDF = b"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj
trailer<</Root 1 0 R/Size 4>>
%%EOF
"""
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600


class _FakeKB:
    """Replaces app.kb: no knowledge_base/ reads, nothing written to the repo."""
    def retrieve_test_examples(self, *a, **k):
        return []

    def retrieve_relevant_test_cases(self, *a, **k):
        return []

    def queue_for_review(self, requirements, test_data, params, stats, project_id=None):
        _FakeKB.queued = test_data
        return {"queued": len(test_data.get("test_cases", [])), "duplicates_skipped": 0}

    queued = None


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "testgen_routes_portal.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    out = tmp_path / "outputs"
    out.mkdir()
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(_app, "OUTPUT_DIR", out)
    monkeypatch.setattr(_app, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(_app, "DIAGNOSTICS_DIR", tmp_path / "diag")
    monkeypatch.setattr(_app, "kb", _FakeKB())
    _FakeKB.queued = None
    from core.cost_tracker import cost_tracker

    def _reset_process_global_state():
        # Module-level stores shared by every test in the session: jobs, and the
        # per-user (20/min) + global (60/min) request windows of cost_and_rate_gate.
        # These tests POST to LLM routes ~15 times as users 1/2; without the reset
        # the leftover counts made LATER test files get a spurious 429.
        _app.JOB_STORE.clear()
        _app.BATCH_JOB_STORE.clear()
        _app._user_request_times.clear()
        cost_tracker._request_timestamps.clear()

    _reset_process_global_state()
    await init_db()
    yield
    _reset_process_global_state()


def _docx_bytes(text="The system shall create supplier invoices."):
    import docx
    d = docx.Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


async def _make_user(prefix="owner"):
    from core.auth import create_access_token
    user = await create_user_with_role(f"{prefix}-{uuid.uuid4().hex[:8]}@example.com", prefix, "not-a-real-hash",
                                       role="analyst", org_id=None)
    return user, create_access_token(user["id"], user["email"])


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test")


def _hdr(token):
    return {"Authorization": f"Bearer {token}"}


def _form(**extra):
    base = {"provider": "anthropic", "api_key": "test-key-not-real", "model": "", "module": "AUTO",
            "oracle_release": "AUTO", "doc_type": "AUTO"}
    base.update(extra)
    return base


class _Pipeline:
    """Stubs for the LLM-facing parts of run_generation_job."""

    def __init__(self, monkeypatch):
        self.built = []
        self.release = threading.Event()
        self.entered = threading.Event()
        self.block_generation = False
        self.saw_cancel = []
        monkeypatch.setattr(_app, "create_ai_client", lambda provider, key: object())
        monkeypatch.setattr(_app, "extract_requirements", self._extract)
        monkeypatch.setattr(_app, "generate_test_cases", self._generate)
        for name in ("build_excel", "build_json", "build_word"):
            monkeypatch.setattr(_app, name, self._builder(name))

    def _extract(self, client, provider, model, parsed, params, project_config=None, progress_cb=None,
                 cancel_check=None):
        return {"module": "Payables", "release": "26B", "functional_requirements": [
            {"id": "FR-001", "description": "Create invoice", "process_id": "BP-001"}],
            "business_processes": [{"id": "BP-001", "name": "Pay"}], "_doc_sections": []}

    def _generate(self, client, provider, model, requirements, params, kb_examples=None, similar_tcs=None,
                  project_config=None, progress_cb=None, cancel_check=None):
        self.entered.set()
        if self.block_generation:
            self.release.wait(10)
            self.saw_cancel.append(bool(cancel_check and cancel_check()))
        tcs = [{"tc_id": "TC-001", "tc_name": "Create invoice", "test_type": "Positive",
                "requirement_id": "FR-001", "steps": [{"action": "a", "expected_result": "b"}],
                "quality_gate_verdict": "CONFIRMED"},
               {"tc_id": "TC-002", "tc_name": "Empty case", "test_type": "Validation", "requirement_id": "FR-001",
                "steps": [], "quality_gate_verdict": "UNKNOWN_REQUIRES_REVIEW",
                "quality_gate_reasons": ["No steps generated."]}]
        return {"test_cases": tcs, "test_scenarios": [],
                "generation_stats": {"chunks_attempted": 1, "chunks_failed": 0,
                                     "warnings": ["1 of 3 document section(s) could not be analysed."]}}

    def _builder(self, name):
        def _b(*a, **k):
            self.built.append(name)
            return f"/tmp/{name}.out"
        return _b


async def test_upload_rejects_legacy_and_mislabelled_files_immediately():
    _user, token = await _make_user()
    async with _client() as c:
        old_doc = await c.post("/upload", data=_form(), files={"file": ("old.doc", _OLE)}, headers=_hdr(token))
        fake_pdf = await c.post("/upload", data=_form(), files={"file": ("a.pdf", b"not a pdf")}, headers=_hdr(token))
        locked = await c.post("/upload", data=_form(), files={"file": ("a.docx", _OLE)}, headers=_hdr(token))
    assert old_doc.status_code == 422 and "Save As .docx" in old_doc.json()["detail"]
    assert fake_pdf.status_code == 422 and "not a valid PDF" in fake_pdf.json()["detail"]
    assert locked.status_code == 422 and "password" in locked.json()["detail"].lower()
    assert not [j for j in _app.JOB_STORE.values() if j.params.get("original_filename") in ("old.doc", "a.pdf")]


async def test_scanned_pdf_fails_with_an_actionable_message_in_error_message(monkeypatch):
    _Pipeline(monkeypatch)
    user, token = await _make_user()
    async with _client() as c:
        res = await c.post("/upload", data=_form(), files={"file": ("scan.pdf", _BLANK_PDF)}, headers=_hdr(token))
        assert res.status_code == 202, res.text
        status = (await c.get(f"/status/{res.json()['job_id']}", headers=_hdr(token))).json()
    assert status["status"] == "failed"
    assert "scanned" in status["error_message"].lower() and "OCR" in status["error_message"]
    assert not status["error_message"].startswith("Failed:")
    job = _app.JOB_STORE[res.json()["job_id"]]
    assert job.no_retry is True                      # another AI provider cannot read a scan either


async def test_unexpected_failure_message_is_friendly_not_a_raw_exception(monkeypatch):
    pipe = _Pipeline(monkeypatch)

    def boom(*a, **k):
        raise RuntimeError("Error code: 401 - {'type': 'authentication_error', 'message': 'invalid x-api-key sk-ant-SECRET'}")
    monkeypatch.setattr(_app, "extract_requirements", boom)
    user, token = await _make_user()
    async with _client() as c:
        res = await c.post("/upload", data=_form(), files={"file": ("ok.docx", _docx_bytes())}, headers=_hdr(token))
        status = (await c.get(f"/status/{res.json()['job_id']}", headers=_hdr(token))).json()
    assert status["status"] == "failed"
    assert "rejected the API key" in status["error_message"]
    assert "sk-ant-SECRET" not in status["error_message"] and "Error code" not in status["error_message"]
    assert "authentication_error" in status["error"]         # machine value kept for the provider cascade


async def test_happy_path_surfaces_generation_warnings_and_filters_the_review_queue(monkeypatch):
    pipe = _Pipeline(monkeypatch)
    user, token = await _make_user()
    async with _client() as c:
        res = await c.post("/upload", data=_form(), files={"file": ("ok.docx", _docx_bytes())}, headers=_hdr(token))
        status = (await c.get(f"/status/{res.json()['job_id']}", headers=_hdr(token))).json()
    assert status["status"] == "complete", status
    assert status["message"].startswith("Complete with warnings")
    assert any("could not be analysed" in l["message"] for l in status["log"])
    assert status["stats"]["review_excluded"] == 1                   # the step-less case never reaches SME review
    assert [t["tc_id"] for t in _FakeKB.queued["test_cases"]] == ["TC-001"]
    assert pipe.built == ["build_excel", "build_json", "build_word"] or sorted(pipe.built) == ["build_excel", "build_json", "build_word"]


async def test_cancelled_job_stays_cancelled_and_no_outputs_are_built(monkeypatch):
    pipe = _Pipeline(monkeypatch)
    pipe.block_generation = True
    user, token = await _make_user()
    async with _client() as c:
        post = asyncio.create_task(c.post("/upload", data=_form(), files={"file": ("ok.docx", _docx_bytes())},
                                          headers=_hdr(token)))
        # wait until generation is running in its worker thread
        for _ in range(200):
            if pipe.entered.is_set():
                break
            await asyncio.sleep(0.02)
        assert pipe.entered.is_set(), "generation never started"
        job_id = next(iter(_app.JOB_STORE))
        cancel = await c.delete(f"/jobs/{job_id}", headers=_hdr(token))
        assert cancel.json() == {"cancelled": True}
        assert _app.JOB_STORE[job_id].cancelled is True
        pipe.release.set()                                # the (stubbed) generator now "finishes" anyway
        await post
        status = (await c.get(f"/status/{job_id}", headers=_hdr(token))).json()
    assert pipe.saw_cancel == [True]                      # the worker could see the cancellation
    assert status["status"] == "failed" and status["error"] == "Cancelled by user."
    assert status["error_message"] == "Cancelled by user."
    assert pipe.built == []                               # nothing built, nothing overwritten with COMPLETE


async def test_update_job_never_revives_a_cancelled_job():
    job = _app.Job(job_id="j1")
    job.cancelled = True
    job.status = _app.JobStatus.FAILED
    job.message = "Cancelled by user."
    _app._update_job(job, _app.JobStatus.GENERATING, 70, "still working...")
    assert job.status == _app.JobStatus.FAILED and job.message == "Cancelled by user." and job.progress == 0


async def test_enterprise_cascade_does_not_resurrect_a_cancelled_job():
    job = _app.Job(job_id="cascade-1")
    _app.JOB_STORE["cascade-1"] = job
    attempts = []

    async def runner(provider, key, model):
        attempts.append(provider)
        job.cancelled = True
        job.status = _app.JobStatus.FAILED
        job.error = "Cancelled by user."

    await _app._run_enterprise_cascade("cascade-1", runner, [("a", "k", "m"), ("b", "k", "m"), ("c", "k", "m")], 0)
    assert attempts == ["a"]                              # did not move on to providers b and c
    assert job.status == _app.JobStatus.FAILED


async def test_enterprise_cascade_does_not_retry_when_the_document_is_the_problem():
    job = _app.Job(job_id="cascade-2")
    _app.JOB_STORE["cascade-2"] = job
    attempts = []

    async def runner(provider, key, model):
        attempts.append(provider)
        job.status = _app.JobStatus.FAILED
        job.error = "No readable text was found in this PDF"
        job.no_retry = True

    await _app._run_enterprise_cascade("cascade-2", runner, [("a", "k", "m"), ("b", "k", "m")], 0)
    assert attempts == ["a"]


async def test_stall_reaper_fails_silent_jobs_sets_cancelled_and_spares_live_ones(monkeypatch):
    monkeypatch.setattr(_settings.settings, "cleanup_interval_seconds", 0)
    now = time.time()

    def mk(job_id, status, last_activity_age, job_type=_app.JobType.TEST_GENERATION):
        j = _app.Job(job_id=job_id, job_type=job_type, status=status, created_at=now - 99999)
        j.params = {"user_id": 0}
        j.log.append({"ts": now - last_activity_age, "level": "info", "message": "x"})
        _app.JOB_STORE[job_id] = j
        return j

    stalled = mk("stalled-1", _app.JobStatus.GENERATING, 4000)               # silent for > the stall window (JOB_STALL_SECONDS, 1 h)
    long_but_alive = mk("alive-1", _app.JobStatus.GENERATING, 30)            # 'old' (created long ago) but logging
    done = mk("done-1", _app.JobStatus.COMPLETE, 4000)
    other_type = mk("other-1", _app.JobStatus.GENERATING, 4000, job_type=_app.JobType.VIDEO_ANALYSIS)

    task = asyncio.create_task(_app.cleanup_old_jobs())
    for _ in range(100):
        await asyncio.sleep(0.01)
        if stalled.status == _app.JobStatus.FAILED:
            break
    task.cancel()
    assert stalled.status == _app.JobStatus.FAILED and stalled.cancelled is True
    assert "no progress" in stalled.message
    assert long_but_alive.status == _app.JobStatus.GENERATING             # age alone no longer kills a job
    assert done.status == _app.JobStatus.COMPLETE
    # Merged with the security review's generic reaper: ANY unfinished job type that has been
    # silent past the window is reaped (the original reaper was meant for every job type; it
    # just never matched anything because it compared against a status that does not exist).
    assert other_type.status == _app.JobStatus.FAILED and other_type.cancelled is True


async def test_batch_reports_skipped_files_and_other_users_cannot_read_it(monkeypatch):
    _Pipeline(monkeypatch)
    owner, owner_token = await _make_user("owner")
    other, other_token = await _make_user("other")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("good.docx", _docx_bytes())
        z.writestr("legacy.doc", _OLE)
        z.writestr("locked.xlsx", _OLE)
        z.writestr("nested.zip", b"PK\x03\x04")
    async with _client() as c:
        res = await c.post("/batch/upload", data={"provider": "anthropic", "api_key": "k", "model": ""},
                           files={"file": ("batch.zip", buf.getvalue())}, headers=_hdr(owner_token))
        assert res.status_code == 202, res.text
        body = res.json()
        assert body["filenames"] == ["good.docx"]
        skipped = " | ".join(body["skipped"])
        assert "legacy.doc" in skipped and "locked.xlsx" in skipped and "nested.zip" in skipped
        assert "skipped" in body["message"]
        batch_id = body["batch_id"]
        forbidden = await c.get(f"/batch/status/{batch_id}", headers=_hdr(other_token))
        forbidden_dl = await c.get(f"/batch/download/{batch_id}", headers=_hdr(other_token))
        allowed = await c.get(f"/batch/status/{batch_id}", headers=_hdr(owner_token))
    assert forbidden.status_code == 403 and forbidden_dl.status_code == 403
    assert allowed.status_code == 200
    # the sub-job ran as the uploading user (it was persisted under user 0 before)
    sub = next(j for j in _app.JOB_STORE.values() if j.params.get("original_filename") == "good.docx")
    assert sub.params["user_id"] == owner["id"]
    row = await _database.get_job_by_id(sub.job_id)
    assert row is not None and row["user_id"] == owner["id"]


async def test_batch_zip_bomb_member_is_skipped(monkeypatch):
    _Pipeline(monkeypatch)
    monkeypatch.setattr(_app, "MAX_FILE_SIZE_MB", 0.001)           # ~1 KB per-file cap for the test
    _owner, token = await _make_user()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("bomb.docx", b"PK\x03\x04" + b"0" * 5_000_000)   # compresses to a few KB, expands to ~5 MB
    async with _client() as c:
        res = await c.post("/batch/upload", data={"provider": "anthropic", "api_key": "k", "model": ""},
                           files={"file": ("batch.zip", buf.getvalue())}, headers=_hdr(token))
    assert res.status_code == 422
    assert "per-file limit" in res.json()["detail"]


def test_published_case_stats_use_the_final_merged_population():
    from core.testgen_support import summarize_published_cases

    cases = [
        {"test_type": "Positive", "source": "KB", "requirement_id": "R1"},
        {"test_type": "Validation", "requirement_id": "R1"},
        {"test_type": "Negative", "requirement_id": ""},
        {"test_type": ["legacy unsupported shape"], "requirement_id": "R2"},
        {"test_type": "Reconciliation"},
    ]
    assert summarize_published_cases(cases, 2) == {
        "test_cases_count": 5, "scenarios_count": 2, "positive_count": 1,
        "negative_count": 1, "boundary_count": 0, "security_count": 0,
        "integration_count": 0, "reconciliation_count": 1, "resilience_count": 0,
        "requirements_covered": 2,
    }
