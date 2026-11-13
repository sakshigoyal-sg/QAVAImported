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
let steps = [], edits = { order: [], removed: [], overrides: {} }, actions = [], strategies = [], openEditor = null, poll = null, refreshSoon = null;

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
  edits = Object.assign({ order: [], removed: [], overrides: {} }, r.edits || {});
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
    li.querySelector('.up').onclick = () => move(i, -1);
    li.querySelector('.down').onclick = () => move(i, 1);
    li.querySelector('.del').onclick = () => remove(s.id);
    li.querySelector('.edit').onclick = () => { openEditor = openEditor === s.id ? null : s.id; drawSteps(); };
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
  edits.removed = [...new Set([...(edits.removed || []), id])]; if (openEditor === id) openEditor = null; saveEdits('Step removed');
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
