#!/usr/bin/env python3
"""
Back up every piece of QAVA portal persistent state into one directory.

    QAVA_BACKUP_PASSPHRASE=... .venv/bin/python3 scripts/backup_portal_data.py --out /secure/backups

What it writes (into a new, timestamped, 0700 directory under --out):

  sqlite/<relpath>       Every SQLite database (data/portal.db, Chroma's chroma.sqlite3, the Fusion
                         Test Studio DB if present) copied with SQLite's ONLINE BACKUP API from a
                         read-only connection — a consistent snapshot even while the portal runs
                         (WAL mode: the read transaction never blocks the app's writers).
  stores.tar.gz          data/, knowledge_base/, chroma_db/, agent_memory/, outputs/ (including Studio
                         evidence), uploads/, logs/diagnostics/ — with SQLite files (already copied
                         above) and every secret EXCLUDED.
  secrets.tar.enc        data/.fernet_key, .env and data/fscr_tokens/ — encrypted with a key derived
                         (scrypt) from the passphrase in $QAVA_BACKUP_PASSPHRASE (or --passphrase-env).
                         Without the Fernet key every encrypted column (platform API keys, webhook
                         secrets, Studio secrets) is unrecoverable, so the backup REFUSES to run
                         without a passphrase unless --no-secrets is given explicitly.
  postgres_identity.dump `pg_dump --format=custom` of the IDENTITY PostgreSQL database when
                         DATABASE_BACKEND_IDENTITY=postgres. Skipped (recorded in the manifest, not an
                         error) when pg_dump is not installed; --require-postgres makes that fatal.
  manifest.json          sha256 + size of every artifact, per-table row counts and integrity_check
                         result for each SQLite DB, Postgres per-table row counts, everything skipped
                         and why, and a FINGERPRINT (never the value) of the Fernet key.

Live data is only ever read. Nothing under data/ is modified or deleted.
Restore + verify with scripts/restore_portal_data.py. Runbook: docs/operations/operational-readiness-assessment.md.
"""
from __future__ import annotations

import argparse
import base64
import datetime as _dt
import hashlib
import io
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

TOOL_VERSION = "1"
ROOT = Path(__file__).resolve().parent.parent
SQLITE_MAGIC = b"SQLite format 3\x00"
DEFAULT_PASSPHRASE_ENV = "QAVA_BACKUP_PASSPHRASE"

# Directories (relative to the repo root) tarred into stores.tar.gz.
STORE_DIRS = ["data", "knowledge_base", "chroma_db", "agent_memory", "outputs", "uploads", "logs/diagnostics"]
# Never written to the plaintext tar: secret material goes into secrets.tar.enc instead.
SECRET_RELPATHS = ["data/.fernet_key", ".env", "data/fscr_tokens"]
# Regenerable/ephemeral; skipped to keep the archive honest about what matters.
EXCLUDE_NAMES = {".DS_Store", "__pycache__", "backups"}

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 15, 8, 1


# ── helpers shared with restore_portal_data.py ──────────────────────────────────────

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def fingerprint(data: bytes) -> str:
    """Safe-to-print identifier of a secret: sha256 prefix + length, never the value."""
    return f"sha256:{hashlib.sha256(data.strip()).hexdigest()[:12]} len={len(data.strip())}"


def is_sqlite_file(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(16) == SQLITE_MAGIC
    except OSError:
        return False


def sqlite_table_counts(conn: sqlite3.Connection) -> Dict[str, int]:
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    out = {}
    for n in names:
        out[n] = conn.execute('SELECT COUNT(*) FROM "%s"' % n.replace('"', '""')).fetchone()[0]
    return out


def sqlite_integrity(conn: sqlite3.Connection) -> str:
    rows = conn.execute("PRAGMA integrity_check").fetchall()
    return "ok" if rows == [("ok",)] else "; ".join(str(r[0]) for r in rows[:20])


def derive_fernet_key(passphrase: str, salt: bytes, n: int = SCRYPT_N, r: int = SCRYPT_R, p: int = SCRYPT_P) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    raw = Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(passphrase.encode("utf-8"))
    return base64.urlsafe_b64encode(raw)


def encrypt_blob(plaintext: bytes, passphrase: str) -> bytes:
    from cryptography.fernet import Fernet
    salt = os.urandom(16)
    token = Fernet(derive_fernet_key(passphrase, salt)).encrypt(plaintext)
    header = {"format": "qava-secrets-v1", "kdf": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P,
              "salt": base64.b64encode(salt).decode()}
    return json.dumps(header).encode() + b"\n" + token


def decrypt_blob(blob: bytes, passphrase: str) -> bytes:
    from cryptography.fernet import Fernet
    head, token = blob.split(b"\n", 1)
    h = json.loads(head)
    if h.get("format") != "qava-secrets-v1":
        raise ValueError("not a qava-secrets-v1 bundle")
    key = derive_fernet_key(passphrase, base64.b64decode(h["salt"]), h["n"], h["r"], h["p"])
    return Fernet(key).decrypt(token)


def _encrypt_all_default(env: Dict[str, str]) -> bool:
    """OPS-004: whether non-secret backup artifacts (stores.tar.gz, the SQLite
    copies, the Postgres dump) should ALSO be encrypted, not just secrets.tar.enc.
    Opt-in via QAVA_BACKUP_ENCRYPT_ALL=true (or --encrypt-all) rather than
    defaulting on whenever a passphrase is present: the existing backup/restore
    test suite and any already-scripted restore drill read stores.tar.gz and the
    SQLite copies directly as plaintext, so flipping the default silently would
    break both without an explicit decision to encrypt the archive."""
    return (env.get("QAVA_BACKUP_ENCRYPT_ALL", "") or "").strip().lower() in ("1", "true", "yes")


def encrypt_file_in_place(path: Path, passphrase: str) -> Path:
    """Encrypt path's bytes with the same qava-secrets-v1 envelope used for
    secrets.tar.enc, write them to path with '.enc' appended, and remove the
    plaintext original. Returns the new (encrypted) path."""
    blob = encrypt_blob(path.read_bytes(), passphrase)
    enc_path = path.with_name(path.name + ".enc")
    write_private(enc_path, blob)
    path.unlink()
    return enc_path


def write_private(path: Path, data: bytes) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(str(path), 0o600)


def load_env(root: Path) -> Dict[str, str]:
    """Process env overlaid on the repo's .env (values never printed)."""
    vals: Dict[str, str] = {}
    env_file = root / ".env"
    if env_file.exists():
        try:
            from dotenv import dotenv_values
            vals.update({k: v for k, v in dotenv_values(str(env_file)).items() if v is not None})
        except ImportError:  # minimal fallback parser
            for line in env_file.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    vals[k.strip()] = v.strip().strip('"').strip("'")
    vals.update(os.environ)
    return vals


# ── backup steps ─────────────────────────────────────────────────────────────

def backup_sqlite(src: Path, dst: Path) -> Dict:
    """Online backup from a read-only connection; one step = one consistent read snapshot."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect("file:%s?mode=ro" % src.as_posix(), uri=True, timeout=30)
    dst_conn = sqlite3.connect(str(dst))
    try:
        src_conn.backup(dst_conn, pages=-1)
    finally:
        src_conn.close()
    try:
        dst_conn.execute("PRAGMA journal_mode=DELETE")  # self-contained file, no -wal sidecar
        info = {"integrity_check": sqlite_integrity(dst_conn), "row_counts": sqlite_table_counts(dst_conn)}
    finally:
        dst_conn.close()
    os.chmod(str(dst), 0o600)
    return info


def _is_secret(rel: str) -> bool:
    return any(rel == s or rel.startswith(s + "/") for s in SECRET_RELPATHS)


def collect_store_files(root: Path, store_dirs: List[str]) -> Tuple[List[str], List[str], List[str]]:
    """Return (plain_files, sqlite_files, missing_dirs) as repo-relative POSIX paths."""
    plain, sqlite_files, missing = [], [], []
    for d in store_dirs:
        base = root / d
        if not base.is_dir():
            missing.append(d)
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(n for n in dirnames if n not in EXCLUDE_NAMES)
            for fn in sorted(filenames):
                if fn in EXCLUDE_NAMES:
                    continue
                p = Path(dirpath) / fn
                rel = p.relative_to(root).as_posix()
                if _is_secret(rel) or p.is_symlink():
                    continue
                if fn.endswith(("-wal", "-shm", "-journal")):
                    continue  # folded into the online backup of the main DB file
                if is_sqlite_file(p):
                    sqlite_files.append(rel)
                else:
                    plain.append(rel)
    return plain, sqlite_files, missing


def build_secrets_tar(root: Path) -> Tuple[bytes, List[str]]:
    buf = io.BytesIO()
    included = []
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for rel in SECRET_RELPATHS:
            p = root / rel
            if p.exists() and not p.is_symlink():
                tar.add(str(p), arcname=rel)
                included.append(rel)
    return buf.getvalue(), included


def postgres_dump(env: Dict[str, str], dest: Path, timeout: int = 600) -> Dict:
    """pg_dump the IDENTITY database. Password goes via PGPASSWORD, never argv."""
    if env.get("DATABASE_BACKEND_IDENTITY", "sqlite").strip().lower() != "postgres":
        return {"status": "skipped", "reason": "DATABASE_BACKEND_IDENTITY is not postgres"}
    pg_dump = shutil.which("pg_dump")
    psql = shutil.which("psql")
    if not pg_dump:
        return {"status": "skipped", "reason": "pg_dump not found on PATH — IDENTITY PostgreSQL NOT backed up"}
    conn_args = ["-h", env.get("POSTGRES_HOST", "localhost"), "-p", env.get("POSTGRES_PORT", "5432"),
                 "-U", env.get("POSTGRES_USER", "oracle"), "-d", env.get("POSTGRES_DB", "portal")]
    penv = dict(os.environ, PGPASSWORD=env.get("POSTGRES_PASSWORD", ""), PGCONNECT_TIMEOUT="10")
    r = subprocess.run([pg_dump, "--format=custom", "--no-owner", "--no-privileges", "-f", str(dest)] + conn_args,
                       env=penv, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        return {"status": "failed", "reason": "pg_dump exit %d: %s" % (r.returncode, r.stderr.strip()[:300])}
    os.chmod(str(dest), 0o600)
    counts: Dict[str, int] = {}
    if psql:
        q = ("SELECT string_agg(format('SELECT %L, count(*) FROM public.%I', table_name, table_name), ' UNION ALL ') "
             "FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")
        r1 = subprocess.run([psql, "-At", "-c", q] + conn_args, env=penv, capture_output=True, text=True, timeout=60)
        sql = r1.stdout.strip()
        if r1.returncode == 0 and sql:
            r2 = subprocess.run([psql, "-At", "-F", "\t", "-c", sql] + conn_args, env=penv,
                                capture_output=True, text=True, timeout=120)
            for line in r2.stdout.splitlines():
                if "\t" in line:
                    k, v = line.split("\t", 1)
                    counts[k] = int(v)
    ver = subprocess.run([pg_dump, "--version"], capture_output=True, text=True).stdout.strip()
    return {"status": "ok", "file": dest.name, "pg_dump_version": ver,
            "database": env.get("POSTGRES_DB", "portal"), "row_counts": counts,
            "row_counts_note": "counted right after pg_dump; rows written in between can differ" if counts else
            "psql not found — no row counts recorded"}


def git_commit(root: Path) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def run_backup(root: Path, out: Path, passphrase: Optional[str], include_secrets: bool = True,
               include_postgres: bool = True, require_postgres: bool = False,
               store_dirs: Optional[List[str]] = None, extra_sqlite: Optional[List[Path]] = None,
               compress: bool = True, env: Optional[Dict[str, str]] = None,
               encrypt_all: Optional[bool] = None) -> Tuple[Path, Dict]:
    if include_secrets and not passphrase:
        raise SystemExit("Refusing to back up without a passphrase: the Fernet key must be in the backup "
                         "(encrypted) or every encrypted column is unrecoverable. Set $%s, or pass "
                         "--no-secrets to knowingly omit it." % DEFAULT_PASSPHRASE_ENV)
    root = root.resolve()
    out = out.resolve()
    live_data = (root / "data").resolve()
    if out == live_data or live_data in out.parents or out == root:
        raise SystemExit("Refusing to write a backup inside the live data/ directory or the repo root: %s" % out)
    env = env if env is not None else load_env(root)
    store_dirs = list(store_dirs if store_dirs is not None else STORE_DIRS)
    encrypt_all = _encrypt_all_default(env) if encrypt_all is None else encrypt_all
    encrypt_all = bool(encrypt_all and passphrase)

    t0 = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    target = out / ("qava-backup-%s" % stamp)
    target.mkdir(mode=0o700)
    os.chmod(str(target), 0o700)

    manifest: Dict = {"tool": "qava-backup", "tool_version": TOOL_VERSION,
                      "created_at": _dt.datetime.utcnow().isoformat() + "Z", "host": socket.gethostname(),
                      "git_commit": git_commit(root), "source_root": str(root), "artifacts": {},
                      "sqlite": {}, "skipped": [], "timings_seconds": {}}

    # 1. SQLite DBs inside the stores, plus any extra DB paths (e.g. FUSION_STUDIO_DB).
    plain, sqlite_rel, missing = collect_store_files(root, store_dirs)
    for d in missing:
        manifest["skipped"].append({"item": d, "reason": "directory does not exist"})
    t = time.monotonic()
    for rel in sqlite_rel:
        dst = target / "sqlite" / rel
        manifest["sqlite"][rel] = backup_sqlite(root / rel, dst)
    for p in (extra_sqlite or []):
        if p.exists() and is_sqlite_file(p):
            rel = "external/" + p.name
            manifest["sqlite"][rel] = dict(backup_sqlite(p, target / "sqlite" / rel), source_path=str(p))
        else:
            manifest["skipped"].append({"item": str(p), "reason": "not present"})
    manifest["timings_seconds"]["sqlite"] = round(time.monotonic() - t, 2)

    # 2. Plain-file stores.
    t = time.monotonic()
    tar_name = "stores.tar.gz" if compress else "stores.tar"
    tar_path = target / tar_name
    fd = os.open(str(tar_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fobj:
        with tarfile.open(fileobj=fobj, mode="w:gz" if compress else "w", **({"compresslevel": 6} if compress else {})) as tar:
            for rel in plain:
                try:
                    tar.add(str(root / rel), arcname=rel, recursive=False)
                except FileNotFoundError:
                    manifest["skipped"].append({"item": rel, "reason": "vanished during backup"})
    manifest["stores"] = {"dirs": store_dirs, "file_count": len(plain),
                          "note": "SQLite files and secrets excluded; see 'sqlite' and secrets.tar.enc"}
    manifest["timings_seconds"]["stores_tar"] = round(time.monotonic() - t, 2)

    # 3. Secrets, encrypted.
    fernet_path = root / "data" / ".fernet_key"
    if fernet_path.exists():
        manifest["fernet_key_fingerprint"] = fingerprint(fernet_path.read_bytes())
    elif env.get("PORTAL_FERNET_KEY"):
        manifest["fernet_key_fingerprint"] = fingerprint(env["PORTAL_FERNET_KEY"].encode())
        manifest["fernet_key_note"] = "key comes from PORTAL_FERNET_KEY (in .env / process env), not data/.fernet_key"
    if include_secrets:
        blob, included = build_secrets_tar(root)
        write_private(target / "secrets.tar.enc", encrypt_blob(blob, passphrase or ""))
        manifest["secrets"] = {"included": included, "encryption": "Fernet(AES-128-CBC+HMAC), key=scrypt(passphrase)"}
    else:
        manifest["skipped"].append({"item": "secrets", "reason": "--no-secrets: Fernet key NOT in this backup; "
                                    "encrypted columns are unrecoverable from it alone"})

    # 4. PostgreSQL (IDENTITY domain).
    t = time.monotonic()
    if include_postgres:
        pg = postgres_dump(env, target / "postgres_identity.dump")
        manifest["postgres"] = pg
        if pg["status"] != "ok":
            manifest["skipped"].append({"item": "postgres", "reason": pg["reason"]})
            if require_postgres:
                raise SystemExit("PostgreSQL backup required but not taken: %s" % pg["reason"])
    else:
        manifest["postgres"] = {"status": "skipped", "reason": "--no-postgres"}
    manifest["timings_seconds"]["postgres"] = round(time.monotonic() - t, 2)

    # 5. OPS-004: optionally encrypt every non-secret artifact too (stores.tar.gz,
    # each SQLite copy, the Postgres dump) — not just secrets.tar.enc. Must run
    # before the checksum pass below so the manifest's sha256/size describe the
    # file that actually ends up on disk.
    manifest["encrypted_full_backup"] = encrypt_all
    if encrypt_all:
        new_tar_path = encrypt_file_in_place(tar_path, passphrase)
        manifest["stores"]["artifact"] = new_tar_path.name
        manifest["stores"]["encrypted"] = True
        for rel in list(manifest["sqlite"]):
            db_path = target / "sqlite" / rel
            if db_path.exists():
                encrypt_file_in_place(db_path, passphrase)
                manifest["sqlite"][rel]["encrypted"] = True
        pg_dump_path = target / "postgres_identity.dump"
        if pg_dump_path.exists():
            encrypt_file_in_place(pg_dump_path, passphrase)
            manifest["postgres"]["encrypted"] = True
    else:
        manifest["stores"]["artifact"] = tar_path.name
        manifest["stores"]["encrypted"] = False

    # 6. Checksums — computed last, over whatever is actually on disk (plaintext
    # or, with encrypt_all, the .enc envelope).
    for p in sorted(target.rglob("*")):
        if p.is_file() and p.name != "manifest.json":
            rel = p.relative_to(target).as_posix()
            manifest["artifacts"][rel] = {"sha256": sha256_file(p), "bytes": p.stat().st_size}
    manifest["total_bytes"] = sum(a["bytes"] for a in manifest["artifacts"].values())
    manifest["timings_seconds"]["total"] = round(time.monotonic() - t0, 2)
    write_private(target / "manifest.json", json.dumps(manifest, indent=2, sort_keys=True).encode())
    return target, manifest


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, help="parent directory; a new 0700 qava-backup-<UTC> dir is created in it")
    ap.add_argument("--root", default=str(ROOT), help="portal root to back up (default: this repo)")
    ap.add_argument("--passphrase-env", default=DEFAULT_PASSPHRASE_ENV,
                    help="env var holding the secrets passphrase (default %(default)s)")
    ap.add_argument("--no-secrets", action="store_true", help="omit Fernet key/.env/FSCR tokens (NOT restorable alone)")
    ap.add_argument("--no-postgres", action="store_true")
    ap.add_argument("--require-postgres", action="store_true", help="fail if the IDENTITY Postgres dump cannot be taken")
    ap.add_argument("--no-compress", action="store_true")
    ap.add_argument("--encrypt-all", action="store_true",
                    help="also encrypt stores.tar.gz, the SQLite copies and the Postgres dump, not just "
                         "secrets.tar.enc (same as QAVA_BACKUP_ENCRYPT_ALL=true; needs a passphrase)")
    args = ap.parse_args(argv)

    root = Path(args.root)
    env = load_env(root)
    extra = []
    studio_db = env.get("FUSION_STUDIO_DB") or os.path.join(__import__("tempfile").gettempdir(), "fusion-test-studio.db")
    extra.append(Path(studio_db))
    chroma = env.get("CHROMA_PERSIST_DIR")
    store_dirs = list(STORE_DIRS)
    if chroma and Path(chroma).resolve() != (root / "chroma_db").resolve():
        print("NOTE: CHROMA_PERSIST_DIR points outside the repo (%s); back that path up separately." % chroma)
    target, m = run_backup(root, Path(args.out), env.get(args.passphrase_env), include_secrets=not args.no_secrets,
                           include_postgres=not args.no_postgres, require_postgres=args.require_postgres,
                           store_dirs=store_dirs, extra_sqlite=extra, compress=not args.no_compress, env=env,
                           encrypt_all=True if args.encrypt_all else None)
    print("Backup written: %s" % target)
    print("  total: %.1f MB in %.1fs (sqlite %.1fs, stores %.1fs, postgres %.1fs)" % (
        m["total_bytes"] / 1e6, m["timings_seconds"]["total"], m["timings_seconds"]["sqlite"],
        m["timings_seconds"]["stores_tar"], m["timings_seconds"]["postgres"]))
    for rel, info in m["sqlite"].items():
        print("  sqlite %-45s integrity=%s tables=%d" % (rel, info["integrity_check"], len(info["row_counts"])))
    print("  postgres: %s%s" % (m["postgres"]["status"], "" if m["postgres"]["status"] == "ok"
                                 else " (%s)" % m["postgres"].get("reason", "")))
    if m.get("fernet_key_fingerprint"):
        print("  fernet key fingerprint: %s" % m["fernet_key_fingerprint"])
    print("  encrypt_all: %s" % m.get("encrypted_full_backup", False))
    for s in m["skipped"]:
        print("  skipped: %s — %s" % (s["item"], s["reason"]))
    bad = [r for r, i in m["sqlite"].items() if i["integrity_check"] != "ok"]
    return 1 if bad or m["postgres"]["status"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
