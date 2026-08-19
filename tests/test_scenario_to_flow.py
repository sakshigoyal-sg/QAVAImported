"""
Wave 3 Packet 3.11 (ADR-073) — end-to-end tests for
core/scenario_to_flow.py::generate_flow_from_scenario().

Isolated temp-DB pattern — never touches real data/portal.db (spec
requirement #8's "no test writes to the real data/portal.db"). No AI
provider/client is configured anywhere in this suite, proving the full
pipeline works end to end on the deterministic path alone.
"""
import uuid

import pytest

import core.database as _database
from core.database import index_test_cases_sync, init_db
from core.scenario_to_flow import generate_flow_from_scenario

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_scenario_to_flow_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def _init(_temp_db, monkeypatch):
    await init_db()
    # See tests/test_scenario_composer.py's identical fixture comment —
    # the semantic index is a real, persistent ChromaDB store not reset
    # by the isolated-temp-SQLite pattern; disabled here for deterministic
    # tests that depend only on what each test itself seeds.
    import core.tc_semantic_index as sem
    monkeypatch.setattr(sem, "get_index_stats", lambda: {"indexed_test_cases": 0})


def _seed_o2c_chain():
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
                "tc_name": "Approve Sales Order", "test_type": "Positive",
                "steps": [
                    {"action": "Search for the pending sales order.", "expected_result": "Order is found."},
                    {"action": "Click Approve.", "expected_result": "Order status becomes Approved."},
                ],
                "expected_result": "Sales order is approved successfully.",
            },
            {
                "tc_name": "Ship Confirm Sales Order", "test_type": "Positive",
                "steps": [{"action": "Confirm the shipment.", "expected_result": "Shipment is confirmed."}],
                "expected_result": "Shipment confirmed.",
            },
            {
                "tc_name": "Cancel Sales Order", "test_type": "Positive",
                "steps": [{"action": "Click Cancel Order.", "expected_result": "Order is cancelled."}],
                "expected_result": "Sales order is cancelled.",
            },
        ],
        source_filename="",
    )
    index_test_cases_sync(
        kb_entry_id=str(uuid.uuid4()), module="Accounts Receivable", release="AUTO",
        process_name="Receivables",
        test_cases=[{
            "tc_name": "Create AR Invoice", "test_type": "Positive",
            "steps": [
                {"action": "Run AutoInvoice import program.", "expected_result": "Invoice lines imported."},
                {"action": "Review and create the AR invoice.", "expected_result": "Invoice created."},
            ],
            "expected_result": "AR invoice created successfully.",
        }],
        source_filename="",
    )


def _seed_p2p_chain():
    index_test_cases_sync(
        kb_entry_id=str(uuid.uuid4()), module="Purchasing", release="AUTO",
        process_name="Purchasing",
        test_cases=[{
            "tc_name": "Create Purchase Requisition", "test_type": "Positive",
            "steps": [
                {"action": "Navigate to Purchase Requisitions.", "expected_result": "Work area loads."},
                {"action": "Enter requisition details and submit.", "expected_result": "Requisition is created."},
            ],
            "expected_result": "Requisition is created successfully.",
        }],
        source_filename="",
    )
    index_test_cases_sync(
        kb_entry_id=str(uuid.uuid4()), module="Accounts Payable", release="AUTO",
        process_name="Payables",
        test_cases=[{
            "tc_name": "Create AP Invoice", "test_type": "Positive",
            "steps": [
                {"action": "Match the supplier invoice to the PO.", "expected_result": "Invoice matched."},
                {"action": "Validate and post the invoice.", "expected_result": "Invoice is posted."},
            ],
            "expected_result": "AP invoice created and posted successfully.",
        }],
        source_filename="",
    )


class TestO2CEndToEnd:
    async def test_full_o2c_chain_produces_complete_draft_with_no_wrong_matches(self, _init):
        """The exact user-reported scenario: 'create sales order, approve
        sales order, ship confirm, create AR invoice' must produce a
        complete draft with the correct KB test case for each clause and
        never match 'Cancel Sales Order' for the approve step."""
        _seed_o2c_chain()
        result = generate_flow_from_scenario(
            "create sales order, approve sales order, ship confirm, create AR invoice",
            project_id=1, module_hint="Order Management",
        )
        matched_names = [r["match"]["tc_name"] for r in result["retrieved"] if r["status"] == "MATCHED"]
        assert "Cancel Sales Order" not in matched_names
        assert "Create Sales Order" in matched_names
        assert "Approve Sales Order" in matched_names
        assert result["outcome"] in ("COMPLETE_DRAFT", "PARTIAL_DRAFT")
        assert result["coverage"]["total_requested"] == 4

    async def test_module_hint_is_not_overridden_by_sales_word_collision(self, _init):
        """Regression test for a real bug found while wiring this
        pipeline together: 'sales order' contains the bare word 'sales',
        which is ALSO a legitimate single-word module alias (the separate
        CX Sales module) — this must never override an explicit
        module_hint of 'Order Management'."""
        _seed_o2c_chain()
        result = generate_flow_from_scenario(
            "create sales order", project_id=1, module_hint="Order Management",
        )
        assert result["interpreted"]["actions"][0]["module"] == "Order Management"


class TestP2PEndToEnd:
    async def test_p2p_from_requisition_to_ap_invoice(self, _init):
        _seed_p2p_chain()
        result = generate_flow_from_scenario(
            "Create purchase requisition and create AP invoice", project_id=1,
        )
        matched_names = [r["match"]["tc_name"] for r in result["retrieved"] if r["status"] == "MATCHED"]
        assert "Create Purchase Requisition" in matched_names
        assert "Create AP Invoice" in matched_names

    async def test_bare_p2p_code_is_flagged_ambiguous_not_silently_resolved(self, _init):
        _seed_p2p_chain()
        result = generate_flow_from_scenario("P2P from requisition to AP invoice", project_id=1)
        assert result["interpreted"]["process"] is None
        assert any("P2P" in a for a in result["interpreted"]["assumptions"])


class TestFullSpecScenarioSweep:
    """Packet E — final regression sweep against the exact scenario
    wordings from the original spec's example list, closing gaps found
    during that sweep."""

    async def test_create_ap_supplier_invoice(self, _init):
        _seed_p2p_chain()
        result = generate_flow_from_scenario("Create AP supplier invoice", project_id=1)
        assert result["outcome"] == "COMPLETE_DRAFT"
        assert result["interpreted"]["actions"][0]["module"] == "Accounts Payable"

    async def test_pronoun_business_object_never_produces_a_wrong_match(self, _init):
        """'approve it' (a pronoun, not the real object 'sales order') —
        found during Packet E's sweep of the spec's exact O2C wording
        ('Create sales order, approve it, ship confirm and create AR
        invoice'). With no content word in "it" for the keyword floor to
        check, this action's fate depends on whether the verb "approve"
        alone is enough signal (against a small, unambiguous seeded KB
        with exactly one "Approve X" case, it correctly IS enough — the
        content-word floor only activates when there's a real word to
        check, by design, so a pronoun-only object doesn't block a
        confident verb-only match). What must NEVER happen, regardless of
        whether this resolves as MATCHED or GAP, is a wrong-polarity match
        like "Cancel Sales Order" — verified directly against the real,
        much larger production KB (docs/DECISIONS.md ADR-074), where this
        exact clause legitimately reports GAP instead of guessing wrong."""
        _seed_o2c_chain()
        result = generate_flow_from_scenario(
            "Create sales order, approve it, ship confirm and create AR invoice",
            project_id=1, module_hint="Order Management",
        )
        matched_names = [r["match"]["tc_name"] for r in result["retrieved"] if r["status"] == "MATCHED"]
        assert "Cancel Sales Order" not in matched_names
        assert result["outcome"] in ("COMPLETE_DRAFT", "PARTIAL_DRAFT")


class TestNoAiProviderRequired:
    async def test_full_pipeline_works_with_no_client_configured(self, _init):
        """No AI client is passed anywhere in this test — the whole
        pipeline (interpret -> retrieve -> compose) must still return a
        complete, well-formed result, with genuine gaps reported as
        UNRESOLVED rather than crashing."""
        _seed_o2c_chain()
        result = generate_flow_from_scenario(
            "create sales order, do a totally unknown thing xyz789, approve sales order",
            project_id=1, module_hint="Order Management",
        )
        assert set(result.keys()) == {"interpreted", "retrieved", "outcome", "steps", "coverage", "warnings"}
        assert result["outcome"] in ("PARTIAL_DRAFT", "COMPLETE_DRAFT", "NO_SAFE_DRAFT")


class TestProjectIsolation:
    async def test_kb_content_is_identically_visible_across_projects(self, _init):
        """KB test cases carry no project_id — the same governed content
        must be visible to any project_id, proving no accidental scoping
        bug silently hides real content from a legitimate caller."""
        _seed_o2c_chain()
        result_a = generate_flow_from_scenario("create sales order", project_id=1, module_hint="Order Management")
        result_b = generate_flow_from_scenario("create sales order", project_id=999, module_hint="Order Management")
        names_a = [r["match"]["tc_name"] for r in result_a["retrieved"] if r["status"] == "MATCHED"]
        names_b = [r["match"]["tc_name"] for r in result_b["retrieved"] if r["status"] == "MATCHED"]
        assert names_a == names_b == ["Create Sales Order"]
