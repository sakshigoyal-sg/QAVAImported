/* ============================================================================
   Packet UX-1 checkpoint — shared app-shell behavior. PROTOTYPE ONLY.
   Builds the topbar/sidebar chrome into any element with [data-ux1-shell],
   wires the command palette, notifications dropdown, generic inspector panel,
   and the dev-only state toggle. Each page file supplies its own main-content
   renderer via window.UX1_PAGE.render().
   ============================================================================ */
(function () {
  const M = window.UX1_MOCK;

  const NAV = [
    { section: 'Oracle Release Assurance', items: [
      { id: 'release', icon: '◆', label: 'Release Command Centre', href: '01-release-command-centre.html' },
      { id: 'coverage', icon: '⌘', label: 'Business Process Coverage', href: '02-process-coverage-explorer.html' },
      { id: 'automation', icon: '▶', label: 'Automation Operations', href: '03-automation-operations.html' },
    ]},
    { section: 'Unchanged in this checkpoint', items: [
      { id: 'fdd', icon: '≡', label: 'FDD Generation', disabled: true },
      { id: 'config', icon: '☰', label: 'Configuration Review', disabled: true },
      { id: 'kb', icon: '◍', label: 'Knowledge Base', disabled: true },
    ]},
  ];

  const NATIVELY_FOCUSABLE = new Set(['a', 'button', 'input', 'select', 'textarea']);

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    let hasClick = false;
    for (const k in (attrs || {})) {
      const val = attrs[k];
      if (val === undefined || val === null || val === false) continue;
      if (k === 'class') el.className = val;
      else if (k === 'onclick') { hasClick = true; el.addEventListener('click', val); }
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), val);
      else if (k === 'html') el.innerHTML = val;
      else el.setAttribute(k, val);
    }
    // Keyboard-accessibility: any non-natively-focusable element with a click
    // handler and no explicit tabindex gets one, plus Enter/Space activation
    // and a visible focus ring (via the shared :focus-visible rule).
    if (hasClick && !NATIVELY_FOCUSABLE.has(tag) && !el.hasAttribute('tabindex')) {
      el.setAttribute('tabindex', '0');
      if (!el.hasAttribute('role')) el.setAttribute('role', 'button');
      el.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); el.click(); }
      });
    }
    children.flat().forEach((c) => {
      if (c == null) return;
      el.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    });
    return el;
  }
  window.UX1_h = h;

  function buildJourneyStepper(activePageId) {
    const idx = M.journey.findIndex((j) => j.id === activePageId);
    const bar = h('div', { class: 'journey-bar' });
    M.journey.forEach((step, i) => {
      const state = i === idx ? 'current' : i < idx ? 'done' : 'upcoming';
      bar.appendChild(h('a', { class: 'journey-step ' + state, href: step.href },
        h('span', { class: 'journey-dot' }), h('span', {}, step.label)));
      if (i < M.journey.length - 1) bar.appendChild(h('span', { class: 'journey-arrow' }, '→'));
    });
    return bar;
  }

  function buildShell(activePageId) {
    const root = document.querySelector('[data-ux1-shell]');
    if (!root) return;
    window.scrollTo(0, 0);

    const banner = h('div', { class: 'proto-banner' },
      '🧪 PROTOTYPE — ', h('b', {}, 'Packet UX-1 visual-design checkpoint'),
      ' — synthetic data, not connected to the live portal. Not for customer evidence.');

    const shell = h('div', { class: 'app-shell' });

    // Sidebar
    const sidebar = h('div', { class: 'sidebar' },
      h('div', { class: 'sb-brand' }, h('span', { class: 'mark' }, '◆'), h('span', { class: 'word' }, ' InfoBeans Oracle AI')),
    );
    NAV.forEach((section) => {
      sidebar.appendChild(h('div', { class: 'sb-section-label' }, section.section));
      section.items.forEach((item) => {
        const isActive = item.id === activePageId;
        const el = h('a', {
          class: 'sb-item' + (isActive ? ' active' : '') + (item.disabled ? ' disabled' : ''),
          href: item.disabled ? undefined : item.href,
        }, h('span', { class: 'ic' }, item.icon), h('span', { class: 'label' }, ' ' + item.label));
        if (item.disabled) el.appendChild(h('span', { class: 'sb-tag' }, 'soon'));
        sidebar.appendChild(el);
      });
    });
    sidebar.appendChild(h('div', { class: 'sb-foot' }, 'Packet UX-1 checkpoint · not production'));

    // Topbar
    const projectSelect = h('select', {}, ...M.projects.map((p) =>
      h('option', { value: p.id, selected: p.id === M.activeProjectId ? 'selected' : undefined }, p.name)));
    const releaseSelect = h('select', {}, ...M.releases.map((r) =>
      h('option', { value: r, selected: r === M.activeRelease ? 'selected' : undefined }, 'Oracle ' + r)));

    const env = M.environment;
    const envPill = h('div', { class: 'tb-env' + (env.approved ? '' : ' warn') },
      h('span', { class: 'dot' }),
      env.name + ' · ' + (env.approved ? 'Approved' : 'Not approved') +
        (env.expires_in_days ? ' · expires ' + env.expires_in_days + 'd' : ''));

    const search = h('div', { class: 'tb-search', onclick: () => openCommandPalette() },
      '🔎 Search projects, findings, tests, suites…', h('kbd', {}, '⌘K'));

    const notifBtn = h('button', { class: 'tb-icon-btn', title: 'Notifications', onclick: (e) => toggleNotifDropdown(e) },
      '🔔', M.notifications.count ? h('span', { class: 'tb-badge-count' }, String(M.notifications.count)) : null);

    const userMenu = h('div', { class: 'tb-user' },
      h('div', { class: 'av' }, M.user.initials),
      h('div', {}, h('div', { style: 'font-size:12px;font-weight:500' }, M.user.name),
        h('div', { class: 'role' }, M.user.role)));

    const topbar = h('div', { class: 'topbar' },
      h('div', { class: 'tb-select' }, h('span', { class: 'tb-label' }, 'PROJECT'), projectSelect),
      h('div', { class: 'tb-sep' }),
      h('div', { class: 'tb-select' }, h('span', { class: 'tb-label' }, 'RELEASE'), releaseSelect),
      h('div', { class: 'tb-sep' }),
      envPill,
      search,
      h('div', { class: 'tb-right' }, notifBtn, userMenu),
    );

    const main = h('div', { class: 'main' },
      buildJourneyStepper(activePageId),
      h('div', { class: 'main-inner', id: 'ux1-main-inner' }));

    shell.appendChild(topbar);
    shell.appendChild(sidebar);
    shell.appendChild(main);

    root.appendChild(banner);
    root.appendChild(shell);

    // Global inspector + command palette + notif dropdown mounts
    document.body.appendChild(h('div', { class: 'inspector-scrim', id: 'ux1-insp-scrim', onclick: closeInspector }));
    document.body.appendChild(h('div', { class: 'inspector', id: 'ux1-inspector' }));
    document.body.appendChild(buildCommandPalette());
    document.body.appendChild(h('div', { id: 'ux1-notif-dd', class: 'card', style: 'position:fixed;display:none;width:300px;z-index:45;box-shadow:var(--shadow-2)' }));

    document.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openCommandPalette(); }
      if (e.key === 'Escape') { closeCommandPalette(); closeInspector(); }
    });
  }

  /* ---------------- inspector ---------------- */
  function openInspector(title, tabs) {
    const panel = document.getElementById('ux1-inspector');
    const scrim = document.getElementById('ux1-insp-scrim');
    panel.innerHTML = '';
    let activeTab = 0;
    const body = h('div', { class: 'insp-body' });
    function renderTab(i) {
      activeTab = i;
      body.innerHTML = '';
      body.appendChild(tabs[i].render());
      tabEls.forEach((t, idx) => t.classList.toggle('active', idx === i));
    }
    const tabEls = tabs.map((t, i) => h('div', { class: 'insp-tab' + (i === 0 ? ' active' : ''), onclick: () => renderTab(i) }, t.label));
    panel.appendChild(h('div', { class: 'insp-head' },
      h('div', { class: 'insp-title' }, title),
      h('button', { class: 'insp-close', onclick: closeInspector }, '✕')));
    if (tabs.length > 1) panel.appendChild(h('div', { class: 'insp-tabs' }, ...tabEls));
    panel.appendChild(body);
    renderTab(0);
    panel.classList.add('open');
    scrim.classList.add('open');
  }
  function closeInspector() {
    document.getElementById('ux1-inspector')?.classList.remove('open');
    document.getElementById('ux1-insp-scrim')?.classList.remove('open');
  }
  window.UX1_openInspector = openInspector;
  window.UX1_closeInspector = closeInspector;

  /* ---------------- command palette ---------------- */
  function buildCommandPalette() {
    const scrim = h('div', { class: 'cmdk-scrim', id: 'ux1-cmdk-scrim', onclick: (e) => { if (e.target.id === 'ux1-cmdk-scrim') closeCommandPalette(); } });
    const input = h('input', { placeholder: 'Jump to a finding, process, test, or suite…', id: 'ux1-cmdk-input' });
    const results = h('div', { class: 'cmdk-results', id: 'ux1-cmdk-results' });
    scrim.appendChild(h('div', { class: 'cmdk' }, input, results));
    input.addEventListener('input', () => renderCmdkResults(input.value));
    return scrim;
  }
  const CMDK_INDEX = [
    { label: 'Release Command Centre', type: 'Page', href: '01-release-command-centre.html' },
    { label: 'Business Process Coverage', type: 'Page', href: '02-process-coverage-explorer.html' },
    { label: 'Automation Operations', type: 'Page', href: '03-automation-operations.html' },
    { label: 'AP Invoice Approval Routing — mandatory workflow change', type: 'Finding', href: '01-release-command-centre.html#PROTO-F-014' },
    { label: 'Supplier SSO Authentication — coverage gap', type: 'Scenario', href: '02-process-coverage-explorer.html#scn-sso' },
    { label: 'AP Invoice Approval Regression', type: 'Suite', href: '03-automation-operations.html#PROTO-S-1' },
  ];
  function renderCmdkResults(q) {
    const results = document.getElementById('ux1-cmdk-results');
    results.innerHTML = '';
    const list = CMDK_INDEX.filter((i) => !q || i.label.toLowerCase().includes(q.toLowerCase()));
    list.forEach((item) => {
      results.appendChild(h('div', { class: 'cmdk-item', onclick: () => { window.location.href = item.href; } },
        item.label, h('span', { class: 't' }, item.type)));
    });
    if (!list.length) results.appendChild(h('div', { style: 'padding:14px;color:var(--ink-faint);font-size:12px' }, 'No matches.'));
  }
  function openCommandPalette() {
    document.getElementById('ux1-cmdk-scrim').classList.add('open');
    renderCmdkResults('');
    setTimeout(() => document.getElementById('ux1-cmdk-input').focus(), 10);
  }
  function closeCommandPalette() { document.getElementById('ux1-cmdk-scrim')?.classList.remove('open'); }

  /* ---------------- notifications dropdown ---------------- */
  function toggleNotifDropdown(e) {
    const dd = document.getElementById('ux1-notif-dd');
    if (dd.style.display === 'block') { dd.style.display = 'none'; return; }
    const r = e.currentTarget.getBoundingClientRect();
    dd.style.top = (r.bottom + 6) + 'px';
    dd.style.right = (window.innerWidth - r.right) + 'px';
    dd.innerHTML = '';
    dd.appendChild(h('div', { class: 'card-head' }, h('div', { class: 'card-title' }, 'Attention queue')));
    const body = h('div', { style: 'padding:6px' });
    M.notifications.items.forEach((n) => {
      const toneMap = { critical: 'danger', warn: 'warn', info: 'info', good: 'good' };
      body.appendChild(h('div', { style: 'padding:8px 10px;display:flex;gap:8px;align-items:flex-start;font-size:12px' },
        h('span', { class: 'chip chip-' + (toneMap[n.kind] || 'neutral') }, h('span', { class: 'dot' })),
        h('span', {}, n.title)));
    });
    dd.appendChild(body);
    dd.style.display = 'block';
    document.addEventListener('click', function handler(ev) {
      if (!dd.contains(ev.target) && ev.target.closest('.tb-icon-btn') == null) { dd.style.display = 'none'; document.removeEventListener('click', handler); }
    }, { capture: true });
  }

  /* ---------------- dev state toggle ---------------- */
  function buildDevStateToggle(container, states, onChange) {
    let current = states[0];
    const wrap = h('div', { class: 'dev-state-toggle' });
    function render() {
      wrap.innerHTML = '';
      states.forEach((s) => {
        wrap.appendChild(h('button', {
          class: s === current ? 'active' : '',
          onclick: () => { current = s; render(); onChange(s); },
        }, s));
      });
    }
    render();
    container.appendChild(wrap);
  }
  window.UX1_buildDevStateToggle = buildDevStateToggle;

  /* ---------------- collapsible / drilldown ---------------- */
  function buildCollapsible(label, contentBuilder, opts) {
    opts = opts || {};
    let open = !!opts.startOpen;
    const body = h('div', { class: 'coll-body' + (open ? '' : ' hidden') });
    if (open) body.appendChild(contentBuilder());
    const caret = h('span', { class: 'coll-caret' }, open ? '▾' : '▸');
    const head = h('div', { class: 'coll-head', onclick: () => {
      open = !open;
      caret.textContent = open ? '▾' : '▸';
      body.classList.toggle('hidden', !open);
      if (open && !body.dataset.built) { body.appendChild(contentBuilder()); body.dataset.built = '1'; }
    }}, caret, h('span', {}, label));
    if (open) body.dataset.built = '1';
    return h('div', { class: 'coll' }, head, body);
  }
  window.UX1_buildCollapsible = buildCollapsible;

  window.UX1_init = function (activePageId) {
    buildShell(activePageId);
    const mount = document.getElementById('ux1-main-inner');
    if (window.UX1_PAGE && window.UX1_PAGE.render) window.UX1_PAGE.render(mount);
  };
})();
