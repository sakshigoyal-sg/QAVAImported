"""
DocumentMemoryAgent — AI-powered document ingestion into the Oracle Knowledge Base.

Call analyze_document() with any file path (PDF, DOCX, XLSX, CSV) and a module hint.
The agent uses the primary LLM to:
  1. Detect document type and Oracle module / release
  2. Extract structured test cases (even from narrative PDFs)
  3. Pull out best practices, Navigator paths, key processes
  4. Return a dict ready for kb.save_training_upload() or kb.save_smart_upload()
"""

from __future__ import annotations

import json
import logging
import re
import tempfile
import os
from pathlib import Path
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from agent.memory import AgentMemory

logger = logging.getLogger(__name__)

# ── Module keyword map (mirrors knowledge_ingester) ──────────────────────────

_MODULE_DETECTORS = {
    "Procurement": ["purchase order", "po", "requisition", "supplier", "sourcing", "rfq", "contract"],
    "Payables": ["invoice", "payment", "payables", "ap", "expense report", "supplier invoice"],
    "Receivables": ["customer", "receipt", "receivables", "ar", "collection", "billing"],
    "Finance": ["general ledger", "journal", "budget", "gl", "ledger", "asset", "intercompany"],
    "HCM": ["employee", "payroll", "hire", "workforce", "benefits", "talent", "hcm", "worker"],
    "SCM": ["inventory", "warehouse", "manufacturing", "item", "bom", "shipment", "receipt", "scm"],
    "Projects": ["project", "billing", "costing", "grant", "resource assignment"],
    "OIC": ["integration cloud", "oic", "rest adapter", "soap adapter", "orchestration", "mapping"],
    "Security": ["role", "privilege", "sod", "segregation of duties", "security console"],
    "Tax": ["tax", "vat", "withholding", "tax rule", "fiscal"],
    "Order Management": ["sales order", "order management", "fulfillment", "backorder", "pick"],
}


def _detect_module(text: str) -> str:
    text_lower = text.lower()
    scores = {m: sum(text_lower.count(kw) for kw in kws) for m, kws in _MODULE_DETECTORS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 2 else "General"


def _extract_file_text(file_path: str) -> str:
    """Extract raw text from PDF, DOCX, XLSX, CSV."""
    ext = Path(file_path).suffix.lower()
    if ext == ".pdf":
        return _extract_pdf(file_path)
    elif ext in (".docx", ".doc"):
        return _extract_word(file_path)
    elif ext in (".xlsx", ".xls"):
        return _extract_excel(file_path)
    elif ext == ".csv":
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()[:60000]
    elif ext == ".txt":
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()[:60000]
    raise ValueError(f"Unsupported file type: {ext}")


def _extract_pdf(path: str) -> str:
    try:
        import pypdf
        reader_cls = pypdf.PdfReader
    except ImportError:
        import PyPDF2 as reader_cls
    parts = []
    with open(path, "rb") as f:
        reader = reader_cls(f)
        for page in reader.pages:
            t = page.extract_text() or ""
            if t.strip():
                parts.append(t)
    return " ".join(parts)[:60000]


def _extract_word(path: str) -> str:
    import docx
    doc = docx.Document(path)
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)[:60000]


def _extract_excel(path: str) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = []
    for sheet in wb.worksheets:
        rows.append(f"\n=== Sheet: {sheet.title} ===")
        headers = None
        for row_idx, row in enumerate(sheet.iter_rows(values_only=True)):
            cells = [str(c).strip() for c in row if c is not None and str(c).strip() not in ("None", "")]
            if not cells:
                continue
            if row_idx == 0:
                headers = cells
                rows.append("Headers: " + " | ".join(cells))
            else:
                if headers and len(cells) == len(headers):
                    rows.append(" | ".join(f"{h}: {v}" for h, v in zip(headers, cells)))
                else:
                    rows.append(" | ".join(cells))
    wb.close()
    return "\n".join(rows)[:60000]


_EXTRACTION_SYSTEM_PROMPT = """You are an Oracle Fusion testing expert. Your job is to read raw document text and extract structured knowledge.

Output ONLY valid JSON, no markdown fences, no explanation. The JSON must match this schema exactly:
{
  "document_type": "test_cases | requirements | process_doc | config_guide | training_material | mixed",
  "module": "detected Oracle module name",
  "oracle_release": "e.g. 26A or unknown",
  "test_cases": [
    {
      "tc_name": "descriptive test case name",
      "test_type": "Positive | Negative | Boundary | Security",
      "priority": "High | Medium | Low",
      "preconditions": "what must be set up before this test",
      "steps": [
        {"step_no": 1, "navigation_path": "Navigator > Module > Page", "action": "action description", "expected_result": "what should happen"}
      ],
      "expected_final_outcome": "overall expected result",
      "test_data": "specific data values (IDs, names, amounts etc.)"
    }
  ],
  "best_practices": ["practice 1", "practice 2"],
  "navigator_paths": ["Navigator > Module > Subpage"],
  "key_processes": ["Process Name: brief description"],
  "module_context": "2-3 sentence summary of what this document covers"
}

Rules:
- Extract ALL test cases visible in the document. Minimum 1 if any test case exists.
- If the document is a process doc (no test cases), set test_cases to [].
- Navigator paths must contain ">". If not explicit, infer from module context.
- test_type: if the document does not specify, infer from the test case name/steps.
- Return at most 50 test cases."""


def _build_extraction_prompt(text: str, module_hint: str, filename: str) -> str:
    hint = f"\nModule hint from user: {module_hint}" if module_hint else ""
    return f"""Analyze this Oracle Fusion document and extract all structured knowledge.

Filename: {filename}{hint}

Document content:
{text[:12000]}

Extract every test case, best practice, and navigator path. Return the JSON now."""


def _parse_extraction_result(raw: str) -> dict:
    """Parse LLM output — tolerates markdown fences."""
    raw = raw.strip()
    # Strip markdown fences
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # Try to find the JSON object
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


def _make_ai_client(provider: str, api_key: str):
    """Build an AI client for the given provider."""
    provider = provider.lower()
    if provider == "anthropic":
        import anthropic
        return anthropic.Anthropic(api_key=api_key)
    elif provider in ("openai", "groq", "openrouter", "cerebras"):
        import openai as _openai
        base_urls = {
            "groq": "https://api.groq.com/openai/v1",
            "openrouter": "https://openrouter.ai/api/v1",
            "cerebras": "https://api.cerebras.ai/v1",
        }
        return _openai.OpenAI(api_key=api_key, base_url=base_urls.get(provider))
    raise ValueError(f"Unsupported provider: {provider}")


class DocumentMemoryAgent:
    """
    AI-powered document ingester. Parses any Oracle Fusion document and returns
    structured knowledge ready for KB storage and test generation few-shot context.
    """

    def __init__(self, memory: Optional["AgentMemory"] = None):
        self.memory = memory

    def analyze_document(
        self,
        file_path: str,
        module_hint: str = "",
        provider: str = "anthropic",
        api_key: str = "",
        model: str = "",
    ) -> dict:
        """
        Main entry point. Extracts structured knowledge from any file.

        Returns:
            {
                "success": True,
                "document_type": ...,
                "module": ...,
                "oracle_release": ...,
                "test_case_count": N,
                "test_cases": [...],
                "best_practices": [...],
                "navigator_paths": [...],
                "key_processes": [...],
                "module_context": "...",
                "chars_extracted": N,
                "filename": ...,
            }
        """
        path = Path(file_path)
        if not path.exists():
            return {"success": False, "error": f"File not found: {file_path}"}

        # 1. Extract text
        try:
            text = _extract_file_text(file_path)
        except Exception as e:
            return {"success": False, "error": f"Text extraction failed: {e}"}

        if not text.strip():
            return {"success": False, "error": "No text could be extracted from this file"}

        # 2. Detect module from text if no hint
        detected_module = module_hint or _detect_module(text)

        # 3. Try LLM extraction if we have credentials
        extracted = {}
        if api_key:
            try:
                extracted = self._llm_extract(text, detected_module, path.name, provider, api_key, model)
            except Exception as e:
                logger.warning("[DocumentMemoryAgent] LLM extraction failed: %s — using keyword fallback", e)
                extracted = {}

        # 4. Fallback: basic extraction if LLM unavailable or failed
        if not extracted:
            extracted = self._keyword_extract(text, detected_module)

        module = extracted.get("module") or detected_module
        test_cases = extracted.get("test_cases", [])
        best_practices = extracted.get("best_practices", [])

        # 5. Store best practices in agent memory
        if self.memory and best_practices:
            for bp in best_practices:
                try:
                    self.memory.add_best_practice(bp, area=module)
                except Exception:
                    pass

        return {
            "success": True,
            "filename": path.name,
            "document_type": extracted.get("document_type", "mixed"),
            "module": module,
            "oracle_release": extracted.get("oracle_release", "unknown"),
            "test_case_count": len(test_cases),
            "test_cases": test_cases,
            "best_practices": best_practices,
            "navigator_paths": extracted.get("navigator_paths", []),
            "key_processes": extracted.get("key_processes", []),
            "module_context": extracted.get("module_context", ""),
            "chars_extracted": len(text),
        }

    def _llm_extract(self, text: str, module_hint: str, filename: str,
                     provider: str, api_key: str, model: str) -> dict:
        """Call LLM to extract structured knowledge."""
        from core.test_generator import call_ai as _call_ai

        default_models = {
            "anthropic": "claude-haiku-4-5-20251001",
            "groq": "openai/gpt-oss-120b",  # llama-3.3-70b-versatile retired from Groq's catalog (2026-09-27)
            "openai": "gpt-4o-mini",
        }
        _model = model or default_models.get(provider.lower(), "claude-haiku-4-5-20251001")
        client = _make_ai_client(provider, api_key)

        raw = _call_ai(
            client, provider, _model,
            _EXTRACTION_SYSTEM_PROMPT,
            _build_extraction_prompt(text, module_hint, filename),
            max_tokens=4096,
        )
        return _parse_extraction_result(raw)

    def _keyword_extract(self, text: str, module: str) -> dict:
        """Fallback extraction without LLM — returns minimal structure."""
        practices = []
        for sent in re.split(r"(?<=[.!?])\s+", text):
            sent = sent.strip()
            if 30 < len(sent) < 400 and any(kw in sent.lower() for kw in [
                "best practice", "recommend", "ensure", "must be", "always", "never"
            ]):
                practices.append(sent)

        nav_paths = re.findall(r"Navigator\s*>[\w\s>]+", text)

        return {
            "document_type": "mixed",
            "module": module,
            "oracle_release": "unknown",
            "test_cases": [],
            "best_practices": practices[:10],
            "navigator_paths": list(dict.fromkeys(nav_paths))[:10],
            "key_processes": [],
            "module_context": text[:300],
        }
