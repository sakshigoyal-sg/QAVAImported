"""
Knowledge Ingester — fetches Oracle Fusion / OIC content from URLs or text,
parses and structures it, then uploads to the portal KB or agent memory.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from .memory import AgentMemory
    from .portal_client import PortalClient

logger = logging.getLogger(__name__)

# ── Oracle knowledge source patterns ──────────────────────────────────────────

_ORACLE_DOMAINS = [
    "oracle.com", "docs.oracle.com", "cloud.oracle.com",
    "oradocs.oracle.com", "support.oracle.com",
]

_SECTION_KEYWORDS = [
    "best practice", "navigate", "navigation", "user interface", "test case",
    "integration", "OIC", "fusion", "ERP", "HCM", "SCM", "financials",
    "payables", "receivables", "procurement", "order management",
    "troubleshoot", "error", "issue", "resolution", "configuration",
]

_MODULE_DETECTORS = {
    "P2P": ["purchase order", "invoice", "payment", "supplier", "requisition", "procure"],
    "O2C": ["sales order", "shipment", "receipt", "customer", "receivable", "order management"],
    "HCM": ["employee", "payroll", "benefits", "hire", "workforce", "talent"],
    "SCM": ["inventory", "warehouse", "manufacturing", "item", "bom", "serial"],
    "Finance": ["general ledger", "journal", "ledger", "asset", "budget", "gl", "ap", "ar"],
    "OIC": ["integration cloud", "oic", "rest adapter", "soap adapter", "orchestration", "mapping"],
    "Security": ["role", "privilege", "security console", "sod", "segregation of duties"],
}


class KnowledgeIngester:
    """Fetch, parse, and ingest Oracle Fusion / OIC knowledge."""

    def __init__(self, memory: "AgentMemory", portal_client: "PortalClient" = None):
        self.memory = memory
        self.portal = portal_client

    # ── Public API ─────────────────────────────────────────────────────────────

    async def ingest_url(self, url: str, module: str = "") -> dict:
        """
        Fetch content from a URL (Oracle docs, blog, etc.),
        extract useful facts and best practices, store in memory + KB.
        """
        logger.info("[Ingester] Fetching URL: %s", url)
        text = await self._fetch_text(url)
        if not text:
            return {"success": False, "error": "Could not fetch content", "url": url}

        result = self._parse_content(text, source=url, module=module or self._detect_module(text))
        await self._store(result, source=url)
        return {
            "success": True,
            "url": url,
            "facts_added": result["facts_count"],
            "practices_added": result["practices_count"],
            "module": result["module"],
        }

    async def ingest_text(self, text: str, title: str, module: str = "", source: str = "manual") -> dict:
        """
        Ingest plain text (pasted Oracle docs, notes, etc.)
        """
        detected_module = module or self._detect_module(text)
        result = self._parse_content(text, source=source, module=detected_module)
        await self._store(result, source=source, title=title)
        return {
            "success": True,
            "title": title,
            "facts_added": result["facts_count"],
            "practices_added": result["practices_count"],
            "module": result["module"],
        }

    async def ingest_best_practice(self, practice: str, area: str):
        """Add a single best practice directly."""
        self.memory.add_best_practice(practice, area)
        logger.info("[Ingester] Added best practice: %s (area=%s)", practice[:60], area)

    async def build_kb_training_entry(self, module: str, facts: list[str], practices: list[str]) -> dict:
        """
        Build a structured knowledge entry for the portal KB
        (business_process type) from collected facts/practices.
        """
        content = self._format_kb_content(module, facts, practices)
        if self.portal:
            try:
                result = await self.portal.upload_kb_text(
                    title=f"Oracle {module} Knowledge — Agent Ingested",
                    content=content,
                    module=module,
                    source="agent_ingester",
                )
                logger.info("[Ingester] Uploaded KB training entry for module=%s", module)
                return {"success": True, "kb_result": result}
            except Exception as e:
                logger.warning("[Ingester] KB upload failed: %s", e)
                return {"success": False, "error": str(e)}
        return {"success": False, "error": "No portal client configured"}

    # ── Internal ───────────────────────────────────────────────────────────────

    async def _fetch_text(self, url: str) -> str:
        """Fetch URL, return plain text (strip HTML tags)."""
        try:
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
                headers = {
                    "User-Agent": "Mozilla/5.0 (Oracle AI Agent/1.0) KnowledgeIngester"
                }
                resp = await client.get(url, headers=headers)
                resp.raise_for_status()
                html = resp.text
                # Strip HTML tags
                text = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.DOTALL | re.I)
                text = re.sub(r"<style[^>]*>.*?</style>", " ", text, flags=re.DOTALL | re.I)
                text = re.sub(r"<[^>]+>", " ", text)
                text = re.sub(r"&nbsp;", " ", text)
                text = re.sub(r"&amp;", "&", text)
                text = re.sub(r"&lt;", "<", text)
                text = re.sub(r"&gt;", ">", text)
                text = re.sub(r"\s+", " ", text).strip()
                return text[:50000]  # Cap to avoid excessive processing
        except Exception as e:
            logger.warning("[Ingester] Fetch failed for %s: %s", url, e)
            return ""

    def _detect_module(self, text: str) -> str:
        """Detect Oracle module from text content."""
        text_lower = text.lower()
        scores = {}
        for module, keywords in _MODULE_DETECTORS.items():
            scores[module] = sum(text_lower.count(kw) for kw in keywords)
        best = max(scores, key=scores.get, default="general")
        return best if scores.get(best, 0) > 2 else "general"

    def _parse_content(self, text: str, source: str, module: str) -> dict:
        """Extract facts and best practices from text."""
        facts = []
        practices = []

        sentences = re.split(r"(?<=[.!?])\s+", text)
        for sent in sentences:
            sent = sent.strip()
            if len(sent) < 20 or len(sent) > 500:
                continue

            sent_lower = sent.lower()

            # Best practice detection
            if any(kw in sent_lower for kw in ["best practice", "recommend", "should always", "ensure that", "must be"]):
                if any(kw in sent_lower for kw in _SECTION_KEYWORDS):
                    practices.append(sent)
                    continue

            # Fact detection: Oracle-specific content
            if any(kw in sent_lower for kw in _SECTION_KEYWORDS):
                if any(kw in sent_lower for kw in ["navigate", "click", "select", "enter", "submit"]):
                    facts.append(sent)
                elif any(kw in sent_lower for kw in ["error", "issue", "fail", "resolve", "troubleshoot"]):
                    facts.append(sent)
                elif any(kw in sent_lower for kw in ["integration", "oic", "adapter", "mapping"]):
                    facts.append(sent)

        # Deduplicate
        facts = list(dict.fromkeys(facts))[:20]
        practices = list(dict.fromkeys(practices))[:10]

        return {
            "facts": facts,
            "practices": practices,
            "module": module,
            "facts_count": len(facts),
            "practices_count": len(practices),
        }

    async def _store(self, result: dict, source: str, title: str = ""):
        """Store parsed content in agent memory."""
        module = result["module"]
        for fact in result["facts"]:
            self.memory.add_fact(fact, source=source, module=module)
        for practice in result["practices"]:
            area = module if module != "general" else "general"
            self.memory.add_best_practice(practice, area=area)
        logger.info(
            "[Ingester] Stored: %d facts, %d practices (module=%s)",
            result["facts_count"], result["practices_count"], module,
        )

    def _format_kb_content(self, module: str, facts: list[str], practices: list[str]) -> str:
        """Format knowledge as readable text for KB upload."""
        lines = [
            f"# Oracle {module} Knowledge Base Entry",
            f"# Generated by Oracle Autonomous Agent at {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}",
            "",
            f"## Module: {module}",
            "",
        ]
        if facts:
            lines.append("## Key Facts")
            for i, f in enumerate(facts, 1):
                lines.append(f"{i}. {f}")
            lines.append("")
        if practices:
            lines.append("## Best Practices")
            for i, p in enumerate(practices, 1):
                lines.append(f"{i}. {p}")
            lines.append("")
        return "\n".join(lines)
