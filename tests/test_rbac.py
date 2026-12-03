"""
core/rbac.py regression: has_permission() used to default an UNRECOGNIZED role
(not just the explicit legacy "user" mapping) to analyst-level permissions -
broader than intended for a corrupted record or a typo'd role string.
"""
from core.rbac import Permission, has_permission


def test_unknown_role_fails_safe_to_viewer_level():
    user = {"role": "totally-not-a-real-role"}
    assert has_permission(user, Permission.VIEW_JOBS) is True   # viewer-level
    assert has_permission(user, Permission.VIEW_KB) is True     # viewer-level
    assert has_permission(user, Permission.CREATE_KB) is False  # analyst-level, must NOT leak through
    assert has_permission(user, Permission.APPROVE_KB) is False
    assert has_permission(user, Permission.ADMIN) is False


def test_missing_role_field_defaults_to_legacy_user_mapping():
    # No "role" key at all -> has_permission's own default is "user", the
    # deliberate legacy -> analyst mapping, distinct from an unknown role.
    assert has_permission({}, Permission.CREATE_KB) is True


def test_legacy_user_role_still_maps_to_analyst():
    user = {"role": "user"}
    assert has_permission(user, Permission.CREATE_KB) is True
    assert has_permission(user, Permission.APPROVE_KB) is False
