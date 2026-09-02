"""
Wave 3 Packet 1F — per-finding evidence classification.

Per the approved plan (.claude/plans/crystalline-drifting-sloth.md, "Packet
1F — FINAL implementation plan"): four independent fields per finding
(resolution_status, match_strength, applicability_status, integration.status),
computed by core.impact_analyzer._classify_finding_evidence()/
_apply_evidence_classification(), NEVER derived from or replacing the
frozen legacy impact_confidence field.

Binding correctness rules under test:
  - RESOLVED_CONFIG / DIRECT_CONFIG_MATCH / CONFIRMED_IMPACT are
    structurally unreachable (no exact-governed-configuration-evidence
    input exists in this codebase) — proven by feeding the exact input that
    would have produced them under the rejected first-draft rules.
  - NOT_APPLICABLE is structurally unreachable (absence from a scope list
    is not affirmative exclusion evidence) — proven even with maximal
    scope-list population.
  - integration.CUSTOMER_CONFIRMED is structurally unreachable (no
    customer/project integration-confirmation record exists).
  - UNRESOLVED forces match_strength=NO_MATCH, applicability_status=
    REVIEW_REQUIRED — proven even when scope lists are maximally populated
    (the exact condition that would tempt a NOT_APPLICABLE/POTENTIAL leak).
  - decision_reason/decision_evidence never contain *_unverified_labels
    content.
  - linked_regression_tests is always the static PROJECT_SCOPING_REQUIRED
    stub; RegressionPredictor is never imported/called anywhere in the
    classification code path.
  - linked_coverage_gap_modules joins on pillar, not canonical module.
  - Idempotency: running the classification twice on identical input
    produces byte-identical (JSON-equal) evidence blocks.

Most tests here are pure-function tests (no DB, no async) since
_classify_finding_evidence()/_apply_evidence_classification() take no I/O.
The one project-provenance integration test reuses the repo's standard
isolated-temp-DB fixture pattern (see tests/test_impact_scope_provenance.py)
— never touches the real Postgres IDENTITY database or data/portal.db.
"""
import json

import pytest

from core.impact_analyzer import _apply_evidence_classification, _classify_finding_evidence
from core.knowledge_service import get_governed_pillars

pytestmark = pytest.mark.anyio

GOVERNED_PILLARS = get_governed_pillars()


def _empty_scope():
    return {
        "user_selected_modules": [],
        "user_selected_unverified_labels": [],
        "project_selected_modules": [],
        "project_selected_unverified_labels": [],
        "workbook_detected_modules": [],
        "workbook_detected_unverified_labels": [],
    }


def _scope(**overrides):
    s = _empty_scope()
    s.update(overrides)
    return s


def _classify(module_field_value, scope_provenance, has_integration_dependency=False,
              grounded_catalog_by_module=None, coverage_gap_modules_by_pillar=None, item=None,
              integration_name_value=""):
    return _classify_finding_evidence(
        item or {"module_name": module_field_value},
        module_field_value,
        scope_provenance,
        GOVERNED_PILLARS,
        grounded_catalog_by_module or {},
        coverage_gap_modules_by_pillar or {},
        has_integration_dependency,
        integration_name_value=integration_name_value,
    )


# ─── Truth table — 6 reachable resolution_status × match_strength rows ──────

async def test_resolved_module_and_module_scope_match():
    ev = _classify("Payroll", _scope(user_selected_modules=["Payroll"]))
    assert ev["resolution_status"] == "RESOLVED_MODULE"
    assert ev["match_strength"] == "MODULE_SCOPE_MATCH"
    assert ev["applicability_status"] == "REVIEW_REQUIRED"


async def test_resolved_module_and_pillar_scope_match():
    # 'Payroll' (HCM) not in scope, but 'Benefits' (also HCM) is.
    ev = _classify("Payroll", _scope(user_selected_modules=["Benefits"]))
    assert ev["resolution_status"] == "RESOLVED_MODULE"
    assert ev["match_strength"] == "PILLAR_SCOPE_MATCH"
    assert ev["applicability_status"] == "POTENTIAL"


async def test_resolved_module_and_no_match():
    ev = _classify("Payroll", _empty_scope())
    assert ev["resolution_status"] == "RESOLVED_MODULE"
    assert ev["match_strength"] == "NO_MATCH"
    assert ev["applicability_status"] == "POTENTIAL"


async def test_resolved_pillar_and_pillar_scope_match():
    # 'HCM' itself resolves to a pillar-name canonical (RESOLVED_PILLAR).
    ev = _classify("HCM", _scope(workbook_detected_modules=["Payroll"]))
    assert ev["resolution_status"] == "RESOLVED_PILLAR"
    assert ev["match_strength"] == "PILLAR_SCOPE_MATCH"
    assert ev["applicability_status"] == "POTENTIAL"


async def test_resolved_pillar_and_no_match():
    ev = _classify("HCM", _empty_scope())
    assert ev["resolution_status"] == "RESOLVED_PILLAR"
    assert ev["match_strength"] == "NO_MATCH"
    assert ev["applicability_status"] == "POTENTIAL"


async def test_unresolved_and_no_match_forced():
    ev = _classify("Totally Bogus Module XYZ", _empty_scope())
    assert ev["resolution_status"] == "UNRESOLVED"
    assert ev["match_strength"] == "NO_MATCH"
    assert ev["applicability_status"] == "REVIEW_REQUIRED"
    assert ev["needs_scope_review"] is True


# ─── Structurally unreachable states — proven under the maximally-tempting input ─

async def test_verified_citation_and_full_module_match_never_produces_direct_config_match():
    """The exact input that WOULD have produced RESOLVED_CONFIG/DIRECT_CONFIG_MATCH/
    CONFIRMED_IMPACT under the rejected first-draft rules (citation_tier==VERIFIED
    + module resolved + in scope) — must still only reach MODULE_SCOPE_MATCH/
    REVIEW_REQUIRED, since citation_tier plays no role in this function at all."""
    item = {"module_name": "Payroll", "citation_tier": "VERIFIED"}
    ev = _classify("Payroll", _scope(user_selected_modules=["Payroll"]), item=item)
    assert ev["resolution_status"] != "RESOLVED_CONFIG"
    assert ev["match_strength"] != "DIRECT_CONFIG_MATCH"
    assert ev["applicability_status"] != "CONFIRMED_IMPACT"
    assert ev["match_strength"] == "MODULE_SCOPE_MATCH"
    assert ev["applicability_status"] == "REVIEW_REQUIRED"


async def test_module_absent_from_every_maximally_populated_scope_source_never_produces_not_applicable():
    """Every scope source populated (the most tempting input for an
    absence-based NOT_APPLICABLE), module genuinely absent from all of
    them — must still be POTENTIAL, never NOT_APPLICABLE."""
    scope = _scope(
        user_selected_modules=["Benefits", "Compensation"],
        project_selected_modules=["Employment"],
        workbook_detected_modules=["Goal Management"],
    )
    ev = _classify("Accounts Payable", scope)  # Finance module, absent from every HCM-only source
    assert ev["applicability_status"] != "NOT_APPLICABLE"
    assert ev["applicability_status"] == "POTENTIAL"
    assert ev["match_strength"] == "NO_MATCH"


async def test_grounded_integration_never_produces_customer_confirmed():
    ev = _classify(
        "Payroll", _empty_scope(),
        has_integration_dependency=True,
        grounded_catalog_by_module={"payroll": {"payroll rest api"}},
        integration_name_value="Payroll REST API",
    )
    assert ev["integration"]["status"] == "PLATFORM_CATALOG_MATCH"
    assert ev["integration"]["status"] != "CUSTOMER_CONFIRMED"


async def test_no_integration_dependency_is_not_required():
    ev = _classify("Payroll", _empty_scope(), has_integration_dependency=False)
    assert ev["integration"]["status"] == "NOT_REQUIRED"


async def test_ungrounded_integration_is_required_not_confirmed():
    ev = _classify("Payroll", _empty_scope(), has_integration_dependency=True,
                   grounded_catalog_by_module={})
    assert ev["integration"]["status"] == "REQUIRED_NOT_CONFIRMED"


# ─── Tightened PLATFORM_CATALOG_MATCH — exact module + exact normalized ────
# integration-name match required (Oracle-SME correction: a module-only
# match overclaimed that a SPECIFIC catalog touchpoint was documented).

async def test_exact_module_and_exact_normalized_name_matches():
    ev = _classify(
        "Payroll", _empty_scope(), has_integration_dependency=True,
        grounded_catalog_by_module={"payroll": {"payroll rest api"}},
        integration_name_value="  Payroll   REST API  ",  # whitespace/case variance only
    )
    assert ev["integration"]["status"] == "PLATFORM_CATALOG_MATCH"


async def test_same_module_different_integration_name_is_required_not_confirmed():
    ev = _classify(
        "Payroll", _empty_scope(), has_integration_dependency=True,
        grounded_catalog_by_module={"payroll": {"payroll rest api"}},
        integration_name_value="Payroll Batch File Feed",
    )
    assert ev["integration"]["status"] == "REQUIRED_NOT_CONFIRMED"


async def test_same_integration_name_different_module_is_required_not_confirmed():
    ev = _classify(
        "Benefits", _empty_scope(), has_integration_dependency=True,
        grounded_catalog_by_module={"payroll": {"payroll rest api"}},
        integration_name_value="Payroll REST API",
    )
    assert ev["integration"]["status"] == "REQUIRED_NOT_CONFIRMED"


async def test_modeled_ungrounded_row_never_produces_platform_catalog_match():
    # A grounded=false catalog row must never have been folded into
    # grounded_catalog_by_module in the first place (see
    # analyze_release_impact()'s call-site filter) — simulated here by the
    # module simply having no entry, which is the only correct shape for a
    # modeled/unconfirmed row.
    ev = _classify(
        "Payroll", _empty_scope(), has_integration_dependency=True,
        grounded_catalog_by_module={},
        integration_name_value="Payroll → Benefits Data Sync",
    )
    assert ev["integration"]["status"] == "REQUIRED_NOT_CONFIRMED"


async def test_generic_module_integration_impact_text_never_reaches_platform_catalog_match():
    """impacted_modules findings carry only a boolean integration_impact flag
    and free text, never a catalog-comparable name — no exact touchpoint
    identity can be established, so this must always be REQUIRED_NOT_CONFIRMED
    even when the module itself has a real grounded catalog entry."""
    ev = _classify(
        "Payroll", _empty_scope(), has_integration_dependency=True,
        grounded_catalog_by_module={"payroll": {"payroll rest api"}},
        integration_name_value="",  # impacted_modules never supplies this
    )
    assert ev["integration"]["status"] == "REQUIRED_NOT_CONFIRMED"
    assert ev["integration"]["status"] != "PLATFORM_CATALOG_MATCH"


# ─── Security — decision_reason/decision_evidence never leak unverified labels ──

async def test_decision_reason_never_contains_unverified_label_content():
    credential_shaped = "sk-ant-api03-super-secret-leaked-token-value"
    scope = _scope(
        user_selected_modules=["Payroll"],
        user_selected_unverified_labels=[credential_shaped],
    )
    ev = _classify("Payroll", scope)
    assert credential_shaped not in ev["decision_reason"]
    for entry in ev["decision_evidence"]:
        assert credential_shaped not in json.dumps(entry)
    assert credential_shaped not in json.dumps(ev["customer_scope_evidence"])


# ─── linked_regression_tests — Packet 1G: real data once project-scoped ───
#
# Packet 1F's "RegressionPredictor is never called" decision was explicitly
# contingent on "until Packet 1G builds real project-scoping" (see ADR-084).
# Packet 1G did exactly that (core/knowledge_graph/graph.py's traverse()/
# find_entities() now enforce project scope at the SQL level on every hop —
# see tests/test_regression_predictor_project_scoping.py) — so
# RegressionPredictor is now deliberately called by
# _apply_evidence_classification(), exactly once per job, ONLY when a
# project_id is available. These tests replace the old "never called"
# invariant with the new one: never called withOUT a project_id, and never
# called more than once when a project_id IS supplied.

async def test_linked_regression_tests_is_the_static_stub_without_project_id():
    ev = _classify("Payroll", _scope(user_selected_modules=["Payroll"]))
    assert ev["linked_regression_tests"] == {"available": False, "reason": "PROJECT_SCOPING_REQUIRED"}


async def test_apply_evidence_classification_never_calls_predictor_without_project_id():
    import unittest.mock as _mock
    modules = [{"module_name": "Payroll", "severity": "High"}]
    scope = _scope(user_selected_modules=["Payroll"])
    with _mock.patch("core.regression_predictor.RegressionPredictor.predict") as _predict:
        _apply_evidence_classification(modules, [], [], scope, coverage_gaps=[],
                                        grounded_catalog_by_module={}, project_id=None)
        _predict.assert_not_called()
    assert modules[0]["evidence"]["linked_regression_tests"] == {
        "available": False, "reason": "PROJECT_SCOPING_REQUIRED",
    }


async def test_apply_evidence_classification_calls_predictor_exactly_once_with_project_id():
    """The exact performance mistake an earlier draft made was calling
    RegressionPredictor once PER FINDING. Prove it's called exactly once
    per _apply_evidence_classification() invocation regardless of how many
    findings there are."""
    import unittest.mock as _mock
    modules = [
        {"module_name": "Payroll", "severity": "High"},
        {"module_name": "Benefits", "severity": "High"},
        {"module_name": "Compensation", "severity": "Medium"},
    ]
    scope = _scope(user_selected_modules=["Payroll"])
    with _mock.patch("core.regression_predictor.RegressionPredictor.predict",
                      return_value={"candidate_tests": [], "project_scoped": True}) as _predict:
        _apply_evidence_classification(modules, [], [], scope, coverage_gaps=[],
                                        grounded_catalog_by_module={}, project_id="42")
        assert _predict.call_count == 1
        _, kwargs = _predict.call_args
        assert kwargs["project_id"] == "42"


async def test_linked_regression_tests_populated_for_matched_module_stub_for_unmatched():
    import unittest.mock as _mock
    modules = [
        {"module_name": "Payroll", "severity": "High"},
        {"module_name": "Benefits", "severity": "High"},
    ]
    scope = _scope(user_selected_modules=["Payroll", "Benefits"])
    fake_prediction = {
        "candidate_tests": [
            {"tc_entity_id": "tc_abc123", "tc_id": "TC-001", "tc_name": "Run Payroll Batch",
             "module": "Payroll", "risk_score": 0.9, "reason": "Direct graph link", "source": "graph_traversal"},
        ],
        "project_scoped": True,
    }
    with _mock.patch("core.regression_predictor.RegressionPredictor.predict", return_value=fake_prediction):
        _apply_evidence_classification(modules, [], [], scope, coverage_gaps=[],
                                        grounded_catalog_by_module={}, project_id="42")
    payroll_ev = modules[0]["evidence"]["linked_regression_tests"]
    assert payroll_ev["available"] is True
    assert payroll_ev["project_scoped"] is True
    assert payroll_ev["test_cases"][0]["tc_entity_id"] == "tc_abc123"

    benefits_ev = modules[1]["evidence"]["linked_regression_tests"]
    assert benefits_ev == {"available": True, "test_cases": [], "project_scoped": True}


# ─── linked_coverage_gap_modules — pillar join, not canonical-module join ──

async def test_coverage_gap_modules_joined_on_pillar():
    gaps_by_pillar = {"hcm": ["Talent Review", "Workforce Modeling"]}
    ev = _classify("Payroll", _empty_scope(), coverage_gap_modules_by_pillar=gaps_by_pillar)
    assert ev["linked_coverage_gap_modules"] == ["Talent Review", "Workforce Modeling"]


async def test_no_coverage_gap_modules_when_pillar_not_in_gap_map():
    ev = _classify("Payroll", _empty_scope(), coverage_gap_modules_by_pillar={"scm": ["Inventory"]})
    assert ev["linked_coverage_gap_modules"] == []


# ─── Idempotency ────────────────────────────────────────────────────────────

async def test_classification_is_idempotent():
    scope = _scope(user_selected_modules=["Payroll"], project_selected_modules=["Benefits"])
    ev1 = _classify("Payroll", scope)
    ev2 = _classify("Payroll", scope)
    assert json.dumps(ev1, sort_keys=True) == json.dumps(ev2, sort_keys=True)


# ─── Orchestration — heterogeneous finding-schema field mapping ────────────

async def test_apply_evidence_classification_uses_correct_field_per_collection():
    modules = [{"module_name": "Payroll", "integration_impact": False}]
    configs = [{"module": "Benefits", "config_area": "Absence Plan Rules"}]
    integrations = [{"module": "Payroll", "integration_name": "Payroll REST API"}]
    scope = _scope(user_selected_modules=["Payroll", "Benefits"])
    _apply_evidence_classification(modules, configs, integrations, scope, coverage_gaps=[],
                                    grounded_catalog_by_module={})
    assert modules[0]["evidence"]["resolution_status"] == "RESOLVED_MODULE"
    assert modules[0]["evidence"]["match_strength"] == "MODULE_SCOPE_MATCH"
    assert modules[0]["evidence"]["integration"]["status"] == "NOT_REQUIRED"
    assert configs[0]["evidence"]["match_strength"] == "MODULE_SCOPE_MATCH"
    assert integrations[0]["evidence"]["integration"]["status"] == "REQUIRED_NOT_CONFIRMED"


async def test_apply_evidence_classification_integrations_use_integration_name_for_catalog_match():
    integrations = [{"module": "Payroll", "integration_name": "Payroll REST API"}]
    modules = [{"module_name": "Payroll", "integration_impact": "Some free-text mention"}]
    scope = _scope(user_selected_modules=["Payroll"])
    _apply_evidence_classification(
        modules, [], integrations, scope, coverage_gaps=[],
        grounded_catalog_by_module={"payroll": {"payroll rest api"}},
    )
    assert integrations[0]["evidence"]["integration"]["status"] == "PLATFORM_CATALOG_MATCH"
    # The impacted_modules finding for the SAME module, with only free text,
    # must never inherit that match.
    assert modules[0]["evidence"]["integration"]["status"] == "REQUIRED_NOT_CONFIRMED"


async def test_apply_evidence_classification_noop_when_scope_provenance_none():
    modules = [{"module_name": "Payroll"}]
    _apply_evidence_classification(modules, [], [], None, coverage_gaps=[],
                                    grounded_catalog_by_module={})
    assert "evidence" not in modules[0]
