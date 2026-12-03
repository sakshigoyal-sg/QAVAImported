"""scripts/backup_portal_data.py + scripts/restore_portal_data.py (OPS workstream).

Everything runs against a throwaway portal tree in tmp_path — the live data/ is never touched and the
restore tool's live-overwrite flag is deliberately never used here.
"""
import importlib
import io
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
backup = importlib.import_module("backup_portal_data")
restore = importlib.import_module("restore_portal_data")

PASS = "correct horse battery staple"
FAKE_ENV_SECRET = "PORTAL_JWT_SECRET=not-a-real-secret-0123456789"


def _make_portal(root: Path) -> bytes:
    (root / "data" / "fscr_tokens").mkdir(parents=True)
    (root / "knowledge_base" / "test_generation").mkdir(parents=True)
    (root / "chroma_db").mkdir()
    (root / "outputs" / "studio_evidence" / "run1").mkdir(parents=True)
    key = Fernet.generate_key()
    (root / "data" / ".fernet_key").write_bytes(key)
    (root / "data" / "fscr_tokens" / "dev.json").write_text('{"refresh_token": "tok-SECRET"}')
    (root / ".env").write_text(FAKE_ENV_SECRET + "\n")
    (root / "data" / "release_calendar.json").write_text('{"26D": "2026-11-21"}')
    (root / "knowledge_base" / "test_generation" / "kb_1.json").write_text('{"kb_id": "1"}')
    (root / "outputs" / "studio_evidence" / "run1" / "step1.png").write_bytes(b"\x89PNG fake")
    conn = sqlite3.connect(str(root / "data" / "portal.db"))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE job_history (id INTEGER PRIMARY KEY, job_id TEXT, status TEXT, created_at REAL)")
    conn.execute("CREATE TABLE platform_api_keys (provider TEXT PRIMARY KEY, encrypted_key TEXT)")
    conn.executemany("INSERT INTO job_history (job_id, status, created_at) VALUES (?,?,?)",
                     [("j%d" % i, "complete", 1.0) for i in range(25)])
    conn.execute("INSERT INTO platform_api_keys VALUES ('groq', ?)", (Fernet(key).encrypt(b"sk-fake").decode(),))
    conn.commit()
    conn.close()
    c2 = sqlite3.connect(str(root / "chroma_db" / "chroma.sqlite3"))
    c2.execute("CREATE TABLE embeddings (id INTEGER PRIMARY KEY, v TEXT)")
    c2.execute("INSERT INTO embeddings (v) VALUES ('x')")
    c2.commit()
    c2.close()
    return key


@pytest.fixture
def portal(tmp_path):
    root = tmp_path / "portal"
    root.mkdir()
    _make_portal(root)
    return root


def _backup(root, out, **kw):
    kw.setdefault("env", {})
    return backup.run_backup(root, out, kw.pop("passphrase", PASS), **kw)


def test_backup_layout_permissions_and_manifest(portal, tmp_path):
    target, m = _backup(portal, tmp_path / "bk")
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    for name in ("manifest.json", "stores.tar.gz", "secrets.tar.enc"):
        assert stat.S_IMODE((target / name).stat().st_mode) == 0o600
    assert m["sqlite"]["data/portal.db"]["integrity_check"] == "ok"
    assert m["sqlite"]["data/portal.db"]["row_counts"] == {"job_history": 25, "platform_api_keys": 1}
    assert "chroma_db/chroma.sqlite3" in m["sqlite"]
    assert m["postgres"]["status"] == "skipped"
    assert m["fernet_key_fingerprint"].startswith("sha256:")
    for rel, info in m["artifacts"].items():
        assert backup.sha256_file(target / rel) == info["sha256"]


def test_secrets_never_in_plaintext_artifacts(portal, tmp_path):
    key = (portal / "data" / ".fernet_key").read_bytes()
    target, m = _backup(portal, tmp_path / "bk")
    with tarfile.open(str(target / "stores.tar.gz")) as tar:
        names = tar.getnames()
    assert not any(n.endswith(".fernet_key") or n == ".env" or "fscr_tokens" in n for n in names)
    assert not any(n.endswith("portal.db") for n in names), "SQLite goes through the online backup, not tar"
    for p in target.rglob("*"):
        if p.is_file():
            blob = p.read_bytes()
            assert key not in blob and b"not-a-real-secret" not in blob and b"tok-SECRET" not in blob, p
    assert key.decode() not in json.dumps(m)


def test_refuses_without_passphrase_unless_no_secrets(portal, tmp_path):
    with pytest.raises(SystemExit, match="passphrase"):
        backup.run_backup(portal, tmp_path / "bk", None, env={})
    target, m = backup.run_backup(portal, tmp_path / "bk2", None, include_secrets=False, env={})
    assert not (target / "secrets.tar.enc").exists()
    assert any(s["item"] == "secrets" for s in m["skipped"])


def test_refuses_to_write_backup_inside_live_data(portal):
    with pytest.raises(SystemExit, match="live data"):
        _backup(portal, portal / "data" / "backups")


def test_online_backup_is_consistent_with_open_write_transaction(portal, tmp_path):
    writer = sqlite3.connect(str(portal / "data" / "portal.db"), isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("INSERT INTO job_history (job_id, status, created_at) VALUES ('uncommitted','queued',2.0)")
    try:
        _, m = _backup(portal, tmp_path / "bk")
    finally:
        writer.execute("ROLLBACK")
        writer.close()
    assert m["sqlite"]["data/portal.db"]["row_counts"]["job_history"] == 25


def test_restore_round_trip_verifies_everything(portal, tmp_path):
    target, _ = _backup(portal, tmp_path / "bk")
    out = tmp_path / "restored"
    r = restore.run_restore(target, out, PASS, live_root=portal)
    assert r["ok"], r["errors"]
    assert r["checks"]["checksums"]["ok"]
    assert r["checks"]["sqlite"]["data/portal.db"]["integrity_check"] == "ok"
    assert r["checks"]["sqlite"]["data/portal.db"]["row_count_mismatches"] == {}
    assert r["checks"]["stores"]["ok"]
    sec = r["checks"]["secrets"]
    assert sec["fernet_fingerprint_match"] is True
    assert sec["encrypted_rows_decrypt"] == {"checked": 1, "failed": 0}
    assert (out / "data" / ".fernet_key").read_bytes() == (portal / "data" / ".fernet_key").read_bytes()
    assert stat.S_IMODE((out / "data" / ".fernet_key").stat().st_mode) == 0o600
    assert (out / "knowledge_base" / "test_generation" / "kb_1.json").exists()
    assert (out / "outputs" / "studio_evidence" / "run1" / "step1.png").exists()
    assert (out / "restore_report.json").exists()


@pytest.mark.parametrize("rel", ["data", "", "knowledge_base", "data/sub"])
def test_restore_refuses_live_portal_targets(portal, tmp_path, rel):
    target, _ = _backup(portal, tmp_path / "bk")
    with pytest.raises(restore.RestoreError, match="overlaps the live portal"):
        restore.run_restore(target, portal / rel if rel else portal, PASS, live_root=portal)


def test_restore_refuses_non_empty_target(portal, tmp_path):
    target, _ = _backup(portal, tmp_path / "bk")
    out = tmp_path / "busy"
    out.mkdir()
    (out / "something").write_text("x")
    with pytest.raises(restore.RestoreError, match="non-empty"):
        restore.run_restore(target, out, PASS, live_root=portal)


def test_cli_live_override_flag_is_not_default(portal, tmp_path):
    target, _ = _backup(portal, tmp_path / "bk")
    rc = restore.main(["--backup", str(target), "--target", str(portal / "data"), "--live-root", str(portal)])
    assert rc == 2


def test_tampered_artifact_fails_before_unpacking(portal, tmp_path):
    target, _ = _backup(portal, tmp_path / "bk")
    with open(target / "stores.tar.gz", "ab") as f:
        f.write(b"tamper")
    out = tmp_path / "restored"
    r = restore.run_restore(target, out, PASS, live_root=portal)
    assert not r.get("ok")
    assert any("stores.tar.gz" in e for e in r["errors"])
    assert not (out / "data").exists()


def test_wrong_passphrase_is_refused(portal, tmp_path):
    target, _ = _backup(portal, tmp_path / "bk")
    with pytest.raises(restore.RestoreError, match="decrypt"):
        restore.run_restore(target, tmp_path / "restored", "wrong", live_root=portal)


def test_missing_passphrase_on_restore_is_an_error_not_silent(portal, tmp_path):
    target, _ = _backup(portal, tmp_path / "bk")
    r = restore.run_restore(target, tmp_path / "restored", None, live_root=portal)
    assert not r["ok"]
    assert r["checks"]["secrets"]["ok"] is False


def test_already_damaged_source_restores_with_warning(portal, tmp_path, monkeypatch):
    target, m = _backup(portal, tmp_path / "bk")
    # Simulate a source that failed integrity_check at backup time and still does after restore.
    m["sqlite"]["chroma_db/chroma.sqlite3"]["integrity_check"] = "malformed inverted index"
    (target / "manifest.json").write_text(json.dumps(m))
    monkeypatch.setattr(restore, "sqlite_integrity",
                        lambda c: "malformed inverted index" if "chroma" in c.execute("PRAGMA database_list").fetchone()[2] else "ok")
    r = restore.run_restore(target, tmp_path / "restored", PASS, live_root=portal)
    assert r["ok"], r["errors"]
    assert any("already damaged" in w for w in r["warnings"])


def test_tar_path_traversal_is_refused(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
        link = tarfile.TarInfo("data/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
    buf.seek(0)
    with tarfile.open(fileobj=buf) as tar, pytest.raises(restore.RestoreError, match="escapes"):
        restore._safe_members(tar, tmp_path / "t")
    buf2 = io.BytesIO()
    with tarfile.open(fileobj=buf2, mode="w") as tar:
        tar.addfile(link)
    buf2.seek(0)
    with tarfile.open(fileobj=buf2) as tar, pytest.raises(restore.RestoreError, match="link"):
        restore._safe_members(tar, tmp_path / "t")


def test_postgres_skipped_with_clear_reason_when_pg_dump_missing(portal, tmp_path, monkeypatch):
    monkeypatch.setattr(backup.shutil, "which", lambda name: None)
    env = {"DATABASE_BACKEND_IDENTITY": "postgres"}
    _, m = _backup(portal, tmp_path / "bk", env=env)
    assert m["postgres"]["status"] == "skipped"
    assert "pg_dump not found" in m["postgres"]["reason"]
    with pytest.raises(SystemExit, match="PostgreSQL backup required"):
        _backup(portal, tmp_path / "bk2", env=env, require_postgres=True)


def test_pg_dump_password_goes_via_env_not_argv(portal, tmp_path, monkeypatch):
    calls = []

    def fake_run(cmd, env=None, **kw):
        calls.append((cmd, env))
        if "-f" in cmd:
            Path(cmd[cmd.index("-f") + 1]).write_bytes(b"PGDMP")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(backup.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(backup.subprocess, "run", fake_run)
    env = {"DATABASE_BACKEND_IDENTITY": "postgres", "POSTGRES_PASSWORD": "pw-should-not-leak"}
    _, m = _backup(portal, tmp_path / "bk", env=env)
    assert m["postgres"]["status"] == "ok"
    dump_cmd, dump_env = next(c for c in calls if c[0][0].endswith("pg_dump") and "-f" in c[0])
    assert "pw-should-not-leak" not in " ".join(dump_cmd)
    assert dump_env["PGPASSWORD"] == "pw-should-not-leak"
    assert "pw-should-not-leak" not in json.dumps(m)


def test_pg_dump_counts_parses_copy_blocks(monkeypatch, tmp_path):
    out = ("SET x;\nCOPY public.users (id, email) FROM stdin;\n1\ta\n2\tb\n\\.\n"
           "COPY public.organizations (id) FROM stdin;\n\\.\n")
    monkeypatch.setattr(restore.shutil, "which", lambda n: "/usr/bin/pg_restore")
    monkeypatch.setattr(restore.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out, stderr=""))
    assert restore.pg_dump_counts(tmp_path / "x.dump") == {"users": 2, "organizations": 0}


def test_no_secrets_backup_restores_with_explicit_null_secret_status(portal, tmp_path):
    target, _ = backup.run_backup(portal, tmp_path / "bk", None, include_secrets=False, env={})
    r = restore.run_restore(target, tmp_path / "restored", None, live_root=portal)
    assert r["ok"], r["errors"]
    assert r["checks"]["secrets"]["ok"] is None


# ── OPS-004: optional full-archive encryption ──────────────────────────────────

def test_encrypt_all_is_opt_in_not_default(portal, tmp_path):
    """Plain `_backup()` (no encrypt_all, no QAVA_BACKUP_ENCRYPT_ALL) stays plaintext —
    the existing test suite above depends on reading stores.tar.gz directly."""
    target, m = _backup(portal, tmp_path / "bk")
    assert m["encrypted_full_backup"] is False
    assert (target / "stores.tar.gz").exists()


def test_encrypt_all_encrypts_stores_and_sqlite_and_restores(portal, tmp_path):
    target, m = backup.run_backup(portal, tmp_path / "bk", PASS, env={}, encrypt_all=True)
    assert m["encrypted_full_backup"] is True
    assert (target / "stores.tar.gz.enc").exists()
    assert not (target / "stores.tar.gz").exists()
    for rel in m["sqlite"]:
        assert m["sqlite"][rel]["encrypted"] is True
        assert (target / "sqlite" / (rel + ".enc")).exists()
    # Plaintext content is not sitting around unencrypted anywhere in the backup.
    with pytest.raises(Exception):
        tarfile.open(str(target / "stores.tar.gz.enc"))

    out = tmp_path / "restored"
    r = restore.run_restore(target, out, PASS, live_root=portal)
    assert r["ok"], r["errors"]
    assert r["checks"]["sqlite"]["data/portal.db"]["integrity_check"] == "ok"
    assert (out / "knowledge_base" / "test_generation" / "kb_1.json").exists()


def test_encrypt_all_without_passphrase_on_restore_is_refused(portal, tmp_path):
    target, _ = backup.run_backup(portal, tmp_path / "bk", PASS, env={}, encrypt_all=True)
    r = restore.run_restore(target, tmp_path / "restored", None, live_root=portal)
    assert not r["ok"]
    assert any("encrypt-all" in e for e in r["errors"])


def test_encrypt_all_env_var_default(portal, tmp_path):
    target, m = backup.run_backup(portal, tmp_path / "bk", PASS,
                                   env={"QAVA_BACKUP_ENCRYPT_ALL": "true"}, encrypt_all=None)
    assert m["encrypted_full_backup"] is True


# ── G2-15: full lifecycle — a backup survives a Fernet key rotation that ─────
# happens after it was taken, and the CURRENT key can never silently "recover"
# an older backup — only its own retired key file can. scripts/rotate_fernet_
# key.py re-encrypts every row then writes the new key + keeps the old one at
# data/.fernet_key.retired-<timestamp>; this proves that contract end-to-end
# through the actual backup/restore tools rather than just unit-testing
# rotation in isolation.

def _rotate_in_place(root: Path) -> bytes:
    """Mimic scripts/rotate_fernet_key.py's safety order directly against the
    fake portal tree (that script talks to the live app's async DB router,
    which this isolated fixture doesn't have) — re-encrypt platform_api_keys
    with a new key, keep the old key file, write the new one."""
    key_path = root / "data" / ".fernet_key"
    old_key = key_path.read_bytes()
    old = Fernet(old_key)
    new_key = Fernet.generate_key()
    new = Fernet(new_key)
    conn = sqlite3.connect(str(root / "data" / "portal.db"))
    rows = conn.execute("SELECT provider, encrypted_key FROM platform_api_keys").fetchall()
    for provider, enc in rows:
        plain = old.decrypt(enc.encode())
        conn.execute("UPDATE platform_api_keys SET encrypted_key=? WHERE provider=?",
                      (new.encrypt(plain).decode(), provider))
    conn.commit()
    conn.close()
    import time as _time
    retired = key_path.with_name(f".fernet_key.retired-{_time.time_ns()}")
    retired.write_bytes(old_key)
    retired.chmod(0o600)
    key_path.write_bytes(new_key)
    key_path.chmod(0o600)
    return new_key


def test_backup_taken_before_rotation_restores_self_consistently_with_its_own_key(portal, tmp_path):
    key_before = (portal / "data" / ".fernet_key").read_bytes()
    backup_before, _ = backup.run_backup(portal, tmp_path / "bk-before", PASS, env={}, encrypt_all=True)

    key_after = _rotate_in_place(portal)
    assert key_after != key_before
    backup_after, _ = backup.run_backup(portal, tmp_path / "bk-after", PASS, env={}, encrypt_all=True)

    # The pre-rotation backup restores with the pre-rotation key and its own
    # (still correctly encrypted) row — unaffected by a rotation that happened
    # on the live portal after the backup was already taken.
    out_before = tmp_path / "restored-before"
    r_before = restore.run_restore(backup_before, out_before, PASS, live_root=portal)
    assert r_before["ok"], r_before["errors"]
    assert r_before["checks"]["secrets"]["fernet_fingerprint_match"] is True
    assert r_before["checks"]["secrets"]["encrypted_rows_decrypt"] == {"checked": 1, "failed": 0}
    assert (out_before / "data" / ".fernet_key").read_bytes() == key_before

    # The post-rotation backup restores with the NEW key.
    out_after = tmp_path / "restored-after"
    r_after = restore.run_restore(backup_after, out_after, PASS, live_root=portal)
    assert r_after["ok"], r_after["errors"]
    assert r_after["checks"]["secrets"]["fernet_fingerprint_match"] is True
    assert (out_after / "data" / ".fernet_key").read_bytes() == key_after

    # The retired key file is the ONLY way to recover the earlier backup's
    # secret — the current (rotated) key must not decrypt it. This is exactly
    # why rotate_fernet_key.py keeps data/.fernet_key.retired-<timestamp>
    # instead of discarding the old key.
    conn = sqlite3.connect(str(out_before / "data" / "portal.db"))
    enc = conn.execute("SELECT encrypted_key FROM platform_api_keys WHERE provider='groq'").fetchone()[0]
    conn.close()
    with pytest.raises(Exception):
        Fernet(key_after).decrypt(enc.encode())
    assert Fernet(key_before).decrypt(enc.encode()) == b"sk-fake"
