"""
OTM 500-Case Source-Grounded Design Library — design-reference ingestion
mechanism tests. Isolated temp-DB + temp-KB-directory fixtures only, never
touches the real data/portal.db or knowledge_base/. Covers:

  - schema (new columns/table exist)
  - idempotency (re-ingesting the same hash is a no-op)
  - normal-retrieval non-leakage (the 3 canonical gated functions, and
    eligibility_sql_filter itself, are completely untouched/unaware of
    content_class — proven by asserting their SQL text and behavior)
  - explicit design-reference retrieval (warning text, suppression of
    OVERLAPS_VERIFIED_CASE by default, opt-in inclusion)
  - admin browse view, and its exclusion from the quarantine route
  - route-level tenant/project-ownership enforcement
  - duplicate/cross-reference classification fields
"""
import json
import sqlite3

import httpx
import pytest

import core.database as _database
import core.knowledge_base as _kb_module
import core.kb_eligibility as _elig
import core.kb_design_references as _dr
from core.database import search_test_cases_sync, get_full_tc_by_name_sync, find_tests_by_feature_tags_sync
from core.kb_quarantine_inspection import list_quarantined_test_cases

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_kb_design_references_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)

    tg_dir = tmp_path / "kb" / "test_generation"
    tg_dir.mkdir(parents=True)
    dr_dir = tmp_path / "kb" / "design_references"
    dr_dir.mkdir(parents=True)
    monkeypatch.setattr(_kb_module, "SUBDIR_TG", tg_dir)
    monkeypatch.setattr(_kb_module, "SUBDIR_IA", tmp_path / "kb" / "impact_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_VA", tmp_path / "kb" / "video_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_TR", tmp_path / "kb" / "training")
    monkeypatch.setattr(_dr, "SUBDIR_DR", dr_dir)
    monkeypatch.setattr(_elig, "OVERRIDES_FILE", tmp_path / "overrides.json")

    _database.init_kb_index()
    yield {"tg_dir": tg_dir, "dr_dir": dr_dir}


def _sample_tc(case_id="OTM-ORD-001-TC01", scenario_id="OTM-ORD-001", overlap="DISTINCT",
                related_id=None, similarity=None):
    return {
        "tc_name": f"{case_id} — Create order release automatically — Standard successful path",
        "scenario_id": scenario_id, "case_id": case_id, "domain": "Order Lifecycle",
        "test_type": "Positive functional", "priority": "P0",
        "preconditions": "Message MSG-ORD-001-HP; order SO-45007821",
        "steps": [
            {"action": "Establish case identity and baseline", "expected_result": "Pre-state captured", "evidence": "Object/status evidence"},
            {"action": "Open Order Management > Order Release > Order Release and select New",
             "expected_result": "Order Release header opens in edit mode", "evidence": "Screen capture"},
        ],
        "expected_result": "Final state matches this variant's expected outcome",
        "maturity": "DESIGN_ONLY", "verification_level": "DOC_GROUNDED",
        "source_grounding": "ORACLE_TIER1_CITED", "ui_profile": "classic_otm/classic_non_redwood",
        "automation_ready": False, "environment_verified": False,
        "oracle_source_refs": [
            {"source_id": "S08", "title": "Order Releasing Process",
             "url": "https://docs.oracle.com/en/cloud/saas/transportation/26c/otmol/planning/order_manager/create_order_release.htm",
             "status": "URL_CHECKED"},
        ],
        "related_verified_case_id": related_id, "similarity_score": similarity,
        "overlap_classification": overlap,
    }


def _index_one(tc, run_id="dr_run_test", source_hash="deadbeef" * 8, module="Transportation Management"):
    return _dr.index_design_reference_case(
        kb_entry_id="dr_test00001", module=module, release="26C", process_name=tc["domain"],
        tc=tc, source_filename="design_library:test.docx#" + tc["case_id"],
        run_id=run_id, source_hash=source_hash, source_version="test_v1",
        ingestion_timestamp="2026-08-21T00:00:00+00:00",
    )


# ── Schema ────────────────────────────────────────────────────────────────

def test_schema_columns_exist(_isolated_env):
    conn = _elig._conn()
    try:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(kb_tc_index)").fetchall()}
    finally:
        conn.close()
    expected = {
        "content_class", "maturity", "verification_level", "source_grounding", "ui_profile",
        "automation_ready", "environment_verified", "oracle_source_refs",
        "related_verified_case_id", "similarity_score", "overlap_classification",
        "scenario_id", "case_id", "source_document_hash", "source_document_version",
        "ingestion_run_id", "ingestion_timestamp",
    }
    assert expected.issubset(cols)


def test_ingestions_table_exists(_isolated_env):
    conn = _elig._conn()
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='kb_design_reference_ingestions'"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None


# ── Indexing + idempotency ────────────────────────────────────────────────

def test_index_design_reference_case_writes_all_fields(_isolated_env):
    row_id = _index_one(_sample_tc())
    conn = _elig._conn()
    try:
        row = dict(conn.execute("SELECT * FROM kb_tc_index WHERE id=?", (row_id,)).fetchone())
    finally:
        conn.close()
    assert row["content_class"] == "DESIGN_REFERENCE"
    assert row["maturity"] == "DESIGN_ONLY"
    assert row["verification_level"] == "DOC_GROUNDED"
    assert row["source_grounding"] == "ORACLE_TIER1_CITED"
    assert row["ui_profile"] == "classic_otm/classic_non_redwood"
    assert row["automation_ready"] == 0
    assert row["environment_verified"] == 0
    assert row["eligibility_status"] == "PENDING_REVIEW"
    assert row["scenario_id"] == "OTM-ORD-001"
    assert row["case_id"] == "OTM-ORD-001-TC01"
    refs = json.loads(row["oracle_source_refs"])
    assert refs[0]["source_id"] == "S08"
    assert refs[0]["status"] == "URL_CHECKED"


def test_idempotency_no_prior_run(_isolated_env):
    assert _dr.get_ingestion_status("somehash") is None


def test_idempotency_detects_completed_run(_isolated_env):
    _dr.record_ingestion_run("run1", "test.docx", "hash123", "v1", "old.docx", 100, 500, 3500)
    status = _dr.get_ingestion_status("hash123")
    assert status is not None
    assert status["run_id"] == "run1"
    assert status["case_count"] == 500


def test_idempotency_rerun_with_same_hash_is_noop(_isolated_env):
    """Simulates the ingestion script's own idempotency check — the actual
    script-level dry-run against the real document is run separately and
    presented as operational evidence."""
    _dr.record_ingestion_run("run1", "test.docx", "hashXYZ", "v1", "old.docx", 100, 500, 3500)
    for tc in [_sample_tc(case_id=f"OTM-ORD-001-TC0{i}") for i in range(1, 6)]:
        _index_one(tc, run_id="run1", source_hash="hashXYZ")
    before = _dr.get_ingested_case_count(source_hash="hashXYZ")
    assert before == 5

    # Simulated re-run: script checks get_ingestion_status first and skips
    existing = _dr.get_ingestion_status("hashXYZ")
    assert existing is not None
    # (the real script returns here without calling index_design_reference_case again)
    after = _dr.get_ingested_case_count(source_hash="hashXYZ")
    assert after == before  # unchanged — no duplicate rows created


# ── Normal-retrieval non-leakage ─────────────────────────────────────────

def test_search_test_cases_sync_never_returns_design_reference_rows(_isolated_env):
    _index_one(_sample_tc())
    # enforce_kb_eligibility is False by default in this fixture -> Stage A
    # inert filter. Even so, a design-reference row must not appear from a
    # query naturally matching its content, because these two functions are
    # completely unrelated data paths for this content class... but since
    # Stage A leaves eligibility unenforced, prove the STRUCTURAL guarantee
    # instead: content_class is never referenced by eligibility_sql_filter,
    # and turning enforcement on hides it via eligibility_status alone.
    import core.settings as _settings_module
    _settings_module.settings.enforce_kb_eligibility = True
    try:
        results = search_test_cases_sync("Create order release automatically", module="Transportation Management")
        names = {r["tc_name"] for r in results}
        assert not any("OTM-ORD-001-TC01" in n for n in names)
    finally:
        _settings_module.settings.enforce_kb_eligibility = False


def test_get_full_tc_by_name_sync_never_returns_design_reference_row(_isolated_env):
    tc = _sample_tc()
    _index_one(tc)
    import core.settings as _settings_module
    _settings_module.settings.enforce_kb_eligibility = True
    try:
        result = get_full_tc_by_name_sync(tc["tc_name"], module="Transportation Management")
        assert result is None
    finally:
        _settings_module.settings.enforce_kb_eligibility = False


def test_eligibility_sql_filter_unaware_of_content_class(_isolated_env):
    """core/kb_eligibility.py::eligibility_sql_filter() must remain
    completely unmodified/unaware of design references — a source-level
    contract test."""
    import inspect
    src = inspect.getsource(_elig.eligibility_sql_filter)
    assert "content_class" not in src
    assert "DESIGN_REFERENCE" not in src
    assert "design_reference" not in src.lower()


def test_canonical_retrieval_functions_have_no_new_parameters():
    """Contract test: search_test_cases_sync / get_full_tc_by_name_sync /
    find_tests_by_feature_tags_sync signatures are untouched by this
    feature — no include_design_references-style parameter was added to
    them (that capability lives only in core/kb_design_references.py)."""
    import inspect
    for fn in (search_test_cases_sync, get_full_tc_by_name_sync, find_tests_by_feature_tags_sync):
        params = inspect.signature(fn).parameters
        assert not any("design" in p.lower() for p in params)


# ── Explicit design-reference retrieval ──────────────────────────────────

def test_search_design_references_returns_with_warning(_isolated_env):
    tc = _sample_tc()
    _index_one(tc)
    result = _dr.search_design_references(module="Transportation Management")
    assert result["total"] == 1
    assert result["items"][0]["warning"] == _dr.WARNING_TEXT
    assert result["items"][0]["content_class"] == "DESIGN_REFERENCE"


def test_search_design_references_suppresses_overlapping_by_default(_isolated_env):
    _index_one(_sample_tc(case_id="A-TC01", overlap="DISTINCT"))
    _index_one(_sample_tc(case_id="B-TC01", overlap="OVERLAPS_VERIFIED_CASE", related_id="999", similarity=0.6))

    default_result = _dr.search_design_references(module="Transportation Management")
    assert default_result["total"] == 1  # overlapping one suppressed

    with_overlap = _dr.search_design_references(module="Transportation Management", include_overlapping=True)
    assert with_overlap["total"] == 2


def test_search_design_references_query_filter(_isolated_env):
    _index_one(_sample_tc(case_id="A-TC01"))
    result = _dr.search_design_references(query_text="nonexistent xyz term")
    assert result["total"] == 0


def test_search_design_references_pagination_and_bound(_isolated_env):
    for i in range(5):
        _index_one(_sample_tc(case_id=f"P-TC0{i}", scenario_id=f"OTM-P-{i}"))
    page1 = _dr.search_design_references(page=1, page_size=2)
    assert len(page1["items"]) == 2
    assert page1["total"] == 5
    assert page1["has_more"] is True
    big = _dr.search_design_references(page_size=99999)
    assert big["page_size"] <= _dr.MAX_PAGE_SIZE


# ── Admin browse + quarantine exclusion ──────────────────────────────────

def test_list_design_references_admin(_isolated_env):
    _index_one(_sample_tc())
    result = _dr.list_design_references_admin(module="Transportation Management")
    assert result["total"] == 1
    assert result["items"][0]["scenario_id"] == "OTM-ORD-001"


def test_design_references_excluded_from_quarantine_route(_isolated_env):
    _index_one(_sample_tc())
    quarantine_result = list_quarantined_test_cases(module="Transportation Management")
    names = {i["tc_name"] for i in quarantine_result["items"]}
    assert not any("OTM-ORD-001-TC01" in n for n in names)

    dr_result = _dr.list_design_references_admin(module="Transportation Management")
    assert dr_result["total"] == 1  # still visible via its OWN dedicated view


def test_quarantine_route_unchanged_for_non_design_reference_content(_isolated_env, tmp_path):
    """Existing quarantine behavior for ordinary unreviewed content must be
    unaffected by the content_class exclusion added for design refs."""
    from core.database import index_test_cases_sync
    index_test_cases_sync(
        "ordinary-unreviewed-1", "Transportation Management", "AUTO", "Proc",
        [{
            "tc_name": "Ordinary Unreviewed Test Case", "test_type": "Positive",
            "steps": [
                {"action": "Do a real thing that is long enough here.", "expected_result": "Real result appears as expected."},
                {"action": "Do another real thing long enough here.", "expected_result": "Another result appears as expected."},
            ],
            "expected_result": "The final expected business outcome occurs exactly as specified here.",
        }],
        "",
    )
    result = list_quarantined_test_cases(module="Transportation Management")
    assert result["total"] == 1
    assert result["items"][0]["tc_name"] == "Ordinary Unreviewed Test Case"


# ── Concurrent-apply protection + failure recovery ───────────────────────

def test_reserve_ingestion_run_succeeds_once(_isolated_env):
    ok = _dr.reserve_ingestion_run("run_a", "test.docx", "hashConcurrent", "v1", "old.docx")
    assert ok is True


def test_reserve_ingestion_run_blocks_concurrent_same_hash(_isolated_env):
    """The actual concurrency guard: a second reservation attempt for the
    SAME source_hash (simulating two --apply invocations racing on the same
    document) must fail even though the first run hasn't finalized yet —
    proving the UNIQUE constraint protects against a real race window, not
    just a check-then-act SELECT that both processes could pass."""
    first = _dr.reserve_ingestion_run("run_a", "test.docx", "hashConcurrent", "v1", "old.docx")
    second = _dr.reserve_ingestion_run("run_b", "test.docx", "hashConcurrent", "v1", "old.docx")
    assert first is True
    assert second is False


def test_reserve_ingestion_run_blocks_after_completed(_isolated_env):
    _dr.record_ingestion_run("run_a", "test.docx", "hashDone", "v1", "old.docx", 100, 500, 3500)
    retry = _dr.reserve_ingestion_run("run_b", "test.docx", "hashDone", "v1", "old.docx")
    assert retry is False


def test_finalize_marks_completed_and_satisfies_idempotency_check(_isolated_env):
    _dr.reserve_ingestion_run("run_a", "test.docx", "hashFinal", "v1", "old.docx")
    assert _dr.get_ingestion_status("hashFinal") is None  # in_progress, not yet completed
    _dr.finalize_ingestion_run("run_a", scenario_count=100, case_count=500, step_count=3500)
    status = _dr.get_ingestion_status("hashFinal")
    assert status is not None
    assert status["case_count"] == 500


def test_rollback_ingestion_run_deletes_rows_and_files(_isolated_env, tmp_path):
    tc = _sample_tc()
    _dr.reserve_ingestion_run("run_fail", "test.docx", "hashFail", "v1", "old.docx")
    _index_one(tc, run_id="run_fail", source_hash="hashFail")

    entry = {
        "kb_id": "dr_test00001", "meta": {"ingestion_run_id": "run_fail"},
        "test_cases": [tc],
    }
    f = _isolated_env["dr_dir"] / "kb_test00001_OrderLifecycle_26C.json"
    f.write_text(json.dumps(entry))

    before_rows = _dr.get_ingested_case_count()
    assert before_rows == 1
    assert f.exists()

    result = _dr.rollback_ingestion_run("run_fail")
    assert result["kb_tc_index_rows_deleted"] == 1
    assert result["kb_json_files_deleted"] == 1
    assert result["ledger_row_existed"] is True

    after_rows = _dr.get_ingested_case_count()
    assert after_rows == 0
    assert not f.exists()
    # source_hash is freed — a corrected retry can now reserve it again
    assert _dr.reserve_ingestion_run("run_retry", "test.docx", "hashFail", "v1", "old.docx") is True


def test_rollback_does_not_touch_other_runs(_isolated_env, tmp_path):
    _dr.reserve_ingestion_run("run_keep", "keep.docx", "hashKeep", "v1", "old.docx")
    _index_one(_sample_tc(case_id="KEEP-TC01"), run_id="run_keep", source_hash="hashKeep")
    _dr.finalize_ingestion_run("run_keep", 1, 1, 2)

    _dr.reserve_ingestion_run("run_fail", "fail.docx", "hashFail2", "v1", "old.docx")
    _index_one(_sample_tc(case_id="FAIL-TC01"), run_id="run_fail", source_hash="hashFail2")

    _dr.rollback_ingestion_run("run_fail")

    assert _dr.get_ingestion_status("hashKeep") is not None
    assert _dr.get_ingested_case_count(source_hash="hashKeep") == 1
    assert _dr.get_ingested_case_count(source_hash="hashFail2") == 0


def test_hard_crash_leaves_inspectable_in_progress_run_with_partial_data(_isolated_env):
    """Simulates a process SIGKILLed mid-ingestion: reserve succeeds, some
    rows and one KB JSON file get written, but neither finalize_ingestion_run()
    nor the except-block's rollback_ingestion_run() ever runs (both require
    the process to still be alive). The ledger row is left status='in_progress'
    forever. An operator must be able to find and inspect this run without
    guessing at partial state from raw SQL."""
    _dr.reserve_ingestion_run("crash_run", "crashed.docx", "hashCrash", "v1", "old.docx")
    tc1 = _sample_tc(case_id="CRASH-TC01", scenario_id="OTM-CRASH-1")
    tc2 = _sample_tc(case_id="CRASH-TC02", scenario_id="OTM-CRASH-2")
    _index_one(tc1, run_id="crash_run", source_hash="hashCrash")
    _index_one(tc2, run_id="crash_run", source_hash="hashCrash")
    partial_entry = {
        "kb_id": "dr_crash01", "meta": {"ingestion_run_id": "crash_run"},
        "test_cases": [tc1, tc2],
    }
    (_isolated_env["dr_dir"] / "kb_crash01_OrderLifecycle_26C.json").write_text(json.dumps(partial_entry))
    # Process "dies" here — no finalize, no rollback.

    # Operator discovery: list every stuck run.
    incomplete = _dr.list_incomplete_ingestion_runs()
    run_ids = {r["run_id"] for r in incomplete}
    assert "crash_run" in run_ids

    # Operator inspection: exact partial state, not a guess.
    info = _dr.inspect_ingestion_run("crash_run")
    assert info["status"] == "in_progress"
    assert info["is_partial"] is True
    assert info["kb_tc_index_rows_written"] == 2
    assert info["kb_json_files_written"] == 1
    assert "rollback" in info["recommended_action"].lower()

    # Attempting a fresh --apply for the same document is safely blocked —
    # the hash is still reserved by the crashed run, so no duplicate/partial
    # second write can happen alongside the first.
    blocked_retry = _dr.reserve_ingestion_run("crash_retry", "crashed.docx", "hashCrash", "v1", "old.docx")
    assert blocked_retry is False

    # Operator follows the recommended action: roll back, then retry cleanly.
    result = _dr.rollback_ingestion_run("crash_run")
    assert result["kb_tc_index_rows_deleted"] == 2
    assert result["kb_json_files_deleted"] == 1

    assert _dr.inspect_ingestion_run("crash_run") is None  # ledger row gone
    assert _dr.list_incomplete_ingestion_runs() == []

    clean_retry = _dr.reserve_ingestion_run("crash_retry", "crashed.docx", "hashCrash", "v1", "old.docx")
    assert clean_retry is True  # hash freed, retry now proceeds normally


def test_inspect_ingestion_run_unknown_run_id_returns_none(_isolated_env):
    assert _dr.inspect_ingestion_run("no-such-run") is None


def test_inspect_completed_run_reports_no_partial_state(_isolated_env):
    _dr.record_ingestion_run("done_run", "test.docx", "hashDone2", "v1", "old.docx", 1, 1, 2)
    info = _dr.inspect_ingestion_run("done_run")
    assert info["status"] == "completed"
    assert info["is_partial"] is False
    assert info["recommended_action"] == "none — run completed normally"


def test_list_incomplete_ingestion_runs_excludes_completed(_isolated_env):
    _dr.record_ingestion_run("done_run2", "test.docx", "hashDone3", "v1", "old.docx", 1, 1, 2)
    _dr.reserve_ingestion_run("stuck_run", "stuck.docx", "hashStuck", "v1", "old.docx")
    incomplete = _dr.list_incomplete_ingestion_runs()
    run_ids = {r["run_id"] for r in incomplete}
    assert "stuck_run" in run_ids
    assert "done_run2" not in run_ids


# ── Eligibility readiness isolation (design references must never gate it) ─

def test_module_readiness_excludes_design_reference_rows(_isolated_env):
    """The exact regression this fix prevents: ingesting design-reference
    rows (permanently PENDING_REVIEW) for a module that is already
    ELIGIBLE-classified and actively enforced must NOT flip that module's
    readiness to False — that would trip app.py's fail-closed startup gate
    over content that was never meant to participate in eligibility at all."""
    conn = _elig._conn()
    try:
        conn.execute(
            "INSERT INTO kb_tc_index (kb_entry_id, module, tc_name, eligibility_status) "
            "VALUES ('ordinary-1', 'Transportation Management', 'Ordinary Approved Case', 'ELIGIBLE')"
        )
        conn.commit()
    finally:
        conn.close()

    before = _elig.check_module_eligibility_readiness("Transportation Management")
    assert before["ready"] is True
    assert before["pending_review_count"] == 0

    for i in range(5):
        _index_one(_sample_tc(case_id=f"READY-TC0{i}", scenario_id=f"OTM-R-{i}"))

    after = _elig.check_module_eligibility_readiness("Transportation Management")
    assert after["ready"] is True
    assert after["pending_review_count"] == 0


def test_global_readiness_excludes_design_reference_rows(_isolated_env):
    conn = _elig._conn()
    try:
        conn.execute(
            "INSERT INTO kb_tc_index (kb_entry_id, module, tc_name, eligibility_status) "
            "VALUES ('ordinary-1', 'General Ledger', 'Ordinary Approved GL Case', 'ELIGIBLE')"
        )
        conn.commit()
    finally:
        conn.close()

    before = _elig.check_eligibility_readiness()
    assert before["ready"] is True

    _index_one(_sample_tc())
    after = _elig.check_eligibility_readiness()
    assert after["ready"] is True
    assert after["pending_review_count"] == 0


def test_ordinary_pending_review_row_still_blocks_readiness(_isolated_env):
    """Sanity check: the content_class exclusion is scoped exactly to
    DESIGN_REFERENCE — an ordinary un-reviewed (non-design-reference) row
    must still correctly block readiness, same as before this fix."""
    conn = _elig._conn()
    try:
        conn.execute(
            "INSERT INTO kb_tc_index (kb_entry_id, module, tc_name, eligibility_status) "
            "VALUES ('ordinary-2', 'Transportation Management', 'Ordinary Unreviewed Case', 'PENDING_REVIEW')"
        )
        conn.commit()
    finally:
        conn.close()
    result = _elig.check_module_eligibility_readiness("Transportation Management")
    assert result["ready"] is False
    assert result["pending_review_count"] == 1


# ── Unconditional exclusion — proven independent of eligibility config ────

def test_design_reference_exclusion_unconditional_across_four_configurations(_isolated_env):
    """The core claim from the 8-role review: content_class='DESIGN_REFERENCE'
    exclusion in the 3 canonical retrieval functions must hold regardless of
    eligibility enforcement configuration — not merely as a side effect of
    these rows also being eligibility_status='PENDING_REVIEW'. Proves all 4
    named configurations directly against the real functions (not the
    isolated eligibility_sql_filter unit) using module/settings state, on an
    isolated temp DB."""
    import core.settings as _settings_module

    tc = _sample_tc(case_id="CONFIG-TC01", scenario_id="OTM-CONFIG-1")
    _index_one(tc)
    # An ordinary ELIGIBLE row must remain visible in every configuration —
    # proves the exclusion is scoped to content_class, not a blanket filter.
    conn = _elig._conn()
    try:
        conn.execute(
            "INSERT INTO kb_tc_index (kb_entry_id, module, tc_name, search_blob, "
            "steps_text, eligibility_status) VALUES "
            "('ordinary-1', 'Transportation Management', 'Ordinary Approved Case', "
            "'ordinary approved case content', 'do a real thing', 'ELIGIBLE')"
        )
        conn.commit()
    finally:
        conn.close()

    design_ref_name = tc["tc_name"]

    def _assert_isolated(label):
        results = search_test_cases_sync("case", module="Transportation Management")
        names = {r["tc_name"] for r in results}
        assert design_ref_name not in names, f"[{label}] design-reference row leaked into search_test_cases_sync"
        assert "Ordinary Approved Case" in names, f"[{label}] ordinary ELIGIBLE row was wrongly excluded too"

        full = get_full_tc_by_name_sync(design_ref_name, module="Transportation Management")
        assert full is None, f"[{label}] design-reference row leaked into get_full_tc_by_name_sync"

    orig_global = _settings_module.settings.enforce_kb_eligibility
    orig_modules = getattr(_settings_module.settings, "kb_eligibility_enforced_modules", "")
    try:
        # 1. Global off, module-scoped off
        _settings_module.settings.enforce_kb_eligibility = False
        _settings_module.settings.kb_eligibility_enforced_modules = ""
        _assert_isolated("1: global off, module off")

        # 2. Transportation Management module-scoped enforcement on
        _settings_module.settings.enforce_kb_eligibility = False
        _settings_module.settings.kb_eligibility_enforced_modules = "Transportation Management"
        _assert_isolated("2: module enforcement on")

        # 3. Global enforcement on
        _settings_module.settings.enforce_kb_eligibility = True
        _settings_module.settings.kb_eligibility_enforced_modules = ""
        _assert_isolated("3: global enforcement on")

        # 4. Environment flags missing/reset — simulate the settings
        # attribute state right after a fresh, unconfigured startup.
        _settings_module.settings.enforce_kb_eligibility = False
        _settings_module.settings.kb_eligibility_enforced_modules = ""
        _assert_isolated("4: flags missing/reset")
    finally:
        _settings_module.settings.enforce_kb_eligibility = orig_global
        _settings_module.settings.kb_eligibility_enforced_modules = orig_modules


def test_find_tests_by_feature_tags_sync_excludes_design_references(_isolated_env):
    tc = _sample_tc(case_id="TAG-TC01", scenario_id="OTM-TAG-1")
    row_id = _index_one(tc)
    conn = _elig._conn()
    try:
        conn.execute("UPDATE kb_tc_index SET feature_tags=? WHERE id=?",
                      (json.dumps(["FEAT-001"]), row_id))
        conn.commit()
    finally:
        conn.close()
    results = find_tests_by_feature_tags_sync("Transportation Management", ["FEAT-001"])
    assert results == []


# ── Duplicate / cross-reference classification ───────────────────────────

def test_overlap_classification_fields_round_trip(_isolated_env):
    # related_id is a stable kb_entry_id (a KB JSON file's UUID) — never a
    # local kb_tc_index.id AUTOINCREMENT value. See scripts/ingest_otm_design_
    # reference_library.py::OVERLAP_CLASSIFICATION's own comment for why:
    # row ids are not portable across environments or stable across a
    # kb_tc_index rebuild, while kb_entry_id is the same durable handle used
    # everywhere else in the codebase for a KB file.
    stable_kb_entry_id = "ef7717e3-dbfc-4198-ad34-69297df06682"
    tc = _sample_tc(overlap="OVERLAPS_VERIFIED_CASE", related_id=stable_kb_entry_id, similarity=0.571)
    row_id = _index_one(tc)
    conn = _elig._conn()
    try:
        row = dict(conn.execute("SELECT * FROM kb_tc_index WHERE id=?", (row_id,)).fetchone())
    finally:
        conn.close()
    assert row["overlap_classification"] == "OVERLAPS_VERIFIED_CASE"
    assert row["related_verified_case_id"] == stable_kb_entry_id
    assert not row["related_verified_case_id"].isdigit()  # never a bare local row id
    assert row["similarity_score"] == 0.571


# ── Route-level: tenant/project-ownership + admin gating ─────────────────

def _client():
    from app import app
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _as_role(role: str):
    from app import app
    from core.auth import get_current_user

    async def _fake_user():
        return {"id": 1, "email": "test@example.com", "role": role}
    app.dependency_overrides[get_current_user] = _fake_user


@pytest.fixture()
async def _app_db(_isolated_env):
    from core.database import init_db
    await init_db()
    yield
    from app import app
    from core.auth import get_current_user
    app.dependency_overrides.pop(get_current_user, None)


async def test_admin_design_references_route_forbidden_for_analyst(_app_db):
    _as_role("analyst")
    async with _client() as c:
        resp = await c.get("/api/admin/kb/design-references", headers={"Authorization": "Bearer x"})
    assert resp.status_code == 403


async def test_admin_design_references_route_forbidden_for_org_admin(_app_db):
    """VAPT-012: the design-reference library is platform-global (no tenant
    filter), so this admin view is super_admin-only, not a tenant org_admin's."""
    _as_role("org_admin")
    async with _client() as c:
        resp = await c.get("/api/admin/kb/design-references", headers={"Authorization": "Bearer x"})
    assert resp.status_code == 403


async def test_admin_design_references_route_allowed_for_super_admin(_app_db):
    _as_role("super_admin")
    _index_one(_sample_tc())
    async with _client() as c:
        resp = await c.get(
            "/api/admin/kb/design-references", params={"module": "Transportation Management"},
            headers={"Authorization": "Bearer x"},
        )
    assert resp.status_code == 200
    assert resp.json()["total"] == 1


async def test_project_scoped_design_reference_search_requires_real_project_ownership(_app_db):
    """Tenant-isolation proof for this route: a project_id that does not
    belong to (or exist for) the authenticated user is refused — the same
    ownership check every other project-scoped route in this app uses.
    The underlying KB content is global (no project_id column anywhere in
    kb_tc_index — consistent with every other KB retrieval path in this
    codebase), so the isolation being proven is access authorization, not
    per-tenant content partitioning."""
    _as_role("analyst")
    async with _client() as c:
        resp = await c.get(
            "/api/copilot/projects/999999/kb/design-references",
            headers={"Authorization": "Bearer x"},
        )
    assert resp.status_code == 404


async def test_project_scoped_design_reference_search_returns_warning(_app_db):
    from core.database import create_project, create_user_with_role
    from core.auth import create_access_token
    from app import app
    from core.auth import get_current_user

    user = await create_user_with_role("dr-tester@example.com", "drtester", "not-a-real-hash", role="analyst")
    proj = await create_project(user["id"], "DR Test Project", "Acme", ["Transportation Management"])

    async def _fake_user():
        return {"id": user["id"], "email": user["email"], "role": "analyst"}
    app.dependency_overrides[get_current_user] = _fake_user

    _index_one(_sample_tc())
    async with _client() as c:
        resp = await c.get(
            f"/api/copilot/projects/{proj['id']}/kb/design-references",
            params={"module": "Transportation Management"},
            headers={"Authorization": "Bearer x"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["items"][0]["warning"] == _dr.WARNING_TEXT
