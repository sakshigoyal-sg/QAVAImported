#!/usr/bin/env python3
"""Build static/pages/fdd-demo-data-hcm.js, the draft FDD behind the guided FDD page for the HCM demo account.

Everything is derived from project 230 ("Oracle HCM & Finance Transformation"); nothing is invented:
  - areas, mapped processes, integrations, reports, current state, release adoption notes:
        data/feature_adoption/project_230.json
  - configuration decisions (confirmed / TBD):
        static/sample_data/demo2_core_hr_payroll_workbook.xlsx (Core HR Setup, Payroll Setup)
  - test library, automated count, run results: data/portal.db (kg_entities / executable_test_definitions, project 230)
  - requirement-to-test traceability: a reviewed mapping of requirement -> test ids (TRACE below). Each id is checked
    against the project's test library at build time and the build fails if one is missing.
  - 26D impact: data/release_explorer/26D/changes.json, changes whose module belongs to a mapped area (AREA_26D_MODULES)
  - client / project name: Postgres copilot_projects row 230 (falls back to the values recorded here if unreachable)
Where no source exists (security roles, data migration, decision owners, go-live) the text says so and stays generic.

Usage:  .venv/bin/python3 scripts/build_fdd_demo_content_hcm.py
"""
import asyncio
import datetime
import json
import os
import sqlite3
from collections import Counter
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "static" / "pages" / "fdd-demo-data-hcm.js"
PID = 230
WORKBOOK = ROOT / "static" / "sample_data" / "demo2_core_hr_payroll_workbook.xlsx"

# Requirement -> test ids in the project's library (reviewed by test name; verified against the DB below).
TRACE = {
    "HCM-CHR-001": ["HTR-0148"],
    "HCM-CHR-002": ["HTR-0116", "HTR-0120"],
    "HCM-CHR-003": ["GHR-0019"],
    "HCM-CHR-004": ["HTR-0028", "HTR-0052", "HTR-0141"],
    "HCM-CHR-005": ["HTR-0018", "GHR-0003", "GHR-0004"],
    "HCM-PAY-001": ["HTR-0030", "HTR-0117", "HTR-0201", "GHR-0006", "HCC-0018"],
    "HCM-PAY-004": ["HTR-0090"],
    "HCM-PAY-005": ["HTR-0210", "HTR-0168", "HTR-0184", "HTR-0002"],
    "HCM-PAY-007": ["HTR-0194"],
    "HCM-DOC-001": ["HTR-0193"],
    "HCM-ABS-001": ["HTR-0134", "HTR-0169", "HTR-0069"],
    "HCM-ABS-002": ["HTR-0065"],
}

# 26D module names (as in the release explorer) that belong to each mapped area.
AREA_26D_MODULES = {
    "Payroll": ["Global Payroll", "Global Payroll Interface", "Payroll", "Payroll for the United States", "Payroll for the United Kingdom"],
    "Absence": ["Absence Management", "Absence Controlled Availability"],
    "Document Records": ["Document Records"],
    "Payables": ["Payables Invoice Processing", "Payables Agent", "Touchless Payables"],
    "Payments": ["Payments Agent"],
    "Expenses": ["Expenses Agent"],
}

STATE_LABEL = {"PARTIALLY_CONFIGURED": "Partly configured", "EXISTING_EQUIVALENT": "In place", "NOT_CONFIGURED": "To be designed"}
FALLBACK_CLIENT = "InfoBeans GBU"


def project_row():
    try:
        import asyncpg
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")

        async def q():
            c = await asyncpg.connect(host=os.environ["POSTGRES_HOST"], port=int(os.environ["POSTGRES_PORT"]), user=os.environ["POSTGRES_USER"],
                                      password=os.environ["POSTGRES_PASSWORD"], database=os.environ["POSTGRES_DB"], timeout=5)
            try:
                return await c.fetchrow("select name, client_name from copilot_projects where id=$1", PID)
            finally:
                await c.close()
        r = asyncio.run(q())
        if r:
            return r["name"], r["client_name"]
    except Exception as e:  # best effort: the values below are the ones recorded for project 230
        print("note: project row not read from Postgres:", type(e).__name__)
    return "Oracle HCM & Finance Transformation", FALLBACK_CLIENT


def workbook_rows():
    wb = openpyxl.load_workbook(WORKBOOK)
    rows = []
    for ws in wb:
        for r in list(ws.iter_rows(values_only=True))[1:]:
            if r[0]:
                rows.append({"item": r[0], "value": r[1], "module": r[2], "status": r[3], "sheet": ws.title})
    return rows


def main():
    name, client = project_row()
    prof = json.loads((ROOT / "data" / "feature_adoption" / "project_230.json").read_text())
    areas = prof["areas"]
    wb = workbook_rows()
    db = sqlite3.connect(str(ROOT / "data" / "portal.db"))

    # ── tests ────────────────────────────────────────────────────────────────
    tc = {}
    mod_tests = Counter()
    for n, p in db.execute("SELECT name, props_json FROM kg_entities WHERE project_id=? AND type='test_case'", (str(PID),)):
        j = json.loads(p)
        tc[j.get("tc_id")] = n
        mod_tests[j.get("module") or "Other"] += 1
    missing = [t for ids in TRACE.values() for t in ids if t not in tc]
    assert not missing, f"trace ids not in the project's test library: {missing}"
    n_tests = len(tc)
    automated = db.execute("SELECT COUNT(*) FROM executable_test_definitions WHERE project_id=? AND status='ACTIVE'", (str(PID),)).fetchone()[0]
    runs = Counter(json.loads(p).get("overall_status") for (p,) in db.execute("SELECT props_json FROM kg_entities WHERE project_id=? AND type='execution_run'", (str(PID),)))

    # ── requirements ─────────────────────────────────────────────────────────
    ACC = "The process completes in the test environment and the result agrees to the configured design."
    wbs = {r["item"]: r for r in wb}

    def wb_status(item):
        s = wbs[item]["status"]
        return ("Confirmed" if s == "Confirmed" else "Open decision"), wbs[item]["value"]

    mods = []  # (name, intro, [req])

    def req(rid, text, status, accept=ACC):
        return {"id": rid, "text": text, "accept": accept, "status": status, "tests": len(TRACE.get(rid, []))}

    core = []
    for i, (item, rid_text) in enumerate([
        ("Position Hierarchy Structure", "Positions follow the agreed hierarchy"),
        ("Job Family Classification", "Jobs are classified in job families"),
        ("Employee Self-Service Approval Workflow", "Employee self-service changes follow the agreed approval route"),
        ("Grade Structure Setup", "Grades are structured as designed"),
        ("Legal Entity / Business Unit Mapping", "Legal entities map to business units as designed"),
    ], 1):
        st, val = wb_status(item)
        core.append(req(f"HCM-CHR-{i:03d}", f"{rid_text}: {val if val != 'TBD' else 'value not yet decided'}.", st,
                        "Configuration agrees to the workbook value." if val != "TBD" else "To be set once the value is decided."))
    mods.append(("Core HR", "Position, job, grade and organisation setup from the Core HR configuration workbook.", core))

    pay_wb = {"Pay Run Calendar": "HCM-PAY-002", "Earnings & Deduction Elements": "HCM-PAY-003", "Tax Reporting Unit Configuration": "HCM-PAY-006"}
    pay = []
    pa = areas["HCM::Payroll"]["mapped_processes"]
    pay.append(req("HCM-PAY-001", f"{pa[0]} runs in Fusion payroll.", STATE_LABEL[areas["HCM::Payroll"]["current_state"]]))
    for item, rid in [("Pay Run Calendar", "HCM-PAY-002"), ("Earnings & Deduction Elements", "HCM-PAY-003")]:
        st, val = wb_status(item)
        pay.append(req(rid, f"{item}: {val}.", st, "Configuration agrees to the workbook value."))
    pay.append(req("HCM-PAY-004", f"{pa[2]} is supported.", STATE_LABEL[areas["HCM::Payroll"]["current_state"]]))
    pay.append(req("HCM-PAY-008", f"{pa[1]} is supported.", STATE_LABEL[areas["HCM::Payroll"]["current_state"]]))
    st, val = wb_status("Tax Reporting Unit Configuration")
    pay.append(req("HCM-PAY-006", "Tax reporting units are configured: value not yet decided.", st, "To be set once the value is decided."))
    pp = areas["HCM::Payroll Payments"]
    pay.append(req("HCM-PAY-005", f"{pp['mapped_processes'][0]} to the bank uses the bank-specific format agreed with the bank.", STATE_LABEL[pp["current_state"]]))
    pc = areas["HCM::Payroll Costing"]
    pay.append(req("HCM-PAY-007", f"{pc['mapped_processes'][1]} to the general ledger.", STATE_LABEL[pc["current_state"]]))
    pay.append(req("HCM-PAY-009", f"{pc['mapped_processes'][0]} is set at payroll relationship and element level.", STATE_LABEL[pc["current_state"]]))
    pay.sort(key=lambda r: r["id"])
    mods.append(("Payroll", "Payroll runs, payments to the bank and costing to the general ledger.", pay))

    ab = areas["HCM::Absence"]
    mods.append(("Absence", "Absence entry, approval and entitlement.", [
        req("HCM-ABS-001", f"{ab['mapped_processes'][0]} is supported.", STATE_LABEL[ab["current_state"]]),
        req("HCM-ABS-002", f"{ab['mapped_processes'][1]} is supported.", STATE_LABEL[ab["current_state"]])]))
    dr = areas["HCM::Document Records"]
    mods.append(("Document Records", "Storage of employee documents.", [
        req("HCM-DOC-001", f"{dr['mapped_processes'][0]} with document types beyond the delivered set.", STATE_LABEL[dr["current_state"]])]))
    fin = []
    for key, prefix, label in [("Finance::Payables", "FIN-AP", "Payables"), ("Finance::Payments", "FIN-PAY", "Payments"), ("Finance::Expenses", "FIN-EXP", "Expenses")]:
        a = areas[key]
        for i, proc in enumerate(a["mapped_processes"], 1):
            fin.append(req(f"{prefix}-{i:03d}", f"{proc} in Fusion {label}.", STATE_LABEL[a["current_state"]]))
    mods.append(("Financials", "Payables, payments and expenses processes mapped for this project.", fin))

    requirements = []
    for m, _, rs in mods:
        for r in rs:
            requirements.append(dict(r, module=m))
    covered = sum(1 for r in requirements if r["tests"])
    traced_tests = len({t for ids in TRACE.values() for t in ids})
    n_conf = sum(1 for r in requirements if r["status"] == "Confirmed")

    # ── configuration decisions (workbook) ───────────────────────────────────
    decisions = [["Area", "Decision", "Status"]]
    for r in wb:
        v = r["value"]
        decisions.append([r["item"], "To be decided" if v == "TBD" else v, "Confirmed" if r["status"] == "Confirmed" else "Open decision"])
    wb_open = [r for r in wb if r["status"] != "Confirmed"]

    # ── integrations, reports (profile) ──────────────────────────────────────
    integ = {}
    reports = {}
    for key, a in areas.items():
        area = key.split("::")[1]
        for i in a.get("integrations", []):
            integ.setdefault(i, []).append(area)
        for r in a.get("reports", []):
            reports.setdefault(r, []).append(area)

    def direction(n):
        return "Outbound" if "outbound" in n else "Inbound" if "inbound" in n else "Internal"
    integrations = [[i.replace(" (outbound)", "").replace(" (inbound)", ""), direction(i), ", ".join(m)] for i, m in integ.items()]
    report_list = [f"{r} ({', '.join(m)})" for r, m in reports.items()]

    # ── 26D impact (release explorer) ────────────────────────────────────────
    ch = json.loads((ROOT / "data" / "release_explorer" / "26D" / "changes.json").read_text())["rows"]
    inscope = []
    for area, ms in AREA_26D_MODULES.items():
        for c in ch:
            if c.get("m") in ms:
                inscope.append((area, c))
    by_area = Counter(a for a, _ in inscope)
    review = [(a, c) for a, c in inscope if (c.get("ci") or "").upper() in ("HIGH", "MEDIUM")]
    impact_rows = sorted(((a, c["m"], c["n"], (c.get("ci") or "").title(), c.get("oe") or "") for a, c in review),
                         key=lambda r: ({"High": 0, "Medium": 1}.get(r[3], 2), r[0], r[2]))

    # ── open decisions & assumptions ─────────────────────────────────────────
    open_dec = [f"HCM-DEC-{i:03d} ({r['module']}): {r['item']} has no value yet ({r['status'].lower()} in the configuration workbook)." for i, r in enumerate(wb_open, 1)]
    for fid, f in prof["feature_state"].items():
        if f["state"] == "REQUIRES_REVIEW":
            open_dec.append(f"HCM-DEC-{len(open_dec) + 1:03d} (Payroll Costing): {f['note']}")
    assumptions = [
        "Requirements are taken from the project's mapped processes and its Core HR and Payroll configuration workbook; they are not yet agreed with the client in a workshop.",
        "Release 26C is the verified baseline; release 26D is assessed before it is enabled in the test environment.",
        "Revenue Management is not used by this project and is out of scope.",
        "Redwood payroll setup pages are not yet in use; Payroll is configured on the existing pages.",
    ]

    # ── sections (generic blocks) ────────────────────────────────────────────
    def tbl(head, rows, chip=None):
        return ["table", {"head": head, "rows": rows, "chip": chip or []}]

    sections = []
    sections.append(["control", "Document control", [
        tbl(["Item", "Detail"], [["Document", "Functional Design Document"], ["Project", name], ["Client", client], ["Application", "Oracle Fusion Cloud HCM and Financials"],
                                 ["Version", "{{version}} (draft for review)"], ["Date", "{{date}}"], ["Target environment", "Oracle Fusion Cloud, Test"],
                                 ["Release baseline", "26C verified; 26D under assessment"], ["Test cycle", "Year-End Close Readiness"]]),
        ["h4", "Review and approval"],
        ["p", "Approvers and the planned go-live date are not recorded in the project data yet and are to be added before the document is issued."]]])
    sections.append(["summary", "Executive summary", [
        ["p", f"This draft defines how the HCM and Financials processes mapped for {name} will be configured in Oracle Fusion Cloud. It is built from the project's mapped processes, its Core HR and Payroll configuration workbook and its test library."],
        ["tiles", [["Requirements", len(requirements)], ["Confirmed", n_conf], ["Open decisions", len(open_dec)], ["Integrations", len(integrations)], ["Test cases", n_tests]]],
        ["h4", "Where the design stands"],
        ["p", f"{n_conf} of {len(requirements)} requirements are confirmed in the workbook. {len(open_dec)} decisions are open and block the related configuration: " + "; ".join(r["item"] for r in wb_open) + ", and audit visibility of payroll costing changes."],
        ["p", f"{covered} of {len(requirements)} requirements are traced to at least one of the project's {n_tests} test cases ({traced_tests} tests in the matrix); the rest are marked None."]]])
    sections.append(["scope", "Purpose and scope", [
        ["p", "This document records the functional design for the HCM and Financials areas of the project. It states what each in-scope area must do, the configuration decisions taken so far, the integrations and reports involved and the decisions that are still open. Each requirement has an identifier used for traceability to test cases."],
        ["h4", "In scope"], ["ul", [f"{m}: {i.rstrip('.')}" for m, i, _ in mods]],
        ["h4", "Out of scope"], ["ul", ["Revenue Management (not used by this project)", "Areas not mapped in the project's implementation profile"]]]])
    sections.append(["context", "Business context", [
        ["p", f"Client: {client}. Project: {name}. Scope: HCM and Financials. Baseline release: Oracle 26C, with 26D under assessment."],
        ["p", "Legal entity to business unit mapping is an open decision in the configuration workbook, so the organisation structure is not described here yet."]]])
    flow_rows = []
    for key, a in areas.items():
        if a.get("coverage") != "mapped":
            continue
        flow_rows.append([key.replace("::", " · "), ", ".join(a["mapped_processes"]), STATE_LABEL.get(a.get("current_state"), ""), a.get("state_note", "")])
    sections.append(["flows", "Solution overview and process flows", [
        ["p", "The design covers the processes below. The current state and note for each come from the project's implementation profile."],
        tbl(["Area", "Mapped processes", "Current state", "Note"], flow_rows)]])
    sections.append(["config", "Configuration decisions", [tbl(decisions[0], decisions[1:], [2])]])
    req_blocks = []
    for i, (m, intro, rs) in enumerate(mods):
        req_blocks += [["h4", f"7.{i + 1} {m}", f"fdd2-mod-{i}"], ["p", intro],
                       tbl(["ID", "Requirement", "Acceptance criteria", "Status", "Tests"], [[r["id"], r["text"], r["accept"], r["status"], str(r["tests"]) if r["tests"] else "None"] for r in rs], [3])]
    sections.append(["requirements", "Functional requirements", req_blocks])
    sections.append(["integrations", "Integration design", [
        ["p", f"{len(integrations)} interfaces are named in the project's implementation profile."], tbl(["Integration", "Direction", "Area"], integrations)]])
    sections.append(["security", "Security and access", [
        ["p", "Access follows least privilege. The project data records only that absence security uses the delivered roles; no custom role design is recorded yet."],
        ["ul", ["Roles are assigned by job function; delivered roles are used where they fit.", "Role design for payroll, payments and expenses is to be defined with the client."]]]])
    sections.append(["reports", "Reports and analytics", [tbl(["Report", "Area"], [[r.rsplit(" (", 1)[0], r.rsplit(" (", 1)[1].rstrip(")")] for r in report_list])]])
    sections.append(["migration", "Data migration and conversion", [
        ["p", "No migration objects, sources or cut-over plan are recorded for this project yet. They are to be defined once the legacy sources are known."]]])
    sections.append(["testing", "Testing and release approach", [
        ["p", f"The project's test library holds {n_tests} test cases ({automated} automated, {n_tests - automated} manual). {covered} of {len(requirements)} requirements are traced to tests in the matrix below."],
        ["tiles", [["Test cases", n_tests], ["Automated", automated], ["Requirements covered", f"{covered} of {len(requirements)}"], ["Runs recorded", sum(runs.values())]]],
        ["p", f"Recorded runs: {runs.get('PASSED', 0)} passed, {runs.get('FAILED', 0)} failed."],
        ["h4", "Release 26D"],
        ["p", f"{len(inscope)} changes in release 26D fall in this project's mapped areas ({', '.join(f'{k}: {v}' for k, v in by_area.most_common())}); {len(review)} are medium or high customer impact and are listed below."],
        tbl(["Area", "26D module", "Change", "Impact", "Enablement"], [list(r) for r in impact_rows]),
        ["h4", "Module coverage"], tbl(["Module", "Test cases"], [[k, str(v)] for k, v in mod_tests.most_common()])]])
    sections.append(["decisions", "Open design decisions", [
        ["p", f"{len(open_dec)} decisions are open. The owner of each is to be assigned before the affected area is built and tested."],
        tbl(["Decision"], [[d] for d in open_dec])]])
    sections.append(["risks", "Assumptions, risks and dependencies", [
        ["h4", "Assumptions"], ["ul", assumptions],
        ["h4", "Risks"],
        tbl(["Risk", "Effect", "Mitigation"], [
            ["Grade, business unit mapping and tax reporting unit values stay undecided", "Related configuration and tests cannot be completed", "Decide the three values; the workbook marks them open"],
            ["Costing setup is changed by two payroll administrators", "Audit visibility of costing changes is limited", "Review audit visibility (open decision)"],
            ["Custom earnings fast formula in payroll", "Release changes may affect a custom extension", "Include it in the 26D regression check"],
            ["26D changes in Payroll and Absence", f"{len(review)} medium or high impact changes in scope", "Assess before enabling in the test environment"]]),
        ["h4", "Release adoption notes"],
        ["ul", [f"{k}: {v['note']}" for k, v in prof["feature_state"].items()]]]])
    sections.append(["traceability", "Traceability matrix", [
        ["p", "Every requirement is listed with the number of project test cases that verify it."],
        tbl(["ID", "Module", "Requirement", "Status", "Tests"], [[r["id"], r["module"], r["text"], r["status"], str(r["tests"]) if r["tests"] else "None"] for r in requirements], [3]),
        ["h4", "Tests behind the matrix"],
        tbl(["Requirement", "Test id", "Test case"], [[rid, t, tc[t]] for rid, ids in TRACE.items() for t in ids])]])

    unresolved = len(wb_open)
    checks = [
        {"name": "Requirement to test traceability", "status": "warn" if covered < len(requirements) else "pass",
         "summary": f"{covered} of {len(requirements)} requirements traced to {traced_tests} tests",
         "detail": f"{len(requirements) - covered} requirements have no test yet and are marked None in the traceability matrix."},
        {"name": "Configuration workbook check", "status": "warn" if unresolved else "pass",
         "summary": f"{len(wb)} workbook rows reflected in the design · {unresolved} have no value yet",
         "detail": "Core HR Setup and Payroll Setup sheets. Unresolved: " + ", ".join(r["item"] for r in wb_open) + "."},
        {"name": "Release 26D impact check", "status": "warn" if review else "pass",
         "summary": f"{len(inscope)} 26D changes in scope · {len(review)} medium or high impact",
         "detail": "Areas: " + ", ".join(f"{k} {v}" for k, v in by_area.most_common()) + "."},
        {"name": "Open decisions", "status": "warn" if open_dec else "pass",
         "summary": f"{len(open_dec)} open decisions",
         "detail": "Listed in the Open design decisions section; owners are to be assigned."},
    ]

    sources = {
        "transcripts": [
            {"id": "t1", "name": "Core HR design workshop transcript", "meta": "Sample document provided with the demo"},
            {"id": "t2", "name": "Payroll and absence design workshop transcript", "meta": "Sample document provided with the demo"},
        ],
        "requirements": [
            {"id": "r1", "name": "HCM and Financials requirements document", "meta": "Sample document provided with the demo"},
            {"id": "r2", "name": "Implementation profile: mapped areas, integrations and reports", "meta": f"Project data · {sum(1 for a in areas.values() if a.get('coverage') == 'mapped')} mapped areas"},
        ],
        "other": [
            {"id": "c1", "name": "Core HR and Payroll configuration workbook", "meta": f"XLSX · {len(wb)} setup items"},
        ],
    }
    steps = [
        {"t": "Reading the selected sources", "w": 2.0, "d": "{docs} documents read"},
        {"t": "Extracting requirements, decisions and open questions", "w": 3.0, "d": f"{len(requirements)} requirements · {len(open_dec)} open decisions"},
        {"t": "Mapping requirements to Oracle Fusion HCM and Financials", "w": 2.0, "d": f"{sum(1 for a in areas.values() if a.get('coverage') == 'mapped')} mapped areas · HCM and Financials"},
        {"t": "Drafting the configuration design for each area", "w": 3.2, "d": f"{len(decisions) - 1} configuration decisions · {len(integrations)} integrations"},
        {"t": "Listing security, reports and data migration", "w": 2.0, "d": f"{len(report_list)} reports · migration objects to be defined"},
        {"t": "Checking against the configuration workbook and release 26D", "w": 1.8, "d": f"{len(inscope)} 26D changes in scope · {unresolved} workbook items unresolved"},
        {"t": "Assembling the document and the traceability matrix", "w": 1.5, "d": f"{len(sections) + 1} sections · {covered} requirements traced to {traced_tests} tests"},
    ]

    data = {
        "doc": {"title": "Functional Design Document", "project": name, "client": client, "application": "Oracle Fusion Cloud HCM and Financials",
                "release": "Oracle 26C baseline, 26D under assessment", "environment": "Test", "go_live": "Not yet recorded"},
        "draft": {"version": "0.1", "status": "Draft for review", "updated": datetime.date.today().isoformat()},
        "stats": {"requirements": len(requirements), "covered": covered, "tests": n_tests, "automated": automated, "manual": n_tests - automated,
                  "traced_tests": traced_tests, "module_tests": dict(mod_tests), "sections": len(sections) + 1},
        "modules": [{"name": m, "intro": i} for m, i, _ in mods],
        "requirements": requirements,
        "integrations": integrations,
        "reports": report_list,
        "open_decisions": open_dec,
        "assumptions": assumptions,
        "decisions": decisions,
        "sources": sources,
        "steps": steps,
        "checks": checks,
        "sections": sections,
        "glossary": [["FDD", "Functional design document"], ["HCM", "Human Capital Management"], ["TRU", "Tax reporting unit"], ["ESS", "Employee self-service"],
                     ["HRBP", "HR business partner"], ["26C / 26D", "Oracle Fusion Cloud quarterly updates"]],
    }
    OUT.write_text("// Generated by scripts/build_fdd_demo_content_hcm.py from project 230's data. Do not edit by hand.\n"
                   "window.FDD_DEMO_HCM = " + json.dumps(data, indent=1, ensure_ascii=False) + ";\n", encoding="utf-8")
    print("wrote", OUT, len(requirements), "requirements,", covered, "with tests,", len(integrations), "integrations,", n_tests, "tests,",
          len(inscope), "26D in scope,", len(open_dec), "open decisions")


if __name__ == "__main__":
    main()
