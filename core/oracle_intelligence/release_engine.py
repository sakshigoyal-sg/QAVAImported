"""
Oracle Release Intelligence Engine

Provides:
  - compare_releases(v1, v2): diff two Oracle release entries in the KB/KG
  - score_upgrade_complexity(from_rel, to_rel, active_modules): readiness hint
  - get_release_timeline(): ordered release history from KG

Uses:
  - KnowledgeGraph (RELEASE + CHANGE entities)
  - KB impact_analysis entries for each release
  - Shared Services: ModelRouter, PromptStore, Telemetry (no direct LLM calls)
"""
import logging
from typing import List, Optional, Dict

from core.knowledge_graph import KnowledgeGraph, EntityType, Relation
from core.oracle_intelligence.release_delta import ReleaseDelta, ModuleDelta

logger = logging.getLogger(__name__)

# Known Oracle Cloud release ordering (oldest → newest)
RELEASE_ORDER = [
    "21A", "21B", "21C", "21D",
    "22A", "22B", "22C", "22D",
    "23A", "23B", "23C", "23D",
    "24A", "24B", "24C", "24D",
    "25A", "25B", "25C", "25D",
    "26A", "26B", "26C", "26D",
]


class OracleReleaseIntelligence:
    """
    Structural release comparison from KB entries and the Knowledge Graph.
    Zero LLM calls — analysis is deterministic and instant.
    """

    def __init__(self):
        self._kg = KnowledgeGraph()

    # ── Public API ─────────────────────────────────────────────────────────────

    def compare_releases(self, from_release: str, to_release: str) -> ReleaseDelta:
        """
        Diff two Oracle releases by scanning KB impact_analysis entries.
        Returns a ReleaseDelta with per-module changes, AI agents, deprecations.
        """
        from_data = self._load_release_data(from_release)
        to_data   = self._load_release_data(to_release)

        def _mod_name(m):
            return m.get("module_name") or m.get("module") or ""

        from_modules = {_mod_name(m): m for m in from_data.get("impacted_modules", []) if _mod_name(m)}
        to_modules   = {_mod_name(m): m for m in to_data.get("impacted_modules", [])   if _mod_name(m)}

        deltas: List[ModuleDelta] = []

        # Modules that changed between releases
        all_modules = set(from_modules) | set(to_modules)
        for mod_name in sorted(all_modules):
            old = from_modules.get(mod_name, {})
            new = to_modules.get(mod_name, {})

            if not new:
                continue  # module dropped from new release — skip

            changes = []
            if old.get("severity") != new.get("severity") and old:
                changes.append(f"Severity changed: {old.get('severity', '?')} → {new.get('severity', '?')}")
            if new.get("key_changes"):
                changes.extend(new["key_changes"][:3])
            elif new.get("impact_description"):
                changes.append(new["impact_description"][:120])
            elif new.get("description"):
                changes.append(new["description"][:120])

            new_features = new.get("new_features", new.get("affected_features", []))
            deprecations = new.get("deprecations", []) + [
                f"Replaced by: {new.get('replaced_by')}"
                for _ in [1] if new.get("replaced_by")
            ]
            desc_text = new.get("impact_description", new.get("description", ""))
            ai_features = new.get("ai_features", []) or [
                feat.strip() for feat in desc_text.split(".")
                if any(kw in feat.lower() for kw in ["ai ", "agent", "machine learning", "anomaly", "predict", "automat"])
            ][:3]

            deltas.append(ModuleDelta(
                module=mod_name,
                pillar=new.get("pillar", ""),
                changes=changes,
                severity=new.get("severity", "Medium"),
                new_features=new_features,
                deprecations=deprecations,
                ai_features=ai_features,
            ))

        # New modules in to_release not in from_release
        for mod_name in set(to_modules) - set(from_modules):
            m = to_modules[mod_name]
            deltas.append(ModuleDelta(
                module=mod_name,
                pillar=m.get("pillar", ""),
                changes=["New module introduced in this release"],
                severity=m.get("severity", "Medium"),
                new_features=m.get("new_features", m.get("affected_features", [])),
            ))

        # AI agents
        from_ai = set(a.get("agent_name", a) if isinstance(a, dict) else a
                      for a in from_data.get("ai_capabilities", []))
        to_ai   = set(a.get("agent_name", a) if isinstance(a, dict) else a
                      for a in to_data.get("ai_capabilities", []))
        new_ai_agents = sorted(to_ai - from_ai)

        # Deprecated features
        deprecated = sorted(
            set(d for m in to_modules.values() for d in m.get("deprecations", []))
        )

        # Breaking changes (High severity changes)
        breaking = [
            f"{d.module}: {d.changes[0]}"
            for d in deltas if d.severity == "High" and d.changes
        ]

        complexity = self._score_complexity(deltas, breaking, new_ai_agents)

        return ReleaseDelta(
            from_release=from_release,
            to_release=to_release,
            modules=deltas,
            new_ai_agents=new_ai_agents,
            deprecated=deprecated,
            breaking_changes=breaking,
            upgrade_complexity=complexity,
            summary=self._build_summary(deltas, new_ai_agents, breaking, from_release, to_release),
        )

    def score_upgrade_complexity(
        self,
        from_release: str,
        to_release: str,
        active_modules: List[str],
    ) -> dict:
        """
        Score how complex upgrading from_release→to_release will be for a given
        set of active modules. Returns score 0–100 and per-module risk.
        """
        delta = self.compare_releases(from_release, to_release)

        active_set = {m.lower() for m in active_modules}
        module_risks = {}
        total_score = 0.0

        for md in delta.modules:
            if md.module.lower() not in active_set and active_modules:
                continue  # not active in this project
            risk = {"severity": md.severity, "changes": len(md.changes), "risk_score": 0}
            base = {"High": 30, "Medium": 15, "Low": 5}.get(md.severity, 10)
            risk["risk_score"] = min(100, base + len(md.changes) * 5 + len(md.deprecations) * 10)
            module_risks[md.module] = risk
            total_score += risk["risk_score"]

        # Normalize
        if module_risks:
            avg_risk = total_score / len(module_risks)
        else:
            avg_risk = 20.0

        complexity_label = (
            "Critical" if avg_risk >= 60 else
            "High"     if avg_risk >= 40 else
            "Medium"   if avg_risk >= 20 else
            "Low"
        )

        hops = self._release_hops(from_release, to_release)

        return {
            "from_release": from_release,
            "to_release": to_release,
            "complexity": complexity_label,
            "score": round(avg_risk, 1),
            "release_hops": hops,
            "active_modules_assessed": len(module_risks),
            "high_risk_modules": [m for m, r in module_risks.items() if r["risk_score"] >= 30],
            "module_risks": module_risks,
            "new_ai_agents": delta.new_ai_agents,
            "breaking_changes": delta.breaking_changes,
        }

    def get_release_timeline(self) -> List[dict]:
        """Return ordered list of releases found in the Knowledge Graph."""
        releases = self._kg.find_entities(EntityType.RELEASE, limit=50)
        known = {r: i for i, r in enumerate(RELEASE_ORDER)}
        releases.sort(key=lambda r: known.get(r["name"], 999))
        return [{"release": r["name"], "entity_id": r["id"], "props": r.get("props", {})}
                for r in releases]

    # ── Internal helpers ───────────────────────────────────────────────────────

    def _load_release_data(self, release: str) -> dict:
        """
        Load impact_analysis KB entry for a given release.
        Merges data from multiple KB entries if multiple exist for that release.
        """
        import json
        from pathlib import Path

        kb_dir = Path(__file__).parent.parent.parent / "knowledge_base" / "impact_analysis"
        if not kb_dir.exists():
            return {}

        def _mod_key(m: dict) -> str:
            return (m.get("module_name") or m.get("module") or "").strip()

        merged: dict = {"impacted_modules": [], "ai_capabilities": []}
        seen_modules: set = set()
        found = 0
        for fpath in sorted(kb_dir.glob("*.json")):
            try:
                entry = json.loads(fpath.read_text())
                entry_release = (entry.get("oracle_version") or
                                 entry.get("meta", {}).get("oracle_release") or "")
                if entry_release.upper() != release.upper():
                    continue
                found += 1
                for m in entry.get("impacted_modules", []):
                    key = _mod_key(m)
                    if not key:
                        continue
                    if key not in seen_modules:
                        seen_modules.add(key)
                        # Normalise: ensure both 'module' and 'module_name' are set
                        norm = dict(m)
                        norm.setdefault("module", key)
                        norm.setdefault("module_name", key)
                        merged["impacted_modules"].append(norm)
                for ai in entry.get("ai_capabilities", []):
                    if ai not in merged["ai_capabilities"]:
                        merged["ai_capabilities"].append(ai)
            except Exception as exc:
                logger.debug("Skipping KB file %s: %s", fpath.name, exc)
                continue

        if not found:
            logger.debug("No KB entries found for release %s", release)
        return merged

    def _score_complexity(self, deltas, breaking, new_ai_agents) -> str:
        high_count   = sum(1 for d in deltas if d.severity == "High")
        medium_count = sum(1 for d in deltas if d.severity == "Medium")
        score = high_count * 3 + medium_count * 1 + len(breaking) * 2 + len(new_ai_agents)
        if score >= 15:
            return "Critical"
        if score >= 8:
            return "High"
        if score >= 3:
            return "Medium"
        return "Low"

    def _build_summary(self, deltas, new_ai_agents, breaking, from_rel, to_rel) -> str:
        high = sum(1 for d in deltas if d.severity == "High")
        parts = [f"{len(deltas)} module(s) changed from {from_rel} to {to_rel}"]
        if high:
            parts.append(f"{high} high-severity impact(s)")
        if new_ai_agents:
            parts.append(f"{len(new_ai_agents)} new AI agent(s): {', '.join(new_ai_agents[:3])}")
        if breaking:
            parts.append(f"{len(breaking)} breaking change(s) require test coverage updates")
        return ". ".join(parts) + "."

    def _release_hops(self, from_release: str, to_release: str) -> int:
        try:
            fi = RELEASE_ORDER.index(from_release.upper())
            ti = RELEASE_ORDER.index(to_release.upper())
            return max(0, ti - fi)
        except ValueError:
            return 1
