#!/usr/bin/env python3
"""Fold the per-file extractions of the Drive advisory PDFs into one lookup keyed by Oracle feature id.

Input: a directory of batch_*.jsonl files, one JSON object per PDF (see the extraction brief in the
session that produced them): title, summary, modules, regions, oracle_modules, affected_objects,
business_processes, recommended_actions, opt_in_expires, introduction_release, oracle_impact_class,
oracle_doc_url, and (only on pages that have them) feature_id and a matched test case.

The join key is the feature id inside oracle_doc_url ("...-wn-f50688.htm" -> 50688), which is the
same id the change register carries as oracle_feature_id. Records with no usable URL fall back to a
normalised title. Nothing is invented: fields come across as extracted, and a record that matches
no change is reported, not dropped silently.

Output: data/release_explorer/26D/advisory_fields.json
Pass 2 (optional second argument): a directory of batch_*.jsonl files holding the COMPLETE text of the PDFs
whose feature is not in the change register (features Oracle published that our local notes lacked, plus
older opt-ins that stop being optional in 26D). They go to advisory_extra.json, one record per Oracle
feature id, for build_26d_feature_details.py to add as clearly marked, not-yet-classified changes.

Usage: python3 scripts/consolidate_drive_advisory.py <batch_dir> [<pass2_dir>]
"""
import glob
import json
import os
import re
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data/release_explorer/26D/advisory_fields.json")
REGISTER = ("/Users/shailesh.goyal/Downloads/New Oracle Prospects/Oracle 26C Automation/"
            "analysis/change_register.json")
KEEP = ["modules", "regions", "oracle_modules", "affected_objects", "business_processes", "recommended_actions",
        "opt_in_expires", "introduction_release", "oracle_impact_class", "matched_test_case",
        "supporting_scenarios", "severity", "category", "change_type"]


def norm(t):
    t = re.sub(r"\.pdf$", "", t or "", flags=re.I)
    t = re.sub(r"^Oracle_", "", t)
    t = re.sub(r"_\d{4}-\d{2}-\d{2}$", "", t)
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def clean(rec):
    out = {}
    for k in KEEP:
        v = rec.get(k)
        if v in (None, "", [], {}) or (isinstance(v, dict) and not any(v.values())):
            continue
        out[k] = v
    return out


def main(batch_dir):
    reg = json.load(open(REGISTER))
    by_fid = {str(r["oracle_feature_id"]): r["change_id"] for r in reg}
    by_title = defaultdict(list)
    for r in reg:
        by_title[norm(r["feature_name"])].append(r["change_id"])
    recs, bad = [], 0
    for f in sorted(glob.glob(os.path.join(batch_dir, "batch_*.jsonl"))):
        for line in open(f, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                recs.append(json.loads(line))
            except Exception:
                bad += 1
    print(f"records: {len(recs)} (unparseable lines: {bad})")
    ok = [r for r in recs if r.get("read_ok", True)]
    out, stats, unmatched, multi = {}, Counter(), [], 0
    for r in ok:
        cid = None
        m = re.search(r"-f(\d{3,8})\.htm", r.get("oracle_doc_url") or "") or re.search(r"[-_/]f(\d{4,8})\b", r.get("oracle_doc_url") or "")
        if m and m.group(1) in by_fid:
            cid, via = by_fid[m.group(1)], "url"
        else:
            hits = by_title.get(norm(r.get("title") or ""))
            if hits and len(hits) == 1:
                cid, via = hits[0], "title"
        if not cid:
            unmatched.append((r.get("title"), r.get("oracle_doc_url")))
            continue
        rec = clean(r)
        rec["via"] = via
        rec["drive_titles"] = [r.get("title")]
        if cid in out:  # same change exported twice (copies like "(1)"): keep the richer, note both
            multi += 1
            old = out[cid]
            if len(json.dumps(rec)) > len(json.dumps(old)):
                rec["drive_titles"] = old["drive_titles"] + rec["drive_titles"]
                out[cid] = rec
            else:
                old["drive_titles"] += rec["drive_titles"]
            continue
        out[cid] = rec
        stats[via] += 1
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"source": "Drive advisory PDFs, extracted per file", "count": len(out), "changes": out},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"read ok: {len(ok)}  matched changes: {len(out)}  via {dict(stats)}  duplicate exports folded: {multi}")
    print(f"unmatched PDFs: {len(unmatched)}")
    for t, u in unmatched[:40]:
        print("  -", (t or "")[:70], "|", u)
    print(f"register changes with no PDF: {len(reg) - len(out)}")


def extra(pass2_dir):
    reg = json.load(open(REGISTER))
    known = {str(r["oracle_feature_id"]) for r in reg}
    recs = []
    for f in sorted(glob.glob(os.path.join(pass2_dir, "batch_*.jsonl"))):
        for line in open(f, encoding="utf-8"):
            line = line.strip()
            if line:
                try:
                    recs.append(json.loads(line))
                except Exception:
                    pass
    out, skipped = {}, []
    for r in recs:
        if not r.get("read_ok", True):
            skipped.append(r)
            continue
        u = r.get("doc_url") or ""
        m = (re.search(r"-f(\d{3,8})(?:\.htm|\b)", u, re.I) or re.search(r"[-_/#]f(\d{4,8})\b", u, re.I)
             or re.search(r"id=[a-z0-9]+-f(\d{3,8})", u, re.I))
        if not m:
            skipped.append(r)
            continue
        fid = m.group(1)
        if fid in known:
            continue
        keep = {k: r.get(k) for k in ("name", "doc_url", "summary", "tags", "modules", "regions", "oracle_modules",
                                      "affected_objects", "business_processes", "oracle_impact_class",
                                      "introduction_release", "opt_in_expires", "recommended_actions", "description",
                                      "steps_to_enable", "tips", "access_required", "key_resources")}
        if fid not in out or len(json.dumps(keep)) > len(json.dumps(out[fid])):
            out[fid] = keep
    path = os.path.join(ROOT, "data/release_explorer/26D/advisory_extra.json")
    json.dump({"source": "Drive advisory PDFs, complete text", "count": len(out), "features": out},
              open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"pass 2: {len(recs)} records, {len(out)} distinct features not in the register, skipped/unreadable {len(skipped)}")
    for r in skipped:
        print("  skipped:", r.get("id"), (r.get("notes") or r.get("name") or "")[:80])


if __name__ == "__main__":
    main(sys.argv[1])
    if len(sys.argv) > 2:
        extra(sys.argv[2])
