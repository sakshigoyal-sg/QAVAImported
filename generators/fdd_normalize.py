"""Shape normalisation for FDD data (LLM output) before it reaches an exporter.

The FDD pipeline asks a language model for large JSON documents. In practice the
model returns the right content in slightly wrong shapes: a string where the schema
said a list ("in_scope": "Whole company"), a list of strings where it said a list of
row objects, a section that is just a sentence, a list inside a table cell, control
characters copied out of a PDF. Each of those used to crash one exporter
(``'str' object has no attribute 'get'``), print one bullet per *character*, or make
python-docx / openpyxl refuse the file - and one failed export means the user does not
get that deliverable at all.

``normalize_fdd_data`` is applied by the generator and again (idempotently) by every
exporter. It never invents content: it only fixes shape, so an absent section stays
absent and is reported by ``missing_sections``.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from core.export_helpers import as_list, as_text, clean_text, dict_items

INSUFFICIENT = "Insufficient source material — requires input from stakeholders"

# Sections the generator must produce (12 and 8 are added programmatically).
SECTION_TITLES = {
    "1": "Document Control",
    "2": "Executive Summary",
    "3": "Business Process Overview",
    "4": "Functional Requirements",
    "5": "Solution Design",
    "6": "Data Requirements",
    "7": "Security and Access",
    "9": "Open Points and Assumptions",
    "10": "Appendix",
    "11": "Key Design Considerations",
    "13": "Potential Functional Extensions",
}

# Field-name -> expected shape. These names are fixed by the prompts' JSON schemas.
_TEXT_LISTS = frozenset({
    "in_scope", "out_of_scope", "items", "steps", "exceptions", "acceptance_criteria", "dependencies",
    "preconditions", "actors_roles", "responsibilities", "key_fields",
})
_ROW_LISTS = frozenset({
    "table", "actors_table", "flow_table", "summary_table", "reference_table", "fr_rows", "bp_rows",
    "flow_steps",
})
_OBJECT_LISTS = frozenset({"processes", "requirements", "integrations", "topics", "test_cases"})

_SYNTHESIS_LISTS = (
    "key_design_considerations", "business_processes", "functional_requirements", "design_decisions",
    "stakeholders", "system_roles", "integrations", "data_requirements", "open_questions",
    "action_items", "functional_extensions", "glossary_terms",
)
_SYNTHESIS_TEXT = ("project_context", "primary_module")


def _row(value: Any) -> Dict[str, str]:
    return {clean_text(k): as_text(v) for k, v in value.items()}


def _node(key: str, value: Any) -> Any:
    """Normalise one value according to what its field name promises."""
    if key in _TEXT_LISTS:
        return [t for t in (as_text(v) for v in as_list(value)) if t]
    if key in _ROW_LISTS:
        return [_row(r) for r in dict_items(value)]
    if key in _OBJECT_LISTS:
        return [_object(d) for d in dict_items(value)]
    if isinstance(value, dict):
        return _object(value)
    if isinstance(value, (list, tuple, set)):
        return as_text(value, sep="\n")
    return as_text(value) if value is not None else ""


def _object(obj: Dict[str, Any]) -> Dict[str, Any]:
    return {clean_text(k): _node(str(k), v) for k, v in obj.items()}


def normalize_synthesis(synthesis: Any) -> Dict[str, Any]:
    """The synthesis dict with every category present in its promised shape."""
    src = synthesis if isinstance(synthesis, dict) else {}
    out: Dict[str, Any] = {k: v for k, v in _object(src).items() if k not in _SYNTHESIS_LISTS}
    for key in _SYNTHESIS_LISTS:
        out[key] = [_object(d) for d in dict_items(src.get(key))]
    for key in _SYNTHESIS_TEXT:
        out[key] = as_text(src.get(key))
    return out


def normalize_sections(sections: Any) -> Tuple[Dict[str, Any], List[str]]:
    """(sections, missing) - ``missing`` lists the required sections the model did not
    return as an object. Those get a title and LOW confidence so the document keeps its
    headings and the SME-review list picks them up; their content stays empty."""
    src = sections if isinstance(sections, dict) else {}
    out: Dict[str, Any] = {}
    for key, value in src.items():
        out[str(key)] = _object(value) if isinstance(value, dict) else value
    missing: List[str] = []
    for key, title in SECTION_TITLES.items():
        if not isinstance(src.get(key), dict) or not src.get(key):
            out[key] = {"title": title, "confidence": "LOW"}
            missing.append(f"{key}. {title}")
    for key, value in list(out.items()):
        if not isinstance(value, dict):          # a stray non-object extra section: drop it
            del out[key]
    if isinstance(src.get("8"), dict) and "test_cases" in src["8"]:
        # Section 8 carries whole test cases; keep their steps as step objects.
        out["8"]["test_cases"] = normalize_test_cases(src["8"].get("test_cases"))
    return out, missing


def normalize_test_cases(test_cases: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for n, tc in enumerate(as_list(test_cases), 1):
        if not isinstance(tc, dict):
            continue
        fixed = _object(tc)
        steps = []
        for i, step in enumerate(as_list(tc.get("steps")), 1):
            if isinstance(step, dict):
                steps.append({
                    "step_no": as_text(step.get("step_no", i)) or str(i),
                    "action": as_text(step.get("action")),
                    "expected_result": as_text(step.get("expected_result", step.get("expected"))),
                })
            else:
                steps.append({"step_no": str(i), "action": as_text(step), "expected_result": ""})
        fixed["steps"] = steps
        fixed["preconditions"] = [t for t in (as_text(p) for p in as_list(tc.get("preconditions"))) if t]
        for key in ("tc_id", "title", "related_fr_id", "process_area", "test_type", "expected_result", "pass_criteria"):
            fixed[key] = as_text(tc.get(key))
        if not fixed["tc_id"]:
            fixed["tc_id"] = f"TC-AUTO-{n:03d}"
        out.append(fixed)
    return out


def normalize_fdd_data(fdd_data: Any) -> Dict[str, Any]:
    """A shape-safe copy of the result ``generate_fdd`` returns (idempotent)."""
    src = fdd_data if isinstance(fdd_data, dict) else {}
    sections, _ = normalize_sections(src.get("sections"))
    rtm_src = src.get("rtm") if isinstance(src.get("rtm"), dict) else {}
    rtm: Dict[str, Any] = {}
    if rtm_src:
        rtm = {
            "fr_rows": [_row(r) for r in dict_items(rtm_src.get("fr_rows"))],
            "bp_rows": [_row(r) for r in dict_items(rtm_src.get("bp_rows"))],
            "fr_coverage_pct": rtm_src.get("fr_coverage_pct", 0),
            "bp_coverage_pct": rtm_src.get("bp_coverage_pct", 0),
        }
    source_files = []
    for f in dict_items(src.get("source_files")):
        source_files.append({
            "filename": as_text(f.get("filename")) or "(unnamed file)",
            "file_type": as_text(f.get("file_type")),
            "extraction_method": as_text(f.get("extraction_method")),
            "char_count": f.get("char_count", 0) if isinstance(f.get("char_count", 0), (int, float)) else 0,
            "status": as_text(f.get("status")) or "ok",
            "error": as_text(f.get("error")),
        })
    out = {k: v for k, v in src.items() if k not in (
        "sections", "synthesis", "test_cases", "test_cases_doc", "rtm", "source_files")}
    out.update({
        "project_name": as_text(src.get("project_name")) or "Oracle Fusion Cloud Implementation",
        "generated_date": as_text(src.get("generated_date")),
        "generation_banner": as_text(src.get("generation_banner")),
        "sections": sections,
        "synthesis": normalize_synthesis(src.get("synthesis")),
        "test_cases": normalize_test_cases(src.get("test_cases")),
        "rtm": rtm,
        "source_files": source_files,
        "warnings": [t for t in (as_text(w) for w in as_list(src.get("warnings"))) if t],
    })
    out["test_cases_doc"] = (normalize_test_cases(src["test_cases_doc"]) if "test_cases_doc" in src
                             else out["test_cases"])
    return out
