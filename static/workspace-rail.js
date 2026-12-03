"use strict";
// Two-level navigation shell (2026-11-29): a narrow ICON RAIL of workspaces (always there) and a
// PANE beside it that lists only the open workspace's pages and sub-menus, which the user can hide
// to give the page the full width. Design: docs/architecture/navigation/10-workspace-navigation.md.
//
// Chrome only, built on the existing sidebar markup: every .nav-item keeps its data-page, so
// feature scope, permissions, the command palette and routing are untouched. The rail never shows a
// workspace whose entries are all hidden for the account. Below 820px the old drawer is used and
// none of this applies (style.css).

const QV_PANE_STORE = 'qava.navPane';
const QV_RAIL_ORDER = ['projects', 'release-validation', 'implementation', 'automation', 'knowledge', 'administration'];
const QV_RAIL_TITLE = {
  'release-validation': 'Release Validation', implementation: 'Implementation', automation: 'Automation',
  knowledge: 'Knowledge', administration: 'Administration',
};
// The word under each icon: short enough for the rail; the pane's title and the tooltip carry the full name.
const QV_RAIL_SHORT = { 'release-validation': 'Releases', implementation: 'Implement', automation: 'Automate', knowledge: 'Knowledge', administration: 'Admin' };
// Where a workspace icon goes: its landing entry when this account has it, else its first visible page.
const QV_RAIL_LANDING = { projects: 'projects', 'release-validation': 'release-validation', implementation: 'implementation', automation: 'automation-studio' };
const _QV_SVG = (body) => `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
const QV_RAIL_ICON = {
  projects: _QV_SVG('<rect x="3" y="3" width="7.5" height="9" rx="1.2"/><rect x="13.5" y="3" width="7.5" height="5" rx="1.2"/><rect x="13.5" y="11" width="7.5" height="10" rx="1.2"/><rect x="3" y="15" width="7.5" height="6" rx="1.2"/>'),
  'release-validation': _QV_SVG('<rect x="3.5" y="5" width="17" height="15" rx="1.5"/><path d="M3.5 10h17"/><path d="M8 3v4M16 3v4"/><path d="m9.5 15 2 2 3.5-3.5"/>'),
  implementation: _QV_SVG('<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 17h4"/>'),
  automation: _QV_SVG('<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>'),
  knowledge: _QV_SVG('<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19a2 2 0 0 1 2-2h13"/>'),
  administration: _QV_SVG('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>'),
};
const QV_ICON_PANE_HIDE = _QV_SVG('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/><path d="m16 9-3 3 3 3"/>');
const QV_ICON_PANE_SHOW = _QV_SVG('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/><path d="m13 9 3 3-3 3"/>');
const QV_ICON_CHEVRON = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';

let _qvRailSection = 'projects';   // the workspace the open page belongs to
let _qvPaneOpen = true;
const _qvCollapsedGroups = new Set();

function _qvRailEl() { return document.getElementById('qv-rail'); }

/** Visible to this account: the entry exists and feature scope / role has not hidden it. */
function _qvEntryVisible(el) { return !!el && !el.classList.contains('hidden') && !el.hasAttribute('data-crv-off'); }
function _qvSectionHasPages(id) {
  if (id === 'projects') return _qvEntryVisible(_qvNavEl('projects'));
  const sec = document.querySelector(`.sidebar .nav-section[data-section="${id}"]`);
  return !!sec && !sec.classList.contains('hidden');
}
function _qvRailTitle(id) {
  return id === 'projects' ? (_qvSidebarLabel('projects') || 'Projects') : (QV_RAIL_TITLE[id] || id);
}

// ── rail ────────────────────────────────────────────────────────────────────

function qvRailBuild() {
  if (_qvRailEl()) return;
  const sidebar = document.querySelector('.sidebar');
  if (!sidebar) return;
  const rail = document.createElement('nav');
  rail.id = 'qv-rail';
  rail.className = 'qv-rail';
  rail.setAttribute('aria-label', 'Workspaces');
  const buttons = QV_RAIL_ORDER.map((id) =>
    `<button type="button" class="qv-rail-btn" data-section="${id}" aria-label="${id}">${QV_RAIL_ICON[id]}<span class="qv-rail-label"></span><span class="qv-rail-tip"></span></button>`).join('');
  rail.innerHTML = `
    <div class="qv-rail-logo" aria-hidden="true"><img src="/marketing/oracle-ai-site/assets/qava-logo-white.svg" alt="" /></div>
    <div class="qv-rail-pane"><button type="button" class="qv-rail-btn" id="qv-pane-toggle" aria-controls="qv-pane-head" onclick="qvPaneSet(!_qvPaneOpen)"><span class="qv-rail-ico"></span><span class="qv-rail-label">Menu</span><span class="qv-rail-tip"></span></button></div>
    <div class="qv-rail-main">${buttons}</div>
    <div class="qv-rail-foot">
      <button type="button" class="qv-rail-btn qv-rail-user hidden" id="qv-rail-user" aria-haspopup="menu" aria-label="Account" onclick="authAccountMenu(this)"><span id="qv-rail-avatar">?</span><span class="qv-rail-tip">Account</span></button>
    </div>`;
  rail.querySelectorAll('.qv-rail-btn[data-section]').forEach((btn) => btn.addEventListener('click', () => qvRailGo(btn.dataset.section)));
  sidebar.parentNode.insertBefore(rail, sidebar);

  // The pane's own header: workspace name and the hide control.
  const head = document.createElement('div');
  head.id = 'qv-pane-head';
  head.className = 'qv-pane-head';
  head.innerHTML = `<h2 class="qv-pane-title" id="qv-pane-title"></h2>
    <button type="button" class="qv-pane-hide" id="qv-pane-hide" aria-label="Hide menu" title="Hide menu" onclick="qvPaneSet(false)">${QV_ICON_PANE_HIDE}</button>
    <div class="qv-pane-project hidden" id="qv-pane-project-name"></div>`;
  sidebar.insertBefore(head, sidebar.firstChild);
  const tabs = document.createElement('div');
  tabs.id = 'qv-pane-projects';
  tabs.className = 'qv-pane-projects';
  tabs.setAttribute('role', 'group');
  tabs.setAttribute('aria-label', 'Project views');
  head.after(tabs);
}

/** Open a workspace from the rail: its landing entry, else the first page this account has in it. */
function qvRailGo(section) {
  // Already on the Dashboard with a project open: nothing to reload, and the open view must not reset.
  if (section === 'projects' && typeof _currentPage !== 'undefined' && _currentPage === 'projects' && window._pdCurrentProjectId) return;
  let target = null;
  const landing = QV_RAIL_LANDING[section];
  if (landing && _qvEntryVisible(_qvNavEl(landing))) target = _qvNavEl(landing);
  if (!target && section !== 'projects') {
    const sec = document.querySelector(`.sidebar .nav-section[data-section="${section}"]`);
    const usable = (el) => _qvEntryVisible(el) && (!el.classList.contains('qv-needs-release') || _qvScopedAccount() || !!_qvRelease);
    target = sec ? Array.from(sec.querySelectorAll('.nav-item[data-page]')).find(usable) : null;
  }
  if (target) target.click();
}

function qvRailUpdate(section) {
  if (section) _qvRailSection = section;
  const rail = _qvRailEl();
  if (!rail) return;
  rail.querySelectorAll('.qv-rail-btn[data-section]').forEach((btn) => {
    const id = btn.dataset.section;
    btn.classList.toggle('hidden', !_qvSectionHasPages(id));
    const title = _qvRailTitle(id);
    btn.setAttribute('aria-label', title);
    btn.querySelector('.qv-rail-tip').textContent = title;
    btn.querySelector('.qv-rail-label').textContent = id === 'projects' ? title : (QV_RAIL_SHORT[id] || title);
    if (id === _qvRailSection) btn.setAttribute('aria-current', 'true'); else btn.removeAttribute('aria-current');
    btn.classList.toggle('is-active', id === _qvRailSection);
  });
  const title = document.getElementById('qv-pane-title');
  if (title) title.textContent = _qvRailTitle(_qvRailSection);
  const sidebar = document.querySelector('.sidebar');
  if (sidebar) sidebar.dataset.workspace = _qvRailSection;
  qvRenderProjectViews();
  _qvSyncRailUser();
  _qvApplyPane();
}

// ── pane: hide / show ───────────────────────────────────────────────────────

function _qvApplyPane() {
  document.body.classList.toggle('qv-pane-hidden', !_qvPaneOpen);
  const toggle = document.getElementById('qv-pane-toggle');
  if (toggle) {
    const label = _qvPaneOpen ? 'Hide menu' : 'Show menu';
    toggle.setAttribute('aria-label', label);
    toggle.setAttribute('aria-expanded', _qvPaneOpen ? 'true' : 'false');
    toggle.querySelector('.qv-rail-ico').innerHTML = _qvPaneOpen ? QV_ICON_PANE_HIDE : QV_ICON_PANE_SHOW;
    toggle.querySelector('.qv-rail-tip').textContent = label;
  }
}

function qvPaneSet(open) {
  _qvPaneOpen = !!open;
  try { localStorage.setItem(QV_PANE_STORE, _qvPaneOpen ? 'open' : 'hidden'); } catch (e) { /* the choice just is not remembered */ }
  _qvApplyPane();
  // Keyboard users keep their place: the control that is left is the one that brings it back.
  const next = document.getElementById(_qvPaneOpen ? 'qv-pane-hide' : 'qv-pane-toggle');
  if (next) next.focus();
}

// ── sub-menus ───────────────────────────────────────────────────────────────

/** A Dashboard view chosen from the pane: from a page opened off the Dashboard it returns to the Dashboard first. */
function qvOpenProjectView(tab) {
  if (_currentPage !== 'projects' && typeof navigateTo === 'function') navigateTo('projects');
  pdShowTab(tab);
}

// Dashboard's sub-menu: the project's own views (the tabs it shows on the page).
function qvRenderProjectViews() {
  const mount = document.getElementById('qv-pane-projects');
  if (!mount) return;
  const tabs = Array.from(document.querySelectorAll('#pd-tabbar .toggle-btn[data-pdtab]'));
  const shown = _qvLastPage;   // the page being opened (set by qvNavUpdate before the pane is drawn)
  const onDashboard = shown === 'projects' || QV_PAGE_PARENT[shown] === 'projects';   // a page opened from the Dashboard keeps its views
  const open = _qvRailSection === 'projects' && onDashboard && !!window._pdCurrentProjectId && tabs.length > 0;
  mount.classList.toggle('hidden', !open);
  const name = document.getElementById('qv-pane-project-name');
  if (name) {
    const project = _qvProjectName();
    name.textContent = project;
    name.classList.toggle('hidden', !(open && project));
  }
  if (!open) {
    if (_qvRailSection === 'projects' && shown === 'projects' && !window._pdCurrentProjectId) {
      mount.classList.remove('hidden');
      mount.innerHTML = '<a class="nav-item nav-subitem qv-view active" href="#projects" aria-current="page" onclick="event.preventDefault();pdInit(false,true)">Projects</a>';
    } else mount.innerHTML = '';
    return;
  }
  const hadFocus = document.activeElement && document.activeElement.classList && document.activeElement.classList.contains('qv-view') ? document.activeElement.textContent.trim() : null;
  const views = tabs.map((b) => {
    const tab = b.getAttribute('data-pdtab');
    const current = b.classList.contains('active') && shown === 'projects';
    return `<a class="nav-item nav-subitem qv-view${current ? ' active' : ''}" tabindex="0" role="link"${current ? ' aria-current="page"' : ''} onclick="${`qvOpenProjectView(${jsArg(tab)})`.replace(/"/g, '&quot;')}">${escapeHtml(b.textContent.trim())}</a>`;
  }).join('');
  mount.innerHTML = views;
  if (hadFocus) { const again = Array.from(mount.querySelectorAll('.qv-view')).find((a) => a.textContent.trim() === hadFocus); if (again) again.focus({ preventScroll: true }); }
}

// Collapsible groups: the open release's pages, and Automation Studio's areas.
const QV_GROUPS = {
  release: { head: () => document.getElementById('qv-nav-release'), label: 'release pages' },
  studio: { head: () => _qvNavEl('automation-studio'), label: 'Automation Studio areas' },
};
function qvToggleGroup(key) {
  const group = QV_GROUPS[key];
  if (!group) return;
  if (_qvCollapsedGroups.has(key)) _qvCollapsedGroups.delete(key); else _qvCollapsedGroups.add(key);
  _qvApplyGroups();
}
function _qvApplyGroups() {
  Object.keys(QV_GROUPS).forEach((key) => {
    const collapsed = _qvCollapsedGroups.has(key);
    document.querySelectorAll(`.sidebar [data-group="${key}"]`).forEach((el) => el.classList.toggle('is-collapsed', collapsed));
    const head = QV_GROUPS[key].head();
    const btn = head && head.querySelector('.qv-group-toggle');
    if (btn) {
      btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      btn.setAttribute('aria-label', `${collapsed ? 'Show' : 'Hide'} ${QV_GROUPS[key].label}`);
    }
  });
}
function _qvBuildGroups() {
  document.querySelectorAll('.sidebar .nav-subitem.qv-needs-release').forEach((el) => { el.dataset.group = 'release'; });
  document.querySelectorAll('.sidebar .nav-subitem[data-studio-area]').forEach((el) => { el.dataset.group = 'studio'; });
  Object.keys(QV_GROUPS).forEach((key) => {
    const head = QV_GROUPS[key].head();
    if (!head || head.querySelector('.qv-group-toggle')) return;
    const btn = document.createElement('span');
    btn.className = 'qv-group-toggle';
    btn.setAttribute('role', 'button');
    btn.tabIndex = 0;
    btn.innerHTML = QV_ICON_CHEVRON;
    const flip = (e) => { e.stopPropagation(); e.preventDefault(); qvToggleGroup(key); };
    btn.addEventListener('click', flip);
    btn.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') flip(e); });
    head.appendChild(btn);
  });
  _qvApplyGroups();
}

// ── account ─────────────────────────────────────────────────────────────────

function _qvSyncRailUser() {
  const src = document.getElementById('sidebar-user');
  const btn = document.getElementById('qv-rail-user');
  if (!btn) return;
  const signedIn = !!src && !src.classList.contains('hidden');
  btn.classList.toggle('hidden', !signedIn);
  const letter = (document.getElementById('sidebar-avatar') || {}).textContent || '?';
  const av = document.getElementById('qv-rail-avatar');
  if (av) av.textContent = letter;
  const name = (document.getElementById('sidebar-user-name') || {}).textContent || 'Account';
  btn.setAttribute('aria-label', `Account: ${name}`);
  const tip = btn.querySelector('.qv-rail-tip');
  if (tip) tip.textContent = name;
}

(function qvRailBoot() {
  document.addEventListener('DOMContentLoaded', () => {
    // Remembered choice first; with none, the pane starts hidden on a narrow window so the page keeps its width.
    let saved = null;
    try { saved = localStorage.getItem(QV_PANE_STORE); } catch (e) { /* not remembered */ }
    _qvPaneOpen = saved ? saved !== 'hidden' : window.innerWidth >= 1100;
    qvRailBuild();
    _qvBuildGroups();
    // The project views follow the tab that is open.
    if (typeof window.pdShowTab === 'function' && !window.pdShowTab._qvWrapped) {
      const original = window.pdShowTab;
      window.pdShowTab = function qvPdShowTab() {
        const out = original.apply(this, arguments);
        qvRenderProjectViews();
        return out;
      };
      window.pdShowTab._qvWrapped = true;
    }
    // Sign-in fills the account chip after load.
    const user = document.getElementById('sidebar-user');
    if (user && window.MutationObserver) new MutationObserver(_qvSyncRailUser).observe(user, { attributes: true, childList: true, subtree: true, characterData: true });
    qvRailUpdate(_qvRailSection);
  });
})();
