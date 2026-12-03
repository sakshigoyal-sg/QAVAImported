/* FDD Generation — guided flow (choice → source selection → generation → full-screen document).
 *
 * Shown for the demo accounts (see fddDemoActive): demo2 reads window.FDD_DEMO (Finance, built by
 * scripts/build_fdd_demo_content.py), demo1 reads window.FDD_DEMO_HCM (HCM, built by
 * scripts/build_fdd_demo_content_hcm.py). Opening the page first asks whether to continue with the project's
 * draft or to upload new documents. Nothing is sent to a model and nothing is stored. Generating from new
 * documents takes FDD2_SECONDS to give the flow its real-world feel. */

const FDD2_SECONDS = 15;

const FDD2_SOURCES = {
  transcripts: [
    { id: 't1', name: 'Kickoff workshop transcript', meta: '3 Aug 2026 · 52 min · VTT' },
    { id: 't2', name: 'Finance requirements workshop 1: General Ledger and Payables', meta: '11 Aug 2026 · 94 min · VTT' },
    { id: 't3', name: 'Finance requirements workshop 2: Payments, Cash and Expenses', meta: '13 Aug 2026 · 81 min · VTT' },
    { id: 't4', name: 'Design review: India withholding tax and payment methods', meta: '2 Nov 2026 · 47 min · VTT' },
  ],
  requirements: [
    { id: 'r1', name: 'Business requirements document v1.2', meta: 'DOCX · 38 pages' },
    { id: 'r2', name: 'Finance requirements register', meta: 'XLSX · 37 requirements' },
    { id: 'r3', name: 'Integration inventory', meta: 'XLSX · 27 interfaces' },
  ],
  other: [
    { id: 'c1', name: 'Fusion Financials configuration workbook', meta: 'XLSX · 4 business units' },
  ],
};

const FDD2_STEPS = [
  { t: 'Reading the selected sources', w: 2.0, d: (n) => `${n.docs} documents read · ${n.pages} pages of text` },
  { t: 'Extracting requirements, decisions and open questions', w: 3.0, d: () => '37 requirements · 9 open decisions · 14 business rules' },
  { t: 'Mapping requirements to Oracle Fusion Financials modules', w: 2.0, d: () => '8 modules · 4 business units · 4 ledgers' },
  { t: 'Drafting the configuration design for each module', w: 3.2, d: () => '10 configuration areas · 27 integrations designed' },
  { t: 'Defining security roles, reports and data migration', w: 2.0, d: () => '11 roles · 5 reports · 6 migration objects' },
  { t: 'Checking against the configuration workbook and release 26D', w: 1.8, d: () => '6 modules affected by 26D · 0 conflicts with the workbook' },
  { t: 'Assembling the document and the traceability matrix', w: 1.5, d: () => '16 sections · 37 requirements traced to 511 tests' },
];

const fddDemo = { stage: 'choose', key: null, draftMode: false, opener: null, stage0: null, sel: new Set(), src: null, fresh: false, timer: null, startedAt: 0, elapsedTimer: null, generated: null, tocObs: null };

function fddDemoActive() {
  return (typeof _isDemo2Account === 'function' && _isDemo2Account()) || (typeof _isHcmDemoAccount === 'function' && _isHcmDemoAccount());
}
function _fddKey() { return (typeof _isHcmDemoAccount === 'function' && _isHcmDemoAccount()) ? 'hcm' : 'fin'; }
function _fddData() { return _fddKey() === 'hcm' ? window.FDD_DEMO_HCM : window.FDD_DEMO; }
function _fddSourceList() { const d = _fddData(); return (d && d.sources) || FDD2_SOURCES; }
function _fddStepList() {
  const d = _fddData();
  if (d && d.steps) return d.steps.map((s) => ({ t: s.t, w: s.w, d: (n) => String(s.d).replace('{docs}', n.docs) }));
  return FDD2_STEPS;
}
function _fe(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }

function fddDemoInit() {
  const page = document.getElementById('page-fdd');
  if (!page || !fddDemoActive()) return;
  const layout = page.querySelector('.portal-layout');
  if (layout) layout.classList.add('hidden');
  let root = document.getElementById('fdd2-root');
  if (!root) { root = document.createElement('div'); root.id = 'fdd2-root'; page.appendChild(root); }
  const sub = page.querySelector('.page-subtitle');
  if (sub) sub.textContent = 'Generate the Functional Design Document for this project from its uploaded transcripts and requirements.';
  if (!_fddData()) return;
  if (fddDemo.key !== _fddKey()) {   // another account's dataset was shown before: start clean
    clearInterval(fddDemo.timer); fddDemo.timer = null; fddDemoCloseViewer();
    fddDemo.key = _fddKey(); fddDemo.stage = 'choose'; fddDemo.src = null; fddDemo.draftMode = false;
  }
  if (fddDemo.stage === 'run') return;
  if (!fddDemo.src) _fddResetSources();
  _fddRender();
}

// Moves between stages; the new stage's heading takes keyboard focus so screen readers announce the change.
function _fddGo(stage) {
  fddDemo.stage = stage; _fddRender();
  const h = document.getElementById('fdd2-focus'); if (h) h.focus();
}
function fddChooseDraft() { _fddGo('choose'); }
function fddUploadNew() { _fddResetSources(); fddDemo.sel = new Set(); /* a new document starts with nothing chosen; Select all stays one click */ fddDemo.draftMode = false; _fddGo('start'); }
function fddContinueDraft() {
  if (!fddDemo.src) _fddResetSources();
  fddDemo.draftMode = true; fddDemo.generated = null; fddDemo.stage = 'done'; _fddRender(); fddDemoOpenViewer();
}

function _fddResetSources() {
  fddDemo.src = JSON.parse(JSON.stringify(_fddSourceList())); fddDemo.fresh = false; fddDemo.sel = new Set();
  Object.values(fddDemo.src).forEach((l) => l.forEach((s) => fddDemo.sel.add(s.id)));
}
function fddRemoveSource(id) {
  Object.values(fddDemo.src).forEach((l) => { const i = l.findIndex((s) => s.id === id); if (i > -1) l.splice(i, 1); });
  fddDemo.sel.delete(id); _fddRender();
}
function fddStartFresh() { fddDemo.src = { transcripts: [], requirements: [], other: [] }; fddDemo.sel = new Set(); fddDemo.fresh = true; _fddRender(); }
function fddRestoreSources() { _fddResetSources(); _fddRender(); }
function _fddSize(b) { return b > 1048576 ? (b / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1024)) + ' KB'; }
function _fddAdd(key, files) {
  [...files].forEach((f, i) => {
    const id = 'u' + Date.now() + '_' + i + '_' + Math.random().toString(36).slice(2, 6);
    const ext = (f.name.split('.').pop() || '').toUpperCase();
    fddDemo.src[key].push({ id, name: f.name, meta: `${ext} · ${_fddSize(f.size)} · added now`, added: true });
    fddDemo.sel.add(id);
  });
  _fddRender();
}
function fddAddFiles(key, input) { if (input && input.files && input.files.length) _fddAdd(key, input.files); }
function fddDropFiles(ev, key) { ev.preventDefault(); if (ev.dataTransfer && ev.dataTransfer.files.length) _fddAdd(key, ev.dataTransfer.files); }

function _fddRender() {
  const root = document.getElementById('fdd2-root'); if (!root) return;
  if (fddDemo.stage === 'choose') root.innerHTML = _fddChooseHtml();
  else if (fddDemo.stage === 'start') root.innerHTML = _fddStartHtml();
  else if (fddDemo.stage === 'run') root.innerHTML = _fddRunHtml();
  else root.innerHTML = _fddDoneHtml();
}

// ── choice ────────────────────────────────────────────────────────────────────

// Version and date of the dataset's draft: its own "draft" block, else the Version and Date rows of its control table.
function _fddDraft(d) {
  const row = (k) => ((d.control || []).find((r) => r[0] === k) || [])[1];
  if (d.draft) return { version: d.draft.version, status: d.draft.status || 'Draft for review', date: _fddFmtDate(new Date(d.draft.updated + 'T12:00:00')) };
  return { version: row('Version') || '1.0', status: 'Draft for review', date: row('Date') || '' };
}
function _fddTraced(d) { const st = d.stats; return st.traced_tests != null ? st.traced_tests : st.tests; }
// Versions of the project's document. Finance carries the revision history of its existing FDD; HCM has the one draft.
function _fddHistory(d) {
  const dr = _fddDraft(d);
  if (_fddKey() === 'fin') {
    return [['1.1', '16 November 2026', 'Integrations, reports and open decisions added', 'Draft for review', true],
      ['1.0', '28 September 2026', 'Configuration decisions added; requirements baselined', 'Superseded', false],
      ['0.1', '14 August 2026', 'First draft from the requirements workshops', 'Superseded', false]];
  }
  return [[dr.version, dr.date, 'First draft from the mapped processes, Core HR and Payroll workbook and test library', dr.status, true]];
}
function _fddChooseHtml() {
  const d = _fddData(), st = d.stats, dr = _fddDraft(d), src = _fddSourceList();
  const f = (l, v) => `<div><dt>${_fe(l)}</dt><dd>${_fe(v)}</dd></div>`;
  const hist = _fddHistory(d);
  const histRows = hist.map((h) => `<tr><td><b>Version ${_fe(h[0])}</b>${h[4] ? ' <span class="fdd2-chip ok">Current</span>' : ''}</td><td>${_fe(h[1])}</td><td>${_fe(h[2])}</td><td>${_fe(h[3])}</td>
      <td>${h[4] ? '<button type="button" class="fdd2-link" onclick="fddContinueDraft()">Open</button>' : ''}</td></tr>`).join('');
  const srcRows = [['Transcripts', src.transcripts], ['Requirements', src.requirements], ['Configuration', src.other]]
    .flatMap(([kind, list]) => (list || []).map((s) => `<tr><td>${_fe(s.name)}</td><td>${_fe(kind)}</td><td colspan="3">${_fe(s.meta)}</td></tr>`)).join('');
  const checks = _fddChecks(d).map((c) => `<li><span class="fdd2-chip ${c.status === 'pass' ? 'ok' : 'warn'}">${c.status === 'pass' ? 'Passed' : 'Needs attention'}</span>
      <div><div class="fdd2-ck-n">${_fe(c.name)}</div><div class="fdd2-ck-d">${_fe(c.summary)}</div></div></li>`).join('');
  // Modules outside the project's HCM and Financials scope are not part of this document.
  const outOfScope = _fddKey() === 'hcm' ? ['Marketing', 'Planning and Budgeting', 'Service Request Management', 'Help Desk'] : [];
  const modules = Object.entries(st.module_tests || {}).filter(([m]) => !outOfScope.includes(m)).sort((x, y) => y[1] - x[1]).slice(0, 6);
  return `<div class="fdd2-choose" role="group" aria-labelledby="fdd2-focus">
    <div class="fdd2-choose-main">
      <h2 id="fdd2-focus" tabindex="-1" class="fdd2-choose-h">How do you want to start?</h2>
      <div class="fdd2-choose-g">
        <section class="fdd2-card fdd2-opt" aria-labelledby="fdd2-opt-draft">
          <div class="fdd2-eyebrow">Existing draft</div>
          <h3 id="fdd2-opt-draft">Continue with draft</h3>
          <p class="fdd2-note">${_fe(d.doc.title)} · ${_fe(d.doc.project)}</p>
          <dl class="fdd2-facts">${f('Version', dr.version + ' (' + dr.status.toLowerCase() + ')')}${f('Last updated', dr.date)}${f('Requirements', st.requirements)}${f('Tests traced', _fddTraced(d))}${f('Open decisions', d.open_decisions.length)}</dl>
          <button type="button" class="btn-primary fdd2-go" onclick="fddContinueDraft()">Continue with draft</button>
        </section>
        <section class="fdd2-card fdd2-opt" aria-labelledby="fdd2-opt-new">
          <div class="fdd2-eyebrow">New document</div>
          <h3 id="fdd2-opt-new">Upload new</h3>
          <p class="fdd2-note">Choose the transcripts, requirement documents and configuration files to use, add your own, and generate a new Functional Design Document.</p>
          <ul class="fdd2-bul"><li>${(src.transcripts || []).length} transcripts, ${(src.requirements || []).length} requirement documents and ${(src.other || []).length} configuration file${(src.other || []).length === 1 ? '' : 's'} already in this project</li>
            <li>Drop in more files, or clear the list and start fresh</li><li>The document is checked against the configuration and release 26D</li></ul>
          <button type="button" class="btn-outline fdd2-go" onclick="fddUploadNew()">Upload new</button>
        </section>
      </div>
      <section class="fdd2-card fdd2-hist" aria-labelledby="fdd2-hist-h">
        <h3 id="fdd2-hist-h">Documents in this project</h3>
        <table class="fdd2-table"><thead><tr><th>Document</th><th>Date or type</th><th colspan="2">Detail</th><th></th></tr></thead><tbody>${histRows}${srcRows}</tbody></table>
      </section>
    </div>
    <aside class="fdd2-choose-side" aria-label="About the draft">
      <section class="fdd2-card"><h3>Checks on the draft</h3><ul class="fdd2-checks">${checks}</ul></section>
      <section class="fdd2-card"><h3>Tests by module</h3><ul class="fdd2-mods">${modules.map(([m, n]) => `<li><span>${_fe(m)}</span><b>${_fe(n)}</b></li>`).join('')}</ul></section>
    </aside>
  </div>`;
}

// ── start ─────────────────────────────────────────────────────────────────────

function _fddGroup(title, hint, key, accept) {
  const list = fddDemo.src[key];
  const all = list.length && list.every((s) => fddDemo.sel.has(s.id));
  return `<section class="fdd2-group" ondragover="event.preventDefault()" ondrop="fddDropFiles(event, ${jsArg(key)})">
    <div class="fdd2-group-h"><div><h3>${_fe(title)}</h3><p>${_fe(hint)}</p></div>
      <div class="fdd2-group-a">${list.length ? `<button type="button" class="fdd2-link" onclick="fddToggleGroup(${jsArg(key)})">${all ? 'Clear all' : 'Select all'}</button>` : ''}
        <button type="button" class="fdd2-add" onclick="document.getElementById('fdd2-in-${key}').click()">+ Add files</button></div></div>
    <input type="file" id="fdd2-in-${key}" multiple hidden accept="${accept}" onchange="fddAddFiles(${jsArg(key)}, this)">
    ${list.length ? list.map((s) => `<label class="fdd2-src${fddDemo.sel.has(s.id) ? ' on' : ''}">
      <input type="checkbox" ${fddDemo.sel.has(s.id) ? 'checked' : ''} onchange="fddToggleSource(${jsArg(s.id)})">
      <span class="fdd2-src-n">${_fe(s.name)}${s.added ? ' <em class="fdd2-new">new</em>' : ''}</span><span class="fdd2-src-m">${_fe(s.meta)}</span>
      <button type="button" class="fdd2-x" title="Remove" aria-label="Remove ${_fe(s.name)}" onclick="event.preventDefault();event.stopPropagation();fddRemoveSource(${jsArg(s.id)})">&times;</button></label>`).join('')
      : `<div class="fdd2-empty" onclick="document.getElementById('fdd2-in-${key}').click()">Drop files here or click to add</div>`}
  </section>`;
}
function _fddCounts() {
  const c = (k) => fddDemo.src[k].filter((s) => fddDemo.sel.has(s.id)).length;
  const t = c('transcripts'), r = c('requirements'), o = c('other');
  return { t, r, o, docs: t + r + o, pages: t * 38 + r * 30 + o * 12 };
}
function _fddStartHtml() {
  const n = _fddCounts();
  return `<div class="fdd2-start">
    <div class="fdd2-start-main">
      <div class="fdd2-top-row"><button type="button" class="fdd2-link" id="fdd2-focus" onclick="fddChooseDraft()">&larr; Back to draft or new</button></div>
      <div class="fdd2-top-row"><span>${fddDemo.fresh ? 'Starting fresh. Add the documents for this design.' : 'Documents already uploaded to this project. Remove any you do not want, or add more.'}</span>
        ${fddDemo.fresh ? '<button type="button" class="fdd2-link" onclick="fddRestoreSources()">Restore project documents</button>' : '<button type="button" class="fdd2-link" onclick="fddStartFresh()">Start fresh</button>'}</div>
      ${_fddGroup('Transcripts', 'Workshop and design-session recordings.', 'transcripts', '.vtt,.srt,.txt,.docx,.pdf,.mp3,.mp4,.m4a,.wav,.mov,.webm')}
      ${_fddGroup('Requirements', 'Requirement documents, registers and inventories.', 'requirements', '.pdf,.docx,.doc,.xlsx,.xls,.csv,.txt,.md,.png,.jpg')}
      ${_fddGroup('Configuration (optional)', 'Used to check the design against what is already set up.', 'other', '.xlsx,.xls,.csv,.docx,.pdf')}
    </div>
    <aside class="fdd2-start-side">
      <div class="fdd2-card">
        <div class="fdd2-eyebrow">Ready to generate</div>
        <h3>Functional Design Document</h3>
        <ul class="fdd2-sum">
          <li><b>${n.t}</b> of ${fddDemo.src.transcripts.length} transcripts</li>
          <li><b>${n.r}</b> of ${fddDemo.src.requirements.length} requirement documents</li>
          <li><b>${n.o}</b> of ${fddDemo.src.other.length} configuration documents</li>
        </ul>
        <p class="fdd2-note">Takes about ${FDD2_SECONDS} seconds. The document covers scope, design decisions, requirements by module, integrations, security, data migration, testing and open decisions.</p>
        <button type="button" class="btn-primary fdd2-go" ${n.t + n.r ? '' : 'disabled'} onclick="fddDemoGenerate()">Generate FDD</button>
        ${n.t + n.r ? '' : '<div class="fdd2-warn">Select at least one transcript or requirement document.</div>'}
      </div>
    </aside>
  </div>`;
}
function fddToggleSource(id) { fddDemo.sel.has(id) ? fddDemo.sel.delete(id) : fddDemo.sel.add(id); _fddRender(); }
function fddToggleGroup(key) {
  const list = fddDemo.src[key], all = list.every((s) => fddDemo.sel.has(s.id));
  list.forEach((s) => (all ? fddDemo.sel.delete(s.id) : fddDemo.sel.add(s.id)));
  _fddRender();
}

// ── generating ────────────────────────────────────────────────────────────────

function fddDemoGenerate() {
  const n = _fddCounts(); if (!(n.t + n.r)) return;
  fddDemo.stage = 'run'; fddDemo.startedAt = Date.now(); fddDemo.counts = n;
  const steps = _fddStepList(), total = steps.reduce((a, s) => a + s.w, 0), scale = FDD2_SECONDS / total;
  fddDemo.plan = []; let at = 0;
  steps.forEach((s) => { fddDemo.plan.push({ from: at, to: at + s.w * scale }); at += s.w * scale; });
  _fddRender();
  clearInterval(fddDemo.timer);
  fddDemo.timer = setInterval(_fddTick, 200);
}
function _fddRunHtml() {
  const n = fddDemo.counts || _fddCounts();
  return `<div class="fdd2-run">
    <div class="fdd2-card">
      <div class="fdd2-run-h"><div><div class="fdd2-eyebrow">Generating</div><h3>Functional Design Document</h3>
        <p id="fdd2-msg" class="fdd2-note">Starting…</p></div><span class="fdd2-pill" id="fdd2-el">0s</span></div>
      <div class="fdd2-bar"><div id="fdd2-fill" style="width:0%"></div></div>
      <div class="fdd2-bar-r"><span id="fdd2-pct">0%</span><button type="button" class="fdd2-link" onclick="fddDemoCancel()">Cancel</button></div>
      <ol class="fdd2-steps">${_fddStepList().map((s, i) => `<li id="fdd2-s${i}" class="pending"><span class="fdd2-dot"></span><div><div class="fdd2-st">${_fe(s.t)}</div><div class="fdd2-sd" id="fdd2-d${i}"></div></div></li>`).join('')}</ol>
      <p class="fdd2-note">Using ${n.t} transcript${n.t === 1 ? '' : 's'}, ${n.r} requirement document${n.r === 1 ? '' : 's'}${n.o ? ' and the configuration documents' : ''}.</p>
    </div></div>`;
}
function _fddTick() {
  const sec = (Date.now() - fddDemo.startedAt) / 1000;
  const el = document.getElementById('fdd2-fill');
  if (!el) { clearInterval(fddDemo.timer); return; }
  const pct = Math.min(100, Math.round((sec / FDD2_SECONDS) * 100));
  el.style.width = pct + '%';
  document.getElementById('fdd2-pct').textContent = pct + '%';
  document.getElementById('fdd2-el').textContent = Math.floor(sec) + 's';
  let active = -1;
  fddDemo.plan.forEach((p, i) => {
    const li = document.getElementById('fdd2-s' + i); if (!li) return;
    const state = sec >= p.to ? 'done' : sec >= p.from ? 'active' : 'pending';
    if (li.className !== state) {
      li.className = state;
      if (state !== 'pending') document.getElementById('fdd2-d' + i).textContent = _fddStepList()[i].d(fddDemo.counts);
    }
    if (state === 'active') active = i;
  });
  const msg = document.getElementById('fdd2-msg'); if (msg && active >= 0) msg.textContent = _fddStepList()[active].t + '…';
  if (sec >= FDD2_SECONDS) {
    clearInterval(fddDemo.timer); fddDemo.timer = null;
    fddDemo.stage = 'done'; fddDemo.draftMode = false; fddDemo.generated = new Date();
    _fddRender(); fddDemoOpenViewer();
  }
}
function fddDemoCancel() {
  clearInterval(fddDemo.timer); fddDemo.timer = null; fddDemo.stage = 'start'; _fddRender();
}
function _fddVer() {
  const d = _fddData(), v = _fddDraft(d).version;
  if (fddDemo.draftMode) return v;
  const p = String(v).split('.'); return p.length === 2 && /^\d+$/.test(p[1]) ? p[0] + '.' + (parseInt(p[1], 10) + 1) : v;
}
function _fddDate() { return fddDemo.draftMode ? (_fddDraft(_fddData()).date || _fddFmtDate(new Date())) : _fddFmtDate(fddDemo.generated); }
function _fddTok(s) { return String(s == null ? '' : s).replace(/\{\{version\}\}/g, _fddVer()).replace(/\{\{date\}\}/g, _fddDate()); }

// The checks the draft shows: from the dataset, or (Finance) built from its own counts.
function _fddChecks(d) {
  if (d.checks) return d.checks;
  const st = d.stats, nd = d.open_decisions.length;
  return [
    { name: 'Requirement to test traceability', status: st.covered < st.requirements ? 'warn' : 'pass', summary: `${st.covered} of ${st.requirements} requirements traced to ${st.tests} tests`, detail: `${st.requirements - st.covered} requirements have no test yet and are marked None in the traceability matrix.` },
    { name: 'Configuration workbook check', status: 'pass', summary: '0 conflicts with the Fusion Financials configuration workbook', detail: 'Ten configuration areas for four business units were compared with the workbook.' },
    { name: 'Release 26D impact check', status: 'warn', summary: '6 modules affected by 26D · 14 regression areas', detail: 'Assessed before 26D is enabled in the test environment.' },
    { name: 'Open decisions', status: nd ? 'warn' : 'pass', summary: `${nd} open decisions`, detail: 'Listed in the Open design decisions section.' },
  ];
}
function _fddChecksHtml(d) {
  return `<h4 class="fdd2-checks-h">Checks on this draft</h4><ul class="fdd2-checks">${_fddChecks(d).map((c) => `<li><span class="fdd2-chip ${c.status === 'pass' ? 'ok' : 'warn'}">${c.status === 'pass' ? 'Passed' : 'Needs attention'}</span>
    <div><div class="fdd2-ck-n">${_fe(c.name)}</div><div class="fdd2-ck-s">${_fe(c.summary)}</div><div class="fdd2-ck-d">${_fe(c.detail)}</div></div></li>`).join('')}</ul>`;
}
function _fddDoneHtml() {
  const d = _fddData(), st = d.stats, draft = fddDemo.draftMode;
  return `<div class="fdd2-run"><div class="fdd2-card">
    <div class="fdd2-eyebrow fdd2-ok">${draft ? 'Draft' : 'Complete'}</div><h3 id="fdd2-focus" tabindex="-1">${draft ? 'Functional Design Document draft' : 'Functional Design Document is ready'}</h3>
    <p class="fdd2-note">${_fe(d.doc.project)} · ${_fe(d.doc.client)} · version ${_fe(_fddVer())} · ${draft ? 'last updated' : 'generated'} ${_fe(_fddDate())}</p>
    <div class="fdd2-tiles">
      ${_fddTile('Sections', st.sections || 16)}${_fddTile('Requirements', st.requirements)}${_fddTile('Open decisions', d.open_decisions.length)}${_fddTile('Integrations', d.integrations.length)}${_fddTile('Tests traced', _fddTraced(d))}
    </div>
    ${_fddChecksHtml(d)}
    <div class="fdd2-actions"><button type="button" class="btn-primary" onclick="fddDemoOpenViewer()">Open document</button>
      <button type="button" class="btn-outline" onclick="fddDemoNew()">Start from new documents</button>
      <button type="button" class="fdd2-link" onclick="fddChooseDraft()">Back to draft or new</button></div>
  </div></div>`;
}
function fddDemoNew() { fddUploadNew(); }
function _fddTile(l, v) { return `<div class="fdd2-tile"><div class="fdd2-tile-v">${_fe(v)}</div><div class="fdd2-tile-l">${_fe(l)}</div></div>`; }
function _fddFmtDate(d) { return (d || new Date()).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' }); }

// ── document viewer (full screen) ────────────────────────────────────────────

function _fddChip(status) {
  const s = String(status || '');
  const cls = /confirm|agreed|in place|ready/i.test(s) ? 'ok' : /open|pending|to be/i.test(s) ? 'warn' : 'neutral';
  return `<span class="fdd2-chip ${cls}">${_fe(s)}</span>`;
}
function _fddTable(head, rows, opts) {
  opts = opts || {};
  return `<div class="fdd2-tw"><table class="fdd2-table"><thead><tr>${head.map((h) => `<th>${_fe(h)}</th>`).join('')}</tr></thead><tbody>` +
    rows.map((r) => `<tr>${r.map((c, i) => `<td>${(opts.chip && opts.chip.includes(i)) ? _fddChip(c) : (opts.raw && opts.raw.includes(i)) ? c : _fe(c)}</td>`).join('')}</tr>`).join('') + '</tbody></table></div>';
}
function _fddP(t) { return `<p>${_fe(t)}</p>`; }
function _fddUl(items) { return `<ul>${items.map((i) => `<li>${_fe(i)}</li>`).join('')}</ul>`; }

function _fddBlocks(blocks) {
  return blocks.map((b) => {
    const k = b[0];
    if (k === 'p') return _fddP(_fddTok(b[1]));
    if (k === 'h4') return `<h4${b[2] ? ` id="${_fe(b[2])}"` : ''}>${_fe(_fddTok(b[1]))}</h4>`;
    if (k === 'ul') return _fddUl(b[1].map(_fddTok));
    if (k === 'tiles') return `<div class="fdd2-tiles">${b[1].map((t) => _fddTile(t[0], t[1])).join('')}</div>`;
    if (k === 'table') return _fddTable(b[1].head, b[1].rows.map((r) => r.map(_fddTok)), { chip: b[1].chip });
    return '';
  }).join('');
}
// Datasets that carry their own structured sections (HCM); the appendix is added here from the selected sources.
function _fddSectionsGeneric(d) {
  const sel = [...fddDemo.src.transcripts, ...fddDemo.src.requirements, ...fddDemo.src.other].filter((s) => fddDemo.sel.has(s.id));
  const S = d.sections.map((s) => [s[0], s[1], _fddBlocks(s[2])]);
  S.push(['appendix', 'Appendix', `<h4>A. Source documents</h4>${_fddTable(['Source', 'Details'], sel.map((s) => [s.name, s.meta]))}
    <h4>B. Glossary</h4>${_fddTable(['Term', 'Meaning'], d.glossary || [])}`]);
  return S;
}

function _fddSections() {
  const d = _fddData();
  if (d.sections) return _fddSectionsGeneric(d);
  const st = d.stats, today = _fddDate(), ver = _fddVer(), draft = fddDemo.draftMode;
  const confirmed = d.requirements.filter((r) => /confirm/i.test(r.status)).length;
  const open = d.requirements.length - confirmed;
  const sel = [...fddDemo.src.transcripts, ...fddDemo.src.requirements, ...fddDemo.src.other].filter((s) => fddDemo.sel.has(s.id));
  const S = [];

  S.push(['control', 'Document control', `
    ${_fddTable(['Item', 'Detail'], [['Document', 'Functional Design Document'], ['Project', d.doc.project], ['Client', d.doc.client],
      ['Application', d.doc.application], ['Version', ver + ' (draft for review)'], ['Date', today], ['Target environment', 'Oracle Fusion Cloud, UAT'],
      ['Release baseline', '26C in production use; 26D under assessment'], ['Planned go-live', d.doc.go_live], ['Prepared by', 'InfoBeans Finance implementation team'],
      ['Document owner', 'Finance design lead']])}
    <h4>Revision history</h4>
    ${_fddTable(['Version', 'Date', 'Change', 'Status'], [['0.1', '14 August 2026', 'First draft from the requirements workshops', 'Superseded'], ['1.0', '28 September 2026', 'Configuration decisions added; requirements baselined', 'Superseded'],
      ['1.1', '16 November 2026', 'Integrations, reports and open decisions added', draft ? 'Draft for review' : 'Issued']].concat(draft ? [] : [['1.2', today, 'Regenerated from the selected sources; release 26D assessment and traceability added', 'Draft for review']]), { chip: [3] })}
    <h4>Review and approval</h4>
    ${_fddTable(['Role', 'Responsibility', 'Status'], [['Group Finance Director, Project 1', 'Approves scope and design positions', 'Pending'], ['Financial Controller, Project 1', 'Approves General Ledger, controls and period close design', 'Pending'],
      ['Head of Accounts Payable, Project 1', 'Approves Payables, Payments and Expenses design', 'Pending'], ['Treasury Manager, Project 1', 'Approves Cash Management and bank connectivity design', 'Pending'],
      ['IT Integration Lead, Project 1', 'Approves integrations and security design', 'Pending'], ['Implementation Lead, InfoBeans', 'Confirms the design is buildable and testable', 'Pending']], { chip: [2] })}`]);

  S.push(['summary', 'Executive summary', `
    ${_fddP('Project 1 is moving its Finance operations onto Oracle Fusion Cloud Financials for four business units (US01, DE01, UK01 and IN01), replacing the legacy payables, billing and fixed-asset systems. This document defines how each in-scope module will be configured and what it must do at go-live on ' + d.doc.go_live + '.')}
    <div class="fdd2-tiles">${_fddTile('Requirements', st.requirements)}${_fddTile('Confirmed', confirmed)}${_fddTile('Open decisions', open)}${_fddTile('Integrations', d.integrations.length)}${_fddTile('Test cases', st.tests)}</div>
    <h4>Design positions</h4>
    ${_fddUl(['One corporate chart of accounts and one primary ledger per legal entity; group reporting in US dollars.', 'Two-way matching for goods and services in phase 1; three-way matching of services is an open decision.',
      'Payment methods follow local practice: ACH for US01, SEPA credit transfer for DE01, NEFT or RTGS for IN01; the UK01 method is still to be chosen.',
      'Journals, invoices and expense reports above threshold are approved and the approval is kept as audit evidence.',
      'Duties are segregated across invoice entry, invoice approval, payment release and cash roles.',
      'Release 26D changes are assessed before they are enabled in UAT; only balances and master data are migrated from the legacy systems.'])}
    <h4>Where the design stands</h4>
    ${_fddP(`${confirmed} of ${st.requirements} requirements are confirmed. ${open} depend on the open decisions in section 13; the two that currently block automated tests are India withholding tax (FIN-AP-005) and the UK01 payment method (FIN-PAY-001).`)}`]);

  S.push(['scope', 'Purpose and scope', `
    ${d.purpose.map(_fddP).join('')}
    <h4>In scope</h4>${_fddUl(d.modules.map((m) => m.name + ': ' + m.intro.replace(/\.$/, '')))}
    <h4>Out of scope</h4>${_fddUl(['Procurement and sourcing', 'Supply chain and order management', 'Human capital management and payroll', 'Migration of historical transactions (balances and master data only)'])}`]);

  S.push(['context', 'Business context and organisation structure', `
    ${d.context.map(_fddP).join('')}
    ${_fddTable(d.bus[0], d.bus.slice(1))}
    <h4>Group structure</h4>${_fddUl(['Group reporting currency: US dollars; each ledger is maintained in its own currency.', 'Fiscal calendar: calendar year for US01, DE01 and UK01; April to March for IN01.', 'Shared corporate chart of accounts; entity differences are handled with balancing segment values and tax setup.'])}`]);

  S.push(['flows', 'Solution overview and process flows', `
    ${_fddP('The design is organised around four end-to-end flows. Each is tested as a scenario across the modules it touches.')}
    ${_fddTable(['Flow', 'Modules', 'What the design must deliver', 'Key controls'], [
      ['Acquire to Retire', 'Fixed Assets, General Ledger', 'Asset additions, monthly depreciation and retirement for four legal entities with country capitalisation thresholds', 'Threshold applied before asset creation; depreciation agrees to category life'],
      ['Record to Report', 'General Ledger, Advanced Financial Controls', 'Ledgers, calendars, journals, period close and the trial balance by ledger', 'Journal approval hierarchy; period status controls; evidenced approvals'],
      ['Procure to Pay (invoice to payment)', 'Payables, Payments, Cash Management', 'Invoice entry, two-way match, approval, payment run, bank file and statement reconciliation', 'Segregation of duties; duplicate invoice and payment checks; payment register review'],
      ['Risk and Control Assurance', 'Advanced Financial Controls', 'Role conflict detection, access review and control monitoring', 'No conflicting roles per user; periodic access review']])}
    <h4>Supporting flows</h4>${_fddUl(['Expense to reimburse: policy check, manager and Finance approval, corporate card reconciliation.', 'Revenue to ledger: recognition against delivered contract terms and transfer to the general ledger.'])}
    <h4>Solution landscape</h4>${_fddUl(['Oracle Fusion Cloud Financials (UAT, then production)', 'Identity provider for role synchronisation', 'Bank connectivity for statements and payment files, one profile per bank', 'Legacy payables, billing and fixed-asset systems as migration sources only']) }`]);

  S.push(['config', 'Configuration decisions', _fddTable(d.decisions[0], d.decisions.slice(1), { chip: [2] })]);

  S.push(['requirements', 'Functional requirements', d.modules.map((m, i) => {
    const rows = d.requirements.filter((r) => r.module === m.name);
    return `<h4 id="fdd2-mod-${i}">${_fe('7.' + (i + 1) + ' ' + m.name)}</h4>${_fddP(m.intro)}` +
      _fddTable(['ID', 'Requirement', 'Acceptance criteria', 'Status', 'Tests'], rows.map((r) => [r.id, r.text, r.accept, r.status, r.tests ? String(r.tests) : 'None']), { chip: [3] });
  }).join('')]);

  const dirCount = d.integrations.reduce((a, r) => { a[r[1]] = (a[r[1]] || 0) + 1; return a; }, {});
  S.push(['integrations', 'Integration design', `
    ${_fddP(`${d.integrations.length} interfaces are in scope (${Object.entries(dirCount).map(([k, v]) => v + ' ' + k.toLowerCase()).join(', ')}). Each is owned by the module shown and is tested in the integration suite.`)}
    ${_fddTable(['Integration', 'Direction', 'Module'], d.integrations)}`]);

  S.push(['security', 'Security and access', `
    ${_fddP('Access follows least privilege. Roles are assigned by job function and checked against the segregation-of-duties rules below before they are granted.')}
    ${_fddTable(['Role', 'Typical assignee', 'Can do', 'Must not also'], [
      ['Accounts Payable Specialist', 'AP team', 'Enter and validate supplier invoices', 'Approve invoices or release payments'],
      ['Accounts Payable Manager', 'AP lead', 'Approve invoices within limit', 'Enter invoices or release payments'],
      ['Payment Administrator', 'Treasury', 'Create payment process requests and release payments', 'Enter or approve invoices'],
      ['General Accountant', 'GL team', 'Create and submit journals', 'Approve own journals'],
      ['Financial Controller', 'Finance leadership', 'Approve journals, manage approval hierarchy, close periods', 'Create journals they approve'],
      ['Fixed Assets Accountant', 'FA team', 'Add, adjust and retire assets; run depreciation', 'Approve own manual journals'],
      ['Cash Manager', 'Treasury', 'Load statements, reconcile, manage cash position', 'Release payments'],
      ['Expense Auditor', 'Finance operations', 'Review and approve expense reports above threshold', 'Submit own expense reports'],
      ['Revenue Accountant', 'Revenue team', 'Review and correct contract revenue data', 'Approve own corrections'],
      ['Application Administrator', 'IT', 'Maintain setup and role assignment', 'Hold any financial transaction role'],
      ['Internal Auditor', 'Audit', 'Read-only access to financial data and approval evidence', 'Hold any transaction role']])}
    <h4>Controls</h4>${_fddUl(['Role assignments that create a conflict are blocked or require a documented exception (FIN-AFC-001, open decision).', 'Approvals record approver, date and decision for every journal and invoice (FIN-AFC-002).', 'A scheduled access review lists every user with a financial role (FIN-AFC-003).', 'Roles are synchronised from the identity provider; local role edits are not allowed in production.'])}`]);

  S.push(['reports', 'Reports and analytics', `
    ${_fddTable(['Report', 'Module', 'Used for'], d.reports.map((r) => {
      const m = /^(.*) \((.*)\)$/.exec(r); const use = { 'Invoice aging': 'Supplier balances by age and due date', 'Payment register': 'Review of every payment in a run before release', 'Cash position': 'Opening balance, forecast inflows and outflows by account and currency', 'Asset register and depreciation': 'Asset listing and depreciation by period and entity', 'Trial balance by ledger': 'Balances per ledger and period for close and group reporting' };
      return [m ? m[1] : r, m ? m[2] : '', (m && use[m[1]]) || ''];
    }))}
    ${_fddP('Report layouts and distribution lists are confirmed during UAT. Every report must agree to the ledger it draws from.')}`]);

  S.push(['migration', 'Data migration and conversion', `
    ${_fddP('Only balances and master data are migrated; historical transactions stay in the legacy systems. Each object is loaded in two mock cycles before the final cutover load.')}
    ${_fddTable(['Object', 'Source', 'Method', 'Validation'], [
      ['Chart of accounts and hierarchies', 'Corporate finance', 'Spreadsheet load', 'Account list agrees to the approved structure'],
      ['Opening balances per ledger', 'Legacy general ledger', 'Spreadsheet load', 'Trial balance agrees by ledger and currency'],
      ['Supplier master, sites and bank accounts', 'Legacy payables', 'Spreadsheet load', 'No duplicate supplier; every active supplier has a site'],
      ['Open asset register and depreciation balances', 'Legacy fixed-asset system', 'Spreadsheet load', 'Cost and accumulated depreciation agree by category'],
      ['Contract data', 'Legacy billing', 'Spreadsheet load', 'Contract terms agree to the source; corrections are traceable'],
      ['Bank accounts and statement formats', 'Treasury', 'Manual setup and test loads', 'Statements load without manual change']])}`]);

  S.push(['testing', 'Testing and release approach', `
    ${_fddP(`The design is verified by ${st.tests} test cases (${st.automated} automated, ${st.manual} manual) covering ${st.covered} of ${st.requirements} requirements. The ${st.requirements - st.covered} without a test are marked None in the traceability matrix; ${d.requirements.filter((r) => !r.tests && !/confirm/i.test(r.status)).length} of them are open decisions.`)}
    <div class="fdd2-tiles">${_fddTile('Test cases', st.tests)}${_fddTile('Automated', st.automated)}${_fddTile('Requirements covered', st.covered + ' of ' + st.requirements)}${_fddTile('Latest pass rate', '97%')}</div>
    <h4>Test cycles</h4>
    ${_fddTable(['Cycle', 'Date', 'Purpose', 'Pass rate'], [['26C baseline regression', '25 Aug 2026', 'Baseline before any release change', '90%'], ['26C baseline re-run after fixes', '1 Sep 2026', 'Confirm configuration fixes', '96%'], ['26D release run', '20 Nov 2026', 'Regression against release 26D', '93%'], ['26D post-fix run', '21 Nov 2026', 'Confirm fixes after the release run', '97%']])}
    <h4>Release 26D</h4>${_fddUl(['The impact analysis names six affected modules and fourteen regression areas.', '16 new features are relevant to the project; their adoption effort is tracked separately.', 'The configuration review compares the four business units against the reference setup before UAT.'])}
    <h4>Module coverage</h4>
    ${_fddTable(['Module', 'Test cases'], Object.entries(st.module_tests).sort((a, b) => b[1] - a[1]).map(([k, v]) => [k, String(v)]))}`]);

  const od = d.open_decisions.map((t) => { const m = /^(FIN-[A-Z]+-\d+) \((.*?)\): (.*)$/.exec(t); return m ? [m[1], m[2], m[3]] : ['', '', t]; });
  const owner = { 'Fixed Assets': 'Financial Controller', 'General Ledger': 'Financial Controller', 'Advanced Financial Controls': 'Group Finance Director', 'Payables': 'Head of Accounts Payable', 'Payments': 'Treasury Manager', 'Cash Management': 'Treasury Manager', 'Expenses': 'Head of Accounts Payable', 'Revenue Management': 'Financial Controller' };
  const impact = { 'FIN-AP-005': 'India invoice tests fail until withholding tax is configured', 'FIN-PAY-001': 'UK01 payment runs cannot be tested', 'FIN-AP-004': 'Service invoices cannot be matched in phase 1', 'FIN-AFC-001': 'Role assignments cannot be blocked automatically' };
  S.push(['decisions', 'Open design decisions', `
    ${_fddP(`${od.length} decisions are open. Each needs an answer from the named owner before the affected area can be built and tested.`)}
    ${_fddTable(['ID', 'Module', 'Decision needed', 'Owner', 'If unresolved'], od.map((r) => [r[0], r[1], r[2], owner[r[1]] || 'Finance lead', impact[r[0]] || 'Related tests stay on hold']))}`]);

  S.push(['risks', 'Assumptions, risks and dependencies', `
    <h4>Assumptions</h4>${_fddUl(d.assumptions)}
    <h4>Risks</h4>
    ${_fddTable(['Risk', 'Effect', 'Mitigation'], [['India withholding tax decision is late', 'IN01 payables tests keep failing; go-live scope at risk', 'Decision owner named; configuration ready once confirmed'], ['UK01 payment method not chosen', 'UK01 payments cannot be tested end to end', 'Treasury to confirm method before payment testing'],
      ['Bank file formats differ from the design', 'Payment and statement tests fail late', 'Agree formats with each bank before testing starts'], ['Release 26D changes affect configured areas', 'Regression failures close to go-live', 'Assess changes before enabling in UAT; rerun the regression suite'],
      ['Legacy data quality', 'Duplicate suppliers or unbalanced opening balances', 'Cleanse before mock load; validate each cycle']])}
    <h4>Dependencies</h4>${_fddUl(['Bank connectivity and test accounts for all four countries', 'Identity provider connection for role synchronisation', 'Business owners available for UAT and for the open decisions'])}`]);

  S.push(['traceability', 'Traceability matrix', `
    ${_fddP('Every requirement is traced to the test cases that verify it.')}
    ${_fddTable(['ID', 'Module', 'Requirement', 'Status', 'Tests'], d.requirements.map((r) => [r.id, r.module, r.text, r.status, r.tests ? String(r.tests) : 'None']), { chip: [3] })}`]);

  S.push(['appendix', 'Appendix', `
    <h4>A. Source documents</h4>${_fddTable(['Source', 'Details'], sel.map((s) => [s.name, s.meta]))}
    <h4>B. Glossary</h4>
    ${_fddTable(['Term', 'Meaning'], [['BU', 'Business unit'], ['COA', 'Chart of accounts'], ['FDD', 'Functional design document'], ['GL', 'General ledger'], ['SoD', 'Segregation of duties'], ['SEPA', 'Single Euro Payments Area credit transfer'],
      ['ACH', 'Automated clearing house payment'], ['NEFT / RTGS', 'Indian electronic fund transfer methods'], ['UAT', 'User acceptance testing environment'], ['26D', 'Oracle Fusion Cloud quarterly update released in the fourth quarter of 2026']])}`]);
  return S;
}

function fddDemoOpenViewer() {
  if (!_fddData()) return;
  const opener = document.activeElement;
  fddDemoCloseViewer();
  fddDemo.opener = opener && opener !== document.body ? opener : null;
  const d = _fddData(), secs = _fddSections(), today = _fddDate(), ver = _fddVer();
  const v = document.createElement('div'); v.id = 'fdd2-viewer'; v.setAttribute('role', 'dialog'); v.setAttribute('aria-modal', 'true'); v.setAttribute('aria-label', 'Functional Design Document');
  v.innerHTML = `
    <header class="fdd2-top">
      <button type="button" class="fdd2-back" onclick="fddDemoCloseViewer()">&larr; Back</button>
      <div class="fdd2-top-t"><div class="fdd2-top-n">${_fe(d.doc.title)} · ${_fe(d.doc.project)}</div><div class="fdd2-top-m">${_fe(d.doc.client)} · Version ${_fe(ver)} · ${_fe(today)}</div></div>
      <span class="fdd2-chip warn">Draft for review</span>
      <div class="fdd2-top-a"><button type="button" class="btn-outline" onclick="fddDemoCloseViewer()">Checks</button><button type="button" class="btn-outline" onclick="window.print()">Export PDF</button><button type="button" class="btn-primary" onclick="fddDemoCloseViewer(true);fddDemoNew()">Start from new documents</button></div>
    </header>
    <div class="fdd2-body">
      <nav class="fdd2-toc" aria-label="Sections">${secs.map((s, i) => `<a href="#fdd2-sec-${s[0]}" data-sec="${s[0]}" onclick="return fddDemoGoto(${jsArg(s[0])})"><span>${i + 1}</span>${_fe(s[1])}</a>`).join('')}</nav>
      <main class="fdd2-doc" id="fdd2-doc" tabindex="-1">
        <div class="fdd2-cover">
          <div class="fdd2-cover-k">${_fe(d.doc.client)}</div><h1>${_fe(d.doc.title)}</h1><div class="fdd2-cover-s">${_fe(d.doc.project)} · ${_fe(d.doc.application)}</div>
          <div class="fdd2-cover-g"><div><span>Version</span>${_fe(ver)} draft</div><div><span>Date</span>${_fe(today)}</div><div><span>Release</span>${_fe(d.doc.release)}</div><div><span>Go-live</span>${_fe(d.doc.go_live)}</div></div>
        </div>
        ${secs.map((s, i) => `<section class="fdd2-sec" id="fdd2-sec-${s[0]}" data-sec="${s[0]}"><h2><span>${i + 1}</span>${_fe(s[1])}</h2>${s[2]}</section>`).join('')}
        <footer class="fdd2-foot">${_fe(d.doc.client)} · ${_fe(d.doc.project)} · Functional Design Document v${_fe(ver)} · ${_fe(today)}</footer>
      </main>
    </div>`;
  document.body.appendChild(v);
  document.body.style.overflow = 'hidden';
  document.addEventListener('keydown', _fddEsc);
  const doc = document.getElementById('fdd2-doc');
  const links = [...v.querySelectorAll('.fdd2-toc a')];
  const spy = () => {
    let cur = secs[0][0];
    v.querySelectorAll('.fdd2-sec').forEach((el) => { if (el.getBoundingClientRect().top < 140) cur = el.dataset.sec; });
    links.forEach((a) => a.classList.toggle('on', a.dataset.sec === cur));
  };
  doc.addEventListener('scroll', spy, { passive: true }); spy(); doc.focus();
}
function _fddEsc(e) { if (e.key === 'Escape') fddDemoCloseViewer(); }
function fddDemoGoto(id) {
  const el = document.getElementById('fdd2-sec-' + id), doc = document.getElementById('fdd2-doc');
  if (el && doc) doc.scrollTo({ top: el.offsetTop - 16, behavior: 'smooth' });
  return false;
}
function fddDemoCloseViewer(skipFocus) {
  const v = document.getElementById('fdd2-viewer'); if (v) v.remove();
  document.body.style.overflow = ''; document.removeEventListener('keydown', _fddEsc);
  const o = fddDemo.opener; fddDemo.opener = null;
  if (v && !skipFocus) {
    const t = (o && document.contains(o)) ? o : document.getElementById('fdd2-focus');
    if (t) t.focus();
  }
}
