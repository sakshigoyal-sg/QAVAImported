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

## QAVA reality (verified 2026-12-02)
- QAVA's own Playwright harness (`tests/playwright/`, TypeScript, `@playwright/test` 1.55.1, not part of `dev/verify.py`) is a dev-only smoke suite against a running server: it logs in through the real UI (`helpers.ts::login`, credentials from `QAVA_E2E_EMAIL`/`QAVA_E2E_PASSWORD`), does not use `storageState`, retries are 0, and `pollUntil` replaces `waitForFunction` because the strict CSP forbids `unsafe-eval`. The Python UI tests are `tests/test_automation_studio_ui.py`, `tests/test_navigation_studio_ui.py`.
- The customer-facing product automation is `core/automation_studio/` (`playwright_driver.py`, `locators.py`, `adapters.py`). Locator order is scored (`test_id`, `role`, `label`, `attribute` above `text`, `css`, `xpath`), a candidate is used only if it resolves to exactly one visible element, dynamic ids are rejected (`DYNAMIC_ID_RE`). The Oracle Fusion adapter prefers `data-oj-subid`/`data-afr-fid`, waits for ADF busy indicators, and its playback, sign-in, LOV and scheduled-process capabilities are labelled `AWAITING_LIVE_VALIDATION`: say so rather than claiming Fusion playback works.
- Advice above that QAVA's own suite does not yet follow (storageState, traces on retry, `getByRole`-first) is a recommendation, not current practice.

## Three browser stacks (do not conflate; clarified from Codex T-015 feedback)
1. **Portal TypeScript smoke harness**: `tests/playwright/*.spec.ts`, manual, needs a running server, not in `dev/verify.py`.
2. **Python browser fixtures**: pytest tests that drive a browser or the app (`tests/test_automation_studio_ui.py`, `tests/test_navigation_studio_ui.py`); these run in the Python suite.
3. **Product runtime execution and recorder**: `core/automation_studio/` (`playwright_driver.py`, `engine.py`) and `fusion_test_studio/`; this is customer-facing automation, tested by its own pytest files, not a test harness for QAVA's UI.
When a change touches one, name which stack covers it and which stacks do not.

## Playwright framework direction (from the measured baseline)
`docs/engineering/framework-architecture-baseline.md` (Playwright assessment): the TypeScript suite has 7 spec files and 16 tests, shared `login` and Studio navigation helpers, no page-object layer, a mix of CSS selectors, direct portal-global calls and UI actions, zero retries, and no OMBP-based grouping. Direction: reuse the existing helpers first; introduce page or business-process objects only after two supported journeys need the same actions; move selectors to accessible roles and readiness assertions only where the page exposes a stable role and state; keep the Node smoke suite separate from Redwood execution (the Python runtime and Fusion Test Studio own that).

## Browser tests that type credentials (demonstrated gap, `tests/playwright/`, fixed in `d8adc08b`)
- Credential use is opt-in by origin: default is loopback only; a non-loopback target needs an explicit `QAVA_E2E_ALLOW_REMOTE=1`.
- Check the origin the page actually landed on (`requirePortalOrigin(page.url(), origin)`) before entering credentials, not the URL you navigated to: a redirect to another host must stop the run before the password is typed.
- Test the guard itself (allowed, remote without opt-in, redirected origin), without a live server.
