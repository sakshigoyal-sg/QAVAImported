#!/usr/bin/env python3
"""Extend the Core HR pack's absence_dependencies topic from chapters ALREADY in the local corpus (no new ingestion, no model call).

The pack builder only searched guides fawhr and faigh, which barely mention absence. The local corpus also holds Absence Management,
Payroll and Time and Labor chapters. This script selects verbatim sentences from those chapters that state a prerequisite, a
cross-module dependency, a business rule, an exception or a configuration, keeps at most MAX_PER_DIM per dimension from distinct
chapters, and records each with its URL. Every quote is checked as a substring of the chapter text. statement == quote (trimmed): no
paraphrase is invented. sme_review stays pending. Writes core_hr_functional.json under the external bundle (controlled).
Usage: extend_core_hr_absence.py [--root DIR] [--dry-run]
"""
import argparse
import glob
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import knowledge_assets as ka  # noqa: E402

MODULES = {"Absence Management", "Payroll", "Time and Labor"}
TITLE = re.compile(r"absence", re.I)
MAX_PER_DIM = 4
MIN_W, MAX_W = 9, 45
RULES = {
    "prerequisites": re.compile(r"\b(must|before you|prerequisite|make sure|ensure|need to have|requires?)\b", re.I),
    "cross_module_dependencies": re.compile(r"\b(payroll|time and labor|time card|element entr|integrat|accrual|compensation)\b", re.I),
    "business_rules": re.compile(r"\b(is calculated|are calculated|determines?|depends? on|can only|only if|only when|based on)\b", re.I),
    "exceptions": re.compile(r"\b(can't|cannot|unless|except|not allowed|doesn't|does not)\b", re.I),
    "configuration": re.compile(r"\b(you (can )?(configure|define|create|set up|select)|enable|specify)\b", re.I),
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


NOISE = re.compile(r"^Chapter:|Note:|Find these settings|review the following|separate license|^For example|Overview of|following (topics|sections)|Task name|Recommended Help|Integrates into|^How (You|to)\b|\bNo Eligibility\b", re.I)
DOMAIN = re.compile(r"absence|accrual|entitlement|plan|payroll|enrol", re.I)


def sentences(text: str):
    for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", _norm(text)):
        n = len(s.split())
        if MIN_W <= n <= MAX_W and not NOISE.search(s) and DOMAIN.search(s) and not re.search(r"https?://|\{|\}|<|>|ORA_|\bfield\b.*\bvalue\b", s):
            yield s


def extract(corpus_dir: Path) -> dict:
    cands = {k: [] for k in RULES}
    chapters = {}
    for f in sorted(glob.glob(str(corpus_dir / "*.json"))):
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        mod = (d.get("meta") or {}).get("module")
        if mod not in MODULES or not TITLE.search(d.get("chapter_title", "")):
            continue
        url, title, body = d.get("chapter_url", ""), d.get("chapter_title", ""), d.get("content", "")
        chapters[url] = title
        for s in sentences(body):
            for dim, rx in RULES.items():
                if rx.search(s):
                    cands[dim].append({"statement": s, "quote": s, "source_url": url})
    out, used = {}, set()
    for dim, items in cands.items():
        picked, urls = [], set()
        for it in sorted(items, key=lambda x: (x["source_url"] in urls, abs(len(x["statement"].split()) - 22))):
            if it["source_url"] in urls or it["statement"] in used:
                continue
            picked.append(it)
            urls.add(it["source_url"])
            used.add(it["statement"])
            if len(picked) == MAX_PER_DIM:
                break
        out[dim] = picked
    return {"process_knowledge": out, "chapters": [{"guide": u.split("/")[-2], "title": t, "url": u} for u, t in chapters.items()]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ka.external_root() or ROOT))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    root = Path(a.root)
    pack_path = root / "data/oracle_knowledge/core_hr_functional.json"
    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    topic = pack["topics"]["absence_dependencies"]
    res = extract(ROOT / "knowledge_base" / "oracle_docs")  # tracked corpus in the checkout
    added = 0
    for dim, items in res["process_knowledge"].items():
        have = topic["process_knowledge"].setdefault(dim, [])
        known = {i.get("statement") for i in have}
        new = [i for i in items if i["statement"] not in known]
        have.extend(new)
        added += len(new)
    urls = {c["url"] for c in topic.get("chapters", [])}
    topic.setdefault("chapters", []).extend(c for c in res["chapters"] if c["url"] not in urls)
    topic["matched_total"] = len(topic["chapters"])
    topic["extension"] = {"script": "scripts/extend_core_hr_absence.py", "source": "chapters already in the local corpus (Absence Management, Payroll, Time and Labor)",
                          "statements_added": added, "method": "rule-based sentence selection; statement equals the verbatim quote; no model call", "sme_review": "pending"}
    topic["coverage_note"] = ("Extended from local Absence Management, Payroll and Time and Labor chapters. Plan/type setup, accrual and entitlement detail is limited to "
                              "the capped chapter excerpts; SME review pending.")
    print(f"statements_added={added} chapters={len(topic['chapters'])} per_dim={ {k: len(v) for k, v in topic['process_knowledge'].items() if v} }")
    if not a.dry_run:
        pack_path.write_text(json.dumps(pack, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
