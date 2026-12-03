#!/usr/bin/env python3
"""Verify benchmark items against the local approved sources. Exit 1 on any failure.

    python3 evaluation/oracle_benchmark/verify_items.py [drafts/*.json ...]

Checks: required fields; unique ids; each quote is a contiguous (whitespace-normalised) substring of the cited local source text;
match_any terms occur in the quote; source_url matches the one recorded in the source; negative-with-decline items have absent_terms that
do not occur in any chapter of the same guide; items directory is outside ingestion roots.
"""
from __future__ import annotations

import glob
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DOMAINS = {"core_hr", "financials", "scm_procurement", "epm", "security", "config_implementation", "releases_redwood", "integrations_fdi"}
TYPES = {"functional", "technical", "configuration", "release_specific", "security", "negative"}


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def source_text(rel: str) -> tuple[str, str | None]:
    p = ROOT / rel
    d = json.loads(p.read_text(encoding="utf-8"))
    if "knowledge_base/oracle_docs" in rel:
        return d.get("content", ""), d.get("chapter_url") or (d.get("meta") or {}).get("chapter_url")
    return json.dumps(d, ensure_ascii=False), None            # pack / release register: quote must occur somewhere in the JSON text


def check(items: list, seen: set) -> list:
    errs = []
    for it in items:
        i = it.get("id", "?")
        if i in seen:
            errs.append(f"{i}: duplicate id")
        seen.add(i)
        if it.get("status") == "source_pending":
            continue
        for k in ("id", "domain", "type", "question", "expected_facts"):
            if not it.get(k):
                errs.append(f"{i}: missing {k}")
        if it.get("domain") not in DOMAINS or it.get("type") not in TYPES:
            errs.append(f"{i}: bad domain/type")
        for n, f in enumerate(it.get("expected_facts", [])):
            try:
                txt, url = source_text(f["source_file"])
            except Exception as e:
                errs.append(f"{i}.{n}: source unreadable ({e})")
                continue
            q = norm(f.get("quote", ""))
            if len(q.split()) < 6 or q not in norm(txt):
                errs.append(f"{i}.{n}: quote not found verbatim in {f.get('source_file')}")
            if not f.get("match_any") or not any(norm(t) in q for t in f["match_any"]):
                errs.append(f"{i}.{n}: no match_any term occurs in the quote")
            if url and f.get("source_url") and f["source_url"].split("#")[0] != url.split("#")[0]:
                errs.append(f"{i}.{n}: source_url differs from the source's recorded url")
        if it.get("expects_decline"):
            at = it.get("absent_terms") or []
            if not at:
                errs.append(f"{i}: expects_decline needs absent_terms")
            guide = None
            sf = (it.get("expected_facts") or [{}])[0].get("source_file")
            if sf:
                guide = (json.loads((ROOT / sf).read_text(encoding="utf-8")).get("meta") or {}).get("guide_code")
            if guide:
                for f in glob.glob(str(ROOT / "knowledge_base/oracle_docs/*.json")):
                    d = json.loads(Path(f).read_text(encoding="utf-8"))
                    if (d.get("meta") or {}).get("guide_code") == guide and any(norm(t) in norm(d.get("content", "")) for t in at):
                        errs.append(f"{i}: absent term occurs in {Path(f).name}")
                        break
    return errs


def main(argv: list) -> int:
    files = argv or sorted(glob.glob(str(Path(__file__).parent / "drafts" / "*.json")))
    seen: set = set()
    bad = 0
    total = 0
    for f in files:
        items = json.loads(Path(f).read_text())
        errs = check(items, seen)
        total += len(items)
        bad += len(errs)
        print(f"{Path(f).name}: {len(items)} items, {len(errs)} problems")
        for e in errs:
            print("  ", e)
    if "knowledge_base" in str(Path(__file__)) or "chroma" in str(Path(__file__)):
        print("benchmark directory is inside an ingestion root")
        bad += 1
    print(f"total {total} items, {bad} problems")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
