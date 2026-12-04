#!/usr/bin/env python3
"""Refresh bundle hashes in data/oracle_knowledge/knowledge_manifest.json from a knowledge root (default: this checkout).

Usage: build_knowledge_manifest.py [--root DIR] [--check]
Datasets absent under the root keep their recorded hash. --check exits 1 when a present dataset differs or the manifest is invalid.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import knowledge_assets as ka  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ka.ROOT))
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    manifest = ka.load_manifest()
    problems = ka.validate_manifest(manifest)
    store = ka.LocalFilesystemStore(Path(a.root))
    drift = []
    for d in manifest["datasets"]:
        if not store.exists(d["path"]):
            print(f"absent  {d['id']}")
            continue
        h = ka.bundle_hash(store, d)
        if d.get("bundle", {}).get("sha256") != h["sha256"]:
            drift.append(d["id"])
        d["bundle"] = h
        print(f"hashed  {d['id']}: {h['files']} files {h['sha256'][:12]}")
    for p in problems:
        print("PROBLEM", p)
    if a.check:
        return 1 if (drift or problems) else 0
    ka.MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
