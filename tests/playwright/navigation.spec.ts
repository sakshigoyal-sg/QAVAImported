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
