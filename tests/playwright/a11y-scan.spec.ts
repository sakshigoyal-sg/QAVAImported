import { Page } from '@playwright/test';
import { test } from './portal-test';
import AxeBuilder from '@axe-core/playwright';
import * as fs from 'fs';
import * as path from 'path';
import { openAutomationStudio, pollUntil, studioProjectId } from './helpers';

// Full accessibility sweep (Workstream C, VPAT). Not an assertion gate: it
// records every axe violation per screen into docs/accessibility/evidence/ so
// the remediation tracker and the criterion-by-criterion assessment can cite
// real, reproducible evidence. The regression gate for fixed screens is
// a11y-regression.spec.ts. Run: A11Y_SCAN=1 npx playwright test a11y-scan
//
// WCAG 2.2 A + AA is the working baseline (no VPAT edition / WCAG version is
// documented in the repo — see docs/accessibility/vpat-assessment.md).
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const OUT = path.resolve(__dirname, '../../docs/accessibility/evidence');
const PROJECT = studioProjectId(process.env.A11Y_PROJECT || undefined);

type Contrast = { fg: string; bg: string; ratio: number; size: string; weight: string; target: string; html: string };
type Row = { screen: string; violations: { id: string; impact: string | null; tags: string[]; help: string; nodes: number; targets: string[] }[]; contrast?: Contrast[]; error?: string };
const results: Row[] = [];

async function settle(page: Page, ms = 1200) {
  await page.waitForTimeout(ms);
  try { await page.waitForLoadState('networkidle', { timeout: 8000 }); } catch { /* polling pages never idle */ }
}

function saveResults() {
  fs.mkdirSync(OUT, { recursive: true });
  const tag = process.env.A11Y_LABEL || 'baseline';
  const summary: Record<string, { impact: string | null; help: string; screens: string[]; nodes: number; tags: string[] }> = {};
  for (const r of results) for (const v of r.violations) {
    const s = summary[v.id] || (summary[v.id] = { impact: v.impact, help: v.help, screens: [], nodes: 0, tags: v.tags });
    s.screens.push(r.screen); s.nodes += v.nodes;
  }
  fs.writeFileSync(path.join(OUT, `axe-${tag}.json`), JSON.stringify({
    generated: new Date().toISOString(), tool: '@axe-core/playwright 4.10.1', tags: TAGS, project: PROJECT,
    screens: results.length, by_rule: summary, per_screen: results,
  }, null, 2));
}

async function scan(page: Page, screen: string, include?: string) {
  try {
    let b = new AxeBuilder({ page }).withTags(TAGS);
    if (include) b = b.include(include);
    const r = await b.analyze();
    results.push({
      screen,
      violations: r.violations.map((v) => ({
        id: v.id, impact: v.impact ?? null, tags: v.tags.filter((t) => /^wcag|^cat\./.test(t)), help: v.help,
        nodes: v.nodes.length, targets: v.nodes.slice(0, 6).map((n) => n.target.join(' ')),
      })),
      contrast: (r.violations.find((v) => v.id === 'color-contrast')?.nodes || []).map((n) => {
        const d: any = (n.any[0] && n.any[0].data) || {};
        return { fg: d.fgColor, bg: d.bgColor, ratio: d.contrastRatio, size: d.fontSize, weight: d.fontWeight, target: n.target.join(' '), html: n.html.slice(0, 140) };
      }),
    });
  } catch (e) {
    results.push({ screen, violations: [], error: String(e).slice(0, 300) });
  }
}

test.describe('Accessibility sweep (axe-core, WCAG 2.2 A/AA working baseline)', () => {
  test.skip(!process.env.A11Y_SCAN, 'Set A11Y_SCAN=1 to run the full evidence sweep.');
  test.setTimeout(15 * 60_000);

  test('every sidebar page and every Automation Studio area', async ({ page, login }) => {
    try {
      await scanAll(page);
    } finally {
      // Evidence is written even if a later step throws/times out, so a partial
      // run still leaves real, reproducible results for every screen reached.
      saveResults();
    }
  });
});

async function scanAll(page: Page) {
    await page.goto('/app');
    await settle(page, 500);
    await scan(page, 'login');

    await login();
    await settle(page);
    const pages: string[] = await page.$$eval('nav.sidebar .nav-item[data-page]', (els) =>
      els.filter((e) => (e as HTMLElement).offsetParent !== null).map((e) => (e as HTMLElement).dataset.page!));
    for (const p of pages) {
      await page.evaluate((pg) => (document.querySelector(`.nav-item[data-page="${pg}"]`) as HTMLElement).click(), p);
      await settle(page);
      await scan(page, `portal:${p}`);
    }

    // Project command centre (detail view). Raced against a timeout, not just
    // caught: a stuck fetch inside pdOpenDetail must not burn the whole sweep's
    // budget (a prior run hit the suite's 15-minute cap here).
    await Promise.race([
      page.evaluate((pid) => { (window as any).navigateTo('projects'); return (window as any).pdInit(true, true).then(() => (window as any).pdOpenDetail(pid, 'health')); }, PROJECT),
      page.waitForTimeout(20_000),
    ]).catch(() => null);
    await settle(page, 2500);
    await scan(page, 'portal:project-detail');

    // Command palette.
    await page.keyboard.press('Control+k');
    await settle(page, 300);
    await scan(page, 'portal:command-palette');
    await page.keyboard.press('Escape');

    // Shared confirm dialog.
    await page.evaluate(() => { (window as any).uiConfirm('Delete this item?', { confirmText: 'Delete' }); });
    await settle(page, 300);
    await scan(page, 'portal:uiConfirm-dialog');
    await page.keyboard.press('Escape');

    // Automation Studio.
    await openAutomationStudio(page, PROJECT);
    const areas = ['overview', 'discovery', 'record', 'tests', 'components', 'objects', 'data', 'suites', 'runs', 'reports', 'environments', 'governance'];
    for (const a of areas) {
      await page.evaluate((x) => (window as any).stGo(x), a);
      await pollUntil(page, () => { const b = document.getElementById('st-body'); return !!b && !b.querySelector('.st-skel'); }).catch(() => null);
      await settle(page, 800);
      await scan(page, `studio:${a}`);
    }

    // New-test modal.
    await page.evaluate(() => (window as any).stGo('tests'));
    await settle(page, 800);
    const newBtn = page.locator("#st-body button:has-text('New test')");
    if (await newBtn.count()) {
      await newBtn.first().click();
      await settle(page, 300);
      await scan(page, 'studio:modal-new-test');
      await page.keyboard.press('Escape');
    }

    // Flow Builder on the first existing test: canvas, inspector, technical tabs.
    const firstTest = page.locator('#st-body tr.click').first();
    if (await firstTest.count()) {
      await firstTest.click();
      await page.waitForSelector('#fb-canvas, .fb2-code', { timeout: 15_000 }).catch(() => null);
      await settle(page, 1500);
      await scan(page, 'studio:builder-canvas');
      const step = page.locator('.qfc-step').first();
      if (await step.count()) { await step.click(); await settle(page, 600); await scan(page, 'studio:builder-inspector'); }
      for (const v of ['steps', 'code']) {
        const ok = await Promise.race([
          page.evaluate((view) => { const st = (window as any).st; if (!st || !st.ed) return false; st.ed.view = view; (window as any).fbRender(); return true; }, v),
          page.waitForTimeout(10_000).then(() => 'timeout'),
        ]).catch(() => null);
        if (ok === true) { await settle(page, 600); await scan(page, `studio:builder-${v}`); }
      }
    }

    // Execution Centre run detail.
    await page.evaluate(() => (window as any).stGo('runs'));
    await settle(page, 1200);
    const runRow = page.locator('#st-run-table tr.click').first();
    if (await runRow.count()) {
      await runRow.click();
      await settle(page, 1500);
      await scan(page, 'studio:run-detail');
    }
}
