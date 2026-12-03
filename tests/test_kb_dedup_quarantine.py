"""Quarantine apply/rollback on a synthetic tree: files move (never deleted), hashes verified, Chroma-referenced rows skipped, exact rollback."""
import hashlib
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("q", Path(__file__).resolve().parent.parent / "scripts" / "apply_kb_dedup_quarantine.py")
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)


def _tree(tmp):
    d = tmp / "knowledge_base" / "oracle_docs"
    d.mkdir(parents=True)
    rows = []
    for i, chroma in enumerate([0, 0, 2]):
        (d / f"kb_k{i}_M_26B.json").write_text(f'{{"a": {i}}}')
        (d / f"kb_d{i}_M_26B.json").write_text(f'{{"a": {i}}}')
        rows.append({"quarantine": f"knowledge_base/oracle_docs/kb_d{i}_M_26B.json", "keep": f"knowledge_base/oracle_docs/kb_k{i}_M_26B.json",
                     "chapter_url": f"u{i}", "class": "exact_duplicate", "chroma_chunks_from_quarantined": chroma})
    (tmp / "plan.json").write_text(json.dumps({"rows": rows}))
    (tmp / "ev.json").write_text(json.dumps({"rollback_exact": {"kb_files_identical": True, "chroma_ids_documents_metadata_embeddings_identical": True},
                                             "live_stores_unchanged": True, "chunk_reference_resolution": {"unresolved_after_reconcile": 0}}))
    return d


def _snap(d):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.glob("*.json")}


def test_apply_skips_chroma_referenced_and_rolls_back_exactly(tmp_path):
    d = _tree(tmp_path)
    before = _snap(d)
    res = q.apply(tmp_path, tmp_path / "plan.json", tmp_path / "ev.json", tmp_path / "applied.json", tmp_path / "quar")
    assert res == {"moved": 2, "skipped": 1}
    assert (d / "kb_d2_M_26B.json").exists() and not (d / "kb_d0_M_26B.json").exists()
    assert len(list((tmp_path / "quar").glob("*.json"))) == 2 and all((d / f"kb_k{i}_M_26B.json").exists() for i in range(3))
    assert q.rollback(tmp_path, tmp_path / "applied.json") == {"restored": 2}
    assert _snap(d) == before


def test_refuses_without_validation_evidence(tmp_path):
    _tree(tmp_path)
    ev = json.loads((tmp_path / "ev.json").read_text())
    ev["rollback_exact"]["kb_files_identical"] = False
    (tmp_path / "ev.json").write_text(json.dumps(ev))
    try:
        q.apply(tmp_path, tmp_path / "plan.json", tmp_path / "ev.json", tmp_path / "a.json", tmp_path / "quar")
        raise AssertionError("should refuse")
    except SystemExit:
        pass
