#!/usr/bin/env python3
"""Local, zero-cost RETRIEVAL-ONLY evaluation over the benchmark items (no LLM, no API, no spend).

For every item and each expected source URL it asks: did the retriever return a chunk from that chapter in the top k?
Metrics: hit@1/3/5/10 and MRR (mean reciprocal rank of the first expected chapter), per domain. This measures whether the
right Oracle chapter is RETRIEVED. It is NOT answer accuracy and must never be reported as the benchmark's accuracy number.

Safety: the split is fixed to `dev` (held-out `test` items are never scored here, so retrieval work cannot leak into them);
CHROMA_PERSIST_DIR must point at a COPY of the store (the live store is refused). Embeddings are local (384-dim).

    cp -R chroma_db /tmp/qava_chroma_copy && CHROMA_PERSIST_DIR=/tmp/qava_chroma_copy \
        python3 evaluation/oracle_benchmark/retrieval_eval.py [--collection global_oracle_knowledge] [--out path]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
KS = (1, 3, 5, 10)


def first_rank(urls: list, expected: set) -> int:
    """1-based rank of the first returned URL in `expected`, 0 when none."""
    for i, u in enumerate(urls, 1):
        if u in expected:
            return i
    return 0


def summarise(rows: list) -> dict:
    n = len(rows)
    if not n:
        return {"items": 0}
    out = {"items": n, "mrr": round(sum(1 / r["rank"] for r in rows if r["rank"]) / n, 4)}
    for k in KS:
        out[f"hit@{k}"] = round(sum(1 for r in rows if r["rank"] and r["rank"] <= k) / n, 4)
    return out


def build_url_map(roots: list) -> dict:
    """kb id8 -> chapter URL from the KB entry files (including quarantined duplicates: a chunk may still point at one)."""
    m = {}
    for root in roots:
        for f in Path(root).rglob("kb_*.json"):
            try:
                d = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            url = (d.get("meta") or {}).get("chapter_url") if isinstance(d.get("meta"), dict) else None
            url = url or d.get("chapter_url")
            if url:
                m[f.name.split("_")[1]] = url
    return m


def chunk_url(chunk: dict, url_map: dict) -> str:
    md = chunk.get("metadata") or {}
    if md.get("url"):
        return md["url"]
    src = md.get("source", "")
    return url_map.get(src[len("docs:kb_"):].split("_")[0], "") if src.startswith("docs:kb_") else ""


def evaluate(items: list, search_fn, k: int = max(KS), url_map: dict | None = None, pack_fn=None, context_n: int = 6) -> dict:
    """pack_fn(question) -> chunks appended after the vector hits by the Copilot runtime (core.oracle_functional_pack).
    `context` metrics ask: is an expected chapter among the chunks the model would actually be shown (top context_n vector
    chunks, plus the pack hits for the runtime arm)?"""
    rows, skipped, unresolved, total_chunks = [], [], 0, 0
    for it in items:
        expected = {f["source_url"] for f in it.get("expected_facts", []) if f.get("source_url")}
        if it.get("expects_decline") or not expected:
            skipped.append(it["id"])
            continue
        chunks = search_fn(it["question"], k)
        urls = [chunk_url(c, url_map or {}) for c in chunks]
        total_chunks += len(urls)
        unresolved += sum(1 for u in urls if not u)
        pack_urls = [c["metadata"]["url"] for c in (pack_fn(it["question"]) if pack_fn else [])]
        rows.append({"id": it["id"], "domain": it["domain"], "type": it["type"], "rank": first_rank(urls, expected),
                     "expected_chapters": len(expected), "context_vector_only": bool(set(urls[:context_n]) & expected),
                     "context_runtime": bool((set(urls[:context_n]) | set(pack_urls)) & expected), "pack_hits": len(pack_urls)})
    by = defaultdict(list)
    for r in rows:
        by[r["domain"]].append(r)
    ctx = {"context_hit_vector_only": round(sum(r["context_vector_only"] for r in rows) / max(len(rows), 1), 4),
           "context_hit_runtime_with_pack": round(sum(r["context_runtime"] for r in rows) / max(len(rows), 1), 4),
           "context_n": context_n, "items": len(rows)}
    return {"overall": summarise(rows), "context": ctx, "by_domain": {d: summarise(v) for d, v in sorted(by.items())},
            "by_type": {t: summarise([r for r in rows if r["type"] == t]) for t in sorted({r["type"] for r in rows})},
            "skipped_no_source_or_decline": skipped, "chunks_returned": total_chunks, "chunks_without_resolvable_url": unresolved, "misses": [r["id"] for r in rows if not r["rank"]], "rows": rows}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--collection", default="global_oracle_knowledge")
    ap.add_argument("--out", default=str(HERE / "results" / "retrieval_dev.json"))
    a = ap.parse_args()
    live = str((ROOT / "chroma_db").resolve())
    pdir = os.environ.get("CHROMA_PERSIST_DIR", "")
    if not pdir or str(Path(pdir).resolve()) == live:
        print("Refusing: set CHROMA_PERSIST_DIR to a COPY of the Chroma store (never the live chroma_db).", file=sys.stderr)
        return 2
    from core.copilot import embeddings, vector_store
    items = [i for i in json.loads((HERE / "pilot.json").read_text()) if i.get("split") == "dev"]

    def search_fn(q: str, k: int) -> list:
        vec = embeddings.embed_texts([q])[0]
        return vector_store.search(a.collection, vec, n_results=k)

    url_map = build_url_map([ROOT / "knowledge_base" / "oracle_docs", ROOT / "knowledge_base" / "_quarantine"])
    from core import oracle_functional_pack as _pack
    from core.copilot.rag.query_engine import MAX_CONTEXT_CHUNKS
    res = evaluate(items, search_fn, url_map=url_map, pack_fn=lambda q: _pack.search(q, k=3), context_n=MAX_CONTEXT_CHUNKS)
    res["_meta"] = {"kind": "retrieval_only_not_answer_accuracy", "split": "dev", "collection": a.collection,
                    "embedding": f"{embeddings.LOCAL_MODEL_NAME if not embeddings._USE_OPENAI else 'openai'} dim={embeddings.EMBEDDING_DIM}",
                    "items_total_dev": len(items), "paid_api_calls": 0,
                    "note": "hit@k = an expected source chapter appears in the top k chunks. Not a measure of answer correctness."}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps({"overall": res["overall"], "context": res["context"], "by_domain": res["by_domain"], "misses": res["misses"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
