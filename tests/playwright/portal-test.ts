import { test as base } from '@playwright/test';
import { signIn } from './helpers';
import { portalBaseURL } from './portal-origin';

type WorkerSession = { origin: string; token: string };

export const test = base.extend<{ login: () => Promise<void> }, { workerSession: WorkerSession }>({
  workerSession: [async ({ browser }, use, workerInfo) => {
    const baseURL = portalBaseURL(workerInfo.project.use.baseURL, process.env.QAVA_E2E_ALLOW_REMOTE === '1');
    const context = await browser.newContext({ baseURL: baseURL.href });
    let token: string | null;
    try {
      const page = await context.newPage();
      await signIn(page, baseURL.origin);
      token = await page.evaluate(() => sessionStorage.getItem('portal_token'));
    } finally {
      await context.close();
    }
    if (!token) throw new Error('The portal did not create a session after sign-in.');
    await use({ origin: baseURL.origin, token });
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
