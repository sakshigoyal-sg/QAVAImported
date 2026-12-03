'use strict';

window.QavaProjectHealth = (() => {
  let latestRender = 0;

  // Command Center header/status/cards. Phase 7: the project's real test-case
  // count grew from 19 to 1,000+ (see scripts/link_kb_testcases_to_project.py),
  // so this no longer fetches every row just to compute six numbers — it asks
  // the test-cases endpoint for `limit=0` and reads the `total`/`aggregate`
  // fields the backend already computes over the full set before slicing
  // (app.py's copilot_list_test_cases). Full browsing lives on the dedicated
  // Test Management page now, not here.
  function begin(projectId) {
    invalidate();
    const renderId = latestRender;
    return () => renderId === latestRender && window._pdCurrentProjectId === projectId;
  }

  async function render(project, isCurrent) {
    const pres = (project && project.presentation) || {};
    const headerEl = document.getElementById('pd-cc-header');

    let total = 0, automated = 0, passed = 0, failed = 0, blocked = 0, notRun = 0;
    const tcRes = await _apiFetch(`/api/copilot/projects/${project.id}/test-cases?limit=0`).catch(() => null);
    try {
      if (tcRes && tcRes.ok) {
        const data = await tcRes.json();
        total = data.total || 0;
        const agg = data.aggregate || {};
        automated = agg.automated || 0;
        passed = agg.passed || 0;
        failed = agg.failed || 0;
        blocked = agg.blocked || 0;
        notRun = agg.not_run || 0;
      }
    } catch (e) { /* stat tiles just show zeros — the page still renders */ }
    if (!isCurrent()) return;
    const executed = total - notRun;
    const openAttention = window._pdAttentionCount || 0;
    const passRate = executed ? Math.round((passed / executed) * 100) : 0;
    // Distinct wording from the "Attention Required" tile/queue below — that
    // one is a fixed evidence-gap count (stale evidence, disagreements,
    // never-executed tests); this pill is the pass/fail readiness state.
    // Both saying "Attention Required" made them read as one duplicated tile.
    // A project with no test cases at all has total/failed/blocked/notRun all
    // zero, which fell through every branch to "Ready" — an empty project was
    // reporting itself release-ready. Same shape of bug as Release Assurance's
    // "Complete": absence of evidence rendering as evidence of success.
    const readiness = total === 0 ? 'No tests yet'
      : (failed > 0 || blocked > 0 ? 'Failures Present'
        : (notRun > 0 ? 'In Progress' : 'Ready'));
    if (typeof productShellSetEnvironment === 'function') productShellSetEnvironment(pres.environment, project.id);

    headerEl.innerHTML = `
      <div style="display:flex;flex-wrap:wrap;gap:24px;font-size:13px">
        <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Client</div><div style="font-weight:600">${escapeHtml(project.client_name || '—')}</div></div>
        <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Project</div><div style="font-weight:600">${escapeHtml(project.name || '—')}</div></div>
        <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Application</div><div style="font-weight:600">${escapeHtml(pres.application || 'Oracle Fusion Cloud')}</div></div>
        <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Release</div><div style="font-weight:600">${escapeHtml(pres.release || '—')}</div></div>
        <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Test Cycle</div><div style="font-weight:600">${escapeHtml(pres.test_cycle || '—')}</div></div>
        <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Environment</div><div style="font-weight:600">${escapeHtml(pres.environment || 'UAT')}</div></div>
      </div>`;

    const automationCoveragePct = total ? Math.round((automated / total) * 100) : 0;

    return renderHealth(project.id, {
      automationCoveragePct, openAttention, release: pres.release || '',
      total, automated, passed, failed, blocked, notRun, passRate, readiness,
    }, isCurrent);
  }

  // ── Project Health Dashboard ─────────────────────────────────────────────
  // Reuses the exact endpoints already used elsewhere on this page/app
  // (GET .../automation-suites, .../integration-status, .../environments) -
  // no new backend routes, no invented numbers. Any tile with genuinely no
  // data yet renders an honest empty state rather than a placeholder chart
  // with fake values, same discipline used throughout this app.
  // Chart + card builders. Pure SVG/HTML — no external chart library (none
  // exists anywhere in this app, deliberately). Colors come from the
  // --hd-* palette scoped on .pd-health-dashboard in style.css so the same
  // markup renders correctly under both the InfoBeans and Opkey brand tokens.
  function formatDate(epoch) {
    return fmtDate(epoch) || '—';
  }

  async function openSuite(suiteId) {
    navigateTo('automation');
    await automationInit();
    const suite = _automationSuitesById[suiteId];
    if (suite && typeof automationInspectorOpen === 'function') automationInspectorOpen(suite);
  }

  // Per-suite performance table. Status is derived only from real fields
  // (execution_evidence / last_result) — a suite that has never run says so.
  function suiteTable(suites) {
    const executed = suites.filter(s => s.last_result);
    const head = `
      <div class="pd-dc-head pd-suite-head">
        <div>
          <div class="pd-dc-title">Automation Suites</div>
          <div class="pd-dc-subtitle">${suites.length} suite${suites.length === 1 ? '' : 's'} configured · ${executed.length} with a recorded run</div>
        </div>
        <button class="btn-outline pd-suite-link" onclick="pdGotoAutomation()">Open release coverage and comparison &rarr;</button>
      </div>`;
    if (!suites.length) {
      return `<div class="pd-dc pd-suite-card">${head}<div class="pd-dc-empty">No automation suites configured for this project yet.</div></div>`;
    }
    const rows = suites
      .slice()
      .sort((a, b) => (b.last_run || 0) - (a.last_run || 0))
      .map(s => {
        const r = s.last_result;
        const n = r ? (r.passed || 0) + (r.failed || 0) + (r.blocked || 0) : 0;
        const pct = n ? Math.round(((r.passed || 0) / n) * 100) : null;
        const seg = (v, cls) => n && v ? `<span class="pd-stack-seg ${cls}" style="width:${(v / n) * 100}%"></span>` : '';
        const bar = r
          ? `<div class="pd-stack">${seg(r.passed, 'pass')}${seg(r.failed, 'fail')}${seg(r.blocked, 'blocked')}</div>`
          : `<div class="pd-stack pd-stack-empty"></div>`;
        let pill;
        if (!r) pill = '<span class="pd-pill pd-pill-neutral">Not run</span>';
        else if (r.failed > 0) pill = `<span class="pd-pill pd-pill-fail">${r.failed} failed</span>`;
        else if (r.blocked > 0) pill = `<span class="pd-pill pd-pill-blocked">${r.blocked} blocked</span>`;
        else pill = '<span class="pd-pill pd-pill-pass">Pass</span>';
        return `
          <tr class="pd-suite-row" onclick="QavaProjectHealth.openSuite(${jsArg(s.id)})" onkeydown="QavaProjectHealth.onSuiteKey(event, ${jsArg(s.id)})" role="button" tabindex="0">
            <td><div class="pd-suite-name">${escapeHtml(s.name)}</div></td>
            <td class="pd-td-muted">${escapeHtml(s.scope_label || '—')}</td>
            <td class="pd-td-num">${s.test_count != null ? s.test_count : '—'}</td>
            <td class="pd-td-muted">${formatDate(s.last_run)}</td>
            <td>${bar}</td>
            <td class="pd-td-num"><strong>${pct != null ? pct + '%' : '—'}</strong></td>
            <td>${pill}</td>
          </tr>`;
      }).join('');
    return `
      <div class="pd-dc pd-suite-card">
        ${head}
        <div class="pd-suite-table-wrap">
          <table class="data-table pd-suite-table">
            <thead><tr>
              <th>Suite</th><th>Scope</th><th class="pd-td-num">Tests</th><th>Last Run</th><th style="min-width:160px">Last Result</th><th class="pd-td-num">Pass %</th><th>Status</th>
            </tr></thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      </div>`;
  }

  async function renderHealth(projectId, ctx, isCurrent) {
    const statsEl = document.getElementById('pd-health-stats');
    const chartsEl = document.getElementById('pd-health-charts');
    const suitesEl = document.getElementById('pd-health-suites');
    const chipsEl = document.getElementById('pd-health-chips');
    if (!statsEl || !chartsEl || !suitesEl || !projectId) return;

    statsEl.innerHTML = '<div class="pd-dc-empty" style="grid-column:1/-1">Loading…</div>';
    chartsEl.innerHTML = '';
    suitesEl.innerHTML = '';
    if (chipsEl) chipsEl.innerHTML = '';

    const [suitesRes, integrationRes] = await Promise.all([
      _apiFetch(`/api/copilot/projects/${projectId}/automation-suites`).catch(() => null),
      _apiFetch(`/api/copilot/projects/${projectId}/integration-status`).catch(() => null),
    ]);
    const suites = (suitesRes && suitesRes.ok) ? await suitesRes.json().catch(() => []) : [];
    const integration = (integrationRes && integrationRes.ok) ? await integrationRes.json().catch(() => null) : null;

    if (!isCurrent()) return;

    const runSuites = suites.filter(s => s.last_run);
    const lastSuite = runSuites.length ? runSuites.reduce((a, b) => (a.last_run > b.last_run ? a : b)) : null;
    const lr = lastSuite && lastSuite.last_result ? lastSuite.last_result : null;
    const lrTotal = lr ? (lr.passed || 0) + (lr.failed || 0) + (lr.blocked || 0) : 0;
    const lrPct = lrTotal ? Math.round(((lr.passed || 0) / lrTotal) * 100) : null;

    const total = ctx.total || 0;
    const executed = total - (ctx.notRun || 0);
    const intPct = integration && integration.total ? Math.round((integration.passing / integration.total) * 100) : null;

    if (chipsEl) {
      // Release Readiness used to be its own tile in a hero band shown above
      // every tab; that band was dropped as pure duplication once this
      // dashboard existed (Pass Rate/Coverage/Execution/Failed all render
      // below already) — the one thing it said that isn't repeated anywhere
      // else on this page is the verdict itself, so it moves here as a chip.
      const READINESS_TONE = { 'Failures Present': 'pd-chip-fail', 'In Progress': 'pd-chip-blocked', 'Ready': 'pd-chip-pass', 'No tests yet': 'pd-chip-neutral' };
      const chips = [];
      if (ctx.readiness) chips.push(`<span class="pd-chip ${READINESS_TONE[ctx.readiness] || ''}">${escapeHtml(ctx.readiness)}${ctx.openAttention > 0 ? ` · ${ctx.openAttention} to review` : ''}</span>`);
      if (ctx.release) chips.push(`<span class="pd-chip"><span class="pd-chip-k">Release</span>${escapeHtml(ctx.release)}</span>`);
      if (lastSuite) chips.push(`<span class="pd-chip"><span class="pd-chip-k">Last run</span>${formatDate(lastSuite.last_run)}</span>`);
      chipsEl.innerHTML = chips.join('');
    }

    const I = {
      pass: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg>',
      bolt: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>',
      link: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 007.54.54l3-3a5 5 0 00-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 00-7.54-.54l-3 3a5 5 0 007.07 7.07l1.71-1.71"/></svg>',
      clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
      alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    };

    // Every card below routes to the real page/tab that actually backs its
    // number — Automation Operations for anything suite/run-based (same
    // destination the suite table's own "Open Automation Operations" link
    // already uses), the in-page Test Management/Integrations tabs (switched
    // via pdShowTab, no navigateTo — they live on this same Project Overview
    // page) for per-test-case and per-touchpoint detail, and the Overview tab
    // for the attention queue backing the Attention Items count.
    const GOTO_AUTOMATION = `pdGotoAutomation()`;
    const GOTO_TESTMGMT = `pdShowTab('testmgmt')`;
    const GOTO_INTEGRATIONS = `pdShowTab('integrations')`;
    const GOTO_OVERVIEW = `pdShowTab('overview')`;

    statsEl.innerHTML = [
      QavaDashboardCards.kpiCard({ tone: 'green', icon: I.pass, label: 'Latest Pass Rate',
        value: total ? `${ctx.passRate}%` : '—', pct: total ? ctx.passRate : null,
        sub: total ? `${ctx.passed} of ${executed} tests passing on their latest result` : 'No test cases in this project yet',
        onClick: GOTO_AUTOMATION }),
      QavaDashboardCards.kpiCard({ tone: 'violet', icon: I.link, label: 'Integration Health',
        value: integration ? `${integration.passing}/${integration.total}` : '—', pct: intPct,
        sub: integration ? (integration.failing
            ? `${integration.failing} failing — see Integrations tab`
            : `All ${integration.total} connected`) : 'No integration scan available',
        onClick: GOTO_INTEGRATIONS }),
      QavaDashboardCards.kpiCard({ tone: lrPct == null ? 'brand' : (lr.failed > 0 ? 'red' : (lr.blocked > 0 ? 'amber' : 'green')), icon: I.clock, label: 'Last Automation Run',
        value: lastSuite ? formatDate(lastSuite.last_run) : '—', pct: lrPct,
        sub: lastSuite ? `${lastSuite.name}${lrPct != null ? ` · ${lrPct}% passed` : ''}` : 'No suite has been run yet',
        onClick: GOTO_AUTOMATION }),
      QavaDashboardCards.kpiCard({ tone: ctx.openAttention > 0 ? 'amber' : 'green', icon: I.alert, label: 'Attention Items',
        value: ctx.openAttention || 0,
        sub: ctx.openAttention > 0
          ? `Failing or regressed tests${window._pdAttentionTotal > ctx.openAttention ? ` · ${window._pdAttentionTotal} open items in the Attention Queue` : ''}`
          : (window._pdAttentionTotal > 0 ? `No failing tests · ${window._pdAttentionTotal} open items in the Attention Queue` : 'No open evidence gaps'),
        onClick: GOTO_OVERVIEW }),
      QavaDashboardCards.kpiCard({ tone: 'blue', icon: I.bolt, label: 'Automation Coverage',
        value: total ? `${ctx.automationCoveragePct}%` : '—', pct: total ? ctx.automationCoveragePct : null,
        sub: total ? `${ctx.automated} of ${total} test cases automated (${total - ctx.automated} manual)` : 'No test cases yet',
        onClick: GOTO_TESTMGMT }),
    ].join('');

    // Two charts only — the KPI row above already carries Automation Coverage
    // and the Last Automation Run's own pass percentage as numbers, so a donut
    // repeating either one was pure duplication. The remaining two cover
    // distinct ground: the full test-case population (incl. untested work) and
    // Oracle Fusion touchpoint health. Both centers use the SAME denominator
    // (total) as their own legend percentages — the previous "Execution
    // Status" donut centered on "% of executed" while its legend rows showed
    // "% of total", so a project with untested work showed a 100% center next
    // to a visible "Not Run" slice, reading as contradictory.
    const execPct = total ? Math.round(((ctx.passed || 0) / total) * 100) : 0;
    chartsEl.innerHTML = [
      QavaDashboardCards.donutCard({
        title: 'Execution Status', subtitle: `All ${total} test cases in this project`,
        segments: total ? [
          { label: 'Passed',  value: ctx.passed || 0,  color: 'var(--hd-green)' },
          { label: 'Failed',  value: ctx.failed || 0,  color: 'var(--hd-red)' },
          { label: 'Blocked', value: ctx.blocked || 0, color: 'var(--hd-amber)' },
          { label: 'Not Run', value: ctx.notRun || 0,  color: 'var(--hd-neutral)' },
        ] : [],
        center: { value: `${execPct}%`, caption: 'of all tests' },
        empty: 'No test cases in this project yet.',
        onClick: GOTO_TESTMGMT,
      }),
      QavaDashboardCards.donutCard({
        title: 'Integration Health', subtitle: integration ? `${integration.total} Oracle Fusion touchpoints` : 'Oracle Fusion integration touchpoints',
        segments: integration ? [
          { label: 'Pass', value: integration.passing || 0, color: 'var(--hd-violet)' },
          { label: 'Fail', value: integration.failing || 0, color: 'var(--hd-red)' },
        ] : [],
        center: { value: intPct != null ? `${intPct}%` : '—', caption: 'connected' },
        empty: 'No integration scan available.',
        onClick: GOTO_INTEGRATIONS,
      }),
    ].join('');

    suitesEl.innerHTML = suiteTable(suites);
  }

  function onSuiteKey(event, suiteId) {
    if (event.target !== event.currentTarget || !['Enter', ' '].includes(event.key)) return;
    event.preventDefault();
    openSuite(suiteId);
  }

  function invalidate() {
    latestRender += 1;
    for (const id of ['pd-cc-header', 'pd-health-stats', 'pd-health-charts', 'pd-health-suites', 'pd-health-chips']) {
      document.getElementById(id)?.replaceChildren();
    }
  }

  return Object.freeze({ begin, render, invalidate, openSuite, onSuiteKey });
})();
