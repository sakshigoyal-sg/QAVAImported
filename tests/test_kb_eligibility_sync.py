"""
Wave 3 Packet 1A (ADR-076) — canonical sync/reconcile/readiness/rollback
tests, including the durable-operation failure-injection tests that prove
the "reconciliation re-promotes a rejected entry from stale JSON" bug is
fixed. Isolated temp-DB + temp-KB-directory fixtures only.
"""
import json
from pathlib import Path

import pytest

import core.database as _database
import core.knowledge_base as _kb_module
import core.kb_eligibility as _elig


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_kb_eligibility_sync_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)

    tg_dir = tmp_path / "kb" / "test_generation"
    tg_dir.mkdir(parents=True)
    monkeypatch.setattr(_kb_module, "SUBDIR_TG", tg_dir)
    monkeypatch.setattr(_kb_module, "SUBDIR_IA", tmp_path / "kb" / "impact_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_VA", tmp_path / "kb" / "video_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_TR", tmp_path / "kb" / "training")
    monkeypatch.setattr(_elig, "OVERRIDES_FILE", tmp_path / "overrides.json")

    _database.init_kb_index()
    yield {"db_path": db_path, "tg_dir": tg_dir}


def _write_kb_json(tg_dir, kb_id, review_status=None, verified=False):
    fname = tg_dir / f"kb_{kb_id[:8]}_Test_AUTO.json"
    data = {"kb_id": kb_id, "verified_by_human": verified}
    if review_status is not None:
        data["review_status"] = review_status
    fname.write_text(json.dumps(data))
    return fname


def _index_row(kb_id, module="Transportation Management", tc_name="Create Sales Order Test", source_filename=""):
    from core.database import index_test_cases_sync
    return index_test_cases_sync(
        kb_id, module, "AUTO", "Proc",
        [{
            "tc_name": tc_name, "test_type": "Positive",
            "steps": [
                {"action": "Navigate to the relevant work area screen.",
                 "expected_result": "Work area loads correctly as expected."},
                {"action": "Enter required test data values into the form.",
                 "expected_result": "Data is accepted without any validation errors."},
            ],
            "expected_result": "The final expected business outcome occurs exactly as specified here.",
        }],
        source_filename,
    )


def _row_status(kb_id):
    conn = _elig._conn()
    try:
        row = conn.execute(
            "SELECT eligibility_status, eligibility_reason FROM kb_tc_index WHERE kb_entry_id=?", (kb_id,)
        ).fetchone()
        return (row["eligibility_status"], row["eligibility_reason"]) if row else (None, None)
    finally:
        conn.close()


# ── sync_eligibility_for_kb_entry ────────────────────────────────────────

def test_sync_pending_to_eligible(_isolated_env):
    kb_id = "sync-0001"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id)
    r = _elig.sync_eligibility_for_kb_entry(kb_id)
    assert r["ok"] and r["status"] == "ELIGIBLE" and r["rows_updated"] == 1
    assert _row_status(kb_id) == ("ELIGIBLE", "kb_review_approved")


def test_sync_pending_to_quarantined(_isolated_env):
    kb_id = "sync-0002"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="rejected", verified=False)
    _index_row(kb_id)
    r = _elig.sync_eligibility_for_kb_entry(kb_id)
    assert r["status"] == "QUARANTINED"
    assert _row_status(kb_id)[0] == "QUARANTINED"


def test_sync_eligible_to_quarantined_after_later_rejection(_isolated_env):
    kb_id = "sync-0003"
    f = _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id)
    _elig.sync_eligibility_for_kb_entry(kb_id)
    assert _row_status(kb_id)[0] == "ELIGIBLE"
    f.write_text(json.dumps({"kb_id": kb_id, "verified_by_human": True, "review_status": "rejected"}))
    _elig.sync_eligibility_for_kb_entry(kb_id)
    assert _row_status(kb_id)[0] == "QUARANTINED"


def test_repeated_sync_is_idempotent_no_op(_isolated_env):
    kb_id = "sync-0004"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id)
    r1 = _elig.sync_eligibility_for_kb_entry(kb_id)
    assert r1["rows_updated"] == 1
    r2 = _elig.sync_eligibility_for_kb_entry(kb_id)
    assert r2["rows_updated"] == 0
    assert r2["rows_unchanged"] == 1


def test_multiple_indexed_rows_for_one_kb_entry_all_update_together(_isolated_env):
    kb_id = "sync-0005"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id, tc_name="Create Sales Order Test")
    _index_row(kb_id, tc_name="Approve Sales Order Test")
    r = _elig.sync_eligibility_for_kb_entry(kb_id)
    assert r["rows_updated"] == 2
    conn = _elig._conn()
    try:
        rows = conn.execute("SELECT eligibility_status FROM kb_tc_index WHERE kb_entry_id=?", (kb_id,)).fetchall()
    finally:
        conn.close()
    assert all(r["eligibility_status"] == "ELIGIBLE" for r in rows)


def test_missing_backing_entry_quarantines(_isolated_env):
    kb_id = "sync-missing"
    _index_row(kb_id)
    r = _elig.sync_eligibility_for_kb_entry(kb_id)
    assert (r["status"], r["reason"]) == ("QUARANTINED", "no_backing_kb_entry")


# ── force_quarantine ──────────────────────────────────────────────────────

def test_force_quarantine_unconditional(_isolated_env):
    kb_id = "force-0001"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id)
    _elig.sync_eligibility_for_kb_entry(kb_id)
    assert _row_status(kb_id)[0] == "ELIGIBLE"
    r = _elig.force_quarantine(kb_id, reason="kb_review_rejected_pending_json")
    assert r["ok"] and r["rows_updated"] == 1
    assert _row_status(kb_id) == ("QUARANTINED", "kb_review_rejected_pending_json")


# ── Durable rejection: the actual bug fix ────────────────────────────────

def test_unresolved_reject_operation_blocks_reconciliation_from_stale_json(_isolated_env):
    """The exact scenario the council flagged: force_quarantine succeeds,
    the JSON write is never completed (simulated — JSON still says
    approved), and a PENDING/FAILED REJECT operation is outstanding.
    reconcile() must NOT derive from the stale 'approved' JSON and must NOT
    re-promote the row to ELIGIBLE."""
    kb_id = "reject-bug-0001"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id)
    _elig.sync_eligibility_for_kb_entry(kb_id)
    assert _row_status(kb_id)[0] == "ELIGIBLE"

    # Simulate reject_entry()'s durable ordering: create the operation,
    # quarantine first — but the JSON write never happens (simulating a
    # crash/failure between the two steps). JSON still says "approved".
    op_id = _elig.create_operation(kb_id, "REJECT", "reviewer-1")
    _elig.force_quarantine(kb_id, reason="kb_review_rejected_pending_json", actor="reviewer-1")
    _elig.mark_operation_failed(op_id, "simulated JSON write failure")
    assert _row_status(kb_id)[0] == "QUARANTINED"

    # A subsequent reconciliation run (e.g. after a restart) must NOT
    # re-promote this to ELIGIBLE just because the JSON still says approved.
    _elig.reconcile()
    assert _row_status(kb_id)[0] == "QUARANTINED", (
        "BUG: reconciliation derived from stale KB JSON and re-exposed "
        "content an administrator attempted to reject"
    )

    unresolved = _elig.get_unresolved_operation(kb_id, "REJECT")
    assert unresolved is not None and unresolved["state"] == "FAILED"


def test_reconciliation_after_simulated_restart_still_respects_unresolved_reject(_isolated_env):
    """Same as above but simulating a fresh process (no in-memory state) —
    reconcile() reads only the operations table, so this must hold across
    a restart, not just within one call chain."""
    kb_id = "reject-bug-0002"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id)
    _elig.sync_eligibility_for_kb_entry(kb_id)

    op_id = _elig.create_operation(kb_id, "REJECT", "reviewer-1")
    _elig.force_quarantine(kb_id, reason="kb_review_rejected_pending_json", actor="reviewer-1")
    _elig.mark_operation_failed(op_id, "simulated crash")

    # Fresh call, no shared state beyond the DB — simulates a restart.
    result = _elig.reconcile(module="Transportation Management", actor="restart_reconcile")
    assert result["checked"] >= 1
    assert _row_status(kb_id)[0] == "QUARANTINED"


def test_retry_of_failed_reject_operation_succeeds(_isolated_env):
    kb_id = "reject-retry-0001"
    f = _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id)
    op_id = _elig.create_operation(kb_id, "REJECT", "reviewer-1")
    _elig.force_quarantine(kb_id, reason="kb_review_rejected_pending_json", actor="reviewer-1")
    _elig.mark_operation_failed(op_id, "simulated failure")

    # Retry: re-create (reuses the same op row), write the JSON this time,
    # and complete it.
    op_id_2 = _elig.create_operation(kb_id, "REJECT", "reviewer-1")
    assert op_id_2 == op_id  # reused, not duplicated
    f.write_text(json.dumps({"kb_id": kb_id, "verified_by_human": False, "review_status": "rejected"}))
    r = _elig.sync_eligibility_for_kb_entry(kb_id, actor="reviewer-1")
    assert r["ok"]
    _elig.mark_operation_completed(op_id)

    conn = _elig._conn()
    try:
        row = conn.execute(
            "SELECT state, retry_count FROM kb_review_sync_operations WHERE operation_id=?", (op_id,)
        ).fetchone()
    finally:
        conn.close()
    assert row["state"] == "COMPLETED"
    assert row["retry_count"] == 1


# ── Readiness gate ────────────────────────────────────────────────────────

def test_readiness_false_with_pending_rows(_isolated_env):
    kb_id = "ready-0001"
    _index_row(kb_id)  # never synced -> stays PENDING_REVIEW
    r = _elig.check_eligibility_readiness()
    assert r["ready"] is False
    assert r["pending_review_count"] >= 1
    assert "Transportation Management" in r["pending_by_module"]


def test_readiness_true_with_zero_pending(_isolated_env):
    kb_id = "ready-0002"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id)
    _elig.sync_eligibility_for_kb_entry(kb_id)
    r = _elig.check_eligibility_readiness()
    assert r["ready"] is True
    assert r["pending_review_count"] == 0


# ── Migration-run snapshot + exact rollback ──────────────────────────────

def test_rollback_restores_exact_prior_values_not_blanket_eligible(_isolated_env):
    kb_id_eligible = "rb-0001"
    kb_id_quarantined = "rb-0002"
    _write_kb_json(_isolated_env["tg_dir"], kb_id_eligible, review_status="approved", verified=True)
    _index_row(kb_id_eligible, tc_name="Eligible TC")
    _index_row(kb_id_quarantined, tc_name="Quarantined TC")  # no backing entry

    run_id = "test-run-001"
    conn = _elig._conn()
    try:
        ids = [r["id"] for r in conn.execute("SELECT id FROM kb_tc_index").fetchall()]
    finally:
        conn.close()
    _elig.snapshot_rows(run_id, ids)

    _elig.sync_eligibility_for_kb_entry(kb_id_eligible)
    _elig.sync_eligibility_for_kb_entry(kb_id_quarantined)
    assert _row_status(kb_id_eligible)[0] == "ELIGIBLE"
    assert _row_status(kb_id_quarantined)[0] == "QUARANTINED"

    result = _elig.rollback_run(run_id)
    assert result["ok"] and result["restored"] == 2
    # Both restored to their PRE-change value (PENDING_REVIEW, the schema
    # default at snapshot time) — never blanket-set to ELIGIBLE, which
    # would have re-exposed the quarantined row.
    assert _row_status(kb_id_eligible)[0] == "PENDING_REVIEW"
    assert _row_status(kb_id_quarantined)[0] == "PENDING_REVIEW"


def test_rollback_unknown_run_id_returns_error(_isolated_env):
    result = _elig.rollback_run("no-such-run")
    assert result["ok"] is False


# ── Backfill dry-run / apply (synthetic) ─────────────────────────────────

def test_dry_run_report_projects_correctly(_isolated_env):
    kb_id_a = "dr-0001"
    kb_id_b = "dr-0002"
    _write_kb_json(_isolated_env["tg_dir"], kb_id_a, review_status="approved", verified=True)
    _index_row(kb_id_a, module="Test Module", tc_name="First Test Case Name")
    _index_row(kb_id_b, module="Test Module", tc_name="Second Test Case Name")  # no backing entry
    report = _elig.dry_run_report(modules=["Test Module"])
    r = report["Test Module"]
    assert r["current_total"] == 2
    assert r["projected_eligible"] == 1
    assert r["projected_quarantined"] == 1
    assert r["regression"] is True  # 1 eligible < 2 current total


def test_apply_backfill_skips_entries_with_unresolved_operation(_isolated_env):
    kb_id = "apply-0001"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id, module="Test Module 2")
    _elig.create_operation(kb_id, "REJECT", "reviewer-1")  # left unresolved

    result = _elig.apply_backfill("apply-run-1", ["Test Module 2"])
    assert kb_id in result["skipped_entries"]
    assert _row_status(kb_id)[0] == "PENDING_REVIEW"  # untouched, not force-classified


def test_apply_backfill_is_non_destructive(_isolated_env):
    kb_id = "apply-0002"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id, module="Test Module 3")
    before = _elig.dry_run_report(modules=["Test Module 3"])["Test Module 3"]["current_total"]
    _elig.apply_backfill("apply-run-2", ["Test Module 3"])
    after = _elig.dry_run_report(modules=["Test Module 3"])["Test Module 3"]["current_total"]
    assert before == after


# ── Expired-override clear action ────────────────────────────────────────

def test_clear_expired_override_reevaluates_and_audits(_isolated_env, monkeypatch):
    kb_id = "expired-clear-0001"
    _write_kb_json(_isolated_env["tg_dir"], kb_id, review_status="approved", verified=True)
    _index_row(kb_id)
    overrides_path = _elig.OVERRIDES_FILE
    overrides_path.write_text(json.dumps({"_meta": {}, "overrides": [
        {"kb_entry_id": kb_id, "status": "QUARANTINED", "reason": "uncertain_navigation_content",
         "rationale": "test", "actor": "tester", "recorded_at": "2020-01-01",
         "expires_at": "2020-06-01T00:00:00Z"},
    ]}))
    _elig.sync_eligibility_for_kb_entry(kb_id)
    assert _row_status(kb_id)[0] == "PENDING_REVIEW"  # expired override forced this

    # Operator removes the (expired) override entry from the governed file —
    # the durable decision — then triggers the audited re-evaluation.
    overrides_path.write_text(json.dumps({"_meta": {}, "overrides": []}))
    result = _elig.clear_expired_override_and_reevaluate(kb_id, actor="admin-1")
    assert result["ok"]
    assert _row_status(kb_id)[0] == "ELIGIBLE"  # Layer A now applies cleanly
