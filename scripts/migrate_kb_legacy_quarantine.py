#!/usr/bin/env python3
"""
G1-1 Step 1 migration: migrate_kb_legacy_quarantine.py

Patches all existing KB JSON files (knowledge_base/{test_generation,
impact_analysis,video_analysis,training}/*.json) with the tenant-scope
fields introduced for cross-tenant isolation (see
.claude/plans/toasty-kindling-tower.md and the approved
G1-1_architecture_decision_v3.md).

New fields added (if missing):
  project_id          ← None (no existing entry carries real project
                         provenance — confirmed zero matches for
                         "project_id"/"org_id" across all 1373 legacy files
                         during the G1-1 audit)
  scope_level         ← "project" (never promoted automatically)
  knowledge_tier       ← "private"
  provenance_status    ← "quarantined" — fail-closed: every legacy entry
                         is excluded from all read-time retrieval
                         (core/knowledge_base.py::_entry_in_scope /
                         _row_in_scope) until a human explicitly
                         reclassifies it as "resolved" via a separate,
                         deliberate action (not this script).

Only the JSON entry files are migrated here. The corresponding kb_tc_index
SQL rows already default to kb_provenance_status='quarantined' via the
ALTER TABLE column default added in core/database.py::init_kb_index() —
no separate backfill is needed for that table.

Safe to re-run: skips files that already have all four fields (idempotent).

Usage:
    python3 scripts/migrate_kb_legacy_quarantine.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
KB_ROOT = ROOT / "knowledge_base"
SUBDIRS = ["test_generation", "impact_analysis", "video_analysis", "training"]
NEW_FIELDS = {"project_id", "scope_level", "knowledge_tier", "provenance_status"}


def patch(path: Path, dry_run: bool) -> bool:
    """Patch a single KB JSON file. Returns True if modified."""
    try:
        data = json.loads(path.read_text())
    except Exception as e:
        print(f"  [WARN] SKIP {path.name}: {e}", file=sys.stderr)
        return False

    if NEW_FIELDS.issubset(data.keys()):
        return False  # already patched

    data.setdefault("project_id", None)
    data.setdefault("scope_level", "project")
    data.setdefault("knowledge_tier", "private")
    data.setdefault("provenance_status", "quarantined")

    if not dry_run:
        path.write_text(json.dumps(data, indent=2, default=str))
    return True


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Quarantine all legacy KB JSON entries (G1-1 Step 1 containment)"
    )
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
                    print(f"  [{action}] {subdir}/{f.name} -> provenance_status=quarantined")
                else:
                    skipped += 1
            except Exception as e:
                errors += 1
                print(f"  [ERR] {subdir}/{f.name}: {e}", file=sys.stderr)

    mode = " (DRY RUN)" if args.dry_run else ""
    print(f"\n{'-' * 55}")
    print(f"G1-1 Step 1 legacy quarantine migration complete{mode}")
    print(f"  Total files   : {total}")
    print(f"  Quarantined   : {patched}")
    print(f"  Already OK    : {skipped}")
    print(f"  Errors        : {errors}")
    if args.dry_run and patched:
        print("\nRe-run without --dry-run to apply changes.")


if __name__ == "__main__":
    main()
