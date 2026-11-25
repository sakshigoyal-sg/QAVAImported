# CI pipeline proposal (OPS-020)

**Status: enabled 2026-11-22 (G1-4).** `.gitlab-ci.yml` now carries this pipeline, updated to
a `python:3.12-slim` image (the proposal below originally targeted 3.9; CLAUDE.md moved the runtime
floor to 3.10/3.12 on 2026-11-13, VAPT-028/OPS-023, since 3.9 is end-of-life and no longer installs
`requirements.txt`). The YAML below is kept for reference/history; the live file is `.gitlab-ci.yml`
at the repo root. **Correction (2026-11-23):** this pipeline alone is G1-4 only — it does not by
itself satisfy G2-5's broader ask (formal release approvals, environment promotion, change records,
rollback, deployment evidence), which an earlier pass over-labeled as closed here. G2-5 is addressed
separately in `docs/operations/release-governance.md`, built on top of this CI pipeline.

## What it runs and why

| Stage | Job | What | Why this one |
|---|---|---|---|
| lint | `lint` | `python -m py_compile` over every tracked `.py` file, plus a `ruff`/`flake8` pass if the owner adds one later | Catches a syntax error or an obviously broken import before it reaches `develop`, in under a minute |
| test | `test` | `pytest tests/` — **not** the full `./dev/verify.py** gate | CLAUDE.md's own default is targeted tests locally; CI's job is to catch what a human skipped, not to duplicate the pre-merge gate. Keeping it to `pytest` (no `tests/sample_run.py`, no live/ suite) keeps CI fast and avoids needing real provider keys or a live Fusion pod in the runner |
| security | `pip-audit` | `pip-audit -r requirements.txt` | requirements.txt already documents a manual `pip-audit` pass (2026-11-05) and says to re-run it "after any future Python version bump" — CI is exactly where that stops being a thing someone has to remember |

Three stages, three jobs, nothing fancier. No deploy stage — this proposal is scoped to catching
regressions before a merge, not to automating any release step (that's OPS-019, a separate,
larger decision).

## Why `pytest tests/`, not `./dev/verify.py`

`./dev/verify.py` also runs `tests/sample_run.py`, which exercises real job flows against the
portal — slower, and in a CI runner with no `.env`, no LLM provider keys and no Fusion pod it would
either need a large matrix of secrets configured in GitLab or fail every single run. A CI gate
that's red by default gets ignored or disabled within a week. `pytest tests/` alone already skips
`tests/live/*` without Fusion env vars (same self-skip behavior CLAUDE.md documents for local runs)
and does not need provider keys, since the test suite mocks LLM calls.

## Runner requirements

- Python 3.9 (pin exactly — CLAUDE.md requires `Optional[X]`/`Union[X, Y]` syntax, not `X | None`,
  specifically because the app targets 3.9; a runner on a newer Python could mask a compatibility
  bug that would break production).
- `pip install -r requirements.txt` — no system packages beyond what `requirements.txt` already
  needs (no browser binaries: the Playwright-backed Automation Studio tests that need a real
  browser are already structured to skip without one, same as `tests/live/`).
- No secrets required for the `test` or `lint` stages. `pip-audit` needs outbound network access
  to PyPI's advisory database only — no project secrets.

## Caching

`pip` dependencies keyed on `requirements.txt`'s hash, so a run that doesn't touch dependencies
reuses the cache instead of re-downloading ~150 packages every time.

## The YAML

```yaml
# .gitlab-ci.yml — copy this file in to enable CI (OPS-020 proposal; not enabled on its own).
# Targets Python 3.9 to match the app (CLAUDE.md: Optional[X]/Union[X, Y], never X | None).

stages:
  - lint
  - test
  - security

default:
  image: python:3.9-slim
  cache:
    key:
      files:
        - requirements.txt
    paths:
      - .cache/pip
  before_script:
    - python -V
    - pip install --cache-dir .cache/pip -r requirements.txt

lint:
  stage: lint
  script:
    - python -m compileall -q app.py core agent orchestration plugins validation generators scripts
    # Optional, once the owner picks a formatter/linter config:
    # - pip install --cache-dir .cache/pip ruff
    # - ruff check .

test:
  stage: test
  script:
    # Targeted, not ./dev/verify.py — see "Why pytest tests/, not ./dev/verify.py" above.
    # tests/live/* self-skip without Fusion env vars, same as a local run.
    - pytest tests/ -q
  artifacts:
    when: always
    reports:
      junit: report.xml
    expire_in: 7 days

pip-audit:
  stage: security
  allow_failure: true   # advisory, not a merge blocker, until the owner wants it enforced
  script:
    - pip install --cache-dir .cache/pip pip-audit
    - pip-audit -r requirements.txt
```

## What this does *not* do (by design, matching the brief)

- Does not deploy anything, touch `main`, or run on a schedule.
- Does not require any `develop`→`main` branch-protection change beyond what CLAUDE.md already
  documents (`.claude/settings.json` hooks already block a direct push to `main` locally; a GitLab
  branch-protection rule enforcing the same server-side is a separate, infrastructure-level decision
  for the owner, not part of this proposal).
- Does not run `tests/sample_run.py`, any `tests/live/*` test, or `fusion_test_studio/`'s own test
  suite (a separate standalone app on its own port — see CLAUDE.md's Fusion Test Studio section).
- `pip-audit` is `allow_failure: true` so a new advisory on an existing pinned dependency does not
  block every merge the day it's published; the owner can flip that once comfortable with the noise
  level.

## Turning it on

1. Review the YAML above (or adjust it) and commit it as `.gitlab-ci.yml`.
2. Confirm the GitLab project has at least one shared or project runner available for
   `python:3.9-slim` jobs (GitLab.com's shared runners cover this out of the box).
3. Optionally flip `pip-audit`'s `allow_failure` to `false` once the first few runs are clean.
4. Optionally add GitLab branch-protection on `main` requiring the `test` job to pass before merge
   (Settings → Repository → Protected branches → merge checks), which turns this from "visible" into
   "enforced."
