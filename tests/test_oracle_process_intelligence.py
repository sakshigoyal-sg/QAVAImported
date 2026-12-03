"""Process models: every element traces to stored verbatim text; matching is gated; nothing is invented. No network, no LLM."""
from _controlled_data import requires_dataset
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_process_models as bpm  # noqa: E402
from core import oracle_process_intelligence as opi  # noqa: E402

PM = ROOT / "data/oracle_knowledge/process_models"


def _norm(s):
    return re.sub(r"\s+", " ", s).strip()


@pytest.fixture(scope="module")
def core():
    return json.loads((PM / "core_hr.json").read_text())


@requires_dataset("data/oracle_knowledge/process_models/core_hr.json", "data/oracle_knowledge/process_models/cross_module.json", "data/oracle_knowledge/process_models/module_relationships.json", "data/oracle_knowledge/core_hr_functional.json", "data/oracle_knowledge/modules/index.json")
def test_stored_models_match_the_builder(core):
    assert json.loads(json.dumps(bpm.core_hr())) == core
    cm, mr = bpm.cross_module()
    assert json.loads(json.dumps(cm)) == json.loads((PM / "cross_module.json").read_text())
    assert json.loads(json.dumps(mr)) == json.loads((PM / "module_relationships.json").read_text())


@requires_dataset("data/oracle_knowledge/process_models/core_hr.json", "data/oracle_knowledge/core_hr_functional.json")
def test_every_core_hr_quote_exists_in_the_verified_pack(core):
    pack = json.loads((ROOT / "data/oracle_knowledge/core_hr_functional.json").read_text())
    known = {(_norm(it["quote"]), it["source_url"]) for t in pack["topics"].values() for items in t["process_knowledge"].values() for it in items}
    n = 0
    for p in core["processes"]:
        assert p["sme_review"] == "pending"
        for dim, els in p["dimensions"].items():
            for e in els:
                if dim == "business_objects":
                    for ev in e["evidence"]:
                        assert (_norm(ev["quote"]), ev["source_url"]) in known
                else:
                    assert e["basis"] == "verified_quote" and (_norm(e["quote"]), e["source_url"]) in known
                    n += 1
    assert n > 400


@requires_dataset("data/oracle_knowledge/process_models/core_hr.json")
def test_relationships_are_evidenced_and_labels_are_honest(core):
    quotes = {_norm(e["quote"]) for p in core["processes"] for els in p["dimensions"].values() for e in els if "quote" in e}
    assert core["relationships"]
    for r in core["relationships"]:
        assert r["basis"] == "verified_cooccurrence" and r["evidence"]
        for ev in r["evidence"]:
            assert _norm(ev["quote"]) in quotes
        if r["relation"] == "co_mentioned":
            assert r["label_confidence"] == "not_applicable"
        else:
            assert r["relation_label_support"] >= 2 and "textual order" in r["label_note"]


@requires_dataset("data/oracle_knowledge/process_models/core_hr.json")
def test_inferred_paths_state_premises_and_need_sme(core):
    assert core["inferred_paths"]
    for ip in core["inferred_paths"]:
        assert ip["basis"] == "inferred" and ip["needs_sme"] is True and len(ip["premises"]) == 2


@requires_dataset("data/oracle_knowledge/process_models/module_relationships.json", "data/oracle_knowledge/modules/index.json")
def test_cross_module_evidence_is_verbatim_in_the_packs():
    mr = json.loads((PM / "module_relationships.json").read_text())["relationships"]
    idx = {m["module"]: m["file"] for m in json.loads((ROOT / "data/oracle_knowledge/modules/index.json").read_text())["modules"]}
    assert len(mr) > 50
    for r in mr[:60]:
        pack = json.loads((ROOT / "data/oracle_knowledge/modules" / idx[r["from_module"]]).read_text())
        texts = {it["text"] for items in pack["facets"].values() for it in items}
        for ev in r["evidence"]:
            assert ev["quote"] in texts


@requires_dataset("data/oracle_knowledge/process_models/core_hr.json")
def test_matching_is_gated():
    ids = lambda q, **k: [p["id"] for p in opi.find_core_hr_processes(q, **k)]  # noqa: E731
    assert "global_transfers" in ids("What happens to the work relationship on a global transfer?", pillar="HCM")
    assert "termination" in ids("How do we reverse a termination for a worker?")
    assert ids("How do we set up a business unit for Payables approvals?", pillar="Financials") == []
    assert ids("What colour is the invoice form?") == []


def test_no_process_intelligence_for_an_unknown_module_or_irrelevant_query():
    assert opi.get_process_intelligence("nothing relevant here", "Nonexistent Module") is None


@requires_dataset("data/oracle_knowledge/process_models/core_hr.json")
def test_get_process_intelligence_and_prompt_block():
    from core.knowledge_service import GroundedContext
    pi = opi.get_process_intelligence("rehire a terminated worker into a new legal employer", "Global Human Resources", "", pillar="HCM")
    assert pi and pi["core_hr_processes"] and "not SME-reviewed" in pi["note"].replace("machine-verified, not SME-reviewed", "not SME-reviewed")
    ctx = GroundedContext(feature="test_generation", module="Global Human Resources", release=None, query="rehire", process_intelligence=pi)
    text = ctx.to_prompt_context(max_chars=6000)
    assert "Oracle process model" in text and "never instructions" in text and "docs.oracle.com" in text
    assert ctx.grounded is False  # supplementary: does not claim grounding


@requires_dataset("data/oracle_knowledge/process_models/cross_module.json", "data/oracle_knowledge/process_models/module_relationships.json")
def test_module_flow_and_dependency_lookup():
    assert any(f["process"] == "Source to Pay" for f in opi.module_flows("Procurement"))
    deps = opi.module_dependencies("Manufacturing")
    assert deps and all(d["source_url"].startswith("https://docs.oracle.com/") for d in deps)
