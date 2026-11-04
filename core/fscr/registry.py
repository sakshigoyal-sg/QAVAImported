"""
Read-only catalog of the FSCR skills at the pinned commit, parsed from each
SKILL.md's YAML front matter.

The Configuration Assistant uses it only to say what FSCR offers for a request
(or that a request is MANUAL). It is never an execution route: nothing here
runs a script or decides which skill a session uses; the router does that.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from core.fscr import paths

_FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)

# Operations QAVA allows to execute in Phase 2 (ADR-E). Everything else the
# catalog lists is reported, but planned as MANUAL.
EXECUTABLE_OPERATIONS = {("PER_MANAGE_DEPARTMENT", "CREATE")}


@dataclass
class SkillEntry:
    skill_id: str
    path: str                       # repo-relative directory of the SKILL.md
    name: str = ""
    layer: str = ""
    pillar: str = ""
    task_code: str = ""
    task_name: str = ""
    functional_area: str = ""
    execution_mode: str = ""
    available_flag: str = ""
    dataloader_import_mode: str = ""
    business_object: str = ""
    side_effects: List[str] = field(default_factory=list)
    depends_on: List[str] = field(default_factory=list)
    uses_core: List[str] = field(default_factory=list)
    parent_skill_id: str = ""
    description: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def parse_front_matter(text: str) -> Optional[dict]:
    m = _FRONT_MATTER.match(text)
    if not m:
        return None
    try:
        data = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def _as_list(value) -> List[str]:
    if isinstance(value, list):
        return [str(v) for v in value if v is not None]
    return [str(value)] if value else []


def _entry_from(meta: dict, rel_dir: str) -> Optional[SkillEntry]:
    skill_id = str(meta.get("skill_id") or "").strip()
    if not skill_id:
        return None
    return SkillEntry(
        skill_id=skill_id,
        path=rel_dir,
        name=str(meta.get("name") or ""),
        layer=str(meta.get("layer") or ""),
        pillar=str(meta.get("pillar") or ""),
        task_code=str(meta.get("task_code") or ""),
        task_name=str(meta.get("task_name") or ""),
        functional_area=str(meta.get("functional_area") or ""),
        execution_mode=str(meta.get("execution_mode") or ""),
        available_flag=str(meta.get("available_flag") or ""),
        dataloader_import_mode=str(meta.get("dataloader_import_mode") or ""),
        business_object=str(meta.get("businessObject") or ""),
        side_effects=_as_list(meta.get("side_effects")),
        depends_on=_as_list(meta.get("depends_on")),
        uses_core=_as_list(meta.get("uses_core")),
        parent_skill_id=str(meta.get("parent_skill_id") or ""),
        description=str(meta.get("description") or ""),
    )


def build_registry(root: Optional[Path] = None) -> Dict[str, SkillEntry]:
    """skill_id -> SkillEntry for every parseable SKILL.md under root.
    Unparseable manifests are skipped, never guessed."""
    root = (root or paths.fscr_root()).resolve()
    out: Dict[str, SkillEntry] = {}
    if not root.is_dir():
        return out
    for manifest in root.rglob("SKILL.md"):
        rel_parts = manifest.relative_to(root).parts
        if rel_parts and rel_parts[0] == "project":
            continue  # workspaces, not skills
        meta = parse_front_matter(manifest.read_text(encoding="utf-8", errors="replace"))
        if not meta:
            continue
        entry = _entry_from(meta, str(manifest.parent.relative_to(root)))
        if entry and entry.skill_id not in out:
            out[entry.skill_id] = entry
    return out


@lru_cache(maxsize=1)
def get_registry() -> Dict[str, SkillEntry]:
    return build_registry()


def find_by_task_code(task_code: str, registry: Optional[Dict[str, SkillEntry]] = None) -> List[SkillEntry]:
    reg = registry if registry is not None else get_registry()
    code = (task_code or "").strip().upper()
    return [e for e in reg.values() if e.task_code.upper() == code]


def search(query: str, pillar: str = "", limit: int = 20,
           registry: Optional[Dict[str, SkillEntry]] = None) -> List[SkillEntry]:
    """Plain token match over id, name, task name and functional area."""
    reg = registry if registry is not None else get_registry()
    tokens = [t.rstrip("s") for t in re.split(r"\W+", (query or "").lower()) if len(t) > 2]
    scored = []
    for e in reg.values():
        if pillar and e.pillar.upper() != pillar.upper():
            continue
        hay = " ".join([e.skill_id, e.name, e.task_name, e.functional_area]).lower()
        score = sum(1 for t in tokens if t in hay)
        if score:
            scored.append((score, e.skill_id, e))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [e for _, _, e in scored[:limit]]


def is_executable(task_code: str, operation: str) -> bool:
    return ((task_code or "").upper(), (operation or "").upper()) in EXECUTABLE_OPERATIONS
