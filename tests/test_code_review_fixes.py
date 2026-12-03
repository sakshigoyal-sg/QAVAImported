"""Regression tests for the 2026-11-26 basic code review fixes (CR-13, CR-14, CR-44, CR-54)."""
import pytest


def test_agent_tools_imports_asyncio():          # CR-14: ingest tool used asyncio.to_thread unimported
    import agent.tools as t
    assert hasattr(t, "asyncio")


def test_app_imports_tempfile():                 # CR-13: /api/kb/smart-ingest used tempfile unimported
    import app
    assert hasattr(app, "tempfile")


@pytest.mark.parametrize("mod", ["core.automation_studio.store", "core.config_platform.store"])
def test_store_helpers_refuse_unsafe_identifiers(mod):   # CR-44
    import importlib
    m = importlib.import_module(mod)
    with pytest.raises(ValueError):
        m._check_idents("tests", {"name; DROP TABLE x": 1})
    with pytest.raises(ValueError):
        m._check_idents("tests; --", {"name": 1})
    m._check_idents("studio_tests", {"name": 1, "status_2": 2})


def test_source_verify_refuses_file_urls(monkeypatch):   # CR-54
    from core import source_catalog as sc
    called = []
    monkeypatch.setattr(sc.urllib.request, "urlopen", lambda *a, **k: called.append(1))
    cat = sc.SourceCatalog.__new__(sc.SourceCatalog)
    cat._catalog = {"sources": [{"source_id": "x", "root_url": "file:///etc/passwd", "status": "draft"}]}
    try:
        cat.verify_url("x", save=False)
    except Exception:
        pass
    assert not called


def test_scenario_coverage_keyword_fallback(monkeypatch):    # CR-06: matching logic now lives in core/
    import core.tc_semantic_index as idx
    from core.scenario_coverage import match_scenarios
    monkeypatch.setattr(idx, "get_index_stats", lambda: {"indexed_test_cases": 0})
    tcs = [{"name": "Create supplier invoice with tax", "module": "Payables", "type": "", "priority": ""},
           {"name": "Approve supplier invoice", "module": "Payables", "type": "", "priority": ""}]
    out = match_scenarios(["Create supplier invoice", "ab", "Reverse journal entry"], tcs,
                          {"approve supplier invoice": True}, "", 1, None)
    statuses = [r["status"] for r in out["results"]]
    assert statuses == ["covered", "skipped", "not_covered"]
    assert out["summary"]["match_method"] == "keyword"
    assert out["summary"]["covered"] == 1 and out["not_covered"] == ["Reverse journal entry"]


def test_module_tc_records_merge_kb_steps():                 # CR-06
    from core.module_tc_export import build_module_records
    rows = [{"name": "Create Invoice Negative", "props_json": '{"module": "AP", "pillar": "ERP"}'},
            {"name": "Create Invoice", "props_json": "{}"}]
    lookup = {"Create Invoice": {"steps": [{"step_no": 1, "action": "Open", "expected_result": "Opens"}],
                                 "preconditions": ["Logged in"], "tc_id": "AP-1", "_source": "generated_26b"}}
    recs = build_module_records(rows, lookup, "Payables")
    assert recs[0]["Type"] == "Negative" and recs[0]["Priority"] == "High" and recs[0]["TC ID"].startswith("PAY-")
    assert recs[1]["Test Steps"] == "Step 1: Open → Opens" and recs[1]["Preconditions"] == "• Logged in"
    assert recs[1]["Source"] == "Oracle 26B Templates" and recs[1]["Module"] == "Payables"


def test_env_is_validated_in_one_place(monkeypatch):            # CR-08 / CR-48
    from core import env
    monkeypatch.setenv("ENV", " Production ")
    assert env.env_value() == "production" and env.validate_env() == "production"
    monkeypatch.setenv("ENV", "prodution")                       # typo must not pass silently
    with pytest.raises(env.UnknownEnvError):
        env.validate_env()
    monkeypatch.delenv("ENV")                                    # unset still allowed (warns)
    assert env.validate_env() == "" and env.env_value("development") == "development"


def test_tool_errors_are_redacted_for_the_model():            # CR-47
    from agent.tools import safe_tool_error
    msg = safe_tool_error(OSError("cannot open /Users/me/secret/data.db: SELECT * FROM users WHERE id=1"))
    assert msg.startswith("OSError:")
    assert "/Users" not in msg and "SELECT" not in msg and "users" not in msg
    assert "<path>" in msg
    assert "<path>" in safe_tool_error(RuntimeError("GET https://internal.example/x failed"))
    assert safe_tool_error(KeyError("")) .startswith("KeyError")
