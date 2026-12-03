"""The optional service bootstrap owns a connection until DDL succeeds."""
import asyncio
from importlib import import_module
from unittest.mock import AsyncMock, Mock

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
    monkeypatch.delenv("POSTGRES_CONNECT_TIMEOUT", raising=False)
    failed = AsyncMock()
    failed.execute.side_effect = RuntimeError("DDL failed")
    ready = AsyncMock()
    connect = AsyncMock(side_effect=[failed, ready])
    monkeypatch.setattr(asyncpg, "connect", connect)
    monkeypatch.setattr(settings, flag, True)
    monkeypatch.setattr(module, "_schema_ready", False)
    monkeypatch.setenv("POSTGRES_PASSWORD", "mock-only")

    assert await module._connect() is None
    failed.close.assert_awaited_once_with(timeout=10.0)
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


@pytest.mark.anyio
@pytest.mark.parametrize("override, expected", [(None, 10.0), ("2.5", 2.5)])
async def test_bootstrap_forwards_configured_connect_timeout(monkeypatch, override, expected):
    if override is None:
        monkeypatch.delenv("POSTGRES_CONNECT_TIMEOUT", raising=False)
    else:
        monkeypatch.setenv("POSTGRES_CONNECT_TIMEOUT", override)
    connector = AsyncMock(side_effect=TimeoutError("connect timed out"))
    monkeypatch.setattr(asyncpg, "connect", connector)

    with pytest.raises(TimeoutError, match="connect timed out"):
        await connect_with_schema("mock DSN", ["mock DDL"])

    connector.assert_awaited_once_with(dsn="mock DSN", timeout=expected)


@pytest.mark.anyio
async def test_cancellation_during_close_terminates_open_bootstrap_connection(monkeypatch):
    closing = asyncio.Event()

    async def close(*, timeout):
        assert timeout == 1.5
        closing.set()
        await asyncio.Future()

    connection = Mock()
    connection.execute = AsyncMock(side_effect=RuntimeError("DDL failed"))
    connection.close = AsyncMock(side_effect=close)
    connection.is_closed.return_value = False
    monkeypatch.setenv("POSTGRES_CONNECT_TIMEOUT", "1.5")
    monkeypatch.setattr(asyncpg, "connect", AsyncMock(return_value=connection))
    task = asyncio.create_task(connect_with_schema("mock DSN", ["mock DDL"]))
    await asyncio.wait_for(closing.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    connection.terminate.assert_called_once()
