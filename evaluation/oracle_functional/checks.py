"""Deterministic, offline checks for Oracle functional evaluation tasks (Package C). No model call, no network, no spend.

Four things are kept apart on purpose, because they answer different questions:
  retrieval accuracy     did the expected source chapter rank in the top k for the question (lexical baseline here)
  evidence coverage      do the cited local sources actually contain every expected fact (verbatim quote check)
  functional correctness needs a human (SME) or a model judge; NOT measured here, never inferred from the others
  end-to-end answer accuracy  needs generated answers and a paid run (deferred); `score_answer` only scores answers it is given
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List

TOKEN = re.compile(r"[a-z][a-z0-9]{2,}")
STOP = set("a an the of to in on for and or is are be by with as at from that this it its can will must may not you your if when which then than also all any what does say about chapter oracle fusion cloud".split())
REL = re.compile(r"/(\d{2}[a-d])/", re.I)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def toks(s: str) -> List[str]:
    return [t for t in TOKEN.findall((s or "").lower()) if t not in STOP]


def release_of(url: str) -> str:
    m = REL.search(url or "")
    return m.group(1).upper() if m else ""


class Corpus:
    """Local chapters keyed by URL: title, edition, normalised text, and a BM25 index over title+text."""

    def __init__(self, chapters: Dict[str, dict]):
        self.chapters = chapters
        self.urls = list(chapters)
        self._tf, self._len, df = [], [], Counter()
        for u in self.urls:
            c = Counter(toks(chapters[u]["title"] + " " + chapters[u]["title"] + " " + chapters[u]["text"][:20000]))
            self._tf.append(c)
            self._len.append(sum(c.values()))
            df.update(c.keys())
        self._n = max(1, len(self.urls))
        self._avg = sum(self._len) / self._n if self.urls else 1.0
        self._idf = {t: math.log(1 + (self._n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    @classmethod
    def load(cls, directory: Path) -> "Corpus":
        ch: Dict[str, dict] = {}
        for f in sorted(Path(directory).glob("*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            u = d.get("chapter_url")
            if not u:
                continue
            e = ch.setdefault(u, {"title": d.get("chapter_title", ""), "edition": d.get("oracle_version", ""), "text": "", "module": (d.get("product") or "")})
            e["text"] += " " + norm(d.get("content", ""))
        return cls(ch)

    def search(self, query: str, k: int = 10) -> List[str]:
        q = [t for t in toks(query)]
        scores = []
        for i, c in enumerate(self._tf):
            s = 0.0
            for t in q:
                f = c.get(t, 0)
                if f:
                    s += self._idf.get(t, 0) * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * self._len[i] / self._avg))
            if s:
                scores.append((s, self.urls[i]))
        scores.sort(key=lambda x: (-x[0], x[1]))
        return [u for _, u in scores[:k]]


def dataset_integrity(dev: List[dict], held: List[dict], corpus: Corpus) -> Dict[str, list]:
    """Problems that would make a score meaningless. Empty lists everywhere means the split is sound."""
    p: Dict[str, list] = defaultdict(list)
    dev_urls = {f["source_url"] for t in dev for f in t["expected_facts"]}
    held_urls = {f["source_url"] for t in held for f in t["expected_facts"]}
    dev_quotes = {norm(f["quote"]) for t in dev for f in t["expected_facts"]}
    for t in dev + held:
        if not t["expected_facts"]:
            p["no_facts"].append(t["id"])
        for f in t["expected_facts"]:
            ch = corpus.chapters.get(f["source_url"])
            if ch is None:
                p["source_not_in_local_corpus"].append(t["id"])
            elif norm(f["quote"]) not in ch["text"]:
                p["quote_not_in_cited_source"].append(t["id"])
            elif t.get("release") and release_of(f["source_url"]) and release_of(f["source_url"]) != t["release"]:
                p["release_mismatch"].append(t["id"])
            if norm(f["quote"])[:60] in norm(t["question"]):
                p["answer_in_question"].append(t["id"])
    for t in held:
        if any(norm(f["quote"]) in dev_quotes for f in t["expected_facts"]):
            p["quote_shared_with_dev"].append(t["id"])
    shared = dev_urls & held_urls
    if shared:
        p["source_shared_between_splits"].extend(sorted(shared))
    return {k: v for k, v in p.items()}


def retrieval_metrics(tasks: List[dict], corpus: Corpus, ks=(1, 3, 5, 10)) -> Dict[str, dict]:
    """Lexical retrieval over local chapters: hit@k and MRR of the first expected chapter, per pillar and overall. Not answer accuracy."""
    rows: Dict[str, list] = defaultdict(list)
    for t in tasks:
        want = {f["source_url"] for f in t["expected_facts"]}
        got = corpus.search(t["question"], max(ks))
        rank = next((i + 1 for i, u in enumerate(got) if u in want), 0)
        rows[t["pillar"]].append(rank)
        rows["ALL"].append(rank)
    out = {}
    for k, ranks in rows.items():
        n = len(ranks)
        out[k] = {"tasks": n, **{f"hit@{x}": round(sum(1 for r in ranks if 0 < r <= x) / n, 3) for x in ks}, "mrr": round(sum(1 / r for r in ranks if r) / n, 3)}
    return out


def evidence_reach(tasks: List[dict], corpus: Corpus, k: int = 5) -> Dict[str, float]:
    """Share of expected match terms present in the text of the top-k retrieved chapters (context recall; says nothing about the answer)."""
    hit = tot = 0
    for t in tasks:
        text = " ".join(corpus.chapters[u]["text"] for u in corpus.search(t["question"], k))
        for f in t["expected_facts"]:
            for m in f["match_any"][:1]:
                tot += 1
                hit += 1 if m in text else 0
    return {"k": k, "term_recall": round(hit / tot, 3) if tot else 0.0, "terms": tot}


def score_answer(task: dict, answer: str, cited_urls: Iterable[str], corpus: Corpus) -> dict:
    """Score a GIVEN answer deterministically. completeness: share of expected facts whose match terms appear. citation_correct: share of cited
    URLs that are expected sources. unsupported: forbidden terms present, or cited URLs not in the local corpus. release_mismatch: cited URLs of another release."""
    a = norm(answer)
    cited = list(dict.fromkeys(cited_urls))
    covered = [f for f in task["expected_facts"] if any(m in a for m in f["match_any"])]
    want = {f["source_url"] for f in task["expected_facts"]}
    forb = [x for x in task.get("forbidden_claims", []) if x in a]
    unknown = [u for u in cited if u not in corpus.chapters]
    wrong_rel = [u for u in cited if task.get("release") and release_of(u) and release_of(u) != task["release"]]
    return {"completeness": round(len(covered) / len(task["expected_facts"]), 3) if task["expected_facts"] else 0.0,
            "citation_correct": round(sum(1 for u in cited if u in want) / len(cited), 3) if cited else None,
            "cited": len(cited), "unsupported_terms": forb, "uncited_unknown_sources": unknown, "release_mismatch": wrong_rel,
            "clean": not forb and not unknown and not wrong_rel}
