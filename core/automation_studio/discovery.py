"""Test Discovery: business processes, scenarios and gaps from project documents.

Two extraction paths, both traceable:

- ``rules`` (always available, deterministic): headings and numbered/bulleted
  lines become processes and steps; actors, decisions, validations, negative
  and boundary conditions are recognised from the wording. Every step carries
  its source line and quote.
- ``ai`` (optional, when an LLM provider is configured): the model proposes
  processes through a tool call, and **every step must cite a quote that occurs
  verbatim in the source**. Steps whose quote cannot be found are dropped and
  counted, so nothing invented reaches the product.

Neither path invents application navigation, locators, business rules or
configuration. Generated processes are ``NEEDS_REVIEW`` until a person
approves them.

``process_to_flow`` turns an approved process into an editable flow: one stage
(group) per process step, reusing existing components or tests whose names
match, and leaving clearly-marked "record this step" placeholders otherwise.
"""
from __future__ import annotations

import io
import logging
import re
from typing import List, Optional, Tuple

from core.automation_studio.locators import text_similarity
from core.automation_studio.model import SCHEMA, new_node_id

logger = logging.getLogger(__name__)

SOURCE_KINDS = ("FDD", "BRD", "SOP", "PROCESS_MAP", "MANUAL_TESTS", "RELEASE_NOTES", "DEFECTS", "OTHER")

# Well-known end-to-end process families (names only, used to classify, never to add steps).
PROCESS_FAMILIES = {
    "Procure to Pay": ["procure to pay", "p2p", "purchase requisition", "purchase order", "supplier invoice", "payables"],
    "Order to Cash": ["order to cash", "o2c", "sales order", "receivables", "customer invoice", "shipment"],
    "Record to Report": ["record to report", "r2r", "journal", "general ledger", "period close", "reconciliation"],
    "Hire to Retire": ["hire to retire", "h2r", "hire an employee", "new hire", "onboarding", "termination", "payroll"],
    "Plan to Produce": ["plan to produce", "work order", "manufacturing", "production"],
    "Acquire to Retire": ["acquire to retire", "fixed asset", "depreciation", "asset retirement"],
    "Project to Profit": ["project to profit", "project costing", "project billing"],
    "Incident to Resolution": ["incident", "service request", "ticket", "resolution"],
    "Lead to Opportunity": ["lead", "opportunity", "quote", "pipeline"],
}
ACTOR_WORDS = ["requester", "requestor", "buyer", "approver", "manager", "supplier", "ap clerk", "payables clerk",
               "accountant", "controller", "hr specialist", "recruiter", "employee", "line manager", "receiver",
               "warehouse", "customer", "sales rep", "administrator", "agent", "analyst", "treasurer"]
_STEP_RE = re.compile(r"^\s*(?:(?:step\s*)?\d{1,2}[.)]|[-*•▪]|[a-z][.)])\s+(.{6,300})$", re.I)
_HEADING_RE = re.compile(r"^\s*(?:#{1,4}\s+|\d+(?:\.\d+)*\s+)?([A-Z][A-Za-z0-9 /&,'()-]{3,90})\s*:?\s*$")
_VALIDATION_RE = re.compile(r"\b(verify|validate|ensure|confirm|check|should|must|is displayed|status (?:is|changes to))\b", re.I)
_DECISION_RE = re.compile(r"\b(if|when|otherwise|else|approv\w*|reject\w*|exceeds?|above|below|unless)\b", re.I)
_NEGATIVE_RE = re.compile(r"\b(must not|cannot|can't|should not|error|invalid|reject\w*|blocked|duplicate|exceeds?|missing)\b", re.I)
_BOUNDARY_RE = re.compile(r"\b(limit|threshold|maximum|minimum|max|min|up to|at least|at most|more than|less than|"
                          r"tolerance|exceeds?|exceeding|above|below|over|under)\b[^.]{0,40}\d", re.I)
# Whole-heading match only, so "Approve Expense Reports" stays a process.
_NP = (r"business rules?|rules|requirements?|validations?|integrations?|interfaces?|reports?|reporting|extensions?|"
       r"customi[sz]ations?|assumptions?|open (?:questions?|issues?|points?)|questions?|dependenc(?:y|ies)|roles?|"
       r"glossary|scope|out of scope|revision history|document control|references?|sign-?off")
NON_PROCESS_SECTIONS = re.compile(
    rf"^\s*(?:key |additional |general |functional |non-functional |system |business )?(?:{_NP})"
    rf"(?:\s*(?:and|&|/)\s*(?:{_NP}))?\s*:?\s*$", re.I)
_TXN_RE = re.compile(r"\b(create|submit|approve|enter|post|validate|pay|receive|cancel|update|search|record|hire|book|close)\b", re.I)


# ── text extraction ──────────────────────────────────────────────────────────

def extract_text(filename: str, data: bytes) -> str:
    name = (filename or "").lower()
    # VAPT-007: a .docx is a ZIP — refuse a decompression bomb before python-docx
    # inflates it. UnsafeUploadError is a ValueError, which the /sources route
    # already turns into a 422 with this message.
    from core.security_utils import check_zip_bomb
    check_zip_bomb(data)
    if name.endswith(".docx"):
        try:
            import docx  # python-docx
            d = docx.Document(io.BytesIO(data))
            lines = []
            for p in d.paragraphs:
                style = (p.style.name or "").lower() if p.style is not None else ""
                txt = p.text.strip()
                if not txt:
                    continue
                if style.startswith("heading"):
                    lines.append("# " + txt)
                elif "list" in style:
                    lines.append("- " + txt)
                else:
                    lines.append(txt)
            for t in d.tables:
                for row in t.rows:
                    lines.append(" | ".join(c.text.strip() for c in row.cells))
            return "\n".join(lines)
        except ImportError as _err:
            raise ValueError("Word documents need python-docx on the server") from _err
    if name.endswith(".pdf"):
        try:
            from pypdf import PdfReader
        except ImportError as _err:
            raise ValueError("PDF documents need pypdf on the server") from _err
        r = PdfReader(io.BytesIO(data))
        return "\n".join((p.extract_text() or "") for p in r.pages)
    if name.endswith((".txt", ".md", ".csv", ".feature", ".json")) or not name:
        return data.decode("utf-8", errors="replace")
    raise ValueError("Supported files: .txt, .md, .csv, .docx, .pdf")


# ── rules extraction ─────────────────────────────────────────────────────────

def _family(text: str) -> Tuple[str, float]:
    t = text.casefold()
    best, score = "", 0.0
    for fam, kws in PROCESS_FAMILIES.items():
        hits = sum(1 for k in kws if k in t)
        if hits > score:
            best, score = fam, hits
    return best, score


def _actors(text: str) -> List[str]:
    t = text.casefold()
    return sorted({a.title() for a in ACTOR_WORDS if re.search(r"\b" + re.escape(a) + r"\b", t)})


def _clean_step(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().rstrip(".;")


def extract_processes_rules(sources: List[dict]) -> List[dict]:
    processes: List[dict] = []
    for src in sources:
        lines = (src.get("text") or "").splitlines()
        current: Optional[dict] = None
        skip = False

        def close():
            if current and len(current["steps"]) >= 2:
                processes.append(current)

        for ln, raw in enumerate(lines, 1):
            line = raw.rstrip()
            if not line.strip():
                continue
            m_step = _STEP_RE.match(line)
            m_head = None if m_step else _HEADING_RE.match(line)
            if m_head and len(line.split()) <= 12 and not line.strip().endswith("."):
                close()
                title = m_head.group(1).strip()
                # Lists under "Business Rules", "Integrations", "Open questions" and
                # similar are requirements, not the steps of a process.
                skip = bool(NON_PROCESS_SECTIONS.search(title))
                current = None if skip else {
                    "name": title, "steps": [], "source_ids": [src["id"]],
                    "heading_ref": {"source_id": src["id"], "line": ln, "quote": line.strip()[:200]}}
                continue
            if m_step and skip:
                continue
            if m_step:
                if current is None:
                    current = {"name": src.get("title") or "Process", "steps": [], "source_ids": [src["id"]],
                               "heading_ref": None}
                text = _clean_step(m_step.group(1))
                current["steps"].append(_step_from_text(text, src["id"], ln, line.strip()))
        close()
    for p in processes:
        blob = p["name"] + " " + " ".join(s["name"] for s in p["steps"])
        fam, hits = _family(blob)
        p["domain"] = fam
        p["actors"] = sorted({a for s in p["steps"] for a in s["actors"]})
        p["scenarios"] = derive_scenarios(p)
        txn = sum(1 for s in p["steps"] if s["kind"] == "transaction")
        p["confidence"] = round(min(0.9, 0.45 + 0.05 * len(p["steps"]) + (0.1 if fam else 0) + 0.02 * txn), 2)
        p["generated_by"] = "rules"
        p["description"] = (f"{len(p['steps'])} steps extracted from the document"
                            + (f"; classified as {fam}" if fam else ""))
    return processes


def _step_from_text(text: str, source_id: int, line: int, quote: str) -> dict:
    kind = "validation" if _VALIDATION_RE.search(text) and not _TXN_RE.match(text) else \
        "decision" if re.match(r"^(if|when)\b", text, re.I) else \
        "transaction" if _TXN_RE.search(text) else "activity"
    return {"id": new_node_id(), "name": text[:160], "kind": kind, "actors": _actors(text),
            "expected": text if kind == "validation" else "",
            "negative": bool(_NEGATIVE_RE.search(text)), "boundary": bool(_BOUNDARY_RE.search(text)),
            "decision": bool(_DECISION_RE.search(text)),
            "source_ref": {"source_id": source_id, "line": line, "quote": quote[:300]}}


def derive_scenarios(process: dict) -> List[dict]:
    """Positive / negative / boundary / branch scenarios, each tied to the step that implies it."""
    steps = process["steps"]
    out = [{"name": f"{process['name']} — happy path", "type": "positive",
            "steps": [s["id"] for s in steps if not s["negative"]],
            "basis": "All extracted steps in order"}]
    for s in steps:
        if s["decision"] and re.search(r"approv|reject", s["name"], re.I):
            out.append({"name": f"Rejected at: {s['name'][:70]}", "type": "branch", "steps": [s["id"]],
                        "basis": s["source_ref"]["quote"]})
        if s["negative"]:
            out.append({"name": f"Negative: {s['name'][:80]}", "type": "negative", "steps": [s["id"]],
                        "basis": s["source_ref"]["quote"]})
        if s["boundary"]:
            out.append({"name": f"Boundary: {s['name'][:80]}", "type": "boundary", "steps": [s["id"]],
                        "basis": s["source_ref"]["quote"]})
    return out


# ── AI extraction (optional) ─────────────────────────────────────────────────

_AI_TOOL = {
    "name": "report_processes",
    "description": "Report the business processes found in the documents.",
    "input_schema": {"type": "object", "properties": {"processes": {"type": "array", "items": {
        "type": "object", "properties": {
            "name": {"type": "string"}, "domain": {"type": "string"},
            "steps": {"type": "array", "items": {"type": "object", "properties": {
                "name": {"type": "string"}, "actor": {"type": "string"},
                "kind": {"type": "string", "enum": ["transaction", "validation", "decision", "activity"]},
                "expected": {"type": "string"},
                "source_id": {"type": "integer"},
                "quote": {"type": "string", "description": "Exact text copied from the source that supports this step"}},
                "required": ["name", "source_id", "quote"]}}},
        "required": ["name", "steps"]}}}, "required": ["processes"]},
}


def fenced_sources(sources: List[dict], cap: int = 60000) -> str:
    """The documents as ``<source id=.. title=..>`` blocks for a model prompt
    (VAPT-030). Uploaded text is data: any ``<source`` / ``</source`` inside a
    document or its title is defused with core.prompt_safety.neutralise (the
    same step fence() applies), so a document cannot close its own block early
    or forge another source id. The id/title attributes are kept because the
    model must cite the source id."""
    from core.prompt_safety import neutralise
    out = []
    for s in sources:
        title = neutralise(str(s.get("title") or ""), "source").replace('"', "'").replace("\n", " ")[:200]
        out.append(f"<source id=\"{int(s['id'])}\" title=\"{title}\">\n"
                   f"{neutralise((s.get('text') or '')[:cap], 'source')}\n</source>")
    return "\n\n".join(out)


def extract_processes_ai(sources: List[dict], llm=None) -> Tuple[List[dict], dict]:
    """Returns (processes, stats). Raises RuntimeError if no provider answered."""
    if llm is None:
        from core.config_platform.tool_llm import chat_turn
        llm = chat_turn
    doc = fenced_sources(sources, 60000)
    system = ("You analyse enterprise business documents for test discovery. Report only processes and steps the "
              "documents actually describe. Every step must include a quote copied exactly from the source. Never add "
              "navigation paths, screen names, configuration values or business rules that are not in the text.")
    out = llm(system, [_AI_TOOL], [{"role": "user", "content": [{"type": "text", "text": doc}]}], {}, 6000)
    calls = [b for b in out.get("content", []) if b.get("type") == "tool_use" and b.get("name") == "report_processes"]
    if not calls:
        raise RuntimeError("the model did not report any processes")
    by_id = {s["id"]: s for s in sources}
    kept, dropped = [], 0
    for p in calls[0]["input"].get("processes") or []:
        steps = []
        for st in p.get("steps") or []:
            src = by_id.get(st.get("source_id"))
            quote = (st.get("quote") or "").strip()
            line = _find_quote(src["text"], quote) if src and quote else None
            if line is None:
                dropped += 1
                continue
            s = _step_from_text(st["name"], src["id"], line, quote)
            if st.get("kind") in ("transaction", "validation", "decision", "activity"):
                s["kind"] = st["kind"]
            if st.get("actor"):
                s["actors"] = [st["actor"]]
            s["expected"] = st.get("expected") or s["expected"]
            steps.append(s)
        if len(steps) >= 2:
            proc = {"name": p["name"][:120], "domain": p.get("domain") or _family(p["name"])[0], "steps": steps,
                    "source_ids": sorted({s["source_ref"]["source_id"] for s in steps}), "generated_by": "ai",
                    "actors": sorted({a for s in steps for a in s["actors"]})}
            proc["scenarios"] = derive_scenarios(proc)
            proc["confidence"] = round(min(0.95, 0.55 + 0.04 * len(steps)), 2)
            proc["description"] = f"{len(steps)} steps proposed by AI, every one tied to a verbatim source quote"
            kept.append(proc)
    return kept, {"dropped_unsupported_steps": dropped, "provider": out.get("provider"), "model": out.get("model")}


def _find_quote(text: str, quote: str) -> Optional[int]:
    norm = lambda s: re.sub(r"\s+", " ", s).strip().casefold()
    q = norm(quote)
    if len(q) < 8:
        return None
    flat = norm(text)
    if q not in flat:
        return None
    for i, line in enumerate(text.splitlines(), 1):
        if q[:40] in norm(line):
            return i
    return 1


# ── gaps and flow generation ─────────────────────────────────────────────────

def coverage_for_process(process: dict, tests: List[dict]) -> dict:
    covered, gaps = [], []
    for s in process.get("steps") or []:
        best, best_t = 0.0, None
        for t in tests:
            sim = text_similarity(s["name"], t["name"] + " " + (t.get("description") or ""))
            if t.get("process_id") == process.get("id"):
                sim += 0.15
            if sim > best:
                best, best_t = sim, t
        if best >= 0.34 and best_t:
            covered.append({"step_id": s["id"], "step": s["name"], "test_id": best_t["id"], "test_key": best_t["test_key"],
                            "match": round(min(best, 1.0), 2)})
        else:
            gaps.append({"step_id": s["id"], "step": s["name"], "kind": s["kind"], "source_ref": s.get("source_ref")})
    total = len(process.get("steps") or [])
    return {"covered": covered, "gaps": gaps, "coverage": round(len(covered) / total, 3) if total else 0.0}


def process_to_flow(process: dict, components: List[dict], application: str = "generic_web",
                    include_sign_in: Optional[int] = None) -> dict:
    """Editable flow draft. Reuses a component when its name clearly matches a
    process step; otherwise inserts a 'record this step' placeholder. Never
    writes a locator the documents did not give us."""
    nodes: List[dict] = []
    if include_sign_in:
        nodes.append({"id": new_node_id(), "type": "component", "component_id": include_sign_in,
                      "component_name": "Sign in & open task", "inputs": {}})
    for s in process.get("steps") or []:
        ref = s.get("source_ref") or {}
        children: List[dict] = []
        match = max(((text_similarity(s["name"], c["name"]), c) for c in components if not c.get("is_system")),
                    key=lambda t: t[0], default=(0.0, None))
        if match[1] is not None and match[0] >= 0.5:
            children.append({"id": new_node_id(), "type": "component", "component_id": match[1]["id"],
                             "component_name": match[1]["name"], "inputs": {}})
        else:
            children.append({"id": new_node_id(), "type": "comment", "todo": "record",
                             "text": f"Record this step in the application: {s['name']}"})
        if s.get("expected"):
            children.append({"id": new_node_id(), "type": "comment", "todo": "verify",
                             "text": f"Add a verification for: {s['expected']}"})
        nodes.append({"id": new_node_id(), "type": "group", "name": s["name"][:90], "children": children,
                      "source_ref": ref, "kind": s.get("kind")})
    return {"schema": SCHEMA, "application": application, "parameters": [], "nodes": nodes}
