"""OPS-032: scripts/fix_store_permissions.py — dry-run by default, fixes with
--apply. Runs entirely against a throwaway directory tree in tmp_path, never
the real repo's data/ or chroma_db/."""
import importlib
import os
import stat
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
fixperm = importlib.import_module("fix_store_permissions")


def _make_tree(root: Path):
    (root / "data").mkdir(parents=True)
    (root / "chroma_db").mkdir()
    (root / "logs").mkdir()
    (root / "data" / "portal.db").write_bytes(b"sqlite")
    (root / "chroma_db" / "chroma.sqlite3").write_bytes(b"sqlite")
    (root / "logs" / "app.log").write_text("hello\n")
    os.chmod(root / "data" / "portal.db", 0o600)          # already correct
    os.chmod(root / "chroma_db" / "chroma.sqlite3", 0o644)  # world-readable — should be flagged
    os.chmod(root / "chroma_db", 0o755)                   # world-readable dir — should be flagged
    os.chmod(root / "logs" / "app.log", 0o644)


def test_dry_run_reports_without_changing_anything(tmp_path):
    _make_tree(tmp_path)
    before = stat.S_IMODE((tmp_path / "chroma_db" / "chroma.sqlite3").stat().st_mode)
    rc = fixperm.main(["--root", str(tmp_path)])
    assert rc == 1
    after = stat.S_IMODE((tmp_path / "chroma_db" / "chroma.sqlite3").stat().st_mode)
    assert before == after == 0o644


def test_apply_fixes_overly_permissive_files_and_dirs(tmp_path):
    _make_tree(tmp_path)
    rc = fixperm.main(["--root", str(tmp_path), "--apply"])
    assert rc == 0
    assert stat.S_IMODE((tmp_path / "chroma_db" / "chroma.sqlite3").stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "chroma_db").stat().st_mode) == 0o700
    assert stat.S_IMODE((tmp_path / "logs" / "app.log").stat().st_mode) == 0o600


def test_already_correct_file_is_not_flagged(tmp_path):
    _make_tree(tmp_path)
    findings = fixperm.scan(tmp_path, fixperm.STORE_DIRS, [])
    flagged = {str(p.relative_to(tmp_path)) for p, _c, _t in findings}
    assert "data/portal.db" not in flagged


def test_no_findings_when_everything_already_strict(tmp_path):
    _make_tree(tmp_path)
    fixperm.main(["--root", str(tmp_path), "--apply"])
    rc = fixperm.main(["--root", str(tmp_path)])
    assert rc == 0


def test_stricter_than_target_is_not_flagged(tmp_path):
    _make_tree(tmp_path)
    os.chmod(tmp_path / "logs" / "app.log", 0o400)   # stricter than 0600 target
    findings = fixperm.scan(tmp_path, fixperm.STORE_DIRS, [])
    flagged = {str(p.relative_to(tmp_path)) for p, _c, _t in findings}
    assert "logs/app.log" not in flagged


def test_extra_path_outside_store_dirs_is_scanned(tmp_path):
    outside_root = tmp_path.parent / "fusion-studio-outside.db"
    outside_root.write_bytes(b"x")
    os.chmod(outside_root, 0o644)
    try:
        findings = fixperm.scan(tmp_path, fixperm.STORE_DIRS, [outside_root])
        assert any(p == outside_root for p, _c, _t in findings)
    finally:
        outside_root.unlink()
