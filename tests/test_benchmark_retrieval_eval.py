"""Retrieval-only evaluation helpers: metrics are computed correctly and never present themselves as answer accuracy."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("retrieval_eval", Path(__file__).resolve().parent.parent / "evaluation/oracle_benchmark/retrieval_eval.py")
re_ = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(re_)


def _item(i, url, **kw):
    return {"id": i, "domain": "d", "type": "t", "question": f"q{i}", "expected_facts": [{"source_url": url}], **kw}


def test_rank_and_summary_metrics():
    assert re_.first_rank(["a", "b", "c"], {"c"}) == 3 and re_.first_rank(["a"], {"z"}) == 0
    s = re_.summarise([{"rank": 1}, {"rank": 3}, {"rank": 0}, {"rank": 12}])
    assert s["hit@1"] == 0.25 and s["hit@3"] == 0.5 and s["hit@10"] == 0.5 and s["items"] == 4
    assert s["mrr"] == round((1 + 1 / 3 + 1 / 12) / 4, 4)


def test_evaluate_skips_declines_and_reports_context_with_pack_and_unresolved_chunks():
    chunks = {"q1": [{"metadata": {"url": "u1"}}], "q2": [{"metadata": {"source": "docs:kb_abcd1234_X_26B"}}, {"metadata": {}}], "q3": []}
    items = [_item(1, "u1"), _item(2, "u2"), _item(3, "u3", expects_decline=True)]
    res = re_.evaluate(items, lambda q, k: chunks[q], url_map={"abcd1234": "u9"},
                       pack_fn=lambda q: [{"metadata": {"url": "u2"}}] if q == "q2" else [], context_n=5)
    assert res["skipped_no_source_or_decline"] == [3]
    assert res["overall"]["hit@1"] == 0.5                       # q1 found, q2 not by vector
    assert res["context"]["context_hit_vector_only"] == 0.5 and res["context"]["context_hit_runtime_with_pack"] == 1.0
    assert res["chunks_without_resolvable_url"] == 1 and res["misses"] == [2]


def test_main_refuses_the_live_store(monkeypatch, capsys):
    monkeypatch.delenv("CHROMA_PERSIST_DIR", raising=False)
    monkeypatch.setattr("sys.argv", ["x"])
    assert re_.main() == 2 and "COPY" in capsys.readouterr().err
