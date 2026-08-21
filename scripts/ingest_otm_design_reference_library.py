#!/usr/bin/env python3
"""
Ingests the "OTM 500-Case Source-Grounded Design Library" docx into the KB
as an explicitly-labeled, PENDING_REVIEW/DESIGN_ONLY design-reference
source — never as approved/executable test content. See
core/kb_design_references.py's module docstring for the full retrieval
isolation design.

Usage:
    .venv/bin/python3 scripts/ingest_otm_design_reference_library.py --dry-run
    .venv/bin/python3 scripts/ingest_otm_design_reference_library.py --apply
    .venv/bin/python3 scripts/ingest_otm_design_reference_library.py --rollback <run_id>

--dry-run parses the document, computes its hash, checks idempotency,
classifies duplicates against the 88 verified Transportation Management
cases, and reports exact counts — WITHOUT writing anything.

--apply reserves the source hash first (core/kb_design_references.py::
reserve_ingestion_run — a UNIQUE-constrained INSERT), so a concurrent
second --apply for the same document exits immediately with zero writes
instead of racing to write a duplicate 500 rows. Only after the reservation
succeeds does it write 10 domain KB JSON files under
knowledge_base/design_references/ and index 500 kb_tc_index rows, then
marks the run 'completed'. Idempotent: re-running --apply with the same
file is a no-op once a completed ingestion run exists for its SHA-256 hash.
A mid-ingestion failure triggers an automatic rollback of whatever partial
rows/files that run had written.

--rollback <run_id> deletes every kb_tc_index row and KB JSON file written
under that run_id and frees its source_hash for re-ingestion — the manual
failure-recovery / explicit-revert path.
"""
import argparse
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import docx  # noqa: E402
from docx.table import Table  # noqa: E402
from docx.text.paragraph import Paragraph  # noqa: E402

from core.kb_design_references import (  # noqa: E402
    SUBDIR_DR, ensure_dirs, compute_document_hash, get_ingestion_status,
    reserve_ingestion_run, finalize_ingestion_run, rollback_ingestion_run,
    index_design_reference_case, get_ingested_case_count,
)

DEFAULT_SOURCE_PATH = Path.home() / "Documents" / "OTM_500_CASE_CLICK_DETAIL_ENRICHED_DESIGN_LIBRARY.docx"
SUPERSEDES = "OTM_Scenario_Test_Library_500_Cases_NAV_VERIFIED.docx (never ingested)"
SOURCE_VERSION = "click_detail_enriched_v2"
MODULE = "Transportation Management"
RELEASE = "26C"

KNOWN_DOMAINS = {
    "Integration and Order Capture", "Order Lifecycle", "Master Data and Configuration",
    "Planning and Optimization", "Tendering and Carrier Collaboration", "Execution and Visibility",
    "Exception and Recovery", "Freight Settlement", "Multimodal and 3PL Operations",
    "Security, Audit, Reliability and Performance",
}

SCEN_RE = re.compile(r'^(OTM-[A-Z0-9]+-\d+)\s*—\s*(.+)$')
CASE_RE = re.compile(r'^(OTM-[A-Z0-9]+-\d+-TC\d+)\s*—\s*(.+)$')
PROFILE_RE = re.compile(r'^Profile:\s*([^|]+)\|\s*Validation:\s*([^|]+)\|\s*Sources:\s*(.+)$')

# Curl-verified live during Packet-analysis (2026-08-21) — the other 25
# citations are CITED (real docs.oracle.com URLs extracted from the
# document's own hyperlinks) but not individually URL-checked in this pass.
URL_CHECKED = {
    "https://docs.oracle.com/en/cloud/saas/transportation/26c/otmol/planning/order_manager/create_order_release.htm",
    "https://docs.oracle.com/en/cloud/saas/transportation/26c/otmol/configuration/setting_up_otm/setting_up_otm.htm",
    "https://docs.oracle.com/en/cloud/saas/transportation/26b/otmol/planning/shipment_manager/tender_shipment.htm",
    "https://docs.oracle.com/en/cloud/saas/transportation/26c/otmol/execution/web_tender/tender_acceptance_statuses.htm",
}

# Council-approved cross-reference classification for the 3 high-similarity
# scenarios found during dedup analysis against the 88 verified TM cases.
# All other scenarios are DISTINCT (no related_verified_case_id).
#
# related_verified_case_id deliberately holds the verified case's STABLE
# kb_entry_id (the KB JSON file's UUID) rather than its kb_tc_index.id
# (a local SQLite AUTOINCREMENT row id). Row ids are not stable references:
# they can differ across environments, and are reassigned by any future
# reindex/rebuild of kb_tc_index (e.g. delete_kb_entry_index +
# index_test_cases_sync on a KB edit). kb_entry_id is the same identifier
# used everywhere else in the codebase as the durable handle for a KB file
# (core/database.py::delete_kb_entry_index, get_indexed_kb_entry_ids, etc.),
# so this cross-reference stays valid even if kb_tc_index is fully rebuilt.
# related_verified_case_name is carried alongside purely for human
# readability in the admin view — it is not used as a lookup key.
OVERLAP_CLASSIFICATION = {
    "OTM-ORD-009": {
        "classification": "DISTINCT_RELATED",
        "related_verified_case_id": "ef7717e3-dbfc-4198-ad34-69297df06682",  # kb_entry_id
        "related_verified_case_name": "Replanning after carrier cancellation",
        "similarity_score": 0.5,
    },
    "OTM-PLN-002": {
        "classification": "OVERLAPS_VERIFIED_CASE",
        "related_verified_case_id": "ef7717e3-dbfc-4198-ad34-69297df06682",  # kb_entry_id
        "related_verified_case_name": "Automated planning of multiple orders (Bulk Plan)",
        "similarity_score": 0.571,
    },
    "OTM-TND-004": {
        "classification": "OVERLAPS_VERIFIED_CASE",
        "related_verified_case_id": "65495167-f50f-4852-a88d-ae6b6f6b961e",  # kb_entry_id
        "related_verified_case_name": "Tender Rejection by Carrier Due to Capacity",
        "similarity_score": 0.5,
    },
}


def build_source_registry(d: docx.Document) -> dict:
    """S0N -> {title, url, status}. status is URL_CHECKED for the 4 sampled
    URLs, CITED for every other real docs.oracle.com citation extracted
    from the document's own hyperlinks — never CONTENT_VALIDATED, since no
    page's content was individually checked against its cited claim."""
    src_re = re.compile(r'^(S\d+)\s*—\s*(.+)$')
    registry = {}
    rels = d.part.rels
    hyperlink_urls_in_order = []
    for child in d.element.body.iter():
        if child.tag.endswith('}hyperlink'):
            rid = child.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
            if rid and rid in rels:
                hyperlink_urls_in_order.append(rels[rid].target_ref)

    url_idx = 0
    for p in d.paragraphs:
        t = p.text.strip()
        m = src_re.match(t)
        if not m:
            continue
        code, title = m.group(1), m.group(2)
        has_link = any(el.tag.endswith('}hyperlink') for el in p._p.iter())
        url = None
        if has_link and url_idx < len(hyperlink_urls_in_order):
            url = hyperlink_urls_in_order[url_idx]
            url_idx += 1
        status = "URL_CHECKED" if url in URL_CHECKED else "CITED"
        registry[code] = {"source_id": code, "title": title, "url": url, "status": status}
    return registry


def parse_document(path: Path):
    """Returns (domains_meta, cases: list[dict]) — one dict per test case
    with all fields needed for ingestion. Walks the body once, tracking
    domain -> scenario -> case context, pairing each case header with its
    field-table (Purpose/Type.../Sources/...) and steps-table
    (#/Action/Expected/Evidence), both confirmed structurally identical
    across all 500 cases before this parser was written."""
    d = docx.Document(str(path))
    source_registry = build_source_registry(d)

    cases = []
    current_domain = None
    current_scenario_id = None
    current_scenario_title = None
    current_scenario_sources = []
    pending_case = None  # {case_id, title, scenario_id, scenario_title, domain}
    tables_seen_for_case = 0

    for child in d.element.body.iterchildren():
        if child.tag.endswith('}p'):
            p = Paragraph(child, d)
            t = p.text.strip()
            if not t:
                continue
            if t in KNOWN_DOMAINS:
                current_domain = t
                continue
            m = PROFILE_RE.match(t)
            if m:
                current_scenario_sources = [s.strip() for s in m.group(3).split(",")]
                continue
            m = CASE_RE.match(t)
            if m:
                pending_case = {
                    "case_id": m.group(1), "case_title": m.group(2),
                    "scenario_id": current_scenario_id, "scenario_title": current_scenario_title,
                    "domain": current_domain, "sources": list(current_scenario_sources),
                }
                tables_seen_for_case = 0
                continue
            m = SCEN_RE.match(t)
            if m:
                current_scenario_id = m.group(1)
                current_scenario_title = m.group(2)
                continue
        elif child.tag.endswith('}tbl'):
            if pending_case is None:
                continue
            t = Table(child, d)
            header0 = t.rows[0].cells[0].text.strip()
            if header0 == "Field":
                fields = {row.cells[0].text.strip(): row.cells[1].text.strip() for row in t.rows[1:]}
                pending_case["fields"] = fields
                tables_seen_for_case += 1
            elif header0 == "#":
                steps = []
                for row in t.rows[1:]:
                    steps.append({
                        "action": row.cells[1].text.strip(),
                        "expected_result": row.cells[2].text.strip(),
                        "evidence": row.cells[3].text.strip(),
                    })
                pending_case["steps"] = steps
                tables_seen_for_case += 1
                if tables_seen_for_case >= 2:
                    cases.append(pending_case)
                    pending_case = None

    return source_registry, cases


def build_tc_dict(case: dict, source_registry: dict) -> dict:
    fields = case.get("fields", {})
    steps = case.get("steps", [])
    scenario_id = case["scenario_id"]
    source_codes = [s for s in case.get("sources", []) if s]
    oracle_source_refs = [source_registry[c] for c in source_codes if c in source_registry]

    overlap = OVERLAP_CLASSIFICATION.get(scenario_id, {
        "classification": "DISTINCT", "related_verified_case_id": None,
        "related_verified_case_name": None, "similarity_score": None,
    })

    type_priority = fields.get("Type / priority", "")
    tc_type = type_priority.split("/")[0].strip() if "/" in type_priority else type_priority
    priority = type_priority.split("/")[-1].strip() if "/" in type_priority else ""

    tc_name = f"{case['case_id']} — {case['scenario_title']} — {case['case_title']}"
    expected_result = steps[-1]["expected_result"] if steps else ""

    return {
        "tc_name": tc_name,
        "scenario_id": scenario_id,
        "case_id": case["case_id"],
        "domain": case["domain"],
        "test_type": tc_type,
        "priority": priority,
        "preconditions": fields.get("Concrete values", ""),
        "steps": steps,
        "expected_result": expected_result,
        "maturity": "DESIGN_ONLY",
        "verification_level": "DOC_GROUNDED",
        "source_grounding": "ORACLE_TIER1_CITED",
        "ui_profile": "classic_otm/classic_non_redwood",
        "automation_ready": False,
        "environment_verified": False,
        "oracle_source_refs": oracle_source_refs,
        "related_verified_case_id": overlap["related_verified_case_id"],
        "similarity_score": overlap["similarity_score"],
        "overlap_classification": overlap["classification"],
        "purpose": fields.get("Purpose", ""),
        "risk": fields.get("Risk", ""),
        "doc_maturity": fields.get("Maturity", ""),
        "doc_automation": fields.get("Automation", ""),
        "doc_navigation_verification": fields.get("Navigation verification", ""),
        "doc_step_detail_level": fields.get("Step-detail level", ""),
    }


def report(source_path: Path, source_registry: dict, cases: list, source_hash: str):
    by_domain = {}
    by_overlap = {"DISTINCT": 0, "DISTINCT_RELATED": 0, "OVERLAPS_VERIFIED_CASE": 0}
    scenario_ids = set()
    for c in cases:
        by_domain.setdefault(c["domain"], 0)
        by_domain[c["domain"]] += 1
        scenario_ids.add(c["scenario_id"])

    tcs = [build_tc_dict(c, source_registry) for c in cases]
    for tc in tcs:
        by_overlap[tc["overlap_classification"]] = by_overlap.get(tc["overlap_classification"], 0) + 1

    total_steps = sum(len(tc["steps"]) for tc in tcs)

    print(f"Source file: {source_path.name}")
    print(f"SHA-256:     {source_hash}")
    print(f"Supersedes:  {SUPERSEDES}")
    print()
    print(f"Scenarios parsed: {len(scenario_ids)}")
    print(f"Cases parsed:     {len(cases)}")
    print(f"Steps parsed:     {total_steps}")
    print()
    print("By domain:")
    for k, v in sorted(by_domain.items()):
        print(f"  {k:48s} {v}")
    print()
    print("By overlap classification:")
    for k, v in by_overlap.items():
        print(f"  {k:28s} {v}")
    print()
    print("Flagged scenarios (council-reviewed):")
    for scen_id, info in OVERLAP_CLASSIFICATION.items():
        print(f"  {scen_id}: {info['classification']} -> related_verified_case_id={info['related_verified_case_id']} "
              f"('{info['related_verified_case_name']}'), similarity={info['similarity_score']}")
    print()
    ref_statuses = {}
    for code, info in source_registry.items():
        ref_statuses[info["status"]] = ref_statuses.get(info["status"], 0) + 1
    print("Oracle source reference register:", len(source_registry), "citations —", ref_statuses)

    existing = get_ingestion_status(source_hash)
    if existing:
        print()
        print(f"IDEMPOTENCY: a completed ingestion run already exists for this exact hash "
              f"(run_id={existing['run_id']}, ingested_at={existing['ingested_at']}, "
              f"case_count={existing['case_count']}). --apply would be a NO-OP.")
    else:
        print()
        print("IDEMPOTENCY: no prior completed ingestion run found for this hash — --apply would proceed.")

    already_indexed = get_ingested_case_count()
    print(f"Design-reference rows currently in kb_tc_index (any source): {already_indexed}")

    return tcs


def apply_ingestion(source_path: Path, source_registry: dict, cases: list, source_hash: str, tcs: list):
    existing = get_ingestion_status(source_hash)
    if existing:
        print(f"Already ingested under run_id={existing['run_id']} — idempotent no-op, 0 rows written.")
        return

    ensure_dirs()
    run_id = f"dr_run_{uuid.uuid4().hex[:12]}"

    # Concurrent-apply guard: reserve this source_hash BEFORE writing any
    # kb_tc_index rows or KB JSON files. If another process already holds
    # (or just finished) an ingestion for this exact hash, this returns
    # False and we exit with zero writes — never a duplicate 500 rows.
    reserved = reserve_ingestion_run(
        run_id=run_id, source_filename=source_path.name, source_hash=source_hash,
        source_version=SOURCE_VERSION, supersedes=SUPERSEDES,
    )
    if not reserved:
        # Re-check: the race was against a completed run (true idempotent
        # no-op) vs. a concurrently in-progress run (different message).
        existing = get_ingestion_status(source_hash)
        if existing:
            print(f"Already ingested under run_id={existing['run_id']} — idempotent no-op, 0 rows written.")
        else:
            print("Another process is currently ingesting this exact document hash "
                  "(reservation held, not yet completed) — exiting with 0 rows written. "
                  "Re-run once that process finishes.")
        return

    ingestion_timestamp = datetime.now(timezone.utc).isoformat()
    by_domain: dict = {}
    for tc in tcs:
        by_domain.setdefault(tc["domain"], []).append(tc)

    total_rows = 0
    try:
        for domain, domain_tcs in by_domain.items():
            kb_id = f"dr_{uuid.uuid4().hex[:8]}"
            entry = {
                "kb_id": kb_id,
                "entry_type": "design_reference",
                "content_class": "DESIGN_REFERENCE",
                "created_at": ingestion_timestamp,
                "source": "design_library_ingestion",
                "review_status": "PENDING_REVIEW",
                "verified_by_human": False,
                "oracle_version": RELEASE,
                "meta": {
                    "module": MODULE,
                    "domain": domain,
                    "source_document_filename": source_path.name,
                    "source_document_hash": source_hash,
                    "source_document_version": SOURCE_VERSION,
                    "supersedes": SUPERSEDES,
                    "ingestion_run_id": run_id,
                    "ingestion_timestamp": ingestion_timestamp,
                    "source_label": "OTM 500-Case Source-Grounded Design Library",
                },
                "test_cases": domain_tcs,
            }
            safe_domain = domain.replace(" ", "_").replace(",", "")[:30]
            fname = SUBDIR_DR / f"kb_{kb_id[3:11]}_{safe_domain}_{RELEASE}.json"
            fname.write_text(json.dumps(entry, indent=2, default=str))

            for tc in domain_tcs:
                index_design_reference_case(
                    kb_entry_id=kb_id, module=MODULE, release=RELEASE, process_name=domain,
                    tc=tc, source_filename=f"design_library:{source_path.name}#{tc['case_id']}",
                    run_id=run_id, source_hash=source_hash, source_version=SOURCE_VERSION,
                    ingestion_timestamp=ingestion_timestamp,
                )
                total_rows += 1
    except Exception as exc:
        print(f"FAILED mid-ingestion ({total_rows} rows written before the error): {exc}")
        print("Rolling back partial writes for this run...")
        result = rollback_ingestion_run(run_id)
        print(f"Rollback complete: {result}")
        raise

    finalize_ingestion_run(
        run_id=run_id,
        scenario_count=len({tc["scenario_id"] for tc in tcs}), case_count=len(tcs),
        step_count=sum(len(tc["steps"]) for tc in tcs),
    )
    print(f"Ingested {total_rows} rows across {len(by_domain)} domain files. run_id={run_id}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--rollback", metavar="RUN_ID", default=None,
                     help="Failure-recovery/explicit-revert path: deletes every kb_tc_index row "
                          "and KB JSON file written under this run_id, and frees its source_hash "
                          "so a corrected re-ingestion can proceed.")
    ap.add_argument("--source", default=str(DEFAULT_SOURCE_PATH))
    args = ap.parse_args()

    if args.rollback:
        result = rollback_ingestion_run(args.rollback)
        print(f"Rollback result: {result}")
        return

    if sum([args.dry_run, args.apply]) != 1:
        print("Specify exactly one of --dry-run / --apply / --rollback RUN_ID")
        sys.exit(2)

    source_path = Path(args.source)
    if not source_path.exists():
        print(f"Source file not found: {source_path}")
        sys.exit(1)

    source_hash = compute_document_hash(source_path)
    source_registry, cases = parse_document(source_path)
    tcs = report(source_path, source_registry, cases, source_hash)

    if args.apply:
        print()
        apply_ingestion(source_path, source_registry, cases, source_hash, tcs)


if __name__ == "__main__":
    main()
