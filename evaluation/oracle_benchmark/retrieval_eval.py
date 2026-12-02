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


import re  # noqa: E402

DOMAIN_FAMILIES = {"core_hr": {"human-resources", "talent-management"}, "financials": {"financials"},
                   "scm_procurement": {"supply-chain-management", "procurement"}}  # other domains are cross-cutting: not scored for contamination


def release_of(url: str) -> str:
    """Release token in a docs.oracle.com URL (e.g. 26b), or '' when the URL carries none (guides without an edition path)."""
    m = re.search(r"/(\d{2}[a-d])/", url or "", re.I)
    return m.group(1).upper() if m else ""


def family_of(url: str) -> str:
    m = re.search(r"/saas/([a-z0-9-]+)/", url or "")
    return m.group(1) if m else ""


def context_quality(urls: list, item: dict) -> dict:
    """Release applicability and cross-domain contamination of the chunks the model would see (url list)."""
    rel = [release_of(u) for u in urls if u]
    known = [r for r in rel if r]
    fams = DOMAIN_FAMILIES.get(item.get("domain", ""))
    scored = [family_of(u) for u in urls if u and family_of(u) not in ("", "readiness")] if fams else []
    return {"chunks": len([u for u in urls if u]), "release_known": len(known), "release_match": sum(1 for r in known if r == (item.get("release") or "").upper()),
            "release_unknown": len(rel) - len(known), "family_scored": len(scored), "off_family": sum(1 for f in scored if f not in fams) if fams else 0}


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


def evaluate(items: list, search_fn, k: int = max(KS), url_map: dict | None = None, pack_fn=None, context_n: int = 6, rerank_fn=None) -> dict:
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
        rr = {}
        if rerank_fn:  # applicability re-ranking arm: same candidate chunks, re-ordered; nothing is added or dropped before the top-n cut
            rchunks = rerank_fn([dict(c) for c in chunks], it)
            rurls = [chunk_url(c, url_map or {}) for c in rchunks]
            tags = [a for c in rchunks[:context_n] for a in (c.get("_applicability") or {}).get("adjustments", [])]
            rr = {"rank_reranked": first_rank(rurls, expected), "context_reranked": bool(set(rurls[:context_n]) & expected),
                  "context_reranked_runtime": bool((set(rurls[:context_n]) | set(pack_urls)) & expected),
                  "quality_reranked": context_quality(rurls[:context_n], it), "quality_reranked_runtime": context_quality(rurls[:context_n] + pack_urls, it),
                  "dependency_chunks_in_context": sum(1 for a in tags if a.startswith("legitimate_dependency")),
                  "demoted_in_context": sum(1 for a in tags if a.startswith(("release_mismatch", "off_family")))}
        rows.append({**rr, "id": it["id"], "domain": it["domain"], "type": it["type"], "rank": first_rank(urls, expected),
                     "expected_chapters": len(expected), "context_vector_only": bool(set(urls[:context_n]) & expected),
                     "context_runtime": bool((set(urls[:context_n]) | set(pack_urls)) & expected), "pack_hits": len(pack_urls),
                     "quality_vector_only": context_quality(urls[:context_n], it), "quality_runtime": context_quality(urls[:context_n] + pack_urls, it)})
    by = defaultdict(list)
    for r in rows:
        by[r["domain"]].append(r)
    ctx = {"context_hit_vector_only": round(sum(r["context_vector_only"] for r in rows) / max(len(rows), 1), 4),
           "context_hit_runtime_with_pack": round(sum(r["context_runtime"] for r in rows) / max(len(rows), 1), 4),
           "context_n": context_n, "items": len(rows)}

    def agg(key: str) -> dict:
        s = {k: sum(r[key][k] for r in rows) for k in ("chunks", "release_known", "release_match", "release_unknown", "family_scored", "off_family")}
        return {**s, "release_match_rate_of_known": round(s["release_match"] / s["release_known"], 4) if s["release_known"] else None,
                "release_unknown_share": round(s["release_unknown"] / s["chunks"], 4) if s["chunks"] else None,
                "off_family_rate": round(s["off_family"] / s["family_scored"], 4) if s["family_scored"] else None}
    if rerank_fn:
        ctx["context_hit_reranked"] = round(sum(r["context_reranked"] for r in rows) / max(len(rows), 1), 4)
        ctx["context_hit_reranked_runtime_with_pack"] = round(sum(r["context_reranked_runtime"] for r in rows) / max(len(rows), 1), 4)
        ctx["lost_by_rerank"] = [r["id"] for r in rows if r["context_vector_only"] and not r["context_reranked"]]
        ctx["gained_by_rerank"] = [r["id"] for r in rows if r["context_reranked"] and not r["context_vector_only"]]
        ctx["dependency_chunks_kept_in_context"] = sum(r["dependency_chunks_in_context"] for r in rows)
    ctx["quality"] = {"vector_only": agg("quality_vector_only"), "runtime_with_pack": agg("quality_runtime"),
                      **({"reranked": agg("quality_reranked"), "reranked_with_pack": agg("quality_reranked_runtime")} if rerank_fn else {}),
                      "reading": "release match uses the release token in the chunk URL (guides without one count as unknown); off_family counts chunks from a different docs.oracle.com product family for domains that map to one (core_hr, financials, scm_procurement); readiness pages are neutral"}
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
    from core.copilot.rag import applicability
    from core.copilot.rag.query_engine import _detect_module

    def rerank_fn(chunks, it):  # the item's release stands in for the project's release scope; module is detected exactly as the runtime does
        return applicability.rerank(chunks, it["question"], module=_detect_module(it["question"]), target_release=it.get("release"))
    res = evaluate(items, search_fn, url_map=url_map, pack_fn=lambda q: _pack.search(q, k=3), context_n=MAX_CONTEXT_CHUNKS, rerank_fn=rerank_fn)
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
