"""Shared guard for table/column names that get interpolated into SQL (CR-09 / CR-44)."""
import re

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def check_idents(table: str, keys) -> None:
    """Refuse any table or column name that is not a plain identifier."""
    for name in (table, *keys):
        if not _IDENT.match(str(name)):
            raise ValueError(f"unsafe SQL identifier: {name!r}")
