---
name: test-engineering
description: Use when designing or reviewing tests and automation: Playwright specs, API and contract tests, test-impact selection, flaky-test handling, golden datasets for AI evaluation, test data, k6/Locust performance tests. Separates QAVA's own Python tests from customer-facing automation.
---

Sources read 2026-12-01; gaps at the end. Which tests to run for a change: `test-selection`. Reviewer: `qa-automation-reviewer`.

## Two automation stacks (do not mix)
- QAVA's own tests: Python pytest under `tests/` (some Playwright UI checks in `tests/playwright/`, a TypeScript helper exists there; verify before adding JS tooling).
- Customer automation: Automation Studio flows and the recorder; rules in `docs/reference/automation-studio-rules.md`.

## Playwright (official docs)
- Test user-visible behaviour, isolated tests, prefer `getByRole`, web-first assertions (`await expect(...)`), stub third parties with `page.route()`, traces on first retry. https://playwright.dev/docs/best-practices
- Retries off by default; report "flaky" (passed on retry) separately from "failed". https://playwright.dev/docs/test-retries
- Auth once via `storageState`, one account per worker if tests mutate state, state files are credentials (gitignore them, test accounts only).

## Contract and pyramid
Consumer-generated contracts replayed against the provider; pin only what consumers use; keep E2E to a few key journeys and push duplicates down. https://docs.pact.io/getting_started/how_pact_works ; https://martinfowler.com/articles/practical-test-pyramid.html. QAVA's `tests/test_api_authz_matrix.py` is the existing route contract.

## Test selection
- Facebook: a model of P(test catches regression) ran about a third of the tests affected by a change and caught more than 99.9% of regressions (needs history QAVA does not collect). https://engineering.fb.com/2018/11/21/developer-tools/predictive-test-selection/
- Microsoft TIA: impacted + previously failing + new tests, run everything for unknown file types, periodic full runs, validate by comparing impacted vs all. `dev/select_tests.py` follows this: unknown means widen.

## Flaky tests
Quarantine in a separate suite (a cap is optional); never bare sleeps (poll); inject the clock; stub randomness; doubles for remote services plus periodic contract checks. https://martinfowler.com/articles/nonDeterminism.html

## Golden datasets (AI evaluation)
Seed from real inputs kept in files and pin the generating model apart from the system under test (both on the cited Promptfoo page: https://www.promptfoo.dev/docs/configuration/datasets/). General practice, NOT on that page: review generated extras before merging; hold out a test set; store reference answers/contexts (needed for context precision).

## Performance
k6: thresholds encode SLOs and fail CI (non-zero exit); test types smoke, average, stress, spike, soak (see the k6 test-types page; not on the thresholds page). Locust: weighted tasks, `name=` to group dynamic URLs, `catch_response=True` to validate bodies. https://grafana.com/docs/k6/latest/using-k6/thresholds/ ; https://docs.locust.io/en/stable/writing-a-locustfile.html

UNREAD: risk-based testing standards, Pact can-i-deploy, pytest flaky guidance (404), test-data governance and golden-set versioning (no primary source found), Google's flaky post body.
