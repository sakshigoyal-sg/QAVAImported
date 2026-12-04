#!/usr/bin/env python3
"""Build Oracle functional evaluation tasks with a leakage-safe dev / held-out split (Package C3/C4). No model call.

Tasks are derived by rule from the existing controlled packs: each task asks, for one module and one chapter title, what the guide says
about one facet (prerequisites, security, exceptions, business rules, configuration, integrations). Expected facts are verbatim quotes
with their source URL (no paraphrase is invented); the question carries the chapter title and facet but never the quoted sentence.
Pillars: core_hr, financials, procurement, order_management, scm_manufacturing, projects (pillar from the depth matrix; modules outside
the six pillars are not sampled). SME review stays pending: these tasks test retrieval and evidence, not correctness.

Split rule: by SOURCE CHAPTER (hash of the URL), so no chapter and no quote appears in both splits. dev (about 30 percent) is for
iteration; held-out is sealed: the runner refuses it without --heldout and logs every access. The split manifest records file hashes
at build time. Output is CONTROLLED (derived from restricted Oracle text, ADR-096): evaluation/oracle_functional/ under the bundle.
Usage: build_functional_eval.py [--root DIR] [--per-pillar N] [--corpus DIR]
"""
import argparse
import collections
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import knowledge_assets as ka  # noqa: E402
from evaluation.oracle_functional import checks  # noqa: E402

BASE = ka.external_root() or ROOT
PILLARS = ("core_hr", "financials", "procurement", "order_management", "scm_manufacturing", "projects")
ASK = {"prerequisites": "must be in place before you proceed", "security": "security or access requirements apply",
       "exceptions": "restrictions or exceptions apply", "business_rules": "rules govern the behaviour",
       "configuration": "configuration options are described", "integrations": "integration or dependency points are described"}
CORE_DIMS = {"prerequisites": "prerequisites", "security_restrictions": "security", "exceptions": "exceptions", "business_rules": "business_rules",
             "configuration": "configuration", "cross_module_dependencies": "integrations"}
DEV_SHARE = 30  # percent of source chapters


def bucket(url: str) -> int:
    return int(hashlib.sha256(url.encode()).hexdigest(), 16) % 100


def terms(quote: str, df: collections.Counter, n: int) -> list:
    t = [x for x in dict.fromkeys(checks.toks(quote)) if df[x] / n < 0.02]
    t.sort(key=lambda x: (df[x], x))
    return t[:4] or checks.toks(quote)[:2]


def title_of(url: str, corpus) -> str:
    c = corpus.chapters.get(url)
    return (c or {}).get("title", "").strip()


def collect(kd: Path, pillar_of: dict, corpus) -> list:
    """(pillar, module, facet, url, quote) candidates from module packs and the Core HR pack; every url must be a local chapter."""
    out = []
    idx = json.loads((kd / "modules/index.json").read_text(encoding="utf-8"))["modules"]
    for e in idx:
        pil = pillar_of.get(e["module"])
        if pil not in PILLARS:
            continue
        mp = json.loads((kd / "modules" / e["file"]).read_text(encoding="utf-8"))
        for facet, items in (mp.get("facets") or {}).items():
            for it in items:
                if facet in ASK and it.get("source_url") in corpus.chapters:
                    out.append((pil, e["module"], facet, it["source_url"], " ".join(it["text"].split())))
    pack = json.loads((kd / "core_hr_functional.json").read_text(encoding="utf-8"))
    for tid, t in pack["topics"].items():
        for dim, facet in CORE_DIMS.items():
            for it in (t.get("process_knowledge") or {}).get(dim) or []:
                if it.get("source_url") in corpus.chapters:
                    out.append(("core_hr", "Core HR", facet, it["source_url"], " ".join(it["statement"].split())))
    return out


def build(kd: Path, corpus, per_pillar: int = 24) -> dict:
    dm = json.loads((kd / "depth_matrix.json").read_text(encoding="utf-8"))
    pillar_of = {m["module"]: m["pillar"] for m in dm["modules"]}
    cands = [c for c in collect(kd, pillar_of, corpus) if len(c[4].split()) >= 8 and norm_ok(c[4], corpus.chapters[c[3]]["text"])]
    df = collections.Counter(t for c in cands for t in set(checks.toks(c[4])))
    n = max(1, len(cands))
    groups = collections.defaultdict(list)  # (pillar, module, facet, url) -> quotes
    for pil, mod, facet, url, q in cands:
        if q not in groups[(pil, mod, facet, url)]:
            groups[(pil, mod, facet, url)].append(q)
    by_pillar = collections.defaultdict(list)
    for (pil, mod, facet, url), quotes in groups.items():
        if len(quotes) >= 2 and title_of(url, corpus):
            by_pillar[pil].append((hashlib.sha256(f"{mod}|{facet}|{url}".encode()).hexdigest(), mod, facet, url, quotes))
    tasks = {"dev": [], "heldout": []}
    used = set()  # a quote used by one task is never reused (the same sentence can sit in two chapters; that would leak across splits)
    for pil in PILLARS:
        seen_mod = collections.Counter()
        chosen = []
        for h, mod, facet, url, quotes in sorted(by_pillar[pil]):  # deterministic order, then cap per module so one module does not dominate
            quotes = [q for q in quotes if checks.norm(q) not in used]
            if len(quotes) < 2 or seen_mod[mod] >= max(3, per_pillar // 4):
                continue
            used.update(checks.norm(q) for q in quotes[:4])
            seen_mod[mod] += 1
            chosen.append((mod, facet, url, quotes))
            if len(chosen) >= per_pillar:
                break
        for i, (mod, facet, url, quotes) in enumerate(chosen):
            ch = corpus.chapters[url]
            ed = ch.get("edition") or checks.release_of(url)
            split = "dev" if bucket(url) < DEV_SHARE else "heldout"
            facts = [{"fact": q, "match_any": terms(q, df, n), "source_url": url, "quote": q} for q in quotes[:4]]
            q = f"In Oracle Fusion {mod}{' (' + ed + ')' if ed else ''}, what does the chapter \"{ch['title']}\" say about which {ASK[facet]}?"
            tasks[split].append({"id": f"{pil[:4].upper()}-{hashlib.sha256((mod + facet + url).encode()).hexdigest()[:6]}", "pillar": pil, "module": mod, "facet": facet,
                                 "question": q, "release": ed or None, "expected_facts": facts, "fact_basis": "verbatim_quote", "forbidden_claims": [],
                                 "type": "functional", "sme_review": "pending", "split": split})
    contamination(tasks, corpus)
    return tasks


def norm_ok(quote: str, text: str) -> bool:
    return checks.norm(quote) in text


def contamination(tasks: dict, corpus) -> None:
    """forbidden_claims: two distinctive terms from a task in ANOTHER pillar that do not occur in the cited chapter, so an answer that
    names them has pulled in content from the wrong area (a plausible hallucination signature; deterministic, not exhaustive)."""
    allt = tasks["dev"] + tasks["heldout"]
    for t in allt:
        text = " ".join(corpus.chapters[f["source_url"]]["text"] for f in t["expected_facts"])
        other = [f["match_any"][0] for o in allt if o["pillar"] != t["pillar"] for f in o["expected_facts"][:1] if f["match_any"]]
        t["forbidden_claims"] = [x for x in other if x not in text][:2]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(BASE))
    ap.add_argument("--corpus", default=str(ROOT / "knowledge_base" / "oracle_docs"))
    ap.add_argument("--per-pillar", type=int, default=24)
    a = ap.parse_args()
    corpus = checks.Corpus.load(Path(a.corpus))
    tasks = build(Path(a.root) / "data/oracle_knowledge", corpus, a.per_pillar)
    out = Path(a.root) / "evaluation/oracle_functional_data"
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"_meta": {"controlled": "derived from restricted Oracle text; never committed", "split_rule": f"sha256(source url) mod 100 < {DEV_SHARE} -> dev, else heldout",
                          "sealed": "heldout is read only with --heldout and every access is logged", "sme_review": "pending",
                          "measures": "retrieval and evidence only; not functional correctness and not answer accuracy"}}
    for name, items in tasks.items():
        text = json.dumps(items, indent=1) + "\n"
        (out / f"{name}.json").write_text(text, encoding="utf-8")
        manifest[name] = {"tasks": len(items), "sha256": hashlib.sha256(text.encode()).hexdigest(), "ids": [t["id"] for t in items],
                          "by_pillar": dict(collections.Counter(t["pillar"] for t in items))}
    (out / "split_manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    problems = checks.dataset_integrity(tasks["dev"], tasks["heldout"], corpus)
    print(json.dumps({k: {"tasks": manifest[k]["tasks"], "by_pillar": manifest[k]["by_pillar"]} for k in ("dev", "heldout")}, indent=1))
    print("integrity problems:", problems or "none")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
