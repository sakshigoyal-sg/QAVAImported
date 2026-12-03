"""Deterministic lexical lookup over the Core HR functional pack (data/oracle_knowledge/core_hr_functional.json).

Why it exists: the pack's chapters were fetched into a local cache but were never indexed in the vector store, so Copilot
retrieval could not return them (retrieval-only benchmark, dev split: 0 of 5 Core HR items). This module lets the pack's
verbatim quotes ground an answer without touching the store, without embeddings and without any API call.

Each hit is a verbatim Oracle quote with its docs.oracle.com URL. Verification level: machine_verified_quote (the quote exists
at the URL); the pack is sme_review: pending. A hit is returned only when at least MIN_TERMS distinct query terms match and the
score clears MIN_SCORE, so unrelated questions get nothing rather than a weak guess.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Optional

PACK_PATH = Path(__file__).resolve().parent.parent / "data" / "oracle_knowledge" / "core_hr_functional.json"
MIN_TERMS = 2
MIN_SCORE = 6.0
_STOP = set("the and for are with that this what which when how does you your can will not from into have has was were its "
            "use used using should would could about between within who whom their there then than them they but any all "
            "oracle fusion cloud".split())
_entries: Optional[list] = None
_idf: dict = {}
_avg_len = 1.0


def _tokens(text: str) -> list:
    out = []
    for w in re.findall(r"[a-z0-9]{3,}", (text or "").lower()):
        if w in _STOP:
            continue
        out.append(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def _load() -> list:
    global _entries, _idf, _avg_len
    if _entries is not None:
        return _entries
    _entries = []
    try:
        pack = json.loads(PACK_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _entries
    seen = set()
    for topic, body in (pack.get("topics") or {}).items():
        for field, items in (body.get("process_knowledge") or {}).items():
            for it in items or []:
                quote = " ".join((it.get("quote") or "").split())
                url = it.get("source_url") or ""
                if not quote or not url or (quote, url) in seen:
                    continue
                seen.add((quote, url))
                toks = _tokens(quote + " " + (it.get("statement") or "") + " " + topic.replace("_", " "))
                _entries.append({"topic": topic, "field": field, "quote": quote, "source_url": url,
                                 "statement": it.get("statement") or "", "tf": Counter(toks), "len": len(toks)})
    df = Counter(t for e in _entries for t in e["tf"])
    n = max(len(_entries), 1)
    _idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
    _avg_len = sum(e["len"] for e in _entries) / n if _entries else 1.0
    return _entries


_STRONG_GENERIC = ("employee", "worker", "hcm", "human resources", "hire", "rehire", "termination", "terminate", "assignment",
                   "legal employer", "core hr", "department")
_WEAK_GENERIC = ("person", "manager")


def _anchors() -> tuple:
    """(strong, weak) phrases marking a question as Core HR. Strong: HR-specific nouns and the pack's multi-word topic names.
    Weak: words that are common outside HR ("job role", "position", "grade", "location", "manager"); they only count in numbers."""
    strong, weak = set(_STRONG_GENERIC), set(_WEAK_GENERIC)
    for e in _load():
        words = e["topic"].replace("_", " ").split()
        forms = {" ".join(words), " ".join(words[:-1] + [words[-1][:-1]]) if words[-1].endswith("s") else " ".join(words)}
        (strong if len(words) >= 2 else weak).update(forms)
    return strong, weak


def is_core_hr_question(question: str, pillar: Optional[str] = None) -> bool:
    """True when the question names Core HR concepts: one strong anchor or three weak ones. A resolved non-HCM pillar vetoes it
    (a Financials business unit or an Accounts Payable Manager job role is not Core HR)."""
    if pillar and pillar.strip().lower() not in ("hcm", "human capital management", "general", ""):
        return False
    q = re.sub(r"\s+", " ", " " + re.sub(r"[^a-z0-9 ]+", " ", (question or "").lower()) + " ")
    strong, weak = _anchors()
    hit = lambda a: f" {a} " in q or f" {a}s " in q  # noqa: E731
    return any(hit(a) for a in strong) or sum(1 for a in weak if hit(a)) >= 3


def search(query: str, k: int = 3, pillar: Optional[str] = None) -> list:
    """Top k pack quotes for a question, or [] when it is not a Core HR question or nothing clears the relevance bar."""
    if not is_core_hr_question(query, pillar):
        return []
    entries = _load()
    q = [t for t in dict.fromkeys(_tokens(query)) if t in _idf]
    if len(q) < MIN_TERMS:
        return []
    scored = []
    for e in entries:
        matched = [t for t in q if t in e["tf"]]
        if len(matched) < MIN_TERMS:
            continue
        s = 0.0
        for t in matched:
            f = e["tf"][t]
            s += _idf[t] * (f * 2.2) / (f + 1.2 * (0.25 + 0.75 * e["len"] / _avg_len))
        if s >= MIN_SCORE:
            scored.append((s, e))
    scored.sort(key=lambda x: -x[0])
    out, per_url = [], Counter()
    for s, e in scored:
        if per_url[e["source_url"]] >= 2:  # do not let one chapter fill every slot
            continue
        per_url[e["source_url"]] += 1
        out.append({"text": e["quote"], "metadata": {"url": e["source_url"], "module": "Core HR", "type": "oracle_doc",
                                                     "source": "pack:core_hr_functional", "title": f"Core HR: {e['topic'].replace('_', ' ')}",
                                                     "verification": "machine_verified_quote", "sme_review": "pending"},
                    "distance": 1.0, "score": round(s, 3), "topic": e["topic"], "field": e["field"], "id": f"pack:{e['topic']}:{len(out)}"})
        if len(out) >= k:
            break
    return out
