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
// Navigation groups (index ranges into ST_AREAS) and a small icon set used by
// headers, KPI tiles and empty states. One place, so every screen matches.
const ST_GROUPS = [['Plan', 0, 1], ['Build', 2, 7], ['Run', 8, 10], ['Configure', 11, 12]];
const ST_I = {
  search: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',
  bell: '<path d="M18 8a6 6 0 10-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 01-3.4 0"/>',
  chevrons: '<path d="M15 18l-6-6 6-6"/>',
  play: '<polygon points="7 4 20 12 7 20 7 4"/>', check: '<path d="M20 6L9 17l-5-5"/>', alert: '<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z"/>',
  tests: '<path d="M4 4h16v16H4z"/><path d="M8 9h8M8 13h8M8 17h5"/>', suites: '<path d="M3 7h18M3 12h18M3 17h12"/>',
  comp: '<path d="M12 2l9 5v10l-9 5-9-5V7z"/><path d="M12 12l9-5M12 12v10M12 12L3 7"/>', obj: '<circle cx="12" cy="12" r="3"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>',
  env: '<rect x="2" y="4" width="20" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>', data: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/>',
  heal: '<path d="M20.8 4.6a5.5 5.5 0 00-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 00-7.8 7.8l1 1.1L12 21l7.8-7.5 1-1.1a5.5 5.5 0 000-7.8z"/>',
  doc: '<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h5"/>', rec: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3.5"/>',
  undo: '<path d="M9 14L4 9l5-5"/><path d="M4 9h11a5 5 0 010 10h-3"/>', redo: '<path d="M15 14l5-5-5-5"/><path d="M20 9H9a5 5 0 000 10h3"/>', grid: '<path d="M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>', clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>', runner: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M7 20h10M9 9l2 2-2 2M13 13h3"/>',
};
function stSvg(name, extra) { return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" ${extra || ''}>${ST_I[name] || ''}</svg>`; }
function stEmpty(title, text, action, icon) {
  return `<div class="st-empty"><div class="st-empty-ic">${stSvg(icon || 'grid')}</div><b>${esc(title)}</b>${text ? `<div>${text}</div>` : ''}${action || ''}</div>`;
}
const ST_SKELETON = '<div class="st-skel" aria-busy="true"><span class="st-sr">Loading…</span><i class="h"></i><i class="t"></i><div class="row4"><i class="k"></i><i class="k"></i><i class="k"></i><i class="k"></i></div><i class="b"></i></div>';
const ST_STATUS_TEXT = {
  PASSED: 'Passed', FAILED: 'Failed', NOT_VERIFIED: 'Not verified', BLOCKED: 'Blocked', CANCELLED: 'Cancelled',
  RUNNING: 'Running', QUEUED: 'Queued', NOT_RUN: 'Not run', SKIPPED: 'Skipped', DONE: 'Done', DRAFT: 'Draft',
  IN_REVIEW: 'In review', APPROVED: 'Approved', RETIRED: 'Retired', NEEDS_REVIEW: 'Needs review', REJECTED: 'Rejected',
  HUMAN_AUTHORED: 'Human authored', PROPOSED: 'Proposed', ACCEPTED: 'Accepted', IMPLEMENTED_TESTED: 'Implemented & tested',
  AWAITING_LIVE_VALIDATION: 'Awaiting live validation', SEPARATE_RUNTIME: 'Needs separate runtime', NOT_SUPPORTED: 'Not supported',
  NOT_CHECKED: 'Not checked', REACHABLE: 'Reachable', UNREACHABLE: 'Unreachable', STABLE: 'Stable', WATCH: 'Watch',
  FRAGILE: 'Fragile', BROKEN: 'Broken', WAITING_FOR_EXTENSION: 'Waiting for extension', RECORDING: 'Recording',
  FINISHED: 'Saved', DISCARDED: 'Discarded', REVOKED: 'Revoked', PAUSED: 'Paused',
  STARTING: 'Starting', ONLINE: 'Online', BUSY: 'Busy', OFFLINE: 'Offline', ERROR: 'Error', ACTIVE: 'Active', DEACTIVATED: 'Deactivated',
};
// Usable for a new recording or run: active and never PROD (the server enforces both too).
function stUsableEnvs() { return st.envs.filter((e) => e.enabled !== false && e.tier !== 'PROD'); }
const ST_ACTIVE = new Set(['QUEUED', 'RUNNING']);
const ST_ICON = {
  navigate: ['↗', '#2563eb'], click: ['⊙', '#334155'], double_click: ['⊙', '#334155'], fill: ['✎', '#0f766e'],
  clear: ['⌫', '#0f766e'], select: ['▾', '#0f766e'], check: ['☑', '#0f766e'], uncheck: ['☐', '#0f766e'],
  press_key: ['⌨', '#475569'], hover: ['◌', '#475569'], upload_file: ['⇪', '#475569'], sign_in: ['🔑', '#7c3aed'],
  wait_visible: ['⏱', '#64748b'], wait_hidden: ['⏱', '#64748b'], wait_idle: ['⏱', '#64748b'], wait_seconds: ['⏱', '#64748b'],
  screenshot: ['▣', '#64748b'], set_variable: ['x', '#9333ea'], extract_text: ['⇲', '#9333ea'],
  assert_visible: ['✓', '#15803d'], assert_hidden: ['✓', '#15803d'], assert_text: ['✓', '#15803d'], assert_value: ['✓', '#15803d'],
  assert_enabled: ['✓', '#15803d'], assert_url: ['✓', '#15803d'], assert_count: ['✓', '#15803d'], assert_variable: ['✓', '#15803d'],
  wait_for_window: ['⧉', '#0369a1'], switch_window: ['⧉', '#0369a1'], close_window: ['⧉', '#0369a1'],
  api_request: ['⇄', '#b45309'], assert_response: ['✓', '#b45309'], extract_response: ['⇲', '#b45309'],
  right_click: ['⊙', '#334155'], scroll: ['↕', '#475569'], scroll_into_view: ['↕', '#475569'], drag_drop: ['⇢', '#475569'],
  download: ['⇩', '#475569'], handle_dialog: ['💬', '#7c3aed'],
};

const st = {
  projects: [], pid: null, status: 'loading', loadError: '', envs: [], envId: null, area: 'overview', meta: null, poll: null, imgs: {},
  ed: null, runId: null, recSession: null, recPoll: null, repoKind: 'test', dataTab: 'datasets', objTab: 'objects',
  // Navigation (docs/architecture/navigation/08): rec = the open record view
  // ({area, id}) or null on a list; route = this screen's URL sub-path; trail =
  // the screens the user came through to reach the open record (session only);
  // repo = Test Repository and Components filters, kept separately per kind.
  rec: null, recLabel: '', route: '', trail: [], navSeq: 0, returnRec: null, shown: false,
  repo: { test: { q: '', state: '', folder: '', sort: 'updated' }, component: { q: '', state: '', folder: '', sort: 'updated' } },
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
// Every Studio API path carries the project id, and the server types it as an
// integer. Never build a URL without a real one: "null", "undefined" or "NaN"
// in the path is what made every module fail with "Input should be a valid
// integer" when the project list was empty, failed to load, or was still loading.
function stValidPid(v) { const n = Number(v); return Number.isInteger(n) && n > 0 ? n : null; }
function _stBase() {
  const pid = stValidPid(st.pid);
  if (!pid) throw new Error('No project is selected. Choose a project to continue.');
  return `/api/studio/projects/${pid}`;
}
async function stJson(url, opts) {
  const o = Object.assign({}, opts || {});
  if (o.json !== undefined) { o.method = o.method || 'POST'; o.body = JSON.stringify(o.json); delete o.json; }
  const res = await _apiFetch(url, o);
  let body = null;
  try { body = await res.json(); } catch (e) { /* not JSON */ }
  if (!res.ok) {
    let d = body && (body.detail || body.error);
    if (Array.isArray(d)) d = d.map((x) => x.msg || JSON.stringify(x)).join('; ');
    const err = new Error(d || `Request failed (${res.status})`);
    err.status = res.status; err.body = body;
    throw err;
  }
  return body;
}
function stMsg(text, tone) {
  // A toast in the corner: success and info fade out, errors stay until closed.
  const el = _stEl('st-msg');
  if (!el) return;
  el.className = `st-msg ${text ? 'show' : ''} ${tone || 'info'}`;
  el.setAttribute('role', tone === 'bad' ? 'alert' : 'status');
  el.textContent = text || '';
  if (text) {
    const x = document.createElement('button');
    x.className = 'st-msg-x'; x.type = 'button'; x.setAttribute('aria-label', 'Dismiss'); x.textContent = '×';
    x.onclick = () => stMsg('');
    el.appendChild(x);
  }
  if (text && tone !== 'bad') setTimeout(() => { if (el.firstChild && el.firstChild.nodeValue === text) stMsg(''); }, tone === 'ok' ? 5000 : 9000);
}
// Every "are you sure" in the Studio is the portal's own dialog (ui-kit.js),
// never the browser's native one.
function stAsk(message, confirmLabel) { return uiConfirm(message, { title: 'Please confirm', confirmLabel: confirmLabel || 'Confirm', danger: true }); }
// What this user may do in the SELECTED project (owner, member role, platform
// role), as the server reports it for that project on /overview and
// /governance. Never taken from /api/studio/meta, which only knows the account
// role. Unknown (not loaded yet, or the request failed) means "no": the server
// enforces every action anyway, this only decides which controls are offered.
function stCan(p) { return !!(st.perm && st.perm[p]); }
function stSetPerms(src) { if (src && src.permissions && typeof src.permissions === 'object') { st.perm = src.permissions; st.role = src.your_role || st.role || ''; } }
async function stLoadPerms() {
  st.perm = null; st.role = '';
  if (!stValidPid(st.pid)) return;
  try { stSetPerms(await stJson(`${_stBase()}/overview`)); } catch (e) { st.perm = null; }
}
function stModal(html) {
  stCloseModal();
  const d = document.createElement('div');
  d.className = 'st-modal-back'; d.id = 'st-modal';
  d.innerHTML = `<div class="st-modal" role="dialog" aria-modal="true"><button type="button" class="st-modal-x" aria-label="Close" onclick="stCloseModal()">×</button>${html}</div>`;
  const h = d.querySelector('h3'); if (h) { h.id = 'st-modal-title'; d.firstElementChild.setAttribute('aria-labelledby', 'st-modal-title'); }
  d.addEventListener('mousedown', (e) => { if (e.target === d) stCloseModal(); });
  d.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); stCloseModal(); } });
  st.modalOpener = document.activeElement;
  document.body.appendChild(d);
  st.modalRelease = window.F2UI && window.F2UI.trapFocus ? window.F2UI.trapFocus(d.firstElementChild) : null;
  const f = d.querySelector('.st-modal input:not([type=checkbox]):not([readonly]),.st-modal select,.st-modal textarea') || d.querySelector('.st-modal button:not(.st-modal-x)');
  if (f) f.focus();
}
function stCloseModal() {
  const m = _stEl('st-modal'); if (!m) return;
  m.remove();
  if (st.modalRelease) { st.modalRelease(); st.modalRelease = null; }
  if (st.modalOpener && document.body.contains(st.modalOpener)) { try { st.modalOpener.focus(); } catch (e) { /* ignore */ } }
}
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
    const shot = img.closest('.st-pick-shot');
    if (shot) { try { await img.decode(); } catch (e) { /* shown anyway */ } stPickReveal(shot); }
    img.onclick = () => { const lb = document.createElement('div'); lb.className = 'st-lightbox'; lb.innerHTML = `<img src="${img.src}" alt="">`; lb.onclick = () => lb.remove(); document.body.appendChild(lb); };
  }
}
function stStopPolls() { if (st.poll) { clearInterval(st.poll); st.poll = null; } }

// ── shell ──────────────────────────────────────────────────────────────────
async function stInit(area, arg) {
  const root = _stEl('page-automation-studio');
  if (!root) return;
  if (!_stEl('st-body')) {
    let collapsed = false; try { collapsed = localStorage.getItem('st.rail') === 'collapsed'; } catch (e) { /* storage blocked */ }
    const rail = ST_GROUPS.map(([g, a, b]) => `<div class="st-rail-group">${esc(g)}</div>${ST_AREAS.slice(a, b + 1).map(([k, label, svg]) =>
      `<a data-area="${k}" href="#" onclick="stRail(${jsArg(k)});return false" title="${esc(label)}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${svg}</svg><span>${esc(label)}</span><em class="st-rail-badge" data-badge="${k}" hidden></em></a>`).join('')}`).join('');
    root.innerHTML = `<div class="st-shell${collapsed ? ' collapsed' : ''}" id="st-shell"><nav class="st-rail" aria-label="Automation Studio">
      <div class="st-rail-top"><a class="st-rail-brand" href="#" onclick="navigateTo('projects'); pdInit();return false" title="QAVA home">
        <img src="/marketing/oracle-ai-site/assets/qava-logo-white.svg" alt="Qava by InfoBeans" /></a>
        <button type="button" class="st-rail-collapse" onclick="stToggleRail()" aria-label="Collapse menu" title="Collapse or expand the menu">${stSvg('chevrons')}</button></div>
      <div class="st-rail-title">Automation Studio</div>
      ${rail}
      <div class="st-rail-foot"><a href="#" onclick="navigateTo('projects'); pdInit();return false" title="All QAVA modules"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z"/></svg><span>All QAVA modules</span></a></div>
      </nav><div class="st-main"><header class="st-context">
        ${stCrumbsHtml('overview')}
        <span class="st-spacer"></span>
        <span class="st-ctx"><label for="st-project">Project</label><select id="st-project" aria-label="Project" title="Project" onchange="stSetProject(this.value)"></select></span>
        <span class="st-ctx"><label for="st-env">Environment</label><select id="st-env" aria-label="Environment" title="Environment" onchange="stSetEnv(this.value)"></select></span>
        <span id="st-env-badge"></span>
        <button type="button" class="st-runner" id="st-runner" onclick="stGo('environments')"></button>
        <button type="button" class="st-iconbtn" onclick="if(typeof productCommandOpen==='function')productCommandOpen()" title="Search pages and actions (Ctrl+K)" aria-label="Search pages and actions">${stSvg('search')}</button>
        <button type="button" class="st-iconbtn" id="st-bell" onclick="stGo('overview', 'attention')" title="Needs attention" aria-label="Needs attention" style="position:relative">${stSvg('bell')}<em class="st-rail-badge hot" data-badge="attention" hidden style="position:absolute;top:-5px;right:-5px;font-style:normal;font-size:10px;padding:1px 5px;border-radius:99px;background:var(--st-primary);color:#fff"></em></button>
        <button type="button" class="st-btn primary" onclick="stGo('record')"><span class="st-rec"></span>Record</button>
        <button type="button" class="st-avatar" id="st-avatar" onclick="stUserMenu()" aria-haspopup="menu" aria-label="Account">?</button>
      </header><div class="st-body"><div id="st-msg" class="st-msg" role="status"></div><div id="st-body"></div></div></div></div>`;
    stUserChip();
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { const m = _stEl('st-usermenu'); if (m) m.remove(); } });
  }
  // The rail is clickable before the project list arrives: until a project is
  // resolved, stGo shows this state instead of calling the API (see stValidPid).
  if (!stValidPid(st.pid)) st.status = 'loading';
  if (area) st.area = area;
  try {
    if (!st.meta) st.meta = await stJson('/api/studio/meta');
    const list = await stJson('/api/copilot/projects');
    // Ids are compared with === below and sent as a path integer: normalise once.
    st.projects = (Array.isArray(list) ? list : []).map((p) => Object.assign({}, p, { id: stValidPid(p.id) })).filter((p) => p.id);
  } catch (e) { stNoProject('error', e.message); return; }
  if (!st.projects.length) { stNoProject('empty'); return; }
  // One project context for the whole portal: follow the topbar's project when
  // it names one this user can see, else the Studio's last choice, else the first.
  const top = stValidPid((_stEl('product-project-context') || {}).value);
  if (top && st.projects.some((p) => p.id === top)) st.pid = top;
  if (!st.projects.some((p) => p.id === st.pid)) {
    let saved = null; try { saved = stValidPid(localStorage.getItem('st.pid')); } catch (e) { /* storage blocked */ }
    st.pid = st.projects.some((p) => p.id === saved) ? saved : st.projects[0].id;
  }
  st.status = 'ready'; st.loadError = '';
  stSyncTopbarProject();
  const ps = _stEl('st-project'); ps.disabled = false;
  ps.innerHTML = st.projects.map((p) => `<option value="${p.id}" ${p.id === st.pid ? 'selected' : ''}>${esc(p.name)}</option>`).join('');
  await Promise.all([stLoadEnvs(), stLoadPerms()]);
  // st.area is the area asked for, or the one the user clicked while this loaded.
  // Coming back to Studio from another page re-shows the screen that was open
  // (including an open record), without adding a history entry or a trail hop.
  const a = st.area || 'overview';
  const o = st.initOpts || { replay: true }; st.initOpts = null;
  return stGo(a, st.area === area && arg !== undefined ? arg : (st.rec && st.rec.area === a ? st.rec.id : undefined), o);
}
// No usable project: the list is empty (no ownership or membership) or could
// not be loaded. Clear any id left from an earlier account so nothing is sent
// for a project this user cannot see, and show why instead of an API error.
function stNoProject(status, message) {
  st.status = status; st.loadError = message || ''; st.pid = null; st.envs = []; st.envId = null; st.ed = null;
  stStopPolls();
  const ps = _stEl('st-project'); if (ps) { ps.innerHTML = '<option value="">No project</option>'; ps.disabled = true; }
  const es = _stEl('st-env'); if (es) es.innerHTML = '<option value="">No environment yet</option>';
  stEnvBadge();
  const r = _stEl('st-runner'); if (r) r.textContent = '';
  const body = _stEl('st-body'); if (body) body.innerHTML = stNoProjectHtml();
}
function stNoProjectHtml() {
  if (st.status === 'error') return stEmpty('Automation Studio could not load', esc(st.loadError || 'The project list could not be loaded.'), '<button class="st-btn" onclick="stInit()">Try again</button>', 'alert');
  return stEmpty('No projects yet', 'Create a project in QAVA first, or ask a project owner to add you as a member.', '<button class="st-btn" onclick="navigateTo(\'projects\');pdInit()">Go to Projects</button>', 'grid');
}
async function stLoadEnvs() {
  if (!stValidPid(st.pid)) { st.envs = []; st.envId = null; stEnvBadge(); return; }
  try { st.envs = (await stJson(`${_stBase()}/environments`)).environments; } catch (e) { st.envs = []; }
  if (!st.envs.some((e) => e.id === st.envId)) { const first = stUsableEnvs()[0] || st.envs[0]; st.envId = first ? first.id : null; }
  _stEl('st-env').innerHTML = st.envs.length ? st.envs.map((e) => `<option value="${e.id}" ${e.id === st.envId ? 'selected' : ''}>${esc(e.name)} · ${esc(e.tier)}${e.enabled === false ? ' (deactivated)' : ''}</option>`).join('')
    : '<option value="">No environment yet</option>';
  stEnvBadge();
}
function stEnv() { return st.envs.find((e) => e.id === st.envId) || null; }
function stEnvBadge() {
  const e = stEnv();
  const b = _stEl('st-env-badge');
  if (!e) { b.innerHTML = ''; b.title = ''; return; }
  const short = { AWAITING_LIVE_VALIDATION: 'Live check pending', SEPARATE_RUNTIME: 'Separate runtime', NOT_SUPPORTED: 'Not supported' }[e.adapter.status];
  b.title = `${e.adapter.name}: ${ST_STATUS_TEXT[e.adapter.status] || e.adapter.status}${e.is_fixture ? '. This environment is the local fixture application, not a customer system.' : ''}`;
  b.innerHTML = `${short ? `<span class="st-chip ${esc(e.adapter.status)}">${esc(short)}</span>` : ''}${e.is_fixture ? '<span class="st-chip fixture">Fixture</span>' : ''}`;
}
function stSyncTopbarProject() {
  // Keep the portal's own project switcher in step (no change event: that one navigates).
  const sel = _stEl('product-project-context');
  if (sel && [...sel.options].some((o) => o.value === String(st.pid))) sel.value = String(st.pid);
}
async function stSetProject(v) {
  const pid = stValidPid(v);
  if (!pid || (st.projects.length && !st.projects.some((p) => p.id === pid))) return;
  if (pid !== st.pid && !await stConfirmLeave()) { const ps = _stEl('st-project'); if (ps) ps.value = String(st.pid); return; }
  // A record belongs to one project: switching closes it and shows that area's
  // list for the new project, replacing the record's address (never a foreign record).
  const wasRecord = !!st.rec;
  const list = stParentArea();
  st.pid = pid; st.status = 'ready'; st.envId = null; st.ed = null; st.trail = []; st.returnRec = null;
  try { localStorage.setItem('st.pid', String(st.pid)); } catch (e) { /* ignore */ }
  stSyncTopbarProject();
  await Promise.all([stLoadEnvs(), stLoadPerms()]); stGo(wasRecord || st.area === 'builder' ? list : st.area, undefined, { replace: wasRecord, replay: true });
}
function stSetEnv(v) { st.envId = Number(v) || null; stEnvBadge(); }
function stToggleRail() {
  const s = _stEl('st-shell'); if (!s) return;
  s.classList.toggle('collapsed');
  try { localStorage.setItem('st.rail', s.classList.contains('collapsed') ? 'collapsed' : 'open'); } catch (e) { /* ignore */ }
}
function stUserChip() {
  const name = ((_stEl('sidebar-user-name') || {}).textContent || '').trim();
  const a = _stEl('st-avatar'); if (!a) return;
  const ini = name && name !== '—' ? name.split(/[\s._@-]+/).filter(Boolean).slice(0, 2).map((x) => x[0].toUpperCase()).join('') : '?';
  a.textContent = ini || '?';
}
function stUserMenu() {
  const old = _stEl('st-usermenu'); if (old) { old.remove(); return; }
  const name = ((_stEl('sidebar-user-name') || {}).textContent || '').trim();
  const email = ((_stEl('sidebar-user-email') || {}).textContent || '').trim();
  const role = st.perm ? (st.perm.manage_automation_environments ? 'Can manage environments' : st.perm.author_automation ? 'Can author and run tests' : 'Read only') : '';
  const m = document.createElement('div');
  m.className = 'st-menu'; m.id = 'st-usermenu'; m.setAttribute('role', 'menu');
  m.innerHTML = `<div class="st-menu-head"><b>${esc(name && name !== '—' ? name : 'Signed in')}</b><span>${esc(email && email !== '—' ? email : '')}</span>${role ? `<div class="st-muted" style="margin-top:4px">${esc(role)}</div>` : ''}</div>
    <button role="menuitem" onclick="_stEl('st-usermenu').remove();stGo('governance')">Settings &amp; governance</button>
    <button role="menuitem" onclick="_stEl('st-usermenu').remove();if(typeof productCommandOpen==='function')productCommandOpen()">Go to another QAVA page…</button>
    <button role="menuitem" onclick="_stEl('st-usermenu').remove();navigateTo('projects');pdInit()">QAVA home</button>
    ${typeof authAccountOpen === 'function' ? '<button role="menuitem" onclick="_stEl(\'st-usermenu\').remove();authAccountOpen()">Change password…</button>' : ''}
    ${typeof authLogoutAll === 'function' ? '<button role="menuitem" onclick="_stEl(\'st-usermenu\').remove();authLogoutAll()">Log out of all devices</button>' : ''}
    ${typeof authLogout === 'function' ? '<button role="menuitem" onclick="authLogout()">Sign out</button>' : ''}`;
  _stEl('st-shell').querySelector('.st-main').appendChild(m);
  m.querySelector('button').focus();
  setTimeout(() => document.addEventListener('mousedown', function off(e) { if (!m.contains(e.target) && e.target.id !== 'st-avatar') { m.remove(); } document.removeEventListener('mousedown', off); }), 0);
}
const ST_AREA_LABEL = Object.fromEntries(ST_AREAS.map(([k, l]) => [k, l]));
// Context-bar breadcrumb via the shared QavaUI.renderBreadcrumb (ui-kit.js).
// The breadcrumb is the structural hierarchy: "Automation Studio / area", and
// for an open record "Automation Studio / its list / the record" (the list
// segment is a link). The current segment keeps id="st-crumb". How the user
// actually got here is the separate "Back to ..." control (stBackHtml).
function stCrumbsHtml(area, recLabel) {
  const label = area === 'guide' ? 'Training guide' : (ST_AREA_LABEL[area] || 'Overview');
  const segs = [{ label: 'Automation Studio', onclick: `stGo(${jsArg('overview')});return false` }];
  if (recLabel && st.rec) {
    const parent = stParentArea();
    segs.push({ label: ST_AREA_LABEL[parent], onclick: `stGo(${jsArg(parent)});return false` });
    if (area === 'guide') segs.push({ label: recLabel, onclick: `stGo(${jsArg('builder')}, ${Number(st.rec.id)});return false` });
    segs.push({ label: area === 'guide' ? label : recLabel, id: 'st-crumb' });
  } else segs.push({ label, id: 'st-crumb' });
  return QavaUI.renderBreadcrumb(segs, { className: 'st-crumbs' + (segs.length > 2 ? ' st-crumbs-rec' : ''), id: 'st-crumbs', ariaLabel: 'Breadcrumb' });
}

// ── navigation: routes, trail, back control, unsaved changes ────────────────
// One rule set for the whole Studio (docs/architecture/navigation/08):
//   - the URL holds the place: /app/automation-studio/<area>[/<integer id>];
//     filters, search text and tabs stay in module state, never in the URL;
//   - opening a record pushes a history entry and remembers the screen it was
//     opened from (st.trail); a rail click is a top-level switch and clears it;
//   - a record view shows one labelled "Back to <where you came from>" control;
//   - every way out of a Flow Builder with unsaved edits asks first (uiConfirm).
// The portal router (portal.js) writes the address; Studio only reports its
// sub-path through stRoutePath().
function stTargetRec(area, arg) {
  const id = stValidPid(arg);
  if (area === 'builder') { const t = id || (st.ed && st.ed.test ? st.ed.test.id : null); return t ? { area, id: t } : null; }
  if (area === 'runs' || area === 'guide') return id ? { area, id } : null;
  return null;
}
function stIsRecordView() { return !!st.rec; }
// The list a record belongs to (its URL parent and its breadcrumb parent).
function stParentArea() {
  if (!st.rec) return st.area === 'builder' ? 'tests' : st.area;
  if (st.rec.area === 'runs') return 'runs';
  return st.recKind === 'component' ? 'components' : 'tests';
}
function stRoutePath() { return st.route || ''; }
function stComputeRoute() {
  const r = st.rec;
  if (r && r.area === 'runs') return `runs/${r.id}`;
  if (r && r.area === 'guide') return `tests/${r.id}/training-guide`;
  if (r && r.area === 'builder') return `${st.recKind === 'component' ? 'components' : 'tests'}/${r.id}`;
  return st.area === 'overview' ? '' : st.area;
}
function stSyncRoute(replace) {
  st.route = stComputeRoute();
  if (typeof _currentPage !== 'undefined' && _currentPage !== 'automation-studio') return;
  if (typeof _syncUrl === 'function') _syncUrl(replace ? { replace: true } : undefined);
  if (typeof _pdUpdateGlobalBackBar === 'function') _pdUpdateGlobalBackBar('automation-studio');
}
function stParseRoute(rest) {
  const [a, b, c, d] = rest || [];
  const isId = (v) => /^[1-9][0-9]{0,14}$/.test(String(v));
  if (!a) return { area: 'overview' };
  if (a === 'tests' || a === 'components') {
    if (b === undefined) return { area: a };
    if (!isId(b)) return { area: a, bad: true };
    if (a === 'tests' && c === 'training-guide' && d === undefined) return { area: 'guide', arg: Number(b) };
    return { area: 'builder', arg: Number(b), bad: c !== undefined, list: a };
  }
  if (a === 'runs') {
    if (b === undefined) return { area: 'runs' };
    return isId(b) ? { area: 'runs', arg: Number(b), bad: c !== undefined } : { area: 'runs', bad: true };
  }
  if (ST_AREA_LABEL[a]) return { area: a, bad: b !== undefined };
  return { area: 'overview', bad: true };
}
// Called by the portal router for /app/automation-studio/... (load, reload,
// Back, Forward). Never adds a history entry; a bad path is corrected in place.
function stRouteApply(rest, o) {
  const r = stParseRoute(rest);
  if (o && o.isPopstate) {
    stCloseModal();   // a modal never owns a history entry: Back closes it and navigates
    const top = st.trail[st.trail.length - 1];
    if (top && !top.page && top.area === r.area && (top.id || null) === (r.arg || null)) st.trail.pop();
  }
  const opts = { replay: true, replace: true, list: r.list };
  if (_stEl('st-body') && st.status === 'ready' && stValidPid(st.pid)) return stGo(r.area, r.arg, opts);
  st.initOpts = opts;
  return stInit(r.area, r.arg);
}
// Entry from another portal page (hand-offs such as Business Process Coverage →
// Test Discovery). origin = { page, label }: for a record it becomes the bottom
// of the trail ("Back to <label>"); for a list the portal's own Back bar covers it.
function stOpen(area, arg, origin) {
  const rec = !!stValidPid(arg) && (area === 'builder' || area === 'runs' || area === 'guide');
  const seed = origin && origin.page ? [{ page: String(origin.page), label: String(origin.label || 'the previous page') }] : [];
  const opts = rec ? { seed } : { rail: true };
  if (typeof _currentPage !== 'undefined' && _currentPage !== 'automation-studio') {
    if (origin && origin.page && typeof _pdForceStackPush !== 'undefined') _pdForceStackPush = true;
    // navigateTo adds the one history entry for this hop; Studio then corrects
    // its address in place instead of adding a second one.
    opts.replace = true;
    st.area = area; st.initOpts = opts;
    navigateTo('automation-studio');
    return stInit(area, arg);
  }
  return stGo(area, arg, opts);
}
// Open the Test Repository already searched for a test id or name.
function stOpenRepositorySearch(q, origin) {
  st.repo.test = { q: String(q || ''), state: '', folder: '', sort: st.repo.test.sort || 'updated' };
  return stOpen('tests', undefined, origin);
}
function stHasUnsavedChanges() { return st.area === 'builder' && !!(st.ed && st.ed.dirty); }
// Resolves true when it is fine to leave (nothing unsaved, or the user chose
// "Leave", which discards the edits). One dialog at a time.
function stConfirmLeave() {
  if (!stHasUnsavedChanges()) return Promise.resolve(true);
  if (st.leaveAsk) return st.leaveAsk;
  const key = st.ed.test.test_key;
  st.leaveAsk = uiConfirm({ title: 'Leave without saving?', message: `You have unsaved changes in ${key}. Leave without saving?`, confirmLabel: 'Leave', cancelLabel: 'Stay', danger: true })
    .then((ok) => { st.leaveAsk = null; if (ok && st.ed) st.ed.dirty = false; return !!ok; });
  return st.leaveAsk;
}
// Reload, tab close and leaving the site cannot show an in-page dialog: the
// browser's own prompt is the only thing available there.
window.addEventListener('beforeunload', (e) => { if (stHasUnsavedChanges()) { e.preventDefault(); e.returnValue = ''; } });

// The screen being left, as a trail entry. seq is the history entry it lives in.
function stHere() {
  return { area: st.area, id: st.rec ? st.rec.id : null, label: st.rec ? (st.recLabel || ST_AREA_LABEL[st.area] || 'the previous screen') : (ST_AREA_LABEL[st.area] || 'Overview'),
    seq: typeof _routeSeqNow === 'function' ? _routeSeqNow() : null };
}
function stBackTarget() {
  const top = st.trail[st.trail.length - 1];
  if (top) return { label: top.area === 'runs' && !top.id && !top.page ? '← All runs' : `← Back to ${top.label}`, entry: top };
  const r = st.rec;
  if (r && r.area === 'runs') return { label: '← All runs', area: 'runs' };
  if (r && r.area === 'guide') return { label: `← Back to ${st.recLabel || 'test'}`, area: 'builder', id: r.id };
  const list = stParentArea();
  return { label: `← Back to ${ST_AREA_LABEL[list]}`, area: list };
}
// The one back control of a record view. Its label always names where it goes.
function stBackHtml() {
  return `<button type="button" class="st-btn ghost st-back" id="st-back" onclick="stBack()">${esc(stBackTarget().label)}</button>`;
}
async function stBack() {
  if (!await stConfirmLeave()) return;
  const t = stBackTarget();
  if (!t.entry) return stGo(t.area, t.id, { back: true });
  if (t.entry.page) {
    st.trail.pop();
    navigateTo(t.entry.page);
    const init = typeof _PAGE_INIT_FN !== 'undefined' ? _PAGE_INIT_FN[t.entry.page] : null;
    if (init && typeof window[init] === 'function') window[init]();
    return;
  }
  // Origin directly beneath this history entry: use the browser's own Back so
  // the history stack and the trail stay in step (Forward returns to the record).
  const cur = typeof _routeSeqNow === 'function' ? _routeSeqNow() : null;
  if (t.entry.seq != null && cur != null && t.entry.seq === cur - 1) { history.back(); return; }
  st.trail.pop();
  return stGo(t.entry.area, t.entry.id, { back: true });
}
// A rail click is a top-level switch: it leaves no back trail behind.
function stRail(area) { return stGo(area, undefined, { rail: true }); }
function stRailHighlight(navArea) {
  document.querySelectorAll('.st-rail a[data-area]').forEach((a) => { const on = a.dataset.area === navArea; a.classList.toggle('active', on); if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
}
// After returning to a list, the row of the record you came from is scrolled
// into view and briefly marked (the list may have been re-fetched and reordered).
function stHighlightReturn() {
  const id = st.returnRec; st.returnRec = null;
  if (!id) return;
  const row = _stEl('st-body') && _stEl('st-body').querySelector(`[data-rec="${Number(id)}"]`);
  if (!row) return;
  row.classList.add('st-row-return');
  try { row.scrollIntoView({ block: 'center' }); } catch (e) { /* older browsers */ }
  setTimeout(() => row.classList.remove('st-row-return'), 4000);
}
async function stRunnerStatus() {
  if (!stValidPid(st.pid)) return;
  try {
    const p = await stJson(`${_stBase()}/pulse`);
    const r = _stEl('st-runner');
    r.innerHTML = `<span class="st-dot ${p.active_runs ? 'run' : p.runners_online ? 'on' : ''}"></span><span>${p.active_runs ? `${p.active_runs} running` : p.runners_online ? `${p.runners_online} runner${p.runners_online > 1 ? 's' : ''} online` : 'No runner online'}</span>`;
    r.title = p.runners_online ? `Runners online: ${p.runner_names.join(', ')}${p.queued ? ` · ${p.queued} queued` : ''}` : 'Queued runs wait until a runner starts (python -m core.automation_studio.worker) or a customer agent connects.';
    const set = (k, n, hot) => document.querySelectorAll(`[data-badge="${k}"]`).forEach((b) => { b.hidden = !n; b.textContent = n > 99 ? '99+' : String(n || ''); b.classList.toggle('hot', !!hot); });
    set('runs', p.active_runs + p.queued, p.active_runs > 0);
    set('objects', p.open_healing, false);
    set('attention', p.attention, true);
    const bell = _stEl('st-bell'); if (bell) bell.title = p.attention ? `${p.attention} item${p.attention === 1 ? '' : 's'} need attention` : 'Nothing needs attention';
  } catch (e) { const r = _stEl('st-runner'); if (r) r.textContent = ''; }
}
// opts: rail (rail click: clears the trail), back (the back control: no new
// trail hop), replay (the router replaying a URL: no trail hop, address
// corrected in place), replace (replace this history entry), seed (trail to
// start from, used by stOpen), list ('tests' | 'components' hint for a record
// that turns out not to exist).
function stGo(area, arg, opts) {
  opts = opts || {};
  const target = stTargetRec(area, arg);
  const same = !!(st.rec && target && st.rec.area === target.area && st.rec.id === target.id);
  if (stHasUnsavedChanges() && !same) return stConfirmLeave().then((ok) => (ok ? stGoNow(area, arg, opts, target, same) : false));
  return stGoNow(area, arg, opts, target, same);
}
function stGoNow(area, arg, opts, target, same) {
  if (opts.seed) st.trail = opts.seed.slice();
  else if (opts.rail) st.trail = [];
  else if (!opts.back && !opts.replay) {
    if (!target) st.trail = [];
    else if (!same && st.shown) { st.trail.push(stHere()); if (st.trail.length > 30) st.trail.shift(); }
  }
  if (st.rec && !target) st.returnRec = st.rec.id;   // back on a list: mark the row we came from
  if (st.area === 'builder' && area !== 'builder') fbUnmountCanvas();
  stStopPolls(); if (area !== 'record' && st.recPoll) { clearInterval(st.recPoll); st.recPoll = null; }
  st.area = area; st.rec = target; st.shown = true; stMsg('');
  if (!target) { st.recLabel = ''; st.recKind = null; if (area === 'runs') st.runId = null; }
  else if (!same) { st.recLabel = ''; st.recKind = opts.list === 'components' ? 'component' : null; }
  // A test's training guide belongs to its list; until the record is loaded
  // (and its kind known) no rail item is marked rather than a guessed one.
  stRailHighlight(area === 'guide' ? null : area);
  const crumbs = _stEl('st-crumbs'); if (crumbs) crumbs.outerHTML = stCrumbsHtml(area);
  const body = _stEl('st-body');
  body.innerHTML = ST_SKELETON;
  window.scrollTo(0, 0);
  // Still loading: keep the skeleton, stInit opens st.area when the project is
  // known. No project at all: say so, rather than sending a request that fails.
  if (!stValidPid(st.pid)) { if (st.status !== 'loading') body.innerHTML = stNoProjectHtml(); return false; }
  stRunnerStatus();
  const fn = {
    overview: stOverview, discovery: stDiscovery, record: stRecord, builder: stBuilder, tests: () => stRepository('test'),
    components: () => stRepository('component'), objects: stObjects, data: stData, suites: stSuites, runs: stRuns,
    reports: stReports, environments: stEnvironments, governance: stGovernance, guide: stGuide,
  }[area] || stOverview;
  const seq = ++st.navSeq;
  const replace = !!(opts.replace || opts.replay);
  // A list has its address as soon as it is chosen; a record gets its address
  // once it has loaded (its kind decides tests/<id> or components/<id>).
  if (!target) stSyncRoute(replace);
  return Promise.resolve(fn(target ? target.id : arg)).then(() => {
    if (seq !== st.navSeq) return true;
    if (target) {
      const c = _stEl('st-crumbs'); if (c) c.outerHTML = stCrumbsHtml(area, st.recLabel);
      if (area === 'guide') stRailHighlight(stParentArea());
      stSyncRoute(replace);
    } else stHighlightReturn();
    return true;
  }).catch((e) => {
    if (seq !== st.navSeq) return false;
    if (target && [403, 404, 422].includes(e.status)) {
      // The record is gone, belongs to another project, or is not visible to
      // this user: show its list (address replaced), never an empty record shell.
      const what = target.area === 'runs' ? 'run' : 'test';
      const list = target.area === 'runs' ? 'runs' : (opts.list || stParentArea());
      st.rec = null; if (target.area === 'builder') st.ed = null;
      st.trail = [];
      return Promise.resolve(stGoNow(list, undefined, { replay: true, replace: true }, null, false)).then(() => { stMsg(`That ${what} is not available in this project.`, 'info'); return false; });
    }
    body.innerHTML = stEmpty('Something went wrong', esc(e.message), `<button class="st-btn" onclick="stGo(${jsArg(area)}${target ? `, ${Number(target.id)}` : ''})">Try again</button>`, 'alert');
    return false;
  });
}

// ── charts (inline SVG) ─────────────────────────────────────────────────────
const ST_COLORS = { PASSED: '#16a34a', FAILED: '#dc2626', NOT_VERIFIED: '#d97706', BLOCKED: '#ea580c', CANCELLED: '#9ca3af' };
function stStacked(days) {
  const keys = ['PASSED', 'FAILED', 'NOT_VERIFIED', 'BLOCKED', 'CANCELLED'];
  const max = Math.max(1, ...days.map((d) => keys.reduce((a, k) => a + (d[k] || 0), 0)));
  const total = days.reduce((a, d) => a + keys.reduce((b, k) => b + (d[k] || 0), 0), 0);
  const top = max <= 4 ? max : Math.ceil(max / 4) * 4;
  const w = 680, h = 190, L = 28, B = 22, T = 8, iw = w - L - 4, ih = h - B - T, bw = iw / days.length;
  const grid = [0, .5, 1].map((f) => { const y = T + ih - f * ih; return `<line x1="${L}" x2="${w - 4}" y1="${y}" y2="${y}" stroke="#eceef2"/><text x="${L - 6}" y="${y + 3}" font-size="10" text-anchor="end" fill="#8a8e99">${Math.round(f * top)}</text>`; }).join('');
  const bars = days.map((d, i) => {
    let y = T + ih; const parts = [];
    const n = keys.reduce((a, k) => a + (d[k] || 0), 0);
    keys.forEach((k) => { const v = d[k] || 0; if (!v) return; const bh = (v / top) * ih; y -= bh; parts.push(`<rect x="${L + i * bw + bw * .18}" y="${y}" width="${bw * .64}" height="${Math.max(1, bh - 1)}" fill="${ST_COLORS[k]}" rx="2"><title>${esc(d.day)}: ${v} ${esc(ST_STATUS_TEXT[k])}</title></rect>`); });
    if (!n) parts.push(`<rect x="${L + i * bw + bw * .18}" y="${T + ih - 2}" width="${bw * .64}" height="2" fill="#e3e5ea" rx="1"><title>${esc(d.day)}: no runs</title></rect>`);
    const label = i % 2 === (days.length - 1) % 2 ? `<text x="${L + i * bw + bw / 2}" y="${h - 6}" font-size="10" text-anchor="middle" fill="#8a8e99">${esc(d.day.slice(5))}</text>` : '';
    return parts.join('') + label;
  }).join('');
  return `<svg class="st-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${total} test runs over the last ${days.length} days by result">${grid}${bars}</svg>
    <div class="st-legend">${keys.map((k) => `<span><i style="background:${ST_COLORS[k]}"></i>${esc(ST_STATUS_TEXT[k])}</span>`).join('')}</div>`;
}
function stLine(points, opts) {
  // points: [{label, value (0..1 or null), n}] — a pass-rate line over volume bars
  const w = 680, h = 190, L = 34, B = 22, T = 10, iw = w - L - 6, ih = h - B - T, step = iw / Math.max(1, points.length - 1);
  const maxN = Math.max(1, ...points.map((p) => p.n || 0));
  const grid = [0, .5, 1].map((f) => { const y = T + ih - f * ih; return `<line x1="${L}" x2="${w - 6}" y1="${y}" y2="${y}" stroke="#eceef2"/><text x="${L - 6}" y="${y + 3}" font-size="10" text-anchor="end" fill="#8a8e99">${Math.round(f * 100)}%</text>`; }).join('');
  const vols = points.map((p, i) => p.n ? `<rect x="${L + i * step - Math.min(10, step * .3)}" y="${T + ih - (p.n / maxN) * ih * .35}" width="${Math.min(20, step * .6)}" height="${(p.n / maxN) * ih * .35}" fill="#e6e9f0" rx="2"><title>${esc(p.label)}: ${p.n} run${p.n === 1 ? '' : 's'}</title></rect>` : '').join('');
  const pts = points.map((p, i) => p.value == null ? null : [L + i * step, T + ih - p.value * ih, p]).filter(Boolean);
  const path = pts.map((q, i) => `${i ? 'L' : 'M'}${q[0].toFixed(1)},${q[1].toFixed(1)}`).join(' ');
  const dots = pts.map((q) => `<circle cx="${q[0]}" cy="${q[1]}" r="3.5" fill="#fff" stroke="${(opts && opts.color) || '#16a34a'}" stroke-width="2"><title>${esc(q[2].label)}: ${Math.round(q[2].value * 100)}% passed of ${q[2].n}</title></circle>`).join('');
  const every = Math.max(1, Math.ceil(points.length / 8));
  const labels = points.map((p, i) => (points.length <= 8 || (points.length - 1 - i) % every === 0) ? `<text x="${L + i * step}" y="${h - 6}" font-size="10" text-anchor="middle" fill="#8a8e99">${esc(p.label)}</text>` : '').join('');
  return `<svg class="st-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc((opts && opts.aria) || 'Pass rate over time')}">${grid}${vols}<path d="${path}" fill="none" stroke="${(opts && opts.color) || '#16a34a'}" stroke-width="2.2" stroke-linejoin="round"/>${dots}${labels}</svg>`;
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
  return `<div class="st-row" style="gap:20px;flex-wrap:nowrap"><svg viewBox="0 0 140 140" width="132" height="132" role="img" aria-label="${passRate}% of ${total} finished runs passed">${segs}
    <text x="70" y="68" text-anchor="middle" font-size="22" font-weight="600" fill="#1f2129">${passRate}%</text><text x="70" y="86" text-anchor="middle" font-size="10" fill="#8a8e99">passed</text></svg>
    <div>${keys.filter((k) => mix[k]).map((k) => `<div style="margin:5px 0;font-size:13px;display:flex;gap:8px;align-items:center"><i style="width:10px;height:10px;border-radius:3px;background:${ST_COLORS[k]};display:inline-block"></i><b class="st-num" style="min-width:22px">${mix[k]}</b><span class="st-muted">${esc(ST_STATUS_TEXT[k])}</span></div>`).join('')}</div></div>`;
}
function stKpi(icon, label, value, foot, onclick, tone) {
  return `<div class="st-kpi${tone ? ' tone-' + tone : ''}" ${onclick ? `onclick="${onclick}" tabindex="0" role="button" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();this.click()}"` : ''}>
    <div class="st-kpi-label">${stSvg(icon)}${esc(label)}</div><b class="st-num">${value}</b><span class="st-kpi-foot">${foot}</span></div>`;
}
const ST_EVENT_TEXT = { CREATED: 'created', VERSION_SAVED: 'new version saved', MIGRATED: 'imported from an older format',
  APPROVE: 'approved', SUBMIT: 'submitted for review', REJECT: 'sent back to draft', RETIRE: 'retired', RESTORE: 'restored' };

// ── Overview ────────────────────────────────────────────────────────────────
async function stOverview(arg) {
  const o = await stJson(`${_stBase()}/overview`);
  stSetPerms(o);
  const c = o.counts;
  const project = st.projects.find((p) => p.id === st.pid);
  const mix = o.status_mix; const fin = Object.values(mix).reduce((a, b) => a + b, 0);
  const passRate = fin ? Math.round(100 * (mix.PASSED || 0) / fin) : null;
  const can = stCan('author_automation');
  // getting started: each step ticks itself off from real project state
  const steps = [['Register an environment', c.environments > 0, "stGo('environments')"], ['Record or build a test', c.tests > 0, "stGo('record')"],
    ['Approve a test with a verification', c.approved > 0, "stGo('tests')"], ['Run it and review the evidence', c.runs_14d > 0, "stGo('runs')"]];
  const showStart = steps.some((s) => !s[1]);
  const coverage = o.process_coverage.length ? Math.round(100 * o.process_coverage.reduce((a, p) => a + p.coverage, 0) / o.process_coverage.length) : null;
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">${esc(project ? project.name : '')} · Automation overview</h1>
      <p class="st-sub">Health of this project's automated tests, from real recorded runs. Results against the local fixture application are labelled and kept apart from customer evidence.</p></div>
      <div class="st-row"><button class="st-btn" onclick="stGo('discovery')">${stSvg('search')}Discover tests</button>${can ? `<button class="st-btn dark" onclick="stNewTest('test')">New test</button>` : ''}</div></div>
    ${showStart ? `<div class="st-card st-rec-card"><div class="st-card-head"><h3>Get started</h3><span class="st-muted">${steps.filter((s) => s[1]).length} of ${steps.length} done</span></div>
      <div class="st-steps-flow">${steps.map(([t, done, go], i) => `<div class="${done ? 'done' : steps.findIndex((s) => !s[1]) === i ? 'now' : ''}"><div><b><a href="#" onclick="${go};return false">${esc(t)}</a></b><span>${done ? 'Done' : steps.findIndex((s) => !s[1]) === i ? 'Next step' : 'To do'}</span></div></div>`).join('')}</div></div>` : ''}
    <div class="st-grid st-g6">
      ${stKpi('tests', 'Tests', c.tests, `${c.approved} approved · ${c.drafts} in progress`, "stGo('tests')")}
      ${stKpi('suites', 'Test suites', c.suites, `${c.environments} environment${c.environments === 1 ? '' : 's'}`, "stGo('suites')")}
      ${stKpi('activity', 'Runs · 14 days', c.runs_14d, `${o.running} running · ${o.queued} queued`, "stGo('runs')")}
      ${stKpi('check', 'Pass rate', passRate == null ? '—' : passRate + '%', fin ? `of ${fin} finished run${fin === 1 ? '' : 's'}` : 'No finished runs yet', "stGo('reports')", passRate == null ? '' : passRate >= 80 ? 'ok' : passRate >= 50 ? 'warn' : 'bad')}
      ${stKpi('comp', 'Components & objects', `${c.components} · ${c.objects}`, 'Reusable steps · elements', "stGo('objects')")}
      ${stKpi('alert', 'Needs attention', o.attention.length, o.attention.length ? 'Failures, waits and reviews' : 'Nothing waiting', "document.getElementById('st-attn').scrollIntoView({behavior:'smooth'})", o.attention.some((a) => a.severity === 'high') ? 'bad' : '')}
    </div>
    <div class="st-grid st-g21" style="margin-top:16px">
      <div class="st-card"><div class="st-card-head"><h3>Execution activity <span class="st-muted">test runs per day, last 14 days</span></h3><button class="st-btn sm ghost" onclick="stGo('reports')">Reports</button></div>${stStacked(o.trend)}</div>
      <div class="st-card"><h3>Result mix <span class="st-muted">last ${Math.min(200, fin)} runs</span></h3>${stDonut(mix)}</div>
    </div>
    <div class="st-grid st-g2" style="margin-top:16px">
      <div class="st-card" id="st-attn"><div class="st-card-head"><h3>Needs attention</h3><span class="st-muted">${o.attention.length} item${o.attention.length === 1 ? '' : 's'}</span></div>
        ${o.attention.length ? o.attention.slice(0, 8).map((a) => `<div class="st-rec-item st-sev-${esc(a.severity)}" tabindex="0" role="button" onclick="stGo(${jsArg(a.area)}${a.arg != null ? ', ' + jsArg(a.arg) : ''})" onkeydown="if(event.key==='Enter')this.click()"><b>${esc(a.title)}</b>${a.detail ? `<div class="st-muted">${esc(a.detail)}</div>` : ''}</div>`).join('')
          : stEmpty('All clear', 'No failed or blocked tests, no waiting runs and no healing suggestions.', '', 'check')}</div>
      <div class="st-card"><div class="st-card-head"><h3>Recent runs</h3><button class="st-btn sm ghost" onclick="stGo('runs')">Execution Centre</button></div>
        ${o.recent_runs.length ? `<table class="st-table"><tr><th>Run</th><th>What</th><th>Result</th><th>When</th></tr>
        ${o.recent_runs.map((r) => `<tr class="click ${r.status === 'FAILED' || r.status === 'BLOCKED' ? 'st-row-bad' : ''}" onclick="stGo('runs', ${r.id})"><td class="st-num">#${r.id}</td><td>${esc(r.kind === 'suite' ? 'Suite · ' + (r.suite_name || '') : (r.test_key || '') + ' ' + (r.test_name || ''))}
          ${r.is_fixture_environment ? ' <span class="st-chip fixture">Fixture</span>' : ''}</td><td>${stChip(r.status)}</td><td class="st-muted">${stAgo(r.created_at)}</td></tr>`).join('')}</table>`
        : stEmpty('No runs yet', 'Open a test and choose Run, or run a suite.', `<button class="st-btn" onclick="stGo('tests')">Open Test Repository</button>`, 'play')}</div>
    </div>
    <div class="st-grid st-g2" style="margin-top:16px">
      <div class="st-card"><div class="st-card-head"><h3>Automation coverage <span class="st-muted">discovered processes covered by tests</span></h3>${coverage != null ? `<b class="st-num">${coverage}%</b>` : ''}</div>
        ${o.process_coverage.length ? o.process_coverage.map((p) => `<div style="margin:8px 0"><div class="st-row" style="justify-content:space-between"><span style="font-size:13px">${esc(p.name)}</span><span class="st-muted">${Math.round(p.coverage * 100)}% · ${p.gaps} gap${p.gaps === 1 ? '' : 's'}</span></div><div class="st-bar"><i style="width:${Math.round(p.coverage * 100)}%"></i></div></div>`).join('')
          : stEmpty('No processes discovered yet', 'Add a functional document in Test Discovery (above) to see which steps have tests.', '', 'doc')}
        ${o.recommendations.length ? `<h3 style="margin-top:16px">Recommendations <span class="st-muted">Coverage and quality advisor</span></h3>${o.recommendations.map((r) => `<div class="st-rec-item st-sev-${esc(r.severity)}"><b>${esc(r.title)}</b><div class="st-muted">${esc(r.detail)}</div></div>`).join('')}` : ''}
      </div>
      <div class="st-card"><h3>Recent activity</h3>
        ${o.activity.length ? `<ul class="st-timeline">${o.activity.map((e) => { const t = ST_EVENT_TEXT[e.event] || e.event.toLowerCase().replace(/_/g, ' ');
          return `<li class="${e.event === 'APPROVE' ? 'ok' : e.event === 'REJECT' || e.event === 'RETIRE' ? 'bad' : e.event === 'CREATED' || e.event === 'MIGRATED' ? 'info' : ''}">
          <a href="#" onclick="stGo('builder', ${e.test_id});return false"><b>${esc(e.test_key)}</b> ${esc(e.test_name)}</a>
          <div class="st-muted">${esc(t.replace(/^./, (x) => x.toUpperCase()) + (e.detail.version ? ` · v${e.detail.version}` : '') + (e.detail.note ? ` · ${e.detail.note}` : ''))} · ${stAgo(e.created_at)}</div></li>`; }).join('')}</ul>`
          : stEmpty('No activity yet', 'Creating, editing and approving tests shows up here.', '', 'clock')}</div>
    </div>`;
  if (arg === 'attention') { const a = _stEl('st-attn'); if (a) a.scrollIntoView({ block: 'start' }); }
}

// ── Test Discovery ──────────────────────────────────────────────────────────
// Four tabs over one project's discovery data: documents and processes,
// requirements and rules, generated test cases, and coverage. Every item shows
// the document line it came from; AI output is labelled as AI; nothing here
// approves a test (saved test cases are drafts with placeholders).
const ST_DISC_TABS = [['docs', 'Documents & processes'], ['reqs', 'Requirements & rules'], ['cases', 'Test cases'], ['coverage', 'Coverage & traceability'], ['scenarios', 'Scenario library']];
const ST_REQ_KIND = { requirement: 'Requirement', business_rule: 'Business rule', validation: 'Validation', integration: 'Integration', report: 'Report', extension: 'Extension' };
const ST_TT = { positive: 'Positive', negative: 'Negative', boundary: 'Boundary', validation: 'Validation', exception: 'Exception', integration: 'Integration', end_to_end: 'End to end', regression: 'Regression' };
Object.assign(ST_STATUS_TEXT, { COVERED: 'Covered', PARTIAL: 'Partly covered', PLANNED: 'Planned (drafts only)', NOT_COVERED: 'Not covered', SAVED: 'In repository', VERIFIED: 'Verified', NOT_YET_VERIFIED: 'Not yet verified', FAILED_AFTER_CHANGE: 'Failed after change' });
function stRef(ref, srcNames) {
  if (!ref || !ref.line) return '<span class="st-muted">—</span>';
  const t = srcNames && srcNames[ref.source_id] ? `${srcNames[ref.source_id]} · ` : '';
  return `<div class="st-quote" title="${esc(t)}line ${ref.line}"><span class="st-muted">${esc(t)}L${ref.line}:</span> ${esc(ref.quote || '')}</div>`;
}
async function stDiscovery(arg) {
  if (arg && typeof arg === 'object' && arg.flow) return stProcessFlow(arg.flow);
  if (typeof arg === 'string' && ST_DISC_TABS.some(([k]) => k === arg)) st.discTab = arg;
  st.discTab = st.discTab || 'docs';
  const [src, pr, rq, tc, dl, ai] = await Promise.all([stJson(`${_stBase()}/sources`), stJson(`${_stBase()}/processes`), stJson(`${_stBase()}/requirements`),
    stJson(`${_stBase()}/test-cases`), stJson(`${_stBase()}/discoveries`), stJson(`${_stBase()}/ai/status`).catch(() => ({ available: false, reason: '' }))]);
  st.disc = { sources: src.sources, processes: pr.processes, reqs: rq.requirements, cases: tc.test_cases, latest: (dl.discoveries || [])[0] || null, ai,
    srcNames: Object.fromEntries(src.sources.map((s) => [s.id, s.title])) };
  const d = st.disc;
  const nUnclear = d.latest ? ((d.latest.summary || {}).unclear || []).length : 0;
  const counts = { docs: d.processes.length, reqs: d.reqs.length, cases: d.cases.filter((c) => c.status !== 'REJECTED').length, coverage: '', scenarios: '' };
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Test Discovery</h1><p class="st-sub">Understand functional documents (FDD, BRD, SOP, process maps, existing tests, release notes): business processes, requirements and rules, roles, integrations, reports and extensions, and what the documents leave unclear. Then build process flows and test cases, review them, and save approved ones to the Test Repository as drafts. Every item links to the line it came from; nothing is invented and nothing is approved for you.</p>
      ${src.sources.length ? `<div class="st-stat-strip"><span>Documents <b class="st-num">${src.sources.length}</b></span><span>Processes <b class="st-num">${d.processes.length}</b></span><span>Requirements <b class="st-num">${d.reqs.length}</b></span><span>Test cases <b class="st-num">${counts.cases}</b></span><span ${nUnclear ? 'style="border-color:#f4d48a"' : ''}>Unclear or missing <b class="st-num" ${nUnclear ? 'style="color:#92400e"' : ''}>${nUnclear}</b></span></div>` : ''}</div></div>
    <div class="st-tabs" role="tablist" aria-label="Test Discovery sections">${ST_DISC_TABS.map(([k, l]) => `<button role="tab" aria-selected="${st.discTab === k}" class="${st.discTab === k ? 'active' : ''}" onclick="st.discTab=${jsArg(k)};stDiscTab()">${esc(l)}${counts[k] !== '' ? ` <span class="st-count">${counts[k]}</span>` : ''}</button>`).join('')}</div>
    <div id="st-disc-tab"></div>`;
  await stDiscTab();
}
async function stDiscTab() {
  document.querySelectorAll('.st-tabs [role=tab]').forEach((b, i) => { const on = ST_DISC_TABS[i] && ST_DISC_TABS[i][0] === st.discTab; b.classList.toggle('active', on); b.setAttribute('aria-selected', on); });
  const el = _stEl('st-disc-tab'); if (!el) return;
  if (st.discTab === 'reqs') el.innerHTML = stDiscReqs();
  else if (st.discTab === 'cases') el.innerHTML = stDiscCases();
  else if (st.discTab === 'coverage') { el.innerHTML = ST_SKELETON; try { el.innerHTML = stDiscCoverage(await stJson(`${_stBase()}/coverage`)); } catch (e) { el.innerHTML = `<div class="st-msg show bad st-notice">${esc(e.message)}</div>`; } }
  else if (st.discTab === 'scenarios') { el.innerHTML = ST_SKELETON; await stScenarioLibrary(); }
  else el.innerHTML = stDiscDocs();
}

// ── Scenario library (governed OTM scenarios → a draft test) ────────────────
// Moved here from the earlier Flow Builder page (navigation roadmap, Stage C):
// the same governed library (/api/copilot/projects/{id}/otm-scenario-library)
// and the same grounded step generation, but the result is imported straight
// into the Test Repository as a draft and opened in this Flow Builder. The
// library itself is never executable; only the draft test made from it can be
// reviewed, completed and approved like any other test. The project journey
// draft and the environment-mapping overlay are still edited on the earlier
// page (the labelled link below).
const ST_SCN_BLOCKED = new Set(['BLOCKED_NEEDS_EVIDENCE', 'NOT_A_CANDIDATE']);
const ST_SCN_WARN = new Set(['ENVIRONMENT_MAPPING_REQUIRED', 'SPLIT_SCOPE']);
// Mirrors core/otm_scenario_library.py::classify_scenario_readiness for the
// disabled button only; the server checks the governed row again.
function stScenarioReadiness(sc) {
  const cls = sc.automation_design_classification || '', review = sc.ai_functional_review_status || '';
  const missing = ['title', 'trigger_text', 'business_outcome'].filter((f) => !String(sc[f] || '').trim());
  if (ST_SCN_BLOCKED.has(cls)) return { allowed: false, reason: sc.blocking_reason || `This scenario is classified ${cls.replace(/_/g, ' ').toLowerCase()}.` };
  if (review === 'BLOCKED_NEEDS_EVIDENCE') return { allowed: false, reason: sc.blocking_reason || 'Its functional review is blocked until evidence is provided.' };
  if (missing.length) return { allowed: false, reason: `The scenario is missing: ${missing.join(', ').replace(/_/g, ' ')}.` };
  if (ST_SCN_WARN.has(cls)) return { allowed: true, warning: `Classified ${cls.replace(/_/g, ' ').toLowerCase()}: a draft can be created, but the scenario is not ready to run.` };
  return { allowed: true };
}
function stScenarioWord(v) { const t = String(v || '').replace(/_/g, ' ').toLowerCase(); return t ? t[0].toUpperCase() + t.slice(1) : '—'; }
async function stScenarioLibrary() {
  const el = _stEl('st-disc-tab'); if (!el) return;
  let lib;
  try { lib = await stJson(`/api/copilot/projects/${stValidPid(st.pid)}/otm-scenario-library`); }
  catch (e) {
    if (st.discTab !== 'scenarios' || !_stEl('st-disc-tab')) return;
    el.innerHTML = (e.status === 404
      ? stEmpty('No scenario library is registered', 'A platform administrator registers the governed scenario library. Until then, discover tests from your own documents in the first tab.', '', 'doc')
      : `<div class="st-msg show bad st-notice">${esc(e.message)}</div>`)
      + '<p class="st-help" style="margin-top:12px">Flows made in the earlier Flow Builder can be copied into the Test Repository with Import older tests. To view them where they were made, <a href="#" onclick="legacyFlowBuilderOpen();return false">open the earlier Flow Builder (kept as a fallback)</a>.</p>';
    return;
  }
  if (st.discTab !== 'scenarios' || !_stEl('st-disc-tab')) return;
  st.scn = { lib, journey: (st.scn && st.scn.journey) || '', sel: (st.scn && st.scn.sel) || null, busy: false };
  stScenarioRender();
}
function stScenarioRender() {
  const el = _stEl('st-disc-tab'); if (!el || !st.scn) return;
  const lib = st.scn.lib; const all = lib.scenarios || [];
  const journeys = [...new Set(all.map((x) => x.journey_name).filter(Boolean))];
  const rows = all.filter((x) => !st.scn.journey || x.journey_name === st.scn.journey);
  const sel = all.find((x) => x.canonical_id === st.scn.sel) || null;
  const can = stCan('author_automation');
  let detail = '<div class="st-card">' + stEmpty('Select a scenario', 'See its business outcome, trigger, Oracle source and what it depends on, then create a draft test from it.', '', 'doc') + '</div>';
  if (sel) {
    const rd = stScenarioReadiness(sel);
    const src = sel.oracle_source_url
      ? `<a href="${safeHref(sel.oracle_source_url)}" target="_blank" rel="noopener noreferrer">${esc(sel.oracle_source_title || sel.oracle_source_url)}</a> <span class="st-muted">${esc(sel.source_release || '')} · ${esc(stScenarioWord(sel.source_validation_status || 'NOT_DOCUMENTED'))}</span>`
      : `<span class="st-muted">No Oracle source is recorded for this scenario (${esc(stScenarioWord(sel.source_validation_status || 'NOT_DOCUMENTED'))}).</span>`;
    const line = (k, v) => `<tr><td style="width:190px"><b>${esc(k)}</b></td><td>${v}</td></tr>`;
    detail = `<div class="st-card" id="st-scn-detail"><h3><span class="st-mono st-muted">${esc(sel.canonical_id)}</span> ${esc(sel.title)}</h3>
      <table class="st-table">${line('Journey', esc(sel.journey_name || '—'))}${line('Business outcome', esc(sel.business_outcome || '—'))}${line('Trigger', esc(sel.trigger_text || '—'))}
        ${line('Oracle source', src)}${line('Evidence required', esc(sel.evidence_required || '—'))}${line('Configuration dependencies', (sel.configuration_dependencies || []).map(esc).join(', ') || '—')}
        ${line('Version dependency', esc(sel.version_dependency || '—'))}${line('Design classification', esc(stScenarioWord(sel.automation_design_classification)))}</table>
      ${sel.blocking_reason ? `<div class="st-msg show bad st-notice">${esc(sel.blocking_reason)}</div>` : ''}
      ${rd.warning ? `<div class="st-msg show info st-notice">${esc(rd.warning)}</div>` : ''}
      <p class="st-help">The library scenario itself is never run. Creating a draft generates grounded steps for it and imports them into the Test Repository as a draft test, with a report of anything that could not be mapped. Nothing is approved for you.</p>
      <div class="st-row"><button class="st-btn primary" id="st-scn-create" onclick="stScenarioCreate(${jsArg(sel.canonical_id)})" ${can && rd.allowed && !st.scn.busy ? '' : 'disabled'} ${!rd.allowed ? `title="${esc(rd.reason)}"` : !can ? 'title="You need permission to author tests in this project."' : ''}>Create draft test</button>
        <span id="st-scn-status" class="st-muted" role="status">${!rd.allowed ? esc(rd.reason) : ''}</span></div></div>`;
  }
  el.innerHTML = `
    <div class="st-msg show info st-notice">Governed business scenarios for Oracle Transportation Management. Pick one to start a draft test from it. To edit this project's journey draft or environment mapping, <a href="#" onclick="legacyFlowBuilderOpen();return false">open the earlier Flow Builder (kept as a fallback)</a>.</div>
    <div class="st-split"><div class="st-card"><div class="st-card-head"><h3>Scenarios <span class="st-muted">${rows.length}</span></h3>
        <select aria-label="Filter by journey" title="Filter by journey" onchange="st.scn.journey=this.value;stScenarioRender()"><option value="">All journeys</option>${journeys.map((j) => `<option value="${esc(j)}" ${st.scn.journey === j ? 'selected' : ''}>${esc(j)}</option>`).join('')}</select></div>
      ${rows.length ? `<div class="st-scroll" style="max-height:62vh"><table class="st-table" id="st-scn-table">${rows.map((x) => `<tr class="click ${x.canonical_id === st.scn.sel ? 'st-row-return' : ''}" tabindex="0" onclick="st.scn.sel=${jsArg(x.canonical_id)};stScenarioRender()" onkeydown="if(event.key==='Enter')this.click()">
        <td><span class="st-mono">${esc(x.canonical_id)}</span><div><b>${esc(x.title)}</b></div><div class="st-muted">${esc(x.journey_name || '')} · ${esc(stScenarioWord(x.automation_design_classification))}</div></td></tr>`).join('')}</table></div>`
        : stEmpty('No scenarios', 'The library has no scenarios for this filter.', '', 'doc')}</div>
      ${detail}</div>`;
}
// Same pipeline as the earlier page, ending in this Studio: a holding flow for
// the generated steps, grounded generation from the governed scenario, then the
// existing "import older tests" conversion into a draft test.
async function stScenarioCreate(canonicalId) {
  const sc = st.scn && (st.scn.lib.scenarios || []).find((x) => x.canonical_id === canonicalId);
  if (!sc || st.scn.busy) return;
  const say = (t) => { const s2 = _stEl('st-scn-status'); if (s2) s2.textContent = t; };
  const pid = stValidPid(st.pid);
  st.scn.busy = true; const btn = _stEl('st-scn-create'); if (btn) btn.disabled = true;
  try {
    say('Preparing a draft…');
    const made = await stJson(`/api/copilot/projects/${pid}/flows`, { json: { name: sc.title, module: 'Transportation Management', steps: [] } });
    if (!made || !made.version) throw new Error('The draft could not be prepared.');
    say('Generating grounded steps…');
    const gen = await stJson(`/api/copilot/projects/${pid}/flow-versions/${made.version.id}/generate-from-otm-scenario`, { json: { canonical_id: canonicalId } });
    say('Importing into the Test Repository…');
    const vid = (gen && gen.version && gen.version.id) || made.version.id;
    const r = await stJson(`${_stBase()}/migration/import`, { json: { format: 'flow_version', id: vid } });
    st.scn.busy = false;
    await stGo('builder', r.test.id);
    stMsg(`Draft ${r.test.test_key} created from ${canonicalId}${r.result === 'MIGRATED' ? '' : '. Some steps need an element or a review: see the to-do items'}.`, r.result === 'MIGRATED' ? 'ok' : 'info');
  } catch (e) {
    st.scn.busy = false; if (_stEl('st-scn-create')) _stEl('st-scn-create').disabled = false;
    say(''); stMsg(`Could not create a draft from ${canonicalId}: ${e.message}`, 'bad');
  }
}
function stDiscDocs() {
  const d = st.disc; const can = stCan('author_automation');
  return `<div class="st-split"><div>
      <div class="st-card"><h3>Documents</h3>
        ${d.sources.length ? `<table class="st-table">${d.sources.map((s) => `<tr><td><input type="checkbox" class="st-src" value="${s.id}" checked aria-label="Use ${esc(s.title)}"></td><td><b>${esc(s.title)}</b><div class="st-muted">${esc(s.kind)} · ${(s.chars / 1000).toFixed(1)}k chars</div></td><td><button class="st-btn sm ghost" onclick="stShowSource(${s.id})">View</button></td></tr>`).join('')}</table>` : '<div class="st-muted">No documents yet.</div>'}
        ${can ? `<div class="st-row" style="margin-top:10px"><button class="st-btn" onclick="stAddSource()">Add document</button>
          <select id="st-disc-mode" style="width:auto" aria-label="Extraction mode"><option value="rules">Rule-based extraction</option><option value="ai" ${d.ai.available ? '' : 'disabled'}>AI-assisted (verified quotes)${d.ai.available ? '' : ' — not configured'}</option></select>
          <button class="st-btn primary" onclick="stDiscover()" ${d.sources.length ? '' : 'disabled'}>Discover</button></div>
          ${d.ai.available ? '' : `<p class="st-help">${esc(d.ai.reason || 'No AI provider is configured.')}</p>`}` : ''}
      </div>
      ${d.latest ? stDiscSummary(d.latest) : ''}</div>
      <div id="st-procs">${d.processes.length ? d.processes.map(stProcessCard).join('') : stEmpty('No processes discovered yet', 'Add a functional document (FDD, BRD, SOP, process map or existing tests) on the left and choose Discover. Every discovered step links back to the line it came from.', '', 'doc')}</div>
    </div>`;
}
function stDiscSummary(disc) {
  const s = disc.summary || {}; const names = st.disc.srcNames;
  const list = (title, items, render, empty) => `<details ${items.length ? 'open' : ''} style="margin-top:8px"><summary style="cursor:pointer;font-size:13px;font-weight:600">${esc(title)} <span class="st-muted">${items.length}</span></summary>${items.length ? items.map(render).join('') : `<div class="st-muted" style="margin:4px 0">${esc(empty)}</div>`}</details>`;
  return `<div class="st-card"><h3>What the documents describe <span class="st-muted">discovery #${disc.id} · ${disc.mode === 'ai' ? 'AI-assisted, quotes verified' : 'rule-based'} · ${stAgo(disc.created_at)}</span></h3>
    <div class="st-muted" style="font-size:12px">Modules</div><div class="st-row" style="gap:6px;margin:4px 0 8px">${(s.modules || []).map((m) => `<span class="st-chip info plain" title="Terms found: ${esc(m.terms.join(', '))}">${esc(m.name)} · ${m.score}</span>`).join('') || '<span class="st-muted">None recognised</span>'}</div>
    ${(s.functional_areas || []).length ? `<div class="st-muted" style="font-size:12px">Oracle business process areas (classification from the Oracle process taxonomy)</div>${s.functional_areas.map((f) => `<div style="font-size:13px;margin:3px 0"><b>${esc(f.family)}</b> › ${f.areas.slice(0, 3).map((a) => `${esc(a.name)} <span class="st-muted">(${esc(a.matched.slice(0, 2).join(', '))})</span>`).join(' · ')}</div>`).join('')}` : ''}
    ${list('Roles', s.roles || [], (r) => `<span class="st-chip plain" style="margin:2px" title="line ${r.source_ref.line}">${esc(r.name)}</span>`, 'No roles named')}
    ${list('Integrations', s.integrations || [], (x) => `${stRef(x.source_ref, names)}${x.missing && x.missing.length ? `<div class="st-muted" style="margin:-2px 0 6px 12px;color:#92400e">Not stated: ${esc(x.missing.join(', '))}</div>` : ''}`, 'No integrations mentioned')}
    ${list('Reports', s.reports || [], (x) => stRef(x.source_ref, names), 'No reports mentioned')}
    ${list('Extensions', s.extensions || [], (x) => stRef(x.source_ref, names), 'No extensions mentioned')}
    ${list('Dependencies', s.dependencies || [], (x) => stRef(x.source_ref, names), 'No dependencies stated')}
    ${list('Unclear or missing information', s.unclear || [], (u) => `<div class="st-rec-item" style="border-left:3px solid #f4d48a"><b style="font-size:12.5px">${esc(u.issue)}</b>${u.process ? ` <span class="st-muted">· ${esc(u.process)}</span>` : ''}${u.generated_by === 'ai' ? ' <span class="st-chip info plain">AI</span>' : ''}${u.source_ref ? stRef(u.source_ref, names) : ''}</div>`, 'Nothing flagged')}
    <p class="st-help" style="margin-top:8px">${esc(s.knowledge_basis || '')}</p></div>`;
}
function stProcessCard(p) {
  const reqs = st.disc ? st.disc.reqs.filter((r) => r.process_id === p.id) : [];
  const linked = new Set(); reqs.forEach((r) => (r.tests || []).forEach((t) => linked.add(t.test_id)));
  const gaps = ((p.meta || {}).gaps || []);
  const can = stCan('author_automation');
  return `<div class="st-card" data-process="${p.id}"><div class="st-row" style="justify-content:space-between"><h3 style="margin:0">${esc(p.name)} ${p.domain ? `<span class="st-chip">${esc(p.domain)}</span>` : ''}${p.module ? ` <span class="st-chip info plain">${esc(p.module)}</span>` : ''}${p.functional_area ? ` <span class="st-chip plain" title="Oracle business process area">${esc(p.functional_area)}</span>` : ''}</h3>
    <span>${stChip(p.review_status)} <span class="st-muted">${p.generated_by === 'ai' ? 'AI' : 'Rules'} · confidence ${Math.round(p.confidence * 100)}%</span></span></div>
    <p class="st-muted" style="margin:6px 0">${esc(p.description)}${p.actors.length ? ' · Roles: ' + esc(p.actors.join(', ')) : ''}</p>
    <div class="st-stat-strip" style="margin:6px 0"><span>Requirements <b class="st-num">${reqs.length}</b></span><span>Linked tests <b class="st-num">${linked.size}</b></span><span>Process flow <b>${(p.flow || {}).nodes ? ((p.flow || {}).edited ? `edited v${p.flow.version}` : 'generated') : 'not yet'}</b></span></div>
    <table class="st-table"><tr><th>#</th><th>Step</th><th>Kind</th><th>Source</th></tr>${p.steps.map((s, i) => `<tr><td>${i + 1}</td><td>${esc(s.name)}
      ${s.negative ? ' <span class="st-chip warn">negative</span>' : ''}${s.boundary ? ' <span class="st-chip warn">boundary</span>' : ''}</td><td class="st-muted">${esc(s.kind)}</td>
      <td>${stRef(s.source_ref, st.disc && st.disc.srcNames)}</td></tr>`).join('')}</table>
    ${gaps.length ? `<div class="st-msg show warn" style="position:static;margin:8px 0 0">${gaps.map((g) => esc(g.issue)).join('<br>')}</div>` : ''}
    <details style="margin-top:8px"><summary class="st-muted">Scenarios (${p.scenarios.length})</summary>${p.scenarios.map((s) => `<div class="st-rec-item">${stChip(s.type === 'positive' ? 'PASSED' : 'NOT_VERIFIED').replace(/>[^<]+</, `>${esc(s.type)}<`)} ${esc(s.name)}<div class="st-muted">${esc(s.basis)}</div></div>`).join('')}</details>
    <div class="st-row" style="margin-top:10px"><button class="st-btn" onclick="stProcessFlow(${p.id})">Process flow</button>
      ${can ? (p.review_status !== 'APPROVED' ? `<button class="st-btn" onclick="stReviewProcess(${p.id},'APPROVED')">Approve process</button><button class="st-btn ghost" onclick="stReviewProcess(${p.id},'REJECTED')">Reject</button>`
        : `<button class="st-btn" onclick="stGenCases(${p.id})">Generate test cases</button><button class="st-btn primary" onclick="stGenerateFlow(${p.id})">Send to Flow Builder</button>`)
      + `<button class="st-btn ghost danger" onclick="stDeleteProcess(${p.id})">Delete</button>` : ''}</div></div>`;
}

// ── Requirements & rules ────────────────────────────────────────────────────
function stDiscReqs() {
  const d = st.disc; const f = st.reqFilter || {}; const can = stCan('author_automation');
  const procs = Object.fromEntries(d.processes.map((p) => [p.id, p.name]));
  const rows = d.reqs.filter((r) => (!f.kind || r.kind === f.kind) && (!f.status || r.review_status === f.status) && (!f.q || (r.req_key + ' ' + r.text).toLowerCase().includes(f.q.toLowerCase())));
  const unassignedApproved = d.reqs.filter((r) => !r.process_id && r.review_status === 'APPROVED').length;
  return `<div class="st-card"><div class="st-card-head"><div class="st-row"><select aria-label="Type" onchange="st.reqFilter=Object.assign(st.reqFilter||{},{kind:this.value});stDiscTab()"><option value="">All types</option>${Object.entries(ST_REQ_KIND).map(([k, l]) => `<option value="${k}" ${f.kind === k ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>
      <select aria-label="Review status" onchange="st.reqFilter=Object.assign(st.reqFilter||{},{status:this.value});stDiscTab()"><option value="">Any review status</option>${['NEEDS_REVIEW', 'APPROVED', 'REJECTED'].map((k) => `<option value="${k}" ${f.status === k ? 'selected' : ''}>${esc(ST_STATUS_TEXT[k])}</option>`).join('')}</select></div>
      <div class="st-search" style="width:260px;max-width:100%">${stSvg('search')}<input type="search" placeholder="Search requirements" aria-label="Search requirements" value="${esc(f.q || '')}" onchange="st.reqFilter=Object.assign(st.reqFilter||{},{q:this.value});stDiscTab()"></div></div>
    <p class="st-muted" style="margin:0 0 8px">Requirements, business rules, validations, integrations, reports and extensions stated in the documents. Review each one; approved requirements without a process can still get test cases${can && unassignedApproved ? ` (<a href="#" onclick="stGenCases(null);return false">generate for ${unassignedApproved}</a>)` : ''}.</p>
    ${rows.length ? `<div class="st-scroll"><table class="st-table" id="st-req-table"><tr><th>ID</th><th>Type</th><th>Requirement</th><th>Module / process</th><th>Source</th><th>Tests</th><th>Review</th><th></th></tr>
      ${rows.map((r) => `<tr data-req="${r.id}"><td class="st-mono">${esc(r.req_key)}</td><td><span class="st-chip plain">${esc(ST_REQ_KIND[r.kind] || r.kind)}</span>${r.generated_by === 'ai' ? ' <span class="st-chip info plain">AI</span>' : ''}</td>
        <td style="min-width:240px">${esc(r.text)}${(r.conditions || []).length ? `<div class="st-muted">Condition: ${esc(r.conditions.map((c) => c.text).join('; '))}</div>` : ''}</td>
        <td class="st-muted">${esc(r.module || '—')}<div>${esc(procs[r.process_id] || 'No process')}</div></td><td style="min-width:200px">${stRef(r.source_ref, d.srcNames)}</td>
        <td>${(r.tests || []).length ? r.tests.map((t) => `<a href="#" onclick="stGo('builder', ${t.test_id});return false" class="st-mono">${esc(t.test_key)}</a>${t.approved ? '' : '<span class="st-muted"> draft</span>'}`).join('<br>') : '<span class="st-muted">none</span>'}</td>
        <td>${stChip(r.review_status)}</td>
        <td><div class="st-row" style="gap:4px;flex-wrap:nowrap"><button class="st-btn sm ghost" onclick="stReqDetail(${r.id})">Open</button>${can && r.review_status !== 'APPROVED' ? `<button class="st-btn sm" onclick="stReqReview(${r.id},'APPROVED')">Approve</button>` : ''}${can && r.review_status !== 'REJECTED' ? `<button class="st-btn sm ghost" onclick="stReqReview(${r.id},'REJECTED')">Reject</button>` : ''}</div></td></tr>`).join('')}</table></div>`
      : stEmpty(d.reqs.length ? 'No requirements match' : 'No requirements yet', d.reqs.length ? 'Change the filters.' : 'Run Discover on a document. Sentences that state a requirement, rule, validation, integration, report or extension are listed here with their source line.', '', 'doc')}</div>`;
}
async function stReqReview(id, status) {
  try { await stJson(`${_stBase()}/requirements/${id}/review`, { json: { status } }); await stDiscovery(); stMsg(`Requirement ${status === 'APPROVED' ? 'approved' : status === 'REJECTED' ? 'rejected' : 'returned for review'}.`, 'ok'); }
  catch (e) { stMsg(e.message, 'bad'); }
}
async function stReqDetail(id) {
  const [r, tl] = await Promise.all([stJson(`${_stBase()}/requirements/${id}`), stJson(`${_stBase()}/tests?kind=test`).catch(() => ({ tests: [] }))]);
  const can = stCan('author_automation'); const linked = new Set(r.tests.map((t) => t.test_id));
  stModal(`<h3>${esc(r.req_key)} · ${esc(ST_REQ_KIND[r.kind] || r.kind)} ${stChip(r.review_status)}</h3>
    ${can ? `<div class="st-field"><label for="rq-text">Requirement (edit sends it back for review; the source quote is kept)</label><textarea id="rq-text">${esc(r.text)}</textarea></div>
      <div class="st-grid st-g2"><div class="st-field"><label for="rq-kind">Type</label><select id="rq-kind">${Object.entries(ST_REQ_KIND).map(([k, l]) => `<option value="${k}" ${r.kind === k ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>
      <div class="st-field"><label for="rq-proc">Process</label><select id="rq-proc"><option value="">No process</option>${st.disc.processes.map((p) => `<option value="${p.id}" ${r.process_id === p.id ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select></div></div>`
      : `<p>${esc(r.text)}</p>`}
    <div class="st-muted" style="font-size:12px">Source</div>${stRef(r.source_ref, st.disc.srcNames)}
    <h3 style="margin-top:14px">Linked tests <span class="st-muted">${r.tests.length}</span></h3>
    ${r.tests.length ? `<table class="st-table">${r.tests.map((t) => `<tr><td><a href="#" onclick="stCloseModal();stGo('builder', ${t.test_id});return false" class="st-mono">${esc(t.test_key)}</a> ${esc(t.name)}</td><td>${stChip(t.state)}</td><td class="st-muted">linked at v${t.linked_at_version || '?'} · now v${t.current_version}</td><td class="st-muted">${esc(t.origin)}</td>${can ? `<td><button class="st-btn sm ghost" onclick="stReqUnlink(${r.id}, ${t.test_id})">Unlink</button></td>` : ''}</tr>`).join('')}</table>` : '<p class="st-muted">No test is linked yet, so this requirement is not covered.</p>'}
    ${can ? `<div class="st-row" style="margin-top:8px"><select id="rq-link" aria-label="Test to link"><option value="">Link an existing test…</option>${(tl.tests || []).filter((t) => !linked.has(t.id)).map((t) => `<option value="${t.id}">${esc(t.test_key)} ${esc(t.name)}</option>`).join('')}</select><button class="st-btn sm" onclick="stReqLink(${r.id})">Link</button></div>` : ''}
    ${r.test_cases.length ? `<h3 style="margin-top:14px">Generated test cases</h3>${r.test_cases.map((c) => `<div class="st-muted">${esc(c.design_key)} · ${esc(ST_TT[c.test_type] || c.test_type)} · ${esc(c.name)} · ${esc(ST_STATUS_TEXT[c.status] || c.status)}</div>`).join('')}` : ''}
    ${r.removed_links.length ? `<p class="st-muted" style="margin-top:10px">History: ${r.removed_links.length} link(s) removed earlier (kept for audit).</p>` : ''}
    <div class="st-row" style="margin-top:14px">${can ? `<button class="st-btn primary" onclick="stReqSave(${r.id})">Save</button>` : ''}<button class="st-btn ghost" onclick="stCloseModal()">Close</button></div>`);
}
async function stReqSave(id) {
  const proc = _stEl('rq-proc').value;
  try { await stJson(`${_stBase()}/requirements/${id}`, { method: 'PUT', json: { text: _stEl('rq-text').value.trim(), kind: _stEl('rq-kind').value, process_id: proc ? Number(proc) : null } }); stCloseModal(); await stDiscovery(); stMsg('Requirement saved; it needs review again.', 'ok'); }
  catch (e) { stMsg(e.message, 'bad'); }
}
async function stReqLink(id) {
  const t = Number(_stEl('rq-link').value); if (!t) return;
  try { await stJson(`${_stBase()}/requirements/${id}/links`, { json: { test_id: t } }); await stReqDetail(id); stMsg('Test linked.', 'ok'); } catch (e) { stMsg(e.message, 'bad'); }
}
async function stReqUnlink(id, testId) {
  try { await stJson(`${_stBase()}/requirements/${id}/links/${testId}`, { method: 'DELETE' }); await stReqDetail(id); stMsg('Link removed (kept in history).', 'ok'); } catch (e) { stMsg(e.message, 'bad'); }
}

// ── Generated test cases ────────────────────────────────────────────────────
function stDiscCases() {
  const d = st.disc; const can = stCan('author_automation'); const f = st.caseFilter || {};
  const procs = Object.fromEntries(d.processes.map((p) => [p.id, p.name]));
  const approvedProcs = d.processes.filter((p) => p.review_status === 'APPROVED');
  const rows = d.cases.filter((c) => (!f.status || c.status === f.status) && (!f.process || String(c.process_id || '') === f.process));
  const ready = rows.filter((c) => c.status === 'APPROVED');
  const env = stEnv();
  return `${can ? `<div class="st-card"><h3>Generate test cases</h3><p class="st-muted" style="margin:-4px 0 10px">Built from an approved process's steps and its requirements: end to end, alternate and negative paths, boundaries, validations, integrations and exceptions the documents state. Expected results are quoted from the source or left empty and listed as missing; nothing is approved or made executable automatically.</p>
      <div class="st-row"><select id="tc-proc" aria-label="Process">${approvedProcs.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}<option value="">Approved requirements without a process</option></select>
      <select id="tc-mode" aria-label="Method"><option value="rules">Rule-based</option><option value="ai" ${d.ai.available ? '' : 'disabled'}>AI-assisted (quotes verified)${d.ai.available ? '' : ' — not configured'}</option></select>
      <button class="st-btn primary" onclick="stGenCases()">Generate</button></div>${approvedProcs.length ? '' : '<p class="st-help">Approve a discovered process first (Documents &amp; processes tab).</p>'}</div>` : ''}
    <div class="st-card"><div class="st-card-head"><div class="st-row"><select aria-label="Status" onchange="st.caseFilter=Object.assign(st.caseFilter||{},{status:this.value});stDiscTab()"><option value="">All statuses</option>${['PROPOSED', 'APPROVED', 'REJECTED', 'SAVED'].map((k) => `<option value="${k}" ${f.status === k ? 'selected' : ''}>${esc(ST_STATUS_TEXT[k])}</option>`).join('')}</select>
        <select aria-label="Process filter" onchange="st.caseFilter=Object.assign(st.caseFilter||{},{process:this.value});stDiscTab()"><option value="">All processes</option>${d.processes.map((p) => `<option value="${p.id}" ${f.process === String(p.id) ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select></div>
      ${can && ready.length ? `<div class="st-row"><select id="tc-app" aria-label="Application">${st.meta.adapters.filter((a) => a.runtime === 'playwright').map((a) => `<option value="${a.key}" ${(env ? env.application_type === a.key : a.key === 'oracle_fusion') ? 'selected' : ''}>${esc(a.name)}</option>`).join('')}</select><button class="st-btn primary" id="tc-save" onclick="stSaveCases()">Save ${ready.length} approved to Test Repository</button></div>` : ''}</div>
      ${rows.length ? rows.map((c) => stCaseCard(c, procs, can)).join('') : stEmpty(d.cases.length ? 'No test cases match' : 'No test cases yet', d.cases.length ? 'Change the filters.' : 'Approve a process, then choose Generate.', '', 'tests')}</div>`;
}
function stCaseCard(c, procs, can) {
  const names = st.disc.srcNames;
  return `<div class="st-rec-item" data-case="${c.id}" style="${c.status === 'REJECTED' ? 'opacity:.6' : ''}"><div class="st-row" style="justify-content:space-between"><b><span class="st-mono">${esc(c.design_key)}</span> ${esc(c.name)}</b>
      <span>${stChip(c.status)} <span class="st-chip plain">${esc(ST_TT[c.test_type] || c.test_type)}</span> <span class="st-chip plain">${esc(c.priority)}</span>${c.generated_by === 'ai' ? ' <span class="st-chip info plain">AI</span>' : ''}${c.edited ? ' <span class="st-chip plain">edited</span>' : ''}</span></div>
    <div class="st-muted" style="margin:3px 0">${esc(c.module || '')}${c.process_id ? ' · ' + esc(procs[c.process_id] || '') : ''}${(c.requirement_keys || []).length ? ' · Requirements: ' + esc(c.requirement_keys.join(', ')) : ''}${(c.tags || []).length ? ' · ' + esc(c.tags.join(', ')) : ''}</div>
    ${c.duplicate_of ? `<div class="st-chip warn" style="margin:3px 0">Possible duplicate of ${esc(c.duplicate_of_key || '#' + c.duplicate_of)}</div>` : ''}${(c.overlaps || []).filter((o) => o.kind === 'overlap').length ? `<div class="st-muted">Overlaps: ${c.overlaps.filter((o) => o.kind === 'overlap').map((o) => `${esc(o.key)} (${Math.round(o.similarity * 100)}%)`).join(', ')}</div>` : ''}
    <details style="margin-top:6px"><summary class="st-muted" style="cursor:pointer">Steps (${c.steps.length})${c.preconditions.length ? ` · ${c.preconditions.length} precondition(s)` : ''}${c.test_data.length ? ` · ${c.test_data.length} data item(s)` : ''}${c.missing_info.length ? ` · <span style="color:#92400e">${c.missing_info.length} missing</span>` : ''}</summary>
      ${c.preconditions.length ? `<div style="margin:6px 0"><b style="font-size:12px">Preconditions</b>${c.preconditions.map((p) => `<div class="st-muted">• ${esc(p)}</div>`).join('')}</div>` : ''}
      <table class="st-table"><tr><th>#</th><th>Action</th><th>Expected result</th><th>Source</th></tr>${c.steps.map((s) => `<tr><td>${s.n}</td><td>${esc(s.action)}</td><td>${s.expected ? esc(s.expected) : '<span class="st-muted">Not stated in the source</span>'}</td><td style="min-width:180px">${stRef(s.source_ref, names)}</td></tr>`).join('')}</table>
      ${c.test_data.length ? `<div style="margin:6px 0"><b style="font-size:12px">Test data</b>${c.test_data.map((t) => `<div class="st-muted">• ${esc(t.name)}${t.value ? ': ' + esc(t.value) : ''} <i>(${esc(t.basis || '')})</i></div>`).join('')}</div>` : ''}
      ${c.dependencies.length ? `<div class="st-muted">Depends on: ${esc(c.dependencies.join('; '))}</div>` : ''}
      ${c.assumptions.length ? `<div class="st-msg show info" style="position:static;margin:6px 0">Assumptions to confirm: ${c.assumptions.map(esc).join(' ')}</div>` : ''}
      ${c.missing_info.length ? `<div class="st-msg show warn" style="position:static;margin:6px 0">Missing information: ${c.missing_info.map(esc).join(' ')}</div>` : ''}</details>
    <div class="st-row" style="margin-top:6px">${c.status === 'SAVED' && c.test ? `<button class="st-btn sm primary" onclick="stGo('builder', ${c.test.id})">Open ${esc(c.test.test_key)} in Flow Builder</button>` : ''}
      ${can && c.status !== 'SAVED' ? `<button class="st-btn sm ghost" onclick="stCaseEdit(${c.id})">Edit</button>${c.status !== 'APPROVED' ? `<button class="st-btn sm" onclick="stCaseReview(${c.id},'APPROVED')">Approve</button>` : `<button class="st-btn sm ghost" onclick="stCaseReview(${c.id},'PROPOSED')">Return to review</button>`}${c.status !== 'REJECTED' ? `<button class="st-btn sm ghost" onclick="stCaseReview(${c.id},'REJECTED')">Reject</button>` : ''}` : ''}</div></div>`;
}
async function stGenCases(pid) {
  if (pid !== undefined) { st.discTab = 'cases'; await stDiscovery(); const sel = _stEl('tc-proc'); if (sel) sel.value = pid === null ? '' : String(pid); }
  const sel = _stEl('tc-proc'); const mode = (_stEl('tc-mode') || {}).value || 'rules';
  if (!sel) return;
  stMsg(mode === 'ai' ? 'Asking the AI provider for test cases (quotes are verified)…' : 'Generating test cases…', 'info');
  try {
    const r = await stJson(`${_stBase()}/test-cases/generate`, { json: { process_id: sel.value ? Number(sel.value) : null, mode } });
    await stDiscovery();
    const s = r.stats;
    stMsg(`${s.new} new test case${s.new === 1 ? '' : 's'}${s.already_generated ? `, ${s.already_generated} already generated earlier` : ''}${s.duplicates ? `, ${s.duplicates} flagged as possible duplicates` : ''}${s.dropped_unsupported_steps ? `. ${s.dropped_unsupported_steps} AI step(s) dropped: their quote was not in the document` : ''}. Review each one before saving.`, 'ok');
  } catch (e) { stMsg(e.message, 'bad'); }
}
async function stCaseReview(id, status) {
  try { await stJson(`${_stBase()}/test-cases/${id}/review`, { json: { status } }); await stDiscovery(); } catch (e) { stMsg(e.message, 'bad'); }
}
function stCaseEdit(id) {
  const c = st.disc.cases.find((x) => x.id === id); if (!c) return;
  st.caseEd = JSON.parse(JSON.stringify(c.steps));
  stModal(`<h3>Edit ${esc(c.design_key)}</h3><p class="st-help">Edits send the test case back for review. Keep expected results to what the business documents state.</p>
    <div class="st-field"><label for="ce-name">Name</label><input id="ce-name" type="text" value="${esc(c.name)}"></div>
    <div class="st-grid st-g2"><div class="st-field"><label for="ce-type">Test type</label><select id="ce-type">${Object.entries(ST_TT).map(([k, l]) => `<option value="${k}" ${c.test_type === k ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>
      <div class="st-field"><label for="ce-pri">Priority</label><select id="ce-pri">${['HIGH', 'MEDIUM', 'LOW'].map((k) => `<option ${c.priority === k ? 'selected' : ''}>${k}</option>`).join('')}</select></div></div>
    <div class="st-field"><label for="ce-pre">Preconditions (one per line)</label><textarea id="ce-pre">${esc(c.preconditions.join('\n'))}</textarea></div>
    <div class="st-field"><label>Steps</label><div id="ce-steps"></div><button class="st-btn sm" onclick="st.caseEd.push({action:'',expected:''});stCaseSteps()">+ Step</button></div>
    <div class="st-field"><label for="ce-data">Test data (one per line, name: value)</label><textarea id="ce-data">${esc(c.test_data.map((t) => `${t.name}: ${t.value || ''}`).join('\n'))}</textarea></div>
    <div class="st-row"><button class="st-btn primary" onclick="stCaseSave(${c.id})">Save</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
  stCaseSteps();
}
function stCaseSteps() {
  _stEl('ce-steps').innerHTML = st.caseEd.map((s, i) => `<div class="st-grid st-g2" style="margin-bottom:6px;align-items:start"><textarea aria-label="Step ${i + 1} action" oninput="st.caseEd[${i}].action=this.value" rows="2">${esc(s.action)}</textarea>
    <div><textarea aria-label="Step ${i + 1} expected result" oninput="st.caseEd[${i}].expected=this.value" rows="2" placeholder="Expected result (leave empty if the source does not state it)">${esc(s.expected || '')}</textarea><button class="st-btn sm ghost" aria-label="Remove step ${i + 1}" onclick="st.caseEd.splice(${i},1);stCaseSteps()">Remove</button></div></div>`).join('');
}
async function stCaseSave(id) {
  const steps = st.caseEd.filter((s) => (s.action || '').trim()).map((s) => ({ action: s.action.trim(), expected: (s.expected || '').trim(), source_ref: s.source_ref || null, expected_refs: s.expected_refs || [], actor: s.actor || '' }));
  const data = _stEl('ce-data').value.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => { const i = l.indexOf(':'); return i > 0 ? { name: l.slice(0, i).trim(), value: l.slice(i + 1).trim(), basis: 'entered by reviewer' } : { name: l, value: '', basis: 'entered by reviewer' }; });
  try {
    await stJson(`${_stBase()}/test-cases/${id}`, { method: 'PUT', json: { name: _stEl('ce-name').value.trim(), test_type: _stEl('ce-type').value, priority: _stEl('ce-pri').value, preconditions: _stEl('ce-pre').value.split('\n').map((x) => x.trim()).filter(Boolean), steps, test_data: data } });
    stCloseModal(); await stDiscovery(); stMsg('Saved. The test case needs review again.', 'ok');
  } catch (e) { stMsg(e.message, 'bad'); }
}
async function stSaveCases() {
  const f = st.caseFilter || {};
  const ids = st.disc.cases.filter((c) => c.status === 'APPROVED' && (!f.process || String(c.process_id || '') === f.process)).map((c) => c.id);
  if (!ids.length) return;
  try {
    const r = await stJson(`${_stBase()}/test-cases/save`, { json: { ids, application: (_stEl('tc-app') || {}).value || 'oracle_fusion' } });
    await stDiscovery();
    stMsg(`${r.saved.length} draft test${r.saved.length === 1 ? '' : 's'} created (${r.saved.map((x) => x.test_key).join(', ')}). Record each step in the Flow Builder before approval.`, 'ok');
  } catch (e) { stMsg(e.message, 'bad'); }
}

// ── Coverage & traceability ─────────────────────────────────────────────────
function stDiscCoverage(c) {
  const t = c.totals;
  const tbl = (rows) => rows.length ? `<table class="st-table"><tr><th>Name</th><th>Requirements</th><th>Covered</th><th>Partly</th><th>Planned</th><th>Not covered</th></tr>${rows.map((r) => `<tr><td>${esc(r.name)}</td><td class="st-num">${r.total}</td><td class="st-num">${r.COVERED}</td><td class="st-num">${r.PARTIAL}</td><td class="st-num">${r.PLANNED}</td><td class="st-num" ${r.NOT_COVERED ? 'style="color:var(--st-bad)"' : ''}>${r.NOT_COVERED}</td></tr>`).join('')}</table>` : '<div class="st-muted">—</div>';
  const f = st.covFilter || '';
  const rows = c.requirements.filter((r) => !f || r.status === f);
  return `<div class="st-grid st-g5">${stKpi('doc', 'Requirements', t.requirements, 'not rejected')}${stKpi('check', 'Covered', t.COVERED, 'an approved test is linked', `st.covFilter='COVERED';stDiscTab()`, t.COVERED ? 'ok' : '')}${stKpi('alert', 'Partly covered', t.PARTIAL, 'an expected test type is missing', `st.covFilter='PARTIAL';stDiscTab()`, t.PARTIAL ? 'warn' : '')}${stKpi('tests', 'Planned', t.PLANNED, 'only draft tests linked', `st.covFilter='PLANNED';stDiscTab()`)}${stKpi('alert', 'Not covered', t.NOT_COVERED, 'no test linked', `st.covFilter='NOT_COVERED';stDiscTab()`, t.NOT_COVERED ? 'bad' : '')}</div>
    <p class="st-help" style="margin:8px 0 14px">${esc(c.basis)}${t.requirements ? ` Covered: ${t.COVERED} of ${t.requirements}.` : ''}</p>
    <div class="st-grid st-g2"><div class="st-card"><h3>By module</h3>${tbl(c.by_module)}</div><div class="st-card"><h3>By process</h3>${tbl(c.by_process)}</div></div>
    <div class="st-card"><div class="st-card-head"><h3>Requirement traceability ${f ? `<span class="st-chip plain">${esc(ST_STATUS_TEXT[f] || f)}</span> <a href="#" onclick="st.covFilter='';stDiscTab();return false" class="st-muted">show all</a>` : ''}</h3></div>
      ${rows.length ? `<div class="st-scroll"><table class="st-table" id="st-cov-table"><tr><th>ID</th><th>Requirement</th><th>Process</th><th>Coverage</th><th>Linked tests</th><th>Last result</th></tr>${rows.map((r) => `<tr data-req="${r.id}"><td class="st-mono"><a href="#" onclick="stReqDetail(${r.id});return false">${esc(r.req_key)}</a></td><td style="min-width:240px">${esc(r.text)}<div class="st-muted">${esc(ST_REQ_KIND[r.kind] || r.kind)}${r.module ? ' · ' + esc(r.module) : ''}</div></td><td class="st-muted">${esc(r.process || '—')}</td>
        <td>${stChip(r.status)}${r.missing_types.length ? `<div class="st-muted">Missing: ${esc(r.missing_types.join(', '))}</div>` : ''}</td>
        <td>${r.tests.length ? r.tests.map((x) => `<a href="#" onclick="stGo('builder', ${x.test_id});return false" class="st-mono">${esc(x.test_key)}</a> <span class="st-muted">${x.approved ? 'approved' : 'draft'} · v${x.current_version}</span>`).join('<br>') : '<span class="st-muted">none</span>'}</td>
        <td>${r.last_result ? `<a href="#" onclick="stGo('runs', ${r.last_result.run_id});return false">${stChip(r.last_result.status)}</a>` : '<span class="st-muted">not run</span>'}</td></tr>`).join('')}</table></div>` : stEmpty('No requirements to show', 'Discover requirements from a document first.', '', 'doc')}</div>
    <div class="st-grid st-g2"><div class="st-card"><h3>Processes without tests <span class="st-muted">${c.processes_without_tests.length}</span></h3>${c.processes_without_tests.length ? c.processes_without_tests.map((p) => `<div class="st-rec-item"><b>${esc(p.name)}</b> ${stChip(p.review_status)} <span class="st-muted">${esc(p.module || '')}</span></div>`).join('') : '<div class="st-muted">Every process has at least one test.</div>'}</div>
      <div class="st-card"><h3>Duplicate coverage</h3>${c.duplicate_coverage.length || c.duplicate_designs.length ? c.duplicate_coverage.map((x) => `<div class="st-rec-item">${esc(x.requirement)}: ${x.tests.length} ${esc(ST_TT[x.test_type] || x.test_type)} tests (${esc(x.tests.join(', '))})</div>`).join('') + c.duplicate_designs.map((x) => `<div class="st-rec-item">Test case ${esc(x.design)} may duplicate ${esc(x.duplicate_of || '')}: ${esc(x.name)}</div>`).join('') : '<div class="st-muted">No duplicates found.</div>'}</div></div>`;
}

// ── Business process flow ───────────────────────────────────────────────────
// A reviewed picture of the business process, separate from any test. Editing
// works on the main path (rename, reorder, add, remove, inputs/outputs);
// alternate and exception paths stay attached to their decision.
async function stProcessFlow(pid) {
  st.area = 'discovery';
  const r = await stJson(`${_stBase()}/processes/${pid}/process-flow`);
  st.pf = { pid, process: r.process, flow: r.flow, edit: null };
  stProcessFlowRender();
}
function stPfModel(flow) {
  const byId = Object.fromEntries((flow.nodes || []).map((n) => [n.id, n]));
  const out = {}; (flow.edges || []).forEach((e) => { (out[e.from] = out[e.from] || []).push(e); });
  const main = []; let cur = (flow.nodes || []).find((n) => n.type === 'start'); const seen = new Set();
  while (cur && !seen.has(cur.id)) { seen.add(cur.id); main.push(cur); const nx = (out[cur.id] || []).find((e) => (e.path || 'main') === 'main') || (out[cur.id] || [])[0]; cur = nx ? byId[nx.to] : null; }
  const branches = {}; (flow.edges || []).filter((e) => e.path === 'alternate' || e.path === 'exception').forEach((e) => { (branches[e.from] = branches[e.from] || []).push({ edge: e, node: byId[e.to] }); });
  return { main, branches };
}
function stProcessFlowRender() {
  const pf = st.pf; const can = stCan('author_automation'); const names = st.disc ? st.disc.srcNames : {};
  const has = pf.flow && pf.flow.nodes && pf.flow.nodes.length;
  const m = has ? (pf.edit ? pf.edit : stPfModel(pf.flow)) : null;
  const typeChip = { start: 'Start', end: 'End', activity: 'Activity', decision: 'Decision', validation: 'Check', gap: 'Not described' };
  const node = (n, i) => {
    if (n.type === 'start' || n.type === 'end') return `<div class="st-pf-term">${esc(n.label)}</div>`;
    const br = (m.branches[n.id] || []);
    const ed = pf.edit && n.type !== 'start' && n.type !== 'end';
    return `<div class="st-pf-node ${esc(n.type)}" data-node="${esc(n.id)}"><div class="st-row" style="justify-content:space-between"><span class="st-chip plain">${esc(typeChip[n.type] || n.type)}</span>${n.actor ? `<span class="st-muted">${esc(n.actor)}</span>` : ''}${n.added_by_user ? '<span class="st-chip plain">added by reviewer</span>' : ''}</div>
      ${ed ? `<input type="text" aria-label="Step name" value="${esc(n.label)}" oninput="st.pf.edit.main[${i}].label=this.value" style="margin-top:6px">` : `<div class="st-pf-label">${esc(n.label)}</div>`}
      ${ed ? `<div class="st-grid st-g2" style="margin-top:6px"><input type="text" aria-label="Inputs" placeholder="Inputs (comma separated)" value="${esc((n.inputs || []).join(', '))}" oninput="st.pf.edit.main[${i}].inputs=this.value.split(',').map((x)=>x.trim()).filter(Boolean)"><input type="text" aria-label="Expected outputs" placeholder="Expected outputs (comma separated)" value="${esc((n.outputs || []).join(', '))}" oninput="st.pf.edit.main[${i}].outputs=this.value.split(',').map((x)=>x.trim()).filter(Boolean)"></div>`
        : `${(n.inputs || []).length ? `<div class="st-muted">Inputs: ${esc(n.inputs.join(', '))}</div>` : ''}${(n.outputs || []).length ? `<div class="st-muted">Expected outputs: ${esc(n.outputs.join(', '))}</div>` : ''}`}
      ${(n.validations || []).length ? `<div class="st-muted">Validations: ${n.validations.map((v) => esc(v.text)).join('; ')}</div>` : ''}
      ${(n.conditions || []).length ? `<div class="st-muted">Condition: ${esc(n.conditions.map((c) => c.text).join('; '))}</div>` : ''}
      ${(n.requirements || []).length ? `<div class="st-muted">Requirements: ${esc(n.requirements.map((x) => x.key).filter(Boolean).join(', '))}</div>` : ''}
      ${n.source_ref ? stRef(n.source_ref, names) : ''}
      ${br.map((b) => `<div class="st-pf-branch ${esc(b.edge.path)}"><b>${b.edge.path === 'exception' ? 'Exception path' : 'Alternate path'}</b>${b.edge.label ? `: ${esc(b.edge.label)}` : ''} → ${esc((b.node || {}).label || '')}${(b.node || {}).type === 'gap' ? ' <span class="st-chip warn">not described</span>' : ''}</div>`).join('')}
      ${ed ? `<div class="st-row" style="margin-top:6px;gap:4px"><button class="st-btn sm ghost" aria-label="Move up" onclick="stPfMove(${i},-1)" ${i <= 1 ? 'disabled' : ''}>↑</button><button class="st-btn sm ghost" aria-label="Move down" onclick="stPfMove(${i},1)" ${i >= m.main.length - 2 ? 'disabled' : ''}>↓</button><button class="st-btn sm ghost" onclick="stPfAdd(${i})">+ Activity after</button><button class="st-btn sm ghost danger" onclick="stPfRemove(${i})">Remove</button></div>` : ''}</div>`;
  };
  _stEl('st-body').innerHTML = `<div class="st-row" style="margin-bottom:12px"><button class="st-btn ghost" onclick="st.pf=null;stGo('discovery')">← Test Discovery</button></div>
    <div class="st-head"><div><h1 class="st-h1">Process flow: ${esc(pf.process.name)}</h1><p class="st-sub">${esc((pf.flow || {}).note || 'A business process flow shows what the documents describe: activities, decisions, alternate and exception paths, inputs, expected outputs and validations. It is not an automated test.')}</p>
      <div class="st-row" style="gap:6px">${stChip(pf.process.review_status)}${pf.process.module ? `<span class="st-chip info plain">${esc(pf.process.module)}</span>` : ''}${pf.process.functional_area ? `<span class="st-chip plain">${esc(pf.process.functional_area)}</span>` : ''}${has ? `<span class="st-muted">${pf.flow.edited ? `edited · version ${pf.flow.version}` : 'generated from the process steps'}</span>` : ''}</div></div>
      <div class="st-row">${can && has && !pf.edit ? `<button class="st-btn" onclick="stPfEdit()">Edit</button>` : ''}${can && pf.edit ? `<button class="st-btn primary" onclick="stPfSave()">Save flow</button><button class="st-btn ghost" onclick="st.pf.edit=null;stProcessFlowRender()">Cancel</button>` : ''}
        ${can && !pf.edit ? `<button class="st-btn" onclick="stPfGenerate()">${has ? 'Regenerate' : 'Generate process flow'}</button>` : ''}${can && has && !pf.edit && pf.process.review_status === 'APPROVED' ? `<button class="st-btn primary" onclick="stGenerateFlow(${pf.pid})">Send to Flow Builder</button>` : ''}</div></div>
    ${has && !pf.edit && pf.process.review_status !== 'APPROVED' ? '<div class="st-msg show info st-notice">Approve the process in Test Discovery before sending it to the Flow Builder.</div>' : ''}
    ${has ? `<div class="st-card"><div class="st-pf">${m.main.map((n, i) => node(n, i)).join('<div class="st-pf-arrow" aria-hidden="true">↓</div>')}</div></div>`
      : stEmpty('No process flow yet', 'Generate a flow from the discovered steps. Decisions get an alternate path; steps the documents do not finish describing are marked "not described".', can ? '<button class="st-btn primary" onclick="stPfGenerate()">Generate process flow</button>' : '', 'grid')}`;
}
function stPfEdit() { const m = stPfModel(st.pf.flow); st.pf.edit = { main: m.main.map((n) => Object.assign({}, n)), branches: m.branches }; stProcessFlowRender(); }
function stPfMove(i, d) { const a = st.pf.edit.main; const j = i + d; if (j < 1 || j > a.length - 2) return; [a[i], a[j]] = [a[j], a[i]]; stProcessFlowRender(); }
function stPfAdd(i) { st.pf.edit.main.splice(i + 1, 0, { id: 'u' + Date.now().toString(36), type: 'activity', label: 'New activity', inputs: [], outputs: [], validations: [], added_by_user: true }); stProcessFlowRender(); }
async function stPfRemove(i) {
  const n = st.pf.edit.main[i];
  if ((st.pf.edit.branches[n.id] || []).length && !await uiConfirm('Remove this step and its alternate or exception path?', { danger: true })) return;
  st.pf.edit.main.splice(i, 1); delete st.pf.edit.branches[n.id]; stProcessFlowRender();
}
async function stPfSave() {
  const ed = st.pf.edit; const nodes = []; const edges = [];
  ed.main.forEach((n, i) => { nodes.push(n); if (i > 0) edges.push({ id: 'e' + (edges.length + 1), from: ed.main[i - 1].id, to: n.id, label: ed.main[i - 1].type === 'decision' ? 'Approved' : '', path: 'main' }); });
  Object.entries(ed.branches).forEach(([from, list]) => { if (!ed.main.some((n) => n.id === from)) return; list.forEach((b) => { if (b.node) { nodes.push(b.node); edges.push({ id: 'e' + (edges.length + 1), from, to: b.node.id, label: b.edge.label, path: b.edge.path }); } }); });
  try { const r = await stJson(`${_stBase()}/processes/${st.pf.pid}/process-flow`, { method: 'PUT', json: { flow: { nodes, edges } } }); st.pf.flow = r.flow; st.pf.edit = null; stProcessFlowRender(); stMsg(`Process flow saved (version ${r.flow.version}).`, 'ok'); }
  catch (e) { stMsg(e.message, 'bad'); }
}
async function stPfGenerate(force) {
  try { const r = await stJson(`${_stBase()}/processes/${st.pf.pid}/process-flow`, { json: { force: !!force } }); st.pf.flow = r.flow; stProcessFlowRender(); stMsg('Process flow generated from the discovered steps.', 'ok'); }
  catch (e) {
    if (/edited/.test(e.message) && !force && await uiConfirm('This process flow has been edited. Regenerating replaces your edits. Continue?', { title: 'Regenerate process flow', confirmLabel: 'Regenerate', danger: true })) return stPfGenerate(true);
    stMsg(e.message, 'bad');
  }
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
  catch (e) { stModalError(e.message); }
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
    st.discTab = 'docs';
    await stGo('discovery');
    const s = r.stats;
    stMsg(`${r.processes.length} process${r.processes.length === 1 ? '' : 'es'}${s.processes_reused ? ` (${s.processes_reused} already known)` : ''} and ${s.requirements_new || 0} new requirement${s.requirements_new === 1 ? '' : 's'} found (${s.mode === 'ai' ? 'AI-assisted' : 'rule-based'})${s.ai_status === 'unavailable' ? `. AI was not available: ${s.ai_reason || ''} Rule-based extraction was used instead.` : ''}${s.dropped_unsupported_steps ? `. ${s.dropped_unsupported_steps} AI step(s) dropped because their quote was not in the document.` : ''}`, s.ai_status === 'unavailable' ? 'warn' : 'ok');
  } catch (e) { stMsg(e.message, 'bad'); }
}
async function stReviewProcess(id, status) {
  try { await stJson(`${_stBase()}/processes/${id}/review`, { json: { status } }); stGo('discovery'); } catch (e) { stMsg(e.message, 'bad'); }
}
async function stDeleteProcess(id) {
  if (!await stAsk('Delete this discovered process?')) return;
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
  } catch (e) { stModalError(e.message); }
}

// ── Record & Create ─────────────────────────────────────────────────────────
async function stRecord(arg) {
  const sessions = (await stJson(`${_stBase()}/recorder/sessions`)).sessions;
  const can = stCan('author_automation');
  const recEnvs = stUsableEnvs();
  const live = sessions.find((s) => ['RECORDING', 'WAITING_FOR_EXTENSION'].includes(s.status));
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Record &amp; Create</h1><p class="st-sub">Record a business process in the browser with the QAVA Recorder extension, build a test step by step, generate one from a discovered process, or import an older test.</p></div></div>
    ${live && !arg ? `<div class="st-msg show info st-notice">A recording is still open: <b>${esc(live.name)}</b> (${esc(ST_STATUS_TEXT[live.status])}). <a href="#" onclick="stWatchRecording(${live.id});return false">Show it</a></div>` : ''}
    <div class="st-grid st-g21">
      <div class="st-card st-rec-card"><div class="st-card-head"><h3>${stSvg('rec', 'style="width:16px;height:16px;color:var(--st-primary)"')} Record in the browser</h3><span class="st-muted">QAVA Recorder for Chrome and Edge</span></div>
        <div class="st-steps-flow" style="margin:0 0 12px"><div class="now"><div><b>Start here</b><span>Choose where to record</span></div></div><div><div><b>Connect the recorder</b><span>Enter the one-time code</span></div></div><div><div><b>Record</b><span>Work through the process</span></div></div><div><div><b>Save</b><span>Steps land in the repository</span></div></div></div>
        ${recEnvs.length ? `<div class="st-grid st-g2"><div class="st-field" style="margin:0"><label for="st-rec-env">Environment</label><select id="st-rec-env">${recEnvs.map((e) => `<option value="${e.id}" ${e.id === st.envId ? 'selected' : ''}>${esc(e.name)} · ${esc(e.tier)} · ${esc(e.adapter.name)}${e.is_fixture ? ' · fixture' : ''}</option>`).join('')}</select></div>
          <div class="st-field" style="margin:0"><label for="st-rec-name">Recording name</label><input id="st-rec-name" type="text" placeholder="e.g. Create supplier invoice"></div></div>
          <p class="st-help">Captures clicks, typing, list choices and checks in that environment only. Passwords are never recorded: they become references to project secrets. PROD environments are not offered.</p>
          <div class="st-row" style="margin-top:10px"><button class="st-btn primary" onclick="stStartRecording()" ${can ? '' : 'disabled title="You need permission to author tests"'}><span class="st-rec"></span>Start recording</button><a href="#" onclick="stRecorderHelp();return false" class="st-muted">How to install the recorder</a></div>`
        : stEmpty('Register an environment first', 'Recording needs a DEV, TEST, UAT or sandbox environment with its address and approved hosts.', stCan('manage_automation_environments') ? `<button class="st-btn" onclick="stGo('environments')">Open Environments</button>` : '', 'env')}</div>
      <div class="st-stack">
        <div class="st-card"><h3>${stSvg('grid', 'style="width:16px;height:16px"')} Build without recording</h3><p class="st-muted" style="margin:0 0 10px">Start an empty test in the visual Flow Builder and add actions, checks, stages, decisions, loops and components.</p>
          <div class="st-row"><button class="st-btn dark" onclick="stNewTest('test')" ${can ? '' : 'disabled'}>New test</button><button class="st-btn" onclick="stNewTest('component')" ${can ? '' : 'disabled'}>New component</button></div></div>
        <div class="st-card"><h3>${stSvg('doc', 'style="width:16px;height:16px"')} Generate or import</h3><p class="st-muted" style="margin:0 0 10px">Generate an end-to-end flow from a process found in FDDs or SOPs, or bring in tests from the older Flow Builder.</p>
          <div class="st-row"><button class="st-btn" onclick="stGo('discovery')">Open Test Discovery</button>${can ? '<button class="st-btn ghost" onclick="stMigrateDialog()">Import older tests</button>' : ''}</div></div>
      </div>
    </div>
    <div id="st-rec-live" style="margin-top:16px"></div>
    <div class="st-card" style="margin-top:16px"><h3>Recent recordings <span class="st-muted">${sessions.length}</span></h3>${sessions.length ? `<table class="st-table"><tr><th>Name</th><th>Status</th><th>Captured events</th><th>Started</th><th></th></tr>${sessions.map((s) => `<tr><td><b>${esc(s.name)}</b></td><td>${stChip(s.status)}${s.paused && s.status === 'RECORDING' ? ' ' + stChip('PAUSED') : ''}</td><td class="st-num">${s.last_seq}</td><td class="st-muted">${stAgo(s.created_at)}</td>
      <td style="text-align:right">${s.status === 'RECORDING' || s.status === 'WAITING_FOR_EXTENSION' ? `<button class="st-btn sm" onclick="stWatchRecording(${s.id})">Open</button>` : s.test_id ? `<button class="st-btn sm ghost" onclick="stGo('builder', ${s.test_id})">Open test</button>` : ''}</td></tr>`).join('')}</table>` : '<div class="st-muted">No recordings yet. Your recordings and their status appear here.</div>'}</div>`;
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
    const open = ['RECORDING', 'WAITING_FOR_EXTENSION'].includes(s.status);
    const stage = s.status === 'WAITING_FOR_EXTENSION' ? 1 : s.status === 'RECORDING' ? 2 : s.status === 'FINISHED' ? 4 : 3;
    const flow = [['Started', 'Session open'], ['Connect the recorder', s.status === 'WAITING_FOR_EXTENSION' ? 'Waiting for the extension' : 'Connected'], ['Record', s.status === 'RECORDING' ? (s.paused ? 'Paused in the extension' : `${r.events} event${r.events === 1 ? '' : 's'} captured`) : s.status === 'WAITING_FOR_EXTENSION' ? 'Not started' : `${r.events} event${r.events === 1 ? '' : 's'} captured`], ['Save', s.status === 'FINISHED' ? 'Saved as a test' : s.status === 'DISCARDED' ? 'Discarded' : s.status === 'REVOKED' ? 'Stopped: access removed' : 'Not yet']];
    box.innerHTML = `<div class="st-card st-rec-card"><div class="st-card-head"><h3>${s.status === 'RECORDING' && !s.paused ? '<span class="st-dot run"></span>' : ''}Recording: ${esc(s.name)} ${stChip(s.status)}${s.paused && s.status === 'RECORDING' ? ' ' + stChip('PAUSED') : ''}</h3>
      <span class="st-muted">${open ? `Session expires ${stTime(s.expires_at)}` : ''}</span></div>
      <div class="st-steps-flow">${flow.map(([t, sub], i) => `<div class="${i < stage || (i === 3 && s.status === 'FINISHED') ? 'done' : i === stage ? 'now' : ''}"><div><b>${esc(t)}</b><span>${esc(sub)}</span></div></div>`).join('')}</div>
      ${s.status === 'WAITING_FOR_EXTENSION' ? `<div class="st-grid st-g2" style="margin-top:4px"><div><p style="font-size:13px;margin:0 0 6px;font-weight:500">Pairing code</p><div class="st-pair">${esc(code || s.pairing_code || '')}</div><p class="st-help">Works once, for this recording only, and expires with the session. QAVA never asks for your password in the extension.</p></div>
        <ol style="font-size:13px;line-height:1.85;margin:0;padding-left:18px"><li>Open the environment in Chrome or Edge with the QAVA Recorder extension installed (<a href="#" onclick="stRecorderHelp();return false">install guide</a>).</li>
        <li>Click the QAVA Recorder toolbar icon to open its side panel.</li><li>Enter your QAVA address and this code, then choose <b>Connect</b> and <b>Start recording</b>.</li><li>Work through the process. Use <b>Add check</b> in the panel to verify a value or a message.</li></ol></div>` : ''}
      <div class="st-grid st-g2" style="margin-top:12px"><div><b style="font-size:13px">Captured steps <span class="st-muted">${r.steps.length}</span></b><ol class="st-steps-live" id="st-rec-steps" style="margin-top:6px">${r.steps.map((x, i) => stRecStepRow(s.id, x, i, r.steps.length, open && stCan('author_automation'))).join('') || `<li class="st-muted">${s.status === 'WAITING_FOR_EXTENSION' ? 'Steps appear here as soon as the extension sends them.' : 'Waiting for the first action…'}</li>`}</ol></div>
      <div>${r.warnings.map((w) => `<div class="st-rec-item st-sev-medium">${esc(w)}</div>`).join('')}
        ${open ? `<div class="st-field" style="margin-top:8px"><label for="st-rec-save-name">Save as test named</label><input id="st-rec-save-name" type="text" value="${esc(s.name)}"></div>
        ${stCan('author_automation') ? `<div class="st-row" style="margin-bottom:10px"><span class="st-muted">Add between recorded steps:</span><button class="st-btn sm" onclick="stRecAddStep('api')">API request</button><button class="st-btn sm" onclick="stRecAddStep('check')">API check</button><button class="st-btn sm" onclick="stRecAddStep('save')">Save API value</button><button class="st-btn sm" onclick="stRecAddStep('until')">Wait until</button></div>` : ''}
        <div class="st-row"><button class="st-btn primary" onclick="stFinishRecording(${s.id})" ${r.events ? '' : 'disabled title="Nothing has been recorded yet"'}>■ Stop &amp; save test</button><button class="st-btn ghost danger" onclick="stDiscardRecording(${s.id})">Discard</button></div>
        <p class="st-help">You can also save from the extension's side panel. Either way the test opens in the Flow Builder.</p>` : s.test_id ? `<button class="st-btn" onclick="stGo('builder', ${s.test_id})">Open the saved test</button>` : ''}</div></div></div>`;
    st.recView = { id: s.id, steps: r.steps, edits: r.edits || {}, connections: r.connections || [] };
    if (!['RECORDING', 'WAITING_FOR_EXTENSION'].includes(s.status)) { clearInterval(st.recPoll); st.recPoll = null; }
  };
  st.recDraw = draw;
  await draw();
  st.recPoll = setInterval(() => { const n = _stEl('st-rec-save-name'); if (n && document.activeElement === n) return; draw(); }, 2000);
}
// One captured step in the Studio preview: edit, remove and reorder before saving.
// Edits use the extension's own edit document (order / removed / overrides).
function stRecStepRow(sid, x, i, n, can) {
  const f = x.element && x.element.fragility;
  const weak = f && (f.level === 'BROKEN' || f.level === 'FRAGILE');
  const val = x.takes_value && !x.secret && typeof x.value === 'string' ? ` <span class="st-muted">“${esc(x.value)}”</span>` : '';
  return `<li data-step="${esc(x.id)}"><span style="flex:1">${esc(x.description || x.label)}${x.description ? ` <span class="st-muted">(${esc(x.label)})</span>` : ''}${x.description ? '' : val}</span>${x.is_assertion ? '<span class="fb2-badge check">check</span>' : ''}${x.mutating ? '<span class="fb2-badge commit">changes data</span>' : ''}${x.secret ? '<span class="fb2-badge var">secret</span>' : ''}${x.window && x.window !== 'main' ? `<span class="fb2-badge win">${esc(x.window.replace(/_/g, ' '))}</span>` : ''}${x.inserted ? '<span class="fb2-badge added">added</span>' : ''}${weak ? `<span class="st-chip ${f.level === 'BROKEN' ? 'bad' : 'warn'}" title="${esc(f.reasons.join('; '))}">${f.level === 'BROKEN' ? 'not identified' : 'weak locator'}</span>` : ''}
    ${can ? `<span class="st-rec-ctl"><button class="st-btn sm ghost" aria-label="Move up" title="Move up" ${i ? '' : 'disabled'} onclick="stRecEdit('up', ${jsArg(x.id)})">↑</button><button class="st-btn sm ghost" aria-label="Move down" title="Move down" ${i < n - 1 ? '' : 'disabled'} onclick="stRecEdit('down', ${jsArg(x.id)})">↓</button><button class="st-btn sm ghost" aria-label="Edit step" title="Edit" onclick="${x.inserted ? `stRecAddStep(null, ${jsArg(x.id)})` : `stRecEditDialog(${jsArg(x.id)})`}">✎</button><button class="st-btn sm ghost danger" aria-label="Remove step" title="Remove" onclick="stRecEdit('remove', ${jsArg(x.id)})">✕</button></span>` : ''}</li>`;
}
async function stRecSaveEdits(edits) {
  const v = st.recView; if (!v) return;
  try { await stJson(`${_stBase()}/recorder/sessions/${v.id}/edits`, { method: 'PUT', json: { edits } }); if (st.recDraw) await st.recDraw(); }
  catch (e) { stMsg(e.message, 'bad'); }
}
function stRecEdit(op, stepId) {
  const v = st.recView; if (!v) return;
  const e = { order: v.steps.map((x) => x.id), removed: [...(v.edits.removed || [])], overrides: Object.assign({}, v.edits.overrides || {}), inserted: [...(v.edits.inserted || [])] };
  const i = e.order.indexOf(stepId);
  if (op === 'remove') { if (/^i\d+$/.test(stepId)) e.inserted = e.inserted.filter((x) => x.id !== stepId); else e.removed.push(stepId); e.order.splice(i, 1); }
  else { const j = op === 'up' ? i - 1 : i + 1; if (j < 0 || j >= e.order.length) return; [e.order[i], e.order[j]] = [e.order[j], e.order[i]]; }
  stRecSaveEdits(e);
}
function stRecEditDialog(stepId) {
  const v = st.recView; const x = v && v.steps.find((y) => y.id === stepId); if (!x) return;
  stModal(`<h3>Edit recorded step</h3><p class="st-sub">${esc(x.label)}</p>
    <div class="st-field"><label for="rec-ed-desc">Description (shown in reports)</label><input id="rec-ed-desc" type="text" value="${esc(x.description || '')}" placeholder="e.g. Submit the invoice"></div>
    ${x.takes_value ? (x.secret ? '<div class="st-help">This value is a secret reference and cannot be replaced by typed text.</div>' : `<div class="st-field"><label for="rec-ed-val">${x.is_assertion ? 'Expected value' : 'Value'}</label><input id="rec-ed-val" type="text" value="${esc(typeof x.value === 'string' ? x.value : '')}"></div>`) : ''}
    ${x.is_assertion && x.takes_value ? `<div class="st-field"><label for="rec-ed-match">Match</label><select id="rec-ed-match">${['equals', 'contains', 'regex'].map((m) => `<option ${m === (x.match || 'contains') ? 'selected' : ''}>${m}</option>`).join('')}</select></div>` : ''}
    <label class="st-row" style="font-size:13px"><input type="checkbox" id="rec-ed-mut" ${x.mutating ? 'checked' : ''}> This step changes business data (it is never retried automatically)</label>
    <div class="st-row" style="margin-top:10px"><button class="st-btn primary" onclick="stRecEditApply(${jsArg(stepId)})">Apply</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
function stRecEditApply(stepId) {
  const v = st.recView; if (!v) return;
  const o = { description: _stEl('rec-ed-desc').value.trim(), mutating: _stEl('rec-ed-mut').checked };
  if (_stEl('rec-ed-val')) o.value = _stEl('rec-ed-val').value;
  if (_stEl('rec-ed-match')) o.match = _stEl('rec-ed-match').value;
  const e = { order: v.steps.map((x) => x.id), removed: [...(v.edits.removed || [])], overrides: Object.assign({}, v.edits.overrides || {}, { [stepId]: Object.assign({}, (v.edits.overrides || {})[stepId] || {}, o) }) };
  stCloseModal(); stRecSaveEdits(e);
}
function stRecorderHelp() {
  stModal(`<h3>Install the QAVA Recorder</h3><p class="st-sub">The recorder is a Chrome and Edge extension. It records only the hosts of the environment you choose, and only while a recording is open.</p>
    <ol style="font-size:13px;line-height:1.9;margin:0 0 6px;padding-left:18px"><li>In Chrome open <span class="st-mono">chrome://extensions</span> (Edge: <span class="st-mono">edge://extensions</span>) and turn on <b>Developer mode</b>.</li>
      <li>Choose <b>Load unpacked</b> and select the <span class="st-mono">extension/qava-recorder</span> folder from the QAVA distribution.</li>
      <li>Pin <b>QAVA Recorder</b> to the toolbar and click it to open its side panel.</li>
      <li>Managed devices: IT can force-install it with the <span class="st-mono">ExtensionInstallForcelist</span> policy (see <span class="st-mono">extension/qava-recorder/README.md</span>).</li></ol>
    <div class="st-row"><button class="st-btn primary" onclick="stCloseModal()">Got it</button></div>`);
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
  if (!await stAsk('Discard this recording?')) return;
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
  if (!name) return stModalError('Enter a name');
  try {
    const t = await stJson(`${_stBase()}/tests`, { json: { name, kind, application: _stEl('st-new-app').value, folder: _stEl('st-new-folder').value.trim() } });
    stCloseModal(); stGo('builder', t.id);
  } catch (e) { stModalError(e.message); }
}

// ── Test Repository / Components ────────────────────────────────────────────
// Filters (search text, state, folder, sort) are module state kept per kind, so
// they survive opening a record and coming back, and Components never inherits
// the Test Repository's filters. They never go into the URL.
function stRepoSet(kind, patch) {
  const rs = st.repo[kind]; const qEl = _stEl('st-repo-q');
  if (qEl) rs.q = qEl.value;
  Object.assign(rs, patch || {});
  return stRepository(kind);
}
async function stRepository(kind, q) {
  st.repoKind = kind;
  const rs = st.repo[kind] || st.repo.test;
  if (q !== undefined) rs.q = q || '';
  q = rs.q;
  const params = new URLSearchParams({ kind, q: q || '', state: rs.state || '', folder: rs.folder || '', sort: rs.sort || 'updated' });
  const r = await stJson(`${_stBase()}/tests?${params}`);
  const isComp = kind === 'component';
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">${isComp ? 'Components' : 'Test Repository'}</h1><p class="st-sub">${isComp ? 'Reusable business actions and subflows. Change a component once and every test that calls it picks up the change; the impact is shown before you approve.' : 'Every versioned test in this project. Editing an approved test creates a new draft version; the approved version keeps running until the draft is approved.'}</p></div>
      ${stCan('author_automation') && !isComp && r.total ? '<button class="st-btn" onclick="stMigrateDialog()">Import older tests</button>' : ''}
      ${stCan('author_automation') && r.total ? `<button class="st-btn dark" onclick="stNewTest(${jsArg(kind)})">New ${isComp ? 'component' : 'test'}</button>` : ''}</div>
    <div class="st-split"><div class="st-card"><h3>Folders</h3><div class="st-folders">
      <a href="#" class="${!rs.folder ? 'on' : ''}" onclick="stRepoSet(${jsArg(kind)}, {folder: ''});return false"><span>All ${isComp ? 'components' : 'tests'}</span><em>${r.total}</em></a>
      ${r.folders.map((f) => `<a href="#" class="${rs.folder === f ? 'on' : ''}" onclick="stRepoSet(${jsArg(kind)}, {folder: ${jsArg(f)}});return false"><span>${esc(f)}</span><em>${(r.folder_counts || {})[f] || 0}</em></a>`).join('')}
      ${r.folders.length ? '' : '<div class="st-muted" style="padding:6px 2px">No folders yet. Set a folder when you create or import a test.</div>'}</div></div>
    <div class="st-card"><div class="st-card-head"><div class="st-seg" aria-label="Filter by state">${[['', 'Any state'], ['DRAFT', 'Draft'], ['IN_REVIEW', 'In review'], ['APPROVED', 'Approved'], ['RETIRED', 'Retired']].map(([s, l]) => `<button class="${(rs.state || '') === s ? 'active' : ''}" onclick="stRepoSet(${jsArg(kind)}, {state: ${jsArg(s)}})">${esc(l)}</button>`).join('')}</div>
      <div class="st-row"><div class="st-search" style="width:300px;max-width:100%">${stSvg('search')}<input id="st-repo-q" type="search" placeholder="Search by name, ID or tag (Enter)" aria-label="Search" value="${esc(q || '')}" onkeydown="if(event.key==='Enter')stRepository(${jsArg(kind)}, this.value)"></div>
      <select id="st-repo-sort" aria-label="Sort by" title="Sort by" onchange="stRepoSet(${jsArg(kind)}, {sort: this.value})">${[['updated', 'Recently updated'], ['created', 'Recently created'], ['name', 'Name A–Z'], ['key', 'ID'], ['state', 'State'], ['last_run', 'Last run']].map(([k, l]) => `<option value="${k}" ${(rs.sort || 'updated') === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <span class="st-muted">${r.tests.length} ${isComp ? 'component' : 'test'}${r.tests.length === 1 ? '' : 's'}</span></div></div>
      ${r.tests.length ? `<div class="st-scroll"><table class="st-table"><tr><th>ID</th><th>Name</th><th>Application</th><th>State</th><th>Version</th><th>Steps</th><th>${isComp ? 'Used by' : 'Checks'}</th>${isComp ? '' : '<th>Last run</th>'}<th>Updated</th></tr>
        ${r.tests.map((t) => `<tr class="click ${t.last_run && (t.last_run.status === 'FAILED' || t.last_run.status === 'BLOCKED') ? 'st-row-bad' : ''}" tabindex="0" data-rec="${Number(t.id)}" onclick="stGo('builder', ${t.id})" onkeydown="if(event.key==='Enter')this.click()"><td class="st-mono">${esc(t.test_key)}</td><td><b>${esc(t.name)}</b>${t.is_system ? ' <span class="st-chip plain">Built-in</span>' : ''}${t.review_status === 'NEEDS_REVIEW' ? ' ' + stChip('NEEDS_REVIEW') : ''}
          <div class="st-muted">${[t.folder, t.origin && t.origin !== 'manual' ? t.origin : ''].filter(Boolean).map(esc).join(' · ')}</div>${t.errors.length ? `<div class="st-muted" style="color:#b45309">${t.errors.length} issue${t.errors.length > 1 ? 's' : ''} to fix before review</div>` : ''}</td>
          <td class="st-muted">${esc((st.meta.adapters.find((a) => a.key === t.application_type) || {}).name || t.application_type)}</td><td>${stChip(t.state)}</td>
          <td class="st-num">v${t.latest_version}${t.approved_version && t.approved_version !== t.latest_version ? `<div class="st-muted">v${t.approved_version} approved</div>` : ''}</td><td class="st-num">${t.steps}</td>
          <td>${isComp ? `<span class="st-num">${t.used_by_count || 0}</span> <span class="st-muted">test${t.used_by_count === 1 ? '' : 's'}</span>` : t.assertions ? `<span class="st-num">${t.assertions}</span>` : '<span class="st-chip warn">none</span>'}</td>${isComp ? '' : `<td>${t.last_run ? stChip(t.last_run.status) : '<span class="st-muted">never</span>'}</td>`}
          <td class="st-muted">${stAgo(t.updated_at)}</td></tr>`).join('')}</table></div>`
        : (q || rs.state || rs.folder) ? stEmpty('Nothing matches', 'Change the search, the state filter or the folder.', `<button class="st-btn" onclick="stRepoSet(${jsArg(kind)}, {q: '', state: '', folder: ''})">Clear filters</button>`, 'search')
        : stEmpty(isComp ? 'No components yet' : 'No tests yet', isComp ? 'Open a test and choose More… › Make component from steps, or create one.' : 'Record a process, build a test in the Flow Builder, or import older tests.', stCan('author_automation') ? `<button class="st-btn dark" onclick="stNewTest(${jsArg(kind)})">New ${isComp ? 'component' : 'test'}</button>` : '', isComp ? 'comp' : 'tests')}</div></div>`;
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
    ${flows.length + tests.length ? `<div class="st-scroll" style="max-height:46vh"><table class="st-table"><tr><th>Older test</th><th>Imported as</th><th></th></tr>${flows.join('')}${tests.join('')}</table></div>` : stEmpty('Nothing to import', 'This project has no tests in the older Flow Builder or test-case automation formats.', '', 'tests')}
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
  ['Navigation', [['navigate', 'Open page'], ['sign_in', 'Sign in (environment user)'], ['click', 'Click'], ['double_click', 'Double-click'], ['right_click', 'Right-click'], ['hover', 'Hover'], ['press_key', 'Press key']]],
  ['Page interactions', [['scroll', 'Scroll page or list'], ['scroll_into_view', 'Scroll to element'], ['drag_drop', 'Drag and drop'], ['download', 'Download file'], ['handle_dialog', 'Answer browser dialog']]],
  ['Enter data', [['fill', 'Enter text'], ['select', 'Select option'], ['check', 'Tick checkbox'], ['uncheck', 'Untick checkbox'], ['clear', 'Clear field'], ['upload_file', 'Upload file']]],
  ['Verify', [['assert_visible', 'Verify visible'], ['assert_text', 'Verify text / status'], ['assert_value', 'Verify field value'], ['assert_hidden', 'Verify not shown'], ['assert_enabled', 'Verify enabled'], ['assert_url', 'Verify page URL'], ['assert_count', 'Verify number of rows'], ['assert_variable', 'Verify saved value']]],
  ['Wait & capture', [['wait_visible', 'Wait until visible'], ['wait_hidden', 'Wait until gone'], ['wait_idle', 'Wait for page to settle'], ['wait_seconds', 'Pause'], ['screenshot', 'Capture screenshot'], ['extract_text', 'Save text to variable'], ['set_variable', 'Set variable']]],
  ['Windows & tabs', [['wait_for_window', 'Wait for new window'], ['switch_window', 'Switch to window'], ['close_window', 'Close window']]],
  ['API & integration', [['api_request', 'Call API (REST / SOAP)'], ['assert_response', 'Verify API response'], ['extract_response', 'Save API value to variable'], ['@until', 'Wait until (poll)']]],
  ['Flow control', [['@group', 'Stage'], ['@if', 'Decision (if / else)'], ['@loop', 'Repeat (loop)'], ['@try', 'Try with recovery'], ['@comment', 'Comment']]],
];
function fbTemplate(key) {
  const id = 'n_' + Math.random().toString(16).slice(2, 12);
  if (key === '@group') return { id, type: 'group', name: 'New stage', children: [] };
  if (key === '@if') return { id, type: 'if', description: 'Decision', condition: { kind: 'element_visible', target: { candidates: [] } }, then: [], else: [] };
  if (key === '@loop') return { id, type: 'loop', mode: 'times', count: 2, max_iterations: 50, children: [] };
  if (key === '@try') return { id, type: 'try', description: 'Try', children: [], recovery: [] };
  if (key === '@until') return { id, type: 'loop', mode: 'until', description: 'Wait until the result is ready', interval_seconds: 10, timeout_seconds: 300, condition: { kind: 'variable_equals', variable: 'status', equals: '' }, children: [] };
  if (key === 'api_request') return { id, type: 'step', action: key, params: { connection: ((st.ed && st.ed.connections) || [])[0] || '', method: 'GET', path: '', body_type: 'none' } };
  if (key === 'assert_response') return { id, type: 'step', action: key, match: 'equals', value: { kind: 'literal', value: '' }, params: { source: 'json', path: '' } };
  if (key === 'extract_response') return { id, type: 'step', action: key, variable: '', params: { source: 'json', path: '' } };
  if (key === 'wait_for_window') return { id, type: 'step', action: key, value: { kind: 'literal', value: 'window_2' } };
  if (key === 'switch_window') return { id, type: 'step', action: key, value: { kind: 'literal', value: 'main' } };
  if (key === 'scroll') return { id, type: 'step', action: key, value: { kind: 'literal', value: 'down' } };
  if (key === 'handle_dialog') return { id, type: 'step', action: key, value: { kind: 'literal', value: 'accept' }, params: {} };
  if (key === 'download') return { id, type: 'step', action: key, target: { candidates: [], description: '' }, params: {} };
  if (key === 'drag_drop') return { id, type: 'step', action: key, target: { candidates: [], description: '' }, params: { to: { candidates: [], description: '' } } };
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
  if (n.type === 'loop' && n.mode === 'until') return 'Wait until a condition is met';
  if (ST_API_ACTIONS.includes(n.action)) return stApiDescribe(n);
  const meta = fbMeta(n.action) || { label: n.action };
  const tgt = n.target || {};
  let what = tgt.description || '';
  if (!what && tgt.object_id) { const o = (st.ed.objects || []).find((x) => x.id === tgt.object_id); what = o ? o.name : `object #${tgt.object_id}`; }
  if (!what && tgt.candidates && tgt.candidates.length) what = String(tgt.candidates[0].value).split(':').slice(-1)[0];
  const v = n.value || {};
  const shown = v.kind === 'literal' ? (v.value !== '' ? ` '${v.value}'` : '') : v.kind === 'variable' ? ` ⟨${v.name}⟩` : v.kind === 'secret' ? ' ⟨secret⟩' : v.kind === 'generated' ? ` ⟨${v.pattern}⟩` : '';
  const params = n.params && !ST_INTERACTION.includes(n.action) ? Object.values(n.params).map((p) => p.kind === 'literal' ? p.value : `⟨${p.name}⟩`).filter(Boolean).join(' · ') : '';
  return `${meta.label}${what ? ' ' + what : ''}${shown}${params ? ' — ' + params : ''}`;
}
async function stBuilder(testId) {
  if (!testId && st.ed) testId = st.ed.test.id;
  if (!testId) {
    _stEl('st-body').innerHTML = `<div class="st-head"><div><h1 class="st-h1">Flow Builder</h1><p class="st-sub">Open a test or component from the repository, or create one.</p></div></div>
      <div class="st-empty"><b>No test open</b><button class="st-btn" onclick="stGo('tests')">Open Test Repository</button> <button class="st-btn" onclick="stGo('components')">Open Components</button> ${stCan('author_automation') ? '<button class="st-btn dark" onclick="stNewTest(\'test\')">New test</button>' : ''}</div>`;
    return;
  }
  const [t, objs, comps, ds, secrets, conns] = await Promise.all([stJson(`${_stBase()}/tests/${testId}`), stJson(`${_stBase()}/objects`),
    stJson(`${_stBase()}/tests?kind=component`), stJson(`${_stBase()}/datasets`), stJson(`${_stBase()}/secrets`),
    stJson(`${_stBase()}/connections`).catch(() => ({ connections: [] }))]);
  const saved = JSON.stringify(t.definition);
  st.ed = { test: t, defn: JSON.parse(saved), sel: null, dirty: false, view: st.ed && st.ed.test.id === t.id ? st.ed.view : 'canvas',
    objects: objs.objects, components: comps.tests.filter((c) => c.id !== t.id), datasets: ds.datasets, secrets: secrets.secrets, errors: t.errors,
    connRows: conns.connections, connections: [...new Set(conns.connections.map((c) => c.name))],
    hist: [saved], hi: 0, savedJson: saved };
  st.recKind = t.kind; st.recLabel = t.test_key;
  fbRender();
}
// Undo / redo: a snapshot after every change; typing into one field within a
// moment collapses into one step. Going back to the saved state clears "Unsaved".
function fbSnap(coalesce) {
  const e = st.ed; const j = JSON.stringify(e.defn);
  if (j === e.hist[e.hi]) return;
  const now = Date.now();
  if (coalesce && e.lastEdit && now - e.lastEdit < 900 && e.hi === e.hist.length - 1 && e.hi > 0) e.hist[e.hi] = j;
  else { e.hist = e.hist.slice(0, e.hi + 1); e.hist.push(j); if (e.hist.length > 100) e.hist.shift(); e.hi = e.hist.length - 1; }
  e.lastEdit = coalesce ? now : 0;
}
function fbUndoRedo(d) {
  const e = st.ed; if (!e || e.ro) return;
  const j = e.hi + d; if (j < 0 || j >= e.hist.length) return;
  e.hi = j; e.lastEdit = 0; e.defn = JSON.parse(e.hist[j]);
  if (e.sel && !fbFind(e.sel)) e.sel = null;
  e.dirty = e.hist[j] !== e.savedJson;
  fbRender();
  stMsg(d < 0 ? 'Undone' : 'Redone', 'info');
}
document.addEventListener('keydown', (ev) => {
  if (st.area !== 'builder' || !st.ed || _stEl('st-modal')) return;
  const inField = /^(INPUT|TEXTAREA|SELECT)$/.test((ev.target && ev.target.tagName) || '') || (ev.target && ev.target.isContentEditable);
  const mod = ev.ctrlKey || ev.metaKey;
  if (mod && !inField && ev.key.toLowerCase() === 'z') { ev.preventDefault(); fbUndoRedo(ev.shiftKey ? 1 : -1); }
  else if (mod && !inField && ev.key.toLowerCase() === 'y') { ev.preventDefault(); fbUndoRedo(1); }
  else if (mod && ev.key.toLowerCase() === 's' && !st.ed.ro) { ev.preventDefault(); fbSave(); }
  else if (ev.key === 'Escape' && !inField && st.ed.sel) { st.ed.sel = null; fbRender(); }
});
function fbStats() {
  let steps = 0, checks = 0, data = 0;
  const walk = (ns) => ns.forEach((n) => { if (n.type === 'step') { steps++; const m = fbMeta(n.action) || {}; if (m.is_assertion && !n.disabled) checks++; if (n.mutating) data++; } ['children', 'then', 'else', 'recovery'].forEach((k) => n[k] && walk(n[k])); });
  walk(st.ed.defn.nodes);
  return { steps, checks, data };
}
function fbRender() {
  const e = st.ed, t = e.test, ro = t.is_system || !stCan('author_automation') || t.state === 'RETIRED';
  e.ro = ro;
  const appName = (st.meta.adapters.find((a) => a.key === (e.defn.application || t.application_type)) || {}).name || '';
  _stEl('st-body').innerHTML = `
    <div class="st-row st-backrow">${stBackHtml()}</div>
    <div class="st-head"><div><h1 class="st-h1"><span class="st-mono st-muted">${esc(t.test_key)}</span> ${esc(t.name)} ${stChip(t.state)} ${t.review_status === 'NEEDS_REVIEW' ? stChip('NEEDS_REVIEW') : ''}</h1>
      <p class="st-sub">${t.kind === 'component' ? 'Reusable component' : 'Test'} · ${esc(appName)} · version ${t.latest_version}${t.approved_version ? ` (v${t.approved_version} approved)` : ''} · ${t.assertions} check${t.assertions === 1 ? '' : 's'}${t.kind === 'component' && t.used_by ? ` · used by ${t.used_by.length} test${t.used_by.length === 1 ? '' : 's'}` : ''}
      ${t.source_refs && t.source_refs.length ? ` · traced to ${t.source_refs.length} source line${t.source_refs.length === 1 ? '' : 's'}` : ''}</p>
      ${!ro && stCan('approve_automation') && t.state === 'IN_REVIEW' && fbSelfApprovalBlocked(t) ? '<p class="st-help" id="fb-self-approval">You edited or submitted this version, so someone else has to approve it.</p>' : ''}</div>
      <div class="st-row">${t.kind === 'test' ? `<button class="st-btn primary" onclick="fbRunDialog()" ${stCan('run_automation') ? '' : 'disabled'}>▶ Run</button>` : ''}
        ${!ro ? `<button class="st-btn dark" id="fb-save" onclick="fbSave()">Save version</button>` : ''}
        <select class="st-btn" style="width:auto" onchange="fbMore(this.value);this.value=''" aria-label="More actions"><option value="">More…</option>
          ${!ro && t.state === 'DRAFT' ? '<option value="submit">Submit for review</option>' : ''}${!ro && stCan('approve_automation') && t.state === 'IN_REVIEW' ? (fbSelfApprovalBlocked(t) ? '<option value="approve" disabled>Approve (needs a different reviewer)</option>' : '<option value="approve">Approve</option>') : ''}
          ${!ro && stCan('approve_automation') && t.state === 'IN_REVIEW' ? '<option value="reject">Send back to draft</option>' : ''}
          <option value="versions">Version history &amp; compare</option>${t.kind === 'test' ? '<option value="guide">Training guide</option><option value="history">Run history</option>' : ''}
          ${!ro ? '<option value="params">Parameters</option><option value="extract">Make component from steps</option><option value="parameterise">Turn typed values into test data</option>' : ''}
          ${!ro && t.kind === 'test' ? '<option value="variants">Draft negative &amp; boundary variants</option>' : ''}
          ${stCan('author_automation') ? '<option value="duplicate">Duplicate</option>' : ''}${!ro ? '<option value="retire">Retire</option>' : t.state === 'RETIRED' && stCan('author_automation') ? '<option value="restore">Restore</option>' : ''}
          ${stCan('author_automation') && !t.is_system ? `<option value="delete" ${(t.delete_blockers || []).length ? `title="${esc('Cannot delete: ' + t.delete_blockers.join('; '))}"` : ''}>Delete…</option>` : ''}
        </select></div></div>
    ${ro && t.is_system ? '<div class="st-msg show info">This built-in component is maintained by QAVA. Credentials come from the selected environment at run time and are never stored in it.</div>' : ''}
    ${(e.errors || []).length ? `<div class="st-msg show bad"><b>${e.errors.length} issue${e.errors.length > 1 ? 's' : ''} to fix before review:</b> ${e.errors.slice(0, 4).map(esc).join(' · ')}</div>` : ''}
    <div class="fb2"><div class="fb2-toolbar"><div class="st-tabs" role="tablist" style="margin:0;border:0">${['canvas', 'steps', 'code'].map((v) => `<button role="tab" aria-selected="${e.view === v}" class="${e.view === v ? 'active' : ''}" onclick="st.ed.view=${jsArg(v)};fbRender()">${{ canvas: 'Canvas', steps: 'Step list', code: 'Technical view' }[v]}</button>`).join('')}</div>
      ${!ro ? `<span class="fb2-sep"></span><button class="st-btn sm ghost" onclick="fbUndoRedo(-1)" ${e.hi > 0 ? '' : 'disabled'} title="Undo (Ctrl+Z)" aria-label="Undo">${stSvg('undo')}Undo</button><button class="st-btn sm ghost" onclick="fbUndoRedo(1)" ${e.hi < e.hist.length - 1 ? '' : 'disabled'} title="Redo (Ctrl+Y)" aria-label="Redo">${stSvg('redo')}Redo</button>` : ''}
      <span class="st-spacer" style="flex:1"></span><span class="fb2-stats" id="fb-stats"></span><span id="fb-dirty" class="${e.dirty ? 'dirty' : ''}">${e.dirty ? 'Unsaved changes' : 'Saved'}</span></div>
      ${e.view === 'code' ? fbCodeView() : `<div class="fb2-palette" aria-label="Action library">${fbPalette()}</div>
      <div class="fb2-canvas" id="fb-canvas">${e.view === 'steps' ? fbStepsView() : ''}</div>
      <div class="fb2-inspector" id="fb-inspector">${fbInspector()}</div>`}</div>`;
  if (e.view === 'canvas') fbMountCanvas(); else fbUnmountCanvas();
  fbStatsRender();
  fbPaletteFilter();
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
function fbStatsRender() {
  const s = fbStats(), el = _stEl('fb-stats'); if (!el) return;
  el.innerHTML = `<span><b>${s.steps}</b> step${s.steps === 1 ? '' : 's'}</span><span ${s.checks ? '' : 'style="color:#b45309"'}><b>${s.checks}</b> check${s.checks === 1 ? '' : 's'}</span>${s.data ? `<span><b>${s.data}</b> change data</span>` : ''}`;
}
function fbPaletteFilter() {
  const q = ((st.fbPalQ || '')).toLowerCase().trim();
  const box = document.querySelector('.fb2-palette'); if (!box) return;
  box.querySelectorAll('.fb2-pi').forEach((el) => el.classList.toggle('hide', !!q && !el.textContent.toLowerCase().includes(q)));
  box.querySelectorAll('details').forEach((d) => { if (q) d.open = true; d.hidden = !!q && !d.querySelector('.fb2-pi:not(.hide)'); });
  const none = _stEl('fb-pal-none'); if (none) none.hidden = !q || !!box.querySelector('.fb2-pi:not(.hide)');
}
function fbPalette() {
  if (st.ed.ro) return '<div class="st-muted" style="padding:6px">Read-only. This test cannot be edited here.</div>';
  const app = st.ed.defn.application || st.ed.test.application_type;
  const ad = st.meta.adapters.find((a) => a.key === app);
  st.fbPalClosed = st.fbPalClosed || {};
  const grp = (name, inner) => `<details ${st.fbPalClosed[name] ? '' : 'open'} ontoggle="st.fbPalClosed[${jsArg(name)}]=!this.open"><summary>${esc(name)}</summary>${inner}</details>`;
  const item = (k, label, ic, title, extra) => `<div class="fb2-pi" draggable="true" tabindex="0" data-new="${esc(k)}" ondblclick="fbAppend(${jsArg(k)})" onkeydown="if(event.key==='Enter'){event.preventDefault();fbAppend(${jsArg(k)})}" title="${esc(title || 'Drag onto the canvas, or double-click (Enter) to add at the end')}"><i style="background:${ic[1]}">${ic[0]}</i>${esc(label)}${extra || ''}</div>`;
  let html = `<div class="st-search">${stSvg('search')}<input type="search" id="fb-pal-q" placeholder="Find an action" aria-label="Find an action" value="${esc(st.fbPalQ || '')}" oninput="st.fbPalQ=this.value;fbPaletteFilter()"></div>
    <div id="fb-pal-none" class="st-muted" style="padding:6px 4px" hidden>No action matches.</div>`;
  html += FB_PALETTE.map(([g, items]) => grp(g, items.map(([k, label]) => {
    const ic = k.startsWith('@') ? { '@group': ['▭', '#4f46e5'], '@if': ['◇', '#f59e0b'], '@loop': ['↻', '#059669'], '@try': ['⚑', '#b45309'], '@comment': ['✎', '#a16207'], '@until': ['⏳', '#b45309'] }[k] : (ST_ICON[k] || ['•', '#475569']);
    return item(k, label, ic);
  }).join(''))).join('');
  if (ad && ad.actions.length) html += grp(ad.name, ad.actions.map((a) => item(a.action, a.label, ['◆', '#c74634'], a.description || a.label, a.status !== 'IMPLEMENTED_TESTED' ? '<small class="fb2-pi-note">Live check pending</small>' : '')).join(''));
  const comps = st.ed.components;
  html += grp('Components', comps.length ? comps.map((c) => item('@comp:' + c.id, c.name, ['▣', '#9333ea'], `Reusable component ${c.test_key}: drag onto the canvas or double-click`)).join('') : '<div class="st-muted" style="padding:0 4px 6px">None yet. Select steps and use More… › Make component.</div>');
  return html;
}
function fbStepsView() {
  const rows = [];
  const walk = (nodes, prefix, depth) => nodes.forEach((n, i) => {
    const p = `${prefix}${i + 1}`;
    rows.push(`<tr class="click" tabindex="0" data-f2-key="fb-step-${esc(n.id)}" onclick="fbSelect(${jsArg(n.id)})" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();this.click()}" ${st.ed.sel === n.id ? 'aria-current="true" style="background:#fff1f2"' : ''}><td class="st-mono">${p}${st.ed.sel === n.id ? '<span class="st-sr"> (selected)</span>' : ''}</td><td style="padding-left:${8 + depth * 16}px">${esc(n.type === 'step' ? fbDescribe(n) : n.type === 'comment' ? n.text : fbDescribe(n) || n.type)}</td><td class="st-muted">${esc(n.type === 'step' ? n.action : n.type)}</td><td>${n.mutating ? '<span class="fb2-badge commit">changes data</span>' : ''}</td></tr>`);
    ['children', 'then', 'else', 'recovery'].forEach((k) => { if (n[k] && n[k].length) walk(n[k], `${p}.${k === 'children' ? '' : k + '.'}`, depth + 1); });
  });
  walk(st.ed.defn.nodes, '', 0);
  return rows.length ? `<table class="st-table" style="background:#fff"><tr><th>#</th><th>Step</th><th>Action</th><th></th></tr>${rows.join('')}</table>` : stEmpty('No steps yet', 'Drag actions from the library, or double-click one to add it.', '', 'grid');
}
function fbCodeView() {
  return `<div style="grid-column:1/-1;padding:12px"><p class="st-muted">The canonical <span class="st-mono">qava.flow/1</span> definition, for automation engineers. Functional users never need this view.</p>
    <textarea id="fb-json" class="fb2-json" ${st.ed.ro ? 'readonly' : ''}>${esc(JSON.stringify(st.ed.defn, null, 2))}</textarea>
    ${st.ed.ro ? '' : '<div class="st-row" style="margin-top:8px"><button class="st-btn" onclick="fbApplyJson()">Apply to canvas</button></div>'}</div>`;
}
function fbApplyJson() {
  try { const d = JSON.parse(_stEl('fb-json').value); if (!Array.isArray(d.nodes)) throw new Error('nodes must be a list'); st.ed.defn = d; fbDirty(); st.ed.view = 'canvas'; fbRender(); }
  catch (e) { stModalError('Not valid: ' + e.message); }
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
function fbDirty(coalesce) {
  fbSnap(coalesce);
  st.ed.dirty = JSON.stringify(st.ed.defn) !== st.ed.savedJson;
  const d = _stEl('fb-dirty'); if (d) { d.textContent = st.ed.dirty ? 'Unsaved changes' : 'Saved'; d.classList.toggle('dirty', st.ed.dirty); }
}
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
  const on = () => canvas.classList.add('dragging'), off = () => { canvas.classList.remove('dragging'); canvas.querySelectorAll('.fb2-drop.over').forEach((x) => x.classList.remove('over')); };
  document.querySelectorAll('.fb2-pi[data-new]').forEach((el) => { if (el.dataset.wired) return; el.dataset.wired = '1';
    el.addEventListener('dragstart', (ev) => { ev.dataTransfer.setData('text/plain', 'new:' + el.dataset.new); ev.dataTransfer.effectAllowed = 'copy'; const c = _stEl('fb-canvas'); if (c) c.classList.add('dragging'); });
    el.addEventListener('dragend', () => { const c = _stEl('fb-canvas'); if (c) c.classList.remove('dragging'); }); });
  canvas.querySelectorAll('[data-node][draggable]').forEach((el) => { el.addEventListener('dragstart', (ev) => { ev.stopPropagation(); ev.dataTransfer.setData('text/plain', 'move:' + el.dataset.node); ev.dataTransfer.effectAllowed = 'move'; on(); }); el.addEventListener('dragend', off); });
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
  fbDirty(true);
  const keep = document.activeElement && document.activeElement.id;
  if (st.ed.view === 'canvas') fbUpdateCanvas();
  else { const canvas = _stEl('fb-canvas'); if (canvas) { const top = canvas.scrollTop; canvas.innerHTML = fbStepsView(); canvas.scrollTop = top; fbWireDnD(); } }
  fbStatsRender();
  if (keep && _stEl(keep)) _stEl(keep).focus();
}
function fbInspValue(label, path, spec, opts) {
  spec = spec || { kind: 'literal', value: '' };
  const id = 'fbv-' + path.replace(/\./g, '-');
  const params = fbKnownVars();
  const secrets = st.ed.secrets.map((s) => s.name);
  let input = '';
  if (spec.kind === 'literal') input = `<input id="${id}" type="text" value="${esc(spec.value)}" oninput="fbSet(${jsArg(path + '.value')}, this.value)" placeholder="${esc((opts && opts.placeholder) || 'Value')}">`;
  else if (spec.kind === 'variable') input = `<input id="${id}" type="text" list="fbv-vars" value="${esc(spec.name || '')}" oninput="fbSet(${jsArg(path + '.name')}, this.value)" placeholder="Variable, data column or component input"><datalist id="fbv-vars">${params.map((p) => `<option value="${esc(p)}">`).join('')}</datalist>`;
  else if (spec.kind === 'secret') input = `<select id="${id}" onchange="fbSet(${jsArg(path + '.name')}, this.value)"><option value="">Choose a project secret…</option>${secrets.map((s) => `<option ${s === spec.name ? 'selected' : ''}>${esc(s)}</option>`).join('')}${spec.name && !secrets.includes(spec.name) ? `<option selected>${esc(spec.name)}</option>` : ''}</select>${spec.name && !secrets.includes(spec.name) ? `<div class="st-help" style="color:#b45309">Secret "${esc(spec.name)}" is not defined yet: add it in Test Data › Secrets.</div>` : ''}`;
  else if (spec.kind === 'generated') input = `<input id="${id}" type="text" value="${esc(spec.pattern || '')}" oninput="fbSet(${jsArg(path + '.pattern')}, this.value)" placeholder="e.g. INV-{timestamp}-{rand4}"><div class="st-help">Tokens: {timestamp} {date} {rand4} {rand6}</div>`;
  return `<div class="st-field"><label>${esc(label)}</label><div class="st-row" style="flex-wrap:nowrap"><select aria-label="${esc(label)} source" style="width:115px;flex:none" onchange="fbSet(${jsArg(path)}, {kind:this.value, value:'', name:'', pattern:''});fbRender()">
    ${[['literal', 'Typed value'], ['variable', 'Variable / data'], ['secret', 'Secret'], ['generated', 'Generated']].map(([k, l]) => `<option value="${k}" ${spec.kind === k ? 'selected' : ''}>${l}</option>`).join('')}</select><div style="flex:1">${input}</div></div></div>`;
}
function fbInspTarget(label, path, tgt) {
  tgt = tgt || { candidates: [] };
  const objs = st.ed.objects;
  const mode = tgt.object_id ? 'object' : 'inline';
  let html = `<div class="st-field"><label>${esc(label)}</label><select aria-label="${esc(label)} mode" onchange="fbSetTargetMode(${jsArg(path)}, this.value)">
    <option value="inline" ${mode === 'inline' ? 'selected' : ''}>Locators on this step</option><option value="object" ${mode === 'object' ? 'selected' : ''}>Object from the repository</option></select></div>`;
  if (mode === 'object') {
    const o = objs.find((x) => x.id === tgt.object_id);
    html += `<div class="st-field"><select onchange="fbSet(${jsArg(path + '.object_id')}, Number(this.value));fbRender()">${objs.map((x) => `<option value="${x.id}" ${x.id === tgt.object_id ? 'selected' : ''}>${esc(x.page ? x.page + ' › ' : '')}${esc(x.name)}</option>`).join('')}</select>
      ${o ? `<div class="st-help">${stChip(o.fragility.level)} ${o.candidates.length} locator${o.candidates.length === 1 ? '' : 's'} · v${o.version} · used by ${o.used_by.length}</div>` : ''}</div>`;
  } else {
    const strategies = [['role', 'Role:name'], ['label', 'Field label'], ['test_id', 'Test id'], ['attribute', 'Attribute k=v'], ['placeholder', 'Placeholder'], ['text', 'Visible text'], ['row_cell', 'Row cell'], ['landmark', 'Landmark-scoped role'], ['within', 'Inside a test id or id'], ['nth', 'Position among repeats'], ['text_contains', 'Part of the text'], ['css', 'CSS'], ['xpath', 'XPath']];
    (tgt.candidates || []).forEach((c, i) => {
      html += `<div class="fb2-cand"><select onchange="fbSet(${jsArg(path + '.candidates.' + i + '.strategy')}, this.value)">${strategies.map(([k, l]) => `<option value="${k}" ${c.strategy === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <input type="text" id="fbc-${i}" value="${esc(c.value)}" oninput="fbSet(${jsArg(path + '.candidates.' + i + '.value')}, this.value)"><button class="st-btn sm ghost" onclick="fbCand(${jsArg(path)}, ${i}, 'del')" aria-label="Remove locator">✕</button></div>`;
    });
    html += `<div class="st-row"><button class="st-btn sm" onclick="fbCand(${jsArg(path)}, -1, 'add')">+ Locator</button><span class="st-help">Tried in order. A locator is used only if it finds exactly one visible element.</span></div>
      <div class="st-field" style="margin-top:8px"><label>Element name (shown in reports)</label><input type="text" id="fbt-desc" value="${esc(tgt.description || '')}" oninput="fbSet(${jsArg(path + '.description')}, this.value)"></div>
      ${st.ed.ro ? '' : `<button class="st-btn sm" id="fb-save-object" onclick="fbSaveAsObject(${jsArg(path)})" title="Store these locators as a reusable object; this step then refers to it">Save to Object Repository</button>`}`;
  }
  return html;
}
// Promote this step's own locators to a repository object (or reuse an identical one).
async function fbSaveAsObject(path) {
  const f = fbFind(st.ed.sel); if (!f) return;
  let tgt = f.node; for (const p of path.split('.')) tgt = (tgt || {})[p];
  const cands = ((tgt || {}).candidates || []).filter((c) => c.strategy && String(c.value || '').trim());
  if (!cands.length) { stMsg('Add at least one locator first: QAVA does not guess an element.', 'bad'); return; }
  const name = ((tgt.description || '').trim()) || `${cands[0].strategy} ${cands[0].value}`.slice(0, 120);
  try {
    const o = await stJson(`${_stBase()}/objects`, { json: { name, candidates: cands, application_type: st.ed.defn.application || st.ed.test.application_type || 'generic_web' } });
    if (!st.ed.objects.some((x) => x.id === o.id)) st.ed.objects.push(o);
    fbSet(path, { object_id: o.id, description: o.name }); fbRender();
    stMsg(o.existing ? `This step now uses the existing object "${o.name}".` : `Saved "${o.name}" to the Object Repository; this step now uses it.`, 'ok');
  } catch (e) { stMsg(e.message, 'bad'); }
}
function fbSetTargetMode(path, mode) {
  if (mode === 'object') { if (!st.ed.objects.length) { stModalError('The object repository is empty. Record a process or add objects first.'); fbRender(); return; } fbSet(path, { object_id: st.ed.objects[0].id }); }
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
  if (!e.sel) {
    setTimeout(fbIntegrationsLoad, 0);
    // Test overview: what this flow uses, computed from the definition itself
    const s = fbStats(); const comps = new Set(), objs = new Set(), sets = new Set(), secrets = new Set(), varsSet = new Set(), varsUsed = new Set(); let blocks = 0, todos = 0;
    const scanV = (v) => { if (!v || typeof v !== 'object') return; if (v.kind === 'secret' && v.name) secrets.add(v.name); if (v.kind === 'variable' && v.name) varsUsed.add(v.name); };
    const walk = (ns) => ns.forEach((n) => {
      if (n.type === 'component') { comps.add(n.component_id); Object.values(n.inputs || {}).forEach(scanV); }
      if (n.type === 'comment' && n.todo) todos++;
      if (['group', 'if', 'loop', 'try'].includes(n.type)) blocks++;
      if (n.type === 'loop' && n.mode === 'rows' && n.dataset_id) sets.add(n.dataset_id);
      if (n.target && n.target.object_id) objs.add(n.target.object_id);
      scanV(n.value); Object.values(n.params || {}).forEach(scanV);
      if (['extract_text', 'set_variable', 'extract_response'].includes(n.action) && n.variable) varsSet.add(n.variable);
      if (n.condition && n.condition.variable) varsUsed.add(n.condition.variable);
      ['children', 'then', 'else', 'recovery'].forEach((k) => n[k] && walk(n[k]));
    });
    walk(e.defn.nodes);
    const known = new Set(e.secrets.map((x) => x.name));
    const params = e.defn.parameters || [];
    const li = (k, v) => `<li><span>${esc(k)}</span><span>${v}</span></li>`;
    return `<h4>Test overview</h4><p class="st-muted" style="margin:-6px 0 12px">Select a step to edit it. Drag actions from the library, or double-click one to add it at the end.</p>
    <ul class="fb2-summary">${li('Steps', s.steps)}${li('Verifications', s.checks ? s.checks : '<span style="color:#b45309">none yet</span>')}${li('Changes business data', s.data)}${li('Stages, decisions, loops', blocks)}
      ${todos ? li('Placeholders to replace', `<span style="color:#9f1239">${todos}</span>`) : ''}
      ${li('Components', comps.size ? [...comps].map((id) => esc((e.components.find((c) => c.id === id) || { name: '#' + id }).name)).join(', ') : '—')}
      ${li('Repository objects', objs.size || '—')}
      ${li('Data sets', sets.size ? [...sets].map((id) => esc((e.datasets.find((d) => d.id === id) || { name: '#' + id }).name)).join(', ') : '—')}
      ${li('Secrets', secrets.size ? [...secrets].map((n) => known.has(n) ? esc(n) : `<span style="color:#b45309" title="Not defined in Test Data › Secrets">${esc(n)} (missing)</span>`).join(', ') : '—')}
      ${li('Variables', varsSet.size || varsUsed.size ? [...new Set([...varsSet, ...varsUsed])].map(esc).join(', ') : '—')}</ul>
    <h5>Parameters</h5>${params.length ? `<ul class="fb2-summary">${params.map((p) => li(p.label || p.name, p.sensitive ? 'sensitive' : esc(p.default || '—'))).join('')}</ul>` : '<div class="st-muted">None. Parameters make a test or component reusable with different data.</div>'}
    ${e.ro ? '' : '<div class="st-row" style="margin-top:8px"><button class="st-btn sm" onclick="fbParams()">Edit parameters</button><button class="st-btn sm ghost" onclick="fbMore(\'parameterise\')">Turn typed values into test data</button></div>'}
    <h5>Integrations this test verifies</h5><div id="fb-integrations" class="st-muted">Loading…</div>
    <h5>In suites</h5>${(e.test.suites || []).length ? `<ul class="fb2-summary">${e.test.suites.map((x) => `<li><span><a href="#" onclick="stGo('suites');return false">${esc(x.name)}</a></span><span></span></li>`).join('')}</ul>` : '<div class="st-muted">Not in any suite yet.</div>'}
    <h5>Recent runs</h5>${(e.test.recent_runs || []).length ? `<ul class="fb2-summary" id="fb-recent-runs">${e.test.recent_runs.slice(0, 6).map((x) => `<li><span><a href="#" onclick="stGo('runs', ${x.id});return false">#${x.id}</a> <span class="st-muted">v${x.test_version} · ${esc(x.environment_name || '')}</span></span><span>${stChip(x.status)}</span></li>`).join('')}</ul>
      <a href="#" class="st-muted" onclick="fbMore('history');return false">All runs of this test</a>` : '<div class="st-muted">Never run. Use ▶ Run to execute it on a runner.</div>'}
    <h5>Application</h5><div class="st-field"><label class="st-sr" for="fb-app">Application</label><select id="fb-app" ${e.ro ? 'disabled' : ''} onchange="st.ed.defn.application=this.value;fbDirty();fbRender()">${st.meta.adapters.map((a) => `<option value="${a.key}" ${a.key === (e.defn.application || e.test.application_type) ? 'selected' : ''}>${esc(a.name)}</option>`).join('')}</select></div>
    ${e.test.kind === 'component' && e.test.used_by ? `<h5>Used by</h5>${e.test.used_by.map((u) => `<div class="st-muted"><a href="#" onclick="stGo('builder', ${u.id});return false">${esc(u.test_key)} ${esc(u.name)}</a></div>`).join('') || '<div class="st-muted">No tests call it yet.</div>'}` : ''}
    ${e.test.source_refs && e.test.source_refs.length ? `<h5>Source requirements</h5>${e.test.source_refs.slice(0, 8).map((r) => `<div class="st-quote">L${r.line}: ${esc(r.quote)}</div>`).join('')}` : ''}`;
  }
  const f = fbFind(e.sel); if (!f) return '';
  const n = f.node; const dis = e.ro ? 'disabled' : '';
  let html = `<h4>${esc(n.type === 'step' ? (fbMeta(n.action) || {}).label || n.action : { group: 'Stage', if: 'Decision', loop: 'Repeat', try: 'Try with recovery', component: 'Component', comment: 'Comment' }[n.type])}</h4><fieldset style="border:0;padding:0;margin:0" ${dis}>`;
  if (n.type === 'step') {
    const meta = fbMeta(n.action) || {};
    html += `<div class="st-field"><label>Description (optional)</label><input type="text" id="fbi-desc" value="${esc(n.description || '')}" oninput="fbSet('description', this.value || undefined)" placeholder="${esc(fbDescribe(Object.assign({}, n, { description: '' })))}"></div>`;
    if (meta.params) meta.params.forEach((p) => { html += fbInspValue(p.label + (p.required ? ' *' : ''), 'params.' + p.name, (n.params || {})[p.name]); });
    if (ST_API_ACTIONS.includes(n.action)) html += fbInspApi(n);
    if (n.action === 'close_window') html += fbInspValue('Window to close (empty = the current one)', 'value', n.value || { kind: 'literal', value: '' });
    if (ST_WINDOW_ACTIONS.includes(n.action)) html += '<p class="st-help">The first window is called <b>main</b>. A window the application opens gets the name you give it in “Wait for new window”; later steps act in that window until you switch.</p>';
    if (meta.needs_target) html += fbInspTarget(n.action === 'drag_drop' ? 'Element to drag' : 'Element', 'target', n.target);
    if (ST_INTERACTION.includes(n.action)) html += fbInspInteraction(n);
    if (meta.takes_value && !['scroll', 'handle_dialog'].includes(n.action)) html += fbInspValue(meta.is_assertion ? 'Expected value' : n.action === 'navigate' ? 'URL or path' : n.action === 'press_key' ? 'Key (e.g. Enter, Tab)' : n.action === 'wait_seconds' ? 'Seconds' : ST_WINDOW_ACTIONS.includes(n.action) ? 'Window name' : 'Value', 'value', n.value);
    if (meta.is_assertion && meta.takes_value && n.action !== 'assert_count') html += `<div class="st-field"><label>Match</label><select onchange="fbSet('match', this.value)">${['equals', 'contains', 'regex'].map((m) => `<option ${n.match === m ? 'selected' : ''}>${m}</option>`).join('')}</select></div>`;
    if (['extract_text', 'set_variable', 'assert_variable', 'extract_response'].includes(n.action)) html += `<div class="st-field"><label>Variable name</label><input type="text" id="fbi-var" value="${esc(n.variable || '')}" oninput="fbSet('variable', this.value)"></div>`;
    html += `<div class="st-field"><label>Timeout (seconds)</label><input type="number" min="1" max="120" value="${esc(n.timeout_seconds || 15)}" oninput="fbSet('timeout_seconds', Number(this.value) || undefined)"></div>
      <label class="st-row" style="font-size:13px"><input type="checkbox" ${stStepMutating(n) ? 'checked' : ''} onchange="fbSet('mutating', ${n.action === 'api_request' ? 'this.checked' : 'this.checked || undefined'});fbRender()"> Changes business data (never retried automatically)</label>
      ${n.action === 'api_request' && n.mutating === false && !['GET', 'HEAD', 'OPTIONS'].includes(String((n.params || {}).method || 'GET').toUpperCase()) ? '<p class="st-help" style="color:#b45309">Marked as read-only by the author although the method can change data. The approver sees this.</p>' : ''}
      <label class="st-row" style="font-size:13px;margin-top:4px"><input type="checkbox" ${n.continue_on_failure ? 'checked' : ''} ${stStepMutating(n) ? 'disabled' : ''} onchange="fbSet('continue_on_failure', this.checked || undefined)"> Continue the test if this step fails</label>`;
  } else if (n.type === 'group') {
    html += `<div class="st-field"><label>Stage name</label><input type="text" id="fbi-name" value="${esc(n.name || '')}" oninput="fbSet('name', this.value)"></div>`;
    if (n.source_ref) html += `<div class="st-quote">L${n.source_ref.line}: ${esc(n.source_ref.quote)}</div>`;
  } else if (n.type === 'if') {
    const c = n.condition || {};
    html += `<div class="st-field"><label>Label</label><input type="text" id="fbi-desc" value="${esc(n.description || '')}" oninput="fbSet('description', this.value)"></div>
      <div class="st-field"><label>Condition</label><select onchange="fbSet('condition', {kind:this.value, target:{candidates:[]}});fbRender()">${ST_CONDITIONS.map(([k, l]) => `<option value="${k}" ${c.kind === k ? 'selected' : ''}>${l}</option>`).join('')}</select></div>`;
    html += fbCondFields(c);
  } else if (n.type === 'loop') {
    html += `<div class="st-field"><label>Repeat</label><select onchange="fbSet('mode', this.value);fbRender()">${[['times', 'A number of times'], ['rows', 'For each row of a data set'], ['while_visible', 'While an element is shown'], ['until', 'Until a condition is met (wait / poll)']].map(([k, l]) => `<option value="${k}" ${n.mode === k ? 'selected' : ''}>${l}</option>`).join('')}</select></div>`;
    if (n.mode === 'times') html += `<div class="st-field"><label>Times</label><input type="number" min="1" max="200" value="${esc(n.count || 1)}" oninput="fbSet('count', Number(this.value))"></div>`;
    if (n.mode === 'rows') html += `<div class="st-field"><label>Data set</label><select onchange="fbSet('dataset_id', Number(this.value))"><option value="">Choose…</option>${st.ed.datasets.map((d) => `<option value="${d.id}" ${d.id === n.dataset_id ? 'selected' : ''}>${esc(d.name)} (${d.rows.length} rows)</option>`).join('')}</select><div class="st-help">Columns become variables inside the loop.</div></div>`;
    if (n.mode === 'while_visible') html += fbInspTarget('While this element is shown', 'condition.target', (n.condition || {}).target);
    if (n.mode === 'until') {
      const c = n.condition || {};
      html += `<div class="st-field"><label>Label</label><input type="text" id="fbi-desc" value="${esc(n.description || '')}" oninput="fbSet('description', this.value)"></div>
        <p class="st-help">The steps inside run, then the condition is checked. If it is not met yet, QAVA waits and tries again. Use it to wait for an integration, a scheduled process or any result that arrives later. Put a Call API and a Save API value inside.</p>
        <div class="st-field"><label>Stop when</label><select onchange="fbSet('condition', {kind:this.value, target:{candidates:[]}});fbRender()">${ST_CONDITIONS.map(([k, l]) => `<option value="${k}" ${c.kind === k ? 'selected' : ''}>${l}</option>`).join('')}</select></div>${fbCondFields(c)}
        <div class="st-row" style="flex-wrap:nowrap"><div class="st-field" style="flex:1"><label>Check every (seconds)</label><input type="number" min="1" max="600" value="${esc(n.interval_seconds || 10)}" oninput="fbSet('interval_seconds', Number(this.value))"></div>
        <div class="st-field" style="flex:1"><label>Give up after (seconds)</label><input type="number" min="1" max="${esc((st.meta.api || {}).poll_max_seconds || 1800)}" value="${esc(n.timeout_seconds || 300)}" oninput="fbSet('timeout_seconds', Number(this.value))"></div></div>`;
    }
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
  html += `</fieldset>${e.ro ? '' : `<div class="fb2-insp-actions"><button class="st-btn sm" onclick="fbMove(-1)" title="Move up">↑ Up</button><button class="st-btn sm" onclick="fbMove(1)" title="Move down">↓ Down</button><button class="st-btn sm" onclick="fbDuplicate()">Duplicate</button><button class="st-btn sm danger" onclick="fbDelete()">Delete</button><span class="st-spacer" style="flex:1"></span><button class="st-btn sm ghost" onclick="st.ed.sel=null;fbRender()" title="Back to the test overview (Esc)">Done</button></div>`}`;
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
// Four-eyes rule: whoever last edited or submitted this version cannot approve
// it, unless the server says self-approval is allowed (single-person pilots).
function fbSelfApprovalBlocked(t) {
  const a = t && t.approval;
  if (!a || a.self_approval_allowed) return false;
  const me = typeof _currentUserId !== 'undefined' ? _currentUserId : null;
  return me != null && (me === a.last_edited_by || me === a.submitted_by);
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
  else if (v === 'delete') {
    if ((t.delete_blockers || []).length) { stMsg(`${t.test_key} cannot be deleted because ${t.delete_blockers.join('; ')}. Retire it instead.`, 'bad'); return; }
    const ok = await uiConfirm(`Delete ${t.test_key} "${t.name}"? It has never run and nothing uses it. Its version history is kept for audit.`, { title: 'Delete test', confirmLabel: 'Delete', danger: true });
    if (!ok) return;
    try { await stJson(`${_stBase()}/tests/${t.id}`, { method: 'DELETE' }); st.ed = null; await stGo(t.kind === 'component' ? 'components' : 'tests', undefined, { replace: true }); stMsg(`${t.test_key} deleted.`, 'ok'); }
    catch (e) { stMsg(e.message, 'bad'); }
  }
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
  if (vs.length !== 2) return stModalError('Select exactly two versions');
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
  if (!ids.length || !name) return stModalError('Choose steps and a name');
  try { const r = await stJson(`${_stBase()}/tests/${st.ed.test.id}/extract-component`, { json: { node_ids: ids, name } }); stCloseModal(); await stBuilder(st.ed.test.id); stMsg(`Created component ${r.component.test_key}. This test now calls it.`, 'ok'); }
  catch (e) { stModalError(e.message); }
}
function fbRunDialog() {
  if (st.ed.dirty) { stMsg('Save your changes before running', 'bad'); return; }
  const t = st.ed.test;
  stModal(`<h3>Run ${esc(t.test_key)} ${esc(t.name)}</h3><p class="st-sub">Runs in a fresh browser session on the environment's runner. ${t.approved_version && t.approved_version !== t.latest_version ? `Choose the approved version for official results; the latest draft is for trying changes.` : ''}</p>
    <div class="st-field"><label>Environment</label><select id="fbr-env">${stUsableEnvs().map((e) => `<option value="${e.id}" ${e.id === st.envId ? 'selected' : ''}>${esc(e.name)} · ${esc(e.tier)}${e.is_fixture ? ' · fixture' : ''}</option>`).join('')}</select></div>
    <div class="st-field"><label>Version</label><select id="fbr-ver"><option value="${t.latest_version}">v${t.latest_version} (latest${t.state === 'APPROVED' ? ', approved' : ', draft'})</option>${t.approved_version && t.approved_version !== t.latest_version ? `<option value="${t.approved_version}" selected>v${t.approved_version} (approved)</option>` : ''}</select></div>
    <div class="st-field"><label>Browser</label><select id="fbr-br">${st.meta.browsers.map((b) => `<option>${b}</option>`).join('')}</select></div>
    <div class="st-field"><label>Test data</label><select id="fbr-ds"><option value="">Test defaults (one run)</option>${st.ed.datasets.map((d) => `<option value="${d.id}">${esc(d.name)} — ${d.rows.length} row${d.rows.length === 1 ? '' : 's'}</option>`).join('')}</select></div>
    <div class="st-row"><button class="st-btn primary" onclick="fbRun()" ${st.envs.length ? '' : 'disabled'}>▶ Run</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function fbRun() {
  try {
    const r = await stJson(`${_stBase()}/tests/${st.ed.test.id}/run`, { json: { environment_id: Number(_stEl('fbr-env').value), version: Number(_stEl('fbr-ver').value), browser: _stEl('fbr-br').value, dataset_id: Number(_stEl('fbr-ds').value) || null } });
    stCloseModal(); stGo('runs', r.run.id);
  } catch (e) { stModalError(e.message); }
}

// ── Object Repository ───────────────────────────────────────────────────────
async function stObjects() {
  const [o, h, acc] = await Promise.all([stJson(`${_stBase()}/objects`), stJson(`${_stBase()}/healing?status=PROPOSED`), stJson(`${_stBase()}/healing?status=ACCEPTED`).catch(() => ({ proposals: [] }))]);
  st.healing = Object.fromEntries(h.proposals.map((p) => [p.id, p]));
  const accepted = acc.proposals.slice(0, 10);
  const byPage = {};
  o.objects.forEach((x) => { (byPage[x.page || 'Unassigned page'] = byPage[x.page || 'Unassigned page'] || []).push(x); });
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Object Repository</h1><p class="st-sub">Every application element your tests use, with all the ways QAVA can find it. Locators are versioned: a change creates a new version and every test using the object picks it up. Self-healing only suggests changes; a person accepts them.</p></div>
      ${stCan('author_automation') && o.objects.length ? '<button class="st-btn" onclick="stObjectEdit()">Add object</button>' : ''}</div>
    ${h.proposals.length ? `<div class="st-card" style="border-left:3px solid var(--amber)" id="st-healing"><h3>Locator suggestions to review (${h.proposals.length})</h3><p class="st-muted" style="margin:-4px 0 10px">Accepting saves a new version; the old one is kept.</p>${h.proposals.map(stHealingRow).join('')}</div>` : ''}
    ${accepted.length ? `<div class="st-card"><h3>Accepted suggestions <span class="st-muted">verification by later runs</span></h3><table class="st-table"><tr><th>#</th><th>Element</th><th>Accepted</th><th>Verification</th></tr>${accepted.map((p) => { const v = (p.review || {}).verification || {}; return `<tr><td class="st-num">${p.id}</td><td>${esc(p.object_name || p.test_key || '')}</td><td class="st-muted">${stAgo(p.decided_at)}</td><td>${stChip(v.status || 'NOT_YET_VERIFIED')} <span class="st-muted">${esc(v.note || '')}</span>${v.run_id ? ` <a href="#" onclick="stGo('runs', ${v.run_id});return false">run #${v.run_id}</a>` : ''}</td></tr>`; }).join('')}</table></div>` : ''}
    ${o.objects.length ? Object.entries(byPage).map(([page, list]) => `<div class="st-card"><h3>${esc(page)} <span class="st-muted">${list.length}</span></h3><div class="st-scroll"><table class="st-table"><tr><th>Name</th><th>Type</th><th>Best locator</th><th>Health</th><th>Used by</th><th>Version</th></tr>
      ${list.map((x) => `<tr class="click" onclick="stObjectEdit(${x.id})"><td><b>${esc(x.name)}</b>${x.needs_review ? ' <span class="st-chip warn">review</span>' : ''}${x.sensitive ? ' <span class="st-chip">sensitive</span>' : ''}</td><td class="st-muted">${esc(x.object_type)}</td>
        <td class="st-mono">${x.candidates[0] ? esc(x.candidates[0].strategy + ': ' + x.candidates[0].value) : '—'}<div class="st-muted">+${Math.max(0, x.candidates.length - 1)} fallback</div></td>
        <td>${stChip(x.fragility.level)}${x.fragility.reasons.length ? `<div class="st-muted">${esc(x.fragility.reasons[0])}</div>` : ''}</td><td>${x.used_by.length}</td><td>v${x.version}</td></tr>`).join('')}</table></div></div>`).join('')
      : stEmpty('No objects yet', 'Objects are created automatically when you record. You can also add one by hand.', stCan('author_automation') ? '<button class="st-btn" onclick="stObjectEdit()">Add object</button>' : '', 'obj')}`;
  stHydrateImages(_stEl('st-body'));
}

function stHealingRow(p) {
  const rv = p.review || {}; const aff = rv.affected_tests || [];
  if (p.kind === 'pick_element') {
    const ev = p.evidence || {}; const opts = ev.options || []; const pg = ev.page || {};
    const can = stCan('author_automation');
    const hot = ev.full_page && pg.width > 0 && pg.height > 0;                        // the screenshot is the whole page: its elements can be clicked
    const same = new Set(opts.map((o) => o.label)).size === 1;                       // all the same text: say it once, in the title
    const pct = (v, of) => (v / of * 100).toFixed(3);
    return `<div class="st-rec-item st-pick" data-heal="${p.id}">
      <div class="st-pick-head"><b>${same && opts[0] && opts[0].label ? `Which “${esc(opts[0].label)}” do you mean?` : 'Which one do you mean?'}</b><span class="st-muted">run #${p.run_id}</span></div>
      ${ev.screenshot ? `<div class="st-pick-shot"><div class="st-pick-stage"><img data-ev="${p.run_id}|${esc(ev.screenshot)}" alt="The page, with the matching elements outlined">${hot ? opts.map((o, i) => (o.rect ? `<button class="st-pick-dot" id="st-pick-dot-${p.id}-${i}" title="Choose ${o.index}" aria-label="Choose option ${o.index}" style="left:${pct(o.rect.x, pg.width)}%;top:${pct(o.rect.y, pg.height)}%;width:${pct(o.rect.width, pg.width)}%;height:${pct(o.rect.height, pg.height)}%" onclick="stPickSelect(${p.id},${i})"></button>` : '')).join('') : ''}</div></div>` : ''}
      <div class="st-pick-list">${opts.map((o, i) => `<div class="st-pick-row" id="st-pick-row-${p.id}-${i}" onclick="stPickSelect(${p.id},${i})"><span class="st-pick-n">${o.index}</span>
        <div class="st-pick-where"><span>${esc(o.anchor || '')}${same ? '' : ' · ' + esc(o.label || '')}</span>${o.near ? `<span class="st-muted"> near “${esc(o.near)}”</span>` : ''}</div>
        ${can ? `<button class="st-btn sm primary" onclick="event.stopPropagation();stHeal(${p.id},'accept',${i})">Use</button>` : ''}</div>`).join('')}</div>
      ${can ? `<div class="st-pick-foot"><button class="st-btn sm ghost" onclick="stLiveOpen(${p.id})">Not here? Pick on the live page</button><button class="st-btn sm ghost" onclick="stHeal(${p.id},'reject')">Dismiss</button></div>` : ''}</div>`;
  }
  return `<div class="st-rec-item" data-heal="${p.id}"><div class="st-row" style="justify-content:space-between"><b>${esc(p.kind === 'promote_fallback' ? 'Primary locator stopped working; a fallback matched' : 'Element not found; a similar element was found')}</b>
    <span class="st-muted">${esc(p.object_name || p.test_key || '')} · run #${p.run_id} · ${esc(rv.confidence_level || '')} confidence (${Math.round(p.confidence * 100)}%)</span></div>
    ${rv.explanation ? `<p style="font-size:13px;margin:6px 0">${esc(rv.explanation)}</p>` : ''}
    ${(rv.reasons || []).length ? `<ul class="st-muted" style="margin:4px 0 6px 18px;padding:0;font-size:12px">${rv.reasons.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}
    ${rv.data_changing ? '<div class="st-muted" style="color:#92400e;font-size:12px">This step changes business data, so accepting needs an extra confirmation. Nothing is ever applied automatically.</div>' : ''}
    <div class="st-grid st-g2" style="margin-top:6px"><div><div class="st-muted">Current ${rv.current_health ? stChip(rv.current_health.level) : ''}</div>${(p.current || []).slice(0, 3).map((c) => `<div class="st-mono">${esc(c.strategy + ': ' + c.value)}</div>`).join('')}</div>
    <div><div class="st-muted">Suggested ${rv.proposed_health ? stChip(rv.proposed_health.level) : ''}</div>${(p.proposed || []).slice(0, 3).map((c) => `<div class="st-mono">${esc(c.strategy + ': ' + c.value)}</div>`).join('') || '<div class="st-muted">No alternative: not enough evidence</div>'}</div></div>
    <div class="st-muted">${esc((p.evidence || {}).message || '')}</div>
    ${aff.length ? `<div class="st-muted" style="margin-top:4px">Affects ${aff.length} test${aff.length === 1 ? '' : 's'}: ${aff.map((a) => `${esc(a.test_key)}${a.approved ? ' <b style="color:#92400e">(approved)</b>' : ''}`).join(', ')}. ${esc(rv.change_mode || '')}</div>` : ''}
    ${stCan('author_automation') ? `<div class="st-row" style="margin-top:6px"><button class="st-btn sm primary" onclick="stHeal(${p.id},'accept')" ${(p.proposed || []).length ? '' : 'disabled'}>Accept (new version)</button><button class="st-btn sm ghost" onclick="stHeal(${p.id},'reject')">Reject</button>${p.run_id ? `<button class="st-btn sm ghost" onclick="stGo('runs', ${p.run_id})">View run</button>` : ''}</div>` : ''}</div>`;
}
function stPickSelect(id, i) {
  document.querySelectorAll(`[id^="st-pick-dot-${id}-"],[id^="st-pick-row-${id}-"]`).forEach((n) => n.classList.remove('sel'));
  const dot = document.getElementById(`st-pick-dot-${id}-${i}`); const row = document.getElementById(`st-pick-row-${id}-${i}`);
  if (dot) dot.classList.add('sel');
  if (row) row.classList.add('sel');
}
function stPickReveal(shot) {                       // scroll the page picture to the first match, so it is the first thing seen
  const dot = shot.querySelector('.st-pick-dot');
  if (dot) shot.scrollTop = Math.max(0, dot.offsetTop - (shot.clientHeight - dot.offsetHeight) / 2);
}
// ── live pick: point at the right element on the page a failed run left open ──────────────
async function stLivePoll(runId, id) {
  for (let i = 0; i < 40; i++) {
    const r = await stJson(`${_stBase()}/runs/${runId}/live-picks/${id}`);
    if (r.status !== 'PENDING') return r;
    await new Promise((ok) => setTimeout(ok, 500));
  }
  return { status: 'FAILED', result: { error: 'The live page did not answer in time.' } };
}
async function stLiveAsk(runId, body) {
  const q = await stJson(`${_stBase()}/runs/${runId}/live-picks`, { json: body });
  return stLivePoll(runId, q.id);
}
function stLiveClose(tellRunner, runId) {
  const ov = _stEl('st-live');
  if (ov) ov.remove();
  if (tellRunner) stJson(`${_stBase()}/runs/${runId}/live-picks`, { json: { kind: 'close' } }).catch(() => {});
}
async function stLiveOpen(healId) {
  const p = (st.healing || {})[healId] || {};
  try {
    const s = await stJson(`${_stBase()}/runs/${p.run_id}/live`);
    if (!s.open) { stMsg('The live page has closed. Run the test again, then pick within a few minutes of the failure.', 'bad'); return; }
    
    stLiveShow(p.run_id, await stLiveAsk(p.run_id, { kind: 'snapshot' }));
  } catch (e) { stMsg(e.message, 'bad'); }
}
function stLiveShow(runId, snap) {
  stLiveClose(false, runId);
  if (snap.status !== 'DONE') { stMsg((snap.result || {}).error || 'Could not read the live page', 'bad'); return; }
  const ov = document.createElement('div');
  ov.id = 'st-live'; ov.className = 'st-lightbox';
  ov.style.cssText = 'display:flex;flex-direction:column;gap:8px;align-items:center;justify-content:flex-start;overflow:auto;padding:16px';
  ov.setAttribute('role', 'dialog'); ov.setAttribute('aria-label', 'Pick an element on the live page');
  ov.innerHTML = `<div style="background:#fff;border-radius:10px;padding:10px 14px;max-width:960px;width:100%;display:flex;gap:10px;align-items:baseline;justify-content:space-between"><b>Click the element you mean</b>
    <span class="st-muted" id="st-live-note">The page closes a few minutes after the run.</span></div>
    <img id="st-live-img" alt="The page as the failed run left it" style="max-width:min(100%,960px);cursor:crosshair;border-radius:8px;background:#fff">
    <div class="st-row" style="gap:8px"><button class="st-btn sm ghost" id="st-live-refresh">Refresh view</button><button class="st-btn sm ghost" id="st-live-close">Close</button></div>`;
  document.body.appendChild(ov);
  const note = (t, bad) => { const n = _stEl('st-live-note'); if (n) { n.textContent = t; n.style.color = bad ? '#b91c1c' : ''; } };
  const img = _stEl('st-live-img');
  stImg(runId, snap.result.screenshot).then((u) => { img.src = u; });
  img.onclick = async (e) => {
    const r = img.getBoundingClientRect();
    const x = (e.clientX - r.left) * img.naturalWidth / r.width; const y = (e.clientY - r.top) * img.naturalHeight / r.height;   // pixels of the snapshot (the whole page)
    note('Checking…');
    let res;
    try { res = await stLiveAsk(runId, { kind: 'click', x, y }); } catch (err) { res = { status: 'FAILED', result: { error: err.message } }; }
    if (res.status === 'DONE') {
      const o = res.result.option;
      stLiveClose(true, runId);
      stGo(st.area);
      stMsg(`Added “${o.label}” (${o.anchor}). Press Use to save it.`, 'ok');
    } else note((res.result || {}).error || 'That element could not be used.', true);
  };
  _stEl('st-live-refresh').onclick = async () => { try { stLiveShow(runId, await stLiveAsk(runId, { kind: 'snapshot' })); } catch (e) { stMsg(e.message, 'bad'); } };
  _stEl('st-live-close').onclick = () => stLiveClose(false, runId);
}
async function stHeal(id, d, option) {
  const p = (st.healing || {})[id] || {}; const rv = p.review || {};
  let body;
  if (d === 'accept' && p.object_id && rv.approved_tests_affected) {
    const keys = (rv.affected_tests || []).filter((a) => a.approved).map((a) => a.test_key).join(', ');
    if (!await uiConfirm(`This element is used by ${rv.approved_tests_affected} approved test(s): ${keys}. Accepting creates a new object version that these tests will use on their next run. The previous version is kept. Continue?`, { title: 'Change a locator used by approved tests', confirmLabel: 'Accept suggestion' })) return;
    body = { confirm_approved_tests: true };
  }
  if (d === 'accept' && rv.data_changing) {
    if (!await uiConfirm('This repair changes a step that changes business data (a submit, approval or delete). Check that the element is the right one before you accept. Continue?', { title: 'Repair a data-changing step', confirmLabel: 'Accept suggestion' })) return;
    body = { ...(body || {}), confirm_data_changing: true };
  }
  if (d === 'accept' && option !== undefined) body = { ...(body || {}), option };
  try { await stJson(`${_stBase()}/healing/${id}/${d}`, body ? { json: body } : { method: 'POST' }); stGo(st.area); stMsg(d === 'accept' ? 'Accepted: a new version was created and the previous one kept. It is not verified until a run uses it successfully.' : 'Suggestion rejected', 'ok'); }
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
  const strategies = ['role', 'label', 'test_id', 'attribute', 'placeholder', 'text', 'row_cell', 'landmark', 'within', 'nth', 'text_contains', 'css', 'xpath'];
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
  } catch (e) { stModalError(e.message); }
}

// ── Test Data ───────────────────────────────────────────────────────────────
async function stData() {
  const [d, s] = await Promise.all([stJson(`${_stBase()}/datasets`), stJson(`${_stBase()}/secrets`)]);
  const tab = st.dataTab;
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Test Data</h1><p class="st-sub">Data sets drive data-driven runs (one iteration per row) and loops. Secrets hold passwords and keys encrypted. Tests refer to secrets by name; the value is used only by the runner and never shown again.</p></div></div>
    <div class="st-tabs" role="tablist"><button role="tab" aria-selected="${tab === 'datasets'}" class="${tab === 'datasets' ? 'active' : ''}" onclick="st.dataTab='datasets';stData()">Data sets <span class="st-count">${d.datasets.length}</span></button><button role="tab" aria-selected="${tab === 'secrets'}" class="${tab === 'secrets' ? 'active' : ''}" onclick="st.dataTab='secrets';stData()">Secrets <span class="st-count">${s.secrets.length}</span></button></div>
    ${tab === 'datasets' ? `${d.datasets.length && stCan('author_automation') ? '<div class="st-row" style="margin-bottom:10px"><button class="st-btn dark" onclick="stDatasetEdit()">New data set</button><button class="st-btn" onclick="stDatasetImport()">Import CSV</button></div>' : ''}
      ${d.datasets.length ? `<div class="st-grid st-g2">${d.datasets.map((x) => `<div class="st-card"><div class="st-row" style="justify-content:space-between"><h3 style="margin:0">${esc(x.name)}</h3>${stCan('author_automation') ? `<span><button class="st-btn sm" onclick="stDatasetEdit(${x.id})">Edit</button><button class="st-btn sm ghost danger" onclick="stDatasetDelete(${x.id})">Delete</button></span>` : ''}</div>
        <p class="st-muted">${esc(x.description)} · ${x.rows.length} row${x.rows.length === 1 ? '' : 's'}</p><div class="st-scroll"><table class="st-table"><tr>${x.columns.map((c) => `<th>${esc(c)}</th>`).join('')}</tr>${x.rows.slice(0, 5).map((r) => `<tr>${x.columns.map((c) => `<td>${esc(r[c])}</td>`).join('')}</tr>`).join('')}</table></div></div>`).join('')}</div>`
        : stEmpty('No data sets', 'Create one, import a CSV, or open a test and choose More… › Turn typed values into test data. Each row becomes one iteration of a data-driven run.', stCan('author_automation') ? '<button class="st-btn dark" onclick="stDatasetEdit()">New data set</button><button class="st-btn" onclick="stDatasetImport()">Import CSV</button>' : '', 'data')}`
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
  try { await stJson(`${_stBase()}/datasets${id ? '/' + id : ''}`, { method: id ? 'PUT' : 'POST', json: body }); stCloseModal(); stData(); } catch (e) { stModalError(e.message); }
}
async function stDatasetDelete(id) { if (!await stAsk('Delete this data set?')) return; try { await stJson(`${_stBase()}/datasets/${id}`, { method: 'DELETE' }); stData(); } catch (e) { stMsg(e.message, 'bad'); } }
function stDatasetImport() {
  stModal(`<h3>Import CSV</h3><div class="st-field"><label>Name</label><input id="dsi-name" type="text"></div><div class="st-field"><label>CSV file (first row = column names)</label><input id="dsi-file" type="file" accept=".csv"></div>
    <div class="st-row"><button class="st-btn primary" onclick="stDatasetImportGo()">Import</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function stDatasetImportGo() {
  const f = _stEl('dsi-file').files[0]; if (!f) return stModalError('Choose a file');
  const fd = new FormData(); fd.append('name', _stEl('dsi-name').value.trim() || f.name.replace(/\.csv$/i, '')); fd.append('file', f);
  try { await stJson(`${_stBase()}/datasets/import`, { method: 'POST', body: fd }); stCloseModal(); stData(); } catch (e) { stModalError(e.message); }
}
async function stSecretSave() {
  const name = _stEl('sec-name').value.trim(), value = _stEl('sec-val').value;
  if (!name || !value) return stMsg('Enter a name and a value', 'bad');
  try { await stJson(`${_stBase()}/secrets`, { method: 'PUT', json: { name, value, description: _stEl('sec-desc').value } }); _stEl('sec-val').value = ''; stData(); stMsg(`Secret "${name}" saved. Its value will not be shown again.`, 'ok'); }
  catch (e) { stMsg(e.message, 'bad'); }
}
async function stSecretDelete(name) { if (!await stAsk(`Delete secret "${name}"? Tests using it will be blocked until it is set again.`)) return; await stJson(`${_stBase()}/secrets/${encodeURIComponent(name)}`, { method: 'DELETE' }); stData(); }

// ── Test Suites ─────────────────────────────────────────────────────────────
async function stSuites() {
  const [s, sch] = await Promise.all([stJson(`${_stBase()}/suites`), stJson(`${_stBase()}/schedules`)]);
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Test Suites</h1><p class="st-sub">Group tests into regression packs, set order and dependencies, run them across browsers in parallel, and schedule them. A test that depends on another runs only if that one passed; otherwise it is reported Blocked, never skipped silently.</p></div>
      ${stCan('author_automation') ? `${s.suites.length ? '<button class="st-btn" onclick="stRegressionDialog()">Recommend a regression pack</button>' : ''}${s.suites.length ? '<button class="st-btn dark" onclick="stSuiteEdit()">New suite</button>' : ''}` : ''}</div>
    ${s.suites.length ? `<div class="st-grid st-g2">${s.suites.map((x) => { const byId = Object.fromEntries(x.members.map((m) => [m.test_id, m]));
      return `<div class="st-card"><div class="st-card-head"><h3>${stSvg('suites', 'style="width:16px;height:16px;color:var(--st-text-3)"')} ${esc(x.name)}</h3><span>${x.recent_runs[0] ? `${stChip(x.recent_runs[0].status)} <span class="st-muted">${stAgo(x.recent_runs[0].created_at)}</span>` : '<span class="st-muted">never run</span>'}</span></div>
      ${x.description ? `<p class="st-muted" style="margin:-6px 0 8px">${esc(x.description)}</p>` : ''}
      <div class="st-row" style="gap:6px;margin-bottom:10px"><span class="st-chip plain">${x.members.length} test${x.members.length === 1 ? '' : 's'}</span><span class="st-chip plain">${esc(x.browsers.join(', '))}</span><span class="st-chip plain">${x.parallelism} in parallel</span>${x.stop_on_failure ? '<span class="st-chip plain">stops on first failure</span>' : ''}</div>
      <ol class="st-steps-live" style="max-height:220px">${x.members.slice(0, 10).map((m) => `<li><span style="flex:1"><b class="st-mono">${esc(m.test_key || '')}</b> ${esc(m.name || '(deleted)')}${(m.depends_on || []).length ? `<div class="st-muted">runs after ${m.depends_on.map((d) => esc((byId[d] || {}).test_key || '#' + d)).join(', ')} passes</div>` : ''}</span>${m.state && m.state !== 'APPROVED' ? stChip(m.state) : ''}</li>`).join('')}${x.members.length > 10 ? `<li class="st-muted">and ${x.members.length - 10} more</li>` : ''}</ol>
      <div class="st-row" style="margin-top:12px">${stCan('run_automation') ? `<button class="st-btn primary" onclick="stSuiteRun(${x.id})">▶ Run suite</button>` : ''}${stCan('author_automation') ? `<button class="st-btn" onclick="stSuiteEdit(${x.id})">Edit</button>` : ''}
        ${stCan('manage_automation_environments') ? `<button class="st-btn ghost" onclick="stScheduleDialog(${x.id})">${stSvg('clock')}Schedule</button>` : ''}<span class="st-spacer" style="flex:1"></span>${x.recent_runs.length ? `<button class="st-btn ghost" onclick="stGo('runs', ${x.recent_runs[0].id})">Last run</button>` : ''}</div></div>`; }).join('')}</div>`
      : stEmpty('No suites yet', 'Group approved tests into a regression pack, set their order and dependencies, and run or schedule them together.', stCan('author_automation') ? '<button class="st-btn dark" onclick="stSuiteEdit()">New suite</button>' : '', 'suites')}
    <div class="st-card"><h3>Schedules</h3>${sch.schedules.length ? `<table class="st-table"><tr><th>Name</th><th>Suite</th><th>When</th><th>Next run</th><th>Enabled</th><th></th></tr>${sch.schedules.map((x) => `<tr><td>${esc(x.name)}</td><td>${esc((s.suites.find((y) => y.id === x.suite_id) || {}).name || '#' + x.suite_id)}</td>
      <td>${x.interval_minutes ? `every ${x.interval_minutes} min` : `daily at ${esc(x.daily_at)}`}</td><td class="st-muted">${stTime(x.next_run_at)}</td><td><input type="checkbox" ${x.enabled ? 'checked' : ''} ${stCan('manage_automation_environments') ? '' : 'disabled'} onchange="stScheduleToggle(${x.id}, this.checked)"></td>
      <td>${stCan('manage_automation_environments') ? `<button class="st-btn sm ghost danger" onclick="stScheduleDelete(${x.id})">Delete</button>` : ''}</td></tr>`).join('')}</table><p class="st-help">Schedules are started by the execution worker; they do not run while no worker is online.</p>` : '<div class="st-muted">No schedules. Use <b>Schedule</b> on a suite to run it daily or every few hours; schedules start only while a runner is online.</div>'}</div>`;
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
  try { await stJson(`${_stBase()}/suites${id ? '/' + id : ''}`, { method: id ? 'PUT' : 'POST', json: body }); stCloseModal(); stSuites(); } catch (e) { stModalError(e.message); }
}
async function stSuiteDelete(id) { if (!await stAsk('Delete this suite? Its past runs stay in the Execution Centre.')) return; await stJson(`${_stBase()}/suites/${id}`, { method: 'DELETE' }); stCloseModal(); stSuites(); }
async function stSuiteRun(id) {
  stModal(`<h3>Run suite</h3><div class="st-field"><label>Environment</label><select id="sr-env">${stUsableEnvs().map((e) => `<option value="${e.id}" ${e.id === st.envId ? 'selected' : ''}>${esc(e.name)}</option>`).join('')}</select></div>
    <div class="st-row"><button class="st-btn primary" onclick="stSuiteRunGo(${id})">▶ Run</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function stSuiteRunGo(id) {
  try { const r = await stJson(`${_stBase()}/suites/${id}/run`, { json: { environment_id: Number(_stEl('sr-env').value) } }); stCloseModal(); stGo('runs', r.run.id); } catch (e) { stModalError(e.message); }
}
// An error for the open modal, in the modal (the page toast sits behind it).
function stModalError(text) {
  const m = _stEl('st-modal') && _stEl('st-modal').querySelector('.st-modal');
  if (!m) { stMsg(text, 'bad'); return; }
  let box = m.querySelector('.st-modal-err');
  if (!box) { box = document.createElement('div'); box.className = 'st-msg show bad st-modal-err'; box.setAttribute('role', 'alert'); box.style.marginTop = '10px'; m.appendChild(box); }
  box.textContent = text;
}
function stScheduleDialog(suiteId) {
  stModal(`<h3>Schedule suite</h3><div class="st-field"><label>Name</label><input id="sc-name" type="text" value="Nightly regression"></div>
    <div class="st-field"><label>Environment</label><select id="sc-env">${stUsableEnvs().map((e) => `<option value="${e.id}">${esc(e.name)}</option>`).join('')}</select></div>
    <div class="st-grid st-g2"><div class="st-field"><label>Daily at (HH:MM, server time)</label><input id="sc-daily" type="text" value="02:00"></div><div class="st-field"><label>…or every N minutes</label><input id="sc-int" type="number" min="15" placeholder="e.g. 240"></div></div>
    <div class="st-row"><button class="st-btn primary" onclick="stScheduleSave(${suiteId})">Create schedule</button><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button></div>`);
}
async function stScheduleSave(suiteId) {
  const iv = Number(_stEl('sc-int').value) || 0;
  try { await stJson(`${_stBase()}/schedules`, { json: { name: _stEl('sc-name').value, suite_id: suiteId, environment_id: Number(_stEl('sc-env').value), interval_minutes: iv, daily_at: iv ? '' : _stEl('sc-daily').value } }); stCloseModal(); stSuites(); }
  catch (e) { stModalError(e.message); }
}
async function stScheduleToggle(id, on) {
  try { await stJson(`${_stBase()}/schedules/${id}`, { method: 'PATCH', json: { enabled: on } }); await stSuites(); }
  catch (e) { await stSuites(); stMsg(e.message, 'bad'); }
}
async function stScheduleDelete(id) { if (!await stAsk('Delete this schedule?')) return; await stJson(`${_stBase()}/schedules/${id}`, { method: 'DELETE' }); stSuites(); }
async function stRegressionDialog() {
  const src = await stJson(`${_stBase()}/sources`).catch(() => ({ sources: [] }));
  stModal(`<h3>Recommend a regression pack</h3><p class="st-sub">Describe what changed (an Oracle update, a configuration change, a defect fix), or pick a release or change document from Test Discovery. QAVA finds the requirements, processes and modules the change touches, follows their links to tests, adds tests that use changed objects or components, and explains every choice. Nothing runs until you run the suite.</p>
    <div class="st-field"><label for="rg-text">What changed</label><textarea id="rg-text" placeholder="e.g. Supplier invoice approval workflow and the Payables invoice header page"></textarea></div>
    <div class="st-field"><label for="rg-src">…or a release / change document</label><select id="rg-src"><option value="">None</option>${src.sources.map((s) => `<option value="${s.id}">${esc(s.title)} (${esc(s.kind)})</option>`).join('')}</select></div>
    <div class="st-row"><button class="st-btn" onclick="stRegression(false)">Recommend</button><button class="st-btn ghost" onclick="stCloseModal()">Close</button></div><div id="rg-out"></div>`);
}
async function stRegression(create) {
  const sid = Number((_stEl('rg-src') || {}).value) || null;
  const picked = [...document.querySelectorAll('.rg-pick:checked')].map((x) => Number(x.value));
  if (create && !picked.length) return stMsg('Select at least one test for the suite', 'bad');
  try {
    const r = await stJson(`${_stBase()}/regression-selection`, { json: { change_text: _stEl('rg-text').value, source_id: sid, create_suite: create, test_ids: create ? picked : [] } });
    if (create) { stCloseModal(); stSuites(); stMsg(`Created suite "${r.suite.name}" with ${picked.length} test${picked.length === 1 ? '' : 's'}. It has not been run.`, 'ok'); return; }
    const ref = (c) => c ? `${c.origin === 'document' ? esc(c.title || 'document') + ' ' : ''}line ${c.line}` : '';
    _stEl('rg-out').innerHTML = `<div style="margin-top:12px">
      ${r.impacted_modules.length ? `<p class="st-muted">Modules mentioned: ${r.impacted_modules.map((m) => esc(m.name)).join(', ')}</p>` : ''}
      ${r.impacted_processes.length ? `<p class="st-muted">Processes affected: ${r.impacted_processes.map((p) => `${esc(p.name)} <i>(${esc(p.shared_terms.join(', '))})</i>`).join('; ')}</p>` : ''}
      ${r.impacted_requirements.length ? `<details><summary class="st-muted" style="cursor:pointer">${r.impacted_requirements.length} requirement(s) affected</summary>${r.impacted_requirements.map((q) => `<div class="st-rec-item"><b class="st-mono">${esc(q.req_key)}</b> ${esc(q.text)}<div class="st-muted">Shares ${esc(q.shared_terms.join(', '))} with ${ref(q.change_ref)}: "${esc(q.change_ref.quote)}"</div></div>`).join('')}</details>` : ''}
      ${r.recommended.length ? `<p class="st-muted">${r.recommended.length} of ${r.considered} tests recommended. Untick any you do not want.</p>${r.recommended.map((x) => `<label class="st-rec-item" style="display:block;cursor:pointer"><input type="checkbox" class="rg-pick" value="${x.test_id}" checked> <b>${esc(x.test_key)} ${esc(x.name)}</b> <span class="st-muted">score ${x.score}${x.approved ? '' : ' · not approved yet'}</span><div class="st-muted">${esc(x.reasons.join('; '))}</div></label>`).join('')}
      <button class="st-btn primary" onclick="stRegression(true)">Create suite from selected</button>` : '<p class="st-muted">No tests matched this change.</p>'}
      <p class="st-help">${esc(r.basis || '')}</p></div>`;
  } catch (e) { stMsg(e.message, 'bad'); }
}

// ── Execution Centre ────────────────────────────────────────────────────────
async function stRuns(runId) {
  if (runId) return stRunDetail(runId);
  const f = st.runFilter || {};
  const q = new URLSearchParams(); if (f.test_id) q.set('test_id', f.test_id);
  const [r, w] = await Promise.all([stJson(`${_stBase()}/runs?${q}`), stJson(`${_stBase()}/workers`).catch(() => ({ workers: [] }))]);
  st.runsData = r.runs; st.runsWorkers = w.workers; st.runsNoRunner = !r.runners_online && r.runs.some((x) => x.status === 'QUEUED');
  const testName = f.test_id ? ((r.runs.find((x) => x.test_id === f.test_id) || {}).test_name || `test #${f.test_id}`) : '';
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Execution Centre</h1><p class="st-sub">Every run in this project with live status. Runs execute in a fresh browser on a QAVA runner or a customer-hosted agent. A run with no passed verification is <b>Not verified</b>; steps that did not run are listed as <b>Not run</b> or <b>Blocked</b>.</p></div>
      <div class="st-row">${f.test_id ? `<span class="st-chip info plain">Runs of ${esc(testName)}</span><button class="st-btn" onclick="st.runFilter=null;stRuns()">Show all runs</button>` : ''}<button class="st-btn" onclick="stGo('suites')">${stSvg('suites')}Run a suite</button></div></div>
    ${st.runsNoRunner ? `<div class="st-msg show info st-notice">${stSvg('alert', 'style="width:15px;height:15px;vertical-align:-3px"')} Runs are queued but no runner is online. Start one with <span class="st-mono">python -m core.automation_studio.worker</span>, or connect the customer agent for this environment (<a href="#" onclick="stGo('environments');return false">Environments</a>).</div>` : ''}
    <div class="st-card" style="padding:12px 18px"><div class="st-row" style="gap:10px"><b style="font-size:13px">Runners</b>${stRunnerList(w.workers)}<span class="st-spacer" style="flex:1"></span><button class="st-btn sm ghost" onclick="stGo('environments')">Manage runners</button></div></div>
    <div class="st-card" style="padding-bottom:6px"><div class="st-card-head"><div class="st-seg" role="tablist" id="st-run-seg" aria-label="Filter runs by result"></div>
        <div class="st-search" style="width:300px;max-width:100%">${stSvg('search')}<input type="search" id="st-run-q" placeholder="Search test, suite or environment" aria-label="Search runs" value="${esc(st.runQ || '')}" oninput="st.runQ=this.value;stRunsTable()"></div></div>
      <div id="st-run-table"></div></div>`;
  stRunsTable();
  if (r.runs.some((x) => ST_ACTIVE.has(x.status))) st.poll = setInterval(() => { if (st.area === 'runs' && !st.runId) stRuns(); }, 4000);
  st.runId = null;
}
function stRunnerList(workers) {
  if (!workers.length) return '<span class="st-muted">No runner has connected yet. Start a QAVA runner, or register a customer-hosted agent in Environments.</span>';
  return workers.map((x) => {
    const kind = x.kind === 'local' ? 'QAVA runner' : x.kind === 'agent' ? 'Customer agent' : 'Cloud runner';
    const stt = x.state || (x.online ? (x.status === 'BUSY' ? 'BUSY' : 'ONLINE') : 'OFFLINE');
    const label = { STARTING: 'starting: checking its browser', ONLINE: 'online', BUSY: `busy${x.current_run_id ? ` · run #${x.current_run_id}` : ''}`, OFFLINE: 'offline', ERROR: 'error: cannot start a browser' }[stt] || stt.toLowerCase();
    const dot = { ONLINE: 'on', BUSY: 'run', ERROR: 'bad' }[stt] || '';
    const tip = `${kind} · last seen ${stAgo(x.last_seen_at)}${x.health && x.health.error ? ' · ' + x.health.error : ''}`;
    return `<span class="st-chip plain" style="background:var(--st-surface-2);border:1px solid var(--st-line);color:var(--st-text);padding:5px 10px;gap:7px" title="${esc(tip)}"><span class="st-dot ${dot}"></span>${esc(x.name)} <span class="st-muted" style="font-weight:400">${esc(kind)} · ${esc(label)}</span></span>`;
  }).join('');
}
const ST_RUN_FILTERS = [['all', 'All'], ['active', 'Running & queued'], ['PASSED', 'Passed'], ['FAILED', 'Failed'], ['NOT_VERIFIED', 'Not verified'], ['BLOCKED', 'Blocked'], ['CANCELLED', 'Cancelled']];
function stRunsTable() {
  const runs = st.runsData || [];
  const sel = st.runStatus || 'all';
  const match = (x, k) => k === 'all' || (k === 'active' ? ST_ACTIVE.has(x.status) : x.status === k);
  _stEl('st-run-seg').innerHTML = ST_RUN_FILTERS.map(([k, l]) => { const n = runs.filter((x) => match(x, k)).length;
    return (k === 'all' || n) ? `<button role="tab" aria-selected="${sel === k}" class="${sel === k ? 'active' : ''}" onclick="st.runStatus=${jsArg(k)};stRunsTable()">${esc(l)} <span class="st-count">${n}</span></button>` : ''; }).join('');
  const q = (st.runQ || '').toLowerCase().trim();
  const rows = runs.filter((x) => match(x, sel) && (!q || [x.test_key, x.test_name, x.suite_name, x.environment_name, '#' + x.id].join(' ').toLowerCase().includes(q)));
  const bar = (c) => { const t = Object.entries(c || {}).filter(([k]) => k !== 'DONE').reduce((a, [, v]) => a + v, 0); if (!t) return '';
    const seg = [['PASSED', '#22a55a'], ['FAILED', '#dc2626'], ['BLOCKED', '#ea580c'], ['NOT_RUN', '#c3c7cf'], ['SKIPPED', '#e3e5ea'], ['CANCELLED', '#c3c7cf']].map(([k, col]) => c[k] ? `<i style="width:${100 * c[k] / t}%;background:${col}"></i>` : '').join('');
    return `<div class="st-bar thin" style="display:flex;width:120px;margin-bottom:4px">${seg}</div>`; };
  _stEl('st-run-table').innerHTML = rows.length ? `<div class="st-scroll"><table class="st-table"><tr><th>Run</th><th>What</th><th>Environment</th><th>Result</th><th>Steps</th><th>Runner</th><th>Started</th><th>Duration</th></tr>
      ${rows.map((x) => `<tr class="click ${x.status === 'FAILED' || x.status === 'BLOCKED' ? 'st-row-bad' : x.status === 'NOT_VERIFIED' ? 'st-row-warn' : ''}" tabindex="0" data-rec="${Number(x.id)}" onclick="stGo('runs', ${x.id})" onkeydown="if(event.key==='Enter')this.click()"><td class="st-num">#${x.id}</td>
        <td>${x.kind === 'suite' ? `<b>Suite</b> ${esc(x.suite_name || '')}` : `<b>${esc(x.test_key || '')}</b> ${esc(x.test_name || '')} <span class="st-muted">v${x.test_version}</span>`}
        ${x.is_fixture_environment ? ' <span class="st-chip fixture">Fixture</span>' : ''}<div class="st-muted">${esc(x.browser)} · ${esc(x.trigger)}</div></td><td class="st-muted">${esc(x.environment_name || '')}</td><td>${stChip(x.status)}</td>
        <td class="st-muted">${x.summary && x.summary.counts ? bar(x.summary.counts) + Object.entries(x.summary.counts).filter(([k]) => k !== 'DONE').map(([k, v]) => `${v} ${esc((ST_STATUS_TEXT[k] || k).toLowerCase())}`).join(', ') : ST_ACTIVE.has(x.status) ? (x.status === 'RUNNING' ? 'In progress…' : 'Waiting for a runner') : ''}</td>
        <td class="st-muted">${x.kind === 'suite' ? '—' : String(x.worker_id || '').startsWith('agent:') ? 'Customer agent' : x.worker_id ? 'QAVA runner' : '—'}</td>
        <td class="st-muted">${stAgo(x.started_at || x.created_at)}</td><td class="st-muted st-num">${stDur(x.started_at, x.finished_at)}</td></tr>`).join('')}</table></div>`
    : runs.length ? stEmpty('No runs match', 'Change the filter or the search text.', `<button class="st-btn" onclick="st.runStatus='all';st.runQ='';stRuns()">Clear filters</button>`, 'search')
    : stEmpty('No runs yet', 'Open a test and choose Run, or run a suite.', stCan('run_automation') ? `<button class="st-btn" onclick="stGo('tests')">Open Test Repository</button>` : '', 'play');
}
async function stRunDetail(id) {
  const r = await stJson(`${_stBase()}/runs/${id}`);
  st.runId = id; st.recLabel = `Run #${id}`;
  const rca = r.rca || {};
  const steps = r.steps || [];
  const what = r.kind === 'suite' ? `Suite: ${r.suite_name || ''}` : `${r.test_key || ''} ${r.test_name || ''} · v${r.test_version}`;
  const runner = r.summary && r.summary.runner === 'customer_agent' ? `Customer-hosted agent ${r.summary.agent || ''}` : r.worker_id ? 'QAVA runner' : 'Not started yet';
  const counts = {}; steps.forEach((s) => { counts[s.status] = (counts[s.status] || 0) + 1; });
  const checks = steps.filter((s) => s.is_assertion); const checksOk = checks.filter((s) => s.status === 'PASSED').length;
  const shots = steps.filter((s) => s.screenshot);
  st.runStepFilter = st.runStepFilterFor === id ? st.runStepFilter : 'all'; st.runStepFilterFor = id;
  _stEl('st-body').innerHTML = `
    <div class="st-row" style="margin-bottom:12px">${stBackHtml()}${r.parent_run_id ? `<button class="st-btn ghost" onclick="stGo('runs', ${r.parent_run_id})">↑ Suite run #${r.parent_run_id}</button>` : ''}
      ${r.kind === 'test' ? `<button class="st-btn ghost" onclick="stGo('builder', ${r.test_id})">Open test</button>` : ''}</div>
    <div class="st-banner ${esc(r.status)}"><div style="flex:1;min-width:260px"><h2>${stChip(r.status)} Run #${r.id} · ${esc(what)}</h2><p>${esc(r.verdict_reason || (ST_ACTIVE.has(r.status) ? 'In progress…' : ''))}</p>
      ${r.kind === 'test' && steps.length ? `<div class="st-stat-strip">${['PASSED', 'FAILED', 'BLOCKED', 'NOT_RUN', 'SKIPPED', 'CANCELLED'].filter((k) => counts[k]).map((k) => `<span><span class="st-chip ${k}" style="padding:2px 6px">${esc(ST_STATUS_TEXT[k])}</span><b class="st-num">${counts[k]}</b></span>`).join('')}
        <span>Checks passed <b class="st-num">${checksOk} of ${checks.length}</b></span>${shots.length ? `<span>Screenshots <b class="st-num">${shots.length}</b></span>` : ''}</div>` : ''}
      <p style="margin-top:8px">${esc(r.environment_name || '')} · ${esc(r.browser)} · started ${stTime(r.started_at)} · ${stDur(r.started_at, r.finished_at)} · ${esc(r.trigger)}
        · runner: ${esc(runner)}</p></div>
      <div class="st-row">${ST_ACTIVE.has(r.status) && stCan('run_automation') ? `<button class="st-btn" onclick="stRunCancel(${r.id})">Cancel</button>` : ''}
        ${!ST_ACTIVE.has(r.status) && stCan('run_automation') ? `<button class="st-btn" onclick="stRerun(${r.id})">Run again</button>` : ''}
        ${!ST_ACTIVE.has(r.status) ? `<button class="st-btn dark" onclick="_openDownload(${jsArg(`${_stBase()}/runs/${r.id}/report.html`)}, ${jsArg(`qava-run-${r.id}.html`)})">Evidence report</button>` : ''}
        ${r.kind === 'test' && r.status === 'PASSED' ? `<button class="st-btn ghost" onclick="stGo('guide', ${r.test_id})">Training guide</button>` : ''}</div></div>
    ${r.is_fixture_environment ? '<div class="st-msg show info">This run used the local fixture application. It proves the product mechanics, not compatibility with a customer system.</div>' : ''}
    <div id="st-run-analysis">${rca.title ? `<div class="st-card" style="border-left:3px solid ${r.status === 'NOT_VERIFIED' ? 'var(--amber)' : 'var(--danger)'}"><h3>Why: ${esc(rca.title)} <span class="st-muted">Failure analysis · ${rca.generated_by === 'rules' ? 'evidence rules' : 'AI'} · confidence ${Math.round((rca.confidence || 0) * 100)}%</span></h3>
      <p style="font-size:13px;margin:0 0 6px">${esc(rca.explanation)}</p><p style="font-size:13px;margin:0"><b>What to do:</b> ${esc(rca.recommendation)}</p>
      ${rca.history && rca.history.note ? `<p class="st-muted" style="margin:6px 0 0">${esc(rca.history.note)}</p>` : ''}${rca.mutating_step ? '<p class="st-muted" style="margin:6px 0 0">The failed step changes business data, so it was not retried. Check the application for a partial transaction before running again.</p>' : ''}
      ${(rca.healing_proposals || []).length ? `<p style="margin:6px 0 0"><a href="#" onclick="stGo('objects');return false">Review ${rca.healing_proposals.length} healing suggestion${rca.healing_proposals.length > 1 ? 's' : ''}</a></p>` : ''}</div>` : ''}</div>
    ${r.kind === 'suite' ? `<div class="st-card"><h3>Tests in this run <span class="st-muted">${(r.children || []).length}</span></h3><table class="st-table"><tr><th>Run</th><th>Test</th><th>Browser</th><th>Result</th><th>Detail</th></tr>${(r.children || []).map((c) => `<tr class="click ${c.status === 'FAILED' || c.status === 'BLOCKED' ? 'st-row-bad' : ''}" onclick="stGo('runs', ${c.id})"><td class="st-num">#${c.id}</td><td>${esc(c.test_name)}</td><td class="st-muted">${esc(c.browser)}</td><td>${stChip(c.status)}</td><td class="st-muted">${esc(c.verdict_reason)}</td></tr>`).join('')}</table></div>`
      : `<div class="st-card"><div class="st-card-head"><h3>Steps <span class="st-muted">${steps.length}</span></h3>${steps.length ? `<div class="st-seg" aria-label="Filter steps">${[['all', 'All steps'], ['problems', 'Problems only'], ['checks', 'Checks only']].map(([k, l]) => `<button class="${st.runStepFilter === k ? 'active' : ''}" onclick="st.runStepFilter=${jsArg(k)};stRunDetail(${r.id})">${esc(l)}</button>`).join('')}</div>` : ''}</div>
        ${steps.length ? `<div class="st-timeline">${steps.filter((s) => st.runStepFilter === 'all' || (st.runStepFilter === 'checks' ? s.is_assertion : !['PASSED', 'DONE', 'SKIPPED'].includes(s.status))).map((s) => `<div class="st-timeline-item ${esc(s.status)}">
        <div class="st-timeline-rail"><span class="st-timeline-dot"></span></div>
        <div class="st-timeline-body">
          <div class="st-timeline-head"><span class="st-mono st-timeline-n">${esc(s.path)}</span><span class="st-timeline-desc">${esc(s.description)}</span>${s.mutating ? ' <span class="fb2-badge commit">changes data</span>' : ''}${s.is_assertion ? ' <span class="fb2-badge check">check</span>' : ''}${s.iteration ? `<span class="st-muted">${esc(s.iteration)}</span>` : ''}${s.detail && s.detail.window && s.detail.window !== 'main' ? ` <span class="fb2-badge win" title="This step ran in another window or tab">${esc(s.detail.window.replace(/_/g, ' '))}</span>` : ''}
            <span class="st-timeline-spacer"></span>${stChip(s.status)}${s.duration_ms ? `<span class="st-muted">${(s.duration_ms / 1000).toFixed(1)} s</span>` : ''}</div>
          ${s.message || s.expected || s.actual || s.winning_index ? `<div class="st-timeline-detail">${s.message ? esc(s.message) : ''}${s.expected ? `<div class="st-muted">Expected: ${esc(s.expected)}</div>` : ''}${s.actual && s.action !== 'navigate' ? `<div class="st-muted">Actual: ${esc(s.actual)}</div>` : ''}${s.winning_index ? `<div class="st-muted" style="color:var(--amber)">Found with fallback locator #${s.winning_index + 1}</div>` : ''}</div>` : ''}
          ${stApiDetailHtml(s.detail)}${stStepEvidenceHtml(s.detail)}
          ${s.screenshot ? `<img class="st-thumb" data-ev="${r.id}|${esc(s.screenshot)}" alt="Screenshot of step ${esc(s.path)}">` : ''}
        </div></div>`).join('')}</div>`
        : stEmpty(ST_ACTIVE.has(r.status) ? 'Waiting for the runner…' : 'No steps were recorded', ST_ACTIVE.has(r.status) ? 'Step results appear here as the runner reports them.' : esc(r.verdict_reason || ''), '', ST_ACTIVE.has(r.status) ? 'clock' : 'alert')}</div>
      ${shots.length ? `<div class="st-card"><h3>Evidence <span class="st-muted">${shots.length} screenshot${shots.length === 1 ? '' : 's'} · click to enlarge</span></h3><div class="st-gallery">${shots.map((s) => `<figure><img data-ev="${r.id}|${esc(s.screenshot)}" alt="Step ${esc(s.path)}: ${esc(s.description)}"><figcaption>${esc(s.path)} · ${esc(s.description)}</figcaption></figure>`).join('')}</div></div>` : ''}
      <details class="st-card"><summary style="cursor:pointer;font-size:13px;font-weight:500">Runner log (${(r.logs || []).length})</summary><pre class="st-mono" style="white-space:pre-wrap;margin:10px 0 0;line-height:1.6">${(r.logs || []).map((l) => `${new Date(l.created_at * 1000).toLocaleTimeString()}  ${esc(l.message)}`).join('\n')}</pre></details>`}`;
  stHydrateImages(_stEl('st-body'));
  stStopPolls();
  if (ST_ACTIVE.has(r.status)) st.poll = setInterval(() => { if (st.area === 'runs' && st.runId === id) stRunDetail(id); }, 2500);
  else if (r.kind === 'test' && ['FAILED', 'BLOCKED', 'NOT_VERIFIED', 'CANCELLED'].includes(r.status)) stRunAnalysis(r.id);
}
// Failure analysis from the run's own recorded evidence. Always labelled as a
// possible cause; the optional AI hypotheses must cite evidence ids.
async function stRunAnalysis(id) {
  let a; try { a = await stJson(`${_stBase()}/runs/${id}/analysis`); } catch (e) { return; }
  const el = _stEl('st-run-analysis'); if (!el || st.runId !== id || !a.applicable) return;
  const ai = st.aiStatus || await stJson(`${_stBase()}/ai/status`).catch(() => ({ available: false })); st.aiStatus = ai;
  const tone = a.status === 'NOT_VERIFIED' ? 'var(--amber)' : 'var(--danger)';
  el.innerHTML = `<div class="st-card" style="border-left:3px solid ${tone}" id="st-fa"><div class="st-card-head"><h3>Failure analysis: ${esc(a.failure_class_label)} <span class="st-muted">${esc(a.generated_by === 'rules' ? 'evidence rules' : 'AI')} · confidence ${esc(a.confidence_level.toLowerCase())} (${Math.round(a.confidence * 100)}%)</span></h3>
      ${stCan('run_automation') ? `<button class="st-btn sm" onclick="stRunAnalysisAi(${id})" ${ai.available ? '' : `disabled title="${esc(ai.reason || 'No AI provider configured')}"`}>Ask AI for hypotheses</button>` : ''}</div>
    <p style="font-size:13px;margin:0 0 6px"><b>${esc(a.summary)}</b></p>
    <p style="font-size:13px;margin:0 0 6px"><b>Possible cause (not confirmed):</b> ${esc(a.possible_cause)}</p>
    <p style="font-size:13px;margin:0 0 6px"><b>Suggested action:</b> ${esc(a.suggested_action)}</p>
    ${a.failed_step ? `<p class="st-muted" style="margin:0 0 4px">Failed step ${esc(a.failed_step.path)} (${esc(a.failed_step.action)}): ${esc(a.failed_step.description || '')}${a.failed_step.mutating ? ' · changes data, so it was not retried' : ''}${a.previous_step ? ` · last passed step ${esc(a.previous_step.path)}: ${esc(a.previous_step.description || '')}` : ''}</p>` : ''}
    ${a.uncertainty.length ? `<p class="st-muted" style="margin:0 0 4px">Uncertainty: ${a.uncertainty.map(esc).join(' ')}</p>` : ''}
    ${a.alternatives.length ? `<p class="st-muted" style="margin:0 0 4px">Also consider: ${a.alternatives.map(esc).join(' ')}</p>` : ''}
    ${a.history && a.history.note ? `<p class="st-muted" style="margin:0 0 4px">${esc(a.history.note)}</p>` : ''}
    ${(a.healing_proposals || []).length ? `<p style="margin:4px 0"><a href="#" onclick="stGo('objects');return false">Review ${a.healing_proposals.length} locator suggestion${a.healing_proposals.length > 1 ? 's' : ''}</a></p>` : ''}
    <details style="margin-top:6px"><summary style="cursor:pointer;font-size:13px">Evidence (${a.evidence.length})</summary><table class="st-table">${a.evidence.map((e) => `<tr><td class="st-mono">${esc(e.id)}</td><td><b>${esc(e.title)}</b><div class="st-muted">${esc(e.detail)}</div>${e.fragility ? `<div class="st-muted">Locator health: ${esc(e.fragility)}${(e.fragility_reasons || []).length ? ' · ' + esc(e.fragility_reasons.join('; ')) : ''}</div>` : ''}</td></tr>`).join('')}</table></details>
    <p class="st-help" style="margin:6px 0 0">${esc(a.label)}</p><div id="st-fa-ai"></div></div>`;
}
async function stRunAnalysisAi(id) {
  const out = _stEl('st-fa-ai'); if (!out) return;
  out.innerHTML = '<p class="st-muted">Asking the AI provider…</p>';
  try {
    const r = await stJson(`${_stBase()}/runs/${id}/analysis/ai`, { method: 'POST' });
    out.innerHTML = `<div class="st-rec-item" style="margin-top:8px;border-left:3px solid var(--st-info, #2563eb)"><b>AI hypotheses</b> <span class="st-chip info plain">AI · not confirmed</span>${r.summary ? `<p style="font-size:13px;margin:4px 0">${esc(r.summary)}</p>` : ''}
      ${r.hypotheses.length ? r.hypotheses.map((h) => `<div style="margin:6px 0"><b style="font-size:13px">${esc(h.category_label)}</b> <span class="st-muted">${esc(h.confidence)} confidence · evidence ${esc(h.evidence_ids.join(', '))}</span><div style="font-size:13px">${esc(h.cause)}</div>${h.how_to_confirm ? `<div class="st-muted">To confirm: ${esc(h.how_to_confirm)}</div>` : ''}</div>`).join('') : '<p class="st-muted">The AI did not offer a hypothesis tied to the recorded evidence.</p>'}
      ${r.dropped_uncited ? `<p class="st-muted">${r.dropped_uncited} hypothesis(es) dropped because they cited no recorded evidence.</p>` : ''}<p class="st-help">${esc(r.label)}</p></div>`;
  } catch (e) { out.innerHTML = `<div class="st-msg show warn" style="position:static;margin-top:8px">${esc(e.message)}</div>`; }
}
async function stRunCancel(id) { try { await stJson(`${_stBase()}/runs/${id}/cancel`, { method: 'POST' }); stRunDetail(id); } catch (e) { stMsg(e.message, 'bad'); } }
async function stRerun(id) { try { const r = await stJson(`${_stBase()}/runs/${id}/rerun`, { method: 'POST' }); stGo('runs', r.run.id); } catch (e) { stMsg(e.message, 'bad'); } }

// ── Training guide ──────────────────────────────────────────────────────────
async function stGuide(testId) {
  const g = await stJson(`${_stBase()}/tests/${testId}/guide`);
  st.recLabel = g.test.test_key || 'test'; st.recKind = g.test.kind || 'test';
  _stEl('st-body').innerHTML = `<div class="st-row" style="margin-bottom:10px">${stBackHtml()}<button class="st-btn ghost" onclick="window.print()">Print</button></div>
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
  const trendPts = (r.trend || []).map((b) => ({ label: b.label, n: b.runs, value: b.runs ? (b.PASSED || 0) / b.runs : null }));
  const flaky = r.per_test.filter((t) => t.flip_rate >= 0.4 && t.runs >= 4).length;
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Reports &amp; Analytics</h1><p class="st-sub">Results, trends, flaky tests, failure causes and locator health from recorded runs. ${r.fixture_runs ? `${r.fixture_runs} of ${tot} runs in this period used the fixture application.` : ''}</p></div>
      ${document.querySelector('.nav-item[data-page="automation"]:not(.hidden)') ? `<button class="st-btn" onclick="navigateTo('automation');automationInit()" title="Coverage by pillar, execution evidence and the release-to-release comparison">Release coverage and comparison</button>` : ''}
      <div class="st-seg" aria-label="Period">${[7, 30, 90, 365].map((d) => `<button class="${d === days ? 'active' : ''}" onclick="st.repDays=${d};stReports()">${d === 365 ? '12 months' : d + ' days'}</button>`).join('')}</div></div>
    <div class="st-grid st-g5">${stKpi('activity', 'Test runs', tot, `in the last ${days} days`)}${stKpi('check', 'Passed (verified)', tot ? Math.round(100 * sc.PASSED / tot) + '%' : '—', `${sc.PASSED} passed · ${sc.FAILED} failed`, '', tot ? (sc.PASSED / tot >= .8 ? 'ok' : sc.PASSED / tot >= .5 ? 'warn' : 'bad') : '')}
      ${stKpi('alert', 'Not verified', sc.NOT_VERIFIED, 'runs with no passed check', '', sc.NOT_VERIFIED ? 'warn' : '')}${stKpi('alert', 'Blocked', sc.BLOCKED, 'could not run or finish', '', sc.BLOCKED ? 'bad' : '')}${stKpi('clock', 'Average duration', r.avg_duration_s == null ? '—' : r.avg_duration_s + ' s', flaky ? `${flaky} flaky test${flaky === 1 ? '' : 's'}` : 'no flaky tests')}</div>
    <div class="st-grid st-g21" style="margin-top:16px"><div class="st-card"><div class="st-card-head"><h3>Pass rate over time <span class="st-muted">per ${esc(r.bucket || 'day')}, bars show run volume</span></h3></div>${tot ? stLine(trendPts, { aria: `Pass rate per ${r.bucket || 'day'} over the last ${days} days` }) : stEmpty('No finished runs in this period', 'Runs appear here once a runner finishes them.', '', 'activity')}</div>
      <div class="st-card"><h3>Result mix</h3>${stDonut(sc)}</div></div>
    <div class="st-grid st-g2" style="margin-top:16px">
      <div class="st-card"><h3>Failure causes <span class="st-muted">from failure analysis of each run</span></h3>${causes.length ? causes.map(([k, v]) => `<div style="margin:8px 0"><div class="st-row" style="justify-content:space-between;font-size:13px"><span>${esc(k)}</span><span class="st-muted st-num">${v}</span></div><div class="st-bar" style="margin-top:5px"><i style="width:${100 * v / maxC}%;background:var(--st-bad)"></i></div></div>`).join('') : stEmpty('No failures in this period', '', '', 'check')}</div>
      <div class="st-card"><h3>Results by browser</h3>${Object.keys(r.by_browser || {}).length ? `<table class="st-table"><tr><th>Browser</th>${Object.keys(ST_COLORS).map((k) => `<th>${esc(ST_STATUS_TEXT[k])}</th>`).join('')}</tr>${Object.entries(r.by_browser).map(([b, c]) => `<tr><td>${esc(b)}</td>${Object.keys(ST_COLORS).map((k) => `<td class="st-num">${c[k] || 0}</td>`).join('')}</tr>`).join('')}</table>` : '<div class="st-muted">—</div>'}</div></div>
    <div class="st-card"><h3>Tests <span class="st-muted">lowest pass rate first · flip rate = how often the result changes between runs</span></h3>${r.per_test.length ? `<div class="st-scroll"><table class="st-table"><tr><th>Test</th><th>Runs</th><th>Pass rate</th><th>Failed</th><th>Not verified</th><th>Blocked</th><th>Flip rate</th><th>Last</th></tr>
      ${r.per_test.map((t) => `<tr class="click" tabindex="0" data-rec="${Number(t.test_id)}" onclick="stGo('builder', ${t.test_id})" onkeydown="if(event.key==='Enter')this.click()"><td>${esc(t.test_key || '')} ${esc(t.name || '')}${t.flip_rate >= 0.4 && t.runs >= 4 ? ' <span class="st-chip warn">flaky</span>' : ''}</td><td>${t.runs}</td><td><div class="st-row"><div class="st-bar" style="width:80px"><i style="width:${t.pass_rate * 100}%"></i></div>${Math.round(t.pass_rate * 100)}%</div></td>
        <td>${t.failed}</td><td>${t.not_verified}</td><td>${t.blocked}</td><td>${Math.round(t.flip_rate * 100)}%</td><td>${stChip(t.last)}</td></tr>`).join('')}</table></div>` : '<div class="st-muted">No runs in this period.</div>'}</div>
    <div class="st-grid st-g2"><div class="st-card"><h3>By application</h3>${Object.keys(r.by_application).length ? `<table class="st-table"><tr><th>Application</th>${Object.keys(ST_COLORS).map((k) => `<th>${esc(ST_STATUS_TEXT[k])}</th>`).join('')}</tr>${Object.entries(r.by_application).map(([a, c]) => `<tr><td>${esc((st.meta.adapters.find((x) => x.key === a) || {}).name || a)}</td>${Object.keys(ST_COLORS).map((k) => `<td>${c[k] || 0}</td>`).join('')}</tr>`).join('')}</table>` : '<div class="st-muted">—</div>'}</div>
      <div class="st-card"><h3>Impact analysis</h3><p class="st-muted">Which tests and suites are affected if these objects change (directly, or through components that use them)?</p>
        <select id="im-obj" multiple size="5" aria-label="Objects to analyse">${loc.objects.map((o) => `<option value="${o.object_id}">${esc(o.page ? o.page + ' › ' : '')}${esc(o.name)}</option>`).join('')}</select>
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
  const canRun = stCan('run_automation');
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Environments</h1><p class="st-sub">The applications QAVA records and runs against, how it signs in, and which runner executes. Credentials are encrypted and only used by the runner; customers who cannot share credentials run a QAVA agent inside their network and keep them there.</p></div>
      ${can && st.envs.length ? '<button class="st-btn dark" onclick="stEnvEdit()">Register environment</button>' : ''}</div>
    ${st.envs.length ? `<div class="st-grid st-g2">${st.envs.map((e) => {
      const chk = e.last_check || {};
      const off = e.enabled === false;
      const reach = e.status === 'REACHABLE' ? stChip('REACHABLE') : e.status === 'UNREACHABLE' ? stChip('UNREACHABLE') : stChip('NOT_CHECKED');
      const signin = e.last_run ? stChip(e.last_run.status) : '<span class="st-muted">not run yet</span>';
      const cred = e.credential_mode === 'agent_local' ? 'credentials stay on the agent' : e.has_password ? 'password stored (encrypted)' : 'no password';
      const conn = chk.checked_at ? stEnvConnHtml(chk) : '';
      return `<div class="st-card${off ? ' st-env-off' : ''}" data-env="${e.id}"><div class="st-card-head"><h3>${esc(e.name)} <span class="st-chip plain tier-${esc(e.tier)}">${esc(e.tier)}</span>${e.is_fixture ? ' <span class="st-chip fixture">Fixture app</span>' : ''}${off ? ' ' + stChip('DEACTIVATED') : ''}</h3></div>
      <p class="st-muted" style="margin:-6px 0 12px">${esc(e.adapter.name)} · ${stChip(e.adapter.status)}</p>
      ${off ? '<div class="st-msg show warn" style="position:static;margin:0 0 10px">Deactivated: no new recording or run can use this environment until it is activated again. Its settings and history are kept.</div>' : ''}
      <dl class="st-kv"><dt>URL</dt><dd class="st-mono">${esc(e.base_url)}</dd><dt>Approved hosts</dt><dd class="st-mono">${esc(e.allowed_hosts.join(', '))}</dd>
        <dt>Sign-in</dt><dd>${esc({ form_login: 'Sign-in form', none: 'No sign-in', sso_oidc: 'SSO (OIDC)', manual_session: 'Manual session' }[e.auth_type] || e.auth_type)} · ${e.credential_username ? esc(e.credential_username) : 'no user'} · ${cred}</dd>
        <dt>Runner</dt><dd>${e.runner_provider === 'agent' ? 'Customer-hosted agent' : 'QAVA runner'}</dd>
        <dt>Connection</dt><dd>${reach}${conn}</dd>
        <dt>Last run here</dt><dd>${signin}</dd></dl>
      <div class="st-env-conns" id="st-env-conns-${e.id}"><div class="st-muted">Loading API connections…</div></div>
      <div class="st-row" style="margin-top:14px">${can ? `<button class="st-btn" onclick="stEnvCheck(${e.id})">Check connection</button>` : ''}${canRun && !off ? `<button class="st-btn" onclick="stEnvSignIn(${e.id})">Run sign-in check</button>` : ''}
        <span class="st-spacer" style="flex:1"></span>${can ? `<button class="st-btn ghost" onclick="stEnvEdit(${e.id})">Edit</button><button class="st-btn ghost" onclick="stEnvToggle(${e.id}, ${off ? 'true' : 'false'})">${off ? 'Activate' : 'Deactivate'}</button><button class="st-btn ghost danger" onclick="stEnvDelete(${e.id})">Remove</button>` : ''}</div></div>`; }).join('')}</div>`
      : stEmpty('No environments', 'Register the DEV or TEST instance you want to record and run against. Recording and runs are never allowed on PROD.', can ? '<button class="st-btn dark" onclick="stEnvEdit()">Register environment</button>' : '', 'env')}
    <div class="st-card"><div class="st-card-head"><h3>Runners</h3>${can ? '<button class="st-btn" onclick="stWorkerAdd()">Register a customer agent</button>' : ''}</div><p class="st-muted" style="margin:-4px 0 12px">A runner is online only while it is reporting in, and healthy only when its own browser self-test passes: it launches a real browser, renders a page and closes it. A runner in Error takes no runs.</p>
      ${w.workers.length ? `<table class="st-table" id="st-runners"><tr><th>Name</th><th>Kind</th><th>State</th><th>Browser check</th><th>Environments</th><th>Last seen</th><th></th></tr>${w.workers.map((x) => { const envIds = (x.capabilities || {}).environment_ids; const rep = (x.capabilities || {}).reported || {};
        return `<tr data-runner="${x.id}"><td><b>${esc(x.name)}</b>${rep.version ? `<div class="st-muted">agent ${esc(rep.version)}${rep.hostname ? ' · ' + esc(rep.hostname) : ''}</div>` : ''}</td><td>${esc(x.kind === 'local' ? 'QAVA runner' : x.kind === 'agent' ? 'Customer agent' : 'Cloud runner')}</td>
        <td>${stChip(x.state)}${x.state === 'BUSY' && x.current_run_id ? ` <a href="#" onclick="stGo('runs', ${x.current_run_id});return false" class="st-muted">run #${x.current_run_id}</a>` : ''}</td>
        <td>${stRunnerHealth(x)}</td>
        <td class="st-muted">${x.kind === 'local' ? 'all QAVA-runner environments' : envIds && envIds.length ? envIds.map((id) => esc((st.envs.find((e) => e.id === id) || { name: '#' + id }).name)).join(', ') : 'all agent environments'}</td><td class="st-muted">${stAgo(x.last_seen_at)}${x.token_expires_at ? `<div ${x.token_expires_at * 1000 < Date.now() ? 'style="color:#b91c1c"' : ''}>Token ${x.token_expires_at * 1000 < Date.now() ? 'expired' : 'expires'} ${esc(new Date(x.token_expires_at * 1000).toLocaleDateString())}</div>` : ''}</td>
        <td style="text-align:right;white-space:nowrap">${can && x.project_id ? `<button class="st-btn sm ghost" onclick="stWorkerRotate(${Number(x.id)})">Rotate token</button>` : ''}${canRun && x.state !== 'OFFLINE' ? `<button class="st-btn sm ghost" onclick="stWorkerCheck(${x.id})" ${x.health_check_pending ? 'disabled' : ''}>${x.health_check_pending ? 'Checking…' : 'Check browser'}</button>` : ''}${can && x.project_id ? `<button class="st-btn sm ghost danger" onclick="stWorkerRevoke(${x.id})">Revoke</button>` : ''}</td></tr>`; }).join('')}</table>`
        : stEmpty('No runner has connected yet', 'Start a QAVA runner with <span class="st-mono">python -m core.automation_studio.worker</span>, or register a customer-hosted agent.', '', 'runner')}</div>
    <details class="st-card"><summary style="cursor:pointer;font-size:14px;font-weight:600">Application support <span class="st-muted" style="font-weight:400">— what QAVA can honestly claim for each application today</span></summary><table class="st-table" style="margin-top:12px"><tr><th>Application</th><th>Status</th><th>Capabilities</th></tr>${st.meta.adapters.map((a) => `<tr><td><b>${esc(a.name)}</b><div class="st-muted">${esc(a.summary)}</div></td><td>${stChip(a.status)}</td><td><div class="st-caps">${Object.entries(a.capabilities).map(([k, v]) => `<span>${esc(k.replace(/_/g, ' ').replace(/^./, (x) => x.toUpperCase()))} ${stChip(v)}</span>`).join('')}</div></td></tr>`).join('')}</table></details>`;
  stEnvConnsLoad(can);
  // A requested browser check is done by the runner on its next poll: refresh until it reports.
  if (w.workers.some((x) => x.health_check_pending)) st.poll = setTimeout(() => { st.poll = null; if (st.area === 'environments') stEnvironments(); }, 3000);
}
// The last connection check: what failed (connection) or what the app asked for (sign-in).
function stEnvConnHtml(chk) {
  const reason = chk.reason ? ' <span class="st-muted">(' + esc(String(chk.reason).split('_').join(' ').toLowerCase()) + ')</span>' : '';
  const meta = [stAgo(chk.checked_at), chk.http_status ? 'HTTP ' + chk.http_status : '', chk.elapsed_ms != null ? chk.elapsed_ms + ' ms' : '',
    chk.from ? 'from ' + chk.from : ''].filter(Boolean).map(esc).join(' · ');
  return '<div class="st-conn">' + esc(chk.message || '') + reason + '<div class="st-muted">' + meta + '</div>'
    + (chk.note ? '<div class="st-muted">' + esc(chk.note) + '</div>' : '') + '</div>';
}
// What the runner itself reported from its last browser self-test.
function stRunnerHealth(x) {
  const h = x.health;
  if (!h) return '<span class="st-muted">not reported yet</span>';
  const b = `${esc(h.browser || 'browser')}${h.version ? ' ' + esc(h.version) : ''}`;
  return h.ok ? `<span class="st-chip ok">Passed</span> <span class="st-muted">${b} launched and closed in ${((h.launch_ms || 0) / 1000).toFixed(1)} s · ${stAgo(h.checked_at)}</span>`
    : `<span class="st-chip bad">Failed</span> <span class="st-muted">${esc(h.error || 'the browser did not start')} · ${stAgo(h.checked_at)}</span>`;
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
  catch (e) { stModalError(e.message); }
}
async function stEnvCheck(id) {
  stMsg('Checking the connection…', 'info');
  try {
    const r = await stJson(`${_stBase()}/environments/${id}/check`, { method: 'POST' });
    await stEnvironments();
    stMsg(`${r.check.message || ST_STATUS_TEXT[r.status]}${r.status === 'REACHABLE' ? ' This proves the URL answers; the sign-in check proves a browser can sign in.' : ''}`, r.status === 'REACHABLE' ? 'ok' : 'bad');
  } catch (e) { stMsg(e.message, 'bad'); }
}
async function stEnvToggle(id, enable) {
  if (!enable && !await stAsk('Deactivate this environment? No new recording or run can use it; runs already queued for it are blocked. Its settings and history are kept.')) return;
  try { await stJson(`${_stBase()}/environments/${id}/state`, { method: 'PUT', json: { enabled: !!enable } }); await stEnvironments(); stMsg(enable ? 'Environment activated.' : 'Environment deactivated.', 'ok'); }
  catch (e) { if (!stEnvBlockedDialog(e, 'deactivated')) stMsg(e.message, 'bad'); }
}
async function stEnvSignIn(id) { try { const r = await stJson(`${_stBase()}/environments/${id}/sign-in-check`, { method: 'POST' }); stGo('runs', r.run.id); } catch (e) { stMsg(e.message, 'bad'); } }
async function stEnvDelete(id) {
  if (!await stAsk('Remove this environment? Its stored password is deleted. Past runs and evidence are kept.')) return;
  try { await stJson(`${_stBase()}/environments/${id}`, { method: 'DELETE' }); if (st.envId === id) st.envId = null; await stEnvironments(); stMsg('Environment removed.', 'ok'); }
  catch (e) { if (!stEnvBlockedDialog(e, 'removed')) stMsg(e.message, 'bad'); }
}
// A blocked remove or deactivate: the server names what still uses the
// environment (409 with a `dependencies` object). Show that as an itemised
// list with a way to each item, not as a one-line message.
function stEnvBlockedDialog(e, verb) {
  const d = e && e.status === 409 && e.body && e.body.dependencies;
  if (!d || typeof d !== 'object') return false;
  const names = (rows) => (rows || []).slice(0, 8).map((x) => esc(x.name || `#${x.id}`)).join(', ') + ((rows || []).length > 8 ? ` and ${(rows || []).length - 8} more` : '');
  const groups = [
    ['Runs queued or running', d.active_runs, (rows) => rows.slice(0, 8).map((r) => `<a href="#" onclick="stCloseModal();stGo('runs', ${Number(r.id)});return false">#${Number(r.id)}</a>`).join(', '), 'runs', 'Open Execution Centre'],
    ['Recordings in progress', d.recordings, (rows) => `${rows.length} recording${rows.length === 1 ? '' : 's'}`, 'record', 'Open Record & Create'],
    ['Suites that run here', d.suites, names, 'suites', 'Open Test Suites'],
    ['Enabled schedules', d.schedules, names, 'suites', 'Open Test Suites'],
    ['Customer agents assigned to it', d.agents, names, null, ''],
  ].filter((g) => Array.isArray(g[1]) && g[1].length);
  if (!groups.length) return false;
  stModal(`<h3>This environment is still in use</h3>
    <p class="st-help">It cannot be ${esc(verb)} until these are finished or moved to another environment.</p>
    <table class="st-table">${groups.map(([label, rows, fmt, area, go]) => `<tr><td><b>${esc(label)}</b> <span class="st-muted">${rows.length}</span></td><td>${fmt(rows)}</td>
      <td style="text-align:right">${area ? `<button class="st-btn sm ghost" onclick="stCloseModal();stGo(${jsArg(area)})">${esc(go)}</button>` : ''}</td></tr>`).join('')}</table>
    <div class="st-row" style="margin-top:12px;justify-content:flex-end"><button class="st-btn" onclick="stCloseModal()">Close</button></div>`);
  return true;
}
async function stWorkerCheck(id) {
  try { const r = await stJson(`${_stBase()}/workers/${id}/health-check`, { method: 'POST' }); stMsg(r.note, 'info'); await stEnvironments(); }
  catch (e) { stMsg(e.message, 'bad'); }
}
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
  } catch (e) { stModalError(e.message); }
}
async function stWorkerRotate(id) {
  if (!await stAsk('Rotate this runner\'s token? The current token stops working immediately; the agent must be restarted with the new one.', 'Rotate token')) return;
  try {
    const r = await stJson(`${_stBase()}/workers/${id}/rotate-token`, { method: 'POST' });
    stModal(`<h3>New token for ${esc((r.worker || {}).name || 'this runner')}</h3>
      ${r.note ? `<div class="st-msg show info">${esc(r.note)}</div>` : ''}
      <div class="st-field"><label for="wr-token">Token (shown once)</label><input id="wr-token" type="text" readonly value="${esc(r.token)}" onclick="this.select()"></div>
      ${r.token_expires_at ? `<p class="st-muted">Expires ${esc(new Date(r.token_expires_at * 1000).toLocaleString())}.</p>` : ''}
      <div class="st-row"><button class="st-btn" onclick="stCloseModal();stEnvironments()">Done</button></div>`);
  } catch (e) { stMsg(e.message, 'bad'); }
}
async function stWorkerRevoke(id) { if (!await stAsk('Revoke this agent? It stops receiving runs immediately.')) return; await stJson(`${_stBase()}/workers/${id}`, { method: 'DELETE' }); stEnvironments(); }

// ── Settings & Governance ───────────────────────────────────────────────────
async function stGovernance() {
  const g = await stJson(`${_stBase()}/governance`);
  stSetPerms(g);
  const perms = Object.keys(g.permission_matrix.viewer);
  const isOwner = g.can_manage_members;
  st.gov = g;
  const tab = st.govTab || 'access';
  const tabs = [['access', 'Access & roles', 1 + g.members.length], ['rules', 'Rules', g.policies.length], ['audit', 'Audit trail', g.audit.length], ['recorder', 'Recorder & retention', null]];
  const pretty = (ev) => String(ev || '').replace(/^studio_/i, '').replace(/_/g, ' ').replace(/^./, (x) => x.toUpperCase());
  let panel = '';
  if (tab === 'access') panel = `<div class="st-grid st-g2"><div class="st-card"><h3>Project access</h3><p class="st-muted" style="margin:-4px 0 12px">Only the owner and explicit members can see this project's tests, objects, data, runs and evidence. Being in the same organisation is not enough.</p>
      <table class="st-table"><tr><th>User</th><th>Role</th><th></th></tr><tr><td><b>${esc(g.owner.email || '#' + g.owner.id)}</b></td><td><span class="st-chip info plain">Owner</span></td><td></td></tr>
      ${g.members.map((m) => `<tr><td>${esc(m.email || '#' + m.user_id)}</td><td>Member</td><td style="text-align:right">${isOwner ? `<button class="st-btn sm ghost danger" onclick="stMemberRemove(${m.user_id})">Remove</button>` : ''}</td></tr>`).join('')}</table>
      ${isOwner ? `<div class="st-row" style="margin-top:12px;flex-wrap:nowrap"><label class="st-sr" for="mb-email">Email of the person to add</label><input id="mb-email" type="text" placeholder="colleague@company.com" onkeydown="if(event.key==='Enter')stMemberAdd()"><button class="st-btn" onclick="stMemberAdd()">Add member</button></div><p class="st-help">They must already have a QAVA account. Removing a member stops their running tests at the next step.</p>` : '<p class="st-help">Only the project owner can add or remove members.</p>'}</div>
    <details class="st-card"><summary style="cursor:pointer;font-size:14px;font-weight:600">Permissions by role <span class="st-muted" style="font-weight:400">— your account role: ${esc(g.your_role)}</span></summary><div class="st-scroll" style="margin-top:12px"><table class="st-table"><tr><th>Role</th>${perms.map((p) => `<th>${esc(p.replace('_automation', '').replace(/_/g, ' ').replace(/^./, (x) => x.toUpperCase()))}</th>`).join('')}</tr>
      ${Object.entries(g.permission_matrix).map(([r, ps]) => `<tr ${r === g.your_role ? 'style="background:var(--st-primary-50)"' : ''}><td><b>${esc(r.replace(/_/g, ' '))}</b>${r === g.your_role ? ' <span class="st-muted">(you)</span>' : ''}</td>${perms.map((p) => `<td>${ps[p] ? '<span style="color:var(--st-ok)" aria-label="yes">✓</span>' : '<span class="st-muted" aria-label="no">—</span>'}</td>`).join('')}</tr>`).join('')}</table></div></details></div>`;
  else if (tab === 'rules') panel = `<div class="st-card"><h3>Rules QAVA enforces</h3><p class="st-muted" style="margin:-4px 0 12px">These are enforced by the server for every user and every runner; they cannot be switched off from the interface.</p>
      ${g.policies.map((p) => `<div class="st-rec-item" style="display:flex;gap:10px;align-items:flex-start"><span style="color:var(--st-ok);flex:none">${stSvg('check', 'style="width:16px;height:16px"')}</span><span>${esc(p)}</span></div>`).join('')}</div>`;
  else if (tab === 'audit') panel = `<div class="st-card"><div class="st-card-head"><h3>Audit trail <span class="st-muted">latest ${g.audit.length}</span></h3><div class="st-search" style="width:280px;max-width:100%">${stSvg('search')}<input type="search" id="gov-q" placeholder="Filter events" aria-label="Filter audit events" oninput="stGovAuditFilter(this.value)"></div></div>
      ${g.audit.length ? `<div class="st-scroll"><table class="st-table" id="gov-audit"><tr><th>When</th><th>Event</th><th>User</th><th>Resource</th><th>Detail</th></tr>${g.audit.map((a) => `<tr><td class="st-muted" style="white-space:nowrap">${esc(a.created_at ? new Date((typeof a.created_at === 'number' ? a.created_at * 1000 : a.created_at)).toLocaleString() : '')}</td><td title="${esc(a.event)}"><b>${esc(pretty(a.event))}</b><div class="st-muted st-mono">${esc(a.event)}</div></td><td class="st-muted">#${esc(a.user_id)}</td><td class="st-mono">${esc(a.resource_id)}</td><td class="st-muted" style="max-width:380px;overflow-wrap:anywhere">${esc(typeof a.metadata === 'string' ? a.metadata : JSON.stringify(a.metadata || {}))}</td></tr>`).join('')}</table></div>` : stEmpty('No audit events yet', 'Changes to environments, secrets, tests, runs and members are recorded here.', '', 'clock')}</div>`;
  else panel = `<div class="st-grid st-g2"><div class="st-card"><h3>Evidence retention</h3><p style="font-size:13px;margin:0 0 12px">Screenshots of finished runs are kept for <b>${g.retention_days} days</b> (<span class="st-mono">STUDIO_EVIDENCE_RETENTION_DAYS</span>). Run results and step records are always kept.</p>
        ${stCan('manage_automation_environments') ? '<button class="st-btn" onclick="stPurge()">Purge older evidence now</button>' : '<p class="st-help">Only environment managers can purge evidence.</p>'}</div>
      <details class="st-card"><summary style="cursor:pointer;font-size:14px;font-weight:600">QAVA Recorder extension <span class="st-muted" style="font-weight:400">— install and permissions</span></summary><ol style="font-size:13px;line-height:1.85;margin:12px 0 0;padding-left:18px"><li>In Chrome or Edge open <span class="st-mono">chrome://extensions</span> (Edge: <span class="st-mono">edge://extensions</span>) and turn on Developer mode.</li>
          <li>Choose <b>Load unpacked</b> and select the <span class="st-mono">extension/qava-recorder</span> folder from the QAVA distribution.</li><li>For managed devices, IT can force-install it with the ExtensionInstallForcelist policy (see extension/qava-recorder/README.md).</li>
          <li>The extension asks for access only to the hosts of the environment you record, at the moment you start.</li></ol></details></div>`;
  _stEl('st-body').innerHTML = `
    <div class="st-head"><div><h1 class="st-h1">Settings &amp; Governance</h1><p class="st-sub">Who can do what, the rules QAVA enforces, the audit trail, evidence retention and the recorder extension.</p></div></div>
    <div class="st-tabs" role="tablist">${tabs.map(([k, l, n]) => `<button role="tab" aria-selected="${tab === k}" class="${tab === k ? 'active' : ''}" onclick="st.govTab=${jsArg(k)};stGovernance()">${esc(l)}${n != null ? ` <span class="st-count">${n}</span>` : ''}</button>`).join('')}</div>
    ${panel}`;
}
function stGovAuditFilter(q) {
  q = (q || '').toLowerCase();
  document.querySelectorAll('#gov-audit tr').forEach((tr, i) => { if (i) tr.hidden = !!q && !tr.textContent.toLowerCase().includes(q); });
}
// The server answers the same way whether or not the email could be added (so
// the form cannot be used to discover accounts): show its message as it is and
// reload the member list, which is the only place the outcome is visible.
async function stMemberAdd() {
  try {
    const r = await stJson(`${_stBase()}/members`, { json: { email: _stEl('mb-email').value.trim() } });
    await stGovernance();
    stMsg((r && r.message) || 'Request received.', 'info');
  } catch (e) { stMsg(e.message, 'bad'); }
}
async function stMemberRemove(uid) { if (!await stAsk('Remove this member? Their running tests are stopped at the next step.')) return; await stJson(`${_stBase()}/members/${uid}`, { method: 'DELETE' }); stGovernance(); }
async function stPurge() { if (!await stAsk('Delete screenshots older than the retention period?')) return; const r = await stJson(`${_stBase()}/retention/purge`, { method: 'POST' }); stMsg(`${r.files_removed} files removed`, 'ok'); }


// ── Unified automation (2026-11): windows, API steps, wait-until ────────────
// API steps are ordinary steps of the same test. They are edited here, run by
// the same engine as the browser steps, and share its variables.
const ST_API_ACTIONS = ['api_request', 'assert_response', 'extract_response'];
const ST_INTERACTION = ['scroll', 'drag_drop', 'download', 'handle_dialog'];
const ST_WINDOW_ACTIONS = ['wait_for_window', 'switch_window', 'close_window'];
const ST_CONDITIONS = [['element_visible', 'Element is shown'], ['element_absent', 'Element is not shown'], ['variable_equals', 'Variable equals'],
  ['variable_in', 'Variable is one of'], ['variable_matches', 'Variable matches a pattern'], ['variable_not_empty', 'Variable has a value'],
  ['response_status_is', 'API status is']];
const ST_SOURCES = [['json', 'JSON value'], ['xml', 'XML / SOAP value'], ['status', 'Status code'], ['header', 'Header'], ['body', 'Whole body'], ['duration_ms', 'Response time (ms)']];
const ST_RMATCH = [['equals', 'equals'], ['not_equals', 'does not equal'], ['contains', 'contains'], ['regex', 'matches pattern'], ['less_than', 'is less than'], ['greater_than', 'is greater than'], ['exists', 'exists']];

function stStepMutating(n) {
  if (n.mutating != null) return !!n.mutating;
  if (n.action === 'api_request') return !['GET', 'HEAD', 'OPTIONS'].includes(String((n.params || {}).method || 'GET').toUpperCase());
  return false;
}
function stApiDescribe(n) {
  const p = n.params || {};
  if (n.action === 'api_request') return `Call API ${String(p.method || 'GET').toUpperCase()} ${p.path || '/'} (${p.connection || 'no connection'})`;
  const what = `${p.source || ''}${p.path ? ' ' + p.path : ''}`;
  if (n.action === 'extract_response') return `Save API ${what} to ⟨${n.variable || ''}⟩`;
  const v = n.value || {};
  return `Verify API ${what} ${String(n.match || 'equals').replace(/_/g, ' ')} ${v.kind === 'literal' ? v.value : v.name ? '⟨' + v.name + '⟩' : ''}`.trim();
}
// Names a step can refer to: parameters, data-set columns, and values saved by earlier steps.
function fbKnownVars() {
  const e = st.ed; const out = new Set((e.defn.parameters || []).map((p) => p.name));
  (e.datasets || []).forEach((d) => (d.columns || []).forEach((c) => out.add(c)));
  const walk = (ns) => (ns || []).forEach((n) => {
    if (['extract_text', 'set_variable', 'extract_response'].includes(n.action) && n.variable) out.add(n.variable);
    ['children', 'then', 'else', 'recovery'].forEach((k) => walk(n[k]));
  });
  walk(e.defn.nodes);
  return [...out];
}
function fbCondFields(c) {
  const k = c.kind || '';
  if (k.startsWith('element')) return fbInspTarget('Element', 'condition.target', c.target);
  if (k === 'response_status_is') return `<div class="st-field"><label>Status</label><input type="text" id="fbi-cs" value="${esc(c.status || '')}" oninput="fbSet('condition.status', this.value)" placeholder="200, 2xx or 200-299"></div>`;
  let h = `<div class="st-field"><label>Variable</label><input type="text" id="fbi-cv" list="fbv-vars2" value="${esc(c.variable || '')}" oninput="fbSet('condition.variable', this.value)"><datalist id="fbv-vars2">${fbKnownVars().map((p) => `<option value="${esc(p)}">`).join('')}</datalist></div>`;
  if (k === 'variable_equals') h += `<div class="st-field"><label>Equals</label><input type="text" id="fbi-ce" value="${esc(c.equals || '')}" oninput="fbSet('condition.equals', this.value)"></div>`;
  if (k === 'variable_in') h += `<div class="st-field"><label>One of (comma separated)</label><input type="text" id="fbi-ci" value="${esc((Array.isArray(c.values) ? c.values : []).join(', '))}" oninput="fbSet('condition.values', this.value.split(',').map((x) => x.trim()).filter(Boolean))" placeholder="SUCCEEDED, WARNING"></div>`;
  if (k === 'variable_matches') h += `<div class="st-field"><label>Pattern (regular expression)</label><input type="text" id="fbi-cp" value="${esc(c.pattern || '')}" oninput="fbSet('condition.pattern', this.value)"></div>`;
  return h;
}
function stPairsText(o) { return Object.entries(o || {}).map(([k, v]) => `${k}: ${v}`).join('\n'); }
function stTextPairs(t) {
  const o = {};
  String(t || '').split('\n').forEach((line) => { const i = line.indexOf(':'); if (i > 0) o[line.slice(0, i).trim()] = line.slice(i + 1).trim(); });
  return o;
}
function stBodyText(b) { return typeof b === 'string' ? b : b != null ? JSON.stringify(b, null, 2) : ''; }
// The body is kept as an object when it is valid JSON, so the engine fills ${variables} safely.
function fbApiBody(text) {
  const p = (fbFind(st.ed.sel) || { node: {} }).node.params || {};
  let v = text;
  if (p.body_type === 'json') { try { v = JSON.parse(text); } catch (e) { v = text; } }
  fbSet('params.body', text.trim() ? v : undefined);
}
// Settings of the richer interaction steps: scroll, drag and drop, download, browser dialogs.
function fbDialogSet(part, v) {
  const f = fbFind(st.ed.sel); if (!f) return;
  const cur = String(((f.node.value || {}).value) || 'accept'); const i = cur.indexOf(':');
  let mode = i < 0 ? cur : cur.slice(0, i), text = i < 0 ? '' : cur.slice(i + 1);
  if (part === 'mode') mode = v; else text = v;
  fbSet('value', { kind: 'literal', value: mode === 'accept' && text ? 'accept:' + text : mode });
  if (part === 'mode') fbRender();
}
function fbScrollSet(part, v) {
  const f = fbFind(st.ed.sel); if (!f) return;
  const cur = String(((f.node.value || {}).value) || 'down'); const [way, px] = cur.split(':');
  const nw = part === 'way' ? v : way; const np = part === 'px' ? v : px;
  fbSet('value', { kind: 'literal', value: ['down', 'up'].includes(nw) && Number(np) > 0 ? `${nw}:${Number(np)}` : nw });
  if (part === 'way') fbRender();
}
function fbInspInteraction(n) {
  const p = n.params || {};
  if (n.action === 'scroll') {
    const [way, px] = String((n.value || {}).value || 'down').split(':');
    return `<div class="st-field"><label>Direction</label><select onchange="fbScrollSet('way', this.value)">${[['down', 'Down'], ['up', 'Up'], ['top', 'To the top'], ['bottom', 'To the bottom']].map(([k, l]) => `<option value="${k}" ${way === k ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
      ${['down', 'up'].includes(way) ? `<div class="st-field"><label>Pixels (empty = most of a screen)</label><input type="number" min="1" max="99999" value="${esc(px || '')}" oninput="fbScrollSet('px', this.value)"></div>` : ''}
      ${n.target ? fbInspTarget('List or panel to scroll', 'target', n.target) + (st.ed.ro ? '' : '<button class="st-btn sm ghost" onclick="fbSet(\'target\', undefined);fbRender()">Scroll the page instead</button>')
        : (st.ed.ro ? '' : '<button class="st-btn sm" onclick="fbSet(\'target\', {candidates: [{strategy: \'css\', value: \'\'}], description: \'\'});fbRender()">Scroll a list or panel instead of the page</button>')}
      <p class="st-help">For a long table that draws its rows as you scroll, scroll the table, then act on the row.</p>`;
  }
  if (n.action === 'handle_dialog') {
    const cur = String((n.value || {}).value || 'accept'); const i = cur.indexOf(':'); const mode = i < 0 ? cur : cur.slice(0, i); const text = i < 0 ? '' : cur.slice(i + 1);
    return `<div class="st-field"><label>Answer</label><select onchange="fbDialogSet('mode', this.value)"><option value="accept" ${mode === 'accept' ? 'selected' : ''}>OK / Yes</option><option value="dismiss" ${mode === 'dismiss' ? 'selected' : ''}>Cancel / No</option></select></div>
      ${mode === 'accept' ? `<div class="st-field"><label>Text to type if the dialog asks for one</label><input type="text" value="${esc(text)}" oninput="fbDialogSet('text', this.value)"></div>` : ''}
      <div class="st-field"><label>The dialog must say (optional)</label><input type="text" value="${esc(p.message_contains || '')}" oninput="fbSet('params.message_contains', this.value || undefined)" placeholder="Part of the dialog text"></div>
      <p class="st-help">Place this step <b>before</b> the click that opens the dialog. A dialog with no step like this is cancelled and fails the step, so a wrong answer never goes unnoticed.</p>`;
  }
  if (n.action === 'drag_drop') return fbInspTarget('Drop onto', 'params.to', p.to);
  if (n.action === 'download') return `<div class="st-field"><label>File name must contain (optional)</label><input type="text" value="${esc(p.filename_contains || '')}" oninput="fbSet('params.filename_contains', this.value || undefined)"></div>
      <div class="st-field"><label>Largest file kept (MB)</label><input type="number" min="1" max="200" value="${esc(p.max_mb || 50)}" oninput="fbSet('params.max_mb', Number(this.value) || undefined)"></div>
      <div class="st-field"><label>Save the file name to a variable (optional)</label><input type="text" value="${esc(n.variable || '')}" oninput="fbSet('variable', this.value || undefined)"></div>
      <p class="st-help">The file is kept with the run's evidence by name, size and checksum. It is never opened.</p>`;
  return '';
}
function fbInspApi(n) {
  const p = n.params || {}; const e = st.ed;
  const opt = (list, cur) => list.map((x) => { const [k, l] = Array.isArray(x) ? x : [x, x]; return `<option value="${esc(k)}" ${k === cur ? 'selected' : ''}>${esc(l)}</option>`; }).join('');
  if (n.action === 'api_request') {
    const names = e.connections || [];
    const rows = (e.connRows || []).filter((c) => c.name === p.connection && c.environment_enabled && c.environment_tier !== 'PROD');
    return `<div class="st-field"><label>API connection</label><select onchange="fbSet('params.connection', this.value);fbRender()"><option value="">Choose…</option>${opt(names, p.connection)}${p.connection && !names.includes(p.connection) ? `<option selected>${esc(p.connection)}</option>` : ''}</select>
        ${names.length ? '' : '<div class="st-help" style="color:#b45309">No API connection exists yet. Add one in Environments, under the environment’s API connections.</div>'}
        ${p.connection && !names.includes(p.connection) ? `<div class="st-help" style="color:#b45309">No environment has a connection named “${esc(p.connection)}”.</div>` : ''}</div>
      <div class="st-row" style="flex-wrap:nowrap"><div class="st-field" style="width:110px;flex:none"><label>Method</label><select onchange="fbSet('params.method', this.value);fbRender()">${opt(['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD'], String(p.method || 'GET').toUpperCase())}</select></div>
        <div class="st-field" style="flex:1"><label>Path</label><input type="text" id="fbi-apath" value="${esc(p.path || '')}" oninput="fbSet('params.path', this.value)" placeholder="/invoices?q=InvoiceNumber=\${invoice_number}"></div></div>
      <div class="st-field"><label>Headers (one per line)</label><textarea id="fbi-ahead" rows="2" class="st-mono" oninput="fbSet('params.headers', stTextPairs(this.value))" placeholder="REST-Framework-Version: 4">${esc(stPairsText(p.headers))}</textarea></div>
      <div class="st-field"><label>Body</label><select style="margin-bottom:6px" onchange="fbSet('params.body_type', this.value);fbRender()">${opt([['none', 'No body'], ['json', 'JSON'], ['xml', 'XML'], ['soap', 'SOAP envelope'], ['form', 'Form fields'], ['text', 'Text']], p.body_type || 'none')}</select>
        ${(p.body_type || 'none') === 'none' ? '' : `<textarea id="fbi-abody" rows="6" class="st-mono" oninput="fbApiBody(this.value)" placeholder="Use \${name} for a variable and \${secret:NAME} for a project secret.">${esc(stBodyText(p.body))}</textarea>`}
        ${p.body_type === 'soap' ? `<input type="text" id="fbi-asoap" style="margin-top:6px" value="${esc(p.soap_action || '')}" oninput="fbSet('params.soap_action', this.value || undefined)" placeholder="SOAPAction (optional)">` : ''}</div>
      <div class="st-row" style="flex-wrap:nowrap"><div class="st-field" style="flex:1"><label>Expected status</label><input type="text" id="fbi-aexp" value="${esc(p.expect_status || '')}" oninput="fbSet('params.expect_status', this.value || undefined)" placeholder="any below 400"></div>
        <div class="st-field" style="flex:1"><label>Name this response</label><input type="text" id="fbi-asave" value="${esc(p.save_as || '')}" oninput="fbSet('params.save_as', this.value || undefined)" placeholder="last"></div></div>
      <p class="st-help">Write <span class="st-mono">\${name}</span> to use a variable saved by an earlier step (from a page or from another API call), and <span class="st-mono">\${secret:NAME}</span> for a project secret. The connection signs in for you.</p>
      ${e.ro ? '' : `<div class="st-row"><select id="fbi-atry-env" aria-label="Environment to send to" style="flex:1">${rows.map((c) => `<option value="${c.environment_id}|${c.id}">${esc(c.environment_name)} (${esc(c.environment_tier)})</option>`).join('') || '<option value="">No DEV/TEST environment has this connection</option>'}</select>
        <button class="st-btn sm" ${rows.length ? '' : 'disabled'} onclick="fbApiTry()" title="Send this request once and build checks from the real response">Send test request</button></div>`}`;
  }
  let h = `<div class="st-field"><label>Read from the response</label><select onchange="fbSet('params.source', this.value);fbRender()">${opt(ST_SOURCES, p.source || 'json')}</select></div>`;
  if (['json', 'xml', 'header'].includes(p.source || 'json')) h += `<div class="st-field"><label>${p.source === 'header' ? 'Header name' : 'Path'}</label><input type="text" id="fbi-rpath" class="st-mono" value="${esc(p.path || '')}" oninput="fbSet('params.path', this.value)" placeholder="${p.source === 'xml' ? 'Body/result/status' : p.source === 'header' ? 'Location' : 'items[0].Status'}"></div>`;
  h += `<div class="st-field"><label>Which response</label><input type="text" id="fbi-rname" value="${esc(p.response || '')}" oninput="fbSet('params.response', this.value || undefined)" placeholder="last (the most recent API call)"></div>`;
  if (n.action === 'assert_response') {
    h += `<div class="st-field"><label>Match</label><select onchange="fbSet('match', this.value);fbRender()">${opt(ST_RMATCH, n.match || 'equals')}</select></div>`;
    if (n.match !== 'exists') h += fbInspValue('Expected value', 'value', n.value);
  } else h += `<label class="st-row" style="font-size:13px"><input type="checkbox" ${p.sensitive ? 'checked' : ''} onchange="fbSet('params.sensitive', this.checked || undefined)"> Sensitive value (a token or session id): never shown in results</label>`;
  return h;
}
function stJsonLeaves(v, path, out, depth) {
  if (out.length >= 80 || depth > 6) return out;
  if (v && typeof v === 'object' && !Array.isArray(v)) Object.keys(v).forEach((k) => stJsonLeaves(v[k], path ? (/^[A-Za-z_][\w-]*$/.test(k) ? `${path}.${k}` : `${path}["${k}"]`) : (/^[A-Za-z_][\w-]*$/.test(k) ? k : `["${k}"]`), out, depth + 1));
  else if (Array.isArray(v)) v.slice(0, 3).forEach((x, i) => stJsonLeaves(x, `${path}[${i}]`, out, depth + 1));
  else out.push([path, v == null ? '' : String(v)]);
  return out;
}
async function fbApiTry() {
  const f = fbFind(st.ed.sel); if (!f) return;
  const p = f.node.params || {}; const pick = (_stEl('fbi-atry-env') || {}).value || '';
  const [envId, connId] = pick.split('|'); if (!connId) return;
  const method = String(p.method || 'GET').toUpperCase();
  const body = { method, path: p.path || '', headers: p.headers || {}, body_type: p.body_type || 'none', body: p.body, soap_action: p.soap_action || '' };
  if (/\$\{(?!secret:)/.test(JSON.stringify(body))) { stMsg('This request uses ${variables}. They have no value outside a run, so replace them with sample values to try it.', 'bad'); return; }
  if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
    if (!(await uiConfirm(`Send this ${method} request once? It can change data in the environment.`, { title: 'Send a request that can change data', confirmLabel: 'Send once' }))) return;
    body.confirm_data_change = true;
  }
  let r;
  try { r = await stJson(`${_stBase()}/environments/${envId}/connections/${connId}/try`, { method: 'POST', json: body }); }
  catch (e) { stMsg(e.message, 'bad'); return; }
  const d = r.detail || {}; const resp = d.response || {};
  let leaves = [];
  try { leaves = stJsonLeaves(JSON.parse(resp.body || ''), '', [], 0); } catch (e) { leaves = []; }
  st.apiTry = leaves; st.ed.apiAdded = 0;
  stModal(`<h3>Response ${esc(String(resp.status || ''))} <span class="st-muted">${esc(String(resp.duration_ms || 0))} ms</span></h3>
    <p class="st-sub">${esc((d.request || {}).method || '')} ${esc((d.request || {}).url || '')}</p>
    ${leaves.length ? `<p class="st-help">Pick a value to add a step after this one.</p><div class="st-api-leaves">${leaves.map(([path, val], i) => `<div class="st-api-leaf"><span class="st-mono">${esc(path)}</span><span class="st-muted">${esc(val.slice(0, 80))}</span><span><button class="st-btn sm" onclick="fbApiFromLeaf(${i}, 'check')">Check</button><button class="st-btn sm ghost" onclick="fbApiFromLeaf(${i}, 'save')">Save</button></span></div>`).join('')}</div>` : ''}
    <details ${leaves.length ? '' : 'open'}><summary class="st-muted" style="cursor:pointer;margin-top:10px">Response body and headers</summary>${stApiDetailHtml(d, true)}</details>
    <div class="st-row" style="margin-top:14px"><button class="st-btn" onclick="fbApiFromLeaf(-1, 'status')">Check the status code</button><span class="st-spacer" style="flex:1"></span><button class="st-btn ghost" onclick="stCloseModal()">Close</button></div>`);
  st.apiTryStatus = String(resp.status || '');
}
function fbApiFromLeaf(i, kind) {
  const e = st.ed; const f = fbFind(e.sel); if (!f) return;
  const id = 'n_' + Math.random().toString(16).slice(2, 12);
  let n;
  if (kind === 'status') n = { id, type: 'step', action: 'assert_response', match: 'equals', value: { kind: 'literal', value: st.apiTryStatus || '200' }, params: { source: 'status' } };
  else {
    const [path, val] = st.apiTry[i];
    n = kind === 'check' ? { id, type: 'step', action: 'assert_response', match: 'equals', value: { kind: 'literal', value: val }, params: { source: 'json', path } }
      : { id, type: 'step', action: 'extract_response', variable: (path.split(/[.\[\]"]+/).filter(Boolean).pop() || 'value').replace(/[^A-Za-z0-9_]/g, '_').replace(/^(\d)/, 'v_$1'), params: { source: 'json', path } };
  }
  f.list.splice(f.index + 1 + (e.apiAdded || 0), 0, n);
  e.apiAdded = (e.apiAdded || 0) + 1;
  fbDirty(true); stMsg(kind === 'save' ? `Added: save ${n.params.path} to ⟨${n.variable}⟩` : 'Added a check after the API call', 'ok');
  const sel = e.sel; fbRender(); e.sel = sel;
}
// A step's stored API exchange (already redacted by the server): shown in runs and after a test request.
// Why a step failed, the browser dialogs it met, and a file it downloaded.
function stStepEvidenceHtml(d) {
  if (!d) return '';
  const dg = d.diagnosis; const dl = d.dialogs || []; const bits = [];
  if (dg && dg.text) bits.push(`<div class="st-muted" style="color:#92400e"><b>Why:</b> ${esc(dg.text)}</div>`);
  dl.forEach((x) => bits.push(`<div class="st-muted">Browser ${esc(x.type === 'beforeunload' ? 'leave-page' : x.type)} dialog: “${esc(x.message || '')}” → ${esc(x.answer || '')}${x.armed ? '' : ' (not planned)'}</div>`));
  if (d.kind === 'download') bits.push(`<div class="st-muted">Downloaded <b>${esc(d.filename)}</b> · ${esc(String(d.bytes))} bytes · SHA-256 <span class="st-mono">${esc((d.sha256 || '').slice(0, 16))}…</span></div>`);
  (d.cancelled_downloads || []).forEach((n) => bits.push(`<div class="st-muted">A download of ${esc(n)} was cancelled: the test has no Download step for it.</div>`));
  return bits.join('');
}
function stApiDetailHtml(d, open) {
  if (!d || d.kind !== 'api') return '';
  const rq = d.request || {}; const rs = d.response;
  const hdr = (h) => Object.entries(h || {}).map(([k, v]) => `${esc(k)}: ${esc(String(v))}`).join('\n');
  const pretty = (t) => { try { return JSON.stringify(JSON.parse(t), null, 2); } catch (e) { return t || ''; } };
  return `<details class="st-api" ${open ? 'open' : ''}><summary><span class="st-mono">${esc(rq.method || '')} ${esc(rq.url || '')}</span>${rs ? ` <span class="st-chip ${rs.status < 400 ? 'ok' : 'bad'}" style="padding:1px 6px">${esc(String(rs.status))}</span> <span class="st-muted">${esc(String(rs.duration_ms))} ms</span>` : ''}</summary>
    <div class="st-api-grid"><div><b>Request</b><pre class="st-mono">${esc(hdr(rq.headers))}${rq.body ? '\n\n' + esc(pretty(rq.body)) : ''}${rq.body_truncated ? '\n… (shortened)' : ''}</pre></div>
    ${rs ? `<div><b>Response</b><pre class="st-mono">${esc(hdr(rs.headers))}${rs.body ? '\n\n' + esc(pretty(rs.body)) : ''}${rs.body_truncated ? '\n… (shortened)' : ''}</pre></div>` : ''}</div>
    <div class="st-muted">Credentials and secret values are never stored: they show as ••••••.</div></details>`;
}

// ── API connections of an environment ───────────────────────────────────────
async function stEnvConnsLoad(can) {
  let all = [];
  try { all = (await stJson(`${_stBase()}/connections`)).connections; } catch (e) { all = []; }
  st.envConns = all;
  st.envs.forEach((e) => {
    const box = _stEl(`st-env-conns-${e.id}`); if (!box) return;
    const mine = all.filter((c) => c.environment_id === e.id);
    box.innerHTML = `<div class="st-row" style="margin-top:12px"><b style="font-size:13px">API connections</b><span class="st-muted">${mine.length ? '' : 'none: tests here cannot call an API yet'}</span><span class="st-spacer" style="flex:1"></span>${can ? `<button class="st-btn sm" onclick="stConnEdit(${e.id})">Add API connection</button>` : ''}</div>
      ${mine.length ? `<table class="st-table" style="margin-top:6px"><tr><th>Name</th><th>Type</th><th>Address</th><th>Sign-in</th><th></th></tr>${mine.map((c) => `<tr><td><b>${esc(c.name)}</b>${c.description ? `<div class="st-muted">${esc(c.description)}</div>` : ''}</td><td>${esc({ rest: 'REST', soap: 'SOAP', fusion_rest: 'Oracle Fusion REST', oic: 'Oracle Integration' }[c.kind] || c.kind)}</td><td class="st-mono">${esc(c.base_url)}</td>
        <td class="st-muted">${esc({ none: 'None', basic: 'User and password', bearer: 'Bearer token', api_key: 'API key', oauth_client_credentials: 'OAuth client credentials' }[c.auth_type] || c.auth_type)}${c.secret_name ? ` · secret ${esc(c.secret_name)}` : ''}</td>
        <td style="text-align:right;white-space:nowrap">${can ? `<button class="st-btn sm ghost" onclick="stConnEdit(${e.id}, ${c.id})">Edit</button><button class="st-btn sm ghost danger" onclick="stConnDelete(${e.id}, ${c.id})">Remove</button>` : ''}</td></tr>`).join('')}</table>` : ''}`;
  });
}
async function stConnEdit(envId, connId) {
  const c = connId ? (st.envConns || []).find((x) => x.id === connId) || {} : {};
  let secrets = [];
  try { secrets = (await stJson(`${_stBase()}/secrets`)).secrets.map((x) => x.name); } catch (e) { secrets = []; }
  const opt = (list, cur) => list.map(([k, l]) => `<option value="${k}" ${k === cur ? 'selected' : ''}>${esc(l)}</option>`).join('');
  stModal(`<h3>${connId ? 'Edit' : 'Add'} API connection</h3><p class="st-sub">Where API steps of this environment may call. The password, token or key is a project secret (Test Data › Secrets); it is never typed here.</p>
    <div class="st-field"><label for="cn-name">Name (used by test steps)</label><input id="cn-name" type="text" value="${esc(c.name || '')}" placeholder="erp"></div>
    <div class="st-field"><label for="cn-kind">Type</label><select id="cn-kind">${opt([['rest', 'REST'], ['soap', 'SOAP'], ['fusion_rest', 'Oracle Fusion REST'], ['oic', 'Oracle Integration']], c.kind || 'rest')}</select></div>
    <div class="st-field"><label for="cn-url">Address</label><input id="cn-url" type="url" value="${esc(c.base_url || '')}" placeholder="https://example.fa.ocs.oraclecloud.com/fscmRestApi/resources/latest"><div class="st-help">Steps give a path under this address and cannot call any other host.</div></div>
    <div class="st-field"><label for="cn-auth">Sign-in</label><select id="cn-auth" onchange="stConnAuthUi()">${opt([['none', 'None'], ['basic', 'User and password'], ['bearer', 'Bearer token'], ['api_key', 'API key header'], ['oauth_client_credentials', 'OAuth client credentials']], c.auth_type || 'none')}</select></div>
    <div id="cn-auth-fields">
      <div class="st-field" data-for="basic oauth_client_credentials"><label for="cn-user">User name or client id</label><input id="cn-user" type="text" value="${esc(c.username || '')}" autocomplete="off"></div>
      <div class="st-field" data-for="basic bearer api_key oauth_client_credentials"><label for="cn-secret">Project secret holding the password, token or key</label><select id="cn-secret"><option value="">Choose…</option>${secrets.map((x) => `<option ${x === c.secret_name ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>${secrets.length ? '' : '<div class="st-help" style="color:#b45309">No secrets yet. Add one in Test Data › Secrets first.</div>'}</div>
      <div class="st-field" data-for="api_key"><label for="cn-keyh">Header name</label><input id="cn-keyh" type="text" value="${esc(c.api_key_header || '')}" placeholder="X-API-Key"></div>
      <div class="st-field" data-for="oauth_client_credentials"><label for="cn-token">Token address</label><input id="cn-token" type="url" value="${esc(c.token_url || '')}"></div>
      <div class="st-field" data-for="oauth_client_credentials"><label for="cn-scopes">Scopes (space separated)</label><input id="cn-scopes" type="text" value="${esc((c.scopes || []).join(' '))}"></div>
    </div>
    <div class="st-field"><label for="cn-headers">Default headers (one per line, optional)</label><textarea id="cn-headers" rows="2" class="st-mono" placeholder="REST-Framework-Version: 4">${esc(stPairsText(c.headers))}</textarea></div>
    <div class="st-field"><label for="cn-desc">Description (optional)</label><input id="cn-desc" type="text" value="${esc(c.description || '')}"></div>
    <div class="st-row" style="margin-top:14px"><span class="st-spacer" style="flex:1"></span><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button><button class="st-btn dark" onclick="stConnSave(${envId}, ${connId || 'null'})">Save connection</button></div>`);
  stConnAuthUi();
}
function stConnAuthUi() {
  const a = (_stEl('cn-auth') || {}).value;
  document.querySelectorAll('#cn-auth-fields [data-for]').forEach((el) => { el.style.display = el.dataset.for.split(' ').includes(a) ? '' : 'none'; });
}
async function stConnSave(envId, connId) {
  const v = (id) => (_stEl(id) || {}).value || '';
  const body = { name: v('cn-name').trim(), kind: v('cn-kind'), base_url: v('cn-url').trim(), auth_type: v('cn-auth'), username: v('cn-user').trim(), secret_name: v('cn-auth') === 'none' ? '' : v('cn-secret'),
    api_key_header: v('cn-keyh').trim(), token_url: v('cn-token').trim(), scopes: v('cn-scopes').split(/\s+/).filter(Boolean), headers: stTextPairs(v('cn-headers')), description: v('cn-desc').trim() };
  try {
    await stJson(`${_stBase()}/environments/${envId}/connections${connId ? '/' + connId : ''}`, { method: connId ? 'PUT' : 'POST', json: body });
    stCloseModal(); stMsg('API connection saved', 'ok'); stEnvConnsLoad(stCan('manage_automation_environments'));
  } catch (e) { stModalError(e.message); }
}
async function stConnDelete(envId, connId) {
  if (!(await uiConfirm('Remove this API connection? Tests that call it will not run on this environment until it is added again.', { title: 'Remove API connection', confirmLabel: 'Remove', danger: true }))) return;
  try { await stJson(`${_stBase()}/environments/${envId}/connections/${connId}`, { method: 'DELETE' }); stMsg('API connection removed', 'ok'); stEnvConnsLoad(stCan('manage_automation_environments')); }
  catch (e) { stMsg(e.message, 'bad'); }
}

// ── Steps added while recording (API request, check, save, wait until) ──────
function stRecAddStep(kind, editId) {
  const v = st.recView; if (!v) return;
  const cur = editId ? (v.edits.inserted || []).find((x) => x.id === editId) : null;
  const node = cur ? cur.node : {};
  if (!kind) kind = node.type === 'loop' ? 'until' : node.action === 'api_request' ? 'api' : node.action === 'assert_response' ? 'check' : 'save';
  const p = node.params || {}; const conns = v.connections || [];
  const opt = (list, c) => list.map((x) => { const [k, l] = Array.isArray(x) ? x : [x, x]; return `<option value="${esc(k)}" ${k === c ? 'selected' : ''}>${esc(l)}</option>`; }).join('');
  const kid = (a) => ((node.children || []).find((x) => x.action === a) || {});
  const req = kind === 'until' ? (kid('api_request').params || {}) : p;
  const apiFields = `<div class="st-field"><label for="ra-conn">API connection</label><select id="ra-conn">${opt(conns.length ? conns : [req.connection || ''], req.connection || conns[0])}</select>${conns.length ? '' : '<div class="st-help" style="color:#b45309">This environment has no API connection yet. Add one in Environments.</div>'}</div>
    <div class="st-row" style="flex-wrap:nowrap"><div class="st-field" style="width:110px;flex:none"><label for="ra-method">Method</label><select id="ra-method">${opt(kind === 'until' ? ['GET'] : ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], String(req.method || 'GET').toUpperCase())}</select></div>
    <div class="st-field" style="flex:1"><label for="ra-path">Path</label><input id="ra-path" type="text" value="${esc(req.path || '')}" placeholder="/invoices/\${invoice_id}"></div></div>
    ${kind === 'until' ? '' : `<div class="st-field"><label for="ra-head">Headers (one per line)</label><textarea id="ra-head" rows="2" class="st-mono">${esc(stPairsText(req.headers))}</textarea></div>
    <div class="st-field"><label for="ra-btype">Body</label><select id="ra-btype">${opt([['none', 'No body'], ['json', 'JSON'], ['xml', 'XML'], ['soap', 'SOAP envelope'], ['form', 'Form fields'], ['text', 'Text']], req.body_type || 'none')}</select>
      <textarea id="ra-body" rows="4" class="st-mono" style="margin-top:6px" placeholder="Use \${name} for a variable and \${secret:NAME} for a secret.">${esc(stBodyText(req.body))}</textarea></div>
    <div class="st-field"><label for="ra-exp">Expected status (optional)</label><input id="ra-exp" type="text" value="${esc(req.expect_status || '')}" placeholder="any below 400"></div>`}`;
  const ext = kind === 'until' ? kid('extract_response') : node;
  const ep = (kind === 'until' ? ext.params : p) || {};
  const readFields = `<div class="st-row" style="flex-wrap:nowrap"><div class="st-field" style="width:170px;flex:none"><label for="ra-src">Read from the response</label><select id="ra-src">${opt(ST_SOURCES, ep.source || 'json')}</select></div>
    <div class="st-field" style="flex:1"><label for="ra-rpath">Path or header name</label><input id="ra-rpath" type="text" class="st-mono" value="${esc(ep.path || '')}" placeholder="items[0].Status"></div></div>`;
  let body = '';
  if (kind === 'api') body = apiFields;
  if (kind === 'check') body = `${readFields}<div class="st-row" style="flex-wrap:nowrap"><div class="st-field" style="width:170px;flex:none"><label for="ra-match">Match</label><select id="ra-match">${opt(ST_RMATCH, node.match || 'equals')}</select></div><div class="st-field" style="flex:1"><label for="ra-expected">Expected value</label><input id="ra-expected" type="text" value="${esc((node.value || {}).value || '')}"></div></div>`;
  if (kind === 'save') body = `${readFields}<div class="st-field"><label for="ra-var">Save as variable</label><input id="ra-var" type="text" value="${esc(node.variable || '')}" placeholder="invoice_id"></div><label class="st-row" style="font-size:13px"><input id="ra-sens" type="checkbox" ${p.sensitive ? 'checked' : ''}> Sensitive value (a token): never shown in results</label>`;
  if (kind === 'until') {
    const c = node.condition || {};
    body = `<p class="st-help">QAVA calls the API, reads one value, and repeats until the value is what you expect. Use it after a step that starts an integration or a scheduled process.</p>${apiFields}${readFields}
      <div class="st-row" style="flex-wrap:nowrap"><div class="st-field" style="flex:1"><label for="ra-var">Keep it in variable</label><input id="ra-var" type="text" value="${esc(ext.variable || 'status')}"></div>
      <div class="st-field" style="flex:1"><label for="ra-done">Finished when it is one of</label><input id="ra-done" type="text" value="${esc((c.values || (c.equals ? [c.equals] : [])).join(', '))}" placeholder="SUCCEEDED, COMPLETED"></div></div>
      <div class="st-row" style="flex-wrap:nowrap"><div class="st-field" style="flex:1"><label for="ra-int">Check every (seconds)</label><input id="ra-int" type="number" min="1" max="600" value="${esc(node.interval_seconds || 10)}"></div>
      <div class="st-field" style="flex:1"><label for="ra-to">Give up after (seconds)</label><input id="ra-to" type="number" min="1" value="${esc(node.timeout_seconds || 300)}"></div></div>`;
  }
  const others = v.steps.filter((x) => x.id !== editId);
  const after = cur ? cur.after : (others.length ? others[others.length - 1].id : '');
  stModal(`<h3>${editId ? 'Edit' : 'Add'} ${{ api: 'API request', check: 'API check', save: 'saved API value', until: '“wait until” step' }[kind]}</h3>
    <p class="st-sub">An added step is an ordinary step of this test. It runs between the recorded actions and shares their variables.</p>${body}
    <div class="st-field"><label for="ra-after">Position</label><select id="ra-after"><option value="">At the start</option>${others.map((x, i) => `<option value="${esc(x.id)}" ${x.id === after ? 'selected' : ''}>After ${i + 1}. ${esc((x.description || x.label).slice(0, 70))}</option>`).join('')}</select></div>
    <div class="st-row" style="margin-top:14px"><span class="st-spacer" style="flex:1"></span><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button><button class="st-btn dark" onclick="stRecAddStepSave(${jsArg(kind)}, ${jsArg(editId || '')})">${editId ? 'Update step' : 'Add step'}</button></div>`);
}
async function stRecAddStepSave(kind, editId) {
  const v = st.recView; if (!v) return;
  const g = (id) => (_stEl(id) || {}).value || '';
  const request = () => {
    const params = { connection: g('ra-conn'), method: g('ra-method') || 'GET', path: g('ra-path').trim(), body_type: g('ra-btype') || 'none' };
    const h = stTextPairs(g('ra-head')); if (Object.keys(h).length) params.headers = h;
    if (params.body_type !== 'none' && g('ra-body').trim()) { params.body = g('ra-body'); if (params.body_type === 'json') { try { params.body = JSON.parse(params.body); } catch (e) { /* kept as text: it may hold ${variables} */ } } }
    if (g('ra-exp').trim()) params.expect_status = g('ra-exp').trim();
    return { type: 'step', action: 'api_request', params };
  };
  const read = () => ({ source: g('ra-src') || 'json', path: g('ra-rpath').trim() });
  let node;
  if (kind === 'api') node = request();
  else if (kind === 'check') { node = { type: 'step', action: 'assert_response', match: g('ra-match') || 'equals', params: read() }; if (node.match !== 'exists') node.value = { kind: 'literal', value: g('ra-expected') }; }
  else if (kind === 'save') { node = { type: 'step', action: 'extract_response', variable: g('ra-var').trim(), params: read() }; if ((_stEl('ra-sens') || {}).checked) node.params.sensitive = true; }
  else {
    const name = g('ra-var').trim() || 'status';
    node = { type: 'loop', mode: 'until', description: `Wait until ${name} is ${g('ra-done') || 'ready'}`, interval_seconds: Number(g('ra-int')) || 10, timeout_seconds: Number(g('ra-to')) || 300,
      condition: { kind: 'variable_in', variable: name, values: g('ra-done').split(',').map((x) => x.trim()).filter(Boolean) },
      children: [request(), { type: 'step', action: 'extract_response', variable: name, params: Object.assign(read(), { default: '' }) }] };
  }
  const inserted = [...(v.edits.inserted || [])];
  const item = { id: editId || 'i' + (Math.max(0, ...inserted.map((x) => Number(x.id.slice(1)))) + 1), after: g('ra-after'), node };
  const at = inserted.findIndex((x) => x.id === item.id);
  if (at >= 0) inserted[at] = item; else inserted.push(item);
  const order = (v.edits.order || []).filter((x) => x !== item.id);
  if (order.length) order.splice(item.after ? order.indexOf(item.after) + 1 : 0, 0, item.id);
  try {
    await stJson(`${_stBase()}/recorder/sessions/${v.id}/edits`, { method: 'PUT', json: { edits: { order, removed: v.edits.removed || [], overrides: v.edits.overrides || {}, inserted } } });
    stCloseModal(); stMsg(editId ? 'Step updated' : 'Step added', 'ok'); if (st.recDraw) await st.recDraw();
  } catch (e) { stModalError(e.message); }
}


// ── Integrations a test verifies (feeds the project Integrations tab) ───────
async function fbIntegrationsLoad() {
  const box = _stEl('fb-integrations'); const e = st.ed; if (!box || !e) return;
  let d;
  try { d = await stJson(`${_stBase()}/integrations`); } catch (err) { box.textContent = 'Could not load integrations.'; return; }
  e.integrations = d.integrations; e.integrationLinks = d.links.filter((l) => l.test_id === e.test.id).map((l) => l.subject);
  if (!_stEl('fb-integrations')) return;
  if (!d.integrations.length) { box.innerHTML = 'This project has no documented integrations yet. They come from the design documents uploaded in Config Studio.'; return; }
  const mine = d.integrations.filter((i) => e.integrationLinks.includes(i.subject));
  box.innerHTML = `${mine.length ? `<ul class="fb2-summary">${mine.map((i) => `<li><span>${esc(i.name)} <span class="st-muted">${esc(i.source_module)} → ${esc(i.target_module)}</span></span><span>${stChip(i.status === 'pass' ? 'PASSED' : i.status === 'fail' ? 'FAILED' : 'NOT_VERIFIED')}</span></li>`).join('')}</ul>` : '<div class="st-muted">None. Link this test to an integration and each run becomes that integration’s latest result on the project Integrations tab.</div>'}
    ${e.ro && !stCan('author_automation') ? '' : '<div class="st-row" style="margin-top:6px"><button class="st-btn sm" onclick="fbIntegrationsEdit()">Choose integrations</button></div>'}`;
}
function fbIntegrationsEdit() {
  const e = st.ed; if (!e || !e.integrations) return;
  stModal(`<h3>Integrations this test verifies</h3><p class="st-sub">When this test finishes on a real environment, its result is recorded against each integration chosen here. A fixture environment never counts as evidence.</p>
    <div class="st-api-leaves">${e.integrations.map((i, k) => `<label class="st-api-leaf" style="grid-template-columns:auto 1fr auto;cursor:pointer"><input type="checkbox" data-ig="${k}" ${e.integrationLinks.includes(i.subject) ? 'checked' : ''}><span><b>${esc(i.name)}</b><div class="st-muted">${esc(i.source_module)} → ${esc(i.target_module)}${i.description ? ' · ' + esc(i.description) : ''}</div></span><span>${stChip(i.status === 'pass' ? 'PASSED' : i.status === 'fail' ? 'FAILED' : 'NOT_VERIFIED')}</span></label>`).join('')}</div>
    <div class="st-row" style="margin-top:14px"><span class="st-spacer" style="flex:1"></span><button class="st-btn ghost" onclick="stCloseModal()">Cancel</button><button class="st-btn dark" onclick="fbIntegrationsSave()">Save</button></div>`);
}
async function fbIntegrationsSave() {
  const e = st.ed;
  const subjects = [...document.querySelectorAll('#st-modal [data-ig]')].filter((x) => x.checked).map((x) => e.integrations[Number(x.dataset.ig)].subject);
  try { await stJson(`${_stBase()}/tests/${e.test.id}/integrations`, { method: 'PUT', json: { subjects } }); stCloseModal(); stMsg('Integrations saved', 'ok'); fbIntegrationsLoad(); }
  catch (err) { stModalError(err.message); }
}
