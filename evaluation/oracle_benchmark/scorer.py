"""Deterministic scoring for the Oracle accuracy benchmark. No LLM, no network.

An answer is CORRECT when every expected fact is covered (one of its match_any terms appears, normalised) and no forbidden claim appears.
`expects_decline` items are correct only when the answer says the information is not available/stated and asserts none of the forbidden claims.
Unsupported claims are measured only as forbidden-claim hits (deterministic lower bound; a broader judge, if used, is reported separately).
A critical error is an incorrect answer on a `critical` item.
"""
from __future__ import annotations

import re
from typing import Iterable

DECLINE = re.compile(r"(?i)(not (stated|specified|documented|covered|mentioned|found|available|described)|does not (state|specify|say|cover|mention|provide)|"
                     r"cannot (find|confirm|determine)|can't (find|confirm)|no (information|mention|details?)|insufficient|unable to (find|confirm)|"
                     r"(don't|do not) have (enough|any|that))")
RELEASE = re.compile(r"(?i)\b(2[0-9][a-e])\b")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower()).strip()


def score_item(item: dict, answer: str) -> dict:
    a = norm(answer)
    forbidden = [t for t in item.get("forbidden_claims", []) if norm(t) in a]
    declined = bool(DECLINE.search(answer))
    if item.get("expects_decline"):
        facts_ok, covered = declined and not forbidden, []
    else:
        covered = [any(norm(t) in a for t in f["match_any"]) for f in item["expected_facts"]]
        facts_ok = all(covered)
    correct = facts_ok and not forbidden
    rel = item.get("release")
    release_ok = None
    if rel and (item.get("type") == "release_specific" or item.get("domain") == "releases_redwood"):
        mentioned = {m.upper() for m in RELEASE.findall(answer)}
        release_ok = rel.upper() in mentioned and not (mentioned - {rel.upper()} and not item.get("expects_decline"))
    return {"id": item["id"], "correct": correct, "facts_covered": covered, "forbidden_hits": forbidden, "declined": declined,
            "release_ok": release_ok, "critical_error": bool(item.get("critical")) and not correct}


def aggregate(items: Iterable[dict], results: dict) -> dict:
    """results: id -> answer text. Items with status source_pending or no answer are counted, not scored."""
    rows = []
    pending = 0
    for it in items:
        if it.get("status") == "source_pending":
            pending += 1
            continue
        if it["id"] in results:
            rows.append((it, score_item(it, results[it["id"]])))
    n = len(rows)
    rel = [r["release_ok"] for _, r in rows if r["release_ok"] is not None]
    by: dict = {}
    for it, r in rows:
        for k in (("domain", it["domain"]), ("type", it["type"]), ("split", it.get("split", "unassigned"))):
            b = by.setdefault(f"{k[0]}:{k[1]}", [0, 0])
            b[0] += r["correct"]
            b[1] += 1
    return {"scored": n, "source_pending_not_scored": pending,
            "accuracy": round(sum(r["correct"] for _, r in rows) / n, 3) if n else None,
            "release_applicability_accuracy": round(sum(rel) / len(rel), 3) if rel else None, "release_items": len(rel),
            "unsupported_claim_rate_lower_bound": round(sum(bool(r["forbidden_hits"]) for _, r in rows) / n, 3) if n else None,
            "critical_errors": sum(r["critical_error"] for _, r in rows), "critical_items": sum(bool(it.get("critical")) for it, _ in rows),
            "by_group": {k: {"correct": v[0], "n": v[1], "accuracy": round(v[0] / v[1], 3)} for k, v in sorted(by.items())}}
