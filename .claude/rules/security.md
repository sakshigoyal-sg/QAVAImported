---
paths:
  - "core/auth*.py"
  - "core/rbac.py"
  - "core/security_*.py"
  - "core/request_guard.py"
  - "core/url_safety.py"
  - "core/excel_safety.py"
  - "app.py"
---

Before changing auth, RBAC, uploads, outbound URLs, workbooks or any route, read `docs/reference/security-controls.md` and `docs/reference/privacy-data-governance.md`. Keep: routes authenticate; LLM POST routes join `_LLM_ROUTE_PATTERNS`; new public routes join the allow-list in `tests/test_api_authz_matrix.py`; outbound requests use `core/url_safety.py`; xlsx via `harden_workbook()`, CSV via `neutralize_text()`; no `str(e)` in responses. Tests: `tests/test_security_hardening.py`, `tests/test_api_authz_matrix.py`.
