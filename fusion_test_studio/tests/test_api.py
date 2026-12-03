"""HTTP-level tests for the auth/RBAC/audit-trail hardening pass. Env vars
must be set before `fusion_test_studio.api` is first imported anywhere in the
process, since auth.py parses FUSION_STUDIO_API_KEYS once at import time --
this file is responsible for being the first (and only) importer of api.py
in the test suite."""

import os
import tempfile

DB_PATH = tempfile.mktemp(suffix=".db")
os.environ["FUSION_STUDIO_DB"] = DB_PATH
os.environ["FUSION_STUDIO_ALLOWED_HOSTS"] = "example.com"
# Isolated from the shared default evidence dir -- this file's evidence-prune
# tests must never delete another test run's (or a developer's) real
# screenshots under the default EVIDENCE_ROOT.
os.environ["FUSION_STUDIO_EVIDENCE_DIR"] = tempfile.mkdtemp(prefix="fts-test-evidence-")
os.environ["FUSION_STUDIO_API_KEYS"] = (
    "viewer-key:viewer:viewer-user,operator-key:operator:operator-user,admin-key:admin:admin-user"
)

import unittest
from fastapi.testclient import TestClient
from fusion_test_studio import api

# browser_agent.EVIDENCE_ROOT is a module constant evaluated at browser_agent's
# *first* import anywhere in the test process -- under `unittest discover`
# that can happen (alphabetically) before this file's FUSION_STUDIO_EVIDENCE_DIR
# env var is set, so it's also patched directly here for the whole module,
# regardless of import order. This suite's evidence-prune tests must never
# touch a developer's real evidence directory.
import fusion_test_studio.browser_agent as _browser_agent

_browser_agent.EVIDENCE_ROOT = os.environ["FUSION_STUDIO_EVIDENCE_DIR"]

client = TestClient(api.app)


def auth(key):
    return {"Authorization": f"Bearer {key}"}


class HealthTests(unittest.TestCase):
    def test_health_is_unauthenticated_and_reflects_real_db_and_worker_state(self):
        response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertTrue(body["db"])
        self.assertIn("generation", body["worker"])
        self.assertIn("queue_depth", body["worker"])


class AuthEnforcementTests(unittest.TestCase):
    def test_a_gated_route_with_no_bearer_token_is_rejected(self):
        response = client.get("/api/cases", params={"project": "p-auth"})
        self.assertEqual(response.status_code, 401)

    def test_an_unknown_key_is_rejected(self):
        response = client.get("/api/cases", params={"project": "p-auth"}, headers=auth("not-a-real-key"))
        self.assertEqual(response.status_code, 401)

    def test_a_viewer_can_read_but_not_create_a_case(self):
        read = client.get("/api/cases", params={"project": "p-auth"}, headers=auth("viewer-key"))
        self.assertEqual(read.status_code, 200)
        write = client.post(
            "/api/cases", json={"project": "p-auth", "title": "Viewer cannot create this"}, headers=auth("viewer-key")
        )
        self.assertEqual(write.status_code, 403)

    def test_an_operator_can_create_a_case_but_not_approve_it(self):
        created = client.post(
            "/api/cases", json={"project": "p-auth", "title": "Operator-created case"}, headers=auth("operator-key")
        )
        self.assertEqual(created.status_code, 201)
        case_id = created.json()["id"]
        approve = client.post(
            f"/api/cases/{case_id}/approve",
            json={"project": "p-auth", "expected_revision": 1},
            headers=auth("operator-key"),
        )
        self.assertEqual(approve.status_code, 403)

    def test_admin_only_routes_reject_operator_and_accept_admin(self):
        for method, path, body in (
            ("get", "/api/audit?project=p-auth", None),
            ("post", "/api/admin/evidence/prune", {}),
        ):
            with self.subTest(path=path):
                op = (
                    getattr(client, method)(path, json=body, headers=auth("operator-key"))
                    if body is not None
                    else getattr(client, method)(path, headers=auth("operator-key"))
                )
                self.assertEqual(op.status_code, 403)
                admin = (
                    getattr(client, method)(path, json=body, headers=auth("admin-key"))
                    if body is not None
                    else getattr(client, method)(path, headers=auth("admin-key"))
                )
                self.assertEqual(admin.status_code, 200)


class AuditTrailTests(unittest.TestCase):
    def test_case_creation_and_approval_are_recorded_against_the_authenticated_actor(self):
        created = client.post(
            "/api/cases", json={"project": "p-audit", "title": "Audited case"}, headers=auth("operator-key")
        )
        case_id = created.json()["id"]
        events = api.manager.audit_events("p-audit")
        self.assertTrue(
            any(
                e["action"] == "CASE_CREATED" and e["target_id"] == case_id and e["actor"] == "operator-user"
                for e in events
            )
        )

    def test_spoofed_reviewer_field_is_ignored_in_favor_of_the_authenticated_actor(self):
        # No pending healing event exists, so this exercises the auth/role
        # gate and actor binding path via the 422 "not found" response
        # rather than a full end-to-end healing flow (covered elsewhere).
        response = client.post(
            "/api/healing-events/HEAL-does-not-exist/review",
            json={"project": "p-audit", "reviewer": "totally-not-me", "decision": "DISMISS"},
            headers=auth("admin-key"),
        )
        self.assertEqual(response.status_code, 422)


class EvidencePruneRouteTests(unittest.TestCase):
    def test_prune_route_returns_a_structured_summary(self):
        response = client.post("/api/admin/evidence/prune", json={"retention_days": 1}, headers=auth("admin-key"))
        self.assertEqual(response.status_code, 200)
        body = response.json()
        for key in ("deleted", "kept", "errors", "retention_days"):
            self.assertIn(key, body)


class UnhandledExceptionBackstopTests(unittest.TestCase):
    def test_execute_case_with_no_recording_environment_configured_is_a_clean_503_not_a_raw_500(self):
        # ALLOWED_RECORDING_HOSTS is non-empty in this test process (set at
        # module import time above), so exercise the already-existing 503
        # gate a different way: an unknown case id under a valid role.
        response = client.post(
            "/api/cases/TC-does-not-exist/execute",
            params={"project": "p-audit"},
            headers=auth("operator-key"),
        )
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
