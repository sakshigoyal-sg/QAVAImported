import { Page } from '@playwright/test';

// Mirrors tests/test_automation_studio_ui.py's approach: log in through the
// real UI once, since these are dev-only smoke tests exercising the actual
// login flow is more representative than injecting a token. Credentials are
// the repo's own committed local-dev defaults (core/seed_accounts.py), never
// secrets — see that file's own comments for the production behavior.
export async function login(page: Page, email = 'shailesh.goyal@infobeans.com', password = 'AHFr0cks!!') {
  await page.goto('/app');
  await page.fill('input[type=email]', email);
  await page.fill('input[type=password]', password);
  await page.click('#auth-login-btn');
  await page.waitForSelector('#page-testgen, .nav-item.active', { timeout: 20_000 });
}

export async function openAutomationStudio(page: Page, projectId: number) {
  await page.evaluate(() => { navigateTo('automation-studio'); stInit(); });
  await page.waitForTimeout(400);
  await page.evaluate((pid) => stSetProject(String(pid)), projectId);
  await page.waitForSelector('#st-body h1, #st-body .st-empty', { timeout: 20_000 });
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
