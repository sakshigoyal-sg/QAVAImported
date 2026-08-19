"""
Wave 3 Packet 3.11 (ADR-073) — tests for core/scenario_retrieval.py.

Isolated temp-DB pattern matching tests/test_flow_kb_draft.py — never
touches real data/portal.db. Semantic search (ChromaDB/embeddings) is
mocked where exercised, so these tests never depend on a populated
ChromaDB collection existing in the test environment.
"""
import uuid

import pytest

import core.database as _database
from core.database import index_test_cases_sync, init_db
from core.scenario_retrieval import contradiction_guard, retrieve_for_action

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_scenario_retrieval_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def _init(_temp_db):
    await init_db()


def _seed_sales_order_tcs():
    index_test_cases_sync(
        kb_entry_id=str(uuid.uuid4()), module="Order Management", release="AUTO",
        process_name="Order Management",
        test_cases=[
            {
                "tc_name": "Create Sales Order", "test_type": "Positive",
                "steps": [
                    {"action": "Navigate to Order Management.", "expected_result": "Work area loads."},
                    {"action": "Click Create Order.", "expected_result": "Order form appears."},
                ],
                "expected_result": "Sales order is created successfully.",
            },
            {
                "tc_name": "Cancel Sales Order", "test_type": "Positive",
                "steps": [
                    {"action": "Search for the sales order.", "expected_result": "Order is found."},
                    {"action": "Click Cancel Order.", "expected_result": "Order status becomes Cancelled."},
                ],
                "expected_result": "Sales order is cancelled successfully.",
            },
        ],
        source_filename="",
    )


def _seed_configuration_tc():
    index_test_cases_sync(
        kb_entry_id=str(uuid.uuid4()), module="Order Management", release="AUTO",
        process_name="Order Management — Coverage Expansion",
        test_cases=[{
            "tc_name": "Configure Custom Qualifiers in Customer Program Eligibility Rules",
            "test_type": "Positive",
            "steps": [
                {"action": "Navigate to Setup and Feature Management.", "expected_result": "Feature appears."},
                {"action": "Enable the qualifier configuration toggle.", "expected_result": "Setting saved."},
            ],
            "expected_result": "Configuration is applied.",
        }],
        source_filename="",
    )


class TestContradictionGuard:
    def test_approve_rejects_cancel(self):
        assert contradiction_guard("Cancel Sales Order", "", "APPROVE") is False

    def test_approve_rejects_reject(self):
        assert contradiction_guard("Reject Purchase Requisition", "", "APPROVE") is False

    def test_approve_accepts_approve(self):
        assert contradiction_guard("Approve Sales Order", "", "APPROVE") is True

    def test_post_rejects_reverse(self):
        assert contradiction_guard("Reverse GL Journal", "", "POST") is False

    def test_reverse_rejects_post(self):
        assert contradiction_guard("Post GL Journal", "", "REVERSE") is False

    def test_receive_rejects_return(self):
        assert contradiction_guard("Return Purchase Order Receipt", "", "RECEIVE") is False

    def test_submit_rejects_withdraw(self):
        assert contradiction_guard("Withdraw Requisition", "", "SUBMIT") is False

    def test_create_rejects_delete(self):
        assert contradiction_guard("Delete Sales Order", "", "CREATE") is False

    def test_neutral_action_has_no_antonym_table_entry(self):
        # VALIDATE/CONFIGURE aren't in _ANTONYM_PAIRS — nothing to contradict.
        assert contradiction_guard("Anything At All", "", "VALIDATE") is True

    def test_matching_action_and_candidate_never_self_contradicts(self):
        for action, marker_text in [
            ("APPROVE", "Approve Sales Order"), ("POST", "Post GL Journal"),
            ("CREATE", "Create Sales Order"), ("RECEIVE", "Receive Shipment"),
            ("SUBMIT", "Submit Requisition"),
        ]:
            assert contradiction_guard(marker_text, "", action) is True


class TestRetrieveForAction:
    async def test_create_matches_create_sales_order(self, _init):
        _seed_sales_order_tcs()
        result = retrieve_for_action(
            {"action": "CREATE", "business_object": "sales order", "module": "Order Management"}, project_id=1,
        )
        assert result["status"] == "MATCHED"
        assert result["match"]["tc_name"] == "Create Sales Order"

    async def test_approve_never_returns_cancel_even_as_only_candidate(self, _init):
        """Regression test for the exact ADR-072 failure mode: 'approve'
        must never silently accept 'Cancel Sales Order' just because it's
        the best-scoring keyword match on shared nouns."""
        _seed_sales_order_tcs()
        result = retrieve_for_action(
            {"action": "APPROVE", "business_object": "sales order", "module": "Order Management"}, project_id=1,
        )
        assert result["match"] is None or result["match"]["tc_name"] != "Cancel Sales Order"
        assert any("Cancel Sales Order" in r and "rejected" in r for r in result["reasons"])

    async def test_transactional_action_deprioritizes_configuration_case(self, _init):
        _seed_configuration_tc()
        _seed_sales_order_tcs()
        result = retrieve_for_action(
            {"action": "CREATE", "business_object": "sales order", "module": "Order Management"}, project_id=1,
        )
        assert result["status"] == "MATCHED"
        assert "Configure" not in result["match"]["tc_name"]

    async def test_no_kb_data_returns_gap(self, _init):
        result = retrieve_for_action(
            {"action": "CREATE", "business_object": "nonexistent thing xyz123", "module": ""}, project_id=1,
        )
        assert result["status"] == "GAP"
        assert result["match"] is None


class TestSemanticFallback:
    async def test_semantic_index_unavailable_falls_back_to_keyword_only(self, _init, monkeypatch):
        """get_index_stats() returning 0 must not break retrieval — the
        keyword path always runs regardless and still finds a match."""
        import core.tc_semantic_index as sem
        monkeypatch.setattr(sem, "get_index_stats", lambda: {"indexed_test_cases": 0})
        _seed_sales_order_tcs()
        result = retrieve_for_action(
            {"action": "CREATE", "business_object": "sales order", "module": "Order Management"}, project_id=1,
        )
        assert result["status"] == "MATCHED"
        assert result["match"]["tc_name"] == "Create Sales Order"

    async def test_semantic_search_exception_fails_open_not_crash(self, _init, monkeypatch):
        import core.tc_semantic_index as sem
        monkeypatch.setattr(sem, "get_index_stats", lambda: {"indexed_test_cases": 5})

        def _raise(*a, **k):
            raise RuntimeError("chromadb unavailable")
        monkeypatch.setattr(sem, "semantic_tc_search", _raise)

        _seed_sales_order_tcs()
        result = retrieve_for_action(
            {"action": "CREATE", "business_object": "sales order", "module": "Order Management"}, project_id=1,
        )
        assert result["status"] == "MATCHED"

    async def test_weak_below_threshold_semantic_match_is_not_silently_accepted(self, _init, monkeypatch):
        """A semantic hit below MODIFY_THRESHOLD must not be accepted just
        because it's the only semantic candidate — and with no keyword
        overlap either, the action must report GAP, not a low-confidence
        guess."""
        import core.tc_semantic_index as sem
        monkeypatch.setattr(sem, "get_index_stats", lambda: {"indexed_test_cases": 5})
        monkeypatch.setattr(
            sem, "semantic_tc_search",
            lambda *a, **k: [{"tc_name": "Nonexistent In DB", "module": "X", "score": 0.10}],
        )
        result = retrieve_for_action(
            {"action": "CREATE", "business_object": "totally unrelated topic zzz", "module": ""}, project_id=1,
        )
        assert result["status"] == "GAP"
