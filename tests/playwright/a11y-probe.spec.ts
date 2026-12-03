import { Page } from '@playwright/test';
import { test } from './portal-test';
import * as fs from 'fs';
import * as path from 'path';
import { openAutomationStudio } from './helpers';

// "Automated keyboard / accessibility-tree checks" (NOT screen-reader testing).
// Records, per screen: the first 60 Tab stops (name, role, whether a visible
// focus indicator is drawn), heading outline, landmarks, unnamed controls, and
// horizontal overflow at 320 CSS px. Evidence only; regression assertions live
// in a11y-regression.spec.ts. Run: A11Y_SCAN=1 npx playwright test a11y-probe
const OUT = path.resolve(__dirname, '../../docs/accessibility/evidence');

async function probe(page: Page, tabs = 60) {
  await page.evaluate(() => { (document.activeElement as HTMLElement | null)?.blur(); window.scrollTo(0, 0); });
  await page.mouse.click(1, 1).catch(() => null);
  const stops: any[] = [];
  for (let i = 0; i < tabs; i++) {
    await page.keyboard.press('Tab');
    stops.push(await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      if (!el || el === document.body) return { tag: 'BODY' };
      const cs = getComputedStyle(el);
      const ring = (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0) || (cs.boxShadow && cs.boxShadow !== 'none');
      const r = el.getBoundingClientRect();
      const name = (el.getAttribute('aria-label') || (el as any).labels?.[0]?.textContent || el.textContent || el.getAttribute('title') || el.getAttribute('placeholder') || '').replace(/\s+/g, ' ').trim().slice(0, 50);
      return { tag: el.tagName, role: el.getAttribute('role') || '', name, ring: !!ring, outline: `${cs.outlineStyle} ${cs.outlineWidth} ${cs.outlineColor}`, shadow: cs.boxShadow.slice(0, 60), visible: r.width > 0 && r.height > 0 };
    }));
  }
  const tree = await page.evaluate(() => {
    const vis = (e: Element) => (e as HTMLElement).offsetParent !== null || getComputedStyle(e).position === 'fixed';
    const heads = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6,[role=heading]')).filter(vis).map((h) => `${h.tagName}:${(h.textContent || '').trim().slice(0, 40)}`);
    const landmarks = Array.from(document.querySelectorAll('main,nav,header,footer,aside,[role=main],[role=navigation],[role=banner],[role=contentinfo],[role=complementary],[role=region]')).filter(vis).map((e) => e.tagName + (e.getAttribute('role') ? `[${e.getAttribute('role')}]` : ''));
    const skip = !!document.querySelector('a.skip-link, a[href="#main-content"]');
    const unnamed = Array.from(document.querySelectorAll('button, a[href], input:not([type=hidden]), select, textarea, [role=button], [role=tab]')).filter(vis).filter((e) => {
      const n = e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || (e as any).labels?.length || (e.textContent || '').trim() || e.getAttribute('title') || (e.querySelector('img[alt]') as HTMLImageElement | null)?.alt;
      return !n;
    }).map((e) => e.outerHTML.slice(0, 120));
    const tablists = Array.from(document.querySelectorAll('[role=tablist]')).filter(vis).map((t) => ({ tabs: t.querySelectorAll('[role=tab]').length, controls: t.querySelectorAll('[role=tab][aria-controls]').length, rovingStops: Array.from(t.querySelectorAll('[role=tab]')).filter((x) => (x as HTMLElement).tabIndex === 0).length }));
    return { h1: heads.filter((h) => h.startsWith('H1')).length, heads: heads.slice(0, 25), landmarks: Array.from(new Set(landmarks)), skip, unnamed: unnamed.slice(0, 15), tablists };
  });
  return { stops, ...tree };
}

test.describe('Keyboard / a11y-tree probe', () => {
  test.skip(!process.env.A11Y_SCAN, 'Set A11Y_SCAN=1 to run the evidence probe.');
  test.setTimeout(10 * 60_000);

  test('probe representative screens', async ({ page, login }) => {
    const out: Record<string, any> = {};
    await login();
    await page.waitForTimeout(1500);
    for (const p of ['testgen', 'projects', 'impact', 'release-explorer', 'automation', 'copilot', 'kb', 'history']) {
      await page.evaluate((pg) => (document.querySelector(`.nav-item[data-page="${pg}"]`) as HTMLElement)?.click(), p);
      await page.waitForTimeout(1500);
      out[`portal:${p}`] = await probe(page);
    }
    // Dialog behaviour: shared confirm.
    await page.evaluate(() => { const b = document.getElementById('product-command-trigger') as HTMLElement; b.focus(); });
    await page.keyboard.press('Enter');
    await page.waitForTimeout(300);
    const paletteFocus = await page.evaluate(() => document.activeElement?.id);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(200);
    const paletteReturn = await page.evaluate(() => document.activeElement?.id);
    out['dialog:command-palette'] = { focusOnOpen: paletteFocus, focusAfterEscape: paletteReturn };

    await openAutomationStudio(page);
    for (const a of ['overview', 'tests', 'runs', 'environments', 'governance']) {
      await page.evaluate((x) => (window as any).stGo(x), a);
      await page.waitForTimeout(1500);
      out[`studio:${a}`] = await probe(page, 50);
    }
    await page.evaluate(() => (window as any).stGo('tests'));
    await page.waitForTimeout(1200);
    const first = page.locator('#st-body tr.click').first();
    if (await first.count()) {
      await first.click();
      await page.waitForTimeout(2500);
      out['studio:builder'] = await probe(page, 70);
    }

    // Reflow at 320 CSS px (equivalent to 1280px at 400% zoom).
    await page.setViewportSize({ width: 320, height: 640 });
    const reflow: Record<string, any> = {};
    for (const p of ['testgen', 'projects', 'impact', 'automation', 'kb']) {
      await page.evaluate((pg) => { (window as any).navigateTo(pg); }, p);
      await page.waitForTimeout(1200);
      reflow[p] = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth }));
    }
    await page.evaluate(() => (window as any).navigateTo('automation-studio'));
    await page.waitForTimeout(1500);
    reflow['automation-studio'] = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth }));
    out.reflow320 = reflow;

    // 200% text size (text-only zoom approximated via root font-size).
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.evaluate(() => { document.documentElement.style.fontSize = '200%'; (window as any).navigateTo('testgen'); });
    await page.waitForTimeout(800);
    out.textZoom200 = await page.evaluate(() => {
      const clipped = Array.from(document.querySelectorAll('#page-testgen *')).filter((e) => {
        const cs = getComputedStyle(e); const el = e as HTMLElement;
        return (cs.overflow === 'hidden' || cs.overflowX === 'hidden') && el.scrollWidth > el.clientWidth + 2 && (el.textContent || '').trim().length > 0 && el.children.length === 0;
      }).length;
      return { clippedTextLeaves: clipped, scrollWidth: document.documentElement.scrollWidth };
    });

    fs.mkdirSync(OUT, { recursive: true });
    fs.writeFileSync(path.join(OUT, `keyboard-probe-${process.env.A11Y_LABEL || 'baseline'}.json`), JSON.stringify(out, null, 2));
  });
});
