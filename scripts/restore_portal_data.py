#!/usr/bin/env python3
"""
Restore a scripts/backup_portal_data.py backup into a SEPARATE directory and verify it.

    QAVA_BACKUP_PASSPHRASE=... .venv/bin/python3 scripts/restore_portal_data.py \
        --backup /secure/backups/qava-backup-20261108T101500Z --target /srv/qava-restore-test

Verification (exit 1 if any check fails):
  1. sha256 + size of every artifact against manifest.json (before anything is unpacked).
  2. Each restored SQLite DB: PRAGMA integrity_check == ok, and per-table row counts equal the manifest.
  3. stores.tar.gz unpacked with path-traversal / link / device-file protection; file count vs manifest.
  4. secrets.tar.enc decrypted (needs the passphrase); restored Fernet key fingerprint equals the
     manifest's, and that key decrypts every encrypted row in the restored portal.db.
  5. postgres_identity.dump read with `pg_restore --list` and per-table COPY row counts compared to the
     manifest. It is never loaded into a live server — the exact pg_restore command is printed instead.

Safety: refuses any target that is, contains, or sits inside the live portal's data/ (or any live store
directory, or the repo root) unless --i-understand-this-overwrites-live-data is given. That flag exists
for a real disaster recovery with the portal STOPPED; it is never used by tests or routine drills.
Refuses a non-empty target directory.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup_portal_data import (  # noqa: E402
    DEFAULT_PASSPHRASE_ENV, ROOT, STORE_DIRS, decrypt_blob, fingerprint, sha256_file,
    sqlite_integrity, sqlite_table_counts,
)

LIVE_OVERRIDE_FLAG = "--i-understand-this-overwrites-live-data"


class RestoreError(Exception):
    pass


def check_target_safe(target: Path, live_root: Path, allow_live: bool) -> None:
    t = target.resolve()
    live_root = live_root.resolve()
    protected = [live_root] + [(live_root / d).resolve() for d in STORE_DIRS]
    for p in protected:
        # The repo root itself, or any live store directory or anything inside one.
        overlaps = t == p if p == live_root else (t == p or p in t.parents)
        if overlaps:
            if not allow_live:
                raise RestoreError("Refusing to restore into %s: it overlaps the live portal (%s). Restore into a "
                                   "separate directory, or pass %s with the portal STOPPED." % (t, p, LIVE_OVERRIDE_FLAG))
    if t.exists() and any(t.iterdir()) and not allow_live:
        raise RestoreError("Refusing to restore into non-empty directory %s" % t)


def _safe_members(tar: tarfile.TarFile, dest: Path) -> List[tarfile.TarInfo]:
    dest = dest.resolve()
    out = []
    for m in tar.getmembers():
        if not (m.isfile() or m.isdir()):
            raise RestoreError("archive member %r is a link/device — refusing" % m.name)
        p = (dest / m.name).resolve()
        if m.name.startswith("/") or (p != dest and dest not in p.parents):
            raise RestoreError("archive member %r escapes the target — refusing" % m.name)
        out.append(m)
    return out


def verify_checksums(backup: Path, manifest: Dict) -> List[str]:
    errors = []
    for rel, info in manifest["artifacts"].items():
        p = backup / rel
        if not p.is_file():
            errors.append("missing artifact %s" % rel)
            continue
        if p.stat().st_size != info["bytes"]:
            errors.append("size mismatch %s" % rel)
        elif sha256_file(p) != info["sha256"]:
            errors.append("sha256 mismatch %s" % rel)
    return errors


def pg_dump_counts(dump: Path) -> Optional[Dict[str, int]]:
    """Exact per-table row counts read straight from a custom-format dump (no server needed)."""
    pg_restore = shutil.which("pg_restore")
    if not pg_restore:
        return None
    r = subprocess.run([pg_restore, "--data-only", "-f", "-", str(dump)], capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise RestoreError("pg_restore could not read the dump: %s" % r.stderr.strip()[:300])
    counts: Dict[str, int] = {}
    current = None
    for line in r.stdout.splitlines():
        if current is None:
            if line.startswith("COPY ") and line.rstrip().endswith("FROM stdin;"):
                name = line.split()[1].split("(")[0]
                current = name.split(".", 1)[-1].strip('"')
                counts[current] = 0
        elif line == "\\.":
            current = None
        else:
            counts[current] += 1
    return counts


def run_restore(backup: Path, target: Path, passphrase: Optional[str], live_root: Path = ROOT,
                allow_live: bool = False) -> Dict:
    t0 = time.monotonic()
    backup = backup.resolve()
    manifest = json.loads((backup / "manifest.json").read_text())
    check_target_safe(target, live_root, allow_live)
    target.mkdir(parents=True, exist_ok=True)
    os.chmod(str(target), 0o700)
    report: Dict = {"backup": str(backup), "target": str(target.resolve()), "checks": {}, "errors": [],
                    "warnings": [], "timings_seconds": {}}

    t = time.monotonic()
    errs = verify_checksums(backup, manifest)
    report["checks"]["checksums"] = {"artifacts": len(manifest["artifacts"]), "ok": not errs}
    report["timings_seconds"]["checksums"] = round(time.monotonic() - t, 2)
    if errs:
        report["errors"].extend(errs)
        return report  # never unpack a backup that fails its own checksums

    encrypted_full = bool(manifest.get("encrypted_full_backup"))
    if encrypted_full and not passphrase:
        report["errors"].append("backup was made with --encrypt-all but no passphrase was supplied — "
                                "cannot decrypt the SQLite copies, stores.tar.gz or the Postgres dump")
        report["ok"] = False
        return report

    # SQLite
    t = time.monotonic()
    sq = {}
    for rel, info in manifest.get("sqlite", {}).items():
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        src = backup / "sqlite" / rel
        if info.get("encrypted"):
            src = src.with_name(src.name + ".enc")
            dst.write_bytes(decrypt_blob(src.read_bytes(), passphrase))
        else:
            shutil.copy2(str(src), str(dst))
        os.chmod(str(dst), 0o600)
        conn = sqlite3.connect(str(dst))
        try:
            integ = sqlite_integrity(conn)
            counts = sqlite_table_counts(conn)
        finally:
            conn.close()
        mism = {k: (v, counts.get(k)) for k, v in info["row_counts"].items() if counts.get(k) != v}
        sq[rel] = {"integrity_check": integ, "tables": len(counts), "rows": sum(counts.values()),
                   "row_count_mismatches": mism}
        if integ != "ok":
            if integ == info.get("integrity_check"):
                # Faithful copy of a source that was already damaged when backed up: the restore did its
                # job, but the data needs repair — surfaced, never hidden.
                report["warnings"].append("%s restored faithfully but was already damaged at backup time: %s"
                                          % (rel, integ))
            else:
                report["errors"].append("integrity_check failed for %s: %s" % (rel, integ))
        if mism or set(counts) != set(info["row_counts"]):
            report["errors"].append("row counts differ from manifest for %s" % rel)
    report["checks"]["sqlite"] = sq
    report["timings_seconds"]["sqlite"] = round(time.monotonic() - t, 2)

    # Plain stores
    t = time.monotonic()
    stores_info = manifest.get("stores", {})
    tar_rel = stores_info.get("artifact") or ("stores.tar.gz" if (backup / "stores.tar.gz").exists() else "stores.tar")
    if stores_info.get("encrypted"):
        import io as _io
        tar_bytes = decrypt_blob((backup / tar_rel).read_bytes(), passphrase)
        tar_ctx = tarfile.open(fileobj=_io.BytesIO(tar_bytes))
    else:
        tar_ctx = tarfile.open(str(backup / tar_rel))
    with tar_ctx as tar:
        members = _safe_members(tar, target)
        tar.extractall(str(target), members=members)
    nfiles = sum(1 for m in members if m.isfile())
    expected = manifest.get("stores", {}).get("file_count")
    report["checks"]["stores"] = {"files": nfiles, "expected": expected, "ok": nfiles == expected}
    if nfiles != expected:
        report["errors"].append("stores file count %s != manifest %s" % (nfiles, expected))
    report["timings_seconds"]["stores"] = round(time.monotonic() - t, 2)

    # Secrets
    sec = backup / "secrets.tar.enc"
    if sec.exists():
        if not passphrase:
            report["checks"]["secrets"] = {"ok": False, "reason": "no passphrase supplied — secrets not restored"}
            report["errors"].append("secrets bundle present but no passphrase supplied")
        else:
            import io
            try:
                plain = decrypt_blob(sec.read_bytes(), passphrase)
            except Exception as _err:
                raise RestoreError("could not decrypt secrets.tar.enc (wrong passphrase or corrupted bundle)") from _err
            with tarfile.open(fileobj=io.BytesIO(plain)) as tar:
                members = _safe_members(tar, target)
                tar.extractall(str(target), members=members)
                for m in members:
                    p = target / m.name
                    os.chmod(str(p), 0o700 if m.isdir() else 0o600)
            res = {"restored": [m.name for m in members if m.isfile()], "ok": True}
            fk = target / "data" / ".fernet_key"
            if fk.exists() and manifest.get("fernet_key_fingerprint"):
                res["fernet_fingerprint_match"] = fingerprint(fk.read_bytes()) == manifest["fernet_key_fingerprint"]
                if not res["fernet_fingerprint_match"]:
                    report["errors"].append("restored Fernet key fingerprint differs from manifest")
                res["encrypted_rows_decrypt"] = _check_fernet_rows(fk.read_bytes(), target / "data" / "portal.db")
                if res["encrypted_rows_decrypt"].get("failed"):
                    report["errors"].append("restored Fernet key cannot decrypt %d stored secret(s)"
                                            % res["encrypted_rows_decrypt"]["failed"])
            res["ok"] = not any("Fernet" in e for e in report["errors"])
            report["checks"]["secrets"] = res
    else:
        report["checks"]["secrets"] = {"ok": None, "reason": "backup was taken with --no-secrets"}

    # PostgreSQL
    pg = manifest.get("postgres", {})
    dump = backup / "postgres_identity.dump"
    dump_enc = backup / "postgres_identity.dump.enc"
    if pg.get("status") == "ok" and pg.get("encrypted") and dump_enc.exists():
        dump = target / "postgres_identity.dump"
        dump.write_bytes(decrypt_blob(dump_enc.read_bytes(), passphrase))
        os.chmod(str(dump), 0o600)
    if pg.get("status") == "ok" and dump.exists():
        counts = pg_dump_counts(dump)
        if counts is None:
            report["checks"]["postgres"] = {"ok": None, "reason": "pg_restore not on PATH — dump checksum verified only"}
        else:
            expected_pg = pg.get("row_counts") or {}
            mism = {k: (v, counts.get(k)) for k, v in expected_pg.items() if counts.get(k) != v}
            report["checks"]["postgres"] = {"tables": len(counts), "rows": sum(counts.values()),
                                            "row_count_mismatches": mism, "ok": not mism,
                                            "load_command": "pg_restore --clean --if-exists --no-owner -d <TARGET_DB> %s" % dump}
            if mism:
                report["errors"].append("postgres row counts differ from manifest: %s" % sorted(mism))
    else:
        report["checks"]["postgres"] = {"ok": None, "reason": pg.get("reason", "not in backup")}

    report["timings_seconds"]["total"] = round(time.monotonic() - t0, 2)
    report["ok"] = not report["errors"]
    (target / "restore_report.json").write_text(json.dumps(report, indent=2, sort_keys=True))
    return report


def _check_fernet_rows(key: bytes, db: Path) -> Dict:
    """Decrypt every encrypted column with the restored key; report counts only, never values."""
    if not db.exists():
        return {"checked": 0, "note": "no portal.db restored"}
    from cryptography.fernet import Fernet, InvalidToken
    f = Fernet(key.strip())
    cols = [("platform_api_keys", "encrypted_key"), ("webhook_sources", "secret_encrypted"),
            ("studio_secrets", "value_enc")]
    checked = failed = 0
    conn = sqlite3.connect(str(db))
    try:
        for table, col in cols:
            try:
                rows = conn.execute('SELECT "%s" FROM "%s" WHERE "%s" IS NOT NULL AND "%s" != \'\'' % (col, table, col, col)).fetchall()
            except sqlite3.OperationalError:
                continue
            for (val,) in rows:
                checked += 1
                try:
                    f.decrypt(val.encode() if isinstance(val, str) else val)
                except (InvalidToken, ValueError, TypeError):
                    failed += 1
    finally:
        conn.close()
    return {"checked": checked, "failed": failed}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Restore a QAVA backup into a separate directory and verify it.")
    ap.add_argument("--backup", required=True, help="a qava-backup-<UTC> directory")
    ap.add_argument("--target", required=True, help="empty/new directory to restore into (NOT the live data/)")
    ap.add_argument("--passphrase-env", default=DEFAULT_PASSPHRASE_ENV)
    ap.add_argument("--live-root", default=str(ROOT), help=argparse.SUPPRESS)
    ap.add_argument(LIVE_OVERRIDE_FLAG, dest="allow_live", action="store_true",
                    help="disaster recovery only, portal stopped: allow restoring over the live portal")
    args = ap.parse_args(argv)
    try:
        r = run_restore(Path(args.backup), Path(args.target), os.environ.get(args.passphrase_env),
                        live_root=Path(args.live_root), allow_live=args.allow_live)
    except RestoreError as e:
        print("RESTORE REFUSED/FAILED: %s" % e, file=sys.stderr)
        return 2
    print("Restored into %s in %.1fs" % (r["target"], r["timings_seconds"].get("total", 0)))
    for name, c in r["checks"].items():
        if name == "sqlite":
            for rel, i in c.items():
                print("  sqlite %-45s integrity=%s tables=%d rows=%d mismatches=%d" % (
                    rel, i["integrity_check"], i["tables"], i["rows"], len(i["row_count_mismatches"])))
        else:
            print("  %-9s %s" % (name, json.dumps({k: v for k, v in c.items() if k not in ("restored",)})))
    for w in r.get("warnings", []):
        print("  WARNING: %s" % w)
    for e in r["errors"]:
        print("  ERROR: %s" % e)
    print("RESULT: %s" % ("PASS" if r.get("ok") else "FAIL"))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
