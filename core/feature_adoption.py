"""Feature Adoption: what a release's new features mean for one project.

Deterministic and data-driven, with no model call. Three data files feed it:

  data/feature_adoption/releases/{release}.json   the features of a release
  data/feature_adoption/playbooks.json            shared effort / impact / process
                                                  assumptions per module and area
  data/feature_adoption/project_{id}.json         optional implementation profile of
                                                  one project (mapped areas, what
                                                  already exists, known integrations,
                                                  reports and extensions)

The project's own ``modules_scope`` decides module relevance. The profile refines
it. A project without a profile still works: every in-scope feature is then
"potentially relevant", because nothing says its area is mapped.

Principles the engine keeps: new is not relevant, relevant is not "must adopt",
and a feature is always judged against what the project already has. Every
classification carries its reason. Nothing here claims an Oracle recommendation:
the feature facts are Oracle's, the guidance (steps, tests, effort, impact) is
implementation knowledge and is labelled that way.
"""
import json
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "feature_adoption"

RELEVANT = "RELEVANT"
POTENTIALLY_RELEVANT = "POTENTIALLY_RELEVANT"
NOT_RELEVANT = "NOT_RELEVANT"
ALREADY_ADOPTED = "ALREADY_ADOPTED"
REVIEW_REQUIRED = "REVIEW_REQUIRED"
RELEVANCE_ORDER = [RELEVANT, REVIEW_REQUIRED, POTENTIALLY_RELEVANT, ALREADY_ADOPTED, NOT_RELEVANT]
RELEVANCE_LABELS = {
    RELEVANT: "Relevant", POTENTIALLY_RELEVANT: "Potentially relevant", NOT_RELEVANT: "Not relevant",
    ALREADY_ADOPTED: "Already adopted", REVIEW_REQUIRED: "Review required",
}
ACTIONABLE = {RELEVANT, POTENTIALLY_RELEVANT, REVIEW_REQUIRED}

STATE_LABELS = {
    "NOT_CONFIGURED": "Not configured", "PARTIALLY_CONFIGURED": "Partially configured",
    "EXISTING_EQUIVALENT": "Existing equivalent configuration", "ALREADY_ADOPTED": "Already adopted",
    "UNKNOWN": "Unknown", "REQUIRES_REVIEW": "Requires review",
}
STATE_DEFAULT_NOTE = {
    "NOT_CONFIGURED": "The project does not configure this capability today.",
    "UNKNOWN": "The project profile does not say whether this is configured.",
}

LEVELS = ["None", "Low", "Medium", "High"]
_LEVEL_N = {name: i for i, name in enumerate(LEVELS)}
RISK_LEVELS = ["Low", "Medium", "High", "Critical"]
RECOMMENDATIONS = ["Adopt", "Review First", "Consider", "Monitor", "No Action"]
EFFORT_BANDS = ["< 1 day", "1–2 days", "3–5 days", "5–10 days", "10+ days"]
VALUE_LEVELS = ("high", "moderate", "incremental")
SOURCE_LABELS = {
    "oracle_release_documentation": "Oracle Release Documentation",
    "planning_watchlist": "Planning watchlist",
    "implementation_knowledge": "Implementation knowledge",
}
COVERAGE = ("mapped", "not_mapped", "not_used")

_RELEASE_RE = re.compile(r"^[0-9]{2}[A-Z]$")


class FeatureAdoptionError(ValueError):
    """A dataset or request problem a caller can show to the user."""


class InvalidRelease(FeatureAdoptionError):
    """The release code in a request is malformed."""


class ReleaseNotFound(FeatureAdoptionError):
    """No dataset exists for a well-formed release code."""


# ── loading ──────────────────────────────────────────────────────────────────

def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        # The detail (a server path, a JSON position) belongs in the log, not in an API response.
        logger.error("Feature Adoption could not read %s: %s", path.name, exc)
        raise FeatureAdoptionError(f"Could not read {path.name}. Check the server log.") from exc


def _release_path(release: str) -> Path:
    code = (release or "").strip().upper()
    if not _RELEASE_RE.match(code):
        raise InvalidRelease(f"'{release}' is not a valid Oracle release code.")
    return DATA_DIR / "releases" / f"{code}.json"


def list_releases() -> List[dict]:
    """Every release with a dataset, oldest first (26C before 26D)."""
    out = []
    for path in sorted((DATA_DIR / "releases").glob("*.json")):
        if not _RELEASE_RE.match(path.stem):
            continue
        data = _read(path)
        meta = data.get("_meta", {})
        out.append({
            "release": path.stem, "label": meta.get("label") or f"Oracle {path.stem}",
            "status": meta.get("status", "published"), "feature_count": len(data.get("features", [])),
        })
    return out


def default_release(releases: Optional[List[dict]] = None) -> Optional[str]:
    """The last Oracle release that's actually shipped and has published content
    here, else the newest published release, else the newest of any.

    Reuses core.release_calendar.current_verified_release() (added 2026-10-05
    for the same reason on Release Assurance/Release Cycle) so a project's
    default Feature Adoption view never silently jumps ahead to an unreleased
    quarter just because its catalogue has already been ingested and curated.
    Picking a specific release via ?release= still shows it regardless.
    """
    if releases is None:
        releases = list_releases()
    published = [r for r in releases if r["status"] == "published"]
    pick = published or releases
    if not pick:
        return None
    by_code = {r["release"]: r for r in pick}
    try:
        from core.release_calendar import current_verified_release
        verified = current_verified_release()
    except Exception:
        verified = None
    if verified and verified["release"] in by_code:
        return verified["release"]
    return pick[-1]["release"]


def load_release(release: str) -> dict:
    path = _release_path(release)
    if not path.exists():
        raise ReleaseNotFound(f"No feature data is available for Oracle {release.strip().upper()}.")
    data = _read(path)
    data.setdefault("_meta", {})["release"] = path.stem
    return data


def load_playbooks() -> dict:
    return _read(DATA_DIR / "playbooks.json")


def has_profile(project_id: int) -> bool:
    return (DATA_DIR / f"project_{int(project_id)}.json").exists()


def load_project_profile(project_id: int, project_name: Optional[str] = None) -> dict:
    """The project's implementation profile, or {} when it has none.

    Looked up by project id first. A profile may also carry ``project_name``: an
    imported demo project gets a new id in another environment, so the name is
    the portable key (exact match, case-insensitive)."""
    path = DATA_DIR / f"project_{int(project_id)}.json"
    wanted = (project_name or "").strip().lower()
    if path.exists():
        profile = _read(path)
        validate_profile(profile)
        declared = str(profile.get("project_name") or "").strip().lower()
        if not declared or not wanted or declared == wanted:
            return profile
        # Same numeric id, different project. Ids are assigned per environment, so in this one the
        # file describes somebody else's project; applying it would present that project's mapped
        # areas, integrations and extensions as this project's facts.
        logger.info("Feature Adoption profile %s names project %r, not %r; not applying it",
                    path.name, profile.get("project_name"), project_name)
    if wanted:
        for other in sorted(DATA_DIR.glob("project_*.json")):
            profile = _read(other)
            if str(profile.get("project_name") or "").strip().lower() == wanted:
                validate_profile(profile)
                return profile
    return {}


# ── validation ───────────────────────────────────────────────────────────────

def validate_release(data: dict, playbooks: dict) -> None:
    features = data.get("features")
    if not isinstance(features, list) or not features:
        raise FeatureAdoptionError("The release dataset has no features.")
    seen = set()
    for f in features:
        fid = f.get("id")
        for field in ("id", "name", "module", "area", "description"):
            if not f.get(field):
                raise FeatureAdoptionError(f"Feature {fid or '?'} is missing '{field}'.")
        if fid in seen:
            raise FeatureAdoptionError(f"Feature id {fid} appears more than once.")
        seen.add(fid)
        if f.get("value", "incremental") not in VALUE_LEVELS:
            raise FeatureAdoptionError(f"Feature {fid} has an unknown value rating '{f.get('value')}'.")
        if f.get("source") not in SOURCE_LABELS:
            raise FeatureAdoptionError(f"Feature {fid} has an unknown source '{f.get('source')}'.")
        if f"{f['module']}::{f['area']}" not in playbooks.get("areas", {}):
            raise FeatureAdoptionError(f"Feature {fid} refers to {f['module']} / {f['area']}, which has no playbook.")
        for field in ("config_steps", "test_areas"):
            if not isinstance(f.get(field, []), list):
                raise FeatureAdoptionError(f"Feature {fid}: '{field}' must be a list.")


def validate_profile(profile: dict) -> None:
    for key, area in (profile.get("areas") or {}).items():
        if area.get("coverage") not in COVERAGE:
            raise FeatureAdoptionError(f"Profile area {key} has an unknown coverage '{area.get('coverage')}'.")
        state = area.get("current_state")
        if state and state not in STATE_LABELS:
            raise FeatureAdoptionError(f"Profile area {key} has an unknown state '{state}'.")
    for fid, fs in (profile.get("feature_state") or {}).items():
        if fs.get("state") not in STATE_LABELS:
            raise FeatureAdoptionError(f"Profile feature {fid} has an unknown state '{fs.get('state')}'.")


# ── small helpers ────────────────────────────────────────────────────────────

def normalize_scope(modules: List[str], playbooks: dict) -> List[str]:
    """Map a project's module names onto the dataset's module names."""
    aliases = playbooks.get("module_aliases", {})
    known = {m.split("::")[0] for m in playbooks.get("areas", {})}
    out = []
    for raw in modules or []:
        text = str(raw).strip()
        canon = aliases.get(text.lower()) or next((k for k in known if k.lower() == text.lower()), None)
        if canon and canon not in out:
            out.append(canon)
    return out


def _lvl(name: str) -> int:
    return _LEVEL_N.get(name, 0)


def _max_level(a: str, b: str) -> str:
    return a if _lvl(a) >= _lvl(b) else b


def _cap_level(level: str, cap: str) -> str:
    return level if _lvl(level) <= _lvl(cap) else cap


def _half(x: float) -> float:
    return round(x * 2) / 2.0


def _num(x: float) -> str:
    return str(int(x)) if x == int(x) else f"{x:g}"


def format_days(lo: float, hi: float) -> str:
    if hi <= 0:
        return "–"
    if lo == hi:
        return f"{_num(lo)} day" if lo == 1 else f"{_num(lo)} days"
    return f"{_num(lo)}–{_num(hi)} days"


def effort_band(lo: float, hi: float) -> Optional[str]:
    """Bands rather than false precision; chosen by the midpoint of the range."""
    if hi <= 0:
        return None
    mid = (lo + hi) / 2.0
    if mid < 1:
        return EFFORT_BANDS[0]
    if mid <= 2:
        return EFFORT_BANDS[1]
    if mid <= 5:
        return EFFORT_BANDS[2]
    if mid <= 10:
        return EFFORT_BANDS[3]
    return EFFORT_BANDS[4]


def _count_level(n: int, thresholds) -> str:
    """thresholds: counts at which the level becomes Low, Medium, High."""
    lvl = "None"
    for name, at in zip(("Low", "Medium", "High"), thresholds):
        if n >= at:
            lvl = name
    return lvl


# ── relevance ────────────────────────────────────────────────────────────────

def _classify(feature: dict, scope: List[str], profile: dict, playbook: dict) -> dict:
    module, area = feature["module"], feature["area"]
    key = f"{module}::{area}"
    facts = (profile.get("areas") or {}).get(key, {})
    fstate = (profile.get("feature_state") or {}).get(feature["id"])
    coverage = facts.get("coverage")
    state = (fstate or {}).get("state") or facts.get("current_state")
    note = (fstate or {}).get("note") or facts.get("state_note")

    if module not in scope:
        return {"relevance": NOT_RELEVANT, "reason": f"{module} is not part of the current implementation scope.",
                "state": None, "state_note": None}
    if (fstate or {}).get("not_relevant"):
        # The profile says this specific feature does not apply to the project (its own reason is shown).
        return {"relevance": NOT_RELEVANT, "reason": note or f"{feature['name']} does not apply to this project.",
                "state": None, "state_note": None}
    if state == "ALREADY_ADOPTED":
        return {"relevance": ALREADY_ADOPTED, "reason": note or f"{area} already covers this capability.",
                "state": state, "state_note": note}
    if coverage == "not_used":
        reason = facts.get("scope_note") or f"{area} is not used in the current implementation."
        return {"relevance": NOT_RELEVANT, "reason": reason, "state": None, "state_note": None}

    default_state = "NOT_CONFIGURED" if coverage == "mapped" else "UNKNOWN"
    state = state or default_state
    note = note or STATE_DEFAULT_NOTE.get(state)

    if state == "REQUIRES_REVIEW":
        return {"relevance": REVIEW_REQUIRED, "reason": note or f"{area} needs a review against the current implementation.",
                "state": state, "state_note": note}
    if coverage == "mapped":
        procs = facts.get("mapped_processes") or [p["name"] for p in playbook["processes"] if p["level"] == "High"][:2]
        reason = f"{module} is in scope and {area} is mapped in this project" + (f" ({', '.join(procs)})." if procs else ".")
        return {"relevance": RELEVANT, "reason": reason, "state": state, "state_note": note}
    suffix = "is not currently mapped to a process in this project" if profile else "has no process mapping on record for this project"
    return {"relevance": POTENTIALLY_RELEVANT,
            "reason": f"{module} is in scope, but {area} {suffix}, so the feature needs confirmation against the implementation.",
            "state": state, "state_note": note}


# ── impact, effort, risk, tests ──────────────────────────────────────────────

_VALUE_CAP = {"incremental": "Low", "moderate": "Medium", "high": "High"}


def _impact(feature: dict, playbook: dict, facts: dict, dims: List[dict]) -> dict:
    cap = _VALUE_CAP[feature.get("value", "incremental")]
    levels = {d["key"]: _cap_level(playbook["impact"].get(d["key"], "None"), cap) for d in dims}
    n_int = len(facts.get("integrations") or [])
    n_rep = len(facts.get("reports") or [])
    n_ext = len(facts.get("extensions") or [])
    n_per = len(facts.get("personalizations") or [])
    levels["integration"] = _max_level(levels["integration"], _count_level(n_int, (1, 2, 3)))
    levels["reports"] = _max_level(levels["reports"], _count_level(n_rep, (1, 3, 4)))
    levels["extensions"] = _max_level(levels["extensions"], _count_level(n_ext, (99, 1, 2)))
    levels["personalizations"] = _max_level(levels["personalizations"], _count_level(n_per, (1, 2, 99)))
    for key, level in (feature.get("impact_adjust") or {}).items():
        if key in levels:
            levels[key] = _max_level(levels[key], level)
    score = sum(_lvl(v) for v in levels.values())
    highs = sum(1 for v in levels.values() if v == "High")
    top = "None"
    for v in levels.values():
        top = _max_level(top, v)
    overall = top if top in ("High", "Medium") else "Low"   # the overall level is the highest level of any part
    return {"levels": levels, "overall": overall, "score": score,
            "counts": {"integrations": n_int, "reports": n_rep, "extensions": n_ext, "personalizations": n_per}}


def _effort(feature: dict, playbook: dict, counts: dict, state: Optional[str], playbooks: dict) -> dict:
    drivers = playbooks["effort_drivers"]
    scale = {"high": 1.0, "moderate": 0.6, "incremental": 0.3}[feature.get("value", "incremental")]
    rng = {d["key"]: [playbook["effort"].get(d["key"], [0, 0])[0] * scale, playbook["effort"].get(d["key"], [0, 0])[1] * scale] for d in drivers}

    def add(mod: Dict[str, list], times: float = 1):
        for k, (lo, hi) in mod.items():
            if k in rng:
                rng[k][0] += lo * times
                rng[k][1] += hi * times

    # Known dependencies and the starting state scale with the feature, so a
    # narrow change in a busy area is not costed like a broad one.
    mods = playbooks["item_modifiers"]
    add(mods["integration"], counts["integrations"] * scale)
    add(mods["extension"], counts["extensions"] * scale)
    add(mods["report"], counts["reports"] * scale)
    add(mods["personalization"], counts["personalizations"] * scale)
    add(playbooks["state_modifiers"].get(state or "", {}), scale)
    add(feature.get("effort_adjust") or {})
    breakdown, lo_t, hi_t = [], 0.0, 0.0
    for d in drivers:
        lo, hi = _half(rng[d["key"]][0]), _half(rng[d["key"]][1])
        lo_t += lo
        hi_t += hi
        if hi > 0:
            breakdown.append({"key": d["key"], "label": d["label"], "low": lo, "high": hi, "display": format_days(lo, hi)})
    band = effort_band(lo_t, hi_t)
    return {"low": lo_t, "high": hi_t, "mid": (lo_t + hi_t) / 2.0, "band": band, "display": format_days(lo_t, hi_t),
            "breakdown": breakdown, "main_drivers": [b["label"] for b in sorted(breakdown, key=lambda x: -(x["low"] + x["high"]))[:3]]}


def _processes(playbook: dict, facts: dict, value: str) -> List[dict]:
    cap = _VALUE_CAP[value]
    mapped = set(facts.get("mapped_processes") or [])
    return [{"name": p["name"], "level": _cap_level(p["level"], cap), "mapped": p["name"] in mapped} for p in playbook["processes"]]


def _test_scope(levels: dict, procs: List[dict], counts: dict, overall: str) -> List[dict]:
    req, rec, none = "Required", "Recommended", "Not required"
    big = any(p["level"] in ("High", "Medium") for p in procs)
    sec = levels["security"]
    integ = levels["integration"]
    return [
        {"category": "Functional", "level": req},
        {"category": "Regression", "level": req if big else rec},
        {"category": "Negative", "level": req if (_lvl(levels["business_rules"]) >= 2 or _lvl(levels["workflow"]) >= 2 or _lvl(sec) >= 2) else rec},
        {"category": "Security", "level": req if _lvl(sec) >= 2 else (rec if _lvl(sec) == 1 else none)},
        {"category": "Integration", "level": req if (counts["integrations"] or _lvl(integ) >= 2) else (rec if _lvl(integ) == 1 else none)},
        {"category": "End-to-end", "level": req if (overall != "Low" or any(p["level"] == "High" for p in procs)) else rec},
        {"category": "User acceptance", "level": req if levels["workflow"] == "High" else rec},
    ]


def _risk(levels: dict, procs: List[dict], counts: dict, scope: List[dict]) -> dict:
    points, why = 0, []
    highs = sum(1 for p in procs if p["level"] == "High")
    if highs >= 2:
        points += 2
        why.append(f"{highs} high-impact business processes")
    elif highs == 1:
        points += 1
        why.append("one high-impact business process")
    cfg = max(_lvl(levels["configuration"]), _lvl(levels["workflow"]), _lvl(levels["business_rules"]))
    if cfg == 3:
        points += 2
        why.append("complex configuration or workflow change")
    elif cfg == 2:
        points += 1
        why.append("moderate configuration change")
    if counts["integrations"]:
        points += 2 if counts["integrations"] >= 2 else 1
        why.append(f"{counts['integrations']} integration{'s' if counts['integrations'] != 1 else ''} to check")
    elif _lvl(levels["integration"]) >= 3:
        points += 2
        why.append("high integration impact")
    if _lvl(levels["security"]) >= 3:
        points += 2
        why.append("security model change")
    elif _lvl(levels["security"]) == 2:
        points += 1
        why.append("security roles to review")
    if counts["extensions"]:
        points += 2
        why.append(f"{counts['extensions']} existing extension{'s' if counts['extensions'] != 1 else ''} may overlap")
    elif counts["personalizations"]:
        points += 1
        why.append("existing personalizations")
    required = sum(1 for s in scope if s["level"] == "Required")
    if required >= 6:
        points += 2
        why.append(f"{required} test categories required")
    elif required >= 4:
        points += 1
        why.append(f"{required} test categories required")
    if points >= 12:
        level = "Critical"
    elif points >= 8:
        level = "High"
    elif points >= 4:
        level = "Medium"
    else:
        level = "Low"
    reason = ("Based on " + ", ".join(why) + ".") if why else "No significant risk factors were found in the project information."
    return {"level": level, "points": points, "reason": reason}


def _possible_impact(levels: dict, counts: dict, facts: dict, playbook: dict, procs: List[dict]) -> List[dict]:
    none = "No known impact identified from current project information."
    touched = [p["name"] for p in procs if p["level"] in ("High", "Medium")]
    touches = playbook.get("touches", {})
    return [
        {"label": "Process", "text": ", ".join(touched) if touched else none},
        {"label": "Configuration", "text": touches.get("configuration") if _lvl(levels["configuration"]) else none},
        {"label": "Security", "text": touches.get("security") if _lvl(levels["security"]) else none},
        {"label": "Integrations", "text": ("Review: " + ", ".join(facts["integrations"])) if counts["integrations"] else none},
        {"label": "Reports", "text": ("Review: " + ", ".join(facts["reports"])) if counts["reports"] else none},
        {"label": "Extensions", "text": ("Existing extensions that may overlap: " + ", ".join(facts["extensions"])) if counts["extensions"] else none},
        {"label": "Personalizations", "text": ("Review: " + ", ".join(facts["personalizations"])) if counts["personalizations"] else none},
    ]


def _recommend(feature: dict, relevance: str, state: Optional[str], impact: dict, risk: dict, effort: dict, counts: dict, provisional: bool):
    if relevance in (NOT_RELEVANT, ALREADY_ADOPTED):
        why = "The feature is outside this project's scope." if relevance == NOT_RELEVANT else "The project already has this capability."
        return "No Action", why
    if provisional:
        return "Monitor", "Oracle has not published this release's content yet. Review it when it is loaded."
    if feature.get("change_type") == "removed":
        return "Review First", "Oracle retires this capability. Confirm nothing in the project depends on it."
    if state == "EXISTING_EQUIVALENT" or counts["extensions"]:
        return "Review First", "The project has existing configuration or an extension that may overlap with the new capability."
    if relevance == REVIEW_REQUIRED:
        return "Review First", "The project information shows an overlap that needs a decision before this is adopted."
    if relevance == POTENTIALLY_RELEVANT:
        if impact["overall"] in ("Medium", "High"):
            return "Review First", "The area is in scope but not mapped, and the impact is large enough to confirm before planning."
        return "Monitor", "The area is not mapped in this project and the impact is low. Revisit if the scope changes."
    if risk["level"] in ("High", "Critical") or impact["overall"] == "High":
        return "Review First", "The feature is relevant, but its impact and risk call for an assessment before adoption."
    if feature.get("value", "incremental") == "incremental" or (impact["overall"] == "Low" and effort["mid"] <= 2 and feature.get("value") != "high"):
        return "Consider", "The feature is relevant but adds limited value over the current implementation."
    return "Adopt", "The feature is relevant, the impact is manageable and nothing in the project conflicts with it."


def _priority(relevance: str, impact: Optional[dict], state: Optional[str], counts: Optional[dict], scope: List[dict]):
    if relevance not in ACTIONABLE or impact is None:
        return "none", []
    flags = []
    if impact["overall"] == "High":
        flags.append("High impact")
    if counts["extensions"] or state == "EXISTING_EQUIVALENT":
        flags.append("Overlaps existing configuration")
    if counts["integrations"]:
        flags.append("Integration impact")
    if sum(1 for s in scope if s["level"] == "Required") >= 6:
        flags.append("Significant testing scope")
    if relevance in (POTENTIALLY_RELEVANT, REVIEW_REQUIRED) and state in ("UNKNOWN", "REQUIRES_REVIEW"):
        flags.append("Current state needs confirming")
    if relevance == RELEVANT and ("High impact" in flags or len(flags) >= 2):
        return "attention", flags
    if "High impact" in flags and "Overlaps existing configuration" in flags:
        return "attention", flags
    if relevance in (POTENTIALLY_RELEVANT, REVIEW_REQUIRED) and "Current state needs confirming" in flags and (impact["overall"] != "Low"):
        return "attention", flags
    return "planned", flags


# ── assessment ───────────────────────────────────────────────────────────────

_OVERRIDABLE = ("name", "description", "config_steps", "test_areas")


def assess_feature(feature: dict, scope: List[str], profile: dict, playbooks: dict, provisional: bool = False) -> dict:
    override = (profile.get("feature_overrides") or {}).get(feature["id"])
    if override:
        # Project-specific wording and guidance for one feature; the shared release dataset is untouched.
        feature = {**feature, **{k: v for k, v in override.items() if k in _OVERRIDABLE}}
    key = f"{feature['module']}::{feature['area']}"
    playbook = playbooks["areas"][key]
    facts = (profile.get("areas") or {}).get(key, {})
    cls = _classify(feature, scope, profile, playbook)
    relevance, state = cls["relevance"], cls["state"]
    value = feature.get("value", "incremental")

    out = {
        "id": feature["id"], "name": feature["name"], "description": feature["description"],
        "module": feature["module"], "area": feature["area"], "change_type": feature.get("change_type", "new"),
        "ai_related": bool(feature.get("ai_related")), "opt_in_required": bool(feature.get("opt_in_required")),
        "availability": "Opt-in required" if feature.get("opt_in_required") else "Available in this release",
        "relevance": relevance, "relevance_label": RELEVANCE_LABELS[relevance], "relevance_reason": cls["reason"],
        "current_state": state, "current_state_label": STATE_LABELS.get(state, "Not applicable") if state else None,
        "current_state_note": cls["state_note"],
        "value": value, "source": feature["source"], "source_label": SOURCE_LABELS[feature["source"]],
        "catalog_refs": feature.get("catalog_refs", []),
        "detail_available": False, "impact": None, "impact_levels": None, "effort": None, "effort_band": None,
        "risk": None, "config_steps": [], "test_areas": [], "test_scope": [], "processes": [], "possible_impact": [],
        "priority": "none", "priority_reasons": [], "flags": [],
    }
    actionable = relevance in ACTIONABLE
    if actionable and not provisional:
        imp = _impact(feature, playbook, facts, playbooks["impact_dimensions"])
        eff = _effort(feature, playbook, imp["counts"], state, playbooks)
        procs = _processes(playbook, facts, value)
        for p_ in procs:
            if _lvl(p_["level"]) > _lvl(imp["overall"]) and p_["level"] in ("High", "Medium"):
                imp["overall"] = p_["level"]
        scope_rows = _test_scope(imp["levels"], procs, imp["counts"], imp["overall"])
        risk = _risk(imp["levels"], procs, imp["counts"], scope_rows)
        out.update({
            "detail_available": True, "impact": imp["overall"], "impact_levels": imp["levels"], "impact_counts": imp["counts"],
            "effort": eff, "effort_band": eff["band"], "risk": risk, "config_steps": feature.get("config_steps", []),
            "test_areas": feature.get("test_areas", []), "test_scope": scope_rows, "processes": procs,
            "possible_impact": _possible_impact(imp["levels"], imp["counts"], facts, playbook, procs),
        })
        rec, why = _recommend(feature, relevance, state, imp, risk, eff, imp["counts"], False)
        prio, reasons = _priority(relevance, imp, state, imp["counts"], scope_rows)
        flags = []
        if imp["overall"] == "High":
            flags.append("high_impact")
        if state == "EXISTING_EQUIVALENT" or imp["counts"]["extensions"]:
            flags.append("overlap")
        if imp["counts"]["integrations"]:
            flags.append("integration_impact")
        if any(s["category"] == "Regression" and s["level"] == "Required" for s in scope_rows):
            flags.append("regression_required")
        if rec in ("Adopt", "Review First", "Consider") and out["config_steps"]:
            flags.append("config_change")
        if state in ("UNKNOWN", "REQUIRES_REVIEW"):
            flags.append("unconfirmed_state")
        out.update({"priority": prio, "priority_reasons": reasons, "flags": flags})
    else:
        rec, why = _recommend(feature, relevance, state, {"overall": "Low"}, {"level": "Low"}, {"mid": 0}, {"extensions": 0}, provisional)
    if state in ("ALREADY_ADOPTED", "EXISTING_EQUIVALENT"):
        out["flags"].append("already_covered")
    out.update({"recommendation": rec, "recommendation_reason": why})
    out["provenance"] = _provenance(feature, profile, bool(facts or (profile.get("feature_state") or {}).get(feature["id"])))
    return out


def _provenance(feature: dict, profile: dict, from_profile: bool) -> List[dict]:
    rows = [{"label": "Feature description", "source": SOURCE_LABELS[feature["source"]]}]
    if feature["source"] != "planning_watchlist":
        rows.append({"label": "Configuration steps, test areas, effort and impact", "source": "Implementation playbook (planning guidance, not an Oracle statement)"})
    rows.append({"label": "Relevance and current state",
                 "source": "Project implementation profile" if from_profile else "Project scope (modules in scope)"})
    return rows


def _sort_key(f: dict):
    return (RELEVANCE_ORDER.index(f["relevance"]), 0 if f["priority"] == "attention" else 1,
            -(LEVELS.index(f["impact"]) if f["impact"] else -1), f["module"], f["name"].lower())


def analyze(release: str, scope_modules: List[str], profile: Optional[dict] = None) -> dict:
    """The full assessment of one release for one project's scope and profile."""
    playbooks = load_playbooks()
    data = load_release(release)
    validate_release(data, playbooks)
    meta = data["_meta"]
    provisional = meta.get("status") == "provisional"
    scope = normalize_scope(scope_modules, playbooks)
    # A project with no recognisable module in scope would show every feature as
    # "Not relevant". Assess against every module instead and say so (scope_assumed).
    scope_assumed = not scope
    if scope_assumed:
        scope = sorted({f["module"] for f in data["features"]})
    profile = profile or {}
    candidates = list(data["features"])
    known = {f["id"] for f in candidates}
    candidates += [f for f in (profile.get("extra_features") or []) if f["id"] not in known]  # project-only register rows
    if profile.get("hide_out_of_scope_modules") and not scope_assumed:
        # The project's view lists only the modules it implements (opt-in, per profile).
        candidates = [f for f in candidates if f["module"] in scope]
    features = sorted((assess_feature(f, scope, profile, playbooks, provisional) for f in candidates), key=_sort_key)
    summary = summarize(features, provisional)
    if scope_assumed:
        # A project-level effort total built on a scope we assumed (every module) is not a plan:
        # it came out as "118–294 days" for a project that had said nothing about its scope.
        summary["effort"] = None
        summary["effort_note"] = "Not estimated: no modules are in scope for this project."
    return {
        "release": {"code": meta["release"], "label": meta.get("label") or f"Oracle {meta['release']}", "status": meta.get("status", "published"),
                    "source": meta.get("source", "")},
        "scope_modules": scope, "scope_assumed": scope_assumed, "has_profile": bool(profile),
        "features": features, "summary": summary,
        "actions": build_actions(features, provisional),
        "facets": _facets(features, playbooks),
    }


# ── summary, actions, filters ────────────────────────────────────────────────

def summarize(features: List[dict], provisional: bool = False) -> dict:
    """Every dashboard number. Computed from ``features`` only."""
    rel = {k: 0 for k in RELEVANCE_ORDER}
    impact = {"Low": 0, "Medium": 0, "High": 0}
    recs = {k: 0 for k in RECOMMENDATIONS}
    by_module: Dict[str, Dict[str, int]] = {}
    lo = hi = 0.0
    for f in features:
        rel[f["relevance"]] += 1
        recs[f["recommendation"]] += 1
        mod = by_module.setdefault(f["module"], {k: 0 for k in RELEVANCE_ORDER})
        mod[f["relevance"]] += 1
        if f["impact"]:
            impact[f["impact"]] += 1
        if f["effort"] and f["recommendation"] != "No Action":
            lo += f["effort"]["low"]
            hi += f["effort"]["high"]
    effort_days = round((lo + hi) / 2.0)
    return {
        "total_features": len(features),
        "relevance_counts": rel,
        "relevant_to_project": rel[RELEVANT] + rel[REVIEW_REQUIRED],
        "potentially_relevant": rel[POTENTIALLY_RELEVANT],
        "recommended_for_review": recs["Review First"],
        "high_impact": impact["High"],
        "impact_counts": impact,
        "recommendation_counts": recs,
        "needs_attention": sum(1 for f in features if f["priority"] == "attention"),
        "by_module": by_module,
        "effort": None if (provisional or hi <= 0) else {"low": round(lo), "high": round(hi), "days": effort_days,
                                                          "display": format_days(round(lo), round(hi))},
        "provisional": provisional,
    }


def _facets(features: List[dict], playbooks: dict) -> dict:
    return {
        "modules": sorted({f["module"] for f in features}),
        "areas": sorted({f["area"] for f in features}),
        "effort_bands": [b for b in EFFORT_BANDS if any(f["effort_band"] == b for f in features)],
    }


def _as_list(v):
    if v is None:
        return None
    return list(v) if isinstance(v, (list, tuple, set)) else [v]


def matches(feature: dict, criteria: dict) -> bool:
    """One criteria schema, shared with the page: relevance, module, area, impact,
    effort_band, recommendation, priority, flag (each a value or list) and query."""
    for field, key in (("relevance", "relevance"), ("module", "module"), ("area", "area"), ("impact", "impact"),
                       ("effort_band", "effort_band"), ("recommendation", "recommendation"), ("priority", "priority")):
        wanted = _as_list(criteria.get(field))
        if wanted and feature.get(key) not in wanted:
            return False
    flags = _as_list(criteria.get("flag"))
    if flags and not any(fl in feature["flags"] for fl in flags):
        return False
    q = (criteria.get("query") or "").strip().lower()
    if q:
        hay = " ".join(str(feature.get(k) or "") for k in ("name", "module", "area", "description", "relevance_reason")).lower()
        if q not in hay:
            return False
    return True


def filter_features(features: List[dict], criteria: Optional[dict] = None) -> List[dict]:
    criteria = criteria or {}
    return [f for f in features if matches(f, criteria)]


def build_actions(features: List[dict], provisional: bool = False) -> List[dict]:
    """The "what should we do" list. Each action carries the filter that lists its features."""
    if provisional:
        return []
    live = sorted(ACTIONABLE)
    specs = [
        ("review-high-impact", "issue", {"impact": ["High"], "relevance": live}, "Review high-impact {w}"),
        ("assess-overlap", "review", {"flag": ["overlap"], "relevance": live}, "Assess {w} overlapping existing configuration"),
        ("confirm-relevance", "expected", {"relevance": [POTENTIALLY_RELEVANT]}, "Confirm potentially relevant {w} against process mapping"),
        ("validate-config", "neutral", {"flag": ["config_change"]}, "Validate configuration changes for {w}"),
        ("regression", "neutral", {"flag": ["regression_required"]}, "Prepare regression testing for {w}"),
        ("already-covered", "aligned", {"flag": ["already_covered"]}, "Confirm {w} {be} already covered"),
    ]
    out = []
    for aid, tone, crit, template in specs:
        n = len(filter_features(features, crit))
        if not n:
            continue
        out.append({"id": aid, "count": n, "tone": tone, "filter": crit,
                    "label": template.format(n=n, w="feature" if n == 1 else "features", be="is" if n == 1 else "are")})
    return out
