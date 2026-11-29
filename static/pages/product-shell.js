"use strict";

// Portal-wide product shell. This is navigation and context chrome only;
// backend authorization and project ownership remain enforced by each route.
const PRODUCT_PAGE_META = {
  projects: ["Overview", "Projects"],
  "release-validation": ["Release validation", "Release Validation"],
  implementation: ["Implementation", "Implementation"],
  "platform-intel": ["Release intelligence", "Release Command Centre"],
  impact: ["Release intelligence", "Oracle Release Analysis"],
  "impact-detail": ["Release intelligence", "Analysis Detail"],
  "release-explorer": ["Release intelligence", "Release Explorer"],
  "feature-adoption": ["Release intelligence", "Feature Adoption"],
  "release-cycle": ["Release intelligence", "Release Cycle"],
  "config-review": ["Release intelligence", "Configuration Review"],
  "taxonomy-coverage": ["Release intelligence", "Business Process Coverage"],
  automation: ["Release intelligence", "Release coverage and comparison"],
  "automation-run-detail": ["Release intelligence", "Execution Evidence"],
  "regression-suite-review": ["Release intelligence", "Regression Suite Review"],
  "automation-studio": ["Automation", "Automation Studio"],
  testgen: ["Design & build", "Generate Test Cases"],
  "test-chat": ["Design & build", "Scenario Workspace"],
  "config-studio": ["Design & build", "Configuration Studio"],
  config: ["Design & build", "Configuration Review"],
  "config-results": ["Design & build", "Configuration Review Results"],
  fdd: ["Design & build", "FDD Generation"],
  video: ["Design & build", "Vision Analysis"],
  nextgen: ["Design & build", "Next Gen Analysis"],
  est: ["Design & build", "Test Estimation"],
  "automation-pricing": ["Design & build", "Automation Pricing"],
  copilot: ["Knowledge & operations", "Implementation Copilot"],
  "copilot-admin": ["Knowledge & operations", "Copilot Administration"],
  kb: ["Knowledge & operations", "Knowledge Base"],
  "platform-kg": ["Knowledge & operations", "Knowledge Graph"],
  "fusion-setup": ["Administration", "Fusion Connections"],
  "platform-dash": ["Administration", "Platform Dashboard"],
  "platform-review": ["Administration", "SME Review Queue"],
  "platform-mesh": ["Administration", "Agent Mesh"],
  "platform-settings": ["Administration", "Platform Settings"],
  history: ["Administration", "Job History"],
};

const PRODUCT_COMMANDS = [
  ["Release Validation", "Open an Oracle release and validate it", "release-validation", "qvReleaseValidationInit"],
  ["Implementation", "FDDs, configuration and test preparation for a project", "implementation", "qvImplementationInit"],
  ["Release Command Centre", "Compare Oracle releases and review material change", "platform-intel", "platformIntelInit"],
  ["Oracle Release Analysis", "Assess customer-specific impact", "impact", ""],
  ["Release Explorer", "Browse every Oracle change by pillar and module", "release-explorer", "rxInit"],
  ["Feature Adoption", "See what Oracle's new features mean for a project", "feature-adoption", "faInit"],
  ["Configuration Review", "Compare business-unit configuration with a reference", "config-review", "crvInit"],
  ["Business Process Coverage", "Review governed process and test coverage", "taxonomy-coverage", "platformTaxonomyCoverageInit"],
  ["Release coverage and comparison", "Coverage, execution evidence and release comparison", "automation", "automationInit"],
  ["Automation Studio", "Record, build, run and report on automated tests", "automation-studio", "stInit"],
  ["Projects", "Open project command centres", "projects", "pdInit"],
  ["Generate Test Cases", "Create implementation and regression tests", "testgen", ""],
  ["Scenario Workspace", "Discover and compose business scenarios", "test-chat", "testChatInit"],
  ["Configuration Studio", "From design documents to a verified Fusion change", "config-studio", "csInit"],
  ["FDD Generation", "Create functional design documents", "fdd", ""],
  ["Implementation Copilot", "Search project and Oracle knowledge", "copilot", "copilotInit"],
  ["Knowledge Graph", "Inspect governed entities and relationships", "platform-kg", "platformKgInit"],
  ["Knowledge Base", "Review reusable evidence and test assets", "kb", "kbLoad"],
];

let _productCommandMatches = [];
let _productCommandActive = 0;
let _productCommandReturnFocus = null;

// ── Shared UI helpers for page modules (window.F2UI) ─────────────────────────
// Page modules are classic scripts that share one global scope, so the helpers
// live on one namespaced object instead of many top-level names. Pages call them
// at event time (never while loading), so script order does not matter, and every
// call site falls back to plain behaviour if this object is missing.
(function () {
  if (window.F2UI) return;
  const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

  function injectStyle(id, css) {
    if (document.getElementById(id)) return;
    const el = document.createElement('style');
    el.id = id;
    el.textContent = css;
    document.head.appendChild(el);
  }

  // A plain-language message for a failed request or exception. Browser network
  // failures read as one friendly sentence, and engine errors (TypeError and the
  // like, which are bugs rather than something the user can act on) are logged
  // and replaced by a generic line instead of being shown raw.
  function friendlyError(err, fallback) {
    const generic = fallback || 'Something went wrong. Please try again.';
    if (!err) return generic;
    const msg = typeof err === 'string' ? err : String(err.message || '');
    if (/failed to fetch|networkerror|network request failed|load failed/i.test(msg)) {
      return 'Could not reach the server. Check your connection and try again.';
    }
    if (typeof err === 'object' && err.status == null && /^(TypeError|ReferenceError|RangeError|SyntaxError)$/.test(err.name || '')) {
      try { console.error(err); } catch (e) { /* console unavailable */ }
      return generic;
    }
    return msg || generic;
  }

  // FastAPI's `detail` is a string, a list of {msg} objects (validation), or an
  // object such as {message} or {blockers: [{reason}]}. Never "[object Object]".
  function formatDetail(detail, fallback) {
    if (typeof detail === 'string' && detail) return detail;
    if (Array.isArray(detail)) {
      const parts = detail.map((d) => (d && typeof d === 'object' ? (d.msg || d.message || '') : String(d))).filter(Boolean);
      if (parts.length) return parts.join('; ');
    }
    if (detail && typeof detail === 'object') {
      const parts = [];
      if (typeof detail.message === 'string' && detail.message) parts.push(detail.message);
      if (Array.isArray(detail.blockers)) {
        detail.blockers.forEach((b) => { const t = b && typeof b === 'object' ? (b.reason || b.message) : b; if (t) parts.push(String(t)); });
      }
      if (parts.length) return parts.join(' ');
    }
    return fallback || '';
  }

  function visible(el) { return el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden'; }
  function focusables(root) { return Array.from(root.querySelectorAll(FOCUSABLE)).filter(visible); }

  // Keep Tab inside `root` while it is open (modal dialogs and drawers). Returns a
  // function that removes the trap.
  function trapFocus(root) {
    function onKey(e) {
      if (e.key !== 'Tab') return;
      const items = focusables(root);
      if (!items.length) { e.preventDefault(); return; }
      const first = items[0], last = items[items.length - 1];
      if (!root.contains(document.activeElement)) { e.preventDefault(); first.focus(); return; }
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
    document.addEventListener('keydown', onKey, true);
    return function release() { document.removeEventListener('keydown', onKey, true); };
  }

  // WAI-ARIA tabs: role, aria-selected, one tab stop (roving tabindex) and the
  // arrow/Home/End keys. Activation stays with Enter, Space or click, so moving
  // along the tabs never triggers a heavy re-render. Safe to call after every
  // re-render of the tab buttons.
  function enhanceTabs(list, opts) {
    if (!list) return;
    opts = opts || {};
    const tabs = Array.from(list.querySelectorAll(opts.tabSelector || 'button'));
    const isOn = opts.isSelected || ((t) => t.getAttribute('aria-selected') === 'true' || /(^|\s)(on|active|is-active)(\s|$)/.test(t.className));
    list.setAttribute('role', 'tablist');
    let anyOn = false;
    tabs.forEach((t) => {
      t.setAttribute('role', 'tab');
      const on = !!isOn(t);
      anyOn = anyOn || on;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
    });
    if (!anyOn && tabs[0]) tabs[0].tabIndex = 0;
    if (list.__f2Tabs) return;
    list.__f2Tabs = true;
    list.addEventListener('keydown', (e) => {
      const cur = Array.from(list.querySelectorAll('[role="tab"]'));
      const i = cur.indexOf(document.activeElement);
      if (i < 0) return;
      let n = -1;
      if (e.key === 'ArrowRight') n = (i + 1) % cur.length;
      else if (e.key === 'ArrowLeft') n = (i - 1 + cur.length) % cur.length;
      else if (e.key === 'Home') n = 0;
      else if (e.key === 'End') n = cur.length - 1;
      if (n < 0) return;
      e.preventDefault();
      cur.forEach((t, k) => { t.tabIndex = k === n ? 0 : -1; });
      cur[n].focus();
    });
  }

  // Re-render a container without dropping keyboard focus: the element that had
  // focus is found again afterwards by its `data-f2-key` (or id) attribute.
  function keepFocus(container, render) {
    const active = document.activeElement;
    const inside = container && active && container.contains(active) && active !== container;
    const key = inside ? (active.getAttribute('data-f2-key') || active.id || '') : '';
    const sel = inside && key ? (active.getAttribute('data-f2-key') ? `[data-f2-key="${CSS.escape(key)}"]` : `#${CSS.escape(key)}`) : '';
    render();
    if (sel) { const next = container.querySelector(sel); if (next) next.focus({ preventScroll: true }); }
  }

  function debounce(fn, ms) {
    let timer;
    const wrapped = (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), ms); };
    wrapped.cancel = () => clearTimeout(timer);
    return wrapped;
  }

  // A small, announced, self-dismissing message (never a blocking alert()).
  function toast(message, tone) {
    // One toast system for the whole portal: when ui-kit.js is loaded (it always is in the
    // SPA), delegate to its showToast so page modules and portal.js share one live region,
    // one style and one de-duplication. The stand-alone version below is only a fallback.
    if (typeof window.showToast === 'function') {
      return window.showToast(message, tone === 'ok' ? 'success' : (tone || 'info'));
    }
    injectStyle('f2-toast-style', `
      .f2-toasts { position: fixed; right: 16px; bottom: 16px; z-index: 600; display: flex; flex-direction: column; gap: 8px; max-width: min(420px, calc(100vw - 32px)); }
      .f2-toast { display: flex; align-items: flex-start; gap: 10px; padding: 11px 14px; border-radius: 4px; background: #2f2f39; color: #fff; font-size: 13.5px; line-height: 1.45; box-shadow: 0 8px 28px rgba(30,29,36,.28); }
      .f2-toast-error { background: #9b1c1c; } .f2-toast-ok { background: #166534; }
      .f2-toast span { flex: 1; overflow-wrap: anywhere; }
      .f2-toast button { background: transparent; border: 0; color: inherit; font-size: 18px; line-height: 1; cursor: pointer; padding: 0 2px; }
      .f2-toast button:focus-visible { outline: 2px solid #fff; outline-offset: 2px; }
    `);
    let box = document.getElementById('f2-toasts');
    if (!box) { box = document.createElement('div'); box.id = 'f2-toasts'; box.className = 'f2-toasts'; document.body.appendChild(box); }
    const el = document.createElement('div');
    el.className = `f2-toast f2-toast-${tone || 'info'}`;
    el.setAttribute('role', tone === 'error' ? 'alert' : 'status');
    const text = document.createElement('span');
    text.textContent = String(message || '');
    const close = document.createElement('button');
    close.type = 'button'; close.setAttribute('aria-label', 'Dismiss message'); close.textContent = '×';
    close.addEventListener('click', () => el.remove());
    el.append(text, close);
    box.appendChild(el);
    setTimeout(() => el.remove(), tone === 'error' ? 9000 : 4500);
  }

  // Accessible replacement for window.prompt()/confirm(): a labelled modal with a
  // focus trap, Esc to cancel and focus returned to the opener. Resolves to the
  // entered values (an object keyed by field name), `true` for a plain confirm,
  // or null when cancelled.
  // fields: [{ name, label, type: 'text'|'textarea'|'select', options: [[value, label]], value, required, help, maxlength }]
  function dialog(cfg) {
    injectStyle('f2-dialog-style', `
      .f2-dlg-scrim { position: fixed; inset: 0; background: rgba(30,29,36,.5); z-index: 500; display: flex; align-items: center; justify-content: center; padding: 16px; }
      .f2-dlg { background: #fff; border-radius: 6px; max-width: 520px; width: 100%; max-height: calc(100vh - 32px); overflow: auto; padding: 22px 24px; box-shadow: 0 24px 70px rgba(30,29,36,.35); }
      .f2-dlg h2 { margin: 0 0 8px; font-size: 18px; color: #2f2f39; }
      .f2-dlg p { margin: 0 0 12px; font-size: 14px; line-height: 1.5; color: #4b4b57; overflow-wrap: anywhere; }
      .f2-dlg .f2-dlg-detail { background: #f6f7f9; border-radius: 4px; padding: 8px 10px; font: 12px ui-monospace, Menlo, monospace; overflow-wrap: anywhere; margin-bottom: 12px; }
      .f2-dlg label { display: block; font-size: 13px; font-weight: 600; margin: 12px 0 4px; color: #2f2f39; }
      .f2-dlg input, .f2-dlg select, .f2-dlg textarea { width: 100%; font: inherit; font-size: 14px; padding: 8px 10px; border: 1px solid #8a8a96; border-radius: 4px; }
      .f2-dlg .f2-dlg-help { font-size: 12px; color: #5b5b67; margin-top: 3px; }
      .f2-dlg .f2-dlg-error { color: #b42318; font-size: 13px; margin-top: 10px; min-height: 18px; }
      .f2-dlg .f2-dlg-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 14px; flex-wrap: wrap; }
    `);
    return new Promise((resolve) => {
      const opener = document.activeElement;
      const scrim = document.createElement('div');
      scrim.className = 'f2-dlg-scrim';
      const box = document.createElement('div');
      box.className = 'f2-dlg';
      box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true');
      const titleId = 'f2-dlg-title-' + Date.now();
      box.setAttribute('aria-labelledby', titleId);
      const h = document.createElement('h2'); h.id = titleId; h.textContent = cfg.title || 'Confirm'; box.appendChild(h);
      if (cfg.message) { const p = document.createElement('p'); p.textContent = cfg.message; box.appendChild(p); }
      if (cfg.detail) { const d = document.createElement('div'); d.className = 'f2-dlg-detail'; d.textContent = cfg.detail; box.appendChild(d); }
      const form = document.createElement('form');
      form.noValidate = true;
      const inputs = {};
      (cfg.fields || []).forEach((f, i) => {
        const id = `f2-dlg-f${i}-${Date.now()}`;
        const label = document.createElement('label'); label.htmlFor = id; label.textContent = f.label + (f.required ? ' (required)' : ''); form.appendChild(label);
        let el;
        if (f.type === 'select') {
          el = document.createElement('select');
          (f.options || []).forEach(([v, l]) => { const o = document.createElement('option'); o.value = v; o.textContent = l; if (v === f.value) o.selected = true; el.appendChild(o); });
        } else if (f.type === 'textarea') {
          el = document.createElement('textarea'); el.rows = 3; el.value = f.value || '';
        } else { el = document.createElement('input'); el.type = 'text'; el.value = f.value || ''; }
        el.id = id; if (f.maxlength) el.maxLength = f.maxlength;
        if (f.help) { const hp = document.createElement('div'); hp.className = 'f2-dlg-help'; hp.id = id + '-h'; hp.textContent = f.help; el.setAttribute('aria-describedby', hp.id); form.appendChild(el); form.appendChild(hp); }
        else form.appendChild(el);
        inputs[f.name] = { el, def: f };
      });
      const err = document.createElement('div'); err.className = 'f2-dlg-error'; err.setAttribute('role', 'alert'); form.appendChild(err);
      const actions = document.createElement('div'); actions.className = 'f2-dlg-actions';
      const cancel = document.createElement('button'); cancel.type = 'button'; cancel.className = 'btn-ghost'; cancel.textContent = cfg.cancelLabel || 'Cancel';
      const ok = document.createElement('button'); ok.type = 'submit'; ok.className = 'btn-primary'; ok.textContent = cfg.confirmLabel || 'OK';
      actions.append(cancel, ok); form.appendChild(actions);
      box.appendChild(form); scrim.appendChild(box); document.body.appendChild(scrim);
      const release = trapFocus(box);
      function done(value) {
        release(); document.removeEventListener('keydown', onEsc, true); scrim.remove();
        if (opener && document.contains(opener) && opener.focus) opener.focus();
        resolve(value);
      }
      function onEsc(e) { if (e.key === 'Escape') { e.stopPropagation(); done(null); } }
      document.addEventListener('keydown', onEsc, true);
      cancel.addEventListener('click', () => done(null));
      scrim.addEventListener('mousedown', (e) => { if (e.target === scrim) done(null); });
      form.addEventListener('submit', (e) => {
        e.preventDefault();
        const out = {};
        for (const name of Object.keys(inputs)) {
          const { el, def } = inputs[name];
          const v = el.value.trim();
          if (def.required && !v) { err.textContent = `${def.label} is required.`; el.focus(); return; }
          out[name] = v;
        }
        done(Object.keys(out).length ? out : true);
      });
      const firstField = Object.keys(inputs).length ? inputs[Object.keys(inputs)[0]].el : ok;
      setTimeout(() => (cfg.focusConfirm ? ok : firstField).focus(), 0);
    });
  }

  function csvCell(v) {
    let s = v == null ? '' : String(v);
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;   // a spreadsheet must never run cell text as a formula
    return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  function downloadCsv(filename, rows) {
    const text = '﻿' + rows.map((r) => r.map(csvCell).join(',')).join('\r\n');
    const url = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url; a.download = filename;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* fall through to the legacy path */ }
    try {
      const ta = document.createElement('textarea');
      ta.value = text; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      const ok = document.execCommand('copy');
      ta.remove();
      return !!ok;
    } catch (e) { return false; }
  }

  // Page modules register cleanup (timers, object URLs) to run when the user
  // navigates away; productShellPageChanged() below triggers it.
  const leaveHandlers = {};
  function onPageLeave(page, fn) { (leaveHandlers[page] = leaveHandlers[page] || []).push(fn); }
  function pageLeft(page) {
    (leaveHandlers[page] || []).forEach((fn) => { try { fn(); } catch (e) { console.warn('[page leave]', e); } });
  }

  window.F2UI = { injectStyle, friendlyError, formatDetail, trapFocus, focusables, enhanceTabs, keepFocus, debounce, toast, dialog, csvCell, downloadCsv, copyText, onPageLeave, pageLeft, _last: null };
})();

function productShellPageChanged(page) {
  const meta = PRODUCT_PAGE_META[page] || ["Workspace", page || "Portal"];
  if (page === "platform-kg" && typeof _scopedAccount !== "undefined" && _scopedAccount) meta[1] = "Process Map";
  document.title = `${meta[1]} · QAVA`;
  if (window.F2UI) {
    if (window.F2UI._last && window.F2UI._last !== page) window.F2UI.pageLeft(window.F2UI._last);
    window.F2UI._last = page;
  }
}

// Topbar environment pill. It names the project's presentation environment if
// one is set, else its first registered environment profile (the instance name).
// With neither it says so ("not set") instead of inventing an environment: a
// made-up "UAT" would read as the place tests run when nothing is configured.
async function productShellSetEnvironment(name, projectId) {
  const pill = document.getElementById("product-environment-context");
  if (!pill) return;
  const label = pill.querySelector("span");
  if (!label) return;
  let clean = (name || "").trim();
  if (!clean && projectId) {
    try {
      const res = await _apiFetch(`/api/copilot/projects/${projectId}/environments`);
      if (res.ok) {
        const profiles = await res.json();
        clean = ((profiles[0] && profiles[0].name) || "").trim();
      }
    } catch (e) { /* fall through to "not set" */ }
  }
  if (clean) {
    label.textContent = `Environment · ${clean}`;
    pill.title = `Environment context: ${clean}`;
  } else {
    label.textContent = "Environment · not set";
    pill.title = "No environment is configured for this project yet";
  }
}

// Programmatic topbar selection: through the project-context contract when it
// is loaded, else the original direct .value write (never fires 'change').
function _productShellSelectProject(select, projectId, source) {
  if (window.QavaProjectContext) { window.QavaProjectContext.set(projectId, { source }); return; }
  select.value = projectId === null || projectId === undefined ? "" : String(projectId);
}

async function productShellInit(user) {
  productShellPageChanged(typeof _currentPage === "string" ? _currentPage : "testgen");
  const select = document.getElementById("product-project-context");
  if (!select || select.dataset.loaded === "1") return;
  try {
    const response = await _apiFetch("/api/copilot/projects");
    if (!response.ok) { productShellSetEnvironment(""); return; }
    const projects = await response.json();
    projects.forEach(project => {
      const option = document.createElement("option");
      option.value = String(project.id);
      option.textContent = project.name || `Project ${project.id}`;
      select.appendChild(option);
    });
    // Project Overview no longer shows a list page for a single-project
    // account (see pdInit) — its own "+ New Project" button disappears with
    // that page's chrome, so this topbar switcher is now the one place every
    // account (1 project or many) can start a second project.
    if (typeof _scopedAccount === "undefined" || !_scopedAccount) {
      const newProjectOption = document.createElement("option");
      newProjectOption.value = "__new__";
      newProjectOption.textContent = "+ New project…";
      select.appendChild(newProjectOption);
    }
    select.dataset.loaded = "1";
    // Shares the one project-list cache with portal.js's pdInit/pdOpenDetail
    // so a page reached before pdInit runs (e.g. clicking a nav item first)
    // still knows whether this is a single-project account.
    if (typeof _pdProjectsCache !== "undefined" && Array.isArray(_pdProjectsCache) && !_pdProjectsCache.length) {
      _pdProjectsCache = projects;
    }
    // A single-project account (every demo account, and most real customer
    // accounts early on) has nothing to pick — showing "All projects" here
    // reads as "you haven't selected your project yet" even though the rest
    // of the shell (Project Overview, Automation, Generate Tests, etc.) is
    // already scoped to it. Pre-select it so the topbar reflects that.
    // Setting .value programmatically does not fire 'change', so this never
    // triggers the navigation the listener below performs for a real user pick.
    // Writes go through window.QavaProjectContext (static/project-context.js,
    // the Stage A project-context contract — doc 07), which sets the same
    // .value without firing 'change', remembers it and notifies subscribers.
    if (projects.length === 1) {
      _productShellSelectProject(select, projects[0].id, "init");
    }
    // A real user pick: project-context.js has its own 'change' listener that
    // remembers + notifies; this one keeps the existing navigation side effects.
    select.addEventListener("change", () => {
      if (!select.value) return;
      if (select.value === "__new__") {
        navigateTo("projects");
        if (typeof pdManageProjects === "function") pdManageProjects();
        _productShellSelectProject(select, projects.length === 1 ? projects[0].id : null, "topbar");
        return;
      }
      navigateTo("projects");
      if (typeof pdOpenDetail === "function") pdOpenDetail(Number(select.value));
    });
    // Seed the environment pill before any project is opened: the list route
    // doesn't carry presentation fields, so fetch the first project's detail
    // (demo accounts have exactly one project, so this is their environment).
    if (projects.length) {
      const detail = await _apiFetch(`/api/copilot/projects/${projects[0].id}`);
      if (detail.ok) {
        const project = await detail.json();
        productShellSetEnvironment(project.presentation && project.presentation.environment, projects[0].id);
      }
    } else {
      productShellSetEnvironment("");
    }
  } catch (error) {
    console.warn("[product-shell] project context unavailable", error);
  }
  const topbar = document.getElementById("product-topbar");
  if (topbar && user && user.username) topbar.title = `Signed in as ${user.username}`;
}

function productCommandOpen() {
  const overlay = document.getElementById("product-command-overlay");
  const input = document.getElementById("product-command-input");
  if (!overlay || !input) return;
  _productCommandReturnFocus = document.activeElement;
  overlay.classList.remove("hidden");
  input.value = "";
  _productCommandActive = 0;
  // Combobox semantics: the input owns the list; arrow keys move the "active option".
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-label", "Go to a page or action");
  input.setAttribute("aria-expanded", "true");
  input.setAttribute("aria-controls", "product-command-results");
  input.setAttribute("aria-autocomplete", "list");
  const list = document.getElementById("product-command-results");
  if (list) list.setAttribute("role", "listbox");
  _productCommandRender("");
  setTimeout(() => input.focus(), 0);
}


function productCommandClose() {
  const overlay = document.getElementById("product-command-overlay");
  if (!overlay || overlay.classList.contains("hidden")) return;
  overlay.classList.add("hidden");
  const back = _productCommandReturnFocus;
  _productCommandReturnFocus = null;
  if (back && document.contains(back) && typeof back.focus === "function") back.focus();
}

function _productCommandRender(query) {
  const results = document.getElementById("product-command-results");
  if (!results) return;
  const input = document.getElementById("product-command-input");
  const visiblePages = new Set(Array.from(
    document.querySelectorAll(".nav-item[data-page]:not(.hidden):not([data-crv-off])"), el => el.dataset.page));
  // Every word typed must appear somewhere in the title or description.
  const words = String(query || "").trim().toLowerCase().split(/\s+/).filter(Boolean);
  _productCommandMatches = PRODUCT_COMMANDS.filter(command => {
    const hay = `${command[0]} ${command[1]}`.toLowerCase();
    return visiblePages.has(command[2]) && words.every(w => hay.includes(w));
  });
  _productCommandActive = Math.min(_productCommandActive, Math.max(0, _productCommandMatches.length - 1));
  results.replaceChildren();
  let status = document.getElementById("product-command-status");
  if (!status) {
    status = document.createElement("div");
    status.id = "product-command-status";
    status.setAttribute("role", "status");
    status.style.cssText = "position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap";
    results.parentNode.appendChild(status);
  }
  if (!_productCommandMatches.length) {
    const empty = document.createElement("div");
    empty.className = "product-command-empty";
    empty.textContent = "No matching page or action";
    results.appendChild(empty);
    status.textContent = "No matching page or action";
    input?.removeAttribute("aria-activedescendant");
    return;
  }
  status.textContent = `${_productCommandMatches.length} ${_productCommandMatches.length === 1 ? "result" : "results"}`;
  _productCommandMatches.forEach((command, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.id = `product-command-opt-${index}`;
    button.tabIndex = -1;                 // reached with the arrow keys from the input, not with Tab
    button.setAttribute("role", "option");
    button.setAttribute("aria-selected", index === _productCommandActive ? "true" : "false");
    button.className = `product-command-result${index === _productCommandActive ? " active" : ""}`;
    const text = document.createElement("span");
    const title = document.createElement("strong");
    title.textContent = command[0];
    const description = document.createElement("small");
    description.textContent = command[1];
    text.append(title, description);
    const arrow = document.createElement("b");
    arrow.textContent = "→";
    arrow.setAttribute("aria-hidden", "true");
    button.append(text, arrow);
    button.addEventListener("click", () => _productCommandRun(command));
    results.appendChild(button);
  });
  input?.setAttribute("aria-activedescendant", `product-command-opt-${_productCommandActive}`);
  results.querySelector(".active")?.scrollIntoView({ block: "nearest" });
}

function _productCommandRun(command) {
  productCommandClose();
  navigateTo(command[2]);
  if (command[3] && typeof window[command[3]] === "function") window[command[3]]();
}

document.addEventListener("DOMContentLoaded", () => {
  const input = document.getElementById("product-command-input");
  input?.addEventListener("input", event => { _productCommandActive = 0; _productCommandRender(event.target.value); });
  input?.addEventListener("keydown", event => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const delta = event.key === "ArrowDown" ? 1 : -1;
      _productCommandActive = (_productCommandActive + delta + _productCommandMatches.length) % Math.max(1, _productCommandMatches.length);
      _productCommandRender(input.value);
    } else if (event.key === "Enter" && _productCommandMatches[_productCommandActive]) {
      _productCommandRun(_productCommandMatches[_productCommandActive]);
    } else if (event.key === "Tab") {
      event.preventDefault();             // the palette is modal: Tab never leaves it
    }
  });
  document.addEventListener("keydown", event => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      productCommandOpen();
    } else if (event.key === "Escape") productCommandClose();
  });
});

