#!/usr/bin/env python3
"""
Unified verification gate for this repo. Before considering any change
complete, run this — it must exit 0. See CLAUDE.md's "Running Tests" section
and docs/ENGINEERING_BASELINE.md for the real baseline this reproduces/beats.

Steps run subprocess-isolated so one failure doesn't stop the rest; results
are aggregated into one summary at the end.

NOT wired in, on purpose (real findings, not oversights):
  - scripts/audit_test_suite.py — takes a positional path to a specific
    test-generation output JSON to audit, and can make LLM API calls unless
    passed --no-llm. It's a per-artifact audit tool, not a repo-wide check;
    there's no generic file to point it at in a zero-argument verify gate.
  - scripts/build_module_registry.py — has no --check/dry-run mode; it
    unconditionally rewrites data/oracle_module_registry.json every run
    (OUT_PATH.write_text(...), no argparse at all). Running it here would be
    a side effect, not a check. The registry's correctness is already
    covered read-only by sample_run.py's "Canonical Module Registry
    Reconciliation" test (step 2 below) — no separate step needed.

Interpreter: uses `.venv/bin/python3` when it exists, else the interpreter running
this script. Python 3.10 is the minimum (3.12 is what the suite is run on);
`requirements.txt` no longer installs on 3.9, so `.venv` must be built from a
3.10+ interpreter (`python3.12 -m venv .venv`).

Usage:
    ./dev/verify.py
    python3 dev/verify.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VENV_PYTHON = (REPO_ROOT / ".venv" / "Scripts" / "python.exe") if os.name == "nt" else (REPO_ROOT / ".venv" / "bin" / "python3")
PYTHON = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
MIN_PYTHON = (3, 10)


def _run(label: str, cmd: list, env: dict = None) -> tuple:
    """Returns (label, passed: bool, detail: str, elapsed_seconds: float)."""
    start = time.time()
    full_env = {**os.environ, **(env or {})}
    proc = subprocess.run(
        cmd, cwd=str(REPO_ROOT), env=full_env,
        capture_output=True, text=True,
    )
    elapsed = time.time() - start
    passed = proc.returncode == 0
    tail = (proc.stdout + proc.stderr).strip().splitlines()
    detail = tail[-1] if tail else ""
    if not passed:
        # Surface enough context to diagnose without re-running by hand.
        detail = "\n".join(tail[-15:])
    return label, passed, detail, elapsed


def _python_version(python: str) -> tuple:
    out = subprocess.run(
        [python, "-c", "import sys; print(sys.version_info[0], sys.version_info[1])"],
        capture_output=True, text=True,
    ).stdout.split()
    return (int(out[0]), int(out[1])) if len(out) == 2 else (0, 0)


def main() -> int:
    version = _python_version(PYTHON)
    if version < MIN_PYTHON:
        print("verify: %s is Python %d.%d; this repo needs %d.%d or newer "
              "(rebuild .venv with python3.12 -m venv .venv)." % ((PYTHON,) + version + MIN_PYTHON))
        return 1

    results = []

    results.append(_run(
        "pytest tests/ (excel_counts + phase4_evidence + project_isolation; "
        "tests/live self-skips without FUSION_* env vars)",
        [PYTHON, "-m", "pytest", "tests/", "-v"],
    ))

    results.append(_run(
        "tests/sample_run.py (mock-pipeline smoke test)",
        [PYTHON, "tests/sample_run.py"],
        env={"PYTHONPATH": str(REPO_ROOT)},  # see docs/ENGINEERING_BASELINE.md §2
    ))

    print("\n" + "━" * 70)
    print("dev/verify summary")
    print("━" * 70)
    all_passed = True
    for label, passed, detail, elapsed in results:
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_passed = False
        print(f"  [{status}] {label}  ({elapsed:.1f}s)")
        if not passed:
            print(f"    {detail}")
    print("━" * 70)
    print(f"Overall: {'PASS' if all_passed else 'FAIL'}")
    print("━" * 70)

    # Marker for .claude/settings.json's Stop hook nudge — records that a
    # verify run happened and whether it passed, so the hook can warn if
    # files changed since the last run without re-running anything itself.
    marker = REPO_ROOT / ".dev_verify_last_run"
    marker.write_text(f"{'PASS' if all_passed else 'FAIL'} {time.time()}\n")

    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
