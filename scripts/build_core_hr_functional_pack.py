#!/usr/bin/env python3
"""Index Oracle's two Global Human Resources guides by Core HR topic, with provenance.

Sources (approved, docs/KNOWLEDGE_SOURCES.md Tier 1): the guides `fawhr` (Using Global Human Resources) and
`faigh` (Implementing Global Human Resources) on docs.oracle.com, fetched with the existing
core/copilot/ingestion/oracle_product_docs_ingester.py fetcher at its polite request rate. Chapter pages are cached
under outputs/ (gitignored) so a re-run does not refetch.

Output: data/oracle_knowledge/core_hr_functional.json. For each topic: the matching chapters (guide, title, URL, a
short verbatim excerpt) and an empty process template. Nothing is written from model memory. Topic matching is by
chapter title keywords (TOPICS below), so every listed chapter is a real Oracle page; whether it answers the topic
is for the SME to confirm. The process template stays `not_yet_extracted` until each field is filled from a cited
chapter and reviewed.

    python3 scripts/build_core_hr_functional_pack.py [--refresh] [--max-chapters 400]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import Dict, List

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.copilot.ingestion import oracle_product_docs_ingester as ing  # noqa: E402

GUIDES = ("fawhr", "faigh")
CACHE = ROOT / "outputs" / "oracle_docs_cache"
OUT = ROOT / "data" / "oracle_knowledge" / "core_hr_functional.json"
EXCERPT = 600
MAX_PER_TOPIC = 12

TOPICS: Dict[str, List[str]] = {
    "enterprise_structures": ["enterprise structure", "enterprise configuration", "management structure", "divisions"],
    "legal_employers_and_entities": ["legal entit", "legal employer", "legal jurisdiction", "legal authorit"],
    "business_units": ["business unit"],
    "departments": ["department"],
    "workforce_structures": ["workforce structure"],
    "jobs": [r"\bjobs?\b", "job famil"],
    "positions": [r"\bpositions?\b"],
    "grades": [r"\bgrades?\b"],
    "locations": [r"\blocations?\b"],
    "person_records": ["person number", "person name", "person record", "person spotlight", "personal details", "contacts"],
    "work_relationships": ["work relationship"],
    "employment_assignments": [r"\bassignments?\b"],
    "hire_and_rehire": [r"\bhire", "rehire", "pending worker"],
    "transfers": ["transfer"],
    "promotions": ["promot"],
    "manager_changes": ["manager", "direct report"],
    "multiple_assignments": ["multiple assignment", "additional assignment", "primary assignment"],
    "contingent_workers": ["contingent", "placement"],
    "termination": ["terminat"],
    "reinstatement": ["reinstat", "reversing termination", "reverse termination"],
    "effective_dating": ["effective date", "effective-dat", "date-effective", "correction", "start date", "future-dated"],
    "hcm_data_roles": ["data role", "role provisioning", "role mapping", "role deprovisioning"],
    "security_profiles": ["security profile"],
    "areas_of_responsibility": ["area of responsibility", "areas of responsibility"],
    "approval_workflows": ["approval"],
    "journeys": ["journey", "checklist"],
    "payroll_dependencies": ["payroll"],
    "absence_dependencies": ["absence"],
    "compensation_dependencies": ["compensation", "salary"],
    "multi_country_variations": ["country", "legislat", "localization", "global transfer", "territor"],
}

TEMPLATE_FIELDS = [
    "business_objective", "prerequisites", "configuration_dependencies", "business_roles", "required_data",
    "process_sequence", "business_rules", "expected_outcomes", "negative_scenarios", "exception_scenarios",
    "security_scenarios", "downstream_dependencies", "release_information", "supported_integration_mechanisms",
]


def fetch_chapters(max_chapters: int, refresh: bool) -> List[dict]:
    ing.MAX_CHAPTERS = max_chapters
    CACHE.mkdir(parents=True, exist_ok=True)
    out: List[dict] = []
    with httpx.Client() as client:
        for g in ing.GUIDE_CATALOG:
            if g[0] not in GUIDES:
                continue
            code, guide_title, _pillar, _module, index_url = g
            toc = ing._toc_url(index_url)
            toc_html = ing._fetch(toc, client)
            if not toc_html:
                print(f"{code}: TOC not reachable, skipping", file=sys.stderr)
                continue
            for url in ing._extract_chapter_links(toc_html, toc):
                f = CACHE / (hashlib.sha256(url.encode()).hexdigest()[:20] + ".json")
                if f.exists() and not refresh:
                    ch = json.loads(f.read_text())
                else:
                    time.sleep(ing.REQUEST_DELAY)
                    html = ing._fetch(url, client)
                    ch = ing._extract_chapter_text(html, url) if html else None
                    f.write_text(json.dumps(ch))
                if ch:
                    out.append({"guide_code": code, "guide_title": guide_title, **ch})
    return out


def build(chapters: List[dict]) -> dict:
    topics = {}
    for name, kws in TOPICS.items():
        pats = [re.compile(k, re.I) for k in kws]
        scored = []
        for ch in chapters:
            hay = (ch["title"] + " " + ch["url"].rsplit("/", 1)[-1].replace("-", " ")).lower()
            n = sum(1 for p in pats if p.search(hay))
            if n:
                scored.append((n, ch))
        scored.sort(key=lambda x: (-x[0], x[1]["title"]))
        topics[name] = {
            "chapters": [
                {"guide": c["guide_code"], "title": c["title"], "url": c["url"],
                 "excerpt": " ".join(c["text"].split())[:EXCERPT]}
                for _, c in scored[:MAX_PER_TOPIC]
            ],
            "matched_total": len(scored),
            "process_template": {k: None for k in TEMPLATE_FIELDS},
            "extraction_status": "not_yet_extracted",
        }
    return {
        "_meta": {
            "pack": "core_hr_functional",
            "generated_by": "scripts/build_core_hr_functional_pack.py",
            "generated_on": date.today().isoformat(),
            "sources": [f"docs.oracle.com guide {c}" for c in GUIDES],
            "scope": "Functional (not quarterly-release) knowledge: where Oracle documents each Core HR topic.",
            "chapters_indexed": len(chapters),
            "matching": "chapter-title keywords (TOPICS in the script); a match means the page exists and is related, not that it answers the topic",
            "sme_review": "pending",
            "sme_reviewed_by": None,
            "extension_policy": "Fill a process_template field only from a cited chapter above; never from general knowledge.",
            "known_limits": [
                "Release applicability is that of the ingested guide edition (see each URL); not cross-checked per release.",
                "Topics with few or no matched chapters are documentation gaps in these two guides, not proof the topic is undocumented elsewhere.",
                "Navigation, privileges, role names and API payloads are deliberately absent.",
            ],
        },
        "topics": topics,
    }


def main() -> int:
    from core.source_authorization import decision as _auth_decision  # ADR-100: collection needs an allowed/conditional row
    _d = _auth_decision("oracle_help_center_docs", "automated_collection")
    if not _d["allowed"]:
        print("blocked by source authorization (ADR-100): " + _d["reason"])
        return 2
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--max-chapters", type=int, default=400)
    a = ap.parse_args()
    chapters = fetch_chapters(a.max_chapters, a.refresh)
    pack = build(chapters)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(pack, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"indexed {len(chapters)} chapters; " + ", ".join(f"{k}={v['matched_total']}" for k, v in pack["topics"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
