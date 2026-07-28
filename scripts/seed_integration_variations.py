#!/usr/bin/env python3
"""
Integration Variation Seeder — expands existing library test cases with
realistic integration-touchpoint variants.

Problem: a base test case like "Create Standard Sales Order" only covers the
manual/internal path. Real implementations almost always layer integrations
on top of the core flow — shipping through a 3PL, taking payment via a
third-party gateway, receiving the order from an external system rather than
manual entry, etc. — and those integration paths need their own test
coverage, not just the base case.

This script pulls existing live, SME-approved KB test cases for a given
module as a grounding base, and drafts one Integration-type variation per
catalog entry in data/integration_catalog.json for that module — reusing the
base case's steps/preconditions as the starting point rather than inventing
from nothing (the same "ground the AI in something real" principle the
match engine already applies during live generation, core/knowledge_base.py
::find_match_for_requirement). Integration is already a first-class
test_type (core/test_generator.py), so these slot into the existing schema
with no new type needed. Queued into the SME review queue — same governance
path as everything else.

Usage:
    python3 scripts/seed_integration_variations.py --module "Order Management"
    python3 scripts/seed_integration_variations.py --module "Order Management" --force
    python3 scripts/seed_integration_variations.py                              # every module in the catalog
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
logger = logging.getLogger("seed_integration_variations")

_MODEL = "claude-opus-4-6"
_MAX_BASE_CASES = 3  # base cases pulled per module, to keep the prompt tight
_INTEGRATION_CATALOG_PATH = Path(__file__).parent.parent / "data" / "integration_catalog.json"
_SUBDIR_TG = Path(__file__).parent.parent / "knowledge_base" / "test_generation"
_SEED_STATE_FILE = Path(__file__).parent.parent / "data" / "integration_variation_seed_state.json"

_SYSTEM_PROMPT = """You are an Oracle Fusion Cloud QA expert drafting Integration-type test case
variations of an existing base test case. Each variation layers ONE named
integration touchpoint on top of the base case's flow — do not invent a
disconnected new scenario, adapt the same base flow to route through the
integration.

Return ONLY a JSON array of test case objects, no prose, no markdown fences:
[
  {
    "tc_name": "short descriptive name including the integration touchpoint",
    "preconditions": "setup required, including integration-specific setup",
    "steps": [{"action": "...", "expected_result": "..."}],
    "expected_result": "overall expected outcome"
  }
]
Use real Oracle Fusion Cloud navigation paths and terminology. Include at
least one step that explicitly verifies the integration message/callback
(e.g. an inbound confirmation updating the record, or an outbound call being
triggered), not just the base flow's ordinary steps."""


def _load_catalog() -> dict:
    return json.loads(_INTEGRATION_CATALOG_PATH.read_text())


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


def _base_cases_for_module(module: str, limit: int = _MAX_BASE_CASES) -> list:
    """Live, SME-approved test cases for this module — direct scan, same
    pattern core/taxonomy_coverage.py and approve_entry use, rather than a
    new KnowledgeBase method just for this one-off script."""
    if not _SUBDIR_TG.exists():
        return []
    cases = []
    for f in _SUBDIR_TG.glob("*.json"):
        try:
            data = json.loads(f.read_text())
        except Exception:
            continue
        if not data.get("verified_by_human"):
            continue
        if (data.get("meta", {}) or {}).get("module", "") != module:
            continue
        for tc in data.get("test_cases", []):
            if tc.get("test_type") == "Positive":
                cases.append(tc)
            if len(cases) >= limit:
                return cases
    return cases


def _generate_variations(module: str, base_cases: list, touchpoint: dict) -> list:
    from core.test_generator import call_ai, create_ai_client, _call_with_provider_fallback
    from core.enterprise_provider import get_enterprise_providers

    providers = get_enterprise_providers()
    if not providers:
        logger.error("No AI provider configured — cannot seed integration variations")
        return []
    provider, api_key, model = providers[0]

    base_block = "\n\n".join(
        f"Base case: {c.get('tc_name', '')}\n"
        f"Steps: {json.dumps(c.get('steps', []))[:800]}"
        for c in base_cases
    ) or f"(no existing approved base case found for {module} — draft a reasonable standard flow first, then apply the integration)"

    user_prompt = f"""Module: {module}
Integration touchpoint: {touchpoint['name']} ({touchpoint.get('direction', '')})
Touchpoint description: {touchpoint.get('description', '')}
Example trigger: {touchpoint.get('example_trigger', '')}

{base_block}

Draft 1 Integration-type test case variation applying this specific
touchpoint to the base flow above."""

    try:
        client = create_ai_client(provider, api_key)
        raw = _call_with_provider_fallback(
            call_ai, client, provider, model, _SYSTEM_PROMPT, user_prompt,
            max_tokens=4000, allow_tight_tpm=True, call_purpose="integration_variation_seed",
        )
        raw = raw.strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
        cases = json.loads(raw)
        return cases if isinstance(cases, list) else []
    except Exception as exc:
        logger.warning("Variation generation failed for %s / %s: %s", module, touchpoint["name"], exc)
        return []


def seed_module(module: str, touchpoints: list) -> dict:
    from core.knowledge_base import KnowledgeBase

    base_cases = _base_cases_for_module(module)
    all_tcs = []
    for touchpoint in touchpoints:
        variations = _generate_variations(module, base_cases, touchpoint)
        for tc in variations:
            tc.setdefault("test_type", "Integration")
            tc.setdefault("module", module)
            tc["integration_touchpoint"] = touchpoint["name"]
            tc["source"] = "integration_variation_seed"
        all_tcs.extend(variations)
        time.sleep(1)

    if not all_tcs:
        return {"module": module, "queued": 0, "reason": "no variations generated"}

    kb = KnowledgeBase()
    requirements = {
        "module": module,
        "release": "AUTO",
        "process_name": f"{module} — Integration Variations",
        "functional_requirements": [
            {"fr_id": f"INTVAR-{i+1}", "description": t["name"]}
            for i, t in enumerate(touchpoints)
        ],
    }
    test_data = {"test_cases": all_tcs}
    params = {"module": module, "oracle_release": "AUTO", "doc_type": "integration_variation_seed"}
    job_stats = {"elapsed_seconds": 0}

    result = kb.queue_for_review(requirements, test_data, params, job_stats)
    logger.info("Seeded %-30s → queued=%d duplicates_skipped=%d",
                module, result.get("queued", 0), result.get("duplicates_skipped", 0))
    return {"module": module, **result}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--module", help="Only seed this single module (must exist in data/integration_catalog.json)")
    parser.add_argument("--force", action="store_true", help="Re-seed even if already done")
    args = parser.parse_args()

    catalog = _load_catalog()
    catalog.pop("_meta", None)

    state = _load_state()
    results = []

    for module, touchpoints in catalog.items():
        if args.module and module != args.module:
            continue
        if not args.force and state.get(module, {}).get("seeded"):
            logger.info("Skipping %s — already seeded (use --force to redo)", module)
            continue
        result = seed_module(module, touchpoints)
        results.append(result)
        state[module] = {
            "seeded": True,
            "seeded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "queued": result.get("queued", 0),
        }
        _save_state(state)

    total_queued = sum(r.get("queued", 0) for r in results)
    logger.info("Done. %d module(s) processed, %d integration variation(s) queued for SME review.",
                len(results), total_queued)


if __name__ == "__main__":
    main()
