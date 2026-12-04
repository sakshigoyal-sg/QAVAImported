#!/usr/bin/env python3
"""Derive testing requirements from cited Oracle knowledge (A2 step 5).

Each requirement is a fixed-template test-design statement attached to ONE cited premise (a Core HR pack statement or a module-pack
quote, with its source URL). The template, not the model, supplies the testing intent; the premise supplies the Oracle fact. This is
labelled inference ("derived_test_design"): it says what a test should cover given the cited fact, not that Oracle documents a test.
Premises shorter than 6 words are skipped, duplicates are dropped, nothing is added from memory. sme_review stays pending.
Output (CONTROLLED, derived from restricted text, never committed): testing_requirements.json under the external bundle or checkout.
Usage: build_testing_requirements.py [--root DIR] [--check]
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import knowledge_assets as ka  # noqa: E402

OUT = (ka.external_root() or ROOT) / "data" / "oracle_knowledge" / "testing_requirements.json"
MIN_WORDS = 6
TEMPLATES = {
    "rule": "Confirm the rule holds: {s}",
    "negative": "Attempt the prohibited action and confirm it is rejected: {s}",
    "exception": "Exercise the exceptional condition and confirm the behaviour: {s}",
    "precondition": "Check the prerequisite before dependent tests run: {s}",
    "configuration_readback": "Read back the configuration and confirm: {s}",
    "outcome": "Assert after the process completes: {s}",
    "integration": "Cover the cross-module or interface dependency: {s}",
    "access": "Run once as an authorised and once as an unauthorised role: {s}",
    "sequence": "Verify the steps occur in this order: {s}",
}
CORE_HR_KIND = {"business_rules": "rule", "negative_scenarios": "negative", "exceptions": "exception", "prerequisites": "precondition",
                "configuration": "configuration_readback", "expected_outcomes": "outcome", "cross_module_dependencies": "integration",
                "supported_interfaces": "integration", "security_restrictions": "access", "responsible_roles": "access", "process_sequence": "sequence"}
FACET_KIND = {"business_rules": "rule", "exceptions": "exception", "prerequisites": "precondition", "configuration": "configuration_readback",
              "security": "access", "integrations": "integration"}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _words(s: str) -> int:
    return len(s.split())


def _add(out: list, seen: set, kind: str, statement: str, url: str, where: str, premise_kind: str):
    st = _clean(statement)
    if _words(st) < MIN_WORDS or not url:
        return
    key = (kind, st.lower())
    if key in seen:
        return
    seen.add(key)
    out.append({"type": kind, "requirement": TEMPLATES[kind].format(s=st[:300]), "premise": st[:300], "premise_kind": premise_kind,
                "source_url": url, "where": where})


def filter_unusable(mods: dict) -> int:
    """Drop requirements the Package C evaluation flags as noise (see evaluate_testing_requirements.py). Returns how many were dropped."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import evaluate_testing_requirements as ev
    ev.assess(mods)
    dropped = 0
    for m, v in mods.items():
        keep = [r for r in v if ev.usable(r["_flags"])]
        dropped += len(v) - len(keep)
        for r in keep:
            r.pop("_flags", None)
        mods[m] = keep
    return dropped


def build(root: Path) -> dict:
    kd = root / "data" / "oracle_knowledge"
    mods = {}
    pack = json.loads((kd / "core_hr_functional.json").read_text(encoding="utf-8"))
    out, seen = [], set()
    for tid, t in pack["topics"].items():
        for dim, kind in CORE_HR_KIND.items():
            for it in (t.get("process_knowledge") or {}).get(dim) or []:
                _add(out, seen, kind, it.get("statement", ""), it.get("source_url", ""), f"core_hr:{tid}:{dim}", "pack_statement")
    mods["Core HR (functional pack)"] = out
    for e in json.loads((kd / "modules" / "index.json").read_text(encoding="utf-8"))["modules"]:
        mp = json.loads((kd / "modules" / e["file"]).read_text(encoding="utf-8"))
        out, seen = [], set()
        for facet, kind in FACET_KIND.items():
            for it in (mp.get("facets") or {}).get(facet) or []:
                _add(out, seen, kind, it.get("text", ""), it.get("source_url", ""), f"{e['module']}:{facet}", "verbatim_quote")
        mods[e["module"]] = out
    dropped = filter_unusable(mods)
    return {"_meta": {"quality_filter": {"dropped": dropped, "rules": "boilerplate, fused-heading fragment, fewer than 2 rare tokens, near-duplicate in module, unapproved source host"}, "purpose": "test requirements derived from cited premises by fixed templates", "label": "derived_test_design_inference",
                      "generated_by": "scripts/build_testing_requirements.py", "min_premise_words": MIN_WORDS, "sme_review": "pending",
                      "controlled": "derived from restricted Oracle text (ADR-096); never committed",
                      "reading": "a requirement says what a test should cover given the cited fact; it is not Oracle guidance and not proof the test passes"},
            "modules": mods}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ka.external_root() or ROOT))
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    res = build(Path(a.root))
    text = json.dumps(res, indent=1) + "\n"
    if a.check:
        return 0 if OUT.exists() and OUT.read_text(encoding="utf-8") == text else 1
    OUT.write_text(text, encoding="utf-8")
    n = {m: len(v) for m, v in res["modules"].items()}
    print(f"modules={len(n)} requirements={sum(n.values())} with_any={sum(1 for v in n.values() if v)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
