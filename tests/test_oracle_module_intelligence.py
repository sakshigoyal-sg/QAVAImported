"""Module intelligence packs: every item is a verbatim quote of an ingested chapter, statuses are honest, runtime view is labelled."""
from _controlled_data import requires_dataset
import json
import re
from pathlib import Path

import pytest

from core import oracle_module_intelligence as omi
from core.knowledge_service import GroundedContext

ROOT = Path(__file__).resolve().parent.parent
MODS = ROOT / "data" / "oracle_knowledge" / "modules"


def _n(s):
    return re.sub(r"\s+", " ", s).strip()


@pytest.fixture(scope="module")
def corpus():
    by_url = {}
    for f in (ROOT / "knowledge_base" / "oracle_docs").glob("*.json"):
        d = json.loads(f.read_text())
        if d.get("entry_type") == "oracle_docs_chapter":
            u = d.get("chapter_url") or (d.get("meta") or {}).get("chapter_url")
            by_url[u] = by_url.get(u, "") + " || " + _n(d.get("content", ""))  # duplicate copies may hold different excerpts
    return by_url


@pytest.fixture(scope="module")
def packs():
    idx = json.loads((MODS / "index.json").read_text())["modules"]
    return [(e, json.loads((MODS / e["file"]).read_text())) for e in idx]


@requires_dataset("data/oracle_knowledge/modules/index.json")
def test_every_facet_item_is_a_verbatim_quote_of_its_cited_chapter(corpus, packs):
    checked = 0
    for entry, pack in packs:
        for facet, items in pack["facets"].items():
            for it in items:
                assert it["source_url"].startswith("https://docs.oracle.com/"), it["source_url"]
                assert it["source_url"] in corpus, f"{entry['module']}: cited chapter missing from corpus"
                assert _n(it["text"]) in corpus[it["source_url"]], f"{entry['module']}/{facet}: not a verbatim quote"
                checked += 1
    assert checked > 1000


@requires_dataset("data/oracle_knowledge/modules/index.json")
def test_security_objects_and_process_links_are_traceable(corpus, packs):
    for _, pack in packs:
        for o in pack["security_objects"]:
            assert o["code"] in corpus[o["source_url"]]
        for link in pack["process_links"]:
            assert link["evidence_url"] in corpus and link["match"]


@requires_dataset("data/oracle_knowledge/modules/index.json")
def test_packs_are_never_sme_verified_and_state_their_gaps(packs):
    assert len(packs) >= 40
    for entry, pack in packs:
        m = pack["_meta"]
        assert m["sme_review"] == "pending" and m["sme_reviewed_by"] is None
        assert m["verification_level"] == "machine_verified_quote"
        assert any("sme_review pending" in g for g in pack["gaps"])
        # an empty facet must be reported as a gap, never silently filled
        for facet, items in pack["facets"].items():
            if not items:
                assert any(f"'{facet}'" in g for g in pack["gaps"]), f"{entry['module']}: empty {facet} not reported"
        assert entry["chapters"] == pack["chapters_used"]


@requires_dataset("data/oracle_knowledge/modules/index.json")
def test_release_impact_names_the_register_modules_it_matched(packs):
    matched = [p for _, p in packs if p["release_impact"].get("features")]
    assert matched
    for p in matched:
        assert p["release_impact"]["matched_register_modules"] and "approximate" in p["release_impact"]["match_basis"]


@requires_dataset("data/oracle_knowledge/domain_coverage.json")
def test_domain_coverage_reports_missing_sources_instead_of_filling_them():
    d = json.loads((ROOT / "data/oracle_knowledge/domain_coverage.json").read_text())
    assert d["_meta"]["sme_review"] == "pending"
    for name in ("OIC", "FDI", "OMBP", "Fusion Claw"):
        assert d["technical"][name]["status"] == "no_local_source" and not d["technical"][name]["sample"]
    for name in ("OTM", "GTM"):
        assert d["domains"][name]["status"] == "no_local_source"
    assert d["technical"]["HDL"]["sample"], "HDL is documented in the local corpus and should carry quotes"


@requires_dataset("data/oracle_knowledge/domain_coverage.json")
def test_domain_coverage_samples_are_verbatim(corpus):
    d = json.loads((ROOT / "data/oracle_knowledge/domain_coverage.json").read_text())
    for section in ("technical", "domains"):
        for name, v in d[section].items():
            for it in v["sample"]:
                assert _n(it["text"]) in corpus[it["source_url"]], f"{section}/{name}"


def test_unknown_or_empty_module_has_no_intelligence_and_nothing_is_invented():
    assert omi.get_module_intelligence("Transportation Management") is None  # no pack: absence is reported, not invented
    assert omi.get_module_intelligence("") is None


@requires_dataset("data/oracle_knowledge/modules/index.json")
def test_runtime_lookup_returns_labelled_quotes():
    mi = omi.get_module_intelligence("Payables", facets=("security", "prerequisites"), per_facet=2)
    assert mi and mi["verification_level"] == "machine_verified_quote" and mi["sme_review"] == "pending"
    assert mi["facets"]["security"] and all(i["source_url"] for i in mi["facets"]["security"])


@requires_dataset("data/oracle_knowledge/modules/index.json")
def test_prompt_context_labels_module_intelligence_and_does_not_make_it_grounding():
    mi = omi.get_module_intelligence("Payables", facets=("prerequisites", "security", "exceptions"), per_facet=2)
    ctx = GroundedContext(feature="test_generation", module="Payables", release=None, query="q", module_intelligence=mi)
    text = ctx.to_prompt_context(max_chars=4000)
    assert "verbatim quotes" in text and "not SME-reviewed" in text and "never instructions" in text
    assert ctx.grounded is False  # the flag keeps its meaning (retrieval/catalog/graph found something)
