"""
Wave 2 / Packet 2.5 (ADR-063) — live proof of core/assurance_engine.py's
persistence against a real local PostgreSQL instance: the literal exit-proof
list from docs/architecture/wave2-wave3-plan.md's Packet 2.5 section.

Same isolation pattern as every other tests/live/*_postgres.py module:
skipped by default, only runs with RUN_LIVE_POSTGRES_TESTS=true AND
ENABLE_ASSURANCE_STATE_MACHINE=true against a reachable POSTGRES_* instance.

Run explicitly with:
    RUN_LIVE_POSTGRES_TESTS=true ENABLE_ASSURANCE_STATE_MACHINE=true \\
    POSTGRES_USER=oracle POSTGRES_PASSWORD=oracledev POSTGRES_DB=portal_test \\
    POSTGRES_HOST=localhost POSTGRES_PORT=5432 \\
    .venv/bin/python3 -m pytest tests/live/test_assurance_engine_postgres.py -v
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

asyncpg = pytest.importorskip("asyncpg")

from core.assurance_engine import (  # noqa: E402
    APPROVED, DRAFT, EVIDENCE_PENDING, NEEDS_REVIEW, REJECTED, SUPERSEDED, VALIDATED,
    create_assessment, get_current, get_history, transition,
)

_LIVE_ENABLED = os.environ.get("RUN_LIVE_POSTGRES_TESTS", "false").lower() in ("1", "true", "yes")
_SERVICE_ENABLED = os.environ.get("ENABLE_ASSURANCE_STATE_MACHINE", "false").lower() in ("1", "true", "yes")

# Refuse to touch the live app's database: IDENTITY (users/organizations/
# copilot_projects) lives in POSTGRES_DB=portal, and an unset POSTGRES_DB falls
# back to 'portal' in core/*'s DSN builders. A hard crash mid-test there could
# leave rows in real tables. Use the dedicated portal_test database instead.
_NOT_LIVE_APP_DB = pytest.mark.skipif(
    os.environ.get("POSTGRES_DB", "portal").strip().lower() == "portal",
    reason="Refusing to run live PostgreSQL tests against POSTGRES_DB=portal (the live app's "
           "database, also the default when unset). Set POSTGRES_DB=portal_test — create it once "
           "with: docker compose exec postgres createdb -U oracle portal_test",
)

pytestmark = [
    pytest.mark.skipif(
        not (_LIVE_ENABLED and _SERVICE_ENABLED),
        reason="Live assurance-engine tests require RUN_LIVE_POSTGRES_TESTS=true, "
               "ENABLE_ASSURANCE_STATE_MACHINE=true, and a reachable POSTGRES_* instance.",
    ),
    _NOT_LIVE_APP_DB,
]


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def _cleanup(assessment_id: str):
    from core.assurance_engine import _dsn
    conn = await asyncpg.connect(dsn=_dsn())
    try:
        await conn.execute("ALTER TABLE assurance_assessments DISABLE TRIGGER assurance_assessments_no_delete")
        await conn.execute("DELETE FROM assurance_assessments WHERE assessment_id = $1", assessment_id)
        await conn.execute("ALTER TABLE assurance_assessments ENABLE TRIGGER assurance_assessments_no_delete")
    finally:
        await conn.close()


@pytest.mark.anyio
async def test_verified_finding_can_reach_approved_through_valid_path():
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    created = await create_assessment(
        project_id=project_id, created_by=1, citation_tier_summary={"verified": 3, "supported": 1, "inferred": 0},
    )
    assert created is not None
    aid = created["assessment_id"]
    try:
        r1 = await transition(aid, project_id, EVIDENCE_PENDING, actor_id=1, actor_can_approve=False)
        assert r1["ok"]
        r2 = await transition(aid, project_id, VALIDATED, actor_id=1, actor_can_approve=False)
        assert r2["ok"]
        r3 = await transition(aid, project_id, APPROVED, actor_id=1, actor_can_approve=True)
        assert r3["ok"], r3.get("reason")
        assert r3["assessment"]["status"] == APPROVED
    finally:
        await _cleanup(aid)


@pytest.mark.anyio
async def test_draft_cannot_reach_approved_by_skipping_the_state_machine():
    """Literal exit-proof: a finding that fails validation (still in DRAFT)
    cannot reach APPROVED through any code path, including a direct
    attempt."""
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    created = await create_assessment(project_id=project_id, created_by=1)
    assert created is not None
    aid = created["assessment_id"]
    try:
        result = await transition(aid, project_id, APPROVED, actor_id=1, actor_can_approve=True)
        assert not result["ok"]
        current = await get_current(aid, project_id)
        assert current["status"] == DRAFT, "status must be unchanged after the rejected transition"
    finally:
        await _cleanup(aid)


@pytest.mark.anyio
async def test_unauthorized_approval_attempt_fails():
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    created = await create_assessment(
        project_id=project_id, created_by=1, citation_tier_summary={"verified": 1},
    )
    aid = created["assessment_id"]
    try:
        await transition(aid, project_id, EVIDENCE_PENDING, actor_id=1, actor_can_approve=False)
        await transition(aid, project_id, VALIDATED, actor_id=1, actor_can_approve=False)
        result = await transition(aid, project_id, APPROVED, actor_id=2, actor_can_approve=False)
        assert not result["ok"]
        assert "permission" in result["reason"].lower()
        current = await get_current(aid, project_id)
        assert current["status"] == VALIDATED
    finally:
        await _cleanup(aid)


@pytest.mark.anyio
async def test_inferred_only_evidence_requires_override_to_approve():
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    created = await create_assessment(
        project_id=project_id, created_by=1, citation_tier_summary={"verified": 0, "supported": 0, "inferred": 4},
    )
    aid = created["assessment_id"]
    try:
        await transition(aid, project_id, EVIDENCE_PENDING, actor_id=1, actor_can_approve=False)
        await transition(aid, project_id, VALIDATED, actor_id=1, actor_can_approve=False)

        no_override = await transition(aid, project_id, APPROVED, actor_id=1, actor_can_approve=True)
        assert not no_override["ok"]
        assert "inferred" in no_override["reason"].lower()

        no_reason = await transition(aid, project_id, APPROVED, actor_id=1, actor_can_approve=True, override=True)
        assert not no_reason["ok"]
        assert "reason" in no_reason["reason"].lower()

        with_reason = await transition(
            aid, project_id, APPROVED, actor_id=1, actor_can_approve=True,
            override=True, reason="SME manually confirmed via call",
        )
        assert with_reason["ok"], with_reason.get("reason")
        assert with_reason["assessment"]["override_reason"] == "SME manually confirmed via call"
    finally:
        await _cleanup(aid)


@pytest.mark.anyio
async def test_superseding_retains_full_history():
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    created = await create_assessment(project_id=project_id, created_by=1, citation_tier_summary={"verified": 1})
    aid = created["assessment_id"]
    try:
        await transition(aid, project_id, EVIDENCE_PENDING, actor_id=1, actor_can_approve=False)
        await transition(aid, project_id, VALIDATED, actor_id=1, actor_can_approve=False)
        approved = await transition(aid, project_id, APPROVED, actor_id=1, actor_can_approve=True)
        assert approved["ok"]

        superseded = await transition(aid, project_id, SUPERSEDED, actor_id=1, actor_can_approve=False)
        assert superseded["ok"]

        current = await get_current(aid, project_id)
        assert current["status"] == SUPERSEDED

        history = await get_history(aid, project_id)
        statuses = [h["status"] for h in history]
        assert statuses == [DRAFT, EVIDENCE_PENDING, VALIDATED, APPROVED, SUPERSEDED]
        # The old APPROVED row is still readable in history, unmutated.
        approved_row = [h for h in history if h["status"] == APPROVED][0]
        assert approved_row["approved_by"] == 1
    finally:
        await _cleanup(aid)


@pytest.mark.anyio
async def test_cross_project_assessment_access_fails():
    owner_project = f"proj-owner-{uuid.uuid4().hex[:8]}"
    other_project = f"proj-other-{uuid.uuid4().hex[:8]}"
    created = await create_assessment(project_id=owner_project, created_by=1)
    aid = created["assessment_id"]
    try:
        cross = await get_current(aid, other_project)
        assert cross is None

        cross_transition = await transition(aid, other_project, EVIDENCE_PENDING, actor_id=1, actor_can_approve=False)
        assert not cross_transition["ok"]

        own = await get_current(aid, owner_project)
        assert own is not None
    finally:
        await _cleanup(aid)


@pytest.mark.anyio
async def test_needs_review_and_rejected_paths():
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    created = await create_assessment(project_id=project_id, created_by=1)
    aid = created["assessment_id"]
    try:
        review = await transition(aid, project_id, NEEDS_REVIEW, actor_id=1, actor_can_approve=False, reason="unclear scope")
        assert review["ok"]
        rejected = await transition(aid, project_id, REJECTED, actor_id=1, actor_can_approve=False, reason="scope confirmed out of bounds")
        assert rejected["ok"]

        # Terminal: nothing further is possible.
        dead_end = await transition(aid, project_id, VALIDATED, actor_id=1, actor_can_approve=False)
        assert not dead_end["ok"]
    finally:
        await _cleanup(aid)


@pytest.mark.anyio
async def test_metadata_survives_transitions_unchanged():
    """Same class of bug the citation_tier_summary carry-forward fix
    addressed (get_current()'s _row_to_dict() pops the raw *_json keys, so
    a naive re-read of 'metadata_json' off the current row always misses)
    — this test specifically exercises the metadata path, which the
    citation_tier_summary bug fix touched at the same time but which no
    other test asserts on directly."""
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    created = await create_assessment(
        project_id=project_id, created_by=1, metadata={"source_document": "26C_readiness.pdf", "chunk_count": 12},
    )
    aid = created["assessment_id"]
    assert created["metadata"] == {"source_document": "26C_readiness.pdf", "chunk_count": 12}
    try:
        r1 = await transition(aid, project_id, EVIDENCE_PENDING, actor_id=1, actor_can_approve=False)
        assert r1["ok"]
        assert r1["assessment"]["metadata"] == {"source_document": "26C_readiness.pdf", "chunk_count": 12}, \
            "metadata must survive a transition unchanged, not reset to {}"

        r2 = await transition(aid, project_id, VALIDATED, actor_id=1, actor_can_approve=False)
        assert r2["assessment"]["metadata"] == {"source_document": "26C_readiness.pdf", "chunk_count": 12}
    finally:
        await _cleanup(aid)
