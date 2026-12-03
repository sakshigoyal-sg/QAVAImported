// Loads static/project-context.js in a Node vm with a minimal DOM stub (one
// <select id="product-project-context">, a document event bus, localStorage)
// and prints JSON about the contract's read / write / notify / precedence /
// invalid-fallback / persistence behaviour. No browser, no consuming page.
// Usage: node tests/js/project_context_harness.js <repo root>
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = process.argv[2];
const src = fs.readFileSync(path.join(root, 'static/project-context.js'), 'utf8');

function makeBus() {
  const map = {};
  return {
    addEventListener(t, f) { (map[t] = map[t] || []).push(f); },
    removeEventListener(t, f) { map[t] = (map[t] || []).filter((g) => g !== f); },
    dispatchEvent(e) { (map[e.type] || []).slice().forEach((f) => f(e)); return true; },
    count(t) { return (map[t] || []).length; },
  };
}

// A <select> that behaves like the real one: assigning a value with no
// matching option leaves it at "" ... here, the first option, like browsers
// do for a single-select with no match (selectedIndex -1 -> value "").
function makeSelect(values) {
  const bus = makeBus();
  const el = Object.assign(bus, {
    id: 'product-project-context',
    options: values.map((v) => ({ value: v })),
    _value: values[0] || '',
    get value() { return this._value; },
    set value(v) { this._value = this.options.some((o) => o.value === String(v)) ? String(v) : ''; },
    userPick(v) { this.value = v; this.dispatchEvent({ type: 'change' }); },
  });
  return el;
}

function load({ storageThrows = false, select = null } = {}) {
  const store = {};
  const doc = makeBus();
  doc.getElementById = (id) => (id === 'product-project-context' ? sandbox.__select : null);
  const sandbox = {
    console: { log() {}, warn() {}, error() {} },
    document: doc,
    CustomEvent: function (type, init) { this.type = type; this.detail = init && init.detail; },
    localStorage: {
      getItem(k) { if (storageThrows) throw new Error('blocked'); return k in store ? store[k] : null; },
      setItem(k, v) { if (storageThrows) throw new Error('blocked'); store[k] = String(v); },
      removeItem(k) { if (storageThrows) throw new Error('blocked'); delete store[k]; },
    },
    __select: select,
  };
  sandbox.window = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(src, sandbox);
  const events = [];
  return { sandbox, ctx: sandbox.window.QavaProjectContext, store, doc, events };
}

const out = {};

// ── read / write / notify ───────────────────────────────────────────────────
{
  const sel = makeSelect(['', '11', '22', '33', '__new__']);
  const { sandbox, ctx, store } = load({ select: sel });
  const seen = [];
  const unsub = ctx.subscribe((d) => seen.push(d));
  const evs = [];
  sandbox.document.addEventListener('qava:project-change', (e) => evs.push(e.detail));
  out.initialGet = ctx.get();
  out.noUserNoPersist = (ctx.set(22, { source: 'test' }), Object.keys(store).length);
  out.afterSet = { get: ctx.get(), selectValue: sel.value };
  out.firstNotify = seen[0];
  out.eventMatchesSubscriber = JSON.stringify(evs[0]) === JSON.stringify(seen[0]);
  ctx.set('22', { source: 'test' });            // same id again -> no duplicate
  out.dupSuppressed = seen.length === 1;
  sel.userPick('33');                           // the user changes the select directly
  out.userPick = seen[1];
  sel.userPick('__new__');                      // "+ New project…" is not a project
  out.newActionIgnored = seen.length === 2;
  ctx.set(33, { source: 'topbar' });            // product-shell puts the value back
  out.restoreAfterNewSilent = seen.length === 2 && sel.value === '33';
  sel.userPick('');                             // "All projects"
  out.allProjects = { get: ctx.get(), detail: seen[2] };
  unsub();
  ctx.set(11, { source: 'test' });
  out.unsubscribed = seen.length === 3 && evs.length === 4;
  // invalid reference -> first visible project (doc 04 §5.5)
  out.invalidSetApplied = ctx.set(999, { source: 'test' });
  out.invalidSetSelect = sel.value;
  out.junkSet = ctx.set('__new__', { source: 'test' });
  out.visibleIds = Array.from(ctx.visibleIds());
  // a throwing subscriber never breaks the others
  const after = [];
  ctx.subscribe(() => { throw new Error('boom'); });
  ctx.subscribe((d) => after.push(d.projectId));
  ctx.set(33, { source: 'test' });
  out.throwingSubscriberIsolated = after[0] === 33;
  // direct programmatic write (e.g. studio.js stSyncTopbarProject) + sync()
  sel.value = '22';
  const before = after.length;
  out.syncNotified = ctx.sync({ source: 'studio' }) && after[before] === 22;
  out.syncIdempotent = ctx.sync() === false;
}

// ── persistence per user, auth reset, remembered ────────────────────────────
{
  const sel = makeSelect(['', '11', '22']);
  const { ctx, store } = load({ select: sel });
  const seen = [];
  ctx.subscribe((d) => seen.push(d));
  ctx.reset({ userId: 7 });
  ctx.set(22, { source: 'test' });
  out.persistKey = Object.keys(store);
  out.persistValue = store['qava.projectContext.u7'];
  out.rememberedSameUser = ctx.remembered();
  out.storesOnlyIds = Object.values(store).every((v) => /^[0-9]+$/.test(v));
  // login as another account: portal.js resets the select, then calls reset()
  sel.value = '';
  ctx.reset({ userId: 8 });
  out.authResetDetail = seen[seen.length - 1];
  out.rememberedOtherUser = ctx.remembered();
  sel.userPick('');
  out.allProjectsClearsMemory = (ctx.reset({ userId: 7 }), sel.userPick('11'), sel.userPick(''), 'qava.projectContext.u7' in store);
}

// ── precedence: topbar -> remembered -> first visible -> null ───────────────
{
  const { ctx } = load({ select: makeSelect(['']) });
  const v = [11, 22, 33];
  out.resolve = {
    topbarWins: ctx.resolve({ topbar: 22, remembered: 33, visibleIds: v }),
    topbarInvalidUsesRemembered: ctx.resolve({ topbar: 99, remembered: 33, visibleIds: v }),
    bothInvalidUsesFirst: ctx.resolve({ topbar: 99, remembered: 98, visibleIds: v }),
    nothingSetUsesFirst: ctx.resolve({ topbar: null, remembered: null, visibleIds: v }),
    noneVisible: ctx.resolve({ topbar: 22, remembered: 33, visibleIds: [] }),
    stringIds: ctx.resolve({ topbar: '22', remembered: null, visibleIds: ['11', '22'] }),
  };
  out.validate = {
    ok: ctx.validate('22', [11, 22]), missing: ctx.validate(5, [11, 22]), junk: ctx.validate('__new__', [11]),
    negative: ctx.validate(-1, [-1]), none: ctx.validate(11, null),
  };
  out.resolveLiveNoOptions = ctx.resolve();
}

// ── storage blocked: still works in memory ──────────────────────────────────
{
  const sel = makeSelect(['', '11', '22']);
  const { ctx } = load({ select: sel, storageThrows: true });
  ctx.reset({ userId: 7 });
  out.blockedStorage = { set: ctx.set(22, { source: 'test' }), get: ctx.get(), remembered: ctx.remembered() };
}

// ── no select in the DOM (module loaded on another page) ────────────────────
{
  const { ctx } = load({ select: null });
  const seen = [];
  ctx.subscribe((d) => seen.push(d));
  out.noSelect = { set: ctx.set(5, { source: 'test' }), get: ctx.get(), notified: seen.length, frozen: Object.isFrozen(ctx) };
}

process.stdout.write(JSON.stringify(out));
