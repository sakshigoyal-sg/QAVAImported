# Stage C — live-assessment execution pack

**Status: TEMPLATE / NOT YET EXECUTED.** These files are a methodology and evidence framework for an
**authorised security team or the empanelled CERT-In partner** to run the live, authenticated assessment of
the demo environment. They were prepared by local analysis only.

- **No live testing has been performed.** Every check in `stage-c-test-coverage.csv` is `NOT TESTED`.
- The AI assistant that drafted this pack **did not** contact `demo.oracleai.creatingwow.in`, did not log in,
  and did not use any credentials.
- Baseline inputs (do not overwrite): `../02-detailed-vapt-report.md`, `../06-remediation-tracker.csv`,
  `../09-local-reverification-2026-11-10.md`, `../10-deployment-gap-analysis-2026-11-10.md`.

## Files

| File | Purpose |
|---|---|
| `stage-c-executive-summary.md` | Wrapper + final tallies (to be filled after execution) |
| `stage-c-live-vapt-report.md` | Per-finding live validation protocol (objective, prereqs, expected behaviour, evidence, pass/fail) |
| `stage-c-role-access-matrix.md` | Role × action matrix to complete per role |
| `stage-c-api-security-report.md` | API-layer protocol (authz, IDOR, scoping, methods, errors) |
| `stage-c-ai-security-report.md` | AI/LLM protocol (prompt injection, retrieval leakage, output handling) |
| `stage-c-test-coverage.csv` | Master checklist, one row per check, Result column |
| `stage-c-evidence-index.md` | Index of captured evidence (redacted) |
| `stage-c-remediation-recommendations.md` | Fix + regression-test recommendations |
| `stage-c-deployment-verification.md` | How to identify the deployed build safely first |

## Operating rules (carried from the authorisation)

Scope is **only** `https://demo.oracleai.creatingwow.in/`. Production and all other hosts are out of scope.
Non-destructive only; synthetic data only; conservative rates; stop-and-mark-BLOCKED if a shared-data side
effect is possible. Credentials: environment variables / approved secret store only — never in these files,
screenshots or evidence. A test that was not run is never `PASS`.
