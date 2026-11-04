#!/usr/bin/env python3
"""
Compatibility check before moving core/fscr/paths.py::PINNED_COMMIT.

Compares the pinned FSCR commit with a candidate ref in vendor/fscr and lists:
- reviewed scripts (core/fscr/script_classes.json) that changed or disappeared:
  their classification must be re-reviewed against the new source;
- new or changed scripts that are not classified (they stay blocked as
  side_effect until reviewed, which is the safe default);
- AGENTS.md, the implementation router and the Manage Departments / Data Loader
  manifests changing (the workflow QAVA's sessions follow).

Exit code 1 when anything needs review, 0 when the bump is mechanical. Every
execution approval binds the commit, so a bump also expires pending approvals.

    .venv/bin/python3 scripts/check_fscr_upgrade.py origin/main
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.fscr.paths import PINNED_COMMIT  # noqa: E402

VENDOR = ROOT / "vendor" / "fscr"
WATCHED = ("AGENTS.md", "router/implementation-router/SKILL.md", "core/data-loader/SKILL.md",
           "pillars/hcm/global-human-resources/departments/manage-departments/SKILL.md",
           "core/auth/fusion-oauth-authentication/SKILL.md")


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=VENDOR, check=True, capture_output=True, text=True).stdout


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    target = sys.argv[1]
    subprocess.run(["git", "fetch", "--quiet", "origin"], cwd=VENDOR, check=False)
    changes = {}
    for line in _git("diff", "--name-status", PINNED_COMMIT, target).splitlines():
        status, *paths = line.split("\t")
        changes[paths[-1]] = status[0]
    classes = json.loads((ROOT / "core/fscr/script_classes.json").read_text())["scripts"]
    reviewed_changed = {p: changes[p] for p in classes if p in changes}
    unclassified = sorted(p for p, s in changes.items() if "/scripts/" in p and p.endswith(".py") and p not in classes)
    watched = {p: changes[p] for p in WATCHED if p in changes}
    report = {"pinned": PINNED_COMMIT, "target": _git("rev-parse", target).strip(),
              "files_changed": len(changes), "reviewed_scripts_changed": reviewed_changed,
              "unclassified_scripts_new_or_changed": unclassified, "workflow_manifests_changed": watched}
    print(json.dumps(report, indent=2))
    needs_review = bool(reviewed_changed or watched)
    if needs_review:
        print("\nREVIEW REQUIRED: re-read the changed reviewed scripts and manifests before moving the pin.")
    elif unclassified:
        print("\nNew scripts stay blocked (unclassified) until reviewed; the pin can move.")
    return 1 if needs_review else 0


if __name__ == "__main__":
    raise SystemExit(main())
