#!/usr/bin/env python3
"""Lexical activation check for the skill library (a proxy, not proof that a model follows a skill).

For each task prompt in tests/fixtures/skill_activation_cases.json, ranks every skill by TF-IDF cosine similarity between the prompt and the
skill's `name` + `description`, and reports whether the expected skill is in the top K. Also flags pairs of skills whose descriptions are so
similar that activation would be ambiguous. Exit 1 when a case misses or a pair overlaps beyond the threshold.
Usage: python3 dev/check_skill_activation.py [--k 3] [--overlap 0.55]
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STOP = set("the a an and or of to in for on is are be this that it with as by at from we i can do how what which does when into use used using before after not no add new".split())


def toks(s: str) -> list:
    return [w for w in re.findall(r"[a-z0-9_]+", s.lower()) if w not in STOP and len(w) > 2]


def load_skills() -> dict:
    out = {}
    for f in sorted((ROOT / ".claude/skills").glob("*/SKILL.md")):
        t = f.read_text(encoding="utf-8")
        m = re.match(r"---\n(.*?)\n---", t, re.S)
        fm = dict(re.findall(r"^(\w+):\s*(.*)$", m.group(1), re.M)) if m else {}
        out[f.parent.name] = f"{f.parent.name.replace('-', ' ')} {fm.get('description', '')}"
    return out


def vectors(docs: dict):
    n = len(docs)
    df = Counter(w for d in docs.values() for w in set(toks(d)))
    idf = {w: math.log((1 + n) / (1 + c)) + 1 for w, c in df.items()}

    def vec(text):
        c = Counter(toks(text))
        v = {w: (1 + math.log(k)) * idf.get(w, math.log(1 + n) + 1) for w, k in c.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1
        return {w: x / norm for w, x in v.items()}
    return vec


def cos(a: dict, b: dict) -> float:
    return sum(x * b.get(w, 0) for w, x in a.items())


def run(k: int = 3, overlap: float = 0.55) -> dict:
    skills = load_skills()
    vec = vectors(skills)
    sv = {n: vec(d) for n, d in skills.items()}
    cases = json.loads((ROOT / "tests/fixtures/skill_activation_cases.json").read_text())["cases"]
    misses, rows = [], []
    for prompt, expected in cases:
        pv = vec(prompt)
        rank = sorted(skills, key=lambda n: -cos(pv, sv[n]))
        pos = rank.index(expected) + 1 if expected in rank else None
        rows.append({"prompt": prompt, "expected": expected, "rank": pos, "top": rank[:3]})
        if pos is None or pos > k:
            misses.append(rows[-1])
    names = list(skills)
    pairs = [(a, b, round(cos(sv[a], sv[b]), 2)) for i, a in enumerate(names) for b in names[i + 1:] if cos(sv[a], sv[b]) >= overlap]
    return {"skills": len(skills), "cases": len(cases), "hit_top1": sum(1 for r in rows if r["rank"] == 1), "hit_topk": sum(1 for r in rows if r["rank"] and r["rank"] <= k),
            "k": k, "misses": misses, "overlapping_pairs": pairs, "rows": rows}


if __name__ == "__main__":
    k = int(sys.argv[sys.argv.index("--k") + 1]) if "--k" in sys.argv else 3
    ov = float(sys.argv[sys.argv.index("--overlap") + 1]) if "--overlap" in sys.argv else 0.55
    r = run(k, ov)
    print(f"{r['skills']} skills, {r['cases']} cases: top-1 {r['hit_top1']}, top-{k} {r['hit_topk']}")
    for m in r["misses"]:
        print(f"MISS rank={m['rank']} expected={m['expected']} got={m['top']} :: {m['prompt']}")
    for a, b, s in r["overlapping_pairs"]:
        print(f"OVERLAP {s} {a} <-> {b}")
    sys.exit(1 if r["misses"] or r["overlapping_pairs"] else 0)
