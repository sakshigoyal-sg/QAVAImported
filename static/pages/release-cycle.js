// Quarterly Release Cycle pilot (2026-09-27) — Release Window card + full
// cycle page: Window -> Impact -> Opt-in -> Suite/Run -> Triage -> Sign-off.
//
// Every section here reads real data from the backend routes added this
// pass (core/release_cycle.py, app.py's /release-cycles/* routes) — nothing
// is computed client-side beyond formatting. The whole feature is pilot-
// gated server-side (ENABLE_RELEASE_CYCLE + RELEASE_CYCLE_PILOT_PROJECT_IDS):
// every route 404s for a project not on the allow-list, so rcRenderWindowCard
// below simply hides itself on a 404 rather than showing an error — that IS
// the expected, correct response for every non-pilot project.

let _rcProjectId = null;
let _rcRelease = null;
let _rcCurrent = null; // last /release-cycles/current response

async function _rcApiJson(path, opts) {
  const res = await _apiFetch(path, opts);
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try { const body = await res.json(); detail = body.detail || detail; } catch (e) { /* non-JSON error body */ }
    const err = new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    err.status = res.status;
    err.detail = detail;
    throw err;
  }
  return res.json();
}

// ── Command Center card (compact) ────────────────────────────────────────────

async function rcRenderWindowCard(projectId) {
  const el = document.getElementById('pd-release-cycle-card');
  if (!el) return;
  try {
    const data = await _rcApiJson(`/api/copilot/projects/${projectId}/release-cycles/current`);
    let upcoming = null;
    try {
      const u = await _rcApiJson(`/api/copilot/projects/${projectId}/release-cycles/upcoming`);
      if (u.release !== data.release && u.catalog_available) upcoming = u;
    } catch (err) { /* no upcoming preview available — compact card just omits the line */ }
    _renderCompactCard(el, projectId, data, upcoming);
    // This card is now the live Release Assurance status for this project —
    // the "What You Can Do" strip's own Release Assurance tile would just
    // duplicate it, so keep that tile hidden while this one is showing.
    if (typeof _pdHideReleaseAssuranceTileFallback === 'function') _pdHideReleaseAssuranceTileFallback();
  } catch (err) {
    // 404 = pilot gate off for this project — the correct, silent state for
    // every non-pilot project. Any other error also just hides the card
    // rather than showing a broken widget on the Health Dashboard. Either
    // way, the "What You Can Do" strip's Release Assurance tile is this
    // project's only status entry point, so un-hide it.
    el.classList.add('hidden');
    el.innerHTML = '';
    if (typeof _pdShowReleaseAssuranceTileFallback === 'function') _pdShowReleaseAssuranceTileFallback();
  }
}

function _rcStatusLine(data) {
  const cycle = data.cycle;
  if (data.job_status === 'analyzing' || cycle.status === 'ANALYZING') {
    return { text: `Analyzing Oracle ${data.release} automatically…`, tone: '#0369a1' };
  }
  if (!cycle.impact_job_id) {
    const catalogueCheck = (data.setup_checklist.checks || []).find(c => c.key === 'catalogue_exists');
    if (catalogueCheck && !catalogueCheck.passed) {
      return { text: `Oracle ${data.release} — not yet published by Oracle`, tone: '#7a7572' };
    }
    return { text: `Oracle ${data.release} — setup incomplete, see checklist`, tone: '#b45309' };
  }
  if (data.job_status && data.job_status !== 'complete') {
    return { text: `Oracle ${data.release} analysis: ${data.job_status}`, tone: '#b45309' };
  }
  const suiteNote = data.suite_preview_count != null
    ? `, ${data.suite_preview_count} test(s) suggested for review`
    : '';
  return { text: `Oracle ${data.release} analyzed${suiteNote}`, tone: '#15803d' };
}

function _renderCompactCard(el, projectId, data, upcoming) {
  el.classList.remove('hidden');
  const cycle = data.cycle;
  const status = _rcStatusLine(data);
  const chip = cycle.date_source === 'project_confirmed' ? 'Project confirmed' : 'Standard (Cohort A)';
  const upcomingLine = upcoming ? `
    <div style="font-size:11.5px;color:#b45309;margin-top:6px;">
      Preview available: Oracle ${escapeHtml(upcoming.release)} (${(upcoming.counts || {}).total || 0} features) —
      <a href="javascript:void(0)" onclick="whatsNewOpen('${escapeHtml(upcoming.release)}')">open preview</a>
    </div>` : '';
  el.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:12px;">
      <div>
        <div class="card-title" style="margin-bottom:2px;">Release Window</div>
        <div style="font-size:13px;color:${status.tone};font-weight:600;">${escapeHtml(status.text)}</div>
        <div style="font-size:11.5px;color:var(--ib-text-2);margin-top:4px;">
          Test pod ${escapeHtml(cycle.test_pod_date)} &middot; Production ${escapeHtml(cycle.production_date)}
          &middot; <span style="text-transform:none;">${escapeHtml(chip)}</span>
        </div>
        ${upcomingLine}
      </div>
      <button class="btn-outline" onclick="rcOpen(${projectId})">Open Release Cycle &rarr;</button>
    </div>`;
}

// ── Full page ────────────────────────────────────────────────────────────────

async function rcOpen(projectId) {
  _rcProjectId = projectId;
  navigateTo('release-cycle');
  await rcLoadAndRender();
}

async function rcLoadAndRender() {
  const subtitleEl = document.getElementById('rc-page-subtitle');
  const bodyEl = document.getElementById('rc-body');
  if (subtitleEl) subtitleEl.textContent = 'Loading…';
  if (bodyEl) bodyEl.classList.add('hidden');

  try {
    _rcCurrent = await _rcApiJson(`/api/copilot/projects/${_rcProjectId}/release-cycles/current`);
  } catch (err) {
    if (subtitleEl) subtitleEl.textContent = 'This release cycle is not available.';
    return;
  }
  _rcRelease = _rcCurrent.release;
  if (subtitleEl) subtitleEl.textContent = `Oracle ${_rcRelease}`;
  if (bodyEl) bodyEl.classList.remove('hidden');

  _rcRenderWindow();
  _rcRenderChecklist();
  _rcRenderImpact();
  await Promise.all([
    _rcRenderOptIn(),
    _rcRenderSuiteAndTriage(),
    _rcRenderSignoff(),
    _rcRenderUpcoming(),
  ]);
}

// ── What's upcoming (next, not-yet-live release) ─────────────────────────────
// Deliberately separate from everything above: this project's verified
// Release Cycle state (_rcCurrent) is always built from the most recent
// release Oracle has actually shipped (core.release_calendar.
// current_verified_release()). A newer release's readiness content can be
// real and already ingested ahead of Oracle's own General Availability —
// this card shows that, honestly labeled as a preview, without it ever
// being analyzed or sat on by the verified cycle above.

async function _rcRenderUpcoming() {
  const el = document.getElementById('rc-upcoming-card');
  if (!el) return;
  let data;
  try {
    data = await _rcApiJson(`/api/copilot/projects/${_rcProjectId}/release-cycles/upcoming`);
  } catch (err) {
    el.innerHTML = '';
    return;
  }
  if (data.release === _rcRelease) {
    // The "next" release and the project's verified release are the same
    // code — nothing upcoming to show separately right now.
    el.innerHTML = '';
    return;
  }
  const w = data.window || {};
  const c = data.counts || {};
  const ai = data.ai_summary || {};
  if (!data.catalog_available) {
    el.innerHTML = `
      <div class="card-title">What's Upcoming — Oracle ${escapeHtml(data.release)}</div>
      <div style="font-size:13px;color:var(--ib-text-2);margin-top:6px;">
        Test pod ${escapeHtml(w.test_pod_date || '—')} &middot; Production ${escapeHtml(w.production_date || '—')}
        — not yet published by Oracle.
      </div>`;
    return;
  }
  el.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:12px;">
      <div>
        <div class="card-title">What's Upcoming — Oracle ${escapeHtml(data.release)}</div>
        <div style="font-size:11px;font-weight:700;color:#b45309;text-transform:uppercase;letter-spacing:.03em;margin-top:2px;">Preview &middot; not yet verified against your environment</div>
        <div style="font-size:12.5px;color:var(--ib-text-2);margin-top:6px;">
          Test pod ${escapeHtml(w.test_pod_date || '—')} &middot; Production ${escapeHtml(w.production_date || '—')}
        </div>
        <div style="display:flex;flex-wrap:wrap;gap:16px;font-size:12px;margin-top:10px;">
          <div><strong style="font-size:15px;">${c.total || 0}</strong><br>features</div>
          <div><strong style="font-size:15px;">${c.opt_in || 0}</strong><br>opt-in</div>
          <div><strong style="font-size:15px;">${data.module_count || 0}</strong><br>modules</div>
          <div><strong style="font-size:15px;">${ai.ai_related_feature_count || 0}</strong><br>AI-related</div>
        </div>
      </div>
      <button class="btn-outline" onclick="whatsNewOpen('${escapeHtml(data.release)}')">Open detailed ${escapeHtml(data.release)} preview &rarr;</button>
    </div>`;
}

function _rcRenderWindow() {
  const el = document.getElementById('rc-window-card');
  if (!el) return;
  const cycle = _rcCurrent.cycle;
  const chip = cycle.date_source === 'project_confirmed' ? 'Project confirmed' : 'Standard (Cohort A)';
  el.innerHTML = `
    <div class="card-title">Release Window</div>
    <div style="display:flex;gap:28px;flex-wrap:wrap;margin-top:8px;">
      <div><div style="font-size:10px;font-weight:700;color:#7a7572;text-transform:uppercase">Release</div><div style="font-size:14px;font-weight:600;">Oracle ${escapeHtml(cycle.release)}</div></div>
      <div><div style="font-size:10px;font-weight:700;color:#7a7572;text-transform:uppercase">Test Pod</div><div style="font-size:14px;font-weight:600;">${escapeHtml(cycle.test_pod_date)}</div></div>
      <div><div style="font-size:10px;font-weight:700;color:#7a7572;text-transform:uppercase">Production</div><div style="font-size:14px;font-weight:600;">${escapeHtml(cycle.production_date)}</div></div>
      <div><div style="font-size:10px;font-weight:700;color:#7a7572;text-transform:uppercase">Date Source</div><div style="font-size:14px;font-weight:600;">${escapeHtml(chip)}</div></div>
    </div>
    <div style="margin-top:12px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
      <input type="date" id="rc-confirm-test-pod" class="field-input" style="width:160px;" value="${escapeHtml(cycle.test_pod_date)}" />
      <input type="date" id="rc-confirm-production" class="field-input" style="width:160px;" value="${escapeHtml(cycle.production_date)}" />
      <button class="btn-outline" onclick="_rcConfirmDates()" style="font-size:12px;">Confirm your actual pod dates</button>
    </div>`;
}

async function _rcConfirmDates() {
  const testPod = document.getElementById('rc-confirm-test-pod')?.value;
  const production = document.getElementById('rc-confirm-production')?.value;
  if (!testPod || !production) return;
  try {
    await _rcApiJson(`/api/copilot/projects/${_rcProjectId}/release-cycles/${_rcRelease}/dates`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ test_pod_date: testPod, production_date: production }),
    });
    await rcLoadAndRender();
  } catch (err) {
    alert('Could not confirm dates: ' + err.message);
  }
}

function _rcChecklistBadge(passed) {
  const color = passed ? '#15803d' : '#b45309';
  const label = passed ? 'Ready' : 'Not yet';
  return `<span style="display:inline-block;padding:2px 8px;border-radius:2px;font-size:10px;font-weight:700;background:${color}20;color:${color};border:1px solid ${color}40;">${label}</span>`;
}

function _rcRenderChecklist() {
  const el = document.getElementById('rc-checklist-card');
  if (!el) return;
  const checklist = _rcCurrent.setup_checklist;
  const rows = checklist.checks.map(c => `
    <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-bottom:1px solid var(--border-soft);gap:12px;">
      <div>
        <div style="font-size:13px;font-weight:600;">${escapeHtml(c.label)}${c.blocks_live_only ? ' <span style="font-weight:400;color:var(--ib-text-2);font-size:11px;">(blocks Live runs only)</span>' : ''}</div>
        <div style="font-size:11.5px;color:var(--ib-text-2);">${escapeHtml(c.detail)}</div>
      </div>
      ${_rcChecklistBadge(c.passed)}
    </div>`).join('');
  el.innerHTML = `
    <div class="card-title">Setup Checklist</div>
    <div style="margin-top:6px;">${rows}</div>`;
}

function _rcRenderImpact() {
  const el = document.getElementById('rc-impact-card');
  if (!el) return;
  const cycle = _rcCurrent.cycle;
  const status = _rcStatusLine(_rcCurrent);
  let action = '';
  if (cycle.impact_job_id && _rcCurrent.job_status === 'complete') {
    action = `<button class="btn-primary" onclick="iaDetailInit('${cycle.impact_job_id}')">Open Full Analysis &rarr;</button>`;
  }
  el.innerHTML = `
    <div class="card-title">Impact Analysis</div>
    <div style="font-size:13px;font-weight:600;color:${status.tone};margin:6px 0 10px;">${escapeHtml(status.text)}</div>
    ${action}`;
}

// ── Opt-in decisions ──────────────────────────────────────────────────────────

async function _rcRenderOptIn() {
  const el = document.getElementById('rc-optin-card');
  if (!el) return;
  let data;
  try {
    data = await _rcApiJson(`/api/copilot/projects/${_rcProjectId}/release-cycles/${_rcRelease}/opt-in-decisions`);
  } catch (err) {
    el.innerHTML = `<div class="card-title">Opt-in Decisions</div><div style="font-size:13px;color:var(--ib-text-2);margin-top:6px;">Could not load opt-in features.</div>`;
    return;
  }
  const decisionByFeature = {};
  (data.decisions || []).forEach(d => { decisionByFeature[d.feature_id] = d; });

  const allFeatures = [];
  const modules = (data.opt_in_features || {}).modules || {};
  Object.keys(modules).forEach(mod => modules[mod].forEach(f => allFeatures.push({ ...f, module: mod })));

  if (!allFeatures.length) {
    el.innerHTML = `<div class="card-title">Opt-in Decisions</div><div style="font-size:13px;color:var(--ib-text-2);margin-top:6px;">Oracle ${escapeHtml(_rcRelease)} has no opt-in features in scope — nothing to decide.</div>`;
    return;
  }

  const rows = allFeatures.map(f => {
    const decided = decisionByFeature[f.feature_id];
    const decisionOptions = ['Adopt', 'Defer', 'Not applicable'];
    const select = `<select id="rc-optin-select-${escapeHtml(f.feature_id)}" class="field-input" style="font-size:12px;padding:4px 8px;">
      <option value="">Choose…</option>
      ${decisionOptions.map(o => `<option value="${o}" ${decided && decided.decision === o ? 'selected' : ''}>${o}</option>`).join('')}
    </select>`;
    return `
      <tr>
        <td>${escapeHtml(f.module || '—')}</td>
        <td>${escapeHtml(f.feature_name || f.feature_id)}</td>
        <td>${select}</td>
        <td><input type="text" id="rc-optin-rationale-${escapeHtml(f.feature_id)}" class="field-input" style="font-size:12px;" placeholder="Rationale" value="${escapeHtml((decided && decided.rationale) || '')}" /></td>
        <td><button class="btn-outline" style="font-size:11px;padding:4px 10px;" onclick="_rcSaveOptIn('${escapeHtml(f.feature_id)}')">Save</button></td>
      </tr>`;
  }).join('');

  el.innerHTML = `
    <div class="card-title">Opt-in Decisions (${allFeatures.length})</div>
    <div style="overflow-x:auto;margin-top:8px;">
      <table class="data-table">
        <thead><tr><th>Module</th><th>Feature</th><th>Decision</th><th>Rationale</th><th></th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
    </div>`;
}

async function _rcSaveOptIn(featureId) {
  const decision = document.getElementById(`rc-optin-select-${featureId}`)?.value;
  const rationale = document.getElementById(`rc-optin-rationale-${featureId}`)?.value || '';
  if (!decision) { alert('Choose a decision first.'); return; }
  try {
    await _rcApiJson(`/api/copilot/projects/${_rcProjectId}/release-cycles/${_rcRelease}/opt-in-decisions`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ feature_id: featureId, decision, rationale }),
    });
    await _rcRenderSignoff(); // decisions can change sign-off readiness
  } catch (err) {
    alert('Could not save decision: ' + err.message);
  }
}

// ── Suite / Run / Triage ─────────────────────────────────────────────────────

let _rcSuiteId = null;

async function _rcRenderSuiteAndTriage() {
  const suiteEl = document.getElementById('rc-suite-card');
  const triageEl = document.getElementById('rc-triage-card');
  if (!suiteEl) return;
  _rcSuiteId = _rcCurrent.cycle.suite_id;

  let suites = [];
  try {
    suites = await _rcApiJson(`/api/copilot/projects/${_rcProjectId}/automation-suites`);
  } catch (err) { /* falls through to empty state below */ }

  if (!suites.length) {
    suiteEl.innerHTML = `<div class="card-title">Suite &amp; Run</div><div style="font-size:13px;color:var(--ib-text-2);margin-top:6px;">No automation suite exists for this project yet.</div>`;
    if (triageEl) triageEl.innerHTML = '';
    return;
  }
  const activeSuiteId = _rcSuiteId || suites[0].id;
  const options = suites.map(s => `<option value="${s.id}" ${s.id === activeSuiteId ? 'selected' : ''}>${escapeHtml(s.name)} (${s.test_count} tests)</option>`).join('');

  let modeLine = 'No run tagged to this release cycle yet.';
  let toneColor = '#7a7572';
  try {
    const ops = await _rcApiJson(`/api/copilot/projects/${_rcProjectId}/automation-suites/${activeSuiteId}/operations`);
    if (ops.evidence_distribution && ops.evidence_distribution.total) {
      const dist = ops.evidence_distribution.distribution || {};
      const hasMock = !!dist.MOCK_SIMULATION;
      const hasReal = !!(dist.REAL_EXECUTION_EVIDENCE || dist.REAL_EXECUTION_ATTEMPT || dist.REAL_EXECUTION_FAILURE);
      const mode = hasMock && hasReal ? 'Mixed' : hasReal ? 'Live' : hasMock ? 'Simulated' : 'Not yet run';
      toneColor = mode === 'Live' ? '#15803d' : mode === 'Mixed' ? '#b45309' : mode === 'Simulated' ? '#0369a1' : '#7a7572';
      modeLine = `Last run: ${ops.evidence_distribution.total} test(s) — ${mode}`;
      _rcRenderTriageFromOps(triageEl, ops);
    } else if (triageEl) {
      triageEl.innerHTML = `<div class="card-title">Triage</div><div style="font-size:13px;color:var(--ib-text-2);margin-top:6px;">No run yet for this suite.</div>`;
    }
  } catch (err) { /* leave default modeLine */ }

  suiteEl.innerHTML = `
    <div class="card-title">Suite &amp; Run</div>
    <div style="font-size:13px;font-weight:600;color:${toneColor};margin:6px 0 10px;">${escapeHtml(modeLine)}</div>
    <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
      <select id="rc-suite-select" class="field-input" style="width:auto;">${options}</select>
      <button class="btn-primary" onclick="_rcRunSuite()">Run Suite for This Cycle</button>
    </div>`;
}

function _rcRenderTriageFromOps(triageEl, ops) {
  if (!triageEl) return;
  const groups = (ops.failure_triage || {}).groups || [];
  if (!groups.length) {
    triageEl.innerHTML = `<div class="card-title">Triage</div><div style="font-size:13px;color:#15803d;margin-top:6px;">No failures in the last run.</div>`;
    return;
  }
  const rows = groups.map(g => `
    <tr><td>${escapeHtml(g.cause)}</td><td>${g.count}</td></tr>`).join('');
  triageEl.innerHTML = `
    <div class="card-title">Triage</div>
    <table class="data-table" style="margin-top:8px;"><thead><tr><th>Cause</th><th>Count</th></tr></thead><tbody>${rows}</tbody></table>`;
}

async function _rcRunSuite() {
  const suiteId = document.getElementById('rc-suite-select')?.value;
  if (!suiteId) return;
  try {
    await _rcApiJson(
      `/api/copilot/projects/${_rcProjectId}/automation-suites/${suiteId}/run?release_cycle_id=${_rcCurrent.cycle.id}`,
      { method: 'POST' },
    );
    alert('Suite run queued for this release cycle. Reload the page shortly to see results.');
  } catch (err) {
    alert('Could not start the run: ' + err.message);
  }
}

// ── Sign-off ──────────────────────────────────────────────────────────────────

const _RC_SIGNOFF_ACTIONS = {
  DRAFT: ['EVIDENCE_PENDING', 'NEEDS_REVIEW', 'REJECTED'],
  EVIDENCE_PENDING: ['VALIDATED', 'NEEDS_REVIEW', 'REJECTED'],
  VALIDATED: ['APPROVED', 'NEEDS_REVIEW', 'REJECTED'],
  NEEDS_REVIEW: ['VALIDATED', 'REJECTED'],
  APPROVED: [],
  REJECTED: [],
  SUPERSEDED: [],
};

async function _rcRenderSignoff() {
  const el = document.getElementById('rc-signoff-card');
  if (!el) return;
  let data;
  try {
    data = await _rcApiJson(`/api/copilot/projects/${_rcProjectId}/release-cycles/${_rcRelease}/sign-off`);
  } catch (err) {
    el.innerHTML = `<div class="card-title">Sign-off</div><div style="font-size:13px;color:var(--ib-text-2);margin-top:6px;">Sign-off is not available in this environment.</div>`;
    return;
  }
  const status = data.assessment ? data.assessment.status : 'Not started';
  const gate = data.gate;
  const blockersHtml = gate.blockers.length
    ? `<ul style="margin:8px 0 0 18px;font-size:12.5px;color:var(--ib-text-2);">${gate.blockers.map(b => `<li>${escapeHtml(b.reason)}${b.overridable ? ' (overridable)' : ''}</li>`).join('')}</ul>`
    : `<div style="font-size:12.5px;color:#15803d;margin-top:6px;">No blockers.</div>`;

  const nextActions = _RC_SIGNOFF_ACTIONS[status] || ['DRAFT'];
  const needsOverride = gate.blockers.some(b => b.overridable);
  const buttons = nextActions.map(a => `<button class="btn-outline" style="font-size:12px;" onclick="_rcSignOff('${a}')">${a.replace(/_/g, ' ')}</button>`).join(' ');

  el.innerHTML = `
    <div class="card-title">Sign-off</div>
    <div style="font-size:14px;font-weight:700;margin-top:6px;">Current status: ${escapeHtml(status)}</div>
    ${blockersHtml}
    ${needsOverride ? `<input type="text" id="rc-override-reason" class="field-input" style="margin-top:10px;" placeholder="Override reason (required to proceed past an overridable blocker)" />` : ''}
    <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap;">${buttons}</div>
    <div style="margin-top:12px;">
      <button class="btn-outline" onclick="_rcDownloadEvidencePack()">Download Evidence Pack (.xlsx)</button>
    </div>`;
}

async function _rcSignOff(action) {
  const overrideReason = document.getElementById('rc-override-reason')?.value || '';
  try {
    await _rcApiJson(`/api/copilot/projects/${_rcProjectId}/release-cycles/${_rcRelease}/sign-off/${action}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ override_reason: overrideReason }),
    });
    await _rcRenderSignoff();
  } catch (err) {
    alert('Sign-off action failed: ' + (err.detail ? JSON.stringify(err.detail) : err.message));
  }
}

async function _rcDownloadEvidencePack() {
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_rcProjectId}/release-cycles/${_rcRelease}/evidence-pack`);
    if (!res.ok) throw new Error(`Download failed (${res.status})`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    const cd = res.headers.get('content-disposition') || '';
    const fnMatch = cd.match(/filename[^;=\n]*=["']?([^"'\n;]+)/i);
    a.href = url;
    a.download = fnMatch ? fnMatch[1] : `ReleaseCycleEvidence_${_rcRelease}.xlsx`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  } catch (err) {
    alert('Could not download the evidence pack: ' + err.message);
  }
}
