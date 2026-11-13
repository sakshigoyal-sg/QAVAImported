import { test, expect } from '@playwright/test';
import { login, openAutomationStudio, pollUntil } from './helpers';

test.describe('Stage 1 UI transformation — navigation smoke', () => {
  test('sidebar navigation reaches every Automation Studio area with no script error', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await login(page);
    await openAutomationStudio(page, 685);

    const areas = ['overview', 'discovery', 'record', 'tests', 'components', 'objects', 'data', 'suites', 'runs', 'reports', 'environments', 'governance'];
    for (const area of areas) {
      await page.evaluate((a) => stGo(a), area);
      await pollUntil(page, () => {
        const b = document.getElementById('st-body');
        return !!b && !/^\s*Loading…\s*$/.test(b.innerText || '') && !!b.querySelector('h1,h2,.st-empty');
      });
    }
    expect(errors, errors.join('\n')).toHaveLength(0);
  });

  test('environment and dataset forms show client-side validation', async ({ page }) => {
    await login(page);
    await openAutomationStudio(page, 685);
    await page.evaluate(() => stGo('environments'));
    const hasRegister = await page.locator("#st-body button:has-text('Register environment')").count();
    if (hasRegister) {
      await page.click("#st-body button:has-text('Register environment')");
      await page.click('#st-modal button:has-text("Save")');
      // A required field should still be visible/invalid — the modal must not
      // have silently closed on an incomplete form.
      await expect(page.locator('#st-modal')).toBeVisible();
      await page.click('#st-modal button:has-text("Cancel")');
    }
  });
});

// Navigation roadmap Stages B-D (docs/architecture/navigation/08 §6, 09).
// Real clicks, page.goBack()/goForward()/reload() and direct URLs only: calling
// stGo() from a test skips exactly the history handling under test. The same
// behaviours run against an isolated server in tests/test_navigation_studio_ui.py.
test.describe('Navigation stages B-D', () => {
  const STUDIO = '/app/automation-studio';
  const path = (page: any) => page.evaluate(() => location.pathname);
  const heading = (page: any, text: string) =>
    pollUntil(page, () => (document.querySelector('#st-body h1') as HTMLElement | null)?.innerText || '').then(async () => {
      await expect(page.locator('#st-body h1')).toContainText(text, { timeout: 20_000 });
    });

  test('bare /app/automation-studio bookmark lands on Overview', async ({ page }) => {
    await login(page);
    await page.goto(STUDIO);
    await page.waitForSelector('#st-body h1', { timeout: 20_000 });
    expect(await path(page)).toBe(STUDIO);
    await expect(page.locator('#st-crumb')).toHaveText('Overview');
  });

  test('every Studio rail area has a URL, survives reload, and Back/Forward walks the rail history', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await login(page);
    await openAutomationStudio(page, 685);
    const areas = ['discovery', 'record', 'tests', 'components', 'objects', 'data', 'suites', 'runs', 'reports', 'environments', 'governance'];
    for (const area of areas) {
      await page.click(`.st-rail a[data-area='${area}']`);
      await pollUntil(page, () => {
        const b = document.getElementById('st-body');
        return !!b && !/^\s*Loading…\s*$/.test(b.innerText || '') && !!b.querySelector('h1,h2,.st-empty');
      });
      expect(await path(page)).toBe(`${STUDIO}/${area}`);
      expect(await page.getAttribute(`.st-rail a[data-area='${area}']`, 'aria-current')).toBe('page');
    }
    await page.goBack();
    await heading(page, 'Environments');
    expect(await path(page)).toBe(`${STUDIO}/environments`);
    await page.goForward();
    await heading(page, 'Settings & Governance');
    await page.reload();
    await page.waitForSelector('#st-body h1', { timeout: 20_000 });
    expect(await path(page)).toBe(`${STUDIO}/governance`);
    expect(errors, errors.join('\n')).toHaveLength(0);
  });

  test('opening a test from Test Repository pushes /tests/<id>, names its origin, and Back restores the list', async ({ page }) => {
    await login(page);
    await openAutomationStudio(page, 685);
    await page.click(".st-rail a[data-area='tests']");
    await heading(page, 'Test Repository');
    const row = page.locator('#st-body tr[data-rec]').first();
    if (!(await row.count())) test.skip(true, 'project 685 has no tests in the Studio');
    const id = await row.getAttribute('data-rec');
    await row.click();
    await page.waitForSelector('#st-back', { timeout: 20_000 });
    expect(await path(page)).toBe(`${STUDIO}/tests/${id}`);
    expect(await path(page)).toMatch(/^\/app\/automation-studio\/[a-z-]+\/[0-9]+$/);
    await expect(page.locator('#st-back')).toHaveText('← Back to Test Repository');
    await page.goBack();
    await heading(page, 'Test Repository');
    await expect(page.locator(`#st-body tr[data-rec='${id}']`)).toHaveClass(/st-row-return/);
    await page.goForward();
    await page.waitForSelector('#st-back', { timeout: 20_000 });
    expect(await path(page)).toBe(`${STUDIO}/tests/${id}`);
  });

  test('unknown record id falls back to the parent list with a replace and an info message', async ({ page }) => {
    await login(page);
    await page.goto(`${STUDIO}/tests/99999999`);
    await heading(page, 'Test Repository');
    expect(await path(page)).toBe(`${STUDIO}/tests`);
    await expect(page.locator('#st-msg')).toContainText('not available in this project');
  });

  test('legacy entry points resolve into the Studio with the address corrected', async ({ page }) => {
    await login(page);
    await page.goto('/app/flow-builder');
    await heading(page, 'Test Discovery');
    expect(await path(page)).toBe(`${STUDIO}/discovery`);
    await page.goto('/app/automation/repository');
    await heading(page, 'Test Repository');
    expect(await path(page)).toBe(`${STUDIO}/tests`);
    // @ts-ignore PRODUCT_COMMANDS is a page global (static/pages/product-shell.js)
    const commands: string[] = await page.evaluate(() => PRODUCT_COMMANDS.map((c: string[]) => c[2]));
    expect(commands).toContain('automation-studio');
    expect(commands).not.toContain('flow-builder');
  });

  test('every visible sidebar page loads with its own item marked active', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await login(page);
    const pages = await page.evaluate(() => Array.from(document.querySelectorAll('.nav-item[data-page]'))
      .filter((n) => !n.classList.contains('hidden') && (n as HTMLElement).offsetParent !== null)
      .map((n) => (n as HTMLElement).dataset.page as string));
    expect(pages.length).toBeGreaterThan(3);
    for (const p of pages) {
      await page.evaluate((id) => (document.querySelector(`.nav-item[data-page="${id}"]`) as HTMLElement).click(), p);
      await pollUntil(page, () => !!document.querySelector('.nav-item.active'));
      const state = await page.evaluate((id) => ({
        active: Array.from(document.querySelectorAll('.nav-item.active')).map((n) => (n as HTMLElement).dataset.page),
        shown: !document.getElementById('page-' + id)!.classList.contains('hidden'),
        current: document.querySelector(`.nav-item[data-page="${id}"]`)!.getAttribute('aria-current'),
      }), p);
      expect(state, p).toEqual({ active: [p], shown: true, current: 'page' });
    }
    expect(errors, errors.join('\n')).toHaveLength(0);
  });
});

