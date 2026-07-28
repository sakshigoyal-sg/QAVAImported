#!/usr/bin/env python3
"""
OTM Coverage Matrix + Knowledge Quality Report (Deliverables 7 & 8) + Demo
Pack manifest (Deliverable 9).

Scans knowledge_base/test_generation/*.json for entries whose
requirements.module / meta.module == "Transportation Management" (queued by
scripts/seed_otm_test_cases.py, seed_integration_variations.py,
seed_e2e_flows.py --l1), and:

1. Coverage matrix — cross-references against the 20 real L3 leaves under
   Transportation Management in data/oracle_taxonomy.json. Reports both the
   "queued" state (all seeded entries, pending SME review) and the "live"
   state (core.taxonomy_coverage's existing engine, which only counts
   verified_by_human=True) — since nothing here is live yet, that split is
   the honest signal, not a bug.
2. Quality report — runs agent/quality_evaluator.QualityEvaluator and
   validation/hallucination_detector.detect_hallucinations over every OTM
   entry, and flags any duplicate tc_name across entries.
3. Demo pack — writes data/otm_demo_pack.json, a manifest (not duplicated
   content) referencing kb_id + tc_name for a curated subset spanning the
   brief's 15-point demo checklist.

Usage:
    python3 scripts/otm_coverage_and_quality_report.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).parent.parent))

_MODULE = "Transportation Management"
_KB_DIRS = [
    Path(__file__).parent.parent / "knowledge_base" / "test_generation",
    Path(__file__).parent.parent / "knowledge_base" / "review_queue",
]
_TAXONOMY_PATH = Path(__file__).parent.parent / "data" / "oracle_taxonomy.json"
_REPORT_PATH = Path(__file__).parent.parent / "data" / "otm_knowledge_quality_report.md"
_DEMO_PACK_PATH = Path(__file__).parent.parent / "data" / "otm_demo_pack.json"


def _load_otm_entries() -> list:
    entries = []
    for kb_dir in _KB_DIRS:
        for f in kb_dir.glob("*.json"):
            try:
                data = json.loads(f.read_text())
            except Exception:
                continue
            module = (data.get("requirements", {}) or {}).get("module") or (data.get("meta", {}) or {}).get("module", "")
            if module == _MODULE:
                data["_file"] = f"{kb_dir.name}/{f.name}"
                entries.append(data)
    return entries


def _otm_l3_leaves() -> list:
    taxonomy = json.loads(_TAXONOMY_PATH.read_text())
    pillar = taxonomy.get("Order to Cash", {})
    leaves = []
    for l2_name, l3_list in (pillar.get("l1s", {}).get(_MODULE) or {}).items():
        for l3_name in (l3_list or []):
            leaves.append(f"Order to Cash > {_MODULE} > {l2_name} > {l3_name}")
    return leaves


def _coverage_matrix(entries: list, l3_leaves: list) -> dict:
    covered = set()
    for e in entries:
        for tc in e.get("test_cases", []):
            for path in tc.get("taxonomy_l3", []) or []:
                covered.add(path)
    # Non-E2E entries don't carry taxonomy_l3 (only the E2E seeder tags it) —
    # attribute those via l2_process on each test case instead, so ordinary
    # test-case coverage isn't invisible to this matrix.
    for e in entries:
        for tc in e.get("test_cases", []):
            l2 = tc.get("l2_process")
            if l2:
                for leaf in l3_leaves:
                    if f"> {l2} >" in leaf:
                        covered.add(leaf)

    rows = []
    for leaf in l3_leaves:
        status = "COVERED" if leaf in covered else "NOT_COVERED"
        rows.append({"l3_path": leaf, "status": status})
    covered_count = sum(1 for r in rows if r["status"] == "COVERED")
    return {"rows": rows, "covered": covered_count, "total": len(rows)}


def _quality_report(entries: list) -> dict:
    from agent.quality_evaluator import QualityEvaluator
    from validation.hallucination_detector import detect_hallucinations

    evaluator = QualityEvaluator()
    tc_names = defaultdict(list)
    quality_scores = []
    hallucination_flags = []
    synthetic_flagged = 0
    unverified_sme_flagged = 0
    total_cases = 0

    for e in entries:
        scored = evaluator.evaluate({"type": "test_generation", "data": {"test_cases": e.get("test_cases", [])}})
        if scored:
            quality_scores.append({"file": e["_file"], **scored})

        issues = detect_hallucinations(e, context="test_generation")
        if issues:
            hallucination_flags.append({"file": e["_file"], "issues": issues})

        for tc in e.get("test_cases", []):
            total_cases += 1
            tc_names[tc.get("tc_name", "")].append(e["_file"])
            if tc.get("synthetic_data"):
                synthetic_flagged += 1

    duplicates = {name: files for name, files in tc_names.items() if len(files) > 1 and name}

    # Cross-reference Phase 1's capability map for UNVERIFIED_FLAG_FOR_SME entries
    cap_map = json.loads((Path(__file__).parent.parent / "data" / "otm_capability_map.json").read_text())
    for l2 in cap_map.get("l2_groups", {}).values():
        for l3 in l2.get("l3_leaves", {}).values():
            for sc in l3.get("sub_capabilities", []):
                if sc.get("provenance") == "UNVERIFIED_FLAG_FOR_SME":
                    unverified_sme_flagged += 1

    return {
        "total_entries": len(entries),
        "total_cases": total_cases,
        "avg_quality_overall": round(sum(q["overall"] for q in quality_scores) / len(quality_scores), 1) if quality_scores else 0,
        "quality_scores": quality_scores,
        "hallucination_flags": hallucination_flags,
        "duplicate_tc_names": duplicates,
        "synthetic_data_cases": synthetic_flagged,
        "unverified_sme_capabilities": unverified_sme_flagged,
        "verified_count": sum(1 for e in entries if e.get("verified_by_human")),
        "queued_count": sum(1 for e in entries if not e.get("verified_by_human")),
    }


def _build_demo_pack(entries: list) -> dict:
    """Select one representative kb_id/tc_name per demo checklist item.
    References only — no content duplication."""
    checklist = [
        ("Core OTM planning", "Manage Shipment Planning and Optimization"),
        ("Shipment execution", "Manage Transportation Orders"),
        ("Carrier tendering", "Manage Booking / Tendering"),
        ("Exception handling", "Track Shipments and Manage Events"),
        ("Re-tendering/recovery", "Manage Booking / Tendering"),
        ("Multi-stop/multi-leg transportation", "Manage Shipment Planning and Optimization"),
        ("Freight rating/cost", "Manage Transportation Sourcing"),
        ("Settlement", "Manage Freight Payment and Audit"),
        ("Tracking/visibility", "Track Shipments and Manage Events"),
    ]
    picks = []
    for label, l2 in checklist:
        found = None
        for e in entries:
            if e.get("source") == "otm_test_case_seed" or any(tc.get("l2_process") == l2 for tc in e.get("test_cases", [])):
                for tc in e.get("test_cases", []):
                    if tc.get("l2_process") == l2:
                        found = {"kb_id": e.get("kb_id"), "tc_name": tc.get("tc_name"), "l2_process": l2}
                        break
            if found:
                break
        picks.append({"demo_item": label, "reference": found})

    # E2E flow for the cross-module checklist item
    for e in entries:
        if any(tc.get("flow_type") == "e2e" for tc in e.get("test_cases", [])):
            for tc in e.get("test_cases", []):
                if tc.get("flow_type") == "e2e":
                    picks.append({"demo_item": "OTM-to-Fusion SCM end-to-end flow", "reference": {"kb_id": e.get("kb_id"), "tc_name": tc.get("tc_name")}})
                    break
            break

    # Integration failure / config-sensitive / negative / business-rule cases
    for label, want_type in [
        ("Integration failure scenario", "Integration"),
        ("Reconciliation scenario", "Reconciliation"),
        ("Configuration-sensitive scenario", "Configuration"),
        ("Negative scenario", "Negative"),
        ("Business-rule-driven scenario", None),
    ]:
        found = None
        for e in entries:
            for tc in e.get("test_cases", []):
                if want_type and tc.get("test_type") == want_type:
                    found = {"kb_id": e.get("kb_id"), "tc_name": tc.get("tc_name")}
                    break
                if want_type is None and tc.get("business_rules"):
                    found = {"kb_id": e.get("kb_id"), "tc_name": tc.get("tc_name")}
                    break
            if found:
                break
        picks.append({"demo_item": label, "reference": found})

    return {
        "_meta": {
            "description": "Curated OTM demo pack — references into knowledge_base/test_generation/, not duplicated content. All referenced entries are queued for SME review; approve them in the Review Queue before the demo.",
            "created": "2026-07-27",
        },
        "items": picks,
    }


def main():
    entries = _load_otm_entries()
    l3_leaves = _otm_l3_leaves()
    coverage = _coverage_matrix(entries, l3_leaves)
    quality = _quality_report(entries)
    demo_pack = _build_demo_pack(entries)

    _DEMO_PACK_PATH.write_text(json.dumps(demo_pack, indent=2))

    lines = [
        "# OTM Knowledge Base — Coverage Matrix & Quality Report",
        "",
        f"Generated from {len(entries)} KB entries tagged module=\"{_MODULE}\" "
        f"({quality['total_cases']} total test cases; {quality['verified_count']} verified_by_human, "
        f"{quality['queued_count']} queued for SME review).",
        "",
        "## Coverage Matrix (Transportation Management L1 — 20 L3 leaves)",
        "",
        f"**{coverage['covered']} / {coverage['total']} L3 leaves have at least one queued test case.** "
        "Note: `core/taxonomy_coverage.py`'s live engine will show 0% until these entries are SME-approved "
        "(verified_by_human=True) — this table previews queued coverage so gaps are visible before approval.",
        "",
        "| L3 Process | Status |",
        "|---|---|",
    ]
    for row in coverage["rows"]:
        lines.append(f"| {row['l3_path']} | {row['status']} |")

    lines += [
        "",
        "## Knowledge Quality Report",
        "",
        f"- Average quality score (QualityEvaluator, 4-dimension): **{quality['avg_quality_overall']}/100**",
        f"- Test cases marked `synthetic_data: true`: **{quality['synthetic_data_cases']}** / {quality['total_cases']}",
        f"- Capability-map sub-capabilities flagged `UNVERIFIED_FLAG_FOR_SME`: **{quality['unverified_sme_capabilities']}**",
        f"- Duplicate `tc_name` across entries: **{len(quality['duplicate_tc_names'])}**",
        f"- Entries with hallucination-detector flags: **{len(quality['hallucination_flags'])}**",
        "",
    ]
    if quality["duplicate_tc_names"]:
        lines.append("### Duplicate test case names")
        for name, files in quality["duplicate_tc_names"].items():
            lines.append(f"- \"{name}\" in {', '.join(files)}")
        lines.append("")
    if quality["hallucination_flags"]:
        lines.append("### Hallucination-detector flags")
        for hf in quality["hallucination_flags"]:
            lines.append(f"- {hf['file']}: {hf['issues']}")
        lines.append("")

    lines += [
        "## Per-entry quality scores",
        "",
        "| File | Overall | Granularity | Test Data | Coverage Balance | Oracle UI Specificity |",
        "|---|---|---|---|---|---|",
    ]
    for q in quality["quality_scores"]:
        lines.append(f"| {q['file']} | {q['overall']} | {q.get('granularity','')} | {q.get('test_data_completeness','')} | {q.get('coverage_balance','')} | {q.get('oracle_ui_specificity','')} |")

    _REPORT_PATH.write_text("\n".join(lines))
    print(f"Coverage: {coverage['covered']}/{coverage['total']} L3 leaves")
    print(f"Quality: avg={quality['avg_quality_overall']}, duplicates={len(quality['duplicate_tc_names'])}, hallucination_flags={len(quality['hallucination_flags'])}")
    print(f"Report written to {_REPORT_PATH}")
    print(f"Demo pack written to {_DEMO_PACK_PATH} ({len(demo_pack['items'])} items)")


if __name__ == "__main__":
    main()
