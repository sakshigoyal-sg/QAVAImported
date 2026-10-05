#!/usr/bin/env python3
"""
Load the external, already-QC'd Oracle release audit artifacts into the
portal's new structured knowledge-layer tables (core/release_knowledge.py).

This is the ingestion step identified as the #1/#2 Critical gap in
analysis/portal_knowledge_gaps.md: change_register.json, permanent_oracle_
fusion_knowledge.json, and work/image_evidence_26D.json exist, QC'd, outside
this repo, with no path into the portal. This script is that path.

It performs NO reclassification, NO new image inspection, and NO invented
relationships — every field it writes is copied verbatim from the already-
verified source files (see analysis/audit_change_log.md for their QC history).
Re-running this script for the same release is a safe, idempotent upsert
(core/release_knowledge.py's upsert functions), not a duplicate-row insert.

Usage:
    .venv/bin/python3 scripts/ingest_release_knowledge.py --release 26D
    .venv/bin/python3 scripts/ingest_release_knowledge.py --release 26D --dry-run
    .venv/bin/python3 scripts/ingest_release_knowledge.py --permanent-only
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from dotenv import load_dotenv  # noqa: E402
load_dotenv(REPO_ROOT / ".env")

import core.release_knowledge as rk  # noqa: E402
from core.database import init_db  # noqa: E402
from core.knowledge_graph.graph import KnowledgeGraph  # noqa: E402
from core.knowledge_graph.ingestion import submit_observations  # noqa: E402
from core.knowledge_graph.producers import release_relationships  # noqa: E402

# External workspace this session's prior audit phase produced and QC'd.
# Not part of this repo — see CLAUDE.md's Knowledge Layer non-goals (#4,
# smallest pipeline closing the current gap) for why this stays a path
# constant here rather than being copied into the repo wholesale.
_EXTERNAL_ANALYSIS_DIR = Path(
    "/Users/shailesh.goyal/Downloads/New Oracle Prospects/Oracle 26C Automation/analysis"
)
_EXTERNAL_WORK_DIR = _EXTERNAL_ANALYSIS_DIR / "work"

_REGISTER_FILES = {
    "26D": _EXTERNAL_ANALYSIS_DIR / "change_register.json",
    "26C": _EXTERNAL_ANALYSIS_DIR / "change_register_26C.json",
}
_IMAGE_EVIDENCE_FILES = {
    "26D": _EXTERNAL_WORK_DIR / "image_evidence_26D.json",
}
_PERMANENT_KNOWLEDGE_FILE = _EXTERNAL_ANALYSIS_DIR / "permanent_oracle_fusion_knowledge.json"
_RELATIONSHIPS_FILES = {
    "26D": _EXTERNAL_ANALYSIS_DIR / "oracle_fusion_26d_relationships.json",
}


def _load_json(path: Path):
    if not path.exists():
        return None
    return json.loads(path.read_text())


async def ingest_release_features(release: str, dry_run: bool) -> int:
    path = _REGISTER_FILES.get(release.upper())
    if path is None:
        print(f"No known register path for release {release!r} — add one to _REGISTER_FILES.")
        return 0
    data = _load_json(path)
    if data is None:
        print(f"Register not found at {path} — nothing to ingest for {release}.")
        return 0
    rows = data if isinstance(data, list) else data.get("features", data.get("rows", []))
    print(f"{release}: {len(rows)} rows read from {path.name}")
    if dry_run:
        print(f"  dry-run — would upsert {len(rows)} release_features rows")
        return len(rows)
    for row in rows:
        await rk.upsert_release_feature(release, row, source=str(path))
    count = await rk.count_release_features(release)
    print(f"  ingested. release_features now has {count} rows for {release}.")
    return len(rows)


async def ingest_image_evidence(release: str, dry_run: bool) -> int:
    path = _IMAGE_EVIDENCE_FILES.get(release.upper())
    if path is None:
        print(f"No known image-evidence path for release {release!r} — skipping.")
        return 0
    data = _load_json(path)
    if data is None:
        print(f"Image evidence not found at {path} — skipping.")
        return 0
    # work/image_evidence_26D.json is keyed by change_id -> one AGGREGATE
    # per-feature record (confirmed by direct inspection: {status, summary,
    # n_inspected, n_insufficient, n_adds, n_redwood_look, n_ai_ui} — not a
    # per-image breakdown, and it carries no structured contradiction flag,
    # only free prose in `summary`). One row per change_id, not per image —
    # image_path is intentionally left blank (no per-image identity exists in
    # this source); contradiction_found stays 0 (honest: this source doesn't
    # carry that signal structurally, only quality_control.md's prose does).
    flat_rows = []
    for change_id, agg in (data.items() if isinstance(data, dict) else []):
        if not isinstance(agg, dict):
            continue
        n_inspected = int(agg.get("n_inspected", 0) or 0)
        flat_rows.append({
            "change_id": change_id,
            "image_path": "",
            "inspected": n_inspected > 0,
            "legible": "",
            "adds_detail": f"{agg.get('n_adds', 0)}/{n_inspected} add detail beyond text",
            "contradiction_found": False,
            "finding_text": agg.get("summary", agg.get("status", "")),
        })
    print(f"{release}: {len(flat_rows)} image-evidence rows flattened from {path.name}")
    if dry_run:
        print(f"  dry-run — would replace release_image_evidence rows for {release}")
        return len(flat_rows)
    await rk.delete_release_image_evidence(release)
    n = await rk.insert_image_evidence_batch(release, flat_rows)
    print(f"  ingested {n} image-evidence rows for {release}.")
    return n


async def ingest_relationships_to_kg(release: str, dry_run: bool) -> dict:
    path = _RELATIONSHIPS_FILES.get(release.upper())
    if path is None:
        print(f"No known relationships-file path for release {release!r} — skipping KG producer.")
        return {}
    data = _load_json(path)
    if data is None:
        print(f"Relationships file not found at {path} — skipping.")
        return {}
    features = data.get("features", [])
    print(f"{release}: {len(features)} relationship records read from {path.name}")
    if dry_run:
        print(f"  dry-run — would submit ~{len(features)} CHANGE entities + edges to the KG")
        return {"would_submit": len(features)}
    batch = release_relationships.build_observation_batch(release, features)
    kg = KnowledgeGraph()
    result = submit_observations(kg, batch)
    print(f"  KG producer: {result.entities_created} created, {result.entities_merged} merged, "
          f"{result.edges_written} edges written, {len(result.errors)} errors")
    if result.errors:
        print(f"  first few errors: {result.errors[:5]}")
    return {
        "entities_created": result.entities_created,
        "entities_merged": result.entities_merged,
        "edges_written": result.edges_written,
        "errors": len(result.errors),
    }


async def ingest_permanent_knowledge(dry_run: bool) -> int:
    data = _load_json(_PERMANENT_KNOWLEDGE_FILE)
    if data is None:
        print(f"Permanent knowledge not found at {_PERMANENT_KNOWLEDGE_FILE} — skipping.")
        return 0
    derived_from = json.dumps(data.get("_meta", {}).get("derived_from", []))
    total = 0
    # oracle_structural_concepts / implementation_knowledge / testing_knowledge
    # each: list of {concept|pattern, description, durable, evidence_example}
    for category in ("oracle_structural_concepts", "implementation_knowledge", "testing_knowledge"):
        for entry in data.get(category, []):
            name = entry.get("concept") or entry.get("pattern") or ""
            if not name:
                continue
            total += 1
            if dry_run:
                continue
            await rk.upsert_durable_pattern(
                category=category, name=name,
                description=entry.get("description", ""),
                evidence_example=entry.get("evidence_example", ""),
                durable=bool(entry.get("durable", True)),
                derived_from=derived_from,
            )
    # relationship_knowledge is a single object, not a list — store it as one
    # named pattern so it's reachable the same way as the others.
    rel = data.get("relationship_knowledge")
    if rel:
        total += 1
        if not dry_run:
            await rk.upsert_durable_pattern(
                category="relationship_knowledge", name="feature_relationship_chain",
                description=json.dumps({"chain": rel.get("chain", []), "notes": rel.get("notes", [])}),
                evidence_example=json.dumps(rel.get("worked_example", {})),
                durable=True, derived_from=derived_from,
            )
    print(f"permanent knowledge: {total} durable patterns {'would be ' if dry_run else ''}ingested")
    return total


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", default="", help="Release to ingest (e.g. 26D, 26C)")
    parser.add_argument("--permanent-only", action="store_true",
                         help="Only ingest permanent_oracle_fusion_knowledge.json")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    await init_db()

    if args.permanent_only:
        await ingest_permanent_knowledge(args.dry_run)
        return

    if not args.release:
        parser.error("--release is required unless --permanent-only is set")

    await ingest_release_features(args.release, args.dry_run)
    await ingest_image_evidence(args.release, args.dry_run)
    await ingest_relationships_to_kg(args.release, args.dry_run)
    await ingest_permanent_knowledge(args.dry_run)


if __name__ == "__main__":
    asyncio.run(main())
