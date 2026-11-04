"""Recorder events -> canonical ``qava.flow/1`` steps + object repository entries.

Event shape sent by extension/qava-recorder (see its content.js)::

    {"seq": 3, "type": "click"|"input"|"change"|"check"|"navigate"|"key"|"assert",
     "url": "...", "title": "...", "frame_path": "",
     "element": {"tag", "role", "name", "label", "type", "text", "attributes": {...},
                 "row_context": {...}|null, "sensitive": bool},
     "value": "..."|null, "value_redacted": bool,
     "key": "Enter", "assertion": {"kind": "visible"|"text"|"value", "expected": "...", "match": "equals"}}

Normalisation rules:
- consecutive ``input`` events on the same element collapse to one ``fill``;
- a redacted value (password-like field) becomes a ``secret`` reference that
  must be bound to a project secret before the test runs; the value itself was
  never sent by the extension;
- for Oracle Fusion, typing into a field immediately followed by choosing a
  listbox option folds into one ``oracle_fusion.select_lov`` step;
- clicks on controls labelled like a business commit are marked mutating;
- every element is saved (or matched) as a repository object.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

from core.automation_studio import adapters, store
from core.automation_studio.locators import build_candidates
from core.automation_studio.model import SCHEMA, infer_mutating, new_node_id
from core.automation_studio.redaction import is_sensitive, sanitize_attributes


def _same_el(a: dict, b: dict) -> bool:
    ea, eb = a.get("element") or {}, b.get("element") or {}
    return bool(ea) and ea.get("label") == eb.get("label") and ea.get("name") == eb.get("name") and \
        (ea.get("attributes") or {}).get("id") == (eb.get("attributes") or {}).get("id") and a.get("url") == b.get("url")


def _el_name(el: dict) -> str:
    return (el.get("label") or el.get("name") or (el.get("attributes") or {}).get("placeholder")
            or el.get("text") or el.get("tag") or "element").strip()[:80]


def _page(url: str, title: str) -> str:
    return (title or urlparse(url or "").path or "page").strip()[:120]


def _secret_name(el: dict) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", _el_name(el).casefold()).strip("_") or "secret"
    return base[:40] if re.match(r"[a-z_]", base) else "s_" + base[:38]


def normalize(events: List[dict], application: str, base_url: str = "") -> Tuple[dict, List[dict], List[str]]:
    """Return (definition_without_object_ids, element_specs, warnings).

    element_specs[i] describes the object for nodes that carry ``_el`` index i."""
    ad = adapters.get(application)
    events = sorted(events, key=lambda e: int(e.get("seq", 0)))
    nodes: List[dict] = []
    elements: List[dict] = []
    warnings: List[str] = []
    base_host = urlparse(base_url).hostname if base_url else None

    def el_index(ev: dict) -> int:
        el = ev.get("element") or {}
        attrs = sanitize_attributes(el.get("attributes") or {})
        cands = build_candidates(el.get("role") or el.get("tag") or "", el.get("name") or "", el.get("label") or "",
                                 attrs, el.get("row_context"), ad.preferred_attributes, ad.excluded_attributes)
        elements.append({"name": _el_name(el), "page": _page(ev.get("url", ""), ev.get("title", "")),
                         "candidates": cands, "frame_path": ev.get("frame_path") or "",
                         "object_type": (el.get("role") or el.get("tag") or "element"),
                         "sensitive": bool(el.get("sensitive")), "fingerprint": {
                             "tag": el.get("tag"), "role": el.get("role"), "text": (el.get("text") or "")[:120],
                             "label": el.get("label"), "ancestors": (el.get("ancestors") or [])[:3]}})
        return len(elements) - 1

    i = 0
    while i < len(events):
        ev = events[i]
        t = ev.get("type")
        el = ev.get("element") or {}
        if t == "navigate":
            url = ev.get("url") or ""
            if not nodes or nodes[-1].get("action") != "navigate":
                path = url
                if base_host and urlparse(url).hostname == base_host:
                    p = urlparse(url)
                    path = (p.path or "/") + (f"?{p.query}" if p.query else "")
                nodes.append({"id": new_node_id(), "type": "step", "action": "navigate",
                              "value": {"kind": "literal", "value": path}, "description": f"Open {_page(url, ev.get('title', ''))}"})
            i += 1
            continue
        if t == "input":
            j = i
            while j + 1 < len(events) and events[j + 1].get("type") == "input" and _same_el(events[j + 1], ev):
                j += 1
            last = events[j]
            sensitive = bool(last.get("value_redacted")) or is_sensitive(_el_name(el), last.get("value"), el.get("type", ""))
            nxt = events[j + 1] if j + 1 < len(events) else None
            if ad.key == "oracle_fusion" and nxt and nxt.get("type") == "click" and \
                    ((nxt.get("element") or {}).get("role") in ("option", "gridcell")) and el.get("label") and not sensitive:
                opt = (nxt.get("element") or {}).get("name") or (nxt.get("element") or {}).get("text") or last.get("value") or ""
                nodes.append({"id": new_node_id(), "type": "step", "action": "oracle_fusion.select_lov",
                              "params": {"field": {"kind": "literal", "value": el["label"]},
                                         "value": {"kind": "literal", "value": opt.strip()}},
                              "description": f"Select '{opt.strip()}' in {el['label']}"})
                i = j + 2
                continue
            if sensitive:
                value = {"kind": "secret", "name": _secret_name(el)}
                warnings.append(f"'{_el_name(el)}' was treated as a secret and not recorded. Create the project secret "
                                f"'{value['name']}' in Test Data › Secrets before running.")
            else:
                value = {"kind": "literal", "value": last.get("value") or ""}
            nodes.append({"id": new_node_id(), "type": "step", "action": "fill", "_el": el_index(last), "value": value})
            i = j + 1
            continue
        if t == "change" and (el.get("tag") == "select" or el.get("role") == "combobox"):
            nodes.append({"id": new_node_id(), "type": "step", "action": "select", "_el": el_index(ev),
                          "value": {"kind": "literal", "value": ev.get("value") or ""}})
        elif t == "check":
            nodes.append({"id": new_node_id(), "type": "step", "action": "check" if ev.get("value") in (True, "true", "on") else "uncheck",
                          "_el": el_index(ev)})
        elif t == "click":
            name = _el_name(el)
            nodes.append({"id": new_node_id(), "type": "step", "action": "click", "_el": el_index(ev),
                          "mutating": infer_mutating("click", name)})
        elif t == "key":
            nodes.append({"id": new_node_id(), "type": "step", "action": "press_key",
                          "value": {"kind": "literal", "value": ev.get("key") or "Enter"}})
        elif t == "assert":
            a = ev.get("assertion") or {}
            kind = a.get("kind", "visible")
            action = {"visible": "assert_visible", "text": "assert_text", "value": "assert_value"}.get(kind, "assert_visible")
            node = {"id": new_node_id(), "type": "step", "action": action, "_el": el_index(ev)}
            if action != "assert_visible":
                node["value"] = {"kind": "literal", "value": a.get("expected") or ""}
                node["match"] = a.get("match") if a.get("match") in ("equals", "contains", "regex") else "contains"
            nodes.append(node)
        i += 1

    # guidance: a data-changing step that is never followed by a check
    last_mut = None
    for n in nodes:
        if n.get("mutating"):
            last_mut = n
        elif n.get("action", "").startswith("assert"):
            last_mut = None
    if last_mut is not None:
        warnings.append("Nothing is verified after the last data-changing step. Add a verification (for example the "
                        "confirmation message or the new record's status), otherwise runs are reported as Not verified.")
    return {"schema": SCHEMA, "application": application, "parameters": [], "nodes": nodes}, elements, warnings


def materialise(project_id: int, user_id: int, definition: dict, elements: List[dict]) -> Tuple[dict, List[int]]:
    """Create or reuse repository objects and replace ``_el`` markers with object refs."""
    app = definition.get("application", "generic_web")
    created: List[int] = []
    ids: Dict[int, int] = {}
    for idx, spec in enumerate(elements):
        existing = store.find_object(project_id, app, spec["page"], spec["candidates"])
        if existing:
            ids[idx] = existing["id"]
            continue
        o = store.create_object(project_id, user_id, spec["name"], spec["candidates"], page=spec["page"],
                                object_type=spec["object_type"], application_type=app, frame_path=spec["frame_path"],
                                fingerprint=spec["fingerprint"], sensitive=spec["sensitive"])
        ids[idx] = o["id"]
        created.append(o["id"])
    for n in definition["nodes"]:
        if "_el" in n:
            spec = elements[n["_el"]]
            n["target"] = {"object_id": ids[n.pop("_el")], "description": spec["name"]}
            if spec["sensitive"]:
                n["target"]["sensitive"] = True
    return definition, created
