"""Testing-requirements derivation and access: synthetic inputs; the controlled output is checked only when present."""
import importlib
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
build = importlib.import_module("build_testing_requirements")
from core import oracle_testing_requirements as otr  # noqa: E402


def _tree(tmp_path):
    kd = tmp_path / "data/oracle_knowledge"
    (kd / "modules").mkdir(parents=True)
    pk = {"business_rules": [{"statement": "A pending worker cannot be created for an existing worker with a job offer", "source_url": "https://docs.oracle.com/x/1"},
                              {"statement": "too short here", "source_url": "https://docs.oracle.com/x/2"}],
          "negative_scenarios": [{"statement": "A pending worker cannot be created for an existing worker with a job offer", "source_url": "https://docs.oracle.com/x/1"}],
          "exceptions": [{"statement": "Defaults may not be shown depending on how the flow is configured", "source_url": ""}]}
    (kd / "core_hr_functional.json").write_text(json.dumps({"topics": {"hire": {"process_knowledge": pk}}}))
    (kd / "modules/index.json").write_text(json.dumps({"modules": [{"module": "Payables", "file": "p.json"}]}))
    (kd / "modules/p.json").write_text(json.dumps({"facets": {"exceptions": [{"text": "An invoice on hold cannot be paid until the hold is released.", "source_url": "https://docs.oracle.com/x/3"}]}}))
    return tmp_path


def test_templates_premise_and_filters(tmp_path):
    r = build.build(_tree(tmp_path))["modules"]
    core = r["Core HR (functional pack)"]
    assert {c["type"] for c in core} == {"rule"}  # short premise and url-less premise are skipped; the same text under a second type is a near-duplicate and dropped
    assert all(c["source_url"] and c["requirement"].endswith(c["premise"]) for c in core)
    assert r["Payables"][0]["type"] == "exception" and r["Payables"][0]["premise_kind"] == "verbatim_quote"
    assert set(build.TEMPLATES) >= set(build.CORE_HR_KIND.values()) | set(build.FACET_KIND.values())


def test_accessor_limits_and_labels(monkeypatch):
    items = [{"type": "rule", "requirement": f"r{i}", "source_url": "u"} for i in range(5)] + [{"type": "exception", "requirement": "e", "source_url": "u"}]
    monkeypatch.setitem(otr._cache, "d", {"Payables": items, "Core HR (functional pack)": items[:1]})
    got = otr.get_testing_requirements("payables")
    assert got["label"] == otr.LABEL and got["sme_review"] == "pending" and got["available_total"] == 6
    assert [r["type"] for r in got["requirements"]] == ["rule", "rule", "exception"]  # per_type=2
    assert otr.get_testing_requirements("Global Human Resources")["available_total"] == 1
    assert otr.get_testing_requirements("Unknown") is None


def test_missing_dataset_returns_none(monkeypatch):
    monkeypatch.setitem(otr._cache, "d", {})
    assert otr.get_testing_requirements("Payables") is None


def test_quality_filter_drops_boilerplate_fragments_and_foreign_hosts():
    ev = importlib.import_module("evaluate_testing_requirements")
    ok = "An invoice on hold cannot be paid until the hold is released."
    mk = lambda p, u="https://docs.oracle.com/a": {"type": "rule", "requirement": "x", "premise": p, "source_url": u}  # noqa: E731
    mods = {"M": [mk(ok), mk("This topic: Lists where to find information about prerequisite tasks and more."), mk("Reconciliation statements remain editable throughout settlement " + "word " * 40),
                  mk("Payment terms require assignment ahead of validation checks.", "https://example.com/z")]}
    ev.assess(mods)
    assert [ev.usable(r["_flags"]) for r in mods["M"]] == [True, False, False, False]


def test_testing_requirements_section_survives_the_prompt_cap():
    from core.knowledge_service import GroundedContext
    reqs = {"label": "x", "requirements": [{"type": "rule", "requirement": f"Confirm the rule holds: statement number {i}", "source_url": "u"} for i in range(5)]}
    ctx = GroundedContext(feature="", module="M", release="", query="", canonical_module="M", canonical_pillar="",
                          chunks=[{"text": "x" * 400, "metadata": {"url": "u"}}] * 5, testing_requirements=reqs)
    out = ctx.to_prompt_context(max_chars=2000)
    assert len(out) <= 2000 and "Test coverage to consider" in out and "statement number 2" in out and "statement number 3" not in out
