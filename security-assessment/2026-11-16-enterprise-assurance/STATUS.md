# Status — paused 2026-11-17 by the owner ("stop here, rest later")

Engagement: the audit commissioned by `qava-enterprise-readiness/QAVA_Claude_Security_Compliance_Audit_Prompt.md`.
Repository at pause: `develop` @ `14f92781` (= `origin/main` tree). No application code was changed by this
engagement; every file here is documentation or evidence.

## Done

| Item | Where |
|---|---|
| Phase 0 record: no written authorisation exists; work limited to static review, isolated local tests and passive observation | `evidence/E-000-repo-state-and-deployment-identity.md` |
| Deployment identity evidence (live and demo serve `?v=20261027b`, not current `main`; CI config dead since 2026-10-08; `/api/docs` public on both hosts) with hashed captures | `evidence/E-000…`, `evidence/E-passive-*.txt` |
| Pass 1 review — Security Architect (complete, 9 sections, 10 ranked remediations; top 6 claims coordinator-verified) | `review/pass1-security-architect.md` |
| Pass 1 review — Web Application Architect (complete; 7 ranked remediations; starter route inventory) | `review/pass1-web-app-architect.md` |
| Coordinator verification of the Web App review's main finding: `core/config_platform/routes.py:567,578,600` start FSCR/LLM sessions (`cx.execute/reconcile/verify`) and the corresponding routes are not in `app.py::_LLM_ROUTE_PATTERNS` | confirmed by grep 2026-11-17 |

## Not done (resume from here)

1. Pass 1 reviews still outstanding: Cloud/Platform Architect (agent stopped twice on the spend limit — resume it, do not restart), Security Testing Lead, Privacy & Data Protection Lead, Accessibility & VPAT Lead. Run them **one at a time**.
2. Pass 2 cross-review, Pass 3 revised plan, Pass 4 gate challenge → `13-review-log.md`.
3. Deliverables `00`–`15` per prompt §13.
4. Remediation (prompt §11). Smallest safe items already identified, in priority order:
   - add the three config-platform routes to `_LLM_ROUTE_PATTERNS` and make `tests/test_api_authz_matrix.py::_reach` follow imported-module calls;
   - remove the committed default Postgres password fallback (5 files, SEC-003) with a hygiene test;
   - harden `decode_token` with `require: exp, sub, jti`;
   - `X-XSS-Protection: 0`, drop Google Fonts hosts from CSP, document `EVENT_TRUSTED_PROXIES` in `.env.example`;
   - prune `login_lockouts`; single production preflight; `users.is_active` + disable route; clear remaining `localStorage` keys on logout.
5. Owner questions that block Production-verified status: deployed SHA and working-tree hash from the server; env variable names in use; whether `ENV=production` is set; Postgres password rotation; Anthropic key revocation proof; decision on history purge (Package A) and retired Fernet key (Package B); who approves the four prose-only risk acceptances.

## Rules carried forward

Read-only until the Phase 0 gate is signed. `data/backups_cleanup/` must never be committed. Nothing may be
labelled Staging- or Production-verified until the deployed build is identified.
