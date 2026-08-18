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


def test_empty_string_and_zero_count_as_missing_not_a_valid_scope():
    """A falsy-but-not-None scope value (an empty string, a 0 id) is just as
    unscoped as None — a caller passing project_id="" by accident (e.g. an
    unset query param defaulting to "") must not silently pass the check."""
    with pytest.raises(UnscopedRepositoryCallError):
        require_scope(project_id="", user_id=0)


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
