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


def _sample_l3_names(pillar: dict, limit: int = 20) -> list:
    names = []
    for l1_name, l2s in (pillar.get("l1s") or {}).items():
        for l2_name, l3_list in (l2s or {}).items():
            for l3_name in (l3_list or []):
                names.append(f"{l1_name} > {l2_name} > {l3_name}")
    return names[:limit]


def _touchpoints_for_pillar(l0_name: str, catalog: dict) -> list:
    """The integration catalog is keyed by module name, not L0 pillar name —
    collect every touchpoint from any module whose name overlaps this
    pillar's words, since a pillar spans several modules. Best-effort, not
    exact — this is prompt grounding, not a validated mapping."""
    words = {w.lower() for w in re.findall(r"[A-Za-z]+", l0_name) if len(w) > 3}
    hits = []
    for module_name, touchpoints in catalog.items():
        mod_words = {w.lower() for w in re.findall(r"[A-Za-z]+", module_name) if len(w) > 3}
        if words & mod_words:
            hits.extend(touchpoints)
    return hits


def _generate_flows_for_pillar(l0_name: str, pillar: dict, count: int, catalog: dict) -> list:
    import anthropic

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        logger.error("ANTHROPIC_API_KEY not set — cannot seed E2E flows")
        return []

    l3_names = _sample_l3_names(pillar)
    touchpoints = _touchpoints_for_pillar(l0_name, catalog)
    touchpoint_lines = "\n".join(
        f"- {t['name']} ({t.get('direction', '')}): {t.get('description', '')}"
        for t in touchpoints[:8]
    ) or "(no specific integration touchpoints catalogued for this pillar yet — use standard Oracle Fusion integration patterns if a flow naturally needs one)"

    user_prompt = f"""Pillar (L0): {l0_name}

Available L1 > L2 > L3 processes to draw from (use real names, do not invent new ones):
{chr(10).join('- ' + n for n in l3_names)}

Known integration touchpoints for this pillar:
{touchpoint_lines}

Draft {count} DISTINCT end-to-end flows for this pillar (e.g. a standard flow,
a flow with an external/third-party integration variant, a flow with an
exception/return path) — each chaining together 3-6 of the L3 processes
listed above in operational order."""

    client = anthropic.Anthropic(api_key=api_key, timeout=240.0)
    try:
        response = client.messages.create(
            model=_MODEL,
            max_tokens=8000,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
        )
        raw = response.content[0].text.strip()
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


def seed_pillar(l0_name: str, pillar: dict, count: int, catalog: dict) -> dict:
    from core.knowledge_base import KnowledgeBase

    flows = _generate_flows_for_pillar(l0_name, pillar, count, catalog)
    if not flows:
        return {"l0": l0_name, "queued": 0, "reason": "no flows generated"}

    valid_l3_paths = {f"{l0_name} > {n}" for n in _sample_l3_names(pillar, limit=10_000)}
    tcs = [_flow_to_tc(f, l0_name, valid_l3_paths) for f in flows]

    kb = KnowledgeBase()
    requirements = {
        "module": l0_name,
        "release": "AUTO",
        "process_name": f"{l0_name} — End-to-End Flows",
        "functional_requirements": [
            {"fr_id": f"E2E-{i+1}", "description": f.get("flow_name", l0_name)}
            for i, f in enumerate(flows)
        ],
    }
    test_data = {"test_cases": tcs}
    params = {"module": l0_name, "oracle_release": "AUTO", "doc_type": "e2e_flow_seed"}
    job_stats = {"elapsed_seconds": 0}

    result = kb.queue_for_review(requirements, test_data, params, job_stats)
    logger.info("Seeded %-30s → queued=%d duplicates_skipped=%d",
                l0_name, result.get("queued", 0), result.get("duplicates_skipped", 0))
    return {"l0": l0_name, **result}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--l0", help="Only seed this single L0 pillar (e.g. 'Order to Cash')")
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
        if not args.force and state.get(l0_name, {}).get("seeded"):
            logger.info("Skipping %s — already seeded (use --force to redo)", l0_name)
            continue
        result = seed_pillar(l0_name, pillar, args.count_per_l0, catalog)
        results.append(result)
        state[l0_name] = {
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
