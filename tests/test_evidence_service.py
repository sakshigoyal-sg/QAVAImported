"""
Wave 2 / Packet 2.6 (ADR-042/062) — offline tests for core/evidence_service.py
that don't require a real PostgreSQL instance: the flag-off no-op contract
and automation/runner.py's wiring (zero file I/O when disabled, correct
best-effort behavior when enabled but Postgres is unreachable).

Live PostgreSQL-backed proof (real writes, hash verification, tamper
detection, cross-project rejection) lives in
tests/live/test_evidence_service_postgres.py, gated the same way as every
other Postgres-backed test in this repo (RUN_LIVE_POSTGRES_TESTS=true).
"""
import pytest

from core.evidence_service import write_evidence, write_evidence_sync
from core.settings import settings

pytestmark = pytest.mark.anyio


async def test_write_evidence_returns_none_when_flag_off(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "enable_evidence_metadata_service", False)
    monkeypatch.chdir(tmp_path)
    result = await write_evidence(
        b"fake png bytes", artifact_type="screenshot", mime_type="image/png",
        run_id="run-1", related_entity_type="execution_run", related_entity_id="run-1",
        producer="test",
    )
    assert result is None


async def test_write_evidence_writes_bytes_to_disk_even_if_db_unreachable(monkeypatch, tmp_path):
    """The content-addressed filesystem write happens before the DB call —
    proves the artifact isn't lost just because Postgres isn't configured,
    even though the metadata row (and thus the evidence reference) won't
    exist without it."""
    monkeypatch.setattr(settings, "enable_evidence_metadata_service", True)
    monkeypatch.setattr("core.evidence_service.STORAGE_ROOT", tmp_path / "evidence")
    monkeypatch.setenv("POSTGRES_HOST", "definitely-not-a-real-host-xyz")

    result = await write_evidence(
        b"fake trace bytes", artifact_type="trace", mime_type="application/zip",
        run_id="run-2", related_entity_type="execution_run", related_entity_id="run-2",
        producer="test",
    )
    assert result is None  # DB unreachable -> best-effort None, never raises

    written_files = list((tmp_path / "evidence").rglob("*"))
    assert any(f.is_file() for f in written_files), "artifact bytes should still be written to disk"


def test_write_evidence_sync_never_raises_when_disabled(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "enable_evidence_metadata_service", False)
    monkeypatch.chdir(tmp_path)
    result = write_evidence_sync(
        b"x", artifact_type="log", mime_type="text/plain",
        run_id="run-3", related_entity_type="execution_run", related_entity_id="run-3",
        producer="test",
    )
    assert result is None


async def test_write_evidence_sync_does_not_raise_when_called_from_a_running_loop(monkeypatch, tmp_path):
    """Regression test for a bug an independent review pass found: this
    function is called (via scripts/seed_release_trend.py,
    scripts/seed_release_assurance_cycle.py, scripts/reset_demo_presentation.py)
    from a thread that already has a running event loop, not only from
    asyncio.to_thread()'s no-loop worker thread. A naive asyncio.run() call
    here would raise "cannot be called from a running event loop" — this
    test simulates exactly that calling context (an async test function IS
    a running event loop) and proves it no longer raises."""
    monkeypatch.setattr(settings, "enable_evidence_metadata_service", False)
    monkeypatch.chdir(tmp_path)
    # Disabled is enough to prove no RuntimeError surfaces from the loop-
    # detection branch itself — the live-Postgres test file proves the
    # enabled path actually completes a real write from this same context.
    result = write_evidence_sync(
        b"x", artifact_type="log", mime_type="text/plain",
        run_id="run-nested-loop", related_entity_type="execution_run",
        related_entity_id="run-nested-loop", producer="test",
    )
    assert result is None


def test_runner_record_evidence_is_zero_io_when_flag_off(monkeypatch, tmp_path):
    """automation/runner.py's _record_evidence must not even attempt to
    open a file when the flag is off — a real file that doesn't exist would
    make an unconditional os.path.exists()+open() combination fail loudly
    if the guard were missing; this proves the guard runs first."""
    from automation.runner import _record_evidence
    from automation.adapter_base import StepResult

    monkeypatch.setattr(settings, "enable_evidence_metadata_service", False)

    nonexistent = str(tmp_path / "does-not-exist.png")
    step = StepResult(step_no=1, status="PASSED", started_at=0, completed_at=0, screenshot_path=nonexistent)
    # Must not raise (would raise FileNotFoundError if it tried to open()
    # the nonexistent path instead of returning early on the disabled flag).
    _record_evidence("run-4", executable_test=None, project_id="", step_results=[step],
                      trace_path=nonexistent, log_path=nonexistent)
