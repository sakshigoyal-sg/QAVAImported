#!/usr/bin/env python3
"""Build a project's release assessment (Release Analysis page / Release Assurance
card) deterministically from the ingested Oracle change register. No LLM call,
no network, no invented change.

    python3 scripts/build_project_release_assessment.py --project-id 230 --release 26D
    python3 scripts/build_project_release_assessment.py --project-id 230 --release 26D --execute

Dry run is the default. ``--execute`` writes:
  * outputs/ReleaseImpact_<release>_<scope>_<timestamp>.json (same envelope as
    core/impact_output_builder.build_impact_json: ``meta`` + ``analysis``),
  * one completed ``impact_analysis`` row in ``job_history`` for the project,
  * data/project_presentation/<id>.json (release label, the job pointer and,
    when --config-workbook is given, a real config-review summary).
Re-running updates the same job row and output file (matched by the
``build_project_release_assessment`` marker in params_json); it never adds a
second row.

Where each field comes from
  REAL (register):  change ids, feature names, Oracle summaries, Oracle impact
                    class (``oi``) and enablement (``oe``), opt-in end release
                    (``ox``), AI flag, Redwood flag, integration/security
                    change kinds, testing priority and test objective, doc URLs,
                    Oracle's own enablement text (release_explorer detail files).
  REAL (project):   scope and mapped areas/integrations (feature_adoption
                    profile), existing test cases and their latest results
                    (the project's own knowledge-graph test cases and
                    test_execution_records).
  TEMPLATED:        every sentence that joins those fields, severity roll-up
                    rules, effort bands and action titles (rules are in the
                    functions below and stated in ``scope_provenance``).
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from collections import Counter, OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EXPLORER_DIR = ROOT / "data" / "release_explorer"
MARKER = "build_project_release_assessment"

# ── Scope: which register modules belong to which project module ──────────────
# Project areas come from data/feature_adoption/project_<id>.json. Country
# payrolls are limited to the one the profile names (UK); other countries'
# payroll, Global Payroll Interface (third-party payroll vendors), Procurement,
# Projects and the rest are out of this project's scope.
HCM, FIN = "HCM", "Financials"
SCOPE_MAP = [
    # (project module, pillar, profile area key, register modules, name filter)
    ("Payroll", HCM, "HCM::Payroll", ["Global Payroll", "Payroll for the United Kingdom"], "not_costing"),
    ("Payroll Costing", HCM, "HCM::Payroll Costing", ["Global Payroll"], "costing"),
    ("Absence Management", HCM, "HCM::Absence", ["Absence Management", "Absence Controlled Availability"], None),
    ("Document Records", HCM, "HCM::Document Records", ["Document Records"], None),
    ("Payables", FIN, "Finance::Payables", ["Payables Agent", "Payables Invoice Processing", "Touchless Payables"], None),
    ("Payments", FIN, "Finance::Payments", ["Payments Agent", "Payment Processing", "Virtual Card", "Manage Payment Configuration"], None),
    ("Cash Management", FIN, None, ["Cash Processing Agent", "Manage Cash Activities and Operations"], None),
    ("Expenses", FIN, "Finance::Expenses", ["Expenses Agent"], None),
    ("Revenue Management", FIN, "Finance::Revenue Management", ["Revenue Management"], None),
]
PILLAR_CODE = {HCM: "HCM", FIN: "ERP"}  # register ``p`` value that must be present

# Project test-case matching: the project's KG test cases carry a module label
# (e.g. "Global Human Resources", "General Ledger"). A test is a baseline for a
# project module when its module label is in the pillar family AND its name
# contains one of the keywords. Never an invented link: no match = no coverage.
TEST_FAMILY = {
    HCM: {"Global Human Resources", "HCM Common"},
    FIN: {"General Ledger", "Fixed Assets", "Advanced Financial Controls"},
}
TEST_KEYWORDS = {
    "Payroll": ["payroll"], "Payroll Costing": ["costing"], "Absence Management": ["absence", "leave"],
    "Document Records": ["document record"], "Payables": ["payable", "invoice"], "Payments": ["payment"],
    "Cash Management": ["cash", "bank"], "Expenses": ["expense"], "Revenue Management": ["revenue"],
}


# ── Register access ──────────────────────────────────────────────────────────

_BADGE_PREFIX = re.compile(r"^(?:(?:AI agent|Redwood Platform|Idea Lab)\s*)+")


def clean_summary(text: str) -> str:
    """Oracle's page badges ("AI agent", "Redwood Platform", "Idea Lab") are
    glued onto the start of some summaries by the text extraction; drop them."""
    return _BADGE_PREFIX.sub("", text or "").strip()


def load_register(release: str) -> List[dict]:
    """The release's register rows (Release Explorer dataset). Rows Oracle's
    advisory pages added that the register itself lacks (``nc``) are excluded:
    only real register change ids are referenced."""
    path = EXPLORER_DIR / release / "changes.json"
    rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
    out = []
    for r in rows:
        if not r.get("nc"):
            out.append(dict(r, s=clean_summary(r.get("s"))))
    return out


def load_details(release: str) -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for p in sorted((EXPLORER_DIR / release).glob("detail-*.json")):
        out.update(json.loads(p.read_text(encoding="utf-8")))
    return out


def sec_text(detail: Optional[dict], section: str, limit: int = 4) -> List[str]:
    """Oracle's own text for one section of a change page, as plain strings."""
    out: List[str] = []
    for item in ((detail or {}).get("sec", {}).get(section) or []):
        if not (isinstance(item, (list, tuple)) and len(item) == 2):
            continue
        kind, val = item
        if kind == "p" and isinstance(val, str):
            out.append(val.strip())
        elif kind == "ul" and isinstance(val, list):
            out.extend(str(v).strip() for v in val)
    return [t for t in out if t][:limit]


# ── Classification rules (all from the register's own fields) ────────────────

def impact_class(row: dict) -> str:
    """Oracle's impact class -> severity. Larger scale = High; Small scale or
    an Opt In = Medium; anything else = Low. Never raised on a guess."""
    oi = str(row.get("oi") or "").lower()
    oe = str(row.get("oe") or "")
    if "larger" in oi or oi.startswith("large"):
        return "High"
    if "small" in oi or oe.startswith("Opt In"):
        return "Medium"
    return "Low"


_SEV_ORDER = {"Low": 0, "Medium": 1, "High": 2, "Critical": 3}


def _max_sev(sevs) -> str:
    return max(sevs, key=lambda s: _SEV_ORDER[s])


def is_opt_in(row: dict) -> bool:
    return str(row.get("oe") or "").startswith("Opt In")


def change_type(row: dict) -> str:
    t = str(row.get("t") or "")
    if t == "new_functionality":
        return "new"
    if t == "deprecation_removal":
        return "removed"
    return "enhanced"


def priority_of(row: dict) -> str:
    return {"high": "P1", "medium": "P2"}.get(str(row.get("tp") or ""), "P3")


def effort_of(rows: List[dict]) -> str:
    """Effort band: Medium when any change is Larger scale or an Opt In (a
    decision plus validation), else Low. Implementation guidance, not Oracle's."""
    return "Medium" if any(impact_class(r) == "High" or is_opt_in(r) for r in rows) else "Low"


def _select(register: List[dict], module: str, pillar: str, modules: List[str], flt: Optional[str]) -> List[dict]:
    rows = [r for r in register if r["m"] in modules and PILLAR_CODE[pillar] in (r.get("p") or [])]
    if flt == "costing":
        rows = [r for r in rows if "costing" in r["n"].lower()]
    elif flt == "not_costing":
        rows = [r for r in rows if "costing" not in r["n"].lower()]
    return sorted(rows, key=lambda r: (-_SEV_ORDER[impact_class(r)], r["id"]))


def _cite(row: dict) -> str:
    return row.get("u") or ""


def _names(rows: List[dict], n: int = 6) -> List[str]:
    return [r["n"] for r in rows[:n]]


def _plural(n: int, one: str, many: Optional[str] = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


# ── Project test coverage ────────────────────────────────────────────────────

def collect_project_tests(project_id: int, db_path: Optional[str] = None) -> List[dict]:
    """The project's own KG test cases with their latest recorded result."""
    if db_path is None:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        import core.database as _d
        db_path = _d.DB_PATH
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        latest: Dict[str, str] = {}
        for r in con.execute("SELECT tc_id, result FROM test_execution_records WHERE project_id=? ORDER BY executed_at",
                             (project_id,)):
            latest[r["tc_id"]] = r["result"]
        tests = []
        for r in con.execute("SELECT name, props_json FROM kg_entities WHERE project_id=? AND type='test_case' ORDER BY name",
                             (str(project_id),)):
            props = json.loads(r["props_json"] or "{}")
            if props.get("tc_id"):
                tests.append({"tc_id": props["tc_id"], "name": r["name"], "module": props.get("module") or "",
                              "latest_result": {"pass": "Passed", "fail": "Failed"}.get(latest.get(props["tc_id"]), "Not run")})
        return sorted(tests, key=lambda t: t["tc_id"])
    finally:
        con.close()


def baseline_tests(module: str, pillar: str, tests: List[dict]) -> List[dict]:
    kws = TEST_KEYWORDS.get(module, [])
    fam = TEST_FAMILY[pillar]
    return [t for t in tests if t["module"] in fam and any(k in t["name"].lower() for k in kws)]


# ── Section builders ─────────────────────────────────────────────────────────

def _module_entry(module: str, pillar: str, rows: List[dict], release: str) -> dict:
    sevs = [impact_class(r) for r in rows]
    sev = _max_sev(sevs)
    n_large, n_small = sevs.count("High"), sum(1 for r in rows if "small" in str(r.get("oi")).lower())
    n_opt = sum(is_opt_in(r) for r in rows)
    n_ai = sum(1 for r in rows if r.get("ai"))
    n_setup = sum(1 for r in rows if "Setup" in str(r.get("oe")))
    n_rw = sum(1 for r in rows if r.get("rw"))
    parts = ["", f"{n_opt} Opt In", f"{n_setup} need setup"]
    if sev == "High":
        just = (f"Rated High because the register classes {n_large} of {len(rows)} changes as Larger scale "
                f"({'; '.join(r['n'] for r in rows if impact_class(r) == 'High')}). " + "; ".join(parts[1:]) + ".")
    elif sev == "Medium":
        why = "Small scale" if n_small else "Opt In"
        just = (f"Rated Medium: the register's highest class here is {why}, with no Larger scale change. "
                + "; ".join(parts[1:]) + ".")
    else:
        just = (f"Rated Low: no change is classed Larger or Small scale and none is an Opt In. "
                f"{n_setup} of {len(rows)} need setup.")
    enab = sorted({str(r.get("oe")) for r in rows if r.get("oe") not in (None, "", "None", "Not stated")})
    kinds = Counter(change_type(r) for r in rows)
    desc = (f"{_plural(len(rows), 'Oracle ' + release + ' change')} for {module}"
            + (f", {n_ai} of them AI capabilities" if n_ai else "")
            + ": " + "; ".join(_names(rows, 5)) + (f"; and {len(rows) - 5} more" if len(rows) > 5 else "") + ".")
    reg_risk = [r for r in rows if str(r.get("rr")) in ("medium", "high")]
    return OrderedDict([
        ("module_name", module), ("pillar", pillar), ("severity", sev),
        ("change_ids", [r["id"] for r in rows]),
        ("source_citation", _cite(rows[0])),
        ("severity_justification", just),
        ("impact_description", desc),
        ("key_changes", _names(rows)), ("affected_features", _names(rows)),
        ("strategic_impact", sev), ("transaction_impact", None), ("financial_impact", None),
        ("ui_impact", "Medium" if n_rw else "Low"),
        ("integration_impact", any(str(r.get("ig")) in ("new", "changed") for r in rows)),
        ("ai_impact", n_ai > 0),
        ("regression_risk", bool(reg_risk)),
        ("regression_risk_reason",
         ("The register rates regression risk Medium or High for: " + "; ".join(_names(reg_risk, 4)) + ".") if reg_risk else
         "The register does not rate regression risk above Low for these changes."),
        ("action_required",
         "Review each change's Oracle readiness note"
         + ("; decide on the Opt In" + ("s" if n_opt > 1 else "") if n_opt else "")
         + ("; complete the setup Oracle lists" if n_setup else "") + "."),
        ("enablement_type", " / ".join(enab) if enab else "Not stated"),
        ("opt_in_required", n_opt > 0),
        ("effort_estimate", effort_of(rows)),
        ("navigation_path", None),
        ("citation_tier", "SUPPORTED"),
        ("change_type", "new" if kinds.get("new") and not kinds.get("enhanced") else "enhanced"),
    ])


def _configurations(by_module: Dict[str, List[dict]], pillar_of: Dict[str, str], details: Dict[str, dict]) -> List[dict]:
    out = []
    for module, rows in by_module.items():
        for r in rows:
            if not (is_opt_in(r) or str(r.get("se")) in ("new_role_or_privilege", "changed_role_or_privilege", "data_access")):
                continue
            enable = sec_text(details.get(r["id"]), "enable", 2)
            out.append(OrderedDict([
                ("config_area", r["n"]), ("severity", impact_class(r)), ("strategic_impact", impact_class(r)),
                ("description", r["s"]),
                ("action_required", ("Decide whether to opt in. " if is_opt_in(r) else "")
                 + ("Review the new or changed security roles Oracle lists. " if r.get("se") else "")
                 + "Oracle's enablement note: " + " ".join(enable) if enable else
                 ("Decide whether to opt in. " if is_opt_in(r) else "") + "Review the security roles Oracle lists."),
                ("module", module), ("opt_in_required", is_opt_in(r)), ("navigation_path", None),
                ("source_citation", _cite(r)),
                ("severity_justification", f"Oracle enablement: {r.get('oe')}; impact class: {r.get('oi')}"
                 + (f"; security change: {r.get('se')}" if r.get("se") else "") + "."),
                ("key_changes", [r["n"]]), ("impact_description", r["s"]), ("citation_tier", "SUPPORTED"),
            ]))
    return out


def _integrations(by_module: Dict[str, List[dict]], profile_areas: dict, area_of: Dict[str, Optional[str]]) -> List[dict]:
    out = []
    for module, rows in by_module.items():
        known = (profile_areas.get(area_of.get(module) or "", {}) or {}).get("integrations") or []
        for r in rows:
            if str(r.get("ig")) not in ("new", "changed", "deprecated_removed"):
                continue
            out.append(OrderedDict([
                ("integration_name", r["n"]), ("severity", impact_class(r)),
                ("change_type", {"new": "New", "changed": "Changed", "deprecated_removed": "Deprecated or removed"}[r["ig"]]),
                ("strategic_impact", impact_class(r)), ("description", r["s"]),
                ("recommended_action", "Check the integration Oracle names against the project's known integrations for this area."
                 + (" Known here: " + "; ".join(known) + "." if known else "")),
                ("module", module), ("affected_systems", list(known)),
                ("regression_risk", str(r.get("rr")) in ("medium", "high")),
                ("source_citation", _cite(r)), ("citation_tier", "SUPPORTED"),
            ]))
    return out


def _regression(by_module, pillar_of, tests, details) -> List[dict]:
    out = []
    for module, rows in by_module.items():
        base = baseline_tests(module, pillar_of[module], tests)
        for r in rows:
            if not (str(r.get("tp")) in ("high", "medium") or r.get("ai") or is_opt_in(r) or impact_class(r) == "High"):
                continue
            cov = [OrderedDict([("tc_id", t["tc_id"]), ("name", t["name"]), ("latest_result", t["latest_result"]),
                                ("relevance", "Baseline: exercises the underlying process, not the new capability")])
                   for t in base[:3]]
            scen = [r["to"]] if r.get("to") else []
            out.append(OrderedDict([
                ("area", f"{module} > {r['n']}"), ("priority", priority_of(r)), ("rationale", r["s"]),
                ("test_scope", r.get("to") or "Not stated in the register."),
                ("test_scenarios", scen), ("source_citation", _cite(r)), ("module", module),
                ("linked_finding", module), ("estimated_cycles", "1 cycle"),
                ("existing_coverage", cov),
                ("coverage_status", "Baseline process covered; new-capability scenarios not covered" if cov
                 else "No existing project test for this process"),
                ("citation_tier", "SUPPORTED"),
            ]))
    return sorted(out, key=lambda a: (a["priority"], a["area"]))


def _actions(modules: List[dict], by_module, release: str) -> List[dict]:
    out = []
    n = 0
    for m in modules:
        rows = by_module[m["module_name"]]
        top = rows[0]
        role = "Oracle Functional Consultant — " + ("HCM" if m["pillar"] == HCM else "Financials")
        high = [r for r in rows if impact_class(r) == "High"]
        done = set()
        for r in (high or rows[:1]):
            done.add(r["id"])
            n += 1
            out.append(OrderedDict([
                ("action_id", f"RA-{n:03d}"),
                ("title", f"Review {r['n']}"),
                ("priority", "Immediate" if impact_class(r) == "High" else "Before go-live"),
                ("category", "Configuration" if "Setup" in str(r.get("oe")) or is_opt_in(r) else "Review"),
                ("description", r["s"]), ("owner_role", role), ("effort", effort_of([r])),
                ("due_before_go_live", True), ("dependencies", []), ("linked_finding", m["module_name"]),
                ("source_citation", _cite(r)),
                ("how_to_verify", r.get("to") or "Read Oracle's readiness note and confirm the behaviour in the test environment."),
                ("citation_tier", "SUPPORTED"),
            ]))
        for r in rows:
            if is_opt_in(r) and r["id"] not in done:
                ox = r.get("ox")
                n += 1
                out.append(OrderedDict([
                    ("action_id", f"RA-{n:03d}"), ("title", f"Decide on Opt In: {r['n']}"),
                    ("priority", f"Before {ox}" if ox else "Before go-live"), ("category", "Configuration"),
                    ("description", r["s"]), ("owner_role", role), ("effort", "Medium"),
                    ("due_before_go_live", True), ("dependencies", []), ("linked_finding", m["module_name"]),
                    ("source_citation", _cite(r)),
                    ("how_to_verify", r.get("to") or "Confirm the behaviour after opting in, in the test environment."),
                    ("citation_tier", "SUPPORTED"),
                ]))
    return out


def _ai(by_module, details) -> List[dict]:
    out = []
    for module, rows in by_module.items():
        for r in rows:
            if not r.get("ai"):
                continue
            d = details.get(r["id"])
            access = sec_text(d, "access", 1)
            out.append(OrderedDict([
                ("agent_name", r["n"]), ("module", module), ("description", r["s"]),
                ("enablement", r.get("oe") or "Not stated"),
                ("config_required", (r.get("oe") or "Not stated") + ("; security: " + r["se"].replace("_", " ") if r.get("se") else "")),
                ("source_citation", _cite(r)), ("business_benefit", r["s"]),
                ("how_to_enable", sec_text(d, "enable", 3) or ["Oracle's readiness note gives no enablement steps."]),
                ("access_role", access[0] if access else "Not stated in Oracle's note."),
                ("citation_tier", "SUPPORTED"),
            ]))
    return out


def _redwood(by_module, details) -> List[dict]:
    out = []
    for module, rows in by_module.items():
        for r in rows:
            if not r.get("rw"):
                continue
            d = details.get(r["id"])
            ov = " ".join(sec_text(d, "overview", 6))
            m = re.search(r"(You can access [^.]*\.|Navigat[^.]*\.)", ov)
            out.append(OrderedDict([
                ("feature", r["n"]), ("module", module),
                ("ui_change_type", "Redwood user experience (per Oracle's register flag)"),
                ("navigation_change", m.group(1) if m else None),
                ("impacted_roles", []), ("training_required", None), ("productivity_impact", None),
                ("source_citation", _cite(r)), ("replaces", None),
                ("enable_steps", sec_text(d, "enable", 5)), ("citation_tier", "SUPPORTED"),
            ]))
    return out


def _opt_in(by_module, details) -> List[dict]:
    out = []
    for module, rows in by_module.items():
        for r in rows:
            if not is_opt_in(r):
                continue
            ox = r.get("ox")
            out.append(OrderedDict([
                ("feature", r["n"]), ("module", module),
                ("opt_in_ends", f"Opt In ends with Update {ox}" if ox else None),
                ("opt_in_ends_note", None if ox else "Oracle states no end date for this opt-in."),
                ("effort", effort_of([r])),
                ("business_impact", f"Oracle enablement: {r['oe']}; impact class: {r.get('oi')}. {r['s']}"),
                ("action_required", "Decide whether to opt in" + (f" before Update {ox}" if ox else "")
                 + " and run the test objective the register lists."),
                ("source_citation", _cite(r)), ("citation_tier", "SUPPORTED"),
            ]))
    return out


def _coverage_gaps(modules: List[dict], by_module, pillar_of, tests, profile_areas, area_of) -> List[dict]:
    out = []
    for m in modules:
        name = m["module_name"]
        base = baseline_tests(name, pillar_of[name], tests)
        if base:
            out.append(OrderedDict([
                ("canonical_module", name), ("pillar", m["pillar"]), ("status", "Baseline covered, new capability not"),
                ("reason", f"{len(base)} existing project tests exercise the underlying {name} process; none targets the "
                           f"{len(by_module[name])} new 26D change(s)."),
                ("recommendation", f"Re-run these tests in the 26D pre-release run and add scenarios for the new {name} changes."),
                ("risk", "Medium — baseline only")]))
        else:
            out.append(OrderedDict([
                ("canonical_module", name), ("pillar", m["pillar"]), ("status", "No project tests"),
                ("reason", f"The project has no test case for {name}, and Oracle 26D has {len(by_module[name])} change(s) for it."),
                ("recommendation", f"Build baseline {name} tests before relying on a 26D regression result for this area."),
                ("risk", f"{m['severity']} — no existing regression coverage")]))
    impacted = {m["module_name"] for m in modules}
    for area, v in profile_areas.items():
        label = area.split("::", 1)[1]
        mod = next((s[0] for s in SCOPE_MAP if s[2] == area), None)
        if mod and mod not in impacted:
            out.append(OrderedDict([
                ("canonical_module", label), ("pillar", HCM if area.startswith("HCM") else FIN),
                ("status", "No 26D change in scope"),
                ("reason", f"No 26D change in the register maps to the project's {label} area (UK payroll for payroll areas)."),
                ("recommendation", f"Confirm in Oracle's readiness notes if the {label} configuration uses a country or product not covered here."),
                ("risk", "Low — no change identified")]))
        elif not mod:
            out.append(OrderedDict([
                ("canonical_module", label), ("pillar", HCM if area.startswith("HCM") else FIN),
                ("status", "No 26D change in scope"),
                ("reason", f"The project maps {label}, but no 26D register change is assigned to it by this assessment's scope."),
                ("recommendation", "Review Oracle's readiness notes manually if the project uses it."),
                ("risk", "Unknown — treat as Medium until validated")]))
    return out


# ── Whole analysis ───────────────────────────────────────────────────────────

def build_analysis(project: dict, release: str, register: List[dict], details: Dict[str, dict],
                   tests: List[dict], profile: dict, as_of: Optional[str] = None) -> dict:
    as_of = as_of or datetime.now().strftime("%Y-%m-%d")
    by_module: "OrderedDict[str, List[dict]]" = OrderedDict()
    pillar_of: Dict[str, str] = {}
    area_of: Dict[str, Optional[str]] = {}
    for module, pillar, area, mods, flt in SCOPE_MAP:
        rows = _select(register, module, pillar, mods, flt)
        if rows:
            by_module[module], pillar_of[module], area_of[module] = rows, pillar, area
    modules = [_module_entry(m, pillar_of[m], rows, release) for m, rows in by_module.items()]
    modules.sort(key=lambda m: (-_SEV_ORDER[m["severity"]], m["pillar"] != HCM, m["module_name"]))

    configs = _configurations(by_module, pillar_of, details)
    integrations = _integrations(by_module, profile.get("areas", {}), area_of)
    regression = _regression(by_module, pillar_of, tests, details)
    actions = _actions(modules, by_module, release)
    ai = _ai(by_module, details)
    redwood = _redwood(by_module, details)
    opt = _opt_in(by_module, details)
    gaps = _coverage_gaps(modules, by_module, pillar_of, tests, profile.get("areas", {}), area_of)
    deprecated = [OrderedDict([("feature_name", r["n"]), ("module", m), ("deprecation_type", "Deprecated or removed"),
                               ("description", r["s"]), ("deadline", None), ("replacement", None),
                               ("source_citation", _cite(r)), ("citation_tier", "SUPPORTED")])
                  for m, rows in by_module.items() for r in rows if change_type(r) == "removed"]

    all_rows = [r for rows in by_module.values() for r in rows]
    n_high = sum(m["severity"] == "High" for m in modules)
    n_med = sum(m["severity"] == "Medium" for m in modules)
    n_low = sum(m["severity"] == "Low" for m in modules)
    overall = "High" if n_high >= 2 else ("Medium" if (n_high == 1 or n_med) else "Low")
    hcm_n = sum(1 for m in modules if m["pillar"] == HCM)
    n_hcm_rows = sum(len(by_module[m["module_name"]]) for m in modules if m["pillar"] == HCM)
    n_fin_rows = len(all_rows) - n_hcm_rows
    high_names = [m["module_name"] for m in modules if m["severity"] == "High"]
    n_ai = len(ai)
    without_tests = [g for g in gaps if g["status"] == "No project tests"]

    exec_summary = (
        f"Oracle {release} brings {len(all_rows)} Oracle changes into this project's scope across {len(modules)} modules: "
        f"{n_hcm_rows} in {hcm_n} HCM modules and {n_fin_rows} in {len(modules) - hcm_n} Financials modules; {n_ai} are AI capabilities. "
        + (f"{' and '.join(high_names)} {'is' if len(high_names) == 1 else 'are'} rated High because the register classes at least one of "
           f"{'its' if len(high_names) == 1 else 'their'} changes as Larger scale. " if high_names else "")
        + f"{n_med} module{'s are' if n_med != 1 else ' is'} Medium and {n_low} {'is' if n_low == 1 else 'are'} Low. "
        f"{len(opt)} change{'s are' if len(opt) != 1 else ' is'} Opt In, {len(redwood)} carry the Redwood flag, "
        f"{len(integrations)} {'is an integration change' if len(integrations) == 1 else 'are integration changes'}, and "
        f"{len(deprecated)} deprecation{'s apply' if len(deprecated) != 1 else ' applies'}. "
        f"{len(without_tests)} of {len(modules)} modules have no existing project test"
        + (": " + ", ".join(g["canonical_module"] for g in without_tests) if without_tests else "") + ". "
        "Severity follows Oracle's own impact class per change (Larger scale = High, Small scale or Opt In = Medium, otherwise Low); "
        "a module takes its highest change."
    )
    doc_summary = (
        f"HCM and Financials impact of Oracle {release} for {project['name']} (client {project['client_name']}): "
        + ", ".join(m["module_name"] for m in modules)
        + ". Built from the portal's ingested change register (real change ids and Oracle Readiness citations); "
          "UK is the only country payroll included (the project profile names UK payroll), and SCM, Procurement, Projects, "
          "Industries and Platform content is excluded."
    )
    stats = OrderedDict([
        ("total_impacted_modules", len(modules)), ("critical_count", 0), ("high_severity_count", n_high),
        ("medium_severity_count", n_med), ("low_severity_count", n_low),
        ("total_regression_areas", len(regression)), ("total_actions", len(actions)),
        ("breaking_changes", 0), ("deprecated_items", len(deprecated)), ("ai_capabilities_count", n_ai),
        ("opt_in_required_count", len(opt)), ("redwood_changes_count", len(redwood)),
        ("knowledge_grounded", True), ("overall_risk", overall), ("release_version", release),
        ("coverage_gaps", len(gaps)), ("impacted_integrations_count", len(integrations)),
        ("impacted_configurations_count", len(configs)),
        ("regression_areas_without_project_tests", sum(1 for a in regression if not a["existing_coverage"])),
        ("changes_referenced", len(all_rows)),
    ])
    stats["executive_summary"] = exec_summary
    cited = {r["id"] for r in all_rows if r.get("u")}
    return OrderedDict([
        ("release_version", release), ("analysis_date", as_of), ("document_summary", doc_summary),
        ("overall_risk", overall), ("executive_summary", exec_summary),
        ("impacted_modules", modules), ("impacted_configurations", configs), ("impacted_integrations", integrations),
        ("regression_test_areas", regression), ("recommended_actions", actions), ("ai_capabilities", ai),
        ("deprecated_features", deprecated), ("coverage_gaps", gaps), ("redwood_impacts", redwood),
        ("opt_in_tracker", opt),
        ("client_context", f"{project['name']} — {project['client_name']}"),
        ("citations_grounded_count", len(cited)), ("citation_tier_summary", {"SUPPORTED": len(cited)}),
        ("risk_score", None), ("stats", stats), ("validation_summary", None),
        ("scope_provenance", OrderedDict([
            ("project_selected_modules", list(project.get("modules_scope") or [])),
            ("derived_from", f"Built deterministically (no LLM) from the ingested Oracle {release} change register "
                             f"(release_features / data/release_explorer/{release}) for the HCM and Financials modules in this "
                             "project's scope. Every change id, summary, opt-in end release and Oracle Readiness citation is "
                             "taken from the register. Sentences are templated from those fields; severity, effort bands and "
                             "action titles follow fixed rules in scripts/build_project_release_assessment.py. "
                             "Existing-coverage lists are this project's own test cases matched by module family and name keyword."),
            ("scope_rules", {m: [s[3] for s in SCOPE_MAP if s[0] == m][0] for m in by_module}),
        ])),
    ])


# ── Persistence ──────────────────────────────────────────────────────────────

def _scope_file_part(project: dict) -> str:
    return "HCM_Financials"


def write_outputs(project_id: int, project: dict, release: str, analysis: dict, user_id: int, db_path: str,
                  out_dir: Path) -> dict:
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        existing = None
        for r in con.execute("SELECT * FROM job_history WHERE project_id=? AND job_type='impact_analysis' ORDER BY created_at DESC",
                             (project_id,)):
            try:
                p = json.loads(r["params_json"] or "{}")
            except ValueError:
                continue
            if p.get("built_by") == MARKER and p.get("oracle_release") == release:
                existing = r
                break
        now = time.time()
        if existing and existing["output_json_path"]:
            path = Path(existing["output_json_path"])
        else:
            path = out_dir / f"ReleaseImpact_{release}_{_scope_file_part(project)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        envelope = {"meta": OrderedDict([
            ("generated_by", "QAVA"), ("generated_by_company", "InfoBeans Technologies"),
            ("generated_at", datetime.now().strftime("%Y-%m-%dT%H:%M:%S")), ("oracle_release", release),
            ("module_focus", "HCM and Financials"), ("provider", "n/a"), ("model", "n/a"),
            ("elapsed_seconds", 0), ("version", "v1")]), "analysis": analysis}
        out_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(envelope, indent=2, ensure_ascii=False), encoding="utf-8")
        st = analysis["stats"]
        message = (f"Complete! {st['total_impacted_modules']} modules, {st['high_severity_count']} high-severity, "
                   f"{st['ai_capabilities_count']} AI capabilities identified (Oracle {release}, HCM and Financials scope).")
        params = {"oracle_release": release, "module": "HCM and Financials", "provider": "n/a", "model": "n/a",
                  "scope_provenance": analysis["scope_provenance"], "user_id": user_id, "project_id": project_id,
                  "note": f"Built directly from the ingested Oracle {release} change register.", "built_by": MARKER}
        if existing:
            job_id = existing["job_id"]
            con.execute("UPDATE job_history SET message=?, params_json=?, stats_json=?, output_json_path=?, completed_at=?, "
                        "status='complete', progress=100, error=NULL WHERE job_id=?",
                        (message, json.dumps(params), json.dumps(st), str(path), now, job_id))
        else:
            job_id = str(uuid.uuid4())
            con.execute("INSERT INTO job_history (job_id, user_id, job_type, status, progress, message, error, created_at, "
                        "completed_at, params_json, stats_json, output_excel_path, output_json_path, output_word_path, "
                        "output_pdf_path, project_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (job_id, user_id, "impact_analysis", "complete", 100, message, None, now, now,
                         json.dumps(params), json.dumps(st), None, str(path), None, None, project_id))
        con.commit()
        return {"job_id": job_id, "path": str(path), "message": message, "updated_existing": bool(existing)}
    finally:
        con.close()


def run_config_review(workbook: Path, release: str, project_id: int) -> Optional[dict]:
    """The same deterministic ConfigWorkbookReviewer steps the review route runs
    (parse, completeness, release impact, project scoping). No LLM."""
    from agent.config_workbook_reviewer import ConfigWorkbookReviewer
    rv = ConfigWorkbookReviewer()
    data = rv.parse_workbook(str(workbook))
    if not data.get("success"):
        print("Config review: parse failed:", data.get("error"))
        return None
    data["oracle_release"] = release
    validation = rv.validate_completeness(data)
    impact = rv.analyze_release_impact(data, "")
    impact["oracle_release"] = release
    from core.config_review_scope import project_module_labels, scope_impact
    labels = project_module_labels(project_id)
    if labels:
        impact = scope_impact(impact, labels)
    return {
        "completeness_score": validation.get("completeness_score"),
        "missing_fields_count": len(validation.get("missing_mandatory_fields", [])),
        "high_risk_tbd_count": len(validation.get("high_risk_tbd_items", [])),
        "overall_risk": (impact.get("overall_risk") or impact.get("overall_risk_level", "")).title(),
        "module": data.get("module_detected"), "oracle_release": data.get("oracle_release"),
        "filename": workbook.name, "reviewed_at": time.time(),
    }


def _load_project(project_id: int) -> dict:
    import asyncio
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    import core.database as _d
    p = asyncio.run(_d.get_project_by_id(project_id))
    if not p:
        raise SystemExit(f"Project {project_id} not found.")
    return p


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--project-id", type=int, required=True)
    ap.add_argument("--release", required=True)
    ap.add_argument("--execute", action="store_true", help="write the output file, job row and presentation config")
    ap.add_argument("--config-workbook", help="run the deterministic config review on this workbook and store its summary")
    ap.add_argument("--release-label", help="presentation release label (default 'Oracle <release> Quarterly Update')")
    args = ap.parse_args()

    project = _load_project(args.project_id)
    import core.database as _d
    from core.feature_adoption import load_project_profile
    profile = load_project_profile(args.project_id, project.get("name"))
    register = load_register(args.release)
    details = load_details(args.release)
    tests = collect_project_tests(args.project_id)
    analysis = build_analysis(project, args.release, register, details, tests, profile)
    st = analysis["stats"]
    print(f"Project {args.project_id} {project['name']} | {args.release} | tests found: {len(tests)}")
    print({k: st[k] for k in st if k != "executive_summary"})
    print(analysis["executive_summary"])
    if not args.execute:
        print("\nDry run. Re-run with --execute to write.")
        return 0

    res = write_outputs(args.project_id, project, args.release, analysis, int(project["user_id"]),
                        _d.DB_PATH, ROOT / "outputs")
    print("Wrote", res)
    from core.project_config import save_presentation_config
    cfg = {"release": args.release_label or f"Oracle {args.release} Quarterly Update",
           "latest_release_assessment_job_id": res["job_id"]}
    if args.config_workbook:
        review = run_config_review(Path(args.config_workbook), args.release, args.project_id)
        if review:
            cfg["latest_config_review"] = review
            print("Config review:", review)
    save_presentation_config(args.project_id, cfg)
    print("Presentation config updated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
