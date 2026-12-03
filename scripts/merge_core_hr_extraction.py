#!/usr/bin/env python3
"""Merge extracted Core HR process knowledge into data/oracle_knowledge/core_hr_functional.json, verifying provenance.

Input: one or more extraction JSON files (topic -> {fields, sources, coverage_note}); each field item is
{statement, quote, source_url}. A statement is kept only if its quote is a contiguous substring of the cached text of the
chapter at source_url (outputs/oracle_docs_cache, built by build_core_hr_functional_pack.py), compared exactly, then with
whitespace normalised. Anything else is dropped and counted. Nothing is written from memory; the merged topics keep
sme_review: pending.

    python3 scripts/merge_core_hr_extraction.py structures.json lifecycle.json security.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "data" / "oracle_knowledge" / "core_hr_functional.json"
CACHE = ROOT / "outputs" / "oracle_docs_cache"
FIELDS = [
    "business_purpose", "prerequisites", "configuration", "required_data", "responsible_roles", "business_rules",
    "process_sequence", "expected_outcomes", "negative_scenarios", "exceptions", "security_restrictions",
    "cross_module_dependencies", "supported_interfaces",
]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def load_texts() -> dict:
    texts = {}
    for f in CACHE.glob("*.json"):
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        if d and d.get("url"):
            texts[d["url"]] = d.get("text", "")
    return texts


def main(paths: list) -> int:
    texts = load_texts()
    pack = json.loads(PACK.read_text())
    stats = {"kept": 0, "dropped_no_source": 0, "dropped_quote_not_found": 0, "unknown_topic": 0}
    dropped = []
    for p in paths:
        data = json.loads(Path(p).read_text())
        for topic, body in data.items():
            if topic not in pack["topics"]:
                stats["unknown_topic"] += 1
                continue
            out_fields = {k: [] for k in FIELDS}
            for field, items in (body.get("fields") or {}).items():
                if field not in out_fields:
                    continue
                for it in items or []:
                    url, quote = it.get("source_url", ""), it.get("quote", "")
                    text = texts.get(url)
                    if text is None:
                        stats["dropped_no_source"] += 1
                        dropped.append((topic, field, "no cached source", it.get("statement", "")[:80]))
                        continue
                    if quote and (quote in text or _norm(quote) in _norm(text)):
                        out_fields[field].append({"statement": it["statement"], "quote": quote, "source_url": url})
                        stats["kept"] += 1
                    else:
                        stats["dropped_quote_not_found"] += 1
                        dropped.append((topic, field, "quote not found", it.get("statement", "")[:80]))
            t = pack["topics"][topic]
            t["process_knowledge"] = out_fields
            t["process_sources"] = body.get("sources", [])
            t["coverage_note"] = body.get("coverage_note", "")
            t["extraction_status"] = "extracted_quotes_machine_verified_sme_pending"
            t["verification"] = "every quote is a substring of the cached Oracle chapter text; whether the statement is a correct reading is SME-pending"
            t["release_applicability"] = "edition of the docs.oracle.com guide as fetched on the generation date; not cross-checked per release"
            t.pop("process_template", None)
    pack["_meta"]["extraction"] = {
        "script": "scripts/merge_core_hr_extraction.py",
        "statements_kept": stats["kept"],
        "dropped": {k: v for k, v in stats.items() if k.startswith("dropped")},
        "note": "chapter text in the cache is capped at 8,000 characters per chapter, so long chapters are partly read",
    }
    PACK.write_text(json.dumps(pack, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(stats))
    for d in dropped[:10]:
        print("DROPPED", d)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
