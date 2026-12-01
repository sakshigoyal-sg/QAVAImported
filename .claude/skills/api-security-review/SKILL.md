---
name: api-security-review
description: Use to review QAVA HTTP API security: object-level and function-level authorisation, project scoping, mass assignment, rate and cost limits, SSRF, error exposure. Read-only code review against the OWASP API Top 10; active scanning only in local or test environments.
---

<!-- Adapted from OWASP/secure-agent-playbook plugins/code-security-skills/skills/api-security-review @65d4efd2cd0b (CC BY 4.0). Changes: scoped to QAVA's FastAPI app, active testing limited, tenant isolation added. See .claude/THIRD_PARTY_NOTICES.md -->

Baseline: `docs/reference/security-controls.md`, `tenant-scope.md`; the route allow-list and authz matrix in `tests/test_api_authz_matrix.py`.

| OWASP API risk | QAVA check |
|---|---|
| API1 object-level authorisation | Every `{project_id}`/`{job_id}`/record route resolves visibility (`resolve_scope`, `_assert_job_project_access`), not just login; owner is not enough once membership is revoked. |
| API2 authentication | JWT handling in `core/auth.py`, download tokens bound to one path, lockout, no token in URLs. |
| API3 property-level | Request bodies are Pydantic models (`_validated_body`); no `body: dict` passthrough; responses omit internal fields. |
| API4 resource consumption | LLM POSTs in `_LLM_ROUTE_PATTERNS`, request-guard body caps, cost and rate gate. |
| API5 function-level | Admin/platform routes use `require_super_admin()`; `viewer` is read-only (`_REQUIRE_CREATE_JOB`). |
| API6 business flows | Approvals need a second person; writes are not retried; exports are neutralised. |
| API7 SSRF | Outbound calls use `core/url_safety.py` pinned targets. |
| API8 misconfiguration | Security headers, CORS not credentialed, docs off in production, no `str(e)`. |
| API9 inventory | New routes appear in `docs/reference/api-routes-and-navigation.md` and the authz matrix. |
| API10 unsafe consumption | Webhook signatures, uploaded-file scanning, fenced model input. |

Process: list changed routes (grep decorators), check each row, report severity | file:line | evidence | impact | fix | certainty, keep low-certainty findings. Any active probing only against local or test instances with test data; never production.
