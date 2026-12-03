const loopbackHosts = new Set(['localhost', '127.0.0.1', '[::1]']);

export function portalBaseURL(value: string | undefined, allowRemote: boolean): URL {
  let url: URL;
  try {
    url = new URL(value ?? '');
  } catch {
    throw new Error('Set BASE_URL to an absolute HTTP or HTTPS portal URL.');
  }
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
    throw new Error('BASE_URL must be an HTTP or HTTPS URL without embedded credentials.');
  }
  if (!loopbackHosts.has(url.hostname) && !allowRemote) {
    throw new Error('Set QAVA_E2E_ALLOW_REMOTE=1 to use test credentials on a non-loopback portal.');
  }
  return url;
}

export function requirePortalOrigin(pageURL: string, origin: string): void {
  if (new URL(pageURL).origin !== origin) {
    throw new Error('Portal sign-in redirected to a different origin before credentials could be entered.');
  }
}
