// EST — TEST ESTIMATION ENGINE
(() => {
  "use strict";
  let _estTaxonomy   = null;
  let _estLastResult = null;

  async function estInit() {
    if (_estTaxonomy) return;
    try {
      const res  = await _apiFetch('/api/estimation/taxonomy');
      const data = await res.json();
      if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || 'Failed to load taxonomy');
      _estTaxonomy = data;
      estBuildModuleSelector();
    } catch (err) {
      const el = document.getElementById('est-module-selector');
      if (el) el.innerHTML = `<div style="color:#DC2626;font-size:12px;">${escapeHtml(QavaUI.friendlyError(err, 'Could not load the process taxonomy.'))}</div>`;
    }
  }

  function estBuildModuleSelector() {
    if (!_estTaxonomy) return;
    const container = document.getElementById('est-module-selector');
    if (!container) return;
    container.innerHTML = '';
    const standard   = Object.entries(_estTaxonomy).filter(([, v]) =>  v.standard);
    const specialist = Object.entries(_estTaxonomy).filter(([, v]) => !v.standard);
    standard.forEach(([name, data]) => container.appendChild(_estBuildL0Card(name, data, true)));
    const specLabel = document.createElement('div');
    specLabel.style.cssText = 'font-size:11px;font-weight:600;color:#6b6762;text-transform:uppercase;letter-spacing:0.05em;padding:10px 0 4px;';
    specLabel.textContent = 'SPECIALIST — expand to include';
    container.appendChild(specLabel);
    specialist.forEach(([name, data]) => container.appendChild(_estBuildL0Card(name, data, false)));
  }

  function _estBuildL0Card(l0Name, l0Data, expanded) {
    const card = document.createElement('div');
    card.className = 'card';
    card.style.cssText = 'margin-bottom:6px;padding:10px 12px;';
    const hdr = document.createElement('div');
    hdr.style.cssText = 'display:flex;align-items:center;gap:8px;cursor:pointer;user-select:none;';
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.id   = `est-l0-${l0Data.code}`;
    cb.style.cssText = 'width:14px;height:14px;cursor:pointer;accent-color:#EA1B3D;flex-shrink:0;';
    cb.addEventListener('change', () => _estL0Changed(l0Name, l0Data.code));
    const lbl = document.createElement('label');
    lbl.htmlFor = cb.id;
    lbl.style.cssText = 'font-weight:600;font-size:13px;color:#1F2937;cursor:pointer;flex:1;';
    lbl.textContent = l0Name;
    const badge = document.createElement('span');
    badge.style.cssText = 'font-size:10px;font-weight:600;color:#625e5c;background:#f6f0e6;padding:1px 5px;border-radius:3px;';
    badge.textContent = l0Data.code;
    const l3info = document.createElement('span');
    l3info.style.cssText = 'font-size:10px;color:#6b6762;';
    l3info.textContent = `${l0Data.l3_count} L3s`;
    const arrow = document.createElement('span');
    arrow.className = 'est-arrow';
    arrow.style.cssText = 'font-size:10px;color:#6b6762;';
    arrow.textContent = expanded ? '▲' : '▼';
    hdr.append(cb, lbl, badge, l3info, arrow);
    hdr.addEventListener('click', (e) => {
      if (e.target === cb) return;
      const body = card.querySelector('[data-l1-body]');
      if (!body) return;
      const visible = body.style.display !== 'none';
      body.style.display = visible ? 'none' : 'block';
      arrow.textContent  = visible ? '▼' : '▲';
    });
    const body = document.createElement('div');
    body.setAttribute('data-l1-body', '1');
    body.style.cssText = `display:${expanded ? 'block' : 'none'};margin-top:8px;padding-top:8px;border-top:1px solid #f6f0e6;`;
    (l0Data.l1s || []).forEach(l1 => {
      const row = document.createElement('div');
      // min-height 24px + a 16px box keeps each checkbox's 24px target clear of its
      // neighbours (WCAG 2.5.8 Target Size); the label stays clickable too.
      row.style.cssText = 'display:flex;align-items:center;gap:6px;padding:2px 0;min-height:24px;';
      const l1cb   = document.createElement('input');
      const safeId = `est-l1-${l0Data.code}-${l1.name.replace(/[^a-zA-Z0-9]/g, '_')}`;
      l1cb.type = 'checkbox';
      l1cb.id   = safeId;
      l1cb.dataset.l0 = l0Name;
      l1cb.dataset.l1 = l1.name;
      l1cb.style.cssText = 'width:16px;height:16px;cursor:pointer;accent-color:#c4162f;flex-shrink:0;';
      l1cb.addEventListener('change', estUpdateEstimateButton);
      const l1lbl = document.createElement('label');
      l1lbl.htmlFor = safeId;
      l1lbl.style.cssText = 'font-size:12px;color:#3a3842;cursor:pointer;flex:1;';
      l1lbl.textContent = l1.name;
      const l3badge = document.createElement('span');
      l3badge.style.cssText = 'font-size:10px;color:#6b6762;white-space:nowrap;';
      l3badge.textContent = `${l1.l3_count} L3s`;
      row.append(l1cb, l1lbl, l3badge);
      body.appendChild(row);
    });
    card.append(hdr, body);
    return card;
  }

  function _estL0Changed(l0Name, l0Code) {
    const l0cb    = document.getElementById(`est-l0-${l0Code}`);
    const checked = l0cb ? l0cb.checked : false;
    document.querySelectorAll('#est-module-selector [data-l1]').forEach(cb => {
      if (cb.dataset.l0 === l0Name) cb.checked = checked;
    });
    if (checked) {
      const card = l0cb?.closest('.card');
      if (card) {
        const body  = card.querySelector('[data-l1-body]');
        const arrow = card.querySelector('.est-arrow');
        if (body)  body.style.display = 'block';
        if (arrow) arrow.textContent  = '▲';
      }
    }
    estUpdateEstimateButton();
  }

  function _estGetScope() {
    const scope = {};
    document.querySelectorAll('#est-module-selector [data-l1]:checked').forEach(cb => {
      const l0 = cb.dataset.l0;
      const l1 = cb.dataset.l1;
      if (!scope[l0]) scope[l0] = [];
      scope[l0].push(l1);
    });
    return scope;
  }

  function estUpdateEstimateButton() {
    const hasScope = Object.keys(_estGetScope()).length > 0;
    const btn  = document.getElementById('est-calculate-btn');
    const hint = document.getElementById('est-calc-hint');
    if (btn)  btn.disabled       = !hasScope;
    if (hint) hint.style.display = hasScope ? 'none' : 'inline';
  }

  function estShowUatFields() {
    const phase   = document.getElementById('est-phase')?.value || 'full';
    const showUat = phase === 'uat' || phase === 'full';
    const fields  = document.getElementById('est-uat-fields');
    if (fields) fields.style.display = showUat ? 'block' : 'none';
  }

  function estToggleManualCount() {
    const on  = document.getElementById('est-manual-count-toggle')?.checked;
    const fld = document.getElementById('est-manual-count-field');
    if (fld) fld.style.display = on ? 'block' : 'none';
    // grey out coverage when manual — it no longer affects SIT count
    const cov = document.getElementById('est-coverage');
    if (cov) cov.disabled = !!on;
    estUpdateEstimateButton();
  }

  async function estCalculate() {
    const scope = _estGetScope();
    if (!Object.keys(scope).length) { showToast('Please select at least one L1 process.', 'warning'); return; }
    const phaseVal    = document.getElementById('est-phase')?.value || 'full';
    const phases      = phaseVal === 'full' ? ['sit', 'e2e', 'uat'] : [phaseVal];
    const manualOn    = document.getElementById('est-manual-count-toggle')?.checked;
    const manualCount = manualOn ? (parseInt(document.getElementById('est-manual-count')?.value) || 0) : 0;
    const payload  = {
      selected_scope:      scope,
      phases,
      coverage:            document.getElementById('est-coverage')?.value               || 'full',
      oic_flows:           parseInt(document.getElementById('est-oic')?.value)          || 0,
      fbdi_objects:        parseInt(document.getElementById('est-fbdi')?.value)         || 0,
      ai_assisted:         document.getElementById('est-ai-toggle')?.checked            ?? true,
      team_experience:     document.getElementById('est-experience')?.value             || 'experienced',
      uat_personas:        parseInt(document.getElementById('est-uat-personas')?.value) || 5,
      sme_availability:    document.getElementById('est-sme')?.value                    || 'good',
      uat_cycles:          parseInt(document.getElementById('est-uat-cycles')?.value)   || 1,
      manual_script_count: manualCount,
    };
    _estShowState('progress');
    try {
      const res  = await _apiFetch('/api/estimation/calculate', { method: 'POST', body: JSON.stringify(payload) });
      const data = await res.json();
      if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || 'Calculation failed');
      _estShowResults(data);
    } catch (err) {
      _estShowState('error');
      const el = document.getElementById('est-error-msg');
      if (el) el.textContent = err.message;
    }
  }

  function _estShowResults(data) {
    _estLastResult = data;
    const c = data.combined;
    _estSetText('est-metric-scripts', c.total_scripts.toLocaleString());
    _estSetText('est-metric-days',    c.total_days.toFixed(1) + ' days');
    _estSetText('est-metric-weeks',   c.calendar_weeks + ' wks');
    _estSetText('est-metric-team',    c.team_size + ' people');
    const savingEl = document.getElementById('est-ai-saving');
    if (savingEl) {
      savingEl.style.display = c.ai_saving_vs_manual_percent > 0 ? 'block' : 'none';
      if (c.ai_saving_vs_manual_percent > 0)
        savingEl.textContent = `\u26a1 ${c.ai_saving_vs_manual_percent}% faster than manual scripting with AI assistance`;
    }
    // Show manual override notice if active
    const modeEl = document.getElementById('est-mode-badge');
    if (modeEl) {
      if (c.script_count_mode === 'manual') {
        modeEl.style.display = 'inline-block';
        modeEl.textContent   = `\u270F Manual override: ${c.manual_script_count.toLocaleString()} SIT scripts`;
      } else {
        modeEl.style.display = 'none';
      }
    }
    _estBuildPhaseTabs(data);
    _estBuildTeamTable(c.team_composition);
    _estShowState('results');
  }

  function _estBuildPhaseTabs(data) {
    const tabBar = document.getElementById('est-phase-tabs');
    const panels = document.getElementById('est-phase-panels');
    if (!tabBar || !panels) return;
    tabBar.innerHTML = ''; panels.innerHTML = '';
    data.combined.phases.forEach((phase, i) => {
      const phaseData = data[phase];
      if (!phaseData) return;
      const btn = document.createElement('button');
      btn.className   = 'fdd-tab' + (i === 0 ? ' active' : '');
      btn.textContent = phase.toUpperCase();
      btn.onclick = () => {
        tabBar.querySelectorAll('.fdd-tab').forEach(t => t.classList.remove('active'));
        btn.classList.add('active');
        panels.querySelectorAll('[data-phase-panel]').forEach(p => p.classList.add('hidden'));
        document.getElementById(`est-panel-${phase}`)?.classList.remove('hidden');
      };
      tabBar.appendChild(btn);
      const panel = document.createElement('div');
      panel.id = `est-panel-${phase}`;
      panel.setAttribute('data-phase-panel', phase);
      if (i > 0) panel.classList.add('hidden');
      panel.innerHTML = _estPhaseHTML(phase, phaseData);
      panels.appendChild(panel);
    });
  }

  function _estPhaseHTML(phase, d) {
    if (phase === 'sit') {
      const chainHTML = (d.chains||[]).map(c => `<div style="font-size:12px;padding:2px 0;">\u2022 <strong>${escapeHtml(c.name)}</strong> &mdash; ${c.minutes===0?'<span style="color:#10B981">Reuse (0 min)</span>':c.minutes+' min setup'}</div>`).join('');
      return `<table class="est-phase-table">
        <tr><th>Activity</th><th class="est-phase-days">Person-Days</th></tr>
        <tr><td>${_estLastResult?.inputs?.ai_assisted === false ? 'Script Writing (manual)' : 'Script Generation (AI)'}</td><td class="est-phase-number">${d.write_days}</td></tr>
        <tr><td class="est-phase-alternate">Analyst Review (all scripts, avg 8 min)</td><td class="est-phase-alternate est-phase-number">${d.review_all_days}</td></tr>
        <tr><td>Lead Review (complex 30%, 6 min)</td><td class="est-phase-number">${d.review_lead_days}</td></tr>
        <tr><td class="est-phase-alternate">Test Execution</td><td class="est-phase-alternate est-phase-number">${d.exec_days}</td></tr>
        <tr><td>Data Setup (chain model)</td><td class="est-phase-number">${d.data_days}</td></tr>
        <tr><td class="est-phase-alternate">Defect Buffer (15%)</td><td class="est-phase-alternate est-phase-number">${d.buffer_days}</td></tr>
        <tr><td class="est-phase-total">TOTAL SIT &mdash; ${d.scripts} scripts</td><td class="est-phase-total est-phase-number">${d.total_days}</td></tr>
      </table>${chainHTML?`<div style="margin-top:10px;"><div style="font-size:11px;font-weight:600;color:#625e5c;text-transform:uppercase;margin-bottom:4px;">Data Chains</div>${chainHTML}</div>`:''}`;
    }
    if (phase === 'e2e') {
      return `<table class="est-phase-table">
        <tr><th>Activity</th><th class="est-phase-owner">Owner</th><th class="est-phase-days">Person-Days</th></tr>
        <tr><td>Flow Composition (link existing SIT scripts)</td><td>Your team</td><td class="est-phase-number">${d.compose_days}</td></tr>
        <tr><td class="est-phase-alternate">Gap Script Writing (${d.gap_scripts} new bridging scripts)</td><td class="est-phase-alternate">Your team</td><td class="est-phase-alternate est-phase-number">${d.gap_write_days}</td></tr>
        <tr><td>Scenario Execution (all ${d.scenarios} flows)</td><td>Your team</td><td class="est-phase-number">${d.exec_days}</td></tr>
        <tr><td class="est-phase-alternate">Data Setup (reuse from SIT)</td><td class="est-phase-alternate">Your team</td><td class="est-phase-alternate est-phase-number">${d.data_days}</td></tr>
        <tr><td>Defect Buffer (25% cross-module)</td><td>Shared</td><td class="est-phase-number">${d.buffer_days}</td></tr>
        <tr><td class="est-phase-total" colspan="2">TOTAL E2E &mdash; ${d.scenarios} scenarios (${d.gap_scripts} new scripts)</td><td class="est-phase-total est-phase-number">${d.total_days}</td></tr>
      </table>`;
    }
    if (phase === 'uat') {
      const facilit_d = Math.round(((d.your_effort_days||0) - (d.signoff_days||0) - (d.adapt_days||0) - (d.write_days||0) - (d.data_id_days||0)) * 10) / 10;
      return `<table class="est-phase-table">
        <tr><th>Activity</th><th class="est-phase-owner">Owner</th><th class="est-phase-days">Person-Days</th></tr>
        <tr><td>Script Adaptation (reused scripts)</td><td>Your team</td><td class="est-phase-number">${d.adapt_days}</td></tr>
        <tr><td class="est-phase-alternate">Data Identification (all scripts)</td><td class="est-phase-alternate">Your team</td><td class="est-phase-alternate est-phase-number">${d.data_id_days}</td></tr>
        <tr><td>New Script Writing (${d.new_scripts} scripts)</td><td>Your team</td><td class="est-phase-number">${d.write_days}</td></tr>
        <tr><td class="est-phase-alternate">Test Facilitation</td><td class="est-phase-alternate">Your team</td><td class="est-phase-alternate est-phase-number">${facilit_d}</td></tr>
        <tr><td>Sign-off per pillar</td><td>Your team</td><td class="est-phase-number">${d.signoff_days}</td></tr>
        <tr><td class="est-phase-alternate">UAT Execution (\u00d7${d.uat_cycles} cycle)</td><td class="est-phase-alternate"><strong>Client (SMEs)</strong></td><td class="est-phase-alternate est-phase-number">${d.exec_days}</td></tr>
        <tr><td>Defect Buffer (20%)</td><td>Shared</td><td class="est-phase-number">${d.buffer_days}</td></tr>
        <tr><td class="est-phase-total" colspan="2">TOTAL UAT &mdash; ${d.scripts} scripts (${d.sit_reused} SIT + ${d.e2e_reused} E2E reused + ${d.new_scripts} new)</td><td class="est-phase-total est-phase-number">${d.total_days}</td></tr>
      </table>`;
    }
    return '';
  }

  function _estBuildTeamTable(team) {
    const el = document.getElementById('est-team-table');
    if (!el || !team?.length) return;
    const td = 'padding:5px 8px;border:1px solid #ebe1d1;font-size:12px;';
    const th = td + 'background:#fcf8f1;font-weight:600;';
    el.innerHTML = `<div style="font-size:11px;font-weight:600;color:#625e5c;text-transform:uppercase;margin-bottom:6px;">Recommended Team</div>
      <table style="width:100%;border-collapse:collapse;">
        <tr><th style="${th}">Role</th><th style="${th}text-align:center;width:50px;">#</th><th style="${th}text-align:center;width:110px;">Utilization</th></tr>
        ${team.map((t,i)=>`<tr style="${i%2?'background:#fcf8f1;':''}"><td style="${td}">${escapeHtml(String(t.role))}</td><td style="${td}text-align:center;">${escapeHtml(String(t.count))}</td><td style="${td}text-align:center;">${escapeHtml(String(t.utilization))}</td></tr>`).join('')}
      </table>`;
  }

  async function estExport() {
    if (!_estLastResult) return;
    const btn = document.getElementById('est-export-btn');
    if (btn) { btn.disabled = true; btn.textContent = 'Exporting\u2026'; }
    try {
      const res = await _apiFetch('/api/estimation/export', { method: 'POST', body: JSON.stringify(_estLastResult) });
      if (!res.ok) { const e = await res.json(); throw new Error(QavaUI.detailToText(e.detail) || 'Export failed'); }
      const blob = await res.blob();
      const url  = URL.createObjectURL(blob);
      const a    = document.createElement('a');
      a.href = url; a.download = `Oracle_Test_Estimation_${new Date().toISOString().slice(0,10)}.xlsx`;
      a.click(); URL.revokeObjectURL(url);
    } catch (err) { showToast('Export failed: ' + err.message, 'error'); }
    finally { if (btn) { btn.disabled = false; btn.textContent = '\u{1F4E5}'; } }
  }

  function _estShowState(state) {
    ['idle','progress','results','error'].forEach(s => {
      const el = document.getElementById(`est-state-${s}`);
      if (el) el.classList.toggle('hidden', s !== state);
    });
  }

  function estResetToIdle() { _estLastResult = null; _estShowState('idle'); }

  function _estSetText(id, text) { const el = document.getElementById(id); if (el) el.textContent = text; }

  Object.assign(window, {
    estInit,
    estUpdateEstimateButton,
    estShowUatFields,
    estToggleManualCount,
    estCalculate,
    estExport,
    estResetToIdle,
  });
})();
