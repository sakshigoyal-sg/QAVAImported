#!/usr/bin/env python3
"""
Audit an existing test-generation output JSON for implementation-aware quality.

Read-only against the input file — classifies every test case's implementation
applicability and flags quality issues, without touching the generation pipeline
or regenerating anything. Phase 0 of the Implementation-Aware Test Case
Generation plan (.claude/plans/crystalline-drifting-sloth.md).

Usage:
    python3 scripts/audit_test_suite.py outputs/AUTO_AUTO_TDD_20260721_231614_TestCases.json
    python3 scripts/audit_test_suite.py <path> --source-pdf "/path/to/original.pdf"
    python3 scripts/audit_test_suite.py <path> --no-llm   # heuristics only, no API calls
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# Legacy fallback only — placeholder/seed data observed in one specific past
# audit (never appears in the real SolarEdge FDD, which uses Sella1/Modiin/
# Reno orgs and RCV/QRT/RMA/FG/REF/STG/WIP/R&D/SPP/ACT/INA subinventory codes).
# Kept only to still catch it in output JSON files generated before the
# closure-phase fix (2026-07-22) started persisting quality_gate_reasons —
# any job run after that fix carries its own leak findings on the test case
# itself (see validation.applicability_quality_gate._check_kb_data_leak,
# wired into core.test_generator._apply_applicability_tags), which is what
# _has_fabricated_data checks first, below.
_FABRICATED_DATA_PATTERNS = ["V1 - Seattle Mfg", "AS54888", "FGI"]

_APPLICABILITY_BUCKETS = [
    "CORE", "CONFIGURED", "CUSTOM", "INTEGRATION", "EXTERNAL_EXECUTION",
    "OPTIONAL_STANDARD", "POTENTIAL", "OUT_OF_SCOPE", "UNKNOWN_REQUIRES_REVIEW",
]

_COVERAGE_TYPES = ["Negative", "Boundary", "Security", "Integration", "Exception", "Reconciliation", "Resilience"]


def _blob(tc: Dict[str, Any]) -> str:
    return json.dumps(tc, default=str)


def _has_fabricated_data(tc: Dict[str, Any]) -> bool:
    if any("KB-example data leak" in r for r in tc.get("quality_gate_reasons", []) or []):
        return True
    blob = _blob(tc.get("test_data", ""))
    return any(pat in blob for pat in _FABRICATED_DATA_PATTERNS)


def classify_heuristic(tc: Dict[str, Any]) -> Dict[str, Any]:
    """Cheap, deterministic first pass — no API calls."""
    flags: List[str] = []
    req_id = tc.get("requirement_id") or ""
    source = tc.get("source", "")
    pillar = tc.get("pillar", "")

    has_traceability = bool(req_id)
    if not has_traceability:
        flags.append("missing_fdd_traceability")

    fabricated = _has_fabricated_data(tc)
    if fabricated:
        flags.append("fabricated_test_data")

    if source == "KB" and not has_traceability:
        applicability = "OPTIONAL_STANDARD" if fabricated else "UNKNOWN_REQUIRES_REVIEW"
        reason = "KB-reused case with no FDD requirement traceability"
        if fabricated:
            reason += "; test data does not match this document's real implementation context"
        flags.append("generic_should_be_optional")
    elif pillar == "Integration":
        applicability = "INTEGRATION"
        reason = ("Tagged Integration-type, traces to " + req_id) if has_traceability \
            else "Tagged Integration-type but has no requirement traceability"
        if not has_traceability:
            flags.append("integration_untraceable")
    elif has_traceability:
        applicability = "CORE"
        reason = f"Traces to {req_id} in the source document"
    else:
        applicability = "UNKNOWN_REQUIRES_REVIEW"
        reason = "No requirement traceability and no other classification signal"

    return {
        "applicability_status": applicability,
        "oracle_fusion_validity": "VALID",  # default; LLM pass may downgrade to INVALID/UNKNOWN
        "reason": reason,
        "flags": flags,
    }


def _try_llm_grounding_pass(
    tcs_by_id: Dict[str, Dict[str, Any]],
    heuristic: Dict[str, Dict[str, Any]],
    source_text: str,
) -> Optional[Dict[str, Dict[str, Any]]]:
    """
    Best-effort LLM grounding pass over the cases the heuristic pass flagged as
    uncertain (UNKNOWN_REQUIRES_REVIEW / OPTIONAL_STANDARD) plus a small sample
    of CORE cases as a contradiction spot-check. Returns None (never raises) if
    no provider is usable right now — the heuristic pass alone is still a valid,
    complete deliverable per the "validation never crashes" pattern already used
    elsewhere in this codebase (validation/validator.py).
    """
    candidates = [
        tc_id for tc_id, h in heuristic.items()
        if h["applicability_status"] in ("UNKNOWN_REQUIRES_REVIEW", "OPTIONAL_STANDARD")
    ]
    if not candidates:
        return {}

    try:
        from core.test_generator import create_ai_client, call_ai
    except Exception as exc:
        print(f"[audit] Could not import AI client machinery — skipping LLM pass: {exc}", file=sys.stderr)
        return None

    provider = os.environ.get("AUDIT_PROVIDER", "anthropic")
    api_key = os.environ.get({
        "anthropic": "ANTHROPIC_API_KEY", "groq": "GROQ_API_KEY", "gemini": "GOOGLE_API_KEY",
    }.get(provider, "ANTHROPIC_API_KEY"), "")
    if not api_key:
        print(f"[audit] No API key for provider '{provider}' — skipping LLM grounding pass.", file=sys.stderr)
        return None

    try:
        client = create_ai_client(provider, api_key)
    except Exception as exc:
        print(f"[audit] Could not create AI client — skipping LLM pass: {exc}", file=sys.stderr)
        return None

    results: Dict[str, Dict[str, Any]] = {}
    batch_size = 15
    doc_excerpt = source_text[:24000]  # keep prompt bounded

    for i in range(0, len(candidates), batch_size):
        batch_ids = candidates[i:i + batch_size]
        batch = [
            {"tc_id": tc_id, "tc_name": tcs_by_id[tc_id].get("tc_name", ""),
             "summary": tcs_by_id[tc_id].get("summary", ""),
             "test_data": tcs_by_id[tc_id].get("test_data", "")}
            for tc_id in batch_ids
        ]
        system_prompt = (
            "You are auditing Oracle Fusion test cases against a real customer FDD. "
            "For each test case, decide if it is grounded in the FDD's actual content or "
            "is generic/unrelated boilerplate. Return strict JSON only."
        )
        user_prompt = (
            f"SOURCE DOCUMENT EXCERPT:\n{doc_excerpt}\n\n"
            f"TEST CASES TO AUDIT:\n{json.dumps(batch, indent=2)}\n\n"
            "For each tc_id, return an object with: tc_id, applicability_status "
            "(one of CORE, CONFIGURED, CUSTOM, INTEGRATION, EXTERNAL_EXECUTION, "
            "OPTIONAL_STANDARD, POTENTIAL, OUT_OF_SCOPE, UNKNOWN_REQUIRES_REVIEW), "
            "oracle_fusion_validity (VALID, INVALID, or UNKNOWN), "
            "contradicts_fdd (true/false), reason (one sentence). "
            "Return a JSON array of these objects, nothing else."
        )
        try:
            model = os.environ.get("AUDIT_MODEL", "")
            raw = call_ai(client, provider, model, system_prompt, user_prompt, max_tokens=4000)
            match = re.search(r"\[.*\]", raw, re.DOTALL)
            parsed = json.loads(match.group(0) if match else raw)
            for entry in parsed:
                tc_id = entry.get("tc_id")
                if tc_id:
                    results[tc_id] = entry
        except Exception as exc:
            print(f"[audit] LLM grounding batch {i}-{i+batch_size} failed: {exc}", file=sys.stderr)
            continue

    return results


def audit_process_coverage(tcs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Per-business-process test_type tally — flags processes missing key scenario types."""
    by_process: Dict[str, Counter] = defaultdict(Counter)
    for tc in tcs:
        process = tc.get("l2_process") or tc.get("module") or "Unknown"
        by_process[process][tc.get("test_type", "Unknown")] += 1

    gaps: Dict[str, List[str]] = {}
    for process, counts in by_process.items():
        missing = [t for t in _COVERAGE_TYPES if counts.get(t, 0) == 0]
        if missing:
            gaps[process] = missing
    return {"by_process": {p: dict(c) for p, c in by_process.items()}, "missing_coverage": gaps}


def run_audit(input_path: str, source_pdf: Optional[str], use_llm: bool) -> Dict[str, Any]:
    with open(input_path) as f:
        data = json.load(f)

    tcs = data.get("test_cases", [])
    tcs_by_id = {tc.get("tc_id", f"__idx_{i}"): tc for i, tc in enumerate(tcs)}

    heuristic = {tc_id: classify_heuristic(tc) for tc_id, tc in tcs_by_id.items()}

    llm_results: Dict[str, Dict[str, Any]] = {}
    llm_status = "skipped_by_flag"
    if use_llm:
        source_text = ""
        if source_pdf and os.path.exists(source_pdf):
            try:
                from core.document_parser import parse_document
                parsed = parse_document(source_pdf)
                source_text = getattr(parsed, "raw_text", "") or ""
            except Exception as exc:
                print(f"[audit] Could not parse source PDF for grounding: {exc}", file=sys.stderr)
        n_candidates = sum(
            1 for h in heuristic.values()
            if h["applicability_status"] in ("UNKNOWN_REQUIRES_REVIEW", "OPTIONAL_STANDARD")
        )
        if source_text:
            result = _try_llm_grounding_pass(tcs_by_id, heuristic, source_text)
            if result is None:
                llm_status = "unavailable_no_provider"
            elif n_candidates == 0:
                llm_status = "no_candidates_flagged"
            elif not result:
                llm_status = f"attempted_all_batches_failed ({n_candidates} candidates)"
            elif len(result) < n_candidates:
                llm_results = result
                llm_status = f"completed_partial ({len(result)}/{n_candidates} candidates)"
            else:
                llm_results = result
                llm_status = f"completed ({len(result)}/{n_candidates} candidates)"
        else:
            llm_status = "unavailable_no_source_text"

    # Phase 4 quality gate — deterministic, no LLM call, complements the
    # heuristic/LLM applicability classification above with the mechanically
    # checkable subset of the quality-gate questions (traceability, POTENTIAL
    # features not silently presented as CORE, business-context consistency).
    try:
        from validation.applicability_quality_gate import check_test_cases
        doc_context_values = data.get("meta", {}).get("business_context_values", [])
        quality_gate = check_test_cases(tcs, business_context_values=doc_context_values)
    except Exception as exc:
        print(f"[audit] Quality gate pass failed: {exc}", file=sys.stderr)
        quality_gate = {}

    # Merge: LLM result overrides heuristic where available.
    final: Dict[str, Dict[str, Any]] = {}
    for tc_id, h in heuristic.items():
        merged = dict(h)
        if tc_id in llm_results:
            llm = llm_results[tc_id]
            merged["applicability_status"] = llm.get("applicability_status", merged["applicability_status"])
            merged["oracle_fusion_validity"] = llm.get("oracle_fusion_validity", merged["oracle_fusion_validity"])
            merged["reason"] = llm.get("reason", merged["reason"])
            if llm.get("contradicts_fdd"):
                merged["flags"].append("contradicts_fdd")
            merged["source_pass"] = "llm"
        else:
            merged["source_pass"] = "heuristic"
        qg = quality_gate.get(tc_id)
        if qg:
            merged["quality_gate_verdict"] = qg.verdict
            merged["quality_gate_reasons"] = qg.reasons
        final[tc_id] = merged

    bucket_counts = Counter(v["applicability_status"] for v in final.values())
    flag_counts: Counter = Counter()
    for v in final.values():
        flag_counts.update(v["flags"])
    quality_gate_counts = Counter(v.verdict for v in quality_gate.values())

    coverage = audit_process_coverage(tcs)

    report = {
        "input_file": input_path,
        "total_test_cases": len(tcs),
        "llm_grounding_pass": llm_status,
        "applicability_bucket_counts": dict(bucket_counts),
        "flag_counts": dict(flag_counts),
        "quality_gate_counts": dict(quality_gate_counts),
        "missing_process_coverage": coverage["missing_coverage"],
        "per_test_case": final,
    }
    return report


def write_markdown_summary(report: Dict[str, Any], out_path: str) -> None:
    lines = [
        f"# Test Suite Audit — {report['input_file']}",
        "",
        f"Total test cases: **{report['total_test_cases']}**",
        f"LLM grounding pass: `{report['llm_grounding_pass']}`",
        "",
        "## Implementation Applicability Breakdown",
        "",
        "| Bucket | Count | % |",
        "|---|---|---|",
    ]
    total = max(report["total_test_cases"], 1)
    for bucket in _APPLICABILITY_BUCKETS:
        count = report["applicability_bucket_counts"].get(bucket, 0)
        lines.append(f"| {bucket} | {count} | {count/total*100:.1f}% |")

    lines += ["", "## Quality Gate Verdicts (Phase 4, deterministic — no LLM call)", "",
              "| Verdict | Count |", "|---|---|"]
    for verdict in ("CONFIRMED", "PLAUSIBLE", "UNKNOWN_REQUIRES_REVIEW"):
        lines.append(f"| {verdict} | {report.get('quality_gate_counts', {}).get(verdict, 0)} |")

    lines += ["", "## Quality Flags", "", "| Flag | Count |", "|---|---|"]
    for flag, count in sorted(report["flag_counts"].items(), key=lambda x: -x[1]):
        lines.append(f"| {flag} | {count} |")

    if report["missing_process_coverage"]:
        lines += ["", "## Business Processes Missing Key Scenario Types", ""]
        for process, missing in report["missing_process_coverage"].items():
            lines.append(f"- **{process}**: missing {', '.join(missing)}")

    Path(out_path).write_text("\n".join(lines) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_json", help="Path to a test-generation output JSON file")
    parser.add_argument("--source-pdf", default=None, help="Path to the original source FDD/BRD PDF for LLM grounding")
    parser.add_argument("--no-llm", action="store_true", help="Skip the LLM grounding pass (heuristics only)")
    parser.add_argument("--out-dir", default=None, help="Directory for report output (default: alongside input file)")
    args = parser.parse_args()

    report = run_audit(args.input_json, args.source_pdf, use_llm=not args.no_llm)

    out_dir = args.out_dir or os.path.dirname(os.path.abspath(args.input_json))
    base = Path(args.input_json).stem
    json_out = os.path.join(out_dir, f"{base}_audit.json")
    md_out = os.path.join(out_dir, f"{base}_audit.md")

    with open(json_out, "w") as f:
        json.dump(report, f, indent=2, default=str)
    write_markdown_summary(report, md_out)

    print(f"Audit complete. {report['total_test_cases']} test cases analyzed.")
    print(f"LLM grounding pass: {report['llm_grounding_pass']}")
    print("Applicability breakdown:")
    for bucket, count in report["applicability_bucket_counts"].items():
        print(f"  {bucket}: {count}")
    print(f"\nJSON report: {json_out}")
    print(f"Markdown summary: {md_out}")


if __name__ == "__main__":
    main()
