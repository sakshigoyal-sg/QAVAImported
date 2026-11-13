#!/usr/bin/env python3
"""
Install Oracle's Fusion Setup and Configuration Registry (FSCR) for the
configuration execution platform.

- Clones https://github.com/oracle/Fusion-Setup-Configuration-Registry into
  vendor/fscr/ (gitignored) and checks out core/fscr/paths.py::PINNED_COMMIT.
  An existing checkout at another commit is refused, not silently moved:
  bumping the pin goes through scripts/check_fscr_upgrade.py first.
- Creates .fscr-venv/ with a Python 3.10+ interpreter (FSCR does not support
  3.9, which this application targets). FSCR's core scripts use only the
  standard library, so nothing is pip-installed.

    .venv/bin/python3 scripts/setup_fscr.py [--python /path/to/python3.12]

Fails with a clear message, never half-installs silently.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.fscr.paths import PINNED_COMMIT  # noqa: E402

REPO = "https://github.com/oracle/Fusion-Setup-Configuration-Registry.git"
VENDOR = ROOT / "vendor" / "fscr"
VENV = ROOT / ".fscr-venv"


def _git(*args, cwd=VENDOR) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _version_ok(python: str) -> bool:
    try:
        out = subprocess.run([python, "-c", "import sys;print(sys.version_info[:2] >= (3, 10))"],
                             capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return False
    return out == "True"


def _find_python(explicit: str = "") -> str:
    candidates = [explicit] if explicit else []
    candidates += [shutil.which(n) or "" for n in ("python3.13", "python3.12", "python3.11", "python3.10")]
    candidates += [str(p) for p in sorted(Path.home().glob(".pyenv/versions/3.1[0-9]*/bin/python3"), reverse=True)]
    candidates += ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", shutil.which("python3") or ""]
    for c in candidates:
        if c and Path(c).exists() and _version_ok(c):
            return c
    raise SystemExit("No Python 3.10+ interpreter found. Install one (e.g. pyenv install 3.12) and pass --python.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--python", default="", help="Python 3.10+ interpreter for FSCR")
    args = ap.parse_args()

    if not (VENDOR / ".git").exists():
        VENDOR.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--quiet", REPO, str(VENDOR)], check=True)
    head = _git("rev-parse", "HEAD")
    if head != PINNED_COMMIT:
        if _git("status", "--porcelain", "--untracked-files=no"):
            raise SystemExit("vendor/fscr has local modifications; refusing to move it.")
        try:
            _git("cat-file", "-e", PINNED_COMMIT + "^{commit}")
        except subprocess.CalledProcessError:
            _git("fetch", "--quiet", "origin")
        _git("checkout", "--quiet", PINNED_COMMIT)
    print(f"FSCR at {_git('rev-parse', 'HEAD')}")

    python = _find_python(args.python)
    if not (VENV / "bin" / "python3").exists():
        subprocess.run([python, "-m", "venv", str(VENV)], check=True)
    if not _version_ok(str(VENV / "bin" / "python3")):
        raise SystemExit(f"{VENV} is not Python 3.10+; delete it and rerun.")
    print(f"FSCR interpreter: {VENV / 'bin' / 'python3'}")
    print("Done. Register environments in the portal under Setup: Fusion connections.")


if __name__ == "__main__":
    main()
