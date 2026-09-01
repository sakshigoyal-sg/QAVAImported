"""
Wave 2 / Packet 2.5 (ADR-063) — pure-function tests for
core/assurance_engine.py's state machine (validate_transition,
requires_override). No DB, no Postgres — these are the rules themselves,
not the persistence.

Persistence-level proof (create/transition/history against real
PostgreSQL) lives in tests/live/test_assurance_engine_postgres.py.
"""
import pytest

from core.assurance_engine import (
    ALLOWED_TRANSITIONS,
    APPROVED,
    DRAFT,
    EVIDENCE_PENDING,
    NEEDS_REVIEW,
    REJECTED,
    SUPERSEDED,
    VALIDATED,
    InvalidTransitionError,
    requires_override,
    validate_transition,
)


class TestValidateTransition:
    def test_draft_to_evidence_pending_is_allowed(self):
        validate_transition(DRAFT, EVIDENCE_PENDING)  # must not raise

    def test_evidence_pending_to_validated_is_allowed(self):
        validate_transition(EVIDENCE_PENDING, VALIDATED)

    def test_validated_to_approved_is_allowed(self):
        validate_transition(VALIDATED, APPROVED)

    def test_approved_to_superseded_is_allowed(self):
        validate_transition(APPROVED, SUPERSEDED)

    def test_draft_directly_to_approved_is_rejected(self):
        """The literal exit-proof case: a finding that hasn't passed
        VALIDATED can never reach APPROVED, including a direct attempt to
        skip the state machine."""
        with pytest.raises(InvalidTransitionError):
            validate_transition(DRAFT, APPROVED)

    def test_evidence_pending_directly_to_approved_is_rejected(self):
        with pytest.raises(InvalidTransitionError):
            validate_transition(EVIDENCE_PENDING, APPROVED)

    def test_rejected_is_terminal(self):
        with pytest.raises(InvalidTransitionError):
            validate_transition(REJECTED, DRAFT)
        with pytest.raises(InvalidTransitionError):
            validate_transition(REJECTED, VALIDATED)

    def test_superseded_is_terminal(self):
        with pytest.raises(InvalidTransitionError):
            validate_transition(SUPERSEDED, APPROVED)
        with pytest.raises(InvalidTransitionError):
            validate_transition(SUPERSEDED, DRAFT)

    def test_needs_review_can_return_to_validated_or_go_to_rejected(self):
        validate_transition(NEEDS_REVIEW, VALIDATED)
        validate_transition(NEEDS_REVIEW, REJECTED)

    def test_needs_review_cannot_jump_to_approved(self):
        with pytest.raises(InvalidTransitionError):
            validate_transition(NEEDS_REVIEW, APPROVED)

    def test_unknown_from_status_rejected(self):
        with pytest.raises(InvalidTransitionError):
            validate_transition("NOT_A_REAL_STATE", VALIDATED)

    def test_unknown_to_status_rejected(self):
        with pytest.raises(InvalidTransitionError):
            validate_transition(DRAFT, "NOT_A_REAL_STATE")

    def test_every_state_has_an_explicit_entry_in_the_transition_table(self):
        """Structural guard: a future new state added to ALL_STATES without
        a corresponding ALLOWED_TRANSITIONS entry would silently behave as
        'no transitions allowed' via .get(..., frozenset()) — assert the
        table is exhaustive so that's a visible gap, not a silent one."""
        from core.assurance_engine import ALL_STATES
        assert set(ALLOWED_TRANSITIONS.keys()) == ALL_STATES


class TestRequiresOverride:
    def test_non_approved_transition_never_requires_override(self):
        assert requires_override(DRAFT, {"verified": 0, "supported": 0}) is False
        assert requires_override(VALIDATED, {"verified": 5}) is False

    def test_approved_with_verified_evidence_does_not_require_override(self):
        assert requires_override(APPROVED, {"verified": 1, "supported": 0, "inferred": 3}) is False

    def test_approved_with_supported_evidence_does_not_require_override(self):
        assert requires_override(APPROVED, {"verified": 0, "supported": 2, "inferred": 0}) is False

    def test_approved_with_only_inferred_evidence_requires_override(self):
        assert requires_override(APPROVED, {"verified": 0, "supported": 0, "inferred": 5}) is True

    def test_approved_with_no_citation_summary_at_all_requires_override(self):
        """Missing evidence data is treated conservatively — never grounds
        to skip the override requirement."""
        assert requires_override(APPROVED, None) is True
        assert requires_override(APPROVED, {}) is True
