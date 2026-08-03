"""
L3 Gap Closer — generates real, Redwood-navigation-detailed test cases to
close taxonomy coverage gaps (core/taxonomy_coverage.py): the same 5-type
mandate (Positive/Validation x2/Boundary/Security — core.test_generator.
STANDARD_TEST_TYPE_MANDATE) applied per individual uncovered L3 leaf, or as
multi-step end-to-end flows per L0 pillar considering realistic integration
touchpoints (data/integration_catalog.json).

Before generating fresh for a leaf, checks the KB match engine
(core.knowledge_base.KnowledgeBase.find_match_for_requirement) — a leaf can
be "uncovered" per the taxonomy tracker while a semantically-equivalent case
already exists in the KB under different wording; reuse/adapt it instead of
burning an AI call to reinvent it.

Deliberately reuses the exact same AI-call plumbing as the regular Test Case
Generator job (core.test_generator.create_ai_client / call_ai — multi-provider,
not hardcoded to one client) and the exact same output builders
(core.output_builder.build_excel/build_word/build_json), so results are
downloadable the same way as any SCM/HCM module job: Excel/Word/JSON via
/download/{job_id}, listed in Job History. See app.py::run_taxonomy_gap_job
for how this plugs into the job pipeline.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from core.test_generator import create_ai_client, call_ai, STANDARD_TEST_TYPE_MANDATE, _parse_steps_text
from core.taxonomy_coverage import uncovered_l3_for_pillar, _load_taxonomy

logger = logging.getLogger(__name__)

_INTEGRATION_CATALOG_PATH = Path(__file__).parent.parent / "data" / "integration_catalog.json"

_STEP_SCHEMA_NOTE = """Each step in "steps" must be an object:
{"step_no": 1, "action": "...", "navigation_path": "Navigator > ... > ...", "ui_element": "...", "test_data": "...", "expected_result": "..."}
Use REAL Oracle Fusion Cloud Redwood UI navigation paths (e.g. "Navigator > Order Management > Order Management > Create Order"), the same level of detail as a real manual test case — not a generic placeholder path. Include a login step as step 1 (e.g. navigation_path "Oracle Fusion Cloud Login Page")."""

_MANDATE_LINES = "\n".join(
    f"  {i + 1}. {m['test_type']} — {m['instruction']}"
    for i, m in enumerate(STANDARD_TEST_TYPE_MANDATE)
)

_L3_GAP_SYSTEM_PROMPT = f"""You are an Oracle Fusion Cloud QA expert closing a coverage gap — this
specific business process currently has ZERO test case coverage in the
library. Generate the full mandated set below, not just the happy path —
a gap-closure case that only covers Positive leaves the process just as
exposed to real defects as having no case at all.

MANDATORY TEST TYPES (generate all {len(STANDARD_TEST_TYPE_MANDATE)}, in this order):
{_MANDATE_LINES}

Return ONLY a JSON array with exactly {len(STANDARD_TEST_TYPE_MANDATE)} test case objects
(one per mandated type above, same order), no prose, no markdown fences:
[
  {{
    "tc_name": "short descriptive name",
    "test_type": "Positive | Validation | Boundary | Security",
    "priority": "P2",
    "preconditions": ["setup required before this test"],
    "steps": [ ... ],
    "expected_final_outcome": "overall expected outcome"
  }}
]
{_STEP_SCHEMA_NOTE}"""

_E2E_SYSTEM_PROMPT = f"""You are an Oracle Fusion Cloud QA architect drafting an end-to-end (E2E) test
case that spans multiple business processes within one pillar, not a single
isolated process. It must realistically chain together several of the named
L1/L2/L3 processes given to you, in the order they'd actually happen
operationally, and reference at least one of the given integration
touchpoints where it naturally fits (do not force one in if none fits).

Return ONLY a JSON array with exactly one test case object, no prose, no markdown fences:
[
  {{
    "tc_name": "E2E: short descriptive flow name",
    "test_type": "Positive",
    "priority": "P1",
    "preconditions": ["setup required before this flow"],
    "steps": [ ... 8-15 steps spanning the chained processes ... ],
    "expected_final_outcome": "overall expected outcome of the full flow",
    "l3_processes_covered": ["exact L1 > L2 > L3 string from the list given", "..."],
    "integration_touchpoints_used": ["touchpoint name or 'none'"]
  }}
]
{_STEP_SCHEMA_NOTE}"""


def _load_integration_catalog() -> dict:
    if not _INTEGRATION_CATALOG_PATH.exists():
        return {}
    try:
        return json.loads(_INTEGRATION_CATALOG_PATH.read_text())
    except Exception:
        return {}


def _parse_ai_json_array(raw: str) -> list:
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except Exception as e:
        logger.warning("l3_gap_closer: failed to parse AI JSON array: %s", e)
        return []


def _sample_l3_names(pillar: dict, limit: int = 20) -> list:
    names = []
    for l1_name, l2s in (pillar.get("l1s") or {}).items():
        for l2_name, l3_list in (l2s or {}).items():
            for l3_name in (l3_list or []):
                names.append(f"{l1_name} > {l2_name} > {l3_name}")
    return names[:limit]


def _touchpoints_for_pillar(l0_name: str, catalog: dict) -> list:
    words = {w.lower() for w in re.findall(r"[A-Za-z]+", l0_name) if len(w) > 3}
    hits = []
    for module_name, touchpoints in catalog.items():
        if module_name.startswith("_"):
            continue
        mod_words = {w.lower() for w in re.findall(r"[A-Za-z]+", module_name) if len(w) > 3}
        if words & mod_words:
            hits.extend(touchpoints)
    return hits


def _empty_result(process_name: str, module: str, reason: str) -> tuple:
    requirements = {
        "process_name": process_name, "module": module, "release": "AUTO",
        "summary": reason, "functional_requirements": [], "business_processes": [],
    }
    test_data = {"test_cases": [], "test_scenarios": [], "generation_stats": {
        "scenarios_count": 0, "test_cases_count": 0, "positive_count": 0,
        "negative_count": 0, "boundary_count": 0, "requirements_covered": 0,
    }}
    return requirements, test_data


def close_l3_gaps(l0: str, count: int, provider: str, api_key: str, model: str) -> tuple:
    """Generate up to `count` baseline test cases for uncovered L3 leaves of
    pillar l0 — one AI call per leaf, so a failure on one doesn't lose the
    rest. Before calling AI for a leaf, checks the KB match engine: a leaf
    marked "uncovered" by the taxonomy tracker can still have a close
    semantic match sitting in the KB under different wording — reuse it
    as-is (no AI call) or hand it to the model as an adaptation base rather
    than generating blind. Returns (requirements, test_data) in the exact
    shape core.output_builder expects."""
    gaps = uncovered_l3_for_pillar(l0)[:count]
    if not gaps:
        return _empty_result(f"{l0} — Coverage Gap Closure", l0,
                              "No coverage gaps found for this pillar — every L3 process already has an approved test case.")

    try:
        from core.knowledge_base import KnowledgeBase
        _kb = KnowledgeBase()
    except Exception as e:
        logger.debug("close_l3_gaps: KB match engine unavailable: %s", e)
        _kb = None

    client = create_ai_client(provider, api_key)
    all_tcs, frs = [], []
    call_errors = 0
    triage = {"reuse": 0, "modify": 0, "generate": 0}
    for i, gap in enumerate(gaps):
        l3_path = f"{gap['l1']} > {gap['l2']} > {gap['l3']}"
        frs.append({"id": f"GAP-{i+1}", "description": l3_path})

        match = _kb.find_match_for_requirement(l3_path, l0, l0) if _kb else {"match_type": "generate", "tc": None, "score": 0.0}
        triage[match["match_type"]] += 1

        if match["match_type"] == "reuse" and match.get("tc"):
            tc = match["tc"]
            cases = [{
                "tc_name": tc.get("tc_name", f"{l3_path} — baseline"),
                "test_type": tc.get("tc_type") or tc.get("test_type", "Positive"),
                "priority": tc.get("priority", "P2"),
                "preconditions": tc.get("preconditions", ""),
                "steps": _parse_steps_text(tc.get("steps_text", "")),
                "expected_final_outcome": tc.get("expected_result", ""),
                "source": "kb_reused", "match_score": match["score"],
            }]
        else:
            adapt_block = ""
            if match["match_type"] == "modify" and match.get("tc"):
                tc = match["tc"]
                adapt_block = f"""

An existing, related test case was found (similarity {match['score']:.2f}) — adapt it
to this process instead of inventing an unrelated approach, updating steps/data as needed:
  tc_name: {tc.get('tc_name', '')}
  steps: {str(tc.get('steps_text', ''))[:400]}"""
            user_prompt = f"""Pillar: {l0}
Process (currently uncovered): {l3_path}
{adapt_block}

Generate the full mandated set of {len(STANDARD_TEST_TYPE_MANDATE)} test cases for this specific process."""
            try:
                raw = call_ai(client, provider, model, _L3_GAP_SYSTEM_PROMPT, user_prompt, max_tokens=6000)
                cases = _parse_ai_json_array(raw)
            except Exception as e:
                logger.warning("close_l3_gaps: generation failed for %s: %s", l3_path, e)
                cases = []
                call_errors += 1

        for j, tc in enumerate(cases):
            tc.setdefault("tc_id", f"GAP-{i+1:03d}-{j+1}")
            tc.setdefault("scenario_id", f"GAP-{i+1}")
            tc.setdefault("requirement_id", f"GAP-{i+1}")
            tc["l2_process"] = l3_path
            tc["taxonomy_l3"] = [f"{l0} > {l3_path}"]
            tc.setdefault("source", "l3_gap_closure")
        all_tcs.extend(cases)

    gaps_covered = sum(1 for i in range(len(gaps)) if any(
        tc.get("requirement_id") == f"GAP-{i+1}" for tc in all_tcs
    ))

    requirements = {
        "process_name": f"{l0} — Coverage Gap Closure",
        "module": l0, "release": "AUTO",
        "summary": f"{len(all_tcs)} test case(s) (5-type mandate: Positive/Validation x2/Boundary/Security) "
                    f"closing coverage for {gaps_covered}/{len(gaps)} taxonomy gap(s) in the {l0} pillar.",
        "functional_requirements": frs, "business_processes": [],
    }
    test_data = {
        "test_cases": all_tcs, "test_scenarios": [],
        "generation_stats": {
            "scenarios_count": 0, "test_cases_count": len(all_tcs),
            "positive_count": sum(1 for t in all_tcs if t.get("test_type") == "Positive"),
            "negative_count": sum(1 for t in all_tcs if t.get("test_type") == "Validation"),
            "boundary_count": sum(1 for t in all_tcs if t.get("test_type") == "Boundary"),
            "security_count": sum(1 for t in all_tcs if t.get("test_type") == "Security"),
            "requirements_covered": gaps_covered,
            "kb_match_triage": triage,
            "_generation_all_failed": bool(gaps) and call_errors == (len(gaps) - triage["reuse"]) and not all_tcs,
        },
    }
    return requirements, test_data


def generate_e2e_flows(l0: str, count: int, provider: str, api_key: str, model: str) -> tuple:
    """Generate up to `count` end-to-end flow test cases for pillar l0, each
    chaining several real L1/L2/L3 processes and referencing realistic
    integration touchpoints. Returns (requirements, test_data)."""
    taxonomy = _load_taxonomy()
    pillar = taxonomy.get(l0)
    if not pillar:
        return _empty_result(f"{l0} — End-to-End Flows", l0, f"Unknown pillar: {l0}")

    catalog = _load_integration_catalog()
    l3_names = _sample_l3_names(pillar, limit=25)
    touchpoints = _touchpoints_for_pillar(l0, catalog)
    touchpoint_lines = "\n".join(
        f"- {t['name']} ({t.get('direction', '')}): {t.get('description', '')}"
        for t in touchpoints[:8]
    ) or "(no specific integration touchpoints catalogued for this pillar — use standard Oracle Fusion integration patterns if a flow naturally needs one)"
    valid_l3_paths = {f"{l0} > {n}" for n in l3_names}

    client = create_ai_client(provider, api_key)
    all_tcs, frs = [], []
    call_errors = 0
    for i in range(count):
        user_prompt = f"""Pillar (L0): {l0}

Available L1 > L2 > L3 processes to draw from (use real names, do not invent new ones):
{chr(10).join('- ' + n for n in l3_names)}

Known integration touchpoints for this pillar:
{touchpoint_lines}

Draft flow #{i+1} of {count} distinct end-to-end flows for this pillar
(e.g. a standard flow, a flow with an external/third-party integration
variant, a flow with an exception/return path — vary each flow's angle) —
chaining together 3-6 of the L3 processes listed above in operational order."""
        try:
            raw = call_ai(client, provider, model, _E2E_SYSTEM_PROMPT, user_prompt, max_tokens=5000)
            cases = _parse_ai_json_array(raw)
        except Exception as e:
            logger.warning("generate_e2e_flows: generation failed for flow %d of %s: %s", i + 1, l0, e)
            cases = []
            call_errors += 1
        for tc in cases:
            tc.setdefault("tc_id", f"E2E-{i+1:03d}")
            tc.setdefault("scenario_id", f"E2E-{i+1}")
            tc.setdefault("requirement_id", f"E2E-{i+1}")
            covered_raw = tc.get("l3_processes_covered", [])
            tc["l2_process"] = ", ".join(covered_raw[:3])
            tc["taxonomy_l3"] = [f"{l0} > {c}" for c in covered_raw if f"{l0} > {c}" in valid_l3_paths]
            tc["flow_type"] = "e2e"
            tc["source"] = "e2e_flow_closure"
        frs.append({"id": f"E2E-{i+1}", "description": f"End-to-end flow #{i+1} for {l0}"})
        all_tcs.extend(cases)

    requirements = {
        "process_name": f"{l0} — End-to-End Flows",
        "module": l0, "release": "AUTO",
        "summary": f"{len(all_tcs)} end-to-end flow(s) drafted for the {l0} pillar, "
                    f"spanning multiple business processes and realistic integration touchpoints.",
        "functional_requirements": frs, "business_processes": [],
    }
    test_data = {
        "test_cases": all_tcs, "test_scenarios": [],
        "generation_stats": {
            "scenarios_count": 0, "test_cases_count": len(all_tcs),
            "positive_count": len(all_tcs), "negative_count": 0, "boundary_count": 0,
            "requirements_covered": len(all_tcs),
            "_generation_all_failed": count > 0 and call_errors == count and not all_tcs,
        },
    }
    return requirements, test_data
