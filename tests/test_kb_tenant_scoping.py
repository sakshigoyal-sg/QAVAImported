"""
G1-1 Step 1 — cross-tenant KB containment tests.

Covers the tenant-scope gate added to core/knowledge_base.py
(_entry_in_scope / _row_in_scope), the write-time stamping of new KB
entries and kb_tc_index rows, and scripts/migrate_kb_legacy_quarantine.py.
Isolated temp-DB / temp-dir fixtures only — no real KB data touched.
"""
import json
import subprocess
import sys

import pytest

import core.database as _database
import core.knowledge_base as _kb_module
import core.kb_eligibility as _elig
from core.database import index_test_cases_sync
from core.knowledge_base import KnowledgeBase


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_kb_tenant_scoping_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    tg_dir = tmp_path / "kb" / "test_generation"
    tg_dir.mkdir(parents=True)
    monkeypatch.setattr(_kb_module, "SUBDIR_TG", tg_dir)
    monkeypatch.setattr(_kb_module, "SUBDIR_IA", tmp_path / "kb" / "impact_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_VA", tmp_path / "kb" / "video_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_TR", tmp_path / "kb" / "training")
    monkeypatch.setattr(_kb_module, "SUBDIR_RQ", tmp_path / "kb" / "review_queue")
    monkeypatch.setattr(_elig, "OVERRIDES_FILE", tmp_path / "overrides.json")
    _database.init_kb_index()
    yield {"tg_dir": tg_dir}


def _index_one(kb_id, module, tc_name, project_id=None, scope_level="project", provenance_status="resolved"):
    index_test_cases_sync(
        kb_id, module, "AUTO", "Proc",
        [{
            "tc_name": tc_name, "test_type": "Positive",
            "steps": [
                {"action": "Navigate to the relevant work area screen.",
                 "expected_result": "Work area loads correctly as expected."},
                {"action": "Enter required test data values into the form.",
                 "expected_result": "Data is accepted without any validation errors."},
            ],
            "expected_result": "Final expected outcome occurs exactly as specified here.",
        }],
        "", project_id=project_id, scope_level=scope_level, provenance_status=provenance_status,
    )


# ── _entry_in_scope (JSON KB entry gate) ────────────────────────────────────

def test_entry_in_scope_quarantine_always_wins():
    kb = KnowledgeBase()
    entry = {"provenance_status": "quarantined", "scope_level": "global", "project_id": None}
    assert kb._entry_in_scope(entry, "proj-A") is False
    assert kb._entry_in_scope(entry, None) is False


def test_entry_in_scope_project_requires_exact_match():
    kb = KnowledgeBase()
    entry = {"provenance_status": "resolved", "scope_level": "project", "project_id": "proj-A"}
    assert kb._entry_in_scope(entry, "proj-A") is True
    assert kb._entry_in_scope(entry, "proj-B") is False
    assert kb._entry_in_scope(entry, None) is False  # fail-closed, not fail-open


def test_entry_in_scope_global_always_visible():
    kb = KnowledgeBase()
    entry = {"provenance_status": "resolved", "scope_level": "global", "project_id": None}
    assert kb._entry_in_scope(entry, "proj-A") is True
    assert kb._entry_in_scope(entry, None) is True


def test_entry_in_scope_missing_fields_default_quarantined():
    kb = KnowledgeBase()
    assert kb._entry_in_scope({}, "proj-A") is False


# ── expires_at (2026-11-05 review: was written at save time, never checked on read) ──

def test_entry_in_scope_excludes_an_expired_entry():
    kb = KnowledgeBase()
    entry = {"provenance_status": "resolved", "scope_level": "global", "project_id": None,
              "expires_at": "2020-01-01T00:00:00+00:00"}
    assert kb._entry_in_scope(entry, "proj-A") is False


def test_entry_in_scope_keeps_an_unexpired_entry():
    kb = KnowledgeBase()
    entry = {"provenance_status": "resolved", "scope_level": "global", "project_id": None,
              "expires_at": "2099-01-01T00:00:00+00:00"}
    assert kb._entry_in_scope(entry, "proj-A") is True


def test_entry_in_scope_fails_open_on_missing_or_unparseable_expiry():
    kb = KnowledgeBase()
    no_expiry = {"provenance_status": "resolved", "scope_level": "global", "project_id": None}
    bad_expiry = {"provenance_status": "resolved", "scope_level": "global", "project_id": None,
                   "expires_at": "not-a-date"}
    assert kb._entry_in_scope(no_expiry, "proj-A") is True
    assert kb._entry_in_scope(bad_expiry, "proj-A") is True


# ── _row_in_scope (kb_tc_index SQL row gate) ────────────────────────────────

def test_row_in_scope_matches_entry_rule():
    kb = KnowledgeBase()
    quarantined = {"kb_provenance_status": "quarantined", "kb_scope_level": "global", "kb_project_id": None}
    project_row = {"kb_provenance_status": "resolved", "kb_scope_level": "project", "kb_project_id": "proj-A"}
    global_row = {"kb_provenance_status": "resolved", "kb_scope_level": "global", "kb_project_id": None}
    assert kb._row_in_scope(quarantined, "proj-A") is False
    assert kb._row_in_scope(project_row, "proj-A") is True
    assert kb._row_in_scope(project_row, "proj-B") is False
    assert kb._row_in_scope(project_row, None) is False
    assert kb._row_in_scope(global_row, None) is True


# ── Read-chokepoint integration: _retrieve (JSON entries) ───────────────────

def test_retrieve_excludes_quarantined_and_cross_project(_isolated_env):
    tg_dir = _isolated_env["tg_dir"]
    kb = KnowledgeBase()

    def _write(kb_id, project_id, scope_level, provenance_status):
        (tg_dir / f"kb_{kb_id}_Finance_AUTO.json").write_text(json.dumps({
            "kb_id": kb_id, "entry_type": "test_generation",
            "meta": {"module": "Finance", "oracle_release": "AUTO"},
            "keywords": ["finance"],
            "project_id": project_id, "scope_level": scope_level,
            "knowledge_tier": "private", "provenance_status": provenance_status,
        }))

    _write("own-proj", "proj-A", "project", "resolved")
    _write("other-proj", "proj-B", "project", "resolved")
    _write("legacy-unmigrated", None, "project", "quarantined")

    results = kb.retrieve_test_examples("Finance", "AUTO", caller_project_id="proj-A")
    ids = {e["kb_id"] for e in results}
    assert "own-proj" in ids
    assert "other-proj" not in ids
    assert "legacy-unmigrated" not in ids

    # No caller project at all -> nothing project-scoped is visible either.
    results_noctx = kb.retrieve_test_examples("Finance", "AUTO", caller_project_id=None)
    assert results_noctx == []


def test_retrieve_excludes_an_expired_entry(_isolated_env):
    tg_dir = _isolated_env["tg_dir"]
    kb = KnowledgeBase()
    (tg_dir / "kb_stale_Finance_AUTO.json").write_text(json.dumps({
        "kb_id": "stale", "entry_type": "test_generation",
        "meta": {"module": "Finance", "oracle_release": "AUTO"},
        "keywords": ["finance"],
        "project_id": None, "scope_level": "global",
        "knowledge_tier": "private", "provenance_status": "resolved",
        "expires_at": "2020-01-01T00:00:00+00:00",
    }))
    results = kb.retrieve_test_examples("Finance", "AUTO", caller_project_id="proj-A")
    assert "stale" not in {e["kb_id"] for e in results}


# ── Read-chokepoint integration: find_match_for_requirement (SQL rows) ──────

def test_find_match_for_requirement_excludes_out_of_scope_keyword_fallback(_isolated_env, monkeypatch):
    kb = KnowledgeBase()
    # Force the semantic path off so the keyword fallback (search_test_cases_sync) is exercised.
    monkeypatch.setattr(
        "core.tc_semantic_index.get_index_stats", lambda: {"indexed_test_cases": 0}
    )
    _index_one("kb-a", "Finance", "Validate Invoice Approval Flow",
                project_id="proj-A", scope_level="project", provenance_status="resolved")
    _index_one("kb-b", "Finance", "Validate Invoice Approval Alt",
                project_id="proj-B", scope_level="project", provenance_status="resolved")

    match_same_project = kb.find_match_for_requirement(
        "Validate Invoice Approval", module="Finance", caller_project_id="proj-A")
    assert match_same_project["match_type"] in ("modify", "generate")
    if match_same_project["tc"] is not None:
        assert match_same_project["tc"]["kb_project_id"] == "proj-A"

    match_cross_project = kb.find_match_for_requirement(
        "Validate Invoice Approval Alt", module="Finance", caller_project_id="proj-A")
    # Must never return proj-B's row to a proj-A caller.
    if match_cross_project["tc"] is not None:
        assert match_cross_project["tc"]["kb_project_id"] != "proj-B"


def test_retrieve_relevant_test_cases_keyword_fallback_scoped(_isolated_env, monkeypatch):
    kb = KnowledgeBase()
    monkeypatch.setattr(
        "core.tc_semantic_index.get_index_stats", lambda: {"indexed_test_cases": 0}
    )
    _index_one("kb-a", "Finance", "Reconcile Bank Statement Entries",
                project_id="proj-A", scope_level="project", provenance_status="resolved")
    rows_in_scope = kb.retrieve_relevant_test_cases(
        "Reconcile Bank Statement Entries", module="Finance", caller_project_id="proj-A")
    assert any(r.get("tc_name") == "Reconcile Bank Statement Entries" for r in rows_in_scope)

    rows_out_of_scope = kb.retrieve_relevant_test_cases(
        "Reconcile Bank Statement Entries", module="Finance", caller_project_id="proj-B")
    assert not any(r.get("tc_name") == "Reconcile Bank Statement Entries" for r in rows_out_of_scope)


# ── Write-time stamping ──────────────────────────────────────────────────────

def test_save_test_generation_stamps_new_entry(_isolated_env):
    kb = KnowledgeBase()
    requirements = {"module": "Finance", "release": "26B", "process_name": "AP",
                     "functional_requirements": []}
    test_data = {"test_cases": [{
        "tc_name": "New Case", "test_type": "Positive",
        "steps": [{"action": "Do it.", "expected_result": "Works."}],
    }], "test_scenarios": []}
    kb_id = kb.save_test_generation(requirements, test_data, {"module": "Finance"}, {},
                                     project_id="proj-A")
    entry_file = next(_isolated_env["tg_dir"].glob(f"kb_{kb_id[:8]}_*.json"))
    data = json.loads(entry_file.read_text())
    assert data["project_id"] == "proj-A"
    assert data["scope_level"] == "project"
    assert data["knowledge_tier"] == "private"
    assert data["provenance_status"] == "resolved"


# ── Migration script ─────────────────────────────────────────────────────────

def test_migration_script_quarantines_legacy_entries_idempotently(_isolated_env, tmp_path, monkeypatch):
    tg_dir = _isolated_env["tg_dir"]
    legacy_file = tg_dir / "kb_legacy1_Finance_AUTO.json"
    legacy_entry = {
        "kb_id": "legacy1", "entry_type": "test_generation",
        "meta": {"module": "Finance", "oracle_release": "AUTO"},
        "keywords": ["finance"], "confidence": 0.8,
    }
    legacy_file.write_text(json.dumps(legacy_entry))

    import importlib
    migrate = importlib.import_module("scripts.migrate_kb_legacy_quarantine")
    monkeypatch.setattr(migrate, "KB_ROOT", tmp_path / "kb")

    changed = migrate.patch(legacy_file, dry_run=False)
    assert changed is True
    data = json.loads(legacy_file.read_text())
    assert data["provenance_status"] == "quarantined"
    assert data["scope_level"] == "project"
    assert data["knowledge_tier"] == "private"
    assert data["project_id"] is None
    # Every original field preserved untouched.
    assert data["confidence"] == 0.8
    assert data["meta"]["module"] == "Finance"

    # Idempotent: re-running makes no further change.
    changed_again = migrate.patch(legacy_file, dry_run=False)
    assert changed_again is False
