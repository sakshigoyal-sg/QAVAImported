"""Oracle docs ingester identity: re-running must not add copies (4,561 duplicates came from uuid4 per run)."""
import json

from core.copilot.ingestion import oracle_product_docs_ingester as ing

CH = {"title": "T", "headers": ["h"], "text": "body " * 30, "url": "https://docs.oracle.com/en/cloud/saas/x/26d/g/a.html#frag"}


def _files(root):
    return sorted((root / "oracle_docs").glob("kb_*.json"))


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(ing, "_KB_ROOT", tmp_path)
    ing._INDEX_CACHE.clear()


def test_canonical_url_and_release_from_url():
    assert ing.canonical_url("HTTPS://Docs.Oracle.com/a/b/?q=1#x") == "https://docs.oracle.com/a/b"
    assert ing.release_from_url("https://docs.oracle.com/en/cloud/saas/x/26d/g/a.html") == "26D"
    assert ing.release_from_url("https://example.com/no-release") == "26B"


def test_rerun_creates_one_entry_even_after_cache_reset(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    assert ing._save_chapter_kb_entry("g", "G", "P", "M", CH) == "created"
    assert ing._save_chapter_kb_entry("g", "G", "P", "M", CH) == "unchanged"
    ing._INDEX_CACHE.clear()            # new process: index is rebuilt from disk
    assert ing._save_chapter_kb_entry("g", "G", "P", "M", CH) == "unchanged"
    fs = _files(tmp_path)
    assert len(fs) == 1
    d = json.loads(fs[0].read_text())
    assert d["oracle_version"] == "26D" and d["sme_review"] == "pending" and d["meta"]["content_hash"]


def test_changed_content_updates_in_place_and_keeps_id(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    ing._save_chapter_kb_entry("g", "G", "P", "M", CH)
    first = json.loads(_files(tmp_path)[0].read_text())
    assert ing._save_chapter_kb_entry("g", "G", "P", "M", {**CH, "text": "changed " * 30}) == "updated"
    assert len(_files(tmp_path)) == 1
    d = json.loads(_files(tmp_path)[0].read_text())
    assert d["kb_id"] == first["kb_id"] and d["meta"]["supersedes_hash"] == first["meta"]["content_hash"]


def test_legacy_copies_are_not_added_to(tmp_path, monkeypatch):
    """An existing legacy entry (random id, no content_hash) with the same text counts as present."""
    _setup(tmp_path, monkeypatch)
    ing._save_chapter_kb_entry("g", "G", "P", "M", CH)
    f = _files(tmp_path)[0]
    d = json.loads(f.read_text())
    d["kb_id"] = "11111111-aaaa-bbbb-cccc-000000000000"
    d["meta"].pop("content_hash")
    f.unlink()
    (tmp_path / "oracle_docs" / "kb_11111111_M_26D.json").write_text(json.dumps(d))
    ing._INDEX_CACHE.clear()
    assert ing._save_chapter_kb_entry("g", "G", "P", "M", CH) == "unchanged"
    assert len(_files(tmp_path)) == 1
