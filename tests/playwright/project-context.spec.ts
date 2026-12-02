import { expect } from '@playwright/test';
import { test } from './portal-test';
import { pollUntil } from './helpers';

// Live wiring smoke for the Stage A project-context contract
// (static/project-context.js). The contract itself is unit-tested in isolation by
// tests/test_project_context.py; this only checks it is loaded in the real SPA,
// mirrors the topbar switcher, and notifies on a user pick without breaking the
// switcher's existing navigation.
test('QavaProjectContext mirrors the topbar switcher in the real app', async ({ page, login }) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  await login();
  await pollUntil(page, () => (document.getElementById('product-project-context') as HTMLSelectElement | null)?.dataset.loaded === '1');

  const state = await page.evaluate(() => {
    const sel = document.getElementById('product-project-context') as HTMLSelectElement;
    const ctx = (window as any).QavaProjectContext;
    return { loaded: !!ctx, get: ctx.get(), selectValue: sel.value, visible: ctx.visibleIds(), url: location.href };
  });
  expect(state.loaded).toBe(true);
  expect(state.get).toBe(state.selectValue ? Number(state.selectValue) : null);

  if (state.visible.length) {
    const target = String(state.visible[state.visible.length - 1]);
    await page.evaluate(() => {
      (window as any).__pc = [];
      (window as any).QavaProjectContext.subscribe((d: any) => (window as any).__pc.push(d));
    });
    await page.selectOption('#product-project-context', target);
    const after = await page.evaluate(() => ({ seen: (window as any).__pc, get: (window as any).QavaProjectContext.get(), // @ts-ignore — top-level `let` in portal.js, not a window property
      page: typeof _currentPage === 'string' ? _currentPage : null }));
    expect(after.get).toBe(Number(target));
    // A real user pick still navigates to Projects (existing side effect) ...
    expect(after.page).toBe('projects');
    // ... and notifies at most once.
    expect(after.seen.length).toBeLessThanOrEqual(1);
    if (after.seen.length) expect(after.seen[0]).toMatchObject({ projectId: Number(target), source: 'topbar' });
  }
  expect(errors, errors.join('\n')).toHaveLength(0);
});
