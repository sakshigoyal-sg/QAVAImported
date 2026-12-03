"""Response construction shared by HTTP modules."""
import logging
import re

from fastapi import HTTPException


def content_disposition(filename: str) -> str:
    """VAPT-040: a download filename can come from a path parameter or stored
    name; only plain filename characters reach the header, so a quote or
    semicolon cannot add header parameters."""
    safe = re.sub(r"[^A-Za-z0-9._ ()\-]", "_", str(filename or "download")).strip(" .") or "download"
    return f'attachment; filename="{safe[:200]}"'


def server_error(logger: logging.Logger, status: int, public_msg: str) -> HTTPException:
    """Log the active exception in full, return a client-safe HTTPException.
    Raw exception text (paths, SQL, provider responses, config values) stays
    in the server log instead of being sent to the browser."""
    logger.exception(public_msg)
    return HTTPException(status_code=status, detail=public_msg)
