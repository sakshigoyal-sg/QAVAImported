"""
Wave 3 Packet 3.11 (ADR-073) — tests for core/scenario_interpreter.py.

No temp-DB fixture needed — this module reads only static JSON reference
files (data/oracle_taxonomy.json, data/oracle_module_registry.json), never
the database. No LLM/AI provider is configured anywhere in this test run
(no API keys set), which is itself the point: interpret_scenario() must
return a complete, usable result on the deterministic path alone.
"""
from core.scenario_interpreter import ScenarioAction, interpret_scenario

# The 6 example scenarios from the user's own spec.
EXAMPLES = [
    "Create and approve a purchase requisition",
    "Create GL journal and post it",
    "Create genral ledger journal",
    "P2P from requisition to AP invoice",
    "Create supplier, purchase order, receipt and invoice",
    "Order to cash from sales order through customer payment",
]


class TestExampleScenarios:
    def test_all_examples_return_well_formed_structure(self):
        """Every example must produce the full spec-shaped dict, never
        raise, and never leave a required key missing."""
        for text in EXAMPLES:
            result = interpret_scenario(text, project_id=1)
            assert set(result.keys()) == {
                "scenario_name", "process", "modules", "actions",
                "assumptions", "unresolved_terms",
            }
            assert isinstance(result["actions"], list)
            assert isinstance(result["modules"], list)

    def test_create_and_approve_requisition_produces_two_ordered_actions(self):
        result = interpret_scenario("Create and approve a purchase requisition", project_id=1)
        actions = [a["action"] for a in result["actions"]]
        assert actions == [ScenarioAction.CREATE.value, ScenarioAction.APPROVE.value]
        assert result["actions"][0]["sequence"] == 1
        assert result["actions"][1]["sequence"] == 2

    def test_gl_journal_post_resolves_general_ledger_module_and_two_actions(self):
        result = interpret_scenario("Create GL journal and post it", project_id=1)
        assert "General Ledger" in result["modules"]
        actions = [a["action"] for a in result["actions"]]
        assert ScenarioAction.CREATE.value in actions
        assert ScenarioAction.POST.value in actions

    def test_typo_genral_ledger_still_resolves_general_ledger_module(self):
        result = interpret_scenario("Create genral ledger journal", project_id=1)
        assert result["modules"] == ["General Ledger"]
        # The typo is fixed ONLY for module resolution, never rewritten
        # into the user-facing text (see _fuzzy_correct_word's docstring
        # on why a blanket text-rewrite pass was tried and reverted).
        assert "genral" in result["actions"][0]["business_object"]

    def test_p2p_ambiguity_is_flagged_not_silently_resolved(self):
        """Regression test for a real design finding: data/oracle_taxonomy.json
        defines its OWN 'P2P' code as 'Plan to Perform', not the common
        industry 'Procure-to-Pay' this scenario clearly means (requisition/
        AP invoice are procurement vocabulary). Must never silently assert
        the wrong process."""
        result = interpret_scenario("P2P from requisition to AP invoice", project_id=1)
        assert result["process"] is None
        assert any("P2P" in a and "ambiguous" in a for a in result["assumptions"])
        assert "Accounts Payable" in result["modules"]

    def test_supplier_po_receipt_invoice_produces_ordered_actions(self):
        result = interpret_scenario("Create supplier, purchase order, receipt and invoice", project_id=1)
        actions = [a["action"] for a in result["actions"]]
        assert ScenarioAction.CREATE.value in actions
        assert ScenarioAction.RECEIVE.value in actions
        assert ScenarioAction.INVOICE.value in actions

    def test_order_to_cash_resolves_process_name_verbatim(self):
        result = interpret_scenario("Order to cash from sales order through customer payment", project_id=1)
        assert result["process"] == "Order to Cash"


class TestAbbreviationExpansion:
    def test_gl_ap_ar_are_expanded_before_module_resolution(self):
        assert interpret_scenario("Create GL journal", project_id=1)["modules"] == ["General Ledger"]
        assert interpret_scenario("Create AP invoice", project_id=1)["modules"] == ["Accounts Payable"]
        assert interpret_scenario("Create AR invoice", project_id=1)["modules"] == ["Accounts Receivable"]

    def test_po_abbreviation_expands_into_business_object_text(self):
        """PO expands to "purchase order" (a phrase, not itself a module
        name) — verifies the abbreviation is spelled out in the readable
        business_object rather than left as a bare, ambiguous "PO"."""
        result = interpret_scenario("Create PO for supplier", project_id=1)
        assert "purchase order" in result["actions"][0]["business_object"]

    def test_o2c_r2r_s2p_process_codes_resolve(self):
        assert interpret_scenario("run the O2C process", project_id=1)["process"] == "Order to Cash"
        assert interpret_scenario("run the R2R process", project_id=1)["process"] == "Record to Report"
        assert interpret_scenario("run the S2P process", project_id=1)["process"] == "Source to Pay"


class TestCompoundActionSplitting:
    def test_compound_action_shares_one_business_object_not_split_incorrectly(self):
        """'create and submit requisition' must produce TWO actions
        (CREATE, SUBMIT) both referencing 'requisition' — not an orphan
        action-less 'create' fragment and a separate 'submit requisition'
        fragment, which is what a naive comma/and-split alone would do."""
        result = interpret_scenario("create and submit requisition", project_id=1)
        assert len(result["actions"]) == 2
        assert result["actions"][0]["action"] == ScenarioAction.CREATE.value
        assert result["actions"][1]["action"] == ScenarioAction.SUBMIT.value
        assert result["actions"][0]["business_object"] == result["actions"][1]["business_object"] == "requisition"
        assert result["unresolved_terms"] == []


class TestUnresolvedTerms:
    def test_sentence_with_no_recognizable_action_verb_is_unresolved_not_guessed(self):
        result = interpret_scenario("Migrate the legacy widget frobnicator", project_id=1)
        assert result["actions"] == []
        assert result["unresolved_terms"] == ["Migrate the legacy widget frobnicator"]


class TestWordBoundaryRegressions:
    """Regression guards for two real bugs found while building this
    module: naive substring matching (not word-boundary) let 'pay' match
    inside 'payable' and an unrelated module alias 'oic' match inside
    'invoice'."""

    def test_payable_does_not_trigger_pay_action(self):
        result = interpret_scenario("Create accounts payable report", project_id=1)
        actions = [a["action"] for a in result["actions"]]
        assert ScenarioAction.PAY.value not in actions

    def test_invoice_does_not_resolve_to_oic_module(self):
        result = interpret_scenario("Create supplier invoice", project_id=1)
        assert "OIC" not in result["modules"]


class TestIndependentReviewRegressions:
    """Regression guards for 5 real bugs an independent review found in
    this module's first draft, each verified fixed by direct empirical
    testing before this test was written."""

    def test_business_object_noun_matching_a_verb_keyword_is_not_a_second_action(self):
        """'PAY the AP invoice...' must produce only PAY — 'invoice' is
        the business object, not a second INVOICE action, even though
        'invoice' is itself a recognized action keyword."""
        result = interpret_scenario("PAY the AP invoice for the Payable department", project_id=1)
        actions = [a["action"] for a in result["actions"]]
        assert actions == [ScenarioAction.PAY.value]

    def test_three_clause_scenario_with_short_middle_clause_loses_no_clause(self):
        """'post it' (2 words, a complete valid action) must never be
        wrongly merged with a following clause — doing so previously
        caused 'email the finance team' to silently vanish entirely."""
        result = interpret_scenario("Create GL journal, post it, and email the finance team", project_id=1)
        actions = [(a["action"], a["business_object"]) for a in result["actions"]]
        assert (ScenarioAction.POST.value, "it") in actions
        assert result["unresolved_terms"] == ["email the finance team"]

    def test_three_chained_compound_verbs_all_share_the_real_object(self):
        """'create and approve and submit the requisition' — a chain of
        3 bare verbs — must merge all the way through to the real object,
        not stop early on another unaccounted verb."""
        result = interpret_scenario("Create and approve and submit the requisition", project_id=1)
        objects = {a["business_object"] for a in result["actions"]}
        assert objects == {"the requisition"}
        assert [a["action"] for a in result["actions"]] == [
            ScenarioAction.CREATE.value, ScenarioAction.APPROVE.value, ScenarioAction.SUBMIT.value,
        ]

    def test_business_object_preserves_original_case_for_identifiers(self):
        result = interpret_scenario("Create Supplier XYZ-123 Record", project_id=1)
        assert result["actions"][0]["business_object"] == "Supplier XYZ-123 Record"

    def test_module_json_loads_are_wrapped_defensively(self):
        """A corrupted/restructured governed data file must not crash app
        startup or test collection at import time — this module's two
        JSON loads (data/oracle_taxonomy.json, data/oracle_module_registry.json)
        must each be wrapped in their own try/except, matching the
        established pattern in core/impact_analyzer.py's equivalent
        loader. Checked structurally since simulating an actual corrupted
        file would require a subprocess-level re-import."""
        import inspect
        import core.scenario_interpreter as module
        source = inspect.getsource(module)
        assert source.count("except Exception:") >= 2
        assert "_TAXONOMY = {}" in source
        assert "_MODULE_REGISTRY = {}" in source


class TestNoLlmRequired:
    def test_interpret_scenario_never_requires_an_llm_call(self):
        """No AI client is constructed anywhere in this module today —
        this test exists to catch a future regression if LLM-assist is
        added without preserving the no-provider-required guarantee."""
        import core.scenario_interpreter as module
        assert not hasattr(module, "create_ai_client")
        for text in EXAMPLES:
            result = interpret_scenario(text, project_id=1)
            assert isinstance(result, dict)
