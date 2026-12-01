#!/usr/bin/env python3
"""Run one benchmark arm on one split with a hard spend ceiling. Estimates first; stops if the next call could exceed the ceiling.

    python3 evaluation/oracle_benchmark/run_pilot.py --arm A|B --split dev|test [--ceiling 15] [--yes]

Arm A: generic model, no QAVA knowledge (neutral system prompt). Arm B: QAVA's current Copilot runtime path (core.copilot.rag.query_engine.answer_query:
retrieval over the live Chroma store, read-only, + role prompt). Same model (QAVA runtime default, gpt-4o), temperature 0.3 and role max_tokens as the runtime
(both arms go through the runtime's own _call_openai, wrapped only to record token usage). Arm C (improved) is added after the baselines are frozen.
Cost = recorded usage x evaluation/oracle_benchmark/pricing.json (provider page). Source-pending items are skipped. Ledger: results/spend_ledger.jsonl.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
GENERIC_SYSTEM = ("You are an Oracle Fusion Cloud applications consultant. Answer the question accurately and concisely. "
                  "If you are not sure or the detail is not something you can state reliably, say so plainly instead of guessing.")
MODEL = "gpt-4o"


def load_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except Exception:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", required=True, choices=["A", "B"])
    ap.add_argument("--split", required=True, choices=["dev", "test"])
    ap.add_argument("--ceiling", type=float, default=15.0)
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args()
    load_env()
    price = json.loads((HERE / "pricing.json").read_text())[MODEL]
    items = [i for i in json.loads((HERE / "pilot.json").read_text()) if i["split"] == a.split and i.get("status") != "source_pending"]
    if not os.environ.get("OPENAI_API_KEY"):
        print("OPENAI_API_KEY not set")
        return 2
    # estimate (assumptions stated in the output; replaced by observed usage after the first calls)
    est_in, est_out = (250, 450) if a.arm == "A" else (3000, 450)
    est = len(items) * (est_in * price["input"] + est_out * price["output"]) / 1e6
    print(json.dumps({"arm": a.arm, "split": a.split, "items": len(items), "assumed_tokens_in_out": [est_in, est_out], "estimated_usd": round(est, 3), "ceiling_usd": a.ceiling}))
    if est * 1.5 > a.ceiling:
        print("estimate with 50% margin exceeds the ceiling: refusing")
        return 3
    if not a.yes:
        print("dry run only (add --yes to call the API)")
        return 0
    from core.copilot.rag import query_engine as qe
    usage = {"in": 0, "out": 0, "cached": 0}
    real = qe._call_openai

    def counting(system, user, model, role=""):
        from openai import OpenAI
        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"], timeout=qe.LLM_TIMEOUT_SECONDS, max_retries=1)
        r = client.chat.completions.create(model=model, messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                                           temperature=0.3, max_tokens=qe._role_max_tokens(system, role))
        u = r.usage
        usage["in"] += u.prompt_tokens
        usage["out"] += u.completion_tokens
        usage["cached"] += getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0
        return r.choices[0].message.content.strip()
    qe._call_openai = counting
    spent = lambda: (usage["in"] - usage["cached"]) * price["input"] / 1e6 + usage["cached"] * price["cached_input"] / 1e6 + usage["out"] * price["output"] / 1e6  # noqa: E731
    answers, errors = {}, {}
    t0 = time.time()
    for n, it in enumerate(items):
        if n and spent() / n * (n + 1) * 1.2 > a.ceiling:
            print("stopping: projected spend would exceed the ceiling")
            break
        try:
            if a.arm == "A":
                answers[it["id"]] = counting(GENERIC_SYSTEM, it["question"], MODEL, "functional_consultant")
            else:
                answers[it["id"]] = qe.answer_query(it["question"], role="functional_consultant", provider="openai", model=MODEL)["answer"]
        except Exception as e:  # recorded, not hidden
            errors[it["id"]] = f"{type(e).__name__}: {str(e)[:160]}"
    qe._call_openai = real
    from evaluation.oracle_benchmark.scorer import aggregate
    agg = aggregate(items, answers)
    out = {"arm": a.arm, "split": a.split, "model": MODEL, "temperature": 0.3, "run_at": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(time.time() - t0),
           "items_requested": len(items), "answered": len(answers), "errors": errors, "usage_tokens": usage, "spend_usd": round(spent(), 4),
           "pricing": price, "summary": agg, "answers": answers, "sme_review": "pending"}
    (HERE / "results").mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (HERE / "results" / f"arm{a.arm}-{a.split}-{stamp}.json").write_text(json.dumps(out, indent=1) + "\n")
    with open(HERE / "results" / "spend_ledger.jsonl", "a") as f:
        f.write(json.dumps({"at": stamp, "arm": a.arm, "split": a.split, "spend_usd": out["spend_usd"], "tokens": usage, "answered": len(answers), "errors": len(errors)}) + "\n")
    print(json.dumps({k: out[k] for k in ("arm", "split", "answered", "errors", "usage_tokens", "spend_usd")} | {"summary": {k: v for k, v in agg.items() if k != "by_group"}}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
