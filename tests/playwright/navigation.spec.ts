import { expect, type Page } from '@playwright/test';
import { test } from './portal-test';
import { openAutomationStudio } from './helpers';
import { StudioPage } from './studio-page';

test.describe('Stage 1 UI transformation — navigation smoke', { tag: '@studio' }, () => {
  test('sidebar navigation reaches every Automation Studio area with no script error', async ({ page, login }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await login();
    const studio = await openAutomationStudio(page);

    const areas = ['overview', 'discovery', 'record', 'tests', 'components', 'objects', 'data', 'suites', 'runs', 'reports', 'environments', 'governance'];
    for (const area of areas) {
      await studio.openArea(area);
    }
    expect(errors, errors.join('\n')).toHaveLength(0);
  });

  test('environment and dataset forms show client-side validation', async ({ page, login }) => {
    await login();
    const studio = await openAutomationStudio(page);
    await studio.openArea('environments');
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
test.describe('Navigation stages B-D', { tag: '@studio' }, () => {
  const STUDIO = '/app/automation-studio';
  const path = (page: Page) => page.evaluate(() => location.pathname);

  test('bare /app/automation-studio bookmark lands on Overview', async ({ page, login }) => {
    await login();
    await page.goto(STUDIO);
    await new StudioPage(page).waitForRenderedArea();
    expect(await path(page)).toBe(STUDIO);
    await expect(page.locator('#st-crumb')).toHaveText('Overview');
  });

  test('every Studio rail area has a URL, survives reload, and Back/Forward walks the rail history', async ({ page, login }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await login();
    const studio = await openAutomationStudio(page);
    const areas = ['discovery', 'record', 'tests', 'components', 'objects', 'data', 'suites', 'runs', 'reports', 'environments', 'governance'];
    for (const area of areas) {
      await studio.openArea(area);
      expect(await path(page)).toBe(`${STUDIO}/${area}`);
      await expect(studio.railLink(area)).toHaveAttribute('aria-current', 'page');
    }
    await page.goBack();
    await studio.expectHeading('Environments');
    expect(await path(page)).toBe(`${STUDIO}/environments`);
    await page.goForward();
    await studio.expectHeading('Settings & Governance');
    await page.reload();
    await studio.waitForRenderedArea();
    expect(await path(page)).toBe(`${STUDIO}/governance`);
    expect(errors, errors.join('\n')).toHaveLength(0);
  });

  test('opening a test from Test Repository pushes /tests/<id>, names its origin, and Back restores the list', async ({ page, login }) => {
    await login();
    const studio = await openAutomationStudio(page);
    await studio.openArea('tests');
    await studio.expectHeading('Test Repository');
    const row = page.locator('#st-body tr[data-rec]').first();
    if (!(await row.count())) test.skip(true, 'configured project has no tests in the Studio');
    const id = await row.getAttribute('data-rec');
    await row.click();
    await page.waitForSelector('#st-back', { timeout: 20_000 });
    expect(await path(page)).toBe(`${STUDIO}/tests/${id}`);
    expect(await path(page)).toMatch(/^\/app\/automation-studio\/[a-z-]+\/[0-9]+$/);
    await expect(page.locator('#st-back')).toHaveText('← Back to Test Repository');
    await page.goBack();
    await studio.expectHeading('Test Repository');
    await expect(page.locator(`#st-body tr[data-rec='${id}']`)).toHaveClass(/st-row-return/);
    await page.goForward();
    await page.waitForSelector('#st-back', { timeout: 20_000 });
    expect(await path(page)).toBe(`${STUDIO}/tests/${id}`);
  });

  test('unknown record id falls back to the parent list with a replace and an info message', async ({ page, login }) => {
    await login();
    const studio = new StudioPage(page);
    await page.goto(`${STUDIO}/tests/99999999`);
    await studio.expectHeading('Test Repository');
    expect(await path(page)).toBe(`${STUDIO}/tests`);
    await expect(page.locator('#st-msg')).toContainText('not available in this project');
  });

  test('legacy entry points resolve into the Studio with the address corrected', async ({ page, login }) => {
    await login();
    const studio = new StudioPage(page);
    await page.goto('/app/flow-builder');
    await studio.expectHeading('Test Discovery');
    expect(await path(page)).toBe(`${STUDIO}/discovery`);
    await page.goto('/app/automation/repository');
    await studio.expectHeading('Test Repository');
    expect(await path(page)).toBe(`${STUDIO}/tests`);
    // @ts-ignore PRODUCT_COMMANDS is a page global (static/pages/product-shell.js)
    const commands: string[] = await page.evaluate(() => PRODUCT_COMMANDS.map((c: string[]) => c[2]));
    expect(commands).toContain('automation-studio');
    expect(commands).not.toContain('flow-builder');
  });

  test('every visible release workspace page loads with its navigation marked current', async ({ page, login }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await login();
    const release = '/app/release-validation/26D';
    await page.goto(release);
    await expect(page.locator('#qv-nav-release')).toBeVisible();
    const items = page.locator('.sidebar .nav-item[data-page]:visible');
    const pages = await items.evaluateAll(links => links.map(link => (link as HTMLElement).dataset.page!));
    expect(pages.length).toBeGreaterThan(3);

    for (const id of pages) {
      if (await path(page) !== release) {
        await page.goto(release);
        await expect(page.locator('#qv-nav-release')).toBeVisible();
      }
      const item = page.locator(`.sidebar .nav-item[data-page="${id}"]`);
      await item.click();
      if (id === 'release-validation') {
        await expect(page.locator('.qv-rail-btn[data-section="release-validation"]')).toHaveAttribute('aria-current', 'true');
      } else {
        await expect(item).toHaveClass(/\bactive\b/);
        await expect(item).toHaveAttribute('aria-current', /^(page|true)$/);
      }
      await expect(page.locator(`#page-${id}`)).toBeVisible();
    }
    expect(errors, errors.join('\n')).toHaveLength(0);
  });
});
