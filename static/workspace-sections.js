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

const _qvSlug = (label) => String(label).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

// Result views of a page (Analysis Detail, FDD result): they exist only once there is a result, so an
// address names one only then. A cold load of such an address has no result to show; it falls back to
// the page's start (or, for Analysis Detail, to Release Analysis) and the address is corrected.
Object.assign(QV_SECTIONS, {
  'impact-detail': {
    record: '<analysis id>',            // the analysis the page shows, in the address before the tab
    catalog: [['findings', 'Findings'], ['optin', 'Opt-in changes'], ['ai', 'AI capabilities'], ['regression', 'Regression areas'],
      ['actions', 'Actions'], ['changes', 'Redwood and deprecations'], ['gaps', 'Coverage gaps']],
    ready: () => typeof iad !== 'undefined' && !!iad.d,
    count: (key) => { try { const t = _iadTabs().find((x) => x.key === key); return t ? t.rows.length : null; } catch (e) { return null; } },   // the page's own tab counts
    current: () => iad.tab,
    open: (key) => { const b = document.querySelector(`.iad-tab[data-iad-tab="${key}"]`); if (b) b.click(); },
  },
  fdd: {
    catalog: [['preview', 'Preview'], ['testcases', 'Test cases'], ['rawjson', 'Raw JSON']],
    ready: () => typeof fddCurrentData !== 'undefined' && !!fddCurrentData,
    current: () => { const b = document.querySelector('.fdd-tab.active'); return b ? b.id.replace('fdd-tab-', '') : null; },
    open: (key) => fddSwitchTab(key),
  },
});

/** Every section the page can have, whether or not a result exists yet (the sitemap lists these). */
function _qvSectionCatalog(page) {
  const def = QV_SECTIONS[page];
  if (!def) return [];
  try {
    if (def.catalog) return def.catalog.map(([key, label]) => ({ key, label, slug: _qvSlug(label), count: def.count ? def.count(key) : null }));
    return def.items() || [];
  } catch (e) { return []; }   // the page's script has not loaded yet
}
function _qvSectionItems(page) {
  const def = QV_SECTIONS[page];
  if (!def) return [];
  try { if (def.ready && !def.ready()) return []; } catch (e) { return []; }
  return _qvSectionCatalog(page);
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

/** The section key an address segment names, or null. */
function qvSectionKeyForSlug(page, slug) {
  const item = _qvSectionCatalog(page).find((i) => i.slug === slug);
  return item ? item.key : null;
}

/** Open the section an address names (after the page itself has initialised). */
function qvSectionApply(page, slug) {
  const def = QV_SECTIONS[page];
  if (!def || def.ownsUrl) return;
  const item = _qvSectionItems(page).find((i) => i.slug === slug);
  if (item && item.key !== _qvSectionCurrent(page)) def.open(item.key);
  qvRenderSections(page);
}

/** A record open inside a page, named after the section in the address (a Release Explorer change). */
function qvRecordApply(page, id) {
  if (page !== 'release-explorer' || typeof rx === 'undefined') return;
  const ok = id && /^[A-Za-z0-9_-]{1,80}$/.test(id);
  if (ok && rx.openId !== id) rxOpen(id);
  else if (!ok && rx.openId) { _rxCloseDetail(); _rxRender(); }
}

/** A section was chosen (by a person, or by the page itself): the address and the pane follow. */
function qvSectionChanged(page) {
  const replace = !!window._qvReplaceNext;
  if (typeof _syncUrl === 'function') _syncUrl(replace ? { replace: true } : undefined);
  qvRenderSections(page);
}

// ── pane ────────────────────────────────────────────────────────────────────

/** List the open page's sections under its entry in the pane; every other page is shown without. */
function qvRenderSections(page) {
  // Rebuilding the list removes the link that has keyboard focus: remember which, and give it back.
  const focused = document.activeElement && document.activeElement.closest && document.activeElement.closest('.qv-sections') ? document.activeElement.dataset.key : null;
  _qvRenderSectionsInner(page);
  if (focused) {
    const again = Array.from(document.querySelectorAll('.qv-sections .qv-section-item')).find((a) => a.dataset.key === focused);
    if (again) again.focus({ preventScroll: true });
  }
}
function _qvRenderSectionsInner(page) {
  document.querySelectorAll('.sidebar .qv-sections').forEach((el) => el.remove());
  document.querySelectorAll('.sidebar .nav-item.has-sections').forEach((el) => {
    el.classList.remove('has-sections');
    if (el.getAttribute('aria-current') === 'true') el.setAttribute('aria-current', 'page');   // back to the current page
  });
  // A record opened from a page that has views (an execution opened from Automation) keeps its parent's
  // views in the pane, so the menu does not vanish when you open it; choosing one goes back to the parent.
  // The regression suite review belongs to the analysis it was opened from: it keeps that analysis' views.
  const viewsParent = page === 'regression-suite-review' && _qvSectionItems('impact-detail').length ? 'impact-detail' : null;
  const parent = viewsParent || QV_PAGE_PARENT[page];
  const own = _qvSectionItems(page);
  const viaParent = !own.length && parent && QV_SECTIONS[parent] ? parent : null;
  const owner = viaParent || page;
  const items = viaParent ? _qvSectionItems(parent) : own;
  // A page opened from another (Analysis Detail) keeps its sections under the entry it belongs to.
  const entry = typeof _qvNavEl === 'function' ? (_qvNavEl(page) || _qvNavEl(parent) || _qvNavEl(QV_PAGE_PARENT[page])) : null;
  if (!entry || !items.length || (typeof _qvEntryVisible === 'function' && !_qvEntryVisible(entry))) return;
  const cur = viaParent ? null : _qvSectionCurrent(page);
  const list = document.createElement('div');
  list.className = 'qv-sections';
  list.setAttribute('role', 'group');
  list.setAttribute('aria-label', `${entry.textContent.trim().replace(/\s+/g, ' ')} sections`);
  items.forEach((item) => {
    const a = document.createElement('a');
    a.className = 'nav-item nav-subitem qv-section-item' + (item.key === cur ? ' active' : '');
    a.tabIndex = 0;
    a.dataset.key = item.key;
    a.setAttribute('role', 'link');
    if (item.key === cur) a.setAttribute('aria-current', 'page');
    a.textContent = item.label;
    if (item.count != null) { const n = document.createElement('span'); n.className = 'qv-count'; n.textContent = item.count; a.appendChild(n); }
    a.addEventListener('click', () => {
      if (viaParent) {
        // Back to the parent page, then to the chosen view.
        if (typeof navigateTo === 'function') navigateTo(parent);
        QV_SECTIONS[parent].open(item.key);
        qvSectionChanged(parent);
        return;
      }
      QV_SECTIONS[owner].open(item.key); qvSectionChanged(page);
    });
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
  wrap('fddSwitchTab', 'fdd');
  // The sections of Analysis Detail exist once the analysis is drawn: list them and write the tab into the
  // address in place (the entry for this analysis was already added when it was opened).
  const drawn = window._iadRender;
  if (typeof drawn === 'function' && !drawn._qvWrapped) {
    window._iadRender = function qvIadRender() {
      const out = drawn.apply(this, arguments);
      if (typeof _currentPage !== 'undefined' && _currentPage === 'impact-detail') {
        qvRenderSections('impact-detail');
        if (typeof _syncUrl === 'function') _syncUrl({ replace: true });
      }
      return out;
    };
    window._iadRender._qvWrapped = true;
  }
  // Analysis Detail's tabs are changed by a delegated click handler; follow it once it has run.
  document.addEventListener('click', (e) => {
    if (e.target.closest && e.target.closest('[data-iad-tab]') && typeof _currentPage !== 'undefined' && _currentPage === 'impact-detail') {
      setTimeout(() => qvSectionChanged('impact-detail'), 0);
    }
  });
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
    let sections = _qvSectionCatalog(page).map((i) => ({ label: i.label, path: `/app/${seg}/${i.slug}` }));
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
  // Pages opened from another page: no sidebar entry, but their sections and addresses are part of the map.
  Object.keys(QV_SECTIONS).forEach((page) => {
    if (rows.some((r) => r.page === page) || !QV_PAGE_PARENT[page]) return;
    const seg = typeof _pageToUrlSegment === 'function' ? _pageToUrlSegment(page) : page;
    const parent = (typeof _qvSidebarLabel === 'function' && _qvSidebarLabel(QV_PAGE_PARENT[page])) || QV_PAGE_PARENT[page];
    const names = { 'impact-detail': 'Analysis Detail' };
    rows.push({
      workspace: qvPageSection(page) || 'projects', page, label: `${names[page] || page} (opened from ${parent})`,
      path: `/app/${seg}${QV_SECTIONS[page].record ? '/' + QV_SECTIONS[page].record : ''}`,
      sections: _qvSectionCatalog(page).map((i) => ({ label: i.label, path: `/app/${seg}${QV_SECTIONS[page].record ? '/' + QV_SECTIONS[page].record : ''}/${i.slug}` })),
    });
  });
  return rows;
}

(function qvSectionsBoot() {
  document.addEventListener('DOMContentLoaded', () => {
    _qvWrapSectionSetters();
  });
})();
