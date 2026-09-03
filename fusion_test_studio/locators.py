"""Fusion-aware locator generation and deterministic ranking."""

import re
from typing import Dict, List

from .contracts import LocatorCandidate


DYNAMIC_ID_RE = re.compile(r"(^|[:_-])(\d{3,}|[a-f0-9]{8,})(?:$|[:_-])", re.I)


def _candidate(strategy: str, value: str, stability: float, uniqueness: float, readability: float, reason: str, match_count: int = 1) -> LocatorCandidate:
    return LocatorCandidate(strategy, value, stability, uniqueness, readability, reason, match_count)


def build_locator_candidates(role: str, name: str, label: str, attributes: Dict[str, str]) -> List[LocatorCandidate]:
    candidates: List[LocatorCandidate] = []
    if role and name:
        candidates.append(_candidate("role", f"{role}:{name}", 0.94, 0.90, 0.98, "accessible role and name"))
    if label:
        candidates.append(_candidate("label", label, 0.91, 0.86, 0.97, "associated field label"))
    for key in ("data-testid", "data-test-id", "data-automation-id"):
        if attributes.get(key):
            candidates.append(_candidate("test_id", attributes[key], 0.96, 0.96, 0.86, f"stable {key}"))
    element_id = attributes.get("id", "")
    if element_id and not DYNAMIC_ID_RE.search(element_id):
        candidates.append(_candidate("attribute", f"id={element_id}", 0.72, 0.92, 0.78, "non-dynamic id fallback"))
    if attributes.get("name"):
        candidates.append(_candidate("attribute", f"name={attributes['name']}", 0.74, 0.80, 0.76, "named control fallback"))
    deduped = {(item.strategy, item.value): item for item in candidates}
    return sorted(deduped.values(), key=locator_score, reverse=True)


def locator_score(candidate: LocatorCandidate) -> float:
    penalty = 0.0
    if candidate.match_count is not None and candidate.match_count != 1:
        penalty += 0.35
    if candidate.strategy == "xpath":
        penalty += 0.30
    if candidate.strategy == "css":
        penalty += 0.15
    return round((candidate.stability * 0.45 + candidate.uniqueness * 0.35 + candidate.readability * 0.20) - penalty, 4)

