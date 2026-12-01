import copy
import unittest

from fusion_test_studio.contracts import (
    ContractError,
    FlowDefinition,
    LocatorCandidate,
    PublishedReportManifest,
    RecordingEvent,
    flow_from_dict,
    TestCaseDefinition,
    TestPlanDefinition,
    TestSuiteDefinition,
    ValueBinding,
)
from fusion_test_studio.locators import (
    build_locator_candidates,
    locator_score,
    locator_score_with_context,
    normalize_accessible_role,
)
from fusion_test_studio.healing import propose_healing
from fusion_test_studio.normalizer import normalize_events
from fusion_test_studio.package import PackageIntegrityError, export_flow_package, verify_flow_package
from fusion_test_studio.playback import StepResult, run_flow
from fusion_test_studio.security import (
    SecurityPolicyError,
    classify_value,
    normalize_recording_url,
    sanitize_attributes,
    validate_recording_url,
)
from fusion_test_studio.session import RecordingSession


KEY = b"k" * 32


def event(seq=1, action="CLICK", binding=None, attributes=None):
    return RecordingEvent(
        event_id=f"event-{seq}",
        session_id="session-1",
        sequence=seq,
        event_type=action,
        page_title="Create Purchase Order",
        url_pattern="/fscmUI/*",
        ui_profile="REDWOOD",
        element_role="button",
        element_name="Submit",
        element_label="Submit Purchase Order",
        attributes=attributes or {"id": "pt1:dyn:983747", "data-testid": "po-submit"},
        value_binding=binding or ValueBinding(),
    )


def flow(review_required=False, action="CLICK"):
    steps = normalize_events([event(action=action)])
    step = steps[0]
    object.__setattr__(step, "review_required", review_required)
    return FlowDefinition(
        "flow-1", "Create PO", 1, "project-1", "SCM", "Procurement", "Procure to Pay", "REDWOOD", steps, ["phase:SIT"]
    )


class Driver:
    def __init__(self, status="PASSED"):
        self.status = status

    def execute(self, step):
        locator = step.locator_candidates[0]
        return StepResult(step.step_id, self.status, f"{locator.strategy}:{locator.value}", "done")


class TM0Tests(unittest.TestCase):
    def test_noise_removed_and_sequence_compacted(self):
        result = normalize_events([event(1, "FOCUS"), event(2, "CLICK")])
        self.assertEqual([step.sequence for step in result], [1])
        self.assertEqual(result[0].source_event_ids, ["event-2"])

    def test_duplicate_consecutive_navigation_is_compacted(self):
        first = event(1, "NAVIGATE")
        second = event(2, "NAVIGATE")
        result = normalize_events([first, second])
        self.assertEqual(len(result), 1)

    def test_dynamic_id_penalized_and_test_id_wins(self):
        candidates = build_locator_candidates(
            "button", "Submit", "Submit PO", {"id": "pt1:dyn:983747", "data-testid": "po-submit"}
        )
        self.assertEqual(candidates[0].strategy, "test_id")
        self.assertFalse(any(candidate.value.startswith("id=") for candidate in candidates))

    def test_locator_bundle_contains_stable_and_safe_fallbacks(self):
        candidates = build_locator_candidates(
            "a",
            "Enterprise",
            "",
            {
                "data-automation-id": "enterprise-nav",
                "href": "/product/enterprise/",
                "placeholder": "Search products",
                "id": "nav-123456",
            },
        )
        values = {(candidate.strategy, candidate.value) for candidate in candidates}
        self.assertIn(("attribute", "data-automation-id=enterprise-nav"), values)
        self.assertIn(("role", "link:Enterprise"), values)
        self.assertIn(("attribute", "href=/product/enterprise/"), values)
        self.assertIn(("text", "Enterprise"), values)
        self.assertFalse(any(value.startswith("id=") for _, value in values))

    def test_row_context_adds_a_row_scoped_candidate_ranked_above_generic_fallbacks(self):
        """An element with no stable identity of its own (the common ADF/
        Redwood repeating-row pattern) gets a row_cell candidate scoped to
        the row's own stable attribute plus its position -- ranked above the
        plain id/name/placeholder/text fallbacks it would otherwise fall
        back to."""
        candidates = build_locator_candidates(
            "button",
            "Edit",
            "",
            {"id": "pt1:dyn:99887766"},
            row_context={"attribute": "data-oj-subid", "value": "row[3]", "cell_index": 2},
        )
        values = {(candidate.strategy, candidate.value): candidate for candidate in (candidates)}
        self.assertIn(("row_cell", "data-oj-subid=row[3]::2"), values)
        row_candidate = values[("row_cell", "data-oj-subid=row[3]::2")]
        text_candidate = next(c for c in candidates if c.strategy == "text")
        self.assertGreater(locator_score(row_candidate), locator_score(text_candidate))

    def test_no_row_context_means_no_row_cell_candidate(self):
        candidates = build_locator_candidates("button", "Edit", "", {})
        self.assertFalse(any(candidate.strategy == "row_cell" for candidate in candidates))

    def test_unsafe_href_is_not_recorded_as_locator(self):
        candidates = build_locator_candidates("a", "Bad", "", {"href": "javascript:alert(1)"})
        self.assertFalse(any(candidate.value.startswith("href=") for candidate in candidates))

    def test_normalized_absolute_href_is_added_alongside_raw_relative_candidate(self):
        candidates = build_locator_candidates(
            "a",
            "Registration Forms",
            "",
            {"href": "/use-cases/registration-forms/"},
            page_url="https://www.surveymonkey.com/",
        )
        values = {(candidate.strategy, candidate.value) for candidate in candidates}
        self.assertIn(("attribute", "href=/use-cases/registration-forms/"), values)
        self.assertIn(("attribute", "href=https://www.surveymonkey.com/use-cases/registration-forms/"), values)
        raw = next(c for c in candidates if c.value == "href=/use-cases/registration-forms/")
        normalized = next(
            c for c in candidates if c.value == "href=https://www.surveymonkey.com/use-cases/registration-forms/"
        )
        self.assertGreater(raw.stability, normalized.stability)

    def test_absolute_href_gets_no_redundant_normalized_variant(self):
        candidates = build_locator_candidates(
            "a", "Enterprise", "", {"href": "https://example.com/enterprise"}, page_url="https://example.com/"
        )
        hrefs = [c.value for c in candidates if c.strategy == "attribute" and c.value.startswith("href=")]
        self.assertEqual(hrefs, ["href=https://example.com/enterprise"])

    def test_ancestor_context_only_breaks_ties_never_outweighs_strategy(self):
        weak = LocatorCandidate("text", "Registration Forms", 0.55, 0.55, 0.90, "text last resort")
        strong = LocatorCandidate("role", "link:Registration Forms", 0.94, 0.90, 0.98, "accessible role and name")
        # even a perfect ancestor-context match on the weak candidate must not
        # let it outrank a much stronger strategy-tier candidate with none.
        boosted_weak = locator_score_with_context(weak, ["Solutions"], ["Solutions"])
        self.assertLess(boosted_weak, locator_score(strong))
        # no context available -> identical to plain locator_score (backward compatible).
        self.assertEqual(locator_score_with_context(weak, None, None), locator_score(weak))

    def test_ancestor_context_bonus_is_capped_and_deterministic(self):
        candidate = LocatorCandidate("text", "Registration Forms", 0.55, 0.55, 0.90, "text")
        base = locator_score(candidate)
        one_match = locator_score_with_context(candidate, ["Solutions"], ["Solutions", "Other"])
        many_matches = locator_score_with_context(
            candidate, ["Solutions", "Menu", "Nav", "X"], ["Solutions", "Menu", "Nav", "X"]
        )
        self.assertGreater(one_match, base)
        self.assertLessEqual(round(many_matches - base, 4), 0.06)

    def test_page_url_is_threaded_onto_every_semantic_step_not_only_navigate(self):
        event = RecordingEvent(
            "e1",
            "s1",
            1,
            "CLICK",
            "Home",
            "https://example.com/solutions/",
            "AUTO",
            element_role="a",
            element_name="Registration Forms",
            attributes={"href": "/registration/"},
        )
        steps = normalize_events([event])
        self.assertEqual(steps[0].page_url, "https://example.com/solutions/")

    def test_html_anchor_capture_becomes_accessible_link_role(self):
        candidates = build_locator_candidates("a", "Enterprise", "", {})
        self.assertEqual(candidates[0].value, "link:Enterprise")

    def test_input_roles_are_derived_from_control_type(self):
        self.assertEqual(normalize_accessible_role("input", {"type": "checkbox"}), "checkbox")
        self.assertEqual(normalize_accessible_role("input", {"type": "text"}), "textbox")

    def test_secret_never_persisted(self):
        classified = classify_value("Password", "SuperSecret123")
        self.assertEqual(classified["classification"], "SENSITIVE_REDACTED")
        self.assertIsNone(classified["value"])
        binding = ValueBinding(**classified)
        self.assertNotIn("SuperSecret123", repr(binding))

    def test_auth_headers_removed_from_attributes(self):
        result = sanitize_attributes({"aria-label": "Supplier", "Authorization": "Bearer abc.def"})
        self.assertEqual(result, {"aria-label": "Supplier"})

    def test_recording_host_exact_allowlist(self):
        self.assertEqual(
            validate_recording_url("https://fusion.example.com/fscmUI", ["fusion.example.com"]), "fusion.example.com"
        )
        with self.assertRaises(SecurityPolicyError):
            validate_recording_url("https://fusion.example.com.attacker.test", ["fusion.example.com"])

    def test_hostname_is_normalized_to_https(self):
        self.assertEqual(normalize_recording_url(" fusion.example.com/fscmUI "), "https://fusion.example.com/fscmUI")
        self.assertEqual(validate_recording_url("fusion.example.com", ["fusion.example.com"]), "fusion.example.com")

    def test_bad_url_has_controlled_error(self):
        for value in ("", "not a host", "http://fusion.example.com", "https://user:pass@fusion.example.com"):
            with self.assertRaises(SecurityPolicyError):
                normalize_recording_url(value)

    def test_signed_package_round_trip(self):
        package = export_flow_package(flow(), KEY)
        verify_flow_package(package, KEY)
        self.assertEqual(package["import_disposition"], "DRAFT_ONLY")

    def test_editor_payload_round_trips_through_strict_flow_contract(self):
        original = flow()
        rebuilt = flow_from_dict(original.to_dict())
        self.assertEqual(rebuilt.to_dict(), original.to_dict())

    def test_drag_and_drop_step_round_trips_with_target_locator_candidates(self):
        candidate = LocatorCandidate("role", "button:Submit", 0.9, 0.9, 0.9, "role match")
        target = LocatorCandidate("attribute", "data-testid=column-in-progress", 0.9, 0.9, 0.9, "test id match")
        f = flow()
        step = f.steps[0]
        object.__setattr__(step, "action", "DRAG_AND_DROP")
        object.__setattr__(step, "locator_candidates", [candidate])
        object.__setattr__(step, "target_locator_candidates", [target])
        rebuilt = flow_from_dict(f.to_dict())
        self.assertEqual(rebuilt.steps[0].target_locator_candidates[0].value, "data-testid=column-in-progress")
        self.assertEqual(rebuilt.to_dict(), f.to_dict())

    def test_drag_and_drop_step_without_target_locators_is_rejected(self):
        candidate = LocatorCandidate("role", "button:Submit", 0.9, 0.9, 0.9, "role match")
        f = flow()
        step = f.steps[0]
        object.__setattr__(step, "action", "DRAG_AND_DROP")
        object.__setattr__(step, "locator_candidates", [candidate])
        with self.assertRaises(ContractError):
            f.validate()

    def test_multi_select_step_round_trips_with_additional_targets(self):
        first = LocatorCandidate("attribute", "data-testid=row-1-select", 0.9, 0.9, 0.9, "test id match")
        second = LocatorCandidate("attribute", "data-testid=row-2-select", 0.9, 0.9, 0.9, "test id match")
        third = LocatorCandidate("attribute", "data-testid=row-3-select", 0.9, 0.9, 0.9, "test id match")
        f = flow()
        step = f.steps[0]
        object.__setattr__(step, "action", "MULTI_SELECT")
        object.__setattr__(step, "locator_candidates", [first])
        object.__setattr__(step, "additional_targets", [[second], [third]])
        rebuilt = flow_from_dict(f.to_dict())
        self.assertEqual(len(rebuilt.steps[0].additional_targets), 2)
        self.assertEqual(rebuilt.steps[0].additional_targets[1][0].value, "data-testid=row-3-select")
        self.assertEqual(rebuilt.to_dict(), f.to_dict())

    def test_multi_select_step_without_additional_targets_is_rejected(self):
        candidate = LocatorCandidate("attribute", "data-testid=row-1-select", 0.9, 0.9, 0.9, "test id match")
        f = flow()
        step = f.steps[0]
        object.__setattr__(step, "action", "MULTI_SELECT")
        object.__setattr__(step, "locator_candidates", [candidate])
        with self.assertRaises(ContractError):
            f.validate()

    def test_target_locator_candidates_rejected_on_a_non_drag_action(self):
        target = LocatorCandidate("attribute", "data-testid=column-in-progress", 0.9, 0.9, 0.9, "test id match")
        f = flow()
        object.__setattr__(f.steps[0], "target_locator_candidates", [target])
        with self.assertRaises(ContractError):
            f.validate()

    def test_additional_targets_rejected_on_a_non_multi_select_action(self):
        target = LocatorCandidate("attribute", "data-testid=row-2-select", 0.9, 0.9, 0.9, "test id match")
        f = flow()
        object.__setattr__(f.steps[0], "additional_targets", [[target]])
        with self.assertRaises(ContractError):
            f.validate()

    def test_drag_and_drop_recording_event_requires_a_captured_drop_target(self):
        drag_event = event(action="DRAG_AND_DROP")
        with self.assertRaises(ContractError):
            drag_event.validate()

    def test_drag_and_drop_recording_event_with_target_fields_validates(self):
        drag_event = RecordingEvent(
            event_id="event-1",
            session_id="session-1",
            sequence=1,
            event_type="DRAG_AND_DROP",
            page_title="Kanban Board",
            url_pattern="/fscmUI/*",
            ui_profile="REDWOOD",
            element_role="listitem",
            element_name="Card 1",
            element_label="Card 1",
            attributes={"data-testid": "card-1"},
            target_role="region",
            target_name="In Progress",
            target_label="In Progress column",
            target_attributes={"data-testid": "column-in-progress"},
        )
        drag_event.validate()

    def test_target_fields_rejected_on_a_non_drag_recording_event(self):
        click_event = event(action="CLICK")
        object.__setattr__(click_event, "target_role", "region")
        object.__setattr__(click_event, "target_attributes", {"data-testid": "column-in-progress"})
        with self.assertRaises(ContractError):
            click_event.validate()

    def test_normalize_events_builds_both_source_and_target_locators_for_a_drag(self):
        drag_event = RecordingEvent(
            event_id="event-1",
            session_id="session-1",
            sequence=1,
            event_type="DRAG_AND_DROP",
            page_title="Kanban Board",
            url_pattern="/fscmUI/*",
            ui_profile="REDWOOD",
            element_role="listitem",
            element_name="Card 1",
            element_label="Card 1",
            attributes={"data-testid": "card-1"},
            target_role="region",
            target_name="In Progress",
            target_label="In Progress column",
            target_attributes={"data-testid": "column-in-progress"},
        )
        steps = normalize_events([drag_event])
        self.assertEqual(len(steps), 1)
        step = steps[0]
        self.assertEqual(step.action, "DRAG_AND_DROP")
        self.assertTrue(step.locator_candidates)
        self.assertTrue(step.target_locator_candidates)
        self.assertIn("Card 1", step.business_description)
        self.assertIn("In Progress column", step.business_description)
        step.validate()

    def test_normalize_events_confidence_reflects_the_weaker_of_source_and_target(self):
        # Weak source (only a visible name -> "text last resort" candidate),
        # strong target (a stable data-testid) -- deliberately asymmetric so
        # min(source, target) is unambiguous regardless of which side it is.
        drag_event = RecordingEvent(
            event_id="event-1",
            session_id="session-1",
            sequence=1,
            event_type="DRAG_AND_DROP",
            page_title="Kanban Board",
            url_pattern="/fscmUI/*",
            ui_profile="REDWOOD",
            element_role="",
            element_name="Card 1",
            element_label="",
            attributes={},
            target_role="region",
            target_name="In Progress",
            target_label="In Progress column",
            target_attributes={"data-testid": "column-in-progress"},
        )
        step = normalize_events([drag_event])[0]
        from fusion_test_studio.locators import locator_score

        source_score = locator_score(step.locator_candidates[0])
        target_score = locator_score(step.target_locator_candidates[0])
        self.assertLess(source_score, target_score)
        self.assertEqual(step.confidence, min(source_score, target_score))
        self.assertTrue(step.review_required)

    def test_every_existing_action_still_normalizes_without_a_keyerror(self):
        from fusion_test_studio.contracts import ALLOWED_ACTIONS

        for action in ALLOWED_ACTIONS - {"NAVIGATE", "DRAG_AND_DROP", "MULTI_SELECT"}:
            steps = normalize_events([event(action=action)])
            self.assertEqual(len(steps), 1, action)
            self.assertNotIn("{", steps[0].business_description, action)

    def test_legacy_recorded_navigation_recovers_url_from_description(self):
        payload = flow().to_dict()
        payload["steps"][0]["action"] = "NAVIGATE"
        payload["steps"][0]["business_description"] = "Navigate to https://fusion.example.com/fscmUI"
        payload["steps"][0]["expected"] = None
        rebuilt = flow_from_dict(payload)
        self.assertEqual(rebuilt.steps[0].expected["url"], "https://fusion.example.com/fscmUI")

    def test_package_tampering_detected(self):
        package = export_flow_package(flow(), KEY)
        tampered = copy.deepcopy(package)
        tampered["payload"]["name"] = "Changed"
        with self.assertRaises(PackageIntegrityError):
            verify_flow_package(tampered, KEY)

    def test_unknown_package_contract_rejected_even_when_resigned(self):
        package = export_flow_package(flow(), KEY)
        package["schema_version"] = "99.0.0"
        with self.assertRaises(PackageIntegrityError):
            verify_flow_package(package, KEY)

    def test_unreviewed_step_blocks_playback(self):
        result = run_flow(flow(review_required=True), Driver())
        self.assertEqual(result["status"], "BLOCKED")

    def test_sensitive_step_requires_explicit_approval(self):
        result = run_flow(flow(review_required=False, action="SUBMIT"), Driver())
        self.assertEqual(result["status"], "BLOCKED")
        approved = run_flow(flow(review_required=False, action="SUBMIT"), Driver(), approved_for_sensitive_actions=True)
        self.assertEqual(approved["status"], "PASSED")

    def test_execution_stops_on_failure_and_keeps_evidence(self):
        result = run_flow(flow(), Driver("FAILED"))
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(len(result["steps"]), 1)

    def test_data_driven_run_substitutes_variable_bindings_per_row(self):
        """ValueBinding.classification == VARIABLE existed since the initial
        hardening pass but nothing resolved it -- a data-driven test always
        replayed its recorded literal. Confirms the substitution actually
        reaches the driver, once per row."""
        variable_flow = flow()
        object.__setattr__(
            variable_flow.steps[0], "value_binding", ValueBinding(classification="VARIABLE", reference="supplier_name")
        )
        seen_values = []

        class RecordingDriver:
            def execute(self, step):
                seen_values.append(step.value_binding.value)
                locator = step.locator_candidates[0]
                return StepResult(step.step_id, "PASSED", f"{locator.strategy}:{locator.value}", "done")

        result = run_flow(
            variable_flow, RecordingDriver(), data_table=[{"supplier_name": "Acme"}, {"supplier_name": "Globex"}]
        )
        self.assertEqual(result["status"], "PASSED")
        self.assertEqual(len(result["rows"]), 2)
        self.assertEqual(seen_values, ["Acme", "Globex"])

    def test_data_driven_run_fails_that_row_closed_on_missing_variable(self):
        variable_flow = flow()
        object.__setattr__(
            variable_flow.steps[0], "value_binding", ValueBinding(classification="VARIABLE", reference="supplier_name")
        )
        result = run_flow(variable_flow, Driver(), data_table=[{"wrong_key": "Acme"}])
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["rows"][0]["status"], "ERROR")
        self.assertIn("supplier_name", result["rows"][0]["readiness_errors"][0])

    def test_omitting_data_table_keeps_the_original_single_run_shape(self):
        result = run_flow(flow(), Driver())
        self.assertNotIn("rows", result)
        self.assertEqual(result["status"], "PASSED")

    def test_run_level_retry_recovers_from_a_transient_first_step_timeout(self):
        """A Playwright TimeoutError on the very first step -- the same
        actionability-interception signal the existing per-action retry
        already targets -- gets one automatic whole-run retry, clearly
        labeled, since nothing has executed yet and a retry can't
        double-execute a side effect."""

        class FlakyOnceDriver:
            def __init__(self):
                self.calls = 0

            def execute(self, step):
                self.calls += 1
                locator = step.locator_candidates[0]
                if self.calls == 1:
                    return StepResult(step.step_id, "FAILED", "", "TimeoutError: locator resolved late")
                return StepResult(step.step_id, "PASSED", f"{locator.strategy}:{locator.value}", "done")

        driver = FlakyOnceDriver()
        result = run_flow(flow(), driver)
        self.assertEqual(result["status"], "PASSED")
        self.assertTrue(result.get("auto_retried"))
        self.assertEqual(driver.calls, 2)

    def test_run_level_retry_never_fires_past_the_first_step(self):
        """A transient failure on a LATER step is never retried at the run
        level -- only the per-action retry inside _resolve_and_act (within
        that single step's own timeout) ever applies there, to avoid
        re-executing steps that already succeeded."""

        class FailsOnSecondStepDriver:
            def __init__(self):
                self.calls = 0

            def execute(self, step):
                self.calls += 1
                if self.calls == 1:
                    return StepResult(step.step_id, "PASSED", "role:x", "done")
                return StepResult(step.step_id, "FAILED", "", "TimeoutError: locator resolved late")

        two_step_flow = flow()
        second_step = copy.deepcopy(two_step_flow.steps[0])
        object.__setattr__(second_step, "step_id", "step_002")
        object.__setattr__(second_step, "sequence", 2)
        object.__setattr__(two_step_flow, "steps", [two_step_flow.steps[0], second_step])
        driver = FailsOnSecondStepDriver()
        result = run_flow(two_step_flow, driver)
        self.assertEqual(result["status"], "FAILED")
        self.assertNotIn("auto_retried", result)
        self.assertEqual(driver.calls, 2)

    def test_run_level_retry_never_fires_for_an_assertion_failure(self):
        """A genuine logic failure (the recorded flow's own assertion) is
        never retried, even on the first step -- retrying would mask a real
        defect rather than route around a flaky environment."""

        class AssertionFailsDriver:
            def __init__(self):
                self.calls = 0

            def execute(self, step):
                self.calls += 1
                return StepResult(step.step_id, "FAILED", "", "AssertionError: recorded value did not match")

        driver = AssertionFailsDriver()
        result = run_flow(flow(), driver)
        self.assertEqual(result["status"], "FAILED")
        self.assertNotIn("auto_retried", result)
        self.assertEqual(driver.calls, 1)

    def test_recording_session_is_ordered_and_append_only(self):
        session = RecordingSession("session-1", "project-1", "fusion.example.com")
        session.start()
        session.append(event(1))
        with self.assertRaises(ContractError):
            session.append(event(1))
        snapshot = session.finish()
        snapshot.clear()
        self.assertEqual(len(session.events), 1)

    def test_recording_session_has_a_bounded_event_limit(self):
        session = RecordingSession("session-1", "project-1", "fusion.example.com")
        session.start()
        for sequence in range(1, 5001):
            session.append(event(sequence))
        with self.assertRaisesRegex(ContractError, "event limit reached"):
            session.append(event(5001))

    def test_test_manager_hierarchy_contracts(self):
        case = TestCaseDefinition(
            "TC-001",
            "Create purchase order",
            "project-1",
            "AUTOMATED",
            "SCM",
            "Procurement",
            "Procure to Pay",
            "HIGH",
            "HIGH",
            ["release:26D", "phase:SIT"],
            "flow-1",
        )
        suite = TestSuiteDefinition("SUITE-001", "Procurement regression", "project-1", [case.test_case_id])
        plan = TestPlanDefinition("PLAN-001", "26D validation", "project-1", "26D", "env-test", [suite.suite_id])
        case.validate()
        suite.validate()
        plan.validate()

    def test_empty_test_plan_is_rejected(self):
        plan = TestPlanDefinition("PLAN-001", "Empty", "project-1", "26D", "env-test", [])
        with self.assertRaises(ContractError):
            plan.validate()

    def test_published_report_requires_run_lineage(self):
        report = PublishedReportManifest(
            "REPORT-1",
            "RELEASE_SIGN_OFF",
            "project-1",
            "PLAN-1",
            [],
            "scope-hash",
            "content-hash",
            "2026-09-03T00:00:00Z",
            "user-1",
        )
        with self.assertRaises(ContractError):
            report.validate()

    def test_high_confidence_healing_is_runtime_only(self):
        candidates = [LocatorCandidate("test_id", "search", 1.0, 1.0, 1.0, "environment-validated stable id", 1)]
        proposal = propose_healing("step-1", "CLICK", "old", candidates)
        self.assertEqual(proposal.disposition, "RUNTIME_RECOVERY")
        self.assertTrue(proposal.may_continue_this_run)
        self.assertTrue(proposal.requires_human_review)

    def test_healing_side_defaults_to_source_and_never_affects_disposition(self):
        candidates = [LocatorCandidate("test_id", "search", 1.0, 1.0, 1.0, "environment-validated stable id", 1)]
        default_proposal = propose_healing("step-1", "CLICK", "old", candidates)
        target_proposal = propose_healing("step-1", "CLICK", "old", candidates, side="target")
        self.assertEqual(default_proposal.side, "source")
        self.assertEqual(target_proposal.side, "target")
        self.assertEqual(default_proposal.disposition, target_proposal.disposition)
        self.assertEqual(default_proposal.confidence, target_proposal.confidence)

    def test_healing_side_must_be_source_or_target(self):
        candidates = [LocatorCandidate("test_id", "search", 1.0, 1.0, 1.0, "environment-validated stable id", 1)]
        with self.assertRaises(ValueError):
            propose_healing("step-1", "CLICK", "old", candidates, side="drop_target")

    def test_sensitive_and_production_healing_never_auto_continues(self):
        candidates = build_locator_candidates("button", "Submit", "Submit", {"data-testid": "submit"})
        for action, production in (("SUBMIT", False), ("CLICK", True)):
            proposal = propose_healing("step-1", action, "old", candidates, production)
            self.assertEqual(proposal.disposition, "REVIEW_REQUIRED")
            self.assertFalse(proposal.may_continue_this_run)


if __name__ == "__main__":
    unittest.main()
