"""
Knowledge Base — file-based few-shot learning store.
Auto-saves completed jobs and injects relevant examples into AI prompts.
Storage: knowledge_base/{test_generation,impact_analysis}/*.json
"""
import copy
import glob
import json
import logging
import re
import threading
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional

from core.kb_index import CACHE as _DIR_CACHE, atomic_write_json, safe_fs_token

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
SUBDIR_RQ = KB_DIR / "review_queue"      # pending SME approval — not yet live in KB
MAX_EXAMPLES = 3

# Serialises this process's read-modify-write updates of an entry file
# (usage_count bumps, confidence, approve/reject). Two generation jobs that
# reuse the same KB entry at once used to read the same usage_count and both
# write N+1 — losing an increment (the counter feeds the reuse-trust gate).
# Cross-PROCESS writers (the agent CLI) are not covered; the write itself is
# atomic (core.kb_index.atomic_write_json), so the worst case there is one
# lost increment, never a torn file.
_ENTRY_WRITE_LOCK = threading.RLock()


def resolve_test_steps_file(module_name: str, steps_dir: Path):
    """Find the pre-seeded knowledge_base/test_steps/{module}.json file for a
    module name that came from free-text AI extraction, not a fixed dropdown.

    The old call sites did an exact filename match only (module.replace(" ",
    "_") + ".json"). The AI's extracted module string rarely matches the
    canonical taxonomy name character-for-character ("Inventory" vs
    "Inventory Management" vs "SCM - Inventory Management"), so a real,
    fully-populated 100+ case library sits on disk and is silently skipped
    every time the wording is even slightly off. This does exact match first,
    then case-insensitive, then falls back to token-overlap against every
    file actually present so a close variant still resolves.
    """
    if not module_name or module_name in ("AUTO", "Oracle Fusion", ""):
        return None
    if not steps_dir.exists():
        return None

    safe = module_name.replace("/", "-").replace(" ", "_")
    exact = steps_dir / f"{safe}.json"
    if exact.exists():
        return exact

    safe_lower = safe.lower()
    candidates = list(steps_dir.glob("*.json"))
    for f in candidates:
        if f.stem.lower() == safe_lower:
            return f

    module_tokens = {w for w in re.findall(r"[a-z0-9]+", module_name.lower()) if len(w) > 2}
    if not module_tokens:
        return None
    best, best_score = None, 0.0
    for f in candidates:
        file_tokens = {w for w in re.findall(r"[a-z0-9]+", f.stem.lower()) if len(w) > 2}
        if not file_tokens:
            continue
        overlap = len(module_tokens & file_tokens) / max(1, min(len(module_tokens), len(file_tokens)))
        if overlap > best_score:
            best_score, best = overlap, f
    return best if best_score >= 0.6 else None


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



def _upload_scope(project_id, scope_level: str) -> tuple:
    """(project_id, scope_level, knowledge_tier, provenance_status) for a
    training upload (SEC-082). "global" drops any project id (an explicit
    platform-wide entry — the HTTP route allows it for privileged users only).
    A project entry with a project_id is resolved. A project entry WITHOUT one
    used to be saved as "resolved" yet readable by no tenant; it is now stored
    quarantined (held for review, like a JSON import) — the HTTP routes reject
    that case with 422, this only covers internal callers such as the CLI
    agent's ingest tool (agent/tools.py)."""
    if scope_level == "global":
        return None, "global", "shared", "resolved"
    pid = str(project_id).strip() if project_id not in (None, "") else ""
    if not pid:
        return None, "project", "private", "quarantined"
    return pid, "project", "private", "resolved"

class KnowledgeBase:

    def ensure_dirs(self):
        SUBDIR_TG.mkdir(parents=True, exist_ok=True)
        SUBDIR_IA.mkdir(parents=True, exist_ok=True)
        SUBDIR_TR.mkdir(parents=True, exist_ok=True)
        SUBDIR_VA.mkdir(parents=True, exist_ok=True)
        SUBDIR_RQ.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _compute_confidence(test_data: dict) -> float:
        """Real per-job confidence instead of a static placeholder — every
        test_generation KB entry previously hardcoded confidence=0.8
        regardless of actual output quality. Reuses the same heuristic
        validation/validator.py already computes for the AI-validation gate
        (avg steps/case, test_type completeness, coverage_report presence),
        so this number now actually varies with generation quality instead
        of always reading 80%."""
        try:
            from validation.validator import _score_test_output
            return _score_test_output(test_data)
        except Exception:
            return 0.8

    # ── Save ──────────────────────────────────────────────────────────────────

    def _build_tg_entry(self, requirements: dict, test_data: dict, params: dict,
                         job_stats: dict, tc_cap: int = 10, auto_verified: bool = False,
                         project_id: Optional[str] = None) -> dict:
        """Build a test_generation KB entry dict (shared by direct save and review queue).

        G1-1 Step 1: project_id is stamped at creation when the caller has it
        (see core/knowledge_base.py's callers in app.py/test_generator.py).
        scope_level/knowledge_tier/provenance_status default to the smallest
        safe values for a brand-new entry — "resolved" provenance because
        this entry's origin is known right now, not because project_id is
        necessarily non-null (see _entry_in_scope: a resolved entry with no
        project_id simply never matches a scoped caller, fail-closed rather
        than fail-open)."""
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
        self._tag_feature_ids(all_tcs, module)
        self._tag_taxonomy_l3(all_tcs)

        _now_iso = datetime.now(timezone.utc).isoformat()
        _expires = (datetime.now(timezone.utc) + timedelta(days=_KB_TTL_DAYS)).isoformat()
        entry = {
            "kb_id": kb_id,
            "entry_type": "test_generation",
            "created_at": _now_iso,
            "source": "auto_save",
            # G1-1 Step 1 tenant-scope fields — see module docstring additions
            # in find_match_for_requirement / _entry_in_scope / _row_in_scope.
            "project_id": project_id,
            "scope_level": "project",
            "knowledge_tier": "private",
            "provenance_status": "resolved",
            # P1 metadata fields
            "oracle_version": release,
            "confidence": self._compute_confidence(test_data),
            "verified_by_human": auto_verified,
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
                # Implementation-Aware Test Case Generation, Phase 2 — lets the
                # match engine check implementation-context compatibility
                # before reusing a case from this entry verbatim.
                "business_context_type": requirements.get("business_context_type", ""),
                "business_context_values": requirements.get("business_context_values", []) or [],
            },
            "keywords": sorted(keywords),
            "summary": {
                "scenarios_count": len(test_data.get("test_scenarios", [])),
                "test_cases_count": len(all_tcs),
                "requirements_count": len(requirements.get("functional_requirements", [])),
                "elapsed_seconds": job_stats.get("elapsed_seconds", 0),
                "positive_count":  job_stats.get("positive_count",  sum(1 for tc in all_tcs if tc.get("test_type") == "Positive")),
                "negative_count":  job_stats.get("negative_count",  sum(1 for tc in all_tcs if tc.get("test_type") == "Validation")),
                "boundary_count":  job_stats.get("boundary_count",  sum(1 for tc in all_tcs if tc.get("test_type") == "Boundary")),
                "security_count":  job_stats.get("security_count",  sum(1 for tc in all_tcs if tc.get("test_type") == "Security")),
            },
            "requirements": {
                "process_name": requirements.get("process_name", ""),
                "module": module,
                "business_processes": requirements.get("business_processes", [])[:5],
                "functional_requirements": requirements.get("functional_requirements", [])[:10],
            },
            "test_cases": all_tcs[:tc_cap] if tc_cap else all_tcs,
        }
        return entry

    @staticmethod
    def _entry_filename(prefix: str, kb_id: str, module: str, release: str) -> str:
        """kb_<id8>_<module>_<release>.json with module/release made file-name
        safe. Both come from LLM extraction; a '/' in either (e.g. "Cash
        Management/Treasury") used to make the write fail with ENOENT and lose
        the entry. Lookups go by the <id8> prefix, so names stay interchangeable."""
        return f"{prefix}_{kb_id[:8]}_{safe_fs_token(module, 20, 'Other')}_{safe_fs_token(release, 20, 'AUTO')}.json"

    def _tag_feature_ids(self, test_cases: list, module: str) -> None:
        """Best-effort tag each tc with existing taxonomy feature_ids (in place)
        so release impact analysis can later find it by exact feature match.
        Never creates new taxonomy entries here — only release ingestion does
        that; test cases just match against what's already known."""
        try:
            from core.oracle_intelligence.feature_taxonomy import FeatureTaxonomy
            taxonomy = FeatureTaxonomy()
        except Exception:
            return
        for tc in test_cases:
            if tc.get("feature_tags"):
                continue
            probe_text = " ".join(filter(None, [
                tc.get("tc_name", ""), tc.get("l2_process", ""), tc.get("process_name", ""),
            ]))
            fid = taxonomy.match(module, probe_text)
            tc["feature_tags"] = [fid] if fid else []

    def _tag_taxonomy_l3(self, test_cases: list) -> None:
        """Best-effort tag each tc with the L3 process(es) it covers (in place),
        via core.knowledge_service.resolve_taxonomy_l3(). This is a distinct
        taxonomy from feature_tags above — feature_tags identify Oracle
        release *features* (data/feature_taxonomy.json, module::feature_slug),
        this identifies *business-process leaves* (data/oracle_taxonomy.json,
        pillar > L1 > L2 > L3), which is what core/taxonomy_coverage.py needs
        to compute "does every L3 process have a test case" coverage."""
        try:
            from core.knowledge_service import resolve_taxonomy_l3
        except Exception:
            return
        for tc in test_cases:
            if tc.get("taxonomy_l3"):
                continue
            probe_text = " ".join(filter(None, [
                tc.get("tc_name", ""), tc.get("l2_process", ""), tc.get("process_name", ""),
            ]))
            try:
                hits = resolve_taxonomy_l3(probe_text, limit=2)
            except Exception:
                hits = []
            tc["taxonomy_l3"] = [f"{h['pillar']} > {h['l1']} > {h['l2']} > {h['l3']}" for h in hits]

    def _activate_tg_entry(self, entry: dict, actor=None) -> str:
        """Make a test_generation entry live: write to KB dir, seed KG, embed.
        Called on direct save and on SME approval of a queued entry.
        `actor` (reviewer id, when known) is only used for the eligibility
        sync's audit trail — return type/value are unchanged (kb_id str) to
        preserve save_test_generation()'s existing contract; the eligibility
        sync result is stashed on self._last_sync_result for callers (namely
        approve_entry) that need to know whether it succeeded."""
        kb_id   = entry["kb_id"]
        module  = entry.get("meta", {}).get("module", "Other")
        release = entry.get("meta", {}).get("oracle_release", "AUTO")
        all_tcs = entry.get("test_cases", [])

        fname = SUBDIR_TG / self._entry_filename("kb", kb_id, module, release)
        vr = validate_kb_entry(entry)
        if not vr.valid:
            logger.warning("[KB] test_generation write BLOCKED by validator: %s", vr.errors)
            return kb_id  # return id but skip file write
        SUBDIR_TG.mkdir(parents=True, exist_ok=True)
        atomic_write_json(fname, entry)
        _DIR_CACHE.invalidate(fname)
        self._seed_kg(entry)
        # Incrementally embed new TCs so the match engine sees them immediately.
        # Skip KB_REUSED cases — they are already in the semantic index.
        try:
            from core.tc_semantic_index import upsert_tc_embeddings
            fresh = [tc for tc in all_tcs if tc.get("source") != "KB_REUSED"]
            upsert_tc_embeddings(fresh, module, release, kb_entry_id=kb_id,
                                 project_id=entry.get("project_id") or "")
        except Exception as _emb_err:
            logger.debug(f"KB incremental embedding skipped: {_emb_err}")
        # Full-detail index for match-engine reuse
        try:
            import core.database as _db
            _db.index_test_cases_sync(
                kb_id, module, release,
                entry.get("meta", {}).get("process_name", ""),
                all_tcs, entry.get("meta", {}).get("source_filename", ""),
                project_id=entry.get("project_id"),
                scope_level=entry.get("scope_level", "project"),
                provenance_status=entry.get("provenance_status", "resolved"),
            )
        except Exception as _idx_err:
            logger.debug(f"KB TC indexing skipped: {_idx_err}")
        # Wave 3 Packet 1A (ADR-076): synchronize eligibility for the row(s)
        # just indexed. Single hook point covers both save_test_generation
        # (direct save) and approve_entry's queued-entry promotion — rows
        # start at the schema default PENDING_REVIEW and this call
        # immediately classifies them per the KB JSON state just written.
        self._last_sync_result = None
        try:
            from core.kb_eligibility import sync_eligibility_for_kb_entry
            self._last_sync_result = sync_eligibility_for_kb_entry(
                kb_id, actor=(actor if actor is not None else "system"), source="kb_review_sync"
            )
        except Exception as _sync_err:
            logger.debug(f"KB eligibility sync skipped: {_sync_err}")
        logger.info(f"KB saved test_generation {kb_id[:8]} ({module}/{release})")
        return kb_id

    def save_test_generation(self, requirements: dict, test_data: dict, params: dict, job_stats: dict,
                              auto_verified: bool = False, project_id: Optional[str] = None) -> str:
        """Direct save — bypasses SME review. Used for trusted sources
        (verified imports, manual seeds). Generation jobs should use
        queue_for_review() instead.

        auto_verified=True marks the entry verified_by_human immediately, so
        it counts toward core/taxonomy_coverage.py's coverage stats right
        away — only for explicit, human-requested bulk batches (e.g. a
        taxonomy gap-closing run the user asked to skip review for), never
        as a silent default."""
        entry = self._build_tg_entry(requirements, test_data, params, job_stats,
                                      auto_verified=auto_verified, project_id=project_id)
        return self._activate_tg_entry(entry)

    def dedup_test_cases(self, test_cases: list, module: str,
                         caller_project_id: Optional[str] = None) -> tuple:
        """Split TCs into (unique, duplicates) by semantic similarity against the
        existing KB. A case matching an existing one at >= REUSE_THRESHOLD is a
        duplicate and should not re-enter the knowledge base — UNLESS
        (Implementation-Aware Test Case Generation, Phase 4) they carry
        different `business_context_value` or `execution_system`: two cases
        can read as nearly-identical text ("Process receipt confirmation")
        while validating genuinely different behavior (a 3PL-controlled org
        vs. a directly-executed one) — merging those would silently drop
        real coverage, exactly the kind of context-blind merge this whole
        effort exists to stop.

        Tenant scope (review fix): the similarity search used to be
        UNSCOPED, so a case was dropped from tenant A's review queue as a
        "duplicate" of tenant B's near-identical case — A lost coverage it
        never had, and B's test-case name leaked into A's `_duplicate_of`.
        Duplicates are now judged only against the caller's own project. A
        caller with NO project (the library-seeding scripts) compares against
        unattributed, library-level vectors only — the same dedup they always
        wanted — and never against any tenant's."""
        unique, duplicates = [], []
        scope_arg = str(caller_project_id) if caller_project_id not in (None, "") else ""
        for tc in test_cases:
            tc_name = tc.get("tc_name", "")
            if not tc_name or tc.get("source") == "KB_REUSED":
                duplicates.append(tc)
                continue
            try:
                from core.tc_semantic_index import semantic_tc_search
                hits = semantic_tc_search(tc_name, limit=1, module=module or None,
                                           min_similarity=self.REUSE_THRESHOLD,
                                           caller_project_id=scope_arg)
                if hits:
                    if self._differs_by_context(tc, hits[0], module, caller_project_id):
                        unique.append(tc)
                        continue
                    tc["_duplicate_of"] = hits[0]["tc_name"]
                    duplicates.append(tc)
                    continue
            except Exception:
                pass
            unique.append(tc)
        return unique, duplicates

    def _differs_by_context(self, tc: dict, hit: dict, module: str,
                            caller_project_id: Optional[str] = None) -> bool:
        """True if `tc` and its semantic-search match `hit` disagree on either
        business_context_value or execution_system — meaning despite similar
        wording, they don't validate the same thing and should NOT be deduped
        away. Both checks only fire when `tc` actually carries a value to
        compare (nothing to distinguish on otherwise — preserves prior
        dedup behavior for cases with no context/execution-system tagging)."""
        tc_context = str(tc.get("business_context_value", "") or "").strip().lower()
        tc_exec_system = str(tc.get("execution_system", "") or "").strip().lower()
        if not tc_context and not tc_exec_system:
            return False
        try:
            from core.kb_scoped_queries import get_full_tc_by_name, STRICT
            full = get_full_tc_by_name(hit["tc_name"], hit.get("module", module),
                                       project_id=caller_project_id, mode=STRICT)
        except Exception:
            return False
        if not full:
            return False

        if tc_context:
            try:
                hit_contexts = {v.lower() for v in (json.loads(full.get("business_context_values") or "[]") or []) if v}
            except (TypeError, ValueError):
                hit_contexts = set()
            if hit_contexts and tc_context not in hit_contexts:
                return True

        if tc_exec_system:
            hit_exec_system = str(full.get("execution_system", "") or "").strip().lower()
            if hit_exec_system and tc_exec_system != hit_exec_system:
                return True

        return False

    def queue_for_review(self, requirements: dict, test_data: dict, params: dict,
                          job_stats: dict, project_id: Optional[str] = None) -> dict:
        """
        Queue generated test cases for SME approval instead of writing them
        straight into the live KB. Dedup runs first: cases that already exist
        in the KB (semantic similarity >= REUSE_THRESHOLD) are dropped.

        Returns {"kb_id": str, "queued": int, "duplicates_skipped": int}.
        kb_id is "" when nothing new was worth queueing.
        """
        self.ensure_dirs()
        all_tcs = test_data.get("test_cases", [])
        module = (requirements.get("module") or params.get("module") or "Other").strip()

        unique, duplicates = self.dedup_test_cases(list(all_tcs), module, caller_project_id=project_id)
        if not unique:
            logger.info("[KB] Review queue: all %d cases were duplicates/reused — nothing queued",
                        len(all_tcs))
            return {"kb_id": "", "queued": 0, "duplicates_skipped": len(duplicates)}

        queued_data = {**test_data, "test_cases": unique}
        entry = self._build_tg_entry(requirements, queued_data, params, job_stats, tc_cap=0,
                                      project_id=project_id)
        entry["source"] = "pending_review"
        entry["review_status"] = "pending"
        entry["duplicates_skipped"] = len(duplicates)

        release = entry.get("meta", {}).get("oracle_release", "AUTO")
        fname = SUBDIR_RQ / self._entry_filename("rq", entry["kb_id"], module, release)
        atomic_write_json(fname, entry)
        _DIR_CACHE.invalidate(fname)
        logger.info("[KB] Review queue: %d cases queued for SME approval (%d duplicates skipped) — %s",
                    len(unique), len(duplicates), entry["kb_id"][:8])
        return {"kb_id": entry["kb_id"], "queued": len(unique),
                "duplicates_skipped": len(duplicates)}

    def save_impact_analysis(self, impact_data: dict, params: dict, job_stats: dict,
                              project_id: Optional[str] = None) -> str:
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
            # G1-1 Step 1 tenant-scope fields
            "project_id": project_id,
            "scope_level": "project",
            "knowledge_tier": "private",
            "provenance_status": "resolved",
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

        fname = SUBDIR_IA / self._entry_filename("kb", kb_id, module, release)
        vr = validate_kb_entry(entry)
        if not vr.valid:
            logger.warning("[KB] impact_analysis write BLOCKED by validator: %s", vr.errors)
            return kb_id
        SUBDIR_IA.mkdir(parents=True, exist_ok=True)
        atomic_write_json(fname, entry)
        _DIR_CACHE.invalidate(fname)
        self._seed_kg(entry)
        logger.info(f"KB saved impact_analysis {kb_id[:8]} ({module}/{release})")
        return kb_id

    def save_video_analysis(self, test_case: dict, params: dict, job_stats: dict,
                             project_id: Optional[str] = None) -> str:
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
            # G1-1 Step 1 tenant-scope fields
            "project_id": project_id,
            "scope_level": "project",
            "knowledge_tier": "private",
            "provenance_status": "resolved",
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

        fname = SUBDIR_VA / f"kb_{kb_id[:8]}_{safe_fs_token(module, 20, 'Other')}_video.json"
        SUBDIR_VA.mkdir(parents=True, exist_ok=True)
        atomic_write_json(fname, entry)
        _DIR_CACHE.invalidate(fname)
        logger.info(f"KB saved video_analysis {kb_id[:8]} ({module}/{process})")
        return kb_id

    # ── Retrieve ──────────────────────────────────────────────────────────────

    def _subdir_for(self, entry_type: str) -> Path:
        return (SUBDIR_TG if entry_type == "test_generation"
                else SUBDIR_VA if entry_type == "video_analysis"
                else SUBDIR_TR if entry_type == "training"
                else SUBDIR_IA)

    def _load_all(self, entry_type: str) -> list:
        """Every parsed entry of one type. Served from core.kb_index.CACHE
        (revalidated per file by mtime/size on each call), so the returned
        dicts are SHARED — treat them as read-only; callers that hand an entry
        onward must copy it (see _retrieve)."""
        return [data for _path, data in _DIR_CACHE.entries(self._subdir_for(entry_type))]

    # ── G1-1 Step 1: tenant-scope gate ──────────────────────────────────────
    # Two parallel helpers because few-shot content comes from two different
    # stores: JSON KB entry files (_entry_in_scope) and the kb_tc_index SQL
    # table (_row_in_scope, columns kb_project_id/kb_scope_level/
    # kb_provenance_status — see core/database.py::index_test_cases_sync).
    # Both apply the same rule, approved in G1-1_architecture_decision_v3.md
    # §2/§3: quarantine always wins; global/infobeans is always visible;
    # project/customer scope requires an EXACT project_id match, and a
    # caller with no project context at all sees neither (fail-closed, not
    # fail-open) — this is deliberately narrower than the full retrieval
    # matrix (no customer_sharing_enabled yet; that's a later step).

    @staticmethod
    def _same_project(owner, caller) -> bool:
        """Project ids reach this layer as str (stored in the entry/row) AND as
        int (a request/job param). A bare == made int 685 != "685", so a
        caller holding the right project silently saw nothing (fail-closed,
        but wrong). Compare their string forms; blank on either side never
        matches."""
        if owner in (None, "") or caller in (None, ""):
            return False
        return str(owner).strip() == str(caller).strip()

    @staticmethod
    def _entry_expired(entry: dict) -> bool:
        """The P1 KB schema writes expires_at (created_at + _KB_TTL_DAYS) on every
        new entry, but nothing checked it on read — an expired entry stayed in
        every retrieval/prompt indefinitely. Fails open (not expired) on a missing
        or unparseable value, since older entries predate this field and a parse
        error here must never remove a KB entry that was actually meant to stay."""
        raw = entry.get("expires_at")
        if not raw:
            return False
        try:
            expires = datetime.fromisoformat(raw)
        except (TypeError, ValueError):
            return False
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return expires <= datetime.now(timezone.utc)

    def _entry_in_scope(self, entry: dict, caller_project_id: Optional[str]) -> bool:
        if entry.get("provenance_status", "quarantined") == "quarantined":
            return False
        if self._entry_expired(entry):
            return False
        level = entry.get("scope_level", "project")
        if level in ("global", "infobeans"):
            return True
        return self._same_project(entry.get("project_id"), caller_project_id)

    def _row_in_scope(self, row: dict, caller_project_id: Optional[str]) -> bool:
        if row.get("kb_provenance_status", "quarantined") == "quarantined":
            return False
        level = row.get("kb_scope_level", "project")
        if level in ("global", "infobeans"):
            return True
        return self._same_project(row.get("kb_project_id"), caller_project_id)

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

    def retrieve_video_examples(self, module: str, max_results: int = MAX_EXAMPLES,
                                 caller_project_id: Optional[str] = None) -> list:
        extra = MODULE_KEYWORDS.get(module.lower(), [])
        return self._retrieve("video_analysis", module, "", extra, max_results, caller_project_id)

    def _retrieve(self, entry_type: str, module: str, release: str, extra_keywords: list, max_results: int,
                   caller_project_id: Optional[str] = None) -> list:
        entries = self._load_all(entry_type)
        entries = [e for e in entries if self._entry_in_scope(e, caller_project_id)]
        scored = [(self._score(e, module, release, extra_keywords), e) for e in entries]
        scored.sort(key=lambda x: x[0], reverse=True)
        # Copy only the few survivors: _load_all() returns cache-shared dicts, and
        # callers (prompt builders) are free to mutate what they receive.
        return [copy.deepcopy(e) for e in [e for score, e in scored if score > 0][:max_results]]

    def retrieve_test_examples(self, module: str, release: str, doc_type: str = "", max_results: int = MAX_EXAMPLES,
                                caller_project_id: Optional[str] = None) -> list:
        extra = MODULE_KEYWORDS.get(module.lower(), []) + ([doc_type.lower()] if doc_type else [])
        return self._retrieve("test_generation", module, release, extra, max_results, caller_project_id)

    def retrieve_impact_examples(self, module: str, release: str, max_results: int = MAX_EXAMPLES,
                                  caller_project_id: Optional[str] = None) -> list:
        extra = MODULE_KEYWORDS.get(module.lower(), [])
        return self._retrieve("impact_analysis", module, release, extra, max_results, caller_project_id)

    def retrieve_relevant_test_cases(self, query_text: str, module: str = "", limit: int = 10,
                                      caller_project_id: Optional[str] = None) -> list:
        """Search for test cases most relevant to query_text.

        Primary: semantic vector search over the KG test-case index (RAG).
        Fallback: keyword scoring over the per-TC SQLite index.
        Returns list of individual TC dicts (not KB entry dicts).

        G1-1 Step 2: the semantic branch below is now tenant-scoped — the
        Chroma vector metadata carries project_id (core/tc_semantic_index.py),
        closing the Step 1 known gap on this path. A caller passing no
        caller_project_id still gets the prior unscoped behavior (existing
        callers not yet threaded through), but every caller in this codebase
        that reaches this method already passes caller_project_id (test_generator,
        chat_test_generator, impact_analyzer)."""
        # Review fix (tenant isolation): a caller with no project used to get
        # the UNSCOPED semantic result (every tenant's test-case names, which
        # the generation jobs then put into their prompts) while the keyword
        # branch below was already fail-closed for the same caller. Both
        # branches now follow the one G1-1 rule: no project context -> nothing
        # project-scoped is visible.
        pid = caller_project_id if caller_project_id not in (None, "") else None

        # ── Semantic (vector) retrieval first ──────────────────────────────────
        if pid is not None:
            try:
                from core.tc_semantic_index import semantic_tc_search, get_index_stats
                if get_index_stats().get("indexed_test_cases", 0) > 0:
                    hits = semantic_tc_search(
                        query_text, limit=limit,
                        module=module if module not in ("AUTO", "All", "Other", "") else None,
                        min_similarity=0.35,
                        caller_project_id=str(pid),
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
        # Scope is part of the SQL WHERE (core/kb_scoped_queries.py), so other
        # tenants' and quarantined rows never occupy the candidate window.
        try:
            from core.kb_scoped_queries import search_test_cases, STRICT
            return search_test_cases(query_text, module, limit, project_id=pid, mode=STRICT)
        except Exception as e:
            logger.warning(f"KB TC retrieval failed: {e}")
            return []

    # ── Match Engine (reuse / modify / generate decision) ───────────────────────

    REUSE_THRESHOLD = 0.80   # legacy ceiling — now used as the embedding floor
                             # for the OPTIONAL_STANDARD_FUSION split, not as
                             # the sole reuse gate (see _kb_reuse_decision).
    MODIFY_THRESHOLD = 0.40  # embedding floor: below this, no match at all.
    TRUST_USAGE_THRESHOLD = 2  # a case must be SME-approved AND already
                                # reused/adapted this many times before it's
                                # eligible for verbatim reuse — a single
                                # approval alone isn't proof it generalizes.

    def _taxonomy_l3_leaves(self, text: str) -> set:
        """Resolve free text to its L3 taxonomy leaf name(s) via the existing
        lexical (word-overlap) resolver — paraphrase-tolerant, unlike raw
        embedding similarity, and already used to tag every saved TC
        (_tag_taxonomy_l3). No new taxonomy infra; just a second call site."""
        if not text or not text.strip():
            return set()
        try:
            from core.knowledge_service import resolve_taxonomy_l3
            hits = resolve_taxonomy_l3(text, limit=2)
            return {h["l3"].lower() for h in hits if h.get("l3")}
        except Exception:
            return set()

    def _entry_trust(self, kb_entry_id: str) -> tuple:
        """Return (verified_by_human, usage_count) for a KB entry, read
        directly from its own file (filename-prefixed glob — O(1), not a
        full-KB scan) rather than a new DB column, since this data already
        lives on the entry JSON (see approve_entry/increment_usage_count)."""
        if not kb_entry_id:
            return False, 0
        prefix = glob.escape(kb_entry_id[:8])
        try:
            for f in SUBDIR_TG.glob(f"kb_{prefix}_*.json"):
                try:
                    data = json.loads(f.read_text())
                    if data.get("kb_id") == kb_entry_id:
                        return bool(data.get("verified_by_human")), int(data.get("usage_count", 0) or 0)
                except Exception:
                    continue
        except Exception:
            pass
        return False, 0

    def _kb_reuse_decision(self, score: float, full: dict, current_context: list,
                            taxonomy_match: bool = False, trusted: bool = False) -> tuple:
        """
        Implementation-Aware Test Case Generation, Phase 2 — decide the
        `kb_reuse_mode` for a semantic hit, not just its raw similarity score.
        A high topic-similarity score alone doesn't mean the matched case is
        safe to reuse verbatim: it may have been written for a DIFFERENT
        implementation context (e.g. a different Inventory Organization type)
        and carry that context's fabricated/placeholder test data. Returns
        (match_type, kb_reuse_mode).

        2026-07-29 revision — a single flat embedding threshold turned out to
        almost never fire even when re-processing the IDENTICAL source
        document, because requirement extraction re-paraphrases wording every
        run and paraphrase drift alone costs enough cosine similarity to miss
        a 0.80 cutoff (measured: 0.73 on a literal re-run). Reuse now requires
        a composite of signals that are individually paraphrase-tolerant
        (taxonomy_match) or already-vetted (trusted), rather than embedding
        score alone:
          - taxonomy_match: FR and candidate TC resolve to the same L3
            business-process leaf (lexical word-overlap, not embedding —
            robust to reword/paraphrase).
          - context_match: existing business_context_values overlap check.
          - trusted: SME-approved AND usage_count >= TRUST_USAGE_THRESHOLD —
            proven across more than one real run, not just approved once.
        A high embedding score with NO taxonomy match no longer reuses
        verbatim (new guard against generic lexical-similarity false
        positives) — it still falls through to an adaptation pass.
        """
        if score < self.MODIFY_THRESHOLD or not full:
            return "generate", "NO_KB_MATCH"

        try:
            kb_context = json.loads(full.get("business_context_values") or "[]")
        except (TypeError, ValueError):
            kb_context = []
        kb_context = [v for v in kb_context if v]

        if not current_context:
            # Nothing to compare against for THIS document — cannot detect a
            # mismatch, so treat context as compatible rather than blocking
            # reuse on an absence of information (preserves prior behavior).
            context_match = True
        elif not kb_context:
            # Legacy entry (predates this field) or a KB case with no recorded
            # context — never blindly reused; force an adaptation pass so any
            # placeholder data gets replaced with this document's real context.
            context_match = False
        else:
            current_lower = {v.lower() for v in current_context}
            kb_lower = {v.lower() for v in kb_context}
            context_match = bool(current_lower & kb_lower)

        if taxonomy_match and context_match and trusted:
            return "reuse", "REUSE_AS_IS"

        if taxonomy_match and score >= self.REUSE_THRESHOLD and current_context and kb_context and not context_match:
            # Both sides have real context, and they don't overlap — this case
            # demonstrably belongs to a different implementation context. It's
            # valid, generated Oracle Fusion functionality, just not
            # necessarily this customer's configuration — surface it
            # separately rather than merging it into the core suite as if it
            # were the same context.
            return "modify", "OPTIONAL_STANDARD_FUSION"

        return "modify", "ADAPT_TO_IMPLEMENTATION"

    def find_match_for_requirement(self, fr_description: str, module: str = "",
                                    process_name: str = "",
                                    current_business_context_values: list = None,
                                    caller_project_id: Optional[str] = None) -> dict:
        """
        Decide whether an existing test case can cover a requirement before
        calling AI at all.

        G1-1 Step 1: caller_project_id gates both the semantic-search result
        and the keyword fallback against the candidate's own kb_tc_index
        scope columns (_row_in_scope) — an out-of-scope candidate is treated
        exactly like "nothing indexed" (falls through to the next tier, and
        ultimately to "generate"), never returned as a reuse/modify match.

        Returns {"match_type": "reuse"|"modify"|"generate", "tc": dict|None,
                  "score": float, "kb_reuse_mode": str}
          - "reuse" (kb_reuse_mode=REUSE_AS_IS): embedding score clears the
            MODIFY_THRESHOLD floor AND the candidate resolves to the same L3
            taxonomy leaf as this requirement (paraphrase-tolerant structural
            check) AND business context is compatible (or unknown on both
            sides) AND the candidate is SME-approved with usage_count >=
            TRUST_USAGE_THRESHOLD — the case can be used as-is.
          - "modify" (kb_reuse_mode=ADAPT_TO_IMPLEMENTATION or
            OPTIONAL_STANDARD_FUSION): score >= MODIFY_THRESHOLD but one of
            the reuse conditions above isn't met (no taxonomy match, context
            mismatch, or not yet trust-tier) — hand to AI as an adaptation
            base rather than reusing verbatim.
          - "generate" (kb_reuse_mode=NO_KB_MATCH): nothing close enough was
            found — AI generates fresh, and the result is auto-saved back into
            the KB/KG afterward.
        """
        query = f"{process_name} {fr_description}".strip()
        if not query:
            return {"match_type": "generate", "tc": None, "score": 0.0, "kb_reuse_mode": "NO_KB_MATCH"}

        mod_filter = module if module not in ("AUTO", "All", "Other", "") else None
        current_context = [v for v in (current_business_context_values or []) if v]

        try:
            from core.tc_semantic_index import semantic_tc_search, get_index_stats
            from core.kb_scoped_queries import get_full_tc_by_name, STRICT
            if get_index_stats().get("indexed_test_cases", 0) > 0:
                hits = semantic_tc_search(query, limit=3, module=mod_filter,
                                           min_similarity=self.MODIFY_THRESHOLD,
                                           caller_project_id=caller_project_id)
                if hits:
                    # Resolve each hit to ITS OWN tenant-visible row (scope in the
                    # SQL), best first. Resolving by bare name returned the newest
                    # same-named row of ANY tenant, which the old post-filter then
                    # discarded — silently disabling reuse for the right caller.
                    top, full = None, None
                    for cand in hits:
                        row = get_full_tc_by_name(cand["tc_name"], cand.get("module", module),
                                                   project_id=caller_project_id, mode=STRICT)
                        if row and self._row_in_scope(row, caller_project_id):
                            top, full = cand, row
                            break
                    score = top["score"] if top else 0.0
                    if full:
                        fr_leaves = self._taxonomy_l3_leaves(query)
                        tc_probe = f"{full.get('tc_name', '')} {full.get('process_name', '')}"
                        tc_leaves = self._taxonomy_l3_leaves(tc_probe)
                        taxonomy_match = bool(fr_leaves and tc_leaves and (fr_leaves & tc_leaves))
                        verified, usage = self._entry_trust(full.get("kb_entry_id", ""))
                        trusted = verified and usage >= self.TRUST_USAGE_THRESHOLD
                        match_type, reuse_mode = self._kb_reuse_decision(
                            score, full, current_context, taxonomy_match, trusted)
                        if match_type != "generate":
                            return {"match_type": match_type, "tc": full, "score": score,
                                    "kb_reuse_mode": reuse_mode}
        except Exception as e:
            logger.debug(f"find_match_for_requirement semantic search failed: {e}")

        # Keyword fallback — full detail is already in the row. Never scores
        # high enough to be REUSE_THRESHOLD-eligible, so it's always an
        # adaptation base, same as before this change.
        # search_test_cases_sync widens to all modules when a module has <5 indexed
        # TCs; for a match *decision* (not general retrieval) that's too loose —
        # only accept a fallback hit if its module actually matches.
        try:
            from core.kb_scoped_queries import search_test_cases, STRICT
            rows = search_test_cases(query, module, limit=3, project_id=caller_project_id, mode=STRICT)
            for row in rows:
                if not self._row_in_scope(row, caller_project_id):
                    continue
                if not mod_filter or row.get("module", "") == mod_filter:
                    return {"match_type": "modify", "tc": row, "score": 0.5,
                            "kb_reuse_mode": "ADAPT_TO_IMPLEMENTATION"}
        except Exception as e:
            logger.debug(f"find_match_for_requirement keyword fallback failed: {e}")

        return {"match_type": "generate", "tc": None, "score": 0.0, "kb_reuse_mode": "NO_KB_MATCH"}

    def find_matches_for_requirements(self, requirements: list, module: str = "",
                                       process_name: str = "",
                                       current_business_context_values: list = None,
                                       caller_project_id: Optional[str] = None) -> dict:
        """Batch version of find_match_for_requirement, keyed by FR id."""
        matches = {}
        for fr in requirements:
            fr_id = fr.get("id", "")
            if not fr_id:
                continue
            matches[fr_id] = self.find_match_for_requirement(
                fr.get("description", ""), module, process_name,
                current_business_context_values=current_business_context_values,
                caller_project_id=caller_project_id,
            )
        return matches

    # ── Management ────────────────────────────────────────────────────────────

    def _entry_visible_to(self, entry: dict, project_ids: set) -> bool:
        """Listing-time twin of _entry_in_scope for a caller who may see SEVERAL
        projects (project_ids: set of str). Same rule: quarantine wins, global/
        infobeans is visible, otherwise the entry's project must be one of them."""
        if entry.get("provenance_status", "quarantined") == "quarantined":
            return False
        if self._entry_expired(entry):
            return False
        if entry.get("scope_level", "project") in ("global", "infobeans"):
            return True
        pid = entry.get("project_id")
        return pid not in (None, "") and str(pid).strip() in project_ids

    def iter_entries(self, entry_type: str, scope_project_ids=None):
        """Yield the live entries of one type that the caller may read, in full
        (not summarised). `scope_project_ids` as in list_entries: None =
        unscoped. The dicts are shared with the file cache — read-only."""
        visible = None if scope_project_ids is None else {str(p).strip() for p in scope_project_ids if str(p).strip()}
        for entry in self._load_all(entry_type):
            if visible is None or self._entry_visible_to(entry, visible):
                yield entry

    def list_entries(self, entry_type: str = None, scope_project_ids=None) -> list:
        """Summaries of live entries, newest first.

        `scope_project_ids` (review fix, tenant isolation): None = unscoped,
        exactly the old behaviour (platform admins; internal callers). A list =
        the caller's visible project ids; only entries that caller may read are
        returned. GET /kb/entries used to return EVERY tenant's entries
        (module, source filename, process name, recommended actions...) to any
        signed-in user, bypassing the G1-1 read gate."""
        results = []
        visible = None if scope_project_ids is None else {str(p).strip() for p in scope_project_ids if str(p).strip()}
        types = ["test_generation", "impact_analysis", "video_analysis", "training"] if not entry_type else [entry_type]
        for et in types:
            for entry in self._load_all(et):
                if visible is not None and not self._entry_visible_to(entry, visible):
                    continue
                results.append({
                    "kb_id": entry.get("kb_id"),
                    "entry_type": entry.get("entry_type"),
                    "created_at": entry.get("created_at"),
                    "source": entry.get("source"),
                    # shallow copies: the entry dicts are shared with the file cache
                    "meta": dict(entry["meta"]) if isinstance(entry.get("meta"), dict) else entry.get("meta"),
                    "summary": dict(entry["summary"]) if isinstance(entry.get("summary"), dict) else entry.get("summary"),
                    "keywords": list(entry.get("keywords", []))[:8],
                    "recommended_actions": list(entry.get("recommended_actions", [])),
                    "regression_test_areas": list(entry.get("regression_test_areas", [])),
                })
        results.sort(key=lambda x: x.get("created_at") or "", reverse=True)
        return results

    _KB_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")

    def delete_entry(self, kb_id: str) -> bool:
        """Delete one live entry: its JSON file, its SQL index rows and its
        semantic-index vectors.

        Review fixes: (1) `kb_id` came straight from the URL path and was used
        in a glob, so `DELETE /kb/entries/*` expanded to `kb_*_*.json` and
        deleted EVERY entry in all four directories — it is now validated as an
        id and glob-escaped, and a file is only removed when its own `kb_id`
        matches; (2) the entry's vectors in the semantic index were left
        behind, so a deleted entry's test-case names kept being served as
        reference examples."""
        if not isinstance(kb_id, str) or not self._KB_ID_RE.match(kb_id):
            return False
        prefix = glob.escape(kb_id[:8])
        found = False
        with _ENTRY_WRITE_LOCK:
            for subdir in [SUBDIR_TG, SUBDIR_IA, SUBDIR_VA, SUBDIR_TR]:
                if not subdir.exists():
                    continue
                for f in subdir.glob(f"kb_{prefix}_*.json"):
                    try:
                        try:
                            data = json.loads(f.read_text())
                        except Exception:
                            data = None       # unreadable file: the name prefix is all we have
                        if data is not None and data.get("kb_id") != kb_id:
                            continue
                        full_id = (data or {}).get("kb_id", kb_id)
                        f.unlink()
                        _DIR_CACHE.invalidate(f)
                        found = True
                        try:
                            import core.database as _db
                            _db.delete_kb_entry_index(full_id)
                        except Exception:
                            pass
                        try:
                            from core.tc_semantic_index import delete_tc_embeddings
                            delete_tc_embeddings(full_id)
                        except Exception:
                            pass
                        try:
                            from core.knowledge_graph.graph import KnowledgeGraph
                            KnowledgeGraph().remove_kb_entry(full_id)
                        except Exception:
                            pass
                    except Exception:
                        pass
        return found

    def purge_expired(self, grace_days: float = 0.0, *, dry_run: bool = True) -> dict:
        """PRIV-009: delete entries whose ``expires_at`` is in the past (plus an
        optional grace period), using ``delete_entry`` so the KG cascade and the
        SQL/semantic index cleanup run too — mirrors the pattern already used by
        ``core/data_retention.py``'s policies: dry-run by default, nothing is
        deleted unless the caller explicitly asks (and the periodic cleanup task
        only calls this at all when ``KB_PURGE_EXPIRED_AFTER_DAYS`` is set).

        Returns ``{"dry_run", "grace_days", "matched": [...], "deleted": n}`` —
        ``matched`` lists ``kb_id``/``entry_type``/``expires_at`` for every
        candidate, whether or not this call actually deletes them."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=max(0.0, grace_days))
        matched = []
        for entry_type in ("test_generation", "impact_analysis", "video_analysis", "training"):
            for entry in self._load_all(entry_type):
                raw = entry.get("expires_at")
                if not raw:
                    continue
                try:
                    expires = datetime.fromisoformat(raw)
                except (TypeError, ValueError):
                    continue
                if expires.tzinfo is None:
                    expires = expires.replace(tzinfo=timezone.utc)
                if expires <= cutoff:
                    matched.append({"kb_id": entry.get("kb_id"), "entry_type": entry_type, "expires_at": raw})
        deleted = 0
        if not dry_run:
            for m in matched:
                if m.get("kb_id") and self.delete_entry(m["kb_id"]):
                    deleted += 1
        return {"dry_run": dry_run, "grace_days": grace_days, "matched": matched, "deleted": deleted}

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
                              test_cases: list, process_text: str, keywords: list,
                              project_id: Optional[str] = None, scope_level: str = "project") -> str:
        """Save an uploaded training file (test cases or business process doc) to KB.

        SEC-082: `project_id` scopes the entry to one project (the route verifies
        membership first). `scope_level="global"` is the explicit, privileged-only
        platform-wide upload; it carries no project_id."""
        project_id, scope_level, tier, provenance = _upload_scope(project_id, scope_level)
        kb_id = str(uuid.uuid4())
        safe_module = module.replace(" ", "_")[:20]
        self._tag_feature_ids(test_cases, module)
        entry = {
            "kb_id": kb_id,
            "entry_type": "training",
            "training_type": training_type,          # "test_cases" | "business_process"
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": "user_upload",
            # G1-1 Step 1 tenant-scope fields
            "project_id": project_id,
            "scope_level": scope_level,
            "knowledge_tier": tier,
            "provenance_status": provenance,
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
        fname = SUBDIR_TR / f"kb_{kb_id[:8]}_{safe_fs_token(module, 20, 'Other')}_{training_type}.json"
        atomic_write_json(fname, entry)
        _DIR_CACHE.invalidate(fname)
        # Index individual test cases for per-TC retrieval
        if training_type == "test_cases" and test_cases:
            try:
                import core.database as _db
                indexed = _db.index_test_cases_sync(
                    kb_id, module, "", "", test_cases, filename,
                    project_id=project_id, scope_level=scope_level, provenance_status=provenance,
                )
                logger.info(f"KB indexed {indexed} individual test cases for {kb_id[:8]}")
            except Exception as _idx_err:
                logger.warning(f"KB indexing failed: {_idx_err}")
        logger.info(f"KB saved training/{training_type} {kb_id[:8]} ({module}, {len(test_cases)} TCs)")
        return kb_id

    def save_smart_upload(self, analysis: dict, project_id: Optional[str] = None,
                          scope_level: str = "project") -> str:
        """Save the result of DocumentMemoryAgent.analyze_document() to the training KB.
        Scope arguments as in save_training_upload (SEC-082)."""
        project_id, scope_level, tier, provenance = _upload_scope(project_id, scope_level)
        kb_id = str(uuid.uuid4())
        module = analysis.get("module", "General")
        safe_module = module.replace(" ", "_")[:20]
        oracle_release = analysis.get("oracle_release", "unknown")
        test_cases = analysis.get("test_cases", [])
        training_type = "test_cases" if test_cases else "business_process"
        self._tag_feature_ids(test_cases, module)
        entry = {
            "kb_id": kb_id,
            "entry_type": "training",
            "training_type": training_type,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": "smart_upload",
            "oracle_version": oracle_release,
            "confidence": 0.85,
            "verified_by_human": False,
            # G1-1 Step 1 tenant-scope fields
            "project_id": project_id,
            "scope_level": scope_level,
            "knowledge_tier": tier,
            "provenance_status": provenance,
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
        fname = SUBDIR_TR / f"kb_{kb_id[:8]}_{safe_fs_token(module, 20, 'Other')}_{training_type}_smart.json"
        atomic_write_json(fname, entry)
        _DIR_CACHE.invalidate(fname)
        # Index individual test cases
        if test_cases:
            try:
                import core.database as _db
                indexed = _db.index_test_cases_sync(
                    kb_id, module, oracle_release, "", test_cases, analysis.get("filename", ""),
                    project_id=project_id, scope_level=scope_level, provenance_status=provenance,
                )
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

    def _find_entry(self, kb_id: str, subdirs) -> Optional[Path]:
        """Path of the entry file holding `kb_id`, or None. Uses the per-file
        cache, so locating an entry costs a stat per file rather than a JSON
        parse per file (update_confidence / increment_usage_count / approve /
        reject each used to parse every file in up to four directories until
        they hit the right one — and increment_usage_count runs once per reused
        test case in a generation job)."""
        if not kb_id:
            return None
        for subdir in subdirs:
            for path, data in _DIR_CACHE.entries(subdir):
                if data.get("kb_id") == kb_id:
                    return path
        return None

    def _mutate_live_entry(self, kb_id: str, mutate, subdirs=None) -> bool:
        """Read-modify-write one live entry file under a lock, from a FRESH read
        of the file (never the cache's shared dict), written atomically.
        `mutate(data)` edits in place and may return False to abort without
        writing. Returns True when the entry was found and written."""
        subdirs = subdirs or [SUBDIR_TG, SUBDIR_IA, SUBDIR_VA, SUBDIR_TR]
        with _ENTRY_WRITE_LOCK:
            path = self._find_entry(kb_id, subdirs)
            if path is None:
                return False
            try:
                data = json.loads(path.read_text())
            except Exception:
                return False
            if mutate(data) is False:
                return False
            atomic_write_json(path, data)
            _DIR_CACHE.invalidate(path)
            return True

    def update_confidence(self, kb_id: str, confidence: float) -> bool:
        """Update confidence score in the KB JSON file for a given kb_id."""
        def _set(data):
            data["confidence"] = round(min(1.0, max(0.0, confidence)), 3)
        return self._mutate_live_entry(kb_id, _set)

    # ── SME Review Workflow ────────────────────────────────────────────────────

    def get_review_queue(self, project_id: str = "", role: str = "",
                          include_cases: bool = False, scope_project_ids=None) -> list:
        """
        Return pending entries awaiting SME approval, newest first.
        Pending entries live in knowledge_base/review_queue/ and are NOT part
        of the live KB (not seeded to KG, not indexed, not matchable) until
        approved. include_cases=True embeds the full test case list for review UI.

        `scope_project_ids` (review fix, tenant isolation): None = unscoped
        (platform admins). A list = the projects the caller may see; only
        queue entries owned by one of them are returned, and an entry with NO
        project (library seeds, pre-G1-1 entries) is shown to platform admins
        only. The route used to pass nothing, so any project_admin received
        every tenant's pending entries — full test cases included when
        include_cases=true — just by omitting `project_id`.
        """
        queue = []
        if not SUBDIR_RQ.exists():
            return queue
        visible = None if scope_project_ids is None else {str(p).strip() for p in scope_project_ids if str(p).strip()}
        if visible is not None and project_id and str(project_id).strip() not in visible:
            return queue
        for f, entry in _DIR_CACHE.entries(SUBDIR_RQ):
            try:
                if entry.get("review_status") != "pending":
                    continue
                owner = entry.get("project_id")
                if visible is not None and (owner in (None, "") or str(owner).strip() not in visible):
                    continue
                if project_id and owner and str(owner) != str(project_id):
                    continue
                item = {
                    "kb_id":       entry.get("kb_id", ""),
                    "entry_type":  entry.get("entry_type", ""),
                    "module":      entry.get("meta", {}).get("module", ""),
                    "release":     entry.get("oracle_version", ""),
                    "confidence":  entry.get("confidence", 0.8),
                    "created_at":  entry.get("created_at", ""),
                    "source":      entry.get("source", ""),
                    "source_filename": entry.get("meta", {}).get("source_filename", ""),
                    "tc_count":    len(entry.get("test_cases", [])),
                    "duplicates_skipped": entry.get("duplicates_skipped", 0),
                    # G1-1 Step 1 — surfaced for SME visibility; promotion of
                    # scope_level beyond "project" has no write path yet.
                    "project_id":        entry.get("project_id"),
                    "scope_level":       entry.get("scope_level", "project"),
                    "knowledge_tier":    entry.get("knowledge_tier", "private"),
                    "provenance_status": entry.get("provenance_status", "resolved"),
                }
                if include_cases:
                    item["test_cases"] = list(entry.get("test_cases", []))
                queue.append(item)
            except Exception:
                continue
        queue.sort(key=lambda e: e.get("created_at") or "", reverse=True)
        return queue

    _VALID_KNOWLEDGE_TIERS = ("private", "candidate", "approved")

    def approve_entry(self, kb_id: str, reviewer_id: int, notes: str = "",
                       approved_tc_names: list = None,
                       knowledge_tier: Optional[str] = None) -> bool:
        """
        Approve an entry. For queued (pending) entries: promote into the live KB —
        write to test_generation/, seed the KG, index full detail, embed for
        matching. approved_tc_names lets the SME approve a subset of cases.
        For already-live legacy entries: mark verified in place.

        G1-1 Step 1: knowledge_tier, when passed, lets the SME promote
        private -> candidate -> approved on this (and only this) approval
        call — a separate decision from verified_by_human/confidence. This
        does NOT touch scope_level: promoting beyond "project" scope has no
        write path in Step 1 (that's the two-step customer/global promotion
        workflow from a later step, kept deliberately separate per the
        user's safeguard that permission approval and content approval must
        never be conflated).
        """
        if knowledge_tier is not None and knowledge_tier not in self._VALID_KNOWLEDGE_TIERS:
            logger.warning("KB %s approve: invalid knowledge_tier %r ignored", kb_id[:8], knowledge_tier)
            knowledge_tier = None
        try:
            from core.audit import audit_log, AuditEvent
        except ImportError:
            audit_log = None  # type: ignore[assignment]

        # Wave 3 Packet 1A (ADR-076): durable review-sync operations. An
        # unresolved (PENDING/FAILED) REJECT on this kb_entry_id refuses
        # approval outright — approval must never bypass an unresolved
        # rejection in one call; it can only be resolved or explicitly
        # cancelled through a separate, dedicated, audited operation.
        try:
            from core.kb_eligibility import (
                get_unresolved_operation, create_operation,
                mark_operation_completed, mark_operation_failed,
            )
        except ImportError:
            get_unresolved_operation = create_operation = None
            mark_operation_completed = mark_operation_failed = None

        if get_unresolved_operation:
            _unresolved = get_unresolved_operation(kb_id, "REJECT")
            if _unresolved:
                logger.warning(
                    "KB %s approval refused: unresolved REJECT operation %s (state=%s) — "
                    "resolve or cancel it first, approval cannot bypass an unresolved rejection.",
                    kb_id[:8], _unresolved["operation_id"], _unresolved["state"]
                )
                return False

        op_id = create_operation(kb_id, "APPROVE", reviewer_id) if create_operation else None

        # ── Queued entry → promote to live KB ────────────────────────────────
        _rq_path = self._find_entry(kb_id, [SUBDIR_RQ])
        if _rq_path is not None:
            for f in [_rq_path]:
                try:
                    data = json.loads(f.read_text())
                except Exception:
                    continue
                if data.get("review_status") == "rejected":
                    # A rejected queue file is kept for audit; a late/duplicate
                    # approve call must not resurrect it into the live KB.
                    logger.warning("KB %s approval refused: entry was already rejected", kb_id[:8])
                    if mark_operation_failed and op_id:
                        mark_operation_failed(op_id, "entry was already rejected")
                    return False
                if approved_tc_names:
                    keep = set(approved_tc_names)
                    data["test_cases"] = [tc for tc in data.get("test_cases", [])
                                           if tc.get("tc_name") in keep]
                if not data.get("test_cases"):
                    logger.warning("KB approve %s: no test cases selected", kb_id[:8])
                    if mark_operation_failed and op_id:
                        mark_operation_failed(op_id, "no test cases selected")
                    return False
                data["verified_by_human"] = True
                data["review_status"] = "approved"
                data["source"] = "sme_approved"
                data["confidence"] = min(1.0, data.get("confidence", 0.8) + 0.1)
                data["review_notes"] = notes
                data["reviewed_by"]  = reviewer_id
                data["reviewed_at"]  = datetime.now(timezone.utc).isoformat()
                if knowledge_tier is not None:
                    data["knowledge_tier"] = knowledge_tier
                data["summary"]["test_cases_count"] = len(data["test_cases"])
                try:
                    self._activate_tg_entry(data, actor=reviewer_id)
                except Exception as _act_err:
                    logger.error("KB %s approval failed during activation: %s", kb_id[:8], _act_err)
                    if mark_operation_failed and op_id:
                        mark_operation_failed(op_id, str(_act_err))
                    return False
                f.unlink()  # remove from queue — now live in test_generation/
                _sync_result = getattr(self, "_last_sync_result", None)
                if op_id:
                    if _sync_result and _sync_result.get("ok"):
                        mark_operation_completed(op_id)
                    elif _sync_result:
                        mark_operation_failed(op_id, _sync_result.get("error") or "eligibility sync failed")
                    else:
                        mark_operation_completed(op_id)
                if audit_log:
                    audit_log(AuditEvent.KB_APPROVE, user_id=reviewer_id,
                              resource_id=kb_id,
                              metadata={"notes": notes[:200],
                                        "cases": len(data["test_cases"])})
                logger.info("KB %s approved by reviewer %s — %d cases now live",
                            kb_id[:8], reviewer_id, len(data["test_cases"]))
                return True

        # ── Legacy: already-live entry → mark verified in place ─────────────
        _live_path = self._find_entry(kb_id, [SUBDIR_TG, SUBDIR_IA, SUBDIR_VA, SUBDIR_TR])
        for subdir in ([_live_path.parent] if _live_path else []):
            for f in [_live_path]:
                try:
                    data = json.loads(f.read_text())
                    if data.get("kb_id") != kb_id:
                        continue
                    # Idempotent: approving an already-approved entry (a double
                    # click, a second reviewer) must not keep inflating its
                    # confidence by +0.1 per call until it saturates at 1.0.
                    if not data.get("verified_by_human"):
                        data["confidence"] = min(1.0, data.get("confidence", 0.8) + 0.1)
                    data["verified_by_human"] = True
                    data["review_notes"] = notes
                    data["reviewed_by"]  = reviewer_id
                    data["reviewed_at"]  = datetime.now(timezone.utc).isoformat()
                    if knowledge_tier is not None:
                        data["knowledge_tier"] = knowledge_tier
                    try:
                        atomic_write_json(f, data)
                        _DIR_CACHE.invalidate(f)
                    except Exception as _write_err:
                        logger.error(
                            "KB %s approval JSON write failed — index left non-eligible, "
                            "operation marked FAILED for retry: %s", kb_id[:8], _write_err
                        )
                        if mark_operation_failed and op_id:
                            mark_operation_failed(op_id, str(_write_err))
                        return False
                    _sync_result = None
                    try:
                        from core.kb_eligibility import sync_eligibility_for_kb_entry
                        _sync_result = sync_eligibility_for_kb_entry(
                            kb_id, actor=reviewer_id, source="kb_review_sync"
                        )
                    except Exception as _sync_err:
                        logger.debug(f"KB eligibility sync skipped: {_sync_err}")
                    if op_id:
                        if _sync_result and _sync_result.get("ok"):
                            mark_operation_completed(op_id)
                        elif _sync_result:
                            mark_operation_failed(op_id, _sync_result.get("error") or "eligibility sync failed")
                        else:
                            mark_operation_completed(op_id)
                    if audit_log:
                        audit_log(AuditEvent.KB_APPROVE, user_id=reviewer_id,
                                  resource_id=kb_id, metadata={"notes": notes[:200]})
                    logger.info("KB %s approved by reviewer %s", kb_id[:8], reviewer_id)
                    return True
                except Exception:
                    continue
        if mark_operation_failed and op_id:
            mark_operation_failed(op_id, "kb_id not found in any KB directory")
        return False

    def increment_usage_count(self, kb_id: str) -> bool:
        """Bump usage_count on a KB entry every time the match engine actually
        picks it for reuse or adaptation (core/test_generator.py,
        core/chat_test_generator.py). This field existed since the KB schema
        was introduced but nothing ever wrote to it, so there was no visible
        signal that the reuse mechanism was doing anything — a job could
        legitimately reuse 5 cases and the KB would look untouched. Live
        entries only (SUBDIR_RQ/pending entries aren't reusable yet)."""
        if not kb_id:
            return False

        def _bump(data):
            data["usage_count"] = int(data.get("usage_count", 0) or 0) + 1
        return self._mutate_live_entry(kb_id, _bump)

    def reject_entry(self, kb_id: str, reviewer_id: int, reason: str = "") -> bool:
        """
        Reject an entry. Queued entries are marked rejected in the queue dir
        (kept for audit trail, excluded from listing, never enter the live KB).
        Legacy live entries get confidence lowered in place.
        """
        try:
            from core.audit import audit_log, AuditEvent
        except ImportError:
            audit_log = None  # type: ignore[assignment]

        # Wave 3 Packet 1A (ADR-076): durable, fail-safe rejection ordering —
        # quarantine the index FIRST (unconditionally, independent of KB
        # JSON), THEN write the rejected KB JSON. If the JSON write fails
        # below, the rows are already QUARANTINED from this call — content
        # stays hidden either way, and the operation is recorded FAILED for
        # retry/reconciliation rather than silently lost.
        try:
            from core.kb_eligibility import (
                create_operation, mark_operation_completed, mark_operation_failed,
                force_quarantine, sync_eligibility_for_kb_entry,
            )
        except ImportError:
            create_operation = mark_operation_completed = mark_operation_failed = None
            force_quarantine = sync_eligibility_for_kb_entry = None

        op_id = create_operation(kb_id, "REJECT", reviewer_id) if create_operation else None
        if force_quarantine:
            force_quarantine(kb_id, reason="kb_review_rejected_pending_json",
                              actor=reviewer_id, source="kb_review_sync")

        # ── Queued entry → mark rejected, never activates ─────────────────────
        _rq_path = self._find_entry(kb_id, [SUBDIR_RQ])
        if _rq_path is not None:
            for f in [_rq_path]:
                try:
                    data = json.loads(f.read_text())
                except Exception:
                    continue
                if data.get("kb_id") != kb_id:
                    continue
                data["review_status"] = "rejected"
                data["reject_reason"] = reason
                data["reviewed_by"]   = reviewer_id
                data["reviewed_at"]   = datetime.now(timezone.utc).isoformat()
                try:
                    atomic_write_json(f, data)
                    _DIR_CACHE.invalidate(f)
                except Exception as _write_err:
                    logger.error(
                        "KB %s reject JSON write failed — rows remain QUARANTINED, "
                        "operation marked FAILED for retry: %s", kb_id[:8], _write_err
                    )
                    if mark_operation_failed and op_id:
                        mark_operation_failed(op_id, str(_write_err))
                    return False
                if op_id and sync_eligibility_for_kb_entry:
                    _r = sync_eligibility_for_kb_entry(kb_id, actor=reviewer_id, source="kb_review_sync")
                    if _r.get("ok"):
                        mark_operation_completed(op_id)
                    else:
                        mark_operation_failed(op_id, _r.get("error") or "sync failed")
                elif op_id:
                    mark_operation_completed(op_id)
                if audit_log:
                    audit_log(AuditEvent.KB_REJECT, user_id=reviewer_id,
                              resource_id=kb_id, metadata={"reason": reason[:200]})
                logger.info("KB %s rejected by reviewer %s", kb_id[:8], reviewer_id)
                return True

        # ── Legacy: already-live entry ────────────────────────────────────────
        _live_path = self._find_entry(kb_id, [SUBDIR_TG, SUBDIR_IA, SUBDIR_VA, SUBDIR_TR])
        for subdir in ([_live_path.parent] if _live_path else []):
            for f in [_live_path]:
                try:
                    data = json.loads(f.read_text())
                    if data.get("kb_id") != kb_id:
                        continue
                    # Idempotent: a repeated reject must not keep lowering confidence by 0.3.
                    if data.get("review_status") != "rejected":
                        data["confidence"] = max(0.0, data.get("confidence", 0.8) - 0.3)
                    data["review_status"] = "rejected"
                    data["reject_reason"] = reason
                    data["reviewed_by"]   = reviewer_id
                    data["reviewed_at"]   = datetime.now(timezone.utc).isoformat()
                    try:
                        atomic_write_json(f, data)
                        _DIR_CACHE.invalidate(f)
                    except Exception as _write_err:
                        logger.error(
                            "KB %s reject JSON write failed — rows remain QUARANTINED, "
                            "operation marked FAILED for retry: %s", kb_id[:8], _write_err
                        )
                        if mark_operation_failed and op_id:
                            mark_operation_failed(op_id, str(_write_err))
                        return False
                    if op_id and sync_eligibility_for_kb_entry:
                        _r = sync_eligibility_for_kb_entry(kb_id, actor=reviewer_id, source="kb_review_sync")
                        if _r.get("ok"):
                            mark_operation_completed(op_id)
                        else:
                            mark_operation_failed(op_id, _r.get("error") or "sync failed")
                    elif op_id:
                        mark_operation_completed(op_id)
                    if audit_log:
                        audit_log(AuditEvent.KB_REJECT, user_id=reviewer_id,
                                  resource_id=kb_id, metadata={"reason": reason[:200]})
                    logger.info("KB %s rejected by reviewer %s", kb_id[:8], reviewer_id)
                    return True
                except Exception:
                    continue
        if mark_operation_failed and op_id:
            mark_operation_failed(op_id, "kb_id not found in any KB directory — JSON write never attempted")
        return False

    # Fields that decide WHO may read an entry. An uploaded file must not be
    # able to declare them: a JSON claiming scope_level "global" +
    # provenance_status "resolved" became visible to every tenant, i.e. one
    # upload could inject content into all tenants' prompts.
    _IMPORT_RESERVED = ("project_id", "scope_level", "knowledge_tier", "provenance_status",
                        "verified_by_human", "review_status", "reviewed_by", "reviewed_at")

    def import_from_json(self, file_bytes: bytes, entry_type: str) -> str:
        """Import a JSON export as a live entry.

        Review fixes: (1) the file's own tenant-scope / review fields are
        discarded and replaced with the same explicit safe defaults every other
        save path stamps — an imported entry is NOT visible to any tenant until
        it is promoted, which is the documented G1-1 posture for content of
        unknown provenance; (2) the payload must be a JSON object and the
        entry type must be one this method can store; (3) module/release are
        made file-name safe."""
        if entry_type not in ("test_generation", "impact_analysis"):
            raise ValueError(f"unsupported entry_type for JSON import: {entry_type!r}")
        data = json.loads(file_bytes.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("a Knowledge Base entry must be a JSON object")
        for field in self._IMPORT_RESERVED:
            data.pop(field, None)
        data["kb_id"] = str(uuid.uuid4())
        data["entry_type"] = entry_type
        data["source"] = "user_upload"
        data["created_at"] = datetime.now(timezone.utc).isoformat()
        data["project_id"] = None
        data["scope_level"] = "project"
        data["knowledge_tier"] = "private"
        data["provenance_status"] = "quarantined"
        if not isinstance(data.get("meta"), dict):
            data["meta"] = {}
        subdir = SUBDIR_TG if entry_type == "test_generation" else SUBDIR_IA
        module = data["meta"].get("module") or "unknown"
        release = data["meta"].get("oracle_release") or "AUTO"
        fname = subdir / self._entry_filename("kb", data["kb_id"], module, release)
        subdir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(fname, data)
        _DIR_CACHE.invalidate(fname)
        return data["kb_id"]


def find_test_case_detail(kb_entry_id: str, tc_name: str) -> Optional[dict]:
    """Resolve one Knowledge-Graph test case back to the full generated test
    case (preconditions + numbered steps) stored in its originating KB entry.

    The KG entity keeps only identity/classification props — the step detail
    lives exclusively in the KB JSON the entity was seeded from. The two are
    joined on `tc_name`, NOT on `tc_id`: seeding renumbered test cases into a
    per-project `GAP-NNN` sequence, so the KG's tc_id no longer matches the
    KB's. Matching is exact and case-insensitive on the trimmed name — a
    near-match is never accepted, because showing the wrong test case's steps
    is worse than showing none.

    Returns the KB test-case dict, or None when the entry or the named case
    can't be found (caller renders an honest "no step detail" state).
    """
    if not kb_entry_id or not tc_name:
        return None
    target = tc_name.strip().lower()
    prefix = glob.escape(kb_entry_id[:8])
    for subdir in (SUBDIR_TG, SUBDIR_TR, SUBDIR_VA):
        if not subdir.exists():
            continue
        for f in subdir.glob(f"kb_{prefix}_*.json"):
            try:
                data = json.loads(f.read_text())
            except Exception:
                continue
            for tc in (data.get("test_cases") or []):
                if str(tc.get("tc_name", "")).strip().lower() == target:
                    return tc
    return None
