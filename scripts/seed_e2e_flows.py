#!/usr/bin/env python3
"""
End-to-End Flow Seeder — closes the "no persistent, cross-module flow" gap.

Problem: core/test_generator.py already extracts `business_processes`
(BP-### ids) per uploaded document, but those are tied to whatever one
document happened to describe — they don't persist as a reusable library of
"here are the realistic end-to-end flows for this L0 pillar" the way
individual test cases do. A brand-new engagement gets zero E2E coverage
until someone happens to upload a document that walks through one.

This script drafts multiple end-to-end flow test cases per L0 pillar
(data/oracle_taxonomy.json), each spanning several of that pillar's real
L1/L2/L3 processes end-to-end and explicitly considering realistic
integration touchpoints (data/integration_catalog.json — 3PL shipping
confirmation, third-party payment gateway, inbound sales orders from an
external system, etc., built for the module(s) the pillar maps to). Flows
are tagged with every L3 they touch (core.knowledge_service.resolve_taxonomy_l3)
so they also count toward taxonomy coverage (core/taxonomy_coverage.py),
and queued into the SME review queue — same governance path as live
generation jobs (core.knowledge_base.queue_for_review), nothing goes live
without approval.

Each flow is stored as a regular test_generation KB entry/test case (not a
new top-level entry_type) so it flows through the existing match engine, KG
seeding, and review-queue UI unchanged — it's marked as a flow via
tc["flow_type"] = "e2e" and entry["meta"]["flow_type"] = "e2e", not via a
new entry_type value that every entry_type-aware consumer would need to
learn about.

Usage:
    python3 scripts/seed_e2e_flows.py --l0 "Order to Cash" --count-per-l0 1   # dry test
    python3 scripts/seed_e2e_flows.py --l0 "Order to Cash" --count-per-l0 3
    python3 scripts/seed_e2e_flows.py                                         # all 14 L0 pillars, 3 each
    python3 scripts/seed_e2e_flows.py --force                                 # re-seed even if already done
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("seed_e2e_flows")

_MODEL = "claude-opus-4-6"
_FLOWS_PER_L0_DEFAULT = 3
_TAXONOMY_PATH = Path(__file__).parent.parent / "data" / "oracle_taxonomy.json"
_INTEGRATION_CATALOG_PATH = Path(__file__).parent.parent / "data" / "integration_catalog.json"
_SEED_STATE_FILE = Path(__file__).parent.parent / "data" / "e2e_flow_seed_state.json"

# L0 pillar names (data/oracle_taxonomy.json) are E2E flow monikers, not real
# Oracle modules (data/oracle_modules.json) — storing one as `module` reads
# as a fabricated module name anywhere module is displayed (Automation
# Coverage by Pillar, module filters, etc.). Maps each to the real module
# that most concretely owns that flow's core system of record. Kept in sync
# with scripts/fix_e2e_module_labels.py, which corrects any test cases
# already seeded before this map existed. "Product Lifecycle Management" is
# the one L0 name that already IS a real module — not in this map.
_REAL_MODULE_MAP = {
    "Hire to Retire":          "Global Human Resources",
    "Acquire to Retire":       "Fixed Assets",
    "Cloud Service Management": "Help Desk",
    "Lead to Order":           "Sales",
    "Order to Cash":           "Order Management",
    "Plan to Perform":         "Planning and Budgeting",
    "Plan to Produce":         "Production Scheduling",
    "Project to Result":       "Project Management",
    "Record to Report":        "General Ledger",
    "Request to Resolution":   "Service Request Management",
    "Risk and Compliance":     "Advanced Financial Controls",
    "Source to Pay":           "Purchasing",
    "Target to Lead":          "Marketing",
}

_SYSTEM_PROMPT = """You are an Oracle Fusion Cloud QA architect drafting end-to-end (E2E) test
scenarios that span multiple business processes within one pillar, not a
single isolated process. Each flow must realistically chain together several
of the named L1/L2/L3 processes given to you, in the order they'd actually
happen operationally, and must reference at least one of the given
integration touchpoints where it naturally fits (do not force one in if none
fits the flow).

Return ONLY a JSON array of flow objects, no prose, no markdown fences:
[
  {
    "flow_name": "short descriptive name for the end-to-end flow",
    "l3_processes_covered": ["exact L3 process name", "..."],
    "integration_touchpoints_used": ["touchpoint name or 'none'"],
    "preconditions": "setup required before this flow",
    "steps": [{"action": "...", "expected_result": "..."}],
    "expected_result": "overall expected outcome of the full flow"
  }
]
Use real Oracle Fusion Cloud navigation paths and terminology. Steps should
be atomic (one UI action + one expected result each), not milestone
summaries. Aim for 8-15 steps per flow since it spans multiple processes."""


def _load_taxonomy() -> dict:
    return json.loads(_TAXONOMY_PATH.read_text())


def _load_integration_catalog() -> dict:
    if not _INTEGRATION_CATALOG_PATH.exists():
        return {}
    try:
        return json.loads(_INTEGRATION_CATALOG_PATH.read_text())
    except Exception:
        return {}


def _load_state() -> dict:
    if _SEED_STATE_FILE.exists():
        try:
            return json.loads(_SEED_STATE_FILE.read_text())
        except Exception:
            return {}
    return {}


def _save_state(state: dict) -> None:
    _SEED_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    _SEED_STATE_FILE.write_text(json.dumps(state, indent=2))


def _sample_l3_names(pillar: dict, limit: int = 20, l1_filter: str = None) -> list:
    names = []
    for l1_name, l2s in (pillar.get("l1s") or {}).items():
        if l1_filter and l1_name != l1_filter:
            continue
        for l2_name, l3_list in (l2s or {}).items():
            for l3_name in (l3_list or []):
                names.append(f"{l1_name} > {l2_name} > {l3_name}")
    return names[:limit]


def _touchpoints_for_pillar(l0_name: str, catalog: dict, l1_filter: str = None) -> list:
    """The integration catalog is keyed by module name, not L0 pillar name —
    collect every touchpoint from any module whose name overlaps this
    pillar's (or, when --l1 narrows scope, the L1's) words, since a pillar
    spans several modules. Best-effort, not exact — this is prompt
    grounding, not a validated mapping."""
    name_for_words = l1_filter or l0_name
    words = {w.lower() for w in re.findall(r"[A-Za-z]+", name_for_words) if len(w) > 3}
    hits = []
    for module_name, touchpoints in catalog.items():
        mod_words = {w.lower() for w in re.findall(r"[A-Za-z]+", module_name) if len(w) > 3}
        if words & mod_words:
            hits.extend(touchpoints)
    return hits


def _generate_flows_for_pillar(l0_name: str, pillar: dict, count: int, catalog: dict, l1_filter: str = None) -> list:
    from core.test_generator import call_ai, create_ai_client, _call_with_provider_fallback
    from core.enterprise_provider import get_enterprise_providers

    providers = get_enterprise_providers()
    if not providers:
        logger.error("No AI provider configured — cannot seed E2E flows")
        return []
    provider, api_key, model = providers[0]

    l3_names = _sample_l3_names(pillar, l1_filter=l1_filter)
    touchpoints = _touchpoints_for_pillar(l0_name, catalog, l1_filter=l1_filter)
    touchpoint_lines = "\n".join(
        f"- {t['name']} ({t.get('direction', '')}): {t.get('description', '')}"
        for t in touchpoints[:8]
    ) or "(no specific integration touchpoints catalogued for this pillar yet — use standard Oracle Fusion integration patterns if a flow naturally needs one)"

    scope_line = f"Scope (L1): {l1_filter}\n" if l1_filter else ""
    user_prompt = f"""Pillar (L0): {l0_name}
{scope_line}

Available L1 > L2 > L3 processes to draw from (use real names, do not invent new ones):
{chr(10).join('- ' + n for n in l3_names)}

Known integration touchpoints for this pillar:
{touchpoint_lines}

Draft {count} DISTINCT end-to-end flows for this pillar (e.g. a standard flow,
a flow with an external/third-party integration variant, a flow with an
exception/return path) — each chaining together 3-6 of the L3 processes
listed above in operational order."""

    try:
        client = create_ai_client(provider, api_key)
        raw = _call_with_provider_fallback(
            call_ai, client, provider, model, _SYSTEM_PROMPT, user_prompt,
            max_tokens=8000, allow_tight_tpm=True, call_purpose="e2e_flow_seed",
        )
        raw = raw.strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
        flows = json.loads(raw)
        return flows if isinstance(flows, list) else []
    except Exception as exc:
        logger.warning("E2E flow generation failed for %s: %s", l0_name, exc)
        return []


def _flow_to_tc(flow: dict, l0_name: str, valid_l3_paths: set) -> dict:
    # l3_processes_covered echoes back "L1 > L2 > L3" strings from the exact
    # list handed to the LLM in the prompt (_sample_l3_names) — prefixing the
    # pillar name gives the same "L0 > L1 > L2 > L3" key format
    # core/taxonomy_coverage.py indexes on, so this flow counts as coverage
    # for every process it genuinely touches without relying on the fuzzy
    # resolve_taxonomy_l3() keyword matcher (which would likely only catch
    # 1-2 of the several processes a multi-step flow actually spans).
    # Only keep entries that echo back a real path from what was offered —
    # drops any the model paraphrased or invented.
    taxonomy_l3 = []
    for raw in flow.get("l3_processes_covered", []):
        full = f"{l0_name} > {raw}"
        if full in valid_l3_paths:
            taxonomy_l3.append(full)
    return {
        "tc_name": f"E2E: {flow.get('flow_name', l0_name)}",
        "test_type": "Positive",
        "flow_type": "e2e",
        "l2_process": ", ".join(flow.get("l3_processes_covered", [])[:3]),
        "process_name": l0_name,
        "preconditions": flow.get("preconditions", ""),
        "steps": flow.get("steps", []),
        "expected_result": flow.get("expected_result", ""),
        "integration_touchpoints_used": flow.get("integration_touchpoints_used", []),
        "l3_processes_covered": flow.get("l3_processes_covered", []),
        "taxonomy_l3": taxonomy_l3,
        "source": "e2e_flow_seed",
    }


def seed_pillar(l0_name: str, pillar: dict, count: int, catalog: dict, l1_filter: str = None) -> dict:
    from core.knowledge_base import KnowledgeBase

    flows = _generate_flows_for_pillar(l0_name, pillar, count, catalog, l1_filter=l1_filter)
    if not flows:
        return {"l0": l0_name, "queued": 0, "reason": "no flows generated"}

    valid_l3_paths = {f"{l0_name} > {n}" for n in _sample_l3_names(pillar, limit=10_000, l1_filter=l1_filter)}
    tcs = [_flow_to_tc(f, l0_name, valid_l3_paths) for f in flows]

    module_label = l1_filter or _REAL_MODULE_MAP.get(l0_name, l0_name)
    kb = KnowledgeBase()
    requirements = {
        "module": module_label,
        "release": "AUTO",
        "process_name": f"{module_label} — End-to-End Flows",
        "functional_requirements": [
            {"fr_id": f"E2E-{i+1}", "description": f.get("flow_name", module_label)}
            for i, f in enumerate(flows)
        ],
    }
    test_data = {"test_cases": tcs}
    params = {"module": module_label, "oracle_release": "AUTO", "doc_type": "e2e_flow_seed"}
    job_stats = {"elapsed_seconds": 0}

    result = kb.queue_for_review(requirements, test_data, params, job_stats)
    logger.info("Seeded %-30s → queued=%d duplicates_skipped=%d",
                module_label, result.get("queued", 0), result.get("duplicates_skipped", 0))
    return {"l0": l0_name, "l1": l1_filter, **result}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--l0", help="Only seed this single L0 pillar (e.g. 'Order to Cash')")
    parser.add_argument("--l1", help="Further narrow to a single L1 within --l0 (e.g. 'Transportation Management')")
    parser.add_argument("--count-per-l0", type=int, default=_FLOWS_PER_L0_DEFAULT,
                         help=f"Flows to draft per pillar (default {_FLOWS_PER_L0_DEFAULT})")
    parser.add_argument("--force", action="store_true", help="Re-seed even if already done")
    args = parser.parse_args()

    taxonomy = _load_taxonomy()
    catalog = _load_integration_catalog()
    state = _load_state()
    results = []

    for l0_name, pillar in taxonomy.items():
        if args.l0 and l0_name != args.l0:
            continue
        if args.l1 and args.l1 not in (pillar.get("l1s") or {}):
            continue
        state_key = args.l1 if args.l1 else l0_name
        if not args.force and state.get(state_key, {}).get("seeded"):
            logger.info("Skipping %s — already seeded (use --force to redo)", state_key)
            continue
        result = seed_pillar(l0_name, pillar, args.count_per_l0, catalog, l1_filter=args.l1)
        results.append(result)
        state[state_key] = {
            "seeded": True,
            "seeded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "queued": result.get("queued", 0),
        }
        _save_state(state)
        time.sleep(2)  # be gentle on the API

    total_queued = sum(r.get("queued", 0) for r in results)
    logger.info("Done. %d pillar(s) processed, %d E2E flow(s) queued for SME review.",
                len(results), total_queued)


if __name__ == "__main__":
    main()
