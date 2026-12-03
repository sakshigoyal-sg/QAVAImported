#!/usr/bin/env python3
"""OPS-032: find and (optionally) fix world/group-readable store files created
before app.py started setting a strict umask (0o077) at process start.

    .venv/bin/python3 scripts/fix_store_permissions.py              # dry run, prints a report
    .venv/bin/python3 scripts/fix_store_permissions.py --apply       # actually chmod

Covers exactly the store locations the portal creates (data/, chroma_db/,
data/fscr_tokens/, agent_memory/, outputs/, logs/, knowledge_base/) and the
Fusion Test Studio DB when FUSION_STUDIO_DB points outside the repo. Target
modes: 0600 for files, 0700 for directories. Never touches anything outside
these directories, never deletes or moves anything, and a dry run (the
default) makes no filesystem changes at all.
"""
from __future__ import annotations

import argparse
import os
import stat
import sys
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parent.parent

FILE_MODE = 0o600
DIR_MODE = 0o700

STORE_DIRS = ["data", "chroma_db", "agent_memory", "outputs", "uploads", "logs", "knowledge_base"]
EXCLUDE_NAMES = {".DS_Store", "__pycache__"}


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _too_open(path: Path, target: int) -> bool:
    """True if `path` grants any permission bit beyond `target` to group/other."""
    current = _mode(path)
    # Anything the target forbids (group/other read/write/execute) that current grants.
    extra = current & ~target & 0o077
    return extra != 0


def scan(root: Path, store_dirs: List[str], extra_paths: List[Path]) -> List[Tuple[Path, int, int]]:
    """Returns [(path, current_mode, target_mode), ...] for every path that is
    more permissive than its target."""
    findings: List[Tuple[Path, int, int]] = []
    seen = set()

    def _visit(p: Path, target: int):
        if p in seen or not p.exists() or p.is_symlink():
            return
        seen.add(p)
        if _too_open(p, target):
            findings.append((p, _mode(p), target))

    for d in store_dirs:
        base = root / d
        if not base.is_dir():
            continue
        _visit(base, DIR_MODE)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [n for n in sorted(dirnames) if n not in EXCLUDE_NAMES]
            dp = Path(dirpath)
            for dn in dirnames:
                _visit(dp / dn, DIR_MODE)
            for fn in sorted(filenames):
                if fn in EXCLUDE_NAMES:
                    continue
                _visit(dp / fn, FILE_MODE)

    for p in extra_paths:
        if p.exists() and not p.is_symlink():
            if root in p.resolve().parents or p.resolve() == root:
                continue  # already covered by the walk above
            _visit(p, FILE_MODE if p.is_file() else DIR_MODE)

    return findings


def apply_fixes(findings: List[Tuple[Path, int, int]]) -> List[Tuple[Path, str]]:
    errors = []
    for path, _current, target in findings:
        try:
            os.chmod(str(path), target)
        except OSError as exc:
            errors.append((path, str(exc)))
    return errors


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=str(ROOT), help="portal root to scan (default: this repo)")
    ap.add_argument("--apply", action="store_true", help="actually chmod; default is dry-run (report only)")
    args = ap.parse_args(argv)

    root = Path(args.root)
    extra_paths = []
    studio_db = os.environ.get("FUSION_STUDIO_DB", "").strip()
    if studio_db:
        extra_paths.append(Path(studio_db))

    findings = scan(root, STORE_DIRS, extra_paths)
    if not findings:
        print("No overly-permissive store files found under %s." % root)
        return 0

    print("%d path(s) more permissive than their target mode:" % len(findings))
    for path, current, target in findings:
        kind = "dir " if path.is_dir() else "file"
        print("  %s %-60s %04o -> %04o" % (kind, path.relative_to(root) if root in path.parents else path,
                                            current, target))

    if not args.apply:
        print("\nDry run only — no changes made. Re-run with --apply to fix these.")
        return 1

    errors = apply_fixes(findings)
    fixed = len(findings) - len(errors)
    print("\nApplied: %d fixed, %d error(s)." % (fixed, len(errors)))
    for path, err in errors:
        print("  ERROR %s: %s" % (path, err))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
