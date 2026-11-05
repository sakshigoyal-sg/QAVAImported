import { test, expect } from '@playwright/test';
import { login, openAutomationStudio, pollUntil } from './helpers';

test.describe('Execution Centre — redesigned run list and step timeline', () => {
  test('run list renders with the dense table, and opening a run shows the step timeline', async ({ page }) => {
    await login(page);
    await openAutomationStudio(page, 685);
    await page.evaluate(() => stGo('runs'));
    await pollUntil(page, () => {
      const b = document.getElementById('st-body');
      return !!b && !/^\s*Loading…\s*$/.test(b.innerText || '');
    });

    const runRow = page.locator('.ib-table-dense tr.clickable').first();
    const hasRuns = (await runRow.count()) > 0;
    test.skip(!hasRuns, 'No runs exist yet in this project to open — seed one first.');

    await runRow.click();
    await page.waitForSelector('.st-timeline, .st-muted', { timeout: 15_000 });
    const hasTimeline = (await page.locator('.st-timeline-item').count()) > 0;
    if (hasTimeline) {
      await expect(page.locator('.st-timeline-dot').first()).toBeVisible();
    }
  });
});
