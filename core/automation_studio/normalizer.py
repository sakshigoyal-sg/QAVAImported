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

While a recording is open, each step's id is ``r<seq>`` (the sequence number of
the first event it came from), so the recorder side panel can address a step
across re-normalisations. Edits made in the panel (reorder, remove, change the
description, action, typed value or locators) are stored on the session and
applied by :func:`apply_edits` after every normalisation; there is one canonical
conversion and no second step format in the extension. When the recording is
saved the ids are replaced with ordinary node ids.
"""
from __future__ import annotations

import copy
import json
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from core.automation_studio import adapters, store
from core.automation_studio.locators import build_candidates
from core.automation_studio.model import (ACTIONS, LOCATOR_STRATEGIES, MAIN_WINDOW, SCHEMA, describe_step, infer_mutating,
                                          new_node_id)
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


def _rid(ev: dict) -> str:
    return f"r{int(ev.get('seq', 0))}"


def normalize(events: List[dict], application: str, base_url: str = "") -> Tuple[dict, List[dict], List[str]]:
    """Return (definition_without_object_ids, element_specs, warnings).

    element_specs[i] describes the object for nodes that carry ``_el`` index i."""
    ad = adapters.get(application)
    events = sorted(events, key=lambda e: int(e.get("seq", 0)))
    nodes: List[dict] = []
    elements: List[dict] = []
    warnings: List[str] = []
    base_host = urlparse(base_url).hostname if base_url else None
    cur_win = MAIN_WINDOW          # the window the previous step acted in
    fresh: set = set()             # windows just opened: their first page load is not a step

    def win_of(ev: dict) -> str:
        return str(ev.get("tab") or MAIN_WINDOW)[:40]

    def switch_to(ev: dict) -> None:
        nonlocal cur_win
        w = win_of(ev)
        if w != cur_win:
            nodes.append({"id": _rid(ev) + "w", "type": "step", "action": "switch_window", "_win": w,
                          "value": {"kind": "literal", "value": w}, "description": f"Switch to {_win_label(w)}"})
            cur_win = w

    def el_index(ev: dict) -> int:
        el = ev.get("element") or {}
        attrs = sanitize_attributes(el.get("attributes") or {})
        cands = build_candidates(el.get("role") or el.get("tag") or "", el.get("name") or "", el.get("label") or "",
                                 attrs, el.get("row_context"), ad.preferred_attributes, ad.excluded_attributes,
                                 ancestors=el.get("ancestors"), peers=el.get("peers"))
        if el.get("closed_shadow_host"):
            msg = (f"'{_el_name(el)}' is a component with a closed shadow root. The browser hides what is inside it, so QAVA "
                   "can act on the component as a whole but not on parts inside it.")
            if msg not in warnings:
                warnings.append(msg)
        elements.append({"name": _el_name(el), "page": _page(ev.get("url", ""), ev.get("title", "")),
                         "rec_page": {"path": urlparse(ev.get("url") or "").path[:200], "title": " ".join(str(ev.get("title") or "").split())[:120]},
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
        if t == "window_open":
            w = win_of(ev)
            nodes.append({"id": _rid(ev), "type": "step", "action": "wait_for_window", "_win": w,
                          "value": {"kind": "literal", "value": w}, "description": f"Wait for {_win_label(w)} to open"})
            cur_win = w
            fresh.add(w)
            i += 1
            continue
        if t == "window_close":
            w = win_of(ev)
            fresh.discard(w)
            if w != MAIN_WINDOW:
                nodes.append({"id": _rid(ev), "type": "step", "action": "close_window", "_win": w,
                              "value": {"kind": "literal", "value": w}, "description": f"Close {_win_label(w)}"})
                if cur_win == w:
                    cur_win = MAIN_WINDOW
            i += 1
            continue
        if t == "navigate" and win_of(ev) in fresh:
            fresh.discard(win_of(ev))      # the page the application opened the window with
            i += 1
            continue
        if t in ("navigate", "input", "change", "check", "click", "key", "assert", "dblclick", "upload", "contextmenu"):
            fresh.discard(win_of(ev))
            switch_to(ev)
        if t == "navigate":
            url = ev.get("url") or ""
            if not nodes or nodes[-1].get("action") != "navigate":
                path = url
                if base_host and urlparse(url).hostname == base_host:
                    p = urlparse(url)
                    path = (p.path or "/") + (f"?{p.query}" if p.query else "")
                nodes.append({"id": _rid(ev), "type": "step", "action": "navigate",
                              "value": {"kind": "literal", "value": path}, "description": f"Open {_page(url, ev.get('title', ''))}"})
            i += 1
            continue
        if t == "input":
            j = i
            while j + 1 < len(events) and events[j + 1].get("type") == "input" and _same_el(events[j + 1], ev) \
                    and win_of(events[j + 1]) == win_of(ev):
                j += 1
            last = events[j]
            sensitive = bool(last.get("value_redacted")) or is_sensitive(_el_name(el), last.get("value"), el.get("type", ""))
            nxt = events[j + 1] if j + 1 < len(events) else None
            if ad.key == "oracle_fusion" and nxt and nxt.get("type") == "click" and \
                    ((nxt.get("element") or {}).get("role") in ("option", "gridcell")) and el.get("label") and not sensitive:
                opt = (nxt.get("element") or {}).get("name") or (nxt.get("element") or {}).get("text") or last.get("value") or ""
                nodes.append({"id": _rid(ev), "type": "step", "action": "oracle_fusion.select_lov",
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
            nodes.append({"id": _rid(ev), "type": "step", "action": "fill", "_el": el_index(last), "value": value})
            i = j + 1
            continue
        if t == "change" and (el.get("tag") == "select" or el.get("role") == "combobox"):
            nodes.append({"id": _rid(ev), "type": "step", "action": "select", "_el": el_index(ev),
                          "value": {"kind": "literal", "value": ev.get("value") or ""}})
        elif t == "check":
            nodes.append({"id": _rid(ev), "type": "step", "action": "check" if ev.get("value") in (True, "true", "on") else "uncheck",
                          "_el": el_index(ev)})
        elif t == "dblclick":
            # the browser sends two clicks before a double-click: they are that same gesture, not extra steps
            while nodes and nodes[-1].get("action") == "click" and "_el" in nodes[-1] and \
                    elements[nodes[-1]["_el"]].get("name") == _el_name(el) and \
                    not any(n.get("action") == "double_click" for n in nodes[-1:]):
                nodes.pop()
            nodes.append({"id": _rid(ev), "type": "step", "action": "double_click", "_el": el_index(ev),
                          "mutating": infer_mutating("double_click", _el_name(el))})
        elif t == "contextmenu":
            nodes.append({"id": _rid(ev), "type": "step", "action": "right_click", "_el": el_index(ev)})
        elif t == "upload":
            fname = str(ev.get("value") or "").split(",")[0].strip()
            nodes.append({"id": _rid(ev), "type": "step", "action": "upload_file", "_el": el_index(ev),
                          "value": {"kind": "literal", "value": fname}})
            warnings.append(f"A file upload was recorded ('{fname or 'no file name'}'). Only the file name is kept: add the "
                            "file to this project's upload files before running, or the step cannot find it.")
        elif t == "click":
            name = _el_name(el)
            nodes.append({"id": _rid(ev), "type": "step", "action": "click", "_el": el_index(ev),
                          "mutating": infer_mutating("click", name)})
        elif t == "key":
            nodes.append({"id": _rid(ev), "type": "step", "action": "press_key",
                          "value": {"kind": "literal", "value": ev.get("key") or "Enter"}})
        elif t == "assert":
            a = ev.get("assertion") or {}
            kind = a.get("kind", "visible")
            action = {"visible": "assert_visible", "text": "assert_text", "value": "assert_value"}.get(kind, "assert_visible")
            node = {"id": _rid(ev), "type": "step", "action": action, "_el": el_index(ev)}
            if action != "assert_visible":
                node["value"] = {"kind": "literal", "value": a.get("expected") or ""}
                node["match"] = a.get("match") if a.get("match") in ("equals", "contains", "regex") else "contains"
            nodes.append(node)
        i += 1

    # where each element step was recorded, so a failed run can say "this is not the page it was recorded on"
    for n in nodes:
        if "_el" in n and elements[n["_el"]].get("rec_page", {}).get("path") is not None:
            n["page"] = dict(elements[n["_el"]]["rec_page"])

    # label every step with the window it acts in (shown as a chip while recording)
    w = MAIN_WINDOW
    for n in nodes:
        if n.get("action") in ("wait_for_window", "switch_window"):
            w = n["value"]["value"]
        elif n.get("action") == "close_window":
            n["_win"] = n["value"]["value"]
            w = MAIN_WINDOW if w == n["_win"] else w
            continue
        n["_win"] = w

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


def _win_label(w: str) -> str:
    return "the main window" if w == MAIN_WINDOW else f"window '{w}'"


# Steps a tester may insert while recording: they need no page element, so they
# can be authored in the side panel or the portal (an API call, a wait, a check
# on a value). Element steps are recorded, never typed in.
INSERTABLE_ACTIONS = ("api_request", "assert_response", "extract_response", "set_variable", "assert_variable",
                      "wait_seconds", "switch_window", "close_window", "wait_for_window")
_STEP_ID_RE = re.compile(r"^(r\d+w?|i\d+)$")
MAX_INSERTED = 200


def _clean_inserted(item: Any, problems: List[str]) -> Optional[dict]:
    from core.automation_studio.model import validate_definition
    if not isinstance(item, dict) or not re.match(r"^i\d+$", str(item.get("id") or "")) \
            or not isinstance(item.get("node"), dict):
        problems.append("an inserted step is not usable")
        return None
    after = str(item.get("after") or "")
    if after and not _STEP_ID_RE.match(after):
        problems.append(f"{item['id']}: 'after' must be a step id")
        return None
    node = copy.deepcopy(item["node"])
    node["id"] = item["id"]
    kids = node.get("children") or [] if node.get("type") == "loop" else []
    ok_shape = (node.get("type") == "step" and node.get("action") in INSERTABLE_ACTIONS) or (
        node.get("type") == "loop" and node.get("mode") == "until" and kids and
        all(k.get("type") == "step" and k.get("action") in INSERTABLE_ACTIONS for k in kids))
    if not ok_shape:
        problems.append(f"{item['id']}: only API, wait, variable and window steps can be added while recording")
        return None
    for k, kid in enumerate(kids):
        kid["id"] = f"{item['id']}c{k}"
    if len(json.dumps(node)) > 60000:
        problems.append(f"{item['id']}: the step is too large")
        return None
    errs = validate_definition({"schema": SCHEMA, "application": "generic_web", "parameters": [], "nodes": [node]})
    if errs:
        problems.append(f"{item['id']}: " + "; ".join(e.split(": ", 1)[-1] for e in errs[:3]))
        return None
    return {"id": item["id"], "after": after, "node": node}


# ── side-panel edits ─────────────────────────────────────────────────────────

_MAX_EDIT_TEXT = 2000


def validate_edits(edits: Any) -> Tuple[dict, List[str]]:
    """Shape-check an edits document from the recorder side panel.

    ``{"order": [ids], "removed": [ids], "overrides": {id: {description, action,
    value, match, mutating, candidates}}}``. Returns (clean, problems)."""
    problems: List[str] = []
    if not isinstance(edits, dict):
        return {}, ["edits must be an object"]
    clean: Dict[str, Any] = {"order": [], "removed": [], "overrides": {}, "inserted": []}
    ins = edits.get("inserted") or []
    if not isinstance(ins, list) or len(ins) > MAX_INSERTED:
        problems.append("inserted must be a list of added steps")
    else:
        seen_ids = set()
        for item in ins:
            c = _clean_inserted(item, problems)
            if c and c["id"] not in seen_ids:
                seen_ids.add(c["id"])
                clean["inserted"].append(c)
    for k in ("order", "removed"):
        v = edits.get(k) or []
        if not isinstance(v, list) or not all(isinstance(x, str) and _STEP_ID_RE.match(x) for x in v):
            problems.append(f"{k} must be a list of step ids")
        else:
            clean[k] = list(dict.fromkeys(v))[:2000]
    ov = edits.get("overrides") or {}
    if not isinstance(ov, dict):
        problems.append("overrides must be an object")
        ov = {}
    for sid, o in list(ov.items())[:2000]:
        if not re.match(r"^r\d+w?$", str(sid)) or not isinstance(o, dict):
            problems.append(f"override for {sid!r} is not usable")
            continue
        c: Dict[str, Any] = {}
        if "description" in o:
            c["description"] = str(o["description"] or "")[:200]
        if "action" in o:
            if o["action"] not in ACTIONS:
                problems.append(f"{sid}: unknown action {o['action']!r}")
            else:
                c["action"] = o["action"]
        if "value" in o:
            if not isinstance(o["value"], str) or len(o["value"]) > _MAX_EDIT_TEXT:
                problems.append(f"{sid}: value must be text")
            else:
                c["value"] = o["value"]
        if "match" in o:
            if o["match"] not in ("equals", "contains", "regex"):
                problems.append(f"{sid}: match must be equals, contains or regex")
            else:
                c["match"] = o["match"]
        if "mutating" in o:
            c["mutating"] = bool(o["mutating"])
        if "candidates" in o:
            cands = o["candidates"]
            if not isinstance(cands, list) or not cands or len(cands) > 12 or not all(
                    isinstance(x, dict) and x.get("strategy") in LOCATOR_STRATEGIES and str(x.get("value") or "").strip()
                    for x in cands):
                problems.append(f"{sid}: locators must be 1-12 entries with a known strategy and a value")
            else:
                c["candidates"] = [{"strategy": x["strategy"], "value": str(x["value"]).strip()[:500]} for x in cands]
        clean["overrides"][str(sid)] = c
    return clean, problems


def apply_edits(definition: dict, elements: List[dict], edits: Optional[dict]) -> Tuple[dict, List[dict], List[str]]:
    """Apply side-panel edits to a freshly normalised recording.

    Safety rules (the same ones the Studio enforces):
    - a secret value is never replaced by typed text, and a field the recorder
      marked sensitive never receives a typed value;
    - an action can only change to another action with the same shape (needs an
      element or not), so a click on a field can become a check on it, but a
      navigation cannot silently become a click on nothing;
    - an edit for a step that no longer exists is reported, not guessed onto
      another step."""
    if not edits:
        return definition, elements, []
    d = copy.deepcopy(definition)
    els = copy.deepcopy(elements)
    notes: List[str] = []
    by_id = {n["id"]: n for n in d["nodes"]}
    for sid, o in (edits.get("overrides") or {}).items():
        n = by_id.get(sid)
        if n is None:
            notes.append(f"An edit for step {sid} was ignored because that step is no longer in the recording.")
            continue
        el = els[n["_el"]] if "_el" in n else None
        if "action" in o and o["action"] != n.get("action"):
            old, new = ACTIONS.get(n.get("action", "")), ACTIONS[o["action"]]
            if old is None or old[0] != new[0]:
                notes.append(f"Step {sid}: '{o['action']}' does not fit this step and was not applied.")
            else:
                n["action"] = o["action"]
                if new[1] and "value" not in n:
                    n["value"] = {"kind": "literal", "value": ""}
                if not new[1]:
                    n.pop("value", None)
                    n.pop("match", None)
                if new[2] and new[1]:
                    n.setdefault("match", "contains")
        if "description" in o:
            if o["description"]:
                n["description"] = o["description"]
            else:
                n.pop("description", None)
        if "value" in o:
            cur = n.get("value") or {}
            if cur.get("kind") == "secret" or (el and el.get("sensitive")):
                notes.append(f"Step {sid}: a secret field cannot be given a typed value; it stays a secret reference.")
            elif ACTIONS.get(n.get("action", ""), (False, False))[1]:
                n["value"] = {"kind": "literal", "value": o["value"]}
        if "match" in o and n.get("action", "").startswith("assert_") and "value" in n:
            n["match"] = o["match"]
        if o.get("mutating"):
            n["mutating"] = True
        elif "mutating" in o and not o["mutating"]:
            n.pop("mutating", None)
        if "candidates" in o:
            if el is None:
                notes.append(f"Step {sid} does not act on an element; its locators were not changed.")
            else:
                el["candidates"] = o["candidates"]
    # steps the tester added (an API call, a wait, a check on a value): each goes
    # right after its anchor step; if the anchor is gone it goes to the end
    for item in edits.get("inserted") or []:
        node = copy.deepcopy(item["node"])
        pos = next((k for k, n in enumerate(d["nodes"]) if n["id"] == item.get("after")), None)
        if pos is None and item.get("after"):
            pos = len(d["nodes"]) - 1
        elif pos is None:
            pos = -1                      # no anchor: first step
        while pos + 1 < len(d["nodes"]) and str(d["nodes"][pos + 1]["id"]).startswith("i") and \
                d["nodes"][pos + 1].get("_after") == item.get("after"):
            pos += 1                      # keep several inserts at one anchor in the order they were added
        node["_after"] = item.get("after")
        node["_inserted"] = True
        d["nodes"].insert(pos + 1, node)
    removed = set(edits.get("removed") or [])
    nodes = [n for n in d["nodes"] if n["id"] not in removed]
    order = [i for i in (edits.get("order") or []) if i not in removed]
    if order:
        rank = {sid: k for k, sid in enumerate(order)}
        # listed steps keep the panel's order; a step recorded after the order was
        # saved goes right after the listed step that was recorded before it.
        # (Keys are computed first: a list is empty while it is being sorted.)
        keys, anchor = {}, -1
        for k, n in enumerate(nodes):
            if n["id"] in rank:
                keys[n["id"]] = (rank[n["id"]], 0)
                anchor = max(anchor, rank[n["id"]])
            else:
                keys[n["id"]] = (anchor, 1 + k)
        nodes.sort(key=lambda n: keys[n["id"]])
    d["nodes"] = nodes
    return d, els, notes


def preview(definition: dict, elements: List[dict]) -> List[dict]:
    """Steps as the recorder side panel and the Studio show them while recording."""
    meta = adapters.all_action_meta()
    out = []
    for n in definition["nodes"]:
        el = elements[n["_el"]] if "_el" in n else None
        shown = dict(n, target={"description": el["name"]}) if el else n
        a = ACTIONS.get(n.get("action", ""))
        v = n.get("value")
        if n.get("type") == "loop":
            out.append({"id": n["id"], "action": "wait_until", "label": n.get("description") or "Wait until a condition is met",
                        "description": n.get("description", ""), "value": None, "secret": False, "match": None,
                        "mutating": False, "is_assertion": False, "takes_value": False, "needs_target": False,
                        "element": None, "params": None, "inserted": True, "window": "", "node": _public_node(n)})
            continue
        out.append({"id": n["id"], "action": n.get("action"), "label": describe_step(shown, meta),
                    "inserted": bool(n.get("_inserted")), "window": n.get("_win", ""),
                    "node": _public_node(n) if n.get("_inserted") else None,
                    "description": n.get("description", ""),
                    "value": (v.get("value") if v and v.get("kind") == "literal" else
                              {"kind": v.get("kind"), "name": v.get("name")} if v else None),
                    "secret": bool(v and v.get("kind") == "secret") or bool(el and el.get("sensitive")),
                    "match": n.get("match"), "mutating": bool(n.get("mutating")),
                    "is_assertion": bool(a and a[2]), "takes_value": bool(a and a[1]), "needs_target": bool(a and a[0]),
                    "element": ({"name": el["name"], "page": el["page"], "candidates": el["candidates"]} if el else None),
                    "params": n.get("params")})
    return out


def _public_node(n: dict) -> dict:
    return {k: v for k, v in n.items() if not k.startswith("_")}


def finalize_ids(definition: dict) -> dict:
    """Replace the recording-time ids with ordinary node ids and drop recording-only markers."""
    for n in definition["nodes"]:
        n["id"] = new_node_id()
        for k in ("_win", "_after", "_inserted"):
            n.pop(k, None)
        for kid in n.get("children") or []:
            kid["id"] = new_node_id()
    return definition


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
