"""Test intelligence for Automation Studio (Phase 3, 2026-11-10).

Builds on discovery.py (documents -> processes) and agents.py (RCA, regression,
healing). Nothing here talks HTTP; routes.py calls it. Nothing here writes to
an approved test: generated test cases become DRAFT tests with placeholders,
locator suggestions stay proposals until a person accepts them.

Responsibilities (logical agents, one module):
  analyse_documents        Document Understanding + Business Process Discovery:
                           requirements and business rules, modules, roles,
                           integrations, reports, extensions, dependencies,
                           unclear or missing information. Every item cites the
                           source line it came from.
  build_process_flow       Process Flow Generation: an editable business flow
                           (start, activities, decisions, alternate and
                           exception paths, end) kept separate from any
                           executable test.
  generate_test_designs    Test Design and Generation: test cases built only
                           from source steps and rules; expected results are
                           quoted from the source or left empty and listed as
                           missing information.
  coverage                 Coverage Analysis: computed from stored
                           requirement <-> test links only.
  regression_from_change   Regression Analysis: change text -> requirements,
                           processes and modules -> linked tests, with reasons.
  failure_analysis         Failure Analysis: the recorded evidence of one run,
                           classified, never presented as a confirmed cause.
  explain_healing          Self-Healing Assistant: why a locator suggestion was
                           made, which tests it affects, whether it has been
                           verified by a later run.

Optional AI paths (``*_ai``) go through core.config_platform.tool_llm, the
providers already configured for this deployment. Every AI claim must cite a
verbatim quote (documents) or an evidence id (runs); claims that do not are
dropped and counted. With no provider configured they raise AIUnavailable, and
the caller says so; nothing is simulated.

Oracle Fusion knowledge: module keywords below and the Oracle business process
taxonomy in data/oracle_taxonomy.json (read only). They classify what the
documents say; they never add a step, rule or expected result.
"""
from __future__ import annotations

import functools
import hashlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from core.automation_studio import discovery, store
from core.automation_studio.locators import fragility, text_similarity
from core.automation_studio.model import SCHEMA, iter_nodes, new_node_id, step_mutating
from core.automation_studio.redaction import scrub_text

logger = logging.getLogger(__name__)

TEST_TYPES = ("positive", "negative", "boundary", "validation", "exception", "integration", "end_to_end", "regression")
REQ_KINDS = ("requirement", "business_rule", "validation", "integration", "report", "extension")
PRIORITIES = ("HIGH", "MEDIUM", "LOW")
FLOW_NODE_TYPES = ("start", "activity", "decision", "validation", "end", "gap")


class AIUnavailable(RuntimeError):
    """No AI provider is configured, or none answered. Never fall back silently."""


# ── text helpers ─────────────────────────────────────────────────────────────

_STOP = set("""the a an and or of to for in on at by with from into onto this that these those is are was were be been
being it its as if then than when which who whom will shall must should can may not no yes all any each per via within
without after before once only also such their there here where has have had does did do done using use used""".split())


def _stem(w: str) -> str:
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("es") and w[-3] in "sxz":
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def _tokens(text: str) -> set:
    return set(_token_words(text))


def _token_words(text: str) -> Dict[str, str]:
    """stem -> the first word in the text with that stem (for readable reasons)."""
    out: Dict[str, str] = {}
    for w in re.findall(r"[a-z][a-z0-9]+", (text or "").casefold()):
        if len(w) >= 3 and w not in _STOP:
            out.setdefault(_stem(w), w)
    return out


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().casefold()


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text.strip())
    return [p.strip() for p in parts if len(p.strip()) >= 6]


def _sha(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


# ── Oracle Fusion knowledge (classification only) ────────────────────────────

FUSION_MODULES: List[Tuple[str, List[str]]] = [
    ("Financials", ["payables", "supplier invoice", "invoice", "payment", "receivables", "customer invoice",
                    "general ledger", "journal", "period close", "cash management", "bank statement", "reconciliation",
                    "fixed asset", "depreciation", "expense report", "subledger", "chart of accounts", "tax"]),
    ("Procurement", ["procurement", "purchase requisition", "requisition", "purchase order", "buyer", "supplier",
                     "sourcing", "negotiation", "supplier qualification", "procurement catalog", "blanket agreement"]),
    ("Supply Chain Management", ["inventory", "goods receipt", "receiving", "receiver", "shipment", "shipping",
                                 "warehouse", "order management", "sales order", "fulfillment", "manufacturing",
                                 "work order", "cost management", "transfer order", "supply planning"]),
    ("HCM", ["employee", "worker", "new hire", "hire", "onboarding", "payroll", "absence", "benefits", "recruiting",
             "candidate", "talent", "performance review", "compensation", "termination", "position", "line manager"]),
    ("Project Management", ["project costing", "project billing", "project budget", "expenditure", "billing event",
                            "project contract", "grants", "project"]),
    ("Common platform", ["sign in", "navigator", "approval workflow", "bpm", "worklist", "notification",
                         "security role", "role provisioning", "scheduled process", "ess job", "data security"]),
]
_MODULE_RES = [(name, [(t, re.compile(r"\b" + re.escape(t) + r"s?\b", re.I)) for t in terms]) for name, terms in FUSION_MODULES]

_TAX_PATH = Path(__file__).resolve().parents[2] / "data" / "oracle_taxonomy.json"
_GENERIC = {_stem(w) for w in """manage management perform process create maintain define review analyze analyse execute
administer monitor handle establish develop conduct track capture determine evaluate information data plan""".split()}


def module_scores(text: str) -> List[dict]:
    """Oracle Fusion modules named in the text, with the terms that matched."""
    out = []
    for name, terms in _MODULE_RES:
        hits = sorted({t for t, rx in terms if rx.search(text or "")})
        if hits:
            out.append({"name": name, "score": len(hits), "terms": hits})
    out.sort(key=lambda m: (-m["score"], m["name"]))
    return out


def best_module(text: str, min_score: int = 1) -> str:
    sc = module_scores(text)
    if not sc or sc[0]["score"] < min_score or (len(sc) > 1 and sc[1]["score"] == sc[0]["score"]):
        return ""
    return sc[0]["name"]


@functools.lru_cache(maxsize=1)
def _taxonomy_index() -> tuple:
    try:
        data = json.loads(_TAX_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Oracle taxonomy not available at %s", _TAX_PATH)
        return ()
    idx = []
    for fam, v in data.items():
        if fam.startswith("_") or not isinstance(v, dict):
            continue
        for l1, l2s in (v.get("l1s") or {}).items():
            if not isinstance(l2s, dict):
                continue
            for l2 in l2s:
                sig = frozenset(_tokens(l2) - _GENERIC)
                if sig and (len(sig) >= 2 or len(next(iter(sig))) >= 6):
                    idx.append((fam, v.get("code", ""), l1, l2, sig))
    return tuple(idx)


def oracle_functional_areas(text: str, top: int = 3) -> List[dict]:
    """Oracle business process families and functional areas (taxonomy L0/L1)
    whose L2 process names are fully present in the text."""
    toks = _tokens(text)
    hits: Dict[Tuple[str, str], Dict[str, list]] = {}
    for fam, code, l1, l2, sig in _taxonomy_index():
        if sig <= toks:
            hits.setdefault((fam, code), {}).setdefault(l1, []).append(l2)
    fams = []
    for (fam, code), areas in hits.items():
        n = sum(len(v) for v in areas.values())
        fams.append({"family": fam, "code": code, "matches": n,
                     "areas": sorted(({"name": a, "matched": sorted(v)[:6]} for a, v in areas.items()),
                                     key=lambda a: -len(a["matched"]))})
    fams.sort(key=lambda f: -f["matches"])
    if fams and fams[0]["matches"] >= 2:
        fams = [f for f in fams if f["matches"] >= 2]
    return fams[:top]


# ── Document understanding: requirements, rules, gaps ────────────────────────

_MODAL = re.compile(r"\b(must|shall|should|required|requires?|mandatory|only|cannot|can ?not|must not|"
                    r"not (?:be )?allowed|not permitted|at least|at most|no more than|up to|is to be|are to be)\b", re.I)
_INTEG = re.compile(r"\b(interfaces?|integrat\w*|inbound|outbound|api|rest|soap|web ?services?|file transfer|sftp|fbdi|"
                    r"hdl|ess job|middleware|oic|sent to|sends? to|received from|third[- ]party|external system)\b", re.I)
_REPORT = re.compile(r"\b(reports?|reporting|otbi|bi publisher|bip|dashboards?|analytics)\b", re.I)
_EXT = re.compile(r"\b(extensions?|customi[sz]\w*|custom (?:field|page|object|report|process)s?|vbcs|visual builder|"
                  r"paas|page composer|sandbox|flexfields?|dff|eff|personali[sz]\w*|application composer|groovy)\b", re.I)
_VALID_START = re.compile(r"^(verify|validate|ensure|confirm|check|the system (?:shows|displays)|an? (?:error|warning))\b", re.I)
_VALID = re.compile(r"\b(validat\w*|verif\w*|ensure|mandatory|required fields?|must be (?:entered|provided|selected)|"
                    r"is displayed|error message|warning)\b", re.I)
_RULE = re.compile(r"\b(if|when|unless|exceed\w*|threshold|limit|tolerance|only|greater than|less than|more than|"
                   r"above|below|within|before|after)\b", re.I)
_UNCLEAR = re.compile(r"\b(tbd|tbc|to be (?:confirmed|decided|defined|determined|agreed)|pending (?:confirmation|decision)|"
                      r"open (?:question|issue|point)|unclear|not yet (?:defined|decided|confirmed)|xxx+)\b|\?\s*$", re.I)
_VAGUE = re.compile(r"\b(appropriate|as (?:needed|required|necessary|applicable)|etc\.?|and so on|relevant|"
                    r"user[- ]friendly|quickly|timely|adequate|sufficient|various|reasonable|where possible|"
                    r"if possible|normally|usually)\b", re.I)
_DEPEND = re.compile(r"\b(after|before|once|depends on|dependent on|prerequisite|pre-requisite|requires that|"
                     r"must (?:have been|already)|prior to|only when|until)\b", re.I)
_ROLE_RE = re.compile(r"\b([A-Z][A-Za-z]+(?: [A-Z][A-Za-z]+){0,3}) role\b")
_DIRECTION = re.compile(r"\b(inbound|outbound|sent to|sends? to|send to|received from|receives? from|import\w*|export\w*)\b", re.I)
_FREQUENCY = re.compile(r"\b(daily|hourly|weekly|monthly|real[- ]time|batch|scheduled|on demand|every \w+)\b", re.I)
_NEG_WORDS = re.compile(r"\b(must not|cannot|can ?not|not (?:be )?allowed|not permitted|reject\w*|prevent\w*|block\w*|"
                        r"duplicate|invalid|only)\b", re.I)
_EXC_WORDS = re.compile(r"\b(error|exception|fails?|failure|unavailable|time[sd]? ?out|retry|retries|down)\b", re.I)
_COND_RE = re.compile(r"\b(?:(?P<subject>[a-z][a-z ]{1,30}?)\s+)?(?P<op>exceeds?|exceeding|is above|above|is below|below|"
                      r"over|under|more than|less than|greater than|at least|at most|no more than|up to|within|"
                      r"maximum of|minimum of|limit of|threshold of)\s+(?:the\s+)?"
                      r"(?P<value>[$€£]?\s?\d[\d,]*(?:\.\d+)?)\s*(?P<unit>%|percent|days?|hours?|usd|eur|gbp|inr|units?)?",
                      re.I)
_SECTION_KINDS = [("business rule", "business_rule"), ("rule", "business_rule"), ("validation", "validation"),
                  ("integration", "integration"), ("interface", "integration"), ("report", "report"),
                  ("extension", "extension"), ("customi", "extension"), ("requirement", "requirement"),
                  ("open question", "unclear"), ("open issue", "unclear"), ("question", "unclear"),
                  ("assumption", "assumption"), ("dependenc", "dependency")]


def _section_kind(heading: str) -> str:
    h = (heading or "").casefold()
    for key, kind in _SECTION_KINDS:
        if key in h:
            return kind
    return ""


def conditions(text: str) -> List[dict]:
    out = []
    for m in _COND_RE.finditer(text or ""):
        raw = re.sub(r"[^\d.]", "", m.group("value"))
        try:
            num = float(raw)
        except ValueError:
            continue
        subj = (m.group("subject") or "").strip()
        subj = subj.split()[-1] if subj else ""
        out.append({"subject": subj if subj not in _STOP else "", "operator": m.group("op").casefold(),
                    "value": m.group("value").strip(), "number": num, "unit": (m.group("unit") or "").casefold(),
                    "text": m.group(0).strip()})
    return out


def _classify(sentence: str, section_kind: str, is_step: bool) -> str:
    if _INTEG.search(sentence):
        return "integration"
    if _REPORT.search(sentence):
        return "report"
    if _EXT.search(sentence):
        return "extension"
    if section_kind in REQ_KINDS:
        return section_kind
    if _VALID_START.search(sentence):
        return "validation"
    if is_step:
        if conditions(sentence) and _RULE.search(sentence):
            return "business_rule"
        return "business_rule" if _MODAL.search(sentence) and _RULE.search(sentence) else ""
    if _MODAL.search(sentence):
        if _VALID.search(sentence):
            return "validation"
        return "business_rule" if _RULE.search(sentence) or conditions(sentence) else "requirement"
    return ""


def _iter_lines(src: dict):
    """(line_no, sentence, section_heading, is_step) for every sentence of a source."""
    section = ""
    for ln, raw in enumerate((src.get("text") or "").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        m_step = discovery._STEP_RE.match(raw)
        m_head = None if m_step else discovery._HEADING_RE.match(raw)
        if m_head and len(line.split()) <= 12 and not line.endswith("."):
            section = m_head.group(1).strip()
            continue
        body = m_step.group(1) if m_step else line.lstrip("#").strip()
        for sent in _sentences(body) or [body]:
            yield ln, sent.strip(), section, bool(m_step)


def _process_spans(processes: List[dict]) -> List[Tuple[int, int, int, int]]:
    """(process index, source id, first line, last line) of each rules process."""
    spans = []
    for i, p in enumerate(processes):
        by_src: Dict[int, List[int]] = {}
        for s in p.get("steps") or []:
            ref = s.get("source_ref") or {}
            if ref.get("source_id") is not None:
                by_src.setdefault(ref["source_id"], []).append(int(ref.get("line") or 0))
        head = p.get("heading_ref") or {}
        for sid, lines in by_src.items():
            first = min(lines + ([head["line"]] if head.get("source_id") == sid and head.get("line") else []))
            spans.append((i, sid, first, max(lines)))
    return spans


def _assign_process(req: dict, processes: List[dict], spans) -> Tuple[Optional[int], str]:
    ref = req["source_ref"]
    for i, sid, a, b in spans:
        if sid == ref["source_id"] and a <= ref["line"] <= b:
            return i, "in the same document section as the process steps"
    rwords = _token_words(req["text"])
    rt = set(rwords) - _GENERIC
    best, best_i, shared = 0, None, set()
    for i, p in enumerate(processes):
        if ref["source_id"] not in (p.get("source_ids") or []):
            continue
        pt = _tokens(p["name"] + " " + " ".join(s["name"] for s in p.get("steps") or []))
        common = rt & pt
        if len(common) > best:
            best, best_i, shared = len(common), i, common
    if best >= 3:
        return best_i, "shares the terms " + ", ".join(sorted(rwords[s] for s in shared)[:5]) + " with the process"
    return None, ""


def enrich_processes(processes: List[dict]) -> None:
    """Module, Oracle functional area and process-level gaps on each process (in place)."""
    for p in processes:
        text = p["name"] + "\n" + "\n".join(s["name"] for s in p.get("steps") or [])
        p["module"] = best_module(text)
        fams = oracle_functional_areas(text, top=2)
        p["functional_area"] = fams[0]["areas"][0]["name"] if fams and fams[0]["areas"] else ""
        meta = dict(p.get("meta") or {})
        meta["oracle"] = fams
        meta["module_terms"] = (module_scores(text)[:1] or [{}])[0].get("terms", [])
        meta["gaps"] = process_gaps(p)
        p["meta"] = meta


def process_gaps(p: dict) -> List[dict]:
    steps = p.get("steps") or []
    gaps = []
    if steps and not any(s.get("kind") == "validation" or s.get("expected") for s in steps):
        gaps.append({"type": "missing", "issue": "No expected result or verification is stated for this process, so a "
                                                  "test cannot confirm the business outcome without one.",
                     "source_ref": (steps[-1].get("source_ref") if steps else None)})
    all_text = " ".join(s["name"] for s in steps).casefold()
    for s in steps:
        if re.search(r"\bapprov\w*", s["name"], re.I) and not re.search(r"reject|not approved|otherwise|else|return",
                                                                         all_text, re.I):
            gaps.append({"type": "missing", "issue": f"What happens when '{s['name'][:80]}' is not approved is not "
                                                      "described.", "source_ref": s.get("source_ref")})
            break
    no_actor = [s for s in steps if not s.get("actors") and s.get("kind") != "validation"]
    if no_actor:
        gaps.append({"type": "missing", "issue": f"The role performing {len(no_actor)} step(s) is not stated (first: "
                                                  f"'{no_actor[0]['name'][:70]}').",
                     "source_ref": no_actor[0].get("source_ref")})
    return gaps


def analyse_documents(sources: List[dict], processes: List[dict]) -> dict:
    """Requirements (with the index of the process they belong to) and the
    discovery summary. Deterministic; each item carries a source_ref."""
    spans = _process_spans(processes)
    reqs: List[dict] = []
    unclear, deps, integrations, reports, extensions, assumptions = [], [], [], [], [], []
    roles: Dict[str, dict] = {}
    module_ev: Dict[str, dict] = {}
    seen = set()
    for src in sources:
        for ln, sent, section, is_step in _iter_lines(src):
            ref = {"source_id": src["id"], "line": ln, "quote": sent[:300]}
            for m in module_scores(sent):
                ev = module_ev.setdefault(m["name"], {"name": m["name"], "terms": set(), "evidence": []})
                new = set(m["terms"]) - ev["terms"]
                if new and len(ev["evidence"]) < 4:
                    ev["evidence"].append({"terms": sorted(new), "source_ref": ref})
                ev["terms"] |= set(m["terms"])
            for a in discovery._actors(sent):
                roles.setdefault(a, {"name": a, "source_ref": ref})
            for m in _ROLE_RE.finditer(sent):
                roles.setdefault(m.group(1), {"name": m.group(1), "source_ref": ref})
            skind = _section_kind(section)
            if skind == "unclear" or _UNCLEAR.search(sent):
                unclear.append({"type": "unclear", "issue": "Marked in the document as open or still to be confirmed.",
                                "source_ref": ref})
                continue
            if skind == "assumption":
                assumptions.append({"text": sent, "source_ref": ref})
                continue
            if _DEPEND.search(sent) or skind == "dependency":
                deps.append({"text": sent, "source_ref": ref})
            kind = _classify(sent, skind, is_step)
            if not kind:
                continue
            key = (src["id"], _norm(sent))
            if key in seen:
                continue
            seen.add(key)
            r = {"kind": kind, "text": sent, "source_ref": ref, "conditions": conditions(sent),
                 "module": best_module(sent), "source_id": src["id"], "generated_by": "rules",
                 "fingerprint": _sha("req", src["id"], _norm(sent)), "meta": {"section": section}}
            vague = _VAGUE.search(sent)
            if vague:
                unclear.append({"type": "vague", "issue": f"Vague wording ('{vague.group(0)}'): the expected behaviour "
                                                          "cannot be tested exactly as written.", "source_ref": ref})
            if kind == "integration":
                missing = [w for w, rx in (("direction (inbound or outbound)", _DIRECTION), ("frequency", _FREQUENCY))
                           if not rx.search(sent)]
                r["meta"]["missing"] = missing
                integrations.append({"text": sent, "source_ref": ref, "missing": missing})
                if missing:
                    unclear.append({"type": "missing", "issue": f"Integration detail not stated: {', '.join(missing)}.",
                                    "source_ref": ref})
            elif kind == "report":
                reports.append({"text": sent, "source_ref": ref})
            elif kind == "extension":
                extensions.append({"text": sent, "source_ref": ref})
            reqs.append(r)
    for r in reqs:
        idx, basis = _assign_process(r, processes, spans)
        r["process_index"] = idx
        if idx is not None:
            r["meta"]["process_basis"] = basis
            if not r["module"]:
                r["module"] = processes[idx].get("module") or ""
            r["functional_area"] = processes[idx].get("functional_area") or ""
    for i, p in enumerate(processes):
        for g in (p.get("meta") or {}).get("gaps") or []:
            unclear.append(dict(g, process=p["name"], process_index=i))
    all_text = "\n".join(s.get("text") or "" for s in sources)
    mods = sorted(({"name": v["name"], "score": len(v["terms"]), "terms": sorted(v["terms"]), "evidence": v["evidence"]}
                   for v in module_ev.values()), key=lambda m: -m["score"])
    families: Dict[str, int] = {}
    for p in processes:
        if p.get("domain"):
            families[p["domain"]] = families.get(p["domain"], 0) + 1
    summary = {
        "modules": mods,
        "functional_areas": oracle_functional_areas(all_text),
        "process_families": [{"name": k, "processes": v} for k, v in sorted(families.items(), key=lambda kv: -kv[1])],
        "roles": sorted(roles.values(), key=lambda r: r["name"]),
        "integrations": integrations, "reports": reports, "extensions": extensions,
        "dependencies": deps[:60], "assumptions": assumptions[:60], "unclear": unclear[:120],
        "counts": {"requirements": len(reqs), "business_rules": sum(1 for r in reqs if r["kind"] == "business_rule"),
                   "validations": sum(1 for r in reqs if r["kind"] == "validation"), "processes": len(processes),
                   "integrations": len(integrations), "reports": len(reports), "extensions": len(extensions),
                   "unclear": len(unclear), "roles": len(roles)},
        "knowledge_basis": "Modules and functional areas are classified from the document wording against QAVA's "
                           "Oracle Fusion module terms and the Oracle business process taxonomy; they add no steps.",
    }
    return {"requirements": reqs, "summary": summary}


# ── AI provider boundary ─────────────────────────────────────────────────────

def get_llm() -> Callable:
    from core.config_platform.tool_llm import chat_turn
    return chat_turn


def ai_status() -> dict:
    try:
        from core.config_platform.tool_llm import _candidates
        names = sorted({p for p, _, _ in _candidates({})})
    except Exception as e:  # provider settings unreadable
        logger.warning("AI provider status unavailable: %s", type(e).__name__)
        return {"available": False, "providers": [], "reason": "The AI provider settings could not be read."}
    return {"available": bool(names), "providers": names,
            "reason": "" if names else "No AI provider is configured for this deployment. A platform administrator "
                                       "adds one under Platform API keys; rule-based analysis still works."}


def _tool_call(llm: Optional[Callable], system: str, tool: dict, text: str, max_tokens: int = 6000) -> Tuple[dict, dict]:
    llm = llm or get_llm()
    try:
        out = llm(system, [tool], [{"role": "user", "content": [{"type": "text", "text": text}]}], {}, max_tokens)
    except Exception as e:
        from core.config_platform.tool_llm import NoToolProvider
        if isinstance(e, NoToolProvider):
            raise AIUnavailable(ai_status()["reason"] or "No AI provider answered.") from e
        raise AIUnavailable(f"The AI provider did not answer ({type(e).__name__}).") from e
    calls = [b for b in out.get("content") or [] if b.get("type") == "tool_use" and b.get("name") == tool["name"]]
    if not calls:
        raise AIUnavailable("The AI provider answered without a structured result.")
    return calls[0].get("input") or {}, {"provider": out.get("provider"), "model": out.get("model")}


_REQ_TOOL = {
    "name": "report_requirements",
    "description": "Report the requirements, business rules and unclear points stated in the documents.",
    "input_schema": {"type": "object", "properties": {
        "requirements": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "kind": {"type": "string", "enum": list(REQ_KINDS)},
            "source_id": {"type": "integer"},
            "quote": {"type": "string", "description": "Exact text copied from the source"}},
            "required": ["text", "kind", "source_id", "quote"]}},
        "unclear": {"type": "array", "items": {"type": "object", "properties": {
            "issue": {"type": "string"}, "source_id": {"type": "integer"}, "quote": {"type": "string"}},
            "required": ["issue", "source_id", "quote"]}}},
        "required": ["requirements"]},
}


def extract_requirements_ai(sources: List[dict], llm: Optional[Callable] = None) -> Tuple[List[dict], List[dict], dict]:
    from core.automation_studio.discovery import fenced_sources
    doc = fenced_sources(sources, 60000)
    system = ("You read enterprise business documents (FDD, BRD, SOP, process maps, release notes) for test design. "
              "Report only requirements, business rules, validations, integrations, reports and extensions the "
              "documents actually state, and points the documents leave unclear. Every item must include a quote "
              "copied exactly from the source. Never add rules, values, navigation or expected results.")
    data, meta = _tool_call(llm, system, _REQ_TOOL, doc)
    by_id = {s["id"]: s for s in sources}
    reqs, unclear, dropped = [], [], 0
    for it in data.get("requirements") or []:
        src = by_id.get(it.get("source_id"))
        quote = (it.get("quote") or "").strip()
        line = discovery._find_quote(src["text"], quote) if src and quote else None
        if line is None or it.get("kind") not in REQ_KINDS:
            dropped += 1
            continue
        text = (it.get("text") or quote).strip()[:600]
        reqs.append({"kind": it["kind"], "text": text, "conditions": conditions(quote),
                     "source_ref": {"source_id": src["id"], "line": line, "quote": quote[:300]},
                     "module": best_module(quote), "source_id": src["id"], "generated_by": "ai",
                     "fingerprint": _sha("req", src["id"], _norm(quote)), "meta": {}})
    for it in data.get("unclear") or []:
        src = by_id.get(it.get("source_id"))
        quote = (it.get("quote") or "").strip()
        line = discovery._find_quote(src["text"], quote) if src and quote else None
        if line is None:
            dropped += 1
            continue
        unclear.append({"type": "unclear", "issue": (it.get("issue") or "")[:300], "generated_by": "ai",
                        "source_ref": {"source_id": src["id"], "line": line, "quote": quote[:300]}})
    return reqs, unclear, dict(meta, dropped_unsupported_items=dropped)


def merge_ai_requirements(analysis: dict, ai_reqs: List[dict], ai_unclear: List[dict], processes: List[dict]) -> int:
    """Add AI-found items not already found by the rules (same source line)."""
    have = {(r["source_ref"]["source_id"], r["source_ref"]["line"]) for r in analysis["requirements"]}
    fps = {r["fingerprint"] for r in analysis["requirements"]}
    spans = _process_spans(processes)
    added = 0
    for r in ai_reqs:
        key = (r["source_ref"]["source_id"], r["source_ref"]["line"])
        if key in have or r["fingerprint"] in fps:
            continue
        idx, basis = _assign_process(r, processes, spans)
        r["process_index"] = idx
        if idx is not None:
            r["meta"]["process_basis"] = basis
            r["module"] = r["module"] or processes[idx].get("module") or ""
            r["functional_area"] = processes[idx].get("functional_area") or ""
        analysis["requirements"].append(r)
        have.add(key)
        fps.add(r["fingerprint"])
        added += 1
    analysis["summary"]["unclear"] = (analysis["summary"]["unclear"] + ai_unclear)[:160]
    analysis["summary"]["counts"]["requirements"] = len(analysis["requirements"])
    analysis["summary"]["counts"]["unclear"] = len(analysis["summary"]["unclear"])
    return added


# ── Process flow generation ──────────────────────────────────────────────────

_SPLIT_RE = re.compile(r"\s*;\s*|\s*,?\s+(?=(?:if|when|unless|otherwise)\b)", re.I)
_DATA_RE = re.compile(r"\b(?:enters?|creates?|records?|selects?|submits?|attach(?:es)?|receives?|updates?|uploads?|"
                      r"raises?|books?|posts?)\s+(?:the|a|an|new|each)?\s*([a-z][\w-]*(?:\s+[a-z][\w-]*){0,3})", re.I)
_DATA_STOP = re.compile(r"\s+(?:for|from|and|with|in|to|on|if|when|into|by|against|it|as|of)\b.*$", re.I)


def split_condition(text: str) -> Tuple[str, str]:
    """('Manager approves the requisition', 'if the amount exceeds 5000 it is rejected')."""
    parts = _SPLIT_RE.split(text, maxsplit=1)
    if len(parts) == 2 and parts[1].strip() and re.match(r"(if|when|unless|otherwise)\b", parts[1].strip(), re.I):
        return parts[0].strip().rstrip(","), parts[1].strip()
    if len(parts) == 2 and parts[1].strip() and re.search(r"\b(if|when|unless|otherwise|reject\w*)\b", parts[1], re.I):
        return parts[0].strip().rstrip(","), parts[1].strip()
    return text.strip(), ""


def data_items(text: str) -> List[str]:
    out = []
    for m in _DATA_RE.finditer(text or ""):
        item = _DATA_STOP.sub("", m.group(1)).strip()
        if item and item.casefold() not in _STOP and len(item) > 2 and item not in out:
            out.append(item)
    return out


def _is_decision(s: dict) -> bool:
    """A step that decides between paths: it states a condition ("if", "when",
    "unless") or its verb is a decision ("approves", "rejects"). A step that only
    mentions an approved document ("from the approved requisition") is not."""
    name = s.get("name") or ""
    return bool(split_condition(name)[1]) or bool(re.search(r"\b(approves?|rejects?|decides?|declines?)\b", name, re.I))


def build_process_flow(process: dict, requirements: Iterable[dict] = ()) -> dict:
    """Business process flow from the process's own steps. Validation steps
    become the expected outputs of the activity before them; decision steps
    get an alternate path; negative wording gets an exception path. Nothing is
    added that the steps do not say."""
    steps = process.get("steps") or []
    reqs = list(requirements)
    by_line = {}
    for r in reqs:
        ref = r.get("source_ref") or {}
        by_line.setdefault((ref.get("source_id"), ref.get("line")), []).append(r)
    nodes: List[dict] = [{"id": "start", "type": "start", "label": "Start", "source_ref": None}]
    edges: List[dict] = []
    prev, prev_type = "start", "start"
    last_activity: Optional[dict] = None

    def edge(a, b, label="", path="main"):
        edges.append({"id": f"e{len(edges) + 1}", "from": a, "to": b, "label": label, "path": path})

    def reqs_for(s):
        ref = s.get("source_ref") or {}
        return [{"key": r.get("req_key", ""), "id": r.get("id"), "kind": r.get("kind")}
                for r in by_line.get((ref.get("source_id"), ref.get("line")), [])]

    for s in steps:
        ref = s.get("source_ref")
        actor = (s.get("actors") or [""])[0]
        if s.get("kind") == "validation" and last_activity is not None:
            last_activity["validations"].append({"text": s["name"], "source_ref": ref, "requirements": reqs_for(s)})
            last_activity["outputs"].append(s["name"])
            continue
        main, cond = split_condition(s["name"]) if (_is_decision(s) or s.get("negative")) else (s["name"], "")
        nid = f"n{len(nodes)}"
        ntype = "decision" if _is_decision(s) else "validation" if s.get("kind") == "validation" else "activity"
        node = {"id": nid, "type": ntype, "label": main[:200], "actor": actor, "step_id": s.get("id"),
                "kind": s.get("kind"), "inputs": data_items(s["name"]), "outputs": [], "validations": [],
                "conditions": conditions(s["name"]), "requirements": reqs_for(s), "source_ref": ref,
                "depends_on": [prev] if prev != "start" else []}
        nodes.append(node)
        edge(prev, nid, "Approved" if prev_type == "decision" else "")
        if ntype == "decision":
            if cond or re.search(r"reject|not approved|otherwise", s["name"], re.I):
                alt = f"n{len(nodes)}"
                nodes.append({"id": alt, "type": "end", "label": f"Ends: {cond or s['name']}"[:200], "path": "alternate",
                              "source_ref": ref, "conditions": conditions(cond or s["name"])})
                edge(nid, alt, cond[:80] if cond else "Not approved", "alternate")
            else:
                gap = f"n{len(nodes)}"
                nodes.append({"id": gap, "type": "gap", "label": "Alternate outcome not described in the source",
                              "source_ref": ref})
                edge(nid, gap, "Otherwise", "alternate")
        elif s.get("negative") and cond:
            exc = f"n{len(nodes)}"
            nodes.append({"id": exc, "type": "end", "label": f"Exception: {cond}"[:200], "path": "exception",
                          "source_ref": ref, "conditions": conditions(cond)})
            edge(nid, exc, cond[:80], "exception")
        elif s.get("negative"):
            node["exception_note"] = s["name"]
        prev, prev_type = nid, ntype
        last_activity = node if ntype != "validation" else last_activity
    nodes.append({"id": "end", "type": "end", "label": "End", "source_ref": None})
    edge(prev, "end", "Approved" if prev_type == "decision" else "")
    return {"version": 1, "process_id": process.get("id"), "nodes": nodes, "edges": edges, "edited": False,
            "generated_at": time.time(), "generated_by": "rules",
            "note": "Business process flow: what the documents describe. It is not an automated test; send it to the "
                    "Flow Builder to start one, then record each step in the application."}


def validate_process_flow(flow: Any) -> List[str]:
    problems: List[str] = []
    if not isinstance(flow, dict):
        return ["The process flow must be an object"]
    nodes, edges = flow.get("nodes"), flow.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return ["The process flow needs nodes and edges"]
    if len(nodes) > 400 or len(edges) > 800:
        return ["The process flow is too large"]
    ids = set()
    for n in nodes:
        if not isinstance(n, dict) or not isinstance(n.get("id"), str) or not n["id"] or len(n["id"]) > 40:
            problems.append("Every node needs a short text id")
            continue
        if n["id"] in ids:
            problems.append(f"Duplicate node id {n['id']}")
        ids.add(n["id"])
        if n.get("type") not in FLOW_NODE_TYPES:
            problems.append(f"Node {n['id']} has an unknown type")
        if not isinstance(n.get("label", ""), str) or len(n.get("label") or "") > 300:
            problems.append(f"Node {n['id']} needs a label of at most 300 characters")
        for k in ("inputs", "outputs"):
            v = n.get(k, [])
            if not isinstance(v, list) or any(not isinstance(x, str) or len(x) > 300 for x in v):
                problems.append(f"Node {n['id']}: {k} must be a list of short texts")
    starts = [n for n in nodes if isinstance(n, dict) and n.get("type") == "start"]
    if len(starts) != 1:
        problems.append("A process flow has exactly one start")
    if not any(isinstance(n, dict) and n.get("type") == "end" for n in nodes):
        problems.append("A process flow needs at least one end")
    out: Dict[str, List[str]] = {}
    for e in edges:
        if not isinstance(e, dict) or e.get("from") not in ids or e.get("to") not in ids:
            problems.append("Every connection must join two existing nodes")
            continue
        if e.get("path", "main") not in ("main", "alternate", "exception"):
            problems.append("A connection path is main, alternate or exception")
        out.setdefault(e["from"], []).append(e["to"])
    if starts and not problems:
        seen, todo = set(), [starts[0]["id"]]
        while todo:
            x = todo.pop()
            if x not in seen:
                seen.add(x)
                todo += out.get(x, [])
        lost = [n["id"] for n in nodes if n["id"] not in seen]
        if lost:
            problems.append(f"{len(lost)} node(s) cannot be reached from the start: {', '.join(lost[:5])}")
    return problems


def main_path(flow: dict) -> List[dict]:
    by_id = {n["id"]: n for n in flow.get("nodes") or []}
    nxt: Dict[str, List[dict]] = {}
    for e in flow.get("edges") or []:
        nxt.setdefault(e["from"], []).append(e)
    start = next((n for n in by_id.values() if n.get("type") == "start"), None)
    out, cur, seen = [], start, set()
    while cur and cur["id"] not in seen:
        seen.add(cur["id"])
        out.append(cur)
        cand = [e for e in nxt.get(cur["id"], []) if e.get("path", "main") == "main"] or nxt.get(cur["id"], [])[:1]
        cur = by_id.get(cand[0]["to"]) if cand else None
    return out


def flow_to_definition(flow: dict, process: dict, components: List[dict], application: str,
                       sign_in_component: Optional[int] = None) -> dict:
    """Automation draft from a (reviewed, possibly edited) business flow. Each
    activity becomes a stage with a 'record this step' placeholder (or a
    matching component); decisions and alternate paths become notes the author
    turns into conditions. Approval stays blocked until every placeholder is
    recorded or checked."""
    nodes: List[dict] = []
    if sign_in_component:
        nodes.append({"id": new_node_id(), "type": "component", "component_id": sign_in_component,
                      "component_name": "Sign in & open task", "inputs": {}})
    by_id = {n["id"]: n for n in flow.get("nodes") or []}
    branches: Dict[str, List[dict]] = {}
    for e in flow.get("edges") or []:
        if e.get("path") in ("alternate", "exception"):
            branches.setdefault(e["from"], []).append(e)
    for n in main_path(flow):
        if n.get("type") in ("start", "end"):
            continue
        children: List[dict] = []
        label = n.get("label") or ""
        if n["type"] == "decision":
            children.append({"id": new_node_id(), "type": "comment", "todo": "record",
                             "text": f"Record this step in the application: {label}"})
            children.append({"id": new_node_id(), "type": "comment", "todo": "verify",
                             "text": f"Decision in the business process: {label}. Add the condition once the "
                                     "application rule is known."})
        elif n["type"] == "gap":
            children.append({"id": new_node_id(), "type": "comment", "todo": "verify",
                             "text": f"Not described in the source: {label}. Confirm with the business before automating."})
        else:
            match = max(((text_similarity(label, c["name"]), c) for c in components if not c.get("is_system")),
                        key=lambda t: t[0], default=(0.0, None))
            if match[1] is not None and match[0] >= 0.5:
                children.append({"id": new_node_id(), "type": "component", "component_id": match[1]["id"],
                                 "component_name": match[1]["name"], "inputs": {}})
            else:
                children.append({"id": new_node_id(), "type": "comment", "todo": "record",
                                 "text": f"Record this step in the application: {label}"})
        for v in n.get("validations") or []:
            children.append({"id": new_node_id(), "type": "comment", "todo": "verify",
                             "text": f"Add a verification for: {v.get('text', '')}"})
        if n.get("type") == "validation":
            children.append({"id": new_node_id(), "type": "comment", "todo": "verify",
                             "text": f"Add a verification for: {label}"})
        if n.get("inputs"):
            children.append({"id": new_node_id(), "type": "comment",
                             "text": "Data named in the source: " + ", ".join(n["inputs"])})
        for e in branches.get(n["id"], []):
            target = by_id.get(e["to"]) or {}
            children.append({"id": new_node_id(), "type": "comment",
                             "text": f"{'Alternate' if e.get('path') == 'alternate' else 'Exception'} path in the "
                                     f"business process (not automated here): {e.get('label') or ''} → "
                                     f"{target.get('label', '')}"})
        nodes.append({"id": new_node_id(), "type": "group", "name": label[:90] or "Step", "children": children,
                      "source_ref": n.get("source_ref") or {}, "kind": n.get("kind") or n["type"]})
    return {"schema": SCHEMA, "application": application, "parameters": [], "nodes": nodes}


# ── Test case generation ─────────────────────────────────────────────────────

def _design_steps(steps: List[dict], idx: List[int], split_decisions: bool = True) -> List[dict]:
    out: List[dict] = []
    for i in idx:
        s = steps[i]
        ref = s.get("source_ref")
        if s.get("kind") == "validation" and out:
            prev = out[-1]
            prev["expected"] = (prev["expected"] + "; " if prev["expected"] else "") + s["name"]
            prev["expected_refs"].append(ref)
            prev["step_ids"].append(s.get("id"))
            continue
        action = split_condition(s["name"])[0] if split_decisions and (_is_decision(s) or s.get("negative")) else s["name"]
        exp = s["name"] if s.get("kind") == "validation" else ""
        out.append({"action": action if s.get("kind") != "validation" else f"Check: {s['name']}", "expected": exp,
                    "actor": (s.get("actors") or [""])[0], "source_ref": ref, "expected_refs": [ref] if exp else [],
                    "step_ids": [s.get("id")]})
    for n, d in enumerate(out, 1):
        d["n"] = n
    return out


def _req_ids_for(design_steps: List[dict], reqs_by_line: Dict[tuple, List[dict]]) -> List[int]:
    ids = []
    for d in design_steps:
        for ref in [d.get("source_ref")] + list(d.get("expected_refs") or []):
            for r in reqs_by_line.get(((ref or {}).get("source_id"), (ref or {}).get("line")), []):
                if r["id"] not in ids:
                    ids.append(r["id"])
    return ids


def _preconditions(design_steps: List[dict], process: dict, start_index: int = 0) -> List[str]:
    pre, seen = [], set()
    for d in design_steps:
        a = d.get("actor")
        if a and a not in seen:
            seen.add(a)
            pre.append(f"A test user with the {a} role can sign in to a non-production environment")
    return pre


def _boundary_values(c: dict) -> List[dict]:
    n = c["number"]
    step = 0.01 if "." in c["value"] else 1
    fmt = (lambda x: f"{x:,.2f}") if step < 1 else (lambda x: f"{int(x):,}")
    op = c["operator"]
    strict_gt = op in ("exceed", "exceeds", "exceeding", "above", "is above", "over", "more than", "greater than")
    ge = op in ("at least", "minimum of")
    le = op in ("at most", "no more than", "up to", "within", "maximum of", "limit of", "threshold of")
    lt = op in ("below", "is below", "under", "less than")
    rows = []
    for v in (n - step, n, n + step):
        meets = (v > n) if strict_gt else (v >= n) if ge else (v <= n) if le else (v < n) if lt else None
        rows.append({"value": fmt(v), "meets_condition": meets})
    return rows


def _overlap(design: dict, others: List[dict], tests: List[dict], test_text: Dict[int, str]) -> Tuple[Optional[int], list]:
    toks = _tokens(" ".join(f"{s['action']} {s.get('expected', '')}" for s in design["steps"]))
    dup, overlaps = None, []
    for o in others:
        if o.get("status") == "REJECTED" or o.get("fingerprint") == design["fingerprint"]:
            continue
        ot = _tokens(" ".join(f"{s.get('action', '')} {s.get('expected', '')}" for s in o.get("steps") or []))
        sim = _jaccard(toks, ot)
        if sim >= 0.9 and o.get("test_type") == design["test_type"] and o.get("id"):
            dup = dup or o["id"]
            overlaps.append({"design_id": o["id"], "key": o.get("design_key"), "similarity": round(sim, 2),
                             "kind": "duplicate"})
        elif sim >= 0.6 and o.get("id"):
            overlaps.append({"design_id": o["id"], "key": o.get("design_key"), "similarity": round(sim, 2),
                             "kind": "overlap"})
    for t in tests:
        sim = _jaccard(toks, _tokens(test_text.get(t["id"], "")))
        if sim >= 0.6:
            overlaps.append({"test_id": t["id"], "key": t["test_key"], "similarity": round(sim, 2), "kind": "overlap"})
    overlaps.sort(key=lambda o: -o["similarity"])
    return dup, overlaps[:6]


def _finish(design: dict, process: dict, req_by_id: Dict[int, dict]) -> dict:
    design.setdefault("assumptions", [])
    design.setdefault("missing_info", [])
    design.setdefault("dependencies", [])
    design.setdefault("tags", [])
    design["process_id"] = process.get("id")
    design["module"] = design.get("module") or process.get("module") or ""
    refs = []
    for s in design["steps"]:
        for ref in [s.get("source_ref")] + list(s.get("expected_refs") or []):
            if ref and ref not in refs:
                refs.append(ref)
    for rid in design.get("requirement_ids") or []:
        ref = (req_by_id.get(rid) or {}).get("source_ref")
        if ref and ref not in refs:
            refs.append(ref)
    design["source_refs"] = refs
    for s in design["steps"]:
        if not s.get("expected") and s is design["steps"][-1]:
            design["missing_info"].append(f"The expected result of '{s['action'][:80]}' is not stated in the source.")
    design["fingerprint"] = _sha("design", process.get("id"), design["test_type"],
                                 [(_norm(s["action"]), _norm(s.get("expected", ""))) for s in design["steps"]],
                                 sorted(design.get("requirement_ids") or []))
    return design


def generate_test_designs(process: dict, requirements: List[dict]) -> List[dict]:
    """Test cases from one process's steps and its requirements (rules path).
    Expected results come from the source text or stay empty (listed under
    missing information); boundary values are derived from a stated threshold
    and say so."""
    steps = process.get("steps") or []
    reqs = [r for r in requirements if r.get("review_status") != "REJECTED"]
    req_by_id = {r["id"]: r for r in reqs}
    by_line: Dict[tuple, List[dict]] = {}
    for r in reqs:
        ref = r.get("source_ref") or {}
        by_line.setdefault((ref.get("source_id"), ref.get("line")), []).append(r)
    step_lines = {((s.get("source_ref") or {}).get("source_id"), (s.get("source_ref") or {}).get("line")) for s in steps}
    main_idx = [i for i, s in enumerate(steps) if not (s.get("negative") and not _is_decision(s)
                                                       and not split_condition(s["name"])[1])]
    designs: List[dict] = []
    pname = process.get("name") or "Process"
    if steps:
        designs += _process_path_designs(process, steps, main_idx, by_line, req_by_id, pname)
    designs += _requirement_designs(process, steps, main_idx, reqs, by_line, req_by_id, step_lines)
    for d in designs:
        d["generated_by"] = "rules"
        d["priority"] = d["priority"] if d["priority"] in PRIORITIES else "MEDIUM"
    return designs


def _process_path_designs(process, steps, main_idx, by_line, req_by_id, pname) -> List[dict]:
    designs: List[dict] = []
    # 1. End to end (also the regression candidate for the process)
    ds = _design_steps(steps, main_idx)
    data = []
    for i in main_idx:
        for item in data_items(steps[i]["name"]):
            data.append({"name": item, "value": "", "basis": f"named in source line {steps[i]['source_ref']['line']}"})
        for c in conditions(steps[i]["name"]):
            if _is_decision(steps[i]):
                data.append({"name": c["subject"] or "value", "value": f"a value that does not meet '{c['text']}'",
                             "basis": f"keeps the main path; source line {steps[i]['source_ref']['line']}"})
    no_exp = [d for d in ds[:-1] if not d["expected"]]
    e2e = {"name": f"{pname}: end-to-end business flow", "test_type": "end_to_end", "priority": "HIGH",
           "steps": ds, "test_data": data, "preconditions": _preconditions(ds, process),
           "requirement_ids": _req_ids_for(ds, by_line), "tags": ["regression"],
           "missing_info": [f"{len(no_exp)} intermediate step(s) have no expected result in the source (first: "
                            f"'{no_exp[0]['action'][:70]}'). Add the confirmation each one should show, or accept "
                            "that only the final result is checked."] if no_exp else []}
    designs.append(_finish(e2e, process, req_by_id))

    # 2. Alternate, negative and exception paths stated in the steps
    for i, s in enumerate(steps):
        main, cond = split_condition(s["name"])
        if not ((_is_decision(s) or s.get("negative")) and cond):
            if s.get("negative") and not cond and not _is_decision(s):
                before = [j for j in main_idx if j < i]
                d_steps = _design_steps(steps, before) + [{
                    "action": s["name"], "expected": f"As stated in the source: {s['name']}",
                    "actor": (s.get("actors") or [""])[0], "source_ref": s["source_ref"], "expected_refs": [s["source_ref"]],
                    "step_ids": [s.get("id")]}]
                for n, d in enumerate(d_steps, 1):
                    d["n"] = n
                designs.append(_finish({"name": f"{pname}: {s['name'][:90]}",
                                        "test_type": "exception" if _EXC_WORDS.search(s["name"]) else "negative",
                                        "priority": "MEDIUM", "steps": d_steps, "preconditions": _preconditions(d_steps, process),
                                        "requirement_ids": _req_ids_for(d_steps, by_line),
                                        "dependencies": [f"Steps 1–{len(d_steps) - 1} follow the end-to-end flow"] if len(d_steps) > 1 else []},
                                       process, req_by_id))
            continue
        before = [j for j in main_idx if j < i]
        d_steps = _design_steps(steps, before)
        d_steps.append({"action": main, "expected": f"As stated in the source: {cond}", "actor": (s.get("actors") or [""])[0],
                        "source_ref": s["source_ref"], "expected_refs": [s["source_ref"]], "step_ids": [s.get("id")]})
        for n, d in enumerate(d_steps, 1):
            d["n"] = n
        ttype = "exception" if _EXC_WORDS.search(cond) else "negative" if _NEG_WORDS.search(cond) else "positive"
        tdata = [{"name": c["subject"] or "value", "value": f"a value that meets '{c['text']}'",
                  "basis": f"source line {s['source_ref']['line']}"} for c in conditions(cond)]
        designs.append(_finish({"name": f"{pname}: {cond[:90]}", "test_type": ttype, "priority": "MEDIUM",
                                "steps": d_steps, "test_data": tdata, "preconditions": _preconditions(d_steps, process),
                                "requirement_ids": _req_ids_for(d_steps, by_line),
                                "dependencies": [f"Steps 1–{len(d_steps) - 1} follow the end-to-end flow"] if len(d_steps) > 1 else []},
                               process, req_by_id))
        for c in conditions(cond):
            rows = _boundary_values(c)
            b_steps = [dict(d) for d in d_steps]
            b_steps[-1] = dict(b_steps[-1], expected=f"Values that meet '{c['text']}': {cond} (as stated in the source). "
                                                     "Other values: the main path continues.")
            designs.append(_finish({
                "name": f"{pname}: boundary of {c['subject'] or 'value'} {c['operator']} {c['value']}",
                "test_type": "boundary", "priority": "MEDIUM", "steps": b_steps,
                "test_data": [{"name": c["subject"] or "value", "value": r["value"],
                               "basis": f"derived from the threshold {c['value']} in source line {s['source_ref']['line']}"
                                        + ("" if r["meets_condition"] is None else
                                           f"; {'meets' if r['meets_condition'] else 'does not meet'} the condition")}
                              for r in rows],
                "preconditions": _preconditions(b_steps, process),
                "requirement_ids": _req_ids_for(b_steps, by_line),
                "assumptions": [f"'{c['text']}' is read literally ({c['operator']} {c['value']}). Confirm the "
                                f"behaviour at exactly {c['value']} before approving this test.",
                                "Values that do not meet the condition are expected to follow the main path; the "
                                "source does not state this explicitly."]}, process, req_by_id))
    return designs


def _requirement_designs(process, steps, main_idx, reqs, by_line, req_by_id, step_lines) -> List[dict]:
    """3. Requirements and rules that are not written as process steps. With no
    process (``process['id'] is None``) this covers requirements not assigned
    to any process."""
    designs: List[dict] = []
    for r in reqs:
        if r.get("process_id") != process.get("id"):
            continue
        ref = r.get("source_ref") or {}
        if (ref.get("source_id"), ref.get("line")) in step_lines:
            continue
        kind = r.get("kind")
        best_i, best = None, 0.0
        for i in main_idx:
            sim = text_similarity(r["text"], steps[i]["name"])
            if sim > best:
                best, best_i = sim, i
        before = [j for j in main_idx if best_i is not None and j <= best_i] if best >= 0.2 else []
        d_steps = _design_steps(steps, before)
        d_steps.append({"action": f"Exercise the {kind.replace('_', ' ')}: {r['text'][:200]}",
                        "expected": f"As stated in the source: {r['text'][:300]}", "actor": "",
                        "source_ref": ref, "expected_refs": [ref], "step_ids": []})
        for n, d in enumerate(d_steps, 1):
            d["n"] = n
        ttype = {"integration": "integration", "validation": "validation", "report": "validation",
                 "extension": "validation"}.get(kind) or ("exception" if _EXC_WORDS.search(r["text"]) else
                                                          "negative" if _NEG_WORDS.search(r["text"]) else "positive")
        missing = []
        if not before:
            missing.append("The source does not say in which process step this rule applies; add the steps that "
                           "lead to it before approval.")
        for m in (r.get("meta") or {}).get("missing") or []:
            missing.append(f"Integration {m} is not stated in the source.")
        designs.append(_finish({"name": f"{r.get('req_key') or 'Rule'}: {r['text'][:90]}", "test_type": ttype,
                                "priority": "HIGH" if re.search(r"\b(must|shall|mandatory|required)\b", r["text"], re.I) else "MEDIUM",
                                "steps": d_steps, "preconditions": _preconditions(d_steps, process),
                                "requirement_ids": [r["id"]] + [x for x in _req_ids_for(d_steps[:-1], by_line) if x != r["id"]],
                                "missing_info": missing, "tags": [kind] if kind in ("report", "extension") else [],
                                "test_data": [{"name": c["subject"] or "value", "value": c["value"],
                                               "basis": f"stated in source line {ref.get('line')}"} for c in r.get("conditions") or []]},
                               process, req_by_id))
    return designs


_TC_TOOL = {
    "name": "report_test_cases",
    "description": "Report test cases for the business process, each step and expected result tied to a source quote.",
    "input_schema": {"type": "object", "properties": {"test_cases": {"type": "array", "items": {
        "type": "object", "properties": {
            "name": {"type": "string"}, "test_type": {"type": "string", "enum": list(TEST_TYPES)},
            "priority": {"type": "string", "enum": list(PRIORITIES)},
            "requirement_keys": {"type": "array", "items": {"type": "string"}},
            "preconditions": {"type": "array", "items": {"type": "string"}},
            "test_data": {"type": "array", "items": {"type": "object", "properties": {
                "name": {"type": "string"}, "value": {"type": "string"}, "quote": {"type": "string"}}}},
            "steps": {"type": "array", "items": {"type": "object", "properties": {
                "action": {"type": "string"}, "source_id": {"type": "integer"},
                "quote": {"type": "string", "description": "Exact source text supporting the action"},
                "expected": {"type": "string"},
                "expected_quote": {"type": "string", "description": "Exact source text stating the expected result"}},
                "required": ["action", "source_id", "quote"]}},
            "assumptions": {"type": "array", "items": {"type": "string"}}},
        "required": ["name", "test_type", "steps"]}}}, "required": ["test_cases"]},
}


def generate_test_designs_ai(process: dict, requirements: List[dict], sources: List[dict],
                             llm: Optional[Callable] = None) -> Tuple[List[dict], dict]:
    """AI-proposed test cases. A step without a verbatim source quote is
    dropped; an expected result without its own verbatim quote is cleared and
    listed as missing information."""
    by_id = {s["id"]: s for s in sources}
    reqs = [r for r in requirements if r.get("review_status") != "REJECTED"]
    req_by_key = {r["req_key"]: r for r in reqs if r.get("req_key")}
    ctx = {"process": process["name"], "module": process.get("module"),
           "steps": [{"n": i + 1, "text": s["name"], "source_id": (s.get("source_ref") or {}).get("source_id")}
                     for i, s in enumerate(process.get("steps") or [])],
           "requirements": [{"key": r["req_key"], "kind": r["kind"], "text": r["text"]} for r in reqs[:120]]}
    from core.automation_studio.discovery import fenced_sources
    doc = fenced_sources(sources, 50000)
    system = ("You design functional test cases for enterprise applications (Oracle Fusion first). Cover positive, "
              "negative, boundary, validation, exception, integration and end-to-end scenarios that the sources "
              "support. Every step must quote the source exactly. Give an expected result only when the source states "
              "it, with its own exact quote. Never invent navigation, screen names, field values, business rules or "
              "expected results; list what is missing as an assumption instead.")
    data, meta = _tool_call(llm, system, _TC_TOOL, json.dumps(ctx) + "\n\n" + doc, 8000)
    out, dropped_steps, cleared = [], 0, 0
    for tc in data.get("test_cases") or []:
        if tc.get("test_type") not in TEST_TYPES:
            continue
        steps, missing = [], []
        for st in tc.get("steps") or []:
            src = by_id.get(st.get("source_id"))
            quote = (st.get("quote") or "").strip()
            line = discovery._find_quote(src["text"], quote) if src and quote else None
            if line is None:
                dropped_steps += 1
                continue
            ref = {"source_id": src["id"], "line": line, "quote": quote[:300]}
            exp, eref = (st.get("expected") or "").strip(), []
            if exp:
                eq = (st.get("expected_quote") or "").strip()
                eline = discovery._find_quote(src["text"], eq) if eq else None
                if eline is None:
                    cleared += 1
                    missing.append(f"Expected result for '{st.get('action', '')[:70]}' is not supported by a source quote.")
                    exp = ""
                else:
                    eref = [{"source_id": src["id"], "line": eline, "quote": eq[:300]}]
            steps.append({"action": (st.get("action") or quote)[:300], "expected": exp[:400], "actor": "",
                          "source_ref": ref, "expected_refs": eref, "step_ids": []})
        if not steps:
            continue
        for n, d in enumerate(steps, 1):
            d["n"] = n
        rids = [req_by_key[k]["id"] for k in tc.get("requirement_keys") or [] if k in req_by_key]
        design = {"name": (tc.get("name") or "Generated test")[:180], "test_type": tc["test_type"],
                  "priority": tc.get("priority") if tc.get("priority") in PRIORITIES else "MEDIUM", "steps": steps,
                  "preconditions": [str(x)[:300] for x in tc.get("preconditions") or []][:10],
                  "test_data": [{"name": str(d.get("name", ""))[:80], "value": str(d.get("value", ""))[:120],
                                 "basis": "proposed by AI" + (" (quoted)" if d.get("quote") else " — confirm the value")}
                                for d in tc.get("test_data") or [] if isinstance(d, dict)][:20],
                  "assumptions": [str(x)[:300] for x in tc.get("assumptions") or []][:10],
                  "missing_info": missing, "requirement_ids": rids, "generated_by": "ai"}
        out.append(_finish(design, process, {r["id"]: r for r in reqs}))
    return out, dict(meta, dropped_unsupported_steps=dropped_steps, cleared_unsupported_expected=cleared)


def annotate_overlaps(designs: List[dict], existing: List[dict], tests: List[dict], test_text: Dict[int, str]) -> None:
    pool = list(existing)
    for d in designs:
        dup, ov = _overlap(d, pool, tests, test_text)
        d["duplicate_of"], d["overlaps"] = dup, ov
        pool.append(d)


def test_text_index(project_id: int) -> Tuple[List[dict], Dict[int, str]]:
    from core.automation_studio.model import iter_nodes
    tests = store.list_tests(project_id, kind="test")
    text: Dict[int, str] = {}
    for t in tests:
        v = store.get_version(project_id, t["id"]) or {}
        parts = [t["name"], t.get("description") or ""]
        for n, _, _ in iter_nodes((v.get("definition") or {}).get("nodes") or []):
            parts.append(str(n.get("description") or n.get("name") or n.get("text") or ""))
        text[t["id"]] = " ".join(parts)
    return tests, text


def design_to_definition(design: dict, application: str) -> dict:
    nodes: List[dict] = []
    if design.get("preconditions"):
        nodes.append({"id": new_node_id(), "type": "comment", "text": "Preconditions: " + "; ".join(design["preconditions"])})
    if design.get("test_data"):
        nodes.append({"id": new_node_id(), "type": "comment", "text": "Test data needed: " + "; ".join(
            f"{d.get('name')}: {d.get('value') or 'to be provided'}" for d in design["test_data"])})
    for s in design.get("steps") or []:
        children = [{"id": new_node_id(), "type": "comment", "todo": "record",
                     "text": f"Record this step in the application: {s['action']}"}]
        if s.get("expected"):
            children.append({"id": new_node_id(), "type": "comment", "todo": "verify",
                             "text": f"Add a verification for: {s['expected']}"})
        nodes.append({"id": new_node_id(), "type": "group", "name": (s["action"] or "Step")[:90], "children": children,
                      "source_ref": s.get("source_ref") or {}, "kind": design.get("test_type")})
    return {"schema": SCHEMA, "application": application, "parameters": [], "nodes": nodes}


# ── Coverage and traceability ────────────────────────────────────────────────

def expected_types(req: dict) -> List[str]:
    need = []
    if req.get("kind") == "integration":
        need.append("integration")
    if _NEG_WORDS.search(req.get("text") or "") or re.search(r"\b(if|when|unless)\b", req.get("text") or "", re.I):
        need.append("negative")
    if req.get("conditions"):
        need.append("boundary")
    return need


def coverage(project_id: int) -> dict:
    """Requirement coverage from stored links only. A requirement counts as
    covered only when at least one linked test is approved; linked drafts are
    'planned'. Nothing is estimated."""
    reqs = [r for r in store.list_requirements(project_id) if r["review_status"] != "REJECTED"]
    tests = {t["id"]: t for t in store.list_tests(project_id, kind="test")}
    links = store.list_links(project_id)
    procs = {p["id"]: p for p in store.list_processes(project_id)}
    by_req: Dict[int, List[dict]] = {}
    for l in links:
        if l["test_id"] in tests:
            by_req.setdefault(l["requirement_id"], []).append(l)
    rows, dup_pairs = [], []
    for r in reqs:
        linked = [(l, tests[l["test_id"]]) for l in by_req.get(r["id"], []) if tests[l["test_id"]]["state"] != "RETIRED"]
        approved = [t for _, t in linked if t.get("approved_version")]
        have_types = {tag[5:] for _, t in linked for tag in t.get("tags") or [] if tag.startswith("type:")}
        missing_types = [x for x in expected_types(r) if x not in have_types]
        if not linked:
            status = "NOT_COVERED"
        elif not approved:
            status = "PLANNED"
        elif missing_types:
            status = "PARTIAL"
        else:
            status = "COVERED"
        last = None
        for t in approved:
            runs = [x for x in store.list_runs(project_id, limit=5, test_id=t["id"]) if x["status"] in store.TERMINAL_RUN_STATES]
            if runs and (last is None or runs[0]["id"] > last["run_id"]):
                last = {"run_id": runs[0]["id"], "status": runs[0]["status"], "test_key": t["test_key"]}
        seen_types: Dict[str, List[str]] = {}
        for _, t in linked:
            for tag in t.get("tags") or []:
                if tag.startswith("type:"):
                    seen_types.setdefault(tag[5:], []).append(t["test_key"])
        for ty, keys in seen_types.items():
            if len(keys) > 1:
                dup_pairs.append({"requirement": r["req_key"], "test_type": ty, "tests": keys})
        rows.append({"id": r["id"], "req_key": r["req_key"], "kind": r["kind"], "text": r["text"],
                     "module": r.get("module") or "", "process_id": r.get("process_id"),
                     "process": (procs.get(r.get("process_id")) or {}).get("name", ""),
                     "review_status": r["review_status"], "status": status, "missing_types": missing_types,
                     "last_result": last, "source_ref": r.get("source_ref"),
                     "tests": [{"test_id": t["id"], "test_key": t["test_key"], "name": t["name"], "state": t["state"],
                                "approved": bool(t.get("approved_version")), "linked_at_version": l.get("test_version"),
                                "current_version": t.get("latest_version"), "origin": l["origin"]} for l, t in linked]})
    tested_procs = {t.get("process_id") for t in tests.values() if t.get("process_id")}
    for r in rows:
        if r["tests"] and r["process_id"]:
            tested_procs.add(r["process_id"])
    no_tests = [{"process_id": p["id"], "name": p["name"], "module": p.get("module") or "", "review_status": p["review_status"]}
                for p in procs.values() if p["review_status"] != "REJECTED" and p["id"] not in tested_procs]

    def agg(key):
        out: Dict[str, Dict[str, int]] = {}
        for r in rows:
            k = r[key] or "Unassigned"
            a = out.setdefault(k, {"total": 0, "COVERED": 0, "PARTIAL": 0, "PLANNED": 0, "NOT_COVERED": 0})
            a["total"] += 1
            a[r["status"]] += 1
        return [dict(name=k, **v) for k, v in sorted(out.items())]
    totals = {"requirements": len(rows), **{s: sum(1 for r in rows if r["status"] == s)
                                            for s in ("COVERED", "PARTIAL", "PLANNED", "NOT_COVERED")}}
    designs = store.list_designs(project_id)
    dup_designs = [{"design": d["design_key"], "duplicate_of": next((x["design_key"] for x in designs
                                                                     if x["id"] == d["duplicate_of"]), None),
                    "name": d["name"]} for d in designs if d.get("duplicate_of") and d["status"] != "REJECTED"]
    return {"requirements": rows, "totals": totals, "by_module": agg("module"), "by_process": agg("process"),
            "processes_without_tests": no_tests, "duplicate_coverage": dup_pairs, "duplicate_designs": dup_designs,
            "basis": "Calculated from stored requirement-to-test links. Covered = at least one linked test is approved; "
                     "Planned = linked tests are drafts; Partial = approved tests exist but an expected test type "
                     "(negative, boundary, integration) is not linked yet."}


# ── Regression selection from a change ──────────────────────────────────────

def _change_sentences(change_text: str, source: Optional[dict]) -> List[dict]:
    out = []
    for ln, line in enumerate((change_text or "").splitlines(), 1):
        for s in _sentences(line) or ([line.strip()] if line.strip() else []):
            out.append({"text": s, "ref": {"origin": "change description", "line": ln, "quote": s[:300]}})
    if source:
        for ln, sent, _, _ in _iter_lines(source):
            out.append({"text": sent, "ref": {"origin": "document", "source_id": source["id"],
                                              "title": source.get("title"), "line": ln, "quote": sent[:300]}})
    return out


def regression_from_change(project_id: int, change_text: str = "", source: Optional[dict] = None,
                           object_ids: Iterable[int] = (), component_ids: Iterable[int] = (), limit: int = 50) -> dict:
    from core.automation_studio import agents
    sents = _change_sentences(change_text, source)
    reqs = [r for r in store.list_requirements(project_id) if r["review_status"] != "REJECTED"]
    procs = [p for p in store.list_processes(project_id) if p["review_status"] != "REJECTED"]

    def best_match(text: str):
        tt = _tokens(text) - _GENERIC
        best, best_s, shared = 0.0, None, set()
        for s in sents:
            words = _token_words(s["text"])
            common = tt & (set(words) - _GENERIC)
            score = len(common) + text_similarity(text, s["text"])
            if len(common) >= 2 and score > best:
                best, best_s, shared = score, s, {words[c] for c in common}   # the change's own words
        return best, best_s, shared

    imp_reqs, imp_procs = [], []
    for r in reqs:
        score, s, shared = best_match(r["text"])
        if s:
            imp_reqs.append({"id": r["id"], "req_key": r["req_key"], "text": r["text"], "module": r.get("module"),
                             "process_id": r.get("process_id"), "score": round(score, 2), "shared_terms": sorted(shared),
                             "change_ref": s["ref"]})
    for p in procs:
        score, s, shared = best_match(p["name"] + " " + " ".join(x["name"] for x in p.get("steps") or []))
        if s and len(shared) >= 2:
            imp_procs.append({"id": p["id"], "name": p["name"], "module": p.get("module"), "score": round(score, 2),
                              "shared_terms": sorted(shared), "change_ref": s["ref"]})
    imp_reqs.sort(key=lambda x: -x["score"])
    imp_procs.sort(key=lambda x: -x["score"])
    all_text = (change_text or "") + "\n" + ((source or {}).get("text") or "")
    modules = module_scores(all_text)
    base = agents.regression_selection(project_id, all_text if sents else "", list(object_ids), list(component_ids),
                                       limit=500)
    tests = {t["id"]: t for t in store.list_tests(project_id, kind="test") if t["state"] != "RETIRED"}
    picked: Dict[int, dict] = {}

    def add(tid: int, score: float, reason: str, via: str):
        t = tests.get(tid)
        if not t:
            return
        e = picked.setdefault(tid, {"test_id": tid, "test_key": t["test_key"], "name": t["name"], "state": t["state"],
                                    "approved": bool(t.get("approved_version")), "score": 0.0, "reasons": [], "via": []})
        e["score"] = round(e["score"] + score, 3)
        if reason not in e["reasons"]:
            e["reasons"].append(reason)
        if via not in e["via"]:
            e["via"].append(via)

    req_ids = {r["id"]: r for r in imp_reqs}
    for l in store.list_links(project_id):
        r = req_ids.get(l["requirement_id"])
        if r:
            add(l["test_id"], 1.0, f"traces to {r['req_key']}, which shares {', '.join(r['shared_terms'][:4])} with the "
                                   f"change (line {r['change_ref']['line']})", "requirement")
    proc_ids = {p["id"]: p for p in imp_procs}
    for t in tests.values():
        p = proc_ids.get(t.get("process_id"))
        if p:
            add(t["id"], 0.8, f"belongs to process '{p['name']}', which the change mentions "
                              f"({', '.join(p['shared_terms'][:4])})", "process")
    for rec in base["recommended"]:
        for reason in rec["reasons"]:
            add(rec["test_id"], 0.0, reason, "test metadata")
        if rec["test_id"] in picked:
            picked[rec["test_id"]]["score"] = round(picked[rec["test_id"]]["score"] + rec["score"], 3)
    recommended = sorted(picked.values(), key=lambda x: -x["score"])[:limit]
    return {"recommended": recommended, "considered": len(tests), "impacted_requirements": imp_reqs[:60],
            "impacted_processes": imp_procs[:30], "impacted_modules": modules[:6], "impact": base["impact"],
            "analysis_source": {"change_text": bool((change_text or "").strip()),
                                "source": {"id": source["id"], "title": source.get("title")} if source else None,
                                "sentences": len(sents)},
            "generated_by": "rules",
            "basis": "Tests are selected through stored requirement links, process membership, the objects and "
                     "components they use, wording, recent failures and priority. Nothing is run automatically."}


# ── Failure analysis ─────────────────────────────────────────────────────────

FAILURE_CLASS = {"NOT_FOUND": "LOCATOR", "AMBIGUOUS": "LOCATOR", "CHECK_MISMATCH": "APPLICATION",
                 "TIMEOUT": "APPLICATION", "DATA": "TEST_DATA", "CONNECTION": "CONNECTIVITY", "SIGN_IN": "ENVIRONMENT",
                 "HOST_BLOCKED": "ENVIRONMENT", "ACCESS_REVOKED": "ACCESS", "RUNNER": "RUNNER",
                 "NO_CHECKS": "TEST_DESIGN", "UNKNOWN": "UNKNOWN"}
CLASS_LABEL = {"LOCATOR": "Locator (finding the element)", "APPLICATION": "Application behaviour",
               "TEST_DATA": "Test data", "ENVIRONMENT": "Environment or sign-in", "CONNECTIVITY": "Connectivity",
               "ACCESS": "Project access", "RUNNER": "Runner", "TEST_DESIGN": "Test design", "UNKNOWN": "Not classified"}
_ALTERNATIVES = {
    "LOCATOR": ["The previous step may have left the application on a different page than expected (check its screenshot).",
                "The element may load late; if the page is right, a wait before the step may be needed."],
    "APPLICATION": ["The test's expected value may be out of date after an application or configuration change.",
                    "Test data may have changed the outcome (for example an existing record)."],
    "TEST_DATA": ["The data set or variable may exist but be empty for this iteration."],
    "ENVIRONMENT": ["The test user's password or roles may have changed in the environment."],
    "CONNECTIVITY": ["The environment may have been down only briefly; a connection check shows the current state."],
}


def _scrub(text: Any, limit: int = 400) -> str:
    t = scrub_text(str(text or ""))
    t = re.sub(r"(?i)\b(password|passwd|pwd|secret|token|api[_ -]?key)\b\s*[:=]\s*\S+", r"\1=[redacted]", t)
    return t[:limit]


def failure_analysis(project_id: int, run: dict) -> dict:
    from core.automation_studio import agents
    steps = store.list_run_steps(project_id, run["id"])
    if run["status"] in ("PASSED", "QUEUED", "RUNNING"):
        return {"run_id": run["id"], "status": run["status"], "applicable": False,
                "note": "Failure analysis applies to finished runs that did not pass."}
    rca = run.get("rca") or {}
    if not rca.get("category"):
        rca = agents.failure_rca(run, steps) or {}
    cat = rca.get("category") or "UNKNOWN"
    cls = FAILURE_CLASS.get(cat, "UNKNOWN")
    bad_i = next((i for i, s in enumerate(steps) if s["status"] in ("FAILED", "BLOCKED")), None)
    bad = steps[bad_i] if bad_i is not None else None
    prev = next((s for s in reversed(steps[:bad_i]) if s["status"] in ("PASSED", "DONE")), None) if bad_i else None
    not_run = sum(1 for s in steps if s["status"] in ("NOT_RUN", "SKIPPED"))
    ev: List[dict] = []

    def add(kind, title, detail, **extra):
        ev.append(dict({"id": f"E{len(ev) + 1}", "type": kind, "title": title, "detail": _scrub(detail)}, **extra))

    if bad:
        add("step", f"Step {bad['path']} {bad['status'].lower()}", bad.get("message") or "(no message recorded)",
            path=bad["path"], action=bad["action"], description=_scrub(bad.get("description"), 200))
        if bad.get("expected") or bad.get("actual"):
            add("comparison", "Expected and actual", f"Expected: {bad.get('expected') or '—'} · Actual: {bad.get('actual') or '—'}")
        cands = bad.get("candidates_report") or []
        if cands or bad.get("object_id"):
            obj = store.get_object(project_id, bad["object_id"]) if bad.get("object_id") else None
            frag = fragility((obj or {}).get("candidates") or [c for c in cands if isinstance(c, dict)])
            def _res(c):
                if c.get("error"):
                    return f"error {c['error']}"
                m = c.get("matches")
                return "no match" if not m else f"{m} match{'es' if m != 1 else ''}" + (
                    f", {c['visible']} visible" if c.get("visible") is not None else "")
            add("locator", "Locators tried", "; ".join(
                f"{c.get('strategy')}: {c.get('value')} → {_res(c)}" for c in cands[:5]
                if isinstance(c, dict)) or "No per-locator report was recorded.",
                object=(obj or {}).get("name"), fragility=frag["level"], fragility_reasons=frag["reasons"])
        if bad.get("screenshot"):
            add("screenshot", "Screenshot at the failed step", bad["screenshot"], screenshot=bad["screenshot"])
    if prev:
        add("context", f"Last passed step {prev['path']}", prev.get("description") or prev.get("action"),
            screenshot=prev.get("screenshot") or "")
    if not_run:
        add("context", "Steps not run", f"{not_run} later step(s) did not run because of this failure.")
    logs = store.list_run_logs(project_id, run["id"])
    for l in [x for x in logs if x.get("level") in ("error", "warning")][-4:]:
        add("log", f"Runner log ({l['level']})", l["message"])
    env = store.get_environment(project_id, run["environment_id"]) if run.get("environment_id") else None
    if env:
        chk = env.get("last_check") or {}
        host = re.sub(r"^https?://", "", env.get("base_url") or "").split("/")[0]
        add("environment", f"Environment {env['name']} ({env.get('tier')})",
            f"{env.get('application_type')} at {host}; last connection check: "
            f"{chk.get('category') or env.get('status') or 'not run'}{(' — ' + chk['reason']) if chk.get('reason') else ''}",
            fixture=bool(env.get("is_fixture")))
    if run.get("dataset_id"):
        ds = store.get_dataset(project_id, run["dataset_id"])
        add("test_data", "Test data set", f"{(ds or {}).get('name', 'unknown')} with {len((ds or {}).get('rows') or [])} row(s)")
    conf = float(rca.get("confidence") or 0.3)
    level = "HIGH" if conf >= 0.85 else "MEDIUM" if conf >= 0.6 else "LOW"
    uncertainty = []
    if cls == "UNKNOWN":
        uncertainty.append("The recorded messages did not match a known failure pattern.")
    if bad and not bad.get("screenshot"):
        uncertainty.append("No screenshot was captured at the failed step.")
    if cls == "LOCATOR" and prev and not prev.get("screenshot"):
        uncertainty.append("The page before the failure has no screenshot, so a wrong page cannot be ruled out.")
    healing = [h for h in store.list_healing(project_id, "PROPOSED") if h.get("run_id") == run["id"]]
    return {"run_id": run["id"], "status": run["status"], "applicable": True, "confirmed": False,
            "summary": f"Run #{run['id']} {run['status'].lower().replace('_', ' ')}"
                       + (f" at step {bad['path']} ({bad['action']})" if bad else "") + f": {rca.get('title', 'unclassified')}.",
            "failure_class": cls, "failure_class_label": CLASS_LABEL.get(cls, cls), "category": cat,
            "possible_cause": rca.get("explanation", ""), "suggested_action": rca.get("recommendation", ""),
            "alternatives": _ALTERNATIVES.get(cls, []),
            "confidence": round(conf, 2), "confidence_level": level, "uncertainty": uncertainty,
            "failed_step": ({"path": bad["path"], "action": bad["action"], "description": _scrub(bad.get("description"), 200),
                             "mutating": bool(bad.get("mutating")), "status": bad["status"]} if bad else None),
            "previous_step": ({"path": prev["path"], "description": _scrub(prev.get("description"), 200)} if prev else None),
            "history": rca.get("history") or {}, "healing_proposals": [h["id"] for h in healing],
            "evidence": ev, "generated_by": "rules",
            "label": "Possible cause from the recorded evidence. It is not a confirmed root cause."}


_RCA_TOOL = {
    "name": "report_hypotheses",
    "description": "Explain the failure using only the evidence items given.",
    "input_schema": {"type": "object", "properties": {
        "summary": {"type": "string"},
        "hypotheses": {"type": "array", "items": {"type": "object", "properties": {
            "cause": {"type": "string"}, "category": {"type": "string", "enum": list(CLASS_LABEL)},
            "evidence_ids": {"type": "array", "items": {"type": "string"}},
            "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
            "how_to_confirm": {"type": "string"}}, "required": ["cause", "category", "evidence_ids"]}}},
        "required": ["hypotheses"]},
}


def failure_analysis_ai(analysis: dict, llm: Optional[Callable] = None) -> dict:
    if not analysis.get("applicable"):
        return {"hypotheses": [], "note": analysis.get("note", "")}
    ev = [{k: v for k, v in e.items() if k in ("id", "type", "title", "detail", "fragility", "fragility_reasons")}
          for e in analysis["evidence"]]
    payload = {"run_status": analysis["status"], "rule_based_class": analysis["failure_class"],
               "failed_step": analysis.get("failed_step"), "evidence": ev}
    system = ("You help testers understand why an automated UI test failed. Use only the evidence items provided; "
              "cite their ids. Offer hypotheses, not conclusions; say how each could be confirmed. Do not invent "
              "log lines, screenshots, values or application behaviour.")
    data, meta = _tool_call(llm, system, _RCA_TOOL, json.dumps(payload, ensure_ascii=False), 2500)
    ids = {e["id"] for e in analysis["evidence"]}
    kept, dropped = [], 0
    for h in data.get("hypotheses") or []:
        cited = [i for i in h.get("evidence_ids") or [] if i in ids]
        if not cited or h.get("category") not in CLASS_LABEL:
            dropped += 1
            continue
        kept.append({"cause": str(h.get("cause", ""))[:500], "category": h["category"],
                     "category_label": CLASS_LABEL[h["category"]], "evidence_ids": cited,
                     "confidence": h.get("confidence") if h.get("confidence") in ("low", "medium", "high") else "low",
                     "how_to_confirm": str(h.get("how_to_confirm", ""))[:400]})
    return {"summary": str(data.get("summary", ""))[:600], "hypotheses": kept, "dropped_uncited": dropped,
            "confirmed": False, "generated_by": "ai", **meta,
            "label": "AI hypotheses from the recorded evidence. None of them is a confirmed root cause."}


# ── Self-healing review ──────────────────────────────────────────────────────

def _healing_reasons(h: dict, fc: dict, fp: dict) -> List[str]:
    ev = h.get("evidence") or {}
    kind = h.get("kind")
    if not (h.get("proposed") or []):
        return ["No alternative locator could be proven from the page"]
    out: List[str] = []
    if kind == "pick_element":
        out += ["The recorded locator matched several elements, so a person has to choose",
                "Every offered choice was checked on the live page and finds exactly one element"]
        if (ev.get("options") or [None])[0] and len(ev["options"]) == 1:
            out.append("This choice was made by clicking the element on the page the failed run left open")
    elif kind == "promote_fallback":
        out += [f"The first locator found nothing in run #{h.get('run_id')}",
                "A fallback locator that was already recorded matched exactly one element"]
    else:
        obs = ev.get("observed") or {}
        if isinstance(obs, dict):
            out += [f"The page element has the same {k}: '{str(v)[:60]}'" for k, v in list(obs.items())[:3] if v]
        out.append("Exactly one element on the page is a close match; QAVA does not choose between several")
    lv, nv = (fc or {}).get("level"), (fp or {}).get("level")
    rank = {"STABLE": 0, "WATCH": 1, "FRAGILE": 2, "BROKEN": 3}
    names = {"STABLE": "stable", "WATCH": "needs watching", "FRAGILE": "fragile", "BROKEN": "missing"}
    if lv in rank and nv in rank:
        if rank[nv] < rank[lv]:
            out.append(f"The suggested locator is more stable than the recorded one ({names[nv]} instead of {names[lv]})")
        elif rank[nv] > rank[lv]:
            out.append(f"The suggested locator is less stable than the recorded one ({names[nv]} instead of {names[lv]}); consider a better one")
    return out


def _healing_changes_data(project_id: int, h: dict) -> bool:
    """True when a step this suggestion would change is data-changing (a submit, an approval, a delete)."""
    try:
        if h.get("object_id"):
            tests = [t["id"] for t in (store.objects_used_by(project_id).get(h["object_id"]) or [])]
            want = ("obj", h["object_id"])
        elif h.get("test_id"):
            tests, want = [h["test_id"]], ("node", h.get("node_id"))
        else:
            return False
        for tid in tests:
            v = store.get_version(project_id, tid)
            for n, _, _ in iter_nodes(((v or {}).get("definition") or {}).get("nodes") or []):
                if n.get("type") != "step":
                    continue
                hit = (n.get("target") or {}).get("object_id") == want[1] if want[0] == "obj" else n.get("id") == want[1]
                if hit and step_mutating(n):
                    return True
    except Exception:
        return True       # when in doubt, ask for the extra confirmation
    return False


def explain_healing(project_id: int, h: dict) -> dict:
    cur, prop = h.get("current") or [], h.get("proposed") or []
    fc, fp = fragility(cur), fragility(prop)
    ev = h.get("evidence") or {}
    if not prop:
        why = "There is not enough evidence to suggest a different locator."
    elif h.get("kind") == "promote_fallback":
        why = (f"The first locator no longer matched, but a fallback matched exactly one element during run "
               f"#{h.get('run_id')}. Promoting it to first place makes the step stop depending on a broken locator.")
    else:
        obs = ev.get("observed") or {}
        desc = ", ".join(f"{k} '{v}'" for k, v in list(obs.items())[:4] if v) if isinstance(obs, dict) else ""
        why = ("None of the recorded locators matched. Exactly one element on the page closely matched what was "
               f"recorded{(' (' + desc + ')') if desc else ''}, so it is suggested; QAVA does not choose between "
               "several similar elements.")
    affected = []
    if h.get("object_id"):
        for t in (store.objects_used_by(project_id).get(h["object_id"]) or []):
            full = store.get_test(project_id, t["id"]) or {}
            affected.append({"test_id": t["id"], "test_key": t["test_key"], "name": t["name"],
                             "state": full.get("state"), "approved": bool(full.get("approved_version"))})
    elif h.get("test_id"):
        full = store.get_test(project_id, h["test_id"]) or {}
        if full:
            affected.append({"test_id": full["id"], "test_key": full["test_key"], "name": full["name"],
                             "state": full.get("state"), "approved": bool(full.get("approved_version"))})
    conf = float(h.get("confidence") or 0)
    out = {"explanation": why, "current_health": fc, "proposed_health": fp, "affected_tests": affected,
           "confidence_level": "high" if conf >= 0.85 else "medium" if conf >= 0.6 else "low",
           "reasons": _healing_reasons(h, fc, fp),
           "data_changing": _healing_changes_data(project_id, h),
           "auto_applied": False,
           "approved_tests_affected": sum(1 for a in affected if a["approved"]),
           "change_mode": ("New object version: every test using this object picks it up after you accept."
                           if h.get("object_id") else
                           "New draft version of the test; the approved version keeps running until the draft is approved.")}
    if h.get("status") == "ACCEPTED":
        out["verification"] = healing_verification(project_id, h)
    return out


def healing_verification(project_id: int, h: dict) -> dict:
    since = h.get("decided_at") or 0
    rows = store.run_steps_since(project_id, since, object_id=h.get("object_id"),
                                 node_id="" if h.get("object_id") else h.get("node_id") or "")
    for s in rows:
        if s["status"] == "PASSED" and not s.get("winning_index"):
            return {"status": "VERIFIED", "run_id": s["run_id"],
                    "note": f"Run #{s['run_id']} found the element with the accepted first locator."}
        if s["status"] in ("FAILED", "BLOCKED"):
            return {"status": "FAILED_AFTER_CHANGE", "run_id": s["run_id"],
                    "note": f"Run #{s['run_id']} still could not use the element after the change."}
        if s["status"] == "PASSED":
            return {"status": "NOT_VERIFIED", "run_id": s["run_id"],
                    "note": f"Run #{s['run_id']} passed, but with a fallback locator again."}
    return {"status": "NOT_YET_VERIFIED", "run_id": None,
            "note": "No run has used this element since the change. Run a test that uses it to verify the repair."}
