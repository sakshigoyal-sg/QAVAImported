// QAVA Recorder — content script.
//
// Injected ONLY into the hosts approved for the active recording (registered by
// background.js after the user grants that host). It describes what the user
// did — element facts, never a replay script — and hands each event to the
// background worker, which numbers, queues and delivers it to QAVA.
//
// Redaction happens here, before anything leaves the page: a password-like
// field never sends its value (value: null, value_redacted: true). The server
// applies the same rule again. Nothing is written to page or extension storage.
// Role / accessible-name logic adapted from Stepwise's content.js.
(() => {
  if (window.__qavaRec) return;
  window.__qavaRec = true;

  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const isTop = window === window.top;
  let state = { recording: false, paused: false, picking: null };

  // ── element facts ──────────────────────────────────────────────────────────
  const ROLES = {
    button: 'button,[role=button],input[type=button],input[type=submit],input[type=reset]',
    link: 'a[href],[role=link]',
    textbox: 'input:not([type]),input[type=text],input[type=email],input[type=password],input[type=search],input[type=tel],input[type=url],input[type=number],input[type=date],textarea,[role=textbox]',
    checkbox: 'input[type=checkbox],[role=checkbox]', radio: 'input[type=radio],[role=radio]',
    combobox: 'select,[role=combobox]', heading: 'h1,h2,h3,h4,h5,h6,[role=heading]',
    option: 'option,[role=option]', tab: '[role=tab]', menuitem: '[role=menuitem]', gridcell: 'td,[role=gridcell]',
  };
  function roleOf(el) {
    const a = el.getAttribute('role'); if (a) return a.split(/\s+/)[0];
    for (const [r, s] of Object.entries(ROLES)) { try { if (el.matches(s)) return r; } catch (e) { /* invalid selector in old engines */ } }
    return '';
  }
  function labelOf(el) {
    if (el.labels && el.labels.length) return norm(el.labels[0].textContent);
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const t = norm(lb.split(/\s+/).map((i) => document.getElementById(i)).filter(Boolean).map((e) => e.textContent).join(' ')); if (t) return t; }
    const wrap = el.closest('label'); if (wrap) return norm(wrap.textContent);
    return '';
  }
  function nameOf(el) {
    const a = el.getAttribute('aria-label'); if (a) return norm(a);
    const l = labelOf(el); if (l) return l;
    if (el.matches('input[type=button],input[type=submit],input[type=reset]')) return norm(el.value);
    if (!el.matches('input,textarea,select')) { const t = norm(el.innerText || el.textContent); if (t) return t.slice(0, 120); }
    return norm(el.getAttribute('placeholder') || el.getAttribute('alt') || el.getAttribute('title') || '');
  }
  const SECRET_HINT = /pass(word|code|phrase)?|pwd|secret|token|otp|one.?time|\bpin\b|cvv|cvc|card.?num|iban|ssn|social.?security|api.?key|private.?key/i;
  function isSensitive(el) {
    const t = (el.getAttribute('type') || '').toLowerCase();
    if (t === 'password') return true;
    const ac = (el.getAttribute('autocomplete') || '').toLowerCase();
    if (/password|one-time-code|cc-/.test(ac)) return true;
    const hint = [el.getAttribute('name'), el.id, el.getAttribute('aria-label'), el.getAttribute('placeholder'), labelOf(el)].join(' ');
    return SECRET_HINT.test(hint);
  }
  const KEEP_ATTRS = ['id', 'name', 'type', 'data-testid', 'data-test', 'data-qa', 'data-test-id', 'data-automation-id',
    'aria-label', 'placeholder', 'title', 'role', 'data-oj-subid', 'data-afr-fcs', 'data-aura-class', 'data-component-id'];
  function attrsOf(el) {
    const out = {};
    for (const k of KEEP_ATTRS) { const v = el.getAttribute(k); if (v != null && v !== '' && v.length < 300) out[k] = v; }
    if (el.tagName === 'A' && el.getAttribute('href')) { try { const u = new URL(el.getAttribute('href'), location.href); out.href = u.pathname; } catch (e) { /* ignore */ } }
    return out;   // never "value": typed data travels only in the event's value field, after redaction
  }
  function rowContext(el) {
    const row = el.closest('tr,[role=row]'); if (!row) return null;
    for (const a of ['data-row-key', 'data-afrrk', 'data-rowkey', 'data-id', 'aria-rowindex']) {
      const v = row.getAttribute(a);
      if (v != null && v !== '') {
        const cell = el.closest('td,[role=gridcell],[role=cell]');
        const cells = [...row.querySelectorAll(':scope > td, :scope > [role=gridcell], :scope > [role=cell]')];
        return { attribute: a, value: v, cell_index: Math.max(0, cells.indexOf(cell)) };
      }
    }
    return null;
  }
  const IMPLICIT_LANDMARK_ROLE = { nav: 'navigation', header: 'banner', footer: 'contentinfo', aside: 'complementary', main: 'main', tr: 'row', li: 'listitem', article: 'article' };
  function ancestors(el) {
    const out = []; const up = (n) => n.parentElement || ((n.getRootNode && n.getRootNode() instanceof ShadowRoot) ? n.getRootNode().host : null);
    let p = up(el);
    while (p && out.length < 3 && p !== document.body) {
      const tag = p.tagName.toLowerCase();
      const r = p.getAttribute('role') || IMPLICIT_LANDMARK_ROLE[tag] || '';
      const h = p.querySelector(':scope > h1,:scope > h2,:scope > h3,:scope > legend');
      const tattr = ['data-testid', 'data-test-id', 'data-automation-id'].find((a) => p.getAttribute(a));
      if (r || h || tattr || /^(SECTION|FORM|FIELDSET|DIALOG|TABLE)$/.test(p.tagName)) {
        // A row or list item is named by its own text (what its accessible name is made of), so it can anchor a locator.
        const rowish = /^(row|listitem|article)$/.test(r);
        const name = h ? norm(h.textContent).slice(0, 60) : (norm(p.getAttribute('aria-label') || '') || (rowish ? norm(p.textContent).slice(0, 160) : ''));
        out.push({ tag, role: r, name, test_attr: tattr || '', test_value: tattr ? String(p.getAttribute(tattr)).slice(0, 80) : '' });
      }
      p = up(p);
    }
    return out;
  }
  // A frame is named by what identifies it (name, title, address) when that is unique among its siblings and does not
  // look generated; otherwise by position. A cross-origin frame hides its element from the parent, so it is by position.
  const GENERATED = /(\d{4,}|[0-9a-f]{12,}|^_|^pt\d|^j_id|^gwt-)/i;
  function frameStep(w, par, idx) {
    try {
      const fe = w.frameElement;
      if (fe && fe.ownerDocument === par.document) {
        const all = Array.from(par.document.querySelectorAll('iframe,frame'));
        const uniq = (get, val) => val && all.filter((f) => get(f) === val).length === 1;
        const name = fe.getAttribute('name');
        if (name && !GENERATED.test(name) && uniq((f) => f.getAttribute('name'), name)) return 'name:' + encodeURIComponent(name);
        const title = fe.getAttribute('title');
        if (title && !GENERATED.test(title) && uniq((f) => f.getAttribute('title'), title)) return 'title:' + encodeURIComponent(title);
        const raw = String(fe.getAttribute('src') || '').split(/[?#]/)[0];
        if (raw.length > 1 && !GENERATED.test(raw) && uniq((f) => String(f.getAttribute('src') || '').split(/[?#]/)[0], raw)) return 'src:' + encodeURIComponent(raw);
      }
    } catch (e) { /* fall back to position */ }
    return String(idx);
  }
  function framePath() {
    if (isTop) return '';
    const parts = []; let w = window;
    try {
      while (w !== w.top) { const par = w.parent; let idx = -1; for (let i = 0; i < par.frames.length; i++) if (par.frames[i] === w) { idx = i; break; } if (idx < 0) return ''; parts.unshift(frameStep(w, par, idx)); w = par; }
    } catch (e) { return ''; }
    return parts.join('/');
  }
  // Components that wrap the element in shadow DOM (innermost first), and whether the element is a host with a CLOSED root:
  // the page hides a closed root from every script, so the parts inside cannot be recorded or replayed.
  function shadowInfo(el) {
    const hosts = []; let n = el;
    try { while (n && n.getRootNode && n.getRootNode() instanceof ShadowRoot && hosts.length < 6) { const h = n.getRootNode().host; hosts.push(h.tagName.toLowerCase()); n = h; } } catch (e) { /* ignore */ }
    let closedHost = false;
    try { const r = chrome.dom && chrome.dom.openOrClosedShadowRoot ? chrome.dom.openOrClosedShadowRoot(el) : null; closedHost = !!(r && r.mode === 'closed'); } catch (e) { /* ignore */ }
    return { hosts, closedHost };
  }
  function peers(el) {
    try {
      const text = norm(el.innerText || el.textContent); if (!text) return null;
      const all = Array.from(document.querySelectorAll(el.tagName.toLowerCase()))
        .filter((x) => norm(x.innerText || x.textContent) === text && x.getClientRects().length);
      return all.length > 1 && all.length <= 30 ? { index: all.indexOf(el), total: all.length } : null;
    } catch (e) { return null; }
  }
  function describe(el) {
    return { tag: el.tagName.toLowerCase(), role: roleOf(el), name: nameOf(el), label: labelOf(el), type: (el.getAttribute('type') || '').toLowerCase(),
      text: norm(el.innerText || el.textContent).slice(0, 120), attributes: attrsOf(el), row_context: rowContext(el), ancestors: ancestors(el), peers: peers(el),
      shadow_hosts: shadowInfo(el).hosts, closed_shadow_host: shadowInfo(el).closedHost, sensitive: isSensitive(el) };
  }
  const target = (e) => (e.composedPath && e.composedPath()[0]) || e.target;
  const own = (el) => el && el.closest && el.closest('#__qava_badge,#__qava_hl');
  function send(type, el, extra) {
    if (!state.recording || state.paused || state.picking) return;
    const ev = Object.assign({ type, url: location.href, title: document.title, frame_path: framePath() }, extra || {});
    if (el) ev.element = describe(el);
    if (el && ev.element.sensitive && 'value' in ev) { ev.value = null; ev.value_redacted = true; }
    try { chrome.runtime.sendMessage({ type: 'capture', event: ev }); } catch (e) { /* extension reloaded */ }
  }

  // ── capture ────────────────────────────────────────────────────────────────
  const TEXTLIKE = 'textarea,input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]):not([type=reset]):not([type=image]):not([type=file])';
  const pending = new Map();   // element -> timer: typing is sent once it pauses, not per key
  function flushInput(el) {
    const t = pending.get(el); if (t) { clearTimeout(t); pending.delete(el); }
    if (el.__qavaLast === el.value) return;
    el.__qavaLast = el.value;
    send('input', el, { value: el.value });
  }
  document.addEventListener('input', (e) => {
    const el = target(e); if (!el.matches || !el.matches(TEXTLIKE) || own(el)) return;
    const t = pending.get(el); if (t) clearTimeout(t);
    pending.set(el, setTimeout(() => flushInput(el), 700));
  }, true);
  document.addEventListener('blur', (e) => { const el = target(e); if (el.matches && el.matches(TEXTLIKE)) flushInput(el); }, true);
  document.addEventListener('change', (e) => {
    const el = target(e); if (!el.matches || own(el)) return;
    if (el.tagName === 'SELECT') { const o = el.selectedOptions && el.selectedOptions[0]; send('change', el, { value: o ? norm(o.textContent) : el.value }); }
    else if (el.matches('input[type=checkbox],input[type=radio]')) send('check', el, { value: el.checked });
    // a chosen file: only its name is recorded, never its content or its path on this computer
    else if (el.matches('input[type=file]')) send('upload', el, { value: [...(el.files || [])].map((f) => f.name).join(', ') });
    else if (el.matches(TEXTLIKE)) flushInput(el);
  }, true);
  document.addEventListener('click', (e) => {
    if (state.picking) return;
    const t0 = target(e); if (own(t0)) return;
    let el = (t0.closest && t0.closest('a,button,input,select,textarea,summary,[role=button],[role=link],[role=option],[role=tab],[role=menuitem],[role=checkbox],[role=gridcell],[onclick]')) || t0;
    if (el.matches('select,' + TEXTLIKE)) return;              // typing / choosing is captured by input/change
    if (el.matches('input[type=checkbox],input[type=radio]')) return; // captured by change
    for (const el2 of pending.keys()) flushInput(el2);           // typing before a click belongs before it
    send('click', el);
  }, true);
  document.addEventListener('dblclick', (e) => {
    if (state.picking) return;
    const t0 = target(e); if (own(t0)) return;
    const el = (t0.closest && t0.closest('a,button,summary,[role=button],[role=link],[role=option],[role=tab],[role=menuitem],[role=gridcell],[role=row],tr,td,[onclick],[ondblclick]')) || t0;
    if (el.matches('select,input,textarea')) return;
    send('dblclick', el);
  }, true);
  document.addEventListener('contextmenu', (e) => {
    if (state.picking) return;
    const t0 = target(e); if (own(t0)) return;
    const el = (t0.closest && t0.closest('a,button,summary,[role=button],[role=row],[role=gridcell],[role=treeitem],[role=menuitem],tr,td,[oncontextmenu]')) || t0;
    send('contextmenu', el);
  }, true);
  document.addEventListener('keydown', (e) => {
    if (state.picking && e.key === 'Escape') { stopPick(true); return; }
    if (!['Enter', 'Escape'].includes(e.key)) return;
    const el = target(e); if (!el.matches || !el.matches('input,textarea,select')) return;
    if (el.matches(TEXTLIKE)) flushInput(el);
    if (!(e.key === 'Enter' && el.tagName === 'TEXTAREA')) send('key', null, { key: e.key });
  }, true);

  // ── "Add check" picker and highlight ───────────────────────────────────────
  function box(el, color) {
    let b = document.getElementById('__qava_hl');
    if (!b) { b = document.createElement('div'); b.id = '__qava_hl'; b.style.cssText = 'position:fixed;z-index:2147483646;pointer-events:none;border-radius:4px'; document.documentElement.appendChild(b); }
    const r = el.getBoundingClientRect();
    Object.assign(b.style, { left: r.left - 2 + 'px', top: r.top - 2 + 'px', width: r.width + 4 + 'px', height: r.height + 4 + 'px', border: `2px solid ${color}`, background: color + '22', display: 'block' });
  }
  function hideBox() { const b = document.getElementById('__qava_hl'); if (b) b.style.display = 'none'; }
  const onMove = (e) => { const el = target(e); if (!own(el)) box(el, '#ea1b3d'); };
  const onPick = (e) => {
    const el = target(e); if (own(el)) return;
    e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation();
    const kind = state.picking; stopPick(false);
    const d = describe(el);
    const text = norm(el.innerText || el.textContent).slice(0, 300);
    let expected = '';
    if (kind === 'text') expected = text;
    else if (kind === 'value') expected = d.sensitive ? '' : (el.value != null ? String(el.value) : '');
    if (d.sensitive && kind === 'value') { try { chrome.runtime.sendMessage({ type: 'pick-refused', reason: 'That field is sensitive; QAVA does not record or check its value.' }); } catch (x) { /* ignore */ } return; }
    try {
      chrome.runtime.sendMessage({ type: 'capture', event: { type: 'assert', url: location.href, title: document.title, frame_path: framePath(), element: d,
        assertion: { kind, expected, match: kind === 'text' ? 'contains' : 'equals' } } });
    } catch (x) { /* ignore */ }
  };
  function startPick(kind) { state.picking = kind; document.addEventListener('mousemove', onMove, true); document.addEventListener('click', onPick, true); }
  function stopPick(cancelled) {
    state.picking = null; document.removeEventListener('mousemove', onMove, true); document.removeEventListener('click', onPick, true); hideBox(); badge();
    if (cancelled) { try { chrome.runtime.sendMessage({ type: 'pick-cancelled' }); } catch (e) { /* ignore */ } }
  }

  // ── recording badge (top frame only) ───────────────────────────────────────
  function badge() {
    if (!isTop) return;
    let b = document.getElementById('__qava_badge');
    if (!state.recording) { if (b) b.remove(); return; }
    if (!b) { b = document.createElement('div'); b.id = '__qava_badge'; b.style.cssText = 'position:fixed;left:12px;bottom:12px;z-index:2147483647;background:#2f2f39;color:#fff;font:600 12px system-ui,Arial;padding:6px 12px;border-radius:99px;box-shadow:0 2px 8px #0006;pointer-events:none'; document.documentElement.appendChild(b); }
    b.textContent = state.picking ? 'QAVA: click the element to check (Esc to cancel)' : state.paused ? 'QAVA recording paused' : '● QAVA recording';
  }

  chrome.runtime.onMessage.addListener((m, sender, reply) => {
    if (m.type === 'state') { const was = state.recording; state.recording = !!m.recording; state.paused = !!m.paused; badge(); if (!was && state.recording && isTop && m.announce) send('navigate', null); reply({ ok: true }); return; }
    if (m.type === 'pick') { if (!isTop && !m.allFrames) return; startPick(m.kind); badge(); reply({ ok: true }); return; }
    if (m.type === 'cancel-pick') { stopPick(false); badge(); reply({ ok: true }); return; }
    if (m.type === 'highlight') { if (!isTop) return; reply({ ok: true }); return; }
  });
  // Ask the background whether this tab is being recorded; announce the page if so.
  try {
    chrome.runtime.sendMessage({ type: 'hello', top: isTop }, (r) => {
      if (chrome.runtime.lastError || !r) return;
      state.recording = !!r.recording; state.paused = !!r.paused; badge();
      if (state.recording && !state.paused && isTop) send('navigate', null);
    });
  } catch (e) { /* not in a recording */ }
})();
