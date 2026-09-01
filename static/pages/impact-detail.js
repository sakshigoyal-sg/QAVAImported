// Wave 3 Packet 1E — Impact Analysis Detail page.
//
// Read-only. Data sources: GET /api/jobs/{id}/summary (durable stats — the
// same shape /history already computes per row, survives a server restart)
// and GET /download/{id}?format=json (the full persisted analysis — may be
// expired/missing for an old job). iaDetailInit(jobId) is fully
// self-contained: it never requires the caller to have passed cached stats
// (the Map in portal.js is only an optional instant-paint skeleton), and it
// degrades gracefully through three states — full detail, durable-summary
// -only (expired JSON), or not-found — never a blank page or a raw error.
//
// Reuses static/portal.js::iaRenderDetailedView() via its containerId
// parameter for the actual findings sections — no duplicated rendering
// logic. All AI/workbook-derived strings go through the same escapeHtml()
// discipline as the rest of the portal; citation links go through
// safeExternalUrl() (also in portal.js), shared with the live-results view.
//
// Correction pass (independent review, same packet): iaDetailInit() now
// guards every awaited fetch against a stale/superseded call (finding #3 —
// opening job A then quickly job B could previously let A's late response
// overwrite B's already-rendered page) and validates the durable summary's
// job_type/status before treating it as a real impact-analysis result;
// _iaDetailScopeState() now fails closed on malformed/missing provenance
// fields instead of assuming they're arrays (finding #4).

let _iaDetailCurrentJobId = null;

const _IA_SCOPE_COPY = {
  USER_AND_WORKBOOK_SCOPE: 'Scope combines modules you selected and modules detected in your uploaded config workbook.',
  USER_SELECTED_SCOPE: 'Modules you selected for this analysis:',
  WORKBOOK_DETECTED_SCOPE: 'Modules detected in your uploaded config workbook:',
  KB_COVERAGE_PROXY: "No customer scope supplied. Platform KB coverage was used as an analysis proxy; this does not confirm the customer's implemented modules.",
  LEGACY_SCOPED_SOURCE_UNKNOWN: 'Legacy scoped analysis. Scope modules are available, but their original input source was not separately recorded.',
  GENERIC_RELEASE_ANALYSIS: 'Generic release-wide analysis — no client module scope was supplied.',
};

const _IA_ACCEPTED_STATUSES = new Set(['complete', 'completed']);
const _IA_SCOPE_DISPLAY_LIMIT = 25;
// Matches app.py's _SCOPE_PROVENANCE_MAX_LEN — a value the backend sanitizer
// would itself reject as oversized should never render at full length from
// older/hand-edited/corrupted JSON either; this is the frontend's own
// independent enforcement, not a trust of the backend having already done it.
const _IA_SCOPE_VALUE_MAX_LEN = 80;

// Finding #4 — fail-closed coercion for any value that's SUPPOSED to be an
// array of module-name strings but comes from persisted JSON we don't fully
// control (a hand-edited fixture, a future schema change, a corrupted
// file). Never throws; a missing/wrong-typed value silently becomes an
// empty array rather than surfacing "[object Object]" or an exception.
// Deduplicates case-insensitively, caps item count AND (correction pass,
// finding #2) per-string length for display safety — an oversized value
// is truncated with a visible ellipsis marker rather than rendered in full.
function _iaSafeStringArray(value, limit = _IA_SCOPE_DISPLAY_LIMIT, maxLen = _IA_SCOPE_VALUE_MAX_LEN) {
  if (!Array.isArray(value)) return [];
  const seen = new Set();
  const out = [];
  for (const item of value) {
    if (typeof item !== 'string') continue;
    let trimmed = item.trim();
    if (!trimmed) continue;
    if (trimmed.length > maxLen) trimmed = trimmed.slice(0, maxLen) + '…';
    const key = trimmed.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(trimmed);
    if (out.length >= limit) break;
  }
  return out;
}

// Design §3 — the corrected six-state model. Derived ONLY from data already
// present in the persisted analysis (scope_provenance, added by Packet 1E's
// backend change) or its pre-existing client_context.active_modules_source
// — never fabricated, never inferred beyond what these two fields show.
// `analysis` itself may be malformed (finding #4) — every field access
// below is defensive; this function is guaranteed to return a valid state
// object, never throw, for any input shape.
function _iaDetailScopeState(analysis) {
  const safeAnalysis = (analysis && typeof analysis === 'object') ? analysis : {};
  const sp = (safeAnalysis.scope_provenance && typeof safeAnalysis.scope_provenance === 'object')
    ? safeAnalysis.scope_provenance : null;
  const clientContext = (safeAnalysis.client_context && typeof safeAnalysis.client_context === 'object')
    ? safeAnalysis.client_context : {};
  const activeModulesSource = typeof clientContext.active_modules_source === 'string'
    ? clientContext.active_modules_source : '';
  const isKbProxy = activeModulesSource.indexOf('kg_test_coverage') === 0;

  if (sp) {
    const userMods = _iaSafeStringArray(sp.user_selected_modules);
    const wbMods = _iaSafeStringArray(sp.workbook_detected_modules);
    const userUnverified = _iaSafeStringArray(sp.user_selected_unverified_labels);
    const wbUnverified = _iaSafeStringArray(sp.workbook_detected_unverified_labels);
    const result = { userMods, wbMods, userUnverified, wbUnverified };
    if (userMods.length && wbMods.length) return { state: 'USER_AND_WORKBOOK_SCOPE', ...result };
    if (userMods.length) return { state: 'USER_SELECTED_SCOPE', ...result };
    if (wbMods.length) return { state: 'WORKBOOK_DETECTED_SCOPE', ...result };
    if (isKbProxy) return { state: 'KB_COVERAGE_PROXY', ...result };
    return { state: 'GENERIC_RELEASE_ANALYSIS', ...result };
  }
  // No scope_provenance at all — a job run before this packet.
  const empty = { userMods: [], wbMods: [], userUnverified: [], wbUnverified: [] };
  if (activeModulesSource === 'explicit') return { state: 'LEGACY_SCOPED_SOURCE_UNKNOWN', ...empty };
  if (isKbProxy) return { state: 'KB_COVERAGE_PROXY', ...empty };
  return { state: 'GENERIC_RELEASE_ANALYSIS', ...empty };
}

function _iaDetailRenderScopeCard(analysis, container) {
  const { state, userMods, wbMods, userUnverified, wbUnverified } = _iaDetailScopeState(analysis);
  const copy = _IA_SCOPE_COPY[state] || _IA_SCOPE_COPY.GENERIC_RELEASE_ANALYSIS;

  let modulesHtml = '';
  if (state === 'USER_SELECTED_SCOPE' || state === 'USER_AND_WORKBOOK_SCOPE') {
    modulesHtml += `<div style="margin-top:4px;font-size:12px;">Selected: ${userMods.map(escapeHtml).join(', ')}</div>`;
  }
  if (state === 'WORKBOOK_DETECTED_SCOPE' || state === 'USER_AND_WORKBOOK_SCOPE') {
    modulesHtml += `<div style="margin-top:4px;font-size:12px;">Workbook-detected: ${wbMods.map(escapeHtml).join(', ')}</div>`;
  }
  const unverifiedCount = userUnverified.length + wbUnverified.length;
  if (unverifiedCount > 0) {
    modulesHtml += `<div style="margin-top:4px;font-size:11px;color:var(--ib-text-2);">` +
      `${unverifiedCount} label(s) did not resolve to a verified Oracle module and are not shown as confirmed scope.</div>`;
  }

  container.innerHTML = `
    <div class="card-title">Analysis Scope</div>
    <div style="margin-top:6px;font-size:13px;color:var(--ib-text-2);">${escapeHtml(copy)}</div>
    ${modulesHtml}
  `;
}

function _iaDetailRenderStats(stats, container) {
  const s = (stats && typeof stats === 'object') ? stats : {};
  const cards = [
    { value: s.total_impacted_modules || 0, label: 'Modules Impacted', color: '#ea1b3d' },
    { value: s.critical_count || 0, label: 'Critical', color: '#7f1d1d' },
    { value: s.high_severity_count || 0, label: 'High Severity', color: '#b91c1c' },
    { value: s.ai_capabilities_count || 0, label: 'AI Capabilities', color: '#6d28d9' },
    { value: s.opt_in_required_count || 0, label: 'Opt-In Required', color: '#0369a1' },
  ];
  container.innerHTML = cards.map(c =>
    `<div class="stat-card" style="--color:${c.color}"><div class="stat-value">${escapeHtml(String(c.value))}</div><div class="stat-label">${escapeHtml(c.label)}</div></div>`
  ).join('');
}

async function iaDetailInit(jobId) {
  _iaDetailCurrentJobId = jobId;
  navigateTo('impact-detail');

  const subtitleEl   = document.getElementById('ia-detail-page-subtitle');
  const notFoundEl   = document.getElementById('ia-detail-page-notfound');
  const statusEl     = document.getElementById('ia-detail-page-status');
  const statusTextEl = document.getElementById('ia-detail-page-status-text');
  const bodyEl       = document.getElementById('ia-detail-page-body');
  const statsEl      = document.getElementById('ia-detail-page-stats');
  const scopeCardEl  = document.getElementById('ia-detail-page-scope-card');
  const viewEl       = document.getElementById('ia-detail-page-view');
  if (!subtitleEl || !bodyEl) return;

  // Reset from any previously-viewed job before loading this one.
  notFoundEl.classList.add('hidden');
  statusEl.classList.add('hidden');
  bodyEl.classList.add('hidden');
  statsEl.innerHTML = '';
  scopeCardEl.innerHTML = '';
  scopeCardEl.classList.add('hidden');
  viewEl.innerHTML = '';
  subtitleEl.textContent = 'Loading…';

  // Step 1 (optional skeleton only) — instant-paint from cached row
  // context if this call came from a history row that already had it.
  // Never required: iaDetailInit(jobId) works identically with none.
  const cached = _iaHistoryRowContext.get(jobId);
  if (cached && cached.stats) {
    bodyEl.classList.remove('hidden');
    _iaDetailRenderStats(cached.stats, statsEl);
  }

  // Step 2 — always fetch the durable summary, regardless of step 1.
  let summary = null;
  try {
    const res = await _apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/summary`);
    if (res.ok) summary = await res.json();
  } catch (e) { /* network error — summary stays null, handled below */ }

  // Finding #3 — a newer iaDetailInit() call may have started (and even
  // finished) while this fetch was in flight. If the job this response
  // belongs to is no longer the one the user is looking at, drop it
  // silently rather than clobbering whatever B already rendered.
  if (_iaDetailCurrentJobId !== jobId) return;

  if (!summary || summary.job_type !== 'impact_analysis' || !_IA_ACCEPTED_STATUSES.has(summary.status)) {
    // Either genuinely not found/not ours, OR the durable record exists
    // but isn't a completed impact-analysis job — never render another
    // job type's data as if it were an impact analysis.
    bodyEl.classList.add('hidden');
    notFoundEl.classList.remove('hidden');
    subtitleEl.textContent = 'Not available';
    return;
  }

  bodyEl.classList.remove('hidden');
  const s = summary.stats || {};
  // Correction pass, finding #3 — this is assigned via .textContent, which
  // already treats the whole string as plain text (no HTML parsing at
  // all); wrapping the interpolated values in escapeHtml() was redundant
  // AND wrong — it double-encoded them, so a value containing "&" would
  // literally display as "&amp;" instead of "&". Raw values are correct
  // and safe here specifically because the assignment target is
  // .textContent, never .innerHTML.
  subtitleEl.textContent = `Oracle ${s.release_version || '?'} · Overall Risk: ${s.overall_risk || 'Unknown'}`;
  _iaDetailRenderStats(s, statsEl);

  // Step 3 — try the full persisted analysis JSON.
  let analysis = null;
  try {
    const res = await _apiFetch(`/download/${encodeURIComponent(jobId)}?format=json`);
    if (res.ok) {
      const full = await res.json();
      analysis = (full && typeof full === 'object') ? (full.analysis || full) : null;
    }
  } catch (e) { /* expired/network error — analysis stays null, handled below */ }

  // Same stale-response guard as step 2 — this fetch could resolve after
  // the user has already navigated on to a third job.
  if (_iaDetailCurrentJobId !== jobId) return;

  if (analysis && typeof analysis === 'object') {
    _iaDetailRenderScopeCard(analysis, scopeCardEl);
    scopeCardEl.classList.remove('hidden');
    iaRenderDetailedView(analysis, 'ia-detail-page-view');
  } else {
    scopeCardEl.innerHTML = '';
    scopeCardEl.classList.add('hidden');
    viewEl.innerHTML = '';
    statusEl.classList.remove('hidden');
    statusTextEl.textContent =
      'The full stored analysis is no longer available and may have been cleaned up. ' +
      'The stored summary from the original run remains available. ' +
      'Re-run the analysis to regenerate full details.';
  }
}

function iaDetailBack() {
  const ctx = _iaHistoryRowContext.get(_iaDetailCurrentJobId);
  const returnPage = (ctx && ctx.returnPage) || 'history';
  if (returnPage === 'analysis-history') {
    navigateTo('projects');
    if (typeof pdShowTab === 'function') pdShowTab('analysishistory');
  } else {
    navigateTo(returnPage);
  }
}

document.getElementById('ia-detail-page-back-btn')?.addEventListener('click', iaDetailBack);
