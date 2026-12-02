import { test as base } from '@playwright/test';
import { signIn } from './helpers';

type WorkerSession = { origin: string; token: string };

export const test = base.extend<{ login: () => Promise<void> }, { workerSession: WorkerSession }>({
  workerSession: [async ({ browser }, use, workerInfo) => {
    const baseURL = workerInfo.project.use.baseURL;
    if (!baseURL) throw new Error('Set a local baseURL in the Playwright configuration.');
    const context = await browser.newContext({ baseURL });
    let token: string | null;
    try {
      const page = await context.newPage();
      await signIn(page);
      token = await page.evaluate(() => sessionStorage.getItem('portal_token'));
    } finally {
      await context.close();
    }
    if (!token) throw new Error('The portal did not create a session after sign-in.');
    await use({ origin: new URL(baseURL).origin, token });
  }, { scope: 'worker' }],

  login: async ({ page, workerSession }, use) => {
    await use(async () => {
      await page.addInitScript(({ origin, token }) => {
        if (location.origin !== origin || sessionStorage.getItem('qava_e2e_session_seeded')) return;
        sessionStorage.setItem('qava_e2e_session_seeded', '1');
        sessionStorage.setItem('portal_token', token);
      }, workerSession);
      await page.goto('/app');
      await page.locator('#auth-overlay').waitFor({ state: 'hidden', timeout: 20_000 });
    });
  },
});
