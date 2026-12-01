"""Shared pytest setup — puts the repo root on sys.path once, so individual
test files don't each need their own sys.path.insert(0, os.path.dirname(...))
boilerplate, and `pytest tests/` works as a single command across all of them.
"""
import asyncio
import functools
import inspect
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


# ── Never touch the real database (2026-11-16) ────────────────────────────────
# Tests used to create their throwaway projects and users in the real `portal` Postgres
# database and data/portal.db (1,500+ "Project A / Acme" rows built up in the Projects page).
# For the whole test session: IDENTITY goes to a separate `portal_test` Postgres database
# (schema: scripts/migrate_identity_to_postgres.py DDL) and everything on SQLite goes to a
# throwaway file. A test that monkeypatches DB_PATH itself still works, it just overrides this.
# Escape hatch for the live/ tests that must hit a real server: QAVA_TESTS_USE_REAL_DB=true.
if os.environ.get("QAVA_TESTS_USE_REAL_DB", "").lower() != "true":
    import tempfile
    os.environ["POSTGRES_DB"] = os.environ.get("QAVA_TEST_POSTGRES_DB", "portal_test")
    from pathlib import Path

    _TEST_FILES = tempfile.TemporaryDirectory(prefix="qava-tests-")
    _TEST_ROOT = Path(_TEST_FILES.name)
    # vector_store caches the directory at import, before per-test fixtures run.
    os.environ["CHROMA_PERSIST_DIR"] = str(_TEST_ROOT / "chroma")

    import core.database as _core_db

    _core_db.DB_PATH = _TEST_ROOT / "portal.db"

    from core.settings import settings as _test_settings
    from core import evidence_service as _test_evidence
    from core import kb_design_references as _test_design_references
    from core import knowledge_base as _test_kb

    _test_settings.output_dir = _TEST_ROOT / "outputs"
    _test_settings.upload_dir = _TEST_ROOT / "uploads"
    _test_evidence.STORAGE_ROOT = _test_settings.output_dir / "evidence"
    os.environ["STUDIO_EVIDENCE_ROOT"] = str(_test_settings.output_dir / "studio_evidence")

    # Generated and uploaded KB entries are mutable. Static Oracle reference
    # paths and committed fixtures remain available at their normal locations.
    _test_kb.KB_DIR = _TEST_ROOT / "knowledge_base"
    for _name in ("SUBDIR_TG", "SUBDIR_IA", "SUBDIR_VA", "SUBDIR_TR", "SUBDIR_RQ"):
        setattr(_test_kb, _name, _test_kb.KB_DIR / getattr(_test_kb, _name).name)
    _test_design_references.KB_DIR = _test_kb.KB_DIR
    _test_design_references.SUBDIR_DR = _test_kb.KB_DIR / "design_references"


# ── async fixtures requested by *sync* tests ──────────────────────────────────
# Several test modules (test_security_hardening.py, test_fscr_session.py, ...) declare
# an `async def` autouse isolation fixture (temp DB, env vars) and mix async tests
# with plain sync ones. The anyio plugin runs that fixture for the async tests; for a
# sync test nothing handled it. pytest < 8.4 silently never ran the coroutine,
# pytest 8.4 deprecated that, and pytest >= 9 turns it into a hard error ("requested an
# async fixture ... with no plugin or hook that handled it") — 16 errors on a fresh
# `pip install pytest`. This hook runs such a fixture to completion on a private event
# loop for sync tests only, using the same `fixturedef.func` swap the anyio and
# pytest-asyncio plugins use; async tests are left to those plugins untouched.

def _run_async_fixture_in_private_loop(func):
    if inspect.isasyncgenfunction(func):
        @functools.wraps(func)
        def _gen(*args, **kwargs):
            loop = asyncio.new_event_loop()
            agen = func(*args, **kwargs)
            try:
                value = loop.run_until_complete(agen.__anext__())
                try:
                    yield value
                finally:
                    try:
                        loop.run_until_complete(agen.__anext__())      # fixture teardown
                    except StopAsyncIteration:
                        pass
            finally:
                try:
                    loop.run_until_complete(loop.shutdown_asyncgens())
                finally:
                    loop.close()
        return _gen

    @functools.wraps(func)
    def _call(*args, **kwargs):
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(func(*args, **kwargs))
        finally:
            loop.close()
    return _call


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_fixture_setup(fixturedef, request):
    func = fixturedef.func
    patched = False
    if (inspect.isasyncgenfunction(func) or inspect.iscoroutinefunction(func)) and request.scope == "function":
        test_function = getattr(request.node, "function", None)
        if test_function is not None and not inspect.iscoroutinefunction(test_function):
            fixturedef.func = _run_async_fixture_in_private_loop(func)
            patched = True
    try:
        yield
    finally:
        if patched:
            fixturedef.func = func


# ── OPS-013 isolation: never read or write the real daily cost counter ────────
# CostTracker persists (utc_day, cost, tokens) through core.cost_tracker_store into the
# SYSTEM-domain database. A test that builds a CostTracker without redirecting DB_PATH
# would restore the live server's spend into its own assertions and write test spend
# back into data/portal.db. Only the persistence tests themselves use the real store
# (against their own temp DB).

@pytest.fixture(autouse=True)
def _no_real_cost_counter_persistence(request, monkeypatch):
    if request.node.fspath.basename == "test_cost_tracker_persistence.py":
        yield
        return
    try:
        import core.cost_tracker_store as _store
    except Exception:
        yield
        return
    monkeypatch.setattr(_store, "load_today", lambda utc_day: None)
    monkeypatch.setattr(_store, "save_today", lambda utc_day, cost_usd, tokens: None)
    yield


@pytest.fixture(autouse=True)
def _reset_test_cost_tracker():
    # Application modules import this singleton by reference. Reset it in
    # place so they all see the same clean budget and rate window.
    from core.cost_tracker import cost_tracker

    def reset():
        with cost_tracker._lock:
            cost_tracker._day_epoch = cost_tracker._utc_day()
            cost_tracker._daily_cost_usd = 0.0
            cost_tracker._daily_tokens = 0
            cost_tracker._daily_cap_refused = False
            cost_tracker._request_timestamps.clear()

    reset()
    try:
        yield
    finally:
        reset()
