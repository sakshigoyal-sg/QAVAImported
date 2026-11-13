// Loads the event booth page script (static/marketing/oracle-ai-site/event-26d-impact/app.js) in a Node vm
// with a minimal DOM stub and prints JSON about its pure helpers. No browser needed.
// Usage: node tests/js/booth_harness.js <repo root>
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = process.argv[2];
const read = (p) => fs.readFileSync(path.join(root, p), 'utf8');
const catalogue = JSON.parse(read('data/event_catalogue/26D/catalogue.json'));
const relevance = JSON.parse(read('data/event_catalogue/26D/industry_relevance_map.json'));
const src = read('static/marketing/oracle-ai-site/event-26d-impact/app.js');

const stub = () => ({ innerHTML: '', className: '', textContent: '', style: {}, addEventListener() {}, contains() { return false; },
  querySelector() { return null; }, querySelectorAll() { return []; }, getAttribute() { return null; }, focus() {}, setAttribute() {} });
const app = stub();
const store = {};
const sandbox = {
  console: { log() {}, error() {}, warn() {} },
  setTimeout: () => 0, clearTimeout() {}, Promise, Set, Array, Object, JSON, Math, String, Number, URL, URLSearchParams,
  encodeURIComponent, decodeURIComponent, parseInt, Date, Error,
  document: { getElementById: (id) => (id === 'evt-app' ? app : (id === 'evt-live' ? stub() : null)), title: 'T', documentElement: { style: {} }, addEventListener() {} },
  fetch: (url) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(String(url).indexOf('catalogue') !== -1 ? catalogue : relevance) }),
  AbortController: function () { this.signal = {}; this.abort = function () {}; },
  performance: { now: () => 0 }, navigator: { onLine: true },
  sessionStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } },
  history: { pushState() {}, replaceState() {}, state: null, scrollRestoration: 'auto', length: 1 },
  location: { hash: '', pathname: '/event-26d-impact/', search: '', origin: 'http://x' },
  matchMedia: () => ({ matches: false }), scrollTo() {}, getComputedStyle: () => ({ scrollBehavior: 'auto' }), pageYOffset: 0,
  addEventListener() {}, getSelection: () => '', __EVT_TEST__: {},
};
sandbox.window = sandbox;
sandbox.self = sandbox;
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

setImmediate(() => setImmediate(() => {
  const api = sandbox.__EVT_TEST__.api;
  const st = api.state;
  const out = { dataStatus: st.dataStatus };
  const base = { id: 'x', oracle_impact: 'Small scale', oracle_enablement: 'Not specified by Oracle', is_agentic: false, is_ai_related: false,
    opt_in_required: false, opt_in_ends_26d: false, needs_workflow_review: false };
  out.prio = {
    low: api.prioritize(base),
    ends: api.prioritize(Object.assign({}, base, { opt_in_ends_26d: true })),
    larger: api.prioritize(Object.assign({}, base, { oracle_impact: 'Larger scale' })),
    agentic: api.prioritize(Object.assign({}, base, { is_agentic: true })),
    optin: api.prioritize(Object.assign({}, base, { opt_in_required: true })),
    setup: api.prioritize(Object.assign({}, base, { oracle_enablement: 'Setup Required' })),
  };
  out.action = {
    potential: api.needsAction(Object.assign({}, base, { oracle_enablement: 'Potential Setup' })),
    required: api.needsAction(Object.assign({}, base, { oracle_enablement: 'Setup Required' })),
    optin: api.needsAction(Object.assign({}, base, { opt_in_required: true })),
    none: api.needsAction(base),
  };
  out.safeUrl = { js: api.safeUrl('javascript:alert(1)'), data: api.safeUrl('data:text/html,x'), http: api.safeUrl('http://docs.oracle.com/x'),
    https: api.safeUrl('https://docs.oracle.com/x'), empty: api.safeUrl('') };
  out.esc = api.esc('<a href="x" onclick=\'y\'>&</a>');
  out.apiErr = { list: api.formatApiError([{ msg: 'a' }, { msg: 'b' }]), str: api.formatApiError('plain'), none: api.formatApiError(null), obj: api.formatApiError({ x: 1 }) };

  // share-link round trip and validation against the vocabulary
  api.applySelection({ industries: ['Manufacturing', 'Healthcare'], pillars: ['ERP', 'SCM'], modules: { ERP: ['Financials'], SCM: ['Inventory Management'] } });
  const hash = api.selectionToHash();
  out.hash = hash;
  const parsed = api.parseSelectionHash(hash);
  out.parsed = { industries: parsed.industries, pillars: parsed.pillars, modules: parsed.modules };
  out.badHash = api.parseSelectionHash('#v=1&i=Bogus~Manufacturing&p=ERP~NOPE&m=ERP!Financials~ERP!NotAModule~HCM!Payroll~<script>!x');
  api.applySelection(out.badHash);
  out.afterBad = { industries: Array.from(st.industries), pillars: Array.from(st.pillars),
    modules: Object.keys(st.modulesByPillar).reduce((o, p) => { o[p] = Array.from(st.modulesByPillar[p]); return o; }, {}) };
  out.notHash = api.parseSelectionHash('#other=1');

  // results on the real catalogue
  api.applySelection({ industries: ['Other'], pillars: ['ERP', 'CX'], modules: { ERP: ['Financials'] } });
  const r = api.getResults().res;
  out.results = { total: r.totalCount, unverified: r.unverifiedPillars, nothing: r.pillarsWithNothing };
  out.expectedFinancials = catalogue.changes.filter((c) => (c.ui_modules.ERP || []).indexOf('Financials') !== -1).length;
  api.applySelection({ industries: ['Other'], pillars: ['HCM'], modules: {} });
  out.hcmNoModules = { nothing: api.getResults().res.pillarsWithNothing, canContinue: api.canContinueStep3() };
  api.applySelection({ industries: ['Other'], pillars: ['CX'], modules: {} });
  out.cxOnly = { canContinue: api.canContinueStep3(), unverified: api.getResults().res.unverifiedPillars };
  out.erpModulesOffered = api.modulesWithRows('ERP');
  out.deadOffered = ['ERP', 'SCM', 'HCM'].map((p) => api.modulesWithRows(p).filter((m) => /^Other /.test(m)));

  // relevance notes: exact name, alias, none
  out.rel = {
    exact: !!api.relevanceFor('ERP', 'Financials'),
    alias: !!api.relevanceFor('SCM', 'Inventory Management'),
    aliasRisk: !!api.relevanceFor('ERP', 'Risk Management (Redwood)'),
    none: api.relevanceFor('SCM', 'Demand Management'),
  };
  out.aliasesOk = Object.keys(relevance._aliases || {}).filter((p) => p !== '_note').every((p) =>
    Object.keys(relevance._aliases[p]).every((k) => api.MODULES_BY_PILLAR[p].indexOf(k) !== -1 && !!relevance[p][relevance._aliases[p][k]]));
  out.vocab = { pillars: api.PILLARS, industries: api.INDUSTRIES, modules: api.MODULES_BY_PILLAR };
  // VAPT-038: idle reset clears a typed-but-unsent email, the selection and the saved state
  api.applySelection({ industries: ['Manufacturing'], pillars: ['ERP'], modules: { ERP: ['Financials'] } });
  st.lead.work_email = 'visitor@example.com'; st.consent = true; st.step = 4;
  store['evt26d.v2'] = JSON.stringify({ v: 2, step: 4, email: 'visitor@example.com' });
  api.idleTouch();
  const t0 = api.idleLast();
  const early = api.idleCheck(t0 + api.IDLE_MS - 1);
  const keptEmail = st.lead.work_email;
  const fired = api.idleCheck(t0 + api.IDLE_MS + 1);
  out.idle = { ms: api.IDLE_MS, early, keptEmail, fired, email: st.lead.work_email, consent: st.consent, step: st.step,
    industries: st.industries.size, pillars: st.pillars.size, stored: Object.prototype.hasOwnProperty.call(store, 'evt26d.v2'),
    again: api.idleCheck(api.idleLast() + api.IDLE_MS + 1) };
  process.stdout.write(JSON.stringify(out));
}));
