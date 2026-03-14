"""
Knowledge Base — file-based few-shot learning store.
Auto-saves completed jobs and injects relevant examples into AI prompts.
Storage: knowledge_base/{test_generation,impact_analysis}/*.json
"""
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

KB_DIR = Path(__file__).parent.parent / "knowledge_base"
SUBDIR_TG = KB_DIR / "test_generation"
SUBDIR_IA = KB_DIR / "impact_analysis"
MAX_EXAMPLES = 3

MODULE_KEYWORDS = {
    "procurement": ["procurement", "purchase order", "po", "supplier", "requisition", "receiving", "buyer"],
    "finance":     ["finance", "financial", "payables", "receivables", "general ledger", "gl", "ap", "ar", "journal", "period close"],
    "hcm":         ["hcm", "human capital", "payroll", "employee", "workforce", "benefits", "talent", "recruiting", "absence"],
    "scm":         ["scm", "supply chain", "inventory", "shipping", "warehouse", "fulfillment", "order management"],
    "projects":    ["projects", "project", "billing", "costing", "time and labor", "grants"],
    "manufacturing": ["manufacturing", "work order", "bom", "production", "quality", "inspection"],
}


class KnowledgeBase:

    def ensure_dirs(self):
        SUBDIR_TG.mkdir(parents=True, exist_ok=True)
        SUBDIR_IA.mkdir(parents=True, exist_ok=True)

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

        entry = {
            "kb_id": kb_id,
            "entry_type": "test_generation",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": "auto_save",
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
        fname.write_text(json.dumps(entry, indent=2, default=str))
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

        entry = {
            "kb_id": kb_id,
            "entry_type": "impact_analysis",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": "auto_save",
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
        fname.write_text(json.dumps(entry, indent=2, default=str))
        logger.info(f"KB saved impact_analysis {kb_id[:8]} ({module}/{release})")
        return kb_id

    # ── Retrieve ──────────────────────────────────────────────────────────────

    def _load_all(self, entry_type: str) -> list:
        subdir = SUBDIR_TG if entry_type == "test_generation" else SUBDIR_IA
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

    # ── Management ────────────────────────────────────────────────────────────

    def list_entries(self, entry_type: str = None) -> list:
        results = []
        types = ["test_generation", "impact_analysis"] if not entry_type else [entry_type]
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
                })
        results.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return results

    def delete_entry(self, kb_id: str) -> bool:
        prefix = kb_id[:8]
        for subdir in [SUBDIR_TG, SUBDIR_IA]:
            if not subdir.exists():
                continue
            for f in subdir.glob(f"kb_{prefix}_*.json"):
                try:
                    f.unlink()
                    return True
                except Exception:
                    pass
        return False

    def get_stats(self) -> dict:
        tg = list(SUBDIR_TG.glob("*.json")) if SUBDIR_TG.exists() else []
        ia = list(SUBDIR_IA.glob("*.json")) if SUBDIR_IA.exists() else []
        total_bytes = sum(f.stat().st_size for f in tg + ia if f.exists())
        return {
            "total_entries": len(tg) + len(ia),
            "test_generation_count": len(tg),
            "impact_analysis_count": len(ia),
            "storage_kb": round(total_bytes / 1024, 1),
        }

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
