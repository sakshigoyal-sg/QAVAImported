"""Locator candidates, scoring and fragility analysis.

Ported from fusion_test_studio/locators.py (scoring weights, dynamic-id rule,
row_cell strategy) and generalised: adapters may add preferred attributes
(e.g. ``data-oj-subid`` for Oracle Fusion, ``data-aura-rendered-by`` is
*excluded* for Salesforce because it is generated per render).

Runtime rule (enforced by the driver, not here): a candidate is only used if it
resolves to exactly one visible element. Scores only decide the order in which
candidates are tried.
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional

DYNAMIC_ID_RE = re.compile(r"(^|[:_-])(\d{3,}|[a-f0-9]{8,})(?:$|[:_-])", re.I)
_WORD_RE = re.compile(r"[a-z0-9]+")

# strategy -> (stability, uniqueness, readability)
_BASE = {
    "test_id":     (0.96, 0.96, 0.86),
    "attribute":   (0.90, 0.92, 0.80),
    "role":        (0.94, 0.90, 0.98),
    "label":       (0.91, 0.86, 0.97),
    "landmark":    (0.87, 0.88, 0.80),
    "within":      (0.84, 0.88, 0.75),     # a stable container (test id / id) around a role locator
    "nth":         (0.55, 0.95, 0.60),     # "the Nth of exactly N": unique, but breaks when the count changes
    "row_cell":    (0.80, 0.85, 0.65),
    "placeholder": (0.70, 0.72, 0.88),
    "text":        (0.55, 0.55, 0.90),
    "text_contains": (0.45, 0.45, 0.80),   # a stable part of the text, for text that carries a volatile value
    "css":         (0.50, 0.60, 0.40),
    "xpath":       (0.35, 0.60, 0.20),
}

# landmark roles worth scoping a locator to, nearest-ancestor first; anything else in the
# captured ancestor chain (a bare SECTION/FORM/etc. with no role/heading) is not used here.
_LANDMARK_ROLES = {"navigation", "banner", "contentinfo", "complementary", "main"}
# Roles a locator may be anchored to (Automation Studio "landmark" strategy): page landmarks plus the
# repeating containers a person picks between, such as the row or card a button sits in.
_ANCHOR_ROLES = _LANDMARK_ROLES | {"row", "listitem", "article", "region", "group", "dialog", "form"}

HTML_TAG_TO_ROLE = {"a": "link", "button": "button", "select": "combobox", "textarea": "textbox"}


def normalize_role(role: str, attributes: Optional[Dict[str, str]] = None) -> str:
    r = (role or "").strip().casefold()
    if r != "input":
        return HTML_TAG_TO_ROLE.get(r, r)
    t = ((attributes or {}).get("type") or "text").casefold()
    return {"button": "button", "submit": "button", "reset": "button", "image": "button",
            "checkbox": "checkbox", "radio": "radio", "range": "slider"}.get(t, "textbox")


def is_dynamic_id(value: str) -> bool:
    return bool(value) and bool(DYNAMIC_ID_RE.search(value))


def score(candidate: dict) -> float:
    s, u, r = _BASE.get(candidate.get("strategy", ""), (0.3, 0.3, 0.3))
    penalty = 0.0
    mc = candidate.get("match_count")
    if mc is not None and mc != 1:
        penalty += 0.35
    if candidate.get("strategy") == "attribute":
        key = str(candidate.get("value", "")).split("=", 1)[0]
        if key == "id":
            s -= 0.18  # ids drift across releases more than test ids
        if key == "name":
            s -= 0.14
    return round(s * 0.45 + u * 0.35 + r * 0.20 - penalty, 4)


_VOLATILE_RE = re.compile(r"[\d₹$€£%]")


def stable_text(name: str) -> str:
    """The leading part of a text that does not change: up to the first word holding a digit or currency sign
    ("Estimated cost ₹95,000" -> "Estimated cost"), or the opening of a very long text. Empty if there is none."""
    words = str(name).split()
    keep = []
    for w in words:
        if _VOLATILE_RE.search(w):
            break
        keep.append(w)
    prefix = " ".join(keep)
    if len(prefix) >= 8 and prefix != " ".join(words):
        return prefix
    if len(" ".join(words)) > 80:
        return " ".join(words)[:60].rsplit(" ", 1)[0]
    return ""


def build_candidates(role: str, name: str, label: str, attributes: Dict[str, str],
                     row_context: Optional[dict] = None,
                     preferred_attributes: Iterable[str] = (),
                     excluded_attributes: Iterable[str] = (),
                     ancestors: Optional[List[dict]] = None, peers: Optional[dict] = None) -> List[dict]:
    """Ordered candidate list from a captured element description."""
    excluded = set(excluded_attributes)
    out: List[dict] = []
    role = normalize_role(role, attributes)
    if attributes.get("data-testid"):
        out.append({"strategy": "test_id", "value": attributes["data-testid"]})
    for key in list(preferred_attributes) + ["data-test-id", "data-automation-id"]:
        v = attributes.get(key)
        if v and key not in excluded and not is_dynamic_id(v):
            out.append({"strategy": "attribute", "value": f"{key}={v}"})
    if role and name:
        out.append({"strategy": "role", "value": f"{role}:{name}"})
    if label:
        out.append({"strategy": "label", "value": label})
    eid = attributes.get("id", "")
    if eid and "id" not in excluded and not is_dynamic_id(eid):
        out.append({"strategy": "attribute", "value": f"id={eid}"})
    if attributes.get("name") and not is_dynamic_id(attributes["name"]):
        out.append({"strategy": "attribute", "value": f"name={attributes['name']}"})
    if attributes.get("href") and "href" not in excluded:
        out.append({"strategy": "attribute", "value": f"href={attributes['href']}"})
    if attributes.get("placeholder"):
        out.append({"strategy": "placeholder", "value": attributes["placeholder"]})
    if row_context and row_context.get("attribute") and row_context.get("value") is not None:
        out.append({"strategy": "row_cell",
                    "value": f"{row_context['attribute']}={row_context['value']}::{int(row_context.get('cell_index', 0))}"})
    def _anchor_name(a: dict) -> str:
        return " ".join(str(a.get("name") or "").replace("::", " ").split())
    # A page landmark may be anchored without a name (the original rule); a row, list item or region must be named.
    landmark = next((a for a in (ancestors or []) if (a.get("role") or "") in _LANDMARK_ROLES
                     or ((a.get("role") or "") in _ANCHOR_ROLES and _anchor_name(a))), None)
    if landmark and role and name:
        scope = landmark["role"] + (f":{_anchor_name(landmark)}" if _anchor_name(landmark) else "")
        out.append({"strategy": "landmark", "value": f"{scope}::{role}:{name}"})
    # A container with a stable test id around the element (the recorder sends it with each ancestor).
    boxed = next((a for a in (ancestors or []) if a.get("test_attr") and a.get("test_value")
                  and re.fullmatch(r"[\w:. -]{1,80}", str(a["test_value"]))), None)
    if boxed and role and name:
        out.append({"strategy": "within", "value": f"[{boxed['test_attr']}=\"{boxed['test_value']}\"]::{role}:{name}"})
    # Where it sits among identical repeats: unique, but only while the page has exactly this many.
    if peers and role and name and isinstance(peers.get("index"), int) and isinstance(peers.get("total"), int) \
            and 0 <= peers["index"] < peers["total"] <= 30:
        out.append({"strategy": "nth", "value": f"{role}:{name}::{peers['index']}/{peers['total']}"})
    if name and len(name) <= 80:
        out.append({"strategy": "text", "value": name})
    part = stable_text(name or "")
    if part:        # the same element found by the part of its text that does not change (a price, a date, a count)
        out.append({"strategy": "text_contains", "value": part})
    seen, ranked = set(), []
    for c in sorted(out, key=score, reverse=True):
        k = (c["strategy"], c["value"])
        if k not in seen:
            seen.add(k)
            ranked.append(c)
    return ranked


def rank(candidates: List[dict]) -> List[dict]:
    """Stable rank by score, keeping the recorded order for ties."""
    indexed = list(enumerate(candidates or []))
    indexed.sort(key=lambda t: (-score(t[1]), t[0]))
    return [c for _, c in indexed]


def fragility(candidates: List[dict]) -> dict:
    """Locator Intelligence: how likely this object is to break, and why."""
    reasons = []
    if not candidates:
        return {"level": "BROKEN", "score": 0.0, "reasons": ["no locator recorded"]}
    best = max(score(c) for c in candidates)
    strategies = {c.get("strategy") for c in candidates}
    if len(candidates) == 1:
        reasons.append("only one way to find this element; no fallback")
    if strategies <= {"text", "css", "xpath"}:
        reasons.append("relies on visible text or page structure, which change between releases")
    if any(c.get("strategy") in ("css", "xpath") for c in candidates):
        reasons.append("contains a structural selector")
    if any(c.get("strategy") == "nth" for c in candidates):
        reasons.append("one way to find this element is its position among repeated elements, which changes "
                       "when the page adds or removes one")
    for c in candidates:
        v = str(c.get("value", ""))
        if c.get("strategy") == "attribute" and v.startswith("id=") and is_dynamic_id(v[3:]):
            reasons.append(f"id '{v[3:]}' looks generated per session")
    level = "STABLE" if best >= 0.85 and len(candidates) > 1 else "WATCH" if best >= 0.7 else "FRAGILE"
    if reasons and level == "STABLE":
        level = "WATCH"
    return {"level": level, "score": round(best, 3), "reasons": reasons}


def text_similarity(a: str, b: str) -> float:
    ta, tb = set(_WORD_RE.findall((a or "").casefold())), set(_WORD_RE.findall((b or "").casefold()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)
