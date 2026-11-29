"use strict";
// Sections inside a page (2026-11-29): the tabs and views a page switches between without leaving it.
// For each one this module makes three things agree: the page, the navigation pane (the current
// section is listed under its page and marked) and the address (/app/<page>/<section>).
// Design: docs/architecture/navigation/10-workspace-navigation.md. The sitemap is generated from this
// registry and the live sidebar (qvSitemap), see docs/architecture/navigation/11-sitemap.md.
//
// Chrome only: it calls each page's own tab function and never reads or writes page data.

// slug is the address segment: full words, never abbreviated. Existing addresses keep their slug
// (the release coverage tabs were /app/automation/coverage before this module existed).
const QV_SECTIONS = {
  automation: {
    items: () => [
      { key: 'coverage', slug: 'coverage', label: 'Coverage' },
      { key: 'comparison', slug: 'comparison', label: 'Release comparison' },
      { key: 'impacted', slug: 'impacted', label: 'Failed and impacted tests' },
    ],
    current: () => _currentAutomationTab,
    open: (key) => automationTabSelect(key),
    ownsUrl: true,                       // portal.js already writes and replays this one
  },
  'config-studio': {
    items: () => CS_TABS.map(([key, label]) => ({ key, slug: key, label })),
    current: () => cs.tab,
    open: (key) => csTab(key),
  },
  'release-explorer': {
    items: () => {
      const slug = { overview: 'overview', changes: 'all-changes', optin: 'opt-in', ai: 'ai-and-agents', testing: 'testing', geo: 'geographic', tax: 'tax-and-compliance' };
      return RX_TABS.map(([key, label]) => ({ key, slug: slug[key] || key, label }));
    },
    current: () => rx.tab,
    open: (key) => rxSetTab(key),
  },
  'platform-kg': {
    items: () => {
      const slug = { test_case: 'test-cases', process: 'business-processes', requirement: 'requirements', module: 'modules',
        kb_entry: 'knowledge-base-entries', e2e_scenario: 'end-to-end-scenarios', release: 'releases', change: 'changes' };
      return Array.from(document.querySelectorAll('#kg-type-tabs .platform-type-tab')).map((b) => ({
        key: b.dataset.type, slug: slug[b.dataset.type] || b.dataset.type, label: b.textContent.trim() }));
    },
    current: () => { const b = document.querySelector('#kg-type-tabs .platform-type-tab.active'); return b ? b.dataset.type : null; },
    open: (key) => { const b = document.querySelector(`#kg-type-tabs .platform-type-tab[data-type="${key}"]`); if (b) b.click(); },
  },
};

function _qvSectionItems(page) {
  const def = QV_SECTIONS[page];
  if (!def) return [];
  try { return def.items() || []; } catch (e) { return []; }   // the page's script has not loaded yet
}
function _qvSectionCurrent(page) {
  try { return QV_SECTIONS[page].current(); } catch (e) { return null; }
}

/** The address segment of the section open on this page, or '' for a page without sections. */
function qvSectionSegment(page) {
  const def = QV_SECTIONS[page];
  if (!def || def.ownsUrl) return '';
  const cur = _qvSectionCurrent(page);
  const item = _qvSectionItems(page).find((i) => i.key === cur);
  return item ? item.slug : '';
}

/** Open the section an address names (after the page itself has initialised). */
function qvSectionApply(page, slug) {
  const def = QV_SECTIONS[page];
  if (!def || def.ownsUrl) return;
  const item = _qvSectionItems(page).find((i) => i.slug === slug);
  if (item && item.key !== _qvSectionCurrent(page)) def.open(item.key);
  qvRenderSections(page);
}

/** A section was chosen (by a person, or by the page itself): the address and the pane follow. */
function qvSectionChanged(page) {
  if (typeof _syncUrl === 'function') _syncUrl();
  qvRenderSections(page);
}

// ── pane ────────────────────────────────────────────────────────────────────

/** List the open page's sections under its entry in the pane; every other page is shown without. */
function qvRenderSections(page) {
  document.querySelectorAll('.sidebar .qv-sections').forEach((el) => el.remove());
  document.querySelectorAll('.sidebar .nav-item.has-sections').forEach((el) => {
    el.classList.remove('has-sections');
    if (el.getAttribute('aria-current') === 'true') el.setAttribute('aria-current', 'page');   // back to the current page
  });
  const items = _qvSectionItems(page);
  const entry = typeof _qvNavEl === 'function' ? _qvNavEl(page) : null;
  if (!entry || !items.length) return;
  const cur = _qvSectionCurrent(page);
  const list = document.createElement('div');
  list.className = 'qv-sections';
  list.setAttribute('role', 'group');
  list.setAttribute('aria-label', `${entry.textContent.trim().replace(/\s+/g, ' ')} sections`);
  items.forEach((item) => {
    const a = document.createElement('a');
    a.className = 'nav-item nav-subitem qv-section-item' + (item.key === cur ? ' active' : '');
    a.tabIndex = 0;
    a.setAttribute('role', 'link');
    if (item.key === cur) a.setAttribute('aria-current', 'page');
    a.textContent = item.label;
    a.addEventListener('click', () => { QV_SECTIONS[page].open(item.key); qvSectionChanged(page); });
    list.appendChild(a);
  });
  entry.after(list);
  entry.classList.add('has-sections');
  // One current location: the section. The page that holds it is marked as containing it.
  if (entry.getAttribute('aria-current') === 'page') entry.setAttribute('aria-current', 'true');
}

// Every way a page's own script can change its section reports it here.
function _qvWrapSectionSetters() {
  const wrap = (name, page) => {
    const original = window[name];
    if (typeof original !== 'function' || original._qvWrapped) return;
    const wrapped = function () {
      const out = original.apply(this, arguments);
      // The page decides first; the address and the pane follow what it now shows.
      if (typeof _currentPage !== 'undefined' && _currentPage === page) qvSectionChanged(page);
      return out;
    };
    wrapped._qvWrapped = true;
    window[name] = wrapped;
  };
  wrap('csTab', 'config-studio');
  wrap('rxSetTab', 'release-explorer');
  wrap('rxGo', 'release-explorer');
  wrap('kgTabSelect', 'platform-kg');
  wrap('automationTabSelect', 'automation');
}

// ── sitemap ─────────────────────────────────────────────────────────────────

/** The live page tree for the signed-in account: workspace, page, address, sections. Used to write
 *  docs/architecture/navigation/11-sitemap.md and to keep that file true (tests). */
function qvSitemap() {
  const rows = [];
  const pages = Array.from(document.querySelectorAll('.sidebar .nav-item[data-page]'))
    .filter((el) => !el.classList.contains('hidden') && !el.hasAttribute('data-crv-off'));
  pages.forEach((el) => {
    const page = el.dataset.page;
    const seg = typeof _pageToUrlSegment === 'function' ? _pageToUrlSegment(page) : page;
    let sections = _qvSectionItems(page).map((i) => ({ label: i.label, path: `/app/${seg}/${i.slug}` }));
    if (page === 'projects') {
      // The Dashboard's views are the project's tabs; its address carries the project id.
      sections = Array.from(document.querySelectorAll('#pd-tabbar .toggle-btn[data-pdtab]')).map((b) => ({
        label: b.textContent.trim(), path: `/app/${seg}/<project id>/${_projectTabToUrlSegment(b.dataset.pdtab)}` }));
    }
    if (page === 'automation-studio' && typeof ST_AREAS !== 'undefined') {
      // The Studio owns its sub-addresses and its own navigation; listed here so the sitemap is whole.
      sections = ST_AREAS.filter((a) => a[0] !== 'overview').map(([key, label]) => ({ label, path: `/app/${seg}/${key}` }));
    }
    rows.push({
      workspace: (typeof qvPageSection === 'function' && qvPageSection(page)) || 'projects',
      page,
      label: (typeof _qvSidebarLabel === 'function' && _qvSidebarLabel(page)) || el.textContent.trim().replace(/\s+/g, ' '),
      path: page === 'projects' ? `/app/${seg}` : `/app/${seg}`,
      sections,
    });
  });
  return rows;
}

(function qvSectionsBoot() {
  document.addEventListener('DOMContentLoaded', () => {
    _qvWrapSectionSetters();
  });
})();
