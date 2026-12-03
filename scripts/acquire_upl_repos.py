#!/usr/bin/env python3
"""Controlled acquisition of the UPL-1.0 Oracle repositories into an ISOLATED STAGING AREA (ADR-100, owner approval 2026-12-02).

Never writes to the live knowledge store or Chroma. Content stays in the staging directory (outside the repo); only a metadata
manifest is written to data/oracle_knowledge/upl_staging_manifest.json.

Per repo: shallow clone -> pin the commit -> verify a UPL-1.0 LICENSE file AT THAT REVISION -> file-level screen (third-party or
differently-licensed material, vendored dirs, binaries, oversize) -> categorise included files -> record attribution.
This is not legal advice; the licence verification is a text check, not a rights determination.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
STAGING = Path(os.environ.get("QAVA_STAGING_DIR", str(ROOT.parent.parent / "qava-staging" / "upl-repos")))
OUT = ROOT / "data" / "oracle_knowledge" / "upl_staging_manifest.json"

SKIP_DIRS = {".git", "node_modules", "vendor", "third_party", "thirdparty", "third-party", "dist", "build", "target", "bower_components", "__pycache__"}
BINARY_EXT = {".jar", ".war", ".zip", ".gz", ".tgz", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".class", ".so", ".dll", ".exe", ".woff", ".woff2",
              ".ttf", ".eot", ".mp4", ".mov", ".bar", ".iar", ".par", ".car", ".docx", ".xlsx", ".pptx", ".svg"}
MAX_BYTES = 1_000_000
# Header markers of material that is licensed differently from the repository's UPL grant.
FM_LICENCE = re.compile(r"(?m)^license:\s*(?!.*(upl|universal permissive))\S+")  # SKILL.md frontmatter that declares a different licence
OTHER_LICENCE = re.compile(r"GNU (Lesser |Affero )?General Public|Apache License|MIT License|BSD[- ](2|3)-Clause|Mozilla Public|Eclipse Public|"
                           r"SPDX-License-Identifier:\s*(?!UPL-1\.0)[A-Za-z]", re.I)
UPL_MARK = re.compile(r"Universal Permissive License", re.I)


def categorise(rel: str) -> str:
    p = rel.lower()
    name = p.rsplit("/", 1)[-1]
    if name == "skill.md" or "/skills/" in p or p.startswith("skills/"):
        return "skill"
    if name.endswith((".xsd", ".wsdl", ".sql", ".ddl")) or "schema" in p:
        return "schema"
    if "workflow" in p or "pipeline" in p or name.endswith((".bpmn",)):
        return "workflow"
    if "/test" in p or name.startswith("test") or name.endswith(("test.java", "_test.py", ".spec.js", ".spec.ts")):
        return "test"
    if name.endswith((".json", ".yaml", ".yml", ".xml", ".properties", ".csv", ".toml", ".ini", ".conf")):
        return "configuration_definition"
    if name.endswith((".md", ".rst", ".txt", ".adoc")):
        return "guidance"
    if name.endswith((".java", ".js", ".ts", ".py", ".groovy", ".sh", ".kt", ".cs", ".go", ".html", ".css", ".jsx", ".tsx")):
        return "source"
    return "other"


def run(args, cwd=None, timeout=300):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)


def acquire(repo: str, default_branch: str) -> dict:
    dest = STAGING / repo.replace("/", "__")
    if dest.exists():
        shutil.rmtree(dest)  # staging only; never the repo or any live store
    r = run(["git", "clone", "--depth", "1", "--branch", default_branch, "--no-tags", f"https://github.com/{repo}.git", str(dest)])
    if r.returncode != 0:
        return {"repo": repo, "status": "clone_failed", "error": r.stderr.strip()[:300]}
    commit = run(["git", "rev-parse", "HEAD"], cwd=dest).stdout.strip()
    commit_date = run(["git", "log", "-1", "--format=%cI"], cwd=dest).stdout.strip()
    lic_files = [f for f in sorted(dest.iterdir()) if f.is_file() and re.match(r"(?i)^(licen[sc]e|copying)", f.name)]
    lic_ok, lic_info = False, None
    for f in lic_files:
        t = f.read_text(errors="replace")
        if UPL_MARK.search(t):
            m = re.search(r"Version\s+([0-9.]+)", t)
            copy = re.findall(r"(?im)^\s*copyright.*$", t)[:2]
            lic_ok, lic_info = True, {"file": f.name, "sha256": hashlib.sha256(t.encode()).hexdigest()[:16], "version": m.group(1) if m else None,
                                      "copyright_lines": [c.strip() for c in copy]}
            break
    third_party_notices = [str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file() and ".git" not in p.parts
                           and re.search(r"(?i)third[-_ ]?party", p.name)][:10]
    rec = {"repo": repo, "status": "acquired" if lic_ok else "licence_unverified_at_revision", "branch": default_branch, "commit": commit,
           "commit_date": commit_date, "licence_at_revision": lic_info, "third_party_notice_files": third_party_notices}
    if not lic_ok:
        shutil.rmtree(dest)
        rec["note"] = "no UPL-1.0 licence text at the pinned revision: staged content removed, nothing is eligible"
        return rec
    kept, excluded = [], Counter()
    for p in sorted(dest.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(dest)
        if ".git" in rel.parts:
            continue
        reason = None
        if any(part.lower() in SKIP_DIRS for part in rel.parts):
            reason = "vendored_or_build_directory"
        elif p.suffix.lower() in BINARY_EXT:
            reason = "binary_or_archive"
        elif p.stat().st_size > MAX_BYTES:
            reason = "oversize"
        else:
            head = p.read_text(errors="replace")[:4000]
            if FM_LICENCE.search(head[:1500]):
                reason = "frontmatter_declares_a_different_licence"
            elif OTHER_LICENCE.search(head) and not UPL_MARK.search(head) and p.name.upper() not in ("LICENSE", "LICENSE.TXT", "LICENSE.MD"):
                reason = "file_header_names_a_different_licence"
        if reason:
            excluded[reason] += 1
            p.unlink()  # remove from staging so downstream steps can only see eligible files
        else:
            kept.append(str(rel))
    rec["files_kept"] = len(kept)
    rec["files_excluded"] = dict(excluded)
    rec["by_category"] = dict(Counter(categorise(k) for k in kept))
    rec["kept_paths_sample"] = kept[:15]
    return rec


def main() -> int:
    from core.source_authorization import decision, eligible_repos
    d = decision("oracle_github_upl", "automated_collection")
    if not d["allowed"]:
        print("blocked by source authorization (ADR-100): " + d["reason"])
        return 2
    eligible = set(eligible_repos())
    check = json.loads((ROOT / "data/oracle_knowledge/github_licence_check.json").read_text())["repos"]
    STAGING.mkdir(parents=True, exist_ok=True)
    results = [acquire(r["repo"], r["default_branch"]) for r in check if r["repo"] in eligible]
    out = {"_meta": {"generated_by": "scripts/acquire_upl_repos.py", "staging_dir": "outside the repository (QAVA_STAGING_DIR)",
                     "live_store_written": False, "authorization": "owner approval 2026-12-02; ADR-100 oracle_github_upl automated_collection=conditional",
                     "licence_check": "text check of the UPL-1.0 LICENSE file at the pinned commit plus a file-header screen; not legal advice",
                     "sme_review": "pending"},
           "repos": results}
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    for r in results:
        print(r["repo"], r["status"], r.get("files_kept"), r.get("by_category"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
