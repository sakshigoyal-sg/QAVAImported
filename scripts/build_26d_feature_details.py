#!/usr/bin/env python3
"""Build the per-change detail shards behind the portal Release Explorer.

For each of the 643 change-register rows this writes, from data we already hold:
  - the full Oracle write-up, parsed from the readiness-note markdown into
    sections (overview, steps to enable, tips, access, resources) and simple
    blocks (paragraph / heading / numbered list / bullet list / screenshot);
  - Oracle's own screenshots for that change, resized to webp;
  - matched test cases from our generated library (knowledge_base/test_generation),
    found by local embeddings. A change with no good match gets no match, which
    the page shows as a coverage gap rather than forcing a weak one.

No LLM call and no network. Output:
  data/release_explorer/26D/detail-<shard>.json
  data/release_explorer/26D/images/<change_id>/<n>.webp
and "sh" (shard), "tm"/"im" (match / screenshot counts) and "geo"/"tx" (countries and
tax signals found in Oracle's own text) merged into changes.json. Run
export_26d_explorer_data.py first; it rewrites changes.json from scratch.

Usage: python3 scripts/build_26d_feature_details.py [--threshold 0.5] [--no-images]
"""
import argparse
import glob
import json
import os
import re
import sys
from collections import Counter

os.environ.setdefault("HF_HUB_OFFLINE", "1")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = "/Users/shailesh.goyal/Downloads/New Oracle Prospects/Oracle 26C Automation"
REGISTER = os.path.join(EXT, "analysis/change_register.json")
CORPUS = os.path.join(EXT, "Oracle_26D_Release_Notes")
OUT_DIR = os.path.join(ROOT, "data/release_explorer/26D")
DATA = OUT_DIR
IMGS = os.path.join(OUT_DIR, "images")
KB = os.path.join(ROOT, "knowledge_base/test_generation")

SHARD = {"Enterprise Resource Planning": "erp", "Supply Chain Manufacturing": "scm",
         "Human Capital Management": "hcm", "Industries": "ind"}
SECTION_KEYS = {
    "steps to enable and configure": "enable",
    "tips and considerations": "tips",
    "access requirements": "access",
    "key resources": "resources",
}
LOGIN_RX = re.compile(r"\b(log ?in|sign ?in|username|password|navigator|home page)\b", re.I)


def inline(t):
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\(([^)]*)\)", r"\1", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)
    t = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", t)
    t = t.replace("\\", "")
    return re.sub(r"\s+", " ", t).strip()


def parse_markdown(text, md_dir, keep_img):
    """Return ({section: [blocks]}, [image_abs_paths_in_order])."""
    lines = text.splitlines()
    i, n = 0, len(lines)
    # drop the title, the Source line and the repeated H1
    while i < n and (not lines[i].strip() or lines[i].startswith("# ") or lines[i].startswith("**Source:**")):
        i += 1
    sections = {"overview": []}
    cur = "overview"
    imgs = []
    para = []

    def flush():
        if para:
            sections[cur].append(["p", inline(" ".join(para))])
            para.clear()

    def push(b):
        flush()
        sections[cur].append(b)

    while i < n:
        raw = lines[i]
        s = raw.strip()
        i += 1
        if not s:
            flush()
            continue
        if s.startswith("## "):
            flush()
            key = SECTION_KEYS.get(s[3:].strip().lower())
            cur = key or "overview"
            sections.setdefault(cur, [])
            if not key:
                push(["h", inline(s[3:])])
            continue
        m = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", s)
        if m:
            p = os.path.normpath(os.path.join(md_dir, m.group(2)))
            cap = inline(m.group(1))
            # Oracle repeats the alt text as a caption line right after the image
            j = i
            while j < n and not lines[j].strip():
                j += 1
            if j < n and inline(lines[j]) and inline(lines[j]) == cap:
                i = j + 1
            if keep_img and os.path.exists(p):
                imgs.append(p)
                push(["img", len(imgs) - 1, cap])
            continue
        if re.match(r"^\d+\.\s", s):
            flush()
            items = [inline(re.sub(r"^\d+\.\s", "", s))]
            while i < n and (re.match(r"^\s*(\d+\.|[*-])\s", lines[i]) or (lines[i].startswith("   ") and lines[i].strip())):
                items.append(inline(re.sub(r"^\s*(\d+\.|[*-])\s", "", lines[i])))
                i += 1
            push(["ol", [x for x in items if x]])
            continue
        if re.match(r"^[*-]\s", s):
            flush()
            items = [inline(s[2:])]
            while i < n and (re.match(r"^\s*[*-]\s", lines[i]) or (lines[i].startswith("   ") and lines[i].strip())):
                items.append(inline(re.sub(r"^\s*[*-]\s", "", lines[i])))
                i += 1
            push(["ul", [x for x in items if x]])
            continue
        if re.match(r"^\*\*[^*]+\*\*:?$", s):
            push(["h", inline(s)])
            continue
        para.append(s)
    flush()
    return {k: v for k, v in sections.items() if v}, imgs


COUNTRIES = {
    "United States": "United States", "U.S.": "United States", "USA": "United States",
    "United Kingdom": "United Kingdom", "UK": "United Kingdom", "Ireland": "Ireland", "India": "India",
    "Canada": "Canada", "Mexico": "Mexico", "Brazil": "Brazil", "France": "France", "Germany": "Germany",
    "Spain": "Spain", "Italy": "Italy", "Netherlands": "Netherlands", "Saudi Arabia": "Saudi Arabia",
    "United Arab Emirates": "United Arab Emirates", "UAE": "United Arab Emirates", "Australia": "Australia",
    "New Zealand": "New Zealand", "Japan": "Japan", "China": "China", "Singapore": "Singapore",
    "Poland": "Poland", "Kuwait": "Kuwait", "Oman": "Oman", "Bahrain": "Bahrain", "Qatar": "Qatar",
    "Peru": "Peru", "Chile": "Chile", "Colombia": "Colombia", "Argentina": "Argentina", "South Africa": "South Africa",
}
COUNTRY_RX = {k: re.compile(r"(?<![A-Za-z])" + re.escape(k) + r"(?![A-Za-z])") for k in COUNTRIES}
TAX_RX = re.compile(r"\b(tax|VAT|GST|withholding|statutory|legislat\w*|e-?invoic\w*|NFS-?e|fiscal|SAF-T|1099|W-?2)\b", re.I)


# Every remaining free-text field in the register that says something about a change.
# Shown on the change page as "Our analysis", each quoting the source it was read from.
ANALYSIS_FIELDS = [
    "what_changed", "customer_impact_rationale", "customer_action", "customer_impact_areas",
    "test_risk_rationale", "test_objective", "impacted_business_process",
    "ai_what_it_does", "ai_oracle_provided", "ai_customer_extensible", "ai_changes_existing_workflow", "ai_customer_setup_required",
    "integration_summary", "integration_customer_note", "integration_touches",
    "security_summary", "security_kind", "reporting_summary", "workflow_summary",
    "redwood_ui_change_kind", "redwood_navigation_changed", "redwood_locator_risk_note",
    "oracle_tags", "image_evidence", "analyst_notes", "confidence",
]


def geo_tax(r, sections):
    """Countries and tax signals Oracle's own wording supports. Countries come from the
    title, module and product area (country-specific modules such as 'Payroll for Ireland')
    and from the title, summary and opening paragraphs. Nothing is inferred beyond a literal
    match; the matched terms are kept so the page can show why a change was tagged."""
    intro = " ".join(b[1] for b in sections.get("overview", [])[:3] if b[0] == "p")
    text = " ".join([r["feature_name"], r["module"], r["product_area"], r["summary"] or "", intro])
    geo = sorted({COUNTRIES[k] for k, rx in COUNTRY_RX.items() if rx.search(text)})
    tax_hits = sorted({m.group(0).lower() for m in TAX_RX.finditer(" ".join([r["feature_name"], r["module"], r["product_area"], r["summary"] or ""]))})
    return geo, tax_hits


def clip_text(text, n):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= n:
        return text
    cut = text[:n]
    stop = max(cut.rfind(". "), cut.rfind("; "))
    return cut[: stop + 1] if stop > n * 0.5 else cut.rsplit(" ", 1)[0] + "\u2026"


def text_blocks(text):
    """Plain text with blank-line paragraphs, '1.' steps and '-'/'*' bullets -> the same block list
    parse_markdown produces. Screenshot caption lines are kept as plain lines; there is no image file."""
    blocks, para, ol, ul = [], [], [], []

    def flush():
        if para:
            blocks.append(["p", " ".join(para)]); para.clear()
        if ol:
            blocks.append(["ol", ol[:]]); ol.clear()
        if ul:
            blocks.append(["ul", ul[:]]); ul.clear()

    for raw in (text or "").splitlines():
        s = raw.strip()
        if not s:
            flush(); continue
        if s.startswith("[Screenshot]"):
            flush(); blocks.append(["p", s.replace("[Screenshot]", "Screenshot:", 1)]); continue
        m = re.match(r"^\d+[.)]\s+(.*)", s)
        if m:
            if para or ul: flush()
            ol.append(m.group(1)); continue
        m = re.match(r"^[-*\u2022]\s+(.*)", s)
        if m:
            if para or ol: flush()
            ul.append(m.group(1)); continue
        if ol or ul: flush()
        para.append(s)
    flush()
    return blocks


EXPIRY_RX = re.compile(r"\b(\d{2}[A-D])\b")


def expiry_code(text):
    m = EXPIRY_RX.search(text or "")
    return m.group(1) if m else ""


def load_testcases():
    from hashlib import md5
    seen, out = set(), []
    for f in sorted(glob.glob(os.path.join(KB, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        meta = d.get("meta") or {}
        for tc in d.get("test_cases") or []:
            name = (tc.get("tc_name") or "").strip()
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            steps = tc.get("steps") or []
            acts = [s.get("action", "") for s in steps if not LOGIN_RX.search(s.get("action", ""))]
            out.append({
                "id": tc.get("tc_id", ""),
                "name": name,
                "type": tc.get("test_type", ""),
                "pri": tc.get("priority", ""),
                "mod": meta.get("module") or "",
                "steps": len(steps),
                "text": name + ". " + "; ".join(acts[:6])[:300],
                "kb": d.get("kb_id", ""),
            })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold", type=float, default=1.5, help="cross-encoder score floor (>=3 reads as a strong match)")
    ap.add_argument("--no-images", action="store_true")
    ap.add_argument("--top", type=int, default=3)
    args = ap.parse_args()

    reg = json.load(open(REGISTER))
    from PIL import Image

    tcs = load_testcases()
    print(f"test case library: {len(tcs)} unique cases", file=sys.stderr)
    from sentence_transformers import SentenceTransformer, util
    model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
    tc_emb = model.encode([t["text"] for t in tcs], batch_size=64, convert_to_tensor=True, normalize_embeddings=True)
    q_emb = model.encode([r["feature_name"] + ". " + (r["summary"] or "")[:300] for r in reg],
                         batch_size=64, convert_to_tensor=True, normalize_embeddings=True)
    sims = util.cos_sim(q_emb, tc_emb)
    from sentence_transformers import CrossEncoder
    rerank = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")

    adv_path = os.path.join(OUT_DIR, "advisory_fields.json")
    advisory = json.load(open(adv_path))["changes"] if os.path.exists(adv_path) else {}
    extra_path = os.path.join(OUT_DIR, "advisory_extra.json")
    extra = json.load(open(extra_path))["features"] if os.path.exists(extra_path) else {}
    shards = {k: {} for k in SHARD.values()}
    stats = Counter()
    for idx, r in enumerate(reg):
        cid = r["change_id"]
        shard = SHARD.get(r["primary_listing_pillar"] if r["pillar"].startswith("Cross") else r["pillar"], "ind")
        # full write-up from the first source page that exists
        sections, imgs = {}, []
        for sf in [x.strip() for x in (r["source_files"] or "").split(";") if x.strip()]:
            p = os.path.join(CORPUS, sf)
            if os.path.isfile(p):
                sections, imgs = parse_markdown(open(p, encoding="utf-8", errors="ignore").read(),
                                                os.path.dirname(p), not args.no_images)
                break
        # screenshots Oracle lists for this change that its first page does not embed
        # (cross-listed pages carry their own copies); same files, never extra content
        seen_abs = {os.path.normpath(x) for x in imgs}
        for rel_img in [x.strip() for x in (r["associated_images"] or "").split(";") if x.strip()]:
            ap = os.path.normpath(os.path.join(CORPUS, rel_img))
            if ap not in seen_abs and os.path.isfile(ap) and not args.no_images:
                seen_abs.add(ap)
                imgs.append(ap)
                sections.setdefault("overview", []).append(["img", len(imgs) - 1, "Screenshot from Oracle's notes"])
        # screenshots -> webp
        files = []
        if imgs:
            out_dir = os.path.join(IMGS, cid)
            os.makedirs(out_dir, exist_ok=True)
            for n, ip in enumerate(imgs):
                dst = os.path.join(out_dir, f"{n}.webp")
                if not os.path.exists(dst):
                    try:
                        im = Image.open(ip)
                        im.thumbnail((1000, 1000))
                        im.convert("RGB").save(dst, "WEBP", quality=72, method=4)
                    except Exception:
                        dst = None
                files.append(f"{cid}/{n}.webp" if dst else None)
        # replace image indexes with file names; drop images that failed
        for sec in sections.values():
            for b in sec[:]:
                if b[0] == "img":
                    f = files[b[1]] if b[1] < len(files) else None
                    if f:
                        b[1] = f
                    else:
                        sec.remove(b)
        # matched test cases
        # shortlist by embedding, then rerank with a cross-encoder, which is far
        # stricter about whether a test really covers the change
        cand = sims[idx].topk(15).indices.tolist()
        q = reg[idx]["feature_name"] + ". " + (reg[idx]["summary"] or "")[:300]
        ce = rerank.predict([(q, tcs[j]["text"]) for j in cand])
        matches = []
        for sc, j in sorted(zip(ce.tolist(), cand), reverse=True)[:args.top]:
            if sc >= args.threshold:
                t = tcs[j]
                matches.append({"n": t["name"], "tid": t["id"], "ty": t["type"], "p": t["pri"], "m": t["mod"],
                                "s": t["steps"], "k": round(sc, 1)})
        an = {k: r[k] for k in ANALYSIS_FIELDS if r.get(k) not in (None, "", "none", "unknown", "unclear", False)}
        geo, tax_hits = geo_tax(r, sections)
        shards[shard][cid] = {"sec": sections, "tc": matches, "geo": geo, "tx": tax_hits, "an": an}
        if cid in advisory:
            shards[shard][cid]["ok"] = advisory[cid]
        stats["with_text"] += bool(sections)
        stats["with_images"] += bool(files)
        stats["images"] += len([f for f in files if f])
        stats["with_match"] += bool(matches)
        stats["with_geo"] += bool(geo)
        stats["with_advisory"] += cid in advisory
        stats["with_tax"] += bool(tax_hits)
        stats["strong_match"] += bool(matches and matches[0]["k"] >= 3)
        stats["shard_" + shard] += 1

    # features Oracle published that the local notes lacked: added as clearly marked, not-yet-classified changes
    extra_rows = []
    for fid, x in sorted(extra.items(), key=lambda kv: int(kv[0])):
        cid = f"26D-F{fid}"
        url = x.get("doc_url") or ""
        seg = (re.search(r"readiness/([^/]+)/", url) or [None, ""])[1]
        pillar = {"erp": "ERP", "scm": "SCM", "logistics": "SCM", "hcm": "HCM"}.get(seg, "")
        pillars = [pillar] if pillar else ["ERP", "SCM", "HCM"]
        sec = {}
        for key, blocks in (("overview", text_blocks(x.get("description"))), ("enable", text_blocks(x.get("steps_to_enable"))),
                            ("tips", text_blocks(x.get("tips"))), ("access", text_blocks(x.get("access_required")))):
            if blocks:
                sec[key] = blocks
        if x.get("key_resources"):
            sec["resources"] = [["ul", list(x["key_resources"])]]
        tags = " ".join(x.get("tags") or [])
        opt = "Opt-In" in tags or bool(x.get("opt_in_expires"))
        mods = x.get("modules") or []
        row = {"id": cid, "n": x.get("name") or cid, "p": pillars, "a": (x.get("oracle_modules") or mods or [""])[0],
               "m": (mods or x.get("oracle_modules") or [""])[0], "t": "unclassified", "s": clip_text(x.get("summary"), 300),
               "oi": x.get("oracle_impact_class") or "Not stated", "oe": "Opt In" if opt else "Not stated",
               "ci": "UNKNOWN", "ca": "unclear", "tp": "unrated", "tc": "none", "tt": [], "bp": ", ".join(x.get("business_processes") or []),
               "to": "", "ai": "", "ag": False, "rw": False, "rr": "none", "ig": "", "se": "", "re": "", "wf": False,
               "u": url, "nc": True, "sh": "ext", "im": 0, "tm": 0,
               "geo": [r for r in (x.get("regions") or []) if r and r.lower() != "global"], "tx": []}
        if x.get("opt_in_expires"):
            row["ox"] = expiry_code(x["opt_in_expires"]) or ""
        extra_rows.append(row)
        shards.setdefault("ext", {})[cid] = {"sec": sec, "tc": [], "geo": row["geo"], "tx": [], "an": {},
                                             "ok": {k: x[k] for k in ("modules", "regions", "oracle_modules", "affected_objects",
                                                                      "business_processes", "recommended_actions", "opt_in_expires",
                                                                      "introduction_release", "oracle_impact_class") if x.get(k)}}
    stats["extra_features"] = len(extra_rows)

    os.makedirs(DATA, exist_ok=True)
    for k, v in shards.items():
        with open(os.path.join(DATA, f"detail-{k}.json"), "w", encoding="utf-8") as f:
            json.dump(v, f, ensure_ascii=False, separators=(",", ":"))

    # merge shard key and counts into the list dataset
    lp = os.path.join(DATA, "changes.json")
    lst = json.load(open(lp))
    where = {cid: k for k, v in shards.items() for cid in v}
    for row in lst["rows"]:
        d = shards[where[row["id"]]][row["id"]]
        if d.get("ok", {}).get("opt_in_expires"):
            code = expiry_code(d["ok"]["opt_in_expires"])
            if code:
                row["ox"] = code
        row["sh"] = where[row["id"]]
        row["im"] = sum(1 for sec in d["sec"].values() for b in sec if b[0] == "img")
        row["tm"] = len(d["tc"])
        row["geo"] = d["geo"]
        row["tx"] = d["tx"]
    lst["rows"].extend(extra_rows)
    lst["count"] = len(lst["rows"])
    with open(lp, "w", encoding="utf-8") as f:
        json.dump(lst, f, ensure_ascii=False, separators=(",", ":"))
    print(dict(stats), file=sys.stderr)
    print("sizes KB:", {k: os.path.getsize(os.path.join(DATA, f"detail-{k}.json")) // 1024 for k in shards}, file=sys.stderr)


if __name__ == "__main__":
    main()
