"""Skills, reviewer agents and path rules: well-formed and not pointing at files that no longer exist (dev/check_skills.py)."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("check_skills", Path(__file__).resolve().parent.parent / "dev" / "check_skills.py")
check_skills = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_skills)


def test_skills_agents_and_rules_are_consistent():
    errors, _ = check_skills.check()
    # the optional Codex mirror is a local generated copy, not part of the tracked tree
    errors = [e for e in errors if not e.startswith("codex mirror")]
    assert not errors, "\n".join(errors)


def test_checker_flags_a_missing_path(tmp_path, monkeypatch):
    assert check_skills.path_exists("core/oracle_module_intelligence.py")
    assert not check_skills.path_exists("core/does_not_exist_anywhere.py")
