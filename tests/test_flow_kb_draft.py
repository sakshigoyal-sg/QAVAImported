"""
Wave 3 Packet 3.10 (ADR-071) — tests for core/flow_kb_draft.py.

Isolated temp-DB pattern matching the other flow-related test files.
Seeds kb_tc_index directly via core.database.index_test_cases_sync (the
same function core/knowledge_base.py's real ingestion path uses) rather
than mocking search_test_cases_sync, so these tests exercise the real
encode (index_test_cases_sync) / decode (parse_steps_text) round trip.
"""
import uuid

import pytest

import core.database as _database
from core.database import index_test_cases_sync, init_db
from core.flow_kb_draft import generate_flow_steps_from_kb, parse_steps_text

pytestmark = pytest.mark.anyio

# VAPT-006: drafting is scoped to the route's verified project; rows are
# seeded as that project's resolved (non-quarantined) content.
_PID = "1"


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_flow_kb_draft_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def _init(_temp_db):
    await init_db()


def _seed_create_sales_order_vs_configuration_tc():
    """Reproduces a real reported bug: 'Create Sales Order' (a real
    transactional flow) lost to a configuration/setup test case that
    happened to share more raw keyword overlap ('Sales Orders' plural in
    its title) — the reranker must prefer the transactional match."""
    index_test_cases_sync(
        kb_entry_id=str(uuid.uuid4()), module="Order Management", release="AUTO",
        process_name="Order Management",
        test_cases=[{
            "tc_name": "Create Sales Order",
            "test_type": "Positive",
            "steps": [
                {"action": "Sign into Order Management.", "expected_result": "Work area loads."},
                {"action": "Click Create Order.", "expected_result": "New sales order form appears."},
                {"action": "Enter customer and item details.", "expected_result": "Sales order is created successfully."},
            ],
            "expected_result": "Order is created.",
        }],
        source_filename="", project_id=_PID, provenance_status="resolved",
    )
    index_test_cases_sync(
        kb_entry_id=str(uuid.uuid4()), module="Order Management", release="AUTO",
        process_name="Order Management — Coverage Expansion",
        test_cases=[{
            "tc_name": "[26C] Order Management — Redwood: Configure Custom Qualifiers in Customer "
                       "Program Eligibility Rules when Interfacing Invoiced Sales Orders",
            "test_type": "Positive",
            "steps": [
                {"action": "Navigate to Setup > Feature Management.", "expected_result": "Feature appears."},
                {"action": "Enable the qualifier configuration toggle.", "expected_result": "Setting saved."},
            ],
            "expected_result": "Configuration is applied.",
        }],
        source_filename="", project_id=_PID, provenance_status="resolved",
    )


def _seed_order_to_cash_tc():
    index_test_cases_sync(
        kb_entry_id=str(uuid.uuid4()), module="Order Management", release="AUTO",
        process_name="Order to Cash",
        test_cases=[{
            "tc_name": "Create Sales Order and Invoice Customer",
            "test_type": "Positive",
            "steps": [
                {"action": "Navigate to Order Management work area.", "expected_result": "Page loads successfully."},
                {"action": "Select 'Create Order' action.", "expected_result": "New order form is displayed."},
                {"action": "Enter customer name and item details.", "expected_result": "Order fields populate correctly."},
                {"action": "Verify the order total is calculated correctly.", "expected_result": "Total matches expected value."},
            ],
            "expected_result": "Order is created and ready for fulfillment.",
        }],
        source_filename="", project_id=_PID, provenance_status="resolved",
    )


class TestParseStepsText:
    def test_round_trips_index_test_cases_sync_encoding(self):
        parsed = parse_steps_text("Navigate to X. → Page loads. | Click button. → Form appears.")
        assert parsed == [
            {"raw_action": "Navigate to X.", "raw_expected": "Page loads."},
            {"raw_action": "Click button.", "raw_expected": "Form appears."},
        ]

    def test_empty_input_returns_empty_list(self):
        assert parse_steps_text("") == []
        assert parse_steps_text(None) == []

    def test_malformed_chunk_without_arrow_is_skipped(self):
        assert parse_steps_text("no arrow here | Click → Something happens") == [
            {"raw_action": "Click", "raw_expected": "Something happens"},
        ]


class TestGenerateFlowStepsFromKb:
    async def test_matching_query_drafts_steps_with_mapped_actions(self, _init):
        _seed_order_to_cash_tc()
        draft = generate_flow_steps_from_kb("Order to Cash", project_id=_PID)
        assert draft is not None
        assert draft["matched_tc_name"] == "Create Sales Order and Invoice Customer"
        assert draft["matched_module"] == "Order Management"
        steps = draft["steps"]
        assert len(steps) == 4
        assert steps[0]["action"] == "navigate"
        assert steps[0]["target"] == "Navigate to Order Management work area."
        assert steps[0]["expected"] == "Page loads successfully."
        assert steps[1]["action"] == "select"
        assert steps[2]["action"] == "fill"
        assert steps[3]["action"] == "assert_text"  # "Verify..." with no visibility marker in expected

    async def test_no_kb_data_returns_none(self, _init):
        assert generate_flow_steps_from_kb("Nonexistent Process Xyz123", project_id=_PID) is None

    async def test_every_mapped_action_is_in_the_canonical_vocabulary(self, _init):
        """Regression guard: if this module's heuristic ever produces an
        action outside automation/executable_step.py's ACTIONS, every
        downstream ExecutableStep(...) construction (core/flow_execution_engine.py)
        would raise InvalidActionError the moment a human submitted the
        draft unedited — this must never happen silently."""
        from automation.executable_step import ACTIONS

        _seed_order_to_cash_tc()
        draft = generate_flow_steps_from_kb("Order to Cash", project_id=_PID)
        for step in draft["steps"]:
            assert step["action"] in ACTIONS

    async def test_module_filter_narrows_search(self, _init):
        _seed_order_to_cash_tc()
        assert generate_flow_steps_from_kb("Order to Cash", module="Order Management", project_id=_PID) is not None

    async def test_transactional_case_beats_configuration_case_on_keyword_overlap(self, _init):
        """Regression test for a real reported bug: a configuration/setup
        KB test case ranked above the real transactional 'Create Sales
        Order' case purely on raw keyword overlap ('Sales Orders' in its
        title). The reranker must prefer the transactional match."""
        _seed_create_sales_order_vs_configuration_tc()
        draft = generate_flow_steps_from_kb("create a sales order for a customer", module="Order Management", project_id=_PID)
        assert draft is not None
        assert draft["matched_tc_name"] == "Create Sales Order"

    async def test_configuration_query_still_matches_configuration_case(self, _init):
        """The configuration-deprioritization must not apply when the user
        is actually asking for a configuration flow."""
        _seed_create_sales_order_vs_configuration_tc()
        draft = generate_flow_steps_from_kb("configure custom qualifiers eligibility rules", module="Order Management", project_id=_PID)
        assert draft is not None
        assert "Configure" in draft["matched_tc_name"]


class TestMultiClauseGeneration:
    """Regression coverage for a real reported failure: a multi-step
    business-process description ('create sales order, approve sales
    order, ship, ship confirm, receive, create invoice, create AR and
    general entry') was searched as ONE query and matched something
    completely unrelated (an EDI freight-invoice test case) because no
    single KB test case covers a whole multi-module process. Splitting
    into clauses and matching each independently is the fix."""

    def _seed_o2c_chain(self):
        index_test_cases_sync(
            kb_entry_id=str(uuid.uuid4()), module="Order Management", release="AUTO",
            process_name="Order Management",
            test_cases=[{
                "tc_name": "Create Sales Order", "test_type": "Positive",
                "steps": [
                    {"action": "Navigate to Order Management.", "expected_result": "Work area loads."},
                    {"action": "Click Create Order.", "expected_result": "Order form appears."},
                ],
                "expected_result": "Sales order is created successfully.",
            }, {
                "tc_name": "Approve Sales Order", "test_type": "Positive",
                "steps": [
                    {"action": "Search for the pending sales order.", "expected_result": "Order is found."},
                    {"action": "Select the order and click Approve.", "expected_result": "Order status becomes Approved."},
                ],
                "expected_result": "Sales order is approved successfully.",
            }],
            source_filename="", project_id=_PID, provenance_status="resolved",
        )
        index_test_cases_sync(
            kb_entry_id=str(uuid.uuid4()), module="Shipping", release="AUTO",
            process_name="Shipping",
            test_cases=[{
                "tc_name": "Ship Confirm Sales Order", "test_type": "Positive",
                "steps": [
                    {"action": "Navigate to Shipping work area.", "expected_result": "Work area loads."},
                    {"action": "Confirm the shipment for the sales order.", "expected_result": "Shipment is confirmed."},
                ],
                "expected_result": "Shipment is confirmed successfully.",
            }],
            source_filename="", project_id=_PID, provenance_status="resolved",
        )
        index_test_cases_sync(
            kb_entry_id=str(uuid.uuid4()), module="Receivables", release="AUTO",
            process_name="Receivables",
            test_cases=[{
                "tc_name": "Create AR Invoice", "test_type": "Positive",
                "steps": [
                    {"action": "Run AutoInvoice import program.", "expected_result": "Invoice lines are imported."},
                    {"action": "Review and create the AR invoice.", "expected_result": "Invoice is created."},
                ],
                "expected_result": "AR invoice is created successfully.",
            }],
            source_filename="", project_id=_PID, provenance_status="resolved",
        )
        # Deliberately unrelated — the reported bug's actual failure mode:
        # this must never win for an Order-to-Cash-shaped query.
        index_test_cases_sync(
            kb_entry_id=str(uuid.uuid4()), module="Transportation Management", release="AUTO",
            process_name="Transportation Management",
            test_cases=[{
                "tc_name": "Create and Submit Shipment Order - Inbound Freight Invoice Receipt (EDI 210)",
                "test_type": "Positive",
                "steps": [
                    {"action": "Navigate to Transportation Management.", "expected_result": "Work area loads."},
                    {"action": "Simulate an EDI 210 freight invoice receipt.", "expected_result": "Freight invoice is created."},
                ],
                "expected_result": "Freight invoice is processed successfully.",
            }],
            source_filename="", project_id=_PID, provenance_status="resolved",
        )

    async def test_multi_clause_query_matches_each_clause_independently(self, _init):
        self._seed_o2c_chain()
        query = ("create sales order, approve sales order, ship confirm, "
                 "create AR invoice")
        draft = generate_flow_steps_from_kb(query, project_id=_PID)
        assert draft is not None
        tc_names = [m["tc_name"] for m in draft["matched"]]
        assert tc_names == ["Create Sales Order", "Approve Sales Order",
                             "Ship Confirm Sales Order", "Create AR Invoice"]
        # The unrelated EDI freight-invoice test case must never appear.
        assert not any("EDI 210" in n for n in tc_names)
        assert len(draft["steps"]) == 8  # 4 matched TCs x 2 steps each

    async def test_clause_with_no_match_is_skipped_not_a_hard_failure(self, _init):
        self._seed_o2c_chain()
        query = "create sales order, do something nonexistent xyz123, approve sales order"
        draft = generate_flow_steps_from_kb(query, project_id=_PID)
        assert draft is not None
        tc_names = [m["tc_name"] for m in draft["matched"]]
        assert tc_names == ["Create Sales Order", "Approve Sales Order"]

    async def test_short_abbreviation_is_expanded_not_dropped_as_noise(self, _init):
        """Regression test for a real reported bug: search_test_cases_sync
        drops words of length <= 3 as noise, so a clause like 'create AR'
        degraded to just 'create' (AR is 2 chars) — content-free enough
        that it matched an unrelated Order Management test case purely on
        the word 'create'. Expanding AR -> 'accounts receivable' before
        searching keeps the real content of the clause."""
        index_test_cases_sync(
            kb_entry_id=str(uuid.uuid4()), module="Receivables", release="AUTO",
            process_name="Receivables",
            test_cases=[{
                "tc_name": "Create Accounts Receivable Invoice", "test_type": "Positive",
                "steps": [
                    {"action": "Navigate to Receivables.", "expected_result": "Work area loads."},
                    {"action": "Create the AR invoice for the customer.", "expected_result": "Invoice is created."},
                ],
                "expected_result": "AR invoice is created successfully.",
            }],
            source_filename="", project_id=_PID, provenance_status="resolved",
        )
        draft = generate_flow_steps_from_kb("create AR", module="Receivables", project_id=_PID)
        assert draft is not None
        assert draft["matched_tc_name"] == "Create Accounts Receivable Invoice"

    async def test_single_clause_query_still_returns_matched_list_of_one(self, _init):
        """Backward-compatibility check: existing single-clause callers
        (matched_tc_name as a plain string) still work unchanged."""
        self._seed_o2c_chain()
        draft = generate_flow_steps_from_kb("create sales order", project_id=_PID)
        assert draft is not None
        assert len(draft["matched"]) == 1
        assert draft["matched_tc_name"] == "Create Sales Order"
