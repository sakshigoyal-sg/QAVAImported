// QAVA Recorder — side panel. Shows and edits the canonical QAVA steps of the
// open recording (computed by the QAVA server, not by the extension), so what
// the user sees here is exactly what will be saved. All page text is set with
// textContent; nothing from the server or the page is parsed as HTML.
const $ = (id) => document.getElementById(id);
const send = (m) => new Promise((res, rej) => chrome.runtime.sendMessage(m, (r) => {
  if (chrome.runtime.lastError) return rej(new Error(chrome.runtime.lastError.message));
  if (r && r.error) return rej(new Error(r.error));
  res(r);
}));
let state = { status: 'idle' };
let connections = [];
let steps = [], edits = { order: [], removed: [], overrides: {}, inserted: [] }, actions = [], strategies = [], openEditor = null, poll = null, refreshSoon = null;

function msg(text, tone) { const m = $('msg'); m.textContent = text || ''; m.className = `msg ${text ? 'show' : ''} ${tone || 'info'}`; }
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) { if (k === 'class') e.className = v; else if (k === 'text') e.textContent = v; else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v); }
  for (const k of kids) if (k != null) e.append(k);
  return e;
}
function show(view) { for (const v of ['connect', 'ready', 'rec', 'saved', 'ended']) $('v-' + v).hidden = v !== view; }

function render() {
  const s = state;
  const chip = $('status');
  chip.className = 'chip ' + (s.status || '');
  chip.textContent = { idle: 'Not connected', connected: 'Connected', recording: 'Recording', paused: 'Paused', stopping: 'Saving…', saved: 'Saved', ended: 'Ended' }[s.status] || s.status;
  if (!s.status || s.status === 'idle') { show('connect'); stopPoll(); return; }
  if (s.status === 'connected') {
    show('ready');
    const c = s.ctx || {}; const dl = $('ctx'); dl.textContent = '';
    for (const [k, v] of [['Project', c.project], ['Environment', `${c.environment || ''} · ${c.tier || ''}`], ['Application', c.application_name],
      ['Approved hosts', (c.allowed_hosts || []).join(', ')], ['Recording', c.recording_name]]) dl.append(el('dt', { text: k }), el('dd', { text: v || '—' }));
    return;
  }
  if (s.status === 'recording' || s.status === 'paused' || s.status === 'stopping') {
    show('rec');
    $('b-pause').hidden = s.status !== 'recording'; $('b-resume').hidden = s.status !== 'paused';
    if (!$('name').value) $('name').value = (s.ctx && s.ctx.recording_name) || '';
    $('sync').textContent = s.syncError ? `Waiting to send ${s.pending || 0} step(s): ${s.syncError}` : s.pending ? `Sending ${s.pending}…` : s.lastSync ? 'All steps saved in QAVA' : '';
    const problems = [];
    if (s.notice) problems.push(s.notice);
    if (s.injectError) problems.push(`The recorder could not start in this tab: ${s.injectError}. Reload the page and start again.`);
    const hosts = Object.entries(s.skipped || {});
    if (hosts.length) problems.push(`Actions on pages outside the approved hosts were not recorded: ${hosts.map(([h, n]) => `${h} (${n})`).join(', ')}. If these belong to your application (for example its sign-in), add them to the environment's allowed hosts in QAVA, then record again.`);
    if (s.rejected) problems.push(`QAVA refused ${s.rejected} step(s) from pages outside the environment's allowed hosts.`);
    const nt = $('notice'); nt.hidden = !problems.length; nt.textContent = problems.join(' ');
    startPoll(); return;
  }
  stopPoll();
  if (s.status === 'saved') {
    show('saved'); const t = s.saved || {};
    $('saved').textContent = `Saved ${t.test_key} "${t.name}" with ${t.steps} step(s) in the QAVA Test Repository.`;
    const w = $('saved-warn'); w.textContent = ''; (t.warnings || []).forEach((x) => w.append(el('div', { class: 'warn', text: x })));
    return;
  }
  if (s.status === 'ended') { show('ended'); $('ended').textContent = `This recording ended: ${s.reason || 'the session is no longer valid'}.`; }
}

// ── steps + editing ─────────────────────────────────────────────────────────
function startPoll() { if (!poll) { refreshSteps(); poll = setInterval(refreshSteps, 2500); } }
function stopPoll() { if (poll) { clearInterval(poll); poll = null; } }
async function refreshSteps() {
  if (openEditor) return;          // never redraw under the user's typing
  try { applySteps(await send({ type: 'steps' })); } catch (e) { if (!/not connected/i.test(e.message)) msg(e.message, 'bad'); }
}
let lastSig = '';
function applySteps(r) {
  steps = r.steps; actions = r.actions; strategies = r.strategies;
  edits = Object.assign({ order: [], removed: [], overrides: {}, inserted: [] }, r.edits || {});
  connections = r.connections || [];
  const sig = JSON.stringify([r.steps, r.warnings]);
  if (sig === lastSig) return;      // unchanged: do not redraw under the user's pointer
  lastSig = sig;
  const w = $('warnings'); w.textContent = ''; (r.warnings || []).forEach((x) => w.append(el('div', { class: 'warn', text: x })));
  drawSteps();
}
function drawSteps() {
  const ol = $('steps'); ol.textContent = '';
  if (!steps.length) { ol.append(el('li', { class: 'help', text: 'Waiting for the first action in the recorded tab…' })); return; }
  steps.forEach((s, i) => {
    const li = $('t-step').content.firstElementChild.cloneNode(true);
    li.querySelector('.n').textContent = String(i + 1);
    li.querySelector('.label').textContent = s.label;
    const b = li.querySelector('.badges');
    if (s.is_assertion) b.append(el('span', { class: 'badge check', text: 'check' }));
    if (s.mutating) b.append(el('span', { class: 'badge data', text: 'changes data' }));
    if (s.secret) b.append(el('span', { class: 'badge secret', text: 'secret' }));
    if (s.window && s.window !== 'main') b.append(el('span', { class: 'badge win', text: s.window.replace('_', ' ') }));
    if (s.inserted) b.append(el('span', { class: 'badge added', text: 'added' }));
    li.querySelector('.up').onclick = () => move(i, -1);
    li.querySelector('.down').onclick = () => move(i, 1);
    li.querySelector('.del').onclick = () => remove(s.id);
    li.querySelector('.edit').onclick = () => {
      if (s.inserted && s.node) { openAdder(adderKind(s.node), s); return; }
      openEditor = openEditor === s.id ? null : s.id; drawSteps();
    };
    if (openEditor === s.id) { const ed = li.querySelector('.editor'); ed.hidden = false; buildEditor(ed, s); }
    ol.append(li);
  });
}
async function saveEdits(note) {
  lastSig = '';     // always redraw after an edit (closes the editor even if nothing changed)
  try { applySteps(await send({ type: 'edits', edits })); if (note) msg(note, 'ok'); } catch (e) { msg(e.message, 'bad'); drawSteps(); }
}
function move(i, d) {
  const j = i + d; if (j < 0 || j >= steps.length) return;
  const ids = steps.map((s) => s.id); [ids[i], ids[j]] = [ids[j], ids[i]];
  edits.order = ids; saveEdits();
}
function remove(id) {
  if (!confirm('Remove this step from the recording?')) return;
  if (/^i\d+$/.test(id)) edits.inserted = (edits.inserted || []).filter((x) => x.id !== id);
  else edits.removed = [...new Set([...(edits.removed || []), id])];
  if (openEditor === id) openEditor = null; saveEdits('Step removed');
}
function buildEditor(box, s) {
  const o = Object.assign({}, edits.overrides[s.id] || {});
  const desc = el('input', { type: 'text', class: 'f-desc', value: o.description != null ? o.description : s.description || '', placeholder: s.label });
  box.append(el('label', { text: 'Description (shown in reports)' }), desc);
  let act = null;
  if (s.action && actions.some((a) => a.action === s.action)) {
    const same = actions.filter((a) => a.needs_target === s.needs_target);
    act = el('select', { class: 'f-action' }); same.forEach((a) => act.append(el('option', { value: a.action, text: a.label, selected: a.action === (o.action || s.action) })));
    box.append(el('label', { text: 'Action' }), act);
  }
  let val = null, match = null;
  if (s.takes_value && !s.secret) {
    val = el('input', { type: 'text', class: 'f-value', value: o.value != null ? o.value : (typeof s.value === 'string' ? s.value : '') });
    box.append(el('label', { text: s.is_assertion ? 'Expected value' : 'Value' }), val);
  } else if (s.secret) box.append(el('p', { class: 'help', text: 'This field is a secret. Its value was not recorded; the test refers to a project secret by name.' }));
  if (s.is_assertion && s.takes_value) {
    match = el('select', { class: 'f-match' }); ['contains', 'equals', 'regex'].forEach((m) => match.append(el('option', { value: m, text: m, selected: (o.match || s.match) === m })));
    box.append(el('label', { text: 'Match' }), match);
  }
  const mut = el('input', { type: 'checkbox', checked: o.mutating != null ? o.mutating : s.mutating });
  box.append(el('label', {}, mut, ' Changes business data (never retried automatically)'));
  let cands = null;
  if (s.element) {
    cands = JSON.parse(JSON.stringify(o.candidates || s.element.candidates || []));
    const list = el('div', {});
    const draw = () => {
      list.textContent = '';
      cands.forEach((c, i) => {
        const sel = el('select', { 'aria-label': 'Locator strategy' }); strategies.forEach((x) => sel.append(el('option', { value: x, text: x, selected: x === c.strategy })));
        sel.onchange = () => { c.strategy = sel.value; };
        const inp = el('input', { type: 'text', value: c.value, 'aria-label': 'Locator value' }); inp.oninput = () => { c.value = inp.value; };
        list.append(el('div', { class: 'cand' }, sel, inp,
          el('button', { class: 'sm', title: 'Try earlier', text: '↑', onclick: () => { if (i) { cands.splice(i - 1, 0, cands.splice(i, 1)[0]); draw(); } } }),
          el('button', { class: 'sm', title: 'Remove', text: '✕', onclick: () => { cands.splice(i, 1); draw(); } })));
      });
      list.append(el('button', { class: 'sm', text: '+ Locator', onclick: () => { cands.push({ strategy: 'label', value: '' }); draw(); } }));
    };
    draw();
    box.append(el('label', { text: `Locators for "${s.element.name}" (tried in order; each must find exactly one visible element)` }), list);
  }
  box.append(el('div', { class: 'row' },
    el('button', { class: 'sm', text: 'Apply', onclick: () => {
      const n = {};
      if (desc.value !== (s.description || '')) n.description = desc.value;
      if (act && act.value !== s.action) n.action = act.value;
      if (val && val.value !== (typeof s.value === 'string' ? s.value : '')) n.value = val.value;
      if (match && match.value !== s.match) n.match = match.value;
      if (mut.checked !== s.mutating) n.mutating = mut.checked;
      if (cands) { const c = cands.filter((x) => x.value.trim()); if (JSON.stringify(c) !== JSON.stringify(s.element.candidates)) { if (!c.length) { msg('Keep at least one locator', 'bad'); return; } n.candidates = c; } }
      edits.overrides[s.id] = Object.assign(edits.overrides[s.id] || {}, n);
      openEditor = null; saveEdits('Step updated');
    } }),
    el('button', { class: 'sm', text: 'Cancel', onclick: () => { openEditor = null; drawSteps(); } })));
}

// ── added steps: API request, API check, save API value ─────────────────────
// These need no page element, so they are typed here and placed between the
// recorded actions. They are ordinary QAVA steps: the same engine runs them.
function adderKind(node) { return node.action === 'api_request' ? 'api' : node.action === 'assert_response' ? 'check' : 'save'; }
function pairsToText(o) { return Object.entries(o || {}).map(([k, v]) => `${k}: ${v}`).join('\n'); }
function textToPairs(t) {
  const o = {};
  String(t || '').split('\n').forEach((line) => { const i = line.indexOf(':'); if (i > 0) o[line.slice(0, i).trim()] = line.slice(i + 1).trim(); });
  return o;
}
function sel(options, value) { const e = el('select', {}); options.forEach((x) => e.append(el('option', { value: x, text: x, selected: x === value }))); return e; }
function openAdder(kind, existing) {
  openEditor = 'adder';
  const box = $('adder'); box.hidden = false; box.textContent = '';
  const node = existing ? existing.node : {}; const p = node.params || {};
  const title = { api: 'API request', check: 'Check the API response', save: 'Save a value from the API response' }[kind];
  box.append(el('b', { text: (existing ? 'Edit: ' : 'Add: ') + title }));
  const f = {};
  const SOURCES = ['json', 'xml', 'status', 'header', 'body', 'duration_ms'];
  if (kind === 'api') {
    if (!connections.length) box.append(el('p', { class: 'help', text: 'This environment has no API connection yet. Add one in QAVA: Environments, API connections.' }));
    f.conn = sel(connections.length ? connections : [p.connection || ''], p.connection || connections[0]);
    f.method = sel(['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], p.method || 'GET');
    f.path = el('input', { type: 'text', value: p.path || '', placeholder: '/resources/invoices?q=${invoice_number}' });
    f.headers = el('textarea', { placeholder: 'Header-Name: value   (one per line, optional)' }); f.headers.value = pairsToText(p.headers);
    f.btype = sel(['none', 'json', 'xml', 'soap', 'form', 'text'], p.body_type || 'none');
    f.body = el('textarea', { placeholder: 'Request body. Use ${name} for a variable and ${secret:NAME} for a secret.' });
    f.body.value = typeof p.body === 'string' ? p.body : p.body != null ? JSON.stringify(p.body, null, 1) : '';
    f.expect = el('input', { type: 'text', value: p.expect_status || '', placeholder: 'any status below 400' });
    f.saveas = el('input', { type: 'text', value: p.save_as || '', placeholder: 'last' });
    box.append(el('label', { text: 'Connection' }), f.conn, el('div', { class: 'two' }, el('div', {}, el('label', { text: 'Method' }), f.method), el('div', {}, el('label', { text: 'Body type' }), f.btype)),
      el('label', { text: 'Path (under the connection address)' }), f.path, el('label', { text: 'Headers' }), f.headers, el('label', { text: 'Body' }), f.body,
      el('div', { class: 'two' }, el('div', {}, el('label', { text: 'Expected status' }), f.expect), el('div', {}, el('label', { text: 'Name this response' }), f.saveas)),
      el('p', { class: 'help', text: 'A request that is not GET is treated as changing data: it is never sent twice.' }));
  } else {
    f.source = sel(SOURCES, p.source || 'json');
    f.rpath = el('input', { type: 'text', value: p.path || '', placeholder: 'items[0].Status   or   Body/result/status' });
    box.append(el('div', { class: 'two' }, el('div', {}, el('label', { text: 'Read from' }), f.source), el('div', {}, el('label', { text: 'Path or header name' }), f.rpath)));
    if (kind === 'check') {
      f.match = sel(['equals', 'not_equals', 'contains', 'regex', 'less_than', 'greater_than', 'exists'], node.match || 'equals');
      f.expected = el('input', { type: 'text', value: (node.value && node.value.value) || '' });
      box.append(el('div', { class: 'two' }, el('div', {}, el('label', { text: 'Match' }), f.match), el('div', {}, el('label', { text: 'Expected value' }), f.expected)));
    } else {
      f.variable = el('input', { type: 'text', value: node.variable || '', placeholder: 'invoice_id' });
      f.sensitive = el('input', { type: 'checkbox', checked: !!p.sensitive });
      box.append(el('label', { text: 'Save as variable' }), f.variable, el('label', {}, f.sensitive, ' This value is sensitive (a token): never show it'));
    }
  }
  const after = el('select', {});
  after.append(el('option', { value: '', text: 'At the start' }));
  steps.filter((x) => !existing || x.id !== existing.id).forEach((x, i) => after.append(el('option', { value: x.id, text: `After ${i + 1}. ${x.label}`.slice(0, 70) })));
  const cur = existing ? ((edits.inserted || []).find((x) => x.id === existing.id) || {}).after : (steps.length ? steps[steps.length - 1].id : '');
  after.value = cur || '';
  box.append(el('label', { text: 'Position' }), after);
  const close = () => { box.hidden = true; box.textContent = ''; openEditor = null; };
  box.append(el('div', { class: 'row' },
    el('button', { class: 'sm', text: existing ? 'Update step' : 'Add step', onclick: () => {
      let n;
      if (kind === 'api') {
        const params = { connection: f.conn.value, method: f.method.value, path: f.path.value.trim(), body_type: f.btype.value };
        const h = textToPairs(f.headers.value); if (Object.keys(h).length) params.headers = h;
        if (f.btype.value !== 'none' && f.body.value.trim()) {
          params.body = f.body.value;
          if (f.btype.value === 'json') { try { params.body = JSON.parse(f.body.value); } catch (e) { if (!/\$\{/.test(f.body.value)) return msg('The body is not valid JSON', 'bad'); } }
        }
        if (f.expect.value.trim()) params.expect_status = f.expect.value.trim();
        if (f.saveas.value.trim()) params.save_as = f.saveas.value.trim();
        if (!params.connection) return msg('Choose the API connection', 'bad');
        n = { type: 'step', action: 'api_request', params };
      } else if (kind === 'check') {
        n = { type: 'step', action: 'assert_response', match: f.match.value, params: { source: f.source.value, path: f.rpath.value.trim() } };
        if (f.match.value !== 'exists') n.value = { kind: 'literal', value: f.expected.value };
      } else {
        if (!/^[A-Za-z_][A-Za-z0-9_.]*$/.test(f.variable.value.trim())) return msg('Enter a variable name (letters, digits, underscore)', 'bad');
        n = { type: 'step', action: 'extract_response', variable: f.variable.value.trim(), params: { source: f.source.value, path: f.rpath.value.trim() } };
        if (f.sensitive.checked) n.params.sensitive = true;
      }
      const list = (edits.inserted || []).slice();
      if (existing) { const i = list.findIndex((x) => x.id === existing.id); if (i >= 0) list[i] = { id: existing.id, after: after.value, node: n }; }
      else { const used = list.map((x) => +x.id.slice(1)); list.push({ id: 'i' + ((used.length ? Math.max(...used) : 0) + 1), after: after.value, node: n }); }
      edits.inserted = list;
      if ((edits.order || []).length) {            // keep a saved order, and put the step at the chosen place in it
        const id = existing ? existing.id : list[list.length - 1].id;
        const ord = edits.order.filter((x) => x !== id);
        ord.splice(after.value ? ord.indexOf(after.value) + 1 : 0, 0, id);
        edits.order = ord;
      }
      close(); saveEdits(existing ? 'Step updated' : 'Step added');
    } }),
    el('button', { class: 'sm', text: 'Cancel', onclick: () => { close(); drawSteps(); } })));
  box.scrollIntoView({ block: 'nearest' });
}
$('b-add-api').onclick = () => openAdder('api');
$('b-add-check').onclick = () => openAdder('check');
$('b-add-save').onclick = () => openAdder('save');

// ── actions ─────────────────────────────────────────────────────────────────
$('b-connect').onclick = async () => {
  msg('');
  let origin;
  try { origin = new URL($('qava').value.trim()).origin; } catch (e) { return msg('Enter the QAVA address, e.g. https://qava.your-company.com', 'bad'); }
  const code = $('code').value.trim();
  if (!code) return msg('Enter the pairing code shown in QAVA', 'bad');
  // asked inside the click: Chrome only shows the prompt for a user action
  const ok = await chrome.permissions.request({ origins: [origin + '/*'] });
  if (!ok) return msg('QAVA Recorder needs permission to talk to your QAVA address.', 'bad');
  try { await send({ type: 'connect', qava: origin, code }); $('code').value = ''; msg('Connected. Check the details, then start recording.', 'ok'); }
  catch (e) { msg(e.message, 'bad'); }
};
$('b-start').onclick = async () => {
  msg('');
  const s = state;   // no await before permissions.request: Chrome needs the click's user activation
  const origins = qavaOriginsFor(s.ctx || {});
  if (!origins.length) return msg('This environment has no approved host QAVA Recorder can use.', 'bad');
  const ok = await chrome.permissions.request({ origins });
  if (!ok) return msg('Recording needs access to the approved hosts of this environment.', 'bad');
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab) return msg('Open the tab you want to record in, then try again.', 'bad');
  try { await send({ type: 'start', tabId: tab.id }); msg('Recording. Work through the process in the tab.', 'ok'); } catch (e) { msg(e.message, 'bad'); }
};
$('b-pause').onclick = () => send({ type: 'pause' }).catch((e) => msg(e.message, 'bad'));
$('b-resume').onclick = () => send({ type: 'resume' }).catch((e) => msg(e.message, 'bad'));
document.querySelectorAll('[data-pick]').forEach((b) => { b.onclick = async () => {
  try { await send({ type: 'pick', kind: b.dataset.pick }); $('b-cancel-pick').hidden = false; msg('Click the element in the page to check it. Press Esc to cancel.', 'info'); } catch (e) { msg(e.message, 'bad'); }
}; });
$('b-cancel-pick').onclick = () => { send({ type: 'cancel-pick' }); $('b-cancel-pick').hidden = true; msg(''); };
$('b-finish').onclick = async () => {
  const name = $('name').value.trim(); if (!name) return msg('Name the test first', 'bad');
  $('b-finish').disabled = true; msg('Saving to QAVA…', 'info');
  try { await send({ type: 'finish', name, folder: $('folder').value.trim() }); msg(''); } catch (e) { msg(e.message, 'bad'); }
  finally { $('b-finish').disabled = false; }
};
$('b-open').onclick = () => { chrome.tabs.create({ url: state.qava + '/app/automation-studio' }); };
$('b-again').onclick = $('b-reconnect').onclick = $('b-disconnect').onclick = async () => { await send({ type: 'disconnect' }); $('name').value = ''; msg(''); };

chrome.runtime.onMessage.addListener((m) => {
  if (m.type === 'state-changed') {
    state = m.state; render();
    if (state.lastEvent === 'assert') { $('b-cancel-pick').hidden = true; }
    if (['recording', 'paused'].includes(state.status) && !openEditor) { clearTimeout(refreshSoon); refreshSoon = setTimeout(refreshSteps, 400); }
  }
  if (m.type === 'pick-refused') { $('b-cancel-pick').hidden = true; msg(m.reason, 'bad'); }
  if (m.type === 'pick-cancelled') { $('b-cancel-pick').hidden = true; msg(''); }
});
(async () => {
  try { state = await send({ type: 'get-state' }); } catch (e) { state = { status: 'idle' }; }
  if (state.qava) $('qava').value = state.qava;
  render();
})();
