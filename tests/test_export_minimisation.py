"""
SEC-081 — customer-facing exports never carry the full source document
(`_raw_text`, `_doc_sections`) or internal diagnostics (hostname, git commit,
KB state, LLM call trace with prompt previews).
"""
import json
import uuid

import httpx
import pytest

import app as _app
import core.database as _database
import core.settings as _settings
from core.auth import create_access_token
from core.database import create_user_with_role, init_db
from core.export_helpers import strip_internal_fields
from core.impact_output_builder import build_impact_json
from core.output_builder import build_json
from core.video_output_builder import build_video_json

SECRET_DOC = "CONFIDENTIAL CUSTOMER SOURCE DOCUMENT TEXT 9f2c"
DIAG = {"environment": {"hostname": "build-box-7", "git_commit": "abc1234"},
        "llm_call_trace": [{"prompt_preview": "SYSTEM PROMPT internal", "response_preview": "x"}]}


def _requirements():
    return {"module": "Payables", "functional_requirements": [{"id": "FR-1", "description": "Pay invoices"}],
            "_raw_text": SECRET_DOC, "_doc_sections": [{"title": "S1", "content": SECRET_DOC}],
            "_validation_errors": ["kept on purpose"]}


def test_strip_internal_fields_is_deep_and_non_mutating():
    src = {"a": {"_raw_text": "x", "keep": 1, "diagnostics": {}}, "l": [{"api_key": "k", "v": 2}]}
    out = strip_internal_fields(src)
    assert out == {"a": {"keep": 1}, "l": [{"v": 2}]}
    assert "_raw_text" in src["a"] and "api_key" in src["l"][0]   # input untouched


def test_test_generation_json_export_has_no_source_text_or_diagnostics(tmp_path):
    reqs = _requirements()
    test_data = {"test_cases": [{"tc_id": "TC-1", "tc_name": "Pay"}], "test_scenarios": [],
                 "generation_stats": {"chunks_failed": 0, "diagnostics": DIAG}}
    path = build_json(reqs, test_data, {"module": "Payables"}, str(tmp_path))
    text = open(path, encoding="utf-8").read()
    doc = json.loads(text)
    assert "_raw_text" not in doc["analysis"] and "_doc_sections" not in doc["analysis"]
    assert "diagnostics" not in doc["statistics"]
    assert SECRET_DOC not in text and "build-box-7" not in text and "SYSTEM PROMPT" not in text
    assert doc["analysis"]["functional_requirements"][0]["id"] == "FR-1"
    assert doc["analysis"]["_validation_errors"] == ["kept on purpose"]
    assert reqs["_raw_text"] == SECRET_DOC          # the running job's copy is unchanged


def test_impact_and_video_json_exports_drop_diagnostics(tmp_path):
    ipath = build_impact_json({"impacted_modules": [], "stats": {"total_impacted_modules": 0, "diagnostics": DIAG}},
                              {"oracle_release": "26C"}, str(tmp_path))
    itext = open(ipath, encoding="utf-8").read()
    assert "diagnostics" not in itext and "build-box-7" not in itext
    vpath = build_video_json({"steps": [], "diagnostics": DIAG}, {}, str(tmp_path), 1.0)
    assert "build-box-7" not in open(vpath, encoding="utf-8").read()


def test_public_stats_strips_diagnostics():
    assert _app._public_stats({"test_cases_count": 3, "diagnostics": DIAG}) == {"test_cases_count": 3}
    assert _app._public_stats(None) == {}


@pytest.mark.anyio
async def test_download_json_strips_legacy_file_with_raw_text(monkeypatch, tmp_path):
    """A JSON written before the builders were fixed still embeds _raw_text:
    the download route filters it on the way out."""
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "export_min.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    user = await create_user_with_role(f"u-{uuid.uuid4().hex[:8]}@example.com", "u", "x", role="analyst")
    legacy = tmp_path / "legacy_TestCases.json"
    legacy.write_text(json.dumps({"analysis": _requirements(), "test_cases": [{"tc_id": "TC-1"}],
                                  "statistics": {"diagnostics": DIAG}}))
    job = _app.Job(job_id=str(uuid.uuid4()), status=_app.JobStatus.COMPLETE,
                   params={"user_id": user["id"]}, output_json_path=str(legacy))
    _app.JOB_STORE[job.job_id] = job
    try:
        token = create_access_token(user["id"], user["email"])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            resp = await c.get(f"/download/{job.job_id}?format=json", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        assert SECRET_DOC not in resp.text and "build-box-7" not in resp.text
        assert resp.json()["test_cases"] == [{"tc_id": "TC-1"}]
        assert "attachment" in resp.headers.get("content-disposition", "")
    finally:
        _app.JOB_STORE.pop(job.job_id, None)
