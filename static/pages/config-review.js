// Configuration Review — compare business-unit configuration against a
// reference business unit. Different does not mean wrong.
//
// The analysis is deterministic and runs on the server (core/configuration_
// review.py). This file only renders it: every number, table row, finding and
// action count on screen is read from the one /configuration-review/run
// response, and filtering/search operate on that same result set. The review runs in one
// server call and the page shows it as soon as it arrives (there is no staged progress animation).
//
// Review state (reviewed / action created / dismissed) is UI-level only,
// kept in localStorage per project. There is no workflow engine behind it.

const CRV_STAGES = [
  { from: 0,  to: 8,  name: 'Loading reference configuration', line: (c) => `Reading ${c.reference.code} configuration across ${c.items} items` },
  { from: 8,  to: 18, name: 'Comparing business units',        line: (c) => `Matching ${c.codes} against ${c.reference.code} item by item` },
  { from: 18, to: 28, name: 'Checking country rules',          line: () => 'Validating tax, currency and payment setup against each business unit’s country' },
  { from: 28, to: 38, name: 'Checking business rules',         line: () => 'Testing payment terms, approvals and procurement controls against the global rules' },
  { from: 38, to: 48, name: 'Checking approved exceptions',    line: () => 'Validating country-specific and approved business differences' },
  { from: 48, to: 55, name: 'Assessing findings',              line: () => 'Classifying each difference as expected, needing review, or a potential issue' },
  { from: 55, to: 60, name: 'Building review summary',         line: () => 'Preparing the comparison, findings and recommended actions' },
];

const CRV_STATUS = {
  MATCH:                { label: 'Match',                tone: 'aligned',  group: 'aligned' },
  CONFIGURED_CORRECTLY: { label: 'Configured correctly', tone: 'aligned',  group: 'aligned' },
  EXPECTED_DIFFERENCE:  { label: 'Expected difference',  tone: 'expected', group: 'expected' },
  REVIEW_RECOMMENDED:   { label: 'Review recommended',   tone: 'review',   group: 'attention' },
  POTENTIAL_ISSUE:      { label: 'Potential issue',      tone: 'issue',    group: 'attention' },
  MISSING:              { label: 'Missing',              tone: 'missing',  group: 'attention' },
  UNKNOWN:              { label: 'Unknown',              tone: 'unknown',  group: 'attention' },
};
const CRV_FILTERS = [
  { key: 'ALL',                 label: 'All',                 match: () => true },
  { key: 'POTENTIAL_ISSUE',     label: 'Potential issues',    match: (r) => r.status === 'POTENTIAL_ISSUE' },
  { key: 'REVIEW_RECOMMENDED',  label: 'Review recommended',  match: (r) => r.status === 'REVIEW_RECOMMENDED' },
  { key: 'EXPECTED_DIFFERENCE', label: 'Expected differences', match: (r) => r.status === 'EXPECTED_DIFFERENCE' },
  { key: 'ALIGNED',             label: 'Aligned',             match: (r) => CRV_STATUS[r.status].group === 'aligned' },
  { key: 'INCOMPLETE',          label: 'Missing',             match: (r) => r.status === 'MISSING' || r.status === 'UNKNOWN' },
];
// The action centre sends 'MISSING'-style status keys; map them onto a filter.
const CRV_FILTER_ALIAS = { MATCH: 'ALIGNED', CONFIGURED_CORRECTLY: 'ALIGNED', MISSING: 'INCOMPLETE', UNKNOWN: 'INCOMPLETE' };

const crv = {
  loaded: false,
  projects: [],
  projectId: null,
  overview: null,
  referenceCode: null,
  selected: new Set(),
  review: null,
  filter: 'ALL',
  buFilter: 'ALL',
  query: '',
  openFindingId: null,
  timer: null,
  runSeq: 0,
  lastFocus: null,
};

function _crvEsc(v) { return escapeHtml(v == null ? '' : String(v)); }
function _crvEl(id) { return document.getElementById(id); }
function _crvPlural(n, one, many) { return n === 1 ? one : many; }

async function _crvJson(path, opts) {
  let res;
  try { res = await _apiFetch(path, opts); } catch (e) { throw new Error(window.F2UI ? F2UI.friendlyError(e) : e.message); }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try { const b = await res.json(); detail = (window.F2UI ? F2UI.formatDetail(b.detail, detail) : (typeof b.detail === 'string' ? b.detail : detail)) || detail; } catch (e) { /* non-JSON error body */ }
    const err = new Error(detail);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

// ── navigation entry ─────────────────────────────────────────────────────────

// Show the sidebar entry only when the signed-in user has a project with a
// review. Called once from _onAuthSuccess, after feature scoping.
async function crvInitNav() {
  const nav = document.querySelector('.nav-item[data-page="config-review"]');
  if (!nav) return;
  try {
    crv.projects = await _crvJson('/api/configuration-review/projects');
  } catch (e) {
    crv.projects = [];
  }
  const scoped = nav.classList.contains('hidden');   // feature scoping already hid it
  nav.toggleAttribute('data-crv-off', crv.projects.length === 0 || scoped);
}

async function crvInit() {
  _crvStopTimer();
  if (!crv.leaveBound && window.F2UI) {
    crv.leaveBound = true;
    F2UI.onPageLeave('config-review', () => { _crvStopTimer(); crvCloseDrawer(); });
  }
  if (!crv.loaded) {
    crv.loaded = true;
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && crv.openFindingId) crvCloseDrawer(); });
  }
  _crvShow('loading');
  try {
    crv.projects = await _crvJson('/api/configuration-review/projects');
  } catch (e) {
    return _crvShowError('Configuration Review could not be loaded.', e.message, 'crvInit()');
  }
  if (!crv.projects.length) return _crvShow('empty');
  if (!crv.projects.some((p) => p.id === crv.projectId)) crv.projectId = crv.projects[0].id;
  await _crvLoadOverview();
}

async function _crvLoadOverview() {
  _crvShow('loading');
  try {
    crv.overview = await _crvJson(`/api/copilot/projects/${crv.projectId}/configuration-review`);
  } catch (e) {
    return _crvShowError('Configuration Review could not be loaded.', e.message, 'crvInit()');
  }
  crv.referenceCode = crv.overview.reference_bu;
  crv.selected = new Set(crv.overview.business_units.map((b) => b.code).filter((c) => c !== crv.referenceCode));
  crv.review = null;
  _crvRenderSetup();
}

function crvNewReview() {
  _crvStopTimer();
  crv.review = null;
  crvCloseDrawer();
  _crvRenderSetup();
}

// ── view switching ───────────────────────────────────────────────────────────

function _crvShow(view) {
  ['loading', 'empty', 'error', 'setup', 'running', 'results'].forEach((v) => {
    const el = _crvEl('crv-view-' + v);
    if (el) el.classList.toggle('hidden', v !== view);
  });
  const actions = _crvEl('crv-header-actions');
  if (actions) actions.classList.toggle('hidden', view !== 'results');
}

function _crvShowError(title, detail, retryCall) {
  _crvEl('crv-view-error').innerHTML = `
    <div class="crv-state" role="alert">
      <div class="crv-state-title">${_crvEsc(title)}</div>
      <div class="crv-state-text">${_crvEsc(detail || '')}</div>
      <div class="crv-state-actions">
        <button class="btn-primary" onclick="${retryCall}">Try again</button>
        ${crv.overview ? '<button class="btn-ghost" onclick="crvNewReview()">Back to setup</button>' : ''}
      </div>
    </div>`;
  _crvShow('error');
}

// ── 1. selection ─────────────────────────────────────────────────────────────

function _crvBu(code) { return crv.overview.business_units.find((b) => b.code === code); }

function _crvRenderSetup() {
  const ov = crv.overview;
  const ref = _crvBu(crv.referenceCode);
  const project = crv.projects.find((p) => p.id === crv.projectId);
  _crvEl('crv-page-subtitle').textContent =
    'Compare business unit configuration against a reference configuration and identify aligned, expected, review and potential issue areas.';

  const projectPicker = crv.projects.length > 1
    ? `<div class="crv-field"><label class="crv-label" for="crv-project">Project</label>
        <select id="crv-project" class="crv-select" onchange="crvOnProject(this.value)">
          ${crv.projects.map((p) => `<option value="${p.id}" ${p.id === crv.projectId ? 'selected' : ''}>${_crvEsc(p.name)}</option>`).join('')}
        </select></div>`
    : '';

  const refOptions = ov.business_units.map((b) =>
    `<option value="${_crvEsc(b.code)}" ${b.code === crv.referenceCode ? 'selected' : ''}>${_crvEsc(b.code)} – ${_crvEsc(b.name)}</option>`).join('');

  const compareCards = ov.business_units.filter((b) => b.code !== crv.referenceCode).map((b) => `
    <label class="crv-bu-card ${crv.selected.has(b.code) ? 'is-selected' : ''}">
      <input type="checkbox" value="${_crvEsc(b.code)}" ${crv.selected.has(b.code) ? 'checked' : ''} onchange="crvToggleBu(${jsArg(b.code)}, this.checked)">
      <span class="crv-bu-code">${_crvEsc(b.code)}</span>
      <span class="crv-bu-name">${_crvEsc(b.name)}</span>
      <span class="crv-bu-meta">${_crvEsc(b.country_name)} · ${_crvEsc(b.currency)}</span>
    </label>`).join('');

  _crvEl('crv-view-setup').innerHTML = `
    <div class="crv-setup">
      <div class="card crv-setup-main">
        ${projectPicker}
        <div class="crv-field">
          <label class="crv-label" for="crv-reference">Reference configuration</label>
          <select id="crv-reference" class="crv-select" onchange="crvOnReference(this.value)">${refOptions}</select>
          <div class="crv-hint">${_crvEsc(ref.country_name)} · ${_crvEsc(ref.currency)}. Every other business unit is compared against this one.</div>
        </div>
        <div class="crv-field">
          <div class="crv-label" id="crv-compare-label">Compare against</div>
          ${compareCards ? `<button type="button" id="crv-toggle-all" class="btn-ghost" onclick="crvToggleAll()">Select all</button>` : ''}
          <div class="crv-bu-grid" role="group" aria-labelledby="crv-compare-label">${compareCards}</div>
          <div class="crv-field-error hidden" id="crv-setup-error" role="alert"></div>
        </div>
        <div class="crv-setup-foot">
          <button class="btn-primary" id="crv-run-btn" onclick="crvRun()" ${crv.selected.size ? '' : 'disabled'}>Run Configuration Review</button>
          <span class="crv-hint" id="crv-selection-note"></span>
        </div>
      </div>
      <aside class="card crv-setup-side">
        <div class="card-title">What is reviewed</div>
        <div class="crv-scope-number">${ov.item_count}</div>
        <div class="crv-scope-label">configuration items${project ? ` in ${_crvEsc(project.name)}` : ''}</div>
        <ul class="crv-scope-list">
          ${ov.categories.map((c) => `<li><span>${_crvEsc(c.name)}</span><span>${c.count}</span></li>`).join('')}
        </ul>
        <div class="crv-scope-rules">
          <div class="crv-rule-line"><strong>Country rules</strong> explain differences such as currency, tax and payment setup.</div>
          <div class="crv-rule-line"><strong>Business rules</strong> flag controls that should hold in every business unit.</div>
          <div class="crv-rule-line"><strong>Approved exceptions</strong> are recognised and not raised as findings.</div>
        </div>
      </aside>
    </div>`;
  _crvUpdateSelectionNote();
  _crvShow('setup');
}

function crvOnProject(value) { crv.projectId = parseInt(value, 10); _crvLoadOverview(); }

function crvOnReference(code) {
  crv.referenceCode = code;
  crv.selected = new Set(crv.overview.business_units.map((b) => b.code).filter((c) => c !== code));
  _crvRenderSetup();
  _crvEl('crv-reference')?.focus();
}

function crvToggleAll() {
  const boxes = Array.from(document.querySelectorAll('#crv-view-setup .crv-bu-card input'));
  const select = boxes.some(box => !box.checked);
  boxes.forEach(box => { box.checked = select; });
  crv.selected = new Set(select ? boxes.map(box => box.value) : []);
  _crvRenderSetup();
  _crvEl('crv-toggle-all')?.focus();
}

function crvToggleBu(code, on) {
  if (on) crv.selected.add(code); else crv.selected.delete(code);
  document.querySelectorAll('#crv-view-setup .crv-bu-card').forEach((card) => {
    const input = card.querySelector('input');
    card.classList.toggle('is-selected', input.checked);
  });
  _crvEl('crv-setup-error')?.classList.add('hidden');
  const runBtn = _crvEl('crv-run-btn');
  if (runBtn) runBtn.disabled = !crv.selected.size;
  _crvUpdateSelectionNote();
}

function _crvUpdateSelectionNote() {
  const n = crv.selected.size;
  const toggle = _crvEl('crv-toggle-all');
  if (toggle) toggle.textContent = n === crv.overview.business_units.length - 1 ? 'Clear all' : 'Select all';
  const el = _crvEl('crv-selection-note');
  if (el) el.textContent = n ? `${n} business ${_crvPlural(n, 'unit', 'units')} selected` : '';
}

// ── 2. progress ──────────────────────────────────────────────────────────────

function _crvStopTimer() {
  if (crv.timer) { clearInterval(crv.timer); crv.timer = null; }
  crv.runSeq++;
}

async function crvRun() {
  const errEl = _crvEl('crv-setup-error');
  if (!crv.selected.size) {
    errEl.textContent = 'Select at least one business unit to compare against the reference.';
    errEl.classList.remove('hidden');
    return;
  }
  const compare = crv.overview.business_units.map((b) => b.code).filter((c) => crv.selected.has(c));
  const seq = ++crv.runSeq;
  const ctx = {
    reference: _crvBu(crv.referenceCode),
    codes: compare.join(', '),
    items: crv.overview.item_count,
  };
  _crvRenderRunning(ctx);

  // The comparison is deterministic and runs in one server call, so the page asks once and
  // shows the result as soon as it arrives. It used to hold the answer back behind a staged
  // 60-second progress animation whose stage names and percentages were not tied to any real
  // work. window.CRV_DURATION_MS can still hold the spinner for a demo.
  const started = performance.now();
  let outcome;
  try {
    outcome = { data: await _crvJson(`/api/copilot/projects/${crv.projectId}/configuration-review/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reference: crv.referenceCode, compare }),
    }) };
  } catch (e) { outcome = { error: e }; }
  if (seq !== crv.runSeq) return;                        // cancelled, or a newer run started
  const minMs = typeof window.CRV_DURATION_MS === 'number' ? window.CRV_DURATION_MS : 500;
  const wait = minMs - (performance.now() - started);    // a very fast answer would only flash by
  if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
  if (seq !== crv.runSeq) return;
  if (outcome.error) return _crvShowError('The review could not be completed.', outcome.error.message, 'crvRun()');
  crv.review = outcome.data;
  crv.filter = 'ALL'; crv.buFilter = 'ALL'; crv.query = '';
  _crvRenderResults();
}

function _crvRenderRunning(ctx) {
  _crvEl('crv-page-subtitle').textContent = `${ctx.reference.code} reference configuration · ${ctx.codes}`;
  _crvEl('crv-view-running').innerHTML = `
    <div class="card crv-run" role="status">
      <div class="crv-run-top">
        <div>
          <div class="crv-run-stage">Running the review…</div>
          <div class="crv-run-line">The server compares each selected business unit with ${_crvEsc(ctx.reference.code)}. Results appear as soon as it finishes.</div>
        </div>
        <button class="btn-ghost" onclick="crvNewReview()">Cancel</button>
      </div>
      <div class="crv-hint" style="margin-top:14px;">What the review checks</div>
      <ul style="margin:6px 0 0 18px;line-height:1.7;font-size:13px;">
        ${CRV_STAGES.map((s) => `<li><strong>${_crvEsc(s.name)}</strong>: ${_crvEsc(s.line(ctx))}</li>`).join('')}
      </ul>
    </div>`;
  _crvShow('running');
}

// ── 3. results ───────────────────────────────────────────────────────────────

const _crvToneIcon = {
  issue: '<path d="M12 8v5M12 16.5v.01"/><path d="M10.3 3.9L2.4 17.5A2 2 0 004.1 20.5h15.8a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z"/>',
  missing: '<circle cx="12" cy="12" r="9"/><path d="M8 12h8"/>',
  review: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  unknown: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 114 2c-.9.6-1.5 1-1.5 2M12 16.5v.01"/>',
  expected: '<path d="M7 7h11l-3-3M17 17H6l3 3"/>',
  aligned: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  neutral: '<path d="M4 7h16M4 12h16M4 17h10"/>',
};

function _crvTag(status) {
  const s = CRV_STATUS[status];
  return `<span class="crv-tag crv-tone-${s.tone}"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${_crvToneIcon[s.tone]}</svg>${_crvEsc(s.label)}</span>`;
}

function _crvLocalKey() { return `crv:${crv.projectId}:review-state`; }
function _crvStateMap() {
  // In-memory copy first (storage can be blocked); localStorage keeps it across reloads.
  if (crv.memState && crv.memState.key === _crvLocalKey()) return crv.memState.map;
  let map = {};
  try { map = JSON.parse(localStorage.getItem(_crvLocalKey()) || '{}') || {}; } catch (e) { /* storage unavailable */ }
  crv.memState = { key: _crvLocalKey(), map };
  return map;
}
function _crvSetState(findingId, state) {
  const map = _crvStateMap();
  if (state) map[findingId] = state; else delete map[findingId];
  try { localStorage.setItem(_crvLocalKey(), JSON.stringify(map)); } catch (e) { /* kept in memory only */ }
}
function _crvGetState(findingId) { return _crvStateMap()[findingId] || null; }
const _crvStateLabel = { reviewed: 'Reviewed', actioned: 'Flagged for follow-up', dismissed: 'Dismissed' };

function _crvRenderResults() {
  const rv = crv.review;
  const s = rv.summary;
  _crvEl('crv-page-subtitle').textContent =
    `${rv.reference.code} reference configuration · ${s.business_units_compared} business ${_crvPlural(s.business_units_compared, 'unit', 'units')} compared`;
  const c = s.counts;

  const cards = [
    { key: 'ALL',                 tone: 'neutral',  value: s.checks_reviewed,       label: 'Configuration items reviewed', note: `${s.items_reviewed} items across ${s.business_units_compared} business ${_crvPlural(s.business_units_compared, 'unit', 'units')}` },
    { key: 'ALIGNED',             tone: 'aligned',  value: s.aligned,               label: 'Aligned',               note: `${c.MATCH} match, ${c.CONFIGURED_CORRECTLY} correct for country` },
    { key: 'EXPECTED_DIFFERENCE', tone: 'expected', value: s.expected_differences,  label: 'Expected differences',  note: 'Explained by country or exception' },
    { key: 'REVIEW_RECOMMENDED',  tone: 'review',   value: s.review_recommended,    label: 'Review recommended',    note: 'Needs a human decision' },
    { key: 'POTENTIAL_ISSUE',     tone: 'issue',    value: s.potential_issues,      label: 'Potential issues',      note: 'Breaks a business rule' },
    { key: 'INCOMPLETE',          tone: 'missing',  value: s.missing_or_incomplete, label: 'Missing / incomplete',  note: `${c.MISSING} missing, ${c.UNKNOWN} not verified` },
  ];

  const total = s.checks_reviewed || 1;
  const order = ['MATCH', 'CONFIGURED_CORRECTLY', 'EXPECTED_DIFFERENCE', 'REVIEW_RECOMMENDED', 'POTENTIAL_ISSUE', 'MISSING', 'UNKNOWN'];
  const actions = s.action_center.map((a) => `
    <button class="crv-action" onclick="crvApplyFilter(${jsArg(a.filter)})">
      <span class="crv-action-count crv-tone-${a.tone}">${a.count}</span>
      <span class="crv-action-label">${_crvEsc(a.label)}</span>
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>
    </button>`).join('');

  const attention = rv.results.filter((r) => CRV_STATUS[r.status].group === 'attention');
  const reviewedCount = attention.filter((r) => _crvGetState(r.id)).length;

  _crvEl('crv-view-results').innerHTML = `
    <div class="crv-hero">
      <div class="crv-hero-head">
        <span class="crv-complete-mark" aria-hidden="true"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">${_crvToneIcon.aligned}</svg></span>
        <span class="crv-complete-title">Review complete</span>
      </div>
      <ul class="crv-headline">
        ${s.headline.map((h) => `<li class="crv-tone-${h.tone}"><span class="crv-dot crv-fill-${h.tone}"></span>${_crvEsc(h.text)}</li>`).join('')}
      </ul>
    </div>

    <div class="crv-kpis">
      ${cards.map((k) => `
        <button class="crv-kpi crv-tone-${k.tone}" onclick="crvApplyFilter(${jsArg(k.key)})" aria-label="${_crvEsc(k.label)}: ${k.value}. Show these items.">
          <span class="crv-kpi-icon" aria-hidden="true"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">${_crvToneIcon[k.tone]}</svg></span>
          <span class="crv-kpi-value">${k.value}</span>
          <span class="crv-kpi-label">${_crvEsc(k.label)}</span>
          <span class="crv-kpi-note">${_crvEsc(k.note)}</span>
        </button>`).join('')}
    </div>

    <div class="crv-charts">
      <div class="card crv-card crv-chart">
        <div class="card-title">Status distribution</div>
        ${_crvDonut(c, order, total)}
      </div>
      <div class="card crv-card crv-chart">
        <div class="card-title">Business unit health</div>
        ${_crvBuBars(s.per_bu, order)}
      </div>
      <div class="card crv-card crv-chart">
        <div class="card-title">By configuration area</div>
        ${_crvCategoryBars(s.per_category, order)}
      </div>
    </div>

    <div class="card crv-card">
      <div class="crv-card-head">
        <div class="card-title" style="margin-bottom:0;">Business unit comparison</div>
        <span class="crv-hint">Current values, marked where they differ from the reference.</span>
      </div>
      <div class="crv-table-wrap">${_crvComparisonTable(s.comparison)}</div>
      <div class="crv-legend crv-legend-table">
        ${['EXPECTED_DIFFERENCE', 'REVIEW_RECOMMENDED', 'POTENTIAL_ISSUE', 'MISSING'].map((k) =>
          `<span class="crv-legend-item"><span class="crv-dot crv-fill-${CRV_STATUS[k].tone}"></span>${_crvEsc(CRV_STATUS[k].label)}</span>`).join('')}
        <span class="crv-legend-item">No mark: aligned with the reference</span>
      </div>
    </div>

    <div class="crv-main-grid">
      <div class="crv-main-col">
        <div class="crv-toolbar" role="toolbar" aria-label="Filter results">
          <div class="crv-chips" id="crv-chips"></div>
          <div class="crv-toolbar-right">
            <select id="crv-bu-filter" class="crv-select crv-select-sm" aria-label="Filter by business unit" onchange="crvSetBu(this.value)">
              <option value="ALL">All business units</option>
              ${rv.compared.map((b) => `<option value="${_crvEsc(b.code)}">${_crvEsc(b.code)} – ${_crvEsc(b.name)}</option>`).join('')}
            </select>
            <input id="crv-search" class="crv-search" type="search" placeholder="Search configuration, reason or status" aria-label="Search findings" oninput="crvSetQuery(this.value)">
          </div>
        </div>
        <div id="crv-sections"></div>
      </div>
      <aside class="crv-rail">
        <div class="card crv-card">
          <div class="card-title">Action center</div>
          ${actions ? `<div class="crv-actions">${actions}</div>` : '<div class="crv-hint">Nothing needs action.</div>'}
          ${attention.length ? `<div class="crv-progress-note"><div class="crv-mini-bar"><span style="width:${(reviewedCount / attention.length * 100).toFixed(0)}%"></span></div>${reviewedCount} of ${attention.length} findings reviewed</div>` : ''}
          <button class="btn-outline crv-export" onclick="crvExport()"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12M7 10l5 5 5-5M4 20h16"/></svg>Export review report</button>
        </div>
        <div class="card crv-card">
          <div class="card-title">How findings are classified</div>
          <dl class="crv-how">
            <dt>Reference Configuration</dt><dd>Compared value for value against ${_crvEsc(rv.reference.code)}.</dd>
            <dt>Country Rule</dt><dd>Differences explained by the business unit’s country.</dd>
            <dt>Business Rule</dt><dd>Controls that should be the same everywhere.</dd>
            <dt>Approved Exception</dt><dd>Differences someone has formally approved.</dd>
          </dl>
        </div>
      </aside>
    </div>`;
  _crvShow('results');
  _crvPaintFilters();
}

const _crvFilterOf = { MATCH: 'ALIGNED', CONFIGURED_CORRECTLY: 'ALIGNED', EXPECTED_DIFFERENCE: 'EXPECTED_DIFFERENCE', REVIEW_RECOMMENDED: 'REVIEW_RECOMMENDED', POTENTIAL_ISSUE: 'POTENTIAL_ISSUE', MISSING: 'INCOMPLETE', UNKNOWN: 'INCOMPLETE' };

function _crvStack(counts, order, total, label) {
  const segs = order.filter((k) => counts[k]).map((k) =>
    `<span class="crv-seg crv-fill-${CRV_STATUS[k].tone}" style="flex:${counts[k]}" title="${_crvEsc(CRV_STATUS[k].label)}: ${counts[k]}"></span>`).join('');
  return `<div class="crv-stack" role="img" aria-label="${_crvEsc(label)}">${segs}</div>`;
}

function _crvDonut(counts, order, total) {
  const R = 15.9155; let offset = 0;
  const arcs = order.filter((k) => counts[k]).map((k) => {
    const pct = counts[k] / total * 100;
    const gap = pct > 4 ? 0.6 : 0;
    const arc = `<circle class="crv-donut-seg crv-fill-${CRV_STATUS[k].tone}" cx="21" cy="21" r="${R}" stroke-dasharray="${(pct - gap).toFixed(2)} ${(100 - pct + gap).toFixed(2)}" stroke-dashoffset="${(25 - offset).toFixed(2)}"><title>${_crvEsc(CRV_STATUS[k].label)}: ${counts[k]}</title></circle>`;
    offset += pct;
    return arc;
  }).join('');
  const aligned = (counts.MATCH || 0) + (counts.CONFIGURED_CORRECTLY || 0);
  const rows = order.filter((k) => counts[k]).map((k) =>
    `<li><button class="crv-leg-row" onclick="crvApplyFilter(${jsArg(_crvFilterOf[k])})"><span class="crv-dot crv-fill-${CRV_STATUS[k].tone}"></span><span class="crv-leg-name">${_crvEsc(CRV_STATUS[k].label)}</span><b>${counts[k]}</b><span class="crv-leg-pct">${Math.round(counts[k] / total * 100)}%</span></button></li>`).join('');
  return `<div class="crv-donut-wrap">
    <div class="crv-donut">
      <svg viewBox="0 0 42 42" role="img" aria-label="${total} checks: ${aligned} aligned"><circle class="crv-donut-track" cx="21" cy="21" r="${R}"/>${arcs}</svg>
      <div class="crv-donut-center"><span class="crv-donut-num">${Math.round(aligned / total * 100)}%</span><span class="crv-donut-sub">aligned</span></div>
    </div>
    <ul class="crv-leg">${rows}</ul>
  </div>`;
}

function _crvBuBars(perBu, order) {
  const rows = perBu.map((b) => {
    const tone = { Aligned: 'aligned', Review: 'review', Issue: 'issue' }[b.overall] || 'neutral';
    const attention = ['REVIEW_RECOMMENDED', 'POTENTIAL_ISSUE', 'MISSING', 'UNKNOWN'].reduce((n, k) => n + (b.counts[k] || 0), 0);
    return `<button class="crv-bar-row" onclick="crvFocusBu(${jsArg(b.code)})" aria-label="${_crvEsc(b.code)}: ${attention} items need attention. Show them.">
      <span class="crv-bar-top"><span class="crv-bu-code">${_crvEsc(b.code)}</span><span class="crv-bar-name">${_crvEsc(b.country_name || b.name)}</span>
        <span class="crv-overall crv-tone-${tone}"><span class="crv-dot crv-fill-${tone}"></span>${_crvEsc(b.overall)}</span></span>
      ${_crvStack(b.counts, order, b.checks, `${b.code}: ${b.checks} checks by status`)}
      <span class="crv-bar-foot">${attention ? `${attention} of ${b.checks} need attention` : `All ${b.checks} checks aligned or explained`}</span>
    </button>`;
  }).join('');
  return `<div class="crv-bar-list">${rows}</div>`;
}

function _crvCategoryBars(perCat, order) {
  const rows = Object.entries(perCat).map(([name, counts]) => {
    const n = Object.values(counts).reduce((a, b) => a + b, 0);
    const attention = ['REVIEW_RECOMMENDED', 'POTENTIAL_ISSUE', 'MISSING', 'UNKNOWN'].reduce((t, k) => t + (counts[k] || 0), 0);
    return `<div class="crv-cat-row">
      <span class="crv-cat-name">${_crvEsc(name)}</span>
      ${_crvStack(counts, order, n, `${name}: ${n} checks by status`)}
      <span class="crv-cat-n ${attention ? 'has-attn' : ''}">${attention || '–'}</span>
    </div>`;
  }).join('');
  return `<div class="crv-cat-head"><span>Area</span><span>Checks by status</span><span>Attention</span></div>${rows}`;
}

function crvFocusBu(code) {
  crv.buFilter = code; crv.filter = 'ALL';
  _crvPaintFilters();
  _crvEl('crv-chips')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

function _crvComparisonTable(table) {
  const head = ['Business unit', 'Country', ...table.columns.map((c) => c.label), 'Overall status'];
  const mark = (cell) => {
    if (!cell.status) return '';
    const tone = CRV_STATUS[cell.status].tone;
    if (tone === 'aligned') return '';
    return `<span class="crv-cell-mark crv-tone-${tone}" title="${_crvEsc(CRV_STATUS[cell.status].label)}"><span class="crv-dot crv-fill-${tone}"></span><span class="crv-sr">${_crvEsc(CRV_STATUS[cell.status].label)}</span></span>`;
  };
  const rows = table.rows.map((r) => {
    const cells = r.cells.map((cell) => {
      const inner = `<span class="crv-cell-value">${_crvEsc(cell.value)}</span>${mark(cell)}`;
      return `<td>${cell.finding_id ? `<button class="crv-cell-btn" onclick="crvOpenFinding(${jsArg(cell.finding_id)})">${inner}</button>` : inner}</td>`;
    }).join('');
    const overallClass = { Reference: 'neutral', Aligned: 'aligned', Review: 'review', Issue: 'issue' }[r.overall] || 'neutral';
    return `<tr class="${r.is_reference ? 'is-reference' : ''}">
      <th scope="row"><span class="crv-bu-code">${_crvEsc(r.code)}</span><span class="crv-table-sub">${_crvEsc(r.name)}</span></th>
      <td>${_crvEsc(r.country_name)}</td>${cells}
      <td><span class="crv-overall crv-tone-${overallClass}"><span class="crv-dot crv-fill-${overallClass}"></span>${_crvEsc(r.overall)}</span></td>
    </tr>`;
  }).join('');
  return `<table class="crv-table"><thead><tr>${head.map((h) => `<th scope="col">${_crvEsc(h)}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table>`;
}

// ── filtering ────────────────────────────────────────────────────────────────

function crvApplyFilter(key) {
  crv.filter = CRV_FILTER_ALIAS[key] || key;
  _crvPaintFilters();
  document.getElementById('crv-chips')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
}
function crvSetBu(code) { crv.buFilter = code; _crvPaintFilters(); }
function crvSetQuery(q) {
  crv.query = q.trim().toLowerCase();
  clearTimeout(crv.queryTimer);
  crv.queryTimer = setTimeout(() => _crvPaintFilters(true), 150);
}

function _crvFiltered() {
  const filter = CRV_FILTERS.find((f) => f.key === crv.filter) || CRV_FILTERS[0];
  const q = crv.query;
  return crv.review.results.filter((r) => {
    if (!filter.match(r)) return false;
    if (crv.buFilter !== 'ALL' && r.bu !== crv.buFilter) return false;
    if (!q) return true;
    return [r.name, r.bu, r.bu_name, r.category, r.reason, CRV_STATUS[r.status].label, r.current_value, r.reference_value]
      .some((v) => String(v).toLowerCase().includes(q));
  });
}

function _crvPaintFilters(keepSearchFocus) {
  // Counts on the chips respect the BU filter and search, so they always match
  // what clicking the chip would list.
  const base = crv.review.results.filter((r) => {
    if (crv.buFilter !== 'ALL' && r.bu !== crv.buFilter) return false;
    if (!crv.query) return true;
    return [r.name, r.bu, r.bu_name, r.category, r.reason, CRV_STATUS[r.status].label, r.current_value, r.reference_value]
      .some((v) => String(v).toLowerCase().includes(crv.query));
  });
  _crvEl('crv-chips').innerHTML = CRV_FILTERS.map((f) => {
    const n = base.filter(f.match).length;
    return `<button class="crv-chip ${crv.filter === f.key ? 'is-active' : ''}" aria-pressed="${crv.filter === f.key}" onclick="crvApplyFilter(${jsArg(f.key)})">${_crvEsc(f.label)} <span>${n}</span></button>`;
  }).join('');
  const bu = _crvEl('crv-bu-filter'); if (bu) bu.value = crv.buFilter;
  _crvPaintSections();
  if (keepSearchFocus) _crvEl('crv-search')?.focus();
}

function _crvPaintSections() {
  const rows = _crvFiltered();
  const attention = rows.filter((r) => CRV_STATUS[r.status].group === 'attention');
  const expected = rows.filter((r) => r.status === 'EXPECTED_DIFFERENCE');
  const aligned = rows.filter((r) => CRV_STATUS[r.status].group === 'aligned');
  const out = [];

  if (attention.length) {
    out.push(`<section class="card crv-card" aria-labelledby="crv-h-attn">
      <div class="crv-card-head"><div class="card-title" id="crv-h-attn" style="margin-bottom:0;">Findings requiring attention</div><span class="crv-count">${attention.length}</span></div>
      <div class="crv-findings">${attention.map(_crvFindingRow).join('')}</div></section>`);
  }
  if (expected.length) {
    out.push(`<section class="card crv-card" aria-labelledby="crv-h-exp">
      <div class="crv-card-head"><div class="card-title" id="crv-h-exp" style="margin-bottom:0;">Expected differences</div><span class="crv-count">${expected.length}</span></div>
      <p class="crv-section-note">Different from the reference, and explained. These are not defects.</p>
      <div class="crv-table-wrap"><table class="crv-table crv-table-flat">
        <thead><tr><th scope="col">Business unit</th><th scope="col">Configuration</th><th scope="col">Reference to current</th><th scope="col">Reason</th><th scope="col">Source</th></tr></thead>
        <tbody>${expected.map((r) => `<tr class="crv-row-click" tabindex="0" role="button" aria-label="${_crvEsc(r.bu + ' ' + r.name)}: view details" onclick="crvOpenFinding(${jsArg(r.id)})" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();crvOpenFinding(${jsArg(r.id)})}">
          <td><span class="crv-bu-code">${_crvEsc(r.bu)}</span></td><td>${_crvEsc(r.name)}</td><td><span class="crv-from">${_crvEsc(r.reference_value)}</span><span class="crv-arrow" aria-label="to">\u2192</span><span class="crv-to">${_crvEsc(r.current_value)}</span></td>
          <td>${_crvEsc(r.reason)}</td><td><span class="crv-source">${_crvEsc(r.rule_source)}</span></td></tr>`).join('')}</tbody></table></div></section>`);
  }
  if (aligned.length) {
    const byItem = new Map();
    aligned.forEach((r) => {
      if (!byItem.has(r.item_id)) byItem.set(r.item_id, { name: r.name, category: r.category, rows: [] });
      byItem.get(r.item_id).rows.push(r);
    });
    out.push(`<section class="card crv-card" aria-labelledby="crv-h-ok">
      <div class="crv-card-head"><div class="card-title" id="crv-h-ok" style="margin-bottom:0;">Configuration aligned</div><span class="crv-count">${aligned.length}</span></div>
      <ul class="crv-aligned">${[...byItem.values()].map((g) => `
        <li><span class="crv-aligned-name">${_crvEsc(g.name)}<span class="crv-aligned-cat">${_crvEsc(g.category)}</span></span>
        <span class="crv-aligned-bus">${g.rows.map((r) => `<button class="crv-bu-pill" onclick="crvOpenFinding(${jsArg(r.id)})" title="${_crvEsc(CRV_STATUS[r.status].label)}: ${_crvEsc(r.current_value)}">${_crvEsc(r.bu)}</button>`).join('')}</span></li>`).join('')}</ul></section>`);
  }
  if (!out.length) {
    out.push(`<div class="card crv-card crv-empty"><div class="crv-state-title">No items match</div>
      <div class="crv-state-text">Try a different filter or clear the search.</div>
      <button class="btn-ghost" onclick="crvClearFilters()">Clear filters</button></div>`);
  }
  _crvEl('crv-sections').innerHTML = out.join('');
}

function crvClearFilters() {
  crv.filter = 'ALL'; crv.buFilter = 'ALL'; crv.query = '';
  const s = _crvEl('crv-search'); if (s) s.value = '';
  _crvPaintFilters();
}

function _crvFindingRow(r) {
  const state = _crvGetState(r.id);
  return `<div class="crv-finding crv-edge-${CRV_STATUS[r.status].tone} ${state ? 'is-handled' : ''}" tabindex="0" role="button"
      aria-label="${_crvEsc(r.bu + ' ' + r.name + ', ' + CRV_STATUS[r.status].label)}: view details"
      onclick="crvOpenFinding(${jsArg(r.id)})" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();crvOpenFinding(${jsArg(r.id)})}">
    <div class="crv-finding-id">
      <div class="crv-finding-bu"><span class="crv-bu-code">${_crvEsc(r.bu)}</span><span class="crv-finding-cat">${_crvEsc(r.category)}</span></div>
      <div class="crv-finding-name">${_crvEsc(r.name)}</div>
      <div class="crv-finding-tags">${_crvTag(r.status)}${state ? `<span class="crv-state-tag">${_crvStateLabel[state]}</span>` : ''}</div>
    </div>
    <div class="crv-finding-body">
      <div class="crv-finding-values">
        <div><span class="crv-k">Current</span><span class="crv-v crv-v-current">${_crvEsc(r.current_value)}</span></div>
        <div><span class="crv-k">Reference</span><span class="crv-v">${_crvEsc(r.expected_value)}</span></div>
      </div>
      <p class="crv-finding-text">${_crvEsc(r.why_it_matters || r.reason)}</p>
      <p class="crv-finding-action"><span class="crv-k">Action</span> ${_crvEsc(r.recommended_action)}</p>
    </div>
  </div>`;
}

// ── drawer ───────────────────────────────────────────────────────────────────

function crvOpenFinding(id) {
  const r = crv.review.results.find((x) => x.id === id);
  if (!r) return;
  crv.openFindingId = id;
  crv.lastFocus = document.activeElement;
  _crvPaintDrawer(r);
  const drawer = _crvEl('crv-drawer');
  drawer.classList.remove('hidden');
  requestAnimationFrame(() => { drawer.classList.add('is-open'); _crvEl('crv-drawer-close')?.focus(); });
  if (window.F2UI && !crv.release) crv.release = F2UI.trapFocus(drawer.querySelector('.crv-drawer-panel') || drawer);
}

function crvCloseDrawer() {
  const drawer = _crvEl('crv-drawer');
  if (!drawer) return;
  crv.openFindingId = null;
  if (crv.release) { crv.release(); crv.release = null; }
  drawer.classList.remove('is-open');
  drawer.classList.add('hidden');
  if (crv.lastFocus && document.contains(crv.lastFocus)) crv.lastFocus.focus();
}

function _crvPaintDrawer(r) {
  const state = _crvGetState(r.id);
  const actionable = CRV_STATUS[r.status].group === 'attention';
  const verdict = {
    MATCH: 'Matches the reference configuration.',
    CONFIGURED_CORRECTLY: 'Configured correctly for this business unit.',
    EXPECTED_DIFFERENCE: 'Different from the reference, and expected. This is not a defect.',
    REVIEW_RECOMMENDED: 'Differs from the reference. A person should confirm it is intended.',
    POTENTIAL_ISSUE: 'Breaks a business rule. Needs attention.',
    MISSING: 'A required configuration is empty.',
    UNKNOWN: 'There is not enough information to assess this item.',
  }[r.status];
  const field = (k, v, cls) => `<div class="crv-d-field"><div class="crv-k">${k}</div><div class="crv-d-val ${cls || ''}">${_crvEsc(v)}</div></div>`;
  _crvEl('crv-drawer-body').innerHTML = `
    <div class="crv-d-head">
      <div class="crv-d-eyebrow">${_crvEsc(r.category)} · ${_crvEsc(r.bu)} ${_crvEsc(r.bu_name)}</div>
      <h2 class="crv-d-title" id="crv-drawer-title">${_crvEsc(r.name)}</h2>
      <div class="crv-d-status">${_crvTag(r.status)}${state ? `<span class="crv-state-tag">${_crvStateLabel[state]}</span>` : ''}</div>
      <p class="crv-d-verdict">${_crvEsc(verdict)}</p>
    </div>
    <div class="crv-d-compare">
      ${field('Reference configuration', r.reference_value)}
      ${field('Current configuration', r.current_value, 'crv-v-current')}
      ${field('Expected configuration', r.expected_value)}
    </div>
    <div class="crv-d-section"><div class="crv-k">Reason</div><p>${_crvEsc(r.reason)}</p></div>
    ${r.why_it_matters ? `<div class="crv-d-section"><div class="crv-k">Why it matters</div><p>${_crvEsc(r.why_it_matters)}</p></div>` : ''}
    <div class="crv-d-section crv-d-prov">
      <div class="crv-k">Rule and source</div>
      <dl>
        <dt>Source</dt><dd>${_crvEsc(r.rule_source)}</dd>
        <dt>Rule</dt><dd>${_crvEsc(r.rule_id)}</dd>
        <dt>Basis</dt><dd>${_crvEsc(r.rule_text)}</dd>
      </dl>
    </div>
    ${r.recommended_action ? `<div class="crv-d-section"><div class="crv-k">Recommended action</div><p>${_crvEsc(r.recommended_action)}</p></div>` : ''}`;
  _crvEl('crv-drawer-foot').innerHTML = actionable
    ? (state
        ? `<span class="crv-hint">${_crvStateLabel[state]} (saved in this browser only)</span><button class="btn-ghost" onclick="crvSetFindingState(${jsArg(r.id)}, null)">Reopen</button>`
        : `<button class="btn-primary" onclick="crvSetFindingState(${jsArg(r.id)}, 'reviewed')">Mark reviewed</button>
           <button class="btn-outline" onclick="crvSetFindingState(${jsArg(r.id)}, 'actioned')">Flag for follow-up</button>
           <button class="btn-ghost" onclick="crvSetFindingState(${jsArg(r.id)}, 'dismissed')">Dismiss</button>
           <span class="crv-hint">Marks are saved in this browser only.</span>`)
    : '<span class="crv-hint">No action needed.</span>';
}

function crvSetFindingState(id, state) {
  _crvSetState(id, state);
  const r = crv.review.results.find((x) => x.id === id);
  _crvPaintDrawer(r);
  _crvPaintSections();
  // Refresh the "n of m reviewed" note in the action centre without a full repaint.
  const attention = crv.review.results.filter((x) => CRV_STATUS[x.status].group === 'attention');
  const done = attention.filter((x) => _crvGetState(x.id)).length;
  const note = document.querySelector('.crv-progress-note');
  if (note) {
    note.querySelector('.crv-mini-bar span').style.width = (done / attention.length * 100).toFixed(0) + '%';
    note.lastChild.textContent = `${done} of ${attention.length} findings reviewed`;
  }
}

// ── export ───────────────────────────────────────────────────────────────────

async function crvExport() {
  const rv = crv.review;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${crv.projectId}/configuration-review/export`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reference: rv.reference.code, compare: rv.compared.map((b) => b.code) }),
    });
    if (!res.ok) throw new Error(`Export failed (${res.status})`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    const cd = res.headers.get('content-disposition') || '';
    const m = cd.match(/filename[^;=\n]*=["']?([^"'\n;]+)/i);
    a.href = url;
    a.download = m ? m[1] : `ConfigurationReview_${rv.reference.code}.xlsx`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  } catch (err) {
    const msg = 'Could not export the review report: ' + (window.F2UI ? F2UI.friendlyError(err) : err.message);
    if (window.F2UI) F2UI.toast(msg, 'error'); else alert(msg);
  }
}
