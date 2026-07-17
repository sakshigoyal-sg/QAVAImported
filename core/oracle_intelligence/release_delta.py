from dataclasses import dataclass, field
from typing import List, Dict


@dataclass
class ModuleDelta:
    module:          str
    pillar:          str
    changes:         List[str]          # list of change descriptions
    severity:        str                # "High" | "Medium" | "Low"
    new_features:    List[str] = field(default_factory=list)
    deprecations:    List[str] = field(default_factory=list)
    ai_features:     List[str] = field(default_factory=list)
    # These three were read by the frontend (Module Changes tab / download) but
    # never populated here — always blank/false regardless of the real source
    # data. See release_engine.py::compare_releases for where they're now filled.
    impact_description:     str  = ""
    testing_recommendation: str  = ""
    opt_in_required:         bool = False
    # Populated from the structural feature taxonomy (feature_taxonomy.py) when
    # structured release data is available — canonical feature_ids for this
    # module's changes, used to look up existing test cases tagged with the
    # same ids instead of guessing from free-text similarity.
    feature_ids:             List[str] = field(default_factory=list)
    existing_tests_affected: List[dict] = field(default_factory=list)
    test_gap:                bool = False


@dataclass
class ReleaseDelta:
    from_release:    str
    to_release:      str
    modules:         List[ModuleDelta]  = field(default_factory=list)
    new_ai_agents:   List[str]          = field(default_factory=list)
    deprecated:      List[str]          = field(default_factory=list)
    breaking_changes: List[str]         = field(default_factory=list)
    upgrade_complexity: str             = "Medium"   # "Low" | "Medium" | "High" | "Critical"
    summary:         str                = ""

    @property
    def high_severity_modules(self) -> List[str]:
        return [m.module for m in self.modules if m.severity == "High"]

    @property
    def all_changed_modules(self) -> List[str]:
        return [m.module for m in self.modules]

    def to_dict(self) -> dict:
        return {
            "from_release": self.from_release,
            "to_release":   self.to_release,
            "upgrade_complexity": self.upgrade_complexity,
            "summary": self.summary,
            "modules": [
                {
                    "module":       m.module,
                    "pillar":       m.pillar,
                    "severity":     m.severity,
                    "changes":      m.changes,
                    "new_features": m.new_features,
                    "deprecations": m.deprecations,
                    "ai_features":  m.ai_features,
                    "impact_description":     m.impact_description,
                    "testing_recommendation": m.testing_recommendation,
                    "opt_in_required":        m.opt_in_required,
                    "feature_ids":            m.feature_ids,
                    "existing_tests_affected": m.existing_tests_affected,
                    "test_gap":               m.test_gap,
                }
                for m in self.modules
            ],
            "new_ai_agents":      self.new_ai_agents,
            "deprecated":         self.deprecated,
            "breaking_changes":   self.breaking_changes,
            "high_severity_modules": self.high_severity_modules,
        }
