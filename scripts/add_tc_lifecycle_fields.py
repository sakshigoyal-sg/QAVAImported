#!/usr/bin/env python3
"""
Test-Case KB Remediation — Phase 0 migration: add_tc_lifecycle_fields.py

Patches every test case in knowledge_base/test_generation/*.json with:
  tc_id            ← globally-unique ID, assigned only where missing or
                      colliding with another file's tc_id. Existing tc_ids
                      were assigned as f"{module_prefix}-{i:03d}" and collide
                      across files sharing a module prefix — this migration
                      fixes that by re-keying collisions to f"{kb_id[:8]}-{i:03d}".
  lifecycle_status ← "Generated" (default) if missing. Values used across the
                      remediation plan: Generated, Needs Review, Source
                      Verified, Redwood Verified, Execution Verified, Retired.

Safe to re-run: a second pass makes zero changes (idempotent).
Baseline protection: knowledge_base/ is already git-committed — commit before
running this for real so the pre-migration state is a normal git revert away.

Usage:
    python3 scripts/add_tc_lifecycle_fields.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).parent.parent
TC_DIR = ROOT / "knowledge_base" / "test_generation"

LIFECYCLE_STATUSES = [
    "Generated", "Needs Review", "Source Verified",
    "Redwood Verified", "Execution Verified", "Retired",
]
DEFAULT_STATUS = "Generated"


def _find_collisions(files: List[Path]) -> Dict[str, List[str]]:
    """First pass: map every existing tc_id to the kb_ids that use it.
    A tc_id used by more than one kb_id is a collision that must be re-keyed."""
    tc_id_to_kb_ids: Dict[str, List[str]] = {}
    for path in files:
        try:
            data = json.loads(path.read_text())
        except Exception:
            continue
        kb_id = data.get("kb_id", path.stem)
        for tc in data.get("test_cases", []):
            tc_id = tc.get("tc_id")
            if tc_id:
                tc_id_to_kb_ids.setdefault(tc_id, [])
                if kb_id not in tc_id_to_kb_ids[tc_id]:
                    tc_id_to_kb_ids[tc_id].append(kb_id)
    return {tc_id: kb_ids for tc_id, kb_ids in tc_id_to_kb_ids.items() if len(kb_ids) > 1}


def patch(path: Path, colliding_tc_ids: set, dry_run: bool) -> Dict[str, int]:
    """Patch a single KB file. Returns counts of what changed."""
    counts = {"tc_id_assigned": 0, "tc_id_rekeyed": 0, "lifecycle_added": 0}
    try:
        data = json.loads(path.read_text())
    except Exception as e:
        print(f"  ⚠ SKIP {path.name}: {e}", file=sys.stderr)
        return counts

    kb_id = data.get("kb_id", path.stem)
    tcs = data.get("test_cases", [])
    changed = False

    for i, tc in enumerate(tcs, 1):
        tc_id = tc.get("tc_id")
        if not tc_id:
            tc["tc_id"] = f"{kb_id[:8]}-{i:03d}"
            counts["tc_id_assigned"] += 1
            changed = True
        elif tc_id in colliding_tc_ids:
            tc["tc_id"] = f"{kb_id[:8]}-{i:03d}"
            counts["tc_id_rekeyed"] += 1
            changed = True

        if "lifecycle_status" not in tc:
            tc["lifecycle_status"] = DEFAULT_STATUS
            counts["lifecycle_added"] += 1
            changed = True

    if changed and not dry_run:
        path.write_text(json.dumps(data, indent=2, default=str))

    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="Preview changes without writing")
    args = ap.parse_args()

    if not TC_DIR.exists():
        print(f"ERROR: {TC_DIR} does not exist", file=sys.stderr)
        sys.exit(1)

    files = sorted(TC_DIR.glob("*.json"))
    print(f"Scanning {len(files)} files for tc_id collisions...")
    collisions = _find_collisions(files)
    colliding_tc_ids = set(collisions.keys())
    if collisions:
        print(f"  Found {len(collisions)} colliding tc_id values across {sum(len(v) for v in collisions.values())} files")
    else:
        print("  No collisions found")

    totals = {"tc_id_assigned": 0, "tc_id_rekeyed": 0, "lifecycle_added": 0}
    files_changed = 0
    errors = 0

    for f in files:
        try:
            counts = patch(f, colliding_tc_ids, args.dry_run)
        except Exception as e:
            errors += 1
            print(f"  [ERR] {f.name}: {e}", file=sys.stderr)
            continue
        file_changed = any(counts.values())
        if file_changed:
            files_changed += 1
            action = "DRY" if args.dry_run else "OK"
            print(f"  [{action}] {f.name}: +{counts['tc_id_assigned']} tc_id, "
                  f"~{counts['tc_id_rekeyed']} rekeyed, +{counts['lifecycle_added']} lifecycle_status")
        for k in totals:
            totals[k] += counts[k]

    mode = " (DRY RUN)" if args.dry_run else ""
    print(f"\n{'─'*55}")
    print(f"Migration complete{mode}")
    print(f"  Total files          : {len(files)}")
    print(f"  Files changed        : {files_changed}")
    print(f"  tc_id assigned       : {totals['tc_id_assigned']}")
    print(f"  tc_id rekeyed        : {totals['tc_id_rekeyed']}")
    print(f"  lifecycle_status added: {totals['lifecycle_added']}")
    print(f"  Errors               : {errors}")
    if args.dry_run and files_changed:
        print("\nRe-run without --dry-run to apply changes.")


if __name__ == "__main__":
    main()
