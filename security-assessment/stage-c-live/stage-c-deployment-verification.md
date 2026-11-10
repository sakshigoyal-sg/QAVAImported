# Stage C — deployment verification (run this FIRST)

> **NOT YET EXECUTED.** Before any finding is validated live, the executing team must identify what build the
> demo actually runs. Do **not** treat a failed exploit as proof a fix is deployed — it may be a different
> code path, a WAF, or a deployment difference. This step is authorised, minimal and passive.

## Why this matters
`main` (`34174ce`) and `develop` (`415a414`) differ by 41 commits / ~1,970 files. Many findings exist on only
one branch (see `../10-deployment-gap-analysis-2026-11-10.md`). A result on the demo is only interpretable once
the build is known.

## Steps
1. **SC-DV-01 — identify the build.** With an authorised session, retrieve the app's own API surface
   (`/openapi.json` if exposed) or any version indicator. Count operations and compare to the two known sets:
   `main` ≈ 211 operations; `develop` ≈ 366 (`../evidence/route-inventory-develop.csv`).
2. **SC-DV-02 — presence/absence probes.** Check a few **develop-only** markers (expect 404 on a `main`-like
   build, 200/401 on a `develop` build):
   - `/api/admin/platform-keys` (develop-only; retired `/auth/save-key` present ⇒ main-like)
   - any `/api/studio/projects/{id}/...` route (Automation Studio is develop-only)
   - any `/api/config-platform/...` route (config platform is develop-only)
3. **Record the verdict** in the table below and in `stage-c-test-coverage.csv` (SC-DV rows).

## Build verdict (fill)

| Signal | Observed | Implies |
|---|---|---|
| `/openapi.json` operation count | _pending_ | main≈211 / develop≈366 |
| `/auth/save-key` present? | _pending_ | present ⇒ main-like |
| `/api/admin/platform-keys` present? | _pending_ | present ⇒ develop-like |
| Studio / config-platform routes present? | _pending_ | present ⇒ develop |
| **Overall deployed build** | **UNKNOWN until run** | — |

## Mapping results back to findings
For each existing finding, classify with the required labels: *Confirmed on deployed demo* / *Not reproducible
on deployed demo* / *Fixed and verified on deployed demo* / *Still present on deployed demo* / *Deployment
version unverified* / *Not tested* / *Blocked*. A "not reproducible" result **must** also carry the build
verdict so it is not misread as a fix. Cross-reference every row to the local baseline in
`../10-deployment-gap-analysis-2026-11-10.md`.
