#!/usr/bin/env python3
"""
P1 Migration: add_kb_metadata.py
Patches all existing KB JSON files with the new P1 metadata fields.

New fields added (if missing):
  oracle_version      ← copied from meta.oracle_release
  confidence          ← 0.8 (conservative default)
  verified_by_human   ← False
  expires_at          ← created_at + 90 days
  usage_count         ← 0

Safe to re-run: skips files that already have all fields.

Usage:
    python3 scripts/add_kb_metadata.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).parent.parent
KB_ROOT = ROOT / "knowledge_base"
SUBDIRS = ["impact_analysis", "test_generation", "video_analysis"]
TTL_DAYS = 90
NEW_FIELDS = {"oracle_version", "confidence", "verified_by_human", "expires_at", "usage_count"}


def _parse_dt(s: str) -> datetime:
    """Parse ISO datetime string, fallback to now."""
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return datetime.now(timezone.utc)


def patch(path: Path, dry_run: bool) -> bool:
    """Patch a single KB JSON file. Returns True if modified."""
    try:
        data = json.loads(path.read_text())
    except Exception as e:
        print(f"  ⚠ SKIP {path.name}: {e}", file=sys.stderr)
        return False

    if NEW_FIELDS.issubset(data.keys()):
        return False  # already patched

    created_at = _parse_dt(data.get("created_at", ""))
    expires_at = (created_at + timedelta(days=TTL_DAYS)).isoformat()
    release = data.get("meta", {}).get("oracle_release", "") or data.get("oracle_version", "")

    data.setdefault("oracle_version", release)
    data.setdefault("confidence", 0.8)
    data.setdefault("verified_by_human", False)
    data.setdefault("expires_at", expires_at)
    data.setdefault("usage_count", 0)

    if not dry_run:
        path.write_text(json.dumps(data, indent=2, default=str))
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description="Add P1 metadata fields to all KB JSON files")
    ap.add_argument("--dry-run", action="store_true", help="Preview changes without writing")
    args = ap.parse_args()

    total = patched = skipped = errors = 0
    for subdir in SUBDIRS:
        p = KB_ROOT / subdir
        if not p.exists():
            continue
        for f in sorted(p.glob("*.json")):
            total += 1
            try:
                changed = patch(f, args.dry_run)
                if changed:
                    patched += 1
                    action = "DRY" if args.dry_run else "OK"
                    print(f"  [{action}] {subdir}/{f.name}")
                else:
                    skipped += 1
            except Exception as e:
                errors += 1
                print(f"  [ERR] {subdir}/{f.name}: {e}", file=sys.stderr)

    mode = " (DRY RUN)" if args.dry_run else ""
    print(f"\n{'─'*55}")
    print(f"Migration complete{mode}")
    print(f"  Total files : {total}")
    print(f"  Patched     : {patched}")
    print(f"  Already OK  : {skipped}")
    print(f"  Errors      : {errors}")
    if args.dry_run and patched:
        print("\nRe-run without --dry-run to apply changes.")


if __name__ == "__main__":
    main()
