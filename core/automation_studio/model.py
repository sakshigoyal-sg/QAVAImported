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
}

ASSERT_MATCH_MODES = ("equals", "contains", "regex")
NODE_TYPES = ("step", "group", "if", "loop", "component", "try", "comment")
LOOP_MODES = ("times", "rows", "while_visible")
CONDITION_KINDS = ("variable_equals", "variable_not_empty", "element_visible", "element_absent")
VALUE_KINDS = ("literal", "variable", "secret", "generated")
LOCATOR_STRATEGIES = ("test_id", "role", "label", "attribute", "text", "row_cell", "landmark", "css", "xpath", "placeholder")
MAX_LOOP_ITERATIONS = 200
MAX_NESTING = 12

_MUTATING_LABEL_RE = re.compile(
    r"\b(submit|save|post|approve|reject|delete|remove|cancel (?:order|invoice|requisition)|"
    r"complete|validate|create|confirm|pay|close|apply|send|publish|withdraw|terminate|hire)\b", re.I)
_PASSWORD_HINT_RE = re.compile(r"(password|passwd|pwd|secret|otp|passcode|pin\b)", re.I)
_VAR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,63}$")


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
            if meta["is_assertion"] and node.get("match", "equals") not in ASSERT_MATCH_MODES:
                errors.append(f"{where}: match must be one of {ASSERT_MATCH_MODES}")
            if node.get("action") in ("set_variable", "extract_text") and not _VAR_NAME_RE.match(str(node.get("variable") or "")):
                errors.append(f"{where}: needs a variable name to store into")
        elif t == "if":
            cond = node.get("condition") or {}
            if cond.get("kind") not in CONDITION_KINDS:
                errors.append(f"{where}: condition must be one of {CONDITION_KINDS}")
            elif cond["kind"].startswith("element"):
                _validate_target(cond.get("target"), where, errors)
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
        elif t == "component":
            if not node.get("component_id"):
                errors.append(f"{where}: choose a component")
            for k, v in (node.get("inputs") or {}).items():
                _validate_value(v, f"{where} input {k}", errors)
    return errors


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
    meta = action_meta(node.get("action", ""), adapter_actions) or {"label": node.get("action", "Step")}
    tgt = node.get("target") or {}
    what = tgt.get("description") or ""
    if not what and tgt.get("candidates"):
        what = str(tgt["candidates"][0].get("value", "")).split(":", 1)[-1]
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
