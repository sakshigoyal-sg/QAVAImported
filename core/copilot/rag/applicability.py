"""Release applicability and product-family relevance for retrieved chunks (post-retrieval re-ranking).

Measured problem (docs/engineering/oracle-local-intelligence-validation.md, dev split): about one in three release-tagged chunks came from a
different release than the question and about 43% of scored chunks from another product family. Blind exclusion would be wrong: an older-release
chapter can be the only text for a topic, and a Procurement chunk can be the right answer to a Manufacturing question.

So this never DROPS a chunk. It demotes (multiplies the distance) when the chunk is demonstrably less applicable, and leaves a legitimate
dependency alone:
  * release: demoted only when a target release is known (named in the question, or supplied) and the chunk's release is known and differs.
    Chunks with no release are neutral. Older copies of a chapter that a newer release also supplies are mildly demoted when no target is known.
  * family: demoted only when both the question's pillar and the chunk's pillar are known and differ AND no relationship connects them.
    A relationship is a published edge in data/oracle_knowledge/process_models/module_relationships.json (stored-text co-mention evidence,
    so it marks a PLAUSIBLE dependency, never a verified execution dependency). Readiness and common-application chunks are neutral.
Every chunk gets `_applicability` explaining what happened. Pure functions: no network, no model call, no store write.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

_REL_RX = re.compile(r"(?<![0-9A-Za-z])(2\d)\s?([A-Da-d])(?![0-9A-Za-z])")
_URL_REL = re.compile(r"/(\d{2}[a-d])/", re.I)
_URL_FAM = re.compile(r"/saas/([a-z0-9-]+)/")
RELEASE_FACTOR = 1.15
FAMILY_FACTOR = 1.15
SUPERSEDED_FACTOR = 1.05
_REL_FILE = Path(__file__).resolve().parents[3] / "data" / "oracle_knowledge" / "process_models" / "module_relationships.json"
_NEUTRAL_FAMILIES = {"readiness", "applications-common", "fusion-applications-common", "common"}
FAMILY_TO_PILLAR = {"human-resources": "HCM", "talent-management": "HCM", "financials": "Financials", "procurement": "Procurement",
                    "supply-chain-management": "SCM", "supply-chain-and-manufacturing": "SCM", "project-management": "Projects",
                    "project-portfolio-management": "Projects", "sales": "CX", "service": "CX"}
# modules whose metadata spelling differs from the pillar names used in module_relationships.json
_PILLAR_ALIAS = {"finance": "Financials", "financials": "Financials", "hcm": "HCM", "scm": "SCM", "procurement": "Procurement", "projects": "Projects",
                 "manufacturing": "SCM", "cx": "CX"}
# Short module codes (the vocabulary of youtube_ingester.detect_module, which the runtime uses). core.knowledge_service.resolve_module substring-matches
# these into unrelated modules ('AR' -> IoT and Smart Manufacturing, 'AP' -> Fiscal Document Capture, 'GL' -> Global Trade Management, 'PO' -> Local
# Compliance and Reporting), so they are resolved explicitly here instead.
_SHORT_CODES = {"ap": "Financials", "ar": "Financials", "gl": "Financials", "fa": "Financials", "cm": "Financials", "tax": "Financials", "po": "Procurement",
                "ppm": "Projects", "mfg": "SCM"}


def detect_release(text: str) -> Optional[str]:
    """First release token such as '26B' named in the text, upper-cased; None when none is named."""
    m = _REL_RX.search(text or "")
    return (m.group(1) + m.group(2)).upper() if m else None


def _meta(chunk: dict) -> dict:
    return chunk.get("metadata") or {}


def chunk_release(chunk: dict) -> str:
    md = _meta(chunk)
    for key in ("release", "oracle_release"):
        v = str(md.get(key) or "").strip().upper()
        if re.fullmatch(r"\d{2}[A-D]", v):
            return v
    m = _URL_REL.search(str(md.get("url") or md.get("source_url") or ""))
    return m.group(1).upper() if m else ""


def _url_family(chunk: dict) -> str:
    m = _URL_FAM.search(str(_meta(chunk).get("url") or _meta(chunk).get("source_url") or ""))
    return m.group(1) if m else ""


def pillar_of_module(module: Optional[str]) -> str:
    """Pillar for a module or pillar spelling ('' when it does not resolve)."""
    if not module or module == "GENERAL":
        return ""
    low = module.strip().lower()
    if low in _SHORT_CODES:
        return _SHORT_CODES[low]
    if low in _PILLAR_ALIAS:
        return _PILLAR_ALIAS[low]
    for prefix, pillar in (("hcm", "HCM"), ("financials", "Financials")):  # e.g. 'HCM Integration', 'Financials Common': registry has no row for them
        if low.startswith(prefix):
            return pillar
    try:
        from core.knowledge_service import resolve_module
        _, pillar = resolve_module(module)
    except Exception:
        return ""
    return _PILLAR_ALIAS.get((pillar or "").lower(), pillar or "")


def chunk_pillar(chunk: dict) -> str:
    fam = _url_family(chunk)
    if fam in _NEUTRAL_FAMILIES:
        return ""
    if fam in FAMILY_TO_PILLAR:
        return FAMILY_TO_PILLAR[fam]
    return pillar_of_module(str(_meta(chunk).get("module") or ""))


@lru_cache(maxsize=1)
def _edges() -> tuple:
    try:
        rels = json.loads(_REL_FILE.read_text())["relationships"]
    except Exception:
        return ()
    return tuple((r["from_pillar"], r["to_pillar"], r["relation"], r["from_module"], r["to_module"]) for r in rels)


def related(target_pillar: str, other_pillar: str, target_module: str = "") -> Optional[str]:
    """Relation name when a published edge connects the two pillars (either direction); module-level edges are preferred."""
    best = None
    for fp, tp, rel, fm, tm in _edges():
        if {fp, tp} == {target_pillar, other_pillar}:
            if target_module and target_module in (fm, tm):
                return rel
            best = best or rel
    return best


def rerank(chunks: list, question: str, module: str = "", target_release: Optional[str] = None, n: Optional[int] = None) -> list:
    """Stable re-rank by applicability-adjusted distance; tags each chunk with `_applicability`. Never drops a chunk unless `n` trims the tail."""
    if not chunks:
        return chunks
    target = (target_release or detect_release(question) or "").upper() or None
    tpillar = pillar_of_module(module)
    releases = {}
    for c in chunks:
        t = str(_meta(c).get("title") or "").strip().lower()
        r = chunk_release(c)
        if t and r:
            releases.setdefault(t, set()).add(r)
    scored = []
    for i, c in enumerate(chunks):
        d = float(c.get("distance", 0.0) or 0.0)
        tags, factor = [], 1.0
        rel = chunk_release(c)
        if target and rel and rel != target:
            factor *= RELEASE_FACTOR
            tags.append(f"release_mismatch:{rel}!={target}")
        elif not target and rel:
            t = str(_meta(c).get("title") or "").strip().lower()
            if t and len(releases.get(t, ())) > 1 and rel < max(releases[t]):
                factor *= SUPERSEDED_FACTOR
                tags.append(f"superseded_by_newer:{max(releases[t])}")
        cp = chunk_pillar(c)
        if tpillar and cp and cp != tpillar:
            rel_name = related(tpillar, cp, str(module))
            if rel_name:
                tags.append(f"legitimate_dependency:{rel_name}")
            else:
                factor *= FAMILY_FACTOR
                tags.append(f"off_family:{cp}!={tpillar}")
        c["_applicability"] = {"target_release": target, "target_pillar": tpillar or None, "chunk_release": rel or None, "chunk_pillar": cp or None, "adjustments": tags}
        scored.append((d * factor, i, c))
    scored.sort(key=lambda x: (x[0], x[1]))
    out = [c for _, _, c in scored]
    return out[:n] if n else out
