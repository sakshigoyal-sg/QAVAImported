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
                }
                for m in self.modules
            ],
            "new_ai_agents":      self.new_ai_agents,
            "deprecated":         self.deprecated,
            "breaking_changes":   self.breaking_changes,
            "high_severity_modules": self.high_severity_modules,
        }
