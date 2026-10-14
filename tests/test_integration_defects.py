"""Tests for core/integration_defects.py — defect records filed from the
Integration Status Dashboard's failing rows. Uses a temp file so it never
touches the real data/integration_defects.json."""
import core.integration_defects as defects_mod


def test_create_defect_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(defects_mod, "_DEFECTS_PATH", tmp_path / "defects.json")

    first = defects_mod.create_defect("abc123", "Some Integration", "Timeout")
    second = defects_mod.create_defect("abc123", "Some Integration", "Timeout")

    assert first == second
    assert first["defect_id"].startswith("DEF-")
    assert first["integration_id"] == "abc123"


def test_get_defect_returns_none_when_not_created(tmp_path, monkeypatch):
    monkeypatch.setattr(defects_mod, "_DEFECTS_PATH", tmp_path / "defects.json")
    assert defects_mod.get_defect("never-created") is None


def test_get_defect_returns_the_created_record(tmp_path, monkeypatch):
    monkeypatch.setattr(defects_mod, "_DEFECTS_PATH", tmp_path / "defects.json")
    created = defects_mod.create_defect("xyz789", "Another Integration", "Cert expired")
    assert defects_mod.get_defect("xyz789") == created
