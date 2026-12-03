#!/usr/bin/env python3
"""
Backfill the four grounded "What's New" fields — effort, how_to_enable,
how_to_use, benefits — plus is_ai_related onto EXISTING release-feature
catalog records (data/release_features/{release}.json).

Context (2026-08-11): the per-release feature catalog was originally extracted
before these fields existed. This one-off, idempotent script re-fetches the
same verified Oracle readiness sources, re-runs the (now extended) structured
extraction, and merges ONLY the new fields onto records that already exist,
matched by feature_id (taxonomy-derived from feature_name, so stable across
runs).

Deliberate non-goals (per the approved plan):
  * It NEVER adds a net-new feature it happens to discover — a full
    re-ingestion (release_ingester.ingest_release) is the right place for
    that. Newly-surfaced features are logged and skipped.
  * It NEVER fabricates the new fields — they come only from the live source
    text via _extract_structured_features, which returns null when the page
    doesn't state them.
  * It only touches release files that already exist on disk (26B, 26C today;
    there is no 26A.json).

Usage:
    .venv/bin/python3 scripts/backfill_release_feature_fields.py --dry-run
    .venv/bin/python3 scripts/backfill_release_feature_fields.py 26B 26C
    .venv/bin/python3 scripts/backfill_release_feature_fields.py            # all existing
"""
import argparse
import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import httpx  # noqa: E402

from core.copilot.ingestion.release_ingester import (  # noqa: E402
    _MAX_PAGES_PER_SOURCE, _REQUEST_DELAY, _REQUEST_TIMEOUT,
    _discover_content_links, _extract_structured_features, _fetch_with_final_url,
    _parse_html,
)
from core.oracle_intelligence.feature_taxonomy import FeatureTaxonomy  # noqa: E402
from core.source_catalog import SourceCatalog  # noqa: E402

_FEATURES_DIR = REPO_ROOT / "data" / "release_features"
_NEW_FIELDS = ("effort", "how_to_enable", "how_to_use", "benefits", "is_ai_related")


def _existing_release_files() -> list:
    if not _FEATURES_DIR.exists():
        return []
    return sorted(p.stem for p in _FEATURES_DIR.glob("*.json"))


def _load_catalog(release: str) -> dict:
    """Return {module: [features]} for a release, tolerant of both file shapes."""
    path = _FEATURES_DIR / f"{release.upper()}.json"
    data = json.loads(path.read_text())
    if isinstance(data, dict) and "modules" in data:
        return data.get("modules", {}) or {}
    return data


def _reextract_release(release: str) -> dict:
    """Re-fetch this release's sources and re-run extraction. Returns
    {feature_id: feature_record} keyed by the taxonomy feature_id, so results
    line up with the existing catalog's feature_id.

    Uses the taxonomy's READ-ONLY match() to resolve each re-extracted feature
    to its already-registered feature_id — never register(), which would mutate
    the shared taxonomy (append aliases / create entries) as a side effect of a
    backfill that is only meant to enrich existing catalog records."""
    sources = SourceCatalog().get_release_sources(release.upper())
    if not sources:
        print(f"  [{release}] no source URLs configured — skipping re-extraction")
        return {}

    taxonomy = FeatureTaxonomy()
    module_texts: dict = {}
    with httpx.Client(timeout=_REQUEST_TIMEOUT) as client:
        for _label, module_code, url in sources:
            queue = [url]
            visited: set = set()
            budget = _MAX_PAGES_PER_SOURCE
            while queue and budget > 0:
                current = queue.pop(0)
                if current in visited:
                    continue
                visited.add(current)
                time.sleep(_REQUEST_DELAY)
                html, final_url = _fetch_with_final_url(current, client)
                if not html:
                    continue
                if release.lower() not in final_url.lower():
                    continue  # release-mismatch guard (redirected off-release)
                page = _parse_html(html, final_url)
                budget -= 1
                if page:
                    full_text = f"{page['title']}. {page['breadcrumb']}. {page['text']}"
                    module_texts.setdefault(module_code, []).append(full_text[:4000])
                for child in _discover_content_links(html, final_url):
                    if child not in visited:
                        queue.append(child)

    by_id: dict = {}
    for module, texts in module_texts.items():
        feats = _extract_structured_features("\n\n".join(texts), module, release.upper())
        for feat in feats:
            # Read-only lookup — resolve to the existing feature_id without
            # mutating the taxonomy. A feature that doesn't resolve is a
            # newly-surfaced one; _enrich() logs+skips it (backfill never adds).
            fid = taxonomy.match(module, feat["feature_name"], min_score=0.6)
            if fid:
                by_id[fid] = feat
    return by_id


def _enrich(existing: dict, reextracted: dict) -> tuple:
    """Merge new fields from reextracted onto existing records in place.
    Returns (enriched_count, field_fill_count, skipped_new_count)."""
    enriched = 0
    fields_filled = 0
    matched_ids = set()
    for module, feats in existing.items():
        for rec in feats:
            fid = rec.get("feature_id")
            src = reextracted.get(fid)
            if not src:
                continue
            matched_ids.add(fid)
            touched = False
            for field in _NEW_FIELDS:
                if field not in src:
                    continue
                # Only fill when we don't already have a real value — never
                # overwrite an existing non-null with a fresh extraction, and
                # never write a null over a real value.
                current = rec.get(field)
                incoming = src.get(field)
                if field == "is_ai_related":
                    if field not in rec:
                        rec[field] = bool(incoming)
                        touched = True
                        fields_filled += 1
                    continue
                if current in (None, "", ) and incoming not in (None, ""):
                    rec[field] = incoming
                    touched = True
                    fields_filled += 1
            if touched:
                enriched += 1
    skipped_new = len([fid for fid in reextracted if fid not in matched_ids])
    return enriched, fields_filled, skipped_new


def _write_catalog(release: str, modules: dict) -> None:
    path = _FEATURES_DIR / f"{release.upper()}.json"
    payload = {
        "_meta": {
            "release": release.upper(),
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "source": "scripts/backfill_release_feature_fields.py",
            "extension_policy": (
                "Do NOT add or edit effort / how_to_enable / how_to_use / benefits "
                "from general or training LLM knowledge — only from the real ingested "
                "Oracle readiness-doc text. A null field is correct when the source "
                "doc did not state it."
            ),
        },
        "modules": modules,
    }
    path.write_text(json.dumps(payload, indent=2))


def main() -> int:
    from core.source_authorization import decision as _auth_decision  # ADR-100: collection needs an allowed/conditional row
    _d = _auth_decision("oracle_readiness", "automated_collection")
    if not _d["allowed"]:
        print("blocked by source authorization (ADR-100): " + _d["reason"])
        return 2
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("releases", nargs="*", help="releases to backfill (default: all existing)")
    ap.add_argument("--dry-run", action="store_true", help="report counts without writing")
    args = ap.parse_args()

    releases = [r.upper() for r in args.releases] or _existing_release_files()
    if not releases:
        print("No release-feature files found in", _FEATURES_DIR)
        return 1

    print(f"Backfilling {len(releases)} release(s): {', '.join(releases)}"
          + (" (dry-run)" if args.dry_run else ""))
    for release in releases:
        path = _FEATURES_DIR / f"{release}.json"
        if not path.exists():
            print(f"  [{release}] no catalog file on disk — skipping (backfill never creates new files)")
            continue
        existing = _load_catalog(release)
        existing_total = sum(len(v) for v in existing.values())
        reextracted = _reextract_release(release)
        enriched, fields_filled, skipped_new = _enrich(existing, reextracted)
        print(f"  [{release}] existing={existing_total} records | "
              f"re-extracted={len(reextracted)} | enriched={enriched} records "
              f"({fields_filled} fields filled) | skipped {skipped_new} newly-discovered")
        if not args.dry_run and enriched:
            _write_catalog(release, existing)
            print(f"  [{release}] written to {path.name}")
        elif args.dry_run:
            print(f"  [{release}] dry-run — not written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
