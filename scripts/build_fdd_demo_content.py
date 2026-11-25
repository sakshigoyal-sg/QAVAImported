#!/usr/bin/env python3
"""Build static/pages/fdd-demo-data.js, the content behind the simulated FDD generation flow.

The functional content (business units, configuration decisions, requirements, integrations, reports,
open decisions, assumptions) is read from the project's own FDD (data/project_documents/1528/*.docx);
test coverage per requirement and the project's test totals are read from data/portal.db. The sections
that a design document normally carries on top of that (solution overview, security, data migration,
release and test approach) are authored here from the same project facts.

Usage:  .venv/bin/python3 scripts/build_fdd_demo_content.py
"""
import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).resolve().parent.parent
DOCX = ROOT / "data" / "project_documents" / "1528" / "Project1_Fusion_Financials_FDD_v1.1.docx"
OUT = ROOT / "static" / "pages" / "fdd-demo-data.js"
PROJECT = "1528"


def read_docx():
    d = docx.Document(str(DOCX))
    blocks, cur = [], None
    for ch in d.element.body.iterchildren():
        if ch.tag.endswith("}p"):
            p = Paragraph(ch, d)
            if not p.text.strip():
                continue
            blocks.append(("p", p.style.name, p.text.strip()))
        elif ch.tag.endswith("}tbl"):
            t = Table(ch, d)
            blocks.append(("t", None, [[c.text.strip() for c in r.cells] for r in t.rows]))
    return blocks


def main():
    blocks = read_docx()
    sections, cur = {}, None
    for kind, style, val in blocks:
        if kind == "p" and style == "Heading 1":
            cur = val.split(". ", 1)[1] if ". " in val else val
            sections[cur] = {"h2": [], "items": []}
        elif kind == "p" and style == "Heading 2":
            sections[cur]["h2"].append({"title": val.split(" ", 1)[1], "intro": "", "table": None})
        elif cur:
            s = sections[cur]
            if kind == "p" and style == "List Bullet":
                s["items"].append(val)
            elif kind == "p":
                if s["h2"]:
                    s["h2"][-1]["intro"] = val
                else:
                    s.setdefault("paras", []).append(val)
            else:
                if s["h2"]:
                    s["h2"][-1]["table"] = val
                else:
                    s["table"] = val

    db = sqlite3.connect(str(ROOT / "data" / "portal.db"))
    # tests linked to each requirement
    req_tests = Counter()
    for rid, n in db.execute(
        "SELECT r.props_json, COUNT(*) FROM kg_edges e JOIN kg_entities r ON r.id=e.to_id "
        "WHERE e.edge_project_id=? AND lower(e.relation)='tests' AND r.type='requirement' GROUP BY r.id", (PROJECT,)):
        req_tests[json.loads(rid).get("requirement_id")] = n
    tc_total = db.execute("SELECT COUNT(*) FROM kg_entities WHERE project_id=? AND type='test_case'", (PROJECT,)).fetchone()[0]
    automated = db.execute("SELECT COUNT(*) FROM executable_test_definitions WHERE project_id=? AND status='ACTIVE'", (PROJECT,)).fetchone()[0]
    mod_tests = Counter()
    for (pj,) in db.execute("SELECT props_json FROM kg_entities WHERE project_id=? AND type='test_case'", (PROJECT,)):
        mod_tests[json.loads(pj).get("module") or "Other"] += 1

    reqs = []
    for h2 in sections["Functional requirements"]["h2"]:
        rows = h2["table"][1:]
        for r in rows:
            reqs.append({"id": r[0], "module": h2["title"], "text": r[1], "accept": r[2], "status": r[3], "tests": req_tests.get(r[0], 0)})
    covered = sum(1 for r in reqs if r["tests"])

    data = {
        "doc": {
            "title": "Functional Design Document",
            "project": "Fusion Finance Transformation",
            "client": "Project 1",
            "application": "Oracle Fusion Cloud Financials",
            "release": "Oracle 26D Quarterly Update",
            "environment": "UAT",
            "go_live": "22 February 2027",
        },
        "control": sections["Document control"]["table"],
        "purpose": sections["Purpose and scope"]["paras"],
        "context": sections["Business context and organisation structure"]["paras"],
        "bus": sections["Business context and organisation structure"]["table"],
        "decisions": sections["Configuration decisions"]["table"],
        "modules": [{"name": h["title"], "intro": h["intro"], "rows": h["table"][1:]} for h in sections["Functional requirements"]["h2"]],
        "requirements": reqs,
        "integrations": sections["Integration points"]["table"][1:],
        "reports": sections["Reports"]["items"],
        "open_decisions": sections["Open design decisions"]["items"],
        "assumptions": sections["Assumptions"]["items"],
        "stats": {"requirements": len(reqs), "covered": covered, "tests": tc_total, "automated": automated,
                  "manual": tc_total - automated, "module_tests": dict(mod_tests)},
    }
    OUT.write_text("// Generated by scripts/build_fdd_demo_content.py from the project's FDD and test data. Do not edit by hand.\n"
                   "window.FDD_DEMO = " + json.dumps(data, indent=1, ensure_ascii=False) + ";\n", encoding="utf-8")
    print("wrote", OUT, len(reqs), "requirements,", covered, "with tests,", len(data["integrations"]), "integrations,", tc_total, "tests")


if __name__ == "__main__":
    main()
