"""Fusion-aware locator generation and deterministic ranking."""

import re
from typing import Dict, List, Optional
from urllib.parse import urljoin

from .contracts import LocatorCandidate


DYNAMIC_ID_RE = re.compile(r"(^|[:_-])(\d{3,}|[a-f0-9]{8,})(?:$|[:_-])", re.I)

_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> set:
    return set(_WORD_RE.findall((text or "").casefold()))


def text_similarity(a: str, b: str) -> float:
    """Deterministic, bounded token-overlap (Jaccard) similarity -- explicitly
    NOT ML/embedding-based or fuzzy edit-distance, consistent with this
    module's "no ML" constraint. Used only to decide whether a live-DOM
    element is a plausible healing-rediscovery candidate worth scoring at
    all (see browser_agent.py's _attempt_healing); it never influences
    locator_score()/propose_healing()'s actual confidence gating, which stays
    unchanged. Catches routine label rewording ("Submit Order" -> "Submit
    the Order") that literal substring containment misses outright."""
    tokens_a, tokens_b = _tokenize(a), _tokenize(b)
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)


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
    "id",
    "name",
    "placeholder",
    "href",
    "title",
    "alt",
    "aria-labelledby",
    "data-automation-id",
    "data-testid",
    "data-test-id",
    "data-oj-subid",
}


def _candidate(
    strategy: str,
    value: str,
    stability: float,
    uniqueness: float,
    readability: float,
    reason: str,
    match_count: Optional[int] = None,
) -> LocatorCandidate:
    return LocatorCandidate(strategy, value, stability, uniqueness, readability, reason, match_count)


def build_locator_candidates(
    role: str,
    name: str,
    label: str,
    attributes: Dict[str, str],
    page_url: Optional[str] = None,
    row_context: Optional[Dict[str, object]] = None,
) -> List[LocatorCandidate]:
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
        candidates.append(
            _candidate("attribute", f"name={attributes['name']}", 0.74, 0.80, 0.76, "named control fallback")
        )
    if attributes.get("placeholder"):
        candidates.append(
            _candidate(
                "attribute", f"placeholder={attributes['placeholder']}", 0.70, 0.72, 0.88, "placeholder fallback"
            )
        )
    href = attributes.get("href", "")
    if href and not href.casefold().startswith(("javascript:", "data:")):
        candidates.append(_candidate("attribute", f"href={href}", 0.84, 0.86, 0.82, "recorded relative link target"))
        if page_url:
            absolute_href = urljoin(page_url, href)
            if absolute_href != href:
                # Lower stability/uniqueness than the raw literal candidate so it only
                # gets tried when the raw attribute drifts between relative/absolute form
                # between recording and playback -- never replaces the primary candidate.
                candidates.append(
                    _candidate(
                        "attribute", f"href={absolute_href}", 0.80, 0.84, 0.78, "normalized absolute link target"
                    )
                )
    if name:
        candidates.append(_candidate("text", name, 0.55, 0.55, 0.90, "visible text last resort"))
    if row_context:
        # Addresses the common ADF/Redwood pattern where a cell's own control
        # (a link, an inline button) has no stable identity of its own, but
        # the repeating row it lives in does. Ranked above the generic
        # id/name/placeholder/text fallbacks (0.70-0.74) since a row-scoped
        # lookup is specifically more targeted for exactly the case where
        # those fallbacks are the only alternative; still below a direct
        # stable-attribute match on the element itself (0.95).
        row_value = f"{row_context['attribute']}={row_context['value']}::{row_context['cell_index']}"
        candidates.append(
            _candidate("row_cell", row_value, 0.80, 0.85, 0.65, "stable row identity plus relative cell position")
        )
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


_ANCESTOR_CONTEXT_BONUS_PER_MATCH = 0.03
_ANCESTOR_CONTEXT_BONUS_CAP = 0.06


def locator_score_with_context(
    candidate: LocatorCandidate,
    recorded_ancestor_context: Optional[List[str]] = None,
    current_ancestor_context: Optional[List[str]] = None,
) -> float:
    """locator_score() plus a small, deterministic tie-break bonus when the
    ancestor landmark text captured at record time overlaps the current page's
    ancestor context for a live-DOM rediscovery candidate. This is used ONLY by
    healing rediscovery (never by build_locator_candidates' own recording-time
    ranking, and never as a standalone selector strategy) -- ancestor context
    disambiguates between otherwise-tied candidates, it never outweighs a
    strategy-tier difference (the cap is well below any single scoring
    component's weight in locator_score)."""
    base = locator_score(candidate)
    recorded = set(recorded_ancestor_context or [])
    current = set(current_ancestor_context or [])
    if not recorded or not current:
        return base
    overlap = len(recorded & current)
    bonus = min(overlap * _ANCESTOR_CONTEXT_BONUS_PER_MATCH, _ANCESTOR_CONTEXT_BONUS_CAP)
    return round(base + bonus, 4)
