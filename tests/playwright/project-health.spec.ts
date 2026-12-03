import { expect } from '@playwright/test';
import { test } from './portal-test';
import { studioProjectId } from './helpers';

test('Project Health ignores late responses and supports keyboard suite navigation', async ({ page, login }) => {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));

  let releaseOld!: () => void;
  const oldMayFinish = new Promise<void>(resolve => { releaseOld = resolve; });
  let oldRequested!: () => void;
  const oldHasStarted = new Promise<void>(resolve => { oldRequested = resolve; });

  await page.route(/\/api\/copilot\/projects\/9900[12]\/test-cases\?limit=0$/, async route => {
    await route.fulfill({ json: { total: 1, aggregate: { passed: 1 } } });
  });
  await page.route(/\/api\/copilot\/projects\/9900[12]\/integration-status$/, async route => {
    await route.fulfill({ json: { total: 1, passing: 1 } });
  });
  await page.route(/\/api\/copilot\/projects\/9900[12]\/automation-suites$/, async route => {
    const old = route.request().url().includes('/99001/');
    if (old) {
      oldRequested();
      await oldMayFinish;
    }
    await route.fulfill({ json: [{ id: 341, name: old ? 'Old suite' : 'New suite' }] });
  });
  await login();
  await page.evaluate(async projectId => {
    const app = window as any;
    app.navigateTo('projects');
    await app.pdOpenDetail(projectId);
  }, studioProjectId());
  await expect(page.locator('#page-projects')).toBeVisible();
  await expect(page.locator('#pd-cc-header')).not.toBeEmpty();

  // Exercise the real page renderer. Stub the two navigation calls so no
  // fixture suite needs to be inserted into the Automation Operations list.
  await page.evaluate(() => {
    const app = window as any;
    let lastOpened: string | null = null;
    app.navigateTo = (target: string) => { lastOpened = target; };
    app.automationInit = async () => {};
    app.__healthDestination = () => lastOpened;
    app.__renderHealth = (projectId: number, name: string) => {
      app._pdCurrentProjectId = projectId;
      const isCurrent = app.QavaProjectHealth.begin(projectId);
      return app.QavaProjectHealth.render({ id: projectId, name }, isCurrent);
    };
    app.__oldHealthRender = app.__renderHealth(99001, 'Old Project');
  });

  try {
    await oldHasStarted;
    await page.evaluate(() => (window as any).__renderHealth(99002, 'New Project'));
    releaseOld();
    await page.evaluate(() => (window as any).__oldHealthRender);
    await expect(page.locator('#pd-cc-header')).toContainText('New Project');
    await expect(page.locator('#pd-health-suites')).not.toContainText('Old suite');
    const suite = page.getByRole('button', { name: /New suite/ });
    await expect(suite).toBeVisible();
    await suite.press('Enter');
    await expect.poll(() => page.evaluate(() => (window as any).__healthDestination())).toBe('automation');
    expect(errors, errors.join('\n')).toEqual([]);
  } finally {
    releaseOld();
  }
});
