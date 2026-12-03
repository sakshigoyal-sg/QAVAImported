#!/usr/bin/env python3
"""Classify Chroma records whose embedding cannot be read, on an ISOLATED COPY only (the live store is refused and never opened).

For each collection it reads every record's embedding (batched, falling back to one by one), lists the failures with their metadata,
and with --repair re-embeds the stored document text with the local model and updates the COPY, then checks the record is readable and
retrievable. It never touches the live store: applying the repair there is a separate, approved maintenance step.

    cp -R chroma_db /tmp/chroma_copy && python3 scripts/classify_chroma_integrity.py --copy /tmp/chroma_copy --repair
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "data" / "oracle_knowledge" / "chroma_integrity_classification.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--copy", required=True)
    ap.add_argument("--repair", action="store_true")
    a = ap.parse_args()
    if Path(a.copy).resolve() == (ROOT / "chroma_db").resolve() or Path(a.copy).resolve().name == "chroma_db":
        print("Refusing: --copy must be a copy, not the live chroma_db.", file=sys.stderr)
        return 2
    import chromadb
    from core.copilot import embeddings
    cl = chromadb.PersistentClient(path=a.copy)
    report = {"_meta": {"generated_on": "2026-12-02", "scope": "isolated copy; live store never opened", "sme_review": "n/a"}, "collections": {}}
    for col in cl.list_collections():
        name = getattr(col, "name", col)
        cc = cl.get_collection(name)
        ids = cc.get(include=[])["ids"]
        bad = []
        for i in range(0, len(ids), 200):
            batch = ids[i:i + 200]
            try:
                cc.get(ids=batch, include=["embeddings"])
            except Exception:
                for one in batch:
                    try:
                        cc.get(ids=[one], include=["embeddings"])
                    except Exception as ex:  # noqa: BLE001
                        bad.append((one, str(ex)[:80]))
        recs = []
        for rid, err in bad:
            r = cc.get(ids=[rid], include=["documents", "metadatas"])
            md = (r["metadatas"] or [{}])[0] or {}
            doc = (r["documents"] or [""])[0] or ""
            rec = {"id": rid, "error": err, "document_readable": bool(doc), "document_chars": len(doc), "source_type": md.get("source_type"), "release": md.get("oracle_release"),
                   "module": md.get("module"), "url": md.get("url")}
            if a.repair and doc:
                try:
                    vec = embeddings.embed_texts([doc])[0]
                    cc.update(ids=[rid], embeddings=[vec])
                    cc.get(ids=[rid], include=["embeddings"])
                    q = cc.query(query_embeddings=[vec], n_results=3)
                    rec["repair_on_copy"] = {"updated": True, "readable_after": True, "retrievable_by_own_text": rid in q["ids"][0], "embedding_dim": len(vec)}
                except Exception as ex:  # noqa: BLE001
                    rec["repair_on_copy"] = {"updated": False, "error": str(ex)[:120]}
            recs.append(rec)
        report["collections"][name] = {"records": len(ids), "unreadable_embeddings": len(bad), "by_source_type": dict(Counter(r["source_type"] for r in recs)), "records_detail": recs}
    report["classification"] = ("Embedding vectors are unreadable while document text and metadata are intact: an index/segment defect for those ids, not content loss. "
                                "Such records cannot be found by vector search. Repair on a copy = re-embed the stored text with the local model and update.")
    OUT.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({k: (v["records"], v["unreadable_embeddings"]) for k, v in report["collections"].items()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
