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
let _iaDetailCurrentProjectId = null;  // Wave 3 Packet 1G — from the durable summary route

const _IA_SCOPE_COPY = {
  USER_AND_WORKBOOK_SCOPE: 'Scope combines modules you selected and modules detected in your uploaded config workbook.',
  USER_SELECTED_SCOPE: 'Modules you selected for this analysis:',
  WORKBOOK_DETECTED_SCOPE: 'Modules detected in your uploaded config workbook:',
  // Wave 3 Packet 1F — project-derived scope states. Added alongside the
  // evidence-classification engine, which already consumes
  // project_selected_modules; this card must show the same source, not just
  // describe it as "generic" (a real gap found in implementation review).
  PROJECT_SELECTED_SCOPE: "Modules from this project's configured scope:",
  PROJECT_AND_USER_SCOPE: 'Scope combines modules you selected and modules from this project\'s configured scope.',
  PROJECT_AND_WORKBOOK_SCOPE: "Scope combines modules from this project's configured scope and modules detected in your uploaded config workbook.",
  ALL_THREE_SOURCES_SCOPE: "Scope combines modules you selected, modules from this project's configured scope, and modules detected in your uploaded config workbook.",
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
    const projMods = _iaSafeStringArray(sp.project_selected_modules);
    const userUnverified = _iaSafeStringArray(sp.user_selected_unverified_labels);
    const wbUnverified = _iaSafeStringArray(sp.workbook_detected_unverified_labels);
    const projUnverified = _iaSafeStringArray(sp.project_selected_unverified_labels);
    const result = { userMods, wbMods, projMods, userUnverified, wbUnverified, projUnverified };
    const has = { user: userMods.length > 0, wb: wbMods.length > 0, proj: projMods.length > 0 };
    if (has.user && has.wb && has.proj) return { state: 'ALL_THREE_SOURCES_SCOPE', ...result };
    if (has.user && has.proj) return { state: 'PROJECT_AND_USER_SCOPE', ...result };
    if (has.wb && has.proj) return { state: 'PROJECT_AND_WORKBOOK_SCOPE', ...result };
    if (has.user && has.wb) return { state: 'USER_AND_WORKBOOK_SCOPE', ...result };
    if (has.proj) return { state: 'PROJECT_SELECTED_SCOPE', ...result };
    if (has.user) return { state: 'USER_SELECTED_SCOPE', ...result };
    if (has.wb) return { state: 'WORKBOOK_DETECTED_SCOPE', ...result };
    if (isKbProxy) return { state: 'KB_COVERAGE_PROXY', ...result };
    return { state: 'GENERIC_RELEASE_ANALYSIS', ...result };
  }
  // No scope_provenance at all — a job run before this packet.
  const empty = { userMods: [], wbMods: [], projMods: [], userUnverified: [], wbUnverified: [], projUnverified: [] };
  if (activeModulesSource === 'explicit') return { state: 'LEGACY_SCOPED_SOURCE_UNKNOWN', ...empty };
  if (isKbProxy) return { state: 'KB_COVERAGE_PROXY', ...empty };
  return { state: 'GENERIC_RELEASE_ANALYSIS', ...empty };
}

function _iaDetailRenderScopeCard(analysis, container) {
  const { state, userMods, wbMods, projMods, userUnverified, wbUnverified, projUnverified } = _iaDetailScopeState(analysis);
  const copy = _IA_SCOPE_COPY[state] || _IA_SCOPE_COPY.GENERIC_RELEASE_ANALYSIS;
  const showUser = ['USER_SELECTED_SCOPE', 'USER_AND_WORKBOOK_SCOPE', 'PROJECT_AND_USER_SCOPE', 'ALL_THREE_SOURCES_SCOPE'].includes(state);
  const showWb = ['WORKBOOK_DETECTED_SCOPE', 'USER_AND_WORKBOOK_SCOPE', 'PROJECT_AND_WORKBOOK_SCOPE', 'ALL_THREE_SOURCES_SCOPE'].includes(state);
  const showProj = ['PROJECT_SELECTED_SCOPE', 'PROJECT_AND_USER_SCOPE', 'PROJECT_AND_WORKBOOK_SCOPE', 'ALL_THREE_SOURCES_SCOPE'].includes(state);

  let modulesHtml = '';
  if (showUser) {
    modulesHtml += `<div style="margin-top:4px;font-size:12px;">Selected: ${userMods.map(escapeHtml).join(', ')}</div>`;
  }
  if (showWb) {
    modulesHtml += `<div style="margin-top:4px;font-size:12px;">Workbook-detected: ${wbMods.map(escapeHtml).join(', ')}</div>`;
  }
  if (showProj) {
    modulesHtml += `<div style="margin-top:4px;font-size:12px;">Project scope: ${projMods.map(escapeHtml).join(', ')}</div>`;
  }
  const unverifiedCount = userUnverified.length + wbUnverified.length + projUnverified.length;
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

// ─── Wave 3 Packet 1F — per-finding evidence classification ─────────────────
//
// Two distinct, differently-handled cases (binding, do not conflate):
//   - Legacy: the whole job has ZERO findings with an `evidence` key at all
//     (a job run before Packet 1F). Rendered as a single whole-page banner,
//     never a bucket.
//   - Invalid/malformed evidence: a job run AFTER Packet 1F where a specific
//     finding's `evidence` block is present but malformed or carries an
//     unrecognized enum value. Never legacy, never hidden, never classified
//     as Confirmed/Potential/Not Applicable — routes to the cross-cutting
//     Unresolved/Invalid Evidence panel with classification_status =
//     "INVALID_EVIDENCE".
const _IA_RESOLUTION_STATUSES = new Set(['RESOLVED_CONFIG', 'RESOLVED_MODULE', 'RESOLVED_PILLAR', 'UNRESOLVED']);
const _IA_MATCH_STRENGTHS = new Set(['DIRECT_CONFIG_MATCH', 'MODULE_SCOPE_MATCH', 'PILLAR_SCOPE_MATCH', 'NO_MATCH']);
const _IA_APPLICABILITY_STATUSES = new Set(['CONFIRMED_IMPACT', 'REVIEW_REQUIRED', 'POTENTIAL', 'NOT_APPLICABLE']);
const _IA_INTEGRATION_STATUSES = new Set(['NOT_REQUIRED', 'CUSTOMER_CONFIRMED', 'PLATFORM_CATALOG_MATCH', 'REQUIRED_NOT_CONFIRMED']);

// Fail-closed parsing, mirrors _iaSafeStringArray()'s discipline exactly.
// Returns null when the finding has no `evidence` key at all (caller
// distinguishes "legacy, no evidence anywhere" from "this one is broken"
// at the whole-job level, before ever calling this per-finding). Returns
// { classification_status: 'INVALID_EVIDENCE', ... } for a present-but
// -malformed block. Never throws.
function _iaSafeEvidence(finding) {
  const ev = (finding && typeof finding === 'object') ? finding.evidence : null;
  if (!ev || typeof ev !== 'object') return null;

  const resolutionStatus = typeof ev.resolution_status === 'string' ? ev.resolution_status : '';
  const matchStrength = typeof ev.match_strength === 'string' ? ev.match_strength : '';
  const applicabilityStatus = typeof ev.applicability_status === 'string' ? ev.applicability_status : '';
  const wellFormed = _IA_RESOLUTION_STATUSES.has(resolutionStatus) &&
    _IA_MATCH_STRENGTHS.has(matchStrength) &&
    _IA_APPLICABILITY_STATUSES.has(applicabilityStatus);
  if (!wellFormed) {
    return { classification_status: 'INVALID_EVIDENCE', needs_scope_review: true };
  }

  // Stricter than the top-level check above (implementation-review finding):
  // a well-formed top-level triad with a MALFORMED nested `integration` or
  // `customer_scope_evidence` sub-object must also route to INVALID_EVIDENCE
  // — never silently coerced to a default and shown as if it were clean data.
  const integrationPresent = ev.integration !== undefined;
  const integrationWellFormed = !integrationPresent ||
    (ev.integration && typeof ev.integration === 'object' && !Array.isArray(ev.integration) &&
     _IA_INTEGRATION_STATUSES.has(ev.integration.status));
  const scopeEvidencePresent = ev.customer_scope_evidence !== undefined;
  const scopeEvidenceWellFormed = !scopeEvidencePresent ||
    (ev.customer_scope_evidence && typeof ev.customer_scope_evidence === 'object' && !Array.isArray(ev.customer_scope_evidence));
  if (!integrationWellFormed || !scopeEvidenceWellFormed) {
    return { classification_status: 'INVALID_EVIDENCE', needs_scope_review: true };
  }

  const integration = (ev.integration && typeof ev.integration === 'object') ? ev.integration : {};
  const integrationStatus = _IA_INTEGRATION_STATUSES.has(integration.status) ? integration.status : 'NOT_REQUIRED';
  const scopeEvidence = (ev.customer_scope_evidence && typeof ev.customer_scope_evidence === 'object')
    ? ev.customer_scope_evidence : {};

  return {
    classification_status: 'VALID',
    resolution_status: resolutionStatus,
    match_strength: matchStrength,
    applicability_status: applicabilityStatus,
    integration_status: integrationStatus,
    integration_evidence_source: typeof integration.evidence_source === 'string' ? integration.evidence_source : '',
    decision_reason: typeof ev.decision_reason === 'string' ? ev.decision_reason : '',
    matched_provenance_sources: _iaSafeStringArray(scopeEvidence.matched_provenance_sources),
    matched_values: _iaSafeStringArray(scopeEvidence.matched_values),
    linked_coverage_gap_modules: _iaSafeStringArray(ev.linked_coverage_gap_modules),
    needs_scope_review: ev.needs_scope_review === true,
  };
}

function _iaDetailCollectFindings(analysis) {
  const a = (analysis && typeof analysis === 'object') ? analysis : {};
  const mods = Array.isArray(a.impacted_modules) ? a.impacted_modules : [];
  const configs = Array.isArray(a.impacted_configurations) ? a.impacted_configurations : [];
  const integrations = Array.isArray(a.impacted_integrations) ? a.impacted_integrations : [];
  return [...mods, ...configs, ...integrations].filter(f => f && typeof f === 'object');
}

// Human-readable labels for the raw enum values — mirrors this same page's
// own TIER_LABEL/TIER_COLOR pattern (static/portal.js) rather than shipping
// enum constants as a business-facing badge (implementation-review finding).
const _IA_EVIDENCE_BADGE_LABELS = {
  RESOLVED_CONFIG: 'Exact Config Match', RESOLVED_MODULE: 'Module Identified', RESOLVED_PILLAR: 'Pillar Only', UNRESOLVED: 'Unresolved',
  DIRECT_CONFIG_MATCH: 'Direct Config Match', MODULE_SCOPE_MATCH: 'Module In Scope', PILLAR_SCOPE_MATCH: 'Pillar In Scope', NO_MATCH: 'No Scope Match',
  NOT_REQUIRED: 'No Integration', CUSTOMER_CONFIRMED: 'Customer Confirmed', PLATFORM_CATALOG_MATCH: 'Platform Catalog Match', REQUIRED_NOT_CONFIRMED: 'Integration Unconfirmed',
};
const _IA_EVIDENCE_BADGE_COLOR = '#625e5c';

function _iaEvidenceBadge(value) {
  if (!value) return '';
  const label = _IA_EVIDENCE_BADGE_LABELS[value] || value;
  return `<span style="display:inline-block;padding:2px 8px;border-radius:2px;font-size:10px;font-weight:700;` +
    `background:${_IA_EVIDENCE_BADGE_COLOR}15;color:${_IA_EVIDENCE_BADGE_COLOR};border:1px solid ${_IA_EVIDENCE_BADGE_COLOR}40;` +
    `letter-spacing:0.04em;white-space:nowrap;">${escapeHtml(label)}</span>`;
}

function _iaDetailRenderEvidenceBuckets(analysis, bucketsEl, bannerEl) {
  if (!bucketsEl || !bannerEl) return;
  const findings = _iaDetailCollectFindings(analysis);
  const hasAnyEvidenceKey = findings.some(f => f.evidence && typeof f.evidence === 'object');

  if (!hasAnyEvidenceKey) {
    // Legacy — no evidence blocks anywhere in this job. Whole-page banner,
    // not a bucket, never conflated with a per-finding INVALID_EVIDENCE case.
    bannerEl.classList.remove('hidden');
    bucketsEl.innerHTML = '';
    return;
  }
  bannerEl.classList.add('hidden');

  // 4 mutually-exclusive primary buckets, partitioning every classifiable
  // finding exactly once, plus one separate cross-cutting review panel
  // (never added into the primary totals).
  const buckets = { CONFIRMED_IMPACT: [], REVIEW_REQUIRED: [], POTENTIAL: [], NOT_APPLICABLE: [] };
  const reviewPanel = [];

  for (const finding of findings) {
    // We already know (hasAnyEvidenceKey) this JOB is not legacy — so a
    // finding with NO evidence key here is itself an anomaly, not a normal
    // legacy case. Never silently drop it: route to the review panel same
    // as a malformed block, rather than guessing at a bucket.
    const safe = _iaSafeEvidence(finding) || { classification_status: 'INVALID_EVIDENCE', needs_scope_review: true };
    if (safe.classification_status === 'INVALID_EVIDENCE') {
      reviewPanel.push({ finding, safe });
      continue;
    }
    (buckets[safe.applicability_status] || buckets.POTENTIAL).push({ finding, safe });
    if (safe.resolution_status === 'UNRESOLVED') {
      reviewPanel.push({ finding, safe }); // also in "In-Scope but Needs Review" above — intentional, not double-counted in totals
    }
  }

  const findingLabel = (finding) =>
    escapeHtml(String(finding.module_name || finding.module || finding.integration_name || finding.config_area || 'Untitled finding'));

  const integrationCaveat = (safe) => safe.integration_status === 'PLATFORM_CATALOG_MATCH'
    ? `<div style="font-size:11px;color:var(--ib-text-2);margin-top:2px;">${escapeHtml(safe.integration_evidence_source || 'Documented at platform level — not confirmed for this customer.')}</div>`
    : '';

  const rowHtml = ({ finding, safe }) => `
    <div class="card" style="margin-bottom:10px;padding:12px;">
      <div style="font-weight:600;font-size:13px;">${findingLabel(finding)}</div>
      <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;">
        ${_iaEvidenceBadge(safe.resolution_status)}${_iaEvidenceBadge(safe.match_strength)}${_iaEvidenceBadge(safe.integration_status)}
      </div>
      ${integrationCaveat(safe)}
      <div style="font-size:12px;color:var(--ib-text-2);margin-top:6px;">${escapeHtml(safe.decision_reason)}</div>
      ${safe.matched_values.length ? `<div style="font-size:11px;margin-top:4px;">Matched: ${safe.matched_values.map(escapeHtml).join(', ')} (${safe.matched_provenance_sources.map(escapeHtml).join(', ')})</div>` : ''}
      ${safe.linked_coverage_gap_modules.length ? `<div style="font-size:11px;color:var(--ib-text-2);margin-top:4px;">Other coverage gaps in this pillar: ${safe.linked_coverage_gap_modules.map(escapeHtml).join(', ')}</div>` : ''}
    </div>`;

  const invalidRowHtml = ({ finding }) => `
    <div class="card" style="margin-bottom:10px;padding:12px;border-color:#fecaca;">
      <div style="font-weight:600;font-size:13px;">${findingLabel(finding)}</div>
      <div style="font-size:12px;color:#b91c1c;margin-top:6px;">Evidence classification is incomplete or invalid for this finding.</div>
    </div>`;

  const section = (title, emptyMessage, rows) => `
    <div class="card-title" style="margin-top:16px;">${escapeHtml(title)}</div>
    ${rows.length ? rows.map(rowHtml).join('') : `<div style="font-size:13px;color:var(--ib-text-2);padding:8px 0;">${escapeHtml(emptyMessage)}</div>`}
  `;

  bucketsEl.innerHTML = `
    <div class="card-title" style="font-size:16px;">Per-Finding Evidence Classification</div>
    ${section('Confirmed Customer Impact',
      "No findings have confirmed customer impact yet — that requires verified configuration evidence (the exact setup, your configuration value, and a documented match to the release change) that isn't available for this analysis.",
      buckets.CONFIRMED_IMPACT)}
    ${section('In-Scope but Needs Review', 'No items in this category.', buckets.REVIEW_REQUIRED)}
    ${section('Potential Impact', 'No items in this category.', buckets.POTENTIAL)}
    ${section('Not Applicable',
      "No findings were excluded. A finding is only excluded when there's clear evidence it doesn't apply to you — simply not appearing in your selected scope isn't enough evidence on its own.",
      buckets.NOT_APPLICABLE)}
    <div class="card-title" style="margin-top:20px;border-top:1px solid var(--border);padding-top:16px;">
      Unresolved / Invalid Evidence
      <span style="font-weight:400;font-size:12px;color:var(--ib-text-2);">— cross-cutting review panel, not counted in the totals above</span>
    </div>
    ${reviewPanel.length
      ? reviewPanel.map(r => r.safe.classification_status === 'INVALID_EVIDENCE' ? invalidRowHtml(r) : rowHtml(r)).join('')
      : `<div style="font-size:13px;color:var(--ib-text-2);padding:8px 0;">No unresolved scope values or invalid evidence.</div>`}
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

// ─── Packet UX-2 (2026-09-27) — "at a glance" overview ──────────────────────
//
// The raw findings list below (iaRenderDetailedView) is real but unstructured
// at scale — a job with 50+ regression areas and coverage gaps renders as an
// unbroken wall of near-identical cards. Everything in this section restates
// data that section already contains (change_type/severity/risk_score on
// analysis.impacted_modules, plus the backend's own pre-computed `stats`
// object) as a compact dashboard — no new fields, no new computation, never
// fabricated. Reuses the existing _pdKpiCard/_pdDonutCard helpers and
// .pd-kpi-row/.pd-hd-charts/.data-table classes from static/portal.js and
// style.css — same visual language as Project Overview / Automation
// Operations, not a one-off design.

// Closed vocabulary from core/impact_analyzer.py's own LLM prompt schema
// (search "change_type: New Feature|Enhancement|Bug Fix|UI (Redwood)|
// Deprecation|Breaking") — an "Other" bucket catches anything outside it
// rather than silently dropping a module from the composition breakdown.
const _IA_CHANGE_TYPE_TONE = {
  'New Feature': 'green', 'Enhancement': 'blue', 'Bug Fix': 'blue',
  'UI (Redwood)': 'violet', 'Deprecation': 'amber', 'Breaking': 'red',
};
const _IA_CHANGE_TYPE_ICON = {
  'New Feature': '&#10024;', 'Enhancement': '&#128295;', 'Bug Fix': '&#128295;',
  'UI (Redwood)': '&#127912;', 'Deprecation': '&#9888;', 'Breaking': '&#128165;',
};
const _IA_SEVERITY_COLOR = { Critical: '#7f1d1d', High: '#b91c1c', Medium: '#b45309', Low: '#15803d' };

function _iaDetailModuleScopeCount(analysis) {
  const { userMods, wbMods, projMods } = _iaDetailScopeState(analysis);
  const all = new Set([...userMods, ...wbMods, ...projMods].map(m => m.toLowerCase()));
  return all.size;
}

function _iaDetailMetaField(label, value) {
  return `
    <div>
      <div style="font-size:10px;font-weight:700;color:#7a7572;text-transform:uppercase;letter-spacing:.05em">${escapeHtml(label)}</div>
      <div style="font-size:14px;font-weight:600;color:var(--ib-text);margin-top:2px">${escapeHtml(String(value))}</div>
    </div>`;
}

async function _iaDetailRenderMeta(analysis, stats, projectId, metaEl, jobId) {
  if (!metaEl) return;
  const s = (stats && typeof stats === 'object') ? stats : {};
  const scopeCount = _iaDetailModuleScopeCount(analysis);
  const baseFields = [
    ['Release', 'Oracle ' + (analysis.release_version || s.release_version || '?')],
    ['Overall Risk', s.overall_risk || analysis.overall_risk || 'Unknown'],
    ['Modules in Scope', scopeCount || '—'],
    ['Redwood Changes', s.redwood_changes_count != null ? s.redwood_changes_count : 0],
    ['Regression Areas', s.total_regression_areas != null ? s.total_regression_areas : 0],
  ];
  metaEl.innerHTML = baseFields.map(([l, v]) => _iaDetailMetaField(l, v)).join('');
  metaEl.classList.remove('hidden');

  // Project name/client — best-effort from an already-loaded cache first
  // (zero extra requests, the common case after visiting Project Overview),
  // falling back to the same single-project route that page itself uses.
  // Purely cosmetic: prepended once it resolves, page already works without it.
  if (!projectId) return;
  const cache = (typeof _pdProjectsCache !== 'undefined' && Array.isArray(_pdProjectsCache)) ? _pdProjectsCache : [];
  let project = cache.find(p => p && (p.id === projectId || p.project_id === projectId)) || null;
  if (!project) {
    try {
      const res = await _apiFetch(`/api/copilot/projects/${encodeURIComponent(projectId)}`);
      if (res.ok) project = await res.json();
    } catch (e) { /* best-effort — meta strip already works without it */ }
  }
  if (_iaDetailCurrentJobId !== jobId || !project) return;
  metaEl.innerHTML = _iaDetailMetaField('Client', project.client_name || project.name || '—') +
    baseFields.map(([l, v]) => _iaDetailMetaField(l, v)).join('');
}

function _iaOverviewShowAllModules() {
  document.querySelectorAll('.ia-overview-extra-row').forEach(r => r.classList.remove('hidden'));
  const btn = document.getElementById('ia-overview-showall-btn');
  if (btn) btn.remove();
}

function _iaDetailRenderOverview(analysis, stats, container) {
  if (!container) return;
  const modules = Array.isArray(analysis.impacted_modules) ? analysis.impacted_modules : [];
  if (!modules.length) {
    container.innerHTML = '';
    container.classList.add('hidden');
    return;
  }
  const s = (stats && typeof stats === 'object') ? stats : {};

  // Composition by change_type.
  const typeCounts = {};
  for (const m of modules) {
    const t = _IA_CHANGE_TYPE_TONE[m && m.change_type] ? m.change_type : 'Other';
    typeCounts[t] = (typeCounts[t] || 0) + 1;
  }
  const kpiCards = Object.keys(typeCounts).map(t => _pdKpiCard({
    label: t,
    value: typeCounts[t],
    icon: _IA_CHANGE_TYPE_ICON[t] || '&#128203;',
    tone: _IA_CHANGE_TYPE_TONE[t] || 'brand',
    sub: typeCounts[t] === 1 ? '1 module affected' : `${typeCounts[t]} modules affected`,
  })).join('');

  // Severity mix — already-computed backend stats, not re-derived here.
  const sevSegs = [
    { label: 'Critical', value: s.critical_count || 0, color: _IA_SEVERITY_COLOR.Critical },
    { label: 'High', value: s.high_severity_count || 0, color: _IA_SEVERITY_COLOR.High },
    { label: 'Medium', value: s.medium_severity_count || 0, color: _IA_SEVERITY_COLOR.Medium },
    { label: 'Low', value: s.low_severity_count || 0, color: _IA_SEVERITY_COLOR.Low },
  ];
  const totalSev = sevSegs.reduce((sum, seg) => sum + seg.value, 0);
  const donutCard = _pdDonutCard({
    title: 'Severity Mix',
    subtitle: `${totalSev} finding${totalSev === 1 ? '' : 's'} assessed`,
    segments: sevSegs,
    center: { value: totalSev, caption: 'Findings' },
    empty: 'No severity data recorded for this analysis.',
  });

  // Changes by module — one compact table row per module (sorted by the
  // backend's own risk_score, highest first) instead of a full card each;
  // capped to 8 rows with a client-side "show all" expand so nothing the
  // raw findings list has is actually removed, just not dumped by default.
  const sorted = modules.slice().sort((a, b) => (b.risk_score || 0) - (a.risk_score || 0));
  const CAP = 8;
  const sevBadge = (sev) => {
    const color = _IA_SEVERITY_COLOR[sev] || '#3a3842';
    return `<span style="display:inline-block;padding:2px 8px;border-radius:2px;font-size:10px;font-weight:700;background:${color}20;color:${color};border:1px solid ${color}40;">${escapeHtml(sev || '—')}</span>`;
  };
  const tableRows = sorted.map((m, i) => `
    <tr class="${i >= CAP ? 'ia-overview-extra-row hidden' : ''}">
      <td>${escapeHtml(m.module_name || '—')}</td>
      <td>${escapeHtml(m.pillar || '—')}</td>
      <td>${escapeHtml(m.change_type || '—')}</td>
      <td>${sevBadge(m.severity)}</td>
      <td>${escapeHtml(m.effort_estimate || '—')}</td>
    </tr>`).join('');
  const moreCount = Math.max(0, sorted.length - CAP);

  container.innerHTML = `
    <div class="pd-kpi-row">${kpiCards}</div>
    <div class="pd-hd-charts">${donutCard}</div>
    <div class="card" style="margin-top:14px;">
      <div class="card-title" style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;">
        <span>Changes by Module (${sorted.length})</span>
        ${moreCount ? `<button class="btn-ghost" id="ia-overview-showall-btn" onclick="_iaOverviewShowAllModules()" style="font-size:12px;">Show all ${sorted.length} &rarr;</button>` : ''}
      </div>
      <div style="overflow-x:auto;margin-top:8px;">
        <table class="data-table">
          <thead><tr><th>Module</th><th>Pillar</th><th>Type</th><th>Severity</th><th>Effort</th></tr></thead>
          <tbody>${tableRows}</tbody>
        </table>
      </div>
    </div>`;
  container.classList.remove('hidden');
}

// Full findings list (iaRenderDetailedView's output) stays real and
// complete — just collapsed by default behind this toggle, since the
// Overview above already restates its module-level content compactly.
let _iaDetailFullFindingsOpen = false;

function iaDetailToggleFullFindings() {
  _iaDetailFullFindingsOpen = !_iaDetailFullFindingsOpen;
  const viewEl = document.getElementById('ia-detail-page-view');
  const btn = document.getElementById('ia-detail-page-view-toggle-btn');
  if (viewEl) viewEl.classList.toggle('hidden', !_iaDetailFullFindingsOpen);
  if (btn) btn.textContent = _iaDetailFullFindingsOpen
    ? 'Hide full detailed findings ▴'
    : btn.dataset.showLabel || 'Show full detailed findings ▾';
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
  const metaEl       = document.getElementById('ia-detail-page-meta');
  const overviewEl   = document.getElementById('ia-detail-page-overview');
  const scopeCardEl  = document.getElementById('ia-detail-page-scope-card');
  const viewEl       = document.getElementById('ia-detail-page-view');
  const viewToggleEl = document.getElementById('ia-detail-page-view-toggle');
  const viewToggleBtn = document.getElementById('ia-detail-page-view-toggle-btn');
  const evidenceBucketsEl = document.getElementById('ia-detail-page-evidence-buckets');
  const evidenceBannerEl  = document.getElementById('ia-detail-page-evidence-legacy-banner');
  if (!subtitleEl || !bodyEl) return;

  // Reset from any previously-viewed job before loading this one.
  notFoundEl.classList.add('hidden');
  statusEl.classList.add('hidden');
  bodyEl.classList.add('hidden');
  statsEl.innerHTML = '';
  if (metaEl) { metaEl.innerHTML = ''; metaEl.classList.add('hidden'); }
  if (overviewEl) { overviewEl.innerHTML = ''; overviewEl.classList.add('hidden'); }
  scopeCardEl.innerHTML = '';
  scopeCardEl.classList.add('hidden');
  viewEl.innerHTML = '';
  viewEl.classList.add('hidden');
  if (viewToggleEl) viewToggleEl.classList.add('hidden');
  _iaDetailFullFindingsOpen = false;
  if (evidenceBucketsEl) evidenceBucketsEl.innerHTML = '';
  if (evidenceBannerEl) evidenceBannerEl.classList.add('hidden');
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
  _iaDetailCurrentProjectId = summary.project_id || null;
  _iaDetailRenderRegressionSuiteEntry(jobId, _iaDetailCurrentProjectId);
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
    if (metaEl) _iaDetailRenderMeta(analysis, s, _iaDetailCurrentProjectId, metaEl, jobId);
    if (overviewEl) _iaDetailRenderOverview(analysis, s, overviewEl);
    _iaDetailRenderScopeCard(analysis, scopeCardEl);
    scopeCardEl.classList.remove('hidden');
    // Evidence buckets only render in this full-detail state — `evidence`
    // only exists on the full persisted JSON, never on the durable
    // summary-only degrade path below.
    if (evidenceBucketsEl && evidenceBannerEl) {
      _iaDetailRenderEvidenceBuckets(analysis, evidenceBucketsEl, evidenceBannerEl);
    }
    iaRenderDetailedView(analysis, 'ia-detail-page-view');
    // The full findings list stays real and complete — just collapsed by
    // default (see iaDetailToggleFullFindings) since the Overview above
    // already restates its module-level content compactly.
    const findingsCount = _iaDetailCollectFindings(analysis).length
      + (analysis.regression_test_areas || []).length
      + (analysis.recommended_actions || []).length
      + (analysis.ai_capabilities || []).length
      + (analysis.coverage_gaps || []).filter(g => g.status === 'Not Analyzed').length
      + (analysis.deprecated_features || []).length
      + (analysis.redwood_impacts || []).length;
    if (viewToggleEl && viewToggleBtn) {
      viewToggleBtn.dataset.showLabel = `Show full detailed findings (${findingsCount} items) ▾`;
      viewToggleBtn.textContent = viewToggleBtn.dataset.showLabel;
      viewToggleEl.classList.remove('hidden');
    }
  } else {
    scopeCardEl.innerHTML = '';
    scopeCardEl.classList.add('hidden');
    if (metaEl) { metaEl.innerHTML = ''; metaEl.classList.add('hidden'); }
    if (overviewEl) { overviewEl.innerHTML = ''; overviewEl.classList.add('hidden'); }
    if (evidenceBucketsEl) evidenceBucketsEl.innerHTML = '';
    if (evidenceBannerEl) evidenceBannerEl.classList.add('hidden');
    viewEl.innerHTML = '';
    if (viewToggleEl) viewToggleEl.classList.add('hidden');
    statusEl.classList.remove('hidden');
    statusTextEl.textContent =
      'The full stored analysis is no longer available and may have been cleaned up. ' +
      'The stored summary from the original run remains available. ' +
      'Re-run the analysis to regenerate full details.';
  }
}

// Wave 3 Packet 1G — the entry point into the regression-suite review page.
// A job with no project_id gets an explanatory disabled state (regression-
// suite promotion requires a project-scoped job, per the backend's own
// rejection rule) rather than a hidden/missing button.
function _iaDetailRenderRegressionSuiteEntry(jobId, projectId) {
  const el = document.getElementById('ia-detail-page-regression-suite-entry');
  if (!el) return;
  if (!projectId) {
    el.innerHTML = `
      <div class="card" style="background:#fcf8f1;border:1px solid var(--ib-border);">
        <div style="font-size:13px;color:var(--ib-text-2);">
          Regression-suite promotion is unavailable for this analysis — it has no associated project.
          Re-run the analysis from a project to build a regression suite from its predictions.
        </div>
      </div>`;
    return;
  }
  el.innerHTML = `
    <div class="card" style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;">
      <div>
        <div class="card-title" style="margin-bottom:4px;">Regression Suite</div>
        <div style="font-size:13px;color:var(--ib-text-2);">
          Review this analysis's predicted regression tests and promote an approved selection to an executable Automation Suite.
        </div>
      </div>
      <button class="btn-primary ia-rsr-open-btn" data-job-id="${escapeHtml(jobId)}" data-project-id="${escapeHtml(String(projectId))}">Build / Review Regression Suite</button>
    </div>`;
}

// Delegated once (guarded flag, matches _iaDelegatedClickBound's convention
// elsewhere in this file) — never an inline onclick with interpolated
// jobId/projectId values (Packet 1G follow-up review item #3).
let _iaRsrDelegatedClickBound = false;
if (!_iaRsrDelegatedClickBound) {
  document.addEventListener('click', (e) => {
    const btn = e.target.closest('.ia-rsr-open-btn');
    if (btn && typeof rsrOpen === 'function') {
      rsrOpen(btn.dataset.jobId, Number(btn.dataset.projectId));
    }
  });
  _iaRsrDelegatedClickBound = true;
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
