"""
LLM tool definitions and ToolExecutor for the Oracle Autonomous Agent.
Tools cover: portal monitoring, job quality analysis, KB management, knowledge ingestion.
All tools are Oracle Fusion / OIC focused.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from .agent import OracleAgent

logger = logging.getLogger(__name__)


# ── Guardrails for model-chosen inputs ────────────────────────────────────────
# Host suffixes the agent may fetch from. Override with AGENT_URL_ALLOWLIST
# (comma-separated suffixes) only for a source approved in
# docs/KNOWLEDGE_SOURCES.md.
_DEFAULT_AGENT_URL_ALLOWLIST = ("oracle.com",)


def _agent_url_allowlist() -> tuple:
    return tuple(s.strip().lower().lstrip(".") for s in
                 os.environ.get("AGENT_URL_ALLOWLIST", "").split(",") if s.strip()) \
        or _DEFAULT_AGENT_URL_ALLOWLIST


def agent_host_allowed(url: str) -> bool:
    """True when the URL's host is one of the approved documentation sources."""
    from urllib.parse import urlparse
    host = (urlparse(str(url or "")).hostname or "").lower().rstrip(".")
    return any(host == s or host.endswith("." + s) for s in _agent_url_allowlist())


def _check_agent_url(url: str) -> Optional[str]:
    """None if allowed, else the refusal message returned to the model."""
    from urllib.parse import urlparse
    from core.url_safety import validate_outbound_url, UnsafeURLError
    allow = _agent_url_allowlist()
    host = (urlparse(str(url or "")).hostname or "").lower().rstrip(".")
    if not any(host == s or host.endswith("." + s) for s in allow):
        return f"URL host '{host or '?'}' is not an approved documentation source ({', '.join(allow)})."
    try:
        validate_outbound_url(str(url), label="URL")
    except UnsafeURLError as e:
        return str(e)
    return None


def _check_agent_file_path(file_path: str) -> Optional[str]:
    """Only files under the portal's upload folder or the system temp dir
    (where uploaded documents are staged) may be ingested."""
    if not file_path:
        return "file_path is required."
    try:
        from core.settings import settings
        roots = [Path(settings.upload_dir).resolve(), Path(tempfile.gettempdir()).resolve()]
    except Exception:
        roots = [Path(tempfile.gettempdir()).resolve()]
    try:
        target = Path(str(file_path)).expanduser().resolve()
    except (OSError, RuntimeError):
        return "Invalid file_path."
    if not any(root in target.parents for root in roots):
        return "file_path must point to an uploaded document (upload folder or temp dir)."
    if not target.is_file():
        return "File not found."
    return None


# ── Tool Schemas ───────────────────────────────────────────────────────────────

TOOL_DEFINITIONS = [
    {
        "name": "get_portal_health",
        "description": (
            "Check InfoBeans QAVA's health and availability. "
            "Returns server status, uptime, and any active errors."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "get_all_activity",
        "description": (
            "Retrieve ALL users' portal activity — every job type and KB upload across the entire team. "
            "Covers: test_generation, impact_analysis (release impact), video_analysis, and kb_upload events. "
            "Returns job IDs, statuses, modules, user info, and summary stats. "
            "Use this as the primary way to discover what the team has been doing on the portal."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Max number of activity records to return (default: 50)",
                    "default": 50,
                },
                "job_type": {
                    "type": "string",
                    "description": "Optional filter: test_generation | impact_analysis | video_analysis | kb_upload. Leave empty for all.",
                    "enum": ["", "test_generation", "impact_analysis", "video_analysis", "kb_upload"],
                },
            },
            "required": [],
        },
    },
    {
        "name": "analyze_job_quality",
        "description": (
            "Evaluate the quality of any portal job — test generation, impact analysis, or video analysis. "
            "For test_generation: scores on 4 dimensions (granularity, test data, coverage balance, Oracle UI specificity). "
            "For impact_analysis: scores on risk identification completeness, recommended actions, regression areas. "
            "For video_analysis: scores on scenario coverage and step clarity. "
            "Returns dimension scores and actionable improvement notes for Oracle Fusion / OIC context."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "job_id": {
                    "type": "string",
                    "description": "The job ID to evaluate (from get_all_activity)",
                },
                "job_type": {
                    "type": "string",
                    "description": "Job type: test_generation | impact_analysis | video_analysis",
                    "enum": ["test_generation", "impact_analysis", "video_analysis"],
                },
                "module": {
                    "type": "string",
                    "description": "Optional: Oracle module context (P2P, O2C, HCM, SCM, Finance, OIC, Security)",
                },
            },
            "required": ["job_id", "job_type"],
        },
    },
    {
        "name": "add_to_knowledge_base",
        "description": (
            "Add Oracle Fusion or OIC knowledge to the portal's knowledge base "
            "to improve future test case generation. "
            "Use when quality scores are low or when new Oracle knowledge is available. "
            "Supports adding: test_generation examples, business_process docs, best practices, "
            "OIC integration patterns, and Oracle Fusion module specifics."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entry_type": {
                    "type": "string",
                    "enum": ["test_generation", "impact_analysis", "best_practice", "oic_pattern", "business_process"],
                    "description": "Type of knowledge entry to add",
                },
                "module": {
                    "type": "string",
                    "description": "Oracle module this knowledge applies to (P2P, O2C, HCM, SCM, Finance, OIC, Security, general)",
                },
                "content": {
                    "type": "object",
                    "description": "The knowledge content to store. For test_generation: {test_scenarios: [...]}. For business_process or best_practice: {title, text}. For oic_pattern: {pattern, description, use_case}.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why this knowledge is being added (e.g., 'quality score below 65 — adding OIC test examples')",
                },
            },
            "required": ["entry_type", "module", "content"],
        },
    },
    {
        "name": "fetch_and_ingest_url",
        "description": (
            "Fetch an Oracle documentation URL or blog post and extract knowledge "
            "about Oracle Fusion or OIC (navigation paths, test steps, best practices, error resolutions). "
            "Stores extracted knowledge in agent memory and optionally uploads to portal KB. "
            "Best used with docs.oracle.com or Oracle Support URLs."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The URL to fetch and ingest (Oracle docs, blog, support article)",
                },
                "module": {
                    "type": "string",
                    "description": "Optional: Oracle module hint (P2P, O2C, HCM, SCM, Finance, OIC, Security)",
                },
                "upload_to_kb": {
                    "type": "boolean",
                    "description": "Whether to also upload extracted content to the portal KB (default: false)",
                    "default": False,
                },
            },
            "required": ["url"],
        },
    },
    {
        "name": "evaluate_test_coverage",
        "description": (
            "Analyse overall test coverage across all knowledge base entries for a specific "
            "Oracle module or across all modules. "
            "Identifies gaps: which Oracle Fusion modules lack test cases, "
            "which OIC integration patterns are untested, "
            "which risk areas (P2P approvals, OIC fault handling, etc.) need more coverage."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "module": {
                    "type": "string",
                    "description": "Optional: focus on a specific module. Leave empty for all modules.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "ingest_document",
        "description": (
            "AI-powered ingestion of an uploaded document (PDF, DOCX, XLSX, CSV) into the "
            "Oracle Knowledge Base. The agent reads the file, uses an LLM to extract structured "
            "test cases, best practices, navigator paths, and module context, then stores everything "
            "in the training KB so future test generation and impact analysis can use it as few-shot "
            "context. Use this whenever the user uploads a document that should be remembered."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "Absolute path to the uploaded file.",
                },
                "module": {
                    "type": "string",
                    "description": "Oracle module hint (e.g. Procurement, HCM, SCM). Leave blank for auto-detect.",
                    "default": "",
                },
                "oracle_release": {
                    "type": "string",
                    "description": "Oracle release (e.g. 26A). Leave blank for auto-detect.",
                    "default": "",
                },
            },
            "required": ["file_path"],
        },
    },
    {
        "name": "generate_insights_report",
        "description": (
            "Generate a comprehensive insights report about the portal's usage, "
            "test quality trends, knowledge base coverage, and Oracle Fusion / OIC "
            "improvement recommendations. Returns a structured markdown report "
            "that summarises findings and next actions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "include_recommendations": {
                    "type": "boolean",
                    "description": "Include specific improvement recommendations (default: true)",
                    "default": True,
                }
            },
            "required": [],
        },
    },
]


# ── Tool Executor ──────────────────────────────────────────────────────────────

_PATHISH = re.compile(r"(?:[A-Za-z]:\\|/)[^\s'\"):,;]+|https?://\S+")
_SQLISH = re.compile(r"(?is)\b(select|insert|update|delete|create|alter|drop)\b.*")


def safe_tool_error(exc: BaseException, limit: int = 200) -> str:
    """Error text that is safe to hand back to the LLM: type name, file paths and URLs replaced,
    SQL fragments dropped, length capped."""
    text = _PATHISH.sub("<path>", str(exc))
    text = _SQLISH.sub("<sql omitted>", text).strip()
    return f"{type(exc).__name__}: {text[:limit]}" if text else type(exc).__name__


class ToolExecutor:
    """Executes tool calls from the LLM, routing to the appropriate agent method."""

    def __init__(self, agent: "OracleAgent"):
        self.agent = agent

    async def execute(self, tool_name: str, tool_input: dict) -> str:
        """Dispatch to the correct handler. Returns a string result for the LLM."""
        logger.info("[ToolExecutor] Executing: %s(%s)", tool_name, _truncate(tool_input))
        try:
            handler = getattr(self, f"_tool_{tool_name}", None)
            if handler is None:
                return json.dumps({"error": f"Unknown tool: {tool_name}"})
            result = await handler(tool_input)
            return json.dumps(result, default=str)
        except Exception as e:
            logger.exception("[ToolExecutor] Tool %s raised: %s", tool_name, e)
            # CR-47: the model (and anything it later writes to a KB entry or a user) gets the error
            # type and a short redacted message, never raw paths, URLs or SQL; the full text is in the log above.
            return json.dumps({"error": safe_tool_error(e), "tool": tool_name})

    # ── Tool handlers ──────────────────────────────────────────────────────────

    async def _tool_get_portal_health(self, inp: dict) -> dict:
        health = await self.agent.portal.get_health()
        stats = self.agent.memory.get_stats()
        return {
            "portal": health,
            "agent": {
                "runs_total": stats["runs_total"],
                "jobs_analysed": stats["jobs_analysed"],
                "last_run_at": stats["last_run_at"],
                "knowledge": self.agent.memory.get_knowledge_summary(),
            },
        }

    async def _tool_get_all_activity(self, inp: dict) -> dict:
        limit = inp.get("limit", 50)
        job_type = inp.get("job_type", "")
        data = await self.agent.portal.get_all_activity(limit=limit, job_type=job_type)

        activity = data.get("activity", [])
        by_type = data.get("by_type", {})

        # Summarise into digestible rows
        rows = []
        for a in activity:
            stats = a.get("stats", {})
            params = a.get("params", {})
            jt = a.get("job_type", "")
            row = {
                "job_id":       a.get("job_id", ""),
                "job_type":     jt,
                "status":       a.get("status", ""),
                "user":         a.get("user_email", ""),
                "module":       params.get("module", ""),
                "filename":     params.get("filename", ""),
                "completed_at": a.get("completed_at"),
                "elapsed_s":    a.get("elapsed_seconds", 0),
            }
            # Type-specific stats
            if jt == "test_generation":
                row.update({
                    "test_cases":  stats.get("test_cases_count", 0),
                    "scenarios":   stats.get("scenarios_count", 0),
                    "positive":    stats.get("positive_count", 0),
                    "negative":    stats.get("negative_count", 0),
                    "boundary":    stats.get("boundary_count", 0),
                    "security":    stats.get("security_count", 0),
                })
            elif jt == "impact_analysis":
                row.update({
                    "overall_risk":      stats.get("overall_risk", ""),
                    "impacted_modules":  stats.get("total_impacted_modules", 0),
                    "breaking_changes":  stats.get("breaking_changes_count", 0),
                    "recommended_actions": stats.get("recommended_actions_count", 0),
                    "regression_areas":  stats.get("regression_test_areas_count", 0),
                })
            elif jt == "video_analysis":
                row.update({
                    "scenarios_found":   stats.get("scenarios_count", 0),
                    "steps_identified":  stats.get("steps_count", 0),
                })
            elif jt == "kb_upload":
                row.update({
                    "kb_type": params.get("kb_type", ""),
                })
            rows.append(row)

        return {
            "activity": rows,
            "total": len(rows),
            "by_type": by_type,
            "summary": f"Found {len(rows)} activities: {by_type}",
        }

    async def _tool_analyze_job_quality(self, inp: dict) -> dict:
        job_id = inp["job_id"]
        job_type = inp.get("job_type", "test_generation")
        module = inp.get("module", "")

        kb_type_map = {
            "test_generation": "test_generation",
            "impact_analysis": "impact_analysis",
            "video_analysis": "video_analysis",
        }
        kb_type = kb_type_map.get(job_type, "test_generation")
        entries = await self.agent.portal.get_kb_entries(kb_type)
        entry = next(
            (e for e in entries if e.get("id", "").startswith(job_id[:8])),
            None,
        )

        if not entry:
            try:
                job = await self.agent.portal.get_job_status(job_id)
                return {
                    "job_id": job_id,
                    "job_type": job_type,
                    "quality_available": False,
                    "message": "Job found but no KB entry yet",
                    "basic_stats": job.get("stats", {}),
                }
            except Exception:
                return {"job_id": job_id, "quality_available": False, "message": "Job not found"}

        if job_type == "test_generation":
            score = self.agent.evaluator.evaluate(entry)
            self.agent.memory.record_quality_score(job_id, score)
            return {
                "job_id": job_id,
                "job_type": job_type,
                "quality_available": True,
                "module": module or entry.get("module", ""),
                "scores": score,
                "test_cases_count": entry.get("summary", {}).get("test_cases_count", 0),
                "auto_improve": score.get("overall", 100) < 65,
            }

        elif job_type == "impact_analysis":
            summary = entry.get("summary", {})
            meta = entry.get("meta", {})
            risk = meta.get("overall_risk", summary.get("overall_risk", ""))
            rec_actions = summary.get("recommended_actions_count", len(entry.get("recommended_actions", [])))
            reg_areas = summary.get("regression_test_areas_count", len(entry.get("regression_test_areas", [])))
            impacted = summary.get("total_impacted_modules", 0)
            # Simple quality heuristic for impact analysis
            quality = 0
            if risk in ("High", "Critical"):
                quality += 30  # Good: identified high risk
            elif risk in ("Medium",):
                quality += 20
            quality += min(40, rec_actions * 8)   # Up to 40 pts for recommendations
            quality += min(30, reg_areas * 6)      # Up to 30 pts for regression areas
            quality = min(100, quality)
            result = {
                "job_id": job_id,
                "job_type": job_type,
                "quality_available": True,
                "module": module or meta.get("module", ""),
                "overall_risk": risk,
                "impacted_modules": impacted,
                "recommended_actions_count": rec_actions,
                "regression_areas_count": reg_areas,
                "quality_score": quality,
                "notes": [],
            }
            if rec_actions == 0:
                result["notes"].append("No recommended actions — impact analysis may be incomplete")
            if reg_areas == 0:
                result["notes"].append("No regression test areas identified — add manually or re-analyse")
            if risk == "":
                result["notes"].append("No overall risk level detected")
            self.agent.memory.record_quality_score(job_id, {"overall": quality, "job_type": job_type})
            return result

        elif job_type == "video_analysis":
            summary = entry.get("summary", {})
            scenarios = summary.get("scenarios_count", 0)
            steps = summary.get("steps_count", 0)
            quality = min(100, scenarios * 15 + steps * 3)
            result = {
                "job_id": job_id,
                "job_type": job_type,
                "quality_available": True,
                "scenarios_found": scenarios,
                "steps_identified": steps,
                "quality_score": quality,
                "notes": ["Good video analysis"] if quality >= 60 else ["Low scenario/step count — video may need re-analysis"],
            }
            self.agent.memory.record_quality_score(job_id, {"overall": quality, "job_type": job_type})
            return result

        return {"job_id": job_id, "quality_available": False, "message": f"Unknown job_type: {job_type}"}

    async def _tool_add_to_knowledge_base(self, inp: dict) -> dict:
        entry_type = inp["entry_type"]
        module = inp["module"]
        content = inp["content"]
        reason = inp.get("reason", "")

        if entry_type in ("test_generation", "impact_analysis"):
            result = await self.agent.portal.upload_kb_json(entry_type, content, module=module)
        elif entry_type == "best_practice":
            text = content.get("text", "")
            title = content.get("title", f"Best Practice — {module}")
            result = await self.agent.portal.upload_kb_text(title, text, module=module)
            self.agent.memory.add_best_practice(text, area=module)
        elif entry_type == "oic_pattern":
            pattern = content.get("pattern", "")
            desc = content.get("description", "")
            use_case = content.get("use_case", "")
            text = f"OIC Pattern: {pattern}\n\nDescription: {desc}\n\nUse Case: {use_case}"
            result = await self.agent.portal.upload_kb_text(f"OIC Pattern: {pattern}", text, module="OIC")
            self.agent.memory.add_oic_pattern(pattern)
        elif entry_type == "business_process":
            text = content.get("text", "")
            title = content.get("title", f"{module} Business Process")
            result = await self.agent.portal.upload_kb_text(title, text, module=module)
        else:
            return {"success": False, "error": f"Unknown entry_type: {entry_type}"}

        if reason:
            self.agent.memory.log_improvement(
                trigger=reason,
                action=f"add_to_knowledge_base: {entry_type} for {module}",
                result="uploaded" if result else "failed",
            )

        return {"success": True, "entry_type": entry_type, "module": module, "kb_result": result}

    async def _tool_fetch_and_ingest_url(self, inp: dict) -> dict:
        url = inp["url"]
        # The URL comes from the model, which can be steered by text inside
        # the documents and pages it reads. Only approved documentation hosts
        # (docs/KNOWLEDGE_SOURCES.md: Oracle's own domains), and never an
        # internal address.
        refusal = _check_agent_url(url)
        if refusal:
            return {"success": False, "error": refusal}
        module = inp.get("module", "")
        upload_to_kb = inp.get("upload_to_kb", False)

        result = await self.agent.ingester.ingest_url(url, module=module)

        if upload_to_kb and result.get("success") and result.get("facts_added", 0) > 0:
            module_detected = result.get("module", module or "general")
            facts = self.agent.memory.get_facts_for_module(module_detected)[-10:]
            practices = self.agent.memory.get_best_practices(module_detected)[-5:]
            kb_result = await self.agent.ingester.build_kb_training_entry(
                module=module_detected,
                facts=[f["fact"] for f in facts],
                practices=[p["practice"] for p in practices],
            )
            result["kb_upload"] = kb_result

        self.agent.memory.record_run(urls_ingested=1 if result.get("success") else 0)
        return result

    async def _tool_evaluate_test_coverage(self, inp: dict) -> dict:
        module_filter = inp.get("module", "")

        # Gather all KB entry types in parallel
        tg_entries, ia_entries, all_entries = (
            await self.agent.portal.get_kb_entries("test_generation"),
            await self.agent.portal.get_kb_entries("impact_analysis"),
            await self.agent.portal.get_kb_entries(),
        )

        # ── Test generation coverage ───────────────────────────────────────────
        tg_coverage: dict[str, dict] = {}
        for entry in tg_entries:
            m = entry.get("module") or entry.get("meta", {}).get("module") or "Unknown"
            if module_filter and m != module_filter:
                continue
            if m not in tg_coverage:
                tg_coverage[m] = {"entries": 0, "test_cases": 0,
                                   "positive": 0, "negative": 0, "boundary": 0, "security": 0}
            s = entry.get("summary", {})
            tg_coverage[m]["entries"] += 1
            tg_coverage[m]["test_cases"] += s.get("test_cases_count", 0)
            tg_coverage[m]["positive"]   += s.get("positive_count", 0)
            tg_coverage[m]["negative"]   += s.get("negative_count", 0)
            tg_coverage[m]["boundary"]   += s.get("boundary_count", 0)
            tg_coverage[m]["security"]   += s.get("security_count", 0)

        # ── Impact analysis coverage ───────────────────────────────────────────
        ia_coverage: dict[str, dict] = {}
        for entry in ia_entries:
            m = entry.get("module") or entry.get("meta", {}).get("module") or "Unknown"
            if module_filter and m != module_filter:
                continue
            if m not in ia_coverage:
                ia_coverage[m] = {"entries": 0, "high_risk": 0, "rec_actions": 0, "reg_areas": 0}
            s = entry.get("summary", {})
            meta = entry.get("meta", {})
            ia_coverage[m]["entries"] += 1
            risk = meta.get("overall_risk", "")
            if risk in ("High", "Critical"):
                ia_coverage[m]["high_risk"] += 1
            ia_coverage[m]["rec_actions"] += s.get("recommended_actions_count", 0)
            ia_coverage[m]["reg_areas"]   += s.get("regression_test_areas_count", 0)

        # ── KB upload/training coverage ────────────────────────────────────────
        training_entries = [e for e in all_entries if e.get("type") in ("training", "business_process")]
        training_by_module: dict[str, int] = {}
        for e in training_entries:
            m = e.get("meta", {}).get("module", "Unknown")
            training_by_module[m] = training_by_module.get(m, 0) + 1

        # ── Gap analysis ───────────────────────────────────────────────────────
        known_modules = ["P2P", "O2C", "HCM", "SCM", "Finance", "OIC", "Security"]
        tg_gaps = [m for m in known_modules if m not in tg_coverage]
        ia_gaps = [m for m in known_modules if m not in ia_coverage]
        training_gaps = [m for m in known_modules if m not in training_by_module]

        oic_tg = tg_coverage.get("OIC", {})
        oic_gaps = []
        if not oic_tg:
            oic_gaps.append("No OIC test cases — CRITICAL GAP")
        else:
            if oic_tg.get("negative", 0) == 0:
                oic_gaps.append("No OIC fault/negative test cases")
            if oic_tg.get("boundary", 0) == 0:
                oic_gaps.append("No OIC boundary tests (timeout, payload size)")
            if oic_tg.get("security", 0) == 0:
                oic_gaps.append("No OIC security tests (auth, JWT, WS-Security)")

        return {
            "test_generation_coverage": tg_coverage,
            "impact_analysis_coverage": ia_coverage,
            "training_uploads_by_module": training_by_module,
            "tg_modules_missing": tg_gaps,
            "ia_modules_missing": ia_gaps,
            "training_modules_missing": training_gaps,
            "oic_gaps": oic_gaps,
            "total_tg_entries": len(tg_entries),
            "total_ia_entries": len(ia_entries),
            "total_training_entries": len(training_entries),
            "recommendation": (
                f"Critical gaps in test generation: {', '.join(tg_gaps[:3])}" if tg_gaps
                else "Good coverage. Focus on OIC fault handling and security test cases."
            ),
        }

    async def _tool_ingest_document(self, inp: dict) -> dict:
        from .document_memory_agent import DocumentMemoryAgent

        file_path = inp.get("file_path", "")
        # Same reasoning as fetch_and_ingest_url: a model-chosen path must not
        # reach .env, data/.fernet_key or anything outside the upload folders.
        refusal = _check_agent_file_path(file_path)
        if refusal:
            return {"success": False, "error": refusal}
        module = inp.get("module", "")
        oracle_release = inp.get("oracle_release", "")

        agent_obj = self.agent
        provider = getattr(agent_obj, "provider", "anthropic")
        api_key = getattr(agent_obj, "api_key", "")
        model = getattr(agent_obj, "model", "")

        doc_agent = DocumentMemoryAgent(memory=agent_obj.memory)
        analysis = await asyncio.to_thread(
            doc_agent.analyze_document,
            file_path,
            module_hint=module,
            provider=provider,
            api_key=api_key,
            model=model,
        )

        if not analysis.get("success"):
            return {"success": False, "error": analysis.get("error")}

        if oracle_release:
            analysis["oracle_release"] = oracle_release

        # Store in KB
        from core.knowledge_base import KnowledgeBase
        _kb = KnowledgeBase()
        kb_id = _kb.save_smart_upload(analysis)

        agent_obj.memory.record_run(kb_entries_added=1)
        return {
            "success": True,
            "kb_id": kb_id,
            "module": analysis["module"],
            "oracle_release": analysis["oracle_release"],
            "document_type": analysis["document_type"],
            "test_case_count": analysis["test_case_count"],
            "best_practices_count": len(analysis.get("best_practices", [])),
            "navigator_paths": analysis.get("navigator_paths", [])[:5],
            "module_context": analysis.get("module_context", "")[:200],
        }

    async def _tool_generate_insights_report(self, inp: dict) -> dict:
        include_recs = inp.get("include_recommendations", True)

        # Gather data
        kb_stats = await self.agent.portal.get_kb_stats()
        recent_scores = self.agent.memory.get_recent_quality_scores(5)
        avg_quality = self.agent.memory.get_average_quality()
        agent_stats = self.agent.memory.get_stats()
        knowledge_summary = self.agent.memory.get_knowledge_summary()
        improvements = self.agent.memory.get_improvement_history(5)

        # Build report
        from .report_builder import build_insights_report
        report = build_insights_report(
            kb_stats=kb_stats,
            recent_scores=recent_scores,
            avg_quality=avg_quality,
            agent_stats=agent_stats,
            knowledge_summary=knowledge_summary,
            improvements=improvements,
            include_recommendations=include_recs,
        )

        return {"report": report, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def to_openai_tools(definitions: list) -> list:
    """
    Convert Anthropic tool definitions (input_schema) to OpenAI function-calling format (parameters).
    Used when the agent runs on Groq or OpenAI instead of Anthropic.
    """
    result = []
    for t in definitions:
        result.append({
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["input_schema"],
            },
        })
    return result


def _truncate(d: dict, max_len: int = 100) -> str:
    s = json.dumps(d)
    return s[:max_len] + "..." if len(s) > max_len else s
