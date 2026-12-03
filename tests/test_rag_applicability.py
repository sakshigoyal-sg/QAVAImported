"""Release applicability and product-family relevance re-ranking (core/copilot/rag/applicability.py). Pure functions, no store or model."""
from _controlled_data import requires_dataset
from core.copilot.rag import applicability as A


def chunk(distance, module="", release="", url="", title=""):
    md = {"module": module, "title": title}
    if release:
        md["release"] = release
    if url:
        md["url"] = url
    return {"distance": distance, "metadata": md}


def test_detect_release_reads_named_release_only():
    assert A.detect_release("What changed in 26b for Payables?") == "26B"
    assert A.detect_release("How do I set up a department?") is None
    assert A.detect_release("order 12345 and 262B") is None  # not a release token


def test_short_module_codes_resolve_to_their_pillar_not_unrelated_modules():
    # resolve_module('AR') substring-matches 'IoT and Smart Manufacturing'; the explicit code table must win
    assert A.pillar_of_module("AR") == "Financials"
    assert A.pillar_of_module("AP") == "Financials"
    assert A.pillar_of_module("GL") == "Financials"
    assert A.pillar_of_module("PO") == "Procurement"
    assert A.pillar_of_module("GENERAL") == ""
    assert A.pillar_of_module("HCM Integration") == "HCM"


def test_release_mismatch_is_demoted_never_dropped():
    chunks = [chunk(0.30, "Payables", "26D"), chunk(0.34, "Payables", "26B")]
    out = A.rerank(chunks, "How does 26B Payables work?", module="AP")
    assert [c["metadata"]["release"] for c in out] == ["26B", "26D"]
    assert len(out) == 2
    assert "release_mismatch:26D!=26B" in out[1]["_applicability"]["adjustments"]


def test_no_target_release_means_no_release_penalty():
    chunks = [chunk(0.30, "Payables", "26D"), chunk(0.34, "Payables", "26B")]
    out = A.rerank(chunks, "How does Payables work?", module="AP")
    assert [c["metadata"]["release"] for c in out] == ["26D", "26B"]  # distinct titles: nothing superseded, order unchanged


def test_unknown_release_is_neutral():
    out = A.rerank([chunk(0.30, "Payables", "26D"), chunk(0.31, "Payables", "")], "26B question", module="AP")
    assert out[0]["metadata"].get("release", "") == ""  # 26D demoted below the unknown-release chunk, which is not penalised


def _rerank_manufacturing_with_edges(monkeypatch, edges):
    monkeypatch.setattr(A, "_edges", lambda: edges)
    hr = chunk(0.30, "Recruiting")                 # HCM chunk for an SCM question: unrelated
    proc = chunk(0.31, "Procurement")              # Procurement chunk for a Manufacturing question
    own = chunk(0.40, "Manufacturing")
    out = A.rerank([hr, proc, own], "How do I configure back-to-back with Procurement?", module="MFG")
    return out, {c["metadata"]["module"]: c["_applicability"]["adjustments"] for c in out}


def test_published_dependency_is_kept_and_unrelated_family_demoted_synthetic_edges(monkeypatch):
    out, tags = _rerank_manufacturing_with_edges(monkeypatch, (("SCM", "Procurement", "requires_setup_in", "Manufacturing", "Procurement"),))
    assert any(t.startswith("off_family") for t in tags["Recruiting"])
    assert any(t.startswith("legitimate_dependency") for t in tags["Procurement"])
    assert not any(t.startswith("off_family") for t in tags["Procurement"])
    assert out[0]["metadata"]["module"] == "Procurement"


def test_without_published_edges_every_cross_family_chunk_is_demoted_not_invented_as_a_dependency(monkeypatch):
    # edges file absent: no dependency is asserted, so the cross-family Procurement chunk is demoted like any other (honest, not dropped)
    out, tags = _rerank_manufacturing_with_edges(monkeypatch, ())
    assert len(out) == 3
    assert any(t.startswith("off_family") for t in tags["Procurement"]) and not any(t.startswith("legitimate_dependency") for t in tags["Procurement"])


@requires_dataset("data/oracle_knowledge/process_models/module_relationships.json")
def test_off_family_demoted_but_published_dependency_kept():
    manufacturing_q = "How do I configure back-to-back with Procurement?"
    hr = chunk(0.30, "Recruiting")                 # HCM chunk for an SCM question: unrelated
    proc = chunk(0.31, "Procurement")              # Procurement chunk for a Manufacturing question: published edge (requires_setup_in)
    own = chunk(0.40, "Manufacturing")
    out = A.rerank([hr, proc, own], manufacturing_q, module="MFG")
    tags = {c["metadata"]["module"]: c["_applicability"]["adjustments"] for c in out}
    assert any(t.startswith("off_family") for t in tags["Recruiting"])
    assert any(t.startswith("legitimate_dependency") for t in tags["Procurement"])
    assert not any(t.startswith("off_family") for t in tags["Procurement"])
    assert out[0]["metadata"]["module"] == "Procurement"


def test_readiness_and_common_chunks_are_neutral():
    c = chunk(0.30, "Finance", "26B", url="https://docs.oracle.com/en/cloud/saas/readiness/26b/x.html")
    out = A.rerank([c], "26B HCM question", module="HCM")
    assert out[0]["_applicability"]["adjustments"] == []


def test_older_copy_mildly_demoted_when_newer_copy_of_same_chapter_exists_and_no_target():
    old = chunk(0.30, "Payables", "25D", title="Overview of Payables")
    new = chunk(0.31, "Payables", "26B", title="Overview of Payables")
    out = A.rerank([old, new], "Payables overview", module="AP")
    assert out[0]["metadata"]["release"] == "26B"
    assert out[1]["_applicability"]["adjustments"] == ["superseded_by_newer:26B"]


def test_trimming_and_empty_input():
    assert A.rerank([], "q") == []
    assert len(A.rerank([chunk(0.3, "AP"), chunk(0.4, "AP"), chunk(0.5, "AP")], "q", module="AP", n=2)) == 2


def test_resolve_module_does_not_substring_match_short_codes():
    from core.knowledge_service import resolve_module
    for code in ("AR", "AP", "GL", "PO", "FA", "CM"):
        canonical, _ = resolve_module(code)
        assert canonical not in ("IoT and Smart Manufacturing", "Fiscal Document Capture", "Global Trade Management",
                                 "Local Compliance and Reporting", "HCM Data Loader"), (code, canonical)
    assert resolve_module("Payables")[0]  # real names still resolve


def test_context_marks_release_mismatched_source():
    from core.copilot.rag.role_prompts import format_chunks_as_context
    c = chunk(0.3, "Payables", "26D", title="T")
    c["text"] = "body"
    out = A.rerank([c], "How does 26B Payables work?", module="AP")
    assert 'release_note="26D is not the requested release 26B"' in format_chunks_as_context(out)
