#!/usr/bin/env python3
"""Validate the exact-duplicate quarantine on ISOLATED copies (temp dir): real Chroma embedding retrieval, reference reconciliation, rollback.

    python3 scripts/validate_kb_dedup_chroma.py [--sample 300]

Copies knowledge_base/oracle_docs and chroma_db to a temp dir; the live corpus, the primary Chroma store and every runtime store are only read.
Uses the cached local embedding model (no API, no network: HF_HUB_OFFLINE=1). Steps on the copy:
  1. quarantine the exact duplicates from data/oracle_knowledge/kb_dedup_plan.json (move into _quarantine/, never delete)
  2. show which Chroma chunk sources stop resolving (core.knowledge_service._resolve_chapter_url) without reconciliation
  3. reconcile: chunk whose text equals a retained-record chunk is removed from the copy; otherwise its `source` is re-pointed to the
     retained record (original source kept in `source_superseded`)
  4. embedding retrieval before vs after on seeded chapter-title queries
  5. exact rollback: restore files and chunks, compare hashes / ids / documents / metadata / embeddings
Writes data/oracle_knowledge/kb_dedup_chroma_validation.json (evidence + the reconciliation manifest).
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import random
import re
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "data" / "oracle_knowledge" / "kb_dedup_chroma_validation.json"
COL = "global_oracle_knowledge"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def id8(name: str) -> str:
    return name.split("_")[1]


def read_all(col, with_emb=True):
    """All records; ids whose embedding cannot be read are returned with embedding None (existing store defect, reported not repaired)."""
    ids = col.get()["ids"]
    out = {"ids": [], "documents": [], "metadatas": [], "embeddings": [], "unreadable": []}
    for o in range(0, len(ids), 500):
        batch = ids[o:o + 500]
        try:
            groups = [(batch, col.get(ids=batch, include=["documents", "metadatas", "embeddings"]))]
        except Exception:
            groups = []
            for i in batch:
                try:
                    groups.append(([i], col.get(ids=[i], include=["documents", "metadatas", "embeddings"])))
                except Exception:
                    out["unreadable"].append(i)
        for _, g in groups:
            out["ids"] += g["ids"]
            out["documents"] += g["documents"]
            out["metadatas"] += g["metadatas"]
            out["embeddings"] += [list(e) for e in g["embeddings"]]
    return out


def main() -> None:
    import chromadb
    import numpy as np
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=300)
    a = ap.parse_args()
    plan = json.loads((ROOT / "data/oracle_knowledge/kb_dedup_plan.json").read_text())["rows"]
    live_kb = ROOT / "knowledge_base" / "oracle_docs"
    live_stat = (len(list(live_kb.glob("*.json"))), (ROOT / "chroma_db" / "chroma.sqlite3").stat().st_mtime, (ROOT / "chroma_db" / "chroma.sqlite3").stat().st_size)
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        kb = td / "kb" / "oracle_docs"
        shutil.copytree(live_kb, kb)
        shutil.copytree(ROOT / "chroma_db", td / "chroma")
        qdir = td / "kb" / "_quarantine" / "oracle_docs_dedup"
        client = chromadb.PersistentClient(path=str(td / "chroma"))
        col = client.get_collection(COL)
        orig = read_all(col)
        orig_files = {p.name: sha(p) for p in kb.glob("*.json")}
        url_of = {}
        for p in kb.glob("kb_*.json"):
            d = json.loads(p.read_text(encoding="utf-8"))
            url_of[id8(p.name)] = (d.get("chapter_url") or d.get("meta", {}).get("chapter_url") or "").split("#")[0]

        from core import knowledge_service as ks
        ks._ORACLE_DOCS_KB_DIR = kb

        def unresolved() -> list:
            ks._CHAPTER_URL_CACHE.clear()
            bad = []
            for i, m in zip(col.get(include=["metadatas"])["ids"], col.get(include=["metadatas"])["metadatas"]):
                s = m.get("source", "")
                if s.startswith("docs:kb_") and not ks._resolve_chapter_url(s):
                    bad.append(i)
            return bad

        base_unres = len(unresolved())

        from core.copilot import embeddings as emb
        model = emb._get_local_model()
        by_url = collections.defaultdict(set)
        for i, m in zip(orig["ids"], orig["metadatas"]):
            s = m.get("source", "")
            if s.startswith("docs:kb_"):
                by_url[url_of.get(s[len("docs:kb_"):].split("_")[0], "")].add(i)
        titles = {}
        for p in kb.glob("kb_*.json"):
            d = json.loads(p.read_text(encoding="utf-8"))
            t = d.get("chapter_title")
            u = (d.get("chapter_url") or "").split("#")[0]
            if t and u in by_url:
                titles.setdefault(u, t)
        random.seed(42)
        urls = sorted(titles)
        queries = [(titles[u], u) for u in random.sample(urls, min(a.sample, len(urls)))]
        qv = model.encode([q for q, _ in queries], normalize_embeddings=True).tolist()

        def retrieve() -> dict:
            hit1 = hit5 = dist = dup = ctx = 0
            res = col.query(query_embeddings=qv, n_results=5, include=["metadatas", "documents"])
            for (q, url), ms, ds in zip(queries, res["metadatas"], res["documents"]):
                us = [url_of.get((m.get("source", "")[len("docs:kb_"):].split("_")[0]) if m.get("source", "").startswith("docs:kb_") else "", "") for m in ms]
                hit1 += bool(us) and us[0] == url
                hit5 += url in us
                dist += len(set(us))
                dup += len(us) - len(set(us))
                ctx += sum(len(d) for d in ds)
            n = len(queries)
            return {"queries": n, "hit_at_1": round(hit1 / n, 3), "hit_at_5": round(hit5 / n, 3), "avg_distinct_urls_top5": round(dist / n, 2),
                    "avg_duplicate_slots_top5": round(dup / n, 2), "avg_context_chars_top5": round(ctx / n), "chunks_in_collection": col.count()}

        before = retrieve()
        # 1 quarantine
        qdir.mkdir(parents=True)
        for r in plan:
            shutil.move(str(kb / Path(r["quarantine"]).name), qdir / Path(r["quarantine"]).name)
        # 2 unreconciled
        unres_no_reconcile = len(unresolved())
        # 3 reconcile
        manifest = []
        for r in plan:
            q8, k8 = id8(Path(r["quarantine"]).name), id8(Path(r["keep"]).name)
            if not r["chroma_chunks_from_quarantined"]:
                continue
            got = col.get(where={"source": {"$in": [m for m in {f"docs:kb_{q8}_{p}" for p in [Path(r["quarantine"]).stem.split("_", 2)[2]]}]}}, include=["documents", "metadatas"])
            kept = col.get(where={"source": f"docs:kb_{k8}_{Path(r['keep']).stem.split('_', 2)[2]}"}, include=["documents"])
            kept_docs = set(kept["documents"])
            for cid, doc, meta in zip(got["ids"], got["documents"], got["metadatas"]):
                if doc in kept_docs:
                    col.delete(ids=[cid])
                    manifest.append({"chunk": cid, "action": "removed_duplicate_of_retained_chunk", "from": meta["source"], "retained": k8})
                else:
                    col.update(ids=[cid], metadatas=[{**meta, "source": f"docs:kb_{k8}_{Path(r['keep']).stem.split('_', 2)[2]}", "source_superseded": meta["source"]}])
                    manifest.append({"chunk": cid, "action": "repointed_to_retained", "from": meta["source"], "retained": k8})
        unres_after = len(unresolved())
        after = retrieve()
        provenance = all(Path(r["keep"]).name in {p.name for p in kb.glob("*.json")} for r in plan)
        # 5 rollback
        for f in qdir.glob("*.json"):
            shutil.move(str(f), kb / f.name)
        ids = [m["chunk"] for m in manifest]
        pos = {i: k for k, i in enumerate(orig["ids"])}
        for i in ids:      # roll back only what the reconciliation touched
            k = pos[i]
            col.upsert(ids=[i], documents=[orig["documents"][k]], metadatas=[orig["metadatas"][k]], embeddings=[orig["embeddings"][k]])
        now = read_all(col)
        o = {i: (d, json.dumps(m, sort_keys=True), e) for i, d, m, e in zip(orig["ids"], orig["documents"], orig["metadatas"], orig["embeddings"])}
        n = {i: (d, json.dumps(m, sort_keys=True), e) for i, d, m, e in zip(now["ids"], now["documents"], now["metadatas"], now["embeddings"])}
        chroma_exact = o.keys() == n.keys() and all(o[i][0] == n[i][0] and o[i][1] == n[i][1] and np.allclose(o[i][2], n[i][2]) for i in o)
        files_exact = {p.name: sha(p) for p in kb.glob("*.json")} == orig_files
    live_after = (len(list(live_kb.glob("*.json"))), (ROOT / "chroma_db" / "chroma.sqlite3").stat().st_mtime, (ROOT / "chroma_db" / "chroma.sqlite3").stat().st_size)
    ev = {"_meta": {"generated_by": "scripts/validate_kb_dedup_chroma.py", "generated_on": date.today().isoformat(),
                    "scope": "isolated temp copies; real local embeddings (all-MiniLM-L6-v2 cached model, offline); live KB and primary Chroma only read",
                    "sme_review": "pending"},
          "live_stores_unchanged": live_stat == live_after, "live_before_after": {"before": live_stat, "after": live_after},
          "exact_duplicates_quarantined": len(plan),
          "chunk_reference_resolution": {"unresolved_before": base_unres, "unresolved_after_quarantine_without_reconcile": unres_no_reconcile,
                                         "unresolved_after_reconcile": unres_after},
          "reconciliation_actions": dict(collections.Counter(m["action"] for m in manifest)), "reconciliation_manifest": manifest,
          "retrieval_before": before, "retrieval_after": after, "retained_records_present": provenance,
          "unreadable_embedding_ids_in_primary_store": orig["unreadable"], "rollback_exact": {"kb_files_identical": files_exact, "chroma_ids_documents_metadata_embeddings_identical": chroma_exact}}
    OUT.write_text(json.dumps(ev, indent=1) + "\n")
    print(json.dumps({k: v for k, v in ev.items() if k != "reconciliation_manifest"}, indent=1))


if __name__ == "__main__":
    main()
