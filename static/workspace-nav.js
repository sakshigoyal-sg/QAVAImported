"use strict";
// Workspace navigation (2026-11-29): the sidebar's top-level workspaces, the
// release scope of Release Validation, the shared page breadcrumb and the
// "Back to <parent>" link. Design and route table:
// docs/architecture/navigation/10-workspace-navigation.md.
//
// Chrome only. It never grants access: a page or card is shown only when its
// sidebar entry is visible to this account (feature scope, privileged role,
// feature flags), and every route still checks permissions on the server.
//
// The portal router (portal.js) stays the one place that writes the address.
// This module only answers questions it asks: which workspace a page belongs
// to, whether the open page is in a release, and what to render around it.

// ── workspace model ─────────────────────────────────────────────────────────

// Section of every page. Pages not listed (testgen landing etc.) fall back to
// their sidebar group; 'projects' is a top-level entry of its own.
const QV_PAGE_SECTION = {
  projects: 'projects', 'release-cycle': 'projects',
  'release-validation': 'release-validation', impact: 'release-validation', 'impact-detail': 'release-validation',
  'regression-suite-review': 'release-validation', 'feature-adoption': 'release-validation',
  'release-explorer': 'release-validation', automation: 'release-validation', 'automation-run-detail': 'release-validation',
  'platform-intel': 'release-validation', 'taxonomy-coverage': 'release-validation',
  implementation: 'implementation', fdd: 'implementation', 'config-studio': 'implementation', 'config-review': 'implementation',
  config: 'release-validation', 'config-results': 'release-validation', testgen: 'implementation', 'test-chat': 'implementation',
  video: 'implementation', nextgen: 'implementation', est: 'implementation', 'automation-pricing': 'implementation',
  'automation-studio': 'automation', 'flow-builder': 'automation',
  copilot: 'knowledge', 'copilot-admin': 'knowledge', kb: 'knowledge', 'platform-kg': 'knowledge',
  'platform-settings': 'administration', 'fusion-setup': 'administration', 'platform-dash': 'administration',
  'platform-review': 'administration', 'platform-mesh': 'administration', history: 'administration',
};
const QV_SECTION_LABEL = {
  'release-validation': 'Release Validation', implementation: 'Implementation', automation: 'Automation',
  knowledge: 'Knowledge', administration: 'Administration',
};
// The page a workspace crumb opens. Knowledge and Administration are plain
// groups: they have no landing page, so their crumb is text.
const QV_SECTION_LANDING = { 'release-validation': 'release-validation', implementation: 'implementation', automation: 'automation-studio' };

// Pages that work inside one Oracle release when one is open.
const QV_RELEASE_PAGES = new Set(['impact', 'impact-detail', 'regression-suite-review', 'feature-adoption',
  'release-explorer', 'automation', 'automation-run-detail']);
// Release Explorer only carries 26D data today (release-explorer.js RX_RELEASE).
const QV_RELEASE_EXPLORER_RELEASES = new Set(['26D']);

// Logical parent of a page inside its workspace (breadcrumb and back link).
// A child page that is not in the sidebar keeps its parent highlighted.
const QV_PAGE_PARENT = {
  'impact-detail': 'impact', 'regression-suite-review': 'impact', 'automation-run-detail': 'automation',
  config: 'impact', 'config-results': 'config', 'release-cycle': 'projects',
};
// Labels used inside the workspaces where they differ from the page title
// (the page keeps its own heading). 'automation' is the release's automation
// view; its full title is "Release coverage and comparison".
const QV_NAV_LABEL = { automation: 'Automation', 'automation-run-detail': 'Execution Evidence', 'release-validation': 'Releases', implementation: 'Overview' };
// Pages with their own back button: no second back control is rendered.
const QV_PAGES_WITH_OWN_BACK = new Set(['impact-detail', 'regression-suite-review', 'automation-run-detail', 'release-cycle']);

const QV_RELEASE_RE = /^[0-9]{2}[A-D]$/;
const QV_RELEASE_STORE = 'qava.releaseScope';

let _qvRelease = null;           // open release ('26D') or null
let _qvReleaseList = null;       // codes from /api/releases, newest first
let _qvExpandedSection = null;   // section the user opened by hand (besides the active one)

function qvValidRelease(code) {
  const c = String(code || '').trim().toUpperCase();
  return QV_RELEASE_RE.test(c) ? c : null;
}
function qvRelease() { return _qvRelease; }
function qvPageSection(page) { return QV_PAGE_SECTION[page] || null; }
function qvIsReleasePage(page) { return QV_RELEASE_PAGES.has(page); }
function qvPageInRelease(page) { return !!_qvRelease && QV_RELEASE_PAGES.has(page); }

function qvLabel(page) {
  if (QV_NAV_LABEL[page]) return QV_NAV_LABEL[page];
  // The sidebar is the one source of names: a crumb, back link or card says what the entry says.
  const side = _qvSidebarLabel(page);
  if (side) return side;
  const meta = (typeof PRODUCT_PAGE_META !== 'undefined' && PRODUCT_PAGE_META[page]) || null;
  return meta ? meta[1] : '';
}
function qvPageLabel(page) {
  // The automation page keeps its full name outside a release.
  if (page === 'automation' && !_qvRelease) return 'Release coverage and comparison';
  return qvLabel(page);
}
// Human release name from the release options the Impact Analysis form already
// carries ("26D — November 2026 (current)"), so there is one list of names.
function qvReleaseName(code) {
  const opt = document.querySelector(`#ia-oracle-release option[value="${CSS.escape(code || '')}"]`);
  if (!opt) return code || '';
  const m = /—\s*([A-Za-z]+ \d{4})/.exec(opt.textContent || '');
  return m ? `${code} · ${m[1]}` : code;
}

function _qvNavEl(page) { return document.querySelector(`.nav-item[data-page="${page}"]`); }
// Visible to this account: present and not hidden by feature scope / role.
function qvPageAllowed(page) {
  const el = _qvNavEl(page);
  return !!el && !el.classList.contains('hidden') && !el.hasAttribute('data-crv-off');
}

// ── release scope ───────────────────────────────────────────────────────────

/** Set (or clear) the open release. Remembered for this browser tab only, so a
 *  sidebar click into a release page keeps it; the URL is what restores it. */
function qvSetRelease(code) {
  // A single-project client account has no release workspace: its pages always show everything.
  _qvRelease = _qvScopedAccount() ? null : qvValidRelease(code);
  try {
    if (_qvRelease) sessionStorage.setItem(QV_RELEASE_STORE, _qvRelease);
    else sessionStorage.removeItem(QV_RELEASE_STORE);
  } catch (e) { /* storage unavailable: the URL still carries the release */ }
  _qvApplyReleaseToSidebar();
  return _qvRelease;
}
/** Sign-out: nothing of the last account's navigation (release scope, opened group, last page) carries over. */
function qvResetNavState() {
  _qvRelease = null;
  _qvExpandedSection = null;
  _qvLastPage = null;
  try { sessionStorage.removeItem(QV_RELEASE_STORE); } catch (e) { /* storage unavailable */ }
  window._pdCurrentProjectId = null;
}
function _qvRestoreRelease() {
  try { _qvRelease = qvValidRelease(sessionStorage.getItem(QV_RELEASE_STORE)); } catch (e) { _qvRelease = null; }
}

async function qvLoadReleases() {
  if (_qvReleaseList) return _qvReleaseList;
  let list = [];
  try {
    const res = await _apiFetch('/api/releases');
    if (res.ok) list = ((await res.json()).releases || []).map(qvValidRelease).filter(Boolean);
  } catch (e) { /* fall back to the release names the analysis form knows */ }
  if (!list.length) {
    list = Array.from(document.querySelectorAll('#ia-oracle-release option')).map((o) => qvValidRelease(o.value)).filter(Boolean).slice(0, 3);
  }
  _qvReleaseList = list;
  return list;
}

/** Open a release (from the release list or the sidebar) and go to `page`
 *  inside it; the release home when no page is given. */
function qvOpenRelease(code, page) {
  qvSetRelease(code);
  const target = page || 'release-validation';
  if (_currentPage === target) {
    // Same page, new scope: re-render in place and record the new address.
    qvNavUpdate(target);
    if (target === 'release-validation') qvRenderReleaseLanding();
    if (target === 'automation' && typeof automationInit === 'function') automationInit();  // rebuild for the new release
    _syncUrl();
    return;
  }
  _pageCrumbGo(target);
}
/** Leave the release and show the release list. */
function qvChangeRelease() {
  qvSetRelease(null);
  if (_currentPage === 'release-validation') { qvNavUpdate('release-validation'); qvRenderReleaseLanding(); _syncUrl(); return; }
  _pageCrumbGo('release-validation');
}

// Hand the open release to the page that is about to show. Pages read their
// release from their own controls, so the scope is passed explicitly here.
function _qvApplyReleaseToPage(page) {
  const rel = _qvRelease;
  if (!rel) return;
  if (page === 'impact') {
    const sel = document.getElementById('ia-oracle-release');
    if (sel && Array.from(sel.options).some((o) => o.value === rel)) sel.value = rel;
  }
  // 'automation' builds its data for the open release itself (automationInit).
}

// ── address bar ─────────────────────────────────────────────────────────────

/** Path for the open page when it lives in a release (or is the release
 *  workspace itself); null when portal.js should build the plain path. */
function qvBuildPath(page, tail) {
  if (page === 'release-validation') return '/app/release-validation' + (_qvRelease ? '/' + _qvRelease : '');
  if (page === 'implementation') return '/app/implementation';
  if (!qvPageInRelease(page)) return null;
  return '/app/release-validation/' + _qvRelease + '/' + tail;
}
/** /app/release-validation[/<release>[/<page>/...]] -> route, else null. */
function qvParsePath(parts) {
  if (parts[0] === 'implementation') return { page: 'implementation', rest: [] };
  if (parts[0] !== 'release-validation') return null;
  const rel = qvValidRelease(parts[1]);
  if (!rel) return { page: 'release-validation', rest: [], release: null, replaced: parts.length > 1 };
  if (!parts[2]) return { page: 'release-validation', rest: [], release: rel };
  const page = _urlSegmentToPage(parts[2]);
  // Only release pages live under a release; anything else is corrected to the release home.
  if (!QV_RELEASE_PAGES.has(page)) return { page: 'release-validation', rest: [], release: rel, replaced: true };
  return { page, rest: parts.slice(3), release: rel };
}

// ── sidebar ─────────────────────────────────────────────────────────────────

function _qvSections() { return Array.from(document.querySelectorAll('.sidebar .nav-section')); }

function _qvSetExpanded(sectionEl, open) {
  const btn = sectionEl.querySelector('.nav-section-toggle');
  sectionEl.classList.toggle('is-open', open);
  if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
}

/** Header click: open or close a workspace group without navigating. */
function qvToggleSection(id) {
  if (document.querySelector('.sidebar.nav-flat')) return;   // client accounts: groups are always open
  const sec = document.querySelector(`.sidebar .nav-section[data-section="${id}"]`);
  if (!sec) return;
  const open = !sec.classList.contains('is-open');
  _qvExpandedSection = open ? id : null;
  _qvSections().forEach((s) => {
    const isActive = s.classList.contains('is-active-section');
    _qvSetExpanded(s, s === sec ? open : isActive);
  });
}

function _qvApplyReleaseToSidebar() {
  const sec = document.querySelector('.sidebar .nav-section[data-section="release-validation"]');
  if (!sec) return;
  sec.dataset.hasRelease = _qvRelease ? '1' : '0';
  const chip = document.getElementById('qv-nav-release');
  if (chip) {
    const name = chip.querySelector('.nav-release-name');
    if (name) name.textContent = _qvRelease ? qvReleaseName(_qvRelease) : '';
    chip.setAttribute('aria-label', _qvRelease ? `Release ${_qvRelease} home` : 'Release home');
  }
  const rx = _qvNavEl('release-explorer');
  if (rx) rx.classList.toggle('qv-off-release', !!_qvRelease && !QV_RELEASE_EXPLORER_RELEASES.has(_qvRelease));
}

// Studio deep links in the Automation group follow the visibility of the
// Automation Studio entry itself (feature scope, scoped demo accounts).
function _qvSyncStudioLinks() {
  const allowed = qvPageAllowed('automation-studio');
  document.querySelectorAll('.sidebar .nav-subitem[data-studio-area]').forEach((el) => el.classList.toggle('hidden', !allowed));
}

// Hide a workspace group whose entries are all hidden for this account.
function qvSyncSections() {
  if (_qvScopedAccount() && _qvRelease) qvSetRelease(null);
  _qvSyncStudioLinks();
  _qvSections().forEach((sec) => {
    const any = Array.from(sec.querySelectorAll('.nav-item')).some((el) => !el.classList.contains('hidden') && !el.hasAttribute('data-crv-off'));
    sec.classList.toggle('hidden', !any);
  });
  if (typeof qvRailUpdate === 'function') qvRailUpdate();   // the rail shows only the workspaces this account has
}

/** Called by _doNavigate for every page change. */
let _qvLastPage = null;
function qvNavUpdate(page) {
  const section = qvPageSection(page);
  // A different page opens at its top, so its heading, breadcrumb and Back control are in view.
  if (_qvLastPage && _qvLastPage !== page) {
    window.scrollTo(0, 0);
    const main = document.getElementById('main-content');
    if (main) main.scrollTop = 0;
  }
  _qvLastPage = page;
  _qvApplyReleaseToSidebar();
  _qvSections().forEach((s) => {
    const active = s.dataset.section === section;
    s.classList.toggle('is-active-section', active);
    const btn = s.querySelector('.nav-section-toggle');
    if (btn) { if (active) btn.setAttribute('aria-current', 'true'); else btn.removeAttribute('aria-current'); }
    _qvSetExpanded(s, active || s.dataset.section === _qvExpandedSection);
  });
  if (section && section !== _qvExpandedSection) _qvExpandedSection = null;
  // Release home: the release chip is the current location, not "Releases".
  const chip = document.getElementById('qv-nav-release');
  const onReleaseHome = page === 'release-validation' && !!_qvRelease;
  if (chip) {
    chip.classList.toggle('active', onReleaseHome);
    if (onReleaseHome) chip.setAttribute('aria-current', 'page'); else chip.removeAttribute('aria-current');
  }
  if (onReleaseHome) {
    const list = _qvNavEl('release-validation');
    if (list) { list.classList.remove('active'); list.removeAttribute('aria-current'); }
  }
  _qvApplyReleaseToPage(page);
  qvRenderChrome(page);
  if (typeof qvRenderSections === 'function') qvRenderSections(page);
  if (typeof qvRailUpdate === 'function') qvRailUpdate(section);
}

// ── breadcrumb and back link ────────────────────────────────────────────────

function _qvProjectName() {
  const sel = document.getElementById('product-project-context');
  const id = (window.QavaProjectContext && typeof QavaProjectContext.get === 'function') ? QavaProjectContext.get() : null;
  if (!sel || !id) return '';
  const opt = Array.from(sel.options).find((o) => o.value === String(id));
  return opt ? opt.textContent : '';
}

function _qvGo(page) { return `_pageCrumbGo(${jsArg(page)});return false`; }

/** Segments for the open page: workspace → release or project → parent → page. */
// A single-project client account (demo1, demo2) has a flat sidebar with no workspace
// headers, so its trail is: the project overview, then the page under the name its
// own sidebar shows. The workspace names would point at groups it cannot see.
function _qvScopedAccount() { return typeof _scopedAccount !== 'undefined' && !!_scopedAccount; }
function _qvSidebarLabel(page) {
  const el = _qvNavEl(page);
  if (!el) return '';
  const own = Array.from(el.childNodes).filter((n) => n.nodeType === 3).map((n) => n.textContent).join(' ');
  return own.replace(/\s+/g, ' ').trim();
}
function _qvScopedCrumbs(page) {
  if (page === 'projects') return [];
  const segs = [];
  const project = _qvProjectName();
  if (project && qvPageAllowed('projects')) segs.push({ label: project, onclick: _qvGo('projects') });
  const parent = QV_PAGE_PARENT[page];
  if (parent && qvPageLabel(parent)) segs.push({ label: _qvSidebarLabel(parent) || qvPageLabel(parent), onclick: _qvGo(parent) });
  segs.push({ label: _qvSidebarLabel(page) || qvPageLabel(page) });
  return segs;
}

function qvCrumbSegments(page) {
  if (_qvScopedAccount()) return _qvScopedCrumbs(page);
  const section = qvPageSection(page);
  const segs = [];
  const label = qvPageLabel(page);
  if (!label && page !== 'release-validation') return segs;
  const gated = (p) => !qvPageAllowed(p);
  const seg = (lbl, p) => (gated(p)
    ? { label: lbl, disabled: true, disabledReason: (typeof _ASSURANCE_JOURNEY_GATED_REASON !== 'undefined' ? _ASSURANCE_JOURNEY_GATED_REASON : 'Not available for this account') }
    : { label: lbl, onclick: _qvGo(p) });

  if (section === 'projects') {
    if (page === 'projects') return segs;
    segs.push(seg(qvLabel('projects'), 'projects'));
  } else if (section && QV_SECTION_LABEL[section]) {
    const landing = QV_SECTION_LANDING[section];
    if (page === landing && !(page === 'release-validation' && _qvRelease)) {
      segs.push({ label: QV_SECTION_LABEL[section] });
      return segs;
    }
    segs.push(landing && qvPageAllowed(landing) ? { label: QV_SECTION_LABEL[section], onclick: page === 'release-validation' ? 'qvChangeRelease();return false' : _qvGo(landing) } : { label: QV_SECTION_LABEL[section] });
    if (section === 'release-validation' && (qvPageInRelease(page) || page === 'release-validation') && _qvRelease) {
      if (page === 'release-validation') { segs.push({ label: _qvRelease }); return segs; }
      segs.push({ label: _qvRelease, onclick: `qvOpenRelease(${jsArg(_qvRelease)});return false` });
    }
    if (section === 'implementation') {
      const project = _qvProjectName();
      if (project) segs.push({ label: project, onclick: _qvGo('implementation') });
    }
  }
  const parent = QV_PAGE_PARENT[page];
  if (parent && qvPageLabel(parent)) segs.push(seg(qvPageLabel(parent), parent));
  segs.push({ label });
  return segs;
}

/** The logical parent: { label, run } or null. */
function qvParentTarget(page) {
  const section = qvPageSection(page);
  const parent = QV_PAGE_PARENT[page];
  if (parent) {
    const where = parent === 'automation' && _qvRelease ? `Automation · ${_qvRelease}` : qvPageLabel(parent);
    const name = _qvScopedAccount() ? (_qvSidebarLabel(parent) || where) : where;
    return { label: `Back to ${name}`, js: _qvGo(parent), allowed: qvPageAllowed(parent) };
  }
  if (_qvScopedAccount()) return null;   // flat sidebar: no workspace to go back to
  if (section === 'release-validation') {
    if (qvPageInRelease(page)) return { label: `Back to ${_qvRelease}`, js: `qvOpenRelease(${jsArg(_qvRelease)});return false`, allowed: true };
    if (page === 'release-validation') return _qvRelease ? { label: 'Back to all releases', js: 'qvChangeRelease();return false', allowed: true } : null;
    return { label: 'Back to Release Validation', js: _qvGo('release-validation'), allowed: qvPageAllowed('release-validation') };
  }
  if (section === 'implementation' && page !== 'implementation') {
    return { label: 'Back to Implementation', js: _qvGo('implementation'), allowed: qvPageAllowed('implementation') };
  }
  return null;
}

function qvRenderChrome(page) {
  const mount = document.getElementById('qv-page-crumbs');
  if (!mount) return;
  if (page === 'impact-detail' || page === 'automation-studio' || !window.QavaUI || !QavaUI.renderBreadcrumb) { mount.innerHTML = ''; return; }
  const crumbs = QavaUI.renderBreadcrumb(qvCrumbSegments(page), { id: 'qv-page-crumbs-nav', ariaLabel: 'Breadcrumb' });
  const target = QV_PAGES_WITH_OWN_BACK.has(page) ? null : qvParentTarget(page);
  const back = target && target.allowed
    ? `<a href="#" class="qv-parent-link" id="qv-parent-link" onclick="${target.js.replace(/"/g, '&quot;')}">&larr; ${escapeHtml(target.label)}</a>` : '';
  mount.innerHTML = back + crumbs;
  mount.classList.toggle('has-parent-link', !!back);
  // One back control: the history-based Back bar steps aside for the parent link.
  const bar = document.getElementById('pd-global-back-bar');
  if (bar && back) bar.classList.add('hidden');
  // Child pages that own a back button name their real parent.
  if (page === 'automation-run-detail') {
    const btn = document.getElementById('ard-page-back-btn');
    if (btn) btn.textContent = `← Back to ${_qvScopedAccount() ? (_qvSidebarLabel('automation') || 'Automation') : (_qvRelease ? `Automation · ${_qvRelease}` : 'Release coverage and comparison')}`;
  }
}

// ── landing pages ───────────────────────────────────────────────────────────

function _qvCard(page, desc, extra) {
  if (!qvPageAllowed(page)) return '';
  const title = extra && extra.title ? extra.title : qvPageLabel(page);
  const js = extra && extra.js ? extra.js : _qvGo(page);
  return `<button type="button" class="qv-ws-card" onclick="${js.replace(/"/g, '&quot;')}"><strong>${escapeHtml(title)}</strong><span>${escapeHtml(desc)}</span></button>`;
}

const QV_RELEASE_CARDS = [
  ['impact', 'Assess what this release changes in your modules, then review the regression suite it proposes.'],
  ['feature-adoption', 'Decide which new features to adopt, with effort and the tests they need.'],
  ['release-explorer', 'Browse every Oracle change in this release by pillar and module.'],
  ['automation', 'Coverage, execution evidence and results for this release.'],
];
const QV_ACROSS_CARDS = [
  ['platform-intel', 'Compare Oracle releases and review material change.'],
  ['taxonomy-coverage', 'Where release changes land in your business processes, and what protects them.'],
];
const QV_IMPLEMENTATION_CARDS = [
  ['fdd', 'Create functional design documents from your source material.'],
  ['config-studio', 'From design documents to a verified Fusion configuration change.'],
  ['config-review', 'Compare business-unit configuration with a reference and approved exceptions.'],
  ['testgen', 'Implementation-ready test cases from your documents.'],
  ['test-chat', 'Discover and compose business scenarios in conversation.'],
  ['video', 'Turn a recorded walkthrough into test steps.'],
  ['est', 'Estimate testing effort for the scope.'],
  ['automation-pricing', 'Estimate the cost of automating the scope.'],
];

async function qvRenderReleaseLanding() {
  const body = document.getElementById('qv-release-landing');
  const title = document.getElementById('qv-release-title');
  const sub = document.getElementById('qv-release-subtitle');
  if (!body) return;
  if (_qvRelease) {
    if (title) title.textContent = `Release ${qvReleaseName(_qvRelease)}`;
    if (sub) sub.textContent = 'Work through this Oracle release: impact, adoption, the changes themselves and automation results.';
    const cards = QV_RELEASE_CARDS
      .filter(([p]) => p !== 'release-explorer' || QV_RELEASE_EXPLORER_RELEASES.has(_qvRelease))
      .map(([p, d]) => _qvCard(p, d, { js: `qvOpenRelease(${jsArg(_qvRelease)}, ${jsArg(p)});return false` })).join('');
    body.innerHTML = `
      <div class="qv-ws-actions"><button type="button" class="btn-outline" onclick="qvChangeRelease()">Change release</button></div>
      <div class="qv-ws-grid">${cards || '<p class="qv-ws-empty">No release pages are available for this account.</p>'}</div>`;
    return;
  }
  if (title) title.textContent = 'Release Validation';
  if (sub) sub.textContent = 'Choose the Oracle release you are validating. Its impact analysis, adoption and automation pages open inside it.';
  body.innerHTML = '<p class="qv-ws-empty">Loading releases…</p>';
  const releases = await qvLoadReleases();
  if (_qvRelease || _currentPage !== 'release-validation') return;   // the user moved on
  const rels = releases.map((r) => `<button type="button" class="qv-ws-card qv-ws-release" onclick="qvOpenRelease(${jsArg(r).replace(/"/g, '&quot;')})"><strong>${escapeHtml(qvReleaseName(r))}</strong><span>Open release ${escapeHtml(r)}</span></button>`).join('');
  const across = QV_ACROSS_CARDS.map(([p, d]) => _qvCard(p, d)).join('');
  body.innerHTML = `
    <h2 class="qv-ws-heading">Oracle releases</h2>
    <div class="qv-ws-grid">${rels || '<p class="qv-ws-empty">No release catalogue is available yet.</p>'}</div>
    ${across ? `<h2 class="qv-ws-heading">Across releases</h2><div class="qv-ws-grid">${across}</div>` : ''}`;
}

function qvRenderImplementationLanding() {
  const body = document.getElementById('qv-implementation-landing');
  const sub = document.getElementById('qv-implementation-subtitle');
  if (!body) return;
  const project = _qvProjectName();
  if (sub) sub.textContent = project
    ? `Design, configuration and test preparation for ${project}. Change the project in the bar above.`
    : 'Design, configuration and test preparation. Pick a project in the bar above to work in its context.';
  const cards = QV_IMPLEMENTATION_CARDS.map(([p, d]) => _qvCard(p, d)).join('');
  body.innerHTML = `<div class="qv-ws-grid">${cards || '<p class="qv-ws-empty">No implementation pages are available for this account.</p>'}</div>`;
}

function qvReleaseValidationInit() { qvRenderReleaseLanding(); }
function qvImplementationInit() { qvRenderImplementationLanding(); }

// Open a Studio area from the sidebar's Automation group.
function qvOpenStudioArea(area) {
  if (typeof stOpen === 'function') return stOpen(area);
  navigateTo('automation-studio');
  if (typeof stInit === 'function') stInit();
}

// ── wiring ──────────────────────────────────────────────────────────────────

(function qvBoot() {
  _qvRestoreRelease();
  // Feature Adoption picks its own default release; inside a release, load that one.
  const faInitOrig = window.faInit;
  if (typeof faInitOrig === 'function') {
    window.faInit = async function () {
      const r = await faInitOrig.apply(this, arguments);
      if (_qvRelease && _currentPage === 'feature-adoption' && typeof fa !== 'undefined' && fa.release !== _qvRelease && typeof faSetRelease === 'function') {
        await faSetRelease(_qvRelease);
      }
      return r;
    };
  }
  document.addEventListener('DOMContentLoaded', () => {
    _qvApplyReleaseToSidebar();
    // Sidebar entries are anchors without href (onclick navigation). Make every
    // entry reachable and operable from the keyboard.
    document.querySelectorAll('.sidebar .nav-item').forEach((el) => {
      if (!el.hasAttribute('href') && !el.hasAttribute('tabindex')) el.setAttribute('tabindex', '0');
      if (!el.hasAttribute('role')) el.setAttribute('role', 'link');
    });
    document.querySelector('.sidebar')?.addEventListener('keydown', (e) => {
      if (e.target.closest && e.target.closest('.qv-group-toggle')) return;   // it handles its own keys
      const el = e.target.closest && e.target.closest('.nav-item');
      if (!el || (e.key !== 'Enter' && e.key !== ' ')) return;
      e.preventDefault();
      el.click();
    });
    // Project switch: the Implementation crumb and landing name the project.
    document.addEventListener('qava:project-change', () => {
      if (typeof _currentPage === 'undefined') return;
      if (qvPageSection(_currentPage) === 'implementation' || _qvScopedAccount()) qvRenderChrome(_currentPage);
      if (_currentPage === 'implementation') qvRenderImplementationLanding();
    });
  });
})();
