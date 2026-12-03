# Release governance (G2-5)

> Formalizes the CI pipeline from G1-4 (`docs/operations/ci-pipeline-proposal.md`, `.gitlab-ci.yml`)
> into the full controlled release process G2-5 asks for: approvals, environment promotion, change
> records, rollback, and deployment evidence. Written 2026-11-23. Process-only — no code changed to
> produce this document; the one genuine gap it surfaces (no separate staging environment) is
> disclosed, not silently assumed away.

## 1. What actually happens today (confirmed, not assumed)

Per `docs/security/production-deployment-gap.md` (2026-11-09): `oracleai.creatingwow.in` deploys
from `main` via a GitLab CI/CD pipeline **triggered automatically on push to `main`**. There is no
manual deploy step and no separate staging tier between `develop` and production — a merge to
`main` *is* the release.

This means the one real control point is **the merge to `main` itself**. Everything below is built
around making that single point a governed gate instead of an unreviewed push.

## 2. Environment promotion

```
develop  →  (PR + approval, this document)  →  main  →  (CI/CD, automatic)  →  production
```

- `develop` is where all work lands (CLAUDE.md's existing Branch Strategy). It is the de facto
  "dev" environment — anyone can push there, it runs CI (lint/test/pip-audit) but nothing is
  auto-deployed from it.
- `main` is production. The `.claude/settings.json` hook already blocks a direct push to `main` —
  the only way code reaches `main` is a pull/merge request from `develop`.
- **Known gap, stated not fixed**: there is no intermediate staging/UAT environment that mirrors
  production before a `main` merge goes live. `develop`'s own running instance (wherever the team
  points it) is the closest thing today. Standing up a real staging tier is an infrastructure
  decision (same bucket as G1-5/G1-7/G1-9/G3-1/G3-2/G3-4), not something this document can close
  by itself — flagged here rather than implied away.

## 3. Release approval

A merge of `develop` → `main` requires:

1. **A pull/merge request**, never a direct merge commit pushed locally — this is what makes the
   change reviewable and gives it a durable record (see §4).
2. **A second person's approval**, not the author's own. This repo already has the same rule in
   two other places for the same reason (a requester should not also be the one who signs off):
   Automation Studio's `STUDIO_ALLOW_SELF_APPROVAL` (flow-version approval) and the config-execution
   platform's `CONFIG_ALLOW_SELF_APPROVAL` (change-execution approval). Release approval follows the
   same principle even though, at today's team size, there is no code gate enforcing it (both of
   those *are* code-enforced; this is a process rule until/unless GitLab's own merge-request
   approval rules are configured to require it — a lightweight follow-up, not blocking this doc).
3. **A green pipeline** on the merge request (lint + test + pip-audit from `.gitlab-ci.yml`) before
   merge. `pip-audit` is currently `allow_failure: true` (advisory) — a finding doesn't block the
   merge by itself, but it must be visible to the approver, not silently ignored.

## 4. Change records

Every production release (every `main` merge) gets a change record consisting of:

- **The merge/pull request itself** — title, description of what changed and why, and the approval
  in step 2. This is the primary record; GitLab retains it indefinitely.
- **A `CHANGELOG.md` entry** (new, see template below) — a short, human-readable line per release,
  independent of GitLab's own history, so "what shipped and when" is answerable without digging
  through merge-request history or `git log`.

`CHANGELOG.md` template (create at repo root, one entry per `main` merge):

```markdown
# Changelog

## 2026-11-23 — <short description of what this release contains>
- Merge: `<main-merge-commit-sha>` (MR/PR: `<link>`)
- Pipeline: `<CI/CD pipeline URL or id>`
- Approved by: `<name>`
```

This repo does not yet have a `CHANGELOG.md` — creating one is a one-line addition at the next
`main` merge, not retroactive fabrication of history that wasn't recorded at the time.

## 5. Rollback procedure

Because CI/CD redeploys automatically on every push to `main`, rollback is **"push the previous
good state to `main` again"**, not a separate deploy-time switch:

1. Identify the last known-good commit on `main` (the change record from §4 names it).
2. `git revert <bad-merge-commit> --mainline 1` (never `git reset --hard` on a shared branch —
   this repo's own git-safety rules already forbid that) on a new branch off `main`.
3. Open a PR for the revert, same approval rule as §3 (a revert is still a production change).
4. Merging the revert PR triggers the same automatic CI/CD pipeline, which redeploys the
   reverted (previous) state. No separate rollback tooling exists or is needed — the deploy
   mechanism *is* the rollback mechanism, run in reverse.
5. `deploy/systemd/qava-portal.service` / `qava-studio-worker.service` (OPS-016,
   `Restart=always`) restart the application process after the redeploy completes — they supervise
   the running process, they do not themselves roll back code; step 4 is what changes the code.

**Known limitation, stated**: this rollback path assumes the previous commit's dependencies and
migrations are still compatible with the running database — there is no automated migration-
rollback step. `core/database.py::init_db()`'s schema steps are additive-only (`OPS-018`'s
`schema_migrations` ledger), which keeps this safe in practice today, but a future destructive
migration would need its own documented rollback, not just a code revert.

## 6. Deployment (production release) evidence

For every `main` merge, record (in the `CHANGELOG.md` entry from §4, or linked from it):

- The merge commit SHA and the MR/PR link.
- The CI/CD pipeline run's id/URL and its result (pass/fail per stage).
- Who approved it (§3).
- Timestamp of the merge (GitLab records this; the `CHANGELOG.md` entry mirrors it for quick
  scanning without opening GitLab).

This is intentionally lightweight — a table a person fills in at merge time, not a new system to
build. If the volume of releases later justifies automation (e.g., a CI job that appends to
`CHANGELOG.md` automatically from the MR title), that's a natural follow-up once the manual process
has run long enough to show it's worth automating.

## 7. What this document does not do

- It does not add a staging environment (§2's stated gap) or a merge-request-approval *enforcement*
  rule in GitLab itself (§3) — both are real, named follow-ups, not silently closed.
- It does not change `.gitlab-ci.yml` or any code — this is the formalized process G2-5 asks for,
  built on the CI/CD mechanism that already exists (G1-4) and the deployment behavior already
  confirmed live (`production-deployment-gap.md`).
