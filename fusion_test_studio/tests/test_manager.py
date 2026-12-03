import json, tempfile, unittest
from fusion_test_studio.manager import TestManager
from fusion_test_studio.healing import propose_healing
from fusion_test_studio.contracts import LocatorCandidate


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.m = TestManager(self.tmp.name + "/studio.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_end_to_end_plan_selection_and_report(self):
        a = self.m.create_case("p1", "Create order", ["SCM", "critical"])
        b = self.m.create_case("p1", "Ship order", ["SCM"])
        suite = self.m.create_suite("p1", "O2C", [a["id"], b["id"]], {b["id"]: "Fulfilment"})
        plan = self.m.create_plan("p1", "26D", "26D", "test", [suite])
        run = self.m.run("p1", plan, lambda c: {"status": "PASSED"}, [a["id"]])
        self.assertEqual(run["status"], "PASSED")
        report = self.m.publish("p1", plan, [run["id"]], "reviewer")
        self.assertTrue(report["manifest"]["immutable"])
        self.assertEqual(len(self.m.suites("p1")), 1)
        self.assertEqual(len(self.m.plans("p1")), 1)
        self.assertEqual(len(self.m.runs("p1")), 1)
        self.assertEqual(len(self.m.reports("p1")), 1)

    def test_project_isolation(self):
        case = self.m.create_case("p1", "Secret case")
        with self.assertRaises(KeyError):
            self.m.case("p2", case["id"])

    def test_portal_database_forbidden(self):
        with self.assertRaises(ValueError):
            TestManager("/tmp/portal.db")

    def test_invalid_cross_project_suite(self):
        case = self.m.create_case("p2", "Other")
        with self.assertRaises(KeyError):
            self.m.create_suite("p1", "bad", [case["id"]])

    def test_report_is_database_immutable(self):
        c = self.m.create_case("p1", "Case")
        s = self.m.create_suite("p1", "S", [c["id"]])
        p = self.m.create_plan("p1", "P", "26D", "test", [s])
        r = self.m.run("p1", p, lambda c: {"status": "PASSED"})
        report = self.m.publish("p1", p, [r["id"]], "owner")
        with self.assertRaises(Exception):
            with self.m.db() as db:
                db.execute("UPDATE reports SET content=? WHERE id=?", ("{}", report["manifest"]["id"]))

    def test_report_requires_runs_from_the_selected_plan(self):
        c = self.m.create_case("p1", "Case")
        s = self.m.create_suite("p1", "S", [c["id"]])
        p1 = self.m.create_plan("p1", "P1", "26D", "test", [s])
        p2 = self.m.create_plan("p1", "P2", "26D", "test", [s])
        r = self.m.run("p1", p1, lambda case: {"status": "PASSED"})
        with self.assertRaisesRegex(ValueError, "at least one"):
            self.m.publish("p1", p1, [], "owner")
        with self.assertRaisesRegex(ValueError, "missing or foreign run"):
            self.m.publish("p1", p2, [r["id"]], "owner")

    def test_recorded_draft_can_be_edited_with_revision_protection(self):
        case = self.m.create_case("p1", "Recorded", ["source:recording"], {"name": "flow", "steps": []})
        saved = self.m.update_case(
            "p1", case["id"], "Recorded order", ["source:recording"], {"name": "changed", "steps": []}, 1
        )
        self.assertEqual(saved["revision"], 2)
        self.assertEqual(saved["flow"]["name"], "changed")
        with self.assertRaisesRegex(ValueError, "changed elsewhere"):
            self.m.update_case("p1", case["id"], "Stale", [], {"steps": []}, 1)

    def test_single_case_execution_is_persisted(self):
        case = self.m.create_case(
            "p1",
            "Recorded",
            ["status:draft"],
            {"name": "flow", "steps": [{"step_id": "step_001", "review_required": False}]},
        )
        case = self.m.approve_case("p1", case["id"], 1)
        self.assertEqual(case["status"], "READY")
        self.assertIn("status:ready", case["tags"])
        self.assertNotIn("status:draft", case["tags"])
        run = self.m.run_case(
            "p1",
            case["id"],
            lambda _case: {"status": "PASSED", "mode": "MANAGED_BROWSER", "steps": [{"status": "PASSED"}]},
        )
        self.assertEqual(run["status"], "PASSED")
        self.assertEqual(run["mode"], "MANAGED_BROWSER")
        with self.m.db() as db:
            stored = db.execute("SELECT * FROM runs WHERE id=?", (run["id"],)).fetchone()
        self.assertIsNotNone(stored)
        self.assertEqual(stored["plan_id"], "ADHOC:" + case["id"])

    def test_draft_cannot_execute_before_review_and_approval(self):
        case = self.m.create_case("p1", "Recorded", [], {"steps": [{"step_id": "step_001", "review_required": True}]})
        with self.assertRaisesRegex(ValueError, "READY"):
            self.m.run_case("p1", case["id"], lambda _case: {"status": "PASSED"})
        with self.assertRaisesRegex(ValueError, "review is still required"):
            self.m.approve_case("p1", case["id"], 1)

    def _draft_with_step(self):
        return self.m.create_case(
            "p1",
            "Recorded",
            ["source:browser-extension", "status:draft"],
            {
                "name": "flow",
                "steps": [
                    {
                        "step_id": "step_005",
                        "sequence": 5,
                        "action": "CLICK",
                        "business_description": "Select Registration Forms",
                        "object_key": "auto.registration_forms",
                        "locator_candidates": [
                            {
                                "strategy": "attribute",
                                "value": "href=/old",
                                "stability": 0.8,
                                "uniqueness": 0.8,
                                "readability": 0.8,
                                "reason": "r",
                                "match_count": None,
                                "frame_path": "",
                            }
                        ],
                        "review_required": False,
                        "confidence": 0.9,
                        "timeout_seconds": 30,
                    }
                ],
            },
        )

    def test_healing_approval_appends_candidate_preserves_history_and_demotes_ready_to_draft(self):
        case = self._draft_with_step()
        ready = self.m.approve_case("p1", case["id"], 1)
        self.assertEqual(ready["status"], "READY")
        candidate = LocatorCandidate("attribute", "href=/new", 0.9, 0.9, 0.9, "rediscovered", match_count=1)
        proposal = propose_healing("step_005", "CLICK", "href=/old", [candidate])
        self.assertEqual(proposal.disposition, "REVIEW_REQUIRED")
        eid = self.m.record_healing_event(
            "p1", case["id"], "step_005", "RUN-1", proposal, page_url="https://x/", ancestor_context=["Solutions"]
        )
        pending = self.m.pending_healing_events("p1")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["id"], eid)
        result = self.m.review_healing_event("p1", eid, "reviewer@x", "APPROVE", expected_revision=2)
        self.assertEqual(result["status"], "APPROVED")
        self.assertEqual(result["case_status"], "DRAFT")
        healed = self.m.case("p1", case["id"])
        self.assertEqual(healed["status"], "DRAFT")
        self.assertNotIn("status:ready", healed["tags"])
        self.assertIn("status:draft", healed["tags"])
        candidates = healed["flow"]["steps"][0]["locator_candidates"]
        self.assertEqual(len(candidates), 2)
        self.assertEqual(candidates[0]["value"], "href=/old")
        self.assertEqual(candidates[1]["value"], "href=/new")
        self.assertTrue(healed["flow"]["steps"][0]["review_required"])
        self.assertEqual(self.m.pending_healing_events("p1"), [])

    def _draft_with_drag_step(self):
        return self.m.create_case(
            "p1",
            "Recorded",
            ["source:browser-extension", "status:draft"],
            {
                "name": "flow",
                "steps": [
                    {
                        "step_id": "step_005",
                        "sequence": 5,
                        "action": "DRAG_AND_DROP",
                        "business_description": "Drag Card 1 to In Progress",
                        "object_key": "auto.card_1",
                        "locator_candidates": [
                            {
                                "strategy": "text",
                                "value": "Card 1",
                                "stability": 0.55,
                                "uniqueness": 0.55,
                                "readability": 0.9,
                                "reason": "r",
                                "match_count": None,
                                "frame_path": "",
                            }
                        ],
                        "target_locator_candidates": [
                            {
                                "strategy": "attribute",
                                "value": "data-testid=column-in-progress",
                                "stability": 0.95,
                                "uniqueness": 0.95,
                                "readability": 0.82,
                                "reason": "r",
                                "match_count": None,
                                "frame_path": "",
                            }
                        ],
                        "review_required": False,
                        "confidence": 0.7,
                        "timeout_seconds": 30,
                    }
                ],
            },
        )

    def test_source_side_healing_approval_appends_into_locator_candidates(self):
        case = self._draft_with_drag_step()
        ready = self.m.approve_case("p1", case["id"], 1)
        candidate = LocatorCandidate("attribute", "id=new-card", 0.9, 0.9, 0.9, "rediscovered", match_count=1)
        proposal = propose_healing("step_005", "DRAG_AND_DROP", "text:Card 1", [candidate], side="source")
        self.assertEqual(proposal.side, "source")
        eid = self.m.record_healing_event("p1", case["id"], "step_005", "RUN-1", proposal)
        self.m.review_healing_event("p1", eid, "reviewer@x", "APPROVE", expected_revision=2)
        healed = self.m.case("p1", case["id"])
        step = healed["flow"]["steps"][0]
        self.assertEqual(len(step["locator_candidates"]), 2)
        self.assertEqual(step["locator_candidates"][1]["value"], "id=new-card")
        self.assertEqual(
            len(step["target_locator_candidates"]), 1, "the target side must be untouched by a source-side approval"
        )

    def test_target_side_healing_approval_appends_into_target_locator_candidates(self):
        case = self._draft_with_drag_step()
        ready = self.m.approve_case("p1", case["id"], 1)
        candidate = LocatorCandidate(
            "attribute", "data-testid=new-column", 0.9, 0.9, 0.9, "rediscovered", match_count=1
        )
        proposal = propose_healing(
            "step_005", "DRAG_AND_DROP", "attribute:data-testid=column-in-progress", [candidate], side="target"
        )
        self.assertEqual(proposal.side, "target")
        eid = self.m.record_healing_event("p1", case["id"], "step_005", "RUN-1", proposal)
        self.m.review_healing_event("p1", eid, "reviewer@x", "APPROVE", expected_revision=2)
        healed = self.m.case("p1", case["id"])
        step = healed["flow"]["steps"][0]
        self.assertEqual(len(step["target_locator_candidates"]), 2)
        self.assertEqual(step["target_locator_candidates"][1]["value"], "data-testid=new-column")
        self.assertEqual(
            len(step["locator_candidates"]), 1, "the source side must be untouched by a target-side approval"
        )

    def _draft_with_three_click_rows(self):
        def click_step(n):
            return {
                "step_id": f"step_{n:03d}",
                "sequence": n,
                "action": "CLICK",
                "business_description": f"Select row {n}",
                "object_key": f"auto.row_{n}",
                "locator_candidates": [
                    {
                        "strategy": "attribute",
                        "value": f"data-testid=row-{n}-select",
                        "stability": 0.95,
                        "uniqueness": 0.95,
                        "readability": 0.82,
                        "reason": "stable test id",
                        "match_count": None,
                        "frame_path": "",
                    }
                ],
                "review_required": False,
                "confidence": 0.9,
                "timeout_seconds": 30,
            }

        return self.m.create_case(
            "p1", "Recorded", ["status:draft"], {"name": "flow", "steps": [click_step(1), click_step(2), click_step(3)]}
        )

    def test_combine_contiguous_click_steps_into_one_multi_select_and_demotes_ready(self):
        case = self._draft_with_three_click_rows()
        ready = self.m.approve_case("p1", case["id"], 1)
        self.assertEqual(ready["status"], "READY")
        result = self.m.combine_into_multi_select("p1", case["id"], ["step_001", "step_002"], 2)
        self.assertEqual(result["status"], "DRAFT")
        self.assertIn("status:draft", result["tags"])
        self.assertNotIn("status:ready", result["tags"])
        steps = result["flow"]["steps"]
        self.assertEqual(len(steps), 2, "two CLICK steps must collapse into one MULTI_SELECT plus the untouched third")
        self.assertEqual(steps[0]["action"], "MULTI_SELECT")
        self.assertEqual(steps[0]["step_id"], "step_001")
        self.assertEqual(steps[0]["sequence"], 1)
        self.assertEqual(len(steps[0]["additional_targets"]), 1)
        self.assertTrue(steps[0]["review_required"])
        self.assertEqual(steps[1]["action"], "CLICK")
        self.assertEqual(steps[1]["step_id"], "step_002", "the untouched third step must be renumbered after the merge")

    def test_combine_rejects_non_contiguous_selection(self):
        case = self._draft_with_three_click_rows()
        with self.assertRaisesRegex(ValueError, "contiguous"):
            self.m.combine_into_multi_select("p1", case["id"], ["step_001", "step_003"], 1)

    def test_combine_rejects_a_non_click_step_in_the_selection(self):
        case = self._draft_with_three_click_rows()
        with self.m.db() as c:
            row = c.execute("SELECT flow FROM cases WHERE id=?", (case["id"],)).fetchone()
            flow = json.loads(row["flow"])
            flow["steps"][1]["action"] = "SUBMIT"
            c.execute("UPDATE cases SET flow=? WHERE id=?", (json.dumps(flow), case["id"]))
        with self.assertRaisesRegex(ValueError, "only CLICK steps"):
            self.m.combine_into_multi_select("p1", case["id"], ["step_001", "step_002"], 1)

    def test_combine_rejects_fewer_than_two_or_duplicate_step_ids(self):
        case = self._draft_with_three_click_rows()
        with self.assertRaises(ValueError):
            self.m.combine_into_multi_select("p1", case["id"], ["step_001"], 1)
        with self.assertRaises(ValueError):
            self.m.combine_into_multi_select("p1", case["id"], ["step_001", "step_001"], 1)

    def test_combine_rejects_stale_revision(self):
        case = self._draft_with_three_click_rows()
        with self.assertRaisesRegex(ValueError, "changed elsewhere"):
            self.m.combine_into_multi_select("p1", case["id"], ["step_001", "step_002"], 99)

    def test_combine_is_terminal_a_multi_select_step_cannot_be_extended(self):
        case = self._draft_with_three_click_rows()
        once = self.m.combine_into_multi_select("p1", case["id"], ["step_001", "step_002"], 1)
        self.assertEqual(once["revision"], 2)
        with self.assertRaisesRegex(ValueError, "only CLICK steps"):
            self.m.combine_into_multi_select("p1", case["id"], ["step_001", "step_002"], 2)

    def test_combine_unknown_case_raises_keyerror(self):
        with self.assertRaises(KeyError):
            self.m.combine_into_multi_select("p1", "TC-missing", ["step_001", "step_002"], 1)

    def test_healing_dismiss_never_touches_the_case(self):
        case = self._draft_with_step()
        candidate = LocatorCandidate("attribute", "href=/new", 0.9, 0.9, 0.9, "rediscovered", match_count=1)
        proposal = propose_healing("step_005", "CLICK", "href=/old", [candidate])
        eid = self.m.record_healing_event("p1", case["id"], "step_005", "RUN-1", proposal)
        result = self.m.review_healing_event("p1", eid, "reviewer@x", "DISMISS")
        self.assertEqual(result["status"], "DISMISSED")
        unchanged = self.m.case("p1", case["id"])
        self.assertEqual(unchanged["revision"], 1)
        self.assertEqual(len(unchanged["flow"]["steps"][0]["locator_candidates"]), 1)

    def test_dismiss_never_needs_expected_revision_approve_always_does(self):
        case = self._draft_with_step()
        candidate = LocatorCandidate("attribute", "href=/new", 0.9, 0.9, 0.9, "rediscovered", match_count=1)
        proposal = propose_healing("step_005", "CLICK", "href=/old", [candidate])
        eid = self.m.record_healing_event("p1", case["id"], "step_005", "RUN-1", proposal)
        self.m.review_healing_event("p1", eid, "reviewer@x", "DISMISS")  # no expected_revision, must not raise
        eid2 = self.m.record_healing_event("p1", case["id"], "step_005", "RUN-2", proposal)
        with self.assertRaisesRegex(ValueError, "expected_revision is required"):
            self.m.review_healing_event("p1", eid2, "reviewer@x", "APPROVE")

    def test_reviewing_an_already_reviewed_event_is_rejected(self):
        case = self._draft_with_step()
        candidate = LocatorCandidate("attribute", "href=/new", 0.9, 0.9, 0.9, "rediscovered", match_count=1)
        proposal = propose_healing("step_005", "CLICK", "href=/old", [candidate])
        eid = self.m.record_healing_event("p1", case["id"], "step_005", "RUN-1", proposal)
        self.m.review_healing_event("p1", eid, "reviewer@x", "DISMISS")
        with self.assertRaisesRegex(ValueError, "not found or already reviewed"):
            self.m.review_healing_event("p1", eid, "reviewer@x", "APPROVE", expected_revision=1)


if __name__ == "__main__":
    unittest.main()
