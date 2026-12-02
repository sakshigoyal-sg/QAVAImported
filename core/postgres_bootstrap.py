"""Connection ownership while a PostgreSQL service initializes its schema."""
import asyncio
import logging
from typing import Iterable

from core.pg_password import postgres_connect_timeout

logger = logging.getLogger(__name__)


async def connect_with_schema(dsn: str, statements: Iterable[str]):
    """Hand a ready connection to the caller, or close it before propagating failure."""
    import asyncpg

    timeout = postgres_connect_timeout()
    connection = await asyncpg.connect(dsn=dsn, timeout=timeout)
    try:
        for statement in statements:
            await connection.execute(statement)
    except BaseException:
        try:
            await connection.close(timeout=timeout)
        except (Exception, asyncio.CancelledError) as error:
            # asyncpg normally aborts on close failure. Release the connection
            # explicitly if the graceful close did not finish doing so.
            if not connection.is_closed():
                connection.terminate()
            if isinstance(error, asyncio.CancelledError):
                raise
            logger.warning("Could not close PostgreSQL connection after schema bootstrap: %s", type(error).__name__)
        raise
    return connection
