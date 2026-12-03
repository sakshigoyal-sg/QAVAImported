"use strict";

// Feature Adoption (2026-10-04): what a release's new features mean for one
// project. The server does all the assessing (core/feature_adoption.py); this
// page renders one response and filters it in the browser. Every number on
// screen is read from, or counted out of, that response.
//
// Review state (marked for review / already adopted / action created /
// dismissed) is UI-level only, kept per project and release in localStorage,
// with an in-memory fallback when storage is unavailable.

const FA_REL = {
  RELEVANT:             { label: 'Relevant',             tone: 'blue',   icon: 'check' },
  REVIEW_REQUIRED:      { label: 'Review required',      tone: 'amber',  icon: 'clock' },
  POTENTIALLY_RELEVANT: { label: 'Potentially relevant', tone: 'purple', icon: 'help' },
  ALREADY_ADOPTED:      { label: 'Already adopted',      tone: 'green',  icon: 'done' },
  NOT_RELEVANT:         { label: 'Not relevant',         tone: 'grey',   icon: 'minus' },
};
const FA_REL_ORDER = ['RELEVANT', 'REVIEW_REQUIRED', 'POTENTIALLY_RELEVANT', 'ALREADY_ADOPTED', 'NOT_RELEVANT'];
const FA_CHIPS = [
  { key: 'ALL', label: 'All features' },
  { key: 'RELEVANT', label: 'Relevant' },
  { key: 'POTENTIALLY_RELEVANT', label: 'Potentially relevant' },
  { key: 'REVIEW_REQUIRED', label: 'Review required' },
  { key: 'ALREADY_ADOPTED', label: 'Already adopted' },
  { key: 'NOT_RELEVANT', label: 'Not relevant' },
];
const FA_REC_TONE = { 'Adopt': 'green', 'Review First': 'amber', 'Consider': 'blue', 'Monitor': 'grey', 'No Action': 'muted' };
const FA_RISK_TONE = { Low: 'green', Medium: 'amber', High: 'red', Critical: 'red' };
const FA_LEVEL_N = { None: 0, Low: 1, Medium: 2, High: 3 };
const FA_DIM_LABEL = {
  configuration: 'Configuration', security: 'Security', business_rules: 'Business rules', workflow: 'Workflow', data: 'Data',
  integration: 'Integration', reports: 'Reports', extensions: 'Extensions', personalizations: 'Personalizations',
};
const FA_STATE_LABEL = { review: 'Marked for review', adopted: 'Marked as already adopted', action: 'Flagged for follow-up', dismissed: 'Dismissed' };
const FA_PAGE = 100;   // rows shown before "Show more": a full release has 600+ features
const FA_ICONS = {
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 114 2c-.9.6-1.5 1-1.5 2M12 16.5v.01"/>',
  done: '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.5 2.5 4.5-5"/>',
  minus: '<circle cx="12" cy="12" r="9"/><path d="M8 12h8"/>',
  list: '<path d="M4 7h16M4 12h16M4 17h10"/>',
  alert: '<path d="M12 8v5M12 16.5v.01"/><path d="M10.3 3.9L2.4 17.5A2 2 0 004.1 20.5h15.8a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z"/>',
  clockEffort: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  flag: '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
};

const fa = {
  loaded: false, projects: [], projectId: null, release: null, data: null,
  crit: {}, actionLabel: '', openId: null, lastFocus: null, lastId: null, seq: 0, loading: false, memState: {}, limit: FA_PAGE,
  trap: null, searchTimer: null, leaveBound: false, hideTimer: null,
};

function _faEsc(v) { return escapeHtml(v == null ? '' : String(v)); }
function _faEl(id) { return document.getElementById(id); }
function _faPlural(n, one, many) { return n === 1 ? one : many; }
function _faSvg(name, size) {
  const s = size || 13;
  return `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${FA_ICONS[name]}</svg>`;
}

async function _faJson(path) {
  let res;
  try { res = await _apiFetch(path); } catch (e) { throw new Error(window.F2UI ? F2UI.friendlyError(e) : e.message); }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try { const b = await res.json(); detail = (window.F2UI ? F2UI.formatDetail(b.detail, detail) : (typeof b.detail === 'string' ? b.detail : detail)) || detail; } catch (e) { /* non-JSON error body */ }
    const err = new Error(detail);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

// ── entry ────────────────────────────────────────────────────────────────────

function _faShow(view) {
  ['loading', 'empty', 'error', 'main'].forEach((v) => _faEl(`fa-view-${v}`)?.classList.toggle('hidden', v !== view));
  _faEl('fa-header-actions')?.classList.toggle('hidden', view !== 'main');
}

function _faShowError(title, detail, retry) {
  _faEl('fa-view-error').innerHTML = `
    <div class="fa-state">
      <div class="fa-state-title">${_faEsc(title)}</div>
      <div class="fa-state-text">${_faEsc(detail)}</div>
      <div class="fa-state-actions"><button class="btn-outline" onclick="${retry}">Try again</button></div>
    </div>`;
  _faShow('error');
}

async function faInit() {
  if (!fa.loaded) {
    fa.loaded = true;
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && fa.openId) faCloseDrawer(); });
  }
  if (!fa.leaveBound && window.F2UI) { fa.leaveBound = true; F2UI.onPageLeave('feature-adoption', () => faCloseDrawer(true)); }
  _faShow('loading');
  try {
    fa.projects = await _faJson('/api/copilot/projects');
  } catch (e) {
    return _faShowError('Feature Adoption could not be loaded.', e.message, 'faInit()');
  }
  if (!fa.projects.length) return _faShow('empty');
  if (!fa.projects.some((p) => p.id === fa.projectId)) {
    const ctx = parseInt((document.getElementById('product-project-context') || {}).value, 10);
    fa.projectId = (fa.projects.find((p) => p.id === ctx) || fa.projects[0]).id; fa.release = null;
  }
  await _faLoad(fa.release);
}

async function _faLoad(release) {
  const seq = ++fa.seq;
  fa.loading = true;
  if (!fa.data) _faShow('loading'); else _faEl('fa-view-main').classList.add('is-loading');
  let data;
  try {
    data = await _faJson(`/api/copilot/projects/${fa.projectId}/feature-adoption${release ? `?release=${encodeURIComponent(release)}` : ''}`);
  } catch (e) {
    if (seq !== fa.seq) return;
    fa.loading = false; fa.data = null;
    return _faShowError('Feature Adoption could not be loaded.', e.message, 'faInit()');
  }
  if (seq !== fa.seq) return;           // a newer release/project selection won
  fa.loading = false;
  data.features.forEach((f) => { f.biz = _faBiz(f); });
  fa.data = data;
  fa.release = data.release.code;
  fa.crit = {}; fa.actionLabel = '';
  faCloseDrawer(true);
  _faRender();
}

function faSetRelease(code) { _faLoad(code); }
function faSetProject(value) { fa.projectId = parseInt(value, 10); fa.release = null; fa.data = null; _faLoad(null); }

// ── review state (UI only) ───────────────────────────────────────────────────

function _faKey() { return `fa:${fa.projectId}:${fa.release}:review-state`; }
function _faStateMap() {
  try { return JSON.parse(localStorage.getItem(_faKey()) || '{}'); } catch (e) { return fa.memState[_faKey()] || {}; }
}
function _faSaveState(map) {
  fa.memState[_faKey()] = map;
  try { localStorage.setItem(_faKey(), JSON.stringify(map)); } catch (e) { /* storage unavailable: memory copy still holds */ }
}
function _faGetState(id) { return _faStateMap()[id] || null; }

// ── shared bits ──────────────────────────────────────────────────────────────

function _faTag(tone, icon, text) { return `<span class="fa-tag fa-tone-${tone}">${icon ? _faSvg(icon, 12) : ''}${_faEsc(text)}</span>`; }
function _faRelTag(f) { const r = FA_REL[f.relevance] || { tone: 'grey', icon: 'help', label: String(f.relevance || 'Unclassified') }; return _faTag(r.tone, r.icon, r.label); }
function _faRecTag(rec) { return `<span class="fa-rec fa-tone-${FA_REC_TONE[rec] || 'muted'}">${_faEsc(rec)}</span>`; }
function _faMeter(level) {
  const n = FA_LEVEL_N[level] || 0;
  return `<span class="fa-meter fa-lvl-${(level || 'none').toLowerCase()}" aria-hidden="true"><i class="${n >= 1 ? 'on' : ''}"></i><i class="${n >= 2 ? 'on' : ''}"></i><i class="${n >= 3 ? 'on' : ''}"></i></span>`;
}
function _faLevel(level) {
  if (!level) return '<span class="fa-dash" title="Not assessed: impact is only estimated for features relevant to this project">Not assessed</span>';
  return `<span class="fa-level">${_faMeter(level)}${_faEsc(level)}</span>`;
}
function _faEffort(f) { return f.effort_band ? `<span class="fa-nowrap">${_faEsc(f.effort_band)}</span>` : '<span class="fa-dash" title="Not assessed: effort is only estimated for features relevant to this project">Not assessed</span>'; }
function _faRelease() { return fa.data.release.code; }
function _faBiz(f) { return (f.processes && f.processes[0] && f.processes[0].name) || '\u2014'; }

// ── filtering (same criteria schema as core/feature_adoption.matches) ───────

function _faArr(v) { return v == null ? null : (Array.isArray(v) ? v : [v]); }
function _faMatches(f, c) {
  for (const key of ['relevance', 'module', 'area', 'biz', 'impact', 'effort_band', 'recommendation', 'priority']) {
    const want = _faArr(c[key]);
    if (want && want.length && !want.includes(f[key])) return false;
  }
  const flags = _faArr(c.flag);
  if (flags && flags.length && !flags.some((x) => f.flags.includes(x))) return false;
  const q = (c.query || '').trim().toLowerCase();
  if (q) {
    const hay = [f.name, f.area, f.biz, f.description, f.relevance_reason].join(' ').toLowerCase();
    if (!hay.includes(q)) return false;
  }
  return true;
}
function _faFiltered(extra) { return fa.data.features.filter((f) => _faMatches(f, { ...fa.crit, ...(extra || {}) })); }

function faShowMore() { fa.limit += FA_PAGE; _faPaintList(); }
function faChip(key) {
  fa.limit = FA_PAGE;
  const { query, module, area, biz, impact, effort_band, recommendation, priority } = fa.crit;
  fa.crit = { query, module, area, biz, impact, effort_band, recommendation, priority };   // a chip replaces relevance and flag criteria
  if (key !== 'ALL') fa.crit.relevance = [key];
  fa.actionLabel = '';
  _faPaintList();
}
function faSelect(field, value) {
  fa.limit = FA_PAGE;
  if (value) fa.crit[field] = [value]; else delete fa.crit[field];
  fa.actionLabel = '';
  _faPaintList();
}
function faSearch(value) {
  fa.crit.query = value; fa.actionLabel = ''; fa.limit = FA_PAGE;
  clearTimeout(fa.searchTimer);
  fa.searchTimer = setTimeout(() => _faPaintList(true), 150);
}
function faClear() { fa.crit = {}; fa.actionLabel = ''; fa.limit = FA_PAGE; _faPaintList(); }
function faApply(criteria, label) {
  fa.limit = FA_PAGE;
  fa.crit = JSON.parse(JSON.stringify(criteria));
  fa.actionLabel = label || '';
  _faPaintList();
  _faEl('fa-list-card')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
function faApplyAction(id) {
  const a = fa.data.actions.find((x) => x.id === id);
  if (a) faApply(a.filter, a.label);
}
function faApplyKpi(kind) {
  const live = ['RELEVANT', 'REVIEW_REQUIRED', 'POTENTIALLY_RELEVANT'];
  const map = {
    all: [{}, ''],
    relevant: [{ relevance: ['RELEVANT', 'REVIEW_REQUIRED'] }, 'Relevant or review required'],
    review: [{ recommendation: ['Review First'] }, 'Features recommended for review'],
    attention: [{ priority: ['attention'] }, 'Features that need attention'],
    high: [{ impact: ['High'], relevance: live }, 'High-impact features'],
    inscope: [{ relevance: live }, 'Areas in scope for this project'],
    notrel: [{ relevance: ['NOT_RELEVANT'] }, 'Features outside the project scope'],
  };
  const [crit, label] = map[kind];
  faApply(crit, label);
}
function faShowModule(module) { faApply({ area: [module] }, `${module} features`); }
function _faAreaCounts(features) {
  const out = {};
  (features || []).forEach((f) => {
    const c = out[f.area] || (out[f.area] = { RELEVANT: 0, REVIEW_REQUIRED: 0, POTENTIALLY_RELEVANT: 0, ALREADY_ADOPTED: 0, NOT_RELEVANT: 0 });
    c[f.relevance] = (c[f.relevance] || 0) + 1;
  });
  return out;
}
function faShowRelevance(key) { faApply({ relevance: [key] }, `${FA_REL[key].label} features`); }

// ── render ───────────────────────────────────────────────────────────────────

function _faRender() {
  const d = fa.data, s = d.summary, rel = d.release.code;
  _faEl('fa-page-subtitle').textContent = `${d.project.name} · ${d.release.label}`;

  const releases = d.releases.map((r) =>
    `<option value="${_faEsc(r.release)}" ${r.release === rel ? 'selected' : ''}>${_faEsc(r.release)}${r.status === 'provisional' ? ' (preliminary)' : ''}</option>`).join('');
  const projects = fa.projects.length > 1
    ? `<label class="fa-ctl"><span>Project</span><select class="fa-select" aria-label="Project" onchange="faSetProject(this.value)">${fa.projects.map((p) =>
        `<option value="${p.id}" ${p.id === fa.projectId ? 'selected' : ''}>${_faEsc(p.name)}</option>`).join('')}</select></label>` : '';
  _faEl('fa-header-actions').innerHTML = `${projects}
    <label class="fa-ctl"><span>Oracle release</span><select class="fa-select" aria-label="Oracle release" onchange="faSetRelease(this.value)">${releases}</select></label>`;

  const moduleCount = new Set((d.features || []).map((f) => f.area).filter(Boolean)).size || Object.keys(s.by_module).length;
  const effort = s.effort;
  const prov_ = d.release.status === 'provisional';
  const actionable = s.relevant_to_project + s.potentially_relevant;
  const HOURS_PER_DAY = 8;
  const planEstimate = { kind: null, icon: 'clockEffort', tone: 'neutral', value: effort ? `~${effort.days * HOURS_PER_DAY}` : '–', unit: effort ? 'hours' : '', label: 'Planning estimate',
    note: effort ? `Range ${effort.low * HOURS_PER_DAY}–${effort.high * HOURS_PER_DAY} hours. Playbook guidance, not a quote` : (prov_ ? 'Not estimated until Oracle publishes' : (d.scope_assumed ? 'Not estimated: set the project’s modules first' : 'No adoption work planned')) };
  const kpis = prov_ ? [
    { kind: 'all', icon: 'list', tone: 'neutral', value: s.total_features, label: `${rel} areas to watch`, note: `Across ${moduleCount} ${_faPlural(moduleCount, 'module', 'modules')}` },
    { kind: 'inscope', icon: 'check', tone: 'blue', value: actionable, label: 'In scope for this project', note: 'Review when Oracle publishes' },
    { kind: 'notrel', icon: 'minus', tone: 'grey', value: s.relevance_counts.NOT_RELEVANT, label: 'Outside project scope', note: 'No action needed' },
    planEstimate,
  ] : [
    { kind: 'all', icon: 'list', tone: 'neutral', value: s.total_features, label: `New features in ${rel}`, note: `Across ${moduleCount} ${_faPlural(moduleCount, 'module', 'modules')}` },
    { kind: 'relevant', icon: 'check', tone: 'blue', value: s.relevant_to_project, label: 'Relevant to your project',
      note: `${s.relevance_counts.RELEVANT} ready to adopt \u00b7 ${s.relevance_counts.REVIEW_REQUIRED} need review${s.potentially_relevant ? ` \u00b7 ${s.potentially_relevant} potentially relevant` : ''}` },
    { kind: 'high', icon: 'alert', tone: 'red', value: s.high_impact, label: 'High impact', note: 'Among features in scope' },
    planEstimate,
  ];

  const assumed = d.scope_assumed
    ? `<div class="fa-notice" role="note"><strong>No modules in scope are set for this project, so every module is shown for review.</strong> Add the modules the project uses to narrow this to what matters.</div>` : '';
  const prov = d.release.status === 'provisional'
    ? `<div class="fa-notice" role="note"><strong>${_faEsc(d.release.label)} content is not loaded in the portal yet.</strong> The entries below mark areas to review once it is. They are not Oracle features, and no effort or configuration steps are shown.</div>` : '';

  const live = FA_REL_ORDER.filter((k) => s.relevance_counts[k]);
  const donutTotal = s.total_features || 1;
  // The center stat must describe the same features the ring actually
  // colors. "Relevant to your project" alone (RELEVANT + REVIEW_REQUIRED)
  // can be 0 while the ring is mostly the purple "Potentially relevant"
  // slice (a project with no process mapping resolves everything in scope
  // to POTENTIALLY_RELEVANT, never RELEVANT) -- that read as "0% relevant"
  // next to a ring that's 75% purple, looking contradictory. "actionable"
  // (RELEVANT + REVIEW_REQUIRED + POTENTIALLY_RELEVANT, the backend's own
  // ACTIONABLE set in core/feature_adoption.py) is what both the ring and
  // the center now agree on.
  const relevantShare = Number(((actionable / donutTotal) * 100).toFixed(2));

  _faEl('fa-view-main').innerHTML = `
    ${assumed}${prov}
    <div class="fa-kpis" style="--fa-cols:${kpis.length}">
      ${kpis.map((k) => {
        const inner = `
          <span class="fa-kpi-icon fa-tone-${k.tone}" aria-hidden="true">${_faSvg(k.icon, 16)}</span>
          <span class="fa-kpi-value">${k.value}${k.unit ? `<small>${k.unit}</small>` : ''}</span>
          <span class="fa-kpi-label">${_faEsc(k.label)}</span>
          <span class="fa-kpi-note">${_faEsc(k.note)}</span>`;
        return k.kind
          ? `<button class="fa-kpi" onclick="faApplyKpi(${jsArg(k.kind)})" aria-label="${_faEsc(k.label)}: ${k.value}. Show these features.">${inner}</button>`
          : `<div class="fa-kpi fa-kpi-static">${inner}</div>`;
      }).join('')}
    </div>

    <div class="fa-charts">
      <div class="card fa-card fa-chart">
        <div class="card-title">Relevance to your project</div>
        ${_faDonut(s, live, donutTotal, relevantShare, prov_ ? 'in scope' : 'actionable')}
        ${prov_ ? '' : _faImpactBars(s)}
      </div>
      <div class="card fa-card fa-chart">
        <div class="card-title">By module</div>
        <div class="fa-module-key">${live.map(k => `<span><i class="fa-dot fa-bg-${FA_REL[k].tone}"></i>${_faEsc(FA_REL[k].label)}</span>`).join('')}</div>
        ${_faModuleBars(_faAreaCounts(d.features), prov_)}
      </div>
      <div class="card fa-card fa-chart">
        <div class="card-title">Recommended actions</div>
        ${_faActions(d.actions, s)}
      </div>
    </div>

    ${prov_ ? '' : _faRelevantSection(d)}

    <div class="card fa-card" id="fa-list-card">
      <div class="fa-card-head">
        <div class="card-title" style="margin-bottom:0;">New features in ${_faEsc(rel)}</div>
        <span class="fa-hint" id="fa-list-count"></span>
        <button type="button" class="btn-ghost" onclick="faExportCsv()">Export CSV</button>
      </div>
      <div class="fa-toolbar" role="toolbar" aria-label="Filter features">
        <div class="fa-chips" id="fa-chips"></div>
        <div class="fa-selects" id="fa-selects"></div>
        <input id="fa-search" class="fa-search" type="search" placeholder="Search features or modules" aria-label="Search features" oninput="faSearch(this.value)" value="${_faEsc(fa.crit.query || '')}">
      </div>
      <div id="fa-active"></div>
      <div class="fa-table-wrap" id="fa-table"></div>
    </div>`;
  _faShow('main');
  _faEl('fa-view-main').classList.remove('is-loading');
  _faPaintList();
}

function _faDonut(s, keys, total, share, word) {
  const R = 15.9155; let offset = 0;
  const arcs = keys.map((k) => {
    const n = s.relevance_counts[k], pct = n / total * 100, gap = (keys.length > 1 && pct > 4) ? 0.6 : 0;
    const arc = `<circle class="fa-donut-seg fa-stroke-${FA_REL[k].tone}" cx="21" cy="21" r="${R}" stroke-dasharray="${(pct - gap).toFixed(2)} ${(100 - pct + gap).toFixed(2)}" stroke-dashoffset="${(25 - offset).toFixed(2)}"><title>${_faEsc(FA_REL[k].label)}: ${n}</title></circle>`;
    offset += pct;
    return arc;
  }).join('');
  const rows = keys.map((k) => `<li><button class="fa-leg-row" onclick="faShowRelevance(${jsArg(k)})"><span class="fa-dot fa-bg-${FA_REL[k].tone}"></span><span class="fa-leg-name">${_faEsc(FA_REL[k].label)}</span><b>${s.relevance_counts[k]}</b><span class="fa-leg-pct">(${Number((s.relevance_counts[k] / total * 100).toFixed(2))}%)</span></button></li>`).join('');
  return `<div class="fa-donut-wrap">
    <div class="fa-donut">
      <svg viewBox="0 0 42 42" role="img" aria-label="${total} features: ${share}% ${word}"><circle class="fa-donut-track" cx="21" cy="21" r="${R}"/>${arcs}</svg>
      <div class="fa-donut-center"><span class="fa-donut-num">${share}%</span><span class="fa-donut-sub">${word}</span></div>
    </div>
    <ul class="fa-leg">${rows}</ul>
  </div>`;
}

function _faModuleBars(byModule, prov) {
  const relevantOf = (c) => (prov ? c.RELEVANT + c.REVIEW_REQUIRED + c.POTENTIALLY_RELEVANT : c.RELEVANT + c.REVIEW_REQUIRED);
  const total = (c) => Object.values(c).reduce((x, y) => x + y, 0);
  const order = Object.entries(byModule).sort((a, b) => {
    const rel = (m) => m.RELEVANT + m.REVIEW_REQUIRED + m.POTENTIALLY_RELEVANT;
    return rel(b[1]) - rel(a[1]) || a[0].localeCompare(b[0]);
  });
  const row = ([module, c]) => {
    const t = total(c), relevant = relevantOf(c);
    const segs = FA_REL_ORDER.filter((k) => c[k]).map((k) =>
      `<span class="fa-seg fa-bg-${FA_REL[k].tone}" style="flex:${c[k]}" title="${_faEsc(FA_REL[k].label)}: ${c[k]}"></span>`).join('');
    return `<button class="fa-mod-row" onclick="faShowModule(${jsArg(module)})" aria-label="${_faEsc(module)}: ${t} features, ${relevant} relevant. Show them.">
      <span class="fa-mod-top"><span class="fa-mod-name">${_faEsc(module)}</span><span class="fa-mod-n">${relevant} ${prov ? 'to review' : 'relevant'} <span>of ${t}</span></span></span>
      <span class="fa-stack" role="img" aria-label="${_faEsc(module)} features by relevance">${segs}</span>
    </button>`;
  };
  // A module with nothing relevant is not a row of its own: it would read "None relevant of 2" down the chart.
  const withHits = order.filter(([, c]) => relevantOf(c) > 0);
  const empty = order.filter(([, c]) => relevantOf(c) === 0);
  const emptyNote = empty.length ? `<details class="fa-mod-empty"><summary>${empty.length} other module${empty.length === 1 ? '' : 's'} with ${prov ? 'nothing in scope' : 'nothing relevant'}</summary>
      <ul>${empty.map(([m, c]) => `<li><button class="fa-leg-row" onclick="faShowModule(${jsArg(m)})">${_faEsc(m)} <span>${total(c)} feature${total(c) === 1 ? '' : 's'}</span></button></li>`).join('')}</ul></details>` : '';
  return withHits.map(row).join('') + emptyNote;
}

function _faImpactBars(s) {
  const c = s.impact_counts || {};
  const total = ['High', 'Medium', 'Low'].reduce((n, k) => n + (c[k] || 0), 0);
  if (!total) return '';
  const colour = { High: '#b91c1c', Medium: '#b45309', Low: '#6b7280' };
  return `<div class="fa-impact-split" style="margin-top:18px;padding-top:14px;border-top:1px solid var(--border)">
    <div style="font-size:12px;font-weight:600;color:var(--ib-text-2);margin-bottom:6px">Impact of features in scope</div>
    ${['High', 'Medium', 'Low'].filter((k) => c[k]).map((k) => `
      <div class="fa-mod-row" style="cursor:default;padding:6px 0">
        <span class="fa-mod-top"><span class="fa-mod-name">${k}</span><span class="fa-mod-n">${c[k]} <span>of ${total}</span></span></span>
        <span class="fa-stack" role="img" aria-label="${k} impact: ${c[k]} of ${total}"><span class="fa-seg" style="flex:${c[k]};background:${colour[k]}"></span><span class="fa-seg" style="flex:${total - c[k]};background:#ece6dc"></span></span>
      </div>`).join('')}
  </div>`;
}

function _faActions(actions, s) {
  if (!actions.length) {
    return `<div class="fa-hint">${s.provisional ? 'Oracle content for this release is not loaded yet, so there is nothing to act on.' : 'Nothing needs action.'}</div>`;
  }
  const handled = Object.keys(_faStateMap()).length;
  return `<div class="fa-actions">${actions.map((a) => `
    <button class="fa-action" onclick="faApplyAction(${jsArg(a.id)})">
      <span class="fa-action-count fa-tone-${a.tone}">${a.count}</span>
      <span class="fa-action-label">${_faEsc(a.label)}</span>
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>
    </button>`).join('')}</div>
    ${handled ? `<div class="fa-progress-note">${handled} ${_faPlural(handled, 'feature', 'features')} marked in this browser</div>` : ''}`;
}

function _faRelevantSection(d) {
  const s = d.summary;
  const rows = d.features.filter((f) => f.relevance === 'RELEVANT' || f.relevance === 'REVIEW_REQUIRED')
    .sort((a, b) => (a.priority === 'attention' ? 0 : 1) - (b.priority === 'attention' ? 0 : 1)).slice(0, 6);
  const heading = s.relevant_to_project
    ? `${s.relevant_to_project} ${_faPlural(s.relevant_to_project, 'feature', 'features')} identified as relevant`
    : 'No features are confirmed as relevant yet';
  const sub = s.potentially_relevant ? ` · ${s.potentially_relevant} more potentially relevant` : '';
  const body = rows.length ? `
    <div class="fa-table-wrap"><table class="fa-table fa-table-flat">
      <thead><tr><th scope="col">Feature</th><th scope="col">Module</th><th scope="col">Why relevant</th><th scope="col">Impact</th><th scope="col">Adoption effort</th><th scope="col">Recommendation</th></tr></thead>
      <tbody>${rows.map((f) => `
        <tr class="fa-row" tabindex="0" onclick="faOpen(${jsArg(f.id)})" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();faOpen(${jsArg(f.id)})}">
          <td class="fa-c-name"><span class="fa-name">${_faEsc(f.name)}</span></td>
          <td>${_faEsc(f.area)}<span class="fa-sub">${_faEsc(_faBiz(f))}</span></td>
          <td class="fa-c-why">${_faEsc(f.relevance_reason)}</td>
          <td>${_faLevel(f.impact)}</td><td>${_faEffort(f)}</td><td>${_faRecTag(f.recommendation)}</td>
        </tr>`).join('')}</tbody>
    </table></div>
    <div class="fa-more"><button class="fa-link" onclick="faApplyKpi('relevant')">Show all ${s.relevant_to_project} relevant or review-required features</button></div>`
    : `<div class="fa-hint">${d.has_profile ? 'Nothing in this release maps to an area this project has configured.' : 'Features appear here once the project’s areas are mapped.'}</div>`;
  return `<div class="card fa-card">
    <div class="fa-card-head"><div class="card-title" style="margin-bottom:0;">Relevant to your project</div><span class="fa-hint">${_faEsc(heading)}${_faEsc(sub)}</span></div>
    ${body}
  </div>`;
}

// ── list ─────────────────────────────────────────────────────────────────────

function _faPaintList(keepSearchFocus) {
  if (!fa.data) return;
  const d = fa.data, c = fa.crit;
  const activeKey = (c.relevance && c.relevance.length === 1) ? c.relevance[0] : (c.relevance && c.relevance.length ? null : 'ALL');
  _faEl('fa-chips').innerHTML = FA_CHIPS.map((chip) => {
    const n = chip.key === 'ALL' ? _faFiltered({ relevance: [] }).length : _faFiltered({ relevance: [chip.key] }).length;
    const on = (activeKey === chip.key || (c.relevance || []).includes(chip.key)) && !(c.flag && c.flag.length);
    return `<button class="fa-chip ${on ? 'is-active' : ''}" aria-pressed="${on}" onclick="faChip(${jsArg(chip.key)})">${_faEsc(chip.label)} <span>${n}</span></button>`;
  }).join('');

  const opt = (list, cur, any) => `<option value="">${any}</option>${list.map((v) => `<option value="${_faEsc(v)}" ${cur === v ? 'selected' : ''}>${_faEsc(v)}</option>`).join('')}`;
  const one = (k) => (Array.isArray(c[k]) && c[k].length === 1 ? c[k][0] : '');
  _faEl('fa-selects').innerHTML = `
    <select class="fa-select fa-select-sm" aria-label="Filter by module" onchange="faSelect('area', this.value)">${opt(d.facets.areas, one('area'), 'All modules')}</select>
    <select class="fa-select fa-select-sm" aria-label="Filter by business area" onchange="faSelect('biz', this.value)">${opt([...new Set(d.features.map((f) => f.biz).filter((b) => b && b !== '\u2014'))].sort(), one('biz'), 'All business areas')}</select>
    <select class="fa-select fa-select-sm" aria-label="Filter by impact" onchange="faSelect('impact', this.value)">${opt(['Low', 'Medium', 'High'], one('impact'), 'Any impact')}</select>
    <select class="fa-select fa-select-sm" aria-label="Filter by adoption effort" onchange="faSelect('effort_band', this.value)">${opt(d.facets.effort_bands, one('effort_band'), 'Any effort')}</select>
    <select class="fa-select fa-select-sm" aria-label="Filter by recommendation" onchange="faSelect('recommendation', this.value)">${opt(['Adopt', 'Review First', 'Consider', 'Monitor', 'No Action'], one('recommendation'), 'Any recommendation')}</select>
    <select class="fa-select fa-select-sm" aria-label="Filter by priority" onchange="faSelect('priority', this.value)">
      <option value="">Any priority</option><option value="attention" ${one('priority') === 'attention' ? 'selected' : ''}>Needs attention</option></select>`;

  const rows = _faFiltered();
  _faEl('fa-list-count').textContent = `${rows.length} of ${d.features.length} ${_faPlural(d.features.length, 'feature', 'features')}`;
  _faEl('fa-active').innerHTML = fa.actionLabel
    ? `<div class="fa-active"><span>Showing: <strong>${_faEsc(fa.actionLabel)}</strong></span><button class="fa-link" onclick="faClear()">Clear filter</button></div>` : '';

  _faEl('fa-table').innerHTML = rows.length ? `
    <table class="fa-table">
      <thead><tr><th scope="col">Feature</th><th scope="col">Module</th><th scope="col">Business area</th><th scope="col">Relevance</th><th scope="col">Impact</th><th scope="col">Adoption effort</th><th scope="col">Recommendation</th></tr></thead>
      <tbody>${rows.slice(0, fa.limit).map(_faRow).join('')}</tbody>
    </table>${rows.length > fa.limit ? `<div class="fa-more"><button type="button" class="btn-outline" onclick="faShowMore()">Show ${Math.min(FA_PAGE, rows.length - fa.limit)} more (${rows.length - fa.limit} left)</button></div>` : ''}` : `
    <div class="fa-empty">
      <div class="fa-state-title">No features match these filters</div>
      <div class="fa-state-text">Try a different filter or clear the search.</div>
      <button class="btn-ghost" onclick="faClear()">Clear filters</button>
    </div>`;
  if (keepSearchFocus) { const el = _faEl('fa-search'); if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); } }
}

function _faRow(f) {
  const st = _faGetState(f.id);
  const muted = f.relevance === 'NOT_RELEVANT' || f.relevance === 'ALREADY_ADOPTED';
  return `<tr class="fa-row ${muted ? 'is-muted' : ''} ${st ? 'is-handled' : ''}" tabindex="0" data-fa-id="${_faEsc(f.id)}" aria-label="${_faEsc(f.name)}: view details"
      onclick="faOpen(${jsArg(f.id)})" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();faOpen(${jsArg(f.id)})}">
    <td class="fa-c-name"><span class="fa-name">${_faEsc(f.name)}</span>
      <span class="fa-name-tags">${f.priority === 'attention' ? `<span class="fa-attn">${_faSvg('flag', 11)}Needs attention</span>` : ''}${st ? `<span class="fa-state-tag">${FA_STATE_LABEL[st]}</span>` : ''}</span></td>
    <td>${_faEsc(f.area)}</td><td>${_faEsc(f.biz)}</td>
    <td>${_faRelTag(f)}</td><td>${_faLevel(f.impact)}</td><td>${_faEffort(f)}</td><td>${_faRecTag(f.recommendation)}</td>
  </tr>`;
}

// ── drawer ───────────────────────────────────────────────────────────────────

function faOpen(id) {
  const f = fa.data.features.find((x) => x.id === id);
  if (!f) return;
  clearTimeout(fa.hideTimer);
  fa.openId = id;
  fa.lastId = id;
  fa.lastFocus = document.activeElement;
  _faPaintDrawer(f);
  const drawer = _faEl('fa-drawer');
  drawer.classList.remove('hidden');
  requestAnimationFrame(() => drawer.classList.add('is-open'));
  setTimeout(() => _faEl('fa-drawer-close')?.focus(), 30);
  if (window.F2UI && !fa.trap) fa.trap = F2UI.trapFocus(drawer.querySelector('.fa-drawer-panel') || drawer);
}

function faCloseDrawer(silent) {
  const drawer = _faEl('fa-drawer');
  if (!drawer) return;
  drawer.classList.remove('is-open');
  clearTimeout(fa.hideTimer);
  fa.hideTimer = setTimeout(() => { if (!fa.openId) drawer.classList.add('hidden'); }, 180);
  fa.openId = null;
  if (fa.trap) { fa.trap(); fa.trap = null; }
  if (!silent) {
    const back = (fa.lastFocus && document.contains(fa.lastFocus)) ? fa.lastFocus
      : (fa.lastId ? document.querySelector(`.fa-row[data-fa-id="${CSS.escape(String(fa.lastId))}"]`) : null);
    if (back) back.focus();
  }
  fa.lastFocus = null;
}

function faExportCsv() {
  if (!fa.data || !window.F2UI) return;
  const rows = _faFiltered();
  const out = [['Feature', 'Module', 'Business area', 'Relevance', 'Impact', 'Adoption effort', 'Recommendation', 'Why relevant', 'Mark (this browser only)']]
    .concat(rows.map((f) => [f.name, f.area, f.biz, (FA_REL[f.relevance] || {}).label || f.relevance, f.impact || 'Not assessed',
      f.effort_band || 'Not assessed', f.recommendation, f.relevance_reason, FA_STATE_LABEL[_faGetState(f.id)] || '']));
  F2UI.downloadCsv(`feature-adoption-${_faRelease()}-${rows.length}-features.csv`, out);
  F2UI.toast(`Exported ${rows.length} ${_faPlural(rows.length, 'feature', 'features')}.`, 'ok');
}

function _faSec(title, body, cls) { return `<section class="fa-d-sec ${cls || ''}"><h3>${_faEsc(title)}</h3>${body}</section>`; }

function _faPaintDrawer(f) {
  const st = _faGetState(f.id);
  const rel = _faRelease();
  const dims = f.impact_levels ? Object.entries(f.impact_levels) : [];
  const withImpact = dims.filter(([, v]) => v !== 'None');
  const noImpact = dims.filter(([, v]) => v === 'None').map(([k]) => FA_DIM_LABEL[k]);

  let detail = '';
  if (f.detail_available) {
    const e = f.effort;
    detail += _faSec('Current state', `
      <p class="fa-d-strong">${_faEsc(f.current_state_label || 'Unknown')}</p>
      ${f.current_state_note ? `<p>${_faEsc(f.current_state_note)}</p>` : ''}`);
    detail += _faSec('Adoption effort', `
      <div class="fa-d-effort"><span class="fa-d-band">${_faEsc(f.effort_band)}</span><span class="fa-d-eff-note">Planning estimate, not a quote</span></div>
      ${e.main_drivers.length ? `<p>Main effort drivers: ${e.main_drivers.map((x) => _faEsc(x.toLowerCase())).join(', ')}.</p>` : ''}
      <table class="fa-d-table"><tbody>${e.breakdown.map((b) => `<tr><th scope="row">${_faEsc(b.label)}</th><td>${_faEsc(b.display)}</td></tr>`).join('')}
        <tr class="fa-d-total"><th scope="row">Total effort</th><td>${_faEsc(e.display)}</td></tr></tbody></table>`);
    detail += _faSec('Impact', `
      <div class="fa-d-overall">Overall impact ${_faLevel(f.impact)}</div>
      <ul class="fa-d-dims">${withImpact.map(([k, v]) => `<li><span>${_faEsc(FA_DIM_LABEL[k])}</span>${_faLevel(v)}</li>`).join('')}</ul>
      ${noImpact.length ? `<p class="fa-d-faint">No impact expected: ${noImpact.map(_faEsc).join(', ').toLowerCase()}.</p>` : ''}`);
    detail += _faSec('Business process impact', `<ul class="fa-d-dims">${f.processes.map((p) =>
      `<li><span>${_faEsc(p.name)}${p.mapped ? '<em>Mapped in this project</em>' : ''}</span>${_faLevel(p.level)}</li>`).join('')}</ul>`);
    detail += _faSec('Possible impact', `<dl class="fa-d-dl">${f.possible_impact.map((p) => `<dt>${_faEsc(p.label)}</dt><dd>${_faEsc(p.text)}</dd>`).join('')}</dl>`);
    detail += _faSec('Recommended configuration', f.config_steps.length
      ? `<ol class="fa-d-steps">${f.config_steps.map((x) => `<li>${_faEsc(x)}</li>`).join('')}</ol>` : '<p class="fa-d-faint">No configuration steps are recorded for this feature.</p>');
    detail += _faSec('Recommended test areas', `
      ${f.test_areas.length ? `<ol class="fa-d-steps">${f.test_areas.map((x) => `<li>${_faEsc(x)}</li>`).join('')}</ol>` : '<p class="fa-d-faint">No test areas are recorded for this feature.</p>'}
      <table class="fa-d-table fa-d-scope"><thead><tr><th scope="col">Test scope</th><th scope="col"></th></tr></thead><tbody>${f.test_scope.map((t) =>
        `<tr><th scope="row">${_faEsc(t.category)}</th><td class="${t.level === 'Required' ? 'is-req' : ''}">${_faEsc(t.level)}</td></tr>`).join('')}</tbody></table>`);
    detail += _faSec('Risk', `<p><span class="fa-rec fa-tone-${FA_RISK_TONE[f.risk.level]}">${_faEsc(f.risk.level)}</span></p><p>${_faEsc(f.risk.reason)}</p>`);
  } else if (f.relevance === 'ALREADY_ADOPTED') {
    detail += _faSec('Current state', `<p class="fa-d-strong">${_faEsc(f.current_state_label)}</p>${f.current_state_note ? `<p>${_faEsc(f.current_state_note)}</p>` : ''}`);
  } else if (fa.data.release.status === 'provisional') {
    detail += _faSec('Release content', '<p>Oracle’s content for this release has not been loaded, so effort, configuration steps and test areas are not available yet.</p>');
  } else {
    detail += '<p class="fa-d-faint">No adoption work is planned for this feature.</p>';
  }

  const prov = `${f.provenance.map((p) => `<li><span>${_faEsc(p.label)}</span>${_faEsc(p.source)}</li>`).join('')}`;
  _faEl('fa-drawer-body').innerHTML = `
    <div class="fa-d-eyebrow">${_faEsc(rel)} · ${_faEsc(f.area)}${f.biz && f.biz !== '\u2014' ? ` → ${_faEsc(f.biz)}` : ''}</div>
    <h2 class="fa-d-title" id="fa-drawer-title">${_faEsc(f.name)}</h2>
    <div class="fa-d-tags">${_faRelTag(f)}${f.priority === 'attention' ? _faTag('red', 'flag', 'Needs attention') : ''}${f.opt_in_required ? _faTag('grey', '', 'Opt-in required') : ''}${st ? `<span class="fa-state-tag">${FA_STATE_LABEL[st]}</span>` : ''}</div>
    <p class="fa-d-lead">${_faEsc(f.description)}</p>
    ${_faSec('Why it matters', `<p>${_faEsc(f.relevance_reason)}</p>${f.priority_reasons.length ? `<p class="fa-d-faint">Priority: ${f.priority_reasons.map(_faEsc).join('; ').toLowerCase()}.</p>` : ''}`)}
    ${detail}
    ${_faSec('Recommendation', `<p><span class="fa-rec fa-tone-${FA_REC_TONE[f.recommendation]}">${_faEsc(f.recommendation)}</span></p><p>${_faEsc(f.recommendation_reason)}</p>`)}
    ${_faSec('Source', `<ul class="fa-d-prov">${prov}</ul>${f.catalog_refs.length ? `<p class="fa-d-faint">Oracle release documentation entries merged: ${f.catalog_refs.length}.</p>` : ''}`)}`;

  const btn = (state, label) => `<button class="${st === state ? 'btn-primary' : 'btn-outline'} fa-d-btn" onclick="faSetState(${jsArg(f.id)},${jsArg(state)})" aria-pressed="${st === state}">${label}</button>`;
  _faEl('fa-drawer-foot').innerHTML = f.relevance === 'NOT_RELEVANT'
    ? `${btn('dismissed', 'Dismiss')}<span class="fa-hint">This feature is outside the project's scope.</span>`
    : `${btn('review', 'Mark for review')}${btn('adopted', 'Mark as already adopted')}${btn('action', 'Flag for follow-up')}${btn('dismissed', 'Dismiss')}<span class="fa-hint">Marks are saved in this browser only.</span>`;
}

function faSetState(id, state) {
  const map = _faStateMap();
  if (map[id] === state) delete map[id]; else map[id] = state;
  _faSaveState(map);
  const f = fa.data.features.find((x) => x.id === id);
  if (f) _faPaintDrawer(f);
  _faPaintList();
  const actions = document.querySelector('.fa-actions')?.closest('.fa-chart');
  if (actions) actions.innerHTML = `<div class="card-title">Recommended actions</div>${_faActions(fa.data.actions, fa.data.summary)}`;
}
