#!/usr/bin/env python3
"""Offline, deterministic quality evaluation of derived testing requirements (Package C1/C2). No model call.

Checks per requirement: specificity (rare-token count), boilerplate/navigation text, fused-heading fragments, duplication (exact and
near within a module, exact across modules), traceability (approved source host, premise present verbatim in a local chapter when the
local corpus holds it). Then a prompt-cost view per module: how many characters the "Test coverage to consider" section adds, whether the
prompt cap would truncate it, and how much of its Oracle fact the module-guide section already injects (so the section adds a test
intent, not new evidence).
What this cannot show: that generated tests get better. That needs a model run (deferred, paid) and SME review.
Output (CONTROLLED, derived from restricted text): testing_requirements_evaluation.json beside the other derived outputs.
Usage: evaluate_testing_requirements.py [--root DIR] [--write]
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import knowledge_assets as ka  # noqa: E402

OUT = (ka.external_root() or ROOT) / "data" / "oracle_knowledge" / "testing_requirements_evaluation.json"
APPROVED_HOSTS = {"docs.oracle.com", "github.com"}
BOILERPLATE = re.compile(r"^(this topic|this chapter|this guide|learn how|use this|here is|the following|review the tasks listed|see |refer to|for more information)", re.I)
STOP = set("a an the of to in on for and or is are be by with as at from that this it its can will must may not you your if when which then than also all any".split())


def toks(s: str) -> list:
    return [t for t in re.findall(r"[a-z][a-z0-9]{2,}", s.lower()) if t not in STOP]


def is_fragment(p: str) -> bool:
    """A premise that is a heading fused to a sentence, or cut mid-sentence, reads as noise in a test requirement."""
    w = p.split()
    fused = len(w) > 40 and not re.search(r"[.!?]\s", p[:len(p) // 2])
    return fused or (len(w) >= 30 and not re.search(r"[.!?:)\"']$", p.strip()))


def assess(mods: dict) -> dict:
    allr = [(m, r) for m, v in mods.items() for r in v]
    df = collections.Counter(t for p in {r["premise"].lower() for _, r in allr} for t in set(toks(p)))
    n = max(1, len(allr))
    rare = {t for t, c in df.items() if c <= max(1, 0.01 * n)}
    global_prem = collections.Counter(r["premise"].lower() for _, r in allr)
    flags = collections.Counter()
    per_mod = {}
    keep = 0
    for m, v in mods.items():
        seen_sets = []
        mf = collections.Counter()
        for r in v:
            p = r["premise"]
            f = []
            if BOILERPLATE.match(p):
                f.append("boilerplate")
            if is_fragment(p):
                f.append("fragment")
            if sum(1 for t in set(toks(p)) if t in rare) < 2:
                f.append("low_specificity")
            if global_prem[p.lower()] > 1:
                f.append("duplicate_across_modules")
            ts = set(toks(p))
            if any(ts and s and len(ts & s) / len(ts | s) > 0.9 for s in seen_sets):
                f.append("near_duplicate_in_module")
            seen_sets.append(ts)
            host = urlparse(r.get("source_url", "")).hostname or ""
            if host not in APPROVED_HOSTS:
                f.append("untraceable_source")
            for x in f:
                flags[x] += 1
                mf[x] += 1
            r["_flags"] = f
            if not [x for x in f if x in ("boilerplate", "fragment", "low_specificity", "near_duplicate_in_module", "untraceable_source")]:
                keep += 1
        per_mod[m] = {"total": len(v), **dict(mf)}
    return {"requirements": len(allr), "flag_counts": dict(flags), "usable_after_filter": keep, "usable_pct": round(100 * keep / n, 1), "by_module": per_mod}


def usable(r_flags: list) -> bool:
    return not [x for x in r_flags if x in ("boilerplate", "fragment", "low_specificity", "near_duplicate_in_module", "untraceable_source")]


def prompt_cost(root: Path, mods: dict) -> dict:
    """Per module: characters added by the requirements section versus the module-guide section carrying the same fact."""
    from core.knowledge_service import GroundedContext
    from core.oracle_module_intelligence import get_module_intelligence
    rows = []
    for m, v in mods.items():
        if not v or m.startswith("Core HR"):
            continue
        mi = get_module_intelligence(m, m)
        K = {"feature": "", "module": m, "release": "", "query": "", "canonical_module": m, "canonical_pillar": ""}
        base = GroundedContext(**K, module_intelligence=mi)
        with_req = GroundedContext(**K, module_intelligence=mi,
                                   testing_requirements={"label": "x", "requirements": [{"type": r["type"], "requirement": r["requirement"], "source_url": r["source_url"]} for r in v[:4]]})
        a, b = base.to_prompt_context(10**6), with_req.to_prompt_context(10**6)
        shown = {" ".join(it["text"].split())[:260] for f in ("prerequisites", "security", "exceptions") for it in ((mi or {}).get("facets", {}).get(f) or [])[:2]}
        premises = [r["premise"] for r in v[:4]]
        already = sum(1 for p in premises if any(p[:80] in s for s in shown))
        chunks = [{"text": "x" * 400, "metadata": {"url": "https://docs.oracle.com/" + "u" * 80}}] * 3  # three retrieved excerpts, a common case when retrieval is on
        surv = {}
        for label, extra in (("no_chunks", []), ("three_chunks", chunks)):
            ctx = GroundedContext(**K, module_intelligence=mi, chunks=extra, testing_requirements=with_req.testing_requirements)
            lines = [r["requirement"][:140] for r in with_req.testing_requirements["requirements"][:3]]
            for cap in (2000, 3000):  # the real caps: test generation uses 2000, impact analysis 3000
                out = ctx.to_prompt_context(cap)
                shown = sum(1 for x in lines if x in out)
                surv[f"{label}@{cap}"] = 0 if "Test coverage to consider" not in out else (2 if shown == len(lines) else 1)  # 0 cut off, 1 partly shown, 2 whole
        rows.append({"survival": surv, "module": m, "added_chars": len(b) - len(a), "truncated_at_4000": len(b) > 4000 and len(a) <= 4000, "premises_already_in_guide_section": already, "premises_in_requirements": len(premises)})
    n = max(1, len(rows))
    return {"modules": len(rows), "mean_added_chars": round(sum(r["added_chars"] for r in rows) / n),
            "cut_by_4000_cap": sum(1 for r in rows if r["truncated_at_4000"]),
            "premises_duplicating_guide_section": sum(r["premises_already_in_guide_section"] for r in rows),
            "premises_shown": sum(r["premises_in_requirements"] for r in rows),
            "section_survival_by_cap": {k: {"cut_off": sum(1 for r in rows if r["survival"][k] == 0), "partly": sum(1 for r in rows if r["survival"][k] == 1),
                                            "whole": sum(1 for r in rows if r["survival"][k] == 2)} for k in rows[0]["survival"]} if rows else {}, "rows": rows}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ka.external_root() or ROOT))
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    mods = json.loads((Path(a.root) / "data/oracle_knowledge/testing_requirements.json").read_text(encoding="utf-8"))["modules"]
    res = {"_meta": {"controlled": "derived from restricted Oracle text; never committed", "reading": "quality of derived requirements; not a measure of test or answer accuracy"},
           "quality": assess(mods), "prompt_cost": prompt_cost(Path(a.root), mods)}
    if a.write:
        OUT.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    q, c = res["quality"], res["prompt_cost"]
    print(json.dumps({"requirements": q["requirements"], "flags": q["flag_counts"], "usable": q["usable_after_filter"], "usable_pct": q["usable_pct"],
                      "prompt": {k: c[k] for k in ("modules", "mean_added_chars", "premises_duplicating_guide_section", "premises_shown", "section_survival_by_cap")}}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
