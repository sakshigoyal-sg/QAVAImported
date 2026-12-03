import { defineConfig } from '@playwright/test';

// Dev-only visual/interaction smoke harness for the Stage 1 UI transformation
// (design system, Flow Builder React Flow canvas, Execution Centre). Points
// at an already-running dev server (python3 app.py, per CLAUDE.md's Quick
// Start) rather than starting one itself, since the app has no npm tooling
// of its own to drive from here.
export default defineConfig({
  testDir: '.',
  timeout: 30_000,
  retries: 0,
  use: {
    baseURL: process.env.BASE_URL || 'http://localhost:8000',
    headless: true,
    viewport: { width: 1440, height: 900 },
    screenshot: 'only-on-failure',
    trace: process.env.QAVA_E2E_TRACE === '1' ? 'retain-on-failure' : 'off',
  },
  reporter: [['list']],
  outputDir: '.artifacts', // gitignored; not committed
});
