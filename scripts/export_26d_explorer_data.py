#!/usr/bin/env python3
"""Export the 26D change register as the portal Release Explorer's list dataset.

Reads the external, already-QC'd change_register.json (643 rows, one per Oracle
feature id, built from Oracle's own readiness notes) and writes a slim,
compact-key JSON served by core/release_explorer.py behind login. Nothing here is
re-classified or invented: every value is copied from a register column, and
long text is only truncated at a sentence boundary.

Usage: python3 scripts/export_26d_explorer_data.py [--register PATH]
"""
import argparse
import json
import os
import re
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_REGISTER = ("/Users/shailesh.goyal/Downloads/New Oracle Prospects/"
                    "Oracle 26C Automation/analysis/change_register.json")
OUT = os.path.join(ROOT, "data/release_explorer/26D/changes.json")

PILLARS = {
    "Enterprise Resource Planning": "ERP",
    "Human Capital Management": "HCM",
    "Supply Chain Manufacturing": "SCM",
    "Industries": "Industries",
}


def clip(text, n):
    text = re.sub(r"\s+", " ", (text or "")).strip()
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # drop markdown links
    text = re.sub(r"(\u2026|\.\.\.)\s*$", "", text)  # source summaries are already cut with an ellipsis
    if len(text) <= n:
        return text + ("\u2026" if text and text[-1] not in ".!?)" else "")
    cut = text[:n]
    stop = max(cut.rfind(". "), cut.rfind("; "))
    return (cut[: stop + 1] if stop > n * 0.5 else cut.rsplit(" ", 1)[0] + "…")


def split(v):
    return [s.strip() for s in (v or "").split(";") if s.strip()]


def row(r):
    listed = [PILLARS[p] for p in split(r["pillars_listed_in"]) if p in PILLARS]
    if r["pillar"] in PILLARS and PILLARS[r["pillar"]] not in listed:
        listed.insert(0, PILLARS[r["pillar"]])
    # The register files every Procurement/Sourcing/Supplier change under ERP only, but
    # Oracle's own readiness-doc URL puts them under readiness/scm/ — Oracle itself treats
    # Procurement as part of its SCM readiness bundle. Cross-list as SCM too rather than
    # override the register's ERP tag (57 changes, confirmed 2026-10-25).
    if re.search(r"readiness/scm/", r.get("oracle_reference") or "") and "SCM" not in listed:
        listed.append("SCM")
    return {
        "id": r["change_id"],
        "n": r["feature_name"],
        "p": listed,
        "a": r["product_area"],
        "m": r["module"],
        "t": r["our_change_nature"],
        "s": clip(r["summary"], 300),
        "oi": r["oracle_impact_classification"],
        "oe": r["oracle_enablement_classification"],
        "ci": r["our_customer_impact"],
        "ca": r["customer_action"],
        "tp": r["testing_priority"],
        "tc": r["testing_coverage"],
        "tt": split(r["test_types"]),
        "bp": r["impacted_business_process"],
        "to": clip(r["test_objective"], 220),
        "ai": r["our_ai_category"] if r["ai_related"] else "",
        "ag": bool(r["agentic_ai"]),
        "rw": bool(r["redwood"]),
        "rr": r["redwood_ui_automation_risk"],
        "ig": r["integration_change"] if r["integration_api"] else "",
        "se": r["security_kind"] if r["security"] else "",
        "re": r["reporting_kind"] if r["reporting_analytics"] else "",
        "wf": bool(r["workflow_approval"]),
        "u": r["oracle_reference"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--register", default=DEFAULT_REGISTER)
    args = ap.parse_args()
    reg = json.load(open(args.register))
    rows = [row(r) for r in reg]
    assert len({r["id"] for r in rows}) == len(rows), "duplicate change ids"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    payload = {
        "release": "26D",
        "source": "Oracle Fusion Cloud Applications 26D readiness notes, "
                  "classified by InfoBeans (change register, one row per Oracle feature id)",
        "count": len(rows),
        "rows": rows,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {OUT}: {len(rows)} rows, {os.path.getsize(OUT)//1024} KB")
    print("pillar membership:", Counter(p for r in rows for p in r["p"]))


if __name__ == "__main__":
    main()
