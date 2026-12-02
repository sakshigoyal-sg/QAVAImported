"""Connection ownership while a PostgreSQL service initializes its schema."""
import logging
from typing import Iterable

logger = logging.getLogger(__name__)


async def connect_with_schema(dsn: str, statements: Iterable[str]):
    """Hand a ready connection to the caller, or close it before propagating failure."""
    import asyncpg

    connection = await asyncpg.connect(dsn=dsn)
    try:
        for statement in statements:
            await connection.execute(statement)
    except BaseException:
        try:
            await connection.close()
        except Exception as error:
            logger.warning("Could not close PostgreSQL connection after schema bootstrap: %s", type(error).__name__)
        raise
    return connection
