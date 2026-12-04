#!/usr/bin/env python3
"""Run the deterministic offline Oracle functional checks (Package C5). No model call, no network, no spend, no Chroma.

Default scope is the DEV split. The held-out split is sealed: it needs --heldout and every access is appended to evaluation/oracle_functional_heldout_access.log
(timestamp, file hash, purpose), so repeated peeking is visible. Reports four separate things (see evaluation/oracle_functional/checks.py):
retrieval accuracy (lexical baseline), evidence coverage (do cited sources hold the expected facts), a retrieval-plus-extraction answer
floor scored by score_answer, and dataset integrity. It does NOT measure functional correctness or end-to-end answer accuracy.
Usage: run_functional_eval_offline.py [--heldout --purpose TEXT] [--corpus DIR] [--write]
"""
import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import knowledge_assets as ka  # noqa: E402
from evaluation.oracle_functional import checks  # noqa: E402

BASE = ka.external_root() or ROOT


def extractive_floor(tasks, corpus):
    """Answer = leading text of the top-1 retrieved chapter, citing it. A floor for what retrieval alone yields, not a model answer."""
    rows = []
    for t in tasks:
        top = corpus.search(t["question"], 1)
        ans = corpus.chapters[top[0]]["text"][:3000] if top else ""
        rows.append(checks.score_answer(t, ans, top, corpus))
    n = max(1, len(rows))
    cited = [r["citation_correct"] for r in rows if r["citation_correct"] is not None]
    return {"completeness": round(sum(r["completeness"] for r in rows) / n, 3), "citation_correct": round(sum(cited) / max(1, len(cited)), 3),
            "clean_share": round(sum(1 for r in rows if r["clean"]) / n, 3), "unsupported_flagged": sum(1 for r in rows if r["unsupported_terms"])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(BASE))
    ap.add_argument("--corpus", default=str(ROOT / "knowledge_base" / "oracle_docs"))
    ap.add_argument("--heldout", action="store_true")
    ap.add_argument("--purpose", default="")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    d = Path(a.root) / "evaluation/oracle_functional_data"
    dev = json.loads((d / "dev.json").read_text(encoding="utf-8"))
    held_path = d / "heldout.json"
    held = json.loads(held_path.read_text(encoding="utf-8"))
    corpus = checks.Corpus.load(Path(a.corpus))
    tasks, name = dev, "dev"
    if a.heldout:
        if not a.purpose.strip():
            print("--heldout needs --purpose (it is logged)", file=sys.stderr)
            return 2
        with (d.parent / "oracle_functional_heldout_access.log").open("a", encoding="utf-8") as lg:
            lg.write(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(), "sha256": hashlib.sha256(held_path.read_bytes()).hexdigest(), "purpose": a.purpose}) + "\n")
        tasks, name = held, "heldout"
    res = {"split": name, "tasks": len(tasks), "integrity": checks.dataset_integrity(dev, held, corpus), "retrieval_lexical_baseline": checks.retrieval_metrics(tasks, corpus),
           "evidence_reach_top5": checks.evidence_reach(tasks, corpus, 5), "retrieval_plus_extraction_floor": extractive_floor(tasks, corpus),
           "release_awareness": {"editions_in_local_corpus": sorted({c["edition"] for c in corpus.chapters.values() if c["edition"]}),
                                 "note": "a single-edition corpus cannot show whether retrieval keeps editions apart; score_answer still flags a cited URL of another release"},
           "reading": "questions carry the chapter title, so retrieval here is an easy, title-anchored baseline for the sealed pipeline, not what free questions would score",
           "not_measured": ["functional correctness (needs SME)", "end-to-end answer accuracy (needs a paid model run)"]}
    if a.write:
        (d / f"results_{name}.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
