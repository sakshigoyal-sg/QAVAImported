"""Quarterly Release Cycle pilot (2026-09-27) — should_auto_analyze().

Covers the one behavior that can't be exercised through the live route today:
proving the auto-trigger path fires only against a release that DOES have a
real, ingested feature catalogue (26C), and refuses for one that doesn't
(a placeholder release code, guaranteed to have no catalogue file). Both
directions are tested here, independent of wall-clock date — should_auto_analyze
takes the release code as a plain argument, it never calls
core.release_calendar.active_release() itself.

2026-10-05 update: 26D now DOES have a real, ingested catalogue
(data/release_features/26D.json, built from the already-QC'd structured
26D register — see CLAUDE.md's "built from the structured register" section)
— so it no longer serves as this test's "no catalogue" example. That's
exactly why should_auto_analyze alone isn't enough to keep 26D out of a
project's verified reports: core.release_cycle.get_or_create_cycle()'s
default now resolves to core.release_calendar.current_verified_release()
(the last release Oracle has actually shipped) rather than the next
upcoming one, so a real-but-not-yet-live catalogue is never auto-analyzed
as if it were a project's verified current state. See
test_release_calendar.py for current_verified_release()'s own tests.
"""
from core.release_cycle import should_auto_analyze


def _cycle(impact_job_id=None, status="SETUP"):
    return {"impact_job_id": impact_job_id, "status": status}


def test_fires_for_a_release_with_a_real_catalogue():
    # 26C has a real data/release_features/26C.json (ingested earlier this
    # session) — a fresh cycle with no impact_job_id should be eligible.
    assert should_auto_analyze(_cycle(), "26C") is True


def test_refuses_for_a_release_with_no_catalogue_yet():
    # A release code with definitely no catalogue file on disk — the real
    # "not yet published/ingested" case. (26D is no longer usable as this
    # example — see the module docstring's 2026-10-05 update.)
    assert should_auto_analyze(_cycle(), "31D") is False


def test_refuses_for_an_unpublished_placeholder_release():
    # A release code with definitely no catalogue file on disk — the
    # general "not available" case, not specific to 26D.
    assert should_auto_analyze(_cycle(), "30D") is False


def test_never_refires_once_impact_job_id_is_set():
    # Idempotence — a page refresh after the first auto-trigger must not
    # queue a second analysis job, even though the release still has a
    # real catalogue.
    cycle = _cycle(impact_job_id="already-set-job-id")
    assert should_auto_analyze(cycle, "26C") is False


def test_never_fires_while_already_analyzing():
    # Closes the double-fire race: trigger_auto_analysis() flips status to
    # ANALYZING synchronously before scheduling the background job, so a
    # second near-simultaneous request must see this and refuse too.
    cycle = _cycle(status="ANALYZING")
    assert should_auto_analyze(cycle, "26C") is False
