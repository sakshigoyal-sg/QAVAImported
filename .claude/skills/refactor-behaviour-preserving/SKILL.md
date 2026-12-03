---
name: refactor-behaviour-preserving
description: Use when simplifying or restructuring existing Python or JS without changing behaviour: splitting long functions, removing duplication, moving logic out of routes into core/. Defines characterisation tests first, small steps and what to leave alone.
---

<!-- Adapted from the intent of anthropics/claude-plugins-official plugins/code-simplifier @d9e78ca5fb5c (Apache-2.0), rewritten for QAVA's Python/FastAPI stack. See .claude/THIRD_PARTY_NOTICES.md -->

1. **Pin behaviour first.** If the code has no test, write a characterisation test of current outputs (including error cases) before touching it.
2. **One kind of change per commit:** extract function, rename, move, or delete dead code. Never mix with behaviour changes.
3. **Stay in scope.** Only code the caller named; no drive-by formatting of other files.
4. **Python house style:** keep `Optional[X]`/`List`/`Dict` from `typing`, no `X | None`; keep routes thin, logic in `core/`; clarity over fewer lines (no dense one-liners or nested ternaries).
5. **Do not remove** error handling, logging, auth or scope checks, or "unused" results without checking whether the result was meant to be used (an unused variable may be a missing behaviour).
6. **Callers.** Grep importers and API consumers of anything you move; keep a thin re-export if others import the old path.
7. **Validate once per batch:** `dev/select_tests.py`; report what ran and what is UNMAPPED.
8. Stop and ask if preserving behaviour requires an interface change.
