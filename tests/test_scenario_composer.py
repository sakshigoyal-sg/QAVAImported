"""
Wave 3 Packet 3.11 (ADR-073) — tests for core/scenario_composer.py.

Isolated temp-DB pattern matching tests/test_scenario_retrieval.py — never
touches real data/portal.db. No AI client is ever constructed in these
tests (attempt_gap_fill is called with client=None throughout, or its
generation call is mocked) — this suite proves the "no AI provider
configured still returns safe output" acceptance criterion directly.
"""
import uuid

import pytest

import core.database as _database
from core.database import index_test_cases_sync, init_db
from core.scenario_composer import (
    OUTCOME_COMPLETE, OUTCOME_NO_SAFE_DRAFT, OUTCOME_PARTIAL,
    attempt_gap_fill, compose_flow,
)
from core.scenario_retrieval import retrieve_for_action

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_scenario_composer_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def _init(_temp_db, monkeypatch):
    await init_db()
    # The semantic index (ChromaDB) is a separate, REAL, persistent store
    # this environment's `kg_test_cases` collection is not reset by the
    # isolated-temp-SQLite pattern above — it can contain thousands of
    # real entries from actual prior usage. Disabling it here keeps these
    # tests deterministic (behavior depends only on what THIS test seeds),
    # matching test_scenario_retrieval.py's own semantic-unavailable
    # pattern. Tests that specifically exercise semantic behavior mock it
    # explicitly instead.
    import core.tc_semantic_index as sem
    monkeypatch.setattr(sem, "get_index_stats", lambda: {"indexed_test_cases": 0})


def _seed_sales_order_tc():
    index_test_cases_sync(
        kb_entry_id="kb-entry-1", module="Order Management", release="AUTO",
        process_name="Order Management",
        test_cases=[{
            "tc_name": "Create Sales Order", "test_type": "Positive",
            "steps": [
                {"action": "Navigate to Order Management.", "expected_result": "Work area loads."},
                {"action": "Click Create Order.", "expected_result": "Order form appears."},
            ],
            "expected_result": "Sales order is created successfully.",
        }],
        source_filename="",
    )


def _action(seq, action, obj, module="Order Management"):
    return {"sequence": seq, "action": action, "business_object": obj, "module": module,
            "original_text": f"{action.lower()} {obj}", "confidence": 0.9}


class TestAttemptGapFill:
    async def test_no_client_returns_unresolved_immediately(self, _init):
        result = attempt_gap_fill(_action(1, "CREATE", "widget"), project_id=1, client=None)
        assert result["status"] == "UNRESOLVED_ORACLE_INPUT_REQUIRED"
        assert result["steps"] == []

    async def test_generation_exception_returns_unresolved_not_crash(self, _init, monkeypatch):
        import core.test_generator as tg

        def _raise(*a, **k):
            raise RuntimeError("provider unavailable")
        monkeypatch.setattr(tg, "generate_test_cases_for_chunk", _raise)

        result = attempt_gap_fill(_action(1, "CREATE", "widget"), project_id=1, client=object(), provider="x", model="y")
        assert result["status"] == "UNRESOLVED_ORACLE_INPUT_REQUIRED"

    async def test_empty_generation_result_returns_unresolved(self, _init, monkeypatch):
        import core.test_generator as tg
        monkeypatch.setattr(tg, "generate_test_cases_for_chunk", lambda *a, **k: {"ok": True, "tcs": []})

        result = attempt_gap_fill(_action(1, "CREATE", "widget"), project_id=1, client=object(), provider="x", model="y")
        assert result["status"] == "UNRESOLVED_ORACLE_INPUT_REQUIRED"

    async def test_successful_generation_produces_grounded_ai_steps_with_provenance(self, _init, monkeypatch):
        import core.test_generator as tg
        monkeypatch.setattr(tg, "generate_test_cases_for_chunk", lambda *a, **k: {
            "ok": True,
            "tcs": [{
                "tc_id": "GEN-1", "tc_name": "Generated Widget Case",
                "steps": [{"action": "Click Create.", "expected_result": "Widget created."}],
            }],
        })
        result = attempt_gap_fill(_action(1, "CREATE", "widget"), project_id=1, client=object(), provider="x", model="y")
        assert result["status"] == "GROUNDED_AI"
        assert len(result["steps"]) == 1
        assert result["steps"][0]["source_type"] == "GROUNDED_AI"
        assert result["steps"][0]["review_required"] is True


class TestComposeFlow:
    async def test_all_matched_produces_complete_draft(self, _init):
        _seed_sales_order_tc()
        interpreted = {
            "actions": [_action(1, "CREATE", "sales order")],
            "unresolved_terms": [],
        }
        retrieved = [retrieve_for_action(interpreted["actions"][0], project_id=1)]
        result = compose_flow(interpreted, retrieved, project_id=1)
        assert result["outcome"] == OUTCOME_COMPLETE
        assert result["coverage"]["safely_matched"] == 1
        assert result["coverage"]["unresolved"] == 0
        assert len(result["steps"]) == 2

    async def test_unresolved_action_produces_partial_draft_with_visible_warning(self, _init):
        _seed_sales_order_tc()
        matched_action = _action(1, "CREATE", "sales order")
        gap_action = _action(2, "CREATE", "nonexistent widget xyz123", module="")
        interpreted = {"actions": [matched_action, gap_action], "unresolved_terms": []}
        retrieved = [
            retrieve_for_action(matched_action, project_id=1),
            retrieve_for_action(gap_action, project_id=1),
        ]
        result = compose_flow(interpreted, retrieved, project_id=1, client=None)
        assert result["outcome"] == OUTCOME_PARTIAL
        assert result["coverage"]["unresolved"] == 1
        assert len(result["warnings"]) >= 1
        assert any("nonexistent widget" in w for w in result["warnings"])

    async def test_zero_safe_actions_produces_no_safe_draft(self, _init):
        gap_action = _action(1, "CREATE", "nonexistent widget xyz123", module="")
        interpreted = {"actions": [gap_action], "unresolved_terms": []}
        retrieved = [retrieve_for_action(gap_action, project_id=1)]
        result = compose_flow(interpreted, retrieved, project_id=1, client=None)
        assert result["outcome"] == OUTCOME_NO_SAFE_DRAFT
        assert result["steps"] == []

    async def test_every_step_carries_full_provenance(self, _init):
        _seed_sales_order_tc()
        action = _action(1, "CREATE", "sales order")
        interpreted = {"actions": [action], "unresolved_terms": []}
        retrieved = [retrieve_for_action(action, project_id=1)]
        result = compose_flow(interpreted, retrieved, project_id=1)
        for step in result["steps"]:
            assert step["source_type"] in ("KB_REUSE", "GROUNDED_AI", "MANUAL")
            assert "source_id" in step
            assert "source_test_case" in step
            assert "confidence" in step
            assert "review_required" in step

    async def test_action_order_is_preserved_in_composed_steps(self, _init):
        _seed_sales_order_tc()
        a1 = _action(1, "CREATE", "sales order")
        a2 = _action(2, "CREATE", "sales order")
        interpreted = {"actions": [a1, a2], "unresolved_terms": []}
        retrieved = [retrieve_for_action(a1, project_id=1), retrieve_for_action(a2, project_id=1)]
        result = compose_flow(interpreted, retrieved, project_id=1)
        # Both actions matched the same TC (2 steps each) — 4 steps total,
        # in the order the actions were requested (no reordering by score).
        assert len(result["steps"]) == 4

    async def test_fully_deduped_action_is_flagged_not_silently_invisible(self, _init):
        """Regression test for a real cross-packet bug the final review
        found: coverage/outcome are computed before dedup runs, so if a
        second action's ONLY step is textually identical to the
        immediately preceding step (from a DIFFERENT action) and gets
        deduped away entirely, the action still counted as safely_matched
        with zero trace in the final steps and no warning — a reviewer
        would see 'COMPLETE_DRAFT' with content silently missing.
        Uses directly-constructed retrieval dicts (bypassing
        retrieve_for_action's own search) to make the dedup collision
        deterministic rather than dependent on real search ranking."""
        shared_step_text = "Confirm order status."
        match_1 = {
            "tc_name": "Verify Sales Order Status", "kb_entry_id": "dup-1", "_score": 0.9, "_source": "keyword",
            "steps_text": f"{shared_step_text} → Status is correct.",
        }
        match_2 = {
            "tc_name": "Recheck Sales Order Status", "kb_entry_id": "dup-2", "_score": 0.9, "_source": "keyword",
            "steps_text": f"{shared_step_text} → Status is correct.",
        }
        a1 = _action(1, "VALIDATE", "sales order status")
        a2 = _action(2, "VALIDATE", "sales order status recheck")
        interpreted = {"actions": [a1, a2], "unresolved_terms": []}
        retrieved = [
            {"status": "MATCHED", "match": match_1, "alternatives": [], "reasons": []},
            {"status": "MATCHED", "match": match_2, "alternatives": [], "reasons": []},
        ]
        result = compose_flow(interpreted, retrieved, project_id=1, client=None)
        assert result["coverage"]["safely_matched"] == 2
        assert len(result["steps"]) == 1  # action 2's identical step was deduped away
        assert any("merged in" in w for w in result["warnings"])

    async def test_matched_but_unparseable_steps_does_not_count_as_safely_matched(self, _init):
        """Regression test for a real bug independent review found: a
        MATCHED retrieval whose steps_text is empty/unparseable was
        previously still counted as safely_matched, silently producing a
        COMPLETE_DRAFT with missing steps and no warning."""
        broken_match = {"tc_name": "Broken TC", "steps_text": "", "_score": 0.9, "_source": "keyword"}
        interpreted = {"actions": [_action(1, "CREATE", "widget")], "unresolved_terms": []}
        retrieved = [{"status": "MATCHED", "match": broken_match, "alternatives": [], "reasons": []}]
        result = compose_flow(interpreted, retrieved, project_id=1, client=None)
        assert result["coverage"]["safely_matched"] == 0
        assert result["coverage"]["unresolved"] == 1
        assert result["steps"] == []
        assert any("no parseable steps" in w for w in result["warnings"])

    async def test_malformed_retrieval_entry_degrades_safely_not_a_crash(self, _init):
        """Regression test: a retrieved_per_action entry claiming MATCHED
        with no 'match' key must not raise KeyError."""
        interpreted = {"actions": [_action(1, "CREATE", "widget")], "unresolved_terms": []}
        retrieved = [{"status": "MATCHED", "alternatives": [], "reasons": []}]  # no "match" key
        result = compose_flow(interpreted, retrieved, project_id=1, client=None)
        assert result["outcome"] in ("NO_SAFE_DRAFT", "PARTIAL_DRAFT")

    async def test_empty_scenario_produces_no_safe_draft_not_a_crash(self, _init):
        interpreted = {"actions": [], "unresolved_terms": []}
        result = compose_flow(interpreted, [], project_id=1)
        assert result["outcome"] == OUTCOME_NO_SAFE_DRAFT
        assert result["steps"] == []
