#!/usr/bin/env python3
"""
Backfill migration: backfill_taxonomy_l3.py

Tags every test case in every live test_generation/ KB entry with the L3
taxonomy process(es) it covers (data/oracle_taxonomy.json), via
core.knowledge_service.resolve_taxonomy_l3(). New entries get this tag
automatically going forward (core/knowledge_base.py::_tag_taxonomy_l3, called
from _build_tg_entry) — this script is the one-off catch-up for entries that
existed before that wiring landed.

Safe to re-run: a test case with a non-empty "taxonomy_l3" list is skipped.

Usage:
    python3 scripts/backfill_taxonomy_l3.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core.knowledge_service import resolve_taxonomy_l3  # noqa: E402

ROOT = Path(__file__).parent.parent
SUBDIR_TG = ROOT / "knowledge_base" / "test_generation"


def _probe_text(tc: dict) -> str:
    return " ".join(filter(None, [
        tc.get("tc_name", ""), tc.get("l2_process", ""), tc.get("process_name", ""),
    ]))


def patch(path: Path, dry_run: bool) -> int:
    """Patch a single KB JSON file's test cases in place. Returns count of
    test cases newly tagged (0 if the file was already fully tagged or had
    no matches)."""
    try:
        data = json.loads(path.read_text())
    except Exception as e:
        print(f"  ⚠ SKIP {path.name}: {e}", file=sys.stderr)
        return 0

    tagged = 0
    for tc in data.get("test_cases", []):
        if tc.get("taxonomy_l3"):
            continue
        hits = resolve_taxonomy_l3(_probe_text(tc), limit=2)
        l3_tags = [f"{h['pillar']} > {h['l1']} > {h['l2']} > {h['l3']}" for h in hits]
        tc["taxonomy_l3"] = l3_tags
        if l3_tags:
            tagged += 1

    if tagged and not dry_run:
        path.write_text(json.dumps(data, indent=2, default=str))
    return tagged


def main() -> None:
    ap = argparse.ArgumentParser(description="Backfill taxonomy_l3 tags onto existing KB test cases")
    ap.add_argument("--dry-run", action="store_true", help="Preview changes without writing")
    args = ap.parse_args()

    if not SUBDIR_TG.exists():
        print(f"No {SUBDIR_TG} directory found — nothing to do.")
        return

    total_files = total_tagged = 0
    for f in sorted(SUBDIR_TG.glob("*.json")):
        total_files += 1
        try:
            tagged = patch(f, args.dry_run)
            if tagged:
                total_tagged += tagged
                action = "DRY" if args.dry_run else "OK"
                print(f"  [{action}] {f.name}: {tagged} test case(s) tagged")
        except Exception as e:
            print(f"  [ERR] {f.name}: {e}", file=sys.stderr)

    mode = " (DRY RUN)" if args.dry_run else ""
    print(f"\n{'─'*55}")
    print(f"Backfill complete{mode}")
    print(f"  KB files scanned      : {total_files}")
    print(f"  Test cases newly tagged: {total_tagged}")
    if args.dry_run and total_tagged:
        print("\nRe-run without --dry-run to apply changes.")


if __name__ == "__main__":
    main()
