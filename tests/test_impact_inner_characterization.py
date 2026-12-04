"""Characterisation tests for core.impact_analyzer._analyze_release_impact_inner (CR-05).

The function is split into step helpers; its returned result must stay identical. Every LLM call is
faked and everything outside it is stubbed, so each case is deterministic. The volatile parts
(analysis date, diagnostics block with timings and environment) are scrubbed before comparison.
Record goldens ONLY for an intended behaviour change:

    QAVA_WRITE_GOLDEN=1 .venv/bin/python3 -m pytest tests/test_impact_inner_characterization.py
"""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import core.impact_analyzer as ia  # noqa: E402

GOLDEN_DIR = Path(__file__).resolve().parent / "fixtures" / "impact_inner_golden"
NOTES = ("Oracle 26D release notes. Payables Agent is a new AI agent. The legacy SOAP API is deprecated "
         "and removed. Redwood UX for Receivables. " * 8)


def _mod(name, severity="Medium", **kw):
    base = {
        "module_name": name, "pillar": "Financials", "severity": severity, "change_type": "Enhancement",
        "transaction_impact": "Medium", "financial_impact": "Low", "integration_impact": False,
        "ui_impact": "Low", "ai_impact": False, "impact_description": f"{name} changed.",
        "key_changes": [f"{name} change"], "affected_features": [f"{name} screen"],
        "source_citation": "Inferred — verify against Oracle docs",
    }
    base.update(kw)
    return base


def _payload(group):
    if "Financials" in group:
        return {
            "release_version": "26D", "analysis_date": "2026-11-04", "document_summary": "Docs.",
            "overall_risk": "Medium",
            "impacted_modules": [
                _mod("Payables", "High", ai_impact=True, ui_impact="High", change_type="Breaking"),
                _mod("General Ledger", "Medium"), _mod("Procurement", "Low"),
            ],
            "impacted_configurations": [{"config_area": "Approvals", "module": "Payables", "severity": "High",
                                         "description": "d", "action_required": "a"}],
            "impacted_integrations": [{"integration_name": "Legacy SOAP", "module": "Payables",
                                       "change_type": "Removed", "severity": "High", "description": "gone",
                                       "recommended_action": "migrate"}],
            "regression_test_areas": [{"area": "Invoice entry", "module": "Payables", "priority": "P1",
                                       "test_scope": "ts", "rationale": "r"}],
            "recommended_actions": [{"action_id": "ACT-1", "title": "Migrate SOAP", "priority": "Immediate",
                                     "category": "Integration", "description": "d"}],
        }
    return {
        "release_version": "Unknown", "document_summary": "Docs 2.", "overall_risk": "Low",
        "impacted_modules": [_mod("Human Resources", "Medium", pillar="HCM"),
                             _mod("Inventory Management", "High", pillar="SCM")],
        "impacted_configurations": [], "impacted_integrations": [],
        "regression_test_areas": [], "recommended_actions": [],
    }


def _handler(fail_group2=False, empty_exec=True):
    def handler(system, user, n):
        group = "Financials" if "PRIMARY FOCUS: Financials" in user else "HCM"
        if "PRIMARY FOCUS: Financials" not in user and "PRIMARY FOCUS: HCM" not in user:
            group = "Financials"  # single-call path
        if fail_group2 and group == "HCM":
            raise RuntimeError("provider exploded")
        data = _payload(group)
        if not empty_exec:
            data["executive_summary"] = "Exec."
        return json.dumps(data)
    return handler


@pytest.fixture
def isolated(monkeypatch):
    """Stub everything outside the LLM (KB, KG, vector store, crawler)."""
    monkeypatch.setenv("IMPACT_FAILED_CHUNK_COOLOFF", "0")
    monkeypatch.delenv("ENABLE_DEBATE_MODE", raising=False)
    for name in ("IMPACT_MAX_CHUNKS", "IMPACT_CHUNK_CONCURRENCY", "IMPACT_TIGHT_TPM_CEILING"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(ia, "_call_with_retry", lambda fn, *a, **k: fn())
    monkeypatch.setattr(ia, "_client_active_modules_from_kg", lambda: ["Payables"])
    monkeypatch.setattr(ia, "_find_existing_regression_tests", lambda *a, **k: [])
    monkeypatch.setattr(ia, "_ground_citations_from_kb", lambda items, rel: 0)

    def _no_grounding(*a, **k):
        raise RuntimeError("grounding disabled in tests")
    monkeypatch.setattr("core.knowledge_service.get_context", _no_grounding)

    class _KB:
        def get_stats(self):
            return {}
    monkeypatch.setattr("core.knowledge_base.KnowledgeBase", _KB)
    monkeypatch.setattr("core.copilot.ingestion.scheduler.run_release_ingestion", lambda *a, **k: {})
    return monkeypatch


def _run(mp, handler, text=NOTES, **params):
    mp.setattr(ia, "call_ai", lambda client, provider, model, s, u, max_tokens=4096, **kw: handler(s, u, 0))
    base = {"oracle_release": "26D", "module": "All"}
    base.update(params)
    kwargs = {}
    if base.pop("_provenance", False):
        kwargs["scope_provenance"] = {"project_id": 1}
    return ia.analyze_release_impact(None, "anthropic", "m", text, base, **kwargs)


def _scrub(result: dict) -> dict:
    """Result as JSON-comparable data, minus timing / environment / order-dependent fields."""
    data = json.loads(json.dumps(result, default=str, sort_keys=True))
    data.get("stats", {}).pop("diagnostics", None)
    data.get("stats", {}).pop("grounding_provenance", None)  # depends on which knowledge datasets this environment holds
    data.pop("analysis_date", None)
    # Hallucination-gate warnings depend on module registries other tests may have loaded first.
    data.get("validation_summary", {}).pop("warnings", None)
    return data


CASES = {
    "all_pillars": lambda mp: _run(mp, _handler(empty_exec=True)),
    "all_pillars_exec_summary": lambda mp: _run(mp, _handler(empty_exec=False)),
    "partial_failure": lambda mp: _run(mp, _handler(fail_group2=True)),
    "single_module_active_modules": lambda mp: _run(
        mp, _handler(), module="Financials", active_modules="Payables, Cycle Counting"),
    "no_text": lambda mp: _run(mp, _handler(), text=""),
    "scope_provenance": lambda mp: _run(mp, _handler(), _provenance=True, project_id=None),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_inner_result_matches_golden(isolated, name):
    actual = _scrub(CASES[name](isolated))
    path = GOLDEN_DIR / f"{name}.json"
    if os.environ.get("QAVA_WRITE_GOLDEN") == "1":
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(actual, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
        pytest.skip("golden recorded")
    golden = json.loads(path.read_text(encoding="utf-8"))
    assert sorted(actual) == sorted(golden)
    for key in golden:
        assert actual[key] == golden[key], f"result[{key!r}] differs from the golden snapshot"
