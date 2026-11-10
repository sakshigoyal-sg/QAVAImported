"""Configuration Review: deterministic comparison of business units against a
reference business unit.

The principle is *different does not mean wrong*. A plain value diff would
flag Germany VAT against US sales tax as a defect. Instead every
(configuration item, business unit) pair is classified through an explicit
precedence of explanations, and each finding carries the rule that produced it:

    missing / unknown evidence
      -> approved exception              (EXPECTED_DIFFERENCE, "Approved Exception")
      -> country rule                    (EXPECTED_DIFFERENCE / CONFIGURED_CORRECTLY /
                                          a violation, "Country Rule")
      -> equals the reference value      (MATCH)
      -> global business rule            (POTENTIAL_ISSUE for a control,
                                          REVIEW_RECOMMENDED for a standard)
      -> nothing explains the difference (REVIEW_RECOMMENDED, "Reference Configuration")

No LLM, no ML, no I/O beyond reading the project's dataset file. Everything the
dashboard shows (counts, comparison table, findings, action centre, export) is
derived from the one ``analyze()`` result, so there is a single source of truth.

Datasets are project-scoped files: ``data/configuration_review/project_{id}.json``.
A project with no file has no Configuration Review. A file is served only to
the project it is bound to (``_meta.binding``, see dataset_belongs_to), never
to whichever project later reuses the numeric id.
"""
from __future__ import annotations

import json
import logging
import math
import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "configuration_review"

MATCH = "MATCH"
EXPECTED_DIFFERENCE = "EXPECTED_DIFFERENCE"
CONFIGURED_CORRECTLY = "CONFIGURED_CORRECTLY"
REVIEW_RECOMMENDED = "REVIEW_RECOMMENDED"
POTENTIAL_ISSUE = "POTENTIAL_ISSUE"
MISSING = "MISSING"
UNKNOWN = "UNKNOWN"

STATUSES = (MATCH, EXPECTED_DIFFERENCE, CONFIGURED_CORRECTLY, REVIEW_RECOMMENDED,
            POTENTIAL_ISSUE, MISSING, UNKNOWN)
ALIGNED_STATUSES = (MATCH, CONFIGURED_CORRECTLY)
# Most urgent first: drives result ordering and a business unit's overall status.
_SEVERITY_ORDER = {POTENTIAL_ISSUE: 0, MISSING: 1, REVIEW_RECOMMENDED: 2, UNKNOWN: 3,
                   EXPECTED_DIFFERENCE: 4, CONFIGURED_CORRECTLY: 5, MATCH: 6}

SOURCE_REFERENCE = "Reference Configuration"
SOURCE_COUNTRY = "Country Rule"
SOURCE_BUSINESS = "Business Rule"
SOURCE_EXCEPTION = "Approved Exception"

_ACTION_DEFAULTS = {
    POTENTIAL_ISSUE: "Review this configuration and confirm whether the deviation is intentional.",
    REVIEW_RECOMMENDED: "Confirm whether this difference is an approved business exception.",
    MISSING: "Review the setup for this business unit and add the missing configuration.",
    UNKNOWN: "Provide the current value so this item can be reviewed.",
}


class ReviewError(ValueError):
    """Bad request or dataset. Messages are safe to show to the user."""


# ── dataset ──────────────────────────────────────────────────────────────────

def dataset_path(project_id: int) -> Path:
    # int() keeps the filename a plain number; nothing user-controlled reaches the path.
    return DATA_DIR / f"project_{int(project_id)}.json"


def has_dataset(project_id: int) -> bool:
    return dataset_path(project_id).is_file()


_ALIAS_PATH = DATA_DIR / "_project_aliases.json"


def _load_aliases() -> Dict[str, int]:
    if not _ALIAS_PATH.is_file():
        return {}
    try:
        return json.loads(_ALIAS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ── dataset ownership binding (PRIV-016, 2026-11-08) ─────────────────────────
#
# A dataset file is named after a numeric autoincrement project id, and ids are
# reused (a re-import, a restored or rebuilt DB). Before this binding, any
# project that happened to get id N saw project_N.json — another customer's
# configuration. A dataset is now served only to the project it belongs to:
#
#   _meta.binding.instances   [{"project_id": N, "created_at": <epoch>}, ...]
#       The strong check. (id, created_at) together are immutable for a
#       copilot_projects row: created_at is set once at INSERT and never
#       updated, so a reused id has a different created_at. Recorded per
#       environment by bind_dataset_instance().
#   _meta.binding.project_name
#       The portable check, for environments with no instance record (the same
#       committed demo dataset is id 685 in one environment and id 2 in
#       another). Exact match against copilot_projects.name.
#
# Legacy files with no binding fall back to the project name _project_aliases.json
# records for that dataset id; a dataset with neither is refused (fail closed).

_CREATED_AT_TOLERANCE = 1e-3  # seconds; REAL round-tripping through JSON/Postgres


def _dataset_meta(dataset_id: int) -> Optional[dict]:
    path = dataset_path(dataset_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # load_project_dataset reports the read error properly later
    meta = data.get("_meta") if isinstance(data, dict) else None
    return meta if isinstance(meta, dict) else {}


def _expected_binding(dataset_id: int, meta: dict) -> dict:
    binding = meta.get("binding") if isinstance(meta.get("binding"), dict) else {}
    name = binding.get("project_name")
    if not name:
        # Legacy (pre-binding) dataset: the alias file is the only record of
        # which project the file was exported for.
        for alias_name, alias_id in _load_aliases().items():
            if alias_name != "_meta" and isinstance(alias_id, int) and alias_id == int(dataset_id):
                name = alias_name
                break
    instances = [i for i in (binding.get("instances") or [])
                 if isinstance(i, dict) and "project_id" in i]
    return {"project_name": name or "", "instances": instances}


def dataset_belongs_to(dataset_id: int, project_id: int, project_name: str = "",
                       project_created_at: Optional[float] = None) -> bool:
    """True only when dataset ``project_{dataset_id}.json`` is bound to this
    project. See the binding notes above for the rules."""
    meta = _dataset_meta(dataset_id)
    if meta is None:
        # Unreadable file: let the caller hit load_project_dataset's error path
        # (a 500 with a logged reason) only for the project whose id it carries.
        return int(dataset_id) == int(project_id)
    expected = _expected_binding(dataset_id, meta)
    for inst in expected["instances"]:
        try:
            same_id = int(inst["project_id"]) == int(project_id)
        except (TypeError, ValueError):
            continue
        if not same_id:
            continue
        recorded = inst.get("created_at")
        if recorded is None or project_created_at is None:
            break  # can't decide on the instance; fall through to the name check
        try:
            if abs(float(recorded) - float(project_created_at)) <= _CREATED_AT_TOLERANCE:
                return True  # same row (renames are fine)
        except (TypeError, ValueError):
            break
        logger.warning("Configuration dataset project_%s.json refused for project %s: "
                       "id reused (created_at differs from the bound project)", dataset_id, project_id)
        return False
    if not expected["project_name"]:
        logger.warning("Configuration dataset project_%s.json has no ownership binding; refusing "
                       "(run bind_dataset_instance or add _meta.binding.project_name)", dataset_id)
        return False
    if expected["project_name"] != (project_name or ""):
        logger.warning("Configuration dataset project_%s.json refused for project %s: bound to a "
                       "different project", dataset_id, project_id)
        return False
    return True


def resolve_dataset_id(project_id: int, project_name: str = "",
                       project_created_at: Optional[float] = None) -> Optional[int]:
    """The numeric id whose project_{id}.json actually holds this project's
    Configuration Review dataset. Tries the project's own id first (the
    normal, portable case) and only consults _project_aliases.json (a
    name -> dataset-id map) when that direct file is missing or belongs to
    someone else — needed because autoincrement project ids are assigned per
    environment, not carried over with the data export: the same demo project
    can be id 685 in one environment and id 2 in another, while the dataset
    file committed to git is only ever named after one of them.

    Either way the file must be bound to this project (dataset_belongs_to);
    a reused id never sees the previous owner's dataset. Pass
    ``project_created_at`` (copilot_projects.created_at) to get the strong
    (id, created_at) check where an instance binding exists.
    """
    if has_dataset(project_id) and dataset_belongs_to(project_id, project_id, project_name,
                                                      project_created_at):
        return project_id
    if not project_name:
        return None
    alias_id = _load_aliases().get(project_name)
    if (isinstance(alias_id, int) and alias_id != int(project_id) and has_dataset(alias_id)
            and dataset_belongs_to(alias_id, project_id, project_name, project_created_at)):
        return int(alias_id)
    return None


def bind_dataset_instance(dataset_id: int, project_id: int, project_name: str,
                          project_created_at: float, dry_run: bool = True) -> dict:
    """Non-destructive metadata migration: record that ``project_{dataset_id}.json``
    belongs to the copilot_projects row (project_id, project_created_at) in this
    environment. Only adds ``_meta.binding`` keys — every other byte of meaning
    in the file is kept. Refuses when the file is already bound to a different
    project name (that would be re-pointing someone's data, not migrating it).
    Returns what it did / would do."""
    path = dataset_path(dataset_id)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ReviewError("Configuration dataset is malformed.")
    meta = data.setdefault("_meta", {})
    binding = meta.setdefault("binding", {})
    bound_name = binding.get("project_name") or _expected_binding(dataset_id, meta)["project_name"]
    if bound_name and bound_name != project_name:
        return {"changed": False, "refused": True,
                "reason": "dataset is bound to a different project name"}
    instances = binding.setdefault("instances", [])
    for inst in instances:
        if isinstance(inst, dict) and inst.get("project_id") == int(project_id):
            if inst.get("created_at") is not None and \
                    abs(float(inst["created_at"]) - float(project_created_at)) > _CREATED_AT_TOLERANCE:
                return {"changed": False, "refused": True,
                        "reason": "an instance with this id but a different created_at is already bound"}
            return {"changed": False, "refused": False, "reason": "already bound"}
    binding["project_name"] = project_name
    instances.append({"project_id": int(project_id), "created_at": float(project_created_at)})
    if dry_run:
        return {"changed": True, "refused": False, "dry_run": True}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    return {"changed": True, "refused": False, "dry_run": False}


def load_project_dataset(project_id: int) -> Optional[dict]:
    path = dataset_path(project_id)
    if not path.is_file():
        return None
    try:
        dataset = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        # The detail (a server file path, a JSON position) is for the log, not the response.
        logger.error("Configuration dataset %s could not be read: %s", path.name, exc)
        raise ReviewError("Configuration dataset could not be read. Check the server log.") from exc
    validate_dataset(dataset)
    return dataset


def validate_dataset(dataset: Any) -> None:
    if not isinstance(dataset, dict):
        raise ReviewError("Configuration dataset is malformed.")
    bus = dataset.get("business_units")
    if not isinstance(bus, list) or not bus or not all(isinstance(b, dict) for b in bus):
        raise ReviewError("Configuration dataset has no business units.")
    codes = [b.get("code") for b in bus]
    if any(not c for c in codes) or len(set(codes)) != len(codes):
        raise ReviewError("Business unit codes must be present and unique.")
    if dataset.get("reference_bu") not in codes:
        raise ReviewError("The dataset's default reference business unit is not in its business unit list.")
    items = dataset.get("items")
    if not isinstance(items, list) or not items:
        raise ReviewError("Configuration dataset has no configuration items.")
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise ReviewError("A configuration item is malformed.")
        for field in ("id", "category", "name", "reference_value"):
            if not item.get(field):
                raise ReviewError(f"A configuration item is missing '{field}'.")
        if item["id"] in seen:
            raise ReviewError(f"Duplicate configuration item id '{item['id']}'.")
        seen.add(item["id"])
        _validate_item_rules(item)


def _validate_item_rules(item: dict) -> None:
    """A malformed rule must fail loudly at load time. At run time it would
    otherwise be read as "no rule" (a missed finding) or crash a request."""
    iid = item["id"]
    if not isinstance(item.get("bu_values") or {}, dict):
        raise ReviewError(f"Item '{iid}': bu_values must be an object.")
    applies = item.get("applies_to_countries")
    if applies is not None and (not isinstance(applies, list) or not all(isinstance(c, str) for c in applies)):
        raise ReviewError(f"Item '{iid}': applies_to_countries must be a list of country codes.")
    rules = item.get("country_rules") or {}
    if not isinstance(rules, dict):
        raise ReviewError(f"Item '{iid}': country_rules must be an object.")
    for country, rule in rules.items():
        expected = rule.get("expected") if isinstance(rule, dict) else None
        if not isinstance(expected, list) or not expected or not all(isinstance(v, (str, int, float)) for v in expected):
            raise ReviewError(f"Item '{iid}': the {country} country rule needs a non-empty 'expected' list.")
        for key in ("status", "on_violation"):
            if rule.get(key) is not None and rule[key] not in STATUSES:
                raise ReviewError(f"Item '{iid}': the {country} country rule has an unknown {key} '{rule[key]}'.")
    business_rule = item.get("business_rule")
    if business_rule is not None:
        if not isinstance(business_rule, dict) or not business_rule.get("id") or not business_rule.get("text"):
            raise ReviewError(f"Item '{iid}': business_rule needs an id and text.")
        if business_rule.get("enforcement", "standard") not in ("standard", "control"):
            raise ReviewError(f"Item '{iid}': business_rule enforcement must be 'standard' or 'control'.")
    exceptions = item.get("approved_exceptions") or []
    if not isinstance(exceptions, list):
        raise ReviewError(f"Item '{iid}': approved_exceptions must be a list.")
    for exc in exceptions:
        if not isinstance(exc, dict) or not exc.get("bu") or exc.get("value") is None:
            raise ReviewError(f"Item '{iid}': every approved exception needs a business unit and a value.")
        if exc.get("expires_on") and _parse_date(exc["expires_on"]) is None:
            raise ReviewError(f"Item '{iid}': approved exception {exc.get('id', '')} has an unreadable expires_on date.")


def _parse_date(value: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except (TypeError, ValueError):
        return None


def dataset_overview(dataset: dict) -> dict:
    """What the selection screen needs: business units and the review's scope."""
    items = dataset["items"]
    categories: Dict[str, int] = {}
    for item in items:
        categories[item["category"]] = categories.get(item["category"], 0) + 1
    return {
        "reference_bu": dataset["reference_bu"],
        "business_units": [_bu_public(b) for b in dataset["business_units"]],
        "item_count": len(items),
        "categories": [{"name": k, "count": v} for k, v in categories.items()],
        "country_profiles": dataset.get("country_profiles", {}),
    }


def _bu_public(bu: dict) -> dict:
    return {k: bu.get(k) for k in ("code", "name", "country", "country_name", "currency")}


# ── classification ───────────────────────────────────────────────────────────

def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().lower()


def _blank(value: Any) -> bool:
    return value is None or str(value).strip() == ""


def _display(value: Any) -> str:
    return "Not configured" if _blank(value) else str(value)


def _sentence(text: Any) -> str:
    """``text`` ending in a full stop, so rule text and a following sentence never run together."""
    s = str(text or "").strip()
    return s if not s or s[-1] in ".!?" else s + "."


_THOUSANDS_RE = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")
_LEADING_ZERO_RE = re.compile(r"^[+-]?0\d")


def _as_number(value: Any) -> Optional[float]:
    """A plain number, or None. A value with a leading zero (``007``) is an
    identifier, not a number, and ``1,5`` is not read as fifteen."""
    s = str(value).strip()
    if _THOUSANDS_RE.match(s):
        s = s.replace(",", "")
    if _LEADING_ZERO_RE.match(s):
        return None
    try:
        f = float(s)
    except ValueError:
        return None
    return f if math.isfinite(f) else None


def _same(a: Any, b: Any) -> bool:
    """Equality for configuration values: case/space-insensitive text, and numbers
    compare as numbers (``30`` equals ``30.0``). Nothing fuzzier - a near miss is a difference."""
    if _norm(a) == _norm(b):
        return True
    na, nb = _as_number(a), _as_number(b)
    return na is not None and nb is not None and na == nb


def _finding(item: dict, bu: dict, current: Any, expected: Any, status: str,
             reason: str, source: str, rule_id: str, rule_text: str) -> dict:
    action = item.get("recommended_action") or _ACTION_DEFAULTS.get(status, "")
    if status in (MATCH, EXPECTED_DIFFERENCE, CONFIGURED_CORRECTLY):
        action = ""
    if item.get("_baseline_note") and status not in (MATCH,):
        reason = f"{reason} {item['_baseline_note']}"
    return {
        "id": f"{item['id']}:{bu['code']}",
        "item_id": item["id"],
        "category": item["category"],
        "name": item["name"],
        "bu": bu["code"],
        "bu_name": bu.get("name", ""),
        "country": bu.get("country_name") or bu.get("country", ""),
        "reference_value": item["reference_value"],
        "current_value": _display(current),
        "expected_value": _display(expected),
        "status": status,
        "reason": reason,
        "rule_source": source,
        "rule_id": rule_id,
        "rule_text": rule_text,
        "why_it_matters": item.get("why_it_matters", ""),
        "recommended_action": action,
    }


def classify(item: dict, bu: dict, reference_bu: str, today: Optional[date] = None) -> Optional[dict]:
    """Classify one item for one business unit. None when the item does not apply.

    ``today`` only matters for approved exceptions that carry an ``expires_on``
    date: an expired exception no longer explains a difference."""
    applies = item.get("applies_to_countries")
    if applies and bu.get("country") not in applies:
        return None
    today = today or date.today()

    values = item.get("bu_values") or {}
    reference = item["reference_value"]
    country = bu.get("country")
    bu_label = f"{bu['code']} ({bu.get('country_name') or country})"

    # 1. Evidence. A key that is absent means we were never given the value; an
    # explicit blank means the configuration is there to be set and is empty.
    if bu["code"] not in values:
        found = _finding(item, bu, None, reference, UNKNOWN,
                        f"No current value is available for {item['name']} in {bu['code']}, "
                        "so it cannot be assessed.",
                        SOURCE_REFERENCE, f"REF-{item['id']}", "A value is needed to compare against the reference.")
        found["current_value"] = "Not provided"
        return found
    current = values[bu["code"]]
    if _blank(current):
        want = item.get("required", True)
        rule = (item.get("business_rule") or {}).get("text") or "A value is required for this configuration."
        return _finding(item, bu, current, reference, MISSING if want else UNKNOWN,
                        f"{item['name']} has no value in {bu['code']}.",
                        SOURCE_BUSINESS if item.get("business_rule") else SOURCE_REFERENCE,
                        (item.get("business_rule") or {}).get("id", f"REF-{item['id']}"), rule)

    # 2. Approved exception for exactly this business unit and value.
    exception_note = ""
    for exc in item.get("approved_exceptions") or []:
        if exc.get("bu") != bu["code"]:
            continue
        expires = _parse_date(exc.get("expires_on")) if exc.get("expires_on") else None
        if expires is not None and expires < today:
            exception_note = (f" Approved exception {exc.get('id', '')} expired on {expires.isoformat()}, "
                              "so it no longer explains this value.").replace("  ", " ")
            continue
        if _same(exc.get("value"), current):
            who = f" Approved by {exc['approved_by']}" if exc.get("approved_by") else " Approved"
            when = f" on {exc['approved_on']}" if exc.get("approved_on") else ""
            return _finding(item, bu, current, exc.get("value"), EXPECTED_DIFFERENCE,
                            f"{exc.get('reason', 'An approved exception covers this value.')}{who}{when}.",
                            SOURCE_EXCEPTION, exc.get("id", "EXC"),
                            f"Approved exception {exc.get('id', '')} covers {bu['code']} at {exc.get('value')}.".replace("  ", " "))
        exception_note = (f" Approved exception {exc.get('id', '')} covers {exc.get('value')}, "
                          "which no longer matches the current value.")

    # 3. Country rule.
    crule = (item.get("country_rules") or {}).get(country)
    if crule:
        expected = crule.get("expected") or []
        if isinstance(expected, (str, int, float)):
            expected = [expected]   # a bare value is one expected value, never a list of characters
        expected = [str(v) for v in expected]
        rule_id = f"CR-{country}-{item['id']}"
        if any(_same(current, v) for v in expected):
            if _same(current, reference):
                return _finding(item, bu, current, reference, MATCH,
                                "Matches the reference configuration.", SOURCE_REFERENCE,
                                f"REF-{item['id']}", "Value equals the reference configuration.")
            status = crule.get("status", EXPECTED_DIFFERENCE)
            return _finding(item, bu, current, " / ".join(expected), status,
                            crule.get("reason", "Consistent with the business unit's country."),
                            SOURCE_COUNTRY, rule_id,
                            crule.get("reason", "Country-specific configuration."))
        violation = crule.get("on_violation", REVIEW_RECOMMENDED)
        return _finding(item, bu, current, " / ".join(expected), violation,
                        f"{bu_label} is expected to use {' / '.join(expected)} for {item['name']}, "
                        f"but it is set to {current}.{exception_note}",
                        SOURCE_COUNTRY, rule_id, crule.get("reason", "Country-specific configuration."))

    # 4. Equals the reference.
    rule = item.get("business_rule") or {}
    if _same(current, reference):
        return _finding(item, bu, current, reference, MATCH, "Matches the reference configuration.",
                        SOURCE_BUSINESS if rule else SOURCE_REFERENCE,
                        rule.get("id", f"REF-{item['id']}"),
                        rule.get("text", "Value equals the reference configuration."))

    # 5. Differs, with a global business rule behind the reference value.
    if rule:
        if rule.get("enforcement", "standard") == "control":
            return _finding(item, bu, current, reference, POTENTIAL_ISSUE,
                            f"{_sentence(rule['text'])} {bu['code']} is set to {current}, the reference is {reference}.{exception_note}",
                            SOURCE_BUSINESS, rule["id"], rule["text"])
        return _finding(item, bu, current, reference, REVIEW_RECOMMENDED,
                        f"{item['name']} is {current} where the reference is {reference}, "
                        f"and no country-specific rule explains the difference.{exception_note}",
                        SOURCE_BUSINESS, rule["id"], rule["text"])

    # 6. Differs and nothing explains it.
    return _finding(item, bu, current, reference, REVIEW_RECOMMENDED,
                    f"{item['name']} is {current} where the reference is {reference}, "
                    f"and no country rule or approved exception explains the difference.{exception_note}",
                    SOURCE_REFERENCE, f"REF-{item['id']}", "Compared against the reference configuration.")


# ── analysis ─────────────────────────────────────────────────────────────────

def analyze(dataset: dict, reference_bu: Optional[str] = None,
            compare_bus: Optional[List[str]] = None) -> dict:
    validate_dataset(dataset)
    by_code = {b["code"]: b for b in dataset["business_units"]}
    reference_bu = reference_bu or dataset["reference_bu"]
    if reference_bu not in by_code:
        raise ReviewError(f"'{reference_bu}' is not a business unit in this review.")
    if not compare_bus:
        raise ReviewError("Select at least one business unit to compare against the reference.")
    compare_bus = list(dict.fromkeys(compare_bus))  # de-dupe, keep order
    unknown = [c for c in compare_bus if c not in by_code]
    if unknown:
        raise ReviewError(f"Unknown business unit: {', '.join(unknown)}.")
    if reference_bu in compare_bus:
        raise ReviewError("The reference business unit cannot be compared against itself.")

    # The reference configuration is only the baseline when its own value is the
    # one stated on the item; make a different reference BU the baseline.
    items = dataset["items"]
    if reference_bu != dataset["reference_bu"]:
        items = _rebase_items(items, reference_bu)

    results = []
    for code in compare_bus:
        for item in items:
            finding = classify(item, by_code[code], reference_bu)
            if finding:
                results.append(finding)
    if not results:
        raise ReviewError("No configuration items apply to the selected business units.")
    bu_order = {c: i for i, c in enumerate(compare_bus)}
    results.sort(key=lambda r: (_SEVERITY_ORDER[r["status"]], bu_order[r["bu"]], r["category"], r["name"]))

    return {
        "reference": _bu_public(by_code[reference_bu]),
        "compared": [_bu_public(by_code[c]) for c in compare_bus],
        "results": results,
        "summary": summarize(results, dataset, reference_bu, compare_bus, items),
    }


def _rebase_items(items: List[dict], reference_bu: str) -> List[dict]:
    """Make ``reference_bu``'s own value the baseline of every item it has a value for.

    Where the chosen reference has no value for an item the dataset's default
    reference value is kept, and each finding for that item says so - the report
    must not silently mix two baselines under one "reference" label."""
    rebased = []
    for item in items:
        values = item.get("bu_values") or {}
        if reference_bu in values and not _blank(values[reference_bu]):
            item = {**item, "reference_value": values[reference_bu]}
        else:
            item = {**item, "_baseline_note": (f"{reference_bu} has no value for this item, so the dataset's "
                                                f"default reference value ({item['reference_value']}) was used.")}
        rebased.append(item)
    return rebased


NOT_ASSESSED = "Not assessed"


def bu_overall_status(counts: Dict[str, int]) -> str:
    if not sum(counts.values()):
        return NOT_ASSESSED   # no check applied to this business unit - not "Aligned"
    if counts.get(POTENTIAL_ISSUE) or counts.get(MISSING):
        return "Issue"
    if counts.get(REVIEW_RECOMMENDED) or counts.get(UNKNOWN):
        return "Review"
    return "Aligned"


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def summarize(results: List[dict], dataset: dict, reference_bu: str,
              compare_bus: List[str], items: Optional[List[dict]] = None) -> dict:
    """Every number the UI shows. Computed from ``results`` only."""
    by_code = {b["code"]: b for b in dataset["business_units"]}
    counts = {s: 0 for s in STATUSES}
    for r in results:
        counts[r["status"]] += 1

    per_bu = []
    for code in compare_bus:
        bu_counts = {s: 0 for s in STATUSES}
        for r in results:
            if r["bu"] == code:
                bu_counts[r["status"]] += 1
        per_bu.append({**_bu_public(by_code[code]), "counts": bu_counts,
                       "checks": sum(bu_counts.values()), "overall": bu_overall_status(bu_counts)})

    per_category: Dict[str, Dict[str, int]] = {}
    for r in results:
        cat = per_category.setdefault(r["category"], {s: 0 for s in STATUSES})
        cat[r["status"]] += 1

    items = items if items is not None else dataset["items"]
    item_ids = {r["item_id"] for r in results}
    aligned = sum(counts[s] for s in ALIGNED_STATUSES)
    incomplete = counts[MISSING] + counts[UNKNOWN]
    issues, review, expected = counts[POTENTIAL_ISSUE], counts[REVIEW_RECOMMENDED], counts[EXPECTED_DIFFERENCE]

    headline = []
    if issues:
        headline.append({"tone": "issue", "text": f"{issues} potential {_plural(issues, 'issue requires', 'issues require')} attention"})
    if incomplete:
        headline.append({"tone": "missing", "text": f"{incomplete} {_plural(incomplete, 'item is', 'items are')} missing or incomplete"})
    if review:
        headline.append({"tone": "review", "text": f"{review} {_plural(review, 'item needs', 'items need')} review"})
    if expected:
        headline.append({"tone": "expected", "text": f"{expected} {_plural(expected, 'difference is', 'differences are')} expected"})
    unassessed = [b["code"] for b in per_bu if b["overall"] == NOT_ASSESSED]
    if unassessed:
        headline.append({"tone": "review", "text": f"No configuration check applied to {', '.join(unassessed)}"})
    if not (issues or incomplete or review or unassessed):
        headline.insert(0, {"tone": "aligned", "text": "No issues or items needing review were found"})

    comparison = _comparison_table(results, dataset, reference_bu, compare_bus)

    return {
        "checks_reviewed": len(results),
        "items_reviewed": len(item_ids),
        "business_units_compared": len(compare_bus),
        "counts": counts,
        "aligned": aligned,
        "expected_differences": expected,
        "review_recommended": review,
        "potential_issues": issues,
        "missing_or_incomplete": incomplete,
        "headline": headline,
        "per_bu": per_bu,
        "per_category": per_category,
        "comparison": comparison,
        "action_center": _action_center(counts),
    }


def _comparison_table(results: List[dict], dataset: dict, reference_bu: str, compare_bus: List[str]) -> dict:
    columns = dataset.get("comparison_columns") or []
    by_key = {(r["item_id"], r["bu"]): r for r in results}
    items_by_id = {i["id"]: i for i in dataset["items"]}
    ref = next(b for b in dataset["business_units"] if b["code"] == reference_bu)

    def cell(item_id: str, code: str) -> dict:
        found = by_key.get((item_id, code))
        if found:
            return {"value": found["current_value"], "status": found["status"], "finding_id": found["id"]}
        item = items_by_id.get(item_id)
        raw = ((item or {}).get("bu_values") or {}).get(code)
        return {"value": _display(raw) if code in ((item or {}).get("bu_values") or {}) else "Not applicable",
                "status": None, "finding_id": None}

    rows = [{**_bu_public(ref), "is_reference": True, "overall": "Reference",
             "cells": [cell(c["item_id"], reference_bu) for c in columns]}]
    overall = {b["code"]: b["overall"] for b in summarize_overall(results, compare_bus)}
    by_code = {b["code"]: b for b in dataset["business_units"]}
    for code in compare_bus:
        rows.append({**_bu_public(by_code[code]), "is_reference": False, "overall": overall[code],
                     "cells": [cell(c["item_id"], code) for c in columns]})
    return {"columns": [{"item_id": c["item_id"], "label": c["label"]} for c in columns], "rows": rows}


def summarize_overall(results: List[dict], compare_bus: List[str]) -> List[dict]:
    out = []
    for code in compare_bus:
        counts: Dict[str, int] = {}
        for r in results:
            if r["bu"] == code:
                counts[r["status"]] = counts.get(r["status"], 0) + 1
        out.append({"code": code, "overall": bu_overall_status(counts)})
    return out


def _action_center(counts: Dict[str, int]) -> List[dict]:
    """Each action carries the status filter that lists the items behind it."""
    actions = [
        {"key": "issues", "label": "Review potential issues", "count": counts[POTENTIAL_ISSUE],
         "filter": POTENTIAL_ISSUE, "tone": "issue"},
        {"key": "review", "label": "Confirm configuration differences", "count": counts[REVIEW_RECOMMENDED],
         "filter": REVIEW_RECOMMENDED, "tone": "review"},
        {"key": "missing", "label": "Review missing configuration", "count": counts[MISSING] + counts[UNKNOWN],
         "filter": "INCOMPLETE", "tone": "missing"},
        {"key": "expected", "label": "Confirm country-specific differences", "count": counts[EXPECTED_DIFFERENCE],
         "filter": EXPECTED_DIFFERENCE, "tone": "expected"},
    ]
    return [a for a in actions if a["count"]]


# ── export ───────────────────────────────────────────────────────────────────

_STATUS_LABEL = {
    MATCH: "Match", EXPECTED_DIFFERENCE: "Expected difference", CONFIGURED_CORRECTLY: "Configured correctly",
    REVIEW_RECOMMENDED: "Review recommended", POTENTIAL_ISSUE: "Potential issue", MISSING: "Missing", UNKNOWN: "Unknown",
}


def status_label(status: str) -> str:
    return _STATUS_LABEL.get(status, status)


def build_report_xlsx(review: dict, project_name: str = "") -> bytes:
    """A plain three-sheet workbook of the same result the dashboard shows."""
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from core.excel_safety import harden_workbook
    from core.export_helpers import apply_print_setup, clean_cell

    summary = review["summary"]
    wb = Workbook()
    head_fill = PatternFill("solid", fgColor="2F2F39")
    head_font = Font(bold=True, color="FFFFFF")

    def write_table(ws, header, rows, widths):
        ws.append(header)
        for c in ws[ws.max_row]:
            c.fill, c.font = head_fill, head_font
            c.alignment = Alignment(vertical="center", wrap_text=True)
        for row in rows:
            ws.append([clean_cell(v) for v in row])
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(vertical="top", wrap_text=True)
        ws.freeze_panes = "A2"
        apply_print_setup(ws, header_rows=1)

    ws = wb.active
    ws.title = "Summary"
    ref = review["reference"]
    ws.append(["Configuration Review"])
    ws["A1"].font = Font(bold=True, size=14)
    if project_name:
        ws.append(["Project", clean_cell(project_name)])
    ws.append(["Reference", clean_cell(f"{ref['code']} - {ref['name']}")])
    ws.append(["Compared", clean_cell(", ".join(c["code"] for c in review["compared"]))])
    ws.append([])
    ws.append(["Configuration checks reviewed", summary["checks_reviewed"]])
    ws.append(["Aligned", summary["aligned"]])
    ws.append(["Expected differences", summary["expected_differences"]])
    ws.append(["Review recommended", summary["review_recommended"]])
    ws.append(["Potential issues", summary["potential_issues"]])
    ws.append(["Missing / incomplete", summary["missing_or_incomplete"]])
    ws.append([])
    ws.append(["Business unit", "Country", "Checks", "Aligned", "Expected", "Review", "Issues", "Missing / incomplete", "Overall"])
    for c in ws[ws.max_row]:
        c.fill, c.font = head_fill, head_font
    for b in summary["per_bu"]:
        k = b["counts"]
        ws.append([b["code"], clean_cell(b["country_name"]), b["checks"], k[MATCH] + k[CONFIGURED_CORRECTLY],
                   k[EXPECTED_DIFFERENCE], k[REVIEW_RECOMMENDED], k[POTENTIAL_ISSUE], k[MISSING] + k[UNKNOWN], b["overall"]])
    ws.column_dimensions["A"].width = 34
    for col in "BCDEFGHI":
        ws.column_dimensions[col].width = 16
    ws.append([])
    ws.append(["How to read this"])
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    for text in (
        "Different does not mean wrong: each difference is classified by the rule that explains it.",
        "Approved exception / Country rule / Business rule / Reference configuration - the Source column names the rule behind each finding.",
        "Potential issue: breaks a control. Review recommended: differs and nothing explains it. Missing / incomplete: no value to assess.",
        "Expected difference and Configured correctly are explained and need no action; Match equals the reference.",
    ):
        ws.append([text])

    write_table(
        wb.create_sheet("Findings"),
        ["Business unit", "Category", "Configuration", "Status", "Current value", "Reference value",
         "Expected value", "Reason", "Why it matters", "Source", "Rule", "Recommended action"],
        [[r["bu"], r["category"], r["name"], status_label(r["status"]), r["current_value"], r["reference_value"],
          r["expected_value"], r["reason"], r.get("why_it_matters", ""), r["rule_source"], r["rule_id"],
          r["recommended_action"]]
         for r in review["results"]],
        [14, 16, 26, 22, 24, 24, 24, 60, 44, 22, 18, 50],
    )

    table = summary["comparison"]
    write_table(
        wb.create_sheet("Business unit comparison"),
        ["Business unit", "Country", "Currency"] + [c["label"] for c in table["columns"]] + ["Overall"],
        [[r["code"], r["country_name"], r["currency"]] + [c["value"] for c in r["cells"]] + [r["overall"]]
         for r in table["rows"]],
        [14, 18, 10] + [20] * len(table["columns"]) + [12],
    )
    harden_workbook(wb)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── Target vs actual (configuration platform readback, 2026-11-01) ────────────
#
# The comparisons above check one business unit against a reference. After an
# approved Fusion change, the question is different: does what Fusion now holds
# match the approved target? compare_target_to_actual() answers that per field
# with the shared verification statuses (core/verification_status.py). Values
# are compared after trimming, case-folding and date normalisation only: no
# fuzzy match, so a near miss is a FAIL, not a PASS.

_TARGET_FIELD_ALIASES = {
    "name": ("name", "departmentname", "organizationname"),
    "effectivestartdate": ("effectivestartdate", "effectivedate", "startdate"),
    "setcode": ("setcode", "referencedatasetcode", "setname"),
    "location": ("location", "locationcode", "locationname"),
}


# A date, optionally followed by a time and zone (what Fusion returns for a date field).
# Anchored at both ends: text that merely STARTS like a date ("2026-01-15-Finance") is not a date.
_DATE_ONLY_RE = re.compile(
    r"^(\d{4})[/-](\d{2})[/-](\d{2})"
    r"(?:[t ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:z|[+-]\d{2}:?\d{2})?)?$"
)


def _canon(v) -> str:
    s = re.sub(r"\s+", " ", str(v if v is not None else "")).strip().lower()
    m = _DATE_ONLY_RE.match(s)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else s


canon_value = _canon   # public name for other modules comparing a recorded value with a required one


def _actual_value(row: dict, field: str):
    # Keep digits: "Level1" and "Level2" are different fields (stripping them made the last one win).
    flat = {re.sub(r"[^a-z0-9]", "", str(k).lower()): v for k, v in (row or {}).items()}
    key = re.sub(r"[^a-z0-9]", "", field.lower())
    for alias in _TARGET_FIELD_ALIASES.get(key, (key,)):
        if alias in flat:
            return True, flat[alias]
    return False, None


def compare_target_to_actual(target: dict, actual_row) -> list:
    """[{field, expected, actual, status, note}] with status PASS / FAIL /
    NEEDS_MANUAL_VALIDATION (the field was not in what Fusion returned)."""
    out = []
    for field, expected in (target or {}).items():
        if actual_row is None:
            out.append({"field": field, "expected": expected, "actual": None, "status": "FAIL",
                        "note": "record not found in Fusion"})
            continue
        present, actual = _actual_value(actual_row, field)
        if not present:
            out.append({"field": field, "expected": expected, "actual": None,
                        "status": "NEEDS_MANUAL_VALIDATION", "note": "field not returned by the readback"})
        else:
            ok = _canon(actual) == _canon(expected)
            out.append({"field": field, "expected": expected, "actual": actual,
                        "status": "PASS" if ok else "FAIL", "note": "" if ok else "value differs"})
    return out
