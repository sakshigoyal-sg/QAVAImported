# Stage C — remediation recommendations

> These are **recommendations**, not changes. No code was modified. Each fix is paired with the regression
> test to add alongside it. Priorities follow `../10-deployment-gap-analysis-2026-11-10.md`. Apply only after
> your review and approval; every fix must land with its test (project rule).

## P1 — before any wider release
| Finding | Fix | Regression test |
|---|---|---|
| VAPT-001 | Deploy `develop` **with** `ENV=production` and all `*_PASSWORD` set; ops confirms prod env (PRE-009) | existing `test_security_review_fixes.py` (4) — keep green; add a prod-config boot assertion |
| VAPT-002/003 | Ship `develop` (already fixed) | existing `test_portal_output_xss.py` (13) |
| VAPT-004 remainder | Product decision on demo-account powers, then gate KB approve/reject/delete, KG reindex, mesh dispatch, FSCR connection to the decided role | extend `test_api_authz_matrix.py` to assert the decided matrix |
| VAPT-005 | `resolve_scope(user, project_id)` before `create_chat_session` | upload with foreign id → 404; no session carries it |
| VAPT-006 | Route the 3 KB helpers through `kb_scoped_queries` with the verified project | same-named A/B rows never cross; quarantined excluded |
| VAPT-009 | Key test-data catalogue by project/org id; derive `client_name` from the verified project | two customers, same name, cannot cross |

## P2 — soon after
| Finding | Fix | Regression test |
|---|---|---|
| VAPT-007 | `check_zip_bomb` in `validate_upload` + every Office parser | each upload route → 422 on a safe bomb fixture |
| VAPT-008 | `effective_permission` = min(account, membership) in both `_project()` helpers | membership×account×action matrix asserts the minimum |
| VAPT-011 | Refuse copilot approve/deactivate on FSCR profiles; bound expiry ≤365d | owner approve on FSCR profile → 403/409 |
| VAPT-012 | super_admin-only platform ops; drop `MANAGE_INGESTION` from org_admin | org_admin → 403 on each route |
| VAPT-013 | `require_permission(CREATE_JOB)` on every LLM POST + project-create perm | viewer → 403 on each |
| VAPT-015 | `csv_safe` on both KG export sinks; single CSV helper | AST test: every CSV writer uses it; PoC as unit test |
| VAPT-016 | Progressive back-off; per-user revocation epoch; bind download tokens to session jti | all-sessions logout revokes both; lock follows back-off |
| VAPT-020 | Add the 3 config-platform routes to `_LLM_ROUTE_PATTERNS`; extend the matrix walker | `_is_llm_route` true for each; gate test |
| VAPT-022 | Non-prod CLI with empty cwd, minimal env, no settings/MCP, prompt on stdin | Popen kwargs assertion |
| VAPT-023 | Approver ≠ author; require IN_REVIEW; `allow_draft=False` for scheduled/suite | self-approval 409; scheduled DRAFT refused |
| VAPT-026 | `validate_outbound_url` on Studio base_url + allowed_hosts; pinned resolution | internal URL → 422; check_env makes no request |
| VAPT-017/028 | `/health` status-only; plan Python-runtime upgrade + dependency re-pin | `/health` returns only status; CI pip-audit gate |

## P3 / P4
VAPT-018, 019, 021, 024, 025, 027, 029, 030, 031, 032, 034, 035, 037, 042 and the Informational set — see the
tracker's "Fix summary" column; each is small and self-contained. VAPT-042 (FSCR path check skips backslash
paths) also unblocks the Windows test run.

## Sequencing note
Because deploying `develop` **introduces** VAPT-008/011/014/020/026/032/042 (code absent on `main`), pair the
`develop` deploy with at least the P1 set **and** the bucket-D P2 items (008, 011, 020, 026), or the net
security posture of the demo can regress on the Studio/config surface even as 001/002/003 close.
