"use strict";

// Release Explorer (2026-10-25): every change in one Oracle release, by pillar and module,
// down to a full page per change. The server only serves data (core/release_explorer.py);
// every count on screen is counted here from the rows it returns, so a number and the list
// behind it cannot disagree. 26D only for now.
//
// Views: Overview, All changes, Opt-in, AI and agents, Testing, Geographic, Tax and compliance.
// Selecting a change opens its own page inside this one (back returns to the same list, filters
// and scroll intact). Screenshots sit behind login, so they are fetched with the session header
// and shown from blob URLs; the session token never goes in a URL.

const RX_RELEASE = '26D';
const RX_TYPE = { new_functionality: 'New', functional_enhancement: 'Enhanced', existing_behavior_change: 'Behaviour change',
                  deprecation_removal: 'Removed or deprecated', unclear: 'Unclear', maintenance_technical: 'Technical',
                  unclassified: 'Not yet classified' };
const RX_ACTION = { opt_in_decision: 'Decide: opt in', setup_or_configure: 'Configure', mandatory_action: 'Act before Production',
                    review: 'Review', none_stated: 'No action stated', unclear: 'Unclear' };
const RX_PRIO = { high: 'Regression first', medium: 'Cover the changed flow', low: 'Watch', none: 'No testing needed', unrated: 'Not yet rated' };
const RX_COVER = { new_coverage: 'New test coverage', regression_review: 'Review existing regression', both: 'New coverage and regression review', none: 'None' };
const RX_LENS = { needs: 'Needs action', ai: 'AI and agentic', agentic: 'AI agents only', redwood: 'Redwood UI', integ: 'Integration and API',
                  sec: 'Security and roles', optin: 'Opt in', ox: 'Opt-in ends with 26D', report: 'Reporting', workflow: 'Workflow and approvals' };
const RX_PILLARS = [['', 'All pillars'], ['ERP', 'ERP'], ['SCM', 'SCM'], ['HCM', 'HCM'], ['Industries', 'Industries']];
const RX_TABS = [['overview', 'Overview'], ['changes', 'All changes'], ['optin', 'Opt-in'], ['ai', 'AI and agents'],
                 ['testing', 'Testing'], ['geo', 'Geographic'], ['tax', 'Tax and compliance']];
const RX_SEC_TITLE = { overview: 'What Oracle says', enable: 'Steps to enable and configure', tips: 'Tips and considerations',
                       access: 'Access requirements', resources: 'Key resources' };
const RX_AN_LABEL = {
  what_changed: 'What changed', customer_impact_rationale: 'Why it matters to a customer', customer_action: 'Action called for',
  customer_impact_areas: 'Areas affected', test_risk_rationale: 'Testing risk', test_objective: 'What a test should prove',
  impacted_business_process: 'Business process', ai_what_it_does: 'What the AI does', ai_oracle_provided: 'AI provided by Oracle',
  ai_customer_extensible: 'Customer can extend the AI', ai_changes_existing_workflow: 'Changes an existing workflow',
  ai_customer_setup_required: 'AI needs customer setup', integration_summary: 'Integration change', integration_customer_note: 'What integrations teams should do',
  integration_touches: 'Interfaces touched', security_summary: 'Security change', security_kind: 'Security type', reporting_summary: 'Reporting change',
  workflow_summary: 'Workflow change', redwood_ui_change_kind: 'Redwood UI change', redwood_navigation_changed: 'Navigation changed',
  redwood_locator_risk_note: 'UI automation risk', oracle_tags: 'Oracle tags', image_evidence: 'What the screenshots add',
  analyst_notes: 'Analyst notes', confidence: 'Classification confidence',
};

const rx = {
  loaded: false, rows: [], pillar: '', tab: 'overview', openId: null, seq: 0,
  f: { q: '', type: '', action: '', prio: '', lens: '', module: '', area: '', route: '', scale: '', geo: '', taxterm: '' },
  shown: 40, detailCache: {}, blobs: [], blobCache: {}, lastScroll: 0, detailTab: 'summary', focusTitle: false, leaveBound: false, searchTimer: null,
};

function _rxEsc(v) { return escapeHtml(v == null ? '' : String(v)); }
function _rxEl(id) { return document.getElementById(id); }
function _rxPlural(n, one, many) { return n === 1 ? one : many; }
async function _rxJson(path) {
  let res;
  try { res = await _apiFetch(path); } catch (e) { throw new Error(window.F2UI ? F2UI.friendlyError(e) : e.message); }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try { const b = await res.json(); if (typeof b.detail === 'string') detail = b.detail; } catch (e) { /* non-JSON error body */ }
    const err = new Error(detail); err.status = res.status; throw err;
  }
  return res.json();
}

function _rxKeep(el, fn) { if (window.F2UI) F2UI.keepFocus(el, fn); else fn(); }

// Oracle's impact scale appears with inconsistent casing in the data ("Small Scale" and
// "Large Scale" next to "Small scale" and "Larger scale"). Counted as written, they split into
// separate buckets and 7 changes fell out of the Overview's three scale tiles. This is the same
// normalisation the public export applies.
const RX_SCALE_FIX = { 'small scale': 'Small scale', 'large scale': 'Larger scale', 'larger scale': 'Larger scale' };
// Changes Oracle's advisory pages list without a pillar arrive tagged to ERP, SCM and HCM at once, which put
// Manufacturing under ERP. Give those the pillar their product area belongs to.
const RX_EXT_PILLAR = {
  'Inventory Management': ['SCM'], 'Advanced Inventory Management': ['SCM'], 'Manufacturing': ['SCM'], 'Maintenance': ['SCM'],
  'Pricing': ['SCM'], 'Supply Chain Financial Orchestration': ['SCM'], 'E-Signatures and E-Records': ['SCM'],
  'Planning, Scheduling, and Forecasting': ['ERP'], 'Resource Management': ['ERP'], 'Asset Acquisition, Maintenance, and Lease': ['ERP'],
  'Common Procurement': ['SCM'],
};
// Oracle's register files Procurement, Sourcing and Supplier changes under ERP as well as SCM, but they are not
// finance: Oracle's own readiness notes keep them with Supply Chain. The ERP view is for financial, project and
// risk changes only, so these stay under SCM.
const RX_NOT_ERP_AREAS = { 'Procurement': 1, 'Self Service Procurement': 1, 'Common Procurement': 1 };
function _rxNormalize(r) {
  if (r.sh === 'ext' && r.p && r.p.length === 3 && RX_EXT_PILLAR[r.a]) r.p = RX_EXT_PILLAR[r.a].slice();
  if (RX_NOT_ERP_AREAS[r.a] && r.p.indexOf('ERP') > -1) { r.p = r.p.filter((x) => x !== 'ERP'); if (r.p.indexOf('SCM') < 0) r.p.push('SCM'); }
  const k = String(r.oi || '').toLowerCase(); if (RX_SCALE_FIX[k]) r.oi = RX_SCALE_FIX[k]; }

// ── data helpers ─────────────────────────────────────────────────────────────

function _rxLensHit(r, k) {
  switch (k) {
    case 'needs': return !r.nc && r.oe !== 'None';   // the Overview's "Needs action" count, as a list
    case 'ai': return !!r.ai;
    case 'agentic': return !!r.ag;
    case 'redwood': return !!r.rw;
    case 'integ': return !!r.ig;
    case 'sec': return !!r.se;
    case 'optin': return r.oe.indexOf('Opt In') === 0;
    case 'ox': return r.ox === '26D';
    case 'report': return !!r.re;
    case 'workflow': return !!r.wf;
  }
  return true;
}
function _rxInPillar(r) { return !rx.pillar || r.p.indexOf(rx.pillar) > -1; }
function _rxTabPred(r) {
  if (rx.tab === 'optin') return r.oe.indexOf('Opt In') === 0;
  if (rx.tab === 'ai') return !!r.ai;
  if (rx.tab === 'geo') return r.geo && r.geo.length > 0;
  if (rx.tab === 'tax') return r.tx && r.tx.length > 0;
  return true;
}
// `skip` names a facet to ignore, so that facet's own option counts show what choosing it would give.
function _rxMatch(r, skip) {
  const f = rx.f;
  if (!_rxInPillar(r) || !_rxTabPred(r)) return false;
  if (skip !== 'module' && f.module && r.m !== f.module) return false;
  if (skip !== 'area' && f.area && r.a !== f.area) return false;
  if (skip !== 'type' && f.type && r.t !== f.type) return false;
  if (skip !== 'action' && f.action && r.ca !== f.action) return false;
  if (skip !== 'prio' && f.prio && r.tp !== f.prio) return false;
  if (skip !== 'lens' && f.lens && !_rxLensHit(r, f.lens)) return false;
  if (skip !== 'route' && f.route && r.oe !== f.route) return false;
  if (skip !== 'scale' && f.scale && r.oi !== f.scale) return false;
  if (skip !== 'geo' && f.geo && !(r.geo || []).includes(f.geo)) return false;
  if (skip !== 'taxterm' && f.taxterm && !(r.tx || []).includes(f.taxterm)) return false;
  if (f.q) {
    const hay = r._hay || (r._hay = `${r.n} ${r.m} ${r.a} ${r.s}`.toLowerCase());
    if (hay.indexOf(f.q) < 0) return false;
  }
  return true;
}
function _rxScope() { return rx.rows.filter(_rxInPillar); }
function _rxCount(rows, fn) { const c = {}; rows.forEach((r) => { const k = fn(r); if (k != null && k !== '') c[k] = (c[k] || 0) + 1; }); return c; }
function _rxPct(n, t) { return t ? `${Number((100 * n / t).toFixed(1))}%` : '0%'; }
function _rxChip(cls, text) { return `<span class="rx-chip ${cls || ''}">${_rxEsc(text)}</span>`; }
function _rxRowChips(r) {
  let c = _rxChip(`t-${r.t}`, RX_TYPE[r.t] || r.t);
  if (r.nc) c += _rxChip('c-rel', 'Not yet classified');
  if (r.oe.indexOf('Opt In') === 0) c += _rxChip('c-opt', r.ox ? `Opt in, ends ${r.ox}` : 'Opt in');
  if (r.ai) c += _rxChip('c-ai', r.ag ? 'AI agent' : 'AI');
  if (!r.nc) c += _rxChip(`p-${r.tp}`, `Test: ${RX_PRIO[r.tp] || r.tp}`);
  if (r.tm) c += _rxChip('c-match', 'Test matched');
  return c;
}

// ── entry ────────────────────────────────────────────────────────────────────

function _rxShow(view) {
  ['loading', 'error', 'main', 'detail'].forEach((v) => { const el = _rxEl(`rx-view-${v}`); if (el) el.classList.toggle('hidden', v !== view); });
}

async function rxInit() {
  if (!rx.leaveBound && window.F2UI) { rx.leaveBound = true; F2UI.onPageLeave('release-explorer', _rxRelease); }
  if (rx.loaded && rx.rows.length) { if (rx.openId) return _rxShow('detail'); _rxShow('main'); return _rxRender(); }
  _rxShow('loading');
  try {
    // Release-wide reference: always every change in the release (project-relevant views are Release Analysis and Feature Adoption).
    const d = await _rxJson(`/api/release-explorer/${RX_RELEASE}`);
    rx.rows = d.rows; rx.rows.forEach(_rxNormalize); rx.loaded = true;
  } catch (e) {
    _rxEl('rx-view-error').innerHTML = `<div class="rx-state"><div class="rx-state-title">The release explorer could not be loaded</div><div class="rx-state-text">${_rxEsc(e.message)}</div><button class="btn btn-secondary" onclick="rxInit()">Try again</button></div>`;
    return _rxShow('error');
  }
  _rxShow('main');
  try { _rxRender(); } catch (e) {
    console.error('Release Explorer render failed', e);
    _rxEl('rx-view-error').innerHTML = `<div class="rx-state"><div class="rx-state-title">The release explorer could not be shown</div><div class="rx-state-text">Reload the page. If this continues, contact support.</div><button class="btn btn-secondary" onclick="rx.loaded=false;rxInit()">Try again</button></div>`;
    _rxShow('error');
  }
}

// A view chosen while a change is open (from the pane, the address, Back) closes the change first.
function _rxCloseDetail() {
  if (!rx.openId) return;
  rx.openId = null; _rxRelease(); _rxShow('main');
}
function rxSetPillar(p) { rx.pillar = p; rx.f.module = ''; rx.f.area = ''; rx.shown = 40; _rxRender(); }
function rxSetTab(t) { _rxCloseDetail(); rx.tab = t; rx.shown = 40; _rxResetFacets(); _rxRender(); }
function _rxResetFacets() { Object.keys(rx.f).forEach((k) => { rx.f[k] = ''; }); }
function rxGo(tab, facet, value) {
  _rxCloseDetail();
  rx.tab = tab; _rxResetFacets(); rx.shown = 40;
  if (facet) rx.f[facet] = value;
  _rxRender();
  const el = _rxEl('rx-body'); if (el) el.scrollIntoView({ block: 'start' });
}
function rxFacet(k, v) { rx.f[k] = v; rx.shown = 40; _rxRenderBody(); _rxRenderFacetBar(); }
function rxSearch(v) {
  rx.f.q = v.trim().toLowerCase(); rx.shown = 40;
  clearTimeout(rx.searchTimer);
  rx.searchTimer = setTimeout(_rxRenderList, 150);
}
function rxMore() {
  const from = rx.shown; rx.shown += 40; _rxRenderList();
  const next = document.querySelectorAll('#rx-list .rx-rowh')[from];
  if (next) next.focus();   // keyboard focus continues at the first new row
}
function rxClear() { _rxResetFacets(); rx.shown = 40; _rxRender(); }

function _rxRender() {
  const scope = _rxScope();
  _rxEl('rx-page-subtitle').textContent = `Oracle ${RX_RELEASE}: ${rx.rows.length} changes across ERP, SCM, HCM and Industries, read from Oracle’s readiness notes`;
  const counts = { '': rx.rows.length };
  RX_PILLARS.slice(1).forEach((p) => { counts[p[0]] = rx.rows.filter((r) => r.p.indexOf(p[0]) > -1).length; });
  _rxKeep(_rxEl('rx-pillars'), () => {
    const box = _rxEl('rx-pillars');
    box.setAttribute('role', 'group'); box.setAttribute('aria-label', 'Pillar');
    box.innerHTML = RX_PILLARS.map((p) => `<button type="button" class="rx-pill${rx.pillar === p[0] ? ' on' : ''}" data-f2-key="pill-${p[0] || 'all'}" aria-pressed="${rx.pillar === p[0]}" onclick="rxSetPillar(${jsArg(p[0])})">${_rxEsc(p[1])} <b>${counts[p[0]]}</b></button>`).join('') + '<span class="rx-note">Changes can belong to multiple pillars.</span>';
  });
  const tabCount = (k) => { const save = rx.tab; rx.tab = k; const n = scope.filter(_rxTabPred).length; rx.tab = save; return n; };
  _rxKeep(_rxEl('rx-tabs'), () => {
    _rxEl('rx-tabs').innerHTML = RX_TABS.map((t) => {
      const n = ['optin', 'ai', 'geo', 'tax'].includes(t[0]) ? ` <span>${tabCount(t[0])}</span>` : (t[0] === 'changes' ? ` <span>${scope.length}</span>` : '');
      return `<button type="button" role="tab" class="rx-tab${rx.tab === t[0] ? ' on' : ''}" data-f2-key="tab-${t[0]}" onclick="rxSetTab(${jsArg(t[0])})">${_rxEsc(t[1])}${n}</button>`;
    }).join('');
    if (window.F2UI) F2UI.enhanceTabs(_rxEl('rx-tabs'), { isSelected: (b) => b.classList.contains('on') });
  });
  _rxRenderBody();
}

function _rxRenderBody() {
  const el = _rxEl('rx-body');
  const t = rx.tab;
  if (t === 'overview') el.innerHTML = _rxOverview();
  else if (t === 'testing') el.innerHTML = _rxTesting() + _rxListShell();
  else if (t === 'geo') el.innerHTML = _rxGeoSummary() + _rxListShell();
  else if (t === 'tax') el.innerHTML = _rxTaxSummary() + _rxListShell();
  else el.innerHTML = _rxIntro() + _rxListShell();
  if (t !== 'overview') { _rxRenderFacetBar(); _rxRenderList(); }
}

// ── overview ─────────────────────────────────────────────────────────────────

function _rxTile(label, value, sub, onclick, tone) {
  return `<button type="button" class="rx-tile ${tone || ''}" ${onclick ? `onclick="${onclick}"` : 'disabled'}><span class="rx-tile-l">${_rxEsc(label)}</span><span class="rx-tile-v">${_rxEsc(value)}</span><span class="rx-tile-s">${_rxEsc(sub || '')}</span></button>`;
}
// One capitalisation rule for Oracle's enablement routes: sentence case, product names and acronyms kept.
function _rxRouteLabel(k) {
  if (k === 'None') return 'Switched on for you';
  const t = String(k == null ? '' : k).replace(/\s*\|\s*/g, ' plus ');
  let out = t.charAt(0) + t.slice(1).toLowerCase();
  [['visual builder', 'Visual Builder'], ['application composer', 'Application Composer'], ['rest apis', 'REST APIs'], ['bi subject', 'BI subject']].forEach(([a, b]) => { out = out.replace(new RegExp(a, 'i'), b); });
  return out;
}

// Every breakdown lists the largest first; "not stated / unclear / not yet classified" always sit last.
const _RX_LAST = new Set(['Unclear', 'Not yet classified', 'Not stated', 'No action stated', 'unclear', 'unclassified', 'none_stated', 'Not stated']);
function _rxSorted(items) {
  const last = (it) => (_RX_LAST.has(it[0]) || _RX_LAST.has(it[2]) ? 1 : 0);
  return items.slice().sort((a, b) => last(a) - last(b) || b[1] - a[1]);
}

function _rxBars(items, mx, onclickFn) {
  return _rxSorted(items).map(([label, n, key]) => `<button type="button" class="rx-bar" ${onclickFn ? `onclick="${onclickFn(key)}"` : 'disabled'}><span class="rx-bar-l">${_rxEsc(label)}</span><span class="rx-bar-t"><span class="rx-bar-f" style="width:${mx ? (n / mx) * 100 : 0}%"></span></span><span class="rx-bar-n">${n}</span></button>`).join('');
}

function _rxOverview() {
  const rows = _rxScope(), n = rows.length;
  if (!n) return '<div class="rx-state"><div class="rx-state-text">No changes in this pillar.</div></div>';
  const mods = new Set(rows.map((r) => r.m));
  const auto = rows.filter((r) => r.oe === 'None').length;
  const needs = rows.filter((r) => !r.nc && r.oe !== 'None').length;
  const nc = rows.filter((r) => r.nc).length;
  const ox = rows.filter((r) => r.ox === '26D').length;
  const optin = rows.filter((r) => r.oe.indexOf('Opt In') === 0).length;
  const ai = rows.filter((r) => r.ai).length, agents = rows.filter((r) => r.ag).length;
  const prio = _rxCount(rows, (r) => r.tp), scale = _rxCount(rows, (r) => r.oi), type = _rxCount(rows, (r) => r.t);
  const route = _rxCount(rows, (r) => r.oe), action = _rxCount(rows, (r) => r.ca);
  let h = '<div class="rx-tiles">';
  h += _rxTile('Total changes', n, `${mods.size} modules affected`, "rxGo('changes')");
  h += _rxTile('Switched on for you', auto, `Nothing to do · ${_rxPct(auto, n)}`, `rxGo('changes','route','None')`, 'good');
  h += _rxTile('Needs action', needs, `Setup, opt in or a decision · ${_rxPct(needs, n)}`, "rxGo('changes','lens','needs')", 'warn');
  h += _rxTile('Opt in', optin, ox ? `Off until turned on · ${ox} stop being optional in 26D` : 'Off until someone turns it on', "rxGo('optin')");
  h += _rxTile('AI and agents', ai, `${agents} are agents or agentic apps`, "rxGo('ai')", 'ai');
  h += '</div>';

  h += '<h3 class="rx-h3">Where to point the testing</h3><div class="rx-tiles three">';
  [['high', 'Regression first', 'A failure stops a core process or a financial, payroll or compliance result', 'bad'],
   ['medium', 'Cover the changed flow', 'New or changed flow that needs a targeted check', 'warn'],
   ['low', 'Watch', 'Informational or cosmetic. Tracked, not scripted', '']].forEach(([k, l, s, tone]) => {
    const c = k === 'low' ? (prio.low || 0) + (prio.none || 0) : (prio[k] || 0);
    h += _rxTile(l, c, s, `rxGo('changes','prio',${jsArg(k)})`, tone);
  });
  h += '</div>';

  if (prio.unrated) h += `<p class="rx-note">${prio.unrated} additional changes have no testing priority yet.</p>`;
  h += '<h3 class="rx-h3">Oracle’s own scale of impact</h3><div class="rx-tiles scale">';
  [['Larger scale', 'Major process changes'], ['Small scale', 'Minor process changes'], ['None', 'No process impact']].forEach(([k, s]) => {
    h += _rxTile(k, scale[k] || 0, `${s} · ${_rxPct(scale[k] || 0, n)}`, `rxGo('changes','scale',${jsArg(k)})`);
  });
  // any other classification Oracle uses (for example "Report") is shown, not dropped from the total
  Object.keys(scale).filter((k) => !['Larger scale', 'Small scale', 'None'].includes(k)).forEach((k) => {
    h += _rxTile(k, scale[k], `Other Oracle classification · ${_rxPct(scale[k], n)}`, `rxGo('changes','scale',${jsArg(k)})`);
  });
  h += '</div>';

  const lenses = [['ai', 'AI and agentic'], ['ox', 'Opt-in ends with 26D'], ['redwood', 'Redwood UI'], ['integ', 'Integration and API'], ['sec', 'Security and roles'], ['report', 'Reporting'], ['workflow', 'Workflow and approvals']]
    .map(([k, l]) => [l, rows.filter((r) => _rxLensHit(r, k)).length, k]);
  const advisoryNote = nc ? `<p class="rx-note"><b>${nc}</b> of these changes come from Oracle’s advisory pages that our local release notes did not include. They are shown with Oracle’s own wording and are not yet classified by type, action or testing priority.</p>` : '';
  const typeItems = Object.keys(RX_TYPE).filter((k) => type[k]).map((k) => [RX_TYPE[k], type[k], k]);
  const actionItems = Object.keys(RX_ACTION).filter((k) => action[k]).map((k) => [RX_ACTION[k], action[k], k]);
  const routeItems = Object.keys(route).sort((a, b) => route[b] - route[a]).map((k) => [_rxRouteLabel(k), route[k], k]);
  h += '<div class="rx-two">';
  h += `<div><h3 class="rx-h3">By change type</h3>${advisoryNote}<div class="rx-bars">${_rxBars(typeItems, Math.max(...typeItems.map((i) => i[1])), (k) => `rxGo('changes','type',${jsArg(k)})`)}</div></div>`;
  h += `<div><h3 class="rx-h3">What your team has to do</h3><div class="rx-bars">${_rxBars(actionItems, Math.max(...actionItems.map((i) => i[1])), (k) => `rxGo('changes','action',${jsArg(k)})`)}</div></div>`;
  h += `<div><h3 class="rx-h3">How each change reaches you (Oracle’s enablement)</h3><div class="rx-bars">${_rxBars(routeItems, Math.max(...routeItems.map((i) => i[1])), (k) => `rxGo('changes','route',${jsArg(k)})`)}</div></div>`;
  h += `<div><h3 class="rx-h3">Cross-cutting lenses</h3><p class="rx-note">A change can sit in several lenses, so these do not add up to the total.</p><div class="rx-bars">${_rxBars(lenses, Math.max(...lenses.map((i) => i[1])), (k) => `rxGo('changes','lens',${jsArg(k)})`)}</div></div>`;
  h += '</div>';

  // Impact by module: stacked by testing priority, each row opens that module's changes
  const byMod = {};
  rows.forEach((r) => { const m = byMod[r.m] || (byMod[r.m] = { high: 0, medium: 0, low: 0, unrated: 0, n: 0 }); m[r.tp === 'none' ? 'low' : r.tp]++; m.n++; });
  const modList = Object.keys(byMod).sort((a, b) => byMod[b].n - byMod[a].n).slice(0, 18);
  const mx = byMod[modList[0]].n;
  h += `<h3 class="rx-h3">Impact by module <span class="rx-h3-s">top ${modList.length} of ${Object.keys(byMod).length}, stacked by testing priority. Click one to open its changes.</span></h3><div class="rx-modchart">`;
  modList.forEach((m) => {
    const b = byMod[m], w = (x) => `${(x / mx) * 100}%`;
    h += `<button type="button" class="rx-mrow" onclick="rxGo('changes','module',${jsArg(m)})"><span class="rx-mname">${_rxEsc(m)}</span><span class="rx-mtrack"><span class="s-high" style="width:${w(b.high)}"></span><span class="s-med" style="width:${w(b.medium)}"></span><span class="s-low" style="width:${w(b.low)}"></span><span class="s-unrated" style="width:${w(b.unrated)}"></span></span><span class="rx-mn">${b.n}</span></button>`;
  });
  h += '</div><div class="rx-legend"><span><i class="s-high"></i>Regression first</span><span><i class="s-med"></i>Cover the changed flow</span><span><i class="s-low"></i>Watch</span><span><i class="s-unrated"></i>Not yet rated</span></div>';
  h += `<p class="rx-note">Source: Oracle’s ${RX_RELEASE} readiness notes. Oracle’s impact scale and enablement route are Oracle’s words. Change type, action, testing priority and the lenses are our classification of what each page says. Customer impact could not be judged from the text for ${rows.filter((r) => r.ci === 'UNKNOWN').length} changes here, and testing priority is a judgement, not a fact.</p>`;
  return h;
}

// ── list views ───────────────────────────────────────────────────────────────

function _rxIntro() {
  const t = rx.tab;
  if (t === 'optin') return '<p class="rx-lead">Oracle ships these switched off. Each needs a decision on whether and when to turn it on. Where Oracle states the release an opt-in stops being optional, it is shown as “ends” and on the change’s page. Opt-ins that end with 26D become mandatory with this update, so decide before then.</p>';
  if (t === 'ai') return '<p class="rx-lead">New AI capability this quarter. AI agents and AI-assisted workspaces need a decision from whoever owns the process, not a routine opt-in tick.</p>';
  return '';
}
function _rxListShell() { return '<div class="rx-facets" id="rx-facets"></div><div class="rx-sum" id="rx-sum" aria-live="polite"></div><div id="rx-list"></div>'; }

function _rxFacetOpts(skip, keyFn, labelFn, selected, order) {
  const pool = rx.rows.filter((r) => _rxMatch(r, skip));
  const c = _rxCount(pool, keyFn);
  const keys = order || Object.keys(c).sort((a, b) => c[b] - c[a]);
  return keys.filter((k) => c[k] || k === selected).map((k) => `<option value="${_rxEsc(k)}"${k === selected ? ' selected' : ''}>${_rxEsc(labelFn ? labelFn(k) : k)} (${c[k] || 0})</option>`).join('');
}
function _rxAlpha(skip, keyFn) {
  return Object.keys(_rxCount(rx.rows.filter((r) => _rxMatch(r, skip)), keyFn)).sort((a, b) => a.localeCompare(b));
}
function _rxSel(label, key, opts) {
  return `<select aria-label="${_rxEsc(label)}" data-f2-key="facet-${_rxEsc(key)}" onchange="rxFacet(${jsArg(key)}, this.value)"><option value="">${_rxEsc(label)}</option>${opts}</select>`;
}
function _rxRenderFacetBar() {
  const el = _rxEl('rx-facets'); if (!el) return;
  const f = rx.f;
  const lensKeys = Object.keys(RX_LENS);
  const lensCount = (k) => rx.rows.filter((r) => _rxMatch(r, 'lens') && _rxLensHit(r, k)).length;
  const lensOpts = lensKeys.map((k) => `<option value="${k}"${f.lens === k ? ' selected' : ''}>${RX_LENS[k]} (${lensCount(k)})</option>`).join('');
  _rxKeep(el, () => { el.innerHTML = `<input type="search" id="rx-q" placeholder="Search changes" value="${_rxEsc(f.q)}" oninput="rxSearch(this.value)" aria-label="Search changes">` +
    _rxSel('All types', 'type', _rxFacetOpts('type', (r) => r.t, (k) => RX_TYPE[k] || k, f.type, Object.keys(RX_TYPE))) +
    _rxSel('All actions', 'action', _rxFacetOpts('action', (r) => r.ca, (k) => RX_ACTION[k] || k, f.action, Object.keys(RX_ACTION))) +
    _rxSel('All priorities', 'prio', _rxFacetOpts('prio', (r) => r.tp, (k) => RX_PRIO[k] || k, f.prio, ['high', 'medium', 'low', 'none', 'unrated'])) +
    _rxSel('All lenses', 'lens', lensOpts) +
    _rxSel('All product areas', 'area', _rxFacetOpts('area', (r) => r.a, null, f.area, _rxAlpha('area', (r) => r.a))) +
    _rxSel('All modules', 'module', _rxFacetOpts('module', (r) => r.m, null, f.module, _rxAlpha('module', (r) => r.m))) +
    _rxSel('All enablement routes', 'route', _rxFacetOpts('route', (r) => r.oe, _rxRouteLabel, f.route)) +
    _rxSel('All impact scales', 'scale', _rxFacetOpts('scale', (r) => r.oi, null, f.scale)) +
    `<button type="button" class="rx-clear" onclick="rxClear()">Clear filters</button>` +
    `<button type="button" class="rx-clear" onclick="rxExportCsv()">Export CSV</button>`; });
}

function _rxActiveFilters() {
  const f = rx.f, out = [];
  if (f.q) out.push(`search “${f.q}”`);
  if (f.type) out.push(RX_TYPE[f.type] || f.type);
  if (f.action) out.push(RX_ACTION[f.action] || f.action);
  if (f.prio) out.push(`testing: ${RX_PRIO[f.prio] || f.prio}`);
  if (f.lens) out.push(RX_LENS[f.lens] || f.lens);
  if (f.module) out.push(`module ${f.module}`);
  if (f.area) out.push(`area ${f.area}`);
  if (f.route) out.push(f.route === 'None' ? 'switched on for you' : f.route);
  if (f.scale) out.push(`scale: ${f.scale}`);
  if (f.geo) out.push(`country ${f.geo}`);
  if (f.taxterm) out.push(`tax term ${f.taxterm}`);
  return out;
}

// The list as it is on screen (every filter applied), for a spreadsheet.
function rxExportCsv() {
  const list = rx._list || [];
  if (!window.F2UI || !list.length) return;
  const head = ['Change ID', 'Change', 'Pillars', 'Product area', 'Module', 'Type', 'Oracle enablement', 'Oracle impact scale', 'What your team does', 'Testing priority', 'Summary', 'Oracle documentation'];
  F2UI.downloadCsv(`release-explorer-${RX_RELEASE}-${list.length}-changes.csv`, [head].concat(list.map((r) => [
    r.id, r.n, r.p.join(' / '), r.a, r.m, RX_TYPE[r.t] || r.t, _rxRouteLabel(r.oe), r.oi,
    RX_ACTION[r.ca] || r.ca, r.nc ? 'Not yet classified' : (RX_PRIO[r.tp] || r.tp), r.s, r.u && r.u.indexOf('https://') === 0 ? r.u : ''])));
  F2UI.toast(`Exported ${list.length} ${_rxPlural(list.length, 'change', 'changes')}.`, 'ok');
}

function _rxRenderList() {
  const box = _rxEl('rx-list'); if (!box) return;
  const list = rx.rows.filter((r) => _rxMatch(r, ''));
  rx._list = list;
  const tc = _rxCount(list, (r) => r.t);
  const parts = Object.keys(tc).sort((a, b) => tc[b] - tc[a]).map((k) => `${tc[k]} ${(RX_TYPE[k] || k).toLowerCase()}`);
  const scope = rx.f.module || rx.pillar || 'all pillars';
  _rxEl('rx-sum').innerHTML = `<b>${list.length}</b> ${_rxPlural(list.length, 'change', 'changes')} in ${_rxEsc(scope)}${parts.length ? ` <span>${_rxEsc(parts.join(' · '))}</span>` : ''}${_rxActiveFilters().length ? ` <span>Filtered by ${_rxEsc(_rxActiveFilters().join(', '))}.</span>` : ''}`;
  let h = list.slice(0, rx.shown).map((r) => `<div class="rx-row"><button type="button" class="rx-rowh" data-id="${_rxEsc(r.id)}" onclick="rxOpen(${jsArg(r.id)})">` +
    `<span class="rx-rn">${_rxEsc(r.n)}</span><span class="rx-rs">${_rxEsc(r.s)}</span>` +
    `<span class="rx-rm">${_rxEsc(r.m)}${r.p.length > 1 ? ` · ${_rxEsc(r.p.join(', '))}` : ''}${r.im ? ` · ${r.im} screenshots` : ''}</span>` +
    `<span class="rx-rc">${_rxRowChips(r)}</span></button></div>`).join('');
  if (!list.length) h = '<div class="rx-state"><div class="rx-state-text">No changes match. Clear a filter to widen it.</div></div>';
  if (list.length > rx.shown) h += `<button type="button" class="rx-more" onclick="rxMore()">Show ${Math.min(40, list.length - rx.shown)} more of ${list.length - rx.shown}</button>`;
  box.innerHTML = h;
}

// ── testing, geographic, tax ─────────────────────────────────────────────────

function _rxTestType(key) {
  const acronyms = { e2e: 'E2E', ui: 'UI', api: 'API', ai: 'AI', redwood: 'Redwood' };
  return key.split('_').map((word, i) => acronyms[word] || (i ? word : word.charAt(0).toUpperCase() + word.slice(1))).join(' ');
}
function _rxTesting() {
  const rows = _rxScope();
  const matched = rows.filter((r) => r.tm > 0).length;
  const gap = rows.filter((r) => (r.tp === 'high' || r.tp === 'medium') && !r.tm).length;
  const types = _rxCount(rows.flatMap((r) => r.tt.map((t) => ({ t }))), (x) => x.t);
  const typeItems = Object.keys(types).sort((a, b) => types[b] - types[a]).map((k) => [_rxTestType(k), types[k], k]);
  let h = '<p class="rx-lead">What each change needs tested, and how much of it our generated test library already covers. A change with no match is new coverage to write, not a failure of the match.</p>';
  h += '<div class="rx-tiles">';
  h += _rxTile('Changes to test', rows.filter((r) => r.tp !== 'none' && r.tp !== 'unrated').length, 'Anything with a testing priority', '');
  h += _rxTile('Regression first', rows.filter((r) => r.tp === 'high').length, 'Highest risk if it breaks', "rxGo('testing','prio','high')", 'bad');
  h += _rxTile('Test in our library', matched, `${_rxPct(matched, rows.length)} of changes have a related test`, '', 'good');
  h += _rxTile('Coverage to write', gap, 'High or medium priority with no related test', '', 'warn');
  h += '</div>';
  h += `<div><h3 class="rx-h3">Test types called for</h3><div class="rx-bars">${_rxBars(typeItems, typeItems.length ? typeItems[0][1] : 0)}</div></div>`;
  h += '<div><h3 class="rx-h3">How to read the match</h3><p class="rx-note">Related tests come from our generated library by meaning, then a stricter second pass. A <b>Matched</b> label is a strong fit. <b>Related</b> means close but worth reading before you reuse it.</p></div>';
  h += '<h3 class="rx-h3">Changes by priority</h3>';
  return h;
}

function _rxGeoSummary() {
  const rows = _rxScope().filter((r) => r.geo && r.geo.length);
  const c = _rxCount(rows.flatMap((r) => r.geo.map((g) => ({ g }))), (x) => x.g);
  const items = Object.keys(c).sort((a, b) => c[b] - c[a]).map((k) => [k, c[k], k]);
  let h = '<p class="rx-lead">Changes that name a country, taken from the change title, its module (for example Payroll for Ireland) and Oracle’s opening paragraphs. Oracle does not publish a country field, so this is read from its wording and will miss a change that only says “localization” without naming one.</p>';
  if (!items.length) return h + '<div class="rx-state"><div class="rx-state-text">No country-specific changes in this pillar.</div></div>';
  h += `<div class="rx-bars rx-geo">${_rxBars(items, items[0][1], (k) => `rxFacet('geo', ${jsArg(k)})`)}</div>`;
  return h;
}

function _rxTaxSummary() {
  const rows = _rxScope().filter((r) => r.tx && r.tx.length);
  const c = _rxCount(rows.flatMap((r) => r.tx.map((t) => ({ t }))), (x) => x.t);
  const items = Object.keys(c).sort((a, b) => c[b] - c[a]).map((k) => [k, c[k], k]);
  let h = '<p class="rx-lead">Changes whose title, module or summary mention tax, VAT, withholding, statutory, legislative or e-invoicing terms. Read from Oracle’s wording, so a compliance change that never uses these words is not here.</p>';
  if (!items.length) return h + '<div class="rx-state"><div class="rx-state-text">No tax or compliance changes in this pillar.</div></div>';
  h += `<div class="rx-bars rx-geo">${_rxBars(items, items[0][1], (k) => `rxFacet('taxterm', ${jsArg(k)})`)}</div>`;
  return h;
}

// ── change page ──────────────────────────────────────────────────────────────

function _rxRelease() { rx.blobs.forEach((u) => URL.revokeObjectURL(u)); rx.blobs = []; rx.blobCache = {}; }

async function rxOpen(id) {
  rx.lastScroll = window.scrollY; rx.openId = id; rx.detailTab = 'summary'; rx.focusTitle = true;
  const row = rx.rows.find((r) => r.id === id);
  _rxShow('detail');
  if (typeof _syncUrl === 'function') _syncUrl();   // the change has its own address: /app/release-explorer/<view>/<change id>
  window.scrollTo(0, 0);
  _rxEl('rx-view-detail').innerHTML = `<div class="rx-state"><div class="rx-state-text">Loading ${_rxEsc(row ? row.n : 'change')}…</div></div>`;
  try {
    if (!rx.detailCache[id]) rx.detailCache[id] = await _rxJson(`/api/release-explorer/${RX_RELEASE}/changes/${encodeURIComponent(id)}`);
  } catch (e) {
    _rxEl('rx-view-detail').innerHTML = `<div class="rx-state"><div class="rx-state-title">That change could not be loaded</div><div class="rx-state-text">${_rxEsc(e.message)}</div><button class="btn btn-secondary" onclick="rxBack()">Back to the list</button></div>`;
    return;
  }
  _rxRenderDetail();
}

function rxBack() {
  const backId = rx.openId;
  rx.openId = null; _rxRelease();
  _rxShow('main'); _rxRender();
  if (typeof _syncUrl === 'function') _syncUrl();
  window.scrollTo(0, rx.lastScroll || 0);
  const row = backId && document.querySelector(`#rx-list .rx-rowh[data-id="${CSS.escape(backId)}"]`);
  if (row) row.focus({ preventScroll: true });
}

function rxDetailTab(t) { rx.detailTab = t; _rxRenderDetail(); }

// Oracle's tables reach us flattened onto one line ("| A | B | | --- | --- | | x | y |"). Rebuild them as real
// tables; anything before or after the table stays as text.
function _rxTable(text) {
  if (!/\|\s*:?-{3,}:?\s*\|/.test(text)) return null;
  const at = text.indexOf('|');
  const before = text.slice(0, at).trim();
  const cells = text.slice(at).split('|').map((x) => x.trim());
  if (cells[0] === '') cells.shift();
  // Text after the last pipe is not a cell: Oracle's own "+ point" notes follow some tables.
  let after = '';
  if (!/\|\s*$/.test(text) && cells.length) after = cells.pop();
  const n = cells.filter((x) => /^:?-{3,}:?$/.test(x)).length;
  if (n < 1 || cells.length < n * 2) return null;
  let i = 0;
  const row = () => { const r = cells.slice(i, i + n); i += n; if (cells[i] === '') i += 1; return r; };
  const head = row();
  const sep = row();
  if (!sep.every((x) => /^:?-{3,}:?$/.test(x))) return null;
  const body = [];
  while (i < cells.length && cells.slice(i).some((x) => x !== '')) {
    const r = row();
    if (r.length < n) { body.push(r.concat(Array(n - r.length).fill(''))); break; }
    body.push(r);
  }
  const html = '<div class="rx-tablewrap"><table class="rx-table"><thead><tr>' + head.map((c) => `<th>${_rxEsc(c)}</th>`).join('') +
    '</tr></thead><tbody>' + body.map((r) => '<tr>' + r.map((c) => `<td>${_rxEsc(c)}</td>`).join('') + '</tr>').join('') + '</tbody></table></div>';
  const notes = after.split(/(?:^|\s)\+\s/).map((x) => x.replace(/\s*\+\s*$/, '').trim()).filter(Boolean);
  return (before ? `<p>${_rxEsc(before)}</p>` : '') + html + (notes.length ? `<ul>${notes.map((x) => `<li>${_rxEsc(x)}</li>`).join('')}</ul>` : '');
}
function _rxBlocks(list) {
  return list.map((b) => {
    if (b[0] === 'p') return _rxTable(b[1]) || `<p>${_rxEsc(b[1])}</p>`;
    if (b[0] === 'h') return `<h5>${_rxEsc(b[1])}</h5>`;
    if (b[0] === 'ol') return `<ol>${b[1].map((x) => `<li>${_rxEsc(x)}</li>`).join('')}</ol>`;
    if (b[0] === 'ul') return `<ul>${b[1].map((x) => `<li>${_rxEsc(x)}</li>`).join('')}</ul>`;
    return '';
  }).join('');
}
function _rxFact(label, value) { return value ? `<div class="rx-fact"><span class="rx-fact-l">${_rxEsc(label)}</span><span class="rx-fact-v">${_rxEsc(value)}</span></div>` : ''; }

function _rxRenderDetail() {
  const id = rx.openId, data = rx.detailCache[id]; if (!data) return;
  const r = data.row, d = data.detail;
  const shots = [];
  Object.keys(d.sec).forEach((k) => d.sec[k].forEach((b) => { if (b[0] === 'img') shots.push(b); }));
  const tabs = [['summary', 'Summary'], ['full', 'Full Oracle details'], ['shots', `Screenshots${shots.length ? ` (${shots.length})` : ''}`],
                ['tests', `Test scenarios${d.tc.length ? ` (${d.tc.length})` : ''}`], ['analysis', 'Our analysis']];
  let h = `<button type="button" class="rx-back" onclick="rxBack()">&larr; Back to the list</button>`;
  h += `<div class="rx-hero"><h2 class="rx-title" id="rx-detail-title" tabindex="-1">${_rxEsc(r.n)}</h2><p class="rx-hero-s">${_rxEsc(r.s)}</p><div class="rx-hero-chips">`;
  h += _rxChip('', r.id) + _rxChip('', r.m) + _rxRowChips(r);
  if (r.geo && r.geo.length) h += _rxChip('', r.geo.join(', '));
  h += '</div>';
  if (r.u && r.u.indexOf('https://') === 0) h += `<a class="rx-oracle" href="${_rxEsc(r.u)}" target="_blank" rel="noopener">View Oracle documentation &rarr;</a>`;
  h += '</div>';
  h += `<div class="rx-tabs rx-dtabs" role="tablist">${tabs.map((t) => `<button type="button" role="tab" class="rx-tab${rx.detailTab === t[0] ? ' on' : ''}" data-f2-key="dtab-${t[0]}" onclick="rxDetailTab(${jsArg(t[0])})">${_rxEsc(t[1])}</button>`).join('')}</div>`;
  h += `<div class="rx-dbody" id="rx-dbody">${_rxDetailPane(r, d, shots)}</div>`;
  _rxKeep(_rxEl('rx-view-detail'), () => { _rxEl('rx-view-detail').innerHTML = h; });
  if (window.F2UI) F2UI.enhanceTabs(document.querySelector('#rx-view-detail .rx-dtabs'), { isSelected: (b) => b.classList.contains('on') });
  if (rx.focusTitle) { rx.focusTitle = false; _rxEl('rx-detail-title')?.focus({ preventScroll: true }); }
  if (rx.detailTab === 'shots') _rxLoadShots(id, shots);
}

function _rxDetailPane(r, d, shots) {
  const t = rx.detailTab;
  if (t === 'full') {
    let h = '';
    ['overview', 'enable', 'tips', 'access', 'resources'].forEach((k) => {
      if (d.sec[k]) h += `<section class="rx-sec"><h4>${RX_SEC_TITLE[k]}</h4>${_rxBlocks(d.sec[k])}</section>`;
    });
    return h || '<div class="rx-state"><div class="rx-state-text">Oracle has no separate write-up for this item in its readiness notes. The summary tab has what Oracle lists.</div></div>';
  }
  if (t === 'shots') {
    if (!shots.length) return '<div class="rx-state"><div class="rx-state-text">None.</div></div>';
    return `<div class="rx-shots">${shots.map((b, i) => `<figure class="rx-shot"><a data-rx-shot="${i}" target="_blank" rel="noopener" title="Open full-size screenshot in a new tab"><img alt="${_rxEsc(b[2])}" data-src="${_rxEsc(b[1])}"><span class="rx-shot-open">View full size ↗</span></a><figcaption aria-hidden="true">${_rxEsc(b[2])}</figcaption></figure>`).join('')}</div><p class="rx-note">Screenshots are from Oracle’s ${RX_RELEASE} readiness notes.</p>`;
  }
  if (t === 'tests') {
    let h = '<div class="rx-tests"><div><h4>From our test library</h4>';
    if (d.tc.length) {
      h += d.tc.map((x) => { const strong = x.k >= 3; return `<div class="rx-tc"><div class="rx-tc-n">${x.tid ? `<span class="rx-tc-id">${_rxEsc(x.tid)}</span> ` : ''}${_rxEsc(x.n)}</div><div class="rx-tc-m">${_rxChip(strong ? 'c-match' : 'c-rel', strong ? 'Matched' : 'Related, review before reuse')}${x.ty ? _rxChip('', x.ty) : ''}${x.p ? _rxChip('', x.p) : ''}${_rxChip('', `${x.s} steps`)}${x.m ? _rxChip('', x.m) : ''}</div></div>`; }).join('');
    } else h += '<div class="rx-gap"><b>No matching test yet.</b> Nothing in our generated library covers this change closely enough to reuse, so it is new coverage to write.</div>';
    h += '</div><div><h4>Scenario to cover</h4>';
    h += `<p>${_rxEsc(r.to || 'No specific test objective was derived for this change.')}</p>`;
    h += `<p class="rx-meta">Priority: ${_rxEsc(RX_PRIO[r.tp] || r.tp)} · ${_rxEsc(RX_COVER[r.tc] || '')}</p>`;
    if (r.tt.length) h += `<p class="rx-meta">Test types: ${_rxEsc(r.tt.map(_rxTestType).join(', '))}</p>`;
    if (r.bp) h += `<p class="rx-meta">Business process: ${_rxEsc(r.bp)}</p>`;
    return `${h}</div></div>`;
  }
  if (t === 'analysis') {
    const keys = Object.keys(RX_AN_LABEL).filter((k) => d.an && d.an[k] != null && d.an[k] !== '');
    if (!keys.length) return '<div class="rx-state"><div class="rx-state-text">No further analysis was recorded for this change.</div></div>';
    return `<div class="rx-facts one">${keys.map((k) => _rxFact(RX_AN_LABEL[k], String(d.an[k]).replace(/_/g, ' '))).join('')}</div><p class="rx-note">Our reading of Oracle’s page. Each statement was checked against a quote from the source text.</p>`;
  }
  // summary
  let h = '<div class="rx-facts">';
  h += _rxFact('Pillar', r.p.join(', ')) + _rxFact('Product area', r.a) + _rxFact('Module', r.m);
  h += _rxFact('Introduced in', `Oracle ${RX_RELEASE}`) + _rxFact('Change type', RX_TYPE[r.t] || r.t);
  h += _rxFact('Oracle enablement', _rxRouteLabel(r.oe)) + _rxFact('Oracle scale of impact', r.oi);
  h += _rxFact('What your team does', RX_ACTION[r.ca] || r.ca) + _rxFact('Customer impact (our reading)', r.ci && r.ci !== 'UNKNOWN' ? r.ci.toLowerCase() : '');
  h += _rxFact('Business process', r.bp) + _rxFact('Countries named', (r.geo || []).join(', '));
  h += _rxFact('Opt-in ends with', r.ox ? `Oracle ${r.ox}` : '') + _rxFact('Tax terms', (r.tx || []).join(', ')) + _rxFact('Redwood UI automation risk', r.rw && r.rr !== 'none' ? r.rr : '');
  h += '</div>';
  if (d.ok) h += _rxAdvisory(d.ok);
  return h;
}
function _rxAdvisory(ok) {
  let h = '<h4 class="rx-adv-h">From Oracle’s advisory pages</h4><div class="rx-facts">';
  h += _rxFact('Affected objects', (ok.affected_objects || []).join(', '));
  h += _rxFact('Impacted business processes', (ok.business_processes || []).join(', '));
  h += _rxFact('Impacted regions', (ok.regions || []).join(', '));
  h += _rxFact('Oracle modules', (ok.oracle_modules || []).join(', '));
  h += _rxFact('Opt-in expires', ok.opt_in_expires);
  h += _rxFact('Introduced in', ok.introduction_release);
  h += '</div>';
  if ((ok.recommended_actions || []).length) h += `<h4 class="rx-adv-h">Recommended actions</h4><ol class="rx-actions">${ok.recommended_actions.map((a) => `<li>${_rxEsc(a)}</li>`).join('')}</ol>`;
  return h;
}

async function _rxLoadShots(id, shots) {
  const imgs = Array.from(document.querySelectorAll('#rx-dbody img[data-src]'));
  const cache = rx.blobCache[id] || (rx.blobCache[id] = {});
  const queue = imgs.slice();
  // Three at a time; a screenshot already fetched for this change is reused when the tab is revisited.
  const worker = async () => {
    while (queue.length) {
      const img = queue.shift();
      if (rx.openId !== id || !document.contains(img)) return;
      const name = img.getAttribute('data-src').split('/')[1];
      try {
        if (!cache[name]) {
          const res = await _apiFetch(`/api/release-explorer/${RX_RELEASE}/changes/${encodeURIComponent(id)}/images/${encodeURIComponent(name)}`);
          if (!res.ok) throw new Error('image');
          cache[name] = URL.createObjectURL(await res.blob());
          rx.blobs.push(cache[name]);
        }
        if (document.contains(img)) { img.src = cache[name]; if (img.parentNode) img.parentNode.href = cache[name]; }
      } catch (e) { img.alt = `${img.alt} (could not be loaded)`; }
    }
  };
  await Promise.all([worker(), worker(), worker()]);
}
