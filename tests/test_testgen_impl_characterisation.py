"""Characterisation tests for core.test_generator.generate_test_cases (CR-04).

They pin the full output (cases, scenarios, stats, coverage report) of the
generation pipeline for representative inputs with the LLM mocked, so the
function can be decomposed into phase helpers without changing behaviour.
Golden data: tests/fixtures/testgen_characterisation.json. Regenerate only on a
deliberate behaviour change: QAVA_REGEN_GOLDEN=1 pytest this file.
"""
import hashlib
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import core.test_generator as tg
from core.project_config import ProjectConfig

GOLDEN = os.path.join(os.path.dirname(__file__), "fixtures", "testgen_characterisation.json")


class _KB:
    """KnowledgeBase stand-in; optionally returns one reusable and one adapt match."""
    REUSE_THRESHOLD = 0.85
    matches: dict = {}

    def __init__(self, *a, **k):
        pass

    def get_stats(self):
        return {}

    def find_matches_for_requirements(self, *a, **k):
        return dict(type(self).matches)

    def increment_usage_count(self, *a, **k):
        pass


def _case(name, ttype="Positive", fr="FR-001"):
    return {"tc_name": name, "test_type": ttype, "requirement_id": fr, "priority": "P2",
            "steps": [{"step_no": 1, "action": "Do " + name, "expected_result": "ok"}],
            "expected_final_outcome": "Done " + name}


def _fake_ai(fail_marker=None):
    def fake(client, provider, model, sp, up, max_tokens=4096, call_purpose="", temperature=0.25):
        if fail_marker and fail_marker in up:
            raise RuntimeError("provider down 500")
        tag = hashlib.md5(re.sub(r"\d{4}-\d{2}-\d{2}", "", up).encode()).hexdigest()[:6]
        frs = sorted(set(re.findall(r"FR-\d{3}", up))) or ["FR-001"]
        types = ["Positive", "Validation", "Boundary", "Security", "Integration"]
        cases = [_case(f"{call_purpose} {tag} case {i}", types[i % 5], frs[i % len(frs)]) for i in range(6)]
        return json.dumps({"test_cases": cases, "test_scenarios": []})
    return fake


@pytest.fixture
def env(monkeypatch):
    import core.knowledge_base as kbmod
    import core.knowledge_service as ks
    _KB.matches = {}
    monkeypatch.setattr(kbmod, "KnowledgeBase", _KB)
    monkeypatch.setattr(tg, "_FAILED_CHUNK_COOLOFF_SECONDS", 0)
    monkeypatch.setattr(tg.time, "sleep", lambda s: None)
    monkeypatch.setattr(ks, "get_context", lambda **k: (_ for _ in ()).throw(RuntimeError("off")))
    monkeypatch.setattr(tg, "_PROVIDER_TPM_CEILING", {})
    monkeypatch.delenv("ENABLE_DEBATE_MODE", raising=False)
    monkeypatch.setenv("ENABLE_AI_VALIDATION", "false")
    monkeypatch.setenv("ENABLE_DATA_MINIMIZATION", "false")
    monkeypatch.setattr(tg, "_nav_resolver_enabled", lambda **k: False)
    return monkeypatch


def _reqs(n=4, bps=2):
    return {
        "module": "Payables", "release": "26B", "process_name": "Pay",
        "business_processes": [{"id": f"BP-{i}", "name": f"Process {i}"} for i in range(1, bps + 1)],
        "functional_requirements": [
            {"id": f"FR-{i:03d}", "process_id": f"BP-{(i - 1) % bps + 1}", "description": f"Requirement {i}"}
            for i in range(1, n + 1)],
    }


def _norm(out):
    out = json.loads(json.dumps(out, default=str))
    for tc in out["test_cases"]:
        tc["created_date"] = "D"
    out["generation_stats"].pop("grounding_provenance", None)  # depends on which knowledge datasets this environment holds
    d = out["generation_stats"]["diagnostics"]
    d["environment"] = "E"
    d["kb_state"] = "K"
    d["chunk_trace"] = sorted(d["chunk_trace"], key=lambda c: json.dumps(c, sort_keys=True))
    for c in d["chunk_trace"]:
        c.pop("duration_ms", None)
    d["llm_call_trace"] = len(d["llm_call_trace"])
    d["llm_call_summary"] = {k: (v if k != "total_duration_ms" else 0) for k, v in d["llm_call_summary"].items()}
    return out


def _scenario_fr_mode(env):
    env.setattr(tg, "call_ai", _fake_ai())
    return tg.generate_test_cases(object(), "anthropic", "m", _reqs(), {"module": "Payables"})


def _scenario_fr_mode_sequential_with_failure(env):
    env.setattr(tg, "call_ai", _fake_ai(fail_marker="Requirement 3"))
    return tg.generate_test_cases(object(), "groq", "m", _reqs(n=4, bps=4), {"module": "Payables"})


def _scenario_section_mode_with_custom_and_integration(env):
    env.setattr(tg, "call_ai", _fake_ai())
    reqs = _reqs()
    reqs["_doc_sections"] = [
        {"section_name": "Invoice Entry", "content": "Enter invoices.", "l2_process": "Invoice Entry"},
        {"section_name": "Integration Points", "content": "Interfaces.", "l2_process": "Integration"},
        {"section_name": "Empty", "content": "   "},
    ]
    reqs["_raw_text"] = "Standard text.\n\nCustom rule: the client wants approval above 5000.\n\nMore."
    cfg = ProjectConfig(client_name="Acme", custom_keywords=["Custom rule"], has_3pl=True,
                        integration_sub_sections=[{"id": "INT-1", "name": "Bank", "description": "Bank feed"}])
    return tg.generate_test_cases(object(), "anthropic", "m", reqs, {"module": "Payables"}, project_config=cfg)


def _scenario_kb_reuse(env):
    env.setattr(tg, "call_ai", _fake_ai())
    _KB.matches = {
        "FR-001": {"match_type": "reuse", "score": 0.95, "kb_reuse_mode": "REUSE_AS_IS",
                   "tc": {"tc_name": "Reused invoice case", "tc_type": "Positive", "priority": "P1",
                          "steps_text": "1. Open\n2. Save", "expected_result": "Saved", "kb_entry_id": "e1"}},
        "FR-002": {"match_type": "modify", "score": 0.6, "kb_reuse_mode": "ADAPT_TO_IMPLEMENTATION",
                   "tc": {"tc_name": "Adapt me", "steps_text": "1. x", "kb_entry_id": ""}},
    }
    return tg.generate_test_cases(object(), "anthropic", "m", _reqs(), {"module": "Payables", "project_id": 1})


def _scenario_debate(env):
    os.environ["ENABLE_DEBATE_MODE"] = "true"
    os.environ["DEBATE_COST_AWARE_GATING"] = "false"
    env.setattr(tg, "_DEBATE_AVAILABLE", True)
    env.setattr(tg, "_get_debate_caller", lambda call_ai, *a, **k: _fake_ai())
    env.setattr(tg, "call_ai", _fake_ai())
    try:
        return tg.generate_test_cases(object(), "anthropic", "m", _reqs(n=2, bps=1), {"module": "Payables"})
    finally:
        os.environ.pop("ENABLE_DEBATE_MODE", None)
        os.environ.pop("DEBATE_COST_AWARE_GATING", None)


SCENARIOS = {
    "fr_mode": _scenario_fr_mode,
    "fr_mode_sequential_with_failure": _scenario_fr_mode_sequential_with_failure,
    "section_mode_custom_integration": _scenario_section_mode_with_custom_and_integration,
    "kb_reuse": _scenario_kb_reuse,
    "debate": _scenario_debate,
}


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_generate_test_cases_output_is_pinned(name, env):
    got = _norm(SCENARIOS[name](env))
    if os.environ.get("QAVA_REGEN_GOLDEN"):
        data = json.load(open(GOLDEN)) if os.path.exists(GOLDEN) else {}
        data[name] = got
        with open(GOLDEN, "w") as f:
            json.dump(data, f, indent=1, sort_keys=True)
        return
    want = json.load(open(GOLDEN))[name]
    assert got == json.loads(json.dumps(want, sort_keys=True))
