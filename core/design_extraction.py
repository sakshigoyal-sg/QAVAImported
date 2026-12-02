"""
Customer design-document intelligence (Phase 1.4/1.5): FDD/TDD/KDD → structured
requirements and integration dependencies, each with provenance.

The LLM proposes; deterministic code decides what is kept:

- Provenance comes from the numbered block the LLM cites (document, version,
  page, section), never from LLM-written page numbers.
- The quote must appear verbatim (whitespace-normalised) in that block, or the
  row is rejected and reported, never silently repaired.
- A status is never upgraded beyond what its own wording supports: an
  "assumed"/"TBD" quote cannot be stored as confirmed, and a label the quote
  does not support falls back to open_question.
- Conflicts (same object/field/scope, different values across documents) are
  found deterministically and marked `conflict`. They are surfaced, never
  resolved here; core/config_change.py blocks planning on them until an
  authorised decision is recorded.
- Rows from an older version of a document whose newer version is loaded are
  marked `outdated`.
"""
from __future__ import annotations

import hashlib
import logging
import re
from collections import defaultdict
from typing import Callable, Dict, List, Optional, Tuple

from core.config_platform import llm, store
from core.verification_status import INTEGRATION_STATUSES

logger = logging.getLogger(__name__)

KINDS = ("functional", "business_rule", "config_value", "role", "integration", "decision")
STATUSES = ("confirmed", "proposed", "assumption", "open_question", "conflict", "outdated")
DOC_TYPES = ("FDD", "TDD", "KDD", "WORKBOOK", "OTHER")
INTEGRATION_FIELDS = ("source_system", "target_system", "interface", "direction", "data_mapping",
                      "endpoint", "auth_method", "schedule", "dependencies", "owner")
_READINESS_FIELDS = ("endpoint", "auth_method", "data_mapping", "schedule")

_ASSUMPTION = re.compile(r"\b(assum\w*|presum\w*|expected to already|believed to)\b", re.I)
_OPEN = re.compile(r"\b(TBD|TBC|to be (?:confirmed|decided|determined|agreed)|open question|not yet "
                   r"(?:provided|known|decided|confirmed)|unknown|pending confirmation)\b|\?", re.I)
_PROPOSED = re.compile(r"\b(propos\w*|recommend\w*|suggest\w*|should consider|option)\b", re.I)
_DECISION = re.compile(r"\b(decision|decided|approved|agreed|ratified|signed off)\b", re.I)
_MANUAL = re.compile(r"\bmanual(?:ly)?\b", re.I)
_MISSING_VALUE = re.compile(r"^\s*(|missing|unknown|none|n/?a|tbd|tbc|to be confirmed|not (?:yet )?"
                            r"(?:provided|documented|known|defined))\s*\.?\s*$", re.I)

SYSTEM_PROMPT = """You extract implementation requirements from an Oracle Fusion customer design document.
You are given numbered text blocks, each with its page and section. Return ONLY JSON:
{"requirements": [ {
  "block_id": <int, the block the requirement comes from>,
  "kind": one of functional | business_rule | config_value | role | integration | decision,
  "status": one of confirmed | proposed | assumption | open_question,
  "text": short plain restatement,
  "quote": EXACT contiguous text copied from that block that states it (no paraphrase, no ellipsis),
  "target_object": Oracle Fusion object it configures, e.g. "Department" (empty if none),
  "target_field": field, e.g. "Name", "SetCode", "EffectiveStartDate", "Location" (empty if none),
  "expected_value": the value the document requires (empty if none),
  "scope": organisational scope, e.g. legal employer or business unit (empty if none),
  "integration": only for kind=integration: {"name","source_system","target_system","interface",
     "direction","data_mapping","endpoint","auth_method","schedule","dependencies","owner"}
} ] }
Rules: never invent values; use "" for anything the block does not state. Mark assumptions,
open questions (TBD, to be confirmed) and proposals as such; only statements the document presents
as decided are confirmed. One requirement per distinct statement.
Use these field names where they apply: Department -> Name, EffectiveStartDate, SetCode (the reference
data set), Location, Manager, CostCentre, LegalEmployer.
A configuration value (kind config_value or decision) states the exact value one field must hold.
Naming conventions, validation rules and policies are kind business_rule with expected_value "".
Field mappings between systems ("X maps to Y") belong to kind integration, with target_field and
expected_value "", and the mapping text in integration.data_mapping."""


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def _as_str(value) -> str:
    if isinstance(value, (list, tuple)):
        return " ".join(_as_str(v) for v in value)
    return "" if value is None else str(value)


def number_blocks(units: List[dict]) -> List[dict]:
    return [dict(u, block_id=i) for i, u in enumerate(units, 1)]


def _render_block(b: dict) -> str:
    return f"[block {b['block_id']}] page={b.get('page')} section={b.get('section_path') or '-'}\n{b['text']}\n"


def render_blocks(blocks: List[dict], limit_chars: int = 60000) -> str:
    out, used = [], 0
    for b in blocks:
        chunk = _render_block(b)
        if used + len(chunk) > limit_chars:
            break
        out.append(chunk)
        used += len(chunk)
    return "\n".join(out)


# A long design document used to be cut at the first 60,000 characters with no sign of it:
# everything after (often the interface and security chapters) was never analysed, yet the
# document showed as extracted. It is now analysed in consecutive windows (one LLM call
# each, up to this many) and anything still not covered is stated in the extraction note.
MAX_EXTRACTION_WINDOWS = 6


def split_blocks(blocks: List[dict], limit_chars: int = 60000) -> List[List[dict]]:
    """Consecutive groups of blocks that each render within ``limit_chars``."""
    windows: List[List[dict]] = []
    current: List[dict] = []
    used = 0
    for b in blocks:
        size = len(_render_block(b)) + 1
        if current and used + size > limit_chars:
            windows.append(current)
            current, used = [], 0
        current.append(b)
        used += size
    if current:
        windows.append(current)
    return windows


def _check_status(label: str, quote: str) -> Tuple[str, str]:
    label = label if label in STATUSES[:4] else "open_question"
    if _OPEN.search(quote):
        return ("open_question", "" if label == "open_question" else f"downgraded from {label}: quote is open")
    if _ASSUMPTION.search(quote):
        return ("assumption", "" if label == "assumption" else f"downgraded from {label}: quote states an assumption")
    if label == "assumption":
        return "open_question", "labelled assumption but the quote does not say so"
    if label == "proposed" and not _PROPOSED.search(quote):
        return "open_question", "labelled proposed but the quote does not say so"
    return label, ""


def validate_rows(raw_rows: List[dict], blocks: List[dict], doc_type: str) -> Tuple[List[dict], List[dict]]:
    """Return (kept, rejected). Provenance is taken from the cited block."""
    by_id = {b["block_id"]: b for b in blocks}
    kept, rejected, seen = [], [], set()
    for raw in raw_rows or []:
        if not isinstance(raw, dict):
            continue
        # The model sometimes returns a number or a list where the schema promised text.
        raw = {k: (v if k in ("block_id", "integration") or v is None or isinstance(v, str) else _as_str(v))
               for k, v in raw.items()}
        block = by_id.get(raw.get("block_id")) if isinstance(raw.get("block_id"), int) else None
        quote = (raw.get("quote") or "").strip()
        if block is None:
            rejected.append({"row": raw, "reason": "cites no valid block"})
            continue
        if len(quote) < 8 or _norm(quote) not in _norm(block["text"]):
            rejected.append({"row": raw, "reason": "quote is not verbatim text of the cited block"})
            continue
        kind = raw.get("kind") if raw.get("kind") in KINDS else "functional"
        status, note = _check_status(raw.get("status") or "", quote)
        if kind == "decision" and status == "confirmed" and not _DECISION.search(block["text"]) and doc_type != "KDD":
            kind = "business_rule"
        key = (block["block_id"], _norm(quote))
        if key in seen:
            continue
        seen.add(key)
        row = {
            "req_key": "R-" + hashlib.sha256(f"{block['block_id']}|{_norm(quote)}".encode()).hexdigest()[:10],
            "kind": kind, "status": status, "status_note": note,
            "text": (raw.get("text") or quote)[:1000],
            "quote": quote[:2000],
            "target_object": (raw.get("target_object") or "").strip()[:200],
            "target_field": canonical_field(raw.get("target_object") or "", raw.get("target_field") or "",
                                            quote if kind in CONFLICT_KINDS else "")[:200],
            "expected_value": (raw.get("expected_value") or "").strip()[:500],
            "scope": (raw.get("scope") or "").strip()[:200],
            "page": block.get("page"),
            "section_path": block.get("section_path") or "",
        }
        if kind == "integration":
            integ = raw.get("integration")
            row["integration"] = _integration_fields(integ if isinstance(integ, dict) else {}, quote, block)
        kept.append(row)
    return kept, rejected


def _integration_fields(raw: dict, quote: str, block: dict) -> dict:
    out = {"name": (raw.get("name") or "").strip()[:200] or "Unnamed integration"}
    for f in INTEGRATION_FIELDS:
        v = str(raw.get(f) or "").strip()
        out[f] = "MISSING" if _MISSING_VALUE.match(v) else v[:500]
    missing = [f for f in _READINESS_FIELDS if out[f] == "MISSING"]
    if _MANUAL.search(quote):
        out["status"] = "MANUAL_ACTION_REQUIRED"
    else:
        out["status"] = "DESIGN_INFORMATION_MISSING" if missing else "DOCUMENTED"
    assert out["status"] in INTEGRATION_STATUSES
    out.update({"page": block.get("page"), "section_path": block.get("section_path") or "", "quote": quote})
    return out


# Canonical field names per object, with the aliases documents and models use.
# Deterministic normalisation so "ReferenceDataSet" and "SetCode" are one field.
FIELD_ALIASES = {
    "department": {
        "Name": ("name", "departmentname", "department"),
        "EffectiveStartDate": ("effectivestartdate", "effectivedate", "startdate", "effectivefrom"),
        "SetCode": ("setcode", "referencedataset", "referencedatasetcode", "set", "setname", "dataset"),
        "Location": ("location", "locationcode", "locationname"),
        "Manager": ("manager", "departmentmanager"),
        "CostCentre": ("costcentre", "costcenter"),
        "LegalEmployer": ("legalemployer", "legalentity"),
    },
}
# Used only when the model left target_field empty: a phrase in the quote
# that names exactly one field.
_FIELD_PHRASES = {
    "department": (("reference data set", "SetCode"), ("effective from", "EffectiveStartDate"),
                   ("effective start", "EffectiveStartDate"), ("location is", "Location")),
}
_SCOPE_STOPWORDS = {"legal", "employer", "employers", "entity", "business", "unit", "units", "bu", "the", "for",
                    "in", "of", "all", "only", "pvt", "private", "limited", "ltd", "inc", "company", "and"}
CONFLICT_KINDS = ("config_value", "decision")


def canonical_field(obj: str, field: str, quote: str = "") -> str:
    aliases = FIELD_ALIASES.get(_norm(obj), {})
    key = re.sub(r"[^a-z]", "", (field or "").lower())
    for canon, names in aliases.items():
        if key in names:
            return canon
    if not key and quote:
        q = _norm(quote)
        for phrase, canon in _FIELD_PHRASES.get(_norm(obj), ()):
            if phrase in q:
                return canon
    return (field or "").strip()


def normalize_scope(scope: str) -> str:
    tokens = {t for t in re.split(r"[^a-z0-9]+", (scope or "").lower()) if t and t not in _SCOPE_STOPWORDS}
    return " ".join(sorted(tokens))


def conflict_key(row: dict) -> Optional[str]:
    if not (row.get("target_object") and row.get("target_field")):
        return None
    return "|".join([_norm(row["target_object"]), _norm(row["target_field"]), normalize_scope(row.get("scope", ""))])


def _scopes_compatible(a: str, b: str) -> bool:
    ta, tb = set(normalize_scope(a).split()), set(normalize_scope(b).split())
    return not ta or not tb or ta <= tb or tb <= ta


def detect_conflicts(rows: List[dict]) -> Dict[str, List[int]]:
    """Config values and decisions for the same object and field, with
    compatible scopes (one scope's words contain the other's, or one is
    unscoped), and different values. Returns {group_id: [ids]}."""
    by_field: Dict[str, List[dict]] = defaultdict(list)
    for r in rows:
        if (r["status"] in ("confirmed", "proposed", "conflict") and r.get("kind") in CONFLICT_KINDS
                and r.get("target_object") and r.get("target_field") and r.get("expected_value")):
            by_field[f"{_norm(r['target_object'])}|{_norm(r['target_field'])}"].append(r)
    out: Dict[str, List[int]] = {}
    for field_key, members in by_field.items():
        clusters: List[List[dict]] = []
        for m in members:
            home = next((c for c in clusters if all(_scopes_compatible(m.get("scope", ""), x.get("scope", ""))
                                                    for x in c)), None)
            if home is None:
                clusters.append([m])
            else:
                home.append(m)
        for c in clusters:
            if len({_norm(m["expected_value"]) for m in c}) > 1:
                gid_src = field_key + "|" + ",".join(sorted(str(m["id"]) for m in c))
                out["C-" + hashlib.sha256(gid_src.encode()).hexdigest()[:8]] = [m["id"] for m in c]
    return out


def recompute_project_conflicts(project_id: int) -> Dict[str, List[int]]:
    """Mark outdated versions, then conflicts, across all of a project's docs."""
    docs = store.list_documents(project_id)
    newest: Dict[Tuple[str, str], str] = {}
    for d in docs:
        key = (d["doc_type"], _norm(d["title"]))
        if key not in newest or _version_tuple(d["version"]) > _version_tuple(newest[key]):
            newest[key] = d["version"]
    stale_docs = {d["id"] for d in docs if d["version"] != newest[(d["doc_type"], _norm(d["title"]))]}
    rows = store.list_requirements(project_id)
    with store._conn() as c:
        for r in rows:
            if r["document_id"] in stale_docs and r["status"] != "outdated":
                c.execute("UPDATE design_requirements SET status='outdated', status_note=? WHERE id=?",
                          ("a newer version of this document is loaded", r["id"]))
            elif r["status"] == "conflict" and r["document_id"] not in stale_docs:
                c.execute("UPDATE design_requirements SET status=? WHERE id=?",
                          (r.get("extracted_status") or "open_question", r["id"]))
    rows = store.list_requirements(project_id)
    groups = detect_conflicts(rows)
    store.set_requirement_conflicts(project_id, groups)
    with store._conn() as c:
        for ids in groups.values():
            for rid in ids:
                c.execute("UPDATE design_requirements SET status='conflict' WHERE project_id=? AND id=?",
                          (project_id, rid))
    return groups


def _version_tuple(v: str) -> tuple:
    return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.\-]", v or "0"))


def extract_document(project_id: int, document_id: int, units: List[dict], doc_type: str,
                     fn: Optional[Callable] = None) -> dict:
    """Run extraction for one stored document and persist the result."""
    blocks = number_blocks(units)
    if not blocks:
        store.set_document_extraction(project_id, document_id, "FAILED", "no text found in the document")
        return {"kept": 0, "rejected": 0}
    windows = split_blocks(blocks)
    used_windows = windows[:MAX_EXTRACTION_WINDOWS]
    not_covered = sum(len(w) for w in windows[MAX_EXTRACTION_WINDOWS:])
    raw_rows: list = []
    failed_windows: List[int] = []
    for n, window in enumerate(used_windows, 1):
        try:
            data = llm.complete_json(SYSTEM_PROMPT, f"Document type: {doc_type}\n\n" + render_blocks(window),
                                     purpose="design_extraction", fn=fn)
        except Exception as e:
            logger.exception("design extraction failed (part %d of %d)", n, len(used_windows))
            if n == 1:
                store.set_document_extraction(project_id, document_id, "FAILED",
                                              f"{type(e).__name__}: extraction did not run")
                return {"kept": 0, "rejected": 0, "error": type(e).__name__}
            failed_windows.append(n)
            continue
        raw_rows.extend((data.get("requirements") if isinstance(data, dict) else data) or [])
    kept, rejected = validate_rows(raw_rows, blocks, doc_type)
    ids = store.replace_requirements(project_id, document_id, kept)
    for rid, row in zip(ids, kept):
        if row["kind"] == "integration":
            store.create_integration(project_id, document_id, dict(row["integration"], requirement_id=rid))
    groups = recompute_project_conflicts(project_id)
    note = f"{len(kept)} kept, {len(rejected)} rejected (quote not verbatim or no block)"
    unanalysed = not_covered + sum(len(used_windows[n - 1]) for n in failed_windows)
    if unanalysed:
        note += (f". PARTIAL: {unanalysed} of {len(blocks)} text blocks were not analysed "
                 f"({'document longer than the extraction limit' if not_covered else 'extraction failed for part of it'}); "
                 "requirements in that part of the document are missing.")
    store.set_document_extraction(project_id, document_id, "DONE", note)
    from core.config_platform.kg_sync import sync_design
    sync_design(project_id)
    return {"kept": len(kept), "rejected": len(rejected), "rejected_rows": rejected[:20],
            "conflict_groups": len(groups), "blocks_total": len(blocks), "blocks_not_analysed": unanalysed}


_INTERFACE_CANON = (("hdl", ("hdl", "hcm data loader")), ("fbdi", ("fbdi", "file-based data import")),
                    ("oic", ("oic", "oracle integration")), ("rest", ("rest", "api")), ("soap", ("soap",)),
                    ("file", ("sftp", "file", "csv")))
_SYSTEM_STOPWORDS = {"system", "the", "application", "app", "cloud", "oracle", "fusion"}


def _interface_canon(v: str) -> str:
    t = _norm(v)
    if t in ("", "missing"):
        return ""
    for canon, needles in _INTERFACE_CANON:
        if any(n in t for n in needles):
            return canon
    return t


def _system_tokens(v: str) -> frozenset:
    t = _norm(v)
    if t in ("", "missing"):
        return frozenset()
    return frozenset(w for w in re.split(r"[^a-z0-9]+", t) if w and w not in _SYSTEM_STOPWORDS)


def _same_integration(a: dict, b: dict) -> bool:
    """Same feed when the source systems share a name token set (one contains
    the other), the interfaces agree (or one is undocumented), and the target
    systems do not contradict each other."""
    sa, sb = a["_src"], b["_src"]
    if not sa or not sb or not (sa <= sb or sb <= sa):
        return False
    if a["_if"] and b["_if"] and a["_if"] != b["_if"]:
        return False
    ta, tb = a["_tgt"], b["_tgt"]
    return not ta or not tb or bool(ta & tb)


def consolidated_integrations(project_id: int) -> List[dict]:
    """One row per real integration, merging what different documents (and
    different lines of one document) say about it. Two passes: rows sharing an
    integration name merge first; then name groups that describe the same feed
    (_same_integration: source system, interface and target agree) merge. A
    field stays MISSING only if no document states it; every merged field keeps
    the document, page and section it came from."""
    return consolidate_integration_rows(store.list_integrations(project_id))


def consolidate_integration_rows(rows: List[dict]) -> List[dict]:
    by_name: Dict[str, dict] = {}
    for r in rows:
        g = by_name.setdefault(_norm(r["name"]) or f"row:{r['id']}",
                               {"name": r["name"], "sources": {}, "documents": set(), "requirement_ids": [],
                                "manual": False})
        g["documents"].add(r["document_id"])
        if r.get("requirement_id"):
            g["requirement_ids"].append(r["requirement_id"])
        for f in INTEGRATION_FIELDS:
            if r[f] != "MISSING" and f not in g:
                g[f] = r[f]
                g["sources"][f] = {"document_id": r["document_id"], "page": r["page"],
                                   "section_path": r["section_path"]}
        g["manual"] = g["manual"] or r["status"] == "MANUAL_ACTION_REQUIRED"

    def tokens(g):
        return {"_src": _system_tokens(g.get("source_system", "")), "_tgt": _system_tokens(g.get("target_system", "")),
                "_if": _interface_canon(g.get("interface", ""))}

    merged: List[dict] = []
    for g in by_name.values():
        home = next((m for m in merged if _same_integration(tokens(m), tokens(g))), None)
        if home is None:
            merged.append(g)
            continue
        if home["name"] == "Unnamed integration" and g["name"] != "Unnamed integration":
            home["name"] = g["name"]
        home["documents"] |= g["documents"]
        home["requirement_ids"] += g["requirement_ids"]
        home["manual"] = home["manual"] or g["manual"]
        for f in INTEGRATION_FIELDS:
            if f in g and f not in home:
                home[f] = g[f]
                home["sources"][f] = g["sources"][f]

    out = []
    for m in merged:
        for f in INTEGRATION_FIELDS:
            m.setdefault(f, "MISSING")
        missing = [f for f in _READINESS_FIELDS if m[f] == "MISSING"]
        m["status"] = ("MANUAL_ACTION_REQUIRED" if m.pop("manual", False)
                       else "DESIGN_INFORMATION_MISSING" if missing else "DOCUMENTED")
        m["missing_fields"] = missing
        m["documents"] = sorted(m["documents"])
        m["connectivity_status"] = "NOT_EXECUTED"
        m["transaction_status"] = "NOT_EXECUTED"
        out.append(m)
    return out
