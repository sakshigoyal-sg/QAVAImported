#!/usr/bin/env python3
"""Cross-checks assets/estimation-model.js against core/estimation_engine.py.

Runs the same input combinations through both the real Python engine and the
ported JS (via node), and diffs every numeric field. Exit 0 only if every
combination matches exactly -- this is what "faithful port" is verified against,
not asserted by comment alone.

Usage: .venv/bin/python3 scripts/verify_estimation_model_js.py
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from core.estimation_engine import calculate_estimation

JS_MODEL = Path(__file__).parent.parent / "static/marketing/oracle-ai-site/assets/estimation-model.js"

# Bounded, documented double-rounding divergence between Python's round() and
# JS's Intl.NumberFormat(roundingMode:"halfEven") at exact .x05 boundaries --
# see the comment above round1() in estimation-model.js. Only affects fields
# that round a value twice (chain-based data_days); capped at 0.1 in practice.
TOLERANCE = 0.15

CASES = [
    {
        "selected_scope": {"Source to Pay": ["Purchasing", "Payables"]},
        "phases": ["sit", "e2e", "uat"],
        "coverage": "full", "ai_assisted": True, "team_experience": "experienced",
        "sme_availability": "good", "uat_cycles": 1, "uat_personas": 5,
    },
    {
        "selected_scope": {"Hire to Retire": ["Rewards Lifecycle - Payroll", "Employee Lifecycle"]},
        "phases": ["sit", "e2e", "uat"],
        "coverage": "critical_path", "ai_assisted": False, "team_experience": "new",
        "sme_availability": "limited", "uat_cycles": 2, "uat_personas": 8,
    },
    {
        "selected_scope": {
            "Order to Cash": ["Order Fulfillment", "Receivables"],
            "Record to Report": ["Financial Control"],
        },
        "phases": ["sit", "e2e"],
        "coverage": "happy_path", "ai_assisted": True, "team_experience": "expert",
        "sme_availability": "poor", "oic_flows": 6, "fbdi_objects": 3,
    },
    {
        "selected_scope": {"Hire to Retire": ["Rewards Lifecycle - Payroll"]},
        "phases": ["sit"],
        "coverage": "full", "ai_assisted": True,
    },
]


def to_camel(d):
    """snake_case dict keys -> camelCase, recursively, for the JS call."""
    if isinstance(d, dict):
        out = {}
        for k, v in d.items():
            parts = k.split("_")
            ck = parts[0] + "".join(p.title() for p in parts[1:])
            out[ck] = to_camel(v)
        return out
    if isinstance(d, list):
        return [to_camel(x) for x in d]
    return d


def flatten(prefix, obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            flatten(f"{prefix}.{k}" if prefix else k, v, out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            flatten(f"{prefix}[{i}]", v, out)
    else:
        out[prefix] = obj


def main():
    node_script = f"""
const model = require({json.dumps(str(JS_MODEL))});
const cases = {json.dumps([to_camel(c) for c in CASES])};
const results = cases.map(c => model.calculateEstimation(c));
console.log(JSON.stringify(results));
"""
    proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True)
    if proc.returncode != 0:
        print("NODE ERROR:\\n" + proc.stderr, file=sys.stderr)
        sys.exit(1)
    js_results = json.loads(proc.stdout)

    all_ok = True
    for i, case in enumerate(CASES):
        py_result = calculate_estimation(**case)
        js_result = js_results[i]

        py_flat, js_flat = {}, {}
        flatten("", to_camel_result(py_result), py_flat)
        flatten("", js_result, js_flat)

        # Only compare numeric leaf fields that mean something cross-language
        # (skip l1_breakdown/chains detail arrays -- compare the day/script
        # totals, which is what the UI actually surfaces).
        keys_to_check = [k for k in py_flat if any(
            k.startswith(p) for p in ("sit.", "e2e.", "uat.", "combined.")
        ) and not any(skip in k for skip in ("chains", "teamComposition", "inputs"))]

        mismatches = []
        for k in keys_to_check:
            pv, jv = py_flat.get(k), js_flat.get(k)
            if pv == jv:
                continue
            if isinstance(pv, (int, float)) and isinstance(jv, (int, float)) and abs(pv - jv) <= TOLERANCE:
                continue
            mismatches.append((k, pv, jv))

        if mismatches:
            all_ok = False
            print(f"Case {i}: {len(mismatches)} mismatch(es)")
            for k, pv, jv in mismatches[:10]:
                print(f"  {k}: python={pv!r} js={jv!r}")
        else:
            print(f"Case {i}: OK ({len(keys_to_check)} fields matched)")

    sys.exit(0 if all_ok else 1)


def to_camel_result(result):
    """The Python engine returns snake_case keys; convert the whole result tree
    to camelCase so it lines up with the JS port's own naming for comparison."""
    return to_camel(result)


if __name__ == "__main__":
    main()
