import type { Page } from '@playwright/test';
import { StudioPage } from './studio-page';
import { requirePortalOrigin } from './portal-origin';

// Sign in through the real portal once per worker using a disposable account.
export async function signIn(page: Page, origin: string, email = process.env.QAVA_E2E_EMAIL, password = process.env.QAVA_E2E_PASSWORD) {
  if (!email || !password) {
    throw new Error('Set QAVA_E2E_EMAIL and QAVA_E2E_PASSWORD before running the Playwright tests.');
  }
  await page.goto('/app');
  requirePortalOrigin(page.url(), origin);
  await page.fill('input[type=email]', email);
  await page.fill('input[type=password]', password);
  await page.click('#auth-login-btn');
  await page.locator('#auth-overlay').waitFor({ state: 'hidden', timeout: 20_000 });
}

export function studioProjectId(value = process.env.QAVA_E2E_PROJECT_ID): number {
  const projectId = Number(value || '685');
  if (!Number.isSafeInteger(projectId) || projectId <= 0) {
    throw new Error('QAVA_E2E_PROJECT_ID and A11Y_PROJECT must be positive integer project IDs.');
  }
  return projectId;
}

export async function openAutomationStudio(page: Page, projectId = studioProjectId()) {
  const studio = new StudioPage(page);
  await studio.open(projectId);
  return studio;
}

// The app's strict CSP (script-src 'self' 'unsafe-inline', deliberately no
// 'unsafe-eval' — see CLAUDE.md's Security Controls) blocks the string-eval
// polling some Playwright/Chromium builds use internally for
// page.waitForFunction(). Plain page.evaluate(function) is unaffected (it
// doesn't compile a new top-level script from a string), so poll from the
// Node side instead of relying on waitForFunction.
export async function pollUntil<T>(page: Page, fn: () => T, opts: { timeout?: number; interval?: number } = {}): Promise<T> {
  const timeout = opts.timeout ?? 15_000;
  const interval = opts.interval ?? 150;
  const start = Date.now();
  // eslint-disable-next-line no-constant-condition
  while (true) {
    const value = await page.evaluate(fn);
    if (value) return value;
    if (Date.now() - start > timeout) throw new Error('pollUntil timed out waiting for a truthy value');
    await page.waitForTimeout(interval);
  }
}
