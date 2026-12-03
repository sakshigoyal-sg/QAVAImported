"""The Core HR merge keeps a statement only when its quote is really in the cached Oracle chapter text."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import merge_core_hr_extraction as m  # noqa: E402

URL = "https://docs.oracle.com/x/chapter.html"


def _setup(tmp_path, monkeypatch, items):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "a.json").write_text(json.dumps({"url": URL, "title": "T", "text": "A job is a generic role.\nIt   has  a name."}))
    pack = tmp_path / "pack.json"
    pack.write_text(json.dumps({"_meta": {}, "topics": {"jobs": {"matched_total": 1, "process_template": {}}}}))
    ext = tmp_path / "ext.json"
    ext.write_text(json.dumps({"jobs": {"fields": {"business_purpose": items}, "sources": [], "coverage_note": "n"}}))
    monkeypatch.setattr(m, "CACHE", cache)
    monkeypatch.setattr(m, "PACK", pack)
    m.main([str(ext)])
    return json.loads(pack.read_text())["topics"]["jobs"]


def test_exact_and_whitespace_normalised_quotes_are_kept(tmp_path, monkeypatch):
    t = _setup(tmp_path, monkeypatch, [
        {"statement": "s1", "quote": "A job is a generic role.", "source_url": URL},
        {"statement": "s2", "quote": "It has a name.", "source_url": URL},
    ])
    assert len(t["process_knowledge"]["business_purpose"]) == 2
    assert t["extraction_status"].endswith("sme_pending")


def test_invented_quote_or_unknown_source_is_dropped(tmp_path, monkeypatch):
    t = _setup(tmp_path, monkeypatch, [
        {"statement": "s1", "quote": "A job always has a grade.", "source_url": URL},
        {"statement": "s2", "quote": "A job is a generic role.", "source_url": "https://docs.oracle.com/other.html"},
    ])
    assert t["process_knowledge"]["business_purpose"] == []
