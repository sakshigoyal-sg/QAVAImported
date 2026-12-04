#!/usr/bin/env python3
"""Encrypted backup and verified restore of Oracle knowledge datasets (A1.3).

Reuses the qava-secrets-v1 envelope of backup_portal_data.py. The bundle holds the datasets named by the knowledge manifest that
are present under the root (by default only `controlled` ones, the single local copies), plus the manifest hashes at backup time.
Restore unpacks to a staging directory, verifies every dataset hash against the bundle's manifest, and only then swaps it into the
target root (the previous copy is kept aside). A mismatch fails the restore and changes nothing.

  backup_knowledge_assets.py backup  --out DIR [--root DIR] [--include-shipped]   (passphrase from QAVA_BACKUP_PASSPHRASE)
  backup_knowledge_assets.py restore --bundle FILE --target DIR
  backup_knowledge_assets.py verify  --bundle FILE
Restricted datasets stay under the non-distribution posture: the bundle is for the owner's own recovery, never for publication.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import io
import json
import os
import shutil
import sys
import tarfile
from pathlib import Path
from typing import Any, Dict, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backup_portal_data import decrypt_blob, encrypt_blob, write_private  # noqa: E402
from core import knowledge_assets as ka  # noqa: E402

BUNDLE_FORMAT = "qava-knowledge-bundle-v1"


class RestoreError(RuntimeError):
    pass


def create_bundle(root: Path, out_dir: Path, passphrase: str, manifest: Optional[Dict[str, Any]] = None, include_shipped: bool = False) -> Path:
    manifest = manifest or ka.load_manifest()
    store = ka.LocalFilesystemStore(root)
    chosen, entries = [], []
    for d in manifest["datasets"]:
        if d.get("distribution") != "controlled" and not include_shipped:
            continue
        if not store.exists(d["path"]):
            continue
        h = ka.bundle_hash(store, d)
        chosen.append({**d, "bundle": h})
        entries += store.list_files(d["path"])
    if not chosen:
        raise RestoreError("no datasets to back up under this root")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        meta = json.dumps({"format": BUNDLE_FORMAT, "created": _dt.datetime.now(_dt.timezone.utc).isoformat(), "datasets": chosen}, indent=2).encode()
        ti = tarfile.TarInfo("BUNDLE.json")
        ti.size = len(meta)
        tar.addfile(ti, io.BytesIO(meta))
        for rel in sorted(set(entries)):
            tar.add(str(root / rel), arcname="data/" + rel, recursive=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(out_dir, 0o700)
    dest = out_dir / f"qava-knowledge-{_dt.datetime.now(_dt.timezone.utc):%Y%m%dT%H%M%SZ}.bundle.enc"
    write_private(dest, encrypt_blob(buf.getvalue(), passphrase))
    return dest


def _extract(bundle: Path, passphrase: str, staging: Path) -> Dict[str, Any]:
    try:
        raw = decrypt_blob(bundle.read_bytes(), passphrase)
    except Exception as exc:  # wrong passphrase or damaged bundle
        raise RestoreError(f"cannot decrypt bundle: {type(exc).__name__}") from exc
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        for m in tar.getmembers():
            n = m.name
            if n.startswith("/") or ".." in n.split("/") or not (n == "BUNDLE.json" or n.startswith("data/")) or not (m.isfile() or m.isdir()):
                raise RestoreError(f"unsafe or unexpected archive member {n!r}")
        tar.extractall(staging, filter="data")  # members validated above; the "data" filter also blocks links and special files
    meta = json.loads((staging / "BUNDLE.json").read_text(encoding="utf-8"))
    if meta.get("format") != BUNDLE_FORMAT:
        raise RestoreError("not a qava knowledge bundle")
    return meta


def _verify_staged(meta: Dict[str, Any], staging: Path) -> None:
    store = ka.LocalFilesystemStore(staging / "data")
    for d in meta["datasets"]:
        got = ka.bundle_hash(store, d)
        if got["sha256"] != d["bundle"]["sha256"]:
            raise RestoreError(f"dataset {d['id']} does not match its recorded hash after unpack")


def verify_bundle(bundle: Path, passphrase: str, tmp: Path) -> Dict[str, Any]:
    staging = tmp / "verify"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        meta = _extract(bundle, passphrase, staging)
        _verify_staged(meta, staging)
        return {"datasets": [d["id"] for d in meta["datasets"]], "files": sum(d["bundle"]["files"] for d in meta["datasets"])}
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def restore_bundle(bundle: Path, passphrase: str, target: Path) -> Dict[str, Any]:
    target.mkdir(parents=True, exist_ok=True)
    staging = target / f".knowledge-restore-{os.getpid()}"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    moved = []
    try:
        meta = _extract(bundle, passphrase, staging)
        _verify_staged(meta, staging)  # nothing in target changes before this passes
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S")
        for d in meta["datasets"]:
            rel = d["path"].rstrip("/")
            src, dst = staging / "data" / rel, target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                aside = dst.with_name(dst.name + f".pre-restore-{stamp}")
                os.replace(dst, aside)
                moved.append((dst, aside))
            os.replace(src, dst)
        return {"restored": [d["id"] for d in meta["datasets"]], "kept_aside": [str(a) for _, a in moved]}
    except Exception:
        for dst, aside in moved:  # roll back so a failed restore leaves the previous copy in place
            if dst.exists():
                shutil.rmtree(dst, ignore_errors=True) if dst.is_dir() else dst.unlink()
            os.replace(aside, dst)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--out", required=True)
    b.add_argument("--root", default=str(ka.ROOT))
    b.add_argument("--include-shipped", action="store_true")
    r = sub.add_parser("restore")
    r.add_argument("--bundle", required=True)
    r.add_argument("--target", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--bundle", required=True)
    a = ap.parse_args(argv)
    pw = os.environ.get("QAVA_BACKUP_PASSPHRASE", "")
    if not pw:
        print("QAVA_BACKUP_PASSPHRASE is required", file=sys.stderr)
        return 2
    try:
        if a.cmd == "backup":
            print(create_bundle(Path(a.root), Path(a.out), pw, include_shipped=a.include_shipped))
        elif a.cmd == "restore":
            print(json.dumps(restore_bundle(Path(a.bundle), pw, Path(a.target))))
        else:
            import tempfile
            with tempfile.TemporaryDirectory() as t:
                print(json.dumps(verify_bundle(Path(a.bundle), pw, Path(t))))
    except RestoreError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
