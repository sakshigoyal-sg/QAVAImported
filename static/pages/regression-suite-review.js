// Wave 3 Packet 1G — Regression Suite Review page.
//
// The human-reviewed path from a completed Release Impact Analysis job's
// regression predictions to a real, executable automation_suite. Backend:
// POST .../regression-suite/preview (persists nothing) and
// POST .../regression-suite/approve (creates the suite — never runs it).
//
// States handled explicitly, never silently: loading, error/not-found,
// already-has-suite, normal review, stale-preview (409, hash mismatch),
// conflict (409, a DIFFERENT selection was already approved for this job),
// permission-aware disabled approve, empty candidate lists, and success
// (with an explicit "not auto-executed" notice).

let _rsrCurrentJobId = null;
let _rsrCurrentProjectId = null;
let _rsrPreview = null;
let _rsrSelectedIds = new Set();
let _rsrSearchText = '';

async function rsrOpen(jobId, projectId) {
  // Reset per-job form state explicitly — without this, opening job B
  // right after job A retained A's typed suite name/description and A's
  // search/filter text, which is wrong for a brand-new review (Packet 1G
  // follow-up review item #8).
  _rsrCurrentJobId = jobId;
  _rsrCurrentProjectId = projectId;
  _rsrPreview = null;
  _rsrSelectedIds = new Set();
  _rsrSearchText = '';
  const nameInput = document.getElementById('rsr-suite-name');
  const descInput = document.getElementById('rsr-suite-description');
  const searchInput = document.getElementById('rsr-search-input');
  // Second follow-up review item #7 — source/risk filters were left out of
  // the original per-job reset, so opening job B could silently apply job
  // A's leftover filter selection to job B's candidate list.
  const sourceFilter = document.getElementById('rsr-filter-source');
  const riskFilter = document.getElementById('rsr-filter-risk');
  if (nameInput) nameInput.value = '';
  if (descInput) descInput.value = '';
  if (searchInput) searchInput.value = '';
  if (sourceFilter) sourceFilter.value = '';
  if (riskFilter) riskFilter.value = '';
  navigateTo('regression-suite-review');
  await _rsrLoadPreview();
}

function _rsrResetPanels() {
  ['rsr-error', 'rsr-existing-suite', 'rsr-conflict', 'rsr-stale', 'rsr-body', 'rsr-success']
    .forEach(id => document.getElementById(id)?.classList.add('hidden'));
  document.getElementById('rsr-loading')?.classList.remove('hidden');
}

async function _rsrLoadPreview() {
  _rsrResetPanels();
  document.getElementById('rsr-page-subtitle').textContent = 'Loading…';
  const jobId = _rsrCurrentJobId, projectId = _rsrCurrentProjectId;

  let res, body;
  try {
    res = await _apiFetch(
      `/api/copilot/projects/${projectId}/impact-jobs/${encodeURIComponent(jobId)}/regression-suite/preview`,
      { method: 'POST' },
    );
    body = await res.json().catch(() => ({}));
  } catch (e) {
    document.getElementById('rsr-loading')?.classList.add('hidden');
    document.getElementById('rsr-error').classList.remove('hidden');
    document.getElementById('rsr-error-text').textContent = 'Network error loading the regression-suite preview.';
    return;
  }

  // Stale-call guard — same discipline as iaDetailInit().
  if (_rsrCurrentJobId !== jobId) return;
  document.getElementById('rsr-loading')?.classList.add('hidden');

  if (!res.ok) {
    document.getElementById('rsr-error').classList.remove('hidden');
    document.getElementById('rsr-error-text').textContent =
      _rsrErrorText(body, `Could not load the regression-suite preview (${res.status}).`);
    return;
  }

  _rsrPreview = body;
  document.getElementById('rsr-page-subtitle').textContent =
    `${body.impacted_module_count} impacted module(s) · ${body.modules_with_candidate_tests_count} with candidate tests · confidence: ${body.confidence}`;

  if (body.already_has_suite) {
    document.getElementById('rsr-existing-suite').classList.remove('hidden');
    const l = body.already_has_suite;
    document.getElementById('rsr-existing-suite-meta').textContent =
      `Suite #${l.automation_suite_id} · approved by user #${l.approved_by} · ${new Date(l.approved_at * 1000).toLocaleString()}`;
    document.getElementById('rsr-view-existing-suite-btn').onclick = () => _rsrViewSuite(_rsrCurrentProjectId);
    return;
  }

  _rsrSelectedIds = new Set(body.automation_ready.map(c => c.tc_entity_id));
  _rsrRenderBody(body);
}

function _rsrErrorText(body, fallback) {
  // FastAPI error `detail` can be a plain string, a structured object
  // (e.g. RegressionSuiteAlreadyExistsError's {message, existing_suite_id}),
  // or a Pydantic validation array of {msg, loc, ...} — never assume it's
  // display-ready text (a bare `alert(body.detail)` on the object/array
  // shapes renders "[object Object]"/"[object Object],[object Object]").
  const d = body && body.detail;
  if (typeof d === 'string' && d) return d;
  if (d && typeof d === 'object' && !Array.isArray(d) && typeof d.message === 'string') return d.message;
  if (Array.isArray(d) && d.length && typeof d[0]?.msg === 'string') {
    return d.map(e => e.msg).join('; ');
  }
  if (body && typeof body.message === 'string' && body.message) return body.message;
  return fallback;
}

function _rsrStat(label, value) {
  return `<div class="stat-card"><div class="stat-value">${escapeHtml(String(value))}</div><div class="stat-label">${escapeHtml(label)}</div></div>`;
}

// Second follow-up review item #7 — Oracle customer-environment coverage
// categories. RegressionPredictor's current data model (build_preview's
// automation_ready/manual_only/lower_priority candidates: tc_entity_id,
// tc_name, module, risk_score, reason, source) carries NO per-category
// classification — there is no governed signal anywhere in this response
// that ties a candidate to "reports" vs "security" vs "scheduled
// processes", etc. Every category therefore renders "Coverage not
// established" honestly, matching this codebase's own established
// pattern (Packet 1F's Confirmed-Impact/Not-Applicable buckets: expected
// to be empty when the evidence to populate them doesn't exist yet,
// rather than invented). A future packet that adds real per-category
// classification to RegressionPredictor's output can replace this static
// list with real data — this function does not guess in the meantime.
const _RSR_COVERAGE_CATEGORIES = [
  'Functional Processes', 'Cross-Module / E2E Processes', 'Integrations',
  'Reports', 'Extensions / Customizations', 'Security', 'Scheduled Processes',
  'Data / Reference Data',
];

function _rsrRenderCoverageCategories() {
  const el = document.getElementById('rsr-coverage-categories');
  if (!el) return;
  el.innerHTML = `
    <div style="font-size:12px;font-weight:600;color:var(--ib-text-2);margin-bottom:6px;">
      Coverage by Category
    </div>
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:8px;">
      ${_RSR_COVERAGE_CATEGORIES.map(cat => `
        <div style="border:1px solid var(--border);border-radius:6px;padding:8px 10px;">
          <div style="font-size:12px;font-weight:600;">${escapeHtml(cat)}</div>
          <div style="font-size:12px;color:var(--ib-text-2);margin-top:2px;">Coverage not established</div>
        </div>`).join('')}
    </div>
    <div style="font-size:12px;color:var(--ib-text-2);margin-top:8px;">
      No governed relationship exists yet between regression candidates and these categories — nothing here is invented or estimated.
    </div>`;
}

function _rsrRenderBody(preview) {
  document.getElementById('rsr-body').classList.remove('hidden');

  document.getElementById('rsr-funnel-stats').innerHTML =
    _rsrStat('Impacted Modules', preview.impacted_module_count) +
    _rsrStat('Modules w/ Candidates', preview.modules_with_candidate_tests_count) +
    _rsrStat('Automation-Ready', preview.automation_ready.length) +
    _rsrStat('Manual-Only', preview.manual_only.length) +
    _rsrStat('Lower Priority', (preview.lower_priority || []).length);

  const coverageEl = document.getElementById('rsr-coverage-summary');
  if (preview.project_scoped === false || preview.impacted_module_count === 0) {
    coverageEl.innerHTML = `<div style="font-size:13px;color:var(--ib-text-2);">Coverage not established — no project-scoped Knowledge Graph evidence was available for this job.</div>`;
  } else {
    const pct = Math.round((preview.module_match_coverage || 0) * 100);
    coverageEl.innerHTML = `
      <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px;">
        <span style="font-weight:600">Module-Match Coverage</span><span>${pct}%</span>
      </div>
      <div class="progress-track"><div class="progress-fill" style="width:${pct}%;background:#16a34a"></div></div>`;
  }
  _rsrRenderCoverageCategories();

  // Second follow-up review item #7 — search/filter must apply the SAME
  // way across all three candidate sections, not just automation-ready.
  _rsrRenderAutomationReady(_rsrFilterCandidates(preview.automation_ready));
  _rsrRenderManualOnly(_rsrFilterCandidates(preview.manual_only));
  _rsrRenderLowerPriority(_rsrFilterCandidates(preview.lower_priority || []));
  _rsrUpdateSelectedCount();

  const nameInput = document.getElementById('rsr-suite-name');
  if (!nameInput.value) nameInput.value = `Regression Suite — ${_rsrCurrentJobId.slice(0, 8)}`;

  // Third follow-up review item #1 — gate on the server-derived
  // can_approve/approval_restriction_reason from the preview response,
  // not on role alone. Role (checked by the route's APPROVE_AUTOMATION
  // dependency just to reach this page at all) says nothing about
  // ownership of THIS project; can_approve mirrors the exact
  // owner-scoped policy the approve route itself enforces, so a
  // non-owning org_admin/project_admin/super_admin sees a correctly
  // disabled button with the real reason instead of an enabled one that
  // 404s on click. The approve route re-derives and enforces this
  // regardless of what this button's state does.
  const canApprove = preview.can_approve !== false;
  const permissionNote = document.getElementById('rsr-permission-note');
  permissionNote.classList.toggle('hidden', canApprove);
  if (!canApprove) {
    permissionNote.textContent = preview.approval_restriction_reason ||
      'You do not have permission to approve a regression suite for this project.';
  }
  document.getElementById('rsr-approve-btn').disabled = !canApprove;
}

function _rsrSourceLabel(source) {
  return source === 'graph_traversal' ? 'Direct graph link' : source === 'semantic_match' ? 'Module + semantic match' : (source || '—');
}

function _rsrFilterCandidates(candidates) {
  const sourceFilter = document.getElementById('rsr-filter-source')?.value || '';
  const riskFilter = document.getElementById('rsr-filter-risk')?.value || '';
  const search = (_rsrSearchText || '').trim().toLowerCase();
  return candidates.filter(c => {
    if (sourceFilter && c.source !== sourceFilter) return false;
    if (riskFilter === 'high' && !(c.risk_score >= 0.7)) return false;
    if (riskFilter === 'medium' && !(c.risk_score >= 0.3 && c.risk_score < 0.7)) return false;
    if (riskFilter === 'low' && !(c.risk_score < 0.3)) return false;
    if (search) {
      const hay = [c.tc_name, c.module, c.reason, _rsrSourceLabel(c.source)].join(' ').toLowerCase();
      if (!hay.includes(search)) return false;
    }
    return true;
  });
}

function _rsrEmptyStateHtml(fallbackText) {
  const text = _rsrFiltersActive() ? 'No items match the current search/filter.' : fallbackText;
  return `<div style="color:var(--ib-text-2);font-size:13px;padding:8px;">${escapeHtml(text)}</div>`;
}

function _rsrFiltersActive() {
  const source = document.getElementById('rsr-filter-source')?.value || '';
  const risk = document.getElementById('rsr-filter-risk')?.value || '';
  return !!(source || risk || (_rsrSearchText || '').trim());
}

function _rsrRenderLowerPriority(candidates) {
  const el = document.getElementById('rsr-lower-priority-list');
  if (!el) return;
  if (!candidates.length) {
    el.innerHTML = _rsrEmptyStateHtml('No items in this category.');
    return;
  }
  el.innerHTML = `
    <div style="overflow:auto;border:1px solid var(--border);border-radius:6px;">
      <table class="tc-steps-table" style="width:100%">
        <thead><tr><th>Test Case</th><th>Module</th><th>Risk</th><th>Reason</th><th>Source</th></tr></thead>
        <tbody>
          ${candidates.map(c => `
          <tr>
            <td>${escapeHtml(c.tc_name || '')}</td>
            <td>${escapeHtml(c.module || '')}</td>
            <td>${((c.risk_score || 0) * 100).toFixed(0)}%</td>
            <td>${escapeHtml(c.reason || '')}</td>
            <td>${escapeHtml(_rsrSourceLabel(c.source))}</td>
          </tr>`).join('')}
        </tbody>
      </table>
    </div>`;
}

function _rsrRenderAutomationReady(candidates) {
  const el = document.getElementById('rsr-automation-ready-list');
  if (!candidates.length) {
    el.innerHTML = _rsrEmptyStateHtml(
      'No automation-ready candidates for this job — either no regression evidence matched, or none of the matched test cases have an approved executable definition in this project yet.'
    );
    return;
  }
  el.innerHTML = `
    <div style="overflow:auto;border:1px solid var(--border);border-radius:6px;">
      <table class="tc-steps-table" style="width:100%">
        <thead><tr><th></th><th>Test Case</th><th>Module</th><th>Risk</th><th>Reason</th><th>Source</th><th>Definition</th></tr></thead>
        <tbody>
          ${candidates.map(c => `
          <tr>
            <td><input type="checkbox" class="rsr-select-cb" data-rsr-tc="${escapeHtml(c.tc_entity_id)}" ${_rsrSelectedIds.has(c.tc_entity_id) ? 'checked' : ''}></td>
            <td>${escapeHtml(c.tc_name)}</td>
            <td>${escapeHtml(c.module)}</td>
            <td>${(c.risk_score * 100).toFixed(0)}%</td>
            <td>${escapeHtml(c.reason)}</td>
            <td>${escapeHtml(_rsrSourceLabel(c.source))}</td>
            <td>#${escapeHtml(String(c.executable_definition_id))} v${escapeHtml(String(c.executable_definition_version))}</td>
          </tr>`).join('')}
        </tbody>
      </table>
    </div>`;
}

function _rsrRenderManualOnly(candidates) {
  const el = document.getElementById('rsr-manual-only-list');
  if (!candidates.length) {
    el.innerHTML = _rsrEmptyStateHtml('No items in this category.');
    return;
  }
  el.innerHTML = `
    <div style="overflow:auto;border:1px solid var(--border);border-radius:6px;">
      <table class="tc-steps-table" style="width:100%">
        <thead><tr><th>Test Case</th><th>Module</th><th>Risk</th><th>Reason</th><th>Why Not Includable</th></tr></thead>
        <tbody>
          ${candidates.map(c => `
          <tr>
            <td>${escapeHtml(c.tc_name)}</td>
            <td>${escapeHtml(c.module)}</td>
            <td>${(c.risk_score * 100).toFixed(0)}%</td>
            <td>${escapeHtml(c.reason)}</td>
            <td><span class="status-badge" style="background:#f6f0e6;color:var(--ib-text-2);">${escapeHtml(c.reason_not_includable || 'NO_ACTIVE_EXECUTABLE_DEFINITION')}</span></td>
          </tr>`).join('')}
        </tbody>
      </table>
    </div>`;
}

function _rsrToggleSelect(tcEntityId, checked) {
  if (checked) _rsrSelectedIds.add(tcEntityId); else _rsrSelectedIds.delete(tcEntityId);
  _rsrUpdateSelectedCount();
}

function _rsrUpdateSelectedCount() {
  const total = (_rsrPreview && _rsrPreview.automation_ready.length) || 0;
  document.getElementById('rsr-selected-count').textContent = `${_rsrSelectedIds.size} of ${total} selected`;
}

function _rsrSelectAll() {
  if (!_rsrPreview) return;
  _rsrSelectedIds = new Set(_rsrPreview.automation_ready.map(c => c.tc_entity_id));
  document.querySelectorAll('#rsr-automation-ready-list input[type=checkbox]').forEach(cb => { cb.checked = true; });
  _rsrUpdateSelectedCount();
}

function _rsrDeselectAll() {
  _rsrSelectedIds = new Set();
  document.querySelectorAll('#rsr-automation-ready-list input[type=checkbox]').forEach(cb => { cb.checked = false; });
  _rsrUpdateSelectedCount();
}

async function rsrApprove() {
  if (!_rsrPreview) return;
  const name = document.getElementById('rsr-suite-name').value.trim();
  if (!name) { alert('Suite name is required.'); return; }
  if (_rsrSelectedIds.size === 0) { alert('Select at least one test case to create a suite.'); return; }

  const btn = document.getElementById('rsr-approve-btn');
  btn.disabled = true;
  btn.textContent = 'Creating…';
  try {
    const res = await _apiFetch(
      `/api/copilot/projects/${_rsrCurrentProjectId}/impact-jobs/${encodeURIComponent(_rsrCurrentJobId)}/regression-suite/approve`,
      {
        method: 'POST',
        body: JSON.stringify({
          name, description: document.getElementById('rsr-suite-description').value.trim(),
          selected_tc_entity_ids: Array.from(_rsrSelectedIds),
          preview_hash: _rsrPreview.preview_hash,
        }),
      },
    );
    const body = await res.json().catch(() => ({}));

    if (res.status === 201 || res.status === 200) {
      document.getElementById('rsr-body').classList.add('hidden');
      document.getElementById('rsr-success').classList.remove('hidden');
      document.getElementById('rsr-success-text').textContent = body.idempotent_replay
        ? `Suite #${body.suite_id} already exists for this job (${body.member_count} test case(s)) — this was a repeat of an earlier approval, nothing new was created.`
        : `Suite #${body.suite_id} created with ${_rsrSelectedIds.size} test case(s).`;
      document.getElementById('rsr-view-created-suite-btn').onclick = () => _rsrViewSuite(_rsrCurrentProjectId);
      return;
    }
    if (res.status === 409 && body.detail && typeof body.detail === 'object' && body.detail.existing_suite_id) {
      document.getElementById('rsr-body').classList.add('hidden');
      document.getElementById('rsr-conflict').classList.remove('hidden');
      document.getElementById('rsr-conflict-text').textContent = body.detail.message || 'A different selection was already approved for this job.';
      document.getElementById('rsr-view-conflict-suite-btn').onclick = () => _rsrViewSuite(_rsrCurrentProjectId);
      return;
    }
    if (res.status === 409) {
      document.getElementById('rsr-body').classList.add('hidden');
      document.getElementById('rsr-stale').classList.remove('hidden');
      return;
    }
    alert(_rsrErrorText(body, `Could not create the regression suite (${res.status}).`));
  } catch (e) {
    alert('Network error creating the regression suite.');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Create Regression Suite';
  }
}

function _rsrViewSuite(projectId) {
  window._automationProjectId = projectId;
  navigateTo('automation');
  if (typeof automationInit === 'function') automationInit();
}

function rsrBack() {
  if (_rsrCurrentJobId) { navigateTo('impact-detail'); }
  else { navigateTo('history'); }
}

document.getElementById('rsr-page-back-btn')?.addEventListener('click', rsrBack);
document.getElementById('rsr-select-all-btn')?.addEventListener('click', _rsrSelectAll);
document.getElementById('rsr-deselect-all-btn')?.addEventListener('click', _rsrDeselectAll);
document.getElementById('rsr-refresh-btn')?.addEventListener('click', _rsrLoadPreview);
document.getElementById('rsr-approve-btn')?.addEventListener('click', rsrApprove);

function _rsrReapplyFilters() {
  if (!_rsrPreview) return;
  _rsrRenderAutomationReady(_rsrFilterCandidates(_rsrPreview.automation_ready));
  _rsrRenderManualOnly(_rsrFilterCandidates(_rsrPreview.manual_only));
  _rsrRenderLowerPriority(_rsrFilterCandidates(_rsrPreview.lower_priority || []));
}
document.getElementById('rsr-search-input')?.addEventListener('input', (e) => {
  _rsrSearchText = e.target.value;
  _rsrReapplyFilters();
});
document.getElementById('rsr-filter-source')?.addEventListener('change', _rsrReapplyFilters);
document.getElementById('rsr-filter-risk')?.addEventListener('change', _rsrReapplyFilters);

// Delegated change handler for per-row selection checkboxes — never an
// inline onchange with an interpolated tc_entity_id (Packet 1G security
// review item #3). data-rsr-tc carries the id; escapeHtml() at render time
// plus reading it back via .dataset (never re-parsed as HTML) means even a
// hostile-shaped tc_entity_id can't break out of the attribute or execute.
document.getElementById('rsr-automation-ready-list')?.addEventListener('change', (e) => {
  const cb = e.target.closest('.rsr-select-cb');
  if (cb) _rsrToggleSelect(cb.dataset.rsrTc, cb.checked);
});
