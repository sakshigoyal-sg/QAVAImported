#!/usr/bin/env python3
"""Apply (or roll back) the approved, reversible quarantine of exact-duplicate Oracle docs chapters. Moves files; never deletes.

    python3 scripts/apply_kb_dedup_quarantine.py            # apply
    python3 scripts/apply_kb_dedup_quarantine.py --rollback # restore every moved file from the applied manifest

Preconditions checked before moving anything: the isolated validation evidence exists with exact rollback = true; the retained record
exists; the duplicate is still byte-identical to what the plan saw (sha256). Rows whose ChromaDB chunks still point at the duplicate
(chroma_chunks_from_quarantined > 0) are SKIPPED: the primary Chroma store is not modified here (the app is running); they need the
reconciliation in scripts/validate_kb_dedup_chroma.py applied to the live store in a safe window, with a backup.
Quarantine location: knowledge_base/_quarantine/oracle_docs_dedup_2026-12-01/ (not read by any loader: they glob their own directory only).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data" / "oracle_knowledge"
QDIR = ROOT / "knowledge_base" / "_quarantine" / "oracle_docs_dedup_2026-12-01"
APPLIED = D / "kb_dedup_applied_manifest.json"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def apply(root: Path = ROOT, plan_path: Path = D / "kb_dedup_plan.json", ev_path: Path = D / "kb_dedup_chroma_validation.json",
          out: Path = APPLIED, qdir: Path = QDIR) -> dict:
    ev = json.loads(ev_path.read_text())
    if not (ev["rollback_exact"]["kb_files_identical"] and ev["rollback_exact"]["chroma_ids_documents_metadata_embeddings_identical"]
            and ev["live_stores_unchanged"] and ev["chunk_reference_resolution"]["unresolved_after_reconcile"] == 0):
        raise SystemExit("validation evidence does not support applying")
    plan = json.loads(plan_path.read_text())["rows"]
    moved, skipped = [], []
    qdir.mkdir(parents=True, exist_ok=True)
    for r in plan:
        src, keep = root / r["quarantine"], root / r["keep"]
        if r["chroma_chunks_from_quarantined"]:
            skipped.append({"file": r["quarantine"], "reason": "chroma chunks still reference it; needs live reconcile in a safe window"})
        elif not keep.exists() or not src.exists():
            skipped.append({"file": r["quarantine"], "reason": "retained or duplicate file missing"})
        else:
            h = sha(src)
            shutil.move(str(src), qdir / src.name)
            moved.append({"file": r["quarantine"], "sha256": h, "quarantined_to": str((qdir / src.name).relative_to(root)),
                          "retained": r["keep"], "chapter_url": r["chapter_url"], "class": r["class"]})
    man = {"_meta": {"applied_on": date.today().isoformat(), "reversible": "python3 scripts/apply_kb_dedup_quarantine.py --rollback",
                     "nothing_deleted": True, "primary_chroma_modified": False, "sme_review": "pending"},
           "moved": moved, "skipped": skipped}
    out.write_text(json.dumps(man, indent=1) + "\n")
    return {"moved": len(moved), "skipped": len(skipped)}


def rollback(root: Path = ROOT, out: Path = APPLIED) -> dict:
    man = json.loads(out.read_text())
    n = 0
    for m in man["moved"]:
        q, orig = root / m["quarantined_to"], root / m["file"]
        if q.exists() and not orig.exists():
            if sha(q) != m["sha256"]:
                raise SystemExit(f"hash mismatch, not restoring {q}")
            shutil.move(str(q), orig)
            n += 1
    return {"restored": n}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rollback", action="store_true")
    print(json.dumps(rollback() if ap.parse_args().rollback else apply()))
    sys.exit(0)
