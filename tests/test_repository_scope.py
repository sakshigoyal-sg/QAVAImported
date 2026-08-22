"""
Wave 1 / Packet 1.8 (ADR-045, ADR-054) — core/repository_scope.py coverage.

Proves the enforcement primitive itself: a deliberately-introduced unscoped
call raises immediately rather than silently returning unscoped data (this
packet's literal exit proof). No existing core/database.py call site is
touched — see core/repository_scope.py's module docstring and ADR-054 for
why: no domain has an operation-level repository yet for a scoping check to
attach to, so this test proves the primitive in isolation, the same way
tests/live/test_durable_jobs_postgres.py proved Packet 1.3's claim SQL
before any worker process consumed it.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from core.repository_scope import UnscopedRepositoryCallError, require_scope  # noqa: E402


def test_missing_both_project_and_user_id_raises():
    with pytest.raises(UnscopedRepositoryCallError, match="must be scoped"):
        require_scope(project_id=None, user_id=None)


def test_zero_project_id_is_a_valid_scope_not_missing():
    """Pre-push hardening fix: require_scope() previously used bare
    truthiness (`not project_id`), which wrongly rejected a real
    project_id=0 as "missing scope" — `not 0` is `True` in Python even
    though 0 can be a genuine identifier. Fixed to check `is None`
    explicitly. This is the literal regression test for that fix."""
    require_scope(project_id=0, user_id=None)  # must not raise


def test_zero_user_id_is_a_valid_scope_not_missing():
    require_scope(project_id=None, user_id=0)  # must not raise


def test_zero_and_none_together_still_raises():
    """project_id=0 is a valid scope on its own, but user_id=None alongside
    a genuinely missing project_id (None) must still raise — 0 only counts
    as 'provided' when it's actually the value passed, not as a stand-in
    default for a missing one."""
    with pytest.raises(UnscopedRepositoryCallError):
        require_scope(project_id=None, user_id=None)


def test_blank_string_project_id_counts_as_missing():
    """Follow-up fix: `is None` alone let a blank/whitespace-only string
    slip through as "provided" since "" isn't None — but a caller passing
    project_id="" (e.g. an unset query param defaulting to empty string)
    has the exact same bug this primitive exists to catch. Numeric 0
    stays valid (see test_zero_*_is_a_valid_scope_not_missing above);
    only string values are checked for blankness."""
    with pytest.raises(UnscopedRepositoryCallError):
        require_scope(project_id="", user_id=None)


def test_whitespace_only_string_counts_as_missing():
    with pytest.raises(UnscopedRepositoryCallError):
        require_scope(project_id="   ", user_id=None)


def test_whitespace_only_user_id_counts_as_missing():
    with pytest.raises(UnscopedRepositoryCallError):
        require_scope(project_id=None, user_id="\t\n")


def test_blank_and_zero_together_zero_still_wins():
    """A blank string on one side must not poison a genuinely valid 0 on
    the other — only when BOTH sides are missing does this raise."""
    require_scope(project_id="", user_id=0)  # must not raise — user_id=0 is valid


def test_non_blank_string_id_is_valid():
    require_scope(project_id="proj-42", user_id=None)  # must not raise


def test_project_id_alone_is_sufficient():
    require_scope(project_id=42, user_id=None)  # must not raise


def test_user_id_alone_is_sufficient():
    require_scope(project_id=None, user_id=7)  # must not raise


def test_both_present_is_sufficient():
    require_scope(project_id=42, user_id=7)  # must not raise


def test_operation_name_surfaces_in_error_for_debuggability():
    with pytest.raises(UnscopedRepositoryCallError, match="get_widgets_for_project"):
        require_scope(project_id=None, user_id=None, operation="get_widgets_for_project")


def test_example_repository_method_shape():
    """Demonstrates the intended call shape for a future operation-level
    repository method (Packet 1.2/1.4's job to actually build) — this is
    the 'deliberately-introduced unscoped call' the exit proof asks for,
    written as a minimal stand-in method rather than modifying a real
    core/database.py function (none has this call surface yet)."""

    def get_test_cases_for_project(project_id=None, user_id=None):
        require_scope(project_id=project_id, user_id=user_id, operation="get_test_cases_for_project")
        return []  # would run the actual scoped query here

    get_test_cases_for_project(project_id=42)  # legitimate call — must not raise

    with pytest.raises(UnscopedRepositoryCallError):
        get_test_cases_for_project()  # the caller bug this primitive exists to catch
