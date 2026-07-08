"""
Starter Library Seeder — closes the "day-one coverage is thin" gap.

Problem: a brand-new client gets an empty test-generation KB. The match-first
engine (core.knowledge_base.find_matches_for_requirements) only pays off once
the KB has volume, so the first few jobs for a new client get zero reuse and
look no better than a bare LLM call. Competitors ship with a pre-built,
Oracle-certified library from day one.

This script pre-generates a baseline set of test cases for the canonical
Oracle Fusion modules (data/oracle_modules.json) using their key processes,
tags each with a taxonomy feature_id where one already exists, and queues them
into the SME review queue — same governance path as live generation jobs, so
nothing goes live without approval. Run once to bootstrap, and periodically to
extend coverage to modules that haven't been seeded yet.

Usage:
    python3 scripts/seed_starter_library.py                       # all modules, 3 pillars/module skip if already seeded
    python3 scripts/seed_starter_library.py --pillar Finance       # one pillar only
    python3 scripts/seed_starter_library.py --module "Accounts Payable" --force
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
logger = logging.getLogger("seed_starter_library")

_MODEL = "claude-opus-4-6"
_CASES_PER_MODULE = 6
_SEED_STATE_FILE = Path(__file__).parent.parent / "data" / "starter_library_seed_state.json"

_SYSTEM_PROMPT = """You are an Oracle Fusion Cloud QA expert generating a baseline SIT test library
for a module before any client-specific requirements exist. Cover the module's
core, universally-true processes — not client customisations.

Return ONLY a JSON array of test case objects, no prose, no markdown fences:
[
  {
    "tc_name": "short descriptive name",
    "test_type": "Positive | Negative | Boundary",
    "l2_process": "the key process this covers",
    "preconditions": "setup required before this test",
    "steps": [{"action": "...", "expected_result": "..."}],
    "expected_result": "overall expected outcome"
  }
]
Use real Oracle Fusion navigation paths and terminology. Vary the test_type
across the set — do not generate only Positive cases."""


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


def _generate_for_module(module: str, pillar_ctx: dict) -> list:
    import anthropic

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        logger.error("ANTHROPIC_API_KEY not set — cannot seed starter library")
        return []

    key_processes = pillar_ctx.get("key_processes", [])[:4]
    roles = pillar_ctx.get("roles", [])[:3]
    nav_base = pillar_ctx.get("nav_base", f"Navigator > {module}")

    user_prompt = f"""Module: {module}
Navigation base: {nav_base}
Typical roles: {', '.join(roles) or 'End User'}
Key processes to cover: {', '.join(key_processes) or module}

Generate {_CASES_PER_MODULE} baseline test cases for this module, spread across
the key processes listed above, mixing Positive/Negative/Boundary test types."""

    client = anthropic.Anthropic(api_key=api_key, timeout=180.0)
    try:
        response = client.messages.create(
            model=_MODEL,
            max_tokens=6000,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
        )
        raw = response.content[0].text.strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
        cases = json.loads(raw)
        return cases if isinstance(cases, list) else []
    except Exception as exc:
        logger.warning("Generation failed for %s: %s", module, exc)
        return []


def seed_module(module: str, pillar_name: str, pillar_ctx: dict) -> dict:
    from core.knowledge_base import KnowledgeBase

    cases = _generate_for_module(module, pillar_ctx)
    if not cases:
        return {"module": module, "queued": 0, "reason": "no cases generated"}

    for tc in cases:
        tc.setdefault("module", module)
        tc.setdefault("source", "starter_library")

    kb = KnowledgeBase()
    requirements = {
        "module": module,
        "release": "AUTO",
        "process_name": f"{module} — Baseline Coverage",
        "functional_requirements": [
            {"fr_id": f"BASELINE-{i+1}", "description": p}
            for i, p in enumerate(pillar_ctx.get("key_processes", [module])[:4])
        ],
    }
    test_data = {"test_cases": cases}
    params = {"module": module, "oracle_release": "AUTO", "doc_type": "starter_library_seed"}
    job_stats = {"elapsed_seconds": 0}

    result = kb.queue_for_review(requirements, test_data, params, job_stats)
    logger.info("Seeded %-30s → queued=%d duplicates_skipped=%d",
                module, result.get("queued", 0), result.get("duplicates_skipped", 0))
    return {"module": module, **result}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pillar", help="Only seed modules under this pillar (e.g. Finance)")
    parser.add_argument("--module", help="Only seed this single module")
    parser.add_argument("--force", action="store_true", help="Re-seed even if already done")
    args = parser.parse_args()

    modules_path = Path(__file__).parent.parent / "data" / "oracle_modules.json"
    data = json.loads(modules_path.read_text())
    data.pop("_meta", None)
    data.pop("oracle_release_notes", None)

    state = _load_state()
    results = []

    for pillar_name, pillar in data.items():
        if not isinstance(pillar, dict):
            continue
        if args.pillar and pillar_name != args.pillar:
            continue
        for module in pillar.get("modules", []):
            if args.module and module != args.module:
                continue
            if not args.force and state.get(module, {}).get("seeded"):
                logger.info("Skipping %s — already seeded (use --force to redo)", module)
                continue
            result = seed_module(module, pillar_name, pillar)
            results.append(result)
            state[module] = {"seeded": True, "seeded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              "queued": result.get("queued", 0)}
            _save_state(state)
            time.sleep(2)  # be gentle on the API

    total_queued = sum(r.get("queued", 0) for r in results)
    logger.info("Done. %d modules processed, %d test cases queued for SME review.",
                len(results), total_queued)


if __name__ == "__main__":
    main()
