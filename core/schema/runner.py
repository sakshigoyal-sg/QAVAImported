"""Step types and the runner behind core.database.init_db() (CR-03).

This module imports nothing from core.database (which imports it), so the
pieces that live there are handed in: `schema_step` is core.database._schema_step
(ledger-recording, narrowed error handling) and `hooks` maps a Hook name to an
async callable.
"""
from dataclasses import dataclass
from typing import Awaitable, Callable, Dict, Iterable, Union


@dataclass(frozen=True)
class Script:
    """A multi-statement DDL script run with executescript, then committed."""
    name: str
    sql: str


@dataclass(frozen=True)
class Alter:
    """One additive statement applied through _schema_step (recorded in the
    schema_migrations ledger; only 'already applied' errors are swallowed)."""
    sql: str


@dataclass(frozen=True)
class Hook:
    """A named structural migration/helper supplied by core.database."""
    name: str


Step = Union[Script, Alter, Hook]


async def run_steps(conn, steps: Iterable[Step], *, schema_step: Callable[..., Awaitable],
                    hooks: Dict[str, Callable[..., Awaitable]]) -> None:
    """Run steps in order against one connection."""
    for step in steps:
        if isinstance(step, Script):
            await conn.executescript(step.sql)
            await conn.commit()
        elif isinstance(step, Alter):
            await schema_step(conn, step.sql)
        elif isinstance(step, Hook):
            await hooks[step.name](conn)
        else:  # pragma: no cover - a programming error in steps.py
            raise TypeError(f"unknown schema step: {step!r}")


async def run_hooks(hooks_to_run: Iterable[Hook], hooks: Dict[str, Callable[..., Awaitable]]) -> None:
    """Run connection-less hooks in order."""
    for step in hooks_to_run:
        await hooks[step.name]()
