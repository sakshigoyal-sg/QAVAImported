#!/usr/bin/env python3
"""Run the Automation Studio enterprise lab and write the "proven vs not proven" report.

    .venv/bin/python3 scripts/studio_lab_report.py            # print the report
    .venv/bin/python3 scripts/studio_lab_report.py --write    # also save it under docs/architecture/automation-studio/

Each lab test (tests/test_automation_studio_lab.py) states "Area: what is proven" in its docstring.
A claim is PROVEN only if its test passed in this run; a failing test is listed as FAILED, never dropped.
Limits the lab does not cover come from the test module's LIMITS list.
"""
import argparse
import datetime
import importlib.util
import inspect
import subprocess
import sys
import tempfile
import defusedxml.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests" / "test_automation_studio_lab.py"
OUT = ROOT / "docs" / "architecture" / "automation-studio" / "21-enterprise-lab-report.md"


def _claims():
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "tests"))
    spec = importlib.util.spec_from_file_location("lab_module", TESTS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = {}
    for name, fn in inspect.getmembers(mod, inspect.isfunction):
        if name.startswith("test_lab_"):
            area, _, claim = (inspect.getdoc(fn) or name).splitlines()[0].partition(":")
            out[name] = (area.strip(), claim.strip())
    return out, mod.LIMITS


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    claims, limits = _claims()
    with tempfile.TemporaryDirectory() as tmp:
        xml_path = Path(tmp) / "lab.xml"
        proc = subprocess.run([sys.executable, "-m", "pytest", str(TESTS), "-q", "-p", "no:cacheprovider",
                               f"--junitxml={xml_path}"], cwd=ROOT, capture_output=True, text=True)
        results = {}
        if xml_path.exists():
            for case in ET.parse(xml_path).getroot().iter("testcase"):
                bad = case.find("failure") is not None or case.find("error") is not None
                skipped = case.find("skipped") is not None
                results[case.get("name")] = "FAILED" if bad else "SKIPPED" if skipped else "PROVEN"
    rows = {}
    for name, (area, claim) in claims.items():
        rows.setdefault(area, []).append((claim, results.get(name, "NOT RUN")))
    proven = sum(1 for v in results.values() if v == "PROVEN")
    lines = [
        "# Automation Studio enterprise lab: proven and not proven", "",
        f"Generated {datetime.date.today().isoformat()} by `scripts/studio_lab_report.py` from `tests/test_automation_studio_lab.py` "
        f"(real Chromium, local pages, no Oracle pod). **{proven} of {len(claims)} lab checks passed.**", "",
        "A line says PROVEN only when its test passed in the run that wrote this file. These are imitations of Fusion-style "
        "patterns, not Oracle Fusion itself.", ""]
    for area in sorted(rows):
        lines += [f"## {area}", "", "| Result | What is shown |", "|---|---|"]
        lines += [f"| {res} | {claim} |" for claim, res in rows[area]]
        lines.append("")
    lines += ["## Not proven (stated on purpose)", "", "| Area | Why |", "|---|---|"]
    lines += [f"| {a} | {w} |" for a, w in limits]
    text = "\n".join(lines) + "\n"
    print(text)
    if args.write:
        OUT.write_text(text)
        print(f"written: {OUT}", file=sys.stderr)
    return 0 if proc.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
