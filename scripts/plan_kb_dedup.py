#!/usr/bin/env python3
"""Reversible dedup of knowledge_base/oracle_docs: enriched dry-run plan + isolated simulation. Never touches the live corpus.

    python3 scripts/plan_kb_dedup.py            # writes data/oracle_knowledge/kb_dedup_plan.json and kb_dedup_simulation.json

Plan (from kb_dedup_manifest.json): per quarantine candidate the retained canonical record, proposed quarantine path, and the
references that would be affected (ChromaDB chunks, read-only; other KB/data files that mention the id). Only exact duplicates are
proposed for quarantine; the 82 content variants and 12 overlaps stay `hold_for_review` and are never merged.
Simulation: copies oracle_docs to a temp dir, applies the plan there, checks the move is fully reversible (hashes identical after
restore), and compares BM25 retrieval before/after on a seeded sample of chapter-title queries (distinct URLs in top 5, duplicate slots,
context size). No embeddings model, no Chroma write, no network.
"""
from __future__ import annotations

import collections
import hashlib
import json
import math
import random
import re
import shutil
import sqlite3
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "oracle_knowledge"
KB = ROOT / "knowledge_base" / "oracle_docs"
QDIR = "knowledge_base/_quarantine/oracle_docs_dedup_2026-12-01"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def chroma_chunks() -> dict:
    """id8 -> chunk count, from `source` metadata like docs:kb_<id8>_<Module>_<Rel> (read-only connection)."""
    db = ROOT / "chroma_db" / "chroma.sqlite3"
    out: dict = collections.Counter()
    if not db.exists():
        return out
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    for (v,) in con.execute("select string_value from embedding_metadata where key='source' and string_value like 'docs:kb_%'"):
        m = re.match(r"docs:kb_([0-9a-f]{8})_", v)
        if m:
            out[m.group(1)] += 1
    con.close()
    return out


def other_references(ids: set) -> dict:
    """kb_id -> files (outside oracle_docs and outputs of this script) that contain it."""
    refs: dict = collections.defaultdict(list)
    roots = [ROOT / "knowledge_base", ROOT / "data"]
    for r in roots:
        for f in r.rglob("*.json"):
            rel = str(f.relative_to(ROOT))
            if rel.startswith(("knowledge_base/oracle_docs/", "data/oracle_knowledge/kb_", "data/project_exports")) or f.stat().st_size > 20_000_000:
                continue
            for u in set(UUID.findall(f.read_text(errors="ignore"))) & ids:
                refs[u].append(rel)
    return refs


def tok(t: str) -> list:
    return re.findall(r"[a-z0-9]+", t.lower())


class BM25:
    def __init__(self, docs: list):
        self.docs = [collections.Counter(tok(d)) for d in docs]
        self.len = [sum(c.values()) for c in self.docs]
        self.avg = sum(self.len) / max(1, len(docs))
        df = collections.Counter(t for c in self.docs for t in c)
        n = len(docs)
        self.idf = {t: math.log(1 + (n - d + .5) / (d + .5)) for t, d in df.items()}

    def top(self, q: str, k: int = 5) -> list:
        qs = tok(q)
        sc = []
        for i, c in enumerate(self.docs):
            s = sum(self.idf.get(t, 0) * c[t] * 2.2 / (c[t] + 1.2 * (.25 + .75 * self.len[i] / self.avg)) for t in qs if t in c)
            if s:
                sc.append((s, i))
        return [i for _, i in sorted(sc, reverse=True)[:k]]


def metrics(entries: list, queries: list) -> dict:
    bm = BM25([e["content"] for e in entries])
    distinct = dup_slots = hit1 = hit5 = ctx = 0
    for title, url in queries:
        res = bm.top(title, 5)
        urls = [entries[i]["url"] for i in res]
        distinct += len(set(urls))
        dup_slots += len(urls) - len(set(urls))
        hit1 += bool(urls) and urls[0] == url
        hit5 += url in urls
        ctx += sum(len(entries[i]["content"]) for i in res)
    n = len(queries)
    return {"queries": n, "avg_distinct_urls_in_top5": round(distinct / n, 2), "avg_duplicate_slots_in_top5": round(dup_slots / n, 2),
            "hit_at_1": round(hit1 / n, 3), "hit_at_5": round(hit5 / n, 3), "avg_context_chars_top5": round(ctx / n),
            "avg_context_tokens_est_top5": round(ctx / n / 4)}


def load(dirpath: Path) -> list:
    out = []
    for f in sorted(dirpath.glob("kb_*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("entry_type") == "oracle_docs_chapter":
            out.append({"file": f.name, "kb_id": d["kb_id"], "url": d["chapter_url"].split("#")[0], "content": d.get("content", ""),
                        "title": d.get("chapter_title", "")})
    return out


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> None:
    man = json.loads((OUT / "kb_dedup_manifest.json").read_text())["rows"]
    cand = [r for r in man if r["action"] == "move_to_quarantine"]
    hold = [r for r in man if r["action"] == "hold_for_review"]
    ids = {}
    for r in cand:
        for k in ("keep", "quarantine"):
            ids[Path(r[k]).name.split("_")[1]] = r[k]
    chunks = chroma_chunks()
    full_ids = {}
    for r in cand:
        d = json.loads((ROOT / r["quarantine"]).read_text(encoding="utf-8"))
        full_ids[d["kb_id"]] = r["quarantine"]
    refs = other_references(set(full_ids))
    rows = []
    for r in cand:
        q8 = Path(r["quarantine"]).name.split("_")[1]
        k8 = Path(r["keep"]).name.split("_")[1]
        rows.append({**r, "proposed_quarantine_path": f"{QDIR}/{Path(r['quarantine']).name}",
                     "chroma_chunks_from_quarantined": chunks.get(q8, 0), "chroma_chunks_from_retained": chunks.get(k8, 0),
                     "other_file_references": refs.get(next((i for i, p in full_ids.items() if p == r["quarantine"]), ""), [])})
    plan = {"_meta": {"generated_by": "scripts/plan_kb_dedup.py", "generated_on": date.today().isoformat(), "dry_run": True,
                      "apply": "NOT applied. Applying = move files to the quarantine path (reversible), then a Chroma cleanup that needs a separate approval; "
                               "Chroma chunks that point at a quarantined id are listed so that cleanup does not orphan or double-count them.",
                      "held_for_review": len(hold), "hold_note": "82 same-URL content variants and 12 overlaps are never merged automatically"},
            "summary": {"candidates": len(rows), "retained_canonical_records": len({r['keep'] for r in rows}),
                        "chroma_chunks_pointing_at_quarantined": sum(r["chroma_chunks_from_quarantined"] for r in rows),
                        "rows_with_other_file_references": sum(1 for r in rows if r["other_file_references"])},
            "rows": rows}
    (OUT / "kb_dedup_plan.json").write_text(json.dumps(plan, indent=1) + "\n")

    # ---- isolated simulation on a temp copy ----
    with tempfile.TemporaryDirectory() as td:
        cp = Path(td) / "oracle_docs"
        shutil.copytree(KB, cp)
        before_hash = {p.name: sha(p) for p in cp.glob("*.json")}
        entries = load(cp)
        random.seed(42)
        by_url = collections.defaultdict(list)
        for e in entries:
            by_url[e["url"]].append(e)
        sample = random.sample([u for u, g in by_url.items() if len(g) > 1 and g[0]["title"]], 150)
        queries = [(by_url[u][0]["title"], u) for u in sample]
        b = metrics(entries, queries)
        size_b = sum(p.stat().st_size for p in cp.glob("*.json"))
        q = Path(td) / "_quarantine"
        q.mkdir()
        for r in cand:
            shutil.move(str(cp / Path(r["quarantine"]).name), q / Path(r["quarantine"]).name)
        after_entries = load(cp)
        a = metrics(after_entries, queries)
        size_a = sum(p.stat().st_size for p in cp.glob("*.json"))
        for f in q.glob("*.json"):
            shutil.move(str(f), cp / f.name)
        restored = {p.name: sha(p) for p in cp.glob("*.json")}
    sim = {"_meta": {"generated_by": "scripts/plan_kb_dedup.py", "generated_on": date.today().isoformat(),
                     "scope": "temp copy only; BM25 lexical retrieval over the `content` field, 150 seeded chapter-title queries (chapters that have duplicates). "
                              "This measures duplicate slots and context size, not the production embedding retrieval; the embedding comparison needs a separate isolated Chroma copy.",
                     "sme_review": "pending"},
           "corpus": {"chapter_entries_before": len(entries), "chapter_entries_after": len(after_entries), "bytes_before": size_b, "bytes_after": size_a,
                      "bytes_saved": size_b - size_a},
           "retrieval_before": b, "retrieval_after": a, "reversible": restored == before_hash}
    (OUT / "kb_dedup_simulation.json").write_text(json.dumps(sim, indent=1) + "\n")
    print(json.dumps({"plan": plan["summary"], "simulation": sim}, indent=1))


if __name__ == "__main__":
    main()
