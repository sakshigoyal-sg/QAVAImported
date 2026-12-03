import { expect, test } from '@playwright/test';
import { portalBaseURL, requirePortalOrigin } from './portal-origin';

test('accepts only loopback portal hosts unless remote sign-in is explicit', () => {
  for (const url of ['http://localhost:8000', 'http://127.0.0.1:8000', 'http://[::1]:8000']) {
    expect(portalBaseURL(url, false).origin).toBe(url);
  }
  expect(() => portalBaseURL('https://localhost.example.test', false)).toThrow('QAVA_E2E_ALLOW_REMOTE=1');
  expect(portalBaseURL('https://portal.example.test', true).origin).toBe('https://portal.example.test');
});

test('rejects unsupported URLs and cross-origin sign-in redirects', () => {
  for (const url of ['file:///tmp/index.html', 'https://user:secret@portal.example.test']) {
    expect(() => portalBaseURL(url, true)).toThrow('without embedded credentials');
  }
  expect(() => requirePortalOrigin('http://localhost:8000/app', 'http://localhost:8000')).not.toThrow();
  expect(() => requirePortalOrigin('https://portal.example.test/app', 'http://localhost:8000')).toThrow('different origin');
});
