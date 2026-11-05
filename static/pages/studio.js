// QAVA Automation Studio (2026-11-04).
//
// One workspace: Overview, Test Discovery, Record & Create, Flow Builder, Test
// Repository, Components, Object Repository, Test Data, Test Suites, Execution
// Centre, Reports & Analytics, Environments, Settings & Governance.
//
// Every number and status on screen comes from /api/studio/*; runs execute in a
// separate worker or customer agent and this page only polls their recorded
// results. Runs against the local fixture application are labelled FIXTURE.
// Inline handlers build arguments with jsArg(); all data goes through esc().

const ST_AREAS = [
  ['overview', 'Overview', '<path d="M3 13h8V3H3zM13 21h8v-8h-8zM13 3v6h8V3zM3 21h8v-4H3z"/>'],
  ['discovery', 'Test Discovery', '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8 11h6M11 8v6"/>'],
  ['record', 'Record & Create', '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3.5" fill="currentColor"/>'],
  ['builder', 'Flow Builder', '<rect x="3" y="3" width="7" height="6" rx="1"/><rect x="14" y="15" width="7" height="6" rx="1"/><path d="M6.5 9v4a2 2 0 002 2H14"/>'],
  ['tests', 'Test Repository', '<path d="M4 4h16v16H4z"/><path d="M8 9h8M8 13h8M8 17h5"/>'],
  ['components', 'Components', '<path d="M12 2l9 5v10l-9 5-9-5V7z"/><path d="M12 12l9-5M12 12v10M12 12L3 7"/>'],
  ['objects', 'Object Repository', '<circle cx="12" cy="12" r="3"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>'],
  ['data', 'Test Data', '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>'],
  ['suites', 'Test Suites', '<path d="M3 7h18M3 12h18M3 17h12"/>'],
  ['runs', 'Execution Centre', '<polygon points="6 4 20 12 6 20 6 4"/>'],
  ['reports', 'Reports & Analytics', '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/>'],
  ['environments', 'Environments', '<rect x="2" y="4" width="20" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>'],
  ['governance', 'Settings & Governance', '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z"/>'],
];
const ST_STATUS_TEXT = {
  PASSED: 'Passed', FAILED: 'Failed', NOT_VERIFIED: 'Not verified', BLOCKED: 'Blocked', CANCELLED: 'Cancelled',
  RUNNING: 'Running', QUEUED: 'Queued', NOT_RUN: 'Not run', SKIPPED: 'Skipped', DONE: 'Done', DRAFT: 'Draft',
  IN_REVIEW: 'In review', APPROVED: 'Approved', RETIRED: 'Retired', NEEDS_REVIEW: 'Needs review', REJECTED: 'Rejected',
  HUMAN_AUTHORED: 'Human authored', PROPOSED: 'Proposed', ACCEPTED: 'Accepted', IMPLEMENTED_TESTED: 'Implemented & tested',
  AWAITING_LIVE_VALIDATION: 'Awaiting live validation', SEPARATE_RUNTIME: 'Needs separate runtime', NOT_SUPPORTED: 'Not supported',
  NOT_CHECKED: 'Not checked', REACHABLE: 'Reachable', UNREACHABLE: 'Unreachable', STABLE: 'Stable', WATCH: 'Watch',
  FRAGILE: 'Fragile', BROKEN: 'Broken', WAITING_FOR_EXTENSION: 'Waiting for extension', RECORDING: 'Recording',
  FINISHED: 'Saved', DISCARDED: 'Discarded', REVOKED: 'Revoked', PAUSED: 'Paused',
};
const ST_ACTIVE = new Set(['QUEUED', 'RUNNING']);
const ST_ICON = {
  navigate: ['↗', '#2563eb'], click: ['⊙', '#334155'], double_click: ['⊙', '#334155'], fill: ['✎', '#0f766e'],
  clear: ['⌫', '#0f766e'], select: ['▾', '#0f766e'], check: ['☑', '#0f766e'], uncheck: ['☐', '#0f766e'],
  press_key: ['⌨', '#475569'], hover: ['◌', '#475569'], upload_file: ['⇪', '#475569'], sign_in: ['🔑', '#7c3aed'],
  wait_visible: ['⏱', '#64748b'], wait_hidden: ['⏱', '#64748b'], wait_idle: ['⏱', '#64748b'], wait_seconds: ['⏱', '#64748b'],
  screenshot: ['▣', '#64748b'], set_variable: ['x', '#9333ea'], extract_text: ['⇲', '#9333ea'],
  assert_visible: ['✓', '#15803d'], assert_hidden: ['✓', '#15803d'], assert_text: ['✓', '#15803d'], assert_value: ['✓', '#15803d'],
  assert_enabled: ['✓', '#15803d'], assert_url: ['✓', '#15803d'], assert_count: ['✓', '#15803d'], assert_variable: ['✓', '#15803d'],
};

const st = {
  projects: [], pid: null, envs: [], envId: null, area: 'overview', meta: null, poll: null, imgs: {},
  ed: null, runId: null, recSession: null, recPoll: null, repoKind: 'test', dataTab: 'datasets', objTab: 'objects',
};

function esc(v) { return escapeHtml(v == null ? '' : String(v)); }
function _stEl(id) { return document.getElementById(id); }
function stChip(s, extra) { return `<span class="st-chip ${esc(s)}${extra ? ' ' + extra : ''}">${esc(ST_STATUS_TEXT[s] || String(s || '').replace(/_/g, ' '))}</span>`; }
function stTime(t) { return t ? new Date(t * 1000).toLocaleString() : '—'; }
function stAgo(t) {
  if (!t) return '—';
  const s = Date.now() / 1000 - t;
  if (s < 60) return 'just now'; if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`; return `${Math.round(s / 86400)} d ago`;
}
function stDur(a, b) { if (!a || !b) return '—'; const s = b - a; return s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} m ${Math.round(s % 60)} s`; }
function _stBase() { return `/api/studio/projects/${st.pid}`; }
async function stJson(url, opts) {
  const o = Object.assign({}, opts || {});
  if (o.json !== undefined) { o.method = o.method || 'POST'; o.body = JSON.stringify(o.json); delete o.json; }
  const res = await _apiFetch(url, o);
  let body = null;
  try { body = await res.json(); } catch (e) { /* not JSON */ }
  if (!res.ok) {
    let d = body && (body.detail || body.error);
    if (Array.isArray(d)) d = d.map((x) => x.msg || JSON.stringify(x)).join('; ');
    throw new Error(d || `Request failed (${res.status})`);
  }
  return body;
}
function stMsg(text, tone) {
  const el = _stEl('st-msg');
  if (!el) return;
  el.className = `st-msg ${text ? 'show' : ''} ${tone || 'info'}`;
  el.textContent = text || '';
  if (text && tone === 'ok') setTimeout(() => { if (el.textContent === text) stMsg(''); }, 5000);
}
function stCan(p) { return !!(st.meta && st.meta.permissions && st.meta.permissions[p]); }
function stModal(html) {
  stCloseModal();
  const d = document.createElement('div');
  d.className = 'st-modal-back'; d.id = 'st-modal';
  d.innerHTML = `<div class="st-modal" role="dialog" aria-modal="true">${html}</div>`;
  d.addEventListener('mousedown', (e) => { if (e.target === d) stCloseModal(); });
  document.body.appendChild(d);
  const f = d.querySelector('input,select,textarea'); if (f) f.focus();
}
function stCloseModal() { const m = _stEl('st-modal'); if (m) m.remove(); }
async function stImg(runId, name) {
  const key = `${st.pid}/${runId}/${name}`;
  if (st.imgs[key]) return st.imgs[key];
  const res = await _apiFetch(`${_stBase()}/runs/${runId}/evidence/${encodeURIComponent(name)}`);
  if (!res.ok) return '';
  st.imgs[key] = URL.createObjectURL(await res.blob());
  return st.imgs[key];
}
async function stHydrateImages(root) {
  for (const img of (root || document).querySelectorAll('img[data-ev]')) {
    const [rid, name] = img.dataset.ev.split('|');
    img.src = await stImg(rid, name);
    img.onclick = () => { const lb = document.createElement('div'); lb.className = 'st-lightbox'; lb.innerHTML = `<img src="${img.src}" alt="">`; lb.onclick = () => lb.remove(); document.body.appendChild(lb); };
  }
}
function stStopPolls() { if (st.poll) { clearInterval(st.poll); st.poll = null; } }

// ── shell ──────────────────────────────────────────────────────────────────
async function stInit(area, arg) {
  const root = _stEl('page-automation-studio');
  if (!root) return;
  if (!_stEl('st-body')) {
    root.innerHTML = `<div class="st-shell"><nav class="st-rail" aria-label="Automation Studio">
      <a class="st-rail-brand" onclick="navigateTo('projects'); pdInit();">
        <img src="/marketing/oracle-ai-site/assets/qava-logo-white.svg" alt="Qava by InfoBeans" />
      </a>
      <div class="st-rail-title">Automation Studio</div>
      ${ST_AREAS.map(([k, label, svg], i) => `${i === 2 || i === 9 || i === 11 ? '<div class="st-rail-sep"></div>' : ''}
        <a data-area="${k}" onclick="stGo(${jsArg(k)})"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${svg}</svg>${esc(label)}</a>`).join('')}
      <div class="st-rail-sep"></div><a onclick="navigateTo('projects'); pdInit();"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>Back to QAVA</a>
      </nav><div class="st-main"><div class="st-context">
        <label for="st-project">Project</label><select id="st-project" onchange="stSetProject(this.value)"></select>
        <label for="st-env">Environment</label><select id="st-env" onchange="stSetEnv(this.value)"></select>
        <span id="st-env-badge"></span><span class="st-spacer"></span>
        <span class="st-runner" id="st-runner"></span>
        <button class="st-btn primary" onclick="stGo('record')"><span class="st-rec"></span>Record</button>
      </div><div class="st-body"><div id="st-msg" class="st-msg"></div><div id="st-body"></div></div></div></div>`;
  }
  try {
    if (!st.meta) st.meta = await stJson('/api/studio/meta');
    st.projects = await stJson('/api/copilot/projects');
  } catch (e) { _stEl('st-body').innerHTML = `<div class="st-empty"><b>Automation Studio could not load</b>${esc(e.message)}</div>`; return; }
  if (!st.projects.length) { _stEl('st-body').innerHTML = '<div class="st-empty"><b>No projects yet</b>Create a project in QAVA first, or ask a project owner to add you as a member.</div>'; return; }
  if (!st.projects.some((p) => p.id === st.pid)) {
    let saved = null; try { saved = Number(localStorage.getItem('st.pid')); } catch (e) { /* storage blocked */ }
    st.pid = st.projects.some((p) => p.id === saved) ? saved : st.projects[0].id;
  }
  _stEl('st-project').innerHTML = st.projects.map((p) => `<option value="${p.id}" ${p.id === st.pid ? 'selected' : ''}>${esc(p.name)}</option>`).join('');
  await stLoadEnvs();
  stGo(area || st.area || 'overview', arg);
}
async function stLoadEnvs() {
  try { st.envs = (await stJson(`${_stBase()}/environments`)).environments; } catch (e) { st.envs = []; }
  if (!st.envs.some((e) => e.id === st.envId)) st.envId = st.envs.length ? st.envs[0].id : null;
  _stEl('st-env').innerHTML = st.envs.length ? st.envs.map((e) => `<option value="${e.id}" ${e.id === st.envId ? 'selected' : ''}>${esc(e.name)} · ${esc(e.tier)}</option>`).join('')
    : '<option value="">No environment yet</option>';
  stEnvBadge();
}
function stEnv() { return st.envs.find((e) => e.id === st.envId) || null; }
function stEnvBadge() {
  const e = stEnv();
  _stEl('st-env-badge').innerHTML = e ? `${stChip(e.adapter.status)} <span class="st-muted">${esc(e.adapter.name)}</span>${e.is_fixture ? ' ' + stChip('fixture', 'fixture').replace('fixture</span>', 'Fixture app</span>') : ''}` : '';
}
async function stSetProject(v) {
  st.pid = Number(v); st.envId = null; st.ed = null;
  try { localStorage.setItem('st.pid', String(st.pid)); } catch (e) { /* ignore */ }
  await stLoadEnvs(); stGo(st.area === 'builder' ? 'tests' : st.area);
}
function stSetEnv(v) { st.envId = Number(v) || null; stEnvBadge(); }
async function stRunnerStatus() {
  try {
    const w = (await stJson(`${_stBase()}/workers`)).workers;
    const on = w.filter((x) => x.online);
    _stEl('st-runner').innerHTML = `<span class="st-dot ${on.length ? 'on' : ''}"></span>${on.length ? `${on.length} runner${on.length > 1 ? 's' : ''} online` : 'No runner online'}`;
    _stEl('st-runner').title = on.length ? on.map((x) => x.name).join(', ') : 'Queued runs wait until a runner starts (python -m core.automation_studio.worker) or a customer agent connects.';
  } catch (e) { _stEl('st-runner').textContent = ''; }
}
function stGo(area, arg) {
  if (st.area === 'builder' && area !== 'builder' && st.ed && st.ed.dirty && !confirm('You have unsaved changes in the Flow Builder. Leave without saving?')) return;
  if (st.area === 'builder' && area !== 'builder') fbUnmountCanvas();
  stStopPolls(); if (area !== 'record' && st.recPoll) { clearInterval(st.recPoll); st.recPoll = null; }
  st.area = area; stMsg('');
  document.querySelectorAll('.st-rail a[data-area]').forEach((a) => a.classList.toggle('active', a.dataset.area === area));
  const body = _stEl('st-body');
  body.innerHTML = '<div class="st-muted">Loading…</div>';
  stRunnerStatus();
  const fn = {
    overview: stOverview, discovery: stDiscovery, record: stRecord, builder: stBuilder, tests: () => stRepository('test'),
    components: () => stRepository('component'), objects: stObjects, data: stData, suites: stSuites, runs: stRuns,
    reports: stReports, environments: stEnvironments, governance: stGovernance, guide: stGuide,
  }[area] || stOverview;
  Promise.resolve(fn(arg)).catch((e) => { body.innerHTML = `<div class="st-empty"><b>Something went wrong</b>${esc(e.message)}</div>`; });
}

// ── charts (inline SVG) ─────────────────────────────────────────────────────
const ST_COLORS = { PASSED: '#16a34a', FAILED: '#dc2626', NOT_VERIFIED: '#d97706', BLOCKED: '#ea580c', CANCELLED: '#9ca3af' };
function stStacked(days) {
  const keys = ['PASSED', 'FAILED', 'NOT_VERIFIED', 'BLOCKED', 'CANCELLED'];
  const max = Math.max(1, ...days.map((d) => keys.reduce((a, k) => a + (d[k] || 0), 0)));
  const w = 640, h = 170, bw = w / days.length;
  const bars = days.map((d, i) => {
    let y = h - 20; const parts = [];
    keys.forEach((k) => { const v = d[k] || 0; if (!v) return; const bh = (v / max) * (h - 34); y -= bh; parts.push(`<rect x="${i * bw + 4}" y="${y}" width="${bw - 8}" height="${bh}" fill="${ST_COLORS[k]}" rx="2"><title>${esc(d.day)}: ${v} ${esc(ST_STATUS_TEXT[k])}</title></rect>`); });
    const label = i % 2 === 0 ? `<text x="${i * bw + bw / 2}" y="${h - 4}" font-size="10" text-anchor="middle" fill="#8a8a98">${esc(d.day.slice(5))}</text>` : '';
    return parts.join('') + label;
  }).join('');
  return `<svg class="st-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="Test runs per day by result">${bars}</svg>
    <div class="st-row" style="margin-top:6px">${keys.map((k) => `<span class="st-muted"><span class="st-dot" style="background:${ST_COLORS[k]}"></span> ${esc(ST_STATUS_TEXT[k])}</span>`).join('')}</div>`;
}
function stDonut(mix) {
  const keys = Object.keys(ST_COLORS); const total = keys.reduce((a, k) => a + (mix[k] || 0), 0);
  if (!total) return '<div class="st-muted">No finished runs yet.</div>';
  let a0 = -Math.PI / 2; const r = 52, cx = 70, cy = 70;
  const segs = keys.filter((k) => mix[k]).map((k) => {
    const a1 = a0 + (mix[k] / total) * Math.PI * 2; const large = a1 - a0 > Math.PI ? 1 : 0;
    const p = mix[k] === total ? `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${ST_COLORS[k]}" stroke-width="18"/>`
      : `<path d="M ${cx + r * Math.cos(a0)} ${cy + r * Math.sin(a0)} A ${r} ${r} 0 ${large} 1 ${cx + r * Math.cos(a1)} ${cy + r * Math.sin(a1)}" fill="none" stroke="${ST_COLORS[k]}" stroke-width="18"><title>${mix[k]} ${esc(ST_STATUS_TEXT[k])}</title></path>`;
    a0 = a1; return p;
  }).join('');
  const passRate = Math.round(100 * (mix.PASSED || 0) / total);
  return `<div class="st-row" style="gap:18px"><svg viewBox="0 0 140 140" width="140" height="140" role="img" aria-label="Result mix">${segs}
    <text x="70" y="68" text-anchor="middle" font-size="20" font-weight="600" fill="#2f2f39">${passRate}%</text><text x="70" y="86" text-anchor="middle" font-size="10" fill="#8a8a98">passed</text></svg>
    <div>${keys.filter((k) => mix[k]).map((k) => `<div class="st-muted" style="margin:3px 0"><span class="st-dot" style="background:${ST_COLORS[k]}"></span> ${mix[k]} ${esc(ST_STATUS_TEXT[k])}</div>`).join('')}</div></div>`;
}

// ── Overview ────────────────────────────────────────────────────────────────
async function stOverview() {
  const o = await stJson(`${_stBase()}/overview`);
  const c = o.counts;
  const project = st.projects.find((p) => p.id === st.pid);
  const first = !c.tests && !c.environments;
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">${esc(project ? project.name : '')} · Automation overview</h1>
      <p class="st-sub">Health of this project's automated tests, from real recorded runs. Results against the local fixture application are labelled and kept apart from customer evidence.</p></div>
      <button class="st-btn" onclick="stGo('discovery')">Discover tests</button><button class="st-btn dark" onclick="stNewTest('test')">New test</button></div>
    ${first ? `<div class="st-card st-rec-card"><h3>Get started in three steps</h3><ol style="margin:0;padding-left:18px;font-size:13px;line-height:1.9">
      <li><a href="#" onclick="stGo('environments');return false">Register an environment</a> (application, URL, test user).</li>
      <li><a href="#" onclick="stGo('record');return false">Record a business process</a> with the QAVA Recorder extension, or <a href="#" onclick="stGo('discovery');return false">discover it from documents</a>.</li>
      <li>Add a verification, approve the test and run it from the Execution Centre.</li></ol></div>` : ''}
    <div class="st-grid st-g4">
      <div class="st-kpi" onclick="stGo('tests')"><b>${c.tests}</b><span>Tests · ${c.approved} approved, ${c.drafts} in progress</span></div>
      <div class="st-kpi" onclick="stGo('runs')"><b>${c.runs_14d}</b><span>Test runs in the last 14 days · ${o.queued} queued</span></div>
      <div class="st-kpi" onclick="stGo('components')"><b>${c.components}</b><span>Reusable components</span></div>
      <div class="st-kpi" onclick="stGo('objects')"><b>${c.objects}</b><span>Objects · ${c.open_healing} healing suggestion${c.open_healing === 1 ? '' : 's'}</span></div>
    </div>
    <div class="st-grid st-g3" style="margin-top:14px">
      <div class="st-card" style="grid-column:span 2"><h3>Runs per day</h3>${stStacked(o.trend)}</div>
      <div class="st-card"><h3>Result mix (last 200 runs)</h3>${stDonut(o.status_mix)}</div>
    </div>
    <div class="st-grid st-g2">
      <div class="st-card"><h3>Recent runs</h3>${o.recent_runs.length ? `<table class="st-table"><tr><th>Run</th><th>What</th><th>Result</th><th>When</th></tr>
        ${o.recent_runs.map((r) => `<tr class="click" onclick="stGo('runs', ${r.id})"><td>#${r.id}</td><td>${esc(r.kind === 'suite' ? 'Suite · ' + (r.suite_name || '') : (r.test_key || '') + ' ' + (r.test_name || ''))}
          ${r.is_fixture_environment ? '<span class="st-chip fixture">Fixture</span>' : ''}</td><td>${stChip(r.status)}</td><td class="st-muted">${stAgo(r.created_at)}</td></tr>`).join('')}</table>`
        : '<div class="st-muted">No runs yet.</div>'}</div>
      <div class="st-card"><h3>Recommendations <span class="st-muted">Coverage and quality advisor</span></h3>
        ${o.recommendations.length ? o.recommendations.map((r) => `<div class="st-rec-item st-sev-${esc(r.severity)}"><b>${esc(r.title)}</b><div class="st-muted">${esc(r.detail)}</div></div>`).join('') : '<div class="st-muted">Nothing to flag.</div>'}
        ${o.process_coverage.length ? `<h3 style="margin-top:14px">Process coverage</h3>${o.process_coverage.map((p) => `<div style="margin:6px 0"><div class="st-row" style="justify-content:space-between"><span style="font-size:13px">${esc(p.name)}</span><span class="st-muted">${Math.round(p.coverage * 100)}% · ${p.gaps} gap${p.gaps === 1 ? '' : 's'}</span></div><div class="st-bar"><i style="width:${Math.round(p.coverage * 100)}%"></i></div></div>`).join('')}` : ''}
      </div></div>`;
}

// ── Test Discovery ──────────────────────────────────────────────────────────
async function stDiscovery() {
  const [src, pr] = await Promise.all([stJson(`${_stBase()}/sources`), stJson(`${_stBase()}/processes`)]);
  const can = stCan('author_automation');
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Test Discovery</h1><p class="st-sub">Find business processes, scenarios and coverage gaps in functional documents (FDDs, BRDs, SOPs, process maps, manual tests, release notes). Every discovered step links back to the line it came from; nothing is invented. Review a process, then generate an editable end-to-end flow from it.</p></div></div>
    <div class="st-split"><div>
      <div class="st-card"><h3>Documents</h3>
        ${src.sources.length ? `<table class="st-table">${src.sources.map((s) => `<tr><td><input type="checkbox" class="st-src" value="${s.id}" checked aria-label="Use ${esc(s.title)}"></td><td><b>${esc(s.title)}</b><div class="st-muted">${esc(s.kind)} · ${(s.chars / 1000).toFixed(1)}k chars</div></td><td><button class="st-btn sm ghost" onclick="stShowSource(${s.id})">View</button></td></tr>`).join('')}</table>` : '<div class="st-muted">No documents yet.</div>'}
        ${can ? `<div class="st-row" style="margin-top:10px"><button class="st-btn" onclick="stAddSource()">Add document</button>
          <select id="st-disc-mode" style="width:auto"><option value="rules">Rule-based extraction</option><option value="ai">AI-assisted (verified quotes)</option></select>
          <button class="st-btn primary" onclick="stDiscover()" ${src.sources.length ? '' : 'disabled'}>Discover</button></div>` : ''}
      </div></div>
      <div id="st-procs">${pr.processes.length ? pr.processes.map(stProcessCard).join('') : '<div class="st-empty"><b>No processes discovered yet</b>Add a document and choose Discover.</div>'}</div>
    </div>`;
}
function stProcessCard(p) {
  const cov = p.coverage || { coverage: 0, gaps: [] };
  return `<div class="st-card"><div class="st-row" style="justify-content:space-between"><h3 style="margin:0">${esc(p.name)} ${p.domain ? `<span class="st-chip">${esc(p.domain)}</span>` : ''}</h3>
    <span>${stChip(p.review_status)} <span class="st-muted">${p.generated_by === 'ai' ? 'AI' : 'Rules'} · confidence ${Math.round(p.confidence * 100)}%</span></span></div>
    <p class="st-muted" style="margin:6px 0">${esc(p.description)}${p.actors.length ? ' · Actors: ' + esc(p.actors.join(', ')) : ''}</p>
    <div class="st-row" style="margin:6px 0"><div class="st-bar" style="flex:1"><i style="width:${Math.round(cov.coverage * 100)}%"></i></div><span class="st-muted">${Math.round(cov.coverage * 100)}% covered by tests</span></div>
    <table class="st-table"><tr><th>#</th><th>Step</th><th>Kind</th><th>Source</th></tr>${p.steps.map((s, i) => `<tr><td>${i + 1}</td><td>${esc(s.name)}
      ${s.negative ? ' <span class="st-chip warn">negative</span>' : ''}${s.boundary ? ' <span class="st-chip warn">boundary</span>' : ''}
      ${cov.gaps.some((g) => g.step_id === s.id) ? ' <span class="st-chip bad">no test</span>' : ''}</td><td class="st-muted">${esc(s.kind)}</td>
      <td><div class="st-quote">L${s.source_ref.line}: ${esc(s.source_ref.quote)}</div></td></tr>`).join('')}</table>
    <details style="margin-top:8px"><summary class="st-muted">Scenarios (${p.scenarios.length})</summary>${p.scenarios.map((s) => `<div class="st-rec-item">${stChip(s.type === 'positive' ? 'PASSED' : 'NOT_VERIFIED').replace(/>[^<]+</, `>${esc(s.type)}<`)} ${esc(s.name)}<div class="st-muted">${esc(s.basis)}</div></div>`).join('')}</details>
    ${stCan('author_automation') ? `<div class="st-row" style="margin-top:10px">
      ${p.review_status !== 'APPROVED' ? `<button class="st-btn" onclick="stReviewProcess(${p.id},'APPROVED')">Approve process</button><button class="st-btn ghost" onclick="stReviewProcess(${p.id},'REJECTED')">Reject</button>`
        : `<button class="st-btn primary" onclick="stGenerateFlow(${p.id})">Generate end-to-end flow</button>`}
      <button class="st-btn ghost danger" onclick="stDeleteProcess(${p.id})">Delete</button></div>` : ''}</div>`;
}
function stAddSource() {
  stModal(`<h3>Add a document</h3><div class="st-field"><label>Title</label><input id="st-src-title" type="text" placeholder="e.g. P2P Functional Design v3"></div>
    <div class="st-field"><label>Type</label><select id="st-src-kind">${['FDD', 'BRD', 'SOP', 'PROCESS_MAP', 'MANUAL_TESTS', 'RELEASE_NOTES', 'DEFECTS', 'OTHER'].map((k) => `<option>${k}</option>`).join('')}</select></div>
    <div class="st-field"><label>File (.docx, .pdf, .txt, .md, .csv)</label><input id="st-src-file" type="file" accept=".docx,.pdf,.txt,.md,.csv"></div>
    <div class="st-field"><label>…or paste text</label><textarea id="st-src-text" placeholder="Paste the process description"></textarea></div>
    <div class="st-row"><button class="st-btn primary" onclick="stSaveSource()">Add</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function stSaveSource() {
  const fd = new FormData();
  fd.append('title', _stEl('st-src-title').value.trim() || 'Document');
  fd.append('kind', _stEl('st-src-kind').value);
  fd.append('text', _stEl('st-src-text').value);
  const f = _stEl('st-src-file').files[0]; if (f) fd.append('file', f);
  try { await stJson(`${_stBase()}/sources`, { method: 'POST', body: fd }); stCloseModal(); stGo('discovery'); stMsg('Document added', 'ok'); }
  catch (e) { alert(e.message); }
}
async function stShowSource(id) {
  const s = await stJson(`${_stBase()}/sources/${id}`);
  stModal(`<h3>${esc(s.title)}</h3><pre class="st-mono" style="white-space:pre-wrap;max-height:60vh;overflow:auto">${s.text.split('\n').map((l, i) => `<span class="st-muted">${String(i + 1).padStart(4)}</span>  ${esc(l)}`).join('\n')}</pre><button class="st-btn" onclick="stCloseModal()">Close</button>`);
}
async function stDiscover() {
  const ids = [...document.querySelectorAll('.st-src:checked')].map((x) => Number(x.value));
  if (!ids.length) return stMsg('Select at least one document', 'bad');
  stMsg('Discovering processes…', 'info');
  try {
    const r = await stJson(`${_stBase()}/discovery/run`, { json: { source_ids: ids, mode: _stEl('st-disc-mode').value } });
    await stGo('discovery');
    stMsg(`${r.processes.length} process${r.processes.length === 1 ? '' : 'es'} found (${r.stats.mode})${r.stats.note ? '. ' + r.stats.note : ''}${r.stats.dropped_unsupported_steps ? `. ${r.stats.dropped_unsupported_steps} AI step(s) dropped because their quote was not in the document.` : ''}`, 'ok');
  } catch (e) { stMsg(e.message, 'bad'); }
}
async function stReviewProcess(id, status) {
  try { await stJson(`${_stBase()}/processes/${id}/review`, { json: { status } }); stGo('discovery'); } catch (e) { stMsg(e.message, 'bad'); }
}
async function stDeleteProcess(id) {
  if (!confirm('Delete this discovered process?')) return;
  try { await stJson(`${_stBase()}/processes/${id}`, { method: 'DELETE' }); stGo('discovery'); } catch (e) { stMsg(e.message, 'bad'); }
}
async function stGenerateFlow(id) {
  const env = stEnv();
  stModal(`<h3>Generate an end-to-end flow</h3><p class="st-sub">Creates a draft test with one stage per process step. Steps that match an existing component reuse it; the rest are marked "record this step". Nothing is invented: placeholders must be recorded and verifications added before approval.</p>
    <div class="st-field"><label>Application</label><select id="st-gen-app">${st.meta.adapters.filter((a) => a.runtime === 'playwright').map((a) => `<option value="${a.key}" ${env && env.application_type === a.key ? 'selected' : ''}>${esc(a.name)}</option>`).join('')}</select></div>
    <label class="st-row" style="font-size:13px"><input type="checkbox" id="st-gen-sign" checked> Start with the built-in "Sign in &amp; open task" component</label>
    <div class="st-row" style="margin-top:12px"><button class="st-btn primary" onclick="stDoGenerate(${id})">Generate</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function stDoGenerate(id) {
  try {
    const t = await stJson(`${_stBase()}/processes/${id}/generate-flow`, { json: { application: _stEl('st-gen-app').value, include_sign_in: _stEl('st-gen-sign').checked } });
    stCloseModal(); stGo('builder', t.id); stMsg(`Draft ${t.test_key} created from the process. Record each placeholder step.`, 'ok');
  } catch (e) { alert(e.message); }
}

// ── Record & Create ─────────────────────────────────────────────────────────
async function stRecord(arg) {
  const sessions = (await stJson(`${_stBase()}/recorder/sessions`)).sessions;
  const can = stCan('author_automation');
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Record &amp; Create</h1><p class="st-sub">Record a business process in the browser with the QAVA Recorder extension, build a test step by step, or generate one from a discovered process.</p></div></div>
    <div class="st-grid st-g3">
      <div class="st-card st-rec-card"><h3>Record in the browser</h3><p class="st-muted">Captures clicks, typing, list choices and checks in the selected environment. Passwords are never recorded; they become secret references.</p>
        <div class="st-field"><label>Environment</label><select id="st-rec-env">${st.envs.filter((e) => e.tier !== 'PROD').map((e) => `<option value="${e.id}" ${e.id === st.envId ? 'selected' : ''}>${esc(e.name)} · ${esc(e.adapter.name)}</option>`).join('') || '<option value="">Register an environment first</option>'}</select></div>
        <div class="st-field"><label>Recording name</label><input id="st-rec-name" type="text" placeholder="e.g. Create supplier invoice"></div>
        <button class="st-btn primary" onclick="stStartRecording()" ${can && st.envs.length ? '' : 'disabled'}><span class="st-rec"></span>Start recording</button></div>
      <div class="st-card"><h3>Build without recording</h3><p class="st-muted">Start an empty test in the visual Flow Builder and drag actions, checks, stages, decisions, loops and components onto the canvas.</p>
        <button class="st-btn dark" onclick="stNewTest('test')" ${can ? '' : 'disabled'}>New test</button> <button class="st-btn" onclick="stNewTest('component')" ${can ? '' : 'disabled'}>New component</button></div>
      <div class="st-card"><h3>Generate from a process</h3><p class="st-muted">Use Test Discovery to extract processes from FDDs, SOPs or manual tests, then generate an end-to-end flow with source traceability.</p>
        <button class="st-btn" onclick="stGo('discovery')">Open Test Discovery</button></div>
    </div>
    <div id="st-rec-live"></div>
    <div class="st-card"><h3>Recent recordings</h3>${sessions.length ? `<table class="st-table"><tr><th>Name</th><th>Status</th><th>Events</th><th>Started</th><th></th></tr>${sessions.map((s) => `<tr><td>${esc(s.name)}</td><td>${stChip(s.status)}</td><td>${s.last_seq}</td><td class="st-muted">${stAgo(s.created_at)}</td>
      <td>${s.status === 'RECORDING' || s.status === 'WAITING_FOR_EXTENSION' ? `<button class="st-btn sm" onclick="stWatchRecording(${s.id})">Open</button>` : s.test_id ? `<button class="st-btn sm ghost" onclick="stGo('builder', ${s.test_id})">Open test</button>` : ''}</td></tr>`).join('')}</table>` : '<div class="st-muted">No recordings yet.</div>'}</div>`;
  if (arg) stWatchRecording(arg);
}
async function stStartRecording() {
  const envId = Number(_stEl('st-rec-env').value);
  if (!envId) return stMsg('Choose an environment', 'bad');
  try {
    const s = await stJson(`${_stBase()}/recorder/sessions`, { json: { environment_id: envId, name: _stEl('st-rec-name').value.trim() } });
    st.recSession = s; stWatchRecording(s.id, s.pairing_code);
  } catch (e) { stMsg(e.message, 'bad'); }
}
async function stWatchRecording(id, code) {
  if (st.recPoll) clearInterval(st.recPoll);
  const draw = async () => {
    let r; try { r = await stJson(`${_stBase()}/recorder/sessions/${id}`); } catch (e) { return; }
    const s = r.session; const box = _stEl('st-rec-live'); if (!box) { clearInterval(st.recPoll); return; }
    box.innerHTML = `<div class="st-card st-rec-card"><div class="st-row" style="justify-content:space-between"><h3 style="margin:0">Recording: ${esc(s.name)} ${stChip(s.status)}${s.paused && s.status === 'RECORDING' ? ' ' + stChip('PAUSED') : ''}</h3>
      <span class="st-muted">Session expires ${stTime(s.expires_at)}</span></div>
      ${s.status === 'WAITING_FOR_EXTENSION' ? `<div class="st-grid st-g2" style="margin-top:12px"><div><p style="font-size:13px;margin:0 0 6px">Pairing code</p><div class="st-pair">${esc(code || s.pairing_code || '')}</div><p class="st-help">Works once, for this recording only. It expires with the session.</p></div>
        <ol style="font-size:13px;line-height:1.8;margin:0;padding-left:18px"><li>Open the environment in Chrome or Edge with the QAVA Recorder extension installed (<a href="#" onclick="stGo('governance');return false">install guide</a>).</li>
        <li>Click the QAVA Recorder toolbar icon to open its side panel.</li><li>Enter your QAVA address and this code, then choose <b>Start</b>.</li><li>Work through the process. Use <b>Add check</b> in the panel to verify a value or message.</li></ol></div>` : ''}
      <div class="st-grid st-g2" style="margin-top:10px"><div><b style="font-size:13px">Captured steps (${r.steps.length})</b><ol class="st-steps-live">${r.steps.map((x) => `<li>${esc(x.label)}${x.mutating ? ' <span class="fb2-badge commit">changes data</span>' : ''}</li>`).join('') || '<li class="st-muted">Waiting for the first action…</li>'}</ol></div>
      <div>${r.warnings.map((w) => `<div class="st-rec-item st-sev-medium">${esc(w)}</div>`).join('')}
        ${['RECORDING', 'WAITING_FOR_EXTENSION'].includes(s.status) ? `<div class="st-field" style="margin-top:8px"><label>Save as test named</label><input id="st-rec-save-name" type="text" value="${esc(s.name)}"></div>
        <div class="st-row"><button class="st-btn primary" onclick="stFinishRecording(${s.id})" ${r.events ? '' : 'disabled'}>Stop &amp; save test</button><button class="st-btn ghost danger" onclick="stDiscardRecording(${s.id})">Discard</button></div>` : ''}</div></div></div>`;
    if (!['RECORDING', 'WAITING_FOR_EXTENSION'].includes(s.status)) { clearInterval(st.recPoll); st.recPoll = null; }
  };
  await draw();
  st.recPoll = setInterval(() => { const n = _stEl('st-rec-save-name'); if (n && document.activeElement === n) return; draw(); }, 2000);
}
async function stFinishRecording(id) {
  const name = (_stEl('st-rec-save-name').value || '').trim() || 'Recorded test';
  try {
    const r = await stJson(`${_stBase()}/recorder/sessions/${id}/finish`, { json: { name } });
    if (st.recPoll) { clearInterval(st.recPoll); st.recPoll = null; }
    stGo('builder', r.test.id);
    stMsg(`Saved ${r.test.test_key} with ${r.test.steps} steps and ${r.objects_created} new objects. ${r.warnings.join(' ')}`, r.warnings.length ? 'info' : 'ok');
  } catch (e) { stMsg(e.message, 'bad'); }
}
async function stDiscardRecording(id) {
  if (!confirm('Discard this recording?')) return;
  await stJson(`${_stBase()}/recorder/sessions/${id}/discard`, { method: 'POST' }); stGo('record');
}
function stNewTest(kind) {
  stModal(`<h3>New ${kind === 'component' ? 'reusable component' : 'test'}</h3>
    <div class="st-field"><label>Name</label><input id="st-new-name" type="text" placeholder="${kind === 'component' ? 'e.g. Search supplier' : 'e.g. Create and validate invoice'}"></div>
    <div class="st-field"><label>Application</label><select id="st-new-app">${st.meta.adapters.map((a) => `<option value="${a.key}" ${stEnv() && stEnv().application_type === a.key ? 'selected' : ''}>${esc(a.name)}${a.runtime !== 'playwright' ? ' (separate runtime required)' : ''}</option>`).join('')}</select></div>
    <div class="st-field"><label>Folder</label><input id="st-new-folder" type="text" placeholder="e.g. Payables"></div>
    <div class="st-row"><button class="st-btn primary" onclick="stCreateTest(${jsArg(kind)})">Create</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function stCreateTest(kind) {
  const name = _stEl('st-new-name').value.trim();
  if (!name) return alert('Enter a name');
  try {
    const t = await stJson(`${_stBase()}/tests`, { json: { name, kind, application: _stEl('st-new-app').value, folder: _stEl('st-new-folder').value.trim() } });
    stCloseModal(); stGo('builder', t.id);
  } catch (e) { alert(e.message); }
}

// ── Test Repository / Components ────────────────────────────────────────────
async function stRepository(kind, q) {
  st.repoKind = kind;
  const params = new URLSearchParams({ kind, q: q || '', state: st.repoState || '', folder: st.repoFolder || '' });
  const r = await stJson(`${_stBase()}/tests?${params}`);
  const isComp = kind === 'component';
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">${isComp ? 'Components' : 'Test Repository'}</h1><p class="st-sub">${isComp ? 'Reusable business actions and subflows. Change a component once and every test that calls it picks up the change; the impact is shown before you approve.' : 'Every versioned test in this project. Editing an approved test creates a new draft version; the approved version keeps running until the draft is approved.'}</p></div>
      ${stCan('author_automation') && !isComp ? '<button class="st-btn" onclick="stMigrateDialog()">Import older tests</button>' : ''}
      ${stCan('author_automation') ? `<button class="st-btn dark" onclick="stNewTest(${jsArg(kind)})">New ${isComp ? 'component' : 'test'}</button>` : ''}</div>
    <div class="st-split"><div class="st-card"><h3>Folders</h3><div><a href="#" onclick="st.repoFolder='';stRepository(${jsArg(kind)});return false" style="font-size:13px;${!st.repoFolder ? 'font-weight:600' : ''}">All</a></div>
      ${r.folders.map((f) => `<div style="margin-top:6px"><a href="#" onclick="st.repoFolder=${jsArg(f)};stRepository(${jsArg(kind)});return false" style="font-size:13px;${st.repoFolder === f ? 'font-weight:600' : ''}">${esc(f)}</a></div>`).join('')}
      <h3 style="margin-top:16px">State</h3>${['', 'DRAFT', 'IN_REVIEW', 'APPROVED', 'RETIRED'].map((s) => `<div style="margin-top:4px"><label style="font-size:13px"><input type="radio" name="st-st" ${(st.repoState || '') === s ? 'checked' : ''} onchange="st.repoState=${jsArg(s)};stRepository(${jsArg(kind)})"> ${s ? esc(ST_STATUS_TEXT[s]) : 'Any'}</label></div>`).join('')}</div>
    <div class="st-card"><div class="st-row" style="margin-bottom:10px"><input id="st-repo-q" type="text" placeholder="Search by name, ID or tag" value="${esc(q || '')}" style="max-width:340px" onkeydown="if(event.key==='Enter')stRepository(${jsArg(kind)}, this.value)">
      <span class="st-muted">${r.tests.length} ${isComp ? 'component' : 'test'}${r.tests.length === 1 ? '' : 's'}</span></div>
      ${r.tests.length ? `<div class="st-scroll"><table class="st-table"><tr><th>ID</th><th>Name</th><th>Application</th><th>State</th><th>Version</th><th>Steps</th><th>${isComp ? 'Used by' : 'Checks'}</th>${isComp ? '' : '<th>Last run</th>'}<th>Updated</th></tr>
        ${r.tests.map((t) => `<tr class="click" onclick="stGo('builder', ${t.id})"><td class="st-mono">${esc(t.test_key)}</td><td><b>${esc(t.name)}</b>${t.is_system ? ' <span class="st-chip">Built-in</span>' : ''}${t.review_status === 'NEEDS_REVIEW' ? ' ' + stChip('NEEDS_REVIEW') : ''}
          ${t.origin && t.origin !== 'manual' ? `<div class="st-muted">${esc(t.origin)}</div>` : ''}${t.errors.length ? `<div class="st-muted" style="color:#b45309">${t.errors.length} issue${t.errors.length > 1 ? 's' : ''} to fix</div>` : ''}</td>
          <td class="st-muted">${esc((st.meta.adapters.find((a) => a.key === t.application_type) || {}).name || t.application_type)}</td><td>${stChip(t.state)}</td>
          <td>v${t.latest_version}${t.approved_version && t.approved_version !== t.latest_version ? `<div class="st-muted">v${t.approved_version} approved</div>` : ''}</td><td>${t.steps}</td>
          <td>${isComp ? '' : t.assertions ? t.assertions : '<span class="st-chip warn">none</span>'}</td>${isComp ? '' : `<td>${t.last_run ? stChip(t.last_run.status) : '<span class="st-muted">never</span>'}</td>`}
          <td class="st-muted">${stAgo(t.updated_at)}</td></tr>`).join('')}</table></div>`
        : `<div class="st-empty"><b>${isComp ? 'No components yet' : 'No tests yet'}</b>${isComp ? 'Select steps in a test and choose "Make component", or create one.' : 'Record a process or create a test to get started.'}</div>`}</div></div>`;
}

// ── Import older tests (read-only migration) ────────────────────────────────
async function stMigrateDialog() {
  const s = await stJson(`${_stBase()}/migration/sources`);
  const row = (fmt, id, label, meta, imported) => `<tr><td>${esc(label)}<div class="st-muted">${esc(meta)}</div></td>
    <td>${imported ? `<a href="#" onclick="stCloseModal();stGo('builder', ${imported.id});return false">${esc(imported.test_key)}</a>` : ''}</td>
    <td><button class="st-btn sm" onclick="stMigratePreview(${jsArg(fmt)}, ${id})">${imported ? 'Report' : 'Preview'}</button></td></tr>`;
  const flows = s.flow_versions.flatMap((f) => f.versions.map((v) => row('flow_version', v.id, `${f.name} · v${v.version_number}`, `Older Flow Builder · ${v.status} · ${v.steps} steps${v.source ? ' · ' + v.source : ''}`, v.imported_test)));
  const tests = s.executable_tests.map((d) => row('executable_test', d.id, `${d.tc_id} · automated v${d.version}`, `Approved automation of a generated test case · ${d.steps} steps`, d.imported_test));
  stModal(`<h3>Import older tests</h3><p class="st-sub">Copies tests from the older Flow Builder and from approved test-case automation into the QAVA test format. The originals are not changed. Each import is a draft with a report of anything that could not be mapped; nothing is dropped silently.</p>
    ${flows.length + tests.length ? `<div class="st-scroll" style="max-height:46vh"><table class="st-table"><tr><th>Older test</th><th>Imported as</th><th></th></tr>${flows.join('')}${tests.join('')}</table></div>` : '<div class="st-empty"><b>Nothing to import</b>This project has no tests in the older formats.</div>'}
    <div id="mig-out"></div><div class="st-row" style="margin-top:10px"><button class="st-btn ghost" onclick="stCloseModal()">Close</button></div>`);
}
async function stMigratePreview(fmt, id) {
  const r = await stJson(`${_stBase()}/migration/preview`, { json: { format: fmt, id } });
  const box = _stEl('mig-out');
  if (r.result === 'REJECTED') { box.innerHTML = `<div class="st-msg show bad">${esc(r.name)}: cannot be imported. ${esc(r.reason)}</div>`; return; }
  const list = (title, items, fn) => items.length ? `<h4 style="margin:10px 0 4px">${esc(title)} (${items.length})</h4>${items.slice(0, 20).map((x) => `<div class="st-muted">${esc(fn(x))}</div>`).join('')}` : '';
  box.innerHTML = `<div class="st-card" style="margin-top:12px"><div class="st-row" style="justify-content:space-between"><b>${esc(r.name)}</b>${stChip(r.result === 'MIGRATED' ? 'PASSED' : 'NOT_VERIFIED').replace(/>[^<]+</, `>${r.result === 'MIGRATED' ? 'Fully mapped' : 'Partly mapped'}<`)}</div>
    <p class="st-muted">${r.mapped.length} of ${r.steps_total} steps mapped · ${r.assertions} verification${r.assertions === 1 ? '' : 's'}${r.review_required.length ? ` · ${r.review_required.length} step(s) from AI or the knowledge base need review` : ''}</p>
    ${list('Need an element or address', r.needs_locator, (x) => `Step ${x.step}: ${x.target} (${x.reason})`)}
    ${list('Approximated', r.approximated, (x) => (x.step ? `Step ${x.step}: ` : '') + x.note)}
    ${list('Not supported', r.unsupported, (x) => (x.step ? `Step ${x.step}: ` : '') + (x.action || JSON.stringify(x.assertion || '')) + ' — ' + x.reason)}
    ${list('Kept in history, not mapped', r.not_mapped_fields, (x) => x.field)}
    ${list('Notes', r.notes, (x) => x)}
    ${list('Objects to add to the Object Repository', r.objects_to_import, (x) => `${x.name} (${x.locators} locator${x.locators === 1 ? '' : 's'})${x.locators_not_mapped.length ? ' · not mapped: ' + x.locators_not_mapped.join(', ') : ''}`)}
    <div class="st-row" style="margin-top:10px">${r.already_imported ? `<button class="st-btn" onclick="stCloseModal();stGo('builder', ${r.already_imported.id})">Open ${esc(r.already_imported.test_key)}</button>`
      : stCan('author_automation') ? `<button class="st-btn primary" onclick="stMigrateImport(${jsArg(fmt)}, ${id})">Import as draft</button>` : ''}</div></div>`;
}
async function stMigrateImport(fmt, id) {
  try {
    const r = await stJson(`${_stBase()}/migration/import`, { json: { format: fmt, id } });
    stCloseModal(); stGo('builder', r.test.id);
    stMsg(r.result === 'ALREADY_IMPORTED' ? `Already imported as ${r.test.test_key}.` : `Imported ${r.test.test_key} as a draft (${r.result === 'MIGRATED' ? 'fully mapped' : 'partly mapped: see the to-do items'}).`, r.result === 'MIGRATED' ? 'ok' : 'info');
  } catch (e) { _stEl('mig-out').insertAdjacentHTML('afterbegin', `<div class="st-msg show bad">${esc(e.message)}</div>`); }
}

// ── Flow Builder ────────────────────────────────────────────────────────────
const FB_PALETTE = [
  ['Navigation', [['navigate', 'Open page'], ['sign_in', 'Sign in (environment user)'], ['click', 'Click'], ['double_click', 'Double-click'], ['hover', 'Hover'], ['press_key', 'Press key']]],
  ['Enter data', [['fill', 'Enter text'], ['select', 'Select option'], ['check', 'Tick checkbox'], ['uncheck', 'Untick checkbox'], ['clear', 'Clear field'], ['upload_file', 'Upload file']]],
  ['Verify', [['assert_visible', 'Verify visible'], ['assert_text', 'Verify text / status'], ['assert_value', 'Verify field value'], ['assert_hidden', 'Verify not shown'], ['assert_enabled', 'Verify enabled'], ['assert_url', 'Verify page URL'], ['assert_count', 'Verify number of rows'], ['assert_variable', 'Verify saved value']]],
  ['Wait & capture', [['wait_visible', 'Wait until visible'], ['wait_hidden', 'Wait until gone'], ['wait_idle', 'Wait for page to settle'], ['wait_seconds', 'Pause'], ['screenshot', 'Capture screenshot'], ['extract_text', 'Save text to variable'], ['set_variable', 'Set variable']]],
  ['Flow control', [['@group', 'Stage'], ['@if', 'Decision (if / else)'], ['@loop', 'Repeat (loop)'], ['@try', 'Try with recovery'], ['@comment', 'Comment']]],
];
function fbTemplate(key) {
  const id = 'n_' + Math.random().toString(16).slice(2, 12);
  if (key === '@group') return { id, type: 'group', name: 'New stage', children: [] };
  if (key === '@if') return { id, type: 'if', description: 'Decision', condition: { kind: 'element_visible', target: { candidates: [] } }, then: [], else: [] };
  if (key === '@loop') return { id, type: 'loop', mode: 'times', count: 2, max_iterations: 50, children: [] };
  if (key === '@try') return { id, type: 'try', description: 'Try', children: [], recovery: [] };
  if (key === '@comment') return { id, type: 'comment', text: 'Note' };
  if (key.startsWith('@comp:')) return { id, type: 'component', component_id: Number(key.slice(6)), inputs: {} };
  const n = { id, type: 'step', action: key };
  const meta = fbMeta(key);
  if (meta && meta.needs_target) n.target = { candidates: [], description: '' };
  if (meta && meta.takes_value) n.value = { kind: 'literal', value: '' };
  if (meta && meta.is_assertion && meta.takes_value) n.match = 'contains';
  if (key.includes('.')) n.params = {};
  if (key === 'extract_text' || key === 'set_variable' || key === 'assert_variable') n.variable = '';
  return n;
}
function fbMeta(action) {
  const core = st.meta.actions.find((a) => a.action === action);
  if (core) return core;
  for (const ad of st.meta.adapters) { const a = ad.actions.find((x) => x.action === action); if (a) return Object.assign({ needs_target: false, takes_value: false, is_assertion: false }, a); }
  return null;
}
function fbDescribe(n) {
  if (n.type === 'group') return n.name || 'Stage';
  if (n.type === 'component') { const c = (st.ed.components || []).find((x) => x.id === n.component_id); return `Component: ${c ? c.name : '#' + n.component_id}`; }
  if (n.description) return n.description;
  const meta = fbMeta(n.action) || { label: n.action };
  const tgt = n.target || {};
  let what = tgt.description || '';
  if (!what && tgt.object_id) { const o = (st.ed.objects || []).find((x) => x.id === tgt.object_id); what = o ? o.name : `object #${tgt.object_id}`; }
  if (!what && tgt.candidates && tgt.candidates.length) what = String(tgt.candidates[0].value).split(':').slice(-1)[0];
  const v = n.value || {};
  const shown = v.kind === 'literal' ? (v.value !== '' ? ` '${v.value}'` : '') : v.kind === 'variable' ? ` ⟨${v.name}⟩` : v.kind === 'secret' ? ' ⟨secret⟩' : v.kind === 'generated' ? ` ⟨${v.pattern}⟩` : '';
  const params = n.params ? Object.values(n.params).map((p) => p.kind === 'literal' ? p.value : `⟨${p.name}⟩`).filter(Boolean).join(' · ') : '';
  return `${meta.label}${what ? ' ' + what : ''}${shown}${params ? ' — ' + params : ''}`;
}
async function stBuilder(testId) {
  if (!testId && st.ed) testId = st.ed.test.id;
  if (!testId) {
    _stEl('st-body').innerHTML = `<div class="st-head"><div><h1 class="st-h1">Flow Builder</h1><p class="st-sub">Open a test or component from the repository, or create one.</p></div></div>
      <div class="st-empty"><b>No test open</b><button class="st-btn" onclick="stGo('tests')">Open Test Repository</button> <button class="st-btn" onclick="stGo('components')">Open Components</button> ${stCan('author_automation') ? '<button class="st-btn dark" onclick="stNewTest(\'test\')">New test</button>' : ''}</div>`;
    return;
  }
  const [t, objs, comps, ds, secrets] = await Promise.all([stJson(`${_stBase()}/tests/${testId}`), stJson(`${_stBase()}/objects`),
    stJson(`${_stBase()}/tests?kind=component`), stJson(`${_stBase()}/datasets`), stJson(`${_stBase()}/secrets`)]);
  st.ed = { test: t, defn: JSON.parse(JSON.stringify(t.definition)), sel: null, dirty: false, view: st.ed && st.ed.test.id === t.id ? st.ed.view : 'canvas',
    objects: objs.objects, components: comps.tests.filter((c) => c.id !== t.id), datasets: ds.datasets, secrets: secrets.secrets, errors: t.errors };
  fbRender();
}
function fbRender() {
  const e = st.ed, t = e.test, ro = t.is_system || !stCan('author_automation') || t.state === 'RETIRED';
  e.ro = ro;
  const appName = (st.meta.adapters.find((a) => a.key === (e.defn.application || t.application_type)) || {}).name || '';
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1"><span class="st-mono st-muted">${esc(t.test_key)}</span> ${esc(t.name)} ${stChip(t.state)} ${t.review_status === 'NEEDS_REVIEW' ? stChip('NEEDS_REVIEW') : ''}</h1>
      <p class="st-sub">${t.kind === 'component' ? 'Reusable component' : 'Test'} · ${esc(appName)} · version ${t.latest_version}${t.approved_version ? ` (v${t.approved_version} approved)` : ''} · ${t.assertions} check${t.assertions === 1 ? '' : 's'}${t.kind === 'component' && t.used_by ? ` · used by ${t.used_by.length} test${t.used_by.length === 1 ? '' : 's'}` : ''}
      ${t.source_refs && t.source_refs.length ? ` · traced to ${t.source_refs.length} source line${t.source_refs.length === 1 ? '' : 's'}` : ''}</p></div>
      <div class="st-row">${t.kind === 'test' ? `<button class="st-btn primary" onclick="fbRunDialog()" ${stCan('run_automation') ? '' : 'disabled'}>▶ Run</button>` : ''}
        ${!ro ? `<button class="st-btn dark" id="fb-save" onclick="fbSave()">Save version</button>` : ''}
        <select class="st-btn" style="width:auto" onchange="fbMore(this.value);this.value=''" aria-label="More actions"><option value="">More…</option>
          ${!ro && t.state === 'DRAFT' ? '<option value="submit">Submit for review</option>' : ''}${!ro && stCan('approve_automation') && t.state !== 'APPROVED' ? '<option value="approve">Approve</option>' : ''}
          ${!ro && stCan('approve_automation') && t.state === 'IN_REVIEW' ? '<option value="reject">Send back to draft</option>' : ''}
          <option value="versions">Version history &amp; compare</option>${t.kind === 'test' ? '<option value="guide">Training guide</option><option value="history">Run history</option>' : ''}
          ${!ro ? '<option value="params">Parameters</option><option value="extract">Make component from steps</option><option value="parameterise">Turn typed values into test data</option>' : ''}
          ${!ro && t.kind === 'test' ? '<option value="variants">Draft negative &amp; boundary variants</option>' : ''}
          ${stCan('author_automation') ? '<option value="duplicate">Duplicate</option>' : ''}${!ro ? '<option value="retire">Retire</option>' : t.state === 'RETIRED' && stCan('author_automation') ? '<option value="restore">Restore</option>' : ''}
        </select></div></div>
    ${ro && t.is_system ? '<div class="st-msg show info">This built-in component is maintained by QAVA. Credentials come from the selected environment at run time and are never stored in it.</div>' : ''}
    ${(e.errors || []).length ? `<div class="st-msg show bad"><b>${e.errors.length} issue${e.errors.length > 1 ? 's' : ''} to fix before review:</b> ${e.errors.slice(0, 4).map(esc).join(' · ')}</div>` : ''}
    <div class="fb2"><div class="fb2-toolbar"><div class="st-tabs" style="margin:0;border:0">${['canvas', 'steps', 'code'].map((v) => `<button class="${e.view === v ? 'active' : ''}" onclick="st.ed.view=${jsArg(v)};fbRender()">${{ canvas: 'Canvas', steps: 'Step list', code: 'Technical view' }[v]}</button>`).join('')}</div>
      <span class="st-spacer" style="flex:1"></span><span class="st-muted" id="fb-dirty">${e.dirty ? 'Unsaved changes' : 'Saved'}</span></div>
      ${e.view === 'code' ? fbCodeView() : `<div class="fb2-palette" aria-label="Action library">${fbPalette()}</div>
      <div class="fb2-canvas" id="fb-canvas">${e.view === 'steps' ? fbStepsView() : ''}</div>
      <div class="fb2-inspector" id="fb-inspector">${fbInspector()}</div>`}</div>`;
  if (e.view === 'canvas') fbMountCanvas(); else fbUnmountCanvas();
  fbWireDnD();
}
function fbCanvasProps() {
  const e = st.ed;
  return { defn: e.defn, selectedId: e.sel, readOnly: !!e.ro, onSelect: fbSelect, onPaletteDrop: (key) => fbAppend(key) };
}
function fbMountCanvas() {
  const el = _stEl('fb-canvas'); if (!el) return;
  if (typeof FlowCanvasMount !== 'function') { el.innerHTML = '<div class="st-empty"><b>Flow canvas unavailable</b>The canvas engine failed to load. Use the Step list or Technical view tab.</div>'; return; }
  try { FlowCanvasMount(el, fbCanvasProps()); } catch (e) { console.error('FlowCanvasMount failed', e); el.innerHTML = '<div class="st-empty"><b>Flow canvas error</b>' + esc(e.message) + '</div>'; }
}
function fbUnmountCanvas() {
  const el = _stEl('fb-canvas');
  if (el && typeof FlowCanvasUnmount === 'function') { try { FlowCanvasUnmount(el); } catch (e) { /* ignore */ } }
}
function fbUpdateCanvas() {
  const el = _stEl('fb-canvas'); if (!el || st.ed.view !== 'canvas') return;
  if (typeof FlowCanvasUpdate !== 'function') return;
  try { FlowCanvasUpdate(el, fbCanvasProps()); } catch (e) { console.error('FlowCanvasUpdate failed', e); }
}
function fbPalette() {
  if (st.ed.ro) return '<div class="st-muted">Read-only.</div>';
  const app = st.ed.defn.application || st.ed.test.application_type;
  const ad = st.meta.adapters.find((a) => a.key === app);
  let html = FB_PALETTE.map(([g, items]) => `<h4>${esc(g)}</h4>${items.map(([k, label]) => {
    const ic = k.startsWith('@') ? { '@group': ['▭', '#4f46e5'], '@if': ['◇', '#f59e0b'], '@loop': ['↻', '#059669'], '@try': ['⚑', '#b45309'], '@comment': ['✎', '#a16207'] }[k] : (ST_ICON[k] || ['•', '#475569']);
    return `<div class="fb2-pi" draggable="true" data-new="${esc(k)}" ondblclick="fbAppend(${jsArg(k)})" title="Drag onto the canvas, or double-click to add at the end"><i style="background:${ic[1]}">${ic[0]}</i>${esc(label)}</div>`;
  }).join('')}`).join('');
  if (ad && ad.actions.length) html += `<h4>${esc(ad.name)}</h4>${ad.actions.map((a) => `<div class="fb2-pi" draggable="true" data-new="${esc(a.action)}" ondblclick="fbAppend(${jsArg(a.action)})" title="${esc(a.description || a.label)}"><i style="background:#c74634">◆</i>${esc(a.label)}${a.status !== 'IMPLEMENTED_TESTED' ? ' <span class="fb2-badge">live check pending</span>' : ''}</div>`).join('')}`;
  const comps = st.ed.components;
  html += `<h4>Components</h4>${comps.length ? comps.map((c) => `<div class="fb2-pi" draggable="true" data-new="@comp:${c.id}" ondblclick="fbAppend(${jsArg('@comp:' + c.id)})"><i style="background:#9333ea">▣</i>${esc(c.name)}</div>`).join('') : '<div class="st-muted">None yet.</div>'}`;
  return html;
}
function fbList(nodes, parentId, key) {
  let html = `<div class="fb2-drop" data-parent="${esc(parentId)}" data-key="${key}" data-index="0"></div>`;
  nodes.forEach((n, i) => { html += fbNode(n, i) + `<div class="fb2-drop" data-parent="${esc(parentId)}" data-key="${key}" data-index="${i + 1}"></div>`; });
  return html;
}
function fbNode(n, i) {
  const sel = st.ed.sel === n.id ? ' sel' : '';
  const drag = st.ed.ro ? '' : 'draggable="true"';
  const click = `onclick="event.stopPropagation();fbSelect(${jsArg(n.id)})"`;
  if (n.type === 'group' || n.type === 'loop' || n.type === 'try') {
    const cls = n.type === 'loop' ? ' loop' : n.type === 'try' ? ' try' : '';
    const title = n.type === 'loop' ? `Repeat: ${n.mode === 'times' ? n.count + ' times' : n.mode === 'rows' ? 'for each data row' : 'while element is visible'}` : n.type === 'try' ? `Try: ${n.description || ''}` : `Stage: ${n.name || ''}`;
    return `<div class="fb2-group${cls}${sel}" data-node="${esc(n.id)}" ${drag}><div class="fb2-gh" ${click}>${esc(title)}${n.disabled ? ' (disabled)' : ''}</div><div class="fb2-gb">${fbList(n.children || [], n.id, 'children')}
      ${n.type === 'try' ? `<div class="st-muted" style="margin-top:4px;text-align:center">If a step fails, run recovery:</div>${fbList(n.recovery || [], n.id, 'recovery')}` : ''}</div></div>`;
  }
  if (n.type === 'if') {
    const c = n.condition || {};
    const label = c.kind === 'variable_equals' ? `${c.variable} = '${c.equals || ''}'` : c.kind === 'variable_not_empty' ? `${c.variable} has a value` : `${c.kind === 'element_absent' ? 'not shown: ' : 'shown: '}${(c.target && (c.target.description || (c.target.candidates && c.target.candidates[0] && c.target.candidates[0].value))) || '…'}`;
    return `<div class="fb2-if" data-node="${esc(n.id)}" ${drag}><div class="fb2-diamond${sel}" ${click}>${esc(n.description || 'Decision')}<div style="font-weight:400;font-size:11px">${esc(label)}</div></div>
      <div class="fb2-branches"><div class="fb2-branch"><b>Then</b>${fbList(n.then || [], n.id, 'then')}</div><div class="fb2-branch"><b>Else</b>${fbList(n.else || [], n.id, 'else')}</div></div></div>`;
  }
  if (n.type === 'comment') return `<div class="fb2-comment${n.todo ? ' todo' : ''}${sel}" data-node="${esc(n.id)}" ${drag} ${click}>${n.todo ? '<b>To do: </b>' : ''}${esc(n.text || '')}</div>`;
  if (n.type === 'component') {
    return `<div class="fb2-node${sel}${n.disabled ? ' dis' : ''}" data-node="${esc(n.id)}" ${drag} ${click}><span class="fb2-n">${i + 1}</span><span class="fb2-ic" style="background:#9333ea">▣</span>
      <span class="fb2-t">${esc(fbDescribe(n))}<small>${Object.keys(n.inputs || {}).length} input${Object.keys(n.inputs || {}).length === 1 ? '' : 's'} mapped</small></span></div>`;
  }
  const meta = fbMeta(n.action) || {};
  const ic = n.action.includes('.') ? ['◆', '#c74634'] : (ST_ICON[n.action] || ['•', '#475569']);
  const tgtMissing = meta.needs_target && !(n.target && (n.target.object_id || (n.target.candidates || []).length));
  return `<div class="fb2-node${sel}${n.disabled ? ' dis' : ''}${tgtMissing ? ' err' : ''}" data-node="${esc(n.id)}" ${drag} ${click}><span class="fb2-n">${i + 1}</span>
    <span class="fb2-ic" style="background:${ic[1]}">${ic[0]}</span><span class="fb2-t">${esc(fbDescribe(n))}<small>${tgtMissing ? 'Choose the element this step acts on' : esc(meta.label || n.action)}</small></span>
    ${meta.is_assertion ? '<span class="fb2-badge check">check</span>' : ''}${n.mutating ? '<span class="fb2-badge commit">changes data</span>' : ''}${n.continue_on_failure ? '<span class="fb2-badge">continue on failure</span>' : ''}</div>`;
}
function fbStepsView() {
  const rows = [];
  const walk = (nodes, prefix, depth) => nodes.forEach((n, i) => {
    const p = `${prefix}${i + 1}`;
    rows.push(`<tr class="click" onclick="fbSelect(${jsArg(n.id)})" ${st.ed.sel === n.id ? 'style="background:#fff1f2"' : ''}><td class="st-mono">${p}</td><td style="padding-left:${8 + depth * 16}px">${esc(n.type === 'step' ? fbDescribe(n) : n.type === 'comment' ? n.text : fbDescribe(n) || n.type)}</td><td class="st-muted">${esc(n.type === 'step' ? n.action : n.type)}</td><td>${n.mutating ? '<span class="fb2-badge commit">changes data</span>' : ''}</td></tr>`);
    ['children', 'then', 'else', 'recovery'].forEach((k) => { if (n[k] && n[k].length) walk(n[k], `${p}.${k === 'children' ? '' : k + '.'}`, depth + 1); });
  });
  walk(st.ed.defn.nodes, '', 0);
  return rows.length ? `<table class="st-table" style="background:#fff"><tr><th>#</th><th>Step</th><th>Action</th><th></th></tr>${rows.join('')}</table>` : '<div class="st-empty"><b>Empty</b>Drag actions from the library.</div>';
}
function fbCodeView() {
  return `<div style="grid-column:1/-1;padding:12px"><p class="st-muted">The canonical <span class="st-mono">qava.flow/1</span> definition, for automation engineers. Functional users never need this view.</p>
    <textarea id="fb-json" class="fb2-json" ${st.ed.ro ? 'readonly' : ''}>${esc(JSON.stringify(st.ed.defn, null, 2))}</textarea>
    ${st.ed.ro ? '' : '<div class="st-row" style="margin-top:8px"><button class="st-btn" onclick="fbApplyJson()">Apply to canvas</button></div>'}</div>`;
}
function fbApplyJson() {
  try { const d = JSON.parse(_stEl('fb-json').value); if (!Array.isArray(d.nodes)) throw new Error('nodes must be a list'); st.ed.defn = d; fbDirty(); st.ed.view = 'canvas'; fbRender(); }
  catch (e) { alert('Not valid: ' + e.message); }
}
function fbFind(id, nodes, parent, key) {
  nodes = nodes || st.ed.defn.nodes; parent = parent || null; key = key || 'nodes';
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i];
    if (n.id === id) return { node: n, list: nodes, index: i, parent, key };
    for (const k of ['children', 'then', 'else', 'recovery']) if (n[k]) { const r = fbFind(id, n[k], n, k); if (r) return r; }
  }
  return null;
}
function fbListRef(parentId, key) {
  if (parentId === 'root') return st.ed.defn.nodes;
  const f = fbFind(parentId); if (!f) return null;
  if (!f.node[key]) f.node[key] = [];
  return f.node[key];
}
function fbContains(node, id) {
  for (const k of ['children', 'then', 'else', 'recovery']) for (const c of node[k] || []) { if (c.id === id || fbContains(c, id)) return true; }
  return false;
}
function fbDirty() { st.ed.dirty = true; const d = _stEl('fb-dirty'); if (d) d.textContent = 'Unsaved changes'; }
// Selection determines where a new node lands: an empty-of-children container
// (group/loop/try/if) gets it as its first child; selecting any other node
// (including one already nested inside a branch) inserts right after it in
// that same list, so a user "drills into" a branch by selecting something
// already in it. Nothing selected falls back to the root list's end. This
// replaces the old canvas's precise per-container drop zones (removed with
// the React Flow canvas, which auto-lays-out rather than accepting drops at
// an exact position) without losing the ability to reach any list in the tree.
function fbAppend(key) {
  const n = fbTemplate(key);
  const sel = st.ed.sel ? fbFind(st.ed.sel) : null;
  if (sel && sel.node.type === 'if') { (sel.node.then = sel.node.then || []).push(n); }
  else if (sel && (sel.node.type === 'group' || sel.node.type === 'loop' || sel.node.type === 'try')) { (sel.node.children = sel.node.children || []).push(n); }
  else if (sel) { sel.list.splice(sel.index + 1, 0, n); }
  else { st.ed.defn.nodes.push(n); }
  st.ed.sel = n.id; fbDirty(); fbRender();
}
function fbWireDnD() {
  const canvas = _stEl('fb-canvas'); if (!canvas || st.ed.ro) return;
  document.querySelectorAll('.fb2-pi[data-new]').forEach((el) => el.addEventListener('dragstart', (ev) => { ev.dataTransfer.setData('text/plain', 'new:' + el.dataset.new); ev.dataTransfer.effectAllowed = 'copy'; }));
  canvas.querySelectorAll('[data-node][draggable]').forEach((el) => el.addEventListener('dragstart', (ev) => { ev.stopPropagation(); ev.dataTransfer.setData('text/plain', 'move:' + el.dataset.node); ev.dataTransfer.effectAllowed = 'move'; }));
  canvas.querySelectorAll('.fb2-drop').forEach((dz) => {
    dz.addEventListener('dragover', (ev) => { ev.preventDefault(); dz.classList.add('over'); });
    dz.addEventListener('dragleave', () => dz.classList.remove('over'));
    dz.addEventListener('drop', (ev) => {
      ev.preventDefault(); ev.stopPropagation(); dz.classList.remove('over');
      const data = ev.dataTransfer.getData('text/plain') || '';
      const list = fbListRef(dz.dataset.parent, dz.dataset.key); if (!list) return;
      let idx = Number(dz.dataset.index);
      if (data.startsWith('new:')) { const n = fbTemplate(data.slice(4)); list.splice(idx, 0, n); st.ed.sel = n.id; }
      else if (data.startsWith('move:')) {
        const id = data.slice(5); const f = fbFind(id); if (!f) return;
        if (dz.dataset.parent === id || (dz.dataset.parent !== 'root' && fbContains(f.node, dz.dataset.parent))) return;
        if (f.list === list && f.index < idx) idx -= 1;
        f.list.splice(f.index, 1); list.splice(idx, 0, f.node); st.ed.sel = id;
      } else return;
      fbDirty(); fbRender();
    });
  });
}
function fbSelect(id) {
  st.ed.sel = id;
  if (st.ed.view === 'canvas') {
    fbUpdateCanvas();
    const insp = _stEl('fb-inspector'); if (insp) insp.innerHTML = fbInspector();
  } else {
    fbRender();
    if (id) { const el = document.querySelector(`[data-node="${CSS.escape(id)}"]`); if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' }); }
  }
}
function fbSet(path, value) {
  const f = fbFind(st.ed.sel); if (!f) return;
  const parts = path.split('.'); let o = f.node;
  for (let i = 0; i < parts.length - 1; i++) { if (o[parts[i]] == null || typeof o[parts[i]] !== 'object') o[parts[i]] = {}; o = o[parts[i]]; }
  if (value === undefined) delete o[parts[parts.length - 1]]; else o[parts[parts.length - 1]] = value;
  fbDirty();
  const keep = document.activeElement && document.activeElement.id;
  if (st.ed.view === 'canvas') fbUpdateCanvas();
  else { const canvas = _stEl('fb-canvas'); if (canvas) { const top = canvas.scrollTop; canvas.innerHTML = fbStepsView(); canvas.scrollTop = top; fbWireDnD(); } }
  if (keep && _stEl(keep)) _stEl(keep).focus();
}
function fbInspValue(label, path, spec, opts) {
  spec = spec || { kind: 'literal', value: '' };
  const id = 'fbv-' + path.replace(/\./g, '-');
  const params = (st.ed.defn.parameters || []).map((p) => p.name);
  const secrets = st.ed.secrets.map((s) => s.name);
  let input = '';
  if (spec.kind === 'literal') input = `<input id="${id}" type="text" value="${esc(spec.value)}" oninput="fbSet(${jsArg(path + '.value')}, this.value)" placeholder="${esc((opts && opts.placeholder) || 'Value')}">`;
  else if (spec.kind === 'variable') input = `<input id="${id}" type="text" list="fbv-vars" value="${esc(spec.name || '')}" oninput="fbSet(${jsArg(path + '.name')}, this.value)" placeholder="Variable, data column or component input"><datalist id="fbv-vars">${params.map((p) => `<option value="${esc(p)}">`).join('')}</datalist>`;
  else if (spec.kind === 'secret') input = `<select id="${id}" onchange="fbSet(${jsArg(path + '.name')}, this.value)"><option value="">Choose a project secret…</option>${secrets.map((s) => `<option ${s === spec.name ? 'selected' : ''}>${esc(s)}</option>`).join('')}${spec.name && !secrets.includes(spec.name) ? `<option selected>${esc(spec.name)}</option>` : ''}</select>${spec.name && !secrets.includes(spec.name) ? `<div class="st-help" style="color:#b45309">Secret "${esc(spec.name)}" is not defined yet: add it in Test Data › Secrets.</div>` : ''}`;
  else if (spec.kind === 'generated') input = `<input id="${id}" type="text" value="${esc(spec.pattern || '')}" oninput="fbSet(${jsArg(path + '.pattern')}, this.value)" placeholder="e.g. INV-{timestamp}-{rand4}"><div class="st-help">Tokens: {timestamp} {date} {rand4} {rand6}</div>`;
  return `<div class="st-field"><label>${esc(label)}</label><div class="st-row" style="flex-wrap:nowrap"><select style="width:115px;flex:none" onchange="fbSet(${jsArg(path)}, ${'{'}kind:this.value, value:'', name:'', pattern:''${'}'});fbRender()">
    ${[['literal', 'Typed value'], ['variable', 'Variable / data'], ['secret', 'Secret'], ['generated', 'Generated']].map(([k, l]) => `<option value="${k}" ${spec.kind === k ? 'selected' : ''}>${l}</option>`).join('')}</select><div style="flex:1">${input}</div></div></div>`;
}
function fbInspTarget(label, path, tgt) {
  tgt = tgt || { candidates: [] };
  const objs = st.ed.objects;
  const mode = tgt.object_id ? 'object' : 'inline';
  let html = `<div class="st-field"><label>${esc(label)}</label><select onchange="fbSetTargetMode(${jsArg(path)}, this.value)">
    <option value="inline" ${mode === 'inline' ? 'selected' : ''}>Locators on this step</option><option value="object" ${mode === 'object' ? 'selected' : ''}>Object from the repository</option></select></div>`;
  if (mode === 'object') {
    const o = objs.find((x) => x.id === tgt.object_id);
    html += `<div class="st-field"><select onchange="fbSet(${jsArg(path + '.object_id')}, Number(this.value));fbRender()">${objs.map((x) => `<option value="${x.id}" ${x.id === tgt.object_id ? 'selected' : ''}>${esc(x.page ? x.page + ' › ' : '')}${esc(x.name)}</option>`).join('')}</select>
      ${o ? `<div class="st-help">${stChip(o.fragility.level)} ${o.candidates.length} locator${o.candidates.length === 1 ? '' : 's'} · v${o.version} · used by ${o.used_by.length}</div>` : ''}</div>`;
  } else {
    const strategies = [['role', 'Role:name'], ['label', 'Field label'], ['test_id', 'Test id'], ['attribute', 'Attribute k=v'], ['placeholder', 'Placeholder'], ['text', 'Visible text'], ['row_cell', 'Row cell'], ['landmark', 'Landmark-scoped role'], ['css', 'CSS'], ['xpath', 'XPath']];
    (tgt.candidates || []).forEach((c, i) => {
      html += `<div class="fb2-cand"><select onchange="fbSet(${jsArg(path + '.candidates.' + i + '.strategy')}, this.value)">${strategies.map(([k, l]) => `<option value="${k}" ${c.strategy === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <input type="text" id="fbc-${i}" value="${esc(c.value)}" oninput="fbSet(${jsArg(path + '.candidates.' + i + '.value')}, this.value)"><button class="st-btn sm ghost" onclick="fbCand(${jsArg(path)}, ${i}, 'del')" aria-label="Remove locator">✕</button></div>`;
    });
    html += `<div class="st-row"><button class="st-btn sm" onclick="fbCand(${jsArg(path)}, -1, 'add')">+ Locator</button><span class="st-help">Tried in order. A locator is used only if it finds exactly one visible element.</span></div>
      <div class="st-field" style="margin-top:8px"><label>Element name (shown in reports)</label><input type="text" id="fbt-desc" value="${esc(tgt.description || '')}" oninput="fbSet(${jsArg(path + '.description')}, this.value)"></div>`;
  }
  return html;
}
function fbSetTargetMode(path, mode) {
  if (mode === 'object') { if (!st.ed.objects.length) { alert('The object repository is empty. Record a process or add objects first.'); fbRender(); return; } fbSet(path, { object_id: st.ed.objects[0].id }); }
  else fbSet(path, { candidates: [{ strategy: 'role', value: '' }], description: '' });
  fbRender();
}
function fbCand(path, i, op) {
  const f = fbFind(st.ed.sel); if (!f) return;
  let o = f.node; for (const p of path.split('.')) { if (!o[p]) o[p] = {}; o = o[p]; }
  o.candidates = o.candidates || [];
  if (op === 'add') o.candidates.push({ strategy: 'role', value: '' }); else o.candidates.splice(i, 1);
  fbDirty(); fbRender();
}
function fbInspector() {
  const e = st.ed;
  if (!e.sel) return `<h4>Properties</h4><p class="st-muted">Select a step on the canvas to edit it. Drag actions from the library on the left, or double-click one to add it at the end.</p>
    <div class="st-field"><label>Application</label><select ${e.ro ? 'disabled' : ''} onchange="st.ed.defn.application=this.value;fbDirty();fbRender()">${st.meta.adapters.map((a) => `<option value="${a.key}" ${a.key === (e.defn.application || e.test.application_type) ? 'selected' : ''}>${esc(a.name)}</option>`).join('')}</select></div>
    ${e.test.kind === 'component' && e.test.used_by ? `<h4 style="margin-top:14px">Used by</h4>${e.test.used_by.map((u) => `<div class="st-muted"><a href="#" onclick="stGo('builder', ${u.id});return false">${esc(u.test_key)} ${esc(u.name)}</a></div>`).join('') || '<div class="st-muted">No tests call it yet.</div>'}` : ''}
    ${e.test.source_refs && e.test.source_refs.length ? `<h4 style="margin-top:14px">Source requirements</h4>${e.test.source_refs.slice(0, 8).map((r) => `<div class="st-quote">L${r.line}: ${esc(r.quote)}</div>`).join('')}` : ''}`;
  const f = fbFind(e.sel); if (!f) return '';
  const n = f.node; const dis = e.ro ? 'disabled' : '';
  let html = `<h4>${esc(n.type === 'step' ? (fbMeta(n.action) || {}).label || n.action : { group: 'Stage', if: 'Decision', loop: 'Repeat', try: 'Try with recovery', component: 'Component', comment: 'Comment' }[n.type])}</h4><fieldset style="border:0;padding:0;margin:0" ${dis}>`;
  if (n.type === 'step') {
    const meta = fbMeta(n.action) || {};
    html += `<div class="st-field"><label>Description (optional)</label><input type="text" id="fbi-desc" value="${esc(n.description || '')}" oninput="fbSet('description', this.value || undefined)" placeholder="${esc(fbDescribe(Object.assign({}, n, { description: '' })))}"></div>`;
    if (meta.params) meta.params.forEach((p) => { html += fbInspValue(p.label + (p.required ? ' *' : ''), 'params.' + p.name, (n.params || {})[p.name]); });
    if (meta.needs_target) html += fbInspTarget('Element', 'target', n.target);
    if (meta.takes_value) html += fbInspValue(meta.is_assertion ? 'Expected value' : n.action === 'navigate' ? 'URL or path' : n.action === 'press_key' ? 'Key (e.g. Enter, Tab)' : n.action === 'wait_seconds' ? 'Seconds' : 'Value', 'value', n.value);
    if (meta.is_assertion && meta.takes_value && n.action !== 'assert_count') html += `<div class="st-field"><label>Match</label><select onchange="fbSet('match', this.value)">${['equals', 'contains', 'regex'].map((m) => `<option ${n.match === m ? 'selected' : ''}>${m}</option>`).join('')}</select></div>`;
    if (['extract_text', 'set_variable', 'assert_variable'].includes(n.action)) html += `<div class="st-field"><label>Variable name</label><input type="text" id="fbi-var" value="${esc(n.variable || '')}" oninput="fbSet('variable', this.value)"></div>`;
    html += `<div class="st-field"><label>Timeout (seconds)</label><input type="number" min="1" max="120" value="${esc(n.timeout_seconds || 15)}" oninput="fbSet('timeout_seconds', Number(this.value) || undefined)"></div>
      <label class="st-row" style="font-size:13px"><input type="checkbox" ${n.mutating ? 'checked' : ''} onchange="fbSet('mutating', this.checked || undefined)"> Changes business data (never retried automatically)</label>
      <label class="st-row" style="font-size:13px;margin-top:4px"><input type="checkbox" ${n.continue_on_failure ? 'checked' : ''} ${n.mutating ? 'disabled' : ''} onchange="fbSet('continue_on_failure', this.checked || undefined)"> Continue the test if this step fails</label>`;
  } else if (n.type === 'group') {
    html += `<div class="st-field"><label>Stage name</label><input type="text" id="fbi-name" value="${esc(n.name || '')}" oninput="fbSet('name', this.value)"></div>`;
    if (n.source_ref) html += `<div class="st-quote">L${n.source_ref.line}: ${esc(n.source_ref.quote)}</div>`;
  } else if (n.type === 'if') {
    const c = n.condition || {};
    html += `<div class="st-field"><label>Label</label><input type="text" id="fbi-desc" value="${esc(n.description || '')}" oninput="fbSet('description', this.value)"></div>
      <div class="st-field"><label>Condition</label><select onchange="fbSet('condition', {kind:this.value, target:{candidates:[]}});fbRender()">${[['element_visible', 'Element is shown'], ['element_absent', 'Element is not shown'], ['variable_equals', 'Variable equals'], ['variable_not_empty', 'Variable has a value']].map(([k, l]) => `<option value="${k}" ${c.kind === k ? 'selected' : ''}>${l}</option>`).join('')}</select></div>`;
    if (c.kind && c.kind.startsWith('variable')) html += `<div class="st-field"><label>Variable</label><input type="text" id="fbi-cv" value="${esc(c.variable || '')}" oninput="fbSet('condition.variable', this.value)"></div>${c.kind === 'variable_equals' ? `<div class="st-field"><label>Equals</label><input type="text" id="fbi-ce" value="${esc(c.equals || '')}" oninput="fbSet('condition.equals', this.value)"></div>` : ''}`;
    else html += fbInspTarget('Element', 'condition.target', c.target);
  } else if (n.type === 'loop') {
    html += `<div class="st-field"><label>Repeat</label><select onchange="fbSet('mode', this.value);fbRender()">${[['times', 'A number of times'], ['rows', 'For each row of a data set'], ['while_visible', 'While an element is shown']].map(([k, l]) => `<option value="${k}" ${n.mode === k ? 'selected' : ''}>${l}</option>`).join('')}</select></div>`;
    if (n.mode === 'times') html += `<div class="st-field"><label>Times</label><input type="number" min="1" max="200" value="${esc(n.count || 1)}" oninput="fbSet('count', Number(this.value))"></div>`;
    if (n.mode === 'rows') html += `<div class="st-field"><label>Data set</label><select onchange="fbSet('dataset_id', Number(this.value))"><option value="">Choose…</option>${st.ed.datasets.map((d) => `<option value="${d.id}" ${d.id === n.dataset_id ? 'selected' : ''}>${esc(d.name)} (${d.rows.length} rows)</option>`).join('')}</select><div class="st-help">Columns become variables inside the loop.</div></div>`;
    if (n.mode === 'while_visible') html += fbInspTarget('While this element is shown', 'condition.target', (n.condition || {}).target);
    html += `<div class="st-field"><label>Safety limit (iterations)</label><input type="number" min="1" max="200" value="${esc(n.max_iterations || 50)}" oninput="fbSet('max_iterations', Number(this.value))"></div>`;
  } else if (n.type === 'try') {
    html += `<div class="st-field"><label>Label</label><input type="text" id="fbi-desc" value="${esc(n.description || '')}" oninput="fbSet('description', this.value)"></div>
      <p class="st-help">If a step in this block fails, the recovery steps run (for example, close a dialog). The test still reports the failure. A failed data-changing step always stops the test.</p>`;
  } else if (n.type === 'component') {
    const comp = st.ed.components.find((c) => c.id === n.component_id);
    html += `<div class="st-field"><label>Component</label><select onchange="fbSet('component_id', Number(this.value));fbSet('inputs', {});fbRender()">${st.ed.components.map((c) => `<option value="${c.id}" ${c.id === n.component_id ? 'selected' : ''}>${esc(c.name)}</option>`).join('')}</select>
      ${comp ? `<div class="st-help">${stChip(comp.state)} v${comp.approved_version || comp.latest_version} · <a href="#" onclick="stGo('builder', ${comp.id});return false">open</a></div>` : ''}</div><div id="fbi-comp-inputs" class="st-muted">Loading inputs…</div>`;
    setTimeout(() => fbLoadComponentInputs(n), 0);
  } else if (n.type === 'comment') {
    html += `<div class="st-field"><label>Text</label><textarea id="fbi-text" oninput="fbSet('text', this.value)">${esc(n.text || '')}</textarea></div>
      ${n.todo ? `<p class="st-help" style="color:#9f1239">Placeholder from generation. Replace it with recorded steps${n.todo === 'verify' ? ' or a verification' : ''}, then delete it. A test with placeholders cannot be approved.</p>` : ''}`;
  }
  if (n.type !== 'comment') html += `<label class="st-row" style="font-size:13px;margin-top:6px"><input type="checkbox" ${n.disabled ? 'checked' : ''} onchange="fbSet('disabled', this.checked || undefined);fbRender()"> Disabled (recorded as skipped)</label>`;
  html += `</fieldset>${e.ro ? '' : `<div class="st-row" style="margin-top:14px"><button class="st-btn sm" onclick="fbMove(-1)">↑ Up</button><button class="st-btn sm" onclick="fbMove(1)">↓ Down</button><button class="st-btn sm" onclick="fbDuplicate()">Duplicate</button><button class="st-btn sm danger" onclick="fbDelete()">Delete</button></div>`}`;
  return html;
}
async function fbLoadComponentInputs(n) {
  const box = _stEl('fbi-comp-inputs'); if (!box) return;
  try {
    const c = await stJson(`${_stBase()}/tests/${n.component_id}`);
    const ps = c.definition.parameters || [];
    if (!ps.length) { box.textContent = 'This component has no inputs.'; return; }
    n.inputs = n.inputs || {};
    box.innerHTML = '<b style="font-size:12px;color:#2f2f39">Inputs</b>' + ps.map((p) => fbInspValue(p.label || p.name, 'inputs.' + p.name, n.inputs[p.name] || { kind: 'literal', value: p.default || '' })).join('');
  } catch (e) { box.textContent = e.message; }
}
function fbMove(d) { const f = fbFind(st.ed.sel); if (!f) return; const j = f.index + d; if (j < 0 || j >= f.list.length) return; f.list.splice(f.index, 1); f.list.splice(j, 0, f.node); fbDirty(); fbRender(); }
function fbDuplicate() {
  const f = fbFind(st.ed.sel); if (!f) return;
  const copy = JSON.parse(JSON.stringify(f.node));
  const reid = (n) => { n.id = 'n_' + Math.random().toString(16).slice(2, 12); ['children', 'then', 'else', 'recovery'].forEach((k) => (n[k] || []).forEach(reid)); };
  reid(copy); f.list.splice(f.index + 1, 0, copy); st.ed.sel = copy.id; fbDirty(); fbRender();
}
async function fbDelete() { const f = fbFind(st.ed.sel); if (!f) return; if (!await uiConfirm('Delete this step' + (f.node.children && f.node.children.length ? ' and everything inside it' : '') + '?', { danger: true })) return; f.list.splice(f.index, 1); st.ed.sel = null; fbDirty(); fbRender(); }
async function fbSave(note) {
  if (note === undefined) { note = await uiPrompt('Describe this change (shown in version history)', { defaultValue: 'Edited' }); if (note === null || note === undefined) return; }
  try {
    const t = await stJson(`${_stBase()}/tests/${st.ed.test.id}/versions`, { json: { definition: st.ed.defn, change_note: note } });
    const view = st.ed.view, sel = st.ed.sel;
    await stBuilder(t.id); st.ed.view = view; st.ed.sel = sel; fbRender();
    stMsg(`Saved version ${t.saved_version}${t.errors.length ? ` with ${t.errors.length} issue(s) to fix before review` : ''}`, t.errors.length ? 'info' : 'ok');
  } catch (e) { stMsg(e.message, 'bad'); }
}
async function fbMore(v) {
  const t = st.ed.test;
  if (!v) return;
  if (['submit', 'approve', 'reject', 'retire', 'restore'].includes(v)) {
    if (st.ed.dirty) { stMsg('Save your changes first', 'bad'); return; }
    try { await stJson(`${_stBase()}/tests/${t.id}/state`, { json: { action: v } }); await stBuilder(t.id); stMsg(`${ST_STATUS_TEXT[st.ed.test.state]}: ${t.test_key} v${t.latest_version}`, 'ok'); }
    catch (e) { stMsg(e.message, 'bad'); }
  } else if (v === 'versions') fbVersions();
  else if (v === 'guide') stGo('guide', t.id);
  else if (v === 'history') { st.runFilter = { test_id: t.id }; stGo('runs'); }
  else if (v === 'params') fbParams();
  else if (v === 'extract') fbExtract();
  else if (v === 'duplicate') { const n = await stJson(`${_stBase()}/tests/${t.id}/duplicate`, { method: 'POST' }); stGo('builder', n.id); }
  else if (v === 'parameterise') {
    if (st.ed.dirty) { stMsg('Save your changes first', 'bad'); return; }
    try { const r = await stJson(`${_stBase()}/tests/${t.id}/parameterise`, { method: 'POST' }); await stBuilder(t.id); stMsg(`Created data set "${r.dataset.name}" with columns ${r.columns.join(', ')}; the test now reads them as variables (v${r.version}).`, 'ok'); }
    catch (e) { stMsg(e.message, 'bad'); }
  } else if (v === 'variants') {
    try { const r = await stJson(`${_stBase()}/tests/${t.id}/variants`, { method: 'POST' }); stMsg(`Drafted ${r.created.length} variants for review: ${r.created.map((x) => x.test_key).join(', ')}. Each needs its expected response added.`, 'ok'); }
    catch (e) { stMsg(e.message, 'bad'); }
  }
}
async function fbVersions() {
  const t = st.ed.test;
  stModal(`<h3>Version history · ${esc(t.test_key)}</h3><table class="st-table"><tr><th></th><th>Version</th><th>Change</th><th>When</th></tr>${t.versions.map((v) => `<tr><td><input type="checkbox" class="fb-vc" value="${v.version}"></td><td>v${v.version}${v.version === t.approved_version ? ' ' + stChip('APPROVED') : ''}</td><td>${esc(v.change_note)}</td><td class="st-muted">${stTime(v.created_at)}</td></tr>`).join('')}</table>
    <div class="st-row" style="margin-top:10px"><button class="st-btn" onclick="fbCompare()">Compare two selected</button><button class="st-btn ghost" onclick="stCloseModal()">Close</button></div><div id="fb-cmp"></div>
    <h3 style="margin-top:14px">Activity</h3>${t.events.slice(0, 12).map((e) => `<div class="st-muted">${stTime(e.created_at)} · ${esc(e.event)}${e.detail && e.detail.version ? ' v' + e.detail.version : ''}${e.detail && e.detail.note ? ' · ' + esc(e.detail.note) : ''}</div>`).join('')}`);
}
async function fbCompare() {
  const vs = [...document.querySelectorAll('.fb-vc:checked')].map((x) => Number(x.value)).sort((a, b) => a - b);
  if (vs.length !== 2) return alert('Select exactly two versions');
  const r = await stJson(`${_stBase()}/tests/${st.ed.test.id}/compare?a=${vs[0]}&b=${vs[1]}`);
  _stEl('fb-cmp').innerHTML = `<div class="st-card" style="margin-top:10px"><b>v${vs[0]} → v${vs[1]}</b>${[['added', 'Added', 'ok'], ['changed', 'Changed', 'warn'], ['removed', 'Removed', 'bad']].map(([k, l, c]) => r[k].map((x) => `<div><span class="st-chip ${c}">${l}</span> ${esc(x.path)} ${esc(x.label)}</div>`).join('')).join('') || '<div class="st-muted">No differences.</div>'}</div>`;
}
function fbParams() {
  const ps = st.ed.defn.parameters || [];
  stModal(`<h3>Parameters</h3><p class="st-sub">Inputs for this ${st.ed.test.kind === 'component' ? 'component (shown where it is used)' : 'test (defaults when no data set row overrides them)'}. Sensitive inputs never hold a default; map them to a secret.</p>
    <table class="st-table" id="fb-ptab"><tr><th>Name</th><th>Label</th><th>Default</th><th>Sensitive</th><th></th></tr>${ps.map((p, i) => fbParamRow(p, i)).join('')}</table>
    <div class="st-row" style="margin-top:10px"><button class="st-btn" onclick="fbAddParam()">+ Parameter</button><button class="st-btn primary" onclick="fbSaveParams()">Apply</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
function fbParamRow(p, i) { return `<tr><td><input type="text" class="fbp-n" value="${esc(p.name)}"></td><td><input type="text" class="fbp-l" value="${esc(p.label || '')}"></td><td><input type="text" class="fbp-d" value="${esc(p.default || '')}"></td><td><input type="checkbox" class="fbp-s" ${p.sensitive ? 'checked' : ''}></td><td><button class="st-btn sm ghost" onclick="this.closest('tr').remove()">✕</button></td></tr>`; }
function fbAddParam() { _stEl('fb-ptab').insertAdjacentHTML('beforeend', fbParamRow({ name: '', default: '' }, 0)); }
function fbSaveParams() {
  const rows = [..._stEl('fb-ptab').querySelectorAll('tr')].slice(1);
  st.ed.defn.parameters = rows.map((r) => ({ name: r.querySelector('.fbp-n').value.trim(), label: r.querySelector('.fbp-l').value.trim() || undefined,
    default: r.querySelector('.fbp-s').checked ? '' : r.querySelector('.fbp-d').value, sensitive: r.querySelector('.fbp-s').checked || undefined })).filter((p) => p.name);
  fbDirty(); stCloseModal(); fbRender();
}
function fbExtract() {
  if (st.ed.dirty) { stMsg('Save your changes first', 'bad'); return; }
  stModal(`<h3>Make a reusable component</h3><p class="st-sub">Moves the selected top-level steps into a new component and calls it here instead. Typed values become component inputs, so other tests can reuse it with their own data.</p>
    <div class="st-field"><label>Component name</label><input type="text" id="fbx-name" placeholder="e.g. Enter invoice header"></div>
    <div style="max-height:300px;overflow:auto">${st.ed.defn.nodes.map((n, i) => `<label class="st-row" style="font-size:13px;margin:4px 0"><input type="checkbox" class="fbx" value="${esc(n.id)}"> ${i + 1}. ${esc(n.type === 'step' ? fbDescribe(n) : n.type === 'comment' ? n.text : fbDescribe(n))}</label>`).join('')}</div>
    <div class="st-row" style="margin-top:10px"><button class="st-btn primary" onclick="fbDoExtract()">Create component</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function fbDoExtract() {
  const ids = [...document.querySelectorAll('.fbx:checked')].map((x) => x.value);
  const name = _stEl('fbx-name').value.trim();
  if (!ids.length || !name) return alert('Choose steps and a name');
  try { const r = await stJson(`${_stBase()}/tests/${st.ed.test.id}/extract-component`, { json: { node_ids: ids, name } }); stCloseModal(); await stBuilder(st.ed.test.id); stMsg(`Created component ${r.component.test_key}. This test now calls it.`, 'ok'); }
  catch (e) { alert(e.message); }
}
function fbRunDialog() {
  if (st.ed.dirty) { stMsg('Save your changes before running', 'bad'); return; }
  const t = st.ed.test;
  stModal(`<h3>Run ${esc(t.test_key)} ${esc(t.name)}</h3><p class="st-sub">Runs in a fresh browser session on the environment's runner. ${t.approved_version && t.approved_version !== t.latest_version ? `Choose the approved version for official results; the latest draft is for trying changes.` : ''}</p>
    <div class="st-field"><label>Environment</label><select id="fbr-env">${st.envs.filter((e) => e.tier !== 'PROD').map((e) => `<option value="${e.id}" ${e.id === st.envId ? 'selected' : ''}>${esc(e.name)} · ${esc(e.tier)}${e.is_fixture ? ' · fixture' : ''}</option>`).join('')}</select></div>
    <div class="st-field"><label>Version</label><select id="fbr-ver"><option value="${t.latest_version}">v${t.latest_version} (latest${t.state === 'APPROVED' ? ', approved' : ', draft'})</option>${t.approved_version && t.approved_version !== t.latest_version ? `<option value="${t.approved_version}" selected>v${t.approved_version} (approved)</option>` : ''}</select></div>
    <div class="st-field"><label>Browser</label><select id="fbr-br">${st.meta.browsers.map((b) => `<option>${b}</option>`).join('')}</select></div>
    <div class="st-field"><label>Test data</label><select id="fbr-ds"><option value="">Test defaults (one run)</option>${st.ed.datasets.map((d) => `<option value="${d.id}">${esc(d.name)} — ${d.rows.length} row${d.rows.length === 1 ? '' : 's'}</option>`).join('')}</select></div>
    <div class="st-row"><button class="st-btn primary" onclick="fbRun()" ${st.envs.length ? '' : 'disabled'}>▶ Run</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function fbRun() {
  try {
    const r = await stJson(`${_stBase()}/tests/${st.ed.test.id}/run`, { json: { environment_id: Number(_stEl('fbr-env').value), version: Number(_stEl('fbr-ver').value), browser: _stEl('fbr-br').value, dataset_id: Number(_stEl('fbr-ds').value) || null } });
    stCloseModal(); stGo('runs', r.run.id);
  } catch (e) { alert(e.message); }
}

// ── Object Repository ───────────────────────────────────────────────────────
async function stObjects() {
  const [o, h] = await Promise.all([stJson(`${_stBase()}/objects`), stJson(`${_stBase()}/healing?status=PROPOSED`)]);
  const byPage = {};
  o.objects.forEach((x) => { (byPage[x.page || 'Unassigned page'] = byPage[x.page || 'Unassigned page'] || []).push(x); });
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Object Repository</h1><p class="st-sub">Every application element your tests use, with all the ways QAVA can find it. Locators are versioned: a change creates a new version and every test using the object picks it up. Self-healing only suggests changes; a person accepts them.</p></div>
      ${stCan('author_automation') ? '<button class="st-btn" onclick="stObjectEdit()">Add object</button>' : ''}</div>
    ${h.proposals.length ? `<div class="st-card" style="border-left:3px solid var(--amber)"><h3>Healing suggestions (${h.proposals.length})</h3>${h.proposals.map(stHealingRow).join('')}</div>` : ''}
    ${o.objects.length ? Object.entries(byPage).map(([page, list]) => `<div class="st-card"><h3>${esc(page)} <span class="st-muted">${list.length}</span></h3><div class="st-scroll"><table class="st-table"><tr><th>Name</th><th>Type</th><th>Best locator</th><th>Health</th><th>Used by</th><th>Version</th></tr>
      ${list.map((x) => `<tr class="click" onclick="stObjectEdit(${x.id})"><td><b>${esc(x.name)}</b>${x.needs_review ? ' <span class="st-chip warn">review</span>' : ''}${x.sensitive ? ' <span class="st-chip">sensitive</span>' : ''}</td><td class="st-muted">${esc(x.object_type)}</td>
        <td class="st-mono">${x.candidates[0] ? esc(x.candidates[0].strategy + ': ' + x.candidates[0].value) : '—'}<div class="st-muted">+${Math.max(0, x.candidates.length - 1)} fallback</div></td>
        <td>${stChip(x.fragility.level)}${x.fragility.reasons.length ? `<div class="st-muted">${esc(x.fragility.reasons[0])}</div>` : ''}</td><td>${x.used_by.length}</td><td>v${x.version}</td></tr>`).join('')}</table></div></div>`).join('')
      : '<div class="st-empty"><b>No objects yet</b>Objects are created automatically when you record. You can also add one by hand.</div>'}`;
}
function stHealingRow(p) {
  return `<div class="st-rec-item"><div class="st-row" style="justify-content:space-between"><b>${esc(p.kind === 'promote_fallback' ? 'Primary locator stopped working; a fallback matched' : 'Element not found; a similar element was found')}</b>
    <span class="st-muted">${esc(p.object_name || p.test_key || '')} · run #${p.run_id} · confidence ${Math.round(p.confidence * 100)}%</span></div>
    <div class="st-grid st-g2" style="margin-top:6px"><div><div class="st-muted">Current</div>${(p.current || []).slice(0, 3).map((c) => `<div class="st-mono">${esc(c.strategy + ': ' + c.value)}</div>`).join('')}</div>
    <div><div class="st-muted">Suggested</div>${(p.proposed || []).slice(0, 3).map((c) => `<div class="st-mono">${esc(c.strategy + ': ' + c.value)}</div>`).join('')}</div></div>
    <div class="st-muted">${esc((p.evidence || {}).message || '')}</div>
    ${stCan('author_automation') ? `<div class="st-row" style="margin-top:6px"><button class="st-btn sm primary" onclick="stHeal(${p.id},'accept')">Accept (new version)</button><button class="st-btn sm ghost" onclick="stHeal(${p.id},'reject')">Reject</button>${p.run_id ? `<button class="st-btn sm ghost" onclick="stGo('runs', ${p.run_id})">View run</button>` : ''}</div>` : ''}</div>`;
}
async function stHeal(id, d) {
  try { await stJson(`${_stBase()}/healing/${id}/${d}`, { method: 'POST' }); stGo(st.area); stMsg(d === 'accept' ? 'Accepted. A new version was created; nothing else changed.' : 'Suggestion rejected', 'ok'); }
  catch (e) { stMsg(e.message, 'bad'); }
}
async function stObjectEdit(id) {
  const o = id ? await stJson(`${_stBase()}/objects/${id}`) : { name: '', page: '', object_type: 'element', candidates: [{ strategy: 'role', value: '' }], versions: [], used_by: [] };
  st.objEdit = JSON.parse(JSON.stringify(o.candidates));
  const ro = !stCan('author_automation');
  stModal(`<h3>${id ? esc(o.name) : 'Add object'}</h3>
    <div class="st-grid st-g2"><div class="st-field"><label>Name</label><input id="so-name" type="text" value="${esc(o.name)}" ${ro ? 'disabled' : ''}></div><div class="st-field"><label>Page</label><input id="so-page" type="text" value="${esc(o.page)}" ${ro ? 'disabled' : ''}></div></div>
    <div class="st-field"><label>Locators (tried in order)</label><div id="so-cands"></div>${ro ? '' : '<button class="st-btn sm" onclick="st.objEdit.push({strategy:\'role\',value:\'\'});stObjCands()">+ Locator</button>'}</div>
    ${id ? `<div class="st-field"><label>Reason for this change</label><input id="so-reason" type="text" placeholder="e.g. Field label changed in 26B"></div>` : ''}
    ${id && o.used_by.length ? `<p class="st-help">Changing locators affects ${o.used_by.length} test${o.used_by.length === 1 ? '' : 's'}: ${o.used_by.slice(0, 6).map((u) => esc(u.test_key)).join(', ')}</p>` : ''}
    ${ro ? '' : `<div class="st-row"><button class="st-btn primary" onclick="stObjectSave(${id || 0})">${id ? 'Save as new version' : 'Add'}</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`}
    ${o.versions.length ? `<h3 style="margin-top:14px">Versions</h3>${o.versions.map((v) => `<div class="st-muted">v${v.version} · ${stTime(v.created_at)} · ${esc(v.reason)}</div>`).join('')}` : ''}`);
  stObjCands(ro);
}
function stObjCands(ro) {
  const strategies = ['role', 'label', 'test_id', 'attribute', 'placeholder', 'text', 'row_cell', 'landmark', 'css', 'xpath'];
  _stEl('so-cands').innerHTML = st.objEdit.map((c, i) => `<div class="fb2-cand"><select ${ro ? 'disabled' : ''} onchange="st.objEdit[${i}].strategy=this.value">${strategies.map((s) => `<option ${c.strategy === s ? 'selected' : ''}>${s}</option>`).join('')}</select>
    <input type="text" value="${esc(c.value)}" ${ro ? 'disabled' : ''} oninput="st.objEdit[${i}].value=this.value">${ro ? '' : `<button class="st-btn sm ghost" onclick="if(${i}>0){const x=st.objEdit.splice(${i},1)[0];st.objEdit.splice(${i - 1},0,x);stObjCands()}" aria-label="Move up">↑</button><button class="st-btn sm ghost" onclick="st.objEdit.splice(${i},1);stObjCands()" aria-label="Remove">✕</button>`}</div>`).join('');
}
async function stObjectSave(id) {
  const cands = st.objEdit.filter((c) => c.value.trim());
  try {
    if (id) {
      await stJson(`${_stBase()}/objects/${id}`, { method: 'PUT', json: { name: _stEl('so-name').value, page: _stEl('so-page').value } });
      await stJson(`${_stBase()}/objects/${id}/versions`, { json: { candidates: cands, reason: _stEl('so-reason').value.trim() || 'Edited' } });
    } else await stJson(`${_stBase()}/objects`, { json: { name: _stEl('so-name').value, page: _stEl('so-page').value, candidates: cands } });
    stCloseModal(); stGo('objects');
  } catch (e) { alert(e.message); }
}

// ── Test Data ───────────────────────────────────────────────────────────────
async function stData() {
  const [d, s] = await Promise.all([stJson(`${_stBase()}/datasets`), stJson(`${_stBase()}/secrets`)]);
  const tab = st.dataTab;
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Test Data</h1><p class="st-sub">Data sets drive data-driven runs (one iteration per row) and loops. Secrets hold passwords and keys encrypted. Tests refer to secrets by name; the value is used only by the runner and never shown again.</p></div></div>
    <div class="st-tabs"><button class="${tab === 'datasets' ? 'active' : ''}" onclick="st.dataTab='datasets';stData()">Data sets (${d.datasets.length})</button><button class="${tab === 'secrets' ? 'active' : ''}" onclick="st.dataTab='secrets';stData()">Secrets (${s.secrets.length})</button></div>
    ${tab === 'datasets' ? `<div class="st-row" style="margin-bottom:10px">${stCan('author_automation') ? '<button class="st-btn dark" onclick="stDatasetEdit()">New data set</button><button class="st-btn" onclick="stDatasetImport()">Import CSV</button>' : ''}</div>
      ${d.datasets.length ? `<div class="st-grid st-g2">${d.datasets.map((x) => `<div class="st-card"><div class="st-row" style="justify-content:space-between"><h3 style="margin:0">${esc(x.name)}</h3>${stCan('author_automation') ? `<span><button class="st-btn sm" onclick="stDatasetEdit(${x.id})">Edit</button><button class="st-btn sm ghost danger" onclick="stDatasetDelete(${x.id})">Delete</button></span>` : ''}</div>
        <p class="st-muted">${esc(x.description)} · ${x.rows.length} row${x.rows.length === 1 ? '' : 's'}</p><div class="st-scroll"><table class="st-table"><tr>${x.columns.map((c) => `<th>${esc(c)}</th>`).join('')}</tr>${x.rows.slice(0, 5).map((r) => `<tr>${x.columns.map((c) => `<td>${esc(r[c])}</td>`).join('')}</tr>`).join('')}</table></div></div>`).join('')}</div>`
        : '<div class="st-empty"><b>No data sets</b>Create one, import a CSV, or open a test and choose "Turn typed values into test data".</div>'}`
    : `<div class="st-card">${stCan('manage_automation_environments') ? `<div class="st-row" style="margin-bottom:10px"><input id="sec-name" type="text" placeholder="Name, e.g. fusion_password" style="max-width:220px"><input id="sec-val" type="password" placeholder="Value" style="max-width:240px" autocomplete="new-password"><input id="sec-desc" type="text" placeholder="Description (optional)" style="max-width:260px"><button class="st-btn dark" onclick="stSecretSave()">Save secret</button></div>` : '<p class="st-muted">Only environment managers can set secrets.</p>'}
      ${s.secrets.length ? `<table class="st-table"><tr><th>Name</th><th>Description</th><th>Updated</th><th></th></tr>${s.secrets.map((x) => `<tr><td class="st-mono">${esc(x.name)}</td><td>${esc(x.description)}</td><td class="st-muted">${stTime(x.updated_at)}</td><td>${stCan('manage_automation_environments') ? `<button class="st-btn sm ghost danger" onclick="stSecretDelete(${jsArg(x.name)})">Delete</button>` : ''}</td></tr>`).join('')}</table>` : '<div class="st-muted">No secrets yet. A recording that captured a password field tells you which name to create.</div>'}</div>`}`;
}
async function stDatasetEdit(id) {
  const d = id ? (await stJson(`${_stBase()}/datasets`)).datasets.find((x) => x.id === id) : { name: '', description: '', columns: ['column_1'], rows: [{ column_1: '' }] };
  st.dsEdit = JSON.parse(JSON.stringify(d));
  stModal(`<h3>${id ? 'Edit data set' : 'New data set'}</h3><div class="st-grid st-g2"><div class="st-field"><label>Name</label><input id="ds-name" type="text" value="${esc(d.name)}"></div><div class="st-field"><label>Description</label><input id="ds-desc" type="text" value="${esc(d.description)}"></div></div>
    <div id="ds-grid" class="st-scroll"></div><div class="st-row" style="margin-top:8px"><button class="st-btn sm" onclick="stDsAddCol()">+ Column</button><button class="st-btn sm" onclick="stDsAddRow()">+ Row</button></div>
    <p class="st-help">Column names become variables (letters, digits, underscore). Do not put passwords here: use Secrets.</p>
    <div class="st-row"><button class="st-btn primary" onclick="stDatasetSave(${id || 0})">Save</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
  stDsGrid();
}
function stDsGrid() {
  const d = st.dsEdit;
  _stEl('ds-grid').innerHTML = `<table class="st-table"><tr>${d.columns.map((c, i) => `<th><input type="text" value="${esc(c)}" onchange="stDsRename(${i}, this.value)" style="min-width:110px"></th>`).join('')}<th></th></tr>
    ${d.rows.map((r, ri) => `<tr>${d.columns.map((c) => `<td><input type="text" value="${esc(r[c] || '')}" oninput="st.dsEdit.rows[${ri}][${jsArg(c)}]=this.value"></td>`).join('')}<td><button class="st-btn sm ghost" onclick="st.dsEdit.rows.splice(${ri},1);stDsGrid()">✕</button></td></tr>`).join('')}</table>`;
}
function stDsAddCol() { const n = `column_${st.dsEdit.columns.length + 1}`; st.dsEdit.columns.push(n); st.dsEdit.rows.forEach((r) => { r[n] = ''; }); stDsGrid(); }
function stDsAddRow() { const r = {}; st.dsEdit.columns.forEach((c) => { r[c] = ''; }); st.dsEdit.rows.push(r); stDsGrid(); }
function stDsRename(i, v) { const old = st.dsEdit.columns[i]; v = v.trim(); if (!v || v === old) return; st.dsEdit.columns[i] = v; st.dsEdit.rows.forEach((r) => { r[v] = r[old]; delete r[old]; }); stDsGrid(); }
async function stDatasetSave(id) {
  const body = { name: _stEl('ds-name').value.trim(), description: _stEl('ds-desc').value, columns: st.dsEdit.columns, rows: st.dsEdit.rows };
  try { await stJson(`${_stBase()}/datasets${id ? '/' + id : ''}`, { method: id ? 'PUT' : 'POST', json: body }); stCloseModal(); stData(); } catch (e) { alert(e.message); }
}
async function stDatasetDelete(id) { if (!confirm('Delete this data set?')) return; try { await stJson(`${_stBase()}/datasets/${id}`, { method: 'DELETE' }); stData(); } catch (e) { stMsg(e.message, 'bad'); } }
function stDatasetImport() {
  stModal(`<h3>Import CSV</h3><div class="st-field"><label>Name</label><input id="dsi-name" type="text"></div><div class="st-field"><label>CSV file (first row = column names)</label><input id="dsi-file" type="file" accept=".csv"></div>
    <div class="st-row"><button class="st-btn primary" onclick="stDatasetImportGo()">Import</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function stDatasetImportGo() {
  const f = _stEl('dsi-file').files[0]; if (!f) return alert('Choose a file');
  const fd = new FormData(); fd.append('name', _stEl('dsi-name').value.trim() || f.name.replace(/\.csv$/i, '')); fd.append('file', f);
  try { await stJson(`${_stBase()}/datasets/import`, { method: 'POST', body: fd }); stCloseModal(); stData(); } catch (e) { alert(e.message); }
}
async function stSecretSave() {
  const name = _stEl('sec-name').value.trim(), value = _stEl('sec-val').value;
  if (!name || !value) return stMsg('Enter a name and a value', 'bad');
  try { await stJson(`${_stBase()}/secrets`, { method: 'PUT', json: { name, value, description: _stEl('sec-desc').value } }); _stEl('sec-val').value = ''; stData(); stMsg(`Secret "${name}" saved. Its value will not be shown again.`, 'ok'); }
  catch (e) { stMsg(e.message, 'bad'); }
}
async function stSecretDelete(name) { if (!confirm(`Delete secret "${name}"? Tests using it will be blocked until it is set again.`)) return; await stJson(`${_stBase()}/secrets/${encodeURIComponent(name)}`, { method: 'DELETE' }); stData(); }

// ── Test Suites ─────────────────────────────────────────────────────────────
async function stSuites() {
  const [s, sch] = await Promise.all([stJson(`${_stBase()}/suites`), stJson(`${_stBase()}/schedules`)]);
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Test Suites</h1><p class="st-sub">Group tests into regression packs, set order and dependencies, run them across browsers in parallel, and schedule them. A test that depends on another runs only if that one passed; otherwise it is reported Blocked, never skipped silently.</p></div>
      ${stCan('author_automation') ? '<button class="st-btn" onclick="stRegressionDialog()">Recommend a regression pack</button><button class="st-btn dark" onclick="stSuiteEdit()">New suite</button>' : ''}</div>
    ${s.suites.length ? `<div class="st-grid st-g2">${s.suites.map((x) => `<div class="st-card"><div class="st-row" style="justify-content:space-between"><h3 style="margin:0">${esc(x.name)}</h3><span>${(x.recent_runs[0] && stChip(x.recent_runs[0].status)) || ''}</span></div>
      <p class="st-muted">${esc(x.description)}${x.description ? ' · ' : ''}${x.members.length} test${x.members.length === 1 ? '' : 's'} · ${x.browsers.join(', ')} · parallel ${x.parallelism}${x.stop_on_failure ? ' · stops on first failure' : ''}</p>
      <ol style="margin:0;padding-left:18px;font-size:13px">${x.members.slice(0, 8).map((m) => `<li>${esc(m.test_key || '')} ${esc(m.name || '(deleted)')} ${m.state && m.state !== 'APPROVED' ? stChip(m.state) : ''}${(m.depends_on || []).length ? ' <span class="st-muted">after ' + m.depends_on.length + '</span>' : ''}</li>`).join('')}${x.members.length > 8 ? `<li class="st-muted">and ${x.members.length - 8} more</li>` : ''}</ol>
      <div class="st-row" style="margin-top:10px">${stCan('run_automation') ? `<button class="st-btn primary" onclick="stSuiteRun(${x.id})">▶ Run suite</button>` : ''}${stCan('author_automation') ? `<button class="st-btn" onclick="stSuiteEdit(${x.id})">Edit</button>` : ''}
        ${stCan('manage_automation_environments') ? `<button class="st-btn ghost" onclick="stScheduleDialog(${x.id})">Schedule</button>` : ''}${x.recent_runs.length ? `<button class="st-btn ghost" onclick="stGo('runs', ${x.recent_runs[0].id})">Last run</button>` : ''}</div></div>`).join('')}</div>`
      : '<div class="st-empty"><b>No suites yet</b>Create a suite, or let the Regression Selection agent recommend one for a change.</div>'}
    <div class="st-card"><h3>Schedules</h3>${sch.schedules.length ? `<table class="st-table"><tr><th>Name</th><th>Suite</th><th>When</th><th>Next run</th><th>Enabled</th><th></th></tr>${sch.schedules.map((x) => `<tr><td>${esc(x.name)}</td><td>${esc((s.suites.find((y) => y.id === x.suite_id) || {}).name || '#' + x.suite_id)}</td>
      <td>${x.interval_minutes ? `every ${x.interval_minutes} min` : `daily at ${esc(x.daily_at)}`}</td><td class="st-muted">${stTime(x.next_run_at)}</td><td><input type="checkbox" ${x.enabled ? 'checked' : ''} ${stCan('manage_automation_environments') ? '' : 'disabled'} onchange="stScheduleToggle(${x.id}, this.checked)"></td>
      <td>${stCan('manage_automation_environments') ? `<button class="st-btn sm ghost danger" onclick="stScheduleDelete(${x.id})">Delete</button>` : ''}</td></tr>`).join('')}</table><p class="st-help">Schedules are started by the execution worker; they do not run while no worker is online.</p>` : '<div class="st-muted">No schedules.</div>'}</div>`;
}
async function stSuiteEdit(id) {
  const [tests, ds] = await Promise.all([stJson(`${_stBase()}/tests?kind=test`), stJson(`${_stBase()}/datasets`)]);
  const s = id ? (await stJson(`${_stBase()}/suites`)).suites.find((x) => x.id === id) : { name: '', description: '', members: [], parallelism: 1, stop_on_failure: false, browsers: ['chromium'], environment_id: st.envId };
  st.suiteEdit = { s: JSON.parse(JSON.stringify(s)), tests: tests.tests.filter((t) => t.state !== 'RETIRED'), ds: ds.datasets };
  stModal(`<h3>${id ? 'Edit suite' : 'New suite'}</h3><div class="st-grid st-g2"><div class="st-field"><label>Name</label><input id="su-name" type="text" value="${esc(s.name)}"></div>
    <div class="st-field"><label>Default environment</label><select id="su-env"><option value="">Choose at run time</option>${st.envs.map((e) => `<option value="${e.id}" ${e.id === s.environment_id ? 'selected' : ''}>${esc(e.name)}</option>`).join('')}</select></div></div>
    <div class="st-field"><label>Description</label><input id="su-desc" type="text" value="${esc(s.description)}"></div>
    <div class="st-row"><label style="font-size:13px">Parallel tests <input id="su-par" type="number" min="1" max="8" value="${s.parallelism}" style="width:70px"></label>
      <label style="font-size:13px"><input id="su-stop" type="checkbox" ${s.stop_on_failure ? 'checked' : ''}> Stop on first failure</label>
      ${st.meta.browsers.map((b) => `<label style="font-size:13px"><input type="checkbox" class="su-br" value="${b}" ${s.browsers.includes(b) ? 'checked' : ''}> ${b}</label>`).join('')}</div>
    <div class="st-field" style="margin-top:10px"><label>Tests (in order)</label><div id="su-members"></div><div class="st-row"><select id="su-add" style="max-width:380px">${st.suiteEdit.tests.map((t) => `<option value="${t.id}">${esc(t.test_key)} ${esc(t.name)}${t.state !== 'APPROVED' ? ' (' + esc(ST_STATUS_TEXT[t.state]) + ')' : ''}</option>`).join('')}</select><button class="st-btn sm" onclick="stSuiteAdd()">Add</button></div>
      <p class="st-help">Suites run each test's approved version; tests without one run their latest draft.</p></div>
    <div class="st-row"><button class="st-btn primary" onclick="stSuiteSave(${id || 0})">Save</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button>${id ? `<button class="st-btn ghost danger" onclick="stSuiteDelete(${id})">Delete suite</button>` : ''}</div>`);
  stSuiteMembers();
}
function stSuiteMembers() {
  const e = st.suiteEdit; const ms = e.s.members;
  _stEl('su-members').innerHTML = ms.length ? `<table class="st-table">${ms.map((m, i) => { const t = e.tests.find((x) => x.id === Number(m.test_id)) || {};
    return `<tr><td>${i + 1}</td><td>${esc(t.test_key || '')} ${esc(t.name || m.name || '')}</td><td><select onchange="st.suiteEdit.s.members[${i}].dataset_id=Number(this.value)||null" aria-label="Data set"><option value="">Defaults</option>${e.ds.map((d) => `<option value="${d.id}" ${d.id === m.dataset_id ? 'selected' : ''}>${esc(d.name)}</option>`).join('')}</select></td>
      <td><select multiple size="1" style="min-width:120px" onchange="st.suiteEdit.s.members[${i}].depends_on=[...this.selectedOptions].map(o=>Number(o.value))" aria-label="Depends on">${ms.slice(0, i).map((p) => { const pt = e.tests.find((x) => x.id === Number(p.test_id)) || {}; return `<option value="${p.test_id}" ${(m.depends_on || []).includes(Number(p.test_id)) ? 'selected' : ''}>after ${esc(pt.test_key || '')}</option>`; }).join('')}</select></td>
      <td><button class="st-btn sm ghost" onclick="stSuiteMove(${i},-1)">↑</button><button class="st-btn sm ghost" onclick="stSuiteMove(${i},1)">↓</button><button class="st-btn sm ghost" onclick="st.suiteEdit.s.members.splice(${i},1);stSuiteMembers()">✕</button></td></tr>`; }).join('')}</table>` : '<div class="st-muted">No tests yet.</div>';
}
function stSuiteAdd() { const id = Number(_stEl('su-add').value); if (id) { st.suiteEdit.s.members.push({ test_id: id, depends_on: [] }); stSuiteMembers(); } }
function stSuiteMove(i, d) { const m = st.suiteEdit.s.members; const j = i + d; if (j < 0 || j >= m.length) return; const x = m.splice(i, 1)[0]; m.splice(j, 0, x); m.forEach((y, k) => { y.depends_on = (y.depends_on || []).filter((dep) => m.slice(0, k).some((p) => Number(p.test_id) === dep)); }); stSuiteMembers(); }
async function stSuiteSave(id) {
  const s = st.suiteEdit.s;
  const body = { name: _stEl('su-name').value.trim(), description: _stEl('su-desc').value, members: s.members.map((m) => ({ test_id: Number(m.test_id), depends_on: m.depends_on || [], dataset_id: m.dataset_id || null })),
    parallelism: Number(_stEl('su-par').value) || 1, stop_on_failure: _stEl('su-stop').checked, browsers: [...document.querySelectorAll('.su-br:checked')].map((x) => x.value), environment_id: Number(_stEl('su-env').value) || null };
  try { await stJson(`${_stBase()}/suites${id ? '/' + id : ''}`, { method: id ? 'PUT' : 'POST', json: body }); stCloseModal(); stSuites(); } catch (e) { alert(e.message); }
}
async function stSuiteDelete(id) { if (!confirm('Delete this suite? Its past runs stay in the Execution Centre.')) return; await stJson(`${_stBase()}/suites/${id}`, { method: 'DELETE' }); stCloseModal(); stSuites(); }
async function stSuiteRun(id) {
  stModal(`<h3>Run suite</h3><div class="st-field"><label>Environment</label><select id="sr-env">${st.envs.filter((e) => e.tier !== 'PROD').map((e) => `<option value="${e.id}" ${e.id === st.envId ? 'selected' : ''}>${esc(e.name)}</option>`).join('')}</select></div>
    <div class="st-row"><button class="st-btn primary" onclick="stSuiteRunGo(${id})">▶ Run</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function stSuiteRunGo(id) {
  try { const r = await stJson(`${_stBase()}/suites/${id}/run`, { json: { environment_id: Number(_stEl('sr-env').value) } }); stCloseModal(); stGo('runs', r.run.id); } catch (e) { alert(e.message); }
}
function stScheduleDialog(suiteId) {
  stModal(`<h3>Schedule suite</h3><div class="st-field"><label>Name</label><input id="sc-name" type="text" value="Nightly regression"></div>
    <div class="st-field"><label>Environment</label><select id="sc-env">${st.envs.filter((e) => e.tier !== 'PROD').map((e) => `<option value="${e.id}">${esc(e.name)}</option>`).join('')}</select></div>
    <div class="st-grid st-g2"><div class="st-field"><label>Daily at (HH:MM, server time)</label><input id="sc-daily" type="text" value="02:00"></div><div class="st-field"><label>…or every N minutes</label><input id="sc-int" type="number" min="15" placeholder="e.g. 240"></div></div>
    <div class="st-row"><button class="st-btn primary" onclick="stScheduleSave(${suiteId})">Create schedule</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function stScheduleSave(suiteId) {
  const iv = Number(_stEl('sc-int').value) || 0;
  try { await stJson(`${_stBase()}/schedules`, { json: { name: _stEl('sc-name').value, suite_id: suiteId, environment_id: Number(_stEl('sc-env').value), interval_minutes: iv, daily_at: iv ? '' : _stEl('sc-daily').value } }); stCloseModal(); stSuites(); }
  catch (e) { alert(e.message); }
}
async function stScheduleToggle(id, on) { await stJson(`${_stBase()}/schedules/${id}`, { method: 'PATCH', json: { enabled: on } }); stSuites(); }
async function stScheduleDelete(id) { if (!confirm('Delete this schedule?')) return; await stJson(`${_stBase()}/schedules/${id}`, { method: 'DELETE' }); stSuites(); }
function stRegressionDialog() {
  stModal(`<h3>Recommend a regression pack</h3><p class="st-sub">Describe what changed (an Oracle update, a configuration change, a defect fix). The Regression Selection agent ranks tests by the objects and components they use, their wording, recent failures and priority, and explains each choice.</p>
    <div class="st-field"><label>What changed</label><textarea id="rg-text" placeholder="e.g. Supplier invoice approval workflow and the Payables invoice header page"></textarea></div>
    <div class="st-row"><button class="st-btn" onclick="stRegression(false)">Recommend</button><button class="st-btn ghost" onclick="stCloseModal()">Close</button></div><div id="rg-out"></div>`);
}
async function stRegression(create) {
  try {
    const r = await stJson(`${_stBase()}/regression-selection`, { json: { change_text: _stEl('rg-text').value, create_suite: create } });
    if (create) { stCloseModal(); stSuites(); stMsg(`Created suite "${r.suite.name}" with ${r.recommended.length} tests.`, 'ok'); return; }
    _stEl('rg-out').innerHTML = r.recommended.length ? `<p class="st-muted" style="margin-top:10px">${r.recommended.length} of ${r.considered} tests recommended</p>${r.recommended.map((x) => `<div class="st-rec-item"><b>${esc(x.test_key)} ${esc(x.name)}</b> <span class="st-muted">score ${x.score}${x.approved ? '' : ' · not approved'}</span><div class="st-muted">${esc(x.reasons.join('; '))}</div></div>`).join('')}
      <button class="st-btn primary" onclick="stRegression(true)">Create suite from these</button>` : '<p class="st-muted">No tests matched this change.</p>';
  } catch (e) { alert(e.message); }
}

// ── Execution Centre ────────────────────────────────────────────────────────
async function stRuns(runId) {
  if (runId) return stRunDetail(runId);
  const f = st.runFilter || {};
  const q = new URLSearchParams(); if (f.test_id) q.set('test_id', f.test_id);
  const r = await stJson(`${_stBase()}/runs?${q}`);
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Execution Centre</h1><p class="st-sub">Every run in this project with live status. Runs execute in a fresh browser on a QAVA runner or a customer-hosted agent. A run with no passed verification is <b>Not verified</b>; steps that did not run are listed as <b>Not run</b> or <b>Blocked</b>.</p></div>
      ${f.test_id ? `<button class="st-btn" onclick="st.runFilter=null;stRuns()">Show all runs</button>` : ''}</div>
    ${!r.runners_online && r.runs.some((x) => x.status === 'QUEUED') ? '<div class="st-msg show info">Runs are queued but no runner is online. Start one with <span class="st-mono">python -m core.automation_studio.worker</span>, or connect the customer agent for this environment.</div>' : ''}
    <div class="st-card">${r.runs.length ? `<div class="st-scroll"><table class="ib-table-dense"><tr><th>Run</th><th>What</th><th>Environment</th><th>Browser</th><th>Result</th><th>Steps</th><th>Started</th><th>Duration</th><th>Trigger</th></tr>
      ${r.runs.map((x) => `<tr class="clickable" onclick="stGo('runs', ${x.id})"><td>#${x.id}</td><td>${x.kind === 'suite' ? `<b>Suite</b> ${esc(x.suite_name || '')}` : `${esc(x.test_key || '')} ${esc(x.test_name || '')} <span class="st-muted">v${x.test_version}</span>`}
        ${x.is_fixture_environment ? ' <span class="st-chip fixture">Fixture</span>' : ''}</td><td class="st-muted">${esc(x.environment_name || '')}</td><td class="st-muted">${esc(x.browser)}</td><td>${stChip(x.status)}</td>
        <td class="st-muted">${x.summary && x.summary.counts ? Object.entries(x.summary.counts).filter(([k]) => k !== 'DONE').map(([k, v]) => `${v} ${esc((ST_STATUS_TEXT[k] || k).toLowerCase())}`).join(', ') : ''}</td>
        <td class="st-muted">${stAgo(x.started_at || x.created_at)}</td><td class="st-muted">${stDur(x.started_at, x.finished_at)}</td><td class="st-muted">${esc(x.trigger)}</td></tr>`).join('')}</table></div>`
      : '<div class="st-empty"><b>No runs yet</b>Open a test and choose Run, or run a suite.</div>'}</div>`;
  if (r.runs.some((x) => ST_ACTIVE.has(x.status))) st.poll = setInterval(() => { if (st.area === 'runs' && !st.runId) stRuns(); }, 4000);
  st.runId = null;
}
async function stRunDetail(id) {
  st.runId = id;
  const r = await stJson(`${_stBase()}/runs/${id}`);
  const rca = r.rca || {};
  const steps = r.steps || [];
  const what = r.kind === 'suite' ? `Suite: ${r.suite_name || ''}` : `${r.test_key || ''} ${r.test_name || ''} · v${r.test_version}`;
  _stEl('st-body').innerHTML = `
    <div class="st-row" style="margin-bottom:10px"><button class="st-btn ghost" onclick="st.runId=null;stRuns()">← All runs</button>${r.parent_run_id ? `<button class="st-btn ghost" onclick="stGo('runs', ${r.parent_run_id})">↑ Suite run #${r.parent_run_id}</button>` : ''}</div>
    <div class="st-banner ${esc(r.status)}"><div style="flex:1"><h2>${stChip(r.status)} Run #${r.id} · ${esc(what)}</h2><p>${esc(r.verdict_reason || (ST_ACTIVE.has(r.status) ? 'In progress…' : ''))}</p>
      <p>${esc(r.environment_name || '')} · ${esc(r.browser)} · started ${stTime(r.started_at)} · ${stDur(r.started_at, r.finished_at)} · ${esc(r.trigger)}
        · ${r.summary && r.summary.runner === 'customer_agent' ? `customer-hosted agent ${esc(r.summary.agent || '')}` : r.worker_id ? 'QAVA runner' : 'not started'}</p></div>
      <div class="st-row">${ST_ACTIVE.has(r.status) && stCan('run_automation') ? `<button class="st-btn" onclick="stRunCancel(${r.id})">Cancel</button>` : ''}
        ${!ST_ACTIVE.has(r.status) && stCan('run_automation') ? `<button class="st-btn" onclick="stRerun(${r.id})">Run again</button>` : ''}
        ${!ST_ACTIVE.has(r.status) ? `<button class="st-btn dark" onclick="_openDownload(${jsArg(`${_stBase()}/runs/${r.id}/report.html`)}, ${jsArg(`qava-run-${r.id}.html`)})">Evidence report</button>` : ''}
        ${r.kind === 'test' && r.status === 'PASSED' ? `<button class="st-btn ghost" onclick="stGo('guide', ${r.test_id})">Training guide</button>` : ''}</div></div>
    ${r.is_fixture_environment ? '<div class="st-msg show info">This run used the local fixture application. It proves the product mechanics, not compatibility with a customer system.</div>' : ''}
    ${rca.title ? `<div class="st-card" style="border-left:3px solid ${r.status === 'NOT_VERIFIED' ? 'var(--amber)' : 'var(--danger)'}"><h3>Why: ${esc(rca.title)} <span class="st-muted">Failure analysis · ${rca.generated_by === 'rules' ? 'evidence rules' : 'AI'} · confidence ${Math.round((rca.confidence || 0) * 100)}%</span></h3>
      <p style="font-size:13px;margin:0 0 6px">${esc(rca.explanation)}</p><p style="font-size:13px;margin:0"><b>What to do:</b> ${esc(rca.recommendation)}</p>
      ${rca.history && rca.history.note ? `<p class="st-muted" style="margin:6px 0 0">${esc(rca.history.note)}</p>` : ''}${rca.mutating_step ? '<p class="st-muted" style="margin:6px 0 0">The failed step changes business data, so it was not retried. Check the application for a partial transaction before running again.</p>' : ''}
      ${(rca.healing_proposals || []).length ? `<p style="margin:6px 0 0"><a href="#" onclick="stGo('objects');return false">Review ${rca.healing_proposals.length} healing suggestion${rca.healing_proposals.length > 1 ? 's' : ''}</a></p>` : ''}</div>` : ''}
    ${r.kind === 'suite' ? `<div class="st-card"><h3>Tests in this run</h3><table class="ib-table-dense"><tr><th>Run</th><th>Test</th><th>Browser</th><th>Result</th><th>Detail</th></tr>${(r.children || []).map((c) => `<tr class="clickable" onclick="stGo('runs', ${c.id})"><td>#${c.id}</td><td>${esc(c.test_name)}</td><td class="st-muted">${esc(c.browser)}</td><td>${stChip(c.status)}</td><td class="st-muted">${esc(c.verdict_reason)}</td></tr>`).join('')}</table></div>`
      : `<div class="st-card"><h3>Steps</h3>${steps.length ? `<div class="st-timeline">${steps.map((s) => `<div class="st-timeline-item ${esc(s.status)}">
        <div class="st-timeline-rail"><span class="st-timeline-dot"></span></div>
        <div class="st-timeline-body">
          <div class="st-timeline-head"><span class="st-mono st-timeline-n">${esc(s.path)}</span><span class="st-timeline-desc">${esc(s.description)}</span>${s.mutating ? ' <span class="fb2-badge commit">changes data</span>' : ''}${s.is_assertion ? ' <span class="fb2-badge check">check</span>' : ''}${s.iteration ? `<span class="st-muted">${esc(s.iteration)}</span>` : ''}
            <span class="st-timeline-spacer"></span>${stChip(s.status)}${s.duration_ms ? `<span class="st-muted">${(s.duration_ms / 1000).toFixed(1)} s</span>` : ''}</div>
          ${s.message || s.expected || s.actual || s.winning_index ? `<div class="st-timeline-detail">${s.message ? esc(s.message) : ''}${s.expected ? `<div class="st-muted">Expected: ${esc(s.expected)}</div>` : ''}${s.actual && s.action !== 'navigate' ? `<div class="st-muted">Actual: ${esc(s.actual)}</div>` : ''}${s.winning_index ? `<div class="st-muted" style="color:var(--amber)">Found with fallback locator #${s.winning_index + 1}</div>` : ''}</div>` : ''}
          ${s.screenshot ? `<img class="st-thumb" data-ev="${r.id}|${esc(s.screenshot)}" alt="Screenshot of step ${esc(s.path)}">` : ''}
        </div></div>`).join('')}</div>`
        : `<div class="st-muted">${ST_ACTIVE.has(r.status) ? 'Waiting for the runner…' : 'No steps were recorded.'}</div>`}</div>
      <details class="st-card"><summary style="cursor:pointer;font-size:13px">Runner log (${(r.logs || []).length})</summary><pre class="st-mono" style="white-space:pre-wrap;margin:8px 0 0">${(r.logs || []).map((l) => `${new Date(l.created_at * 1000).toLocaleTimeString()}  ${esc(l.message)}`).join('\n')}</pre></details>`}`;
  stHydrateImages(_stEl('st-body'));
  stStopPolls();
  if (ST_ACTIVE.has(r.status)) st.poll = setInterval(() => { if (st.area === 'runs' && st.runId === id) stRunDetail(id); }, 2500);
}
async function stRunCancel(id) { try { await stJson(`${_stBase()}/runs/${id}/cancel`, { method: 'POST' }); stRunDetail(id); } catch (e) { stMsg(e.message, 'bad'); } }
async function stRerun(id) { try { const r = await stJson(`${_stBase()}/runs/${id}/rerun`, { method: 'POST' }); stGo('runs', r.run.id); } catch (e) { stMsg(e.message, 'bad'); } }

// ── Training guide ──────────────────────────────────────────────────────────
async function stGuide(testId) {
  const g = await stJson(`${_stBase()}/tests/${testId}/guide`);
  _stEl('st-body').innerHTML = `<div class="st-row" style="margin-bottom:10px"><button class="st-btn ghost" onclick="stGo('builder', ${testId})">← Back to test</button><button class="st-btn ghost" onclick="window.print()">Print</button></div>
    <div class="st-card"><h1 class="st-h1">${esc(g.test.name)} <span class="st-muted st-mono">${esc(g.test.test_key)}</span></h1>
    <p class="st-sub">${esc(g.test.description || '')} ${g.run ? `Step-by-step guide built from the screenshots of run #${g.run.id} (${stTime(g.run.finished_at)}).` : ''}</p>
    ${g.steps.length ? g.steps.map((s) => `<div class="st-guide-step"><div><b style="font-size:13px">Step ${s.n}</b><p style="font-size:14px;margin:4px 0">${esc(s.title)}</p>${s.detail ? `<p class="st-muted">Shows: ${esc(s.detail)}</p>` : ''}</div>
      <div>${s.screenshot ? `<img data-ev="${g.run.id}|${esc(s.screenshot)}" alt="Step ${s.n}">` : '<span class="st-muted">No screenshot for this step</span>'}</div></div>`).join('')
      : `<div class="st-empty"><b>No guide yet</b>${esc(g.note || '')}</div>`}</div>`;
  stHydrateImages(_stEl('st-body'));
}

// ── Reports & Analytics ─────────────────────────────────────────────────────
async function stReports() {
  const days = st.repDays || 30;
  const [r, loc] = await Promise.all([stJson(`${_stBase()}/reports?days=${days}`), stJson(`${_stBase()}/locator-report`)]);
  const sc = r.status_counts; const tot = r.total_runs || 0;
  const causes = Object.entries(r.failure_causes).sort((a, b) => b[1] - a[1]);
  const maxC = Math.max(1, ...causes.map((c) => c[1]));
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Reports &amp; Analytics</h1><p class="st-sub">Results, trends, flaky tests, failure causes and locator health from recorded runs. ${r.fixture_runs ? `${r.fixture_runs} of ${tot} runs in this period used the fixture application.` : ''}</p></div>
      <select style="width:auto" onchange="st.repDays=Number(this.value);stReports()">${[7, 30, 90, 365].map((d) => `<option value="${d}" ${d === days ? 'selected' : ''}>Last ${d} days</option>`).join('')}</select></div>
    <div class="st-grid st-g4"><div class="st-kpi"><b>${tot}</b><span>Test runs</span></div><div class="st-kpi"><b>${tot ? Math.round(100 * sc.PASSED / tot) : 0}%</b><span>Passed (verified)</span></div>
      <div class="st-kpi"><b>${sc.NOT_VERIFIED}</b><span>Not verified (no checks)</span></div><div class="st-kpi"><b>${r.avg_duration_s == null ? '—' : r.avg_duration_s + ' s'}</b><span>Average duration</span></div></div>
    <div class="st-grid st-g2" style="margin-top:14px"><div class="st-card"><h3>Result mix</h3>${stDonut(sc)}</div>
      <div class="st-card"><h3>Failure causes</h3>${causes.length ? causes.map(([k, v]) => `<div style="margin:6px 0"><div class="st-row" style="justify-content:space-between;font-size:13px"><span>${esc(k)}</span><span class="st-muted">${v}</span></div><div class="st-bar"><i style="width:${100 * v / maxC}%;background:var(--danger)"></i></div></div>`).join('') : '<div class="st-muted">No failures in this period.</div>'}</div></div>
    <div class="st-card"><h3>Tests <span class="st-muted">lowest pass rate first · flip rate = how often the result changes between runs</span></h3>${r.per_test.length ? `<div class="st-scroll"><table class="st-table"><tr><th>Test</th><th>Runs</th><th>Pass rate</th><th>Failed</th><th>Not verified</th><th>Blocked</th><th>Flip rate</th><th>Last</th></tr>
      ${r.per_test.map((t) => `<tr class="click" onclick="stGo('builder', ${t.test_id})"><td>${esc(t.test_key || '')} ${esc(t.name || '')}${t.flip_rate >= 0.4 && t.runs >= 4 ? ' <span class="st-chip warn">flaky</span>' : ''}</td><td>${t.runs}</td><td><div class="st-row"><div class="st-bar" style="width:80px"><i style="width:${t.pass_rate * 100}%"></i></div>${Math.round(t.pass_rate * 100)}%</div></td>
        <td>${t.failed}</td><td>${t.not_verified}</td><td>${t.blocked}</td><td>${Math.round(t.flip_rate * 100)}%</td><td>${stChip(t.last)}</td></tr>`).join('')}</table></div>` : '<div class="st-muted">No runs in this period.</div>'}</div>
    <div class="st-grid st-g2"><div class="st-card"><h3>By application</h3>${Object.keys(r.by_application).length ? `<table class="st-table"><tr><th>Application</th>${Object.keys(ST_COLORS).map((k) => `<th>${esc(ST_STATUS_TEXT[k])}</th>`).join('')}</tr>${Object.entries(r.by_application).map(([a, c]) => `<tr><td>${esc((st.meta.adapters.find((x) => x.key === a) || {}).name || a)}</td>${Object.keys(ST_COLORS).map((k) => `<td>${c[k] || 0}</td>`).join('')}</tr>`).join('')}</table>` : '<div class="st-muted">—</div>'}</div>
      <div class="st-card"><h3>Impact analysis</h3><p class="st-muted">Which tests and suites are affected if these objects change (directly, or through components that use them)?</p>
        <select id="im-obj" multiple size="5">${loc.objects.map((o) => `<option value="${o.object_id}">${esc(o.page ? o.page + ' › ' : '')}${esc(o.name)}</option>`).join('')}</select>
        <button class="st-btn" style="margin-top:8px" onclick="stImpact()">Analyse impact</button><div id="im-out"></div></div></div>
    <div class="st-card"><h3>Locator health <span class="st-muted">Locator Intelligence</span></h3>${loc.objects.length ? `<div class="st-scroll"><table class="st-table"><tr><th>Object</th><th>Page</th><th>Health</th><th>Why</th><th>Used by</th></tr>${loc.objects.slice(0, 50).map((o) => `<tr><td>${esc(o.name)}</td><td class="st-muted">${esc(o.page)}</td><td>${stChip(o.level)}</td><td class="st-muted">${esc(o.reasons.join('; '))}</td><td>${o.used_by}</td></tr>`).join('')}</table></div>` : '<div class="st-muted">No objects.</div>'}</div>`;
}
async function stImpact() {
  const ids = [...(_stEl('im-obj').selectedOptions || [])].map((o) => Number(o.value));
  if (!ids.length) return;
  const r = await stJson(`${_stBase()}/impact`, { json: { object_ids: ids } });
  _stEl('im-out').innerHTML = `<div style="margin-top:10px">${r.impacted_tests.length ? r.impacted_tests.map((t) => `<div class="st-rec-item"><b>${esc(t.test_key)} ${esc(t.name)}</b> ${stChip(t.state)}<div class="st-muted">${esc(t.reasons.join('; '))}</div></div>`).join('') : '<div class="st-muted">No tests use these objects.</div>'}
    ${r.impacted_suites.length ? `<p class="st-muted">Suites: ${r.impacted_suites.map((s) => esc(s.name) + ' (' + s.impacted_tests + ')').join(', ')}</p>` : ''}</div>`;
}

// ── Environments ────────────────────────────────────────────────────────────
async function stEnvironments() {
  const w = await stJson(`${_stBase()}/workers`);
  await stLoadEnvs();
  const can = stCan('manage_automation_environments');
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Environments</h1><p class="st-sub">The applications QAVA records and runs against, how it signs in, and which runner executes. Credentials are encrypted and only used by the runner; customers who cannot share credentials run a QAVA agent inside their network and keep them there.</p></div>
      ${can ? '<button class="st-btn dark" onclick="stEnvEdit()">Register environment</button>' : ''}</div>
    ${st.envs.length ? `<div class="st-grid st-g2">${st.envs.map((e) => `<div class="st-card"><div class="st-row" style="justify-content:space-between"><h3 style="margin:0">${esc(e.name)} <span class="st-chip">${esc(e.tier)}</span>${e.is_fixture ? ' <span class="st-chip fixture">Fixture app</span>' : ''}</h3>${stChip(e.status)}</div>
      <p class="st-muted" style="margin:6px 0">${esc(e.adapter.name)} ${stChip(e.adapter.status)}</p>
      <table class="st-table"><tr><td class="st-muted">URL</td><td class="st-mono">${esc(e.base_url)}</td></tr><tr><td class="st-muted">Approved hosts</td><td class="st-mono">${esc(e.allowed_hosts.join(', '))}</td></tr>
        <tr><td class="st-muted">Sign-in</td><td>${esc({ form_login: 'Sign-in form', none: 'No sign-in', sso_oidc: 'SSO (OIDC)', manual_session: 'Manual session' }[e.auth_type] || e.auth_type)} · ${e.credential_username ? esc(e.credential_username) : 'no user'} · ${e.credential_mode === 'agent_local' ? 'credentials stay on the agent' : e.has_password ? 'password stored (encrypted)' : 'no password'}</td></tr>
        <tr><td class="st-muted">Runner</td><td>${e.runner_provider === 'agent' ? 'Customer-hosted agent' : 'QAVA runner'}</td></tr>
        <tr><td class="st-muted">Last check</td><td>${e.last_check && e.last_check.checked_at ? `${esc(e.last_check.kind)} · ${stAgo(e.last_check.checked_at)}${e.last_check.http_status ? ' · HTTP ' + e.last_check.http_status : ''}${e.last_check.note ? `<div class="st-muted">${esc(e.last_check.note)}</div>` : ''}` : '—'}${e.last_run ? `<div>Last run: ${stChip(e.last_run.status)}</div>` : ''}</td></tr></table>
      <div class="st-row" style="margin-top:10px">${can ? `<button class="st-btn" onclick="stEnvCheck(${e.id})">Check reachability</button>` : ''}${stCan('run_automation') ? `<button class="st-btn" onclick="stEnvSignIn(${e.id})">Run sign-in check</button>` : ''}
        ${can ? `<button class="st-btn ghost" onclick="stEnvEdit(${e.id})">Edit</button><button class="st-btn ghost danger" onclick="stEnvDelete(${e.id})">Remove</button>` : ''}</div></div>`).join('')}</div>`
      : '<div class="st-empty"><b>No environments</b>Register the DEV or TEST instance you want to record and run against.</div>'}
    <div class="st-card"><h3>Runners</h3><p class="st-muted">QAVA runners pick up runs for environments that use the QAVA runner. Customer agents run inside the customer's network, pull only their project's runs, and report results back.</p>
      ${w.workers.length ? `<table class="st-table"><tr><th>Name</th><th>Kind</th><th>Status</th><th>Last seen</th><th></th></tr>${w.workers.map((x) => `<tr><td>${esc(x.name)}</td><td>${esc(x.kind === 'local' ? 'QAVA runner' : x.kind === 'agent' ? 'Customer agent' : 'Cloud runner')}</td><td><span class="st-dot ${x.online ? 'on' : ''}"></span> ${esc(x.online ? x.status : 'offline')}</td><td class="st-muted">${stAgo(x.last_seen_at)}</td><td>${can && x.project_id ? `<button class="st-btn sm ghost danger" onclick="stWorkerRevoke(${x.id})">Revoke</button>` : ''}</td></tr>`).join('')}</table>` : '<div class="st-muted">No runner has connected yet.</div>'}
      ${can ? '<button class="st-btn" style="margin-top:10px" onclick="stWorkerAdd()">Register a customer agent</button>' : ''}</div>
    <div class="st-card"><h3>Application support</h3><p class="st-muted">What QAVA can honestly claim for each application today.</p><table class="st-table"><tr><th>Application</th><th>Status</th><th>Capabilities</th></tr>${st.meta.adapters.map((a) => `<tr><td><b>${esc(a.name)}</b><div class="st-muted">${esc(a.summary)}</div></td><td>${stChip(a.status)}</td><td>${Object.entries(a.capabilities).map(([k, v]) => `<div class="st-muted">${esc(k.replace(/_/g, ' '))}: ${stChip(v)}</div>`).join('')}</td></tr>`).join('')}</table></div>`;
}
function stEnvEdit(id) {
  const e = id ? st.envs.find((x) => x.id === id) : { name: '', application_type: 'oracle_fusion', tier: 'TEST', base_url: '', tenant: '', allowed_hosts: [], auth_type: 'form_login', credential_mode: 'stored', credential_username: '', runner_provider: 'local', login_profile: {} };
  const lp = e.login_profile || {};
  const cand = (k) => (lp[k] && lp[k].candidates && lp[k].candidates[0]) ? `${lp[k].candidates[0].strategy}=${lp[k].candidates[0].value}` : '';
  stModal(`<h3>${id ? 'Edit environment' : 'Register environment'}</h3>
    <div class="st-grid st-g2"><div class="st-field"><label>Name</label><input id="en-name" type="text" value="${esc(e.name)}" placeholder="e.g. Fusion TEST pod"></div>
      <div class="st-field"><label>Application</label><select id="en-app">${st.meta.adapters.map((a) => `<option value="${a.key}" ${a.key === e.application_type ? 'selected' : ''}>${esc(a.name)} — ${esc(ST_STATUS_TEXT[a.status])}</option>`).join('')}</select></div></div>
    <div class="st-grid st-g2"><div class="st-field"><label>URL</label><input id="en-url" type="url" value="${esc(e.base_url)}" placeholder="https://your-pod.fa.ocs.oraclecloud.com"></div>
      <div class="st-field"><label>Tier</label><select id="en-tier">${['DEV', 'TEST', 'UAT', 'SANDBOX', 'PROD'].map((t) => `<option ${t === e.tier ? 'selected' : ''}>${t}</option>`).join('')}</select><div class="st-help">Recording and runs are refused on PROD.</div></div></div>
    <div class="st-grid st-g2"><div class="st-field"><label>Tenant / instance (optional)</label><input id="en-tenant" type="text" value="${esc(e.tenant)}"></div>
      <div class="st-field"><label>Other approved hosts (comma separated)</label><input id="en-hosts" type="text" value="${esc(e.allowed_hosts.slice(1).join(', '))}" placeholder="e.g. login.your-idp.com"><div class="st-help">The browser may only navigate to these hosts plus the URL's own host.</div></div></div>
    <div class="st-grid st-g2"><div class="st-field"><label>Sign-in</label><select id="en-auth">${[['form_login', 'Sign-in form (test user)'], ['sso_oidc', 'SSO / OIDC via sign-in page'], ['none', 'No sign-in'], ['manual_session', 'Manual session (recording only)']].map(([k, l]) => `<option value="${k}" ${k === e.auth_type ? 'selected' : ''}>${l}</option>`).join('')}</select><div class="st-help">MFA is never bypassed. Use dedicated non-MFA test users on DEV/TEST if the owner allows.</div></div>
      <div class="st-field"><label>Runner</label><select id="en-runner"><option value="local" ${e.runner_provider === 'local' ? 'selected' : ''}>QAVA runner</option><option value="agent" ${e.runner_provider === 'agent' ? 'selected' : ''}>Customer-hosted agent</option></select></div></div>
    <div class="st-grid st-g2"><div class="st-field"><label>Test user</label><input id="en-user" type="text" value="${esc(e.credential_username)}" autocomplete="off"></div>
      <div class="st-field"><label>Password ${id && e.has_password ? '(stored — leave blank to keep)' : ''}</label><input id="en-pw" type="password" autocomplete="new-password"></div></div>
    <div class="st-field"><label class="st-row" style="font-size:13px"><input type="checkbox" id="en-agentcred" ${e.credential_mode === 'agent_local' ? 'checked' : ''}> Keep the password on the customer agent only (QAVA never stores or sends it)</label></div>
    <details><summary class="st-muted" style="cursor:pointer">Sign-in page fields (optional, overrides the application default)</summary>
      <div class="st-grid st-g3" style="margin-top:8px">${[['username', 'User field'], ['password', 'Password field'], ['submit', 'Sign-in button']].map(([k, l]) => `<div class="st-field"><label>${l}</label><input id="en-lp-${k}" type="text" value="${esc(cand(k))}" placeholder="label=User ID"></div>`).join('')}</div>
      <div class="st-field"><label>Sign-in page path</label><input id="en-lp-start" type="text" value="${esc(lp.start_path || '')}" placeholder="e.g. /fscmUI/faces/FuseWelcome"></div><p class="st-help">Format: strategy=value, e.g. label=User ID, role=button:Sign In, attribute=id=userid.</p></details>
    <div class="st-row" style="margin-top:10px"><button class="st-btn primary" onclick="stEnvSave(${id || 0})">Save</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function stEnvSave(id) {
  const lp = {};
  ['username', 'password', 'submit'].forEach((k) => { const v = _stEl('en-lp-' + k).value.trim(); if (v) { const i = v.indexOf('='); lp[k] = { candidates: [{ strategy: v.slice(0, i), value: v.slice(i + 1) }] }; } });
  if (_stEl('en-lp-start').value.trim()) lp.start_path = _stEl('en-lp-start').value.trim();
  const pw = _stEl('en-pw').value;
  const body = { name: _stEl('en-name').value.trim(), application_type: _stEl('en-app').value, tier: _stEl('en-tier').value, base_url: _stEl('en-url').value.trim(), tenant: _stEl('en-tenant').value,
    allowed_hosts: _stEl('en-hosts').value.split(',').map((x) => x.trim()).filter(Boolean), auth_type: _stEl('en-auth').value, runner_provider: _stEl('en-runner').value,
    credential_username: _stEl('en-user').value.trim(), credential_mode: _stEl('en-agentcred').checked ? 'agent_local' : 'stored', login_profile: lp };
  if (pw || !id) body.password = _stEl('en-agentcred').checked ? '' : pw;
  try { const r = await stJson(`${_stBase()}/environments${id ? '/' + id : ''}`, { method: id ? 'PUT' : 'POST', json: body }); st.envId = r.id; stCloseModal(); stEnvironments(); stMsg('Environment saved. Run a sign-in check to confirm the test user works.', 'ok'); }
  catch (e) { alert(e.message); }
}
async function stEnvCheck(id) { stMsg('Checking…', 'info'); try { const r = await stJson(`${_stBase()}/environments/${id}/check`, { method: 'POST' }); await stEnvironments(); stMsg(`${ST_STATUS_TEXT[r.status]}${r.check.http_status ? ' (HTTP ' + r.check.http_status + ')' : ''}. This only proves the URL answers; the sign-in check proves a browser can sign in.`, r.status === 'REACHABLE' ? 'ok' : 'bad'); } catch (e) { stMsg(e.message, 'bad'); } }
async function stEnvSignIn(id) { try { const r = await stJson(`${_stBase()}/environments/${id}/sign-in-check`, { method: 'POST' }); stGo('runs', r.run.id); } catch (e) { stMsg(e.message, 'bad'); } }
async function stEnvDelete(id) { if (!confirm('Remove this environment? Its stored password is deleted. Past runs are kept.')) return; await stJson(`${_stBase()}/environments/${id}`, { method: 'DELETE' }); st.envId = null; stEnvironments(); }
function stWorkerAdd() {
  stModal(`<h3>Register a customer agent</h3><p class="st-sub">The agent runs inside the customer's network, pulls this project's runs over HTTPS and reports results. Credentials can stay on the agent.</p>
    <div class="st-field"><label>Agent name</label><input id="wa-name" type="text" placeholder="e.g. acme-dc1-agent"></div>
    <div class="st-field"><label>Environments it may run</label>${st.envs.filter((e) => e.runner_provider === 'agent').map((e) => `<label class="st-row" style="font-size:13px"><input type="checkbox" class="wa-env" value="${e.id}" checked> ${esc(e.name)} · ${esc(e.tier)}</label>`).join('')
      || '<div class="st-help">No environment uses the customer-hosted agent yet. Edit an environment and set Runner to "Customer-hosted agent".</div>'}
      <div class="st-help">Leave all unticked to let it run every customer-agent environment of this project.</div></div>
    <div class="st-row"><button class="st-btn primary" onclick="stWorkerAddGo()">Register</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div><div id="wa-out"></div>`);
}
async function stWorkerAddGo() {
  try {
    const envIds = [...document.querySelectorAll('.wa-env:checked')].map((x) => Number(x.value));
    const r = await stJson(`${_stBase()}/workers`, { json: { name: _stEl('wa-name').value.trim() || 'agent', kind: 'agent', environment_ids: envIds } });
    const local = st.envs.filter((e) => e.runner_provider === 'agent' && e.credential_mode === 'agent_local' && (!envIds.length || envIds.includes(e.id)));
    _stEl('wa-out').innerHTML = `<div class="st-msg show info" style="margin-top:10px">${esc(r.note)}</div><div class="st-field"><label>Token (shown once)</label><input type="text" readonly value="${esc(r.token)}" onclick="this.select()"></div>
      <p class="st-muted">On the agent machine (full guide: docs/architecture/automation-studio/13-customer-agent-guide.md):</p><pre class="st-mono" style="background:#f6f6f9;padding:8px;white-space:pre-wrap">pip install -r requirements-worker.txt\npython -m playwright install chromium\nset QAVA_URL=${esc(location.origin)}\nset QAVA_AGENT_TOKEN=&lt;token&gt;\n${local.map((e) => `set QAVA_ENV_PASSWORD_${e.id}=&lt;password for ${esc(e.credential_username || 'the test user')} on ${esc(e.name)}&gt;\n`).join('')}python -m core.automation_studio.agent_cli</pre>`;
  } catch (e) { alert(e.message); }
}
async function stWorkerRevoke(id) { if (!confirm('Revoke this agent? It stops receiving runs immediately.')) return; await stJson(`${_stBase()}/workers/${id}`, { method: 'DELETE' }); stEnvironments(); }

// ── Settings & Governance ───────────────────────────────────────────────────
async function stGovernance() {
  const g = await stJson(`${_stBase()}/governance`);
  const perms = Object.keys(g.permission_matrix.viewer);
  const isOwner = g.can_manage_members;
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Settings &amp; Governance</h1><p class="st-sub">Who can do what, the rules QAVA enforces, the audit trail, evidence retention and the recorder extension.</p></div></div>
    <div class="st-grid st-g2"><div class="st-card"><h3>Project access</h3><p class="st-muted">Only the owner and explicit members can see this project's tests, objects, data, runs and evidence. Being in the same organisation is not enough.</p>
      <table class="st-table"><tr><th>User</th><th>Role</th><th></th></tr><tr><td>${esc(g.owner.email || '#' + g.owner.id)}</td><td>Owner</td><td></td></tr>
      ${g.members.map((m) => `<tr><td>${esc(m.email || '#' + m.user_id)}</td><td>Member <span class="st-muted">(account role: ${esc(m.account_role || '')})</span></td><td>${isOwner ? `<button class="st-btn sm ghost danger" onclick="stMemberRemove(${m.user_id})">Remove</button>` : ''}</td></tr>`).join('')}</table>
      ${isOwner ? `<div class="st-row" style="margin-top:10px"><input id="mb-email" type="text" placeholder="colleague@company.com" style="max-width:260px"><button class="st-btn" onclick="stMemberAdd()">Add member</button></div>` : ''}</div>
    <div class="st-card"><h3>Permissions by role</h3><p class="st-muted">Your role: <b>${esc(g.your_role)}</b></p><table class="st-table"><tr><th>Role</th>${perms.map((p) => `<th>${esc(p.replace('_automation', '').replace(/_/g, ' '))}</th>`).join('')}</tr>
      ${Object.entries(g.permission_matrix).map(([r, ps]) => `<tr><td>${esc(r)}</td>${perms.map((p) => `<td>${ps[p] ? '✓' : ''}</td>`).join('')}</tr>`).join('')}</table></div></div>
    <div class="st-grid st-g2"><div class="st-card"><h3>Rules QAVA enforces</h3><ul style="margin:0;padding-left:18px;font-size:13px;line-height:1.8">${g.policies.map((p) => `<li>${esc(p)}</li>`).join('')}</ul></div>
      <div class="st-card"><h3>Evidence retention</h3><p style="font-size:13px">Screenshots of finished runs are kept for <b>${g.retention_days} days</b> (STUDIO_EVIDENCE_RETENTION_DAYS). Run results and step records are kept.</p>
        ${stCan('manage_automation_environments') ? '<button class="st-btn" onclick="stPurge()">Purge older evidence now</button>' : ''}
        <h3 style="margin-top:16px">QAVA Recorder extension</h3><ol style="font-size:13px;line-height:1.8;margin:0;padding-left:18px"><li>In Chrome or Edge open <span class="st-mono">chrome://extensions</span> (Edge: <span class="st-mono">edge://extensions</span>) and turn on Developer mode.</li>
          <li>Choose <b>Load unpacked</b> and select the <span class="st-mono">extension/qava-recorder</span> folder from the QAVA distribution.</li><li>For managed devices, IT can force-install it with the ExtensionInstallForcelist policy (see extension/qava-recorder/README.md).</li>
          <li>The extension asks for access only to the hosts of the environment you record, at the moment you start.</li></ol></div></div>
    <div class="st-card"><h3>Audit trail</h3>${g.audit.length ? `<div class="st-scroll"><table class="st-table"><tr><th>When</th><th>Event</th><th>User</th><th>Resource</th><th>Detail</th></tr>${g.audit.map((a) => `<tr><td class="st-muted">${esc(a.created_at ? new Date((typeof a.created_at === 'number' ? a.created_at * 1000 : a.created_at)).toLocaleString() : '')}</td><td>${esc(a.event)}</td><td class="st-muted">${esc(a.user_id)}</td><td class="st-mono">${esc(a.resource_id)}</td><td class="st-muted">${esc(typeof a.metadata === 'string' ? a.metadata : JSON.stringify(a.metadata || {}))}</td></tr>`).join('')}</table></div>` : '<div class="st-muted">No audit events yet.</div>'}</div>`;
}
async function stMemberAdd() { try { await stJson(`${_stBase()}/members`, { json: { email: _stEl('mb-email').value.trim() } }); stGovernance(); } catch (e) { stMsg(e.message, 'bad'); } }
async function stMemberRemove(uid) { if (!confirm('Remove this member? Their running tests are stopped at the next step.')) return; await stJson(`${_stBase()}/members/${uid}`, { method: 'DELETE' }); stGovernance(); }
async function stPurge() { if (!confirm('Delete screenshots older than the retention period?')) return; const r = await stJson(`${_stBase()}/retention/purge`, { method: 'POST' }); stMsg(`${r.files_removed} files removed`, 'ok'); }
