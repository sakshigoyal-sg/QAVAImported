#!/usr/bin/env python3
"""Duplicate and conflict CANDIDATES inside the stored Oracle knowledge (module packs and Core HR quotes). Deterministic, no network, no LLM.

duplicates: the same sentence (after normalising case, spaces and punctuation) stored more than once, within a pack or across packs.
conflict candidates: two sentences of one pack or topic that share most of their content words but differ in negation (one says "not"/"cannot",
the other does not). Most are NOT contradictions (different conditions, versions or objects); each is a lead for an SME, never a finding.
Writes data/oracle_knowledge/knowledge_conflicts.json.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KO = ROOT / "data" / "oracle_knowledge"
NEG = re.compile(r"\b(?:not|cannot|can't|can’t|doesn't|doesn’t|don't|don’t|never|isn't|isn’t|aren't|won't|unable|without)\b", re.I)
STOP = set("the a an and or of to in for on is are be this that it with as by at from you your can will may if when then also any each".split())
JACCARD = 0.6


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", re.sub(r"\s+", " ", s.lower())).strip()


def content(s: str) -> frozenset:
    return frozenset(w for w in re.findall(r"[a-z0-9]+", NEG.sub(" ", s.lower())) if w not in STOP and len(w) > 2)


def candidates(items: list) -> tuple:
    """items: [(text, url, label)]. Returns (conflict_pairs, duplicate_groups) within the list."""
    sig = [(t, u, content(t), bool(NEG.search(t)), lab) for t, u, lab in items]
    pairs = []
    for i, (t1, u1, c1, n1, l1) in enumerate(sig):
        if len(c1) < 5:
            continue
        for t2, u2, c2, n2, l2 in sig[i + 1:]:
            if n1 == n2 or len(c2) < 5:
                continue
            j = len(c1 & c2) / len(c1 | c2)
            if j >= JACCARD:
                pairs.append({"jaccard": round(j, 2), "a": {"text": t1, "source_url": u1, "where": l1}, "b": {"text": t2, "source_url": u2, "where": l2}})
    return pairs, []


def main() -> dict:
    idx = json.loads((KO / "modules/index.json").read_text())["modules"]
    conflicts, global_seen = [], defaultdict(set)
    n_sent = 0
    for m in idx:
        pk = json.loads((KO / "modules" / m["file"]).read_text())
        items = [(it["text"], it["source_url"], f"{m['module']}/{facet}") for facet, its in pk["facets"].items() for it in its]
        n_sent += len(items)
        c, _ = candidates(items)
        conflicts += c
        for t, u, lab in items:
            global_seen[norm(t)].add((m["module"], u))
    core = json.loads((KO / "core_hr_functional.json").read_text())["topics"]
    for tp, t in core.items():
        items = [(it["quote"], it["source_url"], f"core_hr/{tp}/{facet}") for facet, its in t["process_knowledge"].items() for it in its]
        n_sent += len(items)
        c, _ = candidates(items)
        conflicts += c
        for q, u, _l in items:
            global_seen[norm(q)].add((f"core_hr:{tp}", u))
    dups = [{"text_normalised": k[:160], "stored_in": sorted(f"{a} ({b})" for a, b in v)[:6], "copies": len(v)} for k, v in global_seen.items() if len(v) > 1 and len(k) > 40]
    dups.sort(key=lambda d: -d["copies"])
    conflicts.sort(key=lambda p: -p["jaccard"])
    out = {"_meta": {"generated_by": "scripts/detect_knowledge_conflicts.py", "sentences_scanned": n_sent, "jaccard_threshold": JACCARD, "sme_review": "pending",
                     "reading": "Candidates only. A pair differing in negation often reflects different conditions, versions or objects. Duplicates are the same sentence stored in more than one place (same chapter excerpt reachable from two modules is expected)."},
           "counts": {"conflict_candidates": len(conflicts), "duplicate_groups": len(dups)}, "conflict_candidates": conflicts[:60], "duplicate_groups": dups[:60]}
    (KO / "knowledge_conflicts.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    return out["counts"] | {"sentences_scanned": n_sent}


if __name__ == "__main__":
    print(main())
