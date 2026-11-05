"""
Pure helpers around the *shape* of a release-impact result: sanitising what the
LLM returned, explaining provider failures, ordering findings by what to do
first, and producing the plain-language summary/next-step lines that the
Excel/Word/JSON outputs and the job message share.

No I/O, no LLM, stdlib only (core/impact_analyzer.py is the only caller of the
mutating helpers; core/impact_output_builder.py and app.py read the results).
"""
import json
import re
from typing import Dict, List, Optional, Tuple

from .impact_chunking import (
    LIST_KEYS, _CHANGE_TYPE_RANK, priority_rank, severity_rank,
)

# ─── Error text ──────────────────────────────────────────────────────────────

_SECRET_PATTERNS = (
    (re.compile(r"sk-ant-\S+|sk-or-v1-\S+|gsk_\S+|AIza\S+|sk-[A-Za-z0-9_\-]{16,}", re.IGNORECASE), "[REDACTED]"),
    (re.compile(r"(authorization[\"']?\s*[:=]\s*[\"']?)(bearer|basic|token)\s+[^\s\"',)}]+", re.IGNORECASE),
     r"\1\2 [REDACTED]"),
    (re.compile(r"(api[_-]?key[\"']?\s*[:=]\s*[\"']?)[^\s\"',)}]{6,}", re.IGNORECASE), r"\1[REDACTED]"),
)


def safe_error_text(err, limit: int = 300) -> str:
    """One-line, key-redacted, length-bounded rendering of an exception / message —
    safe to persist in a result file the user can download."""
    text = err if isinstance(err, str) else str(err)
    text = " ".join(text.split())
    for rx, repl in _SECRET_PATTERNS:
        text = rx.sub(repl, text)
    return text[:limit]


def classify_llm_error(err) -> Tuple[str, str]:
    """(kind, human hint) for a provider/parse failure. Heuristic on the message
    text — the same strings the retry layer already keys on."""
    low = (err if isinstance(err, str) else f"{type(err).__name__}: {err}").lower()
    if any(k in low for k in ("413", "request too large", "too large", "context length",
                              "maximum context", "reduce the length", "tokens per minute (tpm): limit")):
        return ("too_large", "the request exceeded this provider's per-request token limit — "
                             "use a provider with a larger limit or a smaller release document")
    if any(k in low for k in ("401", "403", "invalid api key", "incorrect api key", "invalid_api_key",
                              "authentication", "unauthorized", "permission denied")):
        return ("auth", "the provider rejected the API key — check it in Settings")
    if any(k in low for k in ("429", "rate_limit", "rate limit", "quota", "resource_exhausted", "too many requests")):
        return ("rate_limited", "the provider is rate-limiting or out of quota — retry later or switch provider")
    if any(k in low for k in ("timeout", "timed out", "connection", "503", "502", "504", "500",
                              "overloaded", "unavailable")):
        return ("transient", "the provider was temporarily unavailable")
    if any(k in low for k in ("json", "expecting", "expected a json object", "empty content", "empty response")):
        return ("bad_output", "the model returned output that could not be parsed")
    return ("unknown", "the provider call failed")


_DAY_QUOTA_MARKERS = ("per day", "tokens per day", "(tpd)", "daily", "requests per day", "(rpd)")


def is_retryable_error(err) -> bool:
    """Whether a cool-off + retry could plausibly succeed. Oversized requests and
    auth failures never do; a per-day quota will not clear inside one job."""
    kind, _ = classify_llm_error(err)
    if kind in ("too_large", "auth"):
        return False
    low = (err if isinstance(err, str) else str(err)).lower()
    if kind == "rate_limited" and any(m in low for m in _DAY_QUOTA_MARKERS):
        return False
    return True


# ─── Sanitising LLM output ───────────────────────────────────────────────────

_LIST_FIELDS = ("affected_features", "key_changes", "affected_systems", "test_scenarios", "dependencies")
_BOOL_FIELDS = ("integration_impact", "ai_impact", "opt_in_required", "regression_risk", "due_before_go_live")
_LEVEL_FIELDS = ("severity", "strategic_impact", "transaction_impact", "financial_impact", "ui_impact")
_STR_FIELDS = (
    "module_name", "pillar", "severity_justification", "change_type", "enablement_type",
    "regression_risk_reason", "impact_description", "effort_estimate", "navigation_path", "source_citation",
    "config_area", "description", "action_required", "module", "integration_name", "recommended_action",
    "area", "rationale", "test_scope", "title", "category", "owner_role", "effort", "linked_finding",
    "action_id", "priority",
)
_NAME_FIELDS = {
    "impacted_modules": ("module_name",),
    "impacted_configurations": ("config_area",),
    "impacted_integrations": ("integration_name",),
    "regression_test_areas": ("area",),
    "recommended_actions": ("title",),
}
_LEVELS = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low",
           "yes": "Yes", "no": "No"}
_PRIORITIES = {"p1": "P1", "p2": "P2", "p3": "P3", "immediate": "Immediate",
               "short-term": "Short-Term", "short term": "Short-Term", "shortterm": "Short-Term",
               "long-term": "Long-Term", "long term": "Long-Term", "longterm": "Long-Term"}
_TRUE = {"true", "yes", "y", "1"}
_FALSE = {"false", "no", "n", "0", "", "none", "null"}


def _as_text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "; ".join(_as_text(v) for v in value if v not in (None, ""))
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _clean_item(item: dict) -> dict:
    out = dict(item)
    for key in list(out.keys()):
        value = out[key]
        if key in _LIST_FIELDS:
            if value is None:
                out.pop(key)
            elif isinstance(value, (list, tuple)):
                out[key] = [_as_text(v).strip() for v in value if v not in (None, "") and _as_text(v).strip()]
            else:
                text = _as_text(value).strip()
                out[key] = [text] if text else []
        elif key in _BOOL_FIELDS:
            if value is None:
                out.pop(key)
            elif isinstance(value, str):
                low = value.strip().lower()
                if low in _TRUE:
                    out[key] = True
                elif low in _FALSE:
                    out[key] = False
                else:
                    out.pop(key)
            else:
                out[key] = bool(value)
        elif key in _LEVEL_FIELDS:
            canon = _LEVELS.get(_as_text(value).strip().lower()) if value is not None else None
            if canon:
                out[key] = canon
            else:
                out.pop(key)  # unknown / blank -> the pipeline's documented defaults apply
        elif key == "priority":
            canon = _PRIORITIES.get(_as_text(value).strip().lower()) if value is not None else None
            if canon:
                out[key] = canon
            else:
                out.pop(key)
        elif key in _STR_FIELDS:
            if value is None:
                out.pop(key)
            elif not isinstance(value, str):
                out[key] = _as_text(value)
    return out


def normalize_pass_result(raw) -> Tuple[dict, List[str]]:
    """Make one LLM pass result safe for the deterministic pipeline: list fields
    are lists of strings (a ``null`` / bare string used to crash the rubric with a
    TypeError mid-run, after the LLM spend), flags are real booleans (a ``"true"``
    string used to silently fail every ``is True`` check), severities / priorities
    use the canonical spelling, and entries that are not objects or carry no name
    are dropped. Returns (clean result, notes about what was dropped)."""
    notes: List[str] = []
    if not isinstance(raw, dict):
        return {}, ["the model returned a non-object result — ignored"]
    out = dict(raw)
    for kind in LIST_KEYS:
        value = out.get(kind)
        if value is None:
            out[kind] = []
            continue
        if not isinstance(value, list):
            notes.append(f"{kind} was not a list — ignored")
            out[kind] = []
            continue
        kept, dropped = [], 0
        for entry in value:
            if not isinstance(entry, dict):
                dropped += 1
                continue
            clean = _clean_item(entry)
            if not any(str(clean.get(f) or "").strip() for f in _NAME_FIELDS[kind]):
                dropped += 1
                continue
            kept.append(clean)
        if dropped:
            notes.append(f"dropped {dropped} unusable entr{'y' if dropped == 1 else 'ies'} from {kind}")
        out[kind] = kept
    for key in ("document_summary", "executive_summary", "analysis_date", "overall_risk"):
        if key in out and out[key] is not None and not isinstance(out[key], str):
            out[key] = _as_text(out[key])
        elif key in out and out[key] is None:
            out[key] = ""
    return out, notes


# ─── Ordering: what to do first ──────────────────────────────────────────────

def _renumber_actions(actions: List[dict]) -> None:
    mapping: Dict[str, str] = {}
    for n, act in enumerate(actions, 1):
        old = str(act.get("action_id") or "")
        new = f"RA-{n:03d}"
        if old and old not in mapping:
            mapping[old] = new
        act["action_id"] = new
    for act in actions:
        if "dependencies" in act:
            deps = []
            for dep in act.get("dependencies") or []:
                target = mapping.get(str(dep))
                if target and target != act["action_id"] and target not in deps:
                    deps.append(target)
            act["dependencies"] = deps


def order_result(result: dict) -> None:
    """Stable, deterministic ordering so every consumer (JSON, Excel, Word, UI)
    shows the most urgent items first: modules and configs by severity then risk
    score, integrations by severity then how disruptive the change type is,
    regression areas by priority, actions Immediate -> Short-Term -> Long-Term.
    Actions are renumbered afterwards (ids are otherwise arbitrary: each LLM pass
    and each generated link restarts or continues its own counter)."""
    mods = result.get("impacted_modules")
    if isinstance(mods, list):
        mods.sort(key=lambda m: (-severity_rank(m.get("severity")), -float(m.get("risk_score") or 0)))
    cfgs = result.get("impacted_configurations")
    if isinstance(cfgs, list):
        cfgs.sort(key=lambda c: -severity_rank(c.get("severity")))
    ints = result.get("impacted_integrations")
    if isinstance(ints, list):
        ints.sort(key=lambda i: (-severity_rank(i.get("severity")),
                                 -_CHANGE_TYPE_RANK.get(str(i.get("change_type") or "").strip().lower(), 0)))
    reg = result.get("regression_test_areas")
    if isinstance(reg, list):
        reg.sort(key=lambda r: -priority_rank(r.get("priority")))
    acts = result.get("recommended_actions")
    if isinstance(acts, list):
        acts.sort(key=lambda a: -priority_rank(a.get("priority")))
        _renumber_actions(acts)


# ─── Plain-language summary ──────────────────────────────────────────────────

def _plural(n: int, one: str, many: Optional[str] = None) -> str:
    return f"{n} {one}" if n == 1 else f"{n} {many or one + 's'}"


def build_next_steps(result: dict, limit: int = 6) -> List[dict]:
    """The first things to do, from the already-ordered action list (Immediate
    first). Pure re-presentation of existing actions — nothing is invented."""
    steps = []
    for act in (result.get("recommended_actions") or [])[:limit]:
        steps.append({
            "order": len(steps) + 1,
            "action_id": act.get("action_id", ""),
            "title": act.get("title", ""),
            "priority": act.get("priority", ""),
            "owner_role": act.get("owner_role", ""),
            "linked_finding": act.get("linked_finding", ""),
        })
    return steps


def build_summary_lines(result: dict) -> List[str]:
    """Short factual lines (status first). Every number is read back from the
    finished result so it can never disagree with the tables below it."""
    lines: List[str] = []
    status = result.get("analysis_status", "complete")
    total = int(result.get("groups_total") or 0)
    ok = int(result.get("groups_succeeded") or 0)
    if status == "partial":
        lines.append(
            f"PARTIAL ANALYSIS — {total - ok} of {total} analysis passes failed. "
            f"Findings below are incomplete; do not treat a missing module as 'not impacted'."
        )
    elif status == "no_findings":
        lines.append(
            "NOT ASSESSED — the model returned no findings. Treat this as 'not assessed', "
            "never as 'no impact'."
        )
    else:
        lines.append("Analysis complete." if total <= 1 else f"Analysis complete ({ok} of {total} passes succeeded).")

    mods = result.get("impacted_modules") or []
    hi = sum(1 for m in mods if severity_rank(m.get("severity")) >= 3)
    med = sum(1 for m in mods if severity_rank(m.get("severity")) == 2)
    low = sum(1 for m in mods if severity_rank(m.get("severity")) == 1)
    lines.append(f"{_plural(len(mods), 'module')} impacted — {hi} High, {med} Medium, {low} Low.")

    stats = result.get("stats") or {}
    breaking = int(stats.get("breaking_changes") or 0)
    deprecated = int(stats.get("deprecated_items") or 0)
    if breaking or deprecated:
        lines.append(f"{_plural(breaking, 'breaking/removed change')} and "
                     f"{_plural(deprecated, 'deprecated item')} need migration planning.")
    caps = result.get("ai_capabilities") or []
    if caps:
        in_text = sum(1 for c in caps if c.get("detection_source") in ("llm_flag", "llm_text", "release_text_scan")
                      or c.get("mentioned_in_release_text"))
        lines.append(f"{_plural(len(caps), 'AI capability', 'AI capabilities')} listed "
                     f"({in_text} found in your release text; {len(caps) - in_text} from QAVA's known / ingested "
                     f"agent data only — not named in your text, verify before relying on them).")
    elif result.get("ai_detection_note"):
        lines.append("AI capabilities: none detected in the provided text — manual review recommended.")
    optin = int(stats.get("opt_in_required_count") or 0)
    if optin:
        lines.append(f"{_plural(optin, 'opt-in feature')} need an enable/skip decision.")

    reg = result.get("regression_test_areas") or []
    if reg:
        gaps = sum(1 for r in reg if r.get("source") == "coverage_gap")
        p1 = sum(1 for r in reg if str(r.get("priority")) == "P1")
        lines.append(f"{_plural(len(reg), 'regression area')} ({p1} P1); "
                     f"{gaps} have no existing test in your library.")
    not_analyzed = sum(1 for g in (result.get("coverage_gaps") or []) if g.get("status") == "Not Analyzed")
    if not_analyzed:
        lines.append(f"Not assessed: {_plural(not_analyzed, 'module')} referenced in the release notes "
                     f"{'has' if not_analyzed == 1 else 'have'} no impact entry (see Coverage Gaps).")
    tiers = result.get("citation_tier_summary") or {}
    if tiers.get("total"):
        verified = int(tiers.get("verified") or 0) + int(tiers.get("supported") or 0)
        lines.append(f"Evidence: {verified} of {tiers['total']} citations matched ingested Oracle documentation; "
                     f"the rest are inferred — verify against Oracle docs.")
    ctx = result.get("client_context") or {}
    if not ctx.get("active_modules"):
        lines.append("Client relevance: not assessed — no active-modules list was supplied.")
    coverage = result.get("text_coverage") or {}
    if coverage.get("condensed_tail"):
        lines.append(f"Large release text: the last part was condensed (~{coverage.get('condensed_chars_dropped', 0):,} "
                     f"characters not analysed in full).")
    return lines


def build_deterministic_summary(result: dict) -> str:
    """Executive summary for multi-excerpt analyses, derived only from the merged
    numbers (no model-written prose about a document it saw one slice at a time)."""
    stats = result.get("stats") or {}
    coverage = result.get("text_coverage") or {}
    mods = result.get("impacted_modules") or []
    hi = sum(1 for m in mods if severity_rank(m.get("severity")) >= 3)
    parts = [
        f"Analysed {int(coverage.get('total_chars') or 0):,} characters of release notes in "
        f"{int(coverage.get('chunk_count') or 1)} excerpts.",
        f"Found {len(mods)} impacted modules ({hi} High), "
        f"{len(result.get('impacted_configurations') or [])} configuration changes and "
        f"{len(result.get('impacted_integrations') or [])} integration/API changes, including "
        f"{int(stats.get('breaking_changes') or 0)} breaking/removed and "
        f"{int(stats.get('deprecated_items') or 0)} deprecated items, "
        f"{int(stats.get('ai_capabilities_count') or 0)} AI capabilities and "
        f"{int(stats.get('opt_in_required_count') or 0)} opt-in features.",
        f"Overall risk: {result.get('overall_risk', 'Unknown')}. "
        f"Start with the High-severity modules and the Immediate actions.",
    ]
    return " ".join(parts)


def describe_impact_outcome(impact_data: dict) -> str:
    """The job's one-line status message, honest about incomplete analyses (a
    zero-finding result of a failed analysis must never read 'Complete! 0 modules')."""
    stats = impact_data.get("stats", {}) or {}
    status = impact_data.get("analysis_status") or stats.get("analysis_status") or "complete"
    if status == "partial":
        total = int(impact_data.get("groups_total") or stats.get("groups_total") or 0)
        failed = len(impact_data.get("failed_groups") or [])
        return (
            f"Partial result — {failed} of {total} analysis passes failed; "
            f"{stats.get('total_impacted_modules', 0)} modules found in the rest. "
            f"Findings are incomplete: a module missing here is NOT confirmed as unaffected."
        )
    if status == "no_findings":
        return ("Completed but the model returned no findings — treat this as NOT ASSESSED, "
                "not as 'no impact'. Try again or use another provider.")
    return (
        f"Complete! {stats.get('total_impacted_modules', 0)} modules, "
        f"{stats.get('high_severity_count', 0)} high-severity, "
        f"{stats.get('ai_capabilities_count', 0)} AI capabilities, "
        f"{stats.get('breaking_changes', 0)} breaking changes identified."
    )
