#!/usr/bin/env python3
"""Read-only duplicate analysis of knowledge_base/oracle_docs. Deletes and rewrites nothing.

Writes data/oracle_knowledge/kb_duplicate_analysis.json (counts by class) and kb_dedup_manifest.json (a DRY-RUN proposal: which
entry would be kept per chapter URL and which would be quarantined, with reasons). Applying the manifest is a separate, approved,
reversible step (move to a quarantine folder, never delete).
"""
from __future__ import annotations

import collections
import glob
import hashlib
import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "oracle_knowledge"
VOLATILE = {"kb_id", "created_at", "expires_at", "usage_count"}


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", t.lower())).strip()


def h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def shingles(t: str, n: int = 8) -> set:
    w = norm(t).split()
    return {" ".join(w[i:i + n]) for i in range(0, max(1, len(w) - n + 1), 4)}


def main() -> None:
    entries = []
    for f in sorted(glob.glob(str(ROOT / "knowledge_base/oracle_docs/*.json"))):
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        d["_file"] = str(Path(f).relative_to(ROOT))
        entries.append(d)
    chap = [e for e in entries if e.get("entry_type") == "oracle_docs_chapter"]
    guide = [e for e in entries if e.get("entry_type") == "oracle_docs_guide"]
    by_url = collections.defaultdict(list)
    for e in chap:
        by_url[e["chapter_url"].split("#")[0]].append(e)
    cls = collections.Counter()
    manifest, ex = [], []
    chars_total = sum(len(e.get("content", "")) for e in chap)
    chars_dupe = 0
    for url, g in by_url.items():
        g.sort(key=lambda e: (e["created_at"], e["kb_id"]))
        keep = g[0]
        kh = h(json.dumps({k: v for k, v in keep.items() if k not in VOLATILE | {"_file"}}, sort_keys=True))
        kn = h(norm(keep.get("content", "")))
        ks = shingles(keep.get("content", ""))
        for e in g[1:]:
            eh = h(json.dumps({k: v for k, v in e.items() if k not in VOLATILE | {"_file"}}, sort_keys=True))
            en = h(norm(e.get("content", "")))
            if eh == kh:
                c = "exact_duplicate"
            elif en == kn:
                c = "normalized_content_duplicate"
            else:
                es = shingles(e.get("content", ""))
                j = len(ks & es) / max(1, len(ks | es))
                if keep.get("meta", {}).get("module") != e.get("meta", {}).get("module") or keep.get("guide_title") != e.get("guide_title"):
                    c = "same_chapter_different_guide_or_module (review: possibly legitimate)"
                elif j >= 0.8:
                    c = "overlapping_chunk_j>=0.8"
                else:
                    c = "same_url_different_content_j<0.8 (review: possible release/variant drift)"
            cls[c] += 1
            if c.startswith(("exact", "normalized")):
                chars_dupe += len(e.get("content", ""))
            manifest.append({"chapter_url": url, "keep": keep["_file"], "quarantine": e["_file"], "class": c,
                             "action": "move_to_quarantine" if c.startswith(("exact", "normalized")) else "hold_for_review"})
            if len(ex) < 3 and c.startswith("exact"):
                ex.append({"keep": keep["_file"], "dup": e["_file"]})
    guide_by_code = collections.Counter(e["meta"].get("guide_code") for e in guide)
    gh = collections.defaultdict(set)
    for e in guide:
        gh[e["meta"].get("guide_code")].add(h(json.dumps({k: v for k, v in e.items() if k not in VOLATILE | {"_file"}}, sort_keys=True)))
    runs = collections.Counter(e["created_at"][:13] for e in entries)
    res = {
        "_meta": {"generated_by": "scripts/analyze_kb_duplicates.py", "generated_on": date.today().isoformat(), "read_only": True,
                  "note": "Dry-run proposal only. Nothing was deleted, moved or rewritten."},
        "entries": len(entries), "chapter_entries": len(chap), "guide_summary_entries": len(guide),
        "unique_chapter_urls": len(by_url), "guide_codes": len(guide_by_code),
        "guide_summaries_per_guide": dict(collections.Counter(guide_by_code.values())),
        "guide_summaries_distinct_content_per_guide": dict(collections.Counter(len(v) for v in gh.values())),
        "releases_present": dict(collections.Counter(e.get("oracle_version") for e in entries)),
        "chapter_duplicates_by_class": dict(cls), "chapter_duplicate_entries_total": sum(cls.values()),
        "chars_in_chapter_entries": chars_total, "chars_in_exact_or_normalized_duplicates": chars_dupe,
        "ingestion_batches_by_hour": dict(sorted(runs.items())),
        "arithmetic": "earlier figure 4,967 = 6,118 all entries - 1,151 unique chapters; it wrongly counted 406 guide summaries as chapter duplicates",
    }
    (OUT / "kb_duplicate_analysis.json").write_text(json.dumps(res, indent=2) + "\n")
    (OUT / "kb_dedup_manifest.json").write_text(json.dumps({"_meta": res["_meta"], "rows": manifest}, indent=1) + "\n")
    print(json.dumps({k: v for k, v in res.items() if k != "ingestion_batches_by_hour"}, indent=1))


if __name__ == "__main__":
    main()
