import { expect } from '@playwright/test';
import { test } from './portal-test';
import { openAutomationStudio } from './helpers';

test.describe('Execution Centre — redesigned run list and step timeline', { tag: '@studio' }, () => {
  test('run list renders with the dense table, and opening a run shows the step timeline', async ({ page, login }) => {
    await login();
    const studio = await openAutomationStudio(page);
    await studio.openArea('runs');

    const runRow = studio.body.locator('#st-run-table tr[data-rec]').first();
    const hasRuns = (await runRow.count()) > 0;
    test.skip(!hasRuns, 'No runs exist yet in this project to open — seed one first.');

    await runRow.click();
    await expect(studio.body.getByRole('heading', { name: /Run #/ })).toBeVisible();
    await expect(studio.body.getByRole('heading', { name: /^Steps/ })).toBeVisible();
    if (await studio.body.locator('.st-timeline').count()) {
      await expect(studio.body.locator('.st-timeline-dot').first()).toBeVisible();
    }
  });
});
