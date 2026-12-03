"""dev/check_skills.py --sync must leave the canonical .agents/skills symlink alone and refuse any other symlink target."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("check_skills", ROOT / "dev" / "check_skills.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sync_is_noop_for_canonical_symlink(tmp_path, monkeypatch):
    mod = _load()
    skills = tmp_path / ".claude" / "skills"
    skills.mkdir(parents=True)
    link = tmp_path / ".agents" / "skills"
    link.parent.mkdir()
    link.symlink_to("../.claude/skills")
    monkeypatch.setattr(mod, "SKILLS", skills)
    monkeypatch.setattr(mod, "MIRROR", link)
    assert mod.sync() is True


def test_sync_refuses_unexpected_symlink_target(tmp_path, monkeypatch):
    mod = _load()
    skills = tmp_path / ".claude" / "skills"
    skills.mkdir(parents=True)
    other = tmp_path / "elsewhere"
    other.mkdir()
    link = tmp_path / ".agents" / "skills"
    link.parent.mkdir()
    link.symlink_to("../elsewhere")
    monkeypatch.setattr(mod, "SKILLS", skills)
    monkeypatch.setattr(mod, "MIRROR", link)
    with pytest.raises(SystemExit):
        mod.sync()
