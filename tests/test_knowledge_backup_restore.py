"""Backup and verified restore of knowledge bundles, on synthetic datasets only."""
import importlib
import io
import sys
import tarfile
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
kb = importlib.import_module("backup_knowledge_assets")

PW = "synthetic passphrase"
M = {"datasets": [
    {"id": "ctl", "path": "k/ctl/", "kind": "prefix", "distribution": "controlled", "upstream_sources": ["x"]},
    {"id": "shipped", "path": "k/shipped.json", "kind": "file", "distribution": "git", "upstream_sources": ["x"]}]}


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "src"
    (root / "k/ctl/sub").mkdir(parents=True)
    (root / "k/ctl/a.json").write_text('{"a": 1}')
    (root / "k/ctl/sub/b.json").write_text('{"b": 2}')
    (root / "k/shipped.json").write_text("{}")
    return root


def test_round_trip_restores_identical_content_and_keeps_previous_copy(tree, tmp_path):
    bundle = kb.create_bundle(tree, tmp_path / "out", PW, M)
    assert oct(bundle.stat().st_mode & 0o777) == "0o600"
    assert kb.verify_bundle(bundle, PW, tmp_path / "t")["datasets"] == ["ctl"]  # shipped datasets are excluded by default
    target = tmp_path / "dst"
    (target / "k/ctl").mkdir(parents=True)
    (target / "k/ctl/old.json").write_text("{}")
    res = kb.restore_bundle(bundle, PW, target)
    assert res["restored"] == ["ctl"] and len(res["kept_aside"]) == 1
    assert (target / "k/ctl/sub/b.json").read_text() == '{"b": 2}'
    assert not (target / "k/ctl/old.json").exists()
    assert (Path(res["kept_aside"][0]) / "old.json").exists()


def test_wrong_passphrase_fails_and_changes_nothing(tree, tmp_path):
    bundle = kb.create_bundle(tree, tmp_path / "out", PW, M)
    target = tmp_path / "dst"
    with pytest.raises(kb.RestoreError):
        kb.restore_bundle(bundle, "wrong", target)
    assert not (target / "k").exists()


def test_tampered_content_fails_verification(tree, tmp_path):
    bundle = kb.create_bundle(tree, tmp_path / "out", PW, M)
    raw = kb.decrypt_blob(bundle.read_bytes(), PW)
    out = io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(raw)) as src, tarfile.open(fileobj=out, mode="w:gz") as dst:
        for m in src.getmembers():
            data = src.extractfile(m).read() if m.isfile() else b""
            if m.name == "data/k/ctl/a.json":
                data = b'{"a": 999}'
                m.size = len(data)
            dst.addfile(m, io.BytesIO(data))
    bad = tmp_path / "bad.enc"
    bad.write_bytes(kb.encrypt_blob(out.getvalue(), PW))
    target = tmp_path / "dst"
    (target / "k/ctl").mkdir(parents=True)
    (target / "k/ctl/keep.json").write_text("{}")
    with pytest.raises(kb.RestoreError, match="does not match"):
        kb.restore_bundle(bad, PW, target)
    assert (target / "k/ctl/keep.json").exists()  # previous copy untouched


def test_unsafe_member_is_rejected(tmp_path):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        ti = tarfile.TarInfo("data/../../escape.txt")
        ti.size = 1
        t.addfile(ti, io.BytesIO(b"x"))
    bad = tmp_path / "evil.enc"
    bad.write_bytes(kb.encrypt_blob(out.getvalue(), PW))
    with pytest.raises(kb.RestoreError, match="unsafe"):
        kb.restore_bundle(bad, PW, tmp_path / "dst")
    assert not (tmp_path / "escape.txt").exists()


def test_include_shipped_and_nothing_to_back_up(tree, tmp_path):
    b = kb.create_bundle(tree, tmp_path / "o2", PW, M, include_shipped=True)
    assert kb.verify_bundle(b, PW, tmp_path / "t")["datasets"] == ["ctl", "shipped"]
    with pytest.raises(kb.RestoreError):
        kb.create_bundle(tmp_path / "empty", tmp_path / "o3", PW, M)
