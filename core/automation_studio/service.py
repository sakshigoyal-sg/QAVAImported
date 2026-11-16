"""Studio business operations shared by routes, the worker and the scheduler."""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from core.automation_studio import adapters, store
from core.automation_studio.model import SCHEMA, assertion_count, new_node_id, validate_definition

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parents[2]
SYSTEM_SIGN_IN_NAME = "Sign in & open task"


def evidence_root() -> Path:
    return Path(os.environ.get("STUDIO_EVIDENCE_ROOT") or (BASE_DIR / "outputs" / "studio_evidence"))


def evidence_dir(project_id: int, run_id: int) -> Path:
    return evidence_root() / str(int(project_id)) / str(int(run_id))


def upload_root(project_id: int) -> Path:
    return Path(os.environ.get("STUDIO_UPLOAD_ROOT") or (BASE_DIR / "uploads" / "studio")) / str(int(project_id))


# ── System component ─────────────────────────────────────────────────────────

def sign_in_component_definition() -> dict:
    """Built-in reusable component. Credentials are never part of it: the
    ``sign_in`` action uses the environment's stored credential at run time."""
    return {"schema": SCHEMA, "application": "generic_web",
            "parameters": [{"name": "start_path", "default": "", "label": "Page to open after sign-in (optional)"},
                           {"name": "work_area", "default": "", "label": "Oracle Fusion work area (optional)"},
                           {"name": "task", "default": "", "label": "Oracle Fusion task (optional)"}],
            "nodes": [
                {"id": "si1", "type": "step", "action": "sign_in", "description": "Sign in with the environment's test user"},
                {"id": "si2", "type": "if", "description": "Open a page after sign-in?",
                 "condition": {"kind": "variable_not_empty", "variable": "start_path"},
                 "then": [{"id": "si3", "type": "step", "action": "navigate",
                           "value": {"kind": "variable", "name": "start_path"}, "description": "Open the start page"}],
                 "else": []},
                {"id": "si4", "type": "if", "description": "Open an Oracle Fusion task?",
                 "condition": {"kind": "variable_not_empty", "variable": "work_area"},
                 "then": [{"id": "si5", "type": "step", "action": "oracle_fusion.open_task",
                           "params": {"work_area": {"kind": "variable", "name": "work_area"},
                                      "task": {"kind": "variable", "name": "task"}},
                           "description": "Open the work area task"}],
                 "else": []},
            ]}


def ensure_system_components(project_id: int, user_id: int) -> dict:
    for t in store.list_tests(project_id, kind="component"):
        if t.get("is_system") and t["name"] == SYSTEM_SIGN_IN_NAME:
            return t
    t = store.create_test(project_id, user_id, SYSTEM_SIGN_IN_NAME, sign_in_component_definition(), kind="component",
                          description="Signs in with the selected environment's test user (credentials stay in the "
                                      "environment, never in the test), then optionally opens a page or Fusion task.",
                          folder="System", origin="system", is_system=True, change_note="Built-in component",
                          tags=["system", "sign-in"])
    store.set_test_state(project_id, t["id"], "APPROVED", approved_version=t["latest_version"])
    return store.get_test(project_id, t["id"])


# ── Running ──────────────────────────────────────────────────────────────────

def runnable_version(test: dict, allow_draft: bool) -> Optional[int]:
    if test.get("approved_version") and not allow_draft:
        return int(test["approved_version"])
    if allow_draft:
        return int(test["latest_version"])
    return int(test["approved_version"]) if test.get("approved_version") else None


def unattended(run: dict) -> bool:
    """VAPT-023: a suite child or a scheduled run executes without a person
    choosing that exact version, so it may only use approved content."""
    return bool(run.get("parent_run_id")) or str(run.get("trigger") or "").startswith("schedule")


def component_version(component: dict, pinned: Optional[int], approved_only: bool) -> Optional[int]:
    """The version of a called component to execute. A manual run may use a
    component's latest draft; an unattended run (suite, schedule) uses only its
    approved version, or nothing."""
    if pinned:
        return int(pinned)
    if component.get("approved_version"):
        return int(component["approved_version"])
    return None if approved_only else int(component["latest_version"])


def unapproved_components(project_id: int, d: dict) -> List[str]:
    """Names of components (followed transitively) that have no approved version."""
    from core.automation_studio.model import referenced_components
    seen, out, todo = set(), [], list(referenced_components(d))
    while todo:
        cid = todo.pop()
        if cid in seen:
            continue
        seen.add(cid)
        c = store.get_test(project_id, cid)
        if not c or c["kind"] != "component":
            continue          # reported by reference_problems
        if not c.get("approved_version"):
            out.append(c["name"])
            continue
        v = store.get_version(project_id, cid, int(c["approved_version"]))
        todo += list(referenced_components((v or {}).get("definition") or {}))
    return out


def reference_problems(project_id: int, d: dict, self_id: Optional[int] = None) -> List[str]:
    """Objects, components and data sets a definition points to must exist in
    THIS project. A reference to anything else (deleted, or another project's
    id) is reported, never followed: the run-time lookups are project-scoped
    too, so such a reference can never resolve to another project's data."""
    from core.automation_studio.model import iter_nodes, referenced_components, referenced_objects
    errs: List[str] = []
    for oid in sorted(referenced_objects(d)):
        if not store.get_object(project_id, oid):
            errs.append(f"Uses object #{oid}, which is not in this project's Object Repository")
    for cid in sorted(referenced_components(d)):
        c = store.get_test(project_id, cid)
        if not c or c["kind"] != "component":
            errs.append(f"Calls component #{cid}, which is not a component of this project")
        elif self_id is not None and cid == self_id:
            errs.append("A component cannot call itself")
    for n, _, _ in iter_nodes(d.get("nodes") or []):
        did = n.get("dataset_id") if n.get("type") == "loop" and n.get("mode") == "rows" else None
        if did and not store.get_dataset(project_id, int(did)):
            errs.append(f"Loops over data set #{did}, which is not in this project")
    return errs


def preflight(project_id: int, test: dict, version: int, env: dict) -> List[str]:
    """Problems that must be fixed before a run can be queued."""
    problems = []
    v = store.get_version(project_id, test["id"], version)
    if not v:
        return ["Version not found"]
    defn = v["definition"] or {}
    problems += validate_definition(defn, adapters.all_action_meta())
    problems += reference_problems(project_id, defn, test["id"])
    ad = adapters.get(env["application_type"])
    if ad.runtime != "playwright":
        problems.append(f"{ad.name} needs a separate runtime that is not part of this build ({ad.summary})")
    if not env.get("allowed_hosts") and not env.get("base_url"):
        problems.append("The environment has no approved hosts")
    if env.get("tier") == "PROD":
        problems.append("Automated runs against a PROD environment are not allowed")
    if env.get("enabled") is False:
        problems.append(f"The environment '{env.get('name', '')}' is deactivated; activate it in Environments to run here")
    from core.automation_studio.model import referenced_components, referenced_connections, referenced_secrets
    # the test and every component it uses (a secret or connection used only inside a component counts too)
    defs, seen, todo = [defn], set(), list(referenced_components(defn))
    while todo:
        cid = todo.pop()
        if cid in seen:
            continue
        seen.add(cid)
        ct = store.get_test(project_id, cid)
        cv = store.get_version(project_id, cid) if ct else None
        if cv and cv.get("definition"):
            defs.append(cv["definition"])
            todo += referenced_components(cv["definition"])
    known = {s["name"] for s in store.list_secrets(project_id)}
    needed = {n for d in defs for n in referenced_secrets(d)}
    if env.get("id"):
        for cname in sorted({n for d in defs for n in referenced_connections(d)}):
            c = store.connection_by_name(project_id, env["id"], cname)
            if not c:
                problems.append(f"API connection '{cname}' is not defined for the environment '{env.get('name', '')}' "
                                f"(add it in Environments › API connections)")
            elif c.get("secret_name"):
                needed.add(c["secret_name"])
    for name in sorted(needed):
        if name not in known:
            problems.append(f"Secret '{name}' is referenced but not defined in this project's Test Data › Secrets")
    return problems


def enqueue_test_run(project_id: int, user_id: int, test: dict, env: dict, *, version: Optional[int] = None,
                     browser: str = "chromium", dataset_id: Optional[int] = None, trigger: str = "manual",
                     parent_run_id: Optional[int] = None, depends_on: Optional[list] = None,
                     allow_draft: bool = True) -> dict:
    v = version or runnable_version(test, allow_draft)
    if not v:
        raise ValueError(f"{test['test_key']} has no approved version to run")
    problems = preflight(project_id, test, v, env)
    if problems:
        raise ValueError("; ".join(problems[:5]))
    return store.enqueue_run(project_id, user_id, kind="test", test_id=test["id"], test_version=v,
                             environment_id=env["id"], dataset_id=dataset_id, browser=browser,
                             runner_provider=env.get("runner_provider") or "local", trigger=trigger,
                             parent_run_id=parent_run_id, depends_on=depends_on,
                             is_fixture=bool(env.get("is_fixture")))


def enqueue_suite(project_id: int, user_id: int, suite: dict, env: dict, trigger: str = "manual",
                  browsers: Optional[List[str]] = None) -> dict:
    members = sorted(suite.get("members") or [], key=lambda m: m.get("order", 0))
    if not members:
        raise ValueError("The suite has no tests")
    browsers = browsers or suite.get("browsers") or ["chromium"]
    tests = {}
    problems = []
    for m in members:
        t = store.get_test(project_id, int(m["test_id"]))
        if not t:
            problems.append(f"Test #{m['test_id']} no longer exists")
            continue
        # VAPT-023: suites (and the schedules that start them) run approved
        # versions only; a draft is never executed unattended.
        v = runnable_version(t, allow_draft=False)
        if not v:
            problems.append(f"{t['test_key']} has no approved version; suites and schedules run approved tests only")
            continue
        p = preflight(project_id, t, v, env)
        if p:
            problems.append(f"{t['test_key']}: {p[0]}")
        else:
            ver = store.get_version(project_id, t["id"], v)
            pending = unapproved_components(project_id, (ver or {}).get("definition") or {})
            if pending:
                problems.append(f"{t['test_key']} calls a component that is not approved: {', '.join(pending[:3])}")
        tests[t["id"]] = (t, v)
    if problems:
        raise ValueError("; ".join(problems[:5]))
    parent = store.enqueue_run(project_id, user_id, kind="suite", suite_id=suite["id"], environment_id=env["id"],
                               runner_provider=env.get("runner_provider") or "local", trigger=trigger,
                               is_fixture=bool(env.get("is_fixture")))
    store._update("studio_runs", "id=?", (parent["id"],),
                  {"summary_json": store._j({"parallelism": suite.get("parallelism", 1), "browsers": browsers})})
    for browser in browsers:
        child_by_test: Dict[int, int] = {}
        prev: Optional[int] = None
        for m in members:
            t, v = tests[int(m["test_id"])]
            deps = [child_by_test[int(d)] for d in (m.get("depends_on") or []) if int(d) in child_by_test]
            if suite.get("stop_on_failure") and prev:
                deps.append(prev)
            child = store.enqueue_run(project_id, user_id, kind="test", test_id=t["id"], test_version=v,
                                      parent_run_id=parent["id"], environment_id=env["id"],
                                      dataset_id=m.get("dataset_id"), browser=browser,
                                      runner_provider=env.get("runner_provider") or "local", trigger=trigger,
                                      depends_on=sorted(set(deps)), is_fixture=bool(env.get("is_fixture")))
            child_by_test[t["id"]] = child["id"]
            prev = child["id"]
    store.refresh_parent(project_id, parent["id"])
    return store.get_run(project_id, parent["id"])


def missed_run_estimate(sched: dict, now: float) -> int:
    """How many intervals a schedule's `next_run_at` has already fallen behind
    `now` — i.e. runs that will never actually execute because
    run_due_schedules() only ever advances a schedule ONE step at a time
    (never floods a backlog of catch-up runs). Returns 0 for a schedule that
    is not overdue, or whose cadence cannot be computed (no interval and no
    daily_at)."""
    next_at = sched.get("next_run_at")
    if next_at is None or next_at > now:
        return 0
    interval_min = int(sched.get("interval_minutes") or 0)
    if interval_min > 0:
        interval_seconds = interval_min * 60
    elif sched.get("daily_at"):
        interval_seconds = 86400
    else:
        return 0
    return int((now - next_at) // interval_seconds)


def record_missed_schedules(now: Optional[float] = None) -> List[dict]:
    """OPS-015: called once at worker start, BEFORE the first run_due_schedules()
    advances each overdue schedule's next_run_at to the next real slot. Without
    this, a worker that was down for N intervals silently loses N-1 runs — the
    schedule looks healthy (it ran "on time" the moment the worker came back),
    with no trace that anything was skipped. This only observes and logs/records;
    it does not change next_run_at or enqueue anything, so it never races with
    run_due_schedules()'s own advance-and-enqueue step.

    Returns a list of {schedule_id, project_id, name, missed} for whatever was
    found overdue (for the caller to log a summary), and persists each
    schedule's running `missed_run_count` total via store.update_schedule."""
    now = now if now is not None else time.time()
    found = []
    for sched in store.all_enabled_schedules():
        missed = missed_run_estimate(sched, now)
        if missed <= 0:
            continue
        total = int(sched.get("missed_run_count") or 0) + missed
        store.update_schedule(sched["project_id"], sched["id"], {"missed_run_count": total})
        entry = {"schedule_id": sched["id"], "project_id": sched["project_id"],
                 "name": sched.get("name", ""), "missed": missed, "missed_run_count_total": total}
        found.append(entry)
        logger.warning(
            "Studio schedule %s (project %s, %r) missed %d run(s) while the worker was not running "
            "(total missed to date: %d)",
            sched["id"], sched["project_id"], sched.get("name", ""), missed, total,
        )
    return found


def next_schedule_time(sched: dict, after: float) -> Optional[float]:
    if int(sched.get("interval_minutes") or 0) > 0:
        return after + int(sched["interval_minutes"]) * 60
    if sched.get("daily_at"):
        hh, mm = (int(x) for x in sched["daily_at"].split(":"))
        base = datetime.fromtimestamp(after)
        cand = base.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if cand.timestamp() <= after:
            cand += timedelta(days=1)
        return cand.timestamp()
    return None


def run_due_schedules(now: Optional[float] = None) -> List[int]:
    now = now or time.time()
    started = []
    for s in store.due_schedules(now):
        nxt = next_schedule_time(s, now)
        store.update_schedule(s["project_id"], s["id"], {"next_run_at": nxt})
        suite = store.get_suite(s["project_id"], s["suite_id"])
        env = store.get_environment(s["project_id"], s["environment_id"])
        if not suite or not env:
            continue
        try:
            run = enqueue_suite(s["project_id"], s["created_by"], suite, env, trigger=f"schedule:{s['id']}")
        except ValueError:
            continue
        store.update_schedule(s["project_id"], s["id"], {"last_run_id": run["id"]})
        started.append(run["id"])
    return started


def run_detail(project_id: int, run_id: int) -> Optional[dict]:
    run = store.get_run(project_id, run_id)
    if not run:
        return None
    run["steps"] = store.list_run_steps(project_id, run_id)
    run["logs"] = store.list_run_logs(project_id, run_id)
    if run["kind"] == "suite":
        run["children"] = store.list_runs(project_id, limit=1000, parent_run_id=run_id)
        names = {}
        for c in run["children"]:
            if c["test_id"] not in names:
                t = store.get_test(project_id, c["test_id"])
                names[c["test_id"]] = (t or {}).get("name", f"#{c['test_id']}")
            c["test_name"] = names[c["test_id"]]
    if run.get("test_id"):
        t = store.get_test(project_id, run["test_id"])
        run["test_name"] = (t or {}).get("name")
        run["test_key"] = (t or {}).get("test_key")
    if run.get("environment_id"):
        e = store.get_environment(project_id, run["environment_id"])
        run["environment_name"] = (e or {}).get("name")
        run["application_type"] = (e or {}).get("application_type")
    if run.get("suite_id"):
        s = store.get_suite(project_id, run["suite_id"])
        run["suite_name"] = (s or {}).get("name")
    return run


def test_health(project_id: int, test_id: int) -> dict:
    runs = [r for r in store.list_runs(project_id, limit=20, test_id=test_id) if r["status"] in store.TERMINAL_RUN_STATES]
    seq = [r["status"] for r in runs]
    flips = sum(1 for a, b in zip(seq, seq[1:]) if (a == "PASSED") != (b == "PASSED"))
    v = store.get_version(project_id, test_id)
    return {"recent": seq[:10], "last_status": seq[0] if seq else None,
            "pass_rate": round(seq.count("PASSED") / len(seq), 3) if seq else None,
            "flaky": len(seq) >= 4 and flips >= 2, "assertions": assertion_count((v or {}).get("definition") or {},
                                                                               adapters.all_action_meta())}


def new_step(action: str, **kw) -> dict:
    n = {"id": new_node_id(), "type": "step", "action": action}
    n.update(kw)
    return n
