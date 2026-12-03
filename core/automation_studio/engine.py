"""Execution engine for ``qava.flow/1`` definitions.

Application-neutral. It walks the node tree, resolves values, expands adapter
actions and components, and asks a ``Driver`` to perform one core action at a
time. The engine, not the driver, decides the verdict.

Non-negotiable rules implemented here:

- **No false pass.** A run in which no assertion passed is ``NOT_VERIFIED``,
  never ``PASSED``.
- **No silent skip.** Every step that does not execute still gets a result
  row: ``NOT_RUN`` after a stopping failure, ``SKIPPED`` for a branch not
  taken or a disabled step, ``BLOCKED`` / ``CANCELLED`` for the step at which
  the run was stopped.
- **Scope revalidation before every step.** If the requesting user lost access
  to the project the run stops ``BLOCKED`` and nothing further is read or
  written.
- **No retry of data-changing steps.** ``mutating`` steps are handed to the
  driver with ``allow_retry=False``. A failure in a mutating step also stops
  the run even inside a ``try`` block, because its business outcome is unknown.
- **Recovery never upgrades the verdict.** A ``try`` block's recovery runs, but
  the original failure still makes the run ``FAILED``.
- **Secrets never reach a record.** Resolved secret values are only passed to
  the driver; result rows show a mask. A value built from a secret stays
  secret when it is stored in a variable or placed inside other text.
- **One model, one context.** Browser, window, API and "wait until" steps are
  nodes of the same tree and share one variable scope. API steps are executed
  here (``core.automation_studio.api_step``), not by the browser driver, so a
  value read from an API response can be typed into a page and the reverse.
"""
from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from core.automation_studio import adapters as _adapters
from core.automation_studio import api_step as _api
from core.automation_studio.model import (API_ACTIONS, DEFAULT_RESPONSE, ENGINE_ACTIONS, INTERACTION_ACTIONS, MAX_LOOP_ITERATIONS,
                                          action_meta, describe_step, iter_nodes, poll_max_seconds, step_mutating)

MASK = "••••••"
_TOKEN_RE = re.compile(r"\{p:([A-Za-z_][A-Za-z0-9_]*)\}")
_INTERP_RE = re.compile(r"\$\{(secret:)?([A-Za-z_][A-Za-z0-9_.]*)\}")
MAX_COMPONENT_DEPTH = 6


class ScopeRevoked(Exception):
    pass


class RunBlocked(Exception):
    """Environment-level problem (policy, sign-in, missing secret): BLOCKED, not FAILED."""


@dataclass
class ResolvedStep:
    node_id: str
    action: str
    description: str
    candidates: List[dict] = field(default_factory=list)
    frame_path: str = ""
    value: Optional[str] = None
    value_is_secret: bool = False
    expected: Optional[str] = None
    match: str = "equals"
    timeout_seconds: float = 15.0
    mutating: bool = False
    is_assertion: bool = False
    variable: str = ""
    object_id: Optional[int] = None
    capture: bool = False
    params: dict = field(default_factory=dict)       # action settings (drop target, download limits, dialog text check)
    to_candidates: List[dict] = field(default_factory=list)   # drag and drop: where to drop
    to_frame_path: str = ""
    recorded_page: Optional[dict] = None             # where the step was recorded ({"path", "title"}), for failure evidence


@dataclass
class StepOutcome:
    ok: bool
    message: str = ""
    actual: str = ""
    attempts: int = 1
    winning_index: Optional[int] = None
    winning_candidate: str = ""
    candidates_report: List[dict] = field(default_factory=list)
    screenshot: str = ""
    extracted: Optional[str] = None
    blocked: bool = False
    suggestion: Optional[dict] = None
    pick: Optional[dict] = None         # ambiguous match: numbered options a person can pick from
    detail: Optional[dict] = None      # window alias, dialogs seen, a download, or a redacted API request/response
    diagnosis: Optional[dict] = None   # why a step failed: {"kind": hidden|disabled|covered|not_found|...}


class Driver:
    """Interface the engine drives. See playwright_driver.PlaywrightDriver."""

    def perform(self, step: ResolvedStep, allow_retry: bool) -> StepOutcome:  # pragma: no cover - interface
        raise NotImplementedError

    def condition(self, kind: str, candidates: List[dict], frame_path: str) -> bool:  # pragma: no cover
        raise NotImplementedError

    def screenshot(self, label: str) -> str:  # pragma: no cover
        return ""

    def close(self) -> None:  # pragma: no cover
        pass


class LazyDriver(Driver):
    """Starts the real browser only when a step needs one. A test made only of
    API and variable steps (an integration check with no screen) then runs
    without launching a browser at all."""

    def __init__(self, factory: Callable[[], Driver]):
        self._factory, self._real = factory, None

    def _get(self) -> Driver:
        if self._real is None:
            self._real = self._factory()
        return self._real

    def perform(self, step: ResolvedStep, allow_retry: bool) -> StepOutcome:
        return self._get().perform(step, allow_retry)

    def condition(self, kind: str, candidates: List[dict], frame_path: str) -> bool:
        return self._get().condition(kind, candidates, frame_path)

    def screenshot(self, label: str) -> str:
        return self._real.screenshot(label) if self._real is not None else ""

    def real(self) -> Optional[Driver]:
        """The underlying driver if a step has started one (None for an API-only run)."""
        return self._real

    def close(self) -> None:
        if self._real is not None:
            self._real.close()


@dataclass
class EngineContext:
    project_id: int
    application: str
    resolve_component: Callable[[int, Optional[int]], Optional[dict]]
    resolve_object: Callable[[int], Optional[dict]]
    resolve_secret: Callable[[str], Optional[str]]
    resolve_dataset: Callable[[int], Optional[dict]]
    revalidate: Callable[[], None]
    cancelled: Callable[[], bool]
    record: Callable[[dict], None]
    log: Callable[[str], None]
    evidence: str = "failures_and_checks"   # all | failures_and_checks | failures
    api: Any = None                         # api_step.ApiExecutor; None = this runner cannot call APIs
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], float] = time.time


@dataclass
class Verdict:
    status: str
    reason: str
    counts: Dict[str, int]
    assertions_passed: int
    first_failure: Optional[dict] = None


class _Stop(Exception):
    def __init__(self, kind: str, reason: str):
        super().__init__(reason)
        self.kind = kind      # FAILED | BLOCKED | CANCELLED
        self.reason = reason


class Engine:
    def __init__(self, driver: Driver, ctx: EngineContext):
        self.driver = driver
        self.ctx = ctx
        self.seq = 0
        self.counts: Dict[str, int] = {}
        self.assertions_passed = 0
        self.first_failure: Optional[dict] = None
        self.failed = False
        self.adapter_meta = _adapters.all_action_meta()
        self.responses: Dict[str, Any] = {}     # named API responses, shared by the whole run
        self._secrets: List[str] = []           # every secret value used so far, masked in records

    # ── public ──
    def run(self, definition: dict, variables: Optional[Dict[str, Any]] = None,
            iterations: Optional[List[Dict[str, Any]]] = None) -> Verdict:
        rows = iterations or [{}]
        stop: Optional[_Stop] = None
        # A response from which a sensitive value is read (a token, a session id) is
        # stored without its body: the body would otherwise hold that value in clear.
        self._hide_body = set()
        last_req = None
        for n, _, _ in iter_nodes(definition.get("nodes") or []):
            if n.get("type") != "step":
                continue
            if n.get("action") == "api_request":
                last_req = n.get("id")
                if (n.get("params") or {}).get("hide_response_body"):
                    self._hide_body.add(last_req)
            elif n.get("action") == "extract_response" and (n.get("params") or {}).get("sensitive") and last_req:
                self._hide_body.add(last_req)
        for i, row in enumerate(rows):
            scope = dict((p["name"], p.get("default")) for p in definition.get("parameters") or [] if not p.get("sensitive"))
            scope.update(variables or {})
            scope.update(row or {})
            label = f"Row {i + 1}" if iterations else ""
            if stop is not None:
                self._mark_rest(definition.get("nodes") or [], "", label, "NOT_RUN",
                                "Not run: an earlier data row stopped the run")
                continue
            self.ctx.log(f"Starting {label}" if label else "Starting run")
            try:
                self._run_nodes(definition.get("nodes") or [], scope, "", label, depth=0)
            except _Stop as s:
                stop = s
        return self._verdict(stop)

    # ── verdict ──
    def _verdict(self, stop: Optional["_Stop"]) -> Verdict:
        c = dict(self.counts)
        if stop and stop.kind == "CANCELLED":
            return Verdict("CANCELLED", stop.reason, c, self.assertions_passed, self.first_failure)
        if stop and stop.kind == "BLOCKED":
            return Verdict("BLOCKED", stop.reason, c, self.assertions_passed, self.first_failure)
        if self.failed or c.get("FAILED"):
            ff = self.first_failure or {}
            return Verdict("FAILED", f"Step {ff.get('path', '?')} failed: {ff.get('message', '')}"[:500], c,
                           self.assertions_passed, self.first_failure)
        if self.assertions_passed == 0:
            return Verdict("NOT_VERIFIED", "Every step ran, but the test has no checks that passed, so the outcome "
                                           "was not verified. Add a verification step.", c, 0)
        return Verdict("PASSED", f"{c.get('PASSED', 0)} steps passed, including {self.assertions_passed} checks.",
                       c, self.assertions_passed)

    # ── recording ──
    def _record(self, rec: dict) -> None:
        self.seq += 1
        rec["seq"] = self.seq
        self.counts[rec["status"]] = self.counts.get(rec["status"], 0) + 1
        self.ctx.record(rec)

    def _mark_rest(self, nodes: List[dict], path: str, iteration: str, status: str, message: str,
                   start: int = 1) -> None:
        """Record a row for every step that will not execute (never drop them)."""
        for k, node in enumerate(nodes, start):
            self._mark_tree(node, f"{path}{k}", iteration, status, message)

    def _mark_tree(self, node: dict, p: str, iteration: str, status: str, message: str) -> None:
        todo = [(node, p)] + [(n, f"{p}.{q}") for n, _, q in iter_nodes(
            [c for key in ("children", "then", "else", "recovery") for c in (node.get(key) or [])])]
        for n, q in todo:
            if n.get("type") in ("step", "component"):
                self._record({"node_id": n.get("id", ""), "path": q, "iteration": iteration,
                              "action": n.get("action") or "component", "description": self._describe(n),
                              "status": status, "message": message, "mutating": bool(n.get("mutating")),
                              "is_assertion": self._is_assertion(n)})

    def _describe(self, node: dict) -> str:
        if node.get("type") == "component":
            return node.get("description") or f"Component {node.get('component_name') or node.get('component_id')}"
        return describe_step(node, self.adapter_meta)

    def _is_assertion(self, node: dict) -> bool:
        m = action_meta(node.get("action", ""), self.adapter_meta)
        return bool(m and m.get("is_assertion"))

    # ── walking ──
    def _run_nodes(self, nodes: List[dict], scope: dict, path: str, iteration: str, depth: int) -> None:
        for i, node in enumerate(nodes):
            try:
                self._run_node(node, scope, f"{path}{i + 1}", iteration, depth)
            except _Stop:
                self._mark_rest(nodes[i + 1:], path, iteration, "NOT_RUN",
                                "Not run: an earlier step stopped the run", start=i + 2)
                raise

    def _run_node(self, node: dict, scope: dict, path: str, iteration: str, depth: int) -> None:
        t = node.get("type")
        if t == "comment":
            return
        if node.get("disabled"):
            self._mark_tree(node, path, iteration, "SKIPPED", "Disabled by the author")
            return
        if t == "step":
            self._run_step(node, scope, path, iteration)
        elif t == "group":
            self._run_nodes(node.get("children") or [], scope, path + ".", iteration, depth)
        elif t == "if":
            taken = self._eval_condition(node.get("condition") or {}, scope)
            branch, other = ("then", "else") if taken else ("else", "then")
            self._record({"node_id": node.get("id", ""), "path": path, "iteration": iteration, "action": "decision",
                          "description": node.get("description") or "Decision",
                          "status": "DONE", "message": f"Condition was {'true' if taken else 'false'}: "
                                                       f"took the '{branch}' branch"})
            if node.get(other):
                self._mark_rest(node[other], f"{path}.{other}.", iteration, "SKIPPED", "Branch not taken")
            self._run_nodes(node.get(branch) or [], scope, path + f".{branch}.", iteration, depth)
        elif t == "loop":
            self._run_loop(node, scope, path, iteration, depth)
        elif t == "component":
            self._run_component(node, scope, path, iteration, depth)
        elif t == "try":
            self._run_try(node, scope, path, iteration, depth)

    def _run_loop(self, node: dict, scope: dict, path: str, iteration: str, depth: int) -> None:
        mode = node.get("mode")
        cap = min(int(node.get("max_iterations") or MAX_LOOP_ITERATIONS), MAX_LOOP_ITERATIONS)
        children = node.get("children") or []
        if mode == "times":
            for k in range(min(int(node.get("count") or 1), cap)):
                scope["loop_index"] = k + 1
                self._run_nodes(children, scope, path + ".", f"{iteration} #{k + 1}".strip(), depth)
        elif mode == "rows":
            ds = self.ctx.resolve_dataset(int(node.get("dataset_id") or 0))
            if not ds:
                raise self._fail_structural(node, path, iteration, "The loop's test data set was not found")
            for k, row in enumerate((ds.get("rows") or [])[:cap]):
                inner = dict(scope)
                inner.update(row)
                inner["loop_index"] = k + 1
                self._run_nodes(children, inner, path + ".", f"{iteration} {ds['name']} row {k + 1}".strip(), depth)
        elif mode == "while_visible":
            cond = node.get("condition") or {}
            k = 0
            while self._eval_condition({"kind": "element_visible", "target": cond.get("target")}, scope):
                if k >= cap:
                    raise self._fail_structural(node, path, iteration,
                                                f"Loop stopped after the {cap}-iteration safety limit")
                k += 1
                scope["loop_index"] = k
                self._run_nodes(children, scope, path + ".", f"{iteration} #{k}".strip(), depth)
        elif mode == "until":
            self._run_until(node, scope, path, iteration, depth, cap)

    def _run_until(self, node: dict, scope: dict, path: str, iteration: str, depth: int, cap: int) -> None:
        """Repeat the child steps until the condition holds, or fail when the time is up.
        Used to wait for an integration, a scheduled process or any asynchronous result."""
        cond = node.get("condition") or {}
        interval = max(1.0, float(node.get("interval_seconds") or 10))
        timeout = min(float(node.get("timeout_seconds") or 300), float(poll_max_seconds()))
        started = self.ctx.now()
        k = 0
        while True:
            k += 1
            scope["loop_index"] = k
            self._run_nodes(node.get("children") or [], scope, path + ".", f"{iteration} check {k}".strip(), depth)
            try:
                met = self._eval_condition(cond, scope, missing_is_false=True)
            except _Stop as s:
                raise self._fail_structural(node, path, iteration, s.reason) from s
            elapsed = int(self.ctx.now() - started)
            if met:
                self._record({"node_id": node.get("id", ""), "path": path, "iteration": iteration, "action": "wait_until",
                              "description": node.get("description") or "Wait until", "status": "DONE",
                              "message": f"Condition met after {k} check{'s' if k != 1 else ''} ({elapsed} s)"})
                return
            if k >= cap or self.ctx.now() - started + interval > timeout:
                raise self._fail_structural(
                    node, path, iteration,
                    f"Integration did not complete in time: the condition was not met after {k} "
                    f"check{'s' if k != 1 else ''} ({elapsed} s)")
            self._wait(interval, node, path, iteration)

    def _wait(self, seconds: float, node: dict, path: str, iteration: str) -> None:
        left = seconds
        while left > 0:
            if self.ctx.cancelled():
                self._record({"node_id": node.get("id", ""), "path": path, "iteration": iteration,
                              "action": "wait_until", "description": node.get("description") or "Wait until",
                              "status": "CANCELLED", "message": "Run cancelled while waiting"})
                raise _Stop("CANCELLED", "Cancelled by a user")
            step = min(1.0, left)
            self.ctx.sleep(step)
            left -= step

    def _run_component(self, node: dict, scope: dict, path: str, iteration: str, depth: int) -> None:
        if depth >= MAX_COMPONENT_DEPTH:
            raise self._fail_structural(node, path, iteration, "Components are nested too deeply (possible cycle)")
        comp = self.ctx.resolve_component(int(node["component_id"]), node.get("version"))
        if not comp:
            raise self._fail_structural(node, path, iteration, "The component could not be found in this project")
        inner: Dict[str, Any] = {}
        for p in comp["definition"].get("parameters") or []:
            if not p.get("sensitive"):
                inner[p["name"]] = p.get("default")
        for k, spec in (node.get("inputs") or {}).items():
            inner[k] = _Lazy(spec, scope)   # resolved when used, so secrets stay out of records
        self._record({"node_id": node.get("id", ""), "path": path, "iteration": iteration, "action": "component",
                      "description": f"Component: {comp['name']} (v{comp['version']})", "status": "DONE",
                      "message": "Started reusable component"})
        self._run_nodes(comp["definition"].get("nodes") or [], inner, path + ".", iteration, depth + 1)

    def _run_try(self, node: dict, scope: dict, path: str, iteration: str, depth: int) -> None:
        try:
            self._run_nodes(node.get("children") or [], scope, path + ".", iteration, depth)
        except _Stop as s:
            if s.kind != "FAILED" or (self.first_failure or {}).get("mutating"):
                raise
            self.ctx.log(f"Recovery for block {path} after: {s.reason}")
            self._record({"node_id": node.get("id", ""), "path": path, "iteration": iteration, "action": "recovery",
                          "description": node.get("description") or "Recovery", "status": "DONE",
                          "message": "Ran the recovery steps. The failure above still counts."})
            self._run_nodes(node.get("recovery") or [], scope, path + ".recovery.", iteration, depth)

    def _fail_structural(self, node: dict, path: str, iteration: str, message: str) -> "_Stop":
        rec = {"node_id": node.get("id", ""), "path": path, "iteration": iteration,
               "action": node.get("action") or node.get("type"), "description": self._describe(node)
               if node.get("type") in ("step", "component") else node.get("type", ""),
               "status": "FAILED", "message": message}
        self._record(rec)
        self.failed = True
        self.first_failure = self.first_failure or rec
        return _Stop("FAILED", message)

    # ── values ──
    def _resolve(self, spec: Optional[dict], scope: dict, bind: Optional[dict] = None) -> tuple:
        """Return (value, is_secret)."""
        if spec is None:
            return None, False
        if isinstance(spec, _Lazy):
            return spec.get(self)
        kind = spec.get("kind")
        if kind == "literal":
            return self._interp(str(spec.get("value", "")), scope)
        if kind == "variable":
            return self._var(spec["name"], scope)
        if kind == "secret":
            return self._secret(spec["name"]), True
        if kind == "generated":
            return _generate(spec.get("pattern", "")), False
        if kind == "param":
            return self._resolve((bind or {}).get(spec["name"]) or {"kind": "literal", "value": ""}, scope)
        return None, False

    def _secret(self, name: str) -> str:
        v = self.ctx.resolve_secret(name)
        if v is None:
            raise RunBlocked(f"Secret '{name}' is not defined for this project")
        if v not in self._secrets:
            self._secrets.append(v)
        return v

    def _var(self, name: str, scope: dict) -> tuple:
        if name not in scope:
            raise _Stop("FAILED", f"Variable '{name}' has no value")
        v = scope[name]
        if isinstance(v, _Lazy):
            return v.get(self)
        return ("" if v is None else str(v)), isinstance(v, _Tainted)

    def _interp(self, text: str, scope: dict) -> tuple:
        """Replace ``${name}`` and ``${secret:NAME}``. Returns (text, is_secret): the
        result is secret as soon as one part of it came from a secret."""
        if "${" not in (text or ""):
            return text, False
        tainted = [False]

        def one(m):
            if m.group(1):
                tainted[0] = True
                return self._secret(m.group(2))
            v, sec = self._var(m.group(2), scope)
            tainted[0] = tainted[0] or sec
            return str(v or "")
        return _INTERP_RE.sub(one, text), tainted[0]

    def _interp_deep(self, value: Any, scope: dict) -> Any:
        if isinstance(value, str):
            return self._interp(value, scope)[0]
        if isinstance(value, dict):
            return {k: self._interp_deep(v, scope) for k, v in value.items()}
        if isinstance(value, list):
            return [self._interp_deep(v, scope) for v in value]
        return value

    def _subst(self, text: str, scope: dict, bind: Optional[dict]) -> str:
        if not bind or "{p:" not in (text or ""):
            return text
        return _TOKEN_RE.sub(lambda m: str(self._resolve(bind.get(m.group(1)), scope)[0] or ""), text)

    def _candidates(self, target: Optional[dict], scope: dict, bind: Optional[dict]) -> tuple:
        if not target:
            return [], "", None
        obj_id = target.get("object_id")
        if obj_id is not None:
            obj = self.ctx.resolve_object(int(obj_id))
            if not obj:
                raise _Stop("FAILED", f"Object #{obj_id} is not in this project's repository")
            return list(obj.get("candidates") or []), obj.get("frame_path", ""), int(obj_id)
        cands = [{"strategy": c["strategy"], "value": self._subst(str(c["value"]), scope, bind)}
                 for c in target.get("candidates") or []]
        return cands, target.get("frame_path", ""), None

    def _eval_condition(self, cond: dict, scope: dict, missing_is_false: bool = False) -> bool:
        kind = cond.get("kind")
        if kind in ("variable_equals", "variable_matches", "variable_in"):
            name = cond.get("variable", "")
            if missing_is_false and name not in scope:
                return False       # "wait until": the value has simply not arrived yet
            actual = str(self._var(name, scope)[0])
            if kind == "variable_equals":
                return actual == str(self._interp(str(cond.get("equals", "")), scope)[0])
            if kind == "variable_matches":
                try:
                    return re.search(str(cond.get("pattern", "")), actual) is not None
                except re.error:
                    return False
            vals = cond.get("values")
            vals = vals if isinstance(vals, list) else str(vals or "").split(",")
            return actual.strip().casefold() in {str(v).strip().casefold() for v in vals}
        if kind == "response_status_is":
            resp = self.responses.get(cond.get("response") or DEFAULT_RESPONSE)
            return bool(resp is not None and _api.status_matches(resp.status, str(cond.get("status", ""))))
        if kind == "variable_not_empty":
            v = scope.get(cond.get("variable", ""))
            if isinstance(v, _Lazy):
                v = v.get(self)[0]
            return bool(str(v or "").strip())
        cands, frame, _ = self._candidates(cond.get("target"), scope, None)
        visible = self.driver.condition("element_visible", cands, frame)
        return visible if kind == "element_visible" else not visible

    # ── steps ──
    def _run_step(self, node: dict, scope: dict, path: str, iteration: str) -> None:
        if self.ctx.cancelled():
            self._record({"node_id": node.get("id", ""), "path": path, "iteration": iteration,
                          "action": node.get("action", ""), "description": self._describe(node),
                          "status": "CANCELLED", "message": "Run cancelled before this step"})
            raise _Stop("CANCELLED", "Cancelled by a user")
        try:
            self.ctx.revalidate()
        except Exception as e:
            revoked = type(e).__name__ in ("ScopeRevokedError", "ScopeDeniedError", "PermissionError", "ScopeRevoked")
            msg = ("Stopped: the user who started this run no longer has access to the project" if revoked else
                   f"Stopped: project access could not be confirmed ({type(e).__name__}), so nothing more was run")
            self.ctx.log(msg)
            self._record({"node_id": node.get("id", ""), "path": path, "iteration": iteration,
                          "action": node.get("action", ""), "description": self._describe(node),
                          "status": "BLOCKED", "message": msg})
            raise _Stop("BLOCKED", "Project access was revoked during the run" if revoked else msg) from e

        expanded = None
        try:
            expanded = _adapters.expand_action(node)
        except ValueError as e:
            raise self._fail_structural(node, path, iteration, str(e)) from e
        if expanded is not None:
            self._record({"node_id": node.get("id", ""), "path": path, "iteration": iteration,
                          "action": node["action"], "description": self._describe(node), "status": "DONE",
                          "message": f"Expanded into {len(expanded)} steps by the {node['action'].split('.')[0]} adapter"})
            self._run_nodes(expanded, scope, path + ".", iteration, 0)
            return

        meta = action_meta(node.get("action", ""), self.adapter_meta) or {}
        bind = node.get("bind")
        started = time.time()
        try:
            cands, frame, obj_id = self._candidates(node.get("target"), scope, bind)
            value, secret = self._resolve(node.get("value"), scope, bind)
        except RunBlocked as e:
            self._record({"node_id": node.get("id", ""), "path": path, "iteration": iteration,
                          "action": node.get("action", ""), "description": self._describe(node),
                          "status": "BLOCKED", "message": str(e)})
            raise _Stop("BLOCKED", str(e)) from e
        except _Stop as s:
            raise self._fail_structural(node, path, iteration, s.reason) from s
        desc = self._subst(self._describe(node), scope, bind)
        to_cands, to_frame = [], ""
        if node["action"] == "drag_drop":
            try:
                to_cands, to_frame, _ = self._candidates((node.get("params") or {}).get("to"), scope, bind)
            except _Stop as s:
                raise self._fail_structural(node, path, iteration, s.reason) from s
        rs = ResolvedStep(
            node_id=node.get("id", ""), action=node["action"], description=desc, candidates=cands, frame_path=frame,
            value=value, value_is_secret=secret, expected=value if meta.get("is_assertion") else None,
            match=node.get("match", "equals"),
            timeout_seconds=float(node.get("timeout_seconds") or (30 if node["action"] == "api_request" else 15)),
            mutating=step_mutating(node, meta), is_assertion=bool(meta.get("is_assertion")),
            variable=node.get("variable", ""), object_id=obj_id,
            params=dict(node.get("params") or {}) if node["action"] in INTERACTION_ACTIONS else {},
            to_candidates=to_cands, to_frame_path=to_frame,
            recorded_page=node.get("page") if isinstance(node.get("page"), dict) else None,
            capture=self.ctx.evidence == "all" or node.get("action") == "screenshot"
            or (bool(meta.get("is_assertion")) and self.ctx.evidence != "failures"))
        try:
            if rs.action == "assert_variable":
                actual = str(self._var(rs.variable, scope)[0])
                ok = _match(actual, rs.expected or "", rs.match)
                out = StepOutcome(ok=ok, actual=actual, message="Variable matched" if ok else "Variable did not match")
            elif rs.action in API_ACTIONS:
                out = self._api_step(node, rs, scope)
            else:
                out = self.driver.perform(rs, allow_retry=not rs.mutating)
        except RunBlocked as e:
            out = StepOutcome(ok=False, message=str(e), blocked=True)
        except _Stop as s:      # a variable used by an API step has no value
            out = StepOutcome(ok=False, message=s.reason)
        except Exception as e:  # driver bug: fail the step, never pass it
            out = StepOutcome(ok=False, message=f"Runner error: {type(e).__name__}: {e}"[:400])
        if out.ok and rs.action in ("set_variable",):
            scope[rs.variable] = _Tainted(value) if (secret and value is not None) else value
        if out.ok and rs.action in ("extract_text", "download") and rs.variable:
            scope[rs.variable] = out.extracted or ""
        if out.ok and rs.action == "extract_response":
            got = out.extracted or ""
            if (node.get("params") or {}).get("sensitive"):
                if got and got not in self._secrets:
                    self._secrets.append(got)
                got = _Tainted(got)
            scope[rs.variable] = got
        if out.ok and rs.is_assertion:
            self.assertions_passed += 1
        status = "PASSED" if out.ok else ("BLOCKED" if out.blocked else "FAILED")
        shot = out.screenshot
        if not out.ok and not shot and rs.action not in ENGINE_ACTIONS:
            try:
                shot = self.driver.screenshot(f"fail-{self.seq + 1}")
            except Exception:
                shot = ""
        rec = {"node_id": rs.node_id, "path": path, "iteration": iteration, "action": rs.action, "description": desc,
               "status": status, "message": _api.mask_secrets(out.message or "", self._secrets), "is_assertion": rs.is_assertion, "mutating": rs.mutating,
               "expected": (MASK if secret else (rs.expected or "")) if rs.is_assertion else "",
               "actual": MASK if (secret and rs.action in ("fill", "set_variable"))
               else _api.mask_secrets((out.actual or "")[:1000], self._secrets),
               "detail": ({**(out.detail or {}), "diagnosis": out.diagnosis} if out.diagnosis else out.detail),
               "attempts": out.attempts, "winning_index": out.winning_index,
               "winning_candidate": out.winning_candidate, "candidates_report": out.candidates_report,
               "object_id": obj_id, "screenshot": shot, "started_at": started, "suggestion": out.suggestion,
               "pick": out.pick,
               "candidates": cands,
               "duration_ms": int((time.time() - started) * 1000)}
        self._record(rec)
        if status == "BLOCKED":
            raise _Stop("BLOCKED", out.message)
        if status == "FAILED":
            self.failed = True
            if not self.first_failure:
                self.first_failure = rec
            if node.get("continue_on_failure") and not rs.mutating:
                return
            raise _Stop("FAILED", out.message)


def _api_step_impl(self: Engine, node: dict, rs: ResolvedStep, scope: dict) -> StepOutcome:
    p = node.get("params") or {}
    if rs.action == "api_request":
        if self.ctx.api is None:
            raise RunBlocked("This runner cannot run API steps. Update the runner, or run on a QAVA-hosted runner.")
        method = str(p.get("method") or "GET").upper()
        kwargs = dict(
            method=method, path=self._interp(str(p.get("path") or ""), scope)[0],
            query={k: self._interp(str(v), scope)[0] for k, v in (p.get("query") or {}).items()},
            headers={k: self._interp(str(v), scope)[0] for k, v in (p.get("headers") or {}).items()},
            body_type=p.get("body_type") or "none", body=self._interp_deep(p.get("body"), scope),
            soap_action=self._interp(str(p.get("soap_action") or ""), scope)[0], timeout=rs.timeout_seconds)
        attempts, last_err = 0, ""
        while True:
            attempts += 1
            try:
                request, resp, used = self.ctx.api.send(str(p.get("connection") or ""), **kwargs)
                break
            except _api.ApiBlocked as e:
                raise RunBlocked(str(e)) from e
            except _api.ApiError as e:
                last_err = str(e)
                if rs.mutating or attempts >= 2:      # a data-changing call is never sent twice
                    return StepOutcome(ok=False, message=last_err, attempts=attempts,
                                       detail={"kind": "api", "connection": p.get("connection", ""),
                                               "request": {"method": method, "url": kwargs["path"]}})
        for u in used:
            if u and u not in self._secrets:
                self._secrets.append(u)
        self.responses[str(p.get("save_as") or DEFAULT_RESPONSE)] = resp
        self.responses[DEFAULT_RESPONSE] = resp
        expect = str(p.get("expect_status") or "").strip()
        ok = _api.status_matches(resp.status, expect) if expect else resp.status < 400
        msg = (f"API answered {resp.status} in {resp.duration_ms} ms" if ok else
               f"API returned an error status: {resp.status}" + (f" (expected {expect})" if expect else ""))
        detail = _api.redacted_detail(request, resp, self._secrets)
        if rs.node_id in getattr(self, "_hide_body", ()):
            detail["response"]["body"] = "(not stored: a sensitive value is read from this response)"
            detail["response"]["body_truncated"] = False
        return StepOutcome(ok=ok, message=msg, actual=str(resp.status), attempts=attempts, detail=detail)
    name = str(p.get("response") or DEFAULT_RESPONSE)
    resp = self.responses.get(name)
    if resp is None:
        return StepOutcome(ok=False, message="There is no API response to read yet: add a Call API step before this one")
    source, path = p.get("source", ""), self._interp(str(p.get("path") or ""), scope)[0]
    try:
        actual = _api.pick(resp, source, path)
    except _api.PathError as e:
        if rs.action == "extract_response" and "default" in p:
            return StepOutcome(ok=True, message="Value not in the response yet; used the default",
                               extracted=str(p.get("default") or ""))
        return StepOutcome(ok=False, message=f"API response did not contain the value: {e}")
    if rs.action == "extract_response":
        return StepOutcome(ok=True, message="Saved from the API response", extracted=actual,
                           actual="" if p.get("sensitive") else actual[:200])
    ok = _api.compare(actual, rs.expected or "", rs.match)
    return StepOutcome(ok=ok, actual=actual[:1000],
                       message="API response matched" if ok else "API response did not match the expected value")


Engine._api_step = _api_step_impl


class _Tainted(str):
    """A variable value that came from a secret: masked wherever it is recorded."""


class _Lazy:
    """A component input resolved in the caller's scope at the moment of use."""

    def __init__(self, spec: dict, scope: dict):
        self.spec, self.scope = spec, scope

    def get(self, engine: Engine) -> tuple:
        return engine._resolve(self.spec, self.scope)


def _match(actual: str, expected: str, mode: str) -> bool:
    a, e = (actual or "").strip(), (expected or "").strip()
    if mode == "contains":
        return e.casefold() in a.casefold()
    if mode == "regex":
        try:
            return re.search(e, a) is not None
        except re.error:
            return False
    return a == e


def _generate(pattern: str) -> str:
    now = datetime.now(timezone.utc)
    rep = {"timestamp": now.strftime("%Y%m%d%H%M%S"), "date": now.strftime("%Y-%m-%d"),
           "rand4": f"{random.randint(0, 9999):04d}", "rand6": f"{random.randint(0, 999999):06d}"}
    return re.sub(r"\{(timestamp|date|rand4|rand6)\}", lambda m: rep[m.group(1)], pattern or "")
