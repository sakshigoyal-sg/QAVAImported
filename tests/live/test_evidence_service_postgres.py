"""
Wave 2 / Packet 2.6 (ADR-042/062) — live proof of core/evidence_service.py's
write boundary against a real local PostgreSQL instance: write -> read back
-> hash verification, tamper detection, and cross-project rejection.

Same isolation pattern as every other tests/live/*_postgres.py module:
skipped by default, only runs with RUN_LIVE_POSTGRES_TESTS=true AND
ENABLE_EVIDENCE_METADATA_SERVICE=true against a reachable POSTGRES_*
instance.

Run explicitly with:
    RUN_LIVE_POSTGRES_TESTS=true ENABLE_EVIDENCE_METADATA_SERVICE=true \\
    POSTGRES_USER=oracle POSTGRES_PASSWORD=oracledev POSTGRES_DB=portal_test \\
    POSTGRES_HOST=localhost POSTGRES_PORT=5432 \\
    .venv/bin/python3 -m pytest tests/live/test_evidence_service_postgres.py -v
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

asyncpg = pytest.importorskip("asyncpg")

from core.evidence_service import get_evidence_for_run, verify_evidence, write_evidence  # noqa: E402

_LIVE_ENABLED = os.environ.get("RUN_LIVE_POSTGRES_TESTS", "false").lower() in ("1", "true", "yes")
_SERVICE_ENABLED = os.environ.get("ENABLE_EVIDENCE_METADATA_SERVICE", "false").lower() in ("1", "true", "yes")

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
        reason="Live evidence-service tests require RUN_LIVE_POSTGRES_TESTS=true, "
               "ENABLE_EVIDENCE_METADATA_SERVICE=true, and a reachable POSTGRES_* instance.",
    ),
    _NOT_LIVE_APP_DB,
]


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def _cleanup(evidence_id: str):
    from core.evidence_service import _dsn
    conn = await asyncpg.connect(dsn=_dsn())
    try:
        await conn.execute("ALTER TABLE evidence_metadata DISABLE TRIGGER evidence_metadata_no_delete")
        await conn.execute("DELETE FROM evidence_metadata WHERE evidence_id = $1", evidence_id)
        await conn.execute("ALTER TABLE evidence_metadata ENABLE TRIGGER evidence_metadata_no_delete")
    finally:
        await conn.close()


@pytest.mark.anyio
async def test_write_then_verify_succeeds(tmp_path, monkeypatch):
    monkeypatch.setattr("core.evidence_service.STORAGE_ROOT", tmp_path / "evidence")
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    project_id = f"proj-{uuid.uuid4().hex[:8]}"

    ref = await write_evidence(
        b"real screenshot bytes", artifact_type="screenshot", mime_type="image/png",
        run_id=run_id, related_entity_type="execution_run", related_entity_id=run_id,
        producer="test", project_id=project_id,
    )
    assert ref is not None
    try:
        assert await verify_evidence(ref["evidence_id"]) is True

        rows = await get_evidence_for_run(run_id, project_id=project_id)
        assert len(rows) == 1
        assert rows[0]["evidence_id"] == ref["evidence_id"]
    finally:
        await _cleanup(ref["evidence_id"])


@pytest.mark.anyio
async def test_tampered_artifact_fails_verification(tmp_path, monkeypatch):
    monkeypatch.setattr("core.evidence_service.STORAGE_ROOT", tmp_path / "evidence")
    run_id = f"run-{uuid.uuid4().hex[:8]}"

    ref = await write_evidence(
        b"original bytes", artifact_type="log", mime_type="text/plain",
        run_id=run_id, related_entity_type="execution_run", related_entity_id=run_id,
        producer="test",
    )
    assert ref is not None
    try:
        from pathlib import Path
        Path(ref["path_or_uri"]).write_bytes(b"TAMPERED bytes, different content entirely")

        assert await verify_evidence(ref["evidence_id"]) is False
    finally:
        await _cleanup(ref["evidence_id"])


@pytest.mark.anyio
async def test_missing_artifact_file_fails_verification(tmp_path, monkeypatch):
    monkeypatch.setattr("core.evidence_service.STORAGE_ROOT", tmp_path / "evidence")
    run_id = f"run-{uuid.uuid4().hex[:8]}"

    ref = await write_evidence(
        b"will be deleted", artifact_type="log", mime_type="text/plain",
        run_id=run_id, related_entity_type="execution_run", related_entity_id=run_id,
        producer="test",
    )
    assert ref is not None
    try:
        from pathlib import Path
        Path(ref["path_or_uri"]).unlink()

        assert await verify_evidence(ref["evidence_id"]) is False
    finally:
        await _cleanup(ref["evidence_id"])


@pytest.mark.anyio
async def test_cross_project_evidence_access_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr("core.evidence_service.STORAGE_ROOT", tmp_path / "evidence")
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    owner_project = f"proj-owner-{uuid.uuid4().hex[:8]}"
    other_project = f"proj-other-{uuid.uuid4().hex[:8]}"

    ref = await write_evidence(
        b"scoped to owner project", artifact_type="log", mime_type="text/plain",
        run_id=run_id, related_entity_type="execution_run", related_entity_id=run_id,
        producer="test", project_id=owner_project,
    )
    assert ref is not None
    try:
        owner_rows = await get_evidence_for_run(run_id, project_id=owner_project)
        assert len(owner_rows) == 1

        other_rows = await get_evidence_for_run(run_id, project_id=other_project)
        assert other_rows == []
    finally:
        await _cleanup(ref["evidence_id"])


@pytest.mark.anyio
async def test_correction_inserts_new_row_never_mutates_original(tmp_path, monkeypatch):
    """Application-layer proof that a correction is a NEW row referencing
    the old one — the DB trigger (ADR-052, proven in
    tests/live/test_evidence_metadata_postgres.py) is what makes mutation
    impossible; this test proves the service's own write path follows that
    contract rather than attempting an UPDATE."""
    monkeypatch.setattr("core.evidence_service.STORAGE_ROOT", tmp_path / "evidence")
    run_id = f"run-{uuid.uuid4().hex[:8]}"

    original = await write_evidence(
        b"original evidence", artifact_type="log", mime_type="text/plain",
        run_id=run_id, related_entity_type="execution_run", related_entity_id=run_id,
        producer="test",
    )
    assert original is not None
    correction = await write_evidence(
        b"corrected evidence", artifact_type="log", mime_type="text/plain",
        run_id=run_id, related_entity_type="execution_run", related_entity_id=run_id,
        producer="test", superseded_evidence_id=original["evidence_id"],
    )
    assert correction is not None
    try:
        assert correction["evidence_id"] != original["evidence_id"]
        # Original row is still independently verifiable/unchanged.
        assert await verify_evidence(original["evidence_id"]) is True
        assert await verify_evidence(correction["evidence_id"]) is True
    finally:
        await _cleanup(correction["evidence_id"])
        await _cleanup(original["evidence_id"])


@pytest.mark.anyio
async def test_write_evidence_sync_completes_a_real_write_from_within_a_running_loop(tmp_path, monkeypatch):
    """Regression proof for the bug an independent review pass found:
    write_evidence_sync() is called from scripts/seed_release_trend.py,
    scripts/seed_release_assurance_cycle.py, and
    scripts/reset_demo_presentation.py, all of which are themselves already
    running inside asyncio.run() when they call it — this test function
    (an async test) IS exactly that calling context. Proves the fix
    actually completes a real Postgres write and is verifiable, not just
    that it avoids raising."""
    from core.evidence_service import write_evidence_sync
    monkeypatch.setattr("core.evidence_service.STORAGE_ROOT", tmp_path / "evidence")
    run_id = f"run-{uuid.uuid4().hex[:8]}"

    ref = write_evidence_sync(
        b"written from inside a running event loop", artifact_type="log", mime_type="text/plain",
        run_id=run_id, related_entity_type="execution_run", related_entity_id=run_id,
        producer="test",
    )
    assert ref is not None
    try:
        assert await verify_evidence(ref["evidence_id"]) is True
    finally:
        await _cleanup(ref["evidence_id"])
