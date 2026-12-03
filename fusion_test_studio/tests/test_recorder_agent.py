import os
import unittest

from fusion_test_studio.browser_agent import (
    CAPTURE_SCRIPT,
    EVIDENCE_ROOT,
    ManagedRecorderAgent,
    _ManagedBrowserPlaybackDriver,
)
from fusion_test_studio.contracts import FlowDefinition, LocatorCandidate, SemanticStep
from fusion_test_studio.playback import run_flow


@unittest.skipUnless(os.environ.get("RUN_PLAYWRIGHT_TESTS") == "true", "managed recorder test is opt-in")
class RecorderAgentTests(unittest.TestCase):
    def test_passing_step_captures_a_screenshot_under_evidence_root(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<a href="#enterprise">Enterprise</a>')
            step = SemanticStep(
                "step_ev1",
                1,
                "CLICK",
                "Select Enterprise",
                "auto.enterprise",
                [LocatorCandidate("role", "a:Enterprise", 0.9, 0.9, 0.9, "legacy recording")],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertIsNotNone(result.screenshot_path)
            self.assertTrue(result.screenshot_path.endswith("step_ev1.png"))
            absolute = os.path.join(EVIDENCE_ROOT, result.screenshot_path)
            self.assertTrue(os.path.isfile(absolute))
            self.assertIsNotNone(result.duration_ms)
            self.assertGreaterEqual(result.duration_ms, 0)
        finally:
            driver.close()

    def test_failing_step_still_captures_a_screenshot_for_the_audit_trail(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<a href="#one">Enterprise</a><a href="#two">Enterprise</a>')
            step = SemanticStep(
                "step_ev2",
                1,
                "CLICK",
                "Select Enterprise",
                "auto.enterprise",
                [LocatorCandidate("role", "link:Enterprise", 0.9, 0.9, 0.9, "recorded")],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "FAILED")
            self.assertIsNotNone(result.screenshot_path)
            absolute = os.path.join(EVIDENCE_ROOT, result.screenshot_path)
            self.assertTrue(os.path.isfile(absolute))
        finally:
            driver.close()

    def test_legacy_anchor_role_plays_back_as_link(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<a href="#enterprise">Enterprise</a>')
            step = SemanticStep(
                "step_007",
                7,
                "CLICK",
                "Select Enterprise",
                "auto.enterprise",
                [LocatorCandidate("role", "a:Enterprise", 0.9, 0.9, 0.9, "legacy recording")],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertEqual(driver.page.url.split("#")[-1], "enterprise")
        finally:
            driver.close()

    def test_duplicate_link_names_choose_the_only_visible_match(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content(
                '<nav style="display:none"><a href="#wrong">Enterprise</a></nav>'
                '<main><a href="#enterprise">Enterprise</a></main>'
            )
            step = SemanticStep(
                "step_007",
                7,
                "CLICK",
                "Select Enterprise",
                "auto.enterprise",
                [LocatorCandidate("role", "link:Enterprise", 0.9, 0.9, 0.9, "recorded")],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertEqual(driver.page.url.split("#")[-1], "enterprise")
        finally:
            driver.close()

    def test_two_visible_duplicate_links_fail_instead_of_clicking_first(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<a href="#one">Enterprise</a><a href="#two">Enterprise</a>')
            step = SemanticStep(
                "step_007",
                7,
                "CLICK",
                "Select Enterprise",
                "auto.enterprise",
                [LocatorCandidate("role", "link:Enterprise", 0.9, 0.9, 0.9, "recorded")],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "FAILED")
            self.assertIn("2 visible", result.message)
            self.assertNotIn("#one", driver.page.url)
        finally:
            driver.close()

    def test_ambiguous_role_falls_back_to_recorded_href(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<a href="#one">Enterprise</a><a href="#target">Enterprise</a>')
            step = SemanticStep(
                "step_007",
                7,
                "CLICK",
                "Select Enterprise",
                "auto.enterprise",
                [
                    LocatorCandidate("role", "link:Enterprise", 0.94, 0.9, 0.98, "accessible"),
                    LocatorCandidate("attribute", "href=#target", 0.84, 0.86, 0.82, "recorded href"),
                ],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertEqual(driver.page.url.split("#")[-1], "target")
            self.assertIn("governed locator recovery", result.message)
            self.assertEqual(result.locator_used, "attribute:href=#target")
        finally:
            driver.close()

    def test_duplicate_hidden_links_wait_for_one_menu_copy_to_become_visible(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content(
                '<button id="solutions">Solutions</button>'
                '<div id="desktop" hidden><a href="#registration">Registration Forms</a></div>'
                '<div id="mobile" hidden><a href="#registration">Registration Forms</a></div>'
                "<script>solutions.onclick=()=>setTimeout(()=>desktop.hidden=false,200)</script>"
            )
            driver.page.locator("#solutions").click()
            step = SemanticStep(
                "step_005",
                5,
                "CLICK",
                "Select Registration Forms",
                "auto.registration_forms",
                [LocatorCandidate("attribute", "href=#registration", 0.84, 0.86, 0.82, "recorded href")],
                review_required=False,
                confidence=0.9,
                timeout_seconds=2,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertTrue(driver.page.url.endswith("#registration"))
            self.assertIn("governed locator recovery", result.message)
        finally:
            driver.close()

    def test_click_retries_past_a_transient_intercepting_backdrop(self):
        """Reproduces a real production defect found via live testing against
        surveymonkey.com: a menu-close backdrop/scrim can sit on top of an
        otherwise unique, visible target for a short window (its own CSS
        transition), so Playwright's actionability check refuses the click
        (element is obscured) even though _resolve_recorded_locator correctly
        found the one true match. The action itself must be retried within the
        step's timeout budget rather than failing on the first actionability
        timeout — this must never involve re-selecting a different candidate."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content(
                "<style>#backdrop{position:fixed;inset:0;background:transparent}</style>"
                '<a id="link" href="#registration">Registration Forms</a>'
                '<div id="backdrop"></div>'
                "<script>setTimeout(()=>backdrop.remove(),300)</script>"
            )
            step = SemanticStep(
                "step_005",
                5,
                "CLICK",
                "Select Registration Forms",
                "auto.registration_forms",
                [LocatorCandidate("attribute", "href=#registration", 0.84, 0.86, 0.82, "recorded href")],
                review_required=False,
                confidence=0.9,
                timeout_seconds=2,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertTrue(driver.page.url.endswith("#registration"))
        finally:
            driver.close()

    def test_frame_scoped_locator_resolves_inside_a_recorded_iframe(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content(
                '<a href="#top-level">Registration Forms</a>'
                '<iframe srcdoc="<a href=&#39;#registration&#39;>Registration Forms</a>"></iframe>'
            )
            driver.page.wait_for_timeout(200)
            step = SemanticStep(
                "step_009",
                9,
                "CLICK",
                "Select Registration Forms",
                "auto.registration_forms",
                [LocatorCandidate("attribute", "href=#registration", 0.84, 0.86, 0.82, "recorded href")],
                review_required=False,
                confidence=0.9,
                frame_path="0",
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            frame = driver.page.frames[1]
            self.assertTrue(frame.url.endswith("#registration") or "registration" in frame.url)
        finally:
            driver.close()

    def test_frame_depth_beyond_the_configured_max_fails_closed_with_a_clear_error(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<a href="#x">X</a>')
            step = SemanticStep(
                "step_010",
                10,
                "CLICK",
                "Select X",
                "auto.x",
                [LocatorCandidate("attribute", "href=#x", 0.84, 0.86, 0.82, "recorded href")],
                review_required=False,
                confidence=0.9,
                frame_path="0/1/2/3/4/5",
                timeout_seconds=1,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "FAILED")
            self.assertIn("nested frame depth", result.message)
        finally:
            driver.close()

    def test_frame_depth_of_three_resolves_now_that_the_cap_was_raised(self):
        """The depth-2 cap was arbitrary on the playback side only -- capture and
        contracts.py already recorded/accepted arbitrary depth. Proves the raised
        MAX_FRAME_DEPTH actually resolves a real 3-level-nested iframe, not just
        that the old cap's error message changed."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content(
                '<div id="host"></div>'
                "<script>"
                "(function() {"
                '  let container = document.getElementById("host");'
                "  for (let i = 0; i < 3; i++) {"
                '    const iframe = document.createElement("iframe");'
                "    container.appendChild(iframe);"
                "    iframe.contentDocument.open();"
                "    if (i < 2) {"
                "      iframe.contentDocument.write('<div id=\"inner-host\"></div>');"
                "      iframe.contentDocument.close();"
                '      container = iframe.contentDocument.getElementById("inner-host");'
                "    } else {"
                "      iframe.contentDocument.write('<a href=\"#registration\">Registration Forms</a>');"
                "      iframe.contentDocument.close();"
                "    }"
                "  }"
                "})();"
                "</script>"
            )
            driver.page.wait_for_timeout(200)
            step = SemanticStep(
                "step_011",
                11,
                "CLICK",
                "Select Registration Forms",
                "auto.registration_forms",
                [LocatorCandidate("attribute", "href=#registration", 0.84, 0.86, 0.82, "recorded href")],
                review_required=False,
                confidence=0.9,
                frame_path="0/0/0",
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
        finally:
            driver.close()

    def test_drag_and_drop_step_moves_the_element_via_native_drag_to(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content(
                '<div id="card" draggable="true">Card 1</div>'
                '<div id="column" data-testid="column-in-progress" style="min-height:60px">In Progress</div>'
                '<script>column.addEventListener("dragover", e => e.preventDefault());'
                'column.addEventListener("drop", () => column.appendChild(card));</script>'
            )
            step = SemanticStep(
                "step_drag1",
                1,
                "DRAG_AND_DROP",
                "Drag Card 1 to In Progress",
                "auto.card_1",
                [LocatorCandidate("text", "Card 1", 0.55, 0.55, 0.9, "visible text last resort")],
                target_locator_candidates=[
                    LocatorCandidate("attribute", "data-testid=column-in-progress", 0.95, 0.95, 0.82, "stable test id")
                ],
                review_required=False,
                confidence=0.7,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertEqual(
                driver.page.eval_on_selector("#column", "el => el.contains(document.getElementById('card'))"), True
            )
        finally:
            driver.close()

    def test_drag_and_drop_fails_closed_naming_the_side_that_could_not_resolve(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<div id="card" draggable="true">Card 1</div>')
            step = SemanticStep(
                "step_drag2",
                1,
                "DRAG_AND_DROP",
                "Drag Card 1 to In Progress",
                "auto.card_1",
                [LocatorCandidate("text", "Card 1", 0.55, 0.55, 0.9, "visible text last resort")],
                target_locator_candidates=[
                    LocatorCandidate("attribute", "data-testid=column-in-progress", 0.95, 0.95, 0.82, "stable test id")
                ],
                review_required=False,
                confidence=0.7,
                timeout_seconds=1,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "FAILED")
            self.assertIn("drag target could not be resolved", result.message)
        finally:
            driver.close()

    def test_drag_and_drop_never_drags_when_only_the_source_resolves_and_target_does_not(self):
        """No partial drag: if the source resolves but the target never does,
        Playwright's native drag_to() must never be attempted -- the source
        element must remain exactly where it started."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<div id="card" draggable="true">Card 1</div>')
            step = SemanticStep(
                "step_drag3",
                1,
                "DRAG_AND_DROP",
                "Drag Card 1 to In Progress",
                "auto.card_1",
                [LocatorCandidate("text", "Card 1", 0.55, 0.55, 0.9, "visible text last resort")],
                target_locator_candidates=[
                    LocatorCandidate("attribute", "data-testid=missing-column", 0.95, 0.95, 0.82, "stable test id")
                ],
                review_required=False,
                confidence=0.7,
                timeout_seconds=1,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "FAILED")
            self.assertEqual(driver.page.locator("#card").count(), 1)
        finally:
            driver.close()

    def test_multi_select_clicks_every_target_within_one_shared_timeout(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content(
                '<input type="checkbox" data-testid="row-1-select">'
                '<input type="checkbox" data-testid="row-2-select">'
                '<input type="checkbox" data-testid="row-3-select">'
            )
            step = SemanticStep(
                "step_ms1",
                1,
                "MULTI_SELECT",
                "Select the required rows starting with row 1",
                "auto.row_1",
                [LocatorCandidate("attribute", "data-testid=row-1-select", 0.95, 0.95, 0.82, "stable test id")],
                additional_targets=[
                    [LocatorCandidate("attribute", "data-testid=row-2-select", 0.95, 0.95, 0.82, "stable test id")],
                    [LocatorCandidate("attribute", "data-testid=row-3-select", 0.95, 0.95, 0.82, "stable test id")],
                ],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            for testid in ("row-1-select", "row-2-select", "row-3-select"):
                self.assertTrue(driver.page.locator(f'[data-testid="{testid}"]').is_checked())
        finally:
            driver.close()

    def test_multi_select_clicks_nothing_when_any_single_target_fails_to_resolve(self):
        """Structural, not best-effort: a resolution failure on target 2 of 3
        must mean target 1 was never clicked either, since resolution for
        every target happens before any click."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content(
                '<input type="checkbox" data-testid="row-1-select"><input type="checkbox" data-testid="row-3-select">'
            )
            step = SemanticStep(
                "step_ms2",
                1,
                "MULTI_SELECT",
                "Select the required rows starting with row 1",
                "auto.row_1",
                [LocatorCandidate("attribute", "data-testid=row-1-select", 0.95, 0.95, 0.82, "stable test id")],
                additional_targets=[
                    [LocatorCandidate("attribute", "data-testid=row-2-select", 0.95, 0.95, 0.82, "stable test id")],
                    [LocatorCandidate("attribute", "data-testid=row-3-select", 0.95, 0.95, 0.82, "stable test id")],
                ],
                review_required=False,
                confidence=0.9,
                timeout_seconds=1,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "FAILED")
            self.assertIn("multi-select target 2 of 3", result.message)
            self.assertFalse(
                driver.page.locator('[data-testid="row-1-select"]').is_checked(),
                "target 1 must never have been clicked once target 2 failed to resolve",
            )
        finally:
            driver.close()

    def test_drag_source_healing_rediscovers_and_still_completes_the_drag(self):
        """A source-locator failure attempts source-side healing while the
        target is still resolved normally -- both HealingProposal.side and
        the actual drag must reflect that the SOURCE, not the target, was
        rediscovered."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True, enable_healing=True)
        try:
            driver.page.set_content(
                '<nav role="navigation" aria-label="Solutions"><div id="card" draggable="true" role="option">Card 1</div></nav>'
                '<div id="column" data-testid="column-in-progress" style="min-height:60px">In Progress</div>'
                '<script>column.addEventListener("dragover", e => e.preventDefault());'
                'column.addEventListener("drop", () => column.appendChild(card));</script>'
            )
            step = SemanticStep(
                "step_drag_heal1",
                1,
                "DRAG_AND_DROP",
                "Drag Card 1 to In Progress",
                "auto.card_1",
                [LocatorCandidate("attribute", "id=stale-card-id", 0.8, 0.8, 0.8, "stale recorded id")],
                target_locator_candidates=[
                    LocatorCandidate("attribute", "data-testid=column-in-progress", 0.95, 0.95, 0.82, "stable test id")
                ],
                review_required=False,
                confidence=0.7,
                timeout_seconds=1,
                ancestor_context=["Solutions"],
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertIn("runtime-only healing recovery", result.message)
            self.assertEqual(
                driver.page.eval_on_selector("#column", "el => el.contains(document.getElementById('card'))"), True
            )
            self.assertEqual(len(driver.healing_events), 1)
            self.assertEqual(driver.healing_events[0].side, "source")
            self.assertEqual(driver.healing_events[0].disposition, "RUNTIME_RECOVERY")
        finally:
            driver.close()

    def test_drag_target_healing_rediscovers_and_still_completes_the_drag(self):
        """A target-locator failure attempts target-side healing while the
        source is still resolved normally."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True, enable_healing=True)
        try:
            driver.page.set_content(
                '<div id="card" draggable="true">Card 1</div>'
                '<nav role="navigation" aria-label="Solutions">'
                '<div id="column" role="row" data-testid="new-column-id" style="min-height:60px">In Progress</div></nav>'
                '<script>column.addEventListener("dragover", e => e.preventDefault());'
                'column.addEventListener("drop", () => column.appendChild(card));</script>'
            )
            step = SemanticStep(
                "step_drag_heal2",
                1,
                "DRAG_AND_DROP",
                "Drag Card 1 to In Progress",
                "auto.card_1",
                [LocatorCandidate("text", "Card 1", 0.55, 0.55, 0.9, "visible text last resort")],
                target_locator_candidates=[
                    LocatorCandidate("attribute", "data-testid=stale-column-id", 0.95, 0.95, 0.82, "stale recorded id")
                ],
                review_required=False,
                confidence=0.7,
                timeout_seconds=1,
                ancestor_context=["Solutions"],
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertIn("runtime-only healing recovery", result.message)
            self.assertEqual(
                driver.page.eval_on_selector("#column", "el => el.contains(document.getElementById('card'))"), True
            )
            self.assertEqual(len(driver.healing_events), 1)
            self.assertEqual(driver.healing_events[0].side, "target")
            self.assertEqual(driver.healing_events[0].disposition, "RUNTIME_RECOVERY")
        finally:
            driver.close()

    def test_row_cell_candidate_disambiguates_a_repeating_table_row(self):
        """The common ADF/Redwood pattern: three rows each have an
        identically-named 'Edit' button, so a plain role/text candidate is
        genuinely ambiguous (3 visible matches, never resolved by picking
        .first()). The row_cell candidate -- scoped to row 2's own stable
        data-oj-subid plus its cell position -- disambiguates correctly."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content(
                "<table>"
                '<tr data-oj-subid="row-1"><td>Alice</td><td><button>Edit</button></td></tr>'
                '<tr data-oj-subid="row-2"><td>Bob</td><td><button>Edit</button></td></tr>'
                '<tr data-oj-subid="row-3"><td>Carol</td><td><button>Edit</button></td></tr>'
                "</table>"
            )
            step = SemanticStep(
                "step_017",
                17,
                "CLICK",
                "Select Edit for Bob",
                "auto.edit",
                [
                    LocatorCandidate("role", "button:Edit", 0.94, 0.90, 0.98, "accessible role and name"),
                    LocatorCandidate(
                        "row_cell",
                        "data-oj-subid=row-2::1",
                        0.80,
                        0.85,
                        0.65,
                        "stable row identity plus relative cell position",
                    ),
                ],
                review_required=False,
                confidence=0.9,
                timeout_seconds=2,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertIn("row_cell:data-oj-subid=row-2::1", result.locator_used)
        finally:
            driver.close()

    def test_captured_click_inside_open_shadow_root_attributes_the_real_element(self):
        """Playback-side proof that a locator built from the true inner element
        (not the shadow host) resolves correctly -- the capture-side fix itself
        (event.composedPath()[0] in content.js/CAPTURE_SCRIPT) is exercised by
        this same shape: a role/name candidate pointing at the element that
        actually lives inside the open shadow root must resolve, proving the
        driver can act on elements inside an open shadow root at all (a
        precondition for composedPath-based capture to be useful)."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content(
                '<div id="host"></div>'
                "<script>"
                'const root = host.attachShadow({mode:"open"});'
                "root.innerHTML = '<button id=\"inner\">Registration Forms</button>';"
                "</script>"
            )
            step = SemanticStep(
                "step_011",
                11,
                "CLICK",
                "Select Registration Forms",
                "auto.registration_forms",
                [LocatorCandidate("role", "button:Registration Forms", 0.94, 0.9, 0.98, "accessible role and name")],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
        finally:
            driver.close()

    def test_healing_is_off_by_default_step_still_fails(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<button id="new-btn">Approve Order</button>')
            step = SemanticStep(
                "step_012",
                12,
                "CLICK",
                "Approve Order",
                "auto.approve_order",
                [LocatorCandidate("attribute", "id=gone", 0.8, 0.8, 0.8, "stale recorded id")],
                review_required=False,
                confidence=0.9,
                timeout_seconds=1,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "FAILED")
            self.assertEqual(driver.healing_events, [])
        finally:
            driver.close()

    def test_healing_rediscovery_without_matching_ancestor_context_requires_review_not_auto_continue(self):
        """A bare role+name rediscovered candidate (no corroborating ancestor
        context) never clears the 0.95 auto-continue bar on its own -- this is
        deliberately strict: structural plausibility alone is not enough
        evidence to run an action automatically."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True, enable_healing=True)
        try:
            driver.page.set_content('<button id="new-btn">Registration Forms</button>')
            step = SemanticStep(
                "step_013",
                13,
                "CLICK",
                "Select Registration Forms",
                "auto.registration_forms",
                [LocatorCandidate("attribute", "id=old-stale-id", 0.8, 0.8, 0.8, "stale recorded id")],
                review_required=False,
                confidence=0.9,
                timeout_seconds=1,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "FAILED")
            self.assertEqual(len(driver.healing_events), 1)
            self.assertEqual(driver.healing_events[0].disposition, "REVIEW_REQUIRED")
        finally:
            driver.close()

    def test_healing_finds_a_reworded_label_that_exact_substring_matching_missed(self):
        """A routine label rewording ("Submit Order" -> "Submit the Order")
        previously produced no proposal at all -- _attempt_healing's old
        exact-substring-containment check requires the ENTIRE live element
        name to appear verbatim in the recorded business_description/
        object_key, so inserting one filler word broke matching outright and
        the step failed with zero audit trail. Token-overlap plausibility
        (Unit 6) catches this: a proposal is now recorded even though
        governance may still require human review before it can run."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True, enable_healing=True)
        try:
            driver.page.set_content('<button id="new-btn">Submit the Order</button>')
            step = SemanticStep(
                "step_016",
                16,
                "CLICK",
                "Select Submit Order",
                "auto.submit_order",
                [LocatorCandidate("attribute", "id=old-stale-id", 0.8, 0.8, 0.8, "stale recorded id")],
                review_required=False,
                confidence=0.9,
                timeout_seconds=1,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "FAILED")
            self.assertEqual(
                len(driver.healing_events), 1, "a reworded label must still surface a reviewable healing proposal"
            )
            self.assertIn(driver.healing_events[0].disposition, ("REVIEW_REQUIRED", "RUNTIME_RECOVERY"))
        finally:
            driver.close()

    def test_healing_rediscovery_with_matching_ancestor_context_may_auto_continue_this_run(self):
        """When the rediscovered element's live ancestor landmark matches what
        was recorded for this step, the ancestor-context tie-break bonus (Unit
        6) can push a role+name candidate over the RUNTIME_RECOVERY bar --
        real corroborating evidence, not just structural plausibility."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True, enable_healing=True)
        try:
            driver.page.set_content(
                '<nav role="navigation" aria-label="Solutions"><button id="new-btn">Registration Forms</button></nav>'
            )
            step = SemanticStep(
                "step_013",
                13,
                "CLICK",
                "Select Registration Forms",
                "auto.registration_forms",
                [LocatorCandidate("attribute", "id=old-stale-id", 0.8, 0.8, 0.8, "stale recorded id")],
                review_required=False,
                confidence=0.9,
                timeout_seconds=1,
                ancestor_context=["Solutions"],
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertIn("runtime-only healing recovery", result.message)
            self.assertEqual(len(driver.healing_events), 1)
            self.assertEqual(driver.healing_events[0].disposition, "RUNTIME_RECOVERY")
        finally:
            driver.close()

    def test_healing_proposal_carries_page_url_and_ancestor_context_for_audit_review(self):
        """A healing proposal is meaningless to a human reviewer without
        knowing WHERE it was found. page_url/ancestor_context previously
        existed only as HealingProposal constructor params nothing ever
        populated -- confirmed a real gap, now wired through _attempt_healing."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True, enable_healing=True)
        try:
            driver.page.set_content(
                '<nav role="navigation" aria-label="Solutions"><button id="new-btn">Registration Forms</button></nav>'
            )
            step = SemanticStep(
                "step_015",
                15,
                "CLICK",
                "Select Registration Forms",
                "auto.registration_forms",
                [LocatorCandidate("attribute", "id=old-stale-id", 0.8, 0.8, 0.8, "stale recorded id")],
                review_required=False,
                confidence=0.9,
                timeout_seconds=1,
            )
            driver.execute(step)
            self.assertEqual(len(driver.healing_events), 1)
            proposal = driver.healing_events[0]
            self.assertTrue(proposal.page_url)
            self.assertIn("Solutions", proposal.ancestor_context)
        finally:
            driver.close()

    def test_healing_in_a_production_environment_never_auto_continues_even_when_rediscovered(self):
        driver = _ManagedBrowserPlaybackDriver(
            ["example.com"], headless=True, enable_healing=True, production_environment=True
        )
        try:
            driver.page.set_content('<button id="new-btn">Registration Forms</button>')
            step = SemanticStep(
                "step_014",
                14,
                "CLICK",
                "Select Registration Forms",
                "auto.registration_forms",
                [LocatorCandidate("attribute", "id=old-stale-id", 0.8, 0.8, 0.8, "stale recorded id")],
                review_required=False,
                confidence=0.9,
                timeout_seconds=1,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "FAILED")
            self.assertEqual(len(driver.healing_events), 1)
            self.assertEqual(driver.healing_events[0].disposition, "REVIEW_REQUIRED")
        finally:
            driver.close()

    def test_healing_rediscovery_works_inside_a_recorded_frame_not_just_main_frame(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True, enable_healing=True)
        try:
            driver.page.set_content(
                '<a href="#top-level">Registration Forms</a>'
                '<iframe srcdoc="<nav role=&#39;navigation&#39; aria-label=&#39;Solutions&#39;><button id=&#39;new-btn&#39;>Registration Forms</button></nav>"></iframe>'
            )
            driver.page.wait_for_timeout(200)
            step = SemanticStep(
                "step_016",
                16,
                "CLICK",
                "Select Registration Forms",
                "auto.registration_forms",
                [LocatorCandidate("attribute", "id=old-stale-id", 0.8, 0.8, 0.8, "stale recorded id")],
                review_required=False,
                confidence=0.9,
                timeout_seconds=1,
                frame_path="0",
                ancestor_context=["Solutions"],
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertIn("runtime-only healing recovery", result.message)
            self.assertEqual(len(driver.healing_events), 1)
            self.assertEqual(driver.healing_events[0].disposition, "RUNTIME_RECOVERY")
        finally:
            driver.close()

    def test_sensitive_action_step_actually_executes_as_a_click(self):
        """Confirms a real gap: SUBMIT/APPROVE/REJECT/DELETE/CANCEL previously
        had no _perform_action handler at all, so a governed sensitive-action
        step could never actually run even once approved for execution."""
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<button id="approve-btn">Approve Order</button>')
            step = SemanticStep(
                "step_015",
                15,
                "APPROVE",
                "Approve Order",
                "auto.approve_order",
                [LocatorCandidate("attribute", "id=approve-btn", 0.8, 0.9, 0.8, "recorded id")],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
        finally:
            driver.close()

    def test_sensitive_action_flow_is_blocked_without_confirmation_and_runs_once_confirmed(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<a href="#ok">X</a><button id="approve-btn">Approve Order</button>')
            flow = FlowDefinition(
                "FLOW-sensitive",
                "Sensitive flow",
                1,
                "proj",
                "SCM",
                "OM",
                "O2C",
                "AUTO",
                [
                    SemanticStep(
                        "step_001",
                        1,
                        "CLICK",
                        "Select X",
                        "auto.x",
                        [LocatorCandidate("attribute", "href=#ok", 0.8, 0.9, 0.8, "r")],
                        review_required=False,
                        confidence=0.9,
                    ),
                    SemanticStep(
                        "step_002",
                        2,
                        "APPROVE",
                        "Approve Order",
                        "auto.approve_order",
                        [LocatorCandidate("attribute", "id=approve-btn", 0.8, 0.9, 0.8, "r")],
                        review_required=False,
                        confidence=0.9,
                    ),
                ],
            )
            blocked = run_flow(flow, driver)
            self.assertEqual(blocked["status"], "BLOCKED")
            self.assertTrue(any("sensitive action" in e for e in blocked["readiness_errors"]))
            confirmed = run_flow(flow, driver, approved_for_sensitive_actions=True)
            self.assertEqual(confirmed["status"], "PASSED")
        finally:
            driver.close()

    def test_browser_actions_become_secret_safe_draft_steps(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start("session-e2e", "project-a", "https://example.com", ["example.com"], headless=True)
            agent._page.set_content(
                '<label>Supplier<input aria-label="Supplier"></label>'
                '<label>Password<input type="password" aria-label="Password"></label>'
                '<button data-testid="submit-po">Submit</button>'
            )
            agent._page.evaluate(CAPTURE_SCRIPT)
            agent._page.get_by_label("Supplier").fill("Synthetic Supplier")
            agent._page.get_by_label("Supplier").press("Tab")
            agent._page.get_by_label("Password").fill("NeverPersistThis")
            agent._page.get_by_label("Password").press("Tab")
            agent._page.get_by_role("button", name="Submit").click()
            agent._page.wait_for_timeout(100)
            flow = agent.finish("session-e2e", "Create PO", "SCM", "Procurement", "P2P")
            serialized = str(flow.to_dict())
            self.assertGreaterEqual(len(flow.steps), 3)
            self.assertNotIn("NeverPersistThis", serialized)
            self.assertIn("Synthetic Supplier", serialized)
            self.assertEqual(flow.project_ref, "project-a")
        finally:
            agent.close()

    def test_wrong_session_cannot_finish_recording(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start("session-a", "project-a", "https://example.com", ["example.com"], headless=True)
            with self.assertRaises(RuntimeError):
                agent.finish("session-b", "Flow", "SCM", "Orders", "O2C")
        finally:
            agent.close()

    def test_finish_is_safe_after_blocked_navigation(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start("session-policy", "project-a", "https://example.com", ["example.com"], headless=True)
            agent._page.set_content('<button aria-label="Save">Save</button>')
            agent._page.evaluate(CAPTURE_SCRIPT)
            agent._page.get_by_role("button", name="Save").click()
            with self.assertRaises(Exception):
                agent._page.goto("https://example.org/not-approved")
            self.assertEqual(agent.policy_violations[0]["type"], "UNAUTHORIZED_MAIN_FRAME_NAVIGATION")
            self.assertEqual(agent.policy_violations[0]["host"], "example.org")
            flow = agent.finish("session-policy", "Safe finish", "SCM", "Orders", "O2C")
            self.assertGreaterEqual(len(flow.steps), 1)
        finally:
            agent.close()

    def test_www_and_apex_redirect_hosts_can_both_be_approved(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start(
                "session-hosts",
                "project-a",
                "https://example.com",
                ["example.com", "www.example.com"],
                headless=True,
            )
            agent._guard_url("https://www.example.com/redirected")
            agent._guard_url("https://example.com/final")
            agent.close()
        finally:
            agent.close()

    def test_multiple_approved_pages_form_one_recording(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start(
                "session-multi",
                "project-a",
                "https://example.com",
                ["example.com", "www.example.com"],
                headless=True,
            )
            second = agent._context.new_page()
            second.goto("https://www.example.com")
            second.set_content('<label>Order reference<input aria-label="Order reference"></label>')
            second.evaluate(CAPTURE_SCRIPT)
            second.get_by_label("Order reference").fill("ORD-1042")
            second.get_by_label("Order reference").press("Tab")
            second.wait_for_timeout(50)
            live = agent.status()
            self.assertEqual(live["open_pages"], 2)
            self.assertEqual(set(live["visited_hosts"]), {"example.com", "www.example.com"})
            flow = agent.finish("session-multi", "Cross portal order", "SCM", "Orders", "O2C")
            completion = agent.last_completion()
            self.assertEqual(set(completion["visited_hosts"]), {"example.com", "www.example.com"})
            self.assertTrue(any(item["value"] == "ORD-1042" for item in completion["test_data"]))
            self.assertGreaterEqual(len([step for step in flow.steps if step.action == "NAVIGATE"]), 2)
        finally:
            agent.close()

    def test_same_host_subsection_navigation_remains_available_while_recording(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start("session-subpage", "project-a", "https://example.com", ["example.com"], headless=True)
            agent._page.set_content('<a href="https://example.com/subsection">Open subsection</a>')
            agent._page.get_by_role("link", name="Open subsection").click()
            agent._page.wait_for_url("https://example.com/subsection")
            self.assertEqual(agent._page.url, "https://example.com/subsection")
        finally:
            agent.close()

    def test_completion_summary_never_contains_password(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start("session-secret", "project-a", "https://example.com", ["example.com"], headless=True)
            agent._page.set_content('<label>Password<input type="password" aria-label="Password"></label>')
            agent._page.evaluate(CAPTURE_SCRIPT)
            agent._page.get_by_label("Password").fill("DoNotStore-123")
            agent._page.get_by_label("Password").press("Tab")
            agent._page.wait_for_timeout(50)
            agent.finish("session-secret", "Secret safe", "ERP", "Security", "Login")
            summary = str(agent.last_completion())
            self.assertNotIn("DoNotStore-123", summary)
            self.assertIn("SENSITIVE_REDACTED", summary)
            self.assertNotIn("cookies", summary.casefold())
        finally:
            agent.close()

    def test_recorded_navigation_can_play_back_in_managed_browser(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start("session-play", "project-a", "https://example.com", ["example.com"], headless=True)
            flow = agent.finish("session-play", "Replay navigation", "ERP", "General", "Smoke")
            result = agent.playback(flow.to_dict(), ["example.com"], headless=True)
            self.assertEqual(result["status"], "PASSED")
            self.assertEqual(result["mode"], "MANAGED_BROWSER")
            self.assertEqual(result["visited_hosts"], ["example.com"])
        finally:
            agent.close()

    def test_playback_blocks_click_triggered_navigation_to_unapproved_host(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True)
        try:
            driver.page.set_content('<a href="https://example.org/private">Leave</a>')
            step = SemanticStep(
                "step_001",
                1,
                "CLICK",
                "Leave the approved application",
                "auto.leave",
                [LocatorCandidate("role", "link:Leave", 0.9, 0.9, 0.9, "test")],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "FAILED")
            self.assertIn("blocked", result.message)
            self.assertEqual(driver.policy_violations, ["example.org"])
        finally:
            driver.close()

    def test_finish_captures_the_last_focused_field(self):
        agent = ManagedRecorderAgent()
        try:
            agent.start("session-blur", "project-a", "https://example.com", ["example.com"], headless=True)
            agent._page.set_content('<label>Order number<input aria-label="Order number"></label>')
            agent._page.evaluate(CAPTURE_SCRIPT)
            agent._page.get_by_label("Order number").fill("ORDER-9001")
            agent.finish("session-blur", "Capture final value", "SCM", "Orders", "O2C")
            self.assertIn("ORDER-9001", str(agent.last_completion()))
        finally:
            agent.close()

    def test_playback_resolves_a_recorded_click_on_firefox(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True, browser_type="firefox")
        try:
            driver.page.set_content('<a href="#enterprise">Enterprise</a>')
            step = SemanticStep(
                "step_020",
                20,
                "CLICK",
                "Select Enterprise",
                "auto.enterprise",
                [LocatorCandidate("role", "link:Enterprise", 0.9, 0.9, 0.9, "recorded")],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertEqual(driver.page.url.split("#")[-1], "enterprise")
        finally:
            driver.close()

    def test_playback_resolves_a_recorded_click_on_webkit(self):
        driver = _ManagedBrowserPlaybackDriver(["example.com"], headless=True, browser_type="webkit")
        try:
            driver.page.set_content('<a href="#enterprise">Enterprise</a>')
            step = SemanticStep(
                "step_021",
                21,
                "CLICK",
                "Select Enterprise",
                "auto.enterprise",
                [LocatorCandidate("role", "link:Enterprise", 0.9, 0.9, 0.9, "recorded")],
                review_required=False,
                confidence=0.9,
            )
            result = driver.execute(step)
            self.assertEqual(result.status, "PASSED")
            self.assertEqual(driver.page.url.split("#")[-1], "enterprise")
        finally:
            driver.close()

    def test_unsupported_browser_type_is_rejected_clearly(self):
        with self.assertRaisesRegex(ValueError, "unsupported browser_type"):
            _ManagedBrowserPlaybackDriver(["example.com"], headless=True, browser_type="netscape")
