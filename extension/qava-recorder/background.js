// QAVA Recorder — background service worker.
//
// Security model (differs from Stepwise on purpose):
// - No standing host access. The side panel asks for the QAVA address and for
//   the environment's approved hosts at the moment the user connects/starts
//   (optional_host_permissions); content scripts are registered only for those
//   hosts and unregistered when the recording ends.
// - The recording token lives in chrome.storage.session (memory only, never
//   written to disk, not readable by content scripts). It is a one-recording
//   token from a one-time pairing code, not the user's QAVA login.
// - No passwords anywhere: content.js redacts at capture and the server
//   refuses to store a password-like value again.
// - Captured events wait in an IndexedDB outbox keyed by (session, seq) until
//   QAVA confirms them; the server is idempotent by seq, so resending is safe.
//   The outbox holds no secrets and is cleared when the recording ends.
// - No playback: tests run only in the QAVA runtime.

const SCRIPT_ID = 'qava-recorder-capture';
const DB = 'qava-recorder';

// ── state (memory-only) ─────────────────────────────────────────────────────
async function getState() { return (await chrome.storage.session.get('st')).st || { status: 'idle' }; }
// Read-modify-write under a lock, so a flush finishing and a capture arriving
// at the same moment cannot overwrite each other's fields.
let stateLock = Promise.resolve();
function setState(patch) {
  const p = stateLock.then(async () => { const s = Object.assign(await getState(), patch); await chrome.storage.session.set({ st: s }); notifyPanel(s); return s; });
  stateLock = p.catch(() => {});
  return p;
}
async function nextSeq() {   // only ever called inside serial(): see below
  const n = ((await chrome.storage.session.get('seq')).seq || 0) + 1;
  await chrome.storage.session.set({ seq: n });
  return n;
}
async function clearState() { await chrome.storage.session.remove('st'); notifyPanel({ status: 'idle' }); }
function publicState(s) { const p = Object.assign({}, s); delete p.token; return p; }
function notifyPanel(s) { chrome.runtime.sendMessage({ type: 'state-changed', state: publicState(s) }).catch(() => {}); }

chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.session.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' }).catch(() => {});
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
});
chrome.runtime.onStartup.addListener(() => chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {}));

// ── outbox (IndexedDB) ──────────────────────────────────────────────────────
function idb() {
  return new Promise((res, rej) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore('outbox', { keyPath: ['session', 'seq'] });
    r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error);
  });
}
async function tx(mode, fn) {
  const db = await idb();
  return new Promise((res, rej) => { const t = db.transaction('outbox', mode); const st = t.objectStore('outbox'); const out = fn(st); t.oncomplete = () => res(out && out.result !== undefined ? out.result : out); t.onerror = () => rej(t.error); });
}
const outboxPut = (session, seq, event) => tx('readwrite', (st) => st.put({ session, seq, event }));
const outboxAll = (session) => tx('readonly', (st) => st.getAll(IDBKeyRange.bound([session, 0], [session, Number.MAX_SAFE_INTEGER])));
const outboxDelete = (session, maxSeq) => tx('readwrite', (st) => st.delete(IDBKeyRange.bound([session, 0], [session, maxSeq])));
const outboxClear = (session) => tx('readwrite', (st) => st.delete(IDBKeyRange.bound([session, 0], [session, Number.MAX_SAFE_INTEGER])));

// ── QAVA API ────────────────────────────────────────────────────────────────
async function api(s, method, path, body) {
  const res = await fetch(s.qava + path, { method, headers: Object.assign({ 'Content-Type': 'application/json' }, s.token ? { Authorization: 'Bearer ' + s.token } : {}),
    body: body === undefined ? undefined : JSON.stringify(body), credentials: 'omit', cache: 'no-store' });
  let data = null; try { data = await res.json(); } catch (e) { /* not JSON */ }
  if (!res.ok) { const err = new Error((data && (data.detail || data.error)) || `QAVA answered ${res.status}`); err.status = res.status; throw err; }
  return data;
}

let flushing = null, retryTimer = null;
async function flush() {
  if (flushing) return flushing;
  flushing = (async () => {
    const s = await getState();
    if (!s.token || !['recording', 'paused', 'stopping'].includes(s.status)) return { pending: 0 };
    const items = await outboxAll(s.sessionId);
    if (!items.length) { await setState({ pending: 0, lastSync: Date.now(), syncError: '' }); return { pending: 0 }; }
    try {
      for (let i = 0; i < items.length; i += 100) {
        const batch = items.slice(i, i + 100);
        const r = await api(s, 'POST', '/api/studio/recorder/events', { events: batch.map((x) => x.event) });
        await outboxDelete(s.sessionId, batch[batch.length - 1].seq);
        await setState({ lastSeqServer: r.last_seq, rejected: (s.rejected || 0) + (r.rejected || 0) });
      }
      await setState({ pending: 0, lastSync: Date.now(), syncError: '' });
      return { pending: 0 };
    } catch (e) {
      if (e.status === 401 || e.status === 403) { await endLocally(s, e.message); return { pending: items.length, ended: true }; }
      await setState({ pending: items.length, syncError: e.message });
      clearTimeout(retryTimer); retryTimer = setTimeout(flush, 5000);
      return { pending: items.length, error: e.message };
    }
  })();
  try { return await flushing; } finally { flushing = null; }
}

// ── capture scripts, only on approved hosts ─────────────────────────────────
importScripts('common.js');
const originsFor = (ctx) => qavaOriginsFor(ctx);
async function registerCapture(ctx) {
  try { await chrome.scripting.unregisterContentScripts({ ids: [SCRIPT_ID] }); } catch (e) { /* none yet */ }
  await chrome.scripting.registerContentScripts([{ id: SCRIPT_ID, matches: originsFor(ctx), js: ['content.js'], allFrames: true,
    runAt: 'document_idle', persistAcrossSessions: false }]);
}
async function unregisterCapture() { try { await chrome.scripting.unregisterContentScripts({ ids: [SCRIPT_ID] }); } catch (e) { /* already gone */ } }
async function broadcast(tabId, msg) { try { await chrome.tabs.sendMessage(tabId, msg); } catch (e) { /* page not injected yet */ } }

function hostAllowed(url, ctx) {
  try { const h = new URL(url).hostname.toLowerCase(); return (ctx.allowed_hosts || []).some((a) => h === String(a).toLowerCase()); } catch (e) { return false; }
}
async function endLocally(s, reason) {
  await unregisterCapture();
  if (s.tabId) await broadcast(s.tabId, { type: 'state', recording: false });
  if (s.sessionId) await outboxClear(s.sessionId).catch(() => {});
  await chrome.storage.session.set({ st: { status: 'ended', reason, qava: s.qava } });
  notifyPanel({ status: 'ended', reason, qava: s.qava });
}

// ── messages ────────────────────────────────────────────────────────────────
// Captures are numbered strictly one after another: two fast events must never
// read the same counter (the outbox key would collide and one would be lost).
let chain = Promise.resolve();
function serial(fn) { const p = chain.then(fn); chain = p.catch(() => {}); return p; }

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  const run = m.type === 'capture' ? serial(() => handle(m, sender)) : handle(m, sender);
  run.then(reply, (e) => reply({ error: e.message || String(e) }));
  return true;
});

async function handle(m, sender) {
  const s = await getState();
  switch (m.type) {
    case 'get-state': return publicState(s);
    case 'connect': {     // panel already obtained host permission for the QAVA origin
      const qava = new URL(m.qava).origin;
      const r = await api({ qava }, 'POST', '/api/studio/recorder/claim', { pairing_code: m.code });
      await chrome.storage.session.set({ st: { status: 'connected', qava, token: r.token, sessionId: r.session_id, ctx: r.context, expiresAt: r.expires_at, seq: 0, pending: 0 }, seq: 0 });
      notifyPanel(publicState(await getState()));
      return { ok: true, context: r.context, origins: originsFor(r.context) };
    }
    case 'start': {       // panel already obtained host permission for the approved hosts
      if (!s.token) throw new Error('Connect to QAVA first');
      const granted = await chrome.permissions.contains({ origins: originsFor(s.ctx) });
      if (!granted) throw new Error('Access to the environment was not granted, so nothing can be recorded');
      await registerCapture(s.ctx);
      const tab = await chrome.tabs.get(m.tabId);
      await setState({ status: 'recording', tabId: m.tabId });
      if (!hostAllowed(tab.url || '', s.ctx)) {
        await chrome.tabs.update(m.tabId, { url: s.ctx.base_url });   // the registered script captures once it loads
      } else {
        await chrome.scripting.executeScript({ target: { tabId: m.tabId, allFrames: true }, files: ['content.js'] }).catch(() => {});
        await broadcast(m.tabId, { type: 'state', recording: true, paused: false, announce: true });
      }
      return { ok: true };
    }
    case 'pause': case 'resume': {
      const paused = m.type === 'pause';
      await setState({ status: paused ? 'paused' : 'recording' });
      if (s.tabId) await broadcast(s.tabId, { type: 'state', recording: true, paused });
      await api(s, 'POST', '/api/studio/recorder/pause', { paused }).catch(() => {});
      return { ok: true };
    }
    case 'hello': {      // from content.js on every page load
      const rec = ['recording', 'paused'].includes(s.status) && sender.tab && sender.tab.id === s.tabId && hostAllowed(sender.url || (sender.tab && sender.tab.url) || '', s.ctx || {});
      return { recording: !!rec, paused: s.status === 'paused' };
    }
    case 'capture': {
      if (s.status !== 'recording' || !sender.tab || sender.tab.id !== s.tabId) return { ignored: true };
      if (!hostAllowed(m.event.url || '', s.ctx)) return { ignored: true };
      const seq = await nextSeq();
      await outboxPut(s.sessionId, seq, Object.assign({}, m.event, { seq }));
      await setState({ seq, pending: (s.pending || 0) + 1, lastEvent: m.event.type });
      flush();
      return { seq };
    }
    case 'pick': {
      if (!s.tabId) throw new Error('Start recording first');
      await chrome.tabs.sendMessage(s.tabId, { type: 'pick', kind: m.kind });
      await chrome.tabs.update(s.tabId, { active: true });
      return { ok: true };
    }
    case 'cancel-pick': if (s.tabId) await broadcast(s.tabId, { type: 'cancel-pick' }); return { ok: true };
    case 'pick-refused': case 'pick-cancelled': chrome.runtime.sendMessage({ type: m.type, reason: m.reason }).catch(() => {}); return { ok: true };
    case 'sync': return flush();
    case 'steps': { await flush(); return api(await getState(), 'GET', '/api/studio/recorder/steps'); }
    case 'edits': return api(s, 'PUT', '/api/studio/recorder/edits', { edits: m.edits });
    case 'finish': {
      await setState({ status: 'stopping' });
      if (s.tabId) await broadcast(s.tabId, { type: 'state', recording: false });
      const f = await flush();
      if (f.pending) { await setState({ status: 'paused' }); throw new Error(`${f.pending} step(s) have not reached QAVA yet (${f.error || 'offline'}). Nothing was lost; try again when QAVA is reachable.`); }
      try {
        const r = await api(await getState(), 'POST', '/api/studio/recorder/finish', { name: m.name, folder: m.folder || '' });
        await unregisterCapture(); await outboxClear(s.sessionId).catch(() => {});
        await chrome.storage.session.set({ st: { status: 'saved', qava: s.qava, saved: { test_key: r.test.test_key, name: r.test.name, id: r.test.id, steps: r.test.steps, warnings: r.warnings } } });
        notifyPanel(publicState(await getState()));
        return r;
      } catch (e) { await setState({ status: 'paused' }); throw e; }
    }
    case 'disconnect': {
      await unregisterCapture();
      if (s.tabId) await broadcast(s.tabId, { type: 'state', recording: false });
      if (s.sessionId) await outboxClear(s.sessionId).catch(() => {});
      await clearState();
      return { ok: true };
    }
    default: return { error: 'unknown message' };
  }
}
