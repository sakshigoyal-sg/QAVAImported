#!/usr/bin/env python3
"""
Generalized Module Test Case Seeder — SCM / Manufacturing / Procurement
coverage expansion (2026-07-27).

Generalizes scripts/seed_otm_test_cases.py's pattern (which was hand-built
per OTM capability area) to any module in data/oracle_module_registry.json.
Unlike OTM, most modules here have no matching L1 branch in
oracle_taxonomy.json (verified: resolve_taxonomy_processes returns [] for
most), so there is no hand-curated capability map to draft against. Instead
this script grounds generation in real retrieved Oracle documentation via
core.knowledge_service.get_context (same ChromaDB/KG retrieval every other
feature uses — no new ingestion, no new vector store), and drafts a modest
per-module test case set from that evidence, marking anything not
evidence-grounded as synthetic. Where retrieval returns nothing, the module
is skipped with a logged reason rather than letting the LLM invent content
from general knowledge — same no-invention discipline as core/nav_resolver.py.

Queued via core.knowledge_base.KnowledgeBase.queue_for_review — same
governance path as every other seed script; nothing is verified_by_human
until an SME approves it.

Usage:
    python3 scripts/seed_module_test_cases.py --module "Order Management"
    python3 scripts/seed_module_test_cases.py --module "Order Management" --count 20
    python3 scripts/seed_module_test_cases.py --pillar SCM              # every SCM module
    python3 scripts/seed_module_test_cases.py --force
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("seed_module_test_cases")

_MODEL = "claude-opus-4-6"
_DEFAULT_COUNT = 20
_REGISTRY_PATH = Path(__file__).parent.parent / "data" / "oracle_module_registry.json"
_SEED_STATE_FILE = Path(__file__).parent.parent / "data" / "module_test_case_seed_state.json"

_SYSTEM_PROMPT = """You are an Oracle Fusion Cloud QA architect drafting a modest, curated test
case set for one Oracle Fusion module, grounded ONLY in the Oracle evidence supplied below.

Do not invent Oracle Fusion functionality that isn't supported by the evidence. If the
evidence only weakly supports a capability, still draft the case but set
"synthetic_data": true and keep the scenario general rather than inventing specific
navigation, field names, or configuration values you cannot verify from the evidence.

Use a REALISTIC MIX of test types based on what the evidence actually describes — do not
force a fixed Positive/Negative/Boundary/Security template onto every capability. Favor
functional and negative/exception cases; add boundary/configuration/integration cases only
where the evidence suggests a real constraint or integration point.

Return ONLY a JSON array of test case objects, no prose, no markdown fences:
[
  {
    "tc_name": "short descriptive name",
    "capability_area": "short label for the capability area within this module (e.g. 'Order Entry', 'Pick Release')",
    "test_type": "Positive | Negative | Boundary | Exception | Configuration | Integration | Reconciliation",
    "priority": "High | Medium | Low",
    "risk": "High | Medium | Low",
    "preconditions": "setup required before this test",
    "test_data": "key test data values used, synthetic where applicable",
    "steps": [{"action": "...", "expected_result": "..."}],
    "expected_result": "overall expected outcome",
    "business_rules": "the business rule(s) this case validates, if any",
    "synthetic_data": true
  }
]
Use real Oracle Fusion Cloud navigation/terminology only where the evidence supports it;
otherwise describe the screen/action generically rather than inventing a specific path."""


def _load_registry() -> dict:
    return json.loads(_REGISTRY_PATH.read_text())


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


def _retrieve_evidence(module: str) -> list:
    from core.knowledge_service import get_context
    ctx = get_context(feature="module_seed", module=module, query=module, n_chunks=8)
    return ctx.chunks or []


def _generate_cases(module: str, pillar: str, chunks: list, count: int) -> list:
    from core.test_generator import call_ai, create_ai_client, _call_with_provider_fallback
    from core.enterprise_provider import get_enterprise_providers

    providers = get_enterprise_providers()
    if not providers:
        logger.error("No AI provider configured — cannot seed %s", module)
        return []
    provider, api_key, model = providers[0]

    evidence_block = "\n\n".join(
        f"[Evidence {i+1}] (url={(c.get('metadata') or {}).get('url', 'unknown')})\n{c.get('text', '')[:1200]}"
        for i, c in enumerate(chunks[:8])
    )
    user_prompt = f"""Oracle Fusion Pillar: {pillar}
Module: {module}

Draft {count} DISTINCT test cases for this module, grounded in the Oracle evidence below.

Oracle evidence:
{evidence_block}"""

    try:
        client = create_ai_client(provider, api_key)
        raw = _call_with_provider_fallback(
            call_ai, client, provider, model, _SYSTEM_PROMPT, user_prompt,
            max_tokens=8000, allow_tight_tpm=True, call_purpose="module_seed",
        )
        raw = raw.strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
        cases = json.loads(raw)
        return cases if isinstance(cases, list) else []
    except Exception as exc:
        logger.warning("Module test case generation failed for %s: %s", module, exc)
        return []


def _case_to_tc(case: dict, module: str) -> dict:
    return {
        "tc_name": case.get("tc_name", f"{module} case"),
        "test_type": case.get("test_type", "Positive"),
        "priority": case.get("priority", "Medium"),
        "risk": case.get("risk", "Medium"),
        "l2_process": case.get("capability_area", module),
        "process_name": module,
        "preconditions": case.get("preconditions", ""),
        "test_data": case.get("test_data", ""),
        "steps": case.get("steps", []),
        "expected_result": case.get("expected_result", ""),
        "business_rules": case.get("business_rules", ""),
        "synthetic_data": bool(case.get("synthetic_data", False)),
        "oracle_source_reference": "retrieved via core.knowledge_service.get_context",
        "source": "module_seed",
    }


def seed_module(module: str, pillar: str, count: int) -> dict:
    from core.knowledge_base import KnowledgeBase

    chunks = _retrieve_evidence(module)
    if not chunks:
        logger.info("Skipping %s — no Oracle evidence retrieved (no-invention rule)", module)
        return {"module": module, "queued": 0, "reason": "no evidence retrieved"}

    cases = _generate_cases(module, pillar, chunks, count)
    if not cases:
        return {"module": module, "queued": 0, "reason": "no cases generated"}

    tcs = [_case_to_tc(c, module) for c in cases]

    kb = KnowledgeBase()
    requirements = {
        "module": module,
        "release": "AUTO",
        "process_name": f"{module} — Coverage Expansion",
        "functional_requirements": [
            {"fr_id": f"{module[:4].upper()}-{i+1}", "description": c.get("tc_name", module)}
            for i, c in enumerate(cases)
        ],
    }
    test_data = {"test_cases": tcs}
    params = {"module": module, "oracle_release": "AUTO", "doc_type": "module_seed"}
    job_stats = {"elapsed_seconds": 0}

    result = kb.queue_for_review(requirements, test_data, params, job_stats)
    logger.info("Seeded %-35s → queued=%d duplicates_skipped=%d",
                module, result.get("queued", 0), result.get("duplicates_skipped", 0))
    return {"module": module, **result}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--module", help="Only seed this single module")
    parser.add_argument("--pillar", help="Seed every module in this registry pillar (SCM | Manufacturing | Procurement | ...)")
    parser.add_argument("--count", type=int, default=_DEFAULT_COUNT, help=f"Cases to draft per module (default {_DEFAULT_COUNT})")
    parser.add_argument("--force", action="store_true", help="Re-seed even if already done")
    args = parser.parse_args()

    registry = _load_registry()
    mods = registry["modules"]

    targets = []
    if args.module:
        targets = [(args.module, mods.get(args.module, {}).get("pillar", ""))]
    elif args.pillar:
        targets = sorted((m, v.get("pillar", "")) for m, v in mods.items() if v.get("pillar") == args.pillar)
    else:
        logger.error("Specify --module or --pillar")
        return

    state = _load_state()
    results = []
    for module, pillar in targets:
        if not args.force and state.get(module, {}).get("seeded"):
            logger.info("Skipping %s — already seeded (use --force to redo)", module)
            continue
        result = seed_module(module, pillar, args.count)
        results.append(result)
        state[module] = {
            "seeded": True,
            "seeded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "queued": result.get("queued", 0),
            "reason": result.get("reason", ""),
        }
        _save_state(state)
        time.sleep(2)

    total_queued = sum(r.get("queued", 0) for r in results)
    logger.info("Done. %d module(s) processed, %d test case(s) queued for SME review.",
                len(results), total_queued)


if __name__ == "__main__":
    main()
