"""Deterministic functional-evaluation checks on a synthetic corpus (no Oracle text, no controlled data needed)."""
import hashlib

from evaluation.oracle_functional import checks

U1 = "https://docs.oracle.com/en/cloud/saas/financials/26b/a/one.html"
U2 = "https://docs.oracle.com/en/cloud/saas/financials/26b/a/two.html"
U3 = "https://docs.oracle.com/en/cloud/saas/financials/25d/a/old.html"
Q1 = "Invoices on hold cannot be paid until a payment approver releases the hold."
Q2 = "A ledger calendar must be opened before accounting periods can be posted."


def corpus():
    return checks.Corpus({U1: {"title": "Payment holds", "edition": "26B", "text": checks.norm(Q1 + " Other text about suppliers."), "module": ""},
                          U2: {"title": "Ledger calendars", "edition": "26B", "text": checks.norm(Q2), "module": ""},
                          U3: {"title": "Payment holds", "edition": "25D", "text": checks.norm(Q1), "module": ""}})


def task(i, url, quote, terms, q="In Fusion Payables, what does the chapter \"Payment holds\" say about which rules govern?", rel="26B"):
    return {"id": i, "pillar": "financials", "question": q, "release": rel, "forbidden_claims": ["calendarx"],
            "expected_facts": [{"fact": quote, "match_any": terms, "source_url": url, "quote": quote}]}


def test_integrity_flags_leaks_missing_sources_and_wrong_release():
    c = corpus()
    ok = task("a", U1, Q1, ["approver"])
    assert checks.dataset_integrity([ok], [task("b", U2, Q2, ["calendar"])], c) == {}
    bad = checks.dataset_integrity([ok], [task("b", U1, Q1, ["approver"])], c)
    assert "source_shared_between_splits" in bad and "quote_shared_with_dev" in bad
    assert "quote_not_in_cited_source" in checks.dataset_integrity([task("c", U2, Q1, ["x"])], [], c)
    assert "source_not_in_local_corpus" in checks.dataset_integrity([task("d", "https://docs.oracle.com/none", Q1, ["x"])], [], c)
    assert "release_mismatch" in checks.dataset_integrity([task("e", U3, Q1, ["approver"], rel="26B")], [], c)
    assert "answer_in_question" in checks.dataset_integrity([task("f", U1, Q1, ["approver"], q=Q1)], [], c)


def test_retrieval_metrics_separate_rank_from_answers():
    c = corpus()
    t = [task("a", U2, Q2, ["calendar"], q="ledger calendars periods"), task("b", U1, Q1, ["approver"], q="completely unrelated words")]
    m = checks.retrieval_metrics(t, c)["ALL"]
    assert m["hit@1"] == 0.5 and m["mrr"] == 0.5 and m["tasks"] == 2


def test_score_answer_completeness_citations_release_and_unsupported_claims():
    c = corpus()
    t = task("a", U1, Q1, ["approver"])
    good = checks.score_answer(t, "A payment approver must release the hold.", [U1], c)
    assert good["completeness"] == 1.0 and good["citation_correct"] == 1.0 and good["clean"]
    bad = checks.score_answer(t, "see calendarx and nothing else", [U3, "https://docs.oracle.com/made-up"], c)
    assert bad["completeness"] == 0.0 and bad["citation_correct"] == 0.0 and not bad["clean"]
    assert bad["unsupported_terms"] == ["calendarx"] and bad["uncited_unknown_sources"] == ["https://docs.oracle.com/made-up"] and bad["release_mismatch"] == [U3]
    assert checks.score_answer(t, "", [], c)["citation_correct"] is None  # no citation is reported as absent, not as correct


def test_split_assignment_is_stable_and_by_source():
    import importlib
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    b = importlib.import_module("build_functional_eval")
    assert b.bucket(U1) == int(hashlib.sha256(U1.encode()).hexdigest(), 16) % 100 and b.bucket(U1) == b.bucket(U1)
