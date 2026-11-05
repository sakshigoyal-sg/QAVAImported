import { test, expect } from '@playwright/test';
import { login, openAutomationStudio, pollUntil } from './helpers';

// Covers the plan's backward-compatibility requirement: the React Flow canvas
// must round-trip the exact qava.flow/1 tree shape through save/reload with
// no human edits, and the canvas itself must actually render (start/end
// terminals, a real node, React Flow's own controls/minimap/background).
test.describe('Flow Builder — React Flow canvas', () => {
  test('renders a real graph, and a flow round-trips unchanged through save + reload', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await login(page);
    await openAutomationStudio(page, 685);

    await page.evaluate(() => stGo('tests'));
    await page.click("#st-body button:has-text('New test')");
    await page.fill('#st-new-name', 'Playwright smoke — canvas round trip');
    await page.click('#st-modal button:has-text("Create")');
    await page.waitForSelector('#fb-canvas .qfc-start', { timeout: 15_000 });

    // The canvas engine actually mounted (not the "unavailable" fallback).
    await expect(page.locator('.react-flow__background')).toBeVisible();
    await expect(page.locator('.react-flow__controls')).toBeVisible();
    await expect(page.locator('.react-flow__minimap')).toBeVisible();

    await page.dblclick(".fb2-pi[data-new='navigate']");
    await page.dblclick(".fb2-pi[data-new='click']");
    await expect(page.locator('.qfc-step')).toHaveCount(2);

    const before = await page.evaluate(() => JSON.stringify(st.ed.defn));

    await page.click('#fb-save');
    await page.waitForSelector('.ui-dialog .field-input');
    await page.click('.ui-dialog button.btn-primary');
    await pollUntil(page, () => /Saved version/.test(document.getElementById('st-msg')!.innerText));

    const testId = await page.evaluate(() => st.ed.test.id);
    await page.evaluate(() => stGo('tests'));
    await page.evaluate((id) => stGo('builder', id), testId);
    await page.waitForSelector('#fb-canvas .qfc-start', { timeout: 15_000 });

    const after = await page.evaluate(() => JSON.stringify(st.ed.defn));
    const stripLayout = (s: string) => { const d = JSON.parse(s); delete d._canvas_layout; return JSON.stringify(d); };
    expect(stripLayout(after)).toBe(stripLayout(before));

    expect(errors, errors.join('\n')).toHaveLength(0);
  });
});
