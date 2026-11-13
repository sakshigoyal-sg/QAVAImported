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

    async def ingest_file(self, path: str, module: str = "") -> dict:
        """Ingest PDF, Excel, Word, or video file into Oracle knowledge base.
        Excel files that look like Oracle config workbooks (≥3 matching sheet names)
        are routed through ConfigWorkbookReviewer for structured analysis."""
        from pathlib import Path as _Path
        p = _Path(path)
        if not p.exists():
            return {"success": False, "error": f"File not found: {path}"}
        ext = p.suffix.lower()

        # ── Config workbook fast-path for Excel files ──────────────────────────
        if ext in (".xlsx", ".xls"):
            try:
                import openpyxl
                wb = openpyxl.load_workbook(str(p), read_only=True, data_only=True)
                sheet_names = list(wb.sheetnames)
                wb.close()
                from .config_workbook_reviewer import is_config_workbook, ConfigWorkbookReviewer
                if is_config_workbook(sheet_names):
                    logger.info("[Ingester] %s detected as config workbook — routing to ConfigWorkbookReviewer", p.name)
                    reviewer = ConfigWorkbookReviewer(self.memory)
                    workbook_data = reviewer.parse_workbook(str(p))
                    if not workbook_data.get("success"):
                        return {"success": False, "error": workbook_data.get("error", "Parse failed")}
                    detected_module = module or workbook_data.get("module_detected", "General")
                    workbook_data["module_detected"] = detected_module
                    validation = reviewer.validate_completeness(workbook_data)
                    # Store in memory if memory is available
                    if self.memory:
                        self.memory.store_config_workbook(
                            filename=p.name,
                            module=detected_module,
                            summary={
                                "config_items_count": workbook_data.get("config_items_count", 0),
                                "completeness_score": validation.get("completeness_score", 0),
                                "tbd_count": validation.get("tbd_count", 0),
                                "high_risk_tbd_count": validation.get("high_risk_tbd_count", 0),
                                "sheet_names": workbook_data.get("sheet_names", []),
                            },
                        )
                    logger.info(
                        "[Ingester] Config workbook %s → %d items, score=%d, module=%s",
                        p.name, workbook_data.get("config_items_count", 0),
                        validation.get("completeness_score", 0), detected_module,
                    )
                    return {
                        "success": True,
                        "file": p.name,
                        "file_type": ext,
                        "ingestion_type": "config_workbook",
                        "module": detected_module,
                        "config_items_count": workbook_data.get("config_items_count", 0),
                        "completeness_score": validation.get("completeness_score", 0),
                        "tbd_count": validation.get("tbd_count", 0),
                        "high_risk_tbd_count": validation.get("high_risk_tbd_count", 0),
                        "missing_mandatory_fields": validation.get("missing_mandatory_fields", []),
                        "validation_status": validation.get("status", "UNKNOWN"),
                        "workbook_data": workbook_data,
                        "validation": validation,
                    }
            except Exception as _e:
                logger.warning("[Ingester] Config workbook check failed for %s: %s — falling back to standard extraction", p.name, _e)

        # ── Standard extraction path ───────────────────────────────────────────
        text = ""
        try:
            if ext == ".pdf":
                text = self._extract_pdf(str(p))
            elif ext in (".xlsx", ".xls"):
                text = self._extract_excel(str(p))
            elif ext in (".docx", ".doc"):
                text = self._extract_word(str(p))
            elif ext in (".mp4", ".mov", ".avi", ".mkv", ".webm"):
                text = await self._transcribe_video(str(p))
            else:
                return {
                    "success": False,
                    "error": f"Unsupported: {ext}. Use .pdf .xlsx .xls .docx .doc .mp4 .mov .avi .mkv"
                }
        except ImportError as e:
            return {"success": False, "error": f"Missing package: {e}"}
        except Exception as e:
            return {"success": False, "error": f"Extraction failed: {e}"}
        if not text.strip():
            return {"success": False, "error": "No text extracted from file"}
        detected_module = module or self._detect_module(text)
        result = self._parse_content(text, source=str(p), module=detected_module)
        await self._store(result, source=str(p), title=p.stem)
        logger.info("[Ingester] %s → %d facts, %d practices (module=%s)",
                    p.name, result["facts_count"], result["practices_count"], detected_module)
        return {
            "success": True,
            "file": p.name,
            "file_type": ext,
            "ingestion_type": "knowledge",
            "facts_added": result["facts_count"],
            "practices_added": result["practices_count"],
            "module": result["module"],
            "chars_extracted": len(text),
        }

    def _extract_pdf(self, path: str) -> str:
        try:
            import pypdf
            reader_cls = pypdf.PdfReader
        except ImportError:
            import PyPDF2 as pypdf2
            reader_cls = pypdf2.PdfReader
        parts = []
        with open(path, "rb") as f:
            reader = reader_cls(f)
            for page in reader.pages:
                t = page.extract_text() or ""
                if t.strip():
                    parts.append(t)
        return " ".join(parts)[:60000]

    def _extract_excel(self, path: str) -> str:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        rows = []
        for sheet in wb.worksheets:
            rows.append(f"\n=== Sheet: {sheet.title} ===")
            header_row = None
            for row_idx, row in enumerate(sheet.iter_rows(values_only=True)):
                cells = [str(c).strip() for c in row
                         if c is not None and str(c).strip() not in ("None", "")]
                if not cells:
                    continue
                if row_idx == 0:
                    header_row = cells
                    rows.append("Headers: " + " | ".join(cells))
                else:
                    if header_row and len(cells) == len(header_row):
                        rows.append(" | ".join(f"{h}: {v}" for h, v in zip(header_row, cells)))
                    else:
                        rows.append(" | ".join(cells))
        wb.close()
        return "\n".join(rows)[:60000]

    def _extract_word(self, path: str) -> str:
        import docx
        doc = docx.Document(path)
        parts = []
        for para in doc.paragraphs:
            if para.text.strip():
                parts.append(para.text.strip())
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        return "\n".join(parts)[:60000]

    async def _transcribe_video(self, path: str) -> str:
        import whisper, asyncio
        loop = asyncio.get_event_loop()
        def _run():
            m = whisper.load_model("base")
            return m.transcribe(path, fp16=False).get("text", "")
        return await loop.run_in_executor(None, _run)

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
        """Fetch URL, return plain text (strip HTML tags).

        Redirects are followed by hand, one validated hop at a time. With
        follow_redirects=True only the FIRST url was ever checked (agent/tools.py
        _check_agent_url), so an open redirect on an approved documentation host
        could steer this fetch to an internal address (cloud metadata, localhost)
        and the response would be ingested into the knowledge base. Every hop must
        be a public address; a fetch that started on an approved host must stay on
        approved hosts. The body is read with a size cap instead of fully into memory.
        """
        import asyncio
        from agent.tools import agent_host_allowed
        from core.url_safety import UnsafeURLError, validate_outbound_url
        max_hops, max_bytes = 5, 2 * 1024 * 1024
        try:
            stay_on_approved = agent_host_allowed(url)
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
                headers = {
                    "User-Agent": "Mozilla/5.0 (Oracle AI Agent/1.0) KnowledgeIngester"
                }
                current = url
                for _hop in range(max_hops + 1):
                    try:
                        await asyncio.to_thread(validate_outbound_url, current, label="URL")
                    except UnsafeURLError as e:
                        logger.warning("[Ingester] Refused %s: %s", current, e)
                        return ""
                    if stay_on_approved and not agent_host_allowed(current):
                        logger.warning("[Ingester] Refused redirect to unapproved host: %s", current)
                        return ""
                    async with client.stream("GET", current, headers=headers) as resp:
                        location = resp.headers.get("location")
                        if resp.is_redirect and location:
                            current = str(resp.url.join(location))
                            continue
                        resp.raise_for_status()
                        body = bytearray()
                        async for chunk in resp.aiter_bytes():
                            body += chunk
                            if len(body) > max_bytes:
                                break
                        html = bytes(body).decode(resp.encoding or "utf-8", errors="replace")
                    break
                else:
                    logger.warning("[Ingester] Too many redirects for %s", url)
                    return ""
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

        _ORACLE_RELEVANCE = [
            "oracle", "fusion", "oic", "navigate", "click", "select",
            "enter", "submit", "purchase order", "invoice", "payment",
            "supplier", "requisition", "employee", "payroll", "inventory",
            "integration", "adapter", "mapping", "journal", "ledger",
            "approval", "workflow", "test case", "test step", "test data",
            "error", "issue", "fail", "resolve", "configure", "setup",
            "validation", "procurement", "receivables", "payables",
            "hcm", "scm", "navigator", "springboard", "worklist",
            "business unit", "period", "save and close", "manage",
            "create order", "release", "confirm", "transfer",
            "hire to retire", "h2r", "e2e",
        ]

        sentences = re.split(r"(?<=[.!?])\s+", text)
        for sent in sentences:
            sent = sent.strip()
            if len(sent) < 30 or len(sent) > 500:
                continue
            sent_lower = sent.lower()

            if any(kw in sent_lower for kw in [
                "best practice", "recommend", "should always",
                "ensure that", "must be", "it is important",
                "always include", "never use", "avoid",
            ]):
                practices.append(sent)
                continue

            if any(kw in sent_lower for kw in _ORACLE_RELEVANCE):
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
