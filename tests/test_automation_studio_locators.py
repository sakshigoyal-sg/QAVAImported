"""Candidate building and locator resolution: href attribute + landmark-scoped
role fallback, added to disambiguate elements that repeat across a page's
landmarks (e.g. the same nav link present in both a desktop header and a
mobile menu) and that the recorder already captured context for but never
used (``ancestors``, previously fingerprint-only).
"""
from core.automation_studio.locators import build_candidates
from core.automation_studio.model import LOCATOR_STRATEGIES
from core.automation_studio.playwright_driver import PlaywrightDriver


def test_href_becomes_an_attribute_candidate():
    cands = build_candidates("link", "Pricing", "", {"href": "/pricing/"})
    assert {"strategy": "attribute", "value": "href=/pricing/"} in cands


def test_landmark_candidate_scopes_duplicate_nav_links():
    ancestors = [{"tag": "nav", "role": "navigation", "name": ""}]
    cands = build_candidates("link", "Pricing", "", {}, ancestors=ancestors)
    assert {"strategy": "landmark", "value": "navigation::link:Pricing"} in cands


def test_landmark_candidate_includes_named_landmark():
    ancestors = [{"tag": "aside", "role": "complementary", "name": "Related plans"}]
    cands = build_candidates("link", "Compare", "", {}, ancestors=ancestors)
    assert {"strategy": "landmark", "value": "complementary:Related plans::link:Compare"} in cands


def test_no_landmark_ancestor_means_no_landmark_candidate():
    ancestors = [{"tag": "section", "role": "", "name": "Newsletter"}]
    cands = build_candidates("link", "Pricing", "", {}, ancestors=ancestors)
    assert all(c["strategy"] != "landmark" for c in cands)


def test_landmark_is_a_registered_locator_strategy():
    assert "landmark" in LOCATOR_STRATEGIES


def test_landmark_strategy_resolves_scoped_to_the_landmark_role():
    calls = []

    class FakeLocator:
        def __init__(self, path):
            self.path = path

        def get_by_role(self, role, name=None, exact=False):
            calls.append(("get_by_role", self.path, role, name))
            return FakeLocator(self.path + [("role", role, name)])

    scope = FakeLocator([])
    result = PlaywrightDriver._locator(None, {"strategy": "landmark", "value": "navigation::link:Pricing"}, scope)

    assert calls == [
        ("get_by_role", [], "navigation", None),
        ("get_by_role", [("role", "navigation", None)], "link", "Pricing"),
    ]
    assert result.path == [("role", "navigation", None), ("role", "link", "Pricing")]


def test_landmark_strategy_passes_named_landmark_through():
    calls = []

    class FakeLocator:
        def get_by_role(self, role, name=None, exact=False):
            calls.append((role, name, exact))
            return self

    result = PlaywrightDriver._locator(None, {"strategy": "landmark", "value": "complementary:Related plans::link:Compare"}, FakeLocator())

    assert calls[0] == ("complementary", "Related plans", True)
    assert calls[1] == ("link", "Compare", True)
    assert result is not None


def test_text_with_a_volatile_value_also_gets_its_stable_part():
    from core.automation_studio.locators import stable_text
    assert stable_text("Estimated cost ₹95,000") == "Estimated cost"
    assert stable_text("Total: 12 items") == ""          # "Total:" is too short to find anything reliably
    assert stable_text("Pricing") == ""
    long = "word " * 30
    assert 0 < len(stable_text(long)) <= 60
    cands = build_candidates("div", "Estimated cost ₹95,000", "", {})
    assert {"strategy": "text_contains", "value": "Estimated cost"} in cands
    assert {"strategy": "text", "value": "Estimated cost ₹95,000"} in cands
    assert "text_contains" in LOCATOR_STRATEGIES
