"""Studio agents over the shared test model and repository.

Every agent here is deterministic and evidence-based: its output cites the run
step, object, test or source line it came from, and says ``generated_by``. The
LLM-backed path is limited to discovery (discovery.extract_processes_ai), where
every claim is verified against a verbatim source quote. Nothing in this module
changes an approved asset: proposals (healing, test variants, regression
packs) become drafts or PROPOSED records for a person to accept.

Agents:
  failure_rca                 Failure RCA Agent
  regression_selection        Regression Selection Agent
  impact_analysis             Impact Analysis Agent
  coverage_advisor            Test Coverage and Quality Advisor
  design_variants             Test Design Agent (negative / boundary drafts)
  parameterise                Automation Builder Agent (literals -> data set)
  locator_report              Locator Intelligence Agent
  apply_healing               Self-Healing Assistant (approve -> new object version)
  (discovery.py)              Test Discovery Agent, Process Flow Generation Agent
"""
from __future__ import annotations

import copy
import re
from typing import Dict, List, Optional

from core.automation_studio import adapters, store
from core.automation_studio.locators import fragility, text_similarity
from core.automation_studio.model import (action_meta, assertion_count, iter_nodes, looks_like_password_target,
                                          new_node_id, referenced_components, referenced_objects)

# ── Failure RCA ──────────────────────────────────────────────────────────────

_CATEGORIES = [
    ("ACCESS_REVOKED", r"no longer has access|access was revoked", "Project access changed",
     "The run stopped because the person who started it lost access to the project.",
     "Ask a project owner to restore access, then run again."),
    ("API_STATUS", r"api returned an error status|api response did not", "The API answered differently",
     "An API step got an error status, or the response did not hold the expected value.",
     "Open the step's request and response. If the service is right, update the check; otherwise log a defect."),
    ("INTEGRATION_WAIT", r"did not complete in time|condition was not met after", "The integration did not finish in time",
     "A 'wait until' step kept checking but the expected result never arrived within its time limit.",
     "Check the integration or scheduled process itself; if it is normally slower, raise the wait's time limit."),
    ("WINDOW", r"no window named|new window did not open|window .* is closed", "A window or tab was not there",
     "The test expected another window or tab that did not open, or was already closed.",
     "Check the step that opens the window; if the application now opens it differently, record that part again."),
    ("CONNECTION", r"connection problem|net::err_", "The application could not be reached",
     "The runner could not connect to the environment, so the test never got as far as its own steps. This is a "
     "network or availability problem, not a sign-in or test failure.",
     "Run the connection check in Environments; check the URL, that the application is up, and the runner's network path."),
    ("SIGN_IN", r"sign-in problem|no stored test credentials|sign-in field", "Sign-in problem",
     "QAVA could not sign in to the environment.",
     "Check the environment's test user and password in Environments, and that the account has no MFA prompt."),
    ("HOST_BLOCKED", r"not an approved host|was blocked", "Navigation left the approved environment",
     "The application tried to open a host outside this environment's approved list.",
     "If the host is legitimate (for example an identity provider), add it to the environment's approved hosts."),
    ("AMBIGUOUS", r"ambiguous", "More than one matching element",
     "The recorded locator matched several visible elements, and QAVA does not guess between them.",
     "Open Object Repository › Locator suggestions and pick the element the test means. Each choice is shown with "
     "the row or section it sits in."),
    ("NOT_FOUND", r"not found with any recorded locator|no locator recorded", "Element not found",
     "None of the recorded ways of finding this element matched the page.",
     "Open the screenshot: if the page is right, review the healing suggestion; if it is the wrong page, check the step before."),
    ("CHECK_MISMATCH", r"did not (equal|contain|match)|did not match|disabled|still shown", "Verification failed",
     "The application showed a different value from the one the test expects.",
     "Compare expected and actual. If the application is right, update the expectation; otherwise log a defect."),
    ("DATA", r"variable '.*' has no value|secret '.*' is not defined|test data set", "Test data missing",
     "The step needed a variable, secret or data set that was not available.",
     "Define the missing value in Test Data, or map it in the component inputs."),
    ("TIMEOUT", r"timeout|timed out", "The application was too slow",
     "An action did not complete in time.",
     "Check the application's performance; if it is normally slow here, add a wait step or raise the step timeout."),
    ("RUNNER", r"runner (error|could not)|stopped responding|crash", "Runner problem",
     "The execution runner had a problem unrelated to the application.",
     "Check the runner in Environments › Runners and run again."),
]


def failure_rca(run: dict, steps: List[dict]) -> dict:
    if not run or run.get("status") in ("PASSED",):
        return {}
    if run.get("status") == "NOT_VERIFIED":
        return {"category": "NO_CHECKS", "title": "No verification in the test", "generated_by": "rules",
                "explanation": "Every step ran, but no verification step passed, so QAVA cannot say the business "
                               "outcome was achieved.",
                "recommendation": "Add at least one verification after the last data-changing step (for example the "
                                  "confirmation message or the record's status).", "confidence": 0.99, "evidence": []}
    bad = next((s for s in steps if s["status"] in ("FAILED", "BLOCKED")), None)
    text = " ".join([(bad or {}).get("message", ""), run.get("verdict_reason", "")]).casefold()
    for key, pat, title, expl, rec in _CATEGORIES:
        if re.search(pat, text, re.I):
            break
    else:
        key, title, expl, rec = ("UNKNOWN", "Unclassified failure", "The failure did not match a known pattern.",
                                 "Open the step's screenshot and log for details.")
    history = _history(run, bad)
    ev = []
    if bad:
        ev.append({"type": "step", "path": bad.get("path"), "message": bad.get("message"),
                   "expected": bad.get("expected"), "actual": bad.get("actual"), "screenshot": bad.get("screenshot")})
    healing = [h for h in store.list_healing(run["project_id"], "PROPOSED") if h.get("run_id") == run["id"]]
    return {"category": key, "title": title, "explanation": expl, "recommendation": rec, "generated_by": "rules",
            "confidence": 0.85 if key != "UNKNOWN" else 0.3, "failed_step": (bad or {}).get("path"),
            "mutating_step": bool((bad or {}).get("mutating")), "history": history,
            "healing_proposals": [h["id"] for h in healing], "evidence": ev}


def _history(run: dict, bad: Optional[dict]) -> dict:
    if not run.get("test_id"):
        return {}
    prev = [r for r in store.list_runs(run["project_id"], limit=15, test_id=run["test_id"])
            if r["id"] != run["id"] and r["status"] in store.TERMINAL_RUN_STATES]
    seq = [r["status"] for r in prev]
    note = ""
    if seq and seq[0] == "PASSED":
        note = f"This test passed on its previous run (#{prev[0]['id']}); something changed since then."
    elif len(seq) >= 3 and seq.count("PASSED") and seq.count("FAILED"):
        note = "This test alternates between passing and failing: likely flaky (timing or shared data)."
    elif seq and all(s != "PASSED" for s in seq[:3]):
        note = "This test has not passed in its recent runs."
    return {"previous": seq[:8], "note": note}


# ── Regression selection and impact ──────────────────────────────────────────

def _test_index(project_id: int) -> List[dict]:
    out = []
    for t in store.list_tests(project_id):
        v = store.get_version(project_id, t["id"])
        d = (v or {}).get("definition") or {}
        texts = [t["name"], t.get("description") or "", " ".join(t.get("tags") or [])]
        for n, _, _ in iter_nodes(d.get("nodes") or []):
            texts.append(str(n.get("description") or n.get("name") or ""))
            tgt = n.get("target") or {}
            texts.append(str(tgt.get("description") or ""))
        out.append({"test": t, "objects": referenced_objects(d), "components": referenced_components(d),
                    "text": " ".join(texts)})
    return out


def impact_analysis(project_id: int, object_ids: List[int] = (), component_ids: List[int] = (),
                    pages: List[str] = ()) -> dict:
    object_ids, component_ids = set(map(int, object_ids)), set(map(int, component_ids))
    if pages:
        for o in store.list_objects(project_id):
            if any(p.casefold() in (o["page"] or "").casefold() for p in pages if p):
                object_ids.add(o["id"])
    idx = _test_index(project_id)
    # components that use changed objects are themselves impacted (one level, then transitively)
    changed_components = set(component_ids)
    for _ in range(4):
        grew = False
        for e in idx:
            if e["test"]["kind"] == "component" and e["test"]["id"] not in changed_components and \
                    (set(e["objects"]) & object_ids or set(e["components"]) & changed_components):
                changed_components.add(e["test"]["id"]); grew = True
        if not grew:
            break
    impacted = []
    for e in idx:
        if e["test"]["kind"] != "test":
            continue
        why = []
        if set(e["objects"]) & object_ids:
            why.append(f"uses changed object(s) {sorted(set(e['objects']) & object_ids)}")
        if set(e["components"]) & changed_components:
            why.append(f"calls impacted component(s) {sorted(set(e['components']) & changed_components)}")
        if why:
            impacted.append({"test_id": e["test"]["id"], "test_key": e["test"]["test_key"], "name": e["test"]["name"],
                             "state": e["test"]["state"], "reasons": why})
    suites = []
    ids = {i["test_id"] for i in impacted}
    for s in store.list_suites(project_id):
        hit = [m["test_id"] for m in s.get("members") or [] if int(m["test_id"]) in ids]
        if hit:
            suites.append({"suite_id": s["id"], "name": s["name"], "impacted_tests": len(hit)})
    return {"changed_objects": sorted(object_ids), "impacted_components": sorted(changed_components),
            "impacted_tests": impacted, "impacted_suites": suites, "generated_by": "rules"}


def regression_selection(project_id: int, change_text: str = "", object_ids: List[int] = (),
                         component_ids: List[int] = (), limit: int = 50) -> dict:
    impact = impact_analysis(project_id, object_ids, component_ids)
    direct = {i["test_id"]: i for i in impact["impacted_tests"]}
    scored = []
    for e in _test_index(project_id):
        t = e["test"]
        if t["kind"] != "test" or t["state"] == "RETIRED":
            continue
        reasons, score = [], 0.0
        if t["id"] in direct:
            score += 1.0
            reasons += direct[t["id"]]["reasons"]
        if change_text:
            sim = text_similarity(change_text, e["text"])
            if sim > 0.05:
                score += min(0.8, sim * 3)
                reasons.append(f"wording overlaps the change description ({sim:.2f})")
        recent = [r["status"] for r in store.list_runs(project_id, limit=5, test_id=t["id"])]
        if recent and recent[0] in ("FAILED", "BLOCKED"):
            score += 0.2
            reasons.append("failed on its last run")
        if t.get("priority") == "HIGH":
            score += 0.15
            reasons.append("high-priority test")
        if score >= 0.25:
            scored.append({"test_id": t["id"], "test_key": t["test_key"], "name": t["name"], "score": round(score, 3),
                           "reasons": reasons, "approved": bool(t.get("approved_version"))})
    scored.sort(key=lambda x: -x["score"])
    return {"recommended": scored[:limit], "considered": sum(1 for e in _test_index(project_id)
                                                           if e["test"]["kind"] == "test"),
            "generated_by": "rules", "impact": impact}


# ── Coverage and quality advisor ─────────────────────────────────────────────

def coverage_advisor(project_id: int) -> dict:
    from core.automation_studio import discovery
    recs: List[dict] = []
    tests = store.list_tests(project_id, kind="test")
    meta = adapters.all_action_meta()
    for t in tests:
        v = store.get_version(project_id, t["id"])
        d = (v or {}).get("definition") or {}
        if t["state"] != "RETIRED" and assertion_count(d, meta) == 0:
            recs.append({"severity": "high", "type": "no_checks", "test_id": t["id"], "title": f"{t['test_key']} has no verification",
                         "detail": "Runs of this test can only be Not verified. Add a check of the business outcome."})
        mutating_last = None
        for n, _, p in iter_nodes(d.get("nodes") or []):
            if n.get("type") == "step":
                m = action_meta(n.get("action", ""), meta) or {}
                if n.get("mutating"):
                    mutating_last = p
                elif m.get("is_assertion"):
                    mutating_last = None
        if mutating_last:
            recs.append({"severity": "medium", "type": "unchecked_commit", "test_id": t["id"],
                         "title": f"{t['test_key']}: nothing is verified after step {mutating_last}",
                         "detail": "The last data-changing step is not followed by a verification."})
        runs = store.list_runs(project_id, limit=6, test_id=t["id"])
        if not runs and t.get("approved_version"):
            recs.append({"severity": "low", "type": "never_run", "test_id": t["id"],
                         "title": f"{t['test_key']} is approved but has never run", "detail": "Add it to a suite."})
        seq = [r["status"] for r in runs if r["status"] in store.TERMINAL_RUN_STATES]
        if len(seq) >= 4 and sum(1 for a, b in zip(seq, seq[1:]) if (a == "PASSED") != (b == "PASSED")) >= 2:
            recs.append({"severity": "medium", "type": "flaky", "test_id": t["id"],
                         "title": f"{t['test_key']} is flaky", "detail": "Its result keeps changing between runs."})
    for o in store.list_objects(project_id):
        f = fragility(o.get("candidates") or [])
        if f["level"] in ("FRAGILE", "BROKEN") or o.get("needs_review"):
            recs.append({"severity": "medium", "type": "fragile_object", "object_id": o["id"],
                         "title": f"Object '{o['name']}' is {f['level'].lower() if not o.get('needs_review') else 'flagged for review'}",
                         "detail": "; ".join(f["reasons"]) or "A fallback locator was needed in a recent run."})
    proc_cov = []
    for p in store.list_processes(project_id):
        cov = discovery.coverage_for_process(p, tests)
        proc_cov.append({"process_id": p["id"], "name": p["name"], "coverage": cov["coverage"], "gaps": len(cov["gaps"])})
        if cov["gaps"]:
            recs.append({"severity": "medium" if cov["coverage"] < 0.5 else "low", "type": "process_gap",
                         "process_id": p["id"], "title": f"{p['name']}: {len(cov['gaps'])} step(s) without a test",
                         "detail": ", ".join(g["step"][:50] for g in cov["gaps"][:3])})
    order = {"high": 0, "medium": 1, "low": 2}
    recs.sort(key=lambda r: order[r["severity"]])
    return {"recommendations": recs, "process_coverage": proc_cov, "generated_by": "rules"}


# ── Test design and parameterisation ─────────────────────────────────────────

def design_variants(definition: dict) -> List[dict]:
    """Draft variants for review. Expected error behaviour is unknown, so each
    negative variant ends with a placeholder the author must turn into a check."""
    out = []
    fills = [(n, p) for n, _, p in iter_nodes(definition.get("nodes") or [])
             if n.get("type") == "step" and n.get("action") == "fill" and not looks_like_password_target(n.get("target"))]
    for n, p in fills[:8]:
        name = (n.get("target") or {}).get("description") or n.get("description") or f"step {p}"
        for kind, value, label in (("negative", "", f"leave '{name}' empty"),
                                   ("boundary", "X" * 241, f"enter 241 characters in '{name}'")):
            d = copy.deepcopy(definition)
            for m, _, q in iter_nodes(d.get("nodes") or []):
                if m.get("id") == n.get("id"):
                    m["value"] = {"kind": "literal", "value": value}
            d["nodes"].append({"id": new_node_id(), "type": "comment", "todo": "verify",
                               "text": f"Add a check of how the application should respond when you {label}."})
            out.append({"kind": kind, "name": label, "definition": d})
    return out


def parameterise(definition: dict) -> dict:
    """Turn literal values typed into fields into variables + one data-set row."""
    d = copy.deepcopy(definition)
    columns, row, used = [], {}, set()
    for n, _, _ in iter_nodes(d.get("nodes") or []):
        if n.get("type") == "step" and n.get("action") in ("fill", "select") and \
                (n.get("value") or {}).get("kind") == "literal":
            base = re.sub(r"[^a-z0-9]+", "_", ((n.get("target") or {}).get("description") or n["action"]).casefold()).strip("_")
            base = (base or "value")[:40]
            if not re.match(r"[a-z_]", base):
                base = "v_" + base
            name, k = base, 2
            while name in used:
                name, k = f"{base}_{k}", k + 1
            used.add(name)
            columns.append(name)
            row[name] = n["value"].get("value", "")
            n["value"] = {"kind": "variable", "name": name}
    d.setdefault("parameters", [])
    known = {p["name"] for p in d["parameters"]}
    for c in columns:
        if c not in known:
            d["parameters"].append({"name": c, "default": row[c]})
    return {"definition": d, "columns": columns, "row": row}


# ── Locator intelligence and healing ─────────────────────────────────────────

def locator_report(project_id: int) -> List[dict]:
    used = store.objects_used_by(project_id)
    out = []
    for o in store.list_objects(project_id):
        f = fragility(o.get("candidates") or [])
        out.append({"object_id": o["id"], "name": o["name"], "page": o["page"], "level": f["level"], "score": f["score"],
                    "reasons": f["reasons"], "used_by": len(used.get(o["id"], [])), "needs_review": bool(o["needs_review"])})
    rank = {"BROKEN": 0, "FRAGILE": 1, "WATCH": 2, "STABLE": 3}
    out.sort(key=lambda r: (rank[r["level"]], -r["used_by"]))
    return out


def apply_healing(project_id: int, healing_id: int, user_id: int, option: Optional[int] = None) -> dict:
    """Accept a proposal: object targets get a new append-only object version;
    inline targets get a new DRAFT test version (approved versions stay as they
    were until someone approves the draft)."""
    h = store.get_healing(project_id, healing_id)
    if not h or h["status"] != "PROPOSED":
        raise ValueError("This suggestion is no longer open")
    proposed = h.get("proposed") or []
    if h.get("kind") == "pick_element":
        # A person chose one of the offered elements; only that anchored locator is used.
        opts = (h.get("evidence") or {}).get("options") or []
        if option is None or not (0 <= option < len(opts)):
            raise ValueError("Choose one of the offered elements")
        proposed = [opts[option]["candidate"]]
    current = h.get("current") or []
    merged = proposed + [c for c in current if c not in proposed]
    result: Dict = {"healing_id": healing_id}
    if h.get("object_id"):
        o = store.new_object_version(project_id, h["object_id"], user_id, merged,
                                     f"Accepted healing suggestion #{healing_id} ({h['kind']})")
        result["object"] = o
    elif h.get("test_id"):
        v = store.get_version(project_id, h["test_id"])
        d = copy.deepcopy(v["definition"])
        for n, _, _ in iter_nodes(d.get("nodes") or []):
            if n.get("id") == h["node_id"] and n.get("target"):
                n["target"]["candidates"] = merged
        result["new_version"] = store.add_version(project_id, h["test_id"], user_id, d,
                                                  f"Locator updated from healing suggestion #{healing_id}")
    store.decide_healing(project_id, healing_id, "ACCEPTED", user_id)
    return result
