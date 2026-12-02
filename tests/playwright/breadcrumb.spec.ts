import { expect, Page } from '@playwright/test';
import { test } from './portal-test';
import { openAutomationStudio, pollUntil } from './helpers';

// Navigation Stage A: the shared QavaUI.renderBreadcrumb component, driven
// through its two real consumers in the running SPA. The scoped-account case
// replays demo1's real allowed_features through the same function
// _applyFeatureScope() calls (_gateAssuranceJourneySteps), rather than logging
// in as demo1 — a mistyped demo password would lock that client-demo account
// for 24h (core/auth_store.py).
const DEMO1_ALLOWED = ['projects', 'test-mgmt', 'run-history', 'automation', 'impact', 'config', 'platform-kg',
  'testgen', 'fdd', 'config-review', 'feature-adoption', 'release-explorer'];

async function journeyState(page: Page, pageId: string) {
  return page.evaluate((id) => {
    const nav = document.querySelector(`#page-${id} .assurance-journey`) as HTMLElement | null;
    if (!nav) return null;
    return {
      hidden: nav.classList.contains('hidden'),
      tag: nav.tagName,
      label: nav.getAttribute('aria-label'),
      steps: Array.from(nav.querySelectorAll('li > button')).map((b) => ({
        text: (b as HTMLElement).innerText.trim(),
        disabled: (b as HTMLButtonElement).disabled,
        onclick: b.getAttribute('onclick'),
        current: b.getAttribute('aria-current'),
        title: b.getAttribute('title'),
        rendered: getComputedStyle(b).display !== 'none' && getComputedStyle(b).visibility !== 'hidden',
      })),
    };
  }, pageId);
}

test.describe('Shared breadcrumb (navigation Stage A)', () => {
  test('Release assurance journey: full access, click-through to each step', async ({ page, login }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await login();
    await page.evaluate(() => _gateAssuranceJourneySteps([]));

    for (const id of ['platform-intel', 'taxonomy-coverage', 'automation']) {
      const s = await journeyState(page, id);
      expect(s, id).not.toBeNull();
      expect(s!.tag).toBe('NAV');
      expect(s!.label).toBe('Release assurance journey');
      expect(s!.hidden).toBe(false);
      expect(s!.steps.map((x) => x.text)).toEqual(['1 Release decision', '2 Business process coverage', '3 Coverage and comparison']);
      expect(s!.steps.filter((x) => x.current === 'step')).toHaveLength(1);
      expect(s!.steps.every((x) => !x.disabled)).toBe(true);
    }

    // Click through: Automation → step 1 → step 2 → step 3.
    await page.evaluate(() => navigateTo('automation'));
    await page.click('#page-automation .assurance-journey li:nth-child(1) button');
    await pollUntil(page, () => !document.getElementById('page-platform-intel')!.classList.contains('hidden'));
    await page.click('#page-platform-intel .assurance-journey li:nth-child(2) button');
    await pollUntil(page, () => !document.getElementById('page-taxonomy-coverage')!.classList.contains('hidden'));
    await page.click('#page-taxonomy-coverage .assurance-journey li:nth-child(3) button');
    await pollUntil(page, () => !document.getElementById('page-automation')!.classList.contains('hidden'));
    expect(errors, errors.join('\n')).toHaveLength(0);
  });

  test('Release assurance journey: scoped account sees gated steps disabled, not removed', async ({ page, login }) => {
    await login();
    await page.evaluate((allowed) => _gateAssuranceJourneySteps(allowed), DEMO1_ALLOWED);

    // Taxonomy coverage (reachable only by deep link for demo1): 2 live steps, bar shown,
    // step 1 visible but disabled and unclickable.
    const t = (await journeyState(page, 'taxonomy-coverage'))!;
    expect(t.hidden).toBe(false);
    expect(t.steps).toHaveLength(3);
    expect(t.steps[0]).toMatchObject({ disabled: true, onclick: null, rendered: true, title: "Not part of this account's current toolkit" });
    expect(t.steps[2].disabled).toBe(false);

    await page.evaluate(() => navigateTo('taxonomy-coverage'));
    await page.locator('#page-taxonomy-coverage .assurance-journey li:nth-child(1) button').click({ force: true });
    await page.waitForTimeout(300);
    expect(await page.evaluate(() => document.getElementById('page-platform-intel')!.classList.contains('hidden'))).toBe(true);

    // Automation (demo1's own page): only the current step is live, so the existing
    // "fewer than 2 live steps" rule drops the bar, with every step still in the DOM, gated.
    const a = (await journeyState(page, 'automation'))!;
    expect(a.hidden).toBe(true);
    expect(a.steps).toHaveLength(3);
    expect(a.steps.slice(0, 2).every((x) => x.disabled && x.onclick === null)).toBe(true);

    // A full-access sign-in afterwards restores the whole bar.
    await page.evaluate(() => _gateAssuranceJourneySteps([]));
    expect((await journeyState(page, 'automation'))!.hidden).toBe(false);
  });

  test('Automation Studio crumb follows the area and the root returns to Overview', async ({ page, login }) => {
    // studio.css hides the crumb's root link below 1600px wide (unchanged behaviour).
    await page.setViewportSize({ width: 1700, height: 900 });
    await login();
    await openAutomationStudio(page);
    const crumb = () => page.evaluate(() => {
      const nav = document.getElementById('st-crumbs')!;
      return {
        cls: nav.className,
        label: nav.getAttribute('aria-label'),
        root: (nav.querySelector('li:first-child a') as HTMLElement).innerText,
        current: document.getElementById('st-crumb')!.innerText,
        ariaCurrent: document.getElementById('st-crumb')!.getAttribute('aria-current'),
        segments: nav.querySelectorAll('li').length,
      };
    });
    expect(await crumb()).toMatchObject({ cls: 'qv-crumbs st-crumbs', label: 'Breadcrumb', root: 'Automation Studio', current: 'Overview', ariaCurrent: 'page', segments: 2 });

    await page.evaluate(() => stGo('tests'));
    expect((await crumb()).current).toBe(await page.evaluate(() => ST_AREA_LABEL.tests));
    await page.evaluate(() => stGo('guide'));
    expect((await crumb()).current).toBe('Training guide');

    await page.click('#st-crumbs li:first-child a');
    await pollUntil(page, () => document.getElementById('st-crumb')?.innerText === 'Overview');
    expect(await page.evaluate(() => st.area)).toBe('overview');
  });
});
