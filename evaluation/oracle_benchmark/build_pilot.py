#!/usr/bin/env python3
"""Assemble pilot.json from verified drafts and assign the dev/held-out split (20 dev, 40 held-out) deterministically.

Per-domain dev quota fixed in advance (not chosen by looking at results). Within a domain, items are ordered by sha256(id); the first
`quota` go to dev. Source-pending items are kept in the file (they hold their slot) but are never scored. Run verify_items.py first.
"""
import glob
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).parent
QUOTA = {"core_hr": 5, "financials": 3, "scm_procurement": 3, "epm": 1, "security": 2, "config_implementation": 2, "releases_redwood": 2, "integrations_fdi": 2}


def main() -> None:
    items = [i for f in sorted(glob.glob(str(HERE / "drafts" / "*.json"))) for i in json.loads(Path(f).read_text())]
    by = {}
    for it in items:
        by.setdefault(it["domain"], []).append(it)
    for dom, its in by.items():
        its.sort(key=lambda i: (i.get("status") == "source_pending" and dom == "integrations_fdi", hashlib.sha256(i["id"].encode()).hexdigest()))
        for n, it in enumerate(its):
            it["split"] = "dev" if n < QUOTA[dom] else "test"
            it["sme_review"] = "pending"
    out = sorted((i for its in by.values() for i in its), key=lambda i: i["id"])
    (HERE / "pilot.json").write_text(json.dumps(out, indent=1) + "\n")
    sc = [i for i in out if i.get("status") != "source_pending"]
    print(json.dumps({"items": len(out), "dev": sum(i["split"] == "dev" for i in out), "test": sum(i["split"] == "test" for i in out),
                      "scored": len(sc), "source_pending": len(out) - len(sc),
                      "scored_dev": sum(i["split"] == "dev" for i in sc), "scored_test": sum(i["split"] == "test" for i in sc),
                      "by_type": {t: sum(i["type"] == t for i in sc) for t in sorted({i["type"] for i in sc})},
                      "critical": sum(bool(i.get("critical")) for i in sc), "decline_items": sum(bool(i.get("expects_decline")) for i in sc)}, indent=1))


if __name__ == "__main__":
    main()
