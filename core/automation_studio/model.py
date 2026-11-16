"""Canonical, platform-neutral test model: schema ``qava.flow/1``.

One format for every application. A test (or reusable component) version is a
JSON document::

    {
      "schema": "qava.flow/1",
      "application": "oracle_fusion",          # adapter key, see adapters.py
      "parameters": [ {name, default, sensitive} ],   # component inputs / test vars
      "nodes": [ <node>, ... ]
    }

Node types (``type``):

- ``step``      one action. ``action`` is from ACTIONS (core vocabulary) or an
                adapter action ``"<adapter>.<name>"`` (e.g. ``oracle_fusion.select_lov``),
                which the adapter expands into core actions. The core engine never
                hard-codes an application.
- ``group``     a named stage containing ``children`` (canvas container).
- ``if``        ``condition`` + ``then`` / ``else`` branches.
- ``loop``      ``mode`` = times | rows (dataset) | while_visible, bounded by
                ``max_iterations``; ``children``.
- ``component`` call to a reusable component: ``component_id``, optional pinned
                ``version``, ``inputs`` mapping parameter -> value spec.
- ``try``       ``children`` with ``recovery`` nodes run on failure. Recovery
                never upgrades the verdict: a failure stays a failure.
- ``comment``   documentation only.

Value specs (``value`` on a step, ``inputs`` on a component)::

    {"kind": "literal",   "value": "100"}
    {"kind": "variable",  "name": "supplier"}        # test var / dataset column / component input
    {"kind": "secret",    "name": "fusion_password"} # resolved only at execution, never stored
    {"kind": "generated", "pattern": "INV-{timestamp}"}

Targets (``target`` on a step)::

    {"object_id": 12}                       # object repository reference, or inline:
    {"candidates": [{"strategy": "role", "value": "button:Save"}, ...],
     "frame_path": "", "description": "Save button"}

Raw passwords are rejected by ``validate_definition`` -- a literal value on a
field whose target looks like a password is a validation error, not a warning.
"""
from __future__ import annotations

import copy
import re
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

SCHEMA = "qava.flow/1"

# action -> (needs_target, takes_value, is_assertion, default_mutating, label)
ACTIONS: Dict[str, Tuple[bool, bool, bool, bool, str]] = {
    "sign_in":         (False, False, False, False, "Sign in to environment"),
    "navigate":        (False, True,  False, False, "Open URL"),
    "click":           (True,  False, False, False, "Click"),
    "double_click":    (True,  False, False, False, "Double-click"),
    "fill":            (True,  True,  False, False, "Enter text"),
    "clear":           (True,  False, False, False, "Clear field"),
    "select":          (True,  True,  False, False, "Select option"),
    "check":           (True,  False, False, False, "Tick checkbox"),
    "uncheck":         (True,  False, False, False, "Untick checkbox"),
    "press_key":       (False, True,  False, False, "Press key"),
    "hover":           (True,  False, False, False, "Hover"),
    "upload_file":     (True,  True,  False, False, "Upload file"),
    "wait_visible":    (True,  False, False, False, "Wait until visible"),
    "wait_hidden":     (True,  False, False, False, "Wait until gone"),
    "wait_idle":       (False, False, False, False, "Wait for page to settle"),
    "wait_seconds":    (False, True,  False, False, "Pause"),
    "screenshot":      (False, False, False, False, "Capture screenshot"),
    "set_variable":    (False, True,  False, False, "Set variable"),
    "extract_text":    (True,  False, False, False, "Save text to variable"),
    "assert_visible":  (True,  False, True,  False, "Verify visible"),
    "assert_hidden":   (True,  False, True,  False, "Verify not shown"),
    "assert_text":     (True,  True,  True,  False, "Verify text"),
    "assert_value":    (True,  True,  True,  False, "Verify field value"),
    "assert_enabled":  (True,  False, True,  False, "Verify enabled"),
    "assert_url":      (False, True,  True,  False, "Verify page URL"),
    "assert_count":    (True,  True,  True,  False, "Verify number of matches"),
    "assert_variable": (False, True,  True,  False, "Verify variable"),
    # ── windows and tabs (unified model, 2026-11) ──
    "wait_for_window": (False, True,  False, False, "Wait for new window"),
    "switch_window":   (False, True,  False, False, "Switch to window"),
    "close_window":    (False, False, False, False, "Close window"),
    # ── API steps: run by the engine itself, never by the browser driver ──
    "api_request":      (False, False, False, False, "Call API"),
    "assert_response":  (False, False, True,  False, "Verify API response"),
    "extract_response": (False, False, False, False, "Save API value to variable"),
    # ── richer interactions and browser dialogs (enterprise lab, 2026-11) ──
    "right_click":      (True,  False, False, False, "Right-click"),
    "scroll_into_view": (True,  False, False, False, "Scroll to element"),
    "scroll":           (False, True,  False, False, "Scroll"),
    "drag_drop":        (True,  False, False, False, "Drag and drop"),
    "download":         (True,  False, False, False, "Download file"),
    "handle_dialog":    (False, True,  False, False, "Answer browser dialog"),
}

# Actions the engine executes itself (no browser needed).
ENGINE_ACTIONS = ("assert_variable", "api_request", "assert_response", "extract_response")
WINDOW_ACTIONS = ("wait_for_window", "switch_window", "close_window")
API_ACTIONS = ("api_request", "assert_response", "extract_response")
# Added with engine capability 3: an older runner refuses a test that uses one of them.
INTERACTION_ACTIONS = ("right_click", "scroll_into_view", "scroll", "drag_drop", "download", "handle_dialog")
SCROLL_VALUE_RE = re.compile(r"^(down|up|top|bottom)(:\d{1,5})?$")
DIALOG_VALUE_RE = re.compile(r"^(accept|dismiss)(:.*)?$", re.S)
MAIN_WINDOW = "main"

API_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
API_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
API_BODY_TYPES = ("none", "json", "xml", "soap", "form", "text")
RESPONSE_SOURCES = ("status", "header", "json", "xml", "body", "duration_ms")
RESPONSE_MATCH_MODES = ("equals", "not_equals", "contains", "regex", "less_than", "greater_than", "exists")
DEFAULT_RESPONSE = "last"

# Runner capability a definition needs: 1 = the original browser-only model,
# 2 = windows, API steps and "wait until" loops, 3 = right-click, scroll, drag and drop,
# download and browser-dialog steps. A runner that reports less is
# refused before the run starts (never mid-run).
ENGINE_CAPABILITY = 3

ASSERT_MATCH_MODES = ("equals", "contains", "regex")
NODE_TYPES = ("step", "group", "if", "loop", "component", "try", "comment")
LOOP_MODES = ("times", "rows", "while_visible", "until")
CONDITION_KINDS = ("variable_equals", "variable_not_empty", "element_visible", "element_absent",
                   "variable_matches", "variable_in", "response_status_is")
VALUE_KINDS = ("literal", "variable", "secret", "generated")
LOCATOR_STRATEGIES = ("test_id", "role", "label", "attribute", "text", "row_cell", "landmark", "within", "nth", "text_contains", "css", "xpath",
                      "placeholder")
MAX_LOOP_ITERATIONS = 200
MAX_NESTING = 12

_MUTATING_LABEL_RE = re.compile(
    r"\b(submit|save|post|approve|reject|delete|remove|cancel (?:order|invoice|requisition)|"
    r"complete|validate|create|confirm|pay|close|apply|send|publish|withdraw|terminate|hire)\b", re.I)
_PASSWORD_HINT_RE = re.compile(r"(password|passwd|pwd|secret|otp|passcode|pin\b)", re.I)
_VAR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,63}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_ .\-]{0,63}$")
SECRET_REF_RE = re.compile(r"\$\{secret:([A-Za-z_][A-Za-z0-9_.]{0,63})\}")
POLL_MAX_SECONDS_DEFAULT = 1800


def poll_max_seconds() -> int:
    import os
    try:
        return max(10, min(int(os.environ.get("STUDIO_POLL_MAX_SECONDS", POLL_MAX_SECONDS_DEFAULT)), 6 * 3600))
    except ValueError:
        return POLL_MAX_SECONDS_DEFAULT


def api_mutating(method: str) -> bool:
    """Any method that can change data is treated as data-changing: never retried."""
    return str(method or "GET").upper() not in API_SAFE_METHODS


def step_mutating(node: dict, meta: Optional[dict] = None) -> bool:
    """The effective data-changing flag of a step. An explicit ``mutating`` wins;
    an API call defaults from its HTTP method."""
    if "mutating" in node and node["mutating"] is not None:
        return bool(node["mutating"])
    if node.get("action") == "api_request":
        return api_mutating((node.get("params") or {}).get("method", "GET"))
    return bool((meta or {}).get("mutating"))


class DefinitionError(ValueError):
    """Raised for a structurally invalid flow definition."""


def new_node_id() -> str:
    return "n_" + uuid.uuid4().hex[:10]


def action_meta(action: str, adapter_actions: Optional[Dict[str, dict]] = None) -> Optional[dict]:
    if action in ACTIONS:
        t, v, a, m, label = ACTIONS[action]
        return {"needs_target": t, "takes_value": v, "is_assertion": a, "mutating": m, "label": label}
    if adapter_actions and action in adapter_actions:
        return adapter_actions[action]
    return None


def infer_mutating(action: str, target_text: str = "") -> bool:
    """A click on a control labelled like a business commit (Submit, Save,
    Approve, Post...) is treated as data-changing: never auto-retried."""
    if action not in ("click", "double_click", "press_key"):
        return False
    return bool(_MUTATING_LABEL_RE.search(target_text or ""))


def target_text(target: Optional[dict]) -> str:
    if not target:
        return ""
    parts = [target.get("description") or ""]
    for c in target.get("candidates") or []:
        parts.append(str(c.get("value") or ""))
    return " ".join(parts)


def looks_like_password_target(target: Optional[dict]) -> bool:
    if not target:
        return False
    if target.get("sensitive"):
        return True
    return bool(_PASSWORD_HINT_RE.search(target_text(target)))


def iter_nodes(nodes: Iterable[dict], depth: int = 0, path: str = ""):
    """Yield (node, depth, path) depth-first over every nested node list."""
    for i, node in enumerate(nodes or []):
        p = f"{path}{i + 1}"
        yield node, depth, p
        for key in ("children", "then", "else", "recovery"):
            if node.get(key):
                yield from iter_nodes(node[key], depth + 1, p + ".")


def _validate_value(spec: Any, where: str, errors: List[str], *, password_target: bool = False) -> None:
    if spec is None:
        return
    if not isinstance(spec, dict) or spec.get("kind") not in VALUE_KINDS:
        errors.append(f"{where}: value must be one of {VALUE_KINDS}")
        return
    kind = spec["kind"]
    if kind in ("variable", "secret") and not _VAR_NAME_RE.match(str(spec.get("name") or "")):
        errors.append(f"{where}: {kind} name is invalid")
    if kind == "literal":
        if not isinstance(spec.get("value", ""), (str, int, float, bool)):
            errors.append(f"{where}: literal value must be text")
        if password_target and str(spec.get("value") or ""):
            errors.append(f"{where}: a password or secret field must use a secret reference, never a typed value")
    if kind == "generated" and not str(spec.get("pattern") or ""):
        errors.append(f"{where}: generated value needs a pattern")


def _validate_target(target: Any, where: str, errors: List[str]) -> None:
    if not isinstance(target, dict):
        errors.append(f"{where}: target is required")
        return
    if target.get("object_id") is not None:
        return
    cands = target.get("candidates") or []
    if not cands:
        errors.append(f"{where}: target needs an object or at least one locator")
        return
    for c in cands:
        if c.get("strategy") not in LOCATOR_STRATEGIES or not str(c.get("value") or "").strip():
            errors.append(f"{where}: locator {c!r} is not usable")


def validate_definition(defn: Any, adapter_actions: Optional[Dict[str, dict]] = None) -> List[str]:
    """Return a list of human-readable problems; empty list = valid."""
    errors: List[str] = []
    if not isinstance(defn, dict):
        return ["definition must be an object"]
    if defn.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA}")
    nodes = defn.get("nodes")
    if not isinstance(nodes, list):
        return errors + ["nodes must be a list"]
    seen = set()
    for p in defn.get("parameters") or []:
        if not _VAR_NAME_RE.match(str(p.get("name") or "")):
            errors.append(f"parameter {p.get('name')!r} has an invalid name")
        if p.get("sensitive") and p.get("default"):
            errors.append(f"parameter {p.get('name')}: a sensitive parameter cannot carry a default value")
    for node, depth, path in iter_nodes(nodes):
        where = f"node {path}"
        if depth > MAX_NESTING:
            errors.append(f"{where}: nesting deeper than {MAX_NESTING}")
            continue
        nid = node.get("id")
        if not nid or nid in seen:
            errors.append(f"{where}: every node needs a unique id")
        seen.add(nid)
        t = node.get("type")
        if t not in NODE_TYPES:
            errors.append(f"{where}: unknown node type {t!r}")
            continue
        if t == "step":
            meta = action_meta(node.get("action", ""), adapter_actions)
            if not meta:
                errors.append(f"{where}: unknown action {node.get('action')!r}")
                continue
            if meta["needs_target"]:
                _validate_target(node.get("target"), where, errors)
            if meta["takes_value"] and node.get("value") is None and node.get("action") not in ("set_variable",):
                errors.append(f"{where}: {meta['label']} needs a value")
            _validate_value(node.get("value"), where, errors,
                            password_target=node.get("action") == "fill" and looks_like_password_target(node.get("target")))
            if meta["is_assertion"] and node.get("action") != "assert_response" and node.get("match", "equals") not in ASSERT_MATCH_MODES:
                errors.append(f"{where}: match must be one of {ASSERT_MATCH_MODES}")
            if node.get("action") in ("set_variable", "extract_text", "extract_response") and not _VAR_NAME_RE.match(str(node.get("variable") or "")):
                errors.append(f"{where}: needs a variable name to store into")
            if node.get("action") in API_ACTIONS:
                _validate_api(node, where, errors)
            if node.get("action") in INTERACTION_ACTIONS:
                _validate_interaction(node, where, errors)
        elif t == "if":
            cond = node.get("condition") or {}
            if cond.get("kind") not in CONDITION_KINDS:
                errors.append(f"{where}: condition must be one of {CONDITION_KINDS}")
            else:
                _validate_condition(cond, where, errors)
        elif t == "loop":
            if node.get("mode") not in LOOP_MODES:
                errors.append(f"{where}: loop mode must be one of {LOOP_MODES}")
            mx = int(node.get("max_iterations") or MAX_LOOP_ITERATIONS)
            if mx < 1 or mx > MAX_LOOP_ITERATIONS:
                errors.append(f"{where}: max_iterations must be 1..{MAX_LOOP_ITERATIONS}")
            if node.get("mode") == "times" and not 1 <= int(node.get("count") or 0) <= MAX_LOOP_ITERATIONS:
                errors.append(f"{where}: repeat count must be 1..{MAX_LOOP_ITERATIONS}")
            if node.get("mode") == "while_visible":
                _validate_target((node.get("condition") or {}).get("target"), where, errors)
            if node.get("mode") == "until":
                cond = node.get("condition") or {}
                if cond.get("kind") not in CONDITION_KINDS:
                    errors.append(f"{where}: 'wait until' needs a condition, one of {CONDITION_KINDS}")
                else:
                    _validate_condition(cond, where, errors)
                try:
                    iv, to = float(node.get("interval_seconds") or 10), float(node.get("timeout_seconds") or 300)
                except (TypeError, ValueError):
                    iv, to = -1, -1
                if not 1 <= iv <= 600:
                    errors.append(f"{where}: check interval must be 1..600 seconds")
                if not 1 <= to <= poll_max_seconds():
                    errors.append(f"{where}: 'wait until' timeout must be 1..{poll_max_seconds()} seconds")
                if not node.get("children"):
                    errors.append(f"{where}: 'wait until' needs at least one step to repeat")
        elif t == "component":
            if not node.get("component_id"):
                errors.append(f"{where}: choose a component")
            for k, v in (node.get("inputs") or {}).items():
                _validate_value(v, f"{where} input {k}", errors)
    return errors


def _validate_condition(cond: dict, where: str, errors: List[str]) -> None:
    kind = cond.get("kind", "")
    if kind.startswith("element"):
        _validate_target(cond.get("target"), where, errors)
    elif kind.startswith("variable"):
        if not _VAR_NAME_RE.match(str(cond.get("variable") or "")):
            errors.append(f"{where}: condition needs a variable name")
        if kind == "variable_matches":
            try:
                re.compile(str(cond.get("pattern") or ""))
            except re.error:
                errors.append(f"{where}: condition pattern is not a valid regular expression")
        if kind == "variable_in" and not cond.get("values"):
            errors.append(f"{where}: condition needs at least one accepted value")
    elif kind == "response_status_is":
        if not str(cond.get("status") or "").strip():
            errors.append(f"{where}: condition needs a status (for example 200 or 2xx)")


def _literal(v: Any) -> Optional[str]:
    """The text of a literal value node, or None when it is not a literal (a variable is checked at run time)."""
    if isinstance(v, dict):
        return str(v.get("value") if v.get("value") is not None else "") if v.get("kind", "literal") == "literal" else None
    return None if v is None else str(v)


def _validate_interaction(node: dict, where: str, errors: List[str]) -> None:
    a, p = node["action"], node.get("params") or {}
    if not isinstance(p, dict):
        errors.append(f"{where}: settings must be a set of name/value pairs")
        return
    if a == "scroll":
        lit = _literal(node.get("value"))
        if lit is not None and not SCROLL_VALUE_RE.match(lit.strip()):
            errors.append(f"{where}: scroll takes down, up, top or bottom, optionally with pixels (for example down:600)")
    elif a == "handle_dialog":
        lit = _literal(node.get("value"))
        if lit is not None and not DIALOG_VALUE_RE.match(lit):
            errors.append(f"{where}: answer a browser dialog with accept or dismiss (accept:text types an answer into a prompt)")
        if p.get("message_contains") is not None and not isinstance(p["message_contains"], str):
            errors.append(f"{where}: the expected dialog text must be text")
    elif a == "drag_drop":
        _validate_target(p.get("to"), f"{where} (drop target)", errors)
    elif a == "download":
        if p.get("filename_contains") is not None and not isinstance(p["filename_contains"], str):
            errors.append(f"{where}: the expected file name must be text")
        try:
            mb = float(p.get("max_mb") or 50)
        except (TypeError, ValueError):
            mb = -1
        if not 0 < mb <= 200:
            errors.append(f"{where}: the largest accepted download must be between 1 and 200 MB")
        if node.get("variable") and not _VAR_NAME_RE.match(str(node["variable"])):
            errors.append(f"{where}: variable name is invalid")


def _validate_api(node: dict, where: str, errors: List[str]) -> None:
    p = node.get("params")
    if not isinstance(p, dict):
        errors.append(f"{where}: {ACTIONS[node['action']][4]} needs its settings")
        return
    if node["action"] == "api_request":
        if not _NAME_RE.match(str(p.get("connection") or "")):
            errors.append(f"{where}: choose the API connection to call")
        if str(p.get("method") or "GET").upper() not in API_METHODS:
            errors.append(f"{where}: method must be one of {API_METHODS}")
        path = str(p.get("path") or "")
        if "://" in path.split("?", 1)[0]:
            errors.append(f"{where}: enter a path under the connection's address, not a full URL")
        if p.get("body_type", "none") not in API_BODY_TYPES:
            errors.append(f"{where}: body type must be one of {API_BODY_TYPES}")
        for key in ("headers", "query"):
            v = p.get(key) or {}
            if not isinstance(v, dict) or any(not isinstance(x, (str, int, float, bool)) for x in v.values()):
                errors.append(f"{where}: {key} must be simple name/value pairs")
        if p.get("save_as") and not _VAR_NAME_RE.match(str(p["save_as"])):
            errors.append(f"{where}: response name is invalid")
        if not isinstance(p.get("body", ""), (str, dict, list)) and p.get("body") is not None:
            errors.append(f"{where}: body must be text or JSON")
        return
    if p.get("source") not in RESPONSE_SOURCES:
        errors.append(f"{where}: choose what to read from the response, one of {RESPONSE_SOURCES}")
    elif p["source"] in ("header", "json", "xml") and not str(p.get("path") or "").strip():
        errors.append(f"{where}: enter the {'header name' if p['source'] == 'header' else 'path'} to read")
    if p.get("response") and not _VAR_NAME_RE.match(str(p["response"])):
        errors.append(f"{where}: response name is invalid")
    if node["action"] == "assert_response":
        mode = node.get("match", "equals")
        if mode not in RESPONSE_MATCH_MODES:
            errors.append(f"{where}: match must be one of {RESPONSE_MATCH_MODES}")
        elif mode != "exists" and node.get("value") is None:
            errors.append(f"{where}: Verify API response needs an expected value")


def required_capability(defn: dict) -> int:
    """1 for a browser-only definition, 2 when it uses windows, API steps or 'wait until',
    3 when it uses right-click, scroll, drag and drop, download or browser-dialog steps."""
    need = 1
    for node, _, _ in iter_nodes((defn or {}).get("nodes") or []):
        if node.get("type") == "step" and node.get("action") in INTERACTION_ACTIONS:
            return 3
        if node.get("type") == "step" and node.get("action") in WINDOW_ACTIONS + API_ACTIONS:
            need = 2
        if node.get("type") == "loop" and node.get("mode") == "until":
            need = 2
        if (node.get("condition") or {}).get("kind") in ("variable_matches", "variable_in", "response_status_is"):
            need = 2
    return need


def referenced_connections(defn: dict) -> List[str]:
    return sorted({str((n.get("params") or {}).get("connection") or "") for n, _, _ in iter_nodes(defn.get("nodes") or [])
                   if n.get("type") == "step" and n.get("action") == "api_request"} - {""})


def _strings(v: Any):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _strings(x)


def assertion_count(defn: dict, adapter_actions: Optional[Dict[str, dict]] = None) -> int:
    n = 0
    for node, _, _ in iter_nodes(defn.get("nodes") or []):
        if node.get("type") == "step" and not node.get("disabled"):
            meta = action_meta(node.get("action", ""), adapter_actions)
            if meta and meta["is_assertion"]:
                n += 1
    return n


def referenced_objects(defn: dict) -> List[int]:
    out = []
    for node, _, _ in iter_nodes(defn.get("nodes") or []):
        for tgt in (node.get("target"), (node.get("condition") or {}).get("target")):
            if tgt and tgt.get("object_id") is not None:
                out.append(int(tgt["object_id"]))
    return sorted(set(out))


def referenced_components(defn: dict) -> List[int]:
    return sorted({int(n["component_id"]) for n, _, _ in iter_nodes(defn.get("nodes") or [])
                   if n.get("type") == "component" and n.get("component_id")})


def referenced_secrets(defn: dict) -> List[str]:
    out = set()
    for node, _, _ in iter_nodes(defn.get("nodes") or []):
        specs = [node.get("value")] + list((node.get("inputs") or {}).values())
        for s in specs:
            if isinstance(s, dict) and s.get("kind") == "secret":
                out.add(s["name"])
        # ${secret:NAME} inside any text of a step (API headers, query, body, typed values)
        for text in _strings([node.get("params"), node.get("value"), node.get("condition")]):
            out.update(SECRET_REF_RE.findall(text))
    return sorted(out)


def empty_definition(application: str = "generic_web") -> dict:
    return {"schema": SCHEMA, "application": application, "parameters": [], "nodes": []}


def ensure_ids(defn: dict) -> dict:
    """Return a copy where every node has an id (UI-created nodes may lack one)."""
    d = copy.deepcopy(defn)
    for node, _, _ in iter_nodes(d.get("nodes") or []):
        if not node.get("id"):
            node["id"] = new_node_id()
    return d


def describe_step(node: dict, adapter_actions: Optional[Dict[str, dict]] = None) -> str:
    """Plain-language description used by the editor, reports and guides."""
    if node.get("description"):
        return str(node["description"])
    act, prm = node.get("action", ""), node.get("params") or {}
    if act == "api_request":
        return f"Call API {str(prm.get('method') or 'GET').upper()} {prm.get('path') or '/'} ({prm.get('connection') or 'no connection'})"
    if act in ("assert_response", "extract_response"):
        what = prm.get("source", "")
        if prm.get("path"):
            what += f" {prm['path']}"
        if act == "extract_response":
            return f"Save API {what} to ⟨{node.get('variable', '')}⟩"
        val = node.get("value") or {}
        exp = val.get("value", "") if val.get("kind") == "literal" else (f"⟨{val.get('name')}⟩" if val.get("name") else "")
        return f"Verify API {what} {node.get('match', 'equals').replace('_', ' ')} {exp}".strip()
    meta = action_meta(node.get("action", ""), adapter_actions) or {"label": node.get("action", "Step")}
    tgt = node.get("target") or {}
    what = tgt.get("description") or ""
    if not what and tgt.get("candidates"):
        what = str(tgt["candidates"][0].get("value", "")).split(":", 1)[-1]
    if act == "drag_drop":
        to = prm.get("to") or {}
        dest = to.get("description") or (str((to.get("candidates") or [{}])[0].get("value", "")).split(":", 1)[-1])
        return f"Drag {what or 'element'} onto {dest or 'the target'}"
    val = node.get("value") or {}
    shown = ""
    if val.get("kind") == "literal":
        shown = f" '{val.get('value', '')}'"
    elif val.get("kind") == "variable":
        shown = f" ⟨{val.get('name')}⟩"
    elif val.get("kind") == "secret":
        shown = " ⟨secret⟩"
    elif val.get("kind") == "generated":
        shown = f" ⟨{val.get('pattern')}⟩"
    return f"{meta['label']}{(' ' + what) if what else ''}{shown}".strip()
