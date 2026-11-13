"""
Quarterly release cycle — Release Window card backend (2026-09-27).

Joins core/release_calendar.py's real dates, the real Oracle release feature
catalogue (core/release_whats_new.py), and a project's own configured scope
into one per-project cycle record (project_release_cycles), and decides when
it's safe to auto-trigger a real impact-analysis job for the currently active
release — never on a release Oracle hasn't actually published content for
(see should_auto_analyze()'s catalogue-file check, not the ingestion-state
flag alone — the two can disagree, confirmed live for 26D on 2026-09-27).

Pilot-gated: callers (app.py routes) are responsible for checking
ENABLE_RELEASE_CYCLE / RELEASE_CYCLE_PILOT_PROJECT_IDS before calling
anything here — this module itself has no opinion on which projects are
allowed, matching how every other feature-flagged capability in this
codebase draws that line at the route layer, not inside the shared logic.

Callers must already have authorized the project (e.g. via
get_project_for_user) before calling anything here — this module reads the
project with get_project_by_id(), which is existence-only, no ownership
check, per that function's own docstring.

Auto-analyze triggers ONLY the analysis step. Building, approving, or running
a regression suite, and sign-off, all stay explicit human actions on the
existing Regression Suite Review / Impact Analysis Detail pages — this module
never calls anything beyond build_preview() (read-only, persists nothing).
"""
import asyncio
import json
import logging
from typing import Optional

from core import database as db
from core.release_calendar import active_release, standard_window, current_verified_release
from core.release_whats_new import get_release_catalog
from core.evidence_engine import get_release_assurance_attention_items
from core.knowledge_graph.graph import KnowledgeGraph
from core.knowledge_graph.entity_types import EntityType

logger = logging.getLogger(__name__)


class InvalidReleaseError(ValueError):
    """The release code in a request is not an Oracle YYQ code (26D, 27A, ...)."""


async def get_or_create_cycle(project_id: int, release: Optional[str] = None) -> dict:
    """Returns the project_release_cycles row for `release` (defaults to
    core.release_calendar.current_verified_release()'s code — the most
    recent release Oracle has actually shipped, e.g. "26C" — never the next,
    still-upcoming one just because its readiness content happens to already
    be ingested; see that function's own docstring for why), creating it
    with the standard Cohort A dates if this is the project's first time
    seeing this release. A project's own confirmed dates (via PUT
    .../release-cycles/{r}/dates) are never overwritten by a later call here
    — this only ever INSERTs once per (project_id, release). Falls back to
    active_release() only in the bootstrap edge case where no release has
    shipped yet within the walked calendar window."""
    if release is None:
        verified = current_verified_release()
        release = (verified or active_release())["release"]
    release = release.strip().upper()
    cycle = await db.get_release_cycle(project_id, release)
    if cycle:
        return cycle
    try:
        window = standard_window(release)
    except ValueError as exc:
        # {release} arrives from the URL; a malformed code used to surface as an
        # unhandled ValueError -> HTTP 500. app.py maps this to 422.
        raise InvalidReleaseError(str(exc)) from exc
    return await db.create_release_cycle(
        project_id, release, window["test_pod_date"], window["production_date"],
        date_source=window["date_source"],
    )


async def compute_setup_checklist(project_id: int, release: str) -> dict:
    """Six checks, each backed by an existing, already-real query — never a
    fabricated or estimated signal. The environment-profile check is flagged
    blocks_live_only=True: an unapproved/expired environment blocks a LIVE
    suite run, never the analysis step, so it is excluded from
    `analysis_ready` below. Reuses core/evidence_engine.py's own
    approved/unexpired rule (get_release_assurance_attention_items) rather
    than reimplementing the 14-day-warning threshold a second time."""
    project = await db.get_project_by_id(project_id)
    modules_scope = (project or {}).get("modules_scope") or []
    checks = []

    checks.append({
        "key": "modules_in_scope",
        "label": "Modules in scope",
        "passed": bool(modules_scope),
        "detail": ", ".join(modules_scope) if modules_scope else "No modules configured for this project",
    })

    active_defs = await db.count_active_executable_definitions(project_id)
    checks.append({
        "key": "active_executable_definition",
        "label": "At least one active automated test",
        "passed": active_defs > 0,
        "detail": f"{active_defs} ACTIVE executable test definition(s)",
    })

    # KnowledgeGraph is synchronous SQLite — keep it off the event loop (this runs
    # on every load of the Release Window card).
    kg_test_cases = await asyncio.to_thread(
        lambda: KnowledgeGraph().find_entities(EntityType.TEST_CASE, project_id=str(project_id), limit=1))
    checks.append({
        "key": "kg_test_case_exists",
        "label": "At least one test case in the knowledge graph",
        "passed": bool(kg_test_cases),
        "detail": "Found" if kg_test_cases else "No test-case entities for this project yet",
    })

    suites = await db.get_automation_suites(project_id)
    checks.append({
        "key": "suite_exists",
        "label": "At least one automation suite",
        "passed": bool(suites),
        "detail": f"{len(suites)} suite(s)" if suites else "No automation suites configured yet",
    })

    catalog = get_release_catalog(release)
    checks.append({
        "key": "catalogue_exists",
        "label": f"Oracle {release} readiness content is available",
        "passed": bool(catalog.get("available")),
        "detail": (f"{catalog['counts']['total']} features catalogued" if catalog.get("available")
                   else "Not yet published by Oracle (or not yet ingested)"),
    })

    profiles = await db.list_environment_profiles(project_id, active_only=True)
    attention = await get_release_assurance_attention_items(project_id)
    env_blocked = [a for a in attention if a["status"] == "ENVIRONMENT_BLOCKED"]
    env_ok = bool(profiles) and not env_blocked
    checks.append({
        "key": "environment_approved",
        "label": "An approved, unexpired environment profile",
        "passed": env_ok,
        "blocks_live_only": True,
        "detail": (env_blocked[0]["reason"] if env_blocked
                   else ("Approved" if env_ok else "No approved environment profile yet")),
    })

    non_environment_checks = [c for c in checks if not c.get("blocks_live_only")]
    return {
        "checks": checks,
        "all_passed": all(c["passed"] for c in checks),
        "analysis_ready": all(c["passed"] for c in non_environment_checks),
    }


def should_auto_analyze(cycle: dict, release: str) -> bool:
    """True only when ALL of:
      - this cycle has no impact_job_id yet (never re-fires — idempotent
        across repeated page loads/GETs)
      - the cycle isn't already mid-analysis (set synchronously by
        trigger_auto_analysis() before it schedules the background job, to
        close the double-fire race on two near-simultaneous page loads)
      - the release actually has a real, ingested feature catalogue (checked
        via get_release_catalog()['available'], not the ingestion-state flag
        alone — the two can disagree, see this module's own docstring)
    The caller is responsible for also checking compute_setup_checklist()'s
    `analysis_ready` before calling trigger_auto_analysis() — this function
    alone doesn't re-check project scope/suite/KG state."""
    if cycle.get("impact_job_id"):
        return False
    if cycle.get("status") == "ANALYZING":
        return False
    catalog = get_release_catalog(release)
    return bool(catalog.get("available"))


def get_upcoming_release_preview() -> dict:
    """Read-only preview of the next Oracle release that hasn't gone live yet
    (core.release_calendar.active_release()) — window dates plus the real
    feature catalogue if one has already been ingested. Explicitly never a
    project cycle: no project_release_cycles row is read or written, no
    impact-analysis job is triggered, nothing is persisted. This is the
    "what's upcoming" complement to get_or_create_cycle()'s verified-release
    default — a release whose readiness content was obtained ahead of
    Oracle's own General Availability (real data, just not yet live) can
    still be shown to users, but only as a clearly-labeled preview, never
    mistaken for a project's verified current-state finding."""
    window = active_release()
    release = window["release"]
    catalog = get_release_catalog(release)
    return {
        "release": release,
        "window": window,
        "catalog_available": bool(catalog.get("available")),
        "counts": catalog.get("counts"),
        "ai_summary": catalog.get("ai_summary"),
        "module_count": len(catalog.get("modules") or {}),
    }


def render_release_text(release: str) -> str:
    """Deterministic, real release text for the analyzer — rendered from the
    already-ingested structured catalogue (data/release_features/{release}.json
    via get_release_catalog()), never fabricated or re-scraped. Same
    rendering shape used manually earlier this session for a real 26C
    impact-analysis run."""
    catalog = get_release_catalog(release)
    lines = [f"Oracle {release} Quarterly Release — What's New"]
    for module, features in catalog.get("modules", {}).items():
        lines.append(f"\n## {module}")
        for f in features:
            opt_in = "Opt-in" if f.get("opt_in_required") else "Mandatory"
            ai_tag = " [AI-related]" if f.get("is_ai_related") else ""
            lines.append(
                f"- {f.get('feature_name', 'Untitled feature')} "
                f"({f.get('change_type', 'Change')}, {opt_in}{ai_tag}): "
                f"{f.get('description', '')}"
            )
    return "\n".join(lines)


async def signoff_gate(project_id: int, cycle: dict, release: str) -> dict:
    """Real blockers only — never a fabricated checklist. Each blocker names
    `overridable`; the sign-off route requires a non-empty override_reason
    (recorded on the assurance_assessments row) before proceeding past any
    of them, matching the site's own "human signs off in four places" claim
    — an override is still a human decision, on the record, not a bypass.

    Checks, each backed by real data:
      - every opt-in feature in the catalogue has a decision recorded
        (release_opt_in_decisions) — never blocks if the release has zero
        opt-in features.
      - the cycle's suite has no untriaged real failure in its last run
        (get_suite_failure_triage's real, non-fabricated classification).
      - the cycle's suite's last run actually produced Live evidence
        (derive_execution_mode) — a Simulated/Mixed run is overridable,
        matching the plan's explicit "Simulated needs an override" rule.
    """
    blockers = []

    # A partial / not-assessed impact analysis (some LLM passes failed, or the
    # model returned nothing — core/impact_analyzer.py's analysis_complete flag,
    # persisted in the job's stats) is missing findings, not evidence of safety.
    # Overridable like the other "evidence is weaker than ideal" blockers, but
    # only with a recorded reason.
    if cycle.get("impact_job_id"):
        try:
            job_row = await db.get_job_by_id(cycle["impact_job_id"])
            job_stats = json.loads((job_row or {}).get("stats_json") or "{}")
        except Exception as exc:  # unreadable stats must not block sign-off screens
            logger.debug("[ReleaseCycle] Could not read impact job stats: %s", exc)
            job_stats = {}
        if job_stats.get("analysis_complete") is False:
            blockers.append({
                "key": "analysis_incomplete", "overridable": True,
                "reason": (
                    f"The impact analysis for this cycle is {job_stats.get('analysis_status', 'incomplete')} — "
                    f"{job_stats.get('groups_failed', 0)} of {job_stats.get('groups_total', 0)} analysis passes failed "
                    f"or no findings were returned, so findings are missing"
                ),
            })

    catalog = get_release_catalog(release, opt_in_only=True)
    opt_in_feature_ids = {
        f["feature_id"] for feats in catalog.get("modules", {}).values() for f in feats if f.get("feature_id")
    }
    if opt_in_feature_ids:
        decisions = await db.get_opt_in_decisions(cycle["id"])
        decided_ids = {d["feature_id"] for d in decisions}
        undecided = opt_in_feature_ids - decided_ids
        if undecided:
            blockers.append({
                "key": "opt_in_undecided", "overridable": False,
                "reason": f"{len(undecided)} opt-in feature(s) still need a decision",
            })

    if cycle.get("suite_id"):
        triage = await db.get_suite_failure_triage(project_id, cycle["suite_id"])
        real_failures = sum(g["count"] for g in triage.get("groups", []) if g["cause"] == "Real failure")
        if real_failures:
            blockers.append({
                "key": "untriaged_real_failure", "overridable": False,
                "reason": f"{real_failures} real failure(s) in the last run are not yet resolved",
            })

        distribution = await db.get_suite_evidence_distribution(project_id, cycle["suite_id"])
        mode = db.derive_execution_mode(distribution.get("distribution", {}))
        if mode != "LIVE":
            blockers.append({
                "key": "not_live", "overridable": True,
                "reason": f"The last run was {mode.title().replace('_', ' ')}, not Live",
            })
    else:
        blockers.append({
            "key": "no_suite_run", "overridable": True,
            "reason": "No automation suite has been run for this release cycle yet",
        })

    return {"ready": not blockers, "blockers": blockers}
