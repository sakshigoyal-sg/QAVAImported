#!/usr/bin/env python3
"""Coverage audit of the approved Oracle guide catalog against what the knowledge base holds.

Per guide in core/copilot/ingestion/oracle_product_docs_ingester.py::GUIDE_CATALOG: chapters Oracle lists in the guide's table
of contents (one polite request per guide, cached), unique chapter URLs we hold under knowledge_base/oracle_docs/, duplicate
entries, and the gap. Source access failures are recorded as such (never worked around). Output:
data/oracle_knowledge/coverage_audit.json. Network: table-of-contents pages only, REQUEST_DELAY between requests.

    python3 scripts/audit_oracle_coverage.py [--refresh]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.copilot.ingestion import oracle_product_docs_ingester as ing  # noqa: E402

CACHE = ROOT / "outputs" / "oracle_docs_cache" / "toc"
OUT = ROOT / "data" / "oracle_knowledge" / "coverage_audit.json"
KB = ROOT / "knowledge_base" / "oracle_docs"


def held_by_guide() -> dict:
    held = defaultdict(lambda: {"entries": 0, "urls": set()})
    for f in KB.glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        m = d.get("meta", {})
        code = m.get("guide_code")
        if not code:
            continue
        held[code]["entries"] += 1
        url = d.get("chapter_url") or m.get("chapter_url")
        if url:
            held[code]["urls"].add(url.split("#")[0])
    return held


def main() -> int:
    from core.source_authorization import decision as _auth_decision  # ADR-100: collection needs an allowed/conditional row
    _d = _auth_decision("oracle_help_center_docs", "automated_collection")
    if not _d["allowed"]:
        print("blocked by source authorization (ADR-100): " + _d["reason"])
        return 2
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    ing.MAX_CHAPTERS = 100000
    held = held_by_guide()
    rows, failures = [], []
    with httpx.Client() as c:
        for code, title, pillar, module, url in ing.GUIDE_CATALOG:
            toc = ing._toc_url(url)
            f = CACHE / (hashlib.sha256(toc.encode()).hexdigest()[:16] + ".json")
            if f.exists() and not a.refresh:
                links = json.loads(f.read_text())
            else:
                time.sleep(ing.REQUEST_DELAY)
                html = ing._fetch(toc, c)
                links = ing._extract_chapter_links(html, toc) if html else None
                if links is not None:
                    f.write_text(json.dumps(links))
            h = held.get(code, {"entries": 0, "urls": set()})
            if links is None:
                failures.append(code)
                toc_n = None
            else:
                toc_n = len(links)
            rows.append({
                "guide_code": code, "title": title, "pillar": pillar, "module": module, "toc_url": toc,
                "toc_chapters": toc_n, "kb_entries": h["entries"], "kb_unique_chapters": len(h["urls"]),
                "duplicate_entries": h["entries"] - len(h["urls"]) if h["urls"] else 0,
                "chapter_gap": None if toc_n is None else max(0, toc_n - len(h["urls"])),
                "coverage_pct": None if not toc_n else round(100 * len(h["urls"]) / toc_n, 1),
            })
    by_pillar = defaultdict(lambda: {"guides": 0, "toc_chapters": 0, "kb_unique_chapters": 0, "kb_entries": 0})
    for r in rows:
        p = by_pillar[r["pillar"]]
        p["guides"] += 1
        p["toc_chapters"] += r["toc_chapters"] or 0
        p["kb_unique_chapters"] += r["kb_unique_chapters"]
        p["kb_entries"] += r["kb_entries"]
    out = {
        "_meta": {"generated_by": "scripts/audit_oracle_coverage.py", "generated_on": date.today().isoformat(),
                  "scope": "approved guide catalog only; EPM, OIC, FDI, Redwood, Modern Best Practices, AI Agent Studio have no approved catalog entries (ADR-095, unverified)",
                  "toc_unreachable": failures, "sme_review": "pending"},
        "by_pillar": by_pillar, "guides": rows,
    }
    OUT.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(by_pillar, indent=1))
    print("toc unreachable:", failures)
    return 0


if __name__ == "__main__":
    sys.exit(main())
