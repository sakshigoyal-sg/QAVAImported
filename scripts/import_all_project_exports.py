#!/usr/bin/env python3
"""Import every bundle in data/project_exports/ with scripts/import_project.py.

Written for CI deploy jobs so the loop over files needs no shell-specific
syntax (the production and demo runners do not share a shell). Each bundle
is imported in its own process, so one bad file never stops the others.
Import is idempotent (see import_project.py), so running this on every
deploy only ever adds rows that are missing.

Exits 0 even when a bundle fails: a data problem must never block an app
deploy. Failures are printed so they show up in the job log.

Usage:
    python3 scripts/import_all_project_exports.py
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
EXPORTS = ROOT / "data" / "project_exports"


def main() -> int:
    bundles = sorted(EXPORTS.glob("*.json")) if EXPORTS.is_dir() else []
    if not bundles:
        print(f"No project exports in {EXPORTS}, nothing to import.")
        return 0
    for bundle in bundles:
        print(f"Importing {bundle.name}...", flush=True)
        rc = subprocess.call([sys.executable, str(ROOT / "scripts" / "import_project.py"),
                              "--file", str(bundle)], cwd=str(ROOT))
        if rc != 0:
            print(f"WARNING: import failed for {bundle.name} (exit {rc}), continuing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
