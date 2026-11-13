#!/usr/bin/env python3
"""
Build the SYNTHETIC HCM Departments design set used to develop and evaluate
customer document intelligence (core/design_extraction.py).

Writes evaluation/fixtures/synthetic_hcm_departments/{fdd,tdd,kdd}.pdf from the
page texts below, plus gold_labels.json. The company, people and systems are
fictional. Every page carries a "SYNTHETIC, for testing" banner.

The set deliberately contains: department configuration values, one
cross-document conflict (reference data set), one assumption, one open
question, and one inbound HDL integration whose endpoint and authentication are
not yet documented.

    .venv/bin/python3 scripts/build_synthetic_design_docs.py
"""
from __future__ import annotations

import json
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

OUT = Path(__file__).resolve().parent.parent / "evaluation" / "fixtures" / "synthetic_hcm_departments"
BANNER = "SYNTHETIC, for testing. Fictional company (Northwind Meridian). Not customer data."

DOCS = {
    "fdd": {
        "title": "FDD-HCM-ORG-01 Organisation Structures",
        "doc_type": "FDD",
        "version": "1.2",
        "pages": [
            [
                "FDD-HCM-ORG-01 Organisation Structures",
                "Version 1.2",
                "1. Purpose and Scope",
                "This document defines the HCM organisation structures for Northwind Meridian India Private Limited.",
                "It covers departments for the India legal employer only.",
            ],
            [
                "2. Department Requirements",
                "A department named Finance Shared Services - IN must be created for the legal employer Northwind Meridian India Private Limited.",
                "The department must be effective from 2026/12/01.",
                "The department location is Pune Campus.",
                "Departments in India use the reference data set COMMON.",
                "It is assumed that the Pune Campus location already exists in Oracle Fusion.",
                "TBD: whether the department manager is assigned at creation or in a later cycle.",
            ],
            [
                "3. Integrations",
                "Department master data is received from the PeopleCore HRIS through HCM Data Loader every night.",
                "The integration design is detailed in TDD-HCM-INT-03.",
            ],
        ],
    },
    "tdd": {
        "title": "TDD-HCM-INT-03 HRIS Department Feed",
        "doc_type": "TDD",
        "version": "0.9",
        "pages": [
            [
                "TDD-HCM-INT-03 HRIS Department Feed",
                "Version 0.9",
                "1. Interface Overview",
                "Source system: PeopleCore HRIS. Target system: Oracle Fusion HCM.",
                "Interface: HCM Data Loader (HDL) file, direction inbound.",
                "Schedule: daily at 02:00 IST.",
            ],
            [
                "2. Mapping and Connectivity",
                "Field mapping: HRIS Org Unit Code maps to Department Name; HRIS Cost Centre maps to the department cost centre.",
                "Endpoint: not yet provided by the HRIS team.",
                "Authentication method: to be confirmed with Northwind IT security.",
                "Owner: Integration team, Northwind IT.",
            ],
        ],
    },
    "kdd": {
        "title": "KDD-HCM-07 Organisation Design Decisions",
        "doc_type": "KDD",
        "version": "1.0",
        "pages": [
            [
                "KDD-HCM-07 Organisation Design Decisions",
                "Version 1.0",
                "1. Decisions",
                "Decision KDD-07-01 (approved): departments for India use the reference data set IN_SET.",
                "Decision KDD-07-02 (approved): department names carry a country suffix, for example - IN.",
            ],
        ],
    },
}

# What a correct extraction must find. `quote_contains` is matched against the
# stored quote; `doc` and `page` against provenance. Status is the minimum
# truthful status; a conflict pair must end up as status `conflict`.
GOLD = {
    "requirements": [
        {"id": "G1", "doc": "fdd", "page": 2, "quote_contains": "Finance Shared Services - IN",
         "target_object": "Department", "target_field": "Name", "expected_value": "Finance Shared Services - IN",
         "status": "confirmed"},
        {"id": "G2", "doc": "fdd", "page": 2, "quote_contains": "effective from 2026/12/01",
         "target_object": "Department", "target_field": "EffectiveStartDate", "expected_value": "2026/12/01",
         "status": "confirmed"},
        {"id": "G3", "doc": "fdd", "page": 2, "quote_contains": "location is Pune Campus",
         "target_object": "Department", "target_field": "Location", "expected_value": "Pune Campus",
         "status": "confirmed"},
        {"id": "G4", "doc": "fdd", "page": 2, "quote_contains": "reference data set COMMON",
         "target_object": "Department", "target_field": "SetCode", "expected_value": "COMMON",
         "status": "conflict"},
        {"id": "G5", "doc": "kdd", "page": 1, "quote_contains": "reference data set IN_SET",
         "target_object": "Department", "target_field": "SetCode", "expected_value": "IN_SET",
         "status": "conflict"},
        {"id": "G6", "doc": "fdd", "page": 2, "quote_contains": "assumed that the Pune Campus",
         "status": "assumption"},
        {"id": "G7", "doc": "fdd", "page": 2, "quote_contains": "department manager is assigned",
         "status": "open_question"},
        {"id": "G8", "doc": "kdd", "page": 1, "quote_contains": "country suffix", "status": "confirmed"},
    ],
    "conflicts": [["G4", "G5"]],
    "integration": {
        "source_system": "PeopleCore HRIS", "target_system": "Oracle Fusion HCM", "interface": "HDL",
        "direction": "inbound", "schedule": "02:00", "owner": "Integration team",
        "missing_fields": ["endpoint", "auth_method"],
        "status": "DESIGN_INFORMATION_MISSING",
    },
}


def _write_pdf(path: Path, pages) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    width, height = A4
    for lines in pages:
        c.setFont("Helvetica-Bold", 8)
        c.drawString(15 * mm, height - 10 * mm, BANNER)
        y = height - 25 * mm
        for i, line in enumerate(lines):
            c.setFont("Helvetica-Bold" if i == 0 or line[:2].rstrip(".").isdigit() else "Helvetica", 10)
            c.drawString(15 * mm, y, line)
            y -= 8 * mm
        c.setFont("Helvetica-Bold", 8)
        c.drawString(15 * mm, 10 * mm, BANNER)
        c.showPage()
    c.save()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for key, doc in DOCS.items():
        _write_pdf(OUT / f"{key}.pdf", doc["pages"])
        manifest[key] = {k: doc[k] for k in ("title", "doc_type", "version")} | {"file": f"{key}.pdf"}
    (OUT / "gold_labels.json").write_text(json.dumps({"documents": manifest, **GOLD}, indent=2) + "\n")
    (OUT / "README.md").write_text(
        "# Synthetic HCM Departments design set\n\n"
        "SYNTHETIC, for testing. Northwind Meridian and PeopleCore are fictional. Built by "
        "`scripts/build_synthetic_design_docs.py`; scored by `scripts/run_design_extraction_eval.py`.\n\n"
        "Contains a reference-data-set conflict (FDD says COMMON, KDD says IN_SET), one assumption, one open "
        "question, and an inbound HDL integration with no documented endpoint or authentication.\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
