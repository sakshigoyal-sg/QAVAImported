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

function _iaDetailModuleScopeCount(analysis) {
  const { userMods, wbMods, projMods } = _iaDetailScopeState(analysis);
  const all = new Set([...userMods, ...wbMods, ...projMods].map(m => m.toLowerCase()));
  return all.size;
}

// ─── Analysis dashboard (2026-10-03 redesign) ───────────────────────────────
//
// Replaces the Packet UX-2 overview. Everything on it is read from the
// persisted analysis JSON (impacted_modules / _configurations / _integrations,
// opt_in_tracker, ai_capabilities, regression_test_areas, recommended_actions,
// redwood_impacts, deprecated_features, coverage_gaps, citation_tier_summary)
// and counted here, so every number and chart segment clicks through to
// exactly the rows behind it in the explorer below. Nothing is inferred
// beyond grouping; a value the analysis did not state shows as "Not stated".

const _IAD_SEV = ['Critical', 'High', 'Medium', 'Low', 'Unrated'];
const _IAD_SEV_RANK = { Critical: 0, High: 1, Medium: 2, Low: 3, Unrated: 4 };
const _IAD_SEV_COLOR = { Critical: '#7f1d1d', High: '#dc2626', Medium: '#d97706', Low: '#16a34a', Unrated: '#cbd5e1' };
const _IAD_TIER = ['VERIFIED', 'SUPPORTED', 'INFERRED', 'NONE'];
const _IAD_TIER_LABEL = { VERIFIED: 'Verified', SUPPORTED: 'Supported', INFERRED: 'Inferred', NONE: 'No citation' };
const _IAD_TIER_COLOR = { VERIFIED: '#16a34a', SUPPORTED: '#2563eb', INFERRED: '#d97706', NONE: '#cbd5e1' };

// Icon-only download buttons (no "Excel"/"Word" label text in the button
// itself) — the title/aria-label still carry the format for a11y and hover.
const _IAD_ICON = {
  // one smooth document-with-download-arrow glyph; the button label names the format
  download: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 3H7.5A2.5 2.5 0 005 5.5v13A2.5 2.5 0 007.5 21h9a2.5 2.5 0 002.5-2.5V8z"/><path d="M14 3v4a1 1 0 001 1h4"/><path d="M12 11.5v5.5"/><path d="M9.6 14.9L12 17.3l2.4-2.4"/></svg>',
};
const _IAD_DIMS = [
  { key: 'strategic',   label: 'High strategic impact' },
  { key: 'transaction', label: 'High transaction impact' },
  { key: 'financial',   label: 'High financial impact' },
  { key: 'ui',          label: 'Screen changes' },
  { key: 'integration', label: 'Touches integrations' },
  { key: 'ai',          label: 'AI behaviour involved' },
  { key: 'regression',  label: 'Regression risk flagged' },
];
const _IAD_PILLAR_ALIASES = {
  financials: 'Financials', finance: 'Financials', erp: 'Financials',
  scm: 'SCM', 'supply chain': 'SCM', 'supply chain management': 'SCM',
  hcm: 'HCM', 'human capital management': 'HCM', projects: 'Projects',
  procurement: 'Procurement', platform: 'Platform', cx: 'CX',
};
const _IAD_NOT_STATED = 'Not stated';

const iad = { jobId: null, a: null, d: null, scope: [], tab: 'findings', filters: {}, query: {}, drawerReturn: null };

function _iadStr(v) { return v == null ? '' : String(v).trim(); }
// The analyzer's closed change-type vocabulary, with the past-tense
// spellings it sometimes emits folded in, so one kind of change is one bar.
const _IAD_CHANGE_ALIASES = { enhanced: 'Enhancement', deprecated: 'Deprecation', 'new': 'New Feature', 'bug fix': 'Bug Fix', redwood: 'UI (Redwood)' };
function _iadChange(v) { const s = _iadStr(v); return _IAD_CHANGE_ALIASES[s.toLowerCase()] || s; }
function _iadNorm(v) { return _iadStr(v).toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim(); }
function _iadSev(v) {
  const s = _iadStr(v).toLowerCase();
  return _IAD_SEV.find(x => x.toLowerCase() === s) || 'Unrated';
}
function _iadTier(v) { const t = _iadStr(v).toUpperCase(); return _IAD_TIER.includes(t) ? t : 'NONE'; }
function _iadArr(v) { return Array.isArray(v) ? v.filter(x => x && typeof x === 'object') : []; }
function _iadPlural(n, word, many) { return `${n} ${n === 1 ? word : (many || word + 's')}`; }
function _iadHigh(v) { return /^(high|critical)$/i.test(_iadStr(v)); }

function _iadBuild(a) {
  const modules = _iadArr(a.impacted_modules);
  const pillarByModule = {};
  // The analysis's own coverage-gap list maps Oracle module names to pillars,
  // so configurations and integrations that only name a module still group.
  _iadArr(a.coverage_gaps).forEach(g => {
    const n = _iadStr(g.canonical_module).toLowerCase(), p = _iadStr(g.pillar);
    if (n && p) pillarByModule[n] = _IAD_PILLAR_ALIASES[p.toLowerCase()] || p;
  });
  modules.forEach(m => { const n = _iadStr(m.module_name).toLowerCase(); if (n && m.pillar) pillarByModule[n] = _iadStr(m.pillar); });
  const pillarOf = (mod, explicit) => {
    if (_iadStr(explicit)) return _iadStr(explicit);
    const k = _iadStr(mod).toLowerCase();
    if (!k) return _IAD_NOT_STATED;
    if (pillarByModule[k]) return pillarByModule[k];
    if (_IAD_PILLAR_ALIASES[k]) return _IAD_PILLAR_ALIASES[k];
    const prefix = k.split(' - ')[0];
    return _IAD_PILLAR_ALIASES[prefix] || _IAD_NOT_STATED;
  };
  const shortName = (name, pillar) => {
    const p = pillar && pillar !== _IAD_NOT_STATED ? `${pillar} - ` : '';
    return p && name.startsWith(p) ? name.slice(p.length) : name;
  };

  const findings = [
    ...modules.map((m, i) => {
      const name = _iadStr(m.module_name) || 'Untitled module';
      const pillar = pillarOf(name, m.pillar);
      return {
        id: 'm' + i, kind: 'Module', name, short: shortName(name, pillar), module: name, pillar,
        severity: _iadSev(m.severity), change: _iadChange(m.change_type) || _IAD_NOT_STATED,
        tier: _iadTier(m.citation_tier), effort: _iadStr(m.effort_estimate), score: Number(m.risk_score) || 0,
        enablement: _iadStr(m.enablement_type),
        dims: {
          strategic: _iadHigh(m.strategic_impact), transaction: _iadHigh(m.transaction_impact),
          financial: _iadHigh(m.financial_impact), ui: /^(high|medium|critical)$/i.test(_iadStr(m.ui_impact)),
          integration: m.integration_impact === true, ai: m.ai_impact === true, regression: m.regression_risk === true,
        },
        text: [name, m.impact_description, m.severity_justification, (m.key_changes || []).join(' ')].join(' '),
        raw: m,
      };
    }),
    ..._iadArr(a.impacted_configurations).map((c, i) => {
      const name = _iadStr(c.config_area) || 'Untitled configuration';
      return {
        id: 'c' + i, kind: 'Configuration', name, short: name, module: _iadStr(c.module), pillar: pillarOf(c.module),
        severity: _iadSev(c.severity), change: 'Configuration', tier: _iadTier(c.citation_tier), effort: '', score: 0,
        text: [name, c.module, c.description, c.action_required].join(' '), raw: c,
      };
    }),
    ..._iadArr(a.impacted_integrations).map((g, i) => {
      const name = _iadStr(g.integration_name) || 'Untitled integration';
      return {
        id: 'g' + i, kind: 'Integration', name, short: name, module: _iadStr(g.module), pillar: pillarOf(g.module),
        severity: _iadSev(g.severity), change: _iadChange(g.change_type) || 'Integration', tier: _iadTier(g.citation_tier),
        effort: '', score: 0, text: [name, g.module, g.description, g.recommended_action].join(' '), raw: g,
      };
    }),
  ].sort((x, y) => (_IAD_SEV_RANK[x.severity] - _IAD_SEV_RANK[y.severity]) || (y.score - x.score));

  const prioRank = (p) => { const s = _iadStr(p).toLowerCase(); return { p1: 0, immediate: 0, critical: 0, high: 1, p2: 1, medium: 2, p3: 2, low: 3 }[s] ?? 5; };
  const optin = _iadArr(a.opt_in_tracker).map((o, i) => ({
    id: 'o' + i, name: _iadStr(o.feature) || 'Untitled change', module: _iadStr(o.module) || _IAD_NOT_STATED,
    effort: _iadStr(o.effort) || _IAD_NOT_STATED, impact: _iadStr(o.business_impact), action: _iadStr(o.action_required),
    text: [o.feature, o.module, o.business_impact, o.action_required].join(' '), raw: o,
  }));
  const ai = _iadArr(a.ai_capabilities).map((x, i) => ({
    id: 'a' + i, name: _iadStr(x.agent_name) || 'Untitled capability', module: _iadStr(x.module) || _IAD_NOT_STATED,
    enablement: _iadStr(x.enablement) || _IAD_NOT_STATED, risk: _iadStr(x.risk_level) || _IAD_NOT_STATED,
    conflict: x.automation_conflict === true || /^(yes|true)$/i.test(_iadStr(x.automation_conflict)) ? 'Yes' : 'No',
    text: [x.agent_name, x.module, x.description, x.config_required].join(' '), raw: x,
  }));
  // Each regression area and action names the finding that raised it, but
  // not always verbatim ("Payables Agent" for "Financials - Payables Agent
  // for Invoice Ingestion..."). Resolve exact name first, then the finding
  // named in `module`, then a shared leading phrase of at least 8 letters.
  // An area that only names a pillar ("SCM") stays pillar-wide.
  const findFinding = (linked, module) => {
    const l = _iadNorm(linked), m = _iadNorm(module);
    const exact = findings.find(f => _iadNorm(f.name) === l || _iadNorm(f.short) === l)
      || findings.find(f => _iadNorm(f.name) === m);
    if (exact) return exact;
    if (l.length < 8) return null;
    return findings.find(f => { const n = _iadNorm(f.short); return n.length >= 8 && (l.startsWith(n) || n.startsWith(l)); }) || null;
  };
  const regression = _iadArr(a.regression_test_areas).map((r, i) => {
    const f = findFinding(r.linked_finding, r.module);
    return {
    id: 'r' + i, name: _iadStr(r.area) || 'Untitled area', module: _iadStr(r.module) || _IAD_NOT_STATED,
    finding: f ? f.id : '', raisedBy: f ? f.short : 'Pillar wide', pillar: f ? f.pillar : pillarOf(r.module),
    priority: _iadStr(r.priority) || _IAD_NOT_STATED, scope: _iadStr(r.test_scope) || _IAD_NOT_STATED,
    scenarios: _iadArr(r.test_scenarios).length || (Array.isArray(r.test_scenarios) ? r.test_scenarios.length : 0),
    cycles: _iadStr(r.estimated_cycles), linked: _iadStr(r.linked_finding),
    text: [r.area, r.module, r.rationale, r.linked_finding].join(' '), raw: r,
  }; }).sort((x, y) => prioRank(x.priority) - prioRank(y.priority));
  const actions = _iadArr(a.recommended_actions).map((x, i) => {
    const f = findFinding(x.linked_finding, '');
    return {
    id: 'x' + i, aid: _iadStr(x.action_id), name: _iadStr(x.title) || 'Untitled action',
    finding: f ? f.id : '', raisedBy: f ? f.short : _iadStr(x.linked_finding),
    priority: _iadStr(x.priority) || _IAD_NOT_STATED, category: _iadStr(x.category) || _IAD_NOT_STATED,
    owner: _iadStr(x.owner_role) || _IAD_NOT_STATED, effort: _iadStr(x.effort) || _IAD_NOT_STATED,
    due: x.due_before_go_live === true ? 'Before go live' : 'Not stated', linked: _iadStr(x.linked_finding),
    text: [x.action_id, x.title, x.description, x.owner_role, x.linked_finding].join(' '), raw: x,
  }; }).sort((x, y) => prioRank(x.priority) - prioRank(y.priority));
  const changes = [
    ..._iadArr(a.redwood_impacts).map((r, i) => ({
      id: 'w' + i, kind: 'Redwood screen', name: _iadStr(r.feature) || 'Untitled change', module: _iadStr(r.module) || _IAD_NOT_STATED,
      detail: _iadStr(r.ui_change_type) || _IAD_NOT_STATED, when: r.training_required === true ? 'Training needed' : '',
      text: [r.feature, r.module, r.navigation_change].join(' '), raw: r,
    })),
    ..._iadArr(a.deprecated_features).map((r, i) => ({
      id: 'd' + i, kind: 'Deprecation', name: _iadStr(r.feature_name) || 'Untitled feature', module: _iadStr(r.module) || _IAD_NOT_STATED,
      detail: _iadStr(r.deprecation_type) || _IAD_NOT_STATED, when: _iadStr(r.deadline),
      text: [r.feature_name, r.module, r.description, r.replacement].join(' '), raw: r,
    })),
  ];
  const gaps = _iadArr(a.coverage_gaps).map((g, i) => ({
    id: 'p' + i, name: _iadStr(g.canonical_module) || 'Untitled module', pillar: _iadStr(g.pillar) || _IAD_NOT_STATED,
    status: _iadStr(g.status) || _IAD_NOT_STATED, risk: _iadStr(g.risk) || _IAD_NOT_STATED, reason: _iadStr(g.reason),
    text: [g.canonical_module, g.pillar, g.reason, g.recommendation].join(' '), raw: g,
  }));
  return { findings, optin, ai, regression, actions, changes, gaps };
}

// Tab definitions: rows, filterable fields (key, label) and table columns.
function _iadTabs() {
  const d = iad.d;
  const sevPill = (s) => `<span class="iad-sev iad-sev-${s.toLowerCase()}">${escapeHtml(s)}</span>`;
  const tierPill = (t) => `<span class="iad-tier" style="--t:${_IAD_TIER_COLOR[t]}">${escapeHtml(_IAD_TIER_LABEL[t])}</span>`;
  const muted = (v) => v && v !== _IAD_NOT_STATED ? escapeHtml(v) : `<span class="iad-muted">${_IAD_NOT_STATED}</span>`;
  const prio = (p) => `<span class="iad-prio${/^(p1|immediate|critical|high)$/i.test(p) ? ' is-hot' : ''}">${escapeHtml(p)}</span>`;
  return [
    { key: 'findings', label: 'Findings', rows: d.findings,
      intro: 'Every module, configuration and integration this analysis found affected, highest severity first.',
      filters: [['kind', 'Type'], ['scopeLabel', 'Project scope'], ['pillar', 'Pillar'], ['severity', 'Severity'], ['change', 'Change'], ['tier', 'Evidence']],
      cols: [
        { h: 'Finding', c: r => `<div class="iad-name">${escapeHtml(r.short)}</div><div class="iad-sub">${escapeHtml(r.kind)}${r.module && r.kind !== 'Module' ? ' · ' + escapeHtml(r.module) : ''}</div>` },
        { h: 'Pillar', c: r => `${muted(r.pillar)}${r.scopeLabel ? `<div class="iad-sub">${r.inScope ? 'In scope' : 'Outside scope'}</div>` : ''}` },
        { h: 'Change', c: r => muted(r.change) },
        { h: 'Severity', c: r => sevPill(r.severity) },
        { h: 'Evidence', c: r => tierPill(r.tier) },
      ] },
    { key: 'optin', label: 'Opt-in changes', rows: d.optin,
      intro: 'Changes this analysis flagged as needing your team to switch them on. Oracle\'s What\'s New catalogue for the release is a separate list.',
      filters: [['module', 'Module'], ['effort', 'Effort']],
      cols: [
        { h: 'Change', c: r => `<div class="iad-name">${escapeHtml(r.name)}</div><div class="iad-sub iad-clamp">${escapeHtml(r.impact)}</div>` },
        { h: 'Module', c: r => muted(r.module) },
        { h: 'What to do', c: r => `<div class="iad-clamp">${r.action ? escapeHtml(r.action) : '<span class="iad-muted">Not stated</span>'}</div>` },
        { h: 'Effort', c: r => muted(r.effort) },
      ] },
    { key: 'ai', label: 'AI capabilities', rows: d.ai,
      intro: 'AI agents and assistants in this release that touch your modules, and whether they switch on by themselves.',
      filters: [['enablement', 'Enablement'], ['module', 'Module'], ['risk', 'Risk'], ['conflict', 'Automation conflict']],
      cols: [
        { h: 'Capability', c: r => `<div class="iad-name">${escapeHtml(r.name)}</div><div class="iad-sub iad-clamp">${escapeHtml(_iadStr(r.raw.description))}</div>` },
        { h: 'Module', c: r => muted(r.module) },
        { h: 'Enablement', c: r => `<span class="iad-tag${/opt/i.test(r.enablement) ? ' is-violet' : ''}">${escapeHtml(r.enablement)}</span>` },
        { h: 'Risk', c: r => muted(r.risk) },
        { h: 'Automation conflict', c: r => r.conflict === 'Yes' ? '<span class="iad-tag is-amber">Yes</span>' : '<span class="iad-muted">No</span>' },
      ] },
    { key: 'regression', label: 'Regression areas', rows: d.regression,
      intro: 'Where this analysis says to retest before the update reaches production. Each area is tied to the finding that raised it, or to a whole pillar.',
      filters: [['pillar', 'Pillar'], ['raisedBy', 'Raised by'], ['priority', 'Priority'], ['scope', 'Scope']],
      cols: [
        { h: 'Area', c: r => `<div class="iad-name">${escapeHtml(r.name)}</div>` },
        { h: 'Raised by', c: r => r.finding ? escapeHtml(r.raisedBy) : '<span class="iad-muted">Pillar wide</span>' },
        { h: 'Pillar', c: r => muted(r.pillar) },
        { h: 'Priority', c: r => prio(r.priority) },
        { h: 'Scope', c: r => muted(r.scope) },
        { h: 'Scenarios', c: r => `<span class="iad-num">${r.scenarios}</span>` },
      ] },
    { key: 'actions', label: 'Actions', rows: d.actions,
      intro: 'What this analysis recommends your team does, and who owns it.',
      filters: [['priority', 'Priority'], ['category', 'Category'], ['owner', 'Owner']],
      cols: [
        { h: 'Action', c: r => `<div class="iad-name">${escapeHtml(r.name)}</div><div class="iad-sub">${escapeHtml(r.aid)}${r.raisedBy ? ' · raised by ' + escapeHtml(r.raisedBy) : ''}</div>` },
        { h: 'Category', c: r => muted(r.category) },
        { h: 'Owner', c: r => muted(r.owner) },
        { h: 'Priority', c: r => prio(r.priority) },
        { h: 'Due', c: r => muted(r.due) },
      ] },
    { key: 'changes', label: 'Redwood and deprecations', rows: d.changes,
      intro: 'Screens moving to Redwood and features Oracle is retiring.',
      filters: [['kind', 'Type'], ['module', 'Module']],
      cols: [
        { h: 'Change', c: r => `<div class="iad-name">${escapeHtml(r.name)}</div>` },
        { h: 'Type', c: r => `<span class="iad-tag${r.kind === 'Deprecation' ? ' is-amber' : ' is-violet'}">${escapeHtml(r.kind)}</span>` },
        { h: 'Module', c: r => muted(r.module) },
        { h: 'Detail', c: r => muted(r.detail) },
        { h: 'Deadline or note', c: r => muted(r.when) },
      ] },
    { key: 'gaps', label: 'Coverage gaps', rows: d.gaps,
      intro: 'Modules in Oracle\'s catalogue that this analysis did not assess, or that sit outside the analysed scope.',
      filters: [['status', 'Status'], ['pillar', 'Pillar'], ['risk', 'Risk']],
      cols: [
        { h: 'Module', c: r => `<div class="iad-name">${escapeHtml(r.name)}</div>` },
        { h: 'Pillar', c: r => muted(r.pillar) },
        { h: 'Status', c: r => `<span class="iad-tag${/not analy/i.test(r.status) ? ' is-amber' : ''}">${escapeHtml(r.status)}</span>` },
        { h: 'Risk', c: r => muted(r.risk) },
        { h: 'Reason', c: r => `<div class="iad-clamp">${r.reason ? escapeHtml(r.reason) : '<span class="iad-muted">Not stated</span>'}</div>` },
      ] },
  ];
}

function _iadMatches(r, filters, q) {
  for (const [k, v] of Object.entries(filters || {})) {
    if (k === 'sevgroup') { if (!['Critical', 'High'].includes(r.severity)) return false; }
    else if (k === 'dim') { if (!(r.dims && r.dims[v])) return false; }
    else if (k === 'inscope') { if (!r.inScope) return false; }
    else if (String(r[k]) !== v) return false;
  }
  if (q) { const t = (r.text || r.name || '').toLowerCase(); if (!q.toLowerCase().split(/\s+/).every(w => t.includes(w))) return false; }
  return true;
}

function _iadFilterLabel(k, v) {
  if (k === 'sevgroup') return 'Critical and high';
  if (k === 'dim') return (_IAD_DIMS.find(x => x.key === v) || {}).label || v;
  if (k === 'inscope') return 'In project scope';
  if (k === 'tier') return `Evidence: ${_IAD_TIER_LABEL[v] || v}`;
  return v;
}

// ── Charts ──
function _iadLegendBtn(tab, k, v, color, label, count, total) {
  const pct = total ? Math.round((count / total) * 100) : 0;
  return `<button type="button" class="iad-leg" data-iad-filter data-tab="${tab}" data-k="${escapeHtml(k)}" data-v="${escapeHtml(v)}"${count ? '' : ' disabled'}>
    <span class="iad-leg-dot" style="background:${color}"></span><span class="iad-leg-label">${escapeHtml(label)}</span>
    <span class="iad-leg-val">${count}</span><span class="iad-leg-pct">${pct}%</span></button>`;
}

function _iadCard(title, sub, body, extraCls) {
  return `<div class="iad-card${extraCls ? ' ' + extraCls : ''}"><div class="iad-card-head"><div class="iad-card-title">${escapeHtml(title)}</div>
    <div class="iad-card-sub">${escapeHtml(sub)}</div></div>${body}</div>`;
}

function _iadCharts() {
  const d = iad.d, a = iad.a;
  const F = d.findings, total = F.length;
  const count = (rows, fn) => rows.reduce((m, r) => { const k = fn(r); m[k] = (m[k] || 0) + 1; return m; }, {});

  const kinds = count(F, r => r.kind);
  const kindLine = ['Module', 'Configuration', 'Integration'].filter(k => kinds[k]).map(k => _iadPlural(kinds[k], k.toLowerCase())).join(', ');

  // 1. Severity donut
  const sev = count(F, r => r.severity);
  const sevSegs = _IAD_SEV.filter(s => sev[s]).map(s => ({ label: s, value: sev[s], color: _IAD_SEV_COLOR[s] }));
  const sevCard = _iadCard('Severity mix', `The ${total} findings by severity`,
    `<div class="iad-donut-wrap">${QavaDashboardCards.donutSvg(sevSegs, { size: 132, stroke: 16, center: { value: total, caption: 'findings' } })}
     <div class="iad-legend">${_IAD_SEV.filter(s => sev[s]).map(s => _iadLegendBtn('findings', 'severity', s, _IAD_SEV_COLOR[s], s, sev[s], total)).join('')}</div></div>
     <div class="iad-total">${kindLine} &middot; total ${total}</div>`);

  // 2. Findings by pillar, stacked by severity — except when every finding
  // shares the same pillar (a project scoped to one pillar, e.g. Financials
  // only), where a single "Financials: N" bar says nothing useful. Group by
  // module instead in that case (AP, Cash Management, Expenses, ...), which
  // is the breakdown that actually distinguishes the findings.
  const distinctPillars = new Set(F.map(r => r.pillar));
  const groupKey = distinctPillars.size <= 1 ? 'module' : 'pillar';
  const byPillar = {};
  F.forEach(r => { (byPillar[r[groupKey]] = byPillar[r[groupKey]] || { n: 0 })[r.severity] = (byPillar[r[groupKey]][r.severity] || 0) + 1; byPillar[r[groupKey]].n++; });
  const pillars = Object.keys(byPillar).sort((x, y) => (x === _IAD_NOT_STATED) - (y === _IAD_NOT_STATED) || byPillar[y].n - byPillar[x].n);
  const maxP = Math.max(1, ...pillars.map(p => byPillar[p].n));
  const pillarCard = _iadCard('Where the impact lands', `The ${total} findings by ${groupKey}, split by severity`,
    `<div class="iad-bars">${pillars.map(p => `
      <button type="button" class="iad-bar-row" data-iad-filter data-tab="findings" data-k="${groupKey}" data-v="${escapeHtml(p)}">
        <span class="iad-bar-label">${escapeHtml(p)}</span>
        <span class="iad-bar-track"><span class="iad-stack" style="width:${(byPillar[p].n / maxP) * 100}%">${_IAD_SEV.filter(s => byPillar[p][s]).map(s =>
          `<i style="flex:${byPillar[p][s]};background:${_IAD_SEV_COLOR[s]}" title="${s}: ${byPillar[p][s]}"></i>`).join('')}</span></span>
        <span class="iad-bar-val">${byPillar[p].n}</span></button>`).join('')}</div>
     <div class="iad-mini-legend">${_IAD_SEV.filter(s => sev[s]).map(s => `<span><i style="background:${_IAD_SEV_COLOR[s]}"></i>${s}</span>`).join('')}</div>
     <div class="iad-total">Total ${total} findings</div>`);

  // "What kind of change", "Impact profile" and "Evidence behind the
  // findings" used to render here too — removed per product feedback
  // (2026-10-06): this summary row is meant to orient at a glance, and the
  // detailed view below (findings table/tabs) already covers change type,
  // per-module impact dimensions and evidence tier for anyone who needs
  // that depth.

  // Regression areas by pillar: the same pillars as "Where the impact
  // lands", taken from the finding each area was raised by.
  const rp = count(d.regression, r => r.pillar);
  const rPillars = Object.keys(rp).sort((x, y) => (x === _IAD_NOT_STATED) - (y === _IAD_NOT_STATED) || rp[y] - rp[x]);
  const maxR = Math.max(1, ...rPillars.map(p => rp[p]));
  const tied = d.regression.filter(r => r.finding).length;
  const regCard = _iadCard('Where to retest', `${_iadPlural(d.regression.length, 'regression area')} by pillar`,
    d.regression.length ? `<div class="iad-bars">${rPillars.map(p => `
      <button type="button" class="iad-bar-row" data-iad-filter data-tab="regression" data-k="pillar" data-v="${escapeHtml(p)}">
        <span class="iad-bar-label">${escapeHtml(p)}</span>
        <span class="iad-bar-track"><span class="iad-fill is-blue" style="width:${(rp[p] / maxR) * 100}%"></span></span>
        <span class="iad-bar-val">${rp[p]}</span></button>`).join('')}</div>
      <div class="iad-total">${tied} tied to a specific finding, ${d.regression.length - tied} pillar wide &middot; total ${d.regression.length}</div>`
      : '<div class="iad-empty-sm">No regression areas recorded.</div>');

  return `<div class="iad-charts">${sevCard}${pillarCard}${regCard}</div>`;
}

function _iadHero(s, project) {
  const a = iad.a, d = iad.d;
  const release = _iadStr(a.release_version || s.release_version) || '?';
  const risk = _iadSev(s.overall_risk || a.overall_risk);
  const rated = risk !== 'Unrated';
  const mods = d.findings.filter(r => r.kind === 'Module').length;
  const levels = ['Low', 'Medium', 'High', 'Critical'];
  const lvl = levels.indexOf(risk);
  const meter = `<div class="iad-meter" aria-label="Overall risk ${escapeHtml(risk)}">
      ${levels.map((l, i) => `<span class="${i <= lvl ? 'on' : ''}" style="--c:${_IAD_SEV_COLOR[l]}"></span>`).join('')}</div>
    <div class="iad-meter-labels">${levels.map(l => `<span class="${l === risk ? 'on' : ''}">${l}</span>`).join('')}</div>`;
  const date = _iadStr(a.analysis_date);
  const when = fmtDate(date);
  const pid = _iaDetailCurrentProjectId;
  return `
    <div class="iad-hero iad-tone-${risk.toLowerCase()}">
      <div class="iad-hero-main">
        <div class="iad-eyebrow">Oracle ${escapeHtml(release)}${when ? ` &middot; Analysed ${escapeHtml(when)}` : ''}${project ? ` &middot; ${escapeHtml(project.client_name || project.name || '')}` : ''}</div>
        <h2 class="iad-title">${rated ? `${escapeHtml(risk)} release risk` : 'Release impact'} across ${mods} impacted module${mods === 1 ? '' : 's'}</h2>
        <div class="iad-hero-actions">
          ${pid ? `<button class="btn-primary ia-rsr-open-btn" data-job-id="${escapeHtml(iad.jobId)}" data-project-id="${escapeHtml(String(pid))}">Build regression suite &rarr;</button>` : ''}
          <button class="btn-outline" onclick="whatsNewOpen(${jsArg(release)})">What's New in ${escapeHtml(release)}</button>
          <button class="btn-outline iad-dl-btn" onclick="iadDownload('excel')" title="Download the Excel report">${_IAD_ICON.download}<span>Excel</span></button>
          <button class="btn-outline iad-dl-btn" onclick="iadDownload('word')" title="Download the Word report">${_IAD_ICON.download}<span>Word</span></button>
        </div>
      </div>
      <div class="iad-hero-side">
        <div class="iad-risk">
          <div class="iad-risk-k">Overall risk</div>
          <div class="iad-risk-v">${escapeHtml(risk)}</div>
          ${meter}
        </div>
      </div>
    </div>`;
}

// Best effort: the projects cache first, then the single-project route.
// The page renders without it.
async function _iaDetailProject(projectId) {
  if (!projectId) return null;
  const cache = (typeof _pdProjectsCache !== 'undefined' && Array.isArray(_pdProjectsCache)) ? _pdProjectsCache : [];
  const hit = cache.find(p => p && (p.id === projectId || p.project_id === projectId));
  if (hit) return hit;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${encodeURIComponent(projectId)}`);
    if (res.ok) return await res.json();
  } catch (e) { /* best effort */ }
  return null;
}

// The scope the analysis ran against (user, workbook and project sources),
// by name. Usually pillars ("SCM", "Finance"), sometimes modules.
function _iadScopeNames(a) {
  try {
    const { userMods, wbMods, projMods } = _iaDetailScopeState(a);
    const seen = new Set();
    return [...projMods, ...userMods, ...wbMods].filter(m => { const k = m.toLowerCase(); return seen.has(k) ? false : seen.add(k); });
  } catch (e) { return []; }
}

// A finding is in scope when its pillar or its module is one the analysis
// was scoped to ("Finance" and "Financials" are the same pillar).
function _iadMarkScope(findings, scope) {
  const pillars = new Set(), modules = new Set();
  scope.forEach(n => {
    const k = n.toLowerCase();
    pillars.add((_IAD_PILLAR_ALIASES[k] || n).toLowerCase());
    modules.add(k);
  });
  findings.forEach(f => {
    f.inScope = pillars.has(f.pillar.toLowerCase()) || modules.has(f.module.toLowerCase()) || modules.has(f.short.toLowerCase());
    f.scopeLabel = !scope.length ? '' : (f.inScope ? 'In project scope' : 'Outside project scope');
  });
}

function _iadKpis(s) {
  const d = iad.d;
  const hot = d.findings.filter(r => r.severity === 'Critical' || r.severity === 'High').length;
  const crit = d.findings.filter(r => r.severity === 'Critical').length;
  const aiOpt = d.ai.filter(r => /opt/i.test(r.enablement)).length;
  const aiSetup = d.ai.filter(r => !/opt/i.test(r.enablement) && /setup|configur|required/i.test(String(r.enablement).replace(/available by default[^)]*\)?/i, ''))).length;
  const aiDefault = d.ai.length - aiOpt - aiSetup;
  const p1 = d.regression.filter(r => /^(p1|immediate|critical|high)$/i.test(r.priority)).length;
  const due = d.actions.filter(r => r.due === 'Before go live').length;
  const I = {
    grid: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>',
    alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    toggle: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="1" y="6" width="22" height="12" rx="6"/><circle cx="16" cy="12" r="3"/></svg>',
    spark: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 17l.8 2.2L22 20l-2.2.8L19 23l-.8-2.2L16 20l2.2-.8z"/></svg>',
    repeat: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 014-4h14"/><polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 01-4 4H3"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 01-2 2H5a2 2 0 01-2-2V5a2 2 0 012-2h11"/></svg>',
  };
  const tile = (o) => `
    <button type="button" class="iad-kpi iad-kpi-${o.tone}" ${o.attr}>
      <span class="iad-kpi-icon">${o.icon}</span>
      <span class="iad-kpi-body"><span class="iad-kpi-label">${escapeHtml(o.label)}</span>
      <span class="iad-kpi-value">${o.value}</span><span class="iad-kpi-sub">${escapeHtml(o.sub)}</span></span></button>`;
  const optNames = new Set(d.optin.map(r => _iadNorm(r.name)));
  const aiInOptin = d.ai.filter(r => /opt/i.test(r.enablement) && optNames.has(_iadNorm(r.name))).length;
  const regFindings = new Set(d.regression.map(r => r.finding).filter(Boolean)).size;
  const actFindings = new Set(d.actions.map(r => r.finding).filter(Boolean)).size;
  return `<div class="iad-kpis">${[
    tile({ tone: 'brand', icon: I.grid, label: 'Findings', value: d.findings.length,
      sub: d.findings.length ? `across this release` : 'nothing recorded', attr: 'data-iad-tab="findings" data-iad-reset' }),
    tile({ tone: hot ? 'red' : 'green', icon: I.alert, label: crit ? 'Critical or high' : 'High severity', value: hot,
      sub: `${hot} of ${_iadPlural(d.findings.length, 'finding')}`,
      attr: 'data-iad-filter data-tab="findings" data-k="sevgroup" data-v="1"' }),
    tile({ tone: 'violet', icon: I.toggle, label: 'Opt-in changes', value: d.optin.length,
      sub: aiInOptin ? `your team switches on · includes ${aiInOptin} AI ${aiInOptin === 1 ? 'capability' : 'capabilities'}` : 'your team decides whether to switch on',
      attr: 'data-iad-tab="optin"' }),
    tile({ tone: 'violet', icon: I.spark, label: 'AI capabilities', value: d.ai.length,
      sub: `${aiDefault} available by default, ${aiSetup} setup required, ${aiOpt} opt-in`, attr: 'data-iad-tab="ai"' }),
    tile({ tone: 'blue', icon: I.repeat, label: 'Regression areas', value: d.regression.length,
      sub: `from ${_iadPlural(regFindings, 'finding')} · ${p1} top priority`, attr: 'data-iad-tab="regression"' }),
    tile({ tone: 'amber', icon: I.check, label: 'Actions', value: d.actions.length,
      sub: `from ${_iadPlural(actFindings, 'finding')}${due ? ` · ${due === d.actions.length ? 'all' : due} before go live` : ''}`, attr: 'data-iad-tab="actions"' }),
  ].join('')}</div>`;
}

// ── Explorer (tabs + filters + table) ──
function _iadExplorer() {
  return `<section class="iad-explorer" id="iad-explorer">
    <div class="iad-tabs" role="tablist">${_iadTabs().map(t => `
      <button type="button" role="tab" class="iad-tab${t.key === iad.tab ? ' is-active' : ''}" data-iad-tab="${t.key}" aria-selected="${t.key === iad.tab}">
        ${escapeHtml(t.label)} <span class="iad-tab-n">${t.rows.length}</span></button>`).join('')}</div>
    <div id="iad-tab-body"></div>
  </section>`;
}

function _iadPaintTab() {
  const body = document.getElementById('iad-tab-body');
  if (!body) return;
  const t = _iadTabs().find(x => x.key === iad.tab);
  const f = iad.filters[t.key] || {};
  const q = iad.query[t.key] || '';
  const options = (k) => [...new Set(t.rows.map(r => String(r[k] ?? '')).filter(Boolean))].sort((x, y) =>
    k === 'severity' ? _IAD_SEV_RANK[x] - _IAD_SEV_RANK[y] : x.localeCompare(y));
  const selects = t.filters.map(([k, label]) => {
    const opts = options(k);
    if (opts.length < 2 && !f[k]) return '';
    return `<label class="iad-select"><span>${escapeHtml(label)}</span>
      <select data-iad-select="${k}"><option value="">All</option>${opts.map(o =>
        `<option value="${escapeHtml(o)}"${f[k] === o ? ' selected' : ''}>${escapeHtml(k === 'tier' ? (_IAD_TIER_LABEL[o] || o) : o)}</option>`).join('')}</select></label>`;
  }).join('');
  const chips = Object.entries(f).filter(([k]) => k === 'sevgroup' || k === 'dim' || k === 'inscope').map(([k, v]) =>
    `<button type="button" class="iad-chip" data-iad-unfilter="${k}">${escapeHtml(_iadFilterLabel(k, v))} <span aria-hidden="true">&times;</span></button>`).join('');
  const active = Object.keys(f).length || q;
  body.innerHTML = `
    <div class="iad-intro">${escapeHtml(t.intro)}</div>
    <div class="iad-toolbar">
      <input type="search" class="iad-search" id="iad-search" placeholder="Search ${escapeHtml(t.label.toLowerCase().replace(/\bai\b/, 'AI'))}" value="${escapeHtml(q)}" aria-label="Search ${escapeHtml(t.label)}">
      ${selects}${chips}
      ${active ? '<button type="button" class="iad-link" data-iad-clear>Clear filters</button>' : ''}
    </div>
    <div id="iad-table"></div>`;
  _iadPaintTable();
}

function _iadPaintTable() {
  const el = document.getElementById('iad-table');
  if (!el) return;
  const t = _iadTabs().find(x => x.key === iad.tab);
  const rows = t.rows.filter(r => _iadMatches(r, iad.filters[t.key], iad.query[t.key]));
  if (!t.rows.length) { el.innerHTML = `<div class="iad-empty">This analysis recorded no ${escapeHtml(t.label.toLowerCase())}.</div>`; return; }
  if (!rows.length) { el.innerHTML = `<div class="iad-empty">Nothing matches these filters.</div>`; return; }
  el.innerHTML = `
    <div class="iad-count">Showing ${rows.length} of ${t.rows.length}</div>
    <div class="iad-table-wrap"><table class="iad-table">
      <thead><tr>${t.cols.map(c => `<th>${escapeHtml(c.h)}</th>`).join('')}<th aria-label="Open"></th></tr></thead>
      <tbody>${rows.map(r => `<tr data-iad-row="${r.id}" tabindex="0">${t.cols.map(c => `<td>${c.c(r)}</td>`).join('')}
        <td class="iad-chev" aria-hidden="true">&rsaquo;</td></tr>`).join('')}</tbody>
    </table></div>`;
}

function iadShowTab(tab, scroll) {
  if (!iad.d) return;
  iad.tab = tab;
  document.querySelectorAll('.iad-tab').forEach(b => {
    const on = b.dataset.iadTab === tab;
    b.classList.toggle('is-active', on);
    b.setAttribute('aria-selected', on);
  });
  _iadTabsA11y();
  _iadPaintTab();
  if (scroll) document.getElementById('iad-explorer')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

async function iadDownload(fmt) {
  if (!iad.jobId) return;
  try {
    const res = await _apiFetch(`/download/${encodeURIComponent(iad.jobId)}?format=${fmt}`);
    if (!res.ok) throw new Error(res.status === 404 ? 'This report file is no longer available. Re-run the analysis to regenerate it.' : `Download failed (${res.status})`);
    const blob = await res.blob();
    const cd = res.headers.get('content-disposition') || '';
    const m = cd.match(/filename="?([^";]+)"?/i);
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = m ? m[1] : `release-impact-${iad.jobId}.${fmt === 'word' ? 'docx' : 'xlsx'}`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  } catch (e) {
    if (typeof showToast === 'function') showToast(e.message, 'error'); else alert(e.message);
  }
}

// ── Drawer ──
function _iadSection(title, html) {
  return html ? `<section class="iad-dsec"><h4>${escapeHtml(title)}</h4>${html}</section>` : '';
}
function _iadKv(pairs) {
  const rows = pairs.filter(([, v]) => v !== undefined && v !== null && _iadStr(v) !== '');
  return rows.length ? `<dl class="iad-kv">${rows.map(([k, v]) => `<div><dt>${escapeHtml(k)}</dt><dd>${typeof v === 'boolean' ? (v ? 'Yes' : 'No') : escapeHtml(_iadStr(v))}</dd></div>`).join('')}</dl>` : '';
}
function _iadPara(v) { const s = _iadStr(v); return s ? `<p class="iad-para">${escapeHtml(s)}</p>` : ''; }
function _iadList(v) {
  const xs = Array.isArray(v) ? v.map(x => typeof x === 'string' ? x : (x && (x.name || x.title || x.scenario || x.description)) || '').filter(Boolean) : [];
  return xs.length ? `<ul class="iad-ul">${xs.map(x => `<li>${escapeHtml(String(x))}</li>`).join('')}</ul>` : '';
}
function _iadSource(raw) {
  let link = safeExternalUrl(raw.source_citation);
  // Only Oracle documentation is shown as a source. Analyses saved before this rule may cite a video
  // or another site; treat those as uncited rather than showing them.
  const oracleHost = (h) => h === 'oracle.com' || h.endsWith('.oracle.com');
  const offSite = !!link && !oracleHost(link.hostname.toLowerCase());
  if (offSite) link = null;
  const snippet = offSite ? '' : _iadStr(raw.source_snippet);
  const conf = !offSite && typeof raw.citation_confidence === 'number' ? `${Math.round(raw.citation_confidence * 100)}% match to the cited page` : '';
  const tier = !offSite && raw.citation_tier ? _IAD_TIER_LABEL[_iadTier(raw.citation_tier)] : '';
  if (!link && !snippet && !tier) return '<p class="iad-para iad-muted">No Oracle source was cited for this item.</p>';
  return `${link ? `<a class="iad-src" href="${escapeHtml(link.href)}" target="_blank" rel="noopener noreferrer">${escapeHtml(link.hostname)} &nearr;</a>` : (raw.source_citation ? `<p class="iad-para">${escapeHtml(_iadStr(raw.source_citation))}</p>` : '')}
    ${tier || conf ? `<div class="iad-sub">${escapeHtml([tier && `Evidence: ${tier}`, conf].filter(Boolean).join(' · '))}</div>` : ''}
    ${snippet ? `<blockquote class="iad-quote">${escapeHtml(snippet)}</blockquote>` : ''}`;
}
function _iadRelated(findingId) {
  if (!findingId) return '';
  const reg = iad.d.regression.filter(r => r.finding === findingId);
  const act = iad.d.actions.filter(r => r.finding === findingId);
  const item = (r, label) => `<li><button type="button" class="iad-rel" data-iad-row="${r.id}">${escapeHtml(r.name)}<span>${escapeHtml(label)}</span></button></li>`;
  return [
    reg.length ? _iadSection(`Regression areas (${reg.length})`, `<ul class="iad-rel-list">${reg.map(r => item(r, r.priority)).join('')}</ul>`) : '',
    act.length ? _iadSection(`Actions (${act.length})`, `<ul class="iad-rel-list">${act.map(r => item(r, r.priority)).join('')}</ul>`) : '',
  ].join('');
}

// AI capabilities, Redwood screens and deprecations aren't tied to a
// specific finding id (only Module/Configuration findings have one), but
// they always carry the module they affect — so related regression areas
// and actions for THAT module are still real, useful cross-links, just
// resolved by module name instead of finding id.
function _iadRelatedByModule(module, excludeRowId) {
  if (!module || module === _IAD_NOT_STATED) return '';
  const norm = _iadNorm(module);
  const reg = iad.d.regression.filter(r => r.id !== excludeRowId && _iadNorm(r.module) === norm);
  const act = iad.d.actions.filter(r => r.id !== excludeRowId && _iadNorm(r.linked || '') === norm);
  const item = (r, label) => `<li><button type="button" class="iad-rel" data-iad-row="${r.id}">${escapeHtml(r.name)}<span>${escapeHtml(label)}</span></button></li>`;
  return [
    reg.length ? _iadSection(`Regression areas for ${_iadStr(module)} (${reg.length})`, `<ul class="iad-rel-list">${reg.map(r => item(r, r.priority)).join('')}</ul>`) : '',
    act.length ? _iadSection(`Actions for ${_iadStr(module)} (${act.length})`, `<ul class="iad-rel-list">${act.map(r => item(r, r.priority)).join('')}</ul>`) : '',
  ].join('');
}

function _iadDrawerContent(r) {
  const x = r.raw;
  const tag = (t, cls) => t ? `<span class="iad-tag${cls ? ' ' + cls : ''}">${escapeHtml(t)}</span>` : '';
  if (r.id[0] === 'm' || r.id[0] === 'c' || r.id[0] === 'g') {
    const ev = _iaSafeEvidence(x);
    const impact = r.kind === 'Module' ? _iadKv([
      ['Strategic', x.strategic_impact], ['Transactions', x.transaction_impact], ['Financial', x.financial_impact],
      ['Screens', x.ui_impact], ['Integrations', typeof x.integration_impact === 'boolean' ? x.integration_impact : x.integration_impact],
      ['AI behaviour', x.ai_impact], ['Regression risk', x.regression_risk],
    ]) : '';
    return {
      title: r.name,
      tags: `<span class="iad-sev iad-sev-${r.severity.toLowerCase()}">${escapeHtml(r.severity)}</span>${tag(r.kind)}${r.pillar !== _IAD_NOT_STATED ? tag(r.pillar) : ''}${r.change !== _IAD_NOT_STATED && r.change !== r.kind ? tag(r.change) : ''}`,
      body: [
        _iadSection('What changes', _iadPara(x.impact_description || x.description)),
        _iadSection('Why this severity', _iadPara(x.severity_justification)),
        _iadSection('Key changes', _iadList(x.key_changes)),
        _iadSection('Affected features', _iadList(x.affected_features)),
        _iadSection('Impact profile', impact + (x.regression_risk_reason ? _iadPara(x.regression_risk_reason) : '')),
        _iadSection('What to do', _iadPara(x.action_required || x.recommended_action)),
        _iadSection('Enablement and effort', _iadKv([
          ['Enablement', x.enablement_type], ['Opt in required', typeof x.opt_in_required === 'boolean' ? x.opt_in_required : ''],
          ['Effort', x.effort_estimate], ['Module', r.kind !== 'Module' ? x.module : ''],
          ['Affected systems', Array.isArray(x.affected_systems) ? x.affected_systems.join(', ') : x.affected_systems],
          ['Navigation', x.navigation_path],
        ])),
        ev && ev.classification_status === 'VALID' ? _iadSection('Does it apply to this project', _iadKv([
          ['Classification', { CONFIRMED_IMPACT: 'Confirmed impact', REVIEW_REQUIRED: 'In scope, needs review', POTENTIAL: 'Potential impact', NOT_APPLICABLE: 'Not applicable' }[ev.applicability_status]],
          ['Scope match', _IA_EVIDENCE_BADGE_LABELS[ev.match_strength]],
        ]) + _iadPara(ev.decision_reason)) : '',
        _iadRelated(r.id),
        _iadSection('Source', _iadSource(x)),
      ].join(''),
    };
  }
  if (r.id[0] === 'o') return {
    title: r.name, tags: tag('Opt in', 'is-violet') + tag(r.module),
    body: [
      _iadSection('Business impact', _iadPara(x.business_impact)),
      _iadSection('What to do', _iadPara(x.action_required)),
      _iadSection('Details', _iadKv([['Module', x.module], ['Effort', x.effort], ['Depends on', x.upgrade_dependency]])),
      _iadSection('Source', _iadSource(x)),
    ].join(''),
  };
  if (r.id[0] === 'a') return {
    title: r.name, tags: tag(r.enablement, /opt/i.test(r.enablement) ? 'is-violet' : '') + tag(r.module),
    body: [
      _iadSection('What it does', _iadPara(x.description)),
      _iadSection('Business benefit', _iadPara(x.business_benefit)),
      _iadSection('How to enable', _iadList(x.how_to_enable) || _iadPara(typeof x.config_required === 'boolean' ? (x.config_required ? 'Setup required — see Source.' : 'No additional setup needed.') : x.config_required)),
      _iadSection('Access', _iadKv([['Required role / duty', x.access_role], ['Risk', x.risk_level], ['Conflicts with existing automation', x.automation_conflict || r.conflict]])),
      _iadRelatedByModule(r.module, r.id),
      _iadSection('Source', _iadSource(x)),
    ].join(''),
  };
  if (r.id[0] === 'r') return {
    title: r.name, tags: tag(r.priority, /^(p1|immediate|critical|high)$/i.test(r.priority) ? 'is-red' : '') + tag(r.module),
    body: [
      _iadSection('Why retest', _iadPara(x.rationale)),
      _iadSection(`Test scenarios${r.scenarios ? ` (${r.scenarios})` : ''}`, _iadList(x.test_scenarios)),
      _iadSection('Details', _iadKv([['Scope', x.test_scope], ['Estimated cycles', x.estimated_cycles], ['Pillar', r.pillar]])),
      r.finding ? _iadSection('Raised by', `<ul class="iad-rel-list"><li><button type="button" class="iad-rel" data-iad-row="${r.finding}">${escapeHtml(r.raisedBy)}<span>Finding</span></button></li></ul>`) : '',
      _iadRelatedByModule(r.module, r.id),
      _iadSection('Source', _iadSource(x)),
    ].join(''),
  };
  if (r.id[0] === 'x') return {
    title: r.name, tags: tag(r.aid) + tag(r.priority, /^(immediate|critical|high|p1)$/i.test(r.priority) ? 'is-red' : '') + tag(r.category),
    body: [
      _iadSection('Description', _iadPara(x.description)),
      _iadSection('How to verify', _iadPara(x.how_to_verify)),
      _iadSection('Details', _iadKv([['Owner', x.owner_role], ['Effort', x.effort], ['Due', r.due],
        ['Depends on', Array.isArray(x.dependencies) ? x.dependencies.join(', ') : x.dependencies]])),
      r.finding ? _iadSection('Raised by', `<ul class="iad-rel-list"><li><button type="button" class="iad-rel" data-iad-row="${r.finding}">${escapeHtml(r.raisedBy)}<span>Finding</span></button></li></ul>`) : '',
      _iadRelatedByModule(r.linked, r.id),
      _iadSection('Source', _iadSource(x)),
    ].join(''),
  };
  if (r.id[0] === 'w') return {
    title: r.name, tags: tag('Redwood screen', 'is-violet') + tag(r.module),
    body: [
      _iadSection('What changes', _iadPara(x.navigation_change)),
      _iadSection('What it replaces', _iadPara(x.replaces)),
      _iadSection('Details', _iadKv([['Change type', x.ui_change_type], ['Roles affected', Array.isArray(x.impacted_roles) ? x.impacted_roles.join(', ') : x.impacted_roles],
        ['Training needed', typeof x.training_required === 'boolean' ? x.training_required : ''], ['Productivity', x.productivity_impact],
        ['Required setup', x.enable_steps ? 'See below' : '']])),
      _iadSection('How to enable', _iadList(x.enable_steps)),
      _iadRelatedByModule(r.module, r.id),
      _iadSection('Source', _iadSource(x)),
    ].join(''),
  };
  if (r.id[0] === 'd') return {
    title: r.name, tags: tag('Deprecation', 'is-amber') + tag(r.module),
    body: [
      _iadSection('What changes', _iadPara(x.description)),
      _iadSection('What to do', _iadPara(x.action_required)),
      _iadSection('Details', _iadKv([['Type', x.deprecation_type], ['Replacement', x.replacement], ['Deadline', x.deadline]])),
      _iadSection('Source', _iadSource(x)),
    ].join(''),
  };
  return {
    title: r.name, tags: tag(r.status, /not analy/i.test(r.status) ? 'is-amber' : '') + tag(r.pillar),
    body: [
      _iadSection('Why it is a gap', _iadPara(x.reason)),
      _iadSection('Recommendation', _iadPara(x.recommendation)),
      _iadSection('Details', _iadKv([['Pillar', x.pillar], ['Risk', x.risk], ['Status', x.status]])),
    ].join(''),
  };
}

function _iadAllRows() {
  const d = iad.d;
  return [...d.findings, ...d.optin, ...d.ai, ...d.regression, ...d.actions, ...d.changes, ...d.gaps];
}

function _iadEnsureDrawer() {
  let el = document.getElementById('iad-drawer');
  if (el) return el;
  el = document.createElement('div');
  el.id = 'iad-drawer';
  el.className = 'iad-drawer-root hidden';
  el.innerHTML = `<div class="iad-scrim" data-iad-close></div>
    <aside class="iad-drawer" role="dialog" aria-modal="true" aria-labelledby="iad-drawer-title">
      <header class="iad-drawer-head"><div><div id="iad-drawer-tags" class="iad-drawer-tags"></div>
        <h3 id="iad-drawer-title"></h3></div>
        <button type="button" class="iad-x" data-iad-close aria-label="Close">&times;</button></header>
      <div class="iad-drawer-body" id="iad-drawer-body"></div>
    </aside>`;
  document.body.appendChild(el);
  return el;
}

function iadOpen(id) {
  const r = _iadAllRows().find(x => x.id === id);
  if (!r) return;
  const el = _iadEnsureDrawer();
  const c = _iadDrawerContent(r);
  if (el.classList.contains('hidden')) iad.drawerReturn = document.activeElement;
  document.getElementById('iad-drawer-title').textContent = c.title;
  document.getElementById('iad-drawer-tags').innerHTML = c.tags;
  const body = document.getElementById('iad-drawer-body');
  body.innerHTML = c.body || '<p class="iad-para iad-muted">No further detail was recorded for this item.</p>';
  body.scrollTop = 0;
  el.classList.remove('hidden');
  el.querySelector('.iad-x').focus();
  if (window.F2UI && !iad.release) iad.release = F2UI.trapFocus(el.querySelector('.iad-drawer') || el);   // Tab stays inside the drawer
}

function iadCloseDrawer() {
  const el = document.getElementById('iad-drawer');
  if (!el || el.classList.contains('hidden')) return;
  if (iad.release) { iad.release(); iad.release = null; }
  el.classList.add('hidden');
  if (iad.drawerReturn && document.contains(iad.drawerReturn)) iad.drawerReturn.focus();
  iad.drawerReturn = null;
}

function _iadRender(analysis, stats, container, project) {
  iad.a = analysis;
  iad.d = _iadBuild(analysis);
  iad.scope = _iadScopeNames(analysis);
  _iadMarkScope(iad.d.findings, iad.scope);
  iad.filters = {};
  iad.query = {};
  container.innerHTML = `<div class="iad">
    ${typeof _iaCompletenessBanner === 'function' ? _iaCompletenessBanner(analysis) : ''}
    ${_iadHero(stats, project)}
    ${_iadKpis(stats)}
    ${_iadCharts()}
    ${_iadExplorer()}
  </div>`;
  container.classList.remove('hidden');
  _iadPaintTab();
  _iadTabsA11y();
}

// Arrow/Home/End keys and a single tab stop on the explorer's tab list.
function _iadTabsA11y() {
  if (window.F2UI) F2UI.enhanceTabs(document.querySelector('.iad-tabs'), { isSelected: (b) => b.classList.contains('is-active') });
}

let _iadBound = false;
if (!_iadBound) {
  _iadBound = true;
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.iad, #iad-drawer')) return;
    const close = e.target.closest('[data-iad-close]');
    if (close) { iadCloseDrawer(); return; }
    const f = e.target.closest('[data-iad-filter]');
    if (f && !f.disabled) {
      iad.filters[f.dataset.tab] = { [f.dataset.k]: f.dataset.v };
      if (f.dataset.k2) iad.filters[f.dataset.tab][f.dataset.k2] = f.dataset.v2;
      iad.query[f.dataset.tab] = '';
      iadShowTab(f.dataset.tab, true);
      return;
    }
    const tab = e.target.closest('[data-iad-tab]');
    if (tab) {
      if (tab.hasAttribute('data-iad-reset')) { iad.filters[tab.dataset.iadTab] = {}; iad.query[tab.dataset.iadTab] = ''; }
      iadShowTab(tab.dataset.iadTab, !tab.classList.contains('iad-tab'));
      return;
    }
    const un = e.target.closest('[data-iad-unfilter]');
    if (un) { delete (iad.filters[iad.tab] || {})[un.dataset.iadUnfilter]; _iadPaintTab(); return; }
    if (e.target.closest('[data-iad-clear]')) { iad.filters[iad.tab] = {}; iad.query[iad.tab] = ''; _iadPaintTab(); return; }
    const row = e.target.closest('[data-iad-row]');
    if (row) iadOpen(row.dataset.iadRow);
  });
  document.addEventListener('change', (e) => {
    const sel = e.target.closest('[data-iad-select]');
    if (!sel) return;
    const f = iad.filters[iad.tab] = iad.filters[iad.tab] || {};
    const key = sel.dataset.iadSelect;
    if (sel.value) f[key] = sel.value; else delete f[key];
    _iadPaintTab();
    document.querySelector(`[data-iad-select="${key}"]`)?.focus();   // the repaint replaced the control being used
  });
  document.addEventListener('input', (e) => {
    if (e.target.id !== 'iad-search') return;
    iad.query[iad.tab] = e.target.value;
    clearTimeout(iad.searchTimer);
    iad.searchTimer = setTimeout(_iadPaintTable, 120);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { iadCloseDrawer(); return; }
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('tr[data-iad-row]')) {
      e.preventDefault();
      iadOpen(e.target.dataset.iadRow);
    }
  });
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

async function iaDetailInit(jobId, opts) {
  _iaDetailCurrentJobId = jobId;
  iad.jobId = jobId;
  iad.d = null;
  iad.tab = (opts && opts.tab) || 'findings';
  iadCloseDrawer();
  const returnPage = _currentPage;
  if (returnPage && returnPage !== 'impact-detail') {
    const existing = _iaHistoryRowContext.get(jobId);
    _iaRegisterHistoryRow(jobId, existing ? existing.stats : null, returnPage);
  }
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
  let summary = null, loadFailed = false;
  try {
    const res = await _apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/summary`);
    if (res.ok) summary = await res.json(); else if (res.status >= 500) loadFailed = true;
  } catch (e) { loadFailed = true; /* network error or timeout: not the same as "not found" */ }

  // Finding #3 — a newer iaDetailInit() call may have started (and even
  // finished) while this fetch was in flight. If the job this response
  // belongs to is no longer the one the user is looking at, drop it
  // silently rather than clobbering whatever B already rendered.
  if (_iaDetailCurrentJobId !== jobId) return;

  if (!summary && loadFailed) {
    // A network failure or server error must not read as "this analysis does not exist".
    bodyEl.classList.add('hidden');
    statusEl.classList.remove('hidden');
    statusTextEl.textContent = 'This analysis could not be loaded right now. ';
    const retry = document.createElement('button');
    retry.type = 'button'; retry.className = 'btn-outline'; retry.textContent = 'Try again';
    retry.addEventListener('click', () => iaDetailInit(jobId, opts));
    statusTextEl.appendChild(retry);
    subtitleEl.textContent = 'Could not load';
    return;
  }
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
    // The dashboard restates these tiles with click-through, so the plain
    // stat row stays only for the summary-only state below.
    statsEl.innerHTML = '';
    const project = await _iaDetailProject(_iaDetailCurrentProjectId);
    if (_iaDetailCurrentJobId !== jobId) return;
    if (overviewEl) _iadRender(analysis, s, overviewEl, project);
    if (opts && opts.tab && iad.d) iadShowTab(opts.tab, true);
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
      viewToggleBtn.dataset.showLabel = `Show full detail (${findingsCount} items across all sections) ▾`;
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
  navigateTo(returnPage);
}

document.getElementById('ia-detail-page-back-btn')?.addEventListener('click', iaDetailBack);
