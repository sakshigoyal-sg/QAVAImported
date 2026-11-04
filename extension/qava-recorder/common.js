// Shared by the side panel and the background worker.
//
// The host permissions to ask for, for one recording: exactly the environment's
// approved hosts, on the scheme the environment uses. QAVA only accepts https
// environments, except loopback (127.0.0.1 / localhost) for local test apps.
function qavaOriginsFor(ctx) {
  const out = new Set();
  let baseHost = '', baseScheme = 'https:';
  try { const u = new URL(ctx.base_url); baseHost = u.hostname.toLowerCase(); baseScheme = u.protocol; } catch (e) { /* no base url */ }
  for (const h of ctx.allowed_hosts || []) {
    const host = String(h).toLowerCase();
    const loopback = host === 'localhost' || host === '127.0.0.1';
    const scheme = host === baseHost ? baseScheme : 'https:';
    if (scheme === 'http:' && !loopback) continue;    // never plain http to a real host
    out.add(`${scheme}//${host}/*`);
  }
  return [...out];
}
if (typeof self !== 'undefined') self.qavaOriginsFor = qavaOriginsFor;
