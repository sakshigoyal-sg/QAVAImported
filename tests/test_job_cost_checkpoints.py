"""
SEC-080 — the daily AI cost cap and the per-call token cap are enforced during
long jobs, not only when the job is submitted.

Fake LLM clients and a fresh CostTracker per test; no network, no real DB.
"""
import types
import uuid

import pytest

import app as _app
import core.cost_tracker as _ct_mod
import core.impact_analyzer as _ia
import core.test_generator as _tg
from core.cost_tracker import CallTooLarge, CostLimitError, CostTracker, DailyBudgetExhausted
from core.settings import settings


@pytest.fixture(autouse=True)
def _fresh_tracker(monkeypatch):
    tracker = CostTracker()
    monkeypatch.setattr(_ct_mod, "cost_tracker", tracker)
    monkeypatch.setattr(settings, "max_daily_cost_usd", 1.0)
    monkeypatch.delenv("MAX_TOKENS_PER_CALL", raising=False)
    yield tracker


def _spend(tracker, usd: float) -> None:
    # anthropic blended rate is $0.006 / 1K tokens
    tracker.record("anthropic", int(usd / 0.006 * 1000) + 1)


# ── cost_tracker ─────────────────────────────────────────────────────────────

def test_budget_exhausted_and_call_check(_fresh_tracker):
    t = _fresh_tracker
    assert t.budget_exhausted() is None
    t.check_call_budget("anthropic", 10_000)            # $0.06 — fine
    with pytest.raises(CallTooLarge):
        t.check_call_budget("anthropic", 150_000)       # over the default 100K per-call cap
    _spend(t, 0.99)
    with pytest.raises(DailyBudgetExhausted):
        t.check_call_budget("anthropic", 10_000)
    # a refusal for the daily cap makes job checkpoints stop too (fail closed)
    assert "daily AI cost limit" in t.budget_exhausted()


def test_per_call_cap_is_configurable(monkeypatch, _fresh_tracker):
    monkeypatch.setenv("MAX_TOKENS_PER_CALL", "5000")
    with pytest.raises(CallTooLarge):
        _fresh_tracker.check_call_budget("openai", 6000)


# ── call site ────────────────────────────────────────────────────────────────

class _FakeOpenAI:
    def __init__(self):
        self.calls = 0
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls += 1
        msg = types.SimpleNamespace(content="ok")
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)],
                                     usage=types.SimpleNamespace(prompt_tokens=10, completion_tokens=5))


def test_call_ai_refuses_before_calling_the_provider_when_budget_exhausted(_fresh_tracker):
    client = _FakeOpenAI()
    assert _tg.call_ai(client, "openai", "m", "sys", "user", max_tokens=100) == "ok"
    assert client.calls == 1
    _spend(_fresh_tracker, 1.0)
    with pytest.raises(DailyBudgetExhausted):
        _tg.call_ai(client, "openai", "m", "sys", "user", max_tokens=100)
    assert client.calls == 1                             # no provider call made


def test_call_ai_refuses_an_oversized_prompt(_fresh_tracker):
    client = _FakeOpenAI()
    with pytest.raises(CallTooLarge):
        _tg.call_ai(client, "openai", "m", "s", "x" * 500_000, max_tokens=100)
    assert client.calls == 0


def test_retry_and_provider_fallback_never_retry_a_budget_refusal(monkeypatch):
    attempts, marked = [], []

    def _refuse(*a, **k):
        attempts.append(1)
        raise DailyBudgetExhausted("Daily AI cost limit reached")

    import core.enterprise_provider as _ep
    monkeypatch.setattr(_ep, "mark_provider_failure", lambda p, e: marked.append(p))
    monkeypatch.setattr(_ep, "get_enterprise_providers",
                        lambda **k: [("groq", "k", "m"), ("openai", "k2", "m2")])
    with pytest.raises(CostLimitError):
        _tg._call_with_provider_fallback(_refuse, object(), "anthropic", "m", "s", "u", 100, allow_tight_tpm=True)
    assert attempts == [1]          # no backoff retry, no fallback provider
    assert marked == []             # and no provider is circuit-broken for it


# ── impact passes ────────────────────────────────────────────────────────────

def test_impact_dispatch_stops_between_passes_and_skips_retry():
    ran, state = [], {"stop": False}

    def _run_one(spec):
        ran.append(spec["label"])
        state["stop"] = True                     # the first pass used up the budget
        return {"impacted_modules": []}

    specs = [{"label": f"excerpt {i}"} for i in range(3)]
    results, errors, attempts, _ = _ia._dispatch_passes(specs, _run_one, workers=1, cooloff_seconds=0,
                                                        retry_failed=True, stop_check=lambda: state["stop"])
    assert ran == ["excerpt 0"]
    assert results[0] is not None and results[1] is None and results[2] is None
    assert isinstance(errors[1], _ia.ImpactPassStopped)
    assert attempts == [1, 0, 0]


def test_impact_dispatch_without_stop_check_is_unchanged():
    specs = [{"label": "a"}, {"label": "b"}]
    results, errors, attempts, _ = _ia._dispatch_passes(specs, lambda s: {"ok": s["label"]}, 1, 0)
    assert [r["ok"] for r in results] == ["a", "b"] and errors == [None, None]


# ── job workers ──────────────────────────────────────────────────────────────

async def _noop(*a, **k):
    return None


@pytest.fixture
def _job_env(monkeypatch, tmp_path):
    monkeypatch.setattr(_app._db, "upsert_job", _noop)
    monkeypatch.setattr(_app, "_send_notifications", _noop)
    monkeypatch.setattr(_app, "_resolve_ai_config", lambda p: ("openai", "k", "m"))
    monkeypatch.setattr(_app, "create_ai_client", lambda p, k: object())
    created = []

    def _new(job_type):
        job = _app.Job(job_id=str(uuid.uuid4()), job_type=job_type, params={"user_id": 1})
        _app.JOB_STORE[job.job_id] = job
        created.append(job.job_id)
        return job
    yield _new
    for jid in created:
        _app.JOB_STORE.pop(jid, None)


def _assert_cost_failed(job):
    assert job.status == _app.JobStatus.FAILED
    assert job.error == _app.COST_LIMIT_ERROR_CODE
    assert job.no_retry and job.cancelled
    assert "daily AI cost limit" in _app._failed_message(job)
    assert job.output_json_path is None and job.output_excel_path is None


@pytest.mark.anyio
async def test_generation_job_stops_at_checkpoint_and_is_never_completed(_job_env, monkeypatch, tmp_path, _fresh_tracker):
    job = _job_env(_app.JobType.TEST_GENERATION)
    parsed = types.SimpleNamespace(raw_text="Some FDD text", warnings=[], char_count=13, filename="d.docx",
                                   doc_type_hint="FDD", tables_found=0)
    monkeypatch.setattr(_app, "parse_document", lambda path, dt: parsed)
    generate_called = []

    def _fake_extract(client, provider, model, parsed, params, project_config=None, progress_cb=None, cancel_check=None):
        _spend(_fresh_tracker, 1.0)                  # one section's calls exhaust the day's budget
        if cancel_check and cancel_check():          # the real loop polls this before the next section
            raise _app.GenerationCancelled()
        return {"functional_requirements": []}

    monkeypatch.setattr(_app, "extract_requirements", _fake_extract)
    monkeypatch.setattr(_app, "generate_test_cases", lambda *a, **k: generate_called.append(1))
    f = tmp_path / "d.docx"
    f.write_text("x")
    await _app.run_generation_job(job.job_id, str(f), {"doc_type": "AUTO"}, user_id=1)
    _assert_cost_failed(job)
    assert generate_called == []


@pytest.mark.anyio
async def test_generation_cost_refusal_does_not_degrade_to_kb_only_complete(_job_env, monkeypatch, tmp_path, _fresh_tracker):
    """generate_test_cases raising a budget refusal must not take the 'AI failed,
    return the KB-validated cases as complete' path."""
    job = _job_env(_app.JobType.TEST_GENERATION)
    parsed = types.SimpleNamespace(raw_text="text", warnings=[], char_count=4, filename="d.docx",
                                   doc_type_hint="FDD", tables_found=0)
    monkeypatch.setattr(_app, "parse_document", lambda path, dt: parsed)
    monkeypatch.setattr(_app, "extract_requirements", lambda *a, **k: {"functional_requirements": []})

    def _refuse(*a, **k):
        _spend(_fresh_tracker, 1.0)
        _fresh_tracker.check_call_budget("openai", 1000)     # what call_ai does before the next call

    monkeypatch.setattr(_app, "generate_test_cases", _refuse)
    f = tmp_path / "d.docx"
    f.write_text("x")
    await _app.run_generation_job(job.job_id, str(f), {"doc_type": "AUTO"}, user_id=1)
    _assert_cost_failed(job)


@pytest.mark.anyio
async def test_enterprise_cascade_does_not_retry_a_cost_stop(_job_env, monkeypatch):
    job = _job_env(_app.JobType.TEST_GENERATION)
    runs = []

    async def _runner(provider, api_key, model):
        runs.append(provider)
        _app._halt_job_for_budget(job, "The platform's daily AI cost limit ($1) has been reached")

    await _app._run_enterprise_cascade(job.job_id, _runner, [("anthropic", "k", "m"), ("openai", "k", "m")], 1)
    assert runs == ["anthropic"]
    assert job.status == _app.JobStatus.FAILED


@pytest.mark.anyio
async def test_impact_job_stops_mid_run_and_is_not_published(_job_env, monkeypatch, _fresh_tracker):
    job = _job_env(_app.JobType.IMPACT_ANALYSIS)
    built = []
    monkeypatch.setattr(_app.kb, "retrieve_impact_examples", lambda *a, **k: [])

    def _fake_analyze(client, provider, model, text, params, kb_examples=None, scope_provenance=None,
                      project_integration_rows=None, stop_check=None):
        _spend(_fresh_tracker, 1.0)
        assert stop_check is not None and stop_check() is True      # polled before the next pass
        return {"stats": {}, "analysis_complete": False, "analysis_status": "partial"}

    monkeypatch.setattr(_app, "analyze_release_impact", _fake_analyze)
    monkeypatch.setattr(_app, "build_impact_json", lambda *a, **k: built.append(1))
    await _app.run_impact_job(job.job_id, "release text", {"oracle_release": "26C"}, user_id=1)
    _assert_cost_failed(job)
    assert built == []


@pytest.mark.anyio
async def test_video_job_stops_between_frame_batches(_job_env, monkeypatch, tmp_path, _fresh_tracker):
    job = _job_env(_app.JobType.VIDEO_ANALYSIS)
    batches = []

    def _fake_video(client, provider, model, path, params, progress_fn):
        for i in range(3):
            progress_fn("analyzing", 20 + i, f"batch {i}")      # checkpoint before each batch
            batches.append(i)
            _spend(_fresh_tracker, 0.6)
        return {"steps": []}

    monkeypatch.setattr(_app, "analyze_video", _fake_video)
    f = tmp_path / "v.mp4"
    f.write_text("x")
    await _app.run_video_job(job.job_id, str(f), {}, user_id=1)
    _assert_cost_failed(job)
    assert batches == [0, 1]


@pytest.mark.anyio
async def test_batch_does_not_start_files_after_the_budget_is_exhausted(monkeypatch, tmp_path, _fresh_tracker):
    monkeypatch.setattr(_app._db, "upsert_job", _noop)
    started = []

    async def _fake_gen(job_id, file_path, params, user_id=0):
        started.append(file_path)
        _spend(_fresh_tracker, 1.0)
        _app.JOB_STORE[job_id].status = _app.JobStatus.COMPLETE

    monkeypatch.setattr(_app, "run_generation_job", _fake_gen)
    batch_id = str(uuid.uuid4())
    _app.BATCH_JOB_STORE[batch_id] = _app.BatchJob(batch_id=batch_id)
    files = []
    for i in range(3):
        p = tmp_path / f"f{i}.docx"
        p.write_text("x")
        files.append((p.name, str(p)))
    try:
        await _app.run_batch_job(batch_id, files, {"user_id": 1})
        batch = _app.BATCH_JOB_STORE[batch_id]
        assert len(started) == 1
        assert [s.error for s in batch.sub_jobs[1:]] == [_app.COST_LIMIT_ERROR_CODE] * 2
    finally:
        for s in _app.BATCH_JOB_STORE.pop(batch_id).sub_jobs:
            _app.JOB_STORE.pop(s.job_id, None)
