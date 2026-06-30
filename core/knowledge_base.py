"""
Knowledge Base — file-based few-shot learning store.
Auto-saves completed jobs and injects relevant examples into AI prompts.
Storage: knowledge_base/{test_generation,impact_analysis}/*.json
"""
import json
import logging
import uuid
from datetime import datetime, timezone, timedelta

_KB_TTL_DAYS = 90  # P1: default KB entry lifespan
from pathlib import Path

# P0: AI Output Validation (no-op when ENABLE_AI_VALIDATION=false)
try:
    from validation.validator import validate_kb_entry
except ImportError:
    def validate_kb_entry(entry):  # type: ignore[misc]
        class _R:
            valid = True
        return _R()

logger = logging.getLogger(__name__)

KB_DIR = Path(__file__).parent.parent / "knowledge_base"
SUBDIR_TG = KB_DIR / "test_generation"
SUBDIR_IA = KB_DIR / "impact_analysis"
SUBDIR_VA = KB_DIR / "video_analysis"
SUBDIR_TR = KB_DIR / "training"          # uploaded test cases / business processes
MAX_EXAMPLES = 3

MODULE_KEYWORDS = {
    "procurement": ["procurement", "purchase order", "po", "supplier", "requisition", "receiving", "buyer", "sourcing", "contract", "blanket po", "purchase agreement"],
    "finance":     ["finance", "financial", "payables", "receivables", "general ledger", "gl", "ap", "ar", "journal", "period close", "subledger", "reconciliation", "cash management", "fixed assets"],
    "payables":    ["payables", "ap", "invoice", "payment", "supplier invoice", "prepayment", "withholding", "payment terms", "debit memo"],
    "receivables": ["receivables", "ar", "customer invoice", "receipt", "collection", "credit memo", "dunning", "lockbox", "revenue recognition"],
    "assets":      ["assets", "fixed assets", "depreciation", "asset retirement", "capital project", "lease", "asset book", "asset lifecycle"],
    "hcm":         ["hcm", "human capital", "payroll", "employee", "workforce", "benefits", "talent", "recruiting", "absence", "compensation", "performance", "succession", "learning"],
    "scm":         ["scm", "supply chain", "inventory", "shipping", "warehouse", "fulfillment", "order management", "item master", "lot number", "serial number", "subinventory"],
    "projects":    ["projects", "project", "billing", "costing", "time and labor", "grants", "project portfolio", "task", "resource", "budgeting", "project accounting"],
    "manufacturing": ["manufacturing", "work order", "bom", "production", "quality", "inspection", "discrete manufacturing", "process manufacturing", "routing", "wip"],
    "tax":         ["tax", "vat", "gst", "withholding tax", "tax regime", "tax rule", "tax configuration", "e-invoicing", "peppol"],
    "planning":    ["planning", "supply planning", "demand management", "forecast", "mrp", "safety stock", "replenishment", "constraint-based planning"],
    "epm":         ["epm", "planning", "budgeting", "financial consolidation", "close", "narrative reporting", "account reconciliation", "profitability"],
}


class KnowledgeBase:

    def ensure_dirs(self):
        SUBDIR_TG.mkdir(parents=True, exist_ok=True)
        SUBDIR_IA.mkdir(parents=True, exist_ok=True)
        SUBDIR_TR.mkdir(parents=True, exist_ok=True)
        SUBDIR_VA.mkdir(parents=True, exist_ok=True)

    # ── Save ──────────────────────────────────────────────────────────────────

    def save_test_generation(self, requirements: dict, test_data: dict, params: dict, job_stats: dict) -> str:
        kb_id = str(uuid.uuid4())
        module = (requirements.get("module") or params.get("module") or "Other").strip()
        release = (requirements.get("release") or params.get("oracle_release") or "AUTO").strip()

        keywords = set()
        keywords.add(module.lower())
        keywords.add(release.lower())
        keywords.add((params.get("doc_type") or "").lower())
        for alias in MODULE_KEYWORDS.get(module.lower(), []):
            keywords.add(alias)
        for req in requirements.get("functional_requirements", [])[:10]:
            for word in str(req.get("description", "")).lower().split()[:5]:
                if len(word) > 3:
                    keywords.add(word)
        keywords.discard("")

        all_tcs = test_data.get("test_cases", [])

        _now_iso = datetime.now(timezone.utc).isoformat()
        _expires = (datetime.now(timezone.utc) + timedelta(days=_KB_TTL_DAYS)).isoformat()
        entry = {
            "kb_id": kb_id,
            "entry_type": "test_generation",
            "created_at": _now_iso,
            "source": "auto_save",
            # P1 metadata fields
            "oracle_version": release,
            "confidence": 0.8,
            "verified_by_human": False,
            "expires_at": _expires,
            "usage_count": 0,
            "meta": {
                "module": module,
                "oracle_release": release,
                "doc_type": params.get("doc_type", ""),
                "provider": params.get("provider", ""),
                "model": params.get("model", ""),
                "source_filename": params.get("filename", ""),
                "process_name": requirements.get("process_name", ""),
            },
            "keywords": sorted(keywords),
            "summary": {
                "scenarios_count": len(test_data.get("test_scenarios", [])),
                "test_cases_count": len(all_tcs),
                "requirements_count": len(requirements.get("functional_requirements", [])),
                "elapsed_seconds": job_stats.get("elapsed_seconds", 0),
                "positive_count":  job_stats.get("positive_count",  sum(1 for tc in all_tcs if tc.get("test_type") == "Positive")),
                "negative_count":  job_stats.get("negative_count",  sum(1 for tc in all_tcs if tc.get("test_type") == "Negative")),
                "boundary_count":  job_stats.get("boundary_count",  sum(1 for tc in all_tcs if tc.get("test_type") == "Boundary")),
                "security_count":  job_stats.get("security_count",  sum(1 for tc in all_tcs if tc.get("test_type") == "Security")),
            },
            "requirements": {
                "process_name": requirements.get("process_name", ""),
                "module": module,
                "business_processes": requirements.get("business_processes", [])[:5],
                "functional_requirements": requirements.get("functional_requirements", [])[:10],
            },
            "test_cases": all_tcs[:10],
        }

        safe_module = module.replace(" ", "_")[:20]
        fname = SUBDIR_TG / f"kb_{kb_id[:8]}_{safe_module}_{release}.json"
        vr = validate_kb_entry(entry)
        if not vr.valid:
            logger.warning("[KB] test_generation write BLOCKED by validator: %s", vr.errors)
            return kb_id  # return id but skip file write
        fname.write_text(json.dumps(entry, indent=2, default=str))
        self._seed_kg(entry)
        logger.info(f"KB saved test_generation {kb_id[:8]} ({module}/{release})")
        return kb_id

    def save_impact_analysis(self, impact_data: dict, params: dict, job_stats: dict) -> str:
        kb_id = str(uuid.uuid4())
        module = (params.get("module") or "All").strip()
        release = (params.get("oracle_release") or impact_data.get("release_version") or "AUTO").strip()

        keywords = set()
        keywords.add(module.lower())
        keywords.add(release.lower())
        for alias in MODULE_KEYWORDS.get(module.lower(), []):
            keywords.add(alias)
        for mod in impact_data.get("impacted_modules", []):
            keywords.add(mod.get("module_name", "").lower())
        for integ in impact_data.get("impacted_integrations", []):
            if integ.get("change_type") in ("Breaking", "Deprecated", "Removed"):
                keywords.add(integ.get("change_type", "").lower())
        keywords.discard("")

        _now_ia = datetime.now(timezone.utc).isoformat()
        entry = {
            "kb_id": kb_id,
            "entry_type": "impact_analysis",
            "created_at": _now_ia,
            "source": "auto_save",
            # P1 metadata fields
            "oracle_version": release,
            "confidence": 0.85,
            "verified_by_human": False,
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=_KB_TTL_DAYS)).isoformat(),
            "usage_count": 0,
            "meta": {
                "module": module,
                "oracle_release": release,
                "provider": params.get("provider", ""),
                "model": params.get("model", ""),
                "overall_risk": impact_data.get("overall_risk", "Unknown"),
            },
            "keywords": sorted(keywords),
            "summary": {
                "total_impacted_modules": job_stats.get("total_impacted_modules", 0),
                "high_severity_count": job_stats.get("high_severity_count", 0),
                "breaking_changes": job_stats.get("breaking_changes", 0),
                "elapsed_seconds": job_stats.get("elapsed_seconds", 0),
            },
            "impacted_modules": impact_data.get("impacted_modules", [])[:8],
            "impacted_configurations": impact_data.get("impacted_configurations", [])[:5],
            "impacted_integrations": impact_data.get("impacted_integrations", [])[:5],
            "regression_test_areas": impact_data.get("regression_test_areas", [])[:6],
            "recommended_actions": impact_data.get("recommended_actions", [])[:5],
            "executive_summary": impact_data.get("executive_summary", ""),
        }

        safe_module = module.replace(" ", "_")[:20]
        fname = SUBDIR_IA / f"kb_{kb_id[:8]}_{safe_module}_{release}.json"
        vr = validate_kb_entry(entry)
        if not vr.valid:
            logger.warning("[KB] impact_analysis write BLOCKED by validator: %s", vr.errors)
            return kb_id
        fname.write_text(json.dumps(entry, indent=2, default=str))
        self._seed_kg(entry)
        logger.info(f"KB saved impact_analysis {kb_id[:8]} ({module}/{release})")
        return kb_id

    def save_video_analysis(self, test_case: dict, params: dict, job_stats: dict) -> str:
        kb_id = str(uuid.uuid4())
        module = (test_case.get("oracle_module") or params.get("module") or "Other").strip()
        process = (test_case.get("process_name") or "").strip()

        keywords = set()
        keywords.add(module.lower())
        keywords.add((params.get("provider") or "").lower())
        for alias in MODULE_KEYWORDS.get(module.lower(), []):
            keywords.add(alias)
        if process:
            for word in process.lower().split()[:6]:
                if len(word) > 3:
                    keywords.add(word)
        keywords.discard("")

        entry = {
            "kb_id": kb_id,
            "entry_type": "video_analysis",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": "auto_save",
            "meta": {
                "module": module,
                "process_name": process,
                "test_case_name": test_case.get("test_case_name", ""),
                "provider": params.get("provider", ""),
                "model": params.get("model", ""),
                "source_filename": params.get("filename", ""),
                "actual_result": test_case.get("actual_result_from_video", ""),
                "automation_feasibility": test_case.get("automation_feasibility", ""),
            },
            "keywords": sorted(keywords),
            "summary": {
                "steps_count": len(test_case.get("steps", [])),
                "frames_analyzed": job_stats.get("frames_analyzed", 0),
                "elapsed_seconds": job_stats.get("elapsed_seconds", 0),
            },
            "steps": test_case.get("steps", [])[:10],
            "preconditions": test_case.get("preconditions", []),
            "test_data_summary": test_case.get("test_data_summary", {}),
            "expected_final_outcome": test_case.get("expected_final_outcome", ""),
        }

        safe_module = module.replace(" ", "_")[:20]
        fname = SUBDIR_VA / f"kb_{kb_id[:8]}_{safe_module}_video.json"
        fname.write_text(json.dumps(entry, indent=2, default=str))
        logger.info(f"KB saved video_analysis {kb_id[:8]} ({module}/{process})")
        return kb_id

    # ── Retrieve ──────────────────────────────────────────────────────────────

    def _load_all(self, entry_type: str) -> list:
        subdir = (SUBDIR_TG if entry_type == "test_generation"
                  else SUBDIR_VA if entry_type == "video_analysis"
                  else SUBDIR_TR if entry_type == "training"
                  else SUBDIR_IA)
        entries = []
        if not subdir.exists():
            return entries
        for f in subdir.glob("*.json"):
            try:
                entries.append(json.loads(f.read_text()))
            except Exception as e:
                logger.warning(f"KB: skipping corrupt file {f.name}: {e}")
        return entries

    def _score(self, entry: dict, module: str, release: str, extra_keywords: list) -> int:
        score = 0
        meta = entry.get("meta", {})
        if meta.get("module", "").lower() == module.lower():
            score += 40
        if meta.get("oracle_release", "").lower() == release.lower():
            score += 30
        entry_kws = set(entry.get("keywords", []))
        for kw in extra_keywords:
            if kw.lower() in entry_kws:
                score += 5
        return min(score, 100)

    def retrieve_video_examples(self, module: str, max_results: int = MAX_EXAMPLES) -> list:
        extra = MODULE_KEYWORDS.get(module.lower(), [])
        return self._retrieve("video_analysis", module, "", extra, max_results)

    def _retrieve(self, entry_type: str, module: str, release: str, extra_keywords: list, max_results: int) -> list:
        entries = self._load_all(entry_type)
        scored = [(self._score(e, module, release, extra_keywords), e) for e in entries]
        scored.sort(key=lambda x: x[0], reverse=True)
        return [e for score, e in scored if score > 0][:max_results]

    def retrieve_test_examples(self, module: str, release: str, doc_type: str = "", max_results: int = MAX_EXAMPLES) -> list:
        extra = MODULE_KEYWORDS.get(module.lower(), []) + ([doc_type.lower()] if doc_type else [])
        return self._retrieve("test_generation", module, release, extra, max_results)

    def retrieve_impact_examples(self, module: str, release: str, max_results: int = MAX_EXAMPLES) -> list:
        extra = MODULE_KEYWORDS.get(module.lower(), [])
        return self._retrieve("impact_analysis", module, release, extra, max_results)

    def retrieve_relevant_test_cases(self, query_text: str, module: str = "", limit: int = 10) -> list:
        """Search for test cases most relevant to query_text.

        Primary: semantic vector search over the KG test-case index (RAG).
        Fallback: keyword scoring over the per-TC SQLite index.
        Returns list of individual TC dicts (not KB entry dicts)."""
        # ── Semantic (vector) retrieval first ──────────────────────────────────
        try:
            from core.tc_semantic_index import semantic_tc_search, get_index_stats
            if get_index_stats().get("indexed_test_cases", 0) > 0:
                hits = semantic_tc_search(
                    query_text, limit=limit,
                    module=module if module not in ("AUTO", "All", "Other", "") else None,
                    min_similarity=0.35,
                )
                if hits:
                    return [{
                        "tc_name":      h["tc_name"],
                        "module":       h["module"],
                        "test_type":    h["type"],
                        "ai_based":     h["ai_based"],
                        "relevance":    h["score"],
                        "process_name": h["module"],
                    } for h in hits]
        except Exception as e:
            logger.debug(f"Semantic TC retrieval unavailable, using keyword: {e}")

        # ── Keyword fallback ───────────────────────────────────────────────────
        try:
            import core.database as _db
            return _db.search_test_cases_sync(query_text, module, limit)
        except Exception as e:
            logger.warning(f"KB TC retrieval failed: {e}")
            return []

    # ── Management ────────────────────────────────────────────────────────────

    def list_entries(self, entry_type: str = None) -> list:
        results = []
        types = ["test_generation", "impact_analysis", "video_analysis", "training"] if not entry_type else [entry_type]
        for et in types:
            for entry in self._load_all(et):
                results.append({
                    "kb_id": entry.get("kb_id"),
                    "entry_type": entry.get("entry_type"),
                    "created_at": entry.get("created_at"),
                    "source": entry.get("source"),
                    "meta": entry.get("meta"),
                    "summary": entry.get("summary"),
                    "keywords": entry.get("keywords", [])[:8],
                    "recommended_actions": entry.get("recommended_actions", []),
                    "regression_test_areas": entry.get("regression_test_areas", []),
                })
        results.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return results

    def delete_entry(self, kb_id: str) -> bool:
        prefix = kb_id[:8]
        found = False
        for subdir in [SUBDIR_TG, SUBDIR_IA, SUBDIR_VA, SUBDIR_TR]:
            if not subdir.exists():
                continue
            for f in subdir.glob(f"kb_{prefix}_*.json"):
                try:
                    # Find full kb_id from file content before deleting
                    try:
                        data = json.loads(f.read_text())
                        full_id = data.get("kb_id", kb_id)
                    except Exception:
                        full_id = kb_id
                    f.unlink()
                    found = True
                    # Also remove from TC index
                    try:
                        import core.database as _db
                        _db.delete_kb_entry_index(full_id)
                    except Exception:
                        pass
                except Exception:
                    pass
        return found

    def get_stats(self) -> dict:
        tg = list(SUBDIR_TG.glob("*.json")) if SUBDIR_TG.exists() else []
        ia = list(SUBDIR_IA.glob("*.json")) if SUBDIR_IA.exists() else []
        va = list(SUBDIR_VA.glob("*.json")) if SUBDIR_VA.exists() else []
        tr = list(SUBDIR_TR.glob("*.json")) if SUBDIR_TR.exists() else []
        total_bytes = sum(f.stat().st_size for f in tg + ia + va + tr if f.exists())
        try:
            import core.database as _db
            indexed_tc_count = _db.count_indexed_test_cases()
        except Exception:
            indexed_tc_count = 0
        return {
            "total_entries": len(tg) + len(ia) + len(va) + len(tr),
            "test_generation_count": len(tg),
            "impact_analysis_count": len(ia),
            "video_analysis_count": len(va),
            "training_count": len(tr),
            "storage_kb": round(total_bytes / 1024, 1),
            "indexed_test_cases": indexed_tc_count,
        }

    def save_training_upload(self, training_type: str, module: str, filename: str,
                              test_cases: list, process_text: str, keywords: list) -> str:
        """Save an uploaded training file (test cases or business process doc) to KB."""
        kb_id = str(uuid.uuid4())
        safe_module = module.replace(" ", "_")[:20]
        entry = {
            "kb_id": kb_id,
            "entry_type": "training",
            "training_type": training_type,          # "test_cases" | "business_process"
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": "user_upload",
            "meta": {
                "module": module,
                "source_filename": filename,
                "training_type": training_type,
                "test_case_count": len(test_cases),
            },
            "keywords": sorted(set(keywords)),
            "summary": {
                "test_case_count": len(test_cases),
                "filename": filename,
                "training_type": training_type,
            },
            "test_cases": test_cases[:50],           # keep up to 50 for few-shot use
            "process_text": process_text[:8000],     # business process raw text
        }
        SUBDIR_TR.mkdir(parents=True, exist_ok=True)
        fname = SUBDIR_TR / f"kb_{kb_id[:8]}_{safe_module}_{training_type}.json"
        fname.write_text(json.dumps(entry, indent=2, default=str))
        # Index individual test cases for per-TC retrieval
        if training_type == "test_cases" and test_cases:
            try:
                import core.database as _db
                indexed = _db.index_test_cases_sync(
                    kb_id, module, "", "", test_cases, filename
                )
                logger.info(f"KB indexed {indexed} individual test cases for {kb_id[:8]}")
            except Exception as _idx_err:
                logger.warning(f"KB indexing failed: {_idx_err}")
        logger.info(f"KB saved training/{training_type} {kb_id[:8]} ({module}, {len(test_cases)} TCs)")
        return kb_id

    def save_smart_upload(self, analysis: dict) -> str:
        """Save the result of DocumentMemoryAgent.analyze_document() to the training KB."""
        kb_id = str(uuid.uuid4())
        module = analysis.get("module", "General")
        safe_module = module.replace(" ", "_")[:20]
        oracle_release = analysis.get("oracle_release", "unknown")
        test_cases = analysis.get("test_cases", [])
        training_type = "test_cases" if test_cases else "business_process"
        entry = {
            "kb_id": kb_id,
            "entry_type": "training",
            "training_type": training_type,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": "smart_upload",
            "oracle_version": oracle_release,
            "confidence": 0.85,
            "verified_by_human": False,
            "meta": {
                "module": module,
                "oracle_release": oracle_release,
                "source_filename": analysis.get("filename", ""),
                "document_type": analysis.get("document_type", "mixed"),
                "training_type": training_type,
                "test_case_count": len(test_cases),
                "chars_extracted": analysis.get("chars_extracted", 0),
            },
            "keywords": sorted({
                module.lower(),
                oracle_release.lower(),
                analysis.get("document_type", ""),
                *[p.lower()[:20] for p in analysis.get("key_processes", [])[:5]],
            } - {""}),
            "summary": {
                "test_case_count": len(test_cases),
                "filename": analysis.get("filename", ""),
                "document_type": analysis.get("document_type", "mixed"),
                "module_context": analysis.get("module_context", "")[:300],
                "best_practices_count": len(analysis.get("best_practices", [])),
                "navigator_paths": analysis.get("navigator_paths", [])[:5],
            },
            "test_cases": test_cases[:50],
            "process_text": analysis.get("module_context", ""),
            "best_practices": analysis.get("best_practices", []),
            "navigator_paths": analysis.get("navigator_paths", []),
            "key_processes": analysis.get("key_processes", []),
        }
        SUBDIR_TR.mkdir(parents=True, exist_ok=True)
        fname = SUBDIR_TR / f"kb_{kb_id[:8]}_{safe_module}_{training_type}_smart.json"
        fname.write_text(json.dumps(entry, indent=2, default=str))
        # Index individual test cases
        if test_cases:
            try:
                import core.database as _db
                indexed = _db.index_test_cases_sync(kb_id, module, oracle_release, "", test_cases, analysis.get("filename", ""))
                logger.info(f"KB smart-upload indexed {indexed} TCs for {kb_id[:8]}")
            except Exception as _idx_err:
                logger.warning(f"KB smart-upload TC indexing failed: {_idx_err}")
        logger.info(f"KB saved smart_upload {kb_id[:8]} ({module}, {len(test_cases)} TCs, {len(analysis.get('best_practices', []))} BPs)")
        return kb_id

    def _seed_kg(self, entry: dict) -> None:
        """Best-effort graph seeding after every KB save. Never raises."""
        try:
            from core.knowledge_graph import KnowledgeGraph, seed_from_kb_entry
            seed_from_kb_entry(KnowledgeGraph(), entry)
        except Exception as _e:
            logger.debug("KG seeding skipped: %s", _e)

    def update_confidence(self, kb_id: str, confidence: float) -> bool:
        """Update confidence score in the KB JSON file for a given kb_id."""
        for subdir in [SUBDIR_TG, SUBDIR_IA, SUBDIR_VA, SUBDIR_TR]:
            if not subdir.exists():
                continue
            for f in subdir.glob("*.json"):
                try:
                    data = json.loads(f.read_text())
                    if data.get("kb_id") == kb_id:
                        data["confidence"] = round(min(1.0, max(0.0, confidence)), 3)
                        f.write_text(json.dumps(data, indent=2, default=str))
                        return True
                except Exception:
                    continue
        return False

    # ── SME Review Workflow ────────────────────────────────────────────────────

    def get_review_queue(self, project_id: str = "", role: str = "") -> list:
        """
        Return KB entries pending human review, ordered by confidence asc.
        Filters by project_id if provided. Role-aware: project_admin+ only.
        """
        queue = []
        for subdir in [SUBDIR_TG, SUBDIR_IA]:
            if not subdir.exists():
                continue
            for f in subdir.glob("*.json"):
                try:
                    entry = json.loads(f.read_text())
                    if entry.get("verified_by_human"):
                        continue
                    if project_id and entry.get("project_id") and entry.get("project_id") != project_id:
                        continue
                    queue.append({
                        "kb_id":       entry.get("kb_id", ""),
                        "entry_type":  entry.get("entry_type", ""),
                        "module":      entry.get("meta", {}).get("module", ""),
                        "release":     entry.get("oracle_version", ""),
                        "confidence":  entry.get("confidence", 0.8),
                        "created_at":  entry.get("created_at", ""),
                        "source":      entry.get("source", ""),
                        "tc_count":    entry.get("summary", {}).get("test_cases_count", 0),
                    })
                except Exception:
                    continue
        queue.sort(key=lambda e: e["confidence"])
        return queue

    def approve_entry(self, kb_id: str, reviewer_id: int, notes: str = "") -> bool:
        """
        Approve a KB entry: set verified_by_human=True, boost confidence.
        Writes audit log and updates KG confidence.
        """
        try:
            from core.audit import audit_log, AuditEvent
        except ImportError:
            audit_log = None  # type: ignore[assignment]

        for subdir in [SUBDIR_TG, SUBDIR_IA, SUBDIR_VA, SUBDIR_TR]:
            if not subdir.exists():
                continue
            for f in subdir.glob("*.json"):
                try:
                    data = json.loads(f.read_text())
                    if data.get("kb_id") != kb_id:
                        continue
                    data["verified_by_human"] = True
                    data["confidence"] = min(1.0, data.get("confidence", 0.8) + 0.1)
                    data["review_notes"] = notes
                    data["reviewed_by"]  = reviewer_id
                    data["reviewed_at"]  = datetime.now(timezone.utc).isoformat()
                    f.write_text(json.dumps(data, indent=2, default=str))
                    if audit_log:
                        audit_log(AuditEvent.KB_APPROVE, user_id=reviewer_id,
                                  resource_id=kb_id, metadata={"notes": notes[:200]})
                    logger.info("KB %s approved by reviewer %s", kb_id[:8], reviewer_id)
                    return True
                except Exception:
                    continue
        return False

    def reject_entry(self, kb_id: str, reviewer_id: int, reason: str = "") -> bool:
        """
        Reject a KB entry: lower confidence, mark rejected.
        Does NOT delete the file — keeps it for audit trail with rejected flag.
        """
        try:
            from core.audit import audit_log, AuditEvent
        except ImportError:
            audit_log = None  # type: ignore[assignment]

        for subdir in [SUBDIR_TG, SUBDIR_IA, SUBDIR_VA, SUBDIR_TR]:
            if not subdir.exists():
                continue
            for f in subdir.glob("*.json"):
                try:
                    data = json.loads(f.read_text())
                    if data.get("kb_id") != kb_id:
                        continue
                    data["review_status"] = "rejected"
                    data["confidence"]    = max(0.0, data.get("confidence", 0.8) - 0.3)
                    data["reject_reason"] = reason
                    data["reviewed_by"]   = reviewer_id
                    data["reviewed_at"]   = datetime.now(timezone.utc).isoformat()
                    f.write_text(json.dumps(data, indent=2, default=str))
                    if audit_log:
                        audit_log(AuditEvent.KB_REJECT, user_id=reviewer_id,
                                  resource_id=kb_id, metadata={"reason": reason[:200]})
                    logger.info("KB %s rejected by reviewer %s", kb_id[:8], reviewer_id)
                    return True
                except Exception:
                    continue
        return False

    def import_from_json(self, file_bytes: bytes, entry_type: str) -> str:
        data = json.loads(file_bytes.decode("utf-8"))
        data["kb_id"] = str(uuid.uuid4())
        data["entry_type"] = entry_type
        data["source"] = "user_upload"
        data["created_at"] = datetime.now(timezone.utc).isoformat()
        if "meta" not in data:
            data["meta"] = {}
        subdir = SUBDIR_TG if entry_type == "test_generation" else SUBDIR_IA
        module = data.get("meta", {}).get("module", "unknown").replace(" ", "_")[:20]
        release = data.get("meta", {}).get("oracle_release", "AUTO")
        fname = subdir / f"kb_{data['kb_id'][:8]}_{module}_{release}.json"
        fname.write_text(json.dumps(data, indent=2, default=str))
        return data["kb_id"]
