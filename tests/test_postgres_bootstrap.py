"""The optional service bootstrap owns a connection until DDL succeeds."""
import asyncio
from importlib import import_module
from unittest.mock import AsyncMock

import asyncpg
import pytest

from core.postgres_bootstrap import connect_with_schema
from core.settings import settings


@pytest.mark.anyio
@pytest.mark.parametrize(
    "service, flag",
    [
        ("core.assurance_engine", "enable_assurance_state_machine"),
        ("core.evidence_service", "enable_evidence_metadata_service"),
        ("core.job_queue", "enable_durable_job_queue"),
    ],
)
async def test_failed_bootstrap_closes_and_leaves_service_retryable(monkeypatch, service, flag):
    module = import_module(service)
    failed = AsyncMock()
    failed.execute.side_effect = RuntimeError("DDL failed")
    ready = AsyncMock()
    connect = AsyncMock(side_effect=[failed, ready])
    monkeypatch.setattr(asyncpg, "connect", connect)
    monkeypatch.setattr(settings, flag, True)
    monkeypatch.setattr(module, "_schema_ready", False)
    monkeypatch.setenv("POSTGRES_PASSWORD", "mock-only")

    assert await module._connect() is None
    failed.close.assert_awaited_once()
    assert not module._schema_ready

    assert await module._connect() is ready
    ready.execute.assert_awaited()
    ready.close.assert_not_awaited()
    assert module._schema_ready


@pytest.mark.anyio
async def test_cancelled_bootstrap_closes_connection(monkeypatch):
    started = asyncio.Event()

    async def execute(_statement):
        started.set()
        await asyncio.Future()

    connection = AsyncMock()
    connection.execute.side_effect = execute
    monkeypatch.setattr(asyncpg, "connect", AsyncMock(return_value=connection))
    task = asyncio.create_task(connect_with_schema("unused", ["mock DDL"]))
    await asyncio.wait_for(started.wait(), timeout=2)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    connection.close.assert_awaited_once()
