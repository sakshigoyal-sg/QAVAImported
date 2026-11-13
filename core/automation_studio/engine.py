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
  the driver; result rows show a mask.
"""
from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from core.automation_studio import adapters as _adapters
from core.automation_studio.model import (ACTIONS, MAX_LOOP_ITERATIONS, action_meta, describe_step, iter_nodes)

MASK = "••••••"
_TOKEN_RE = re.compile(r"\{p:([A-Za-z_][A-Za-z0-9_]*)\}")
_INTERP_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_.]*)\}")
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

    # ── public ──
    def run(self, definition: dict, variables: Optional[Dict[str, Any]] = None,
            iterations: Optional[List[Dict[str, Any]]] = None) -> Verdict:
        rows = iterations or [{}]
        stop: Optional[_Stop] = None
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
            return _INTERP_RE.sub(lambda m: str(self._var(m.group(1), scope)[0] or ""), str(spec.get("value", ""))), False
        if kind == "variable":
            return self._var(spec["name"], scope)
        if kind == "secret":
            v = self.ctx.resolve_secret(spec["name"])
            if v is None:
                raise RunBlocked(f"Secret '{spec['name']}' is not defined for this project")
            return v, True
        if kind == "generated":
            return _generate(spec.get("pattern", "")), False
        if kind == "param":
            return self._resolve((bind or {}).get(spec["name"]) or {"kind": "literal", "value": ""}, scope)
        return None, False

    def _var(self, name: str, scope: dict) -> tuple:
        if name not in scope:
            raise _Stop("FAILED", f"Variable '{name}' has no value")
        v = scope[name]
        if isinstance(v, _Lazy):
            return v.get(self)
        return ("" if v is None else str(v)), False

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

    def _eval_condition(self, cond: dict, scope: dict) -> bool:
        kind = cond.get("kind")
        if kind == "variable_equals":
            return str(self._var(cond.get("variable", ""), scope)[0]) == str(cond.get("equals", ""))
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
            raise _Stop("BLOCKED", "Project access was revoked during the run" if revoked else msg)

        expanded = None
        try:
            expanded = _adapters.expand_action(node)
        except ValueError as e:
            raise self._fail_structural(node, path, iteration, str(e))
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
            raise _Stop("BLOCKED", str(e))
        except _Stop as s:
            raise self._fail_structural(node, path, iteration, s.reason)
        desc = self._subst(self._describe(node), scope, bind)
        rs = ResolvedStep(
            node_id=node.get("id", ""), action=node["action"], description=desc, candidates=cands, frame_path=frame,
            value=value, value_is_secret=secret, expected=value if meta.get("is_assertion") else None,
            match=node.get("match", "equals"), timeout_seconds=float(node.get("timeout_seconds") or 15),
            mutating=bool(node.get("mutating", meta.get("mutating"))), is_assertion=bool(meta.get("is_assertion")),
            variable=node.get("variable", ""), object_id=obj_id,
            capture=self.ctx.evidence == "all" or node.get("action") == "screenshot"
            or (bool(meta.get("is_assertion")) and self.ctx.evidence != "failures"))
        try:
            if rs.action == "assert_variable":
                actual = str(self._var(rs.variable, scope)[0])
                ok = _match(actual, rs.expected or "", rs.match)
                out = StepOutcome(ok=ok, actual=actual, message="Variable matched" if ok else "Variable did not match")
            else:
                out = self.driver.perform(rs, allow_retry=not rs.mutating)
        except RunBlocked as e:
            out = StepOutcome(ok=False, message=str(e), blocked=True)
        except Exception as e:  # driver bug: fail the step, never pass it
            out = StepOutcome(ok=False, message=f"Runner error: {type(e).__name__}: {e}"[:400])
        if out.ok and rs.action in ("set_variable",):
            scope[rs.variable] = value
        if out.ok and rs.action == "extract_text":
            scope[rs.variable] = out.extracted or ""
        if out.ok and rs.is_assertion:
            self.assertions_passed += 1
        status = "PASSED" if out.ok else ("BLOCKED" if out.blocked else "FAILED")
        shot = out.screenshot
        if not out.ok and not shot:
            try:
                shot = self.driver.screenshot(f"fail-{self.seq + 1}")
            except Exception:
                shot = ""
        rec = {"node_id": rs.node_id, "path": path, "iteration": iteration, "action": rs.action, "description": desc,
               "status": status, "message": out.message, "is_assertion": rs.is_assertion, "mutating": rs.mutating,
               "expected": (MASK if secret else (rs.expected or "")) if rs.is_assertion else "",
               "actual": MASK if (secret and rs.action == "fill") else (out.actual or "")[:1000],
               "attempts": out.attempts, "winning_index": out.winning_index,
               "winning_candidate": out.winning_candidate, "candidates_report": out.candidates_report,
               "object_id": obj_id, "screenshot": shot, "started_at": started, "suggestion": out.suggestion,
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
