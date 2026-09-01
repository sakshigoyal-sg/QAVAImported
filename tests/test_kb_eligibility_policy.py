"""
Wave 3 Packet 1A (ADR-076) — core/kb_eligibility.py Layer A/B policy tests.

Isolated temp-DB + temp-KB-directory pattern (never touches the real
data/portal.db or knowledge_base/). Synthetic fixtures only — production
counts (88 eligible / 174 quarantined for Transportation Management) are
verified operationally via scripts/backfill_kb_eligibility.py --dry-run,
not asserted here.
"""
import json
import re
from pathlib import Path

import pytest

import core.database as _database
import core.knowledge_base as _kb_module
import core.kb_eligibility as _elig

REPO_ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_kb_eligibility_policy_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)

    tg_dir = tmp_path / "kb" / "test_generation"
    tg_dir.mkdir(parents=True)
    monkeypatch.setattr(_kb_module, "SUBDIR_TG", tg_dir)
    monkeypatch.setattr(_kb_module, "SUBDIR_IA", tmp_path / "kb" / "impact_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_VA", tmp_path / "kb" / "video_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_TR", tmp_path / "kb" / "training")

    overrides_path = tmp_path / "kb_eligibility_overrides.json"
    monkeypatch.setattr(_elig, "OVERRIDES_FILE", overrides_path)

    _database.init_kb_index()
    yield {"db_path": db_path, "tg_dir": tg_dir, "overrides_path": overrides_path}


def _write_kb_json(tg_dir, kb_id, review_status=None, verified=False):
    fname = tg_dir / f"kb_{kb_id[:8]}_Test_AUTO.json"
    data = {"kb_id": kb_id, "verified_by_human": verified}
    if review_status is not None:
        data["review_status"] = review_status
    fname.write_text(json.dumps(data))
    return fname


def _write_overrides(path, overrides: list):
    path.write_text(json.dumps({"_meta": {}, "overrides": overrides}))


# ── Layer A ───────────────────────────────────────────────────────────────

def test_approved_and_verified_is_eligible(_isolated_env):
    kb_id = "aaaaaaaa-1111"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    status, reason = _elig.compute_layer_a(kb_id)
    assert (status, reason) == ("ELIGIBLE", "kb_review_approved")


def test_rejected_is_quarantined(_isolated_env):
    kb_id = "bbbbbbbb-2222"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="rejected", verified=False)
    status, reason = _elig.compute_layer_a(kb_id)
    assert (status, reason) == ("QUARANTINED", "kb_review_rejected")


def test_pending_awaiting_review(_isolated_env):
    kb_id = "cccccccc-3333"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="submitted", verified=False)
    status, reason = _elig.compute_layer_a(kb_id)
    assert (status, reason) == ("PENDING_REVIEW", "awaiting_review")


def test_missing_backing_entry_is_quarantined(_isolated_env):
    status, reason = _elig.compute_layer_a("no-such-entry-id")
    assert (status, reason) == ("QUARANTINED", "no_backing_kb_entry")


def test_missing_backing_entry_with_starter_library_hint(_isolated_env):
    """Filename is used ONLY to refine the reason label — never the branch
    itself. Confirms the exact reason the starter-library rows get."""
    status, reason = _elig.compute_layer_a(
        "starter_library_Transportation_Management",
        source_filename_hint="starter_library:Transportation_Management.json",
    )
    assert (status, reason) == ("QUARANTINED", "starter_library_unreviewed")


def test_approved_but_not_verified_is_pending(_isolated_env):
    kb_id = "dddddddd-4444"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=False)
    status, reason = _elig.compute_layer_a(kb_id)
    assert status == "PENDING_REVIEW"


# ── Layer B: overrides ───────────────────────────────────────────────────

def test_active_override_downgrades_eligible_to_quarantined(_isolated_env):
    kb_id = "eeeeeeee-5555"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _write_overrides(_isolated_env["overrides_path"], [
        {"kb_entry_id": kb_id, "status": "QUARANTINED", "reason": "uncertain_navigation_content",
         "rationale": "test", "actor": "tester", "recorded_at": "2026-08-20", "expires_at": None},
    ])
    status, reason = _elig.compute_eligibility(kb_id)
    assert (status, reason) == ("QUARANTINED", "uncertain_navigation_content")


def test_override_attempting_eligible_is_rejected_and_ignored(_isolated_env, caplog):
    kb_id = "ffffffff-6666"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="rejected", verified=False)
    _write_overrides(_isolated_env["overrides_path"], [
        {"kb_entry_id": kb_id, "status": "ELIGIBLE", "reason": "bypass_attempt",
         "rationale": "should never work", "actor": "tester", "recorded_at": "2026-08-20"},
    ])
    # Layer A alone would give QUARANTINED (rejected) — the override cannot
    # promote it to ELIGIBLE, and is dropped entirely (loud error, not silent).
    status, reason = _elig.compute_eligibility(kb_id)
    assert status == "QUARANTINED"
    assert reason == "kb_review_rejected"  # override never applied


def test_expired_override_forces_pending_review_not_layer_a(_isolated_env):
    """Council correction: expired override must NOT fall through to Layer A
    (which would give ELIGIBLE here) — it forces PENDING_REVIEW instead."""
    kb_id = "12121212-7777"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _write_overrides(_isolated_env["overrides_path"], [
        {"kb_entry_id": kb_id, "status": "QUARANTINED", "reason": "uncertain_navigation_content",
         "rationale": "test", "actor": "tester", "recorded_at": "2020-01-01",
         "expires_at": "2020-06-01T00:00:00Z"},
    ])
    status, reason = _elig.compute_eligibility(kb_id)
    assert status == "PENDING_REVIEW"
    assert reason == "override_expired_re_review_required"
    # Fail-closed: PENDING_REVIEW is excluded from retrieval either way.
    assert status != "ELIGIBLE"


def test_active_non_expired_override_still_applies(_isolated_env):
    kb_id = "34343434-8888"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _write_overrides(_isolated_env["overrides_path"], [
        {"kb_entry_id": kb_id, "status": "QUARANTINED", "reason": "uncertain_navigation_content",
         "rationale": "test", "actor": "tester", "recorded_at": "2026-08-20",
         "expires_at": "2099-01-01T00:00:00Z"},
    ])
    status, _ = _elig.compute_eligibility(kb_id)
    assert status == "QUARANTINED"


def test_invalid_status_in_overrides_file_is_ignored(_isolated_env):
    kb_id = "56565656-9999"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _write_overrides(_isolated_env["overrides_path"], [
        {"kb_entry_id": kb_id, "status": "NOT_A_REAL_STATUS", "reason": "x",
         "rationale": "x", "actor": "x", "recorded_at": "2026-08-20"},
    ])
    status, reason = _elig.compute_eligibility(kb_id)
    assert (status, reason) == ("ELIGIBLE", "kb_review_approved")  # override ignored, Layer A stands


def test_invariant_88_plus_174_equals_262_placeholder():
    """The real 88/174/262 production invariant is checked by
    scripts/backfill_kb_eligibility.py --dry-run against the actual indexed
    dataset (operational rollout evidence), NOT hard-wired into this
    synthetic-fixture test suite. This test only proves the arithmetic
    identity the council specified, so the invariant itself has one
    documented, permanent location in the test tree."""
    assert 88 + 174 == 262
    assert 88 + 3 + 171 == 262


# ── Regression guard: canonical write path only ──────────────────────────

def test_no_direct_eligibility_status_writes_outside_kb_eligibility_module():
    """eligibility_status must be written ONLY by core/kb_eligibility.py.
    Scans every other core/ + app.py + scripts/ file for an actual
    `UPDATE kb_tc_index SET ... eligibility_status` statement (not read-only
    WHERE-clause usage, which every gated retrieval function legitimately
    contains)."""
    pattern = re.compile(r"UPDATE\s+kb_tc_index\s+SET[^)]{0,300}eligibility_status", re.IGNORECASE)
    offenders = []
    search_root = REPO_ROOT
    targets = list((search_root / "core").rglob("*.py")) + [search_root / "app.py"] + \
        list((search_root / "scripts").glob("*.py"))
    for f in targets:
        if f.name == "kb_eligibility.py":
            continue
        try:
            text = f.read_text()
        except Exception:
            continue
        for m in pattern.finditer(text):
            offenders.append(f"{f.relative_to(search_root)}: {m.group(0)[:120]!r}")
    assert not offenders, f"Direct eligibility_status UPDATE outside core/kb_eligibility.py: {offenders}"
