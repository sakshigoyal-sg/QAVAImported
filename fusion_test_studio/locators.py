"""Fusion-aware locator generation and deterministic ranking."""

import re
from typing import Dict, List, Optional

from .contracts import LocatorCandidate


DYNAMIC_ID_RE = re.compile(r"(^|[:_-])(\d{3,}|[a-f0-9]{8,})(?:$|[:_-])", re.I)

HTML_TAG_TO_ARIA_ROLE = {
    "a": "link",
    "button": "button",
    "select": "combobox",
    "textarea": "textbox",
}


def normalize_accessible_role(role: str, attributes: Optional[Dict[str, str]] = None) -> str:
    """Convert legacy HTML-tag captures into roles Playwright understands."""
    normalized = (role or "").strip().casefold()
    if normalized != "input":
        return HTML_TAG_TO_ARIA_ROLE.get(normalized, normalized)
    input_type = ((attributes or {}).get("type") or "text").strip().casefold()
    if input_type in {"button", "submit", "reset", "image"}:
        return "button"
    if input_type == "checkbox":
        return "checkbox"
    if input_type == "radio":
        return "radio"
    if input_type == "range":
        return "slider"
    return "textbox"


SAFE_ATTRIBUTE_KEYS = {
    "id", "name", "placeholder", "href", "title", "alt", "aria-labelledby",
    "data-automation-id", "data-testid", "data-test-id", "data-oj-subid",
}


def _candidate(strategy: str, value: str, stability: float, uniqueness: float, readability: float, reason: str, match_count: Optional[int] = None) -> LocatorCandidate:
    return LocatorCandidate(strategy, value, stability, uniqueness, readability, reason, match_count)


def build_locator_candidates(role: str, name: str, label: str, attributes: Dict[str, str]) -> List[LocatorCandidate]:
    candidates: List[LocatorCandidate] = []
    role = normalize_accessible_role(role, attributes)
    if role and name:
        candidates.append(_candidate("role", f"{role}:{name}", 0.94, 0.90, 0.98, "accessible role and name"))
    if label:
        candidates.append(_candidate("label", label, 0.91, 0.86, 0.97, "associated field label"))
    if attributes.get("data-testid"):
        candidates.append(_candidate("test_id", attributes["data-testid"], 0.96, 0.96, 0.86, "stable data-testid"))
    for key in ("data-test-id", "data-automation-id", "data-oj-subid"):
        if attributes.get(key):
            candidates.append(_candidate("attribute", f"{key}={attributes[key]}", 0.95, 0.95, 0.82, f"stable {key}"))
    element_id = attributes.get("id", "")
    if element_id and not DYNAMIC_ID_RE.search(element_id):
        candidates.append(_candidate("attribute", f"id={element_id}", 0.72, 0.92, 0.78, "non-dynamic id fallback"))
    if attributes.get("name"):
        candidates.append(_candidate("attribute", f"name={attributes['name']}", 0.74, 0.80, 0.76, "named control fallback"))
    if attributes.get("placeholder"):
        candidates.append(_candidate("attribute", f"placeholder={attributes['placeholder']}", 0.70, 0.72, 0.88, "placeholder fallback"))
    href = attributes.get("href", "")
    if href and not href.casefold().startswith(("javascript:", "data:")):
        candidates.append(_candidate("attribute", f"href={href}", 0.84, 0.86, 0.82, "recorded relative link target"))
    if name:
        candidates.append(_candidate("text", name, 0.55, 0.55, 0.90, "visible text last resort"))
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
