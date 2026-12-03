#!/usr/bin/env python3
"""Status and change detection for data/oracle_knowledge/source_registry.json. Reports; never ingests; no recurring job.

    python3 scripts/oracle_source_registry.py status
    python3 scripts/oracle_source_registry.py check [--write]   # one request per watched source, rate limited

check: for GitHub sources compares the branch HEAD SHA with `reviewed_commit` (one API call); for docs guides hashes the
table-of-contents page and compares with `content_hash` (first run records the baseline only with --write). A difference
means "inspect and review", not "update". HTTP errors (e.g. 403) are reported as access limits and never worked around.
"""
import hashlib
import json
import sys
import time
from datetime import date
from pathlib import Path

import httpx

REG = Path(__file__).resolve().parent.parent / "data" / "oracle_knowledge" / "source_registry.json"
DELAY = 1.0
UA = "qava-source-check (read-only)"


def main(argv):
    cmd = argv[0] if argv else "status"
    reg = json.loads(REG.read_text())
    if cmd == "status":
        for s in reg["sources"]:
            print(f"{s['id']:<28} {s['kind']:<15} watch={s.get('watch')} verification={s['verification'][:48]} sme={s['sme_status']}")
        return 0
    if cmd != "check":
        print(__doc__)
        return 2
    write = "--write" in argv
    changed = 0
    with httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True) as c:
        for s in reg["sources"]:
            if not s.get("watch"):
                continue
            time.sleep(DELAY)
            try:
                if s["kind"] == "github":
                    r = c.get(f"https://api.github.com/repos/{s['repo']}/commits/{s['branch']}")
                    r.raise_for_status()
                    cur = r.json()["sha"]
                    state = "unchanged" if cur == s["reviewed_commit"] else f"CHANGED upstream {cur[:10]} (reviewed {s['reviewed_commit'][:10]})"
                else:
                    r = c.get(s["url"])
                    r.raise_for_status()
                    cur = hashlib.sha256(r.content).hexdigest()
                    if not s.get("content_hash"):
                        state = "baseline recorded" if write else "no baseline (rerun with --write)"
                        if write:
                            s["content_hash"] = cur
                    else:
                        state = "unchanged" if cur == s["content_hash"] else "CHANGED (inspect and review)"
                if write:
                    s["last_checked"] = date.today().isoformat()
            except httpx.HTTPStatusError as e:
                state = f"ACCESS LIMIT HTTP {e.response.status_code} (not bypassed)"
            except Exception as e:  # noqa: BLE001
                state = f"error: {type(e).__name__}"
            changed += state.startswith("CHANGED")
            print(f"{s['id']:<28} {state}")
    if write:
        REG.write_text(json.dumps(reg, indent=2) + "\n")
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
