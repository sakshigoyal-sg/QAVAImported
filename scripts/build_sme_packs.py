#!/usr/bin/env python3
"""Prioritised SME review packs per pillar (A3). One JSON per pillar under data/oracle_knowledge/sme_packs/ in the external bundle.

Each item is one cited statement (verbatim quote + URL) with a question and empty decision fields, so a reviewer can accept, correct or
reject it. Priority: dimensions where a wrong statement does most damage first (security, business rules, exceptions, prerequisites),
spread round-robin across the pillar's modules so one module cannot fill the pack, one item per chapter. The packs ask for review;
nothing here is SME-approved. CONTROLLED (quotes Oracle text, ADR-096): never committed.
Usage: build_sme_packs.py [--root DIR] [--per-pillar N]
"""
import argparse
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from core import knowledge_assets as ka  # noqa: E402

matrix = importlib.import_module("build_depth_matrix")
ORDER = ["security", "business_rules", "exceptions", "prerequisites", "configuration", "integrations"]
QUESTION = {"security": "Is this security or access statement correct, and for which roles?", "business_rules": "Is this rule correct as stated, and does it hold in the current release?",
            "exceptions": "Is this exception condition correct and complete?", "prerequisites": "Is this a real prerequisite, and is it complete for implementation?",
            "configuration": "Is this configuration statement correct and applicable to the current release?", "integrations": "Is this integration statement correct?"}


def build(root: Path, per_pillar: int) -> dict:
    kd = root / "data" / "oracle_knowledge"
    packs = {}
    by_pillar = {}
    for e in json.loads((kd / "modules" / "index.json").read_text(encoding="utf-8"))["modules"]:
        p = matrix.pillar_of(e)
        if p != "other":
            by_pillar.setdefault(p, []).append(e)
    for pillar, mods in by_pillar.items():
        queues = []
        for e in mods:
            facets = json.loads((kd / "modules" / e["file"]).read_text(encoding="utf-8")).get("facets", {})
            q = [(f, it) for f in ORDER for it in facets.get(f, []) if len(it.get("text", "").split()) >= 8]
            queues.append((e["module"], q))
        items, used_urls, i = [], set(), 0
        while len(items) < per_pillar and any(q for _, q in queues):
            name, q = queues[i % len(queues)]
            i += 1
            while q:
                f, it = q.pop(0)
                if it["source_url"] in used_urls:
                    continue
                used_urls.add(it["source_url"])
                items.append({"id": f"{pillar}-{len(items) + 1:03d}", "module": name, "dimension": f, "statement": " ".join(it["text"].split())[:400],
                              "source_url": it["source_url"], "question": QUESTION[f], "decision": None, "corrected_text": None, "reviewer": None, "date": None})
                break
        packs[pillar] = {"_meta": {"pillar": pillar, "sme_review": "pending", "items": len(items), "modules": [e["module"] for e in mods],
                                   "generated_by": "scripts/build_sme_packs.py", "controlled": "quotes Oracle text; never committed",
                                   "how": "set decision to accept, correct or reject; give corrected_text for correct; fill reviewer and date"}, "items": items}
    return packs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ka.external_root() or ROOT))
    ap.add_argument("--per-pillar", type=int, default=30)
    a = ap.parse_args()
    out = (ka.external_root() or ROOT) / "data" / "oracle_knowledge" / "sme_packs"
    out.mkdir(parents=True, exist_ok=True)
    for pillar, pack in build(Path(a.root), a.per_pillar).items():
        (out / f"{pillar}.json").write_text(json.dumps(pack, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{pillar}: {pack['_meta']['items']} items across {len(pack['_meta']['modules'])} modules")
    return 0


if __name__ == "__main__":
    sys.exit(main())
