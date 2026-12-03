//  CONFIG WORKBOOK REVIEW  (cr prefix)
(() => {
  "use strict";
  let _crFile       = null;
  let _crStartTime  = 0;
  let _crElapsedInt = null;
  let _crResult     = null;

  // ── File selection ────────────────────────────────────────────

  function crOnFileSelected(event) {
    const file = event.target.files[0];
    if (!file) return;
    _crSetSelectedFile(file);
  }

  // Shared by manual upload (crOnFileSelected), drag-and-drop, and the demo2
  // sample-workbook picker (crSelectSampleWorkbook) — one place updates the
  // selected-file UI state.
  function _crSetSelectedFile(file) {
    _crFile = file;
    const info = document.getElementById('cr-file-info');
    info.textContent = `${file.name} — ${(file.size / 1024).toFixed(0)} KB`;
    info.classList.remove('hidden');
    document.getElementById('cr-drop-text').textContent = file.name;
    document.getElementById('cr-review-btn').disabled = false;
    document.getElementById('cr-btn-note').textContent = 'Ready to review';
  }

  // Demo2 sample-workbook picker — fetches a static pre-authored workbook and
  // feeds it into the exact same selected-file state a manual upload would,
  // so /api/review-config (and everything downstream) is unaffected. Only
  // ever reachable from the demo2-gated picker UI (see
  // _applyDemo2JourneyDefaults) — no new backend route.
  async function crSelectSampleWorkbook(url, filename) {
    try {
      const res = await fetch(url);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const file = new File([blob], filename, {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      });
      _crSetSelectedFile(file);
    } catch (e) {
      console.error('[crSelectSampleWorkbook]', e);
    }
  }

  // Drag-and-drop wiring
  document.addEventListener('DOMContentLoaded', function() {
    const dz = document.getElementById('cr-drop-zone');
    if (!dz) return;
    dz.addEventListener('dragover', e => { e.preventDefault(); dz.classList.add('drag-over'); });
    dz.addEventListener('dragleave', () => dz.classList.remove('drag-over'));
    dz.addEventListener('drop', e => {
      e.preventDefault();
      dz.classList.remove('drag-over');
      const file = e.dataTransfer.files[0];
      if (file) crOnFileSelected({ target: { files: [file] } });
    });
  });

  // ── Start review ──────────────────────────────────────────────

  async function crStartReview() {
    if (!_crFile) return;

    // Findings render on their own dedicated page, not inline under the
    // upload form — navigate there immediately so progress is visible from
    // the first tick, not just once results are ready.
    _doNavigate('config-results');

    document.getElementById('cr-results-state').classList.add('hidden');
    document.getElementById('cr-error-state').classList.add('hidden');
    document.getElementById('cr-progress-state').classList.remove('hidden');

    _crStartTime = Date.now();
    _crElapsedInt = setInterval(() => {
      document.getElementById('cr-elapsed').textContent =
        Math.round((Date.now() - _crStartTime) / 1000) + 's';
    }, 1000);

    // The real engine is deterministic (no LLM call) and answers in ~1-2s,
    // which read as suspiciously instant for a demo audience watching a
    // "reviewing..." screen. For scoped client-demo accounts ONLY
    // (_demoPacingEnabled) a ~30s floor paces scripted stage messages out; the
    // real request still fires immediately in parallel — only the UI
    // transition to results waits for whichever finishes last. Everyone else
    // sees one honest status and the result the moment it is ready (the stage
    // messages are a script, not real engine progress).
    const pace = _demoPacingEnabled();
    const MIN_DURATION_MS = pace ? 30000 : 0;
    _crSetProgress(10, pace ? 'Parsing workbook sheets...' : 'Reviewing the workbook...');
    const stageTimers = pace ? [
      setTimeout(() => _crSetProgress(28, 'Checking mandatory fields...'), 5000),
      setTimeout(() => _crSetProgress(48, 'Validating completeness...'), 11000),
      setTimeout(() => _crSetProgress(65, 'Mapping release impact...'), 17000),
      setTimeout(() => _crSetProgress(82, 'Generating test cases...'), 23000),
      setTimeout(() => _crSetProgress(94, 'Finalizing report...'), 27500),
    ] : [];
    const _clearStageTimers = () => stageTimers.forEach(clearTimeout);

    try {
      const form = new FormData();
      form.append('file', _crFile);
      form.append('module', document.getElementById('cr-module').value);
      form.append('oracle_release', document.getElementById('cr-oracle-release').value);
      form.append('release_notes', document.getElementById('cr-release-notes').value);
      form.append('generate_tests', document.getElementById('cr-gen-tests').checked ? 'true' : 'false');
      const crProjectId = (document.getElementById('cr-project-select') || {}).value || '';
      if (crProjectId) form.append('project_id', crProjectId);

      const fetchPromise = _apiFetch('/api/review-config', { method: 'POST', body: form })
        .then(async res => ({ res, data: await res.json() }));
      const minDelay = new Promise(resolve => setTimeout(resolve, MIN_DURATION_MS));
      const [{ res, data }] = await Promise.all([fetchPromise, minDelay]);

      _clearStageTimers();
      clearInterval(_crElapsedInt);
      const elapsed = Math.round((Date.now() - _crStartTime) / 1000);

      if (!res.ok || !data.success) {
        _crShowError(QavaUI.friendlyError(data.detail || data.error, 'The review could not be completed.'));
        return;
      }

      _crResult = data;
      _crSetProgress(100, 'Complete');
      setTimeout(() => _crShowResults(data, elapsed), 300);

    } catch (err) {
      _clearStageTimers();
      clearInterval(_crElapsedInt);
      _crShowError(err.message || 'Unexpected error.');
    }
  }

  function _crSetProgress(pct, msg) {
    document.getElementById('cr-progress-bar').style.width = pct + '%';
    document.getElementById('cr-progress-pct').textContent = pct + '%';
    document.getElementById('cr-progress-msg').textContent = msg;
    // Activate matching step indicator
    const steps = [
      { id: 'cr-step-parse',    threshold: 20 },
      { id: 'cr-step-validate', threshold: 55 },
      { id: 'cr-step-tests',    threshold: 85 },
    ];
    steps.forEach(s => {
      const el = document.getElementById(s.id);
      if (el) el.classList.toggle('active', pct >= s.threshold);
    });
  }

  // ── Show results ──────────────────────────────────────────────

  function _crShowResults(data, elapsedSecs) {
    document.getElementById('cr-progress-state').classList.add('hidden');
    document.getElementById('cr-results-state').classList.remove('hidden');

    const v     = data.validation || {};
    const score = v.completeness_score || 0;
    const status = v.status || 'UNKNOWN';
    const scoreColor = score >= 80 ? '#15803d' : score >= 60 ? '#b45309' : '#b91c1c';
    const impact = data.impact;

    // Header meta
    document.getElementById('cr-results-title').textContent = data.filename || 'Config Workbook Report';
    document.getElementById('cr-results-time').textContent = elapsedSecs + 's';

    // Score badge in page header
    const badge = document.getElementById('cr-score-badge');
    if (badge) {
      badge.innerHTML = `<span style="font-size:20px;font-weight:700;color:${scoreColor}">${score}/100</span><span style="font-size:11px;opacity:.8">${status}</span>`;
      badge.style.display = 'flex';
      badge.style.gap = '4px';
      badge.style.alignItems = 'center';
      badge.style.padding = '6px 14px';
      badge.style.borderRadius = '6px';
      badge.style.background = score >= 80 ? '#dcfce7' : score >= 60 ? '#fef3c7' : '#fee2e2';
    }

    // Stat tiles — led with impact/risk, not test-case volume (see cr-exec-summary
    // above); the test-case count is still in the Excel/Word report and the
    // Full Config Report below, just not the headline story. Also surfaces
    // AI capabilities + new opt-in features up top, not just further down the
    // page, so they aren't missed on a quick scan.
    const impactRiskColor = !impact ? '#625e5c' : impact.overall_risk_level === 'HIGH' ? '#b91c1c' : impact.overall_risk_level === 'MEDIUM' ? '#b45309' : '#15803d';
    const rwn = data.release_whats_new;
    const aiAgentCount = rwn ? (rwn.ai_summary || {}).agent_count || 0 : null;
    const optInCount = rwn ? (rwn.counts || {}).opt_in || 0 : null;
    document.getElementById('cr-stats-grid').innerHTML = `
      <div class="stat-card"><div class="stat-value" style="color:${scoreColor}">${score}/100</div><div class="stat-label">Completeness</div><div style="font-size:10px;font-weight:700;color:${scoreColor};margin-top:2px;text-transform:uppercase;letter-spacing:.03em">${escapeHtml(status)}</div></div>
      <div class="stat-card"><div class="stat-value">${v.total_items || 0}</div><div class="stat-label">Config Items</div></div>
      <div class="stat-card"><div class="stat-value" style="color:${(v.tbd_count||0)>0?'#b45309':'#15803d'}">${v.tbd_count || 0}</div><div class="stat-label">Pending Decisions</div></div>
      <div class="stat-card"><div class="stat-value" style="color:${(v.high_risk_tbd_count||0)>0?'#b91c1c':'#15803d'}">${v.high_risk_tbd_count || 0}</div><div class="stat-label">High-Risk Pending Decisions</div></div>
      <div class="stat-card"><div class="stat-value" style="color:${impactRiskColor}">${impact ? (impact.high_risk_count || 0) : '—'}</div><div class="stat-label">High-Priority Areas Impacted</div></div>
      <div class="stat-card"><div class="stat-value" style="color:${aiAgentCount ? '#7c3aed' : '#625e5c'}">${aiAgentCount === null ? '—' : aiAgentCount}</div><div class="stat-label">AI Capabilities</div></div>
      <div class="stat-card"><div class="stat-value" style="color:${optInCount ? '#b45309' : '#625e5c'}">${optInCount === null ? '—' : optInCount}</div><div class="stat-label">New Opt-In Features</div></div>
    `;

    // Issues
    const issues = v.issues || [];
    const issuesBox = document.getElementById('cr-issues-box');
    if (issues.length) {
      document.getElementById('cr-issues-list').innerHTML =
        issues.map(i => `<li>${escapeHtml(i)}</li>`).join('');
      issuesBox.classList.remove('hidden');
    } else {
      issuesBox.classList.add('hidden');
    }

    // Field-check coverage honesty flag (knowledge-layer Phase 2) — makes the
    // difference between "verified clean" and "never checked" visible instead
    // of both looking identical, which was the whole point of adding the flag.
    const covEl = document.getElementById('cr-coverage-badge');
    if (covEl) {
      const cov = v.field_check_coverage;
      if (cov === 'verified') {
        covEl.style.cssText = 'background:#f0fdf4;border:1px solid #bbf7d0;color:#166534;border-radius:4px;padding:6px 12px;margin-bottom:10px;font-size:11px';
        covEl.innerHTML = '&#10003; Every module in this workbook was checked against a verified mandatory-field catalog.';
        covEl.classList.remove('hidden');
      } else if (cov === 'partial') {
        covEl.style.cssText = 'background:#fffbeb;border:1px solid #fde68a;color:#92400e;border-radius:4px;padding:6px 12px;margin-bottom:10px;font-size:11px';
        covEl.innerHTML = `&#9888; Not fully verified — no field catalog entry for: ${escapeHtml((v.field_catalog_unmatched_modules || []).join(', '))}. Those sheets were NOT checked for completeness.`;
        covEl.classList.remove('hidden');
      } else if (cov === 'unverified') {
        covEl.style.cssText = 'background:#fef2f2;border:1px solid #fecaca;color:#991b1b;border-radius:4px;padding:6px 12px;margin-bottom:10px;font-size:11px';
        covEl.innerHTML = '&#10007; No module in this workbook matched a verified field catalog — completeness score above is not a reliable signal.';
        covEl.classList.remove('hidden');
      } else {
        covEl.classList.add('hidden');
      }
    }

    // High-risk TBD items
    const hrItems = v.high_risk_tbd_items || [];
    const hrBox = document.getElementById('cr-highrisk-box');
    if (hrItems.length) {
      document.getElementById('cr-highrisk-list').innerHTML = hrItems.map(i =>
        `<li><strong>${escapeHtml(i.parameter)}</strong> <span style="color:var(--ib-text-2);font-size:12px">(Sheet: ${escapeHtml(i.sheet)})</span></li>`
      ).join('');
      hrBox.classList.remove('hidden');
    } else {
      hrBox.classList.add('hidden');
    }

    // Release impact — always shown (analysis always runs now)
    const impactBox = document.getElementById('cr-impact-box');
    if (impact) {
      const risk      = impact.overall_risk_level || 'LOW';
      const riskEmoji = risk === 'HIGH' ? '🔴' : risk === 'MEDIUM' ? '🟡' : '🟢';
      const riskColor = risk === 'HIGH' ? '#b91c1c' : risk === 'MEDIUM' ? '#b45309' : '#15803d';
      const rn        = impact.release_notes_provided;

      const releaseTag = impact.oracle_release || data.oracle_release || '26B';
      let html = `<div style="font-weight:700;font-size:13px;color:${riskColor};margin-bottom:10px">
        ${riskEmoji} Configuration Risk: ${risk} &nbsp;·&nbsp;
        Release <span style="background:#1e3c78;color:#fff;border-radius:4px;padding:1px 6px;font-size:11px">${escapeHtml(releaseTag)}</span> &nbsp;·&nbsp;
        ${impact.impacted_items_count||0} configuration items affected &nbsp;·&nbsp;
        ${impact.high_risk_count||0} high-priority areas
        ${rn ? ' &nbsp;·&nbsp; <span style="color:#0ea5e9">📋 Release notes applied</span>' : ''}
      </div>`;

      // Cross-feature signal (knowledge-layer Phase 4b) — surfaces a real
      // Release Impact Analyzer finding for this module, if one was saved.
      // Backend has produced impact.cross_feature_banner since that phase;
      // this is the first UI surface for it.
      if (impact.cross_feature_banner) {
        html += `<div style="background:#eff6ff;border:1px solid #bfdbfe;border-radius:6px;padding:8px 12px;margin-bottom:12px;font-size:11px;color:#1e40af">
          &#128225; ${escapeHtml(impact.cross_feature_banner)}
        </div>`;
      }

      // Impacted areas grouped cards
      const areas = impact.impacted_areas || [];
      if (areas.length) {
        const highAreas = areas.filter(a => a.severity === 'HIGH');
        const medAreas  = areas.filter(a => a.severity !== 'HIGH');

        if (highAreas.length) {
          html += `<div style="margin-bottom:8px;font-weight:600;font-size:11px;text-transform:uppercase;color:#b91c1c;letter-spacing:.04em">⚠️ High-Priority Areas to Test (${highAreas.length})</div>`;
          html += `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:6px;margin-bottom:14px">`;
          highAreas.forEach(a => {
            html += `<div style="background:#fef2f2;border:1px solid #fca5a5;border-radius:6px;padding:8px 10px;min-width:0">
              <div style="font-weight:600;font-size:11px;color:#991b1b;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${escapeHtml(a.area)}</div>
              <div style="font-size:10px;color:#625e5c;margin-top:3px;line-height:1.4">${escapeHtml(a.test_focus)}</div>
              ${a.driven_by&&a.driven_by.length ? `<div style="font-size:10px;color:#6b6762;margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">Driven by: ${a.driven_by.map(escapeHtml).join(', ')}</div>` : ''}
            </div>`;
          });
          html += `</div>`;
        }

        if (medAreas.length) {
          html += `<div style="margin-bottom:8px;font-weight:600;font-size:11px;text-transform:uppercase;color:#b45309;letter-spacing:.04em">📋 Medium-Priority Areas (${medAreas.length})</div>`;
          html += `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:6px;margin-bottom:14px">`;
          medAreas.forEach(a => {
            html += `<div style="background:#fffbeb;border:1px solid #fcd34d;border-radius:6px;padding:8px 10px;min-width:0">
              <div style="font-weight:600;font-size:11px;color:#92400e;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${escapeHtml(a.area)}</div>
              <div style="font-size:10px;color:#625e5c;margin-top:3px;line-height:1.4">${escapeHtml(a.test_focus)}</div>
            </div>`;
          });
          html += `</div>`;
        }
      }

      // TBD risks
      const tbd = impact.tbd_risks || [];
      if (tbd.length) {
        html += `<div style="margin-bottom:6px;font-weight:600;font-size:11px;color:#625e5c">
          ⏳ TBD Items — Impact Unknown Until Decided (${tbd.length})</div>`;
        html += `<ul style="margin:0 0 10px 16px;padding:0;font-size:11px;color:#625e5c">` +
          tbd.slice(0,6).map(t => `<li><b>${escapeHtml(t.parameter)}</b> (${escapeHtml(t.sheet)})</li>`).join('') +
          `</ul>`;
      }

      // Recommendations
      const recs = impact.recommendations || [];
      if (recs.length) {
        html += `<div style="margin-bottom:5px;font-weight:600;font-size:11px;text-transform:uppercase;color:#1e3c78;letter-spacing:.04em">
          ✅ Recommendations</div>`;
        html += `<ul class="cr-issues-list">` +
          recs.map(r => `<li>${escapeHtml(r)}</li>`).join('') + `</ul>`;
      }

      document.getElementById('cr-impact-content').innerHTML = html;
      impactBox.classList.remove('hidden');
    } else {
      impactBox.classList.add('hidden');
    }

    _crRenderFeaturesAndAI(data.release_whats_new);
    _crLoadSuggestedSuite();

    // Full markdown report
    document.getElementById('cr-report-text').textContent = data.report || '';

    // Download bar — enable buttons when files are ready. No separate status
    // line any more (removed per product feedback — it just said "Ready to
    // download" next to two already-enabled buttons); a generation failure
    // still surfaces via the button itself staying disabled, with the error
    // in its title for a hover.
    const excelBtn  = document.getElementById('cr-download-excel-btn');
    const wordBtn   = document.getElementById('cr-download-word-btn');
    if (data.excel_file) {
      excelBtn.disabled = false;
      excelBtn.style.opacity = '1';
      excelBtn.style.cursor  = 'pointer';
    } else if (data.excel_error) {
      excelBtn.title = data.excel_error;
    }
    if (data.word_file) {
      wordBtn.disabled = false;
      wordBtn.style.opacity = '1';
      wordBtn.style.cursor  = 'pointer';
    } else if (data.word_error) {
      wordBtn.title = data.word_error;
    }
  }

  // ── Downloads ─────────────────────────────────────────────────

  function crDownloadExcel() {
    if (!_crResult || !_crResult.excel_file) return;
    _openDownload(`/api/config-download?filename=${encodeURIComponent(_crResult.excel_file)}`, _crResult.excel_file);
  }

  function crDownloadWord() {
    if (!_crResult || !_crResult.word_file) return;
    _openDownload(`/api/config-download?filename=${encodeURIComponent(_crResult.word_file)}`, _crResult.word_file);
  }

  // ── New Features + New AI Capabilities ───────────────────────────
  // Reuses core/release_whats_new.py's existing catalog (data/release_features/
  // {release}.json + KNOWN_AI_AGENTS_BY_RELEASE) via data.release_whats_new —
  // never fabricated, never a fresh LLM call. A release with no curated AI-agent
  // entries shows an honest empty state instead of inventing one.

  function _crRenderFeaturesAndAI(rwn) {
    const featBox = document.getElementById('cr-features-box');
    const aiBox = document.getElementById('cr-ai-capabilities-box');
    if (!featBox || !aiBox) return;

    if (!rwn || !rwn.available) {
      featBox.classList.add('hidden');
      aiBox.classList.add('hidden');
      return;
    }

    // Features, grouped by module, each in a collapsible <details> —
    // matches the existing "Full Config Report" collapsible pattern.
    const counts = rwn.counts || { total: 0, opt_in: 0, mandatory: 0 };
    let html = `<div style="font-weight:700;font-size:13px;margin-bottom:10px">
      Release <span style="background:#1e3c78;color:#fff;border-radius:4px;padding:1px 6px;font-size:11px">${escapeHtml(rwn.release)}</span> &nbsp;·&nbsp;
      ${counts.total} feature${counts.total === 1 ? '' : 's'} &nbsp;·&nbsp;
      <span style="color:#b45309">${counts.opt_in} opt-in</span> &nbsp;·&nbsp;
      <span style="color:#166534">${counts.mandatory} mandatory</span>
    </div>`;

    const modules = rwn.modules || {};
    const modNames = Object.keys(modules);
    if (!modNames.length) {
      html += `<div style="font-size:12px;color:var(--ib-text-2)">No catalogued features for this release yet.</div>`;
    } else {
      modNames.forEach(mod => {
        const feats = modules[mod];
        html += `<details style="margin-bottom:6px">
          <summary style="cursor:pointer;font-weight:600;font-size:12px;padding:4px 0">${escapeHtml(mod)} (${feats.length})</summary>
          <div style="display:flex;flex-direction:column;gap:6px;margin:6px 0 4px 4px">`;
        feats.forEach(f => {
          const optIn = !!f.opt_in_required;
          const badgeBg = optIn ? '#fef3c7' : '#dcfce7';
          const badgeColor = optIn ? '#92400e' : '#166534';
          const badgeLabel = optIn ? 'Opt-in' : 'Mandatory';
          const changeType = f.change_type ? f.change_type.charAt(0).toUpperCase() + f.change_type.slice(1) : '';
          html += `<div style="border:1px solid var(--border);border-radius:6px;padding:8px 10px">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">
              <div style="font-weight:600;font-size:12px">${escapeHtml(f.feature_name || '')}</div>
              <div style="display:flex;gap:4px;flex-shrink:0">
                ${changeType ? `<span style="font-size:10px;background:var(--gray-bg);color:var(--ib-text-2);border-radius:10px;padding:1px 8px">${escapeHtml(changeType)}</span>` : ''}
                <span style="font-size:10px;background:${badgeBg};color:${badgeColor};border-radius:10px;padding:1px 8px">${badgeLabel}</span>
              </div>
            </div>
            ${f.description ? `<div style="font-size:11.5px;color:var(--ib-text-2);margin-top:4px;line-height:1.4">${escapeHtml(f.description)}</div>` : ''}
            <div style="font-size:11px;color:#6b6762;margin-top:4px">
              Effort to enable: ${escapeHtml(f.effort || '—')}${f.how_to_enable ? ` &middot; ${escapeHtml(f.how_to_enable)}` : ''}
            </div>
          </div>`;
        });
        html += `</div></details>`;
      });
    }
    document.getElementById('cr-features-content').innerHTML = html;
    featBox.classList.remove('hidden');

    // AI capabilities
    const ai = rwn.ai_summary || {};
    const agents = ai.agents || [];
    let aiHtml = '';
    if (agents.length) {
      const carriedNote = ai.agents_carried_from
        ? ` &middot; carried forward from ${escapeHtml(ai.agents_carried_from)} — still available in ${escapeHtml(rwn.release)}`
        : ` introduced in ${escapeHtml(ai.release || rwn.release)}`;
      aiHtml += `<div style="font-size:12px;margin-bottom:8px">${agents.length} AI agent${agents.length === 1 ? '' : 's'}${carriedNote}${ai.ai_related_feature_count ? ` &middot; ${ai.ai_related_feature_count} additional AI-related feature(s) in the catalog` : ''}</div>`;
      aiHtml += `<div style="display:flex;flex-direction:column;gap:8px">`;
      agents.forEach(a => {
        const riskColor = a.risk_level === 'High' ? '#b91c1c' : a.risk_level === 'Medium' ? '#b45309' : '#15803d';
        aiHtml += `<div style="border:1px solid var(--border);border-radius:6px;padding:8px 10px">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">
            <div style="font-weight:600;font-size:12px">${escapeHtml(a.agent_name || '')} <span style="font-weight:400;color:var(--ib-text-2)">&middot; ${escapeHtml(a.module || '')}</span></div>
            ${a.risk_level ? `<span style="font-size:10px;color:${riskColor};font-weight:600;flex-shrink:0">${escapeHtml(a.risk_level)} risk</span>` : ''}
          </div>
          ${a.description ? `<div style="font-size:11.5px;color:var(--ib-text-2);margin-top:4px;line-height:1.4">${escapeHtml(a.description)}</div>` : ''}
          ${a.enablement ? `<div style="font-size:11px;color:#6b6762;margin-top:4px">Enablement: ${escapeHtml(a.enablement)}</div>` : ''}
        </div>`;
      });
      aiHtml += `</div>`;
    } else {
      aiHtml = `<div style="font-size:12px;color:var(--ib-text-2)">
        No curated AI-agent entries for ${escapeHtml(rwn.release)} yet${ai.ai_related_feature_count ? ` — though ${ai.ai_related_feature_count} feature(s) in the catalog are flagged AI-related` : ' in this release’s catalog'}.
      </div>`;
    }
    document.getElementById('cr-ai-capabilities-content').innerHTML = aiHtml;
    aiBox.classList.remove('hidden');
  }

  // ── Suggested Regression Suite (Demo2 journey) ──────────────────
  // Reuses the existing automation-suites list + run endpoints (same ones the
  // Automation page uses) — no new workflow, no new execution semantics.
  // Demo2-only: every other account never sees this box.

  async function _crLoadSuggestedSuite() {
    const box = document.getElementById('cr-suite-box');
    const triggerBox = document.getElementById('cr-trigger-suite-box');
    if (!box) return;
    if (!_isDemoJourneyAccount()) { box.classList.add('hidden'); if (triggerBox) triggerBox.classList.add('hidden'); return; }

    const projectId = (document.getElementById('cr-project-select') || {}).value || '';
    if (!projectId) { box.classList.add('hidden'); if (triggerBox) triggerBox.classList.add('hidden'); return; }

    try {
      const res = await _apiFetch(`/api/copilot/projects/${projectId}/automation-suites`);
      if (!res.ok) throw new Error();
      const suites = await res.json();
      if (!suites.length) throw new Error('no-real-suite');

      // The suite with the most members is the full regression pack — the one
      // that actually covers the impacted areas shown above.
      const suite = suites.reduce((a, b) => (b.test_count || 0) > (a.test_count || 0) ? b : a);

      document.getElementById('cr-suite-name').textContent = suite.name;
      document.getElementById('cr-suite-desc').textContent =
        `${suite.test_count || 0} tests · covers the impacted areas identified above`;
      document.getElementById('cr-suite-status').textContent = '';
      const btn = document.getElementById('cr-suite-run-btn');
      btn.disabled = false;
      btn.textContent = 'Run Suite';
      btn.onclick = () => crRunSuggestedSuite(projectId, suite.id, suite.name, suite.test_count || 0);
      box.classList.remove('hidden');
      if (triggerBox) triggerBox.classList.add('hidden');
    } catch (e) {
      // No real automation suite for this project yet — say so plainly (see
      // cr-trigger-suite-box). The portal never simulates a run.
      box.classList.add('hidden');
      if (triggerBox) {
        const count = (_crResult && (_crResult.test_cases_count || (_crResult.test_cases || []).length)) || 0;
        document.getElementById('cr-trigger-suite-desc').textContent = count
          ? `${count} test${count === 1 ? '' : 's'} generated from this review ${count === 1 ? 'has' : 'have'} not been executed. Create a regression suite for this project from an Impact Analysis result, then run it from Release coverage and comparison to get real results.`
          : 'Nothing has been executed. Create a regression suite for this project, then run it from Release coverage and comparison.';
        triggerBox.classList.remove('hidden');
      }
    }
  }

  // ── No automation suite linked to this project yet ───────────────────────
  // An earlier version of this box simulated a run (a random 5-10 minute wait,
  // then randomly generated pass/fail results). Those results never happened, so
  // the simulation is gone: with no real suite there is nothing to execute, and
  // the box says so and points at where a real suite is created. (Real suites
  // run through crRunSuggestedSuite() / the Automation page.)

  async function crRunSuggestedSuite(projectId, suiteId, suiteName, testCount) {
    const btn = document.getElementById('cr-suite-run-btn');
    if (!btn || btn.disabled) return;
    if (!await uiConfirm({ title: `Run "${suiteName}" now?`, message: `Tests in this suite: ${testCount}`, confirmLabel: 'Run suite' })) return;

    btn.disabled = true;
    btn.textContent = 'Starting…';
    try {
      const res = await _apiFetch(`/api/copilot/projects/${projectId}/automation-suites/${suiteId}/run`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Failed to start run (${res.status})`);
      btn.textContent = 'Run Started ✓';
      document.getElementById('cr-suite-status').textContent =
        `${data.test_count || testCount} test(s) queued. Track progress on the Automation page.`;
    } catch (e) {
      btn.disabled = false;
      btn.textContent = 'Run Suite';
      showToast(e.message, 'error');
    }
  }

  // ── Error + reset ─────────────────────────────────────────────

  function _crShowError(msg) {
    clearInterval(_crElapsedInt);
    document.getElementById('cr-progress-state').classList.add('hidden');
    document.getElementById('cr-error-msg').textContent = msg;
    document.getElementById('cr-error-state').classList.remove('hidden');
  }

  function crReset() {
    clearInterval(_crElapsedInt);
    _crFile = null;
    _crResult = null;
    const fi = document.getElementById('cr-file-input');
    if (fi) fi.value = '';
    document.getElementById('cr-file-info').classList.add('hidden');
    document.getElementById('cr-drop-text').textContent = 'Drop your Oracle config workbook here';
    document.getElementById('cr-review-btn').disabled = true;
    document.getElementById('cr-btn-note').textContent = 'Upload a config workbook to begin';
    const badge = document.getElementById('cr-score-badge');
    if (badge) badge.style.display = 'none';
    // Demo2 defaults to 26D (see _applyDemo2JourneyDefaults) — every other
    // account keeps the existing 26B default.
    document.getElementById('cr-oracle-release').value = _isDemoJourneyAccount() ? '26D' : '26B';
    document.getElementById('cr-release-notes').value = '';
    document.getElementById('cr-gen-tests').checked = true;
    // Reset download bar
    ['cr-download-excel-btn','cr-download-word-btn'].forEach(id => {
      const b = document.getElementById(id);
      b.disabled = true; b.style.opacity = '.5'; b.style.cursor = 'not-allowed';
    });
    ['cr-results-state','cr-error-state','cr-progress-state'].forEach(id =>
      document.getElementById(id).classList.add('hidden'));
    document.getElementById('cr-idle-state').classList.remove('hidden');
    if (_currentPage === 'config-results') navigateTo('config');
  }

  function crRestoreResult(data) {
    _crResult = data;
    _crSetProgress(100, 'Complete');
    _crShowResults(data, 0);
  }

  Object.assign(window, {
    crOnFileSelected,
    crSelectSampleWorkbook,
    crStartReview,
    crDownloadExcel,
    crDownloadWord,
    crReset,
    crRunSuggestedSuite,
    _crSetSelectedFile,
    _crSetProgress,
    _crShowResults,
    _crShowError,
    crRestoreResult,
  });
})();
