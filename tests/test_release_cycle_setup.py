"""Quarterly Release Cycle pilot (2026-09-27) — should_auto_analyze().

Covers the one behavior that can't be exercised through the live route today:
the real active release (26D, per core/release_calendar.py against the real
system date) has no ingested feature catalogue yet
(data/release_features/26D.json doesn't exist), so the auto-trigger path can
only be proven against a release that DOES have real content (26C). Both
directions are tested here, independent of wall-clock date — should_auto_analyze
takes the release code as a plain argument, it never calls
core.release_calendar.active_release() itself.
"""
from core.release_cycle import should_auto_analyze


def _cycle(impact_job_id=None, status="SETUP"):
    return {"impact_job_id": impact_job_id, "status": status}


def test_fires_for_a_release_with_a_real_catalogue():
    # 26C has a real data/release_features/26C.json (ingested earlier this
    # session) — a fresh cycle with no impact_job_id should be eligible.
    assert should_auto_analyze(_cycle(), "26C") is True


def test_refuses_for_a_release_with_no_catalogue_yet():
    # 26D: data/release_ingestion_state.json claims it's "ingested", but
    # data/release_features/26D.json does not exist — the real gap found
    # this session. should_auto_analyze must read the real catalogue file
    # (core.release_whats_new.get_release_catalog), never the ingestion-state
    # flag alone, so it fails closed here rather than firing against no
    # real content.
    assert should_auto_analyze(_cycle(), "26D") is False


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
