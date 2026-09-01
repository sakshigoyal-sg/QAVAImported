// Wave 3 Packet 3.5 (ADR-069) — Flow Builder page.
//
// First real application of ADR-046's page-module pattern: one file,
// registered into the existing navigateTo() mechanism via fbInit(), no new
// frontend framework. Talks only to the /api/copilot/projects/{id}/flows,
// /flow-versions, and /objects route family (app.py) — a thin HTTP layer
// over core/automation_flow_engine.py and core/automation_object_repository.py.
//
// Scope: authoring only (create/validate/submit/approve/reject/compare/
// roll back). Execution (run through the mock adapter, run in a sandbox,
// review evidence — steps 5-7 of the packet's exit proof) is NOT wired —
// no execution runtime exists yet (see core/flow_execution_gate.py's own
// docstring, Packet 3.4). Nothing in this file claims to run a flow.

let _fbLoaded = false;
let _fbProjects = [];
let _fbProjectId = null;
let _fbFlows = [];
let _fbSelectedFlowId = null;
let _fbSelectedFlow = null;   // { flow, versions }
let _fbSelectedVersion = null; // full version object (steps/object_refs/etc.)
let _fbObjects = [];
let _fbDraftSteps = [];       // working copy while editing a DRAFT version
let _fbDraftObjectRefs = [];
// Monotonic counter guarding against a stale async response (e.g. a
// Save Draft PATCH still in flight when the user switches versions)
// overwriting state from a request that's no longer current — independent
// review flagged this race in the pre-guard version. Every async function
// that assigns to _fbSelectedVersion/_fbDraftSteps/_fbDraftObjectRefs
// captures the sequence number before its await and re-checks it's still
// current before assigning.
let _fbRequestSeq = 0;

const FB_STATUS_CLASS = {
  DRAFT: 'fb-draft', IN_REVIEW: 'fb-in-review', APPROVED: 'fb-approved',
  ACTIVE: 'fb-active', RETIRED: 'fb-retired',
};
const FB_ACTIONS = ['navigate', 'click', 'fill', 'select', 'search', 'wait_for', 'assert_visible', 'assert_text', 'assert_value', 'capture'];

async function fbInit() {
  if (!_fbLoaded) {
    _fbLoaded = true;
    document.getElementById('fb-new-flow-btn')?.addEventListener('click', fbShowNewFlowForm);
    document.getElementById('fb-new-flow-cancel')?.addEventListener('click', fbHideNewFlowForm);
    document.getElementById('fb-new-flow-create')?.addEventListener('click', fbCreateFlow);
    document.getElementById('fb-project-select')?.addEventListener('change', fbOnProjectChange);
    document.getElementById('fb-save-draft-btn')?.addEventListener('click', fbSaveDraft);
    document.getElementById('fb-add-step-btn')?.addEventListener('click', () => fbAddStep());
    document.getElementById('fb-submit-btn')?.addEventListener('click', fbSubmitForReview);
    document.getElementById('fb-approve-btn')?.addEventListener('click', fbApprove);
    document.getElementById('fb-reject-btn')?.addEventListener('click', fbReject);
    document.getElementById('fb-activate-btn')?.addEventListener('click', fbActivate);
    document.getElementById('fb-new-draft-btn')?.addEventListener('click', fbNewDraftFromCurrent);
    document.getElementById('fb-new-object-btn')?.addEventListener('click', fbCreateObjectInline);
  }
  await fbLoadProjects();
}

async function fbLoadProjects() {
  const sel = document.getElementById('fb-project-select');
  let allVisible = [];
  try {
    const res = await _apiFetch('/api/copilot/projects');
    if (!res.ok) throw new Error('failed to load projects');
    allVisible = await res.json();
  } catch (e) {
    console.error('[flow-builder] failed to load projects:', e);
  }
  // GET /api/copilot/projects returns every org-visible project (broader
  // than ownership — see core.database.get_visible_projects), but every
  // mutating route this page uses (create/edit a flow or object) is
  // owner-only by this codebase's design (core.database.get_project,
  // matching Packet 2.2's environment-profile precedent). Offering a
  // visible-but-not-owned project here would let a user pick it and then
  // hit a confusing "Project not found" on the very first action — filter
  // it out at the source instead. _currentUserId is set by portal.js's
  // _onAuthSuccess on login.
  _fbProjects = _currentUserId != null ? allVisible.filter(p => p.user_id === _currentUserId) : allVisible;
  if (sel) {
    sel.innerHTML = _fbProjects.map(p => `<option value="${p.id}">${_fbEsc(p.name)}</option>`).join('');
  }
  if (_fbProjects.length > 0) {
    _fbProjectId = _fbProjectId && _fbProjects.some(p => p.id === _fbProjectId) ? _fbProjectId : _fbProjects[0].id;
    if (sel) sel.value = String(_fbProjectId);
    await fbLoadFlows();
    await fbLoadObjects();
    await fbLoadOtmScenarioLibraryCard();
  } else {
    document.getElementById('fb-flow-list').innerHTML =
      '<div class="fb-empty-state">No projects you own yet — create one from Projects first (Flow Builder only works in projects you created).</div>';
  }
}

async function fbOnProjectChange() {
  const sel = document.getElementById('fb-project-select');
  _fbProjectId = parseInt(sel.value, 10);
  _fbSelectedFlowId = null;
  _fbSelectedFlow = null;
  _fbSelectedVersion = null;
  await fbLoadFlows();
  await fbLoadObjects();
  await fbLoadOtmScenarioLibraryCard();
  fbRenderDetail();
}

async function fbLoadFlows() {
  if (!_fbProjectId) return;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flows`);
    _fbFlows = res.ok ? await res.json() : [];
  } catch (e) {
    console.error('[flow-builder] failed to load flows:', e);
    _fbFlows = [];
  }
  fbRenderFlowList();
}

function fbRenderFlowList() {
  const el = document.getElementById('fb-flow-list');
  if (!el) return;
  if (_fbFlows.length === 0) {
    el.innerHTML = '<div class="fb-empty-state">No flows yet. Click "New Flow" to create one.</div>';
    return;
  }
  el.innerHTML = _fbFlows.map(f => `
    <div class="fb-flow-list-item${f.id === _fbSelectedFlowId ? ' active' : ''}" onclick="fbSelectFlow(${f.id})">
      <div>${_fbEsc(f.name)}</div>
      <div class="fb-flow-module">${_fbEsc(f.module || '—')}</div>
    </div>
  `).join('');
}

async function fbSelectFlow(flowId) {
  _fbSelectedFlowId = flowId;
  fbRenderFlowList();
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flows/${flowId}`);
    if (!res.ok) throw new Error('failed to load flow');
    _fbSelectedFlow = await res.json();
  } catch (e) {
    console.error('[flow-builder] failed to load flow detail:', e);
    _fbSelectedFlow = null;
  }
  if (_fbSelectedFlow && _fbSelectedFlow.versions.length > 0) {
    await fbSelectVersion(_fbSelectedFlow.versions[0].id); // newest first from get_version_history
  } else {
    _fbSelectedVersion = null;
    fbRenderDetail();
  }
}

async function fbSelectVersion(versionId) {
  const seq = ++_fbRequestSeq;
  let loaded = null;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flow-versions/${versionId}`);
    if (!res.ok) throw new Error('failed to load version');
    loaded = await res.json();
  } catch (e) {
    console.error('[flow-builder] failed to load version:', e);
  }
  if (seq !== _fbRequestSeq) return; // a newer selection/save superseded this response — don't clobber it
  _fbSelectedVersion = loaded;
  _fbDraftSteps = _fbSelectedVersion ? JSON.parse(JSON.stringify(_fbSelectedVersion.steps || [])) : [];
  _fbDraftObjectRefs = _fbSelectedVersion ? [..._fbSelectedVersion.object_refs || []] : [];
  fbRenderDetail();
}

function fbShowNewFlowForm() {
  document.getElementById('fb-new-flow-form')?.classList.remove('hidden');
}
function fbHideNewFlowForm() {
  document.getElementById('fb-new-flow-form')?.classList.add('hidden');
}

// Wave 3 Packet 1D — reusable creation helper. Returns {flow, version} on
// success, or null on failure (already alerted) — never assumes the
// caller can treat "the POST resolved" as "a usable version now exists,"
// and never selects the new flow in UI state until both the flow AND its
// initial version are confirmed created.
async function fbCreateFlowAndInitialVersion(name, module) {
  if (!name) { alert('Flow name is required.'); return null; }
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flows`, {
      method: 'POST',
      body: JSON.stringify({ name, module: module || '', steps: [] }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      alert(`Could not create flow: ${err.detail || res.status}`);
      return null;
    }
    const body = await res.json();
    if (!body.flow || !body.version) {
      alert('Flow creation did not return a usable flow/version — see console for details.');
      console.error('[flow-builder] unexpected create-flow response:', body);
      return null;
    }
    await fbLoadFlows();
    await fbSelectFlow(body.flow.id);
    return body;
  } catch (e) {
    console.error('[flow-builder] create flow failed:', e);
    alert('Could not create flow — see console for details.');
    return null;
  }
}

async function fbCreateFlow() {
  const name = document.getElementById('fb-new-flow-name')?.value.trim();
  const module = document.getElementById('fb-new-flow-module')?.value.trim();
  const created = await fbCreateFlowAndInitialVersion(name, module);
  if (!created) return;
  fbHideNewFlowForm();
  document.getElementById('fb-new-flow-name').value = '';
  document.getElementById('fb-new-flow-module').value = '';
}

function fbAddStep() {
  if (!_fbSelectedVersion || _fbSelectedVersion.status !== 'DRAFT') return;
  _fbDraftSteps.push({ action: 'click', target: '', value: '', expected: '' });
  fbRenderDetail();
}
function fbRemoveStep(i) {
  _fbDraftSteps.splice(i, 1);
  fbRenderDetail();
}
function fbUpdateStep(i, field, value) {
  _fbDraftSteps[i][field] = value;
}
function fbToggleObjectRef(objectId) {
  const idx = _fbDraftObjectRefs.indexOf(objectId);
  if (idx === -1) _fbDraftObjectRefs.push(objectId); else _fbDraftObjectRefs.splice(idx, 1);
}

async function fbSaveDraft() {
  if (!_fbSelectedVersion) return;
  const seq = ++_fbRequestSeq;
  const versionId = _fbSelectedVersion.id;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flow-versions/${versionId}`, {
      method: 'PATCH',
      body: JSON.stringify({ steps: _fbDraftSteps, object_refs: _fbDraftObjectRefs }),
    });
    if (!res.ok) { const err = await res.json().catch(() => ({})); alert(`Could not save: ${err.detail || res.status}`); return; }
    const saved = await res.json();
    if (seq !== _fbRequestSeq) return; // user switched versions while this save was in flight — the save
                                        // itself succeeded (PATCHed the correct version id, captured above),
                                        // but the now-stale response must not overwrite whatever's on screen
    _fbSelectedVersion = saved;
    fbRenderDetail();
  } catch (e) {
    console.error('[flow-builder] save draft failed:', e);
    alert('Could not save draft — see console for details.');
  }
}

async function fbTransition(action, extraBody) {
  if (!_fbSelectedVersion) return;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flow-versions/${_fbSelectedVersion.id}/${action}`, {
      method: 'POST',
      body: extraBody ? JSON.stringify(extraBody) : JSON.stringify({}),
    });
    if (!res.ok) { const err = await res.json().catch(() => ({})); alert(`${action} failed: ${err.detail || res.status}`); return; }
    await fbSelectFlow(_fbSelectedFlowId); // refresh flow + version history + selected version
  } catch (e) {
    console.error(`[flow-builder] ${action} failed:`, e);
    alert(`${action} failed — see console for details.`);
  }
}

function fbSubmitForReview() { fbTransition('submit'); }
function fbApprove() { fbTransition('approve'); }
function fbActivate() { fbTransition('activate'); }
function fbReject() {
  const reason = prompt('Reason for sending this version back to draft:', '') || '';
  fbTransition('reject', { reason });
}

async function fbNewDraftFromCurrent() {
  if (!_fbSelectedVersion) return;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flow-versions/${_fbSelectedVersion.id}/new-draft`, { method: 'POST' });
    if (!res.ok) { const err = await res.json().catch(() => ({})); alert(`Could not create new draft: ${err.detail || res.status}`); return; }
    await fbSelectFlow(_fbSelectedFlowId);
  } catch (e) {
    console.error('[flow-builder] new-draft failed:', e);
    alert('Could not create new draft — see console for details.');
  }
}

async function fbLoadObjects() {
  if (!_fbProjectId) return;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/objects`);
    _fbObjects = res.ok ? await res.json() : [];
  } catch (e) {
    console.error('[flow-builder] failed to load objects:', e);
    _fbObjects = [];
  }
}

async function fbCreateObjectInline() {
  const name = document.getElementById('fb-new-object-name')?.value.trim();
  const selector = document.getElementById('fb-new-object-selector')?.value.trim();
  if (!name || !selector) { alert('Object name and a CSS selector are both required.'); return; }
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/objects`, {
      method: 'POST',
      body: JSON.stringify({
        semantic_name: name,
        locator_candidates: [{ locator_type: 'css', locator_value: selector, priority: 1 }],
      }),
    });
    if (!res.ok) { const err = await res.json().catch(() => ({})); alert(`Could not create object: ${err.detail || res.status}`); return; }
    document.getElementById('fb-new-object-name').value = '';
    document.getElementById('fb-new-object-selector').value = '';
    await fbLoadObjects();
    fbRenderDetail();
  } catch (e) {
    console.error('[flow-builder] create object failed:', e);
    alert('Could not create object — see console for details.');
  }
}

function fbRenderDetail() {
  const el = document.getElementById('fb-detail-panel');
  if (!el) return;
  if (!_fbSelectedVersion) {
    el.innerHTML = '<div class="fb-empty-state">Select a flow on the left, or create a new one, to start authoring.</div>';
    return;
  }
  const v = _fbSelectedVersion;
  const isDraft = v.status === 'DRAFT';
  const badgeClass = FB_STATUS_CLASS[v.status] || 'fb-draft';

  const versionPicker = (_fbSelectedFlow?.versions || []).map(ver => `
    <option value="${ver.id}" ${ver.id === v.id ? 'selected' : ''}>v${ver.version_number} — ${ver.status}</option>
  `).join('');

  const stepsHtml = _fbDraftSteps.map((s, i) => `
    <div class="fb-step-row">
      <select ${isDraft ? '' : 'disabled'} onchange="fbUpdateStep(${i}, 'action', this.value)">
        ${FB_ACTIONS.map(a => `<option value="${a}" ${s.action === a ? 'selected' : ''}>${a}</option>`).join('')}
      </select>
      <input type="text" placeholder="target (locator or object reference)" value="${_fbEscAttr(s.target || '')}"
             ${isDraft ? '' : 'disabled'} onchange="fbUpdateStep(${i}, 'target', this.value)" />
      <input type="text" placeholder="value / expected" value="${_fbEscAttr(s.value || '')}"
             ${isDraft ? '' : 'disabled'} onchange="fbUpdateStep(${i}, 'value', this.value)" />
      ${isDraft ? `<button class="btn-ghost" onclick="fbRemoveStep(${i})" title="Remove step">&times;</button>` : '<span></span>'}
    </div>
  `).join('') || '<div class="fb-empty-state">No steps yet.</div>';

  const objectsHtml = _fbObjects.map(o => `
    <label style="display:flex;align-items:center;gap:6px;font-size:12px;margin-bottom:4px;">
      <input type="checkbox" ${_fbDraftObjectRefs.includes(o.id) ? 'checked' : ''}
             ${isDraft ? '' : 'disabled'} onchange="fbToggleObjectRef(${o.id})" />
      ${_fbEsc(o.semantic_name)} <span style="color:var(--ib-text-2);">(${_fbEsc(o.oracle_module || 'no module')})</span>
    </label>
  `).join('') || '<div class="fb-empty-state">No objects yet — add one below.</div>';

  el.innerHTML = `
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
        <div>
          <div class="card-title">${_fbEsc(_fbSelectedFlow.flow.name)}</div>
          <div style="font-size:12px;color:var(--ib-text-2);margin-top:2px;">${_fbEsc(_fbSelectedFlow.flow.module || '')}</div>
        </div>
        <div style="display:flex;align-items:center;gap:10px;">
          <select id="fb-version-select" onchange="fbSelectVersion(parseInt(this.value,10))">${versionPicker}</select>
          <span class="status-badge ${badgeClass}">${v.status}</span>
        </div>
      </div>

      <div style="margin-top:16px;display:flex;gap:8px;flex-wrap:wrap;">
        ${isDraft ? '<button class="btn-primary" id="fb-save-draft-btn">Save Draft</button>' : ''}
        ${isDraft ? '<button class="btn-outline" id="fb-add-step-btn">+ Add Step</button>' : ''}
        ${isDraft ? '<button class="btn-outline" id="fb-submit-btn">Submit for Review</button>' : ''}
        ${v.status === 'IN_REVIEW' ? '<button class="btn-primary" id="fb-approve-btn">Approve</button>' : ''}
        ${v.status === 'IN_REVIEW' ? '<button class="btn-outline-danger" id="fb-reject-btn">Reject</button>' : ''}
        ${v.status === 'APPROVED' ? '<button class="btn-primary" id="fb-activate-btn">Activate</button>' : ''}
        ${v.status === 'ACTIVE' ? '<button class="btn-primary" id="fb-run-btn">Run</button>' : ''}
        ${(v.status === 'ACTIVE' || v.status === 'RETIRED') ? '<button class="btn-outline" id="fb-new-draft-btn">Create New Draft From This Version</button>' : ''}
      </div>

      ${isDraft ? `
      <div style="margin-top:16px;padding:10px;border:1px solid var(--border);border-radius:4px;">
        <div style="font-size:12px;color:var(--ib-text-2);margin-bottom:6px;">
          Describe the Oracle scenario you want to automate — e.g. "Create GL journal and post it",
          "Create and approve a purchase requisition", "P2P from requisition to AP invoice",
          "Create sales order, approve it, ship confirm and create AR invoice". Understands
          multi-step scenarios, common abbreviations (GL/AP/AR/PO), and typos. Replaces this
          version's current steps; review every step before submitting — some may need a
          real locator or object reference filled in.
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <textarea id="fb-scenario-text" placeholder="Describe the Oracle scenario you want to automate…"
                    rows="2" style="flex:1;min-width:260px;font-size:12px;padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-family:inherit;resize:vertical;"></textarea>
          <button class="btn-primary" id="fb-scenario-generate-btn" style="align-self:flex-start;">Generate Flow</button>
        </div>
        <div id="fb-scenario-generate-status" style="font-size:11px;margin-top:6px;"></div>
      </div>
      <details style="margin-top:8px;">
        <summary style="font-size:11px;color:var(--ib-text-2);cursor:pointer;">Advanced: draft from a single KB test case name instead</summary>
        <div style="margin-top:8px;padding:10px;border:1px solid var(--border);border-radius:4px;">
          <div style="font-size:12px;color:var(--ib-text-2);margin-bottom:6px;">
            For a single business-process name — e.g. "Order to Cash", "Create Requisition".
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <input type="text" id="fb-kb-query" placeholder="Business process name" style="flex:1;min-width:200px;font-size:12px;padding:5px 7px;border:1px solid var(--border);border-radius:4px;" />
            <button class="btn-outline" id="fb-kb-generate-btn">Generate from KB</button>
          </div>
          <div id="fb-kb-generate-status" style="font-size:11px;color:var(--ib-text-2);margin-top:6px;"></div>
        </div>
      </details>` : ''}

      <h3 style="margin-top:20px;font-size:13px;">Steps</h3>
      <div>${stepsHtml}</div>

      <h3 style="margin-top:20px;font-size:13px;">Object References</h3>
      <div>${objectsHtml}</div>
      <div style="margin-top:8px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
        <input type="text" id="fb-new-object-name" placeholder="New object name" style="font-size:12px;padding:5px 7px;border:1px solid var(--border);border-radius:4px;" />
        <input type="text" id="fb-new-object-selector" placeholder="CSS selector" style="font-size:12px;padding:5px 7px;border:1px solid var(--border);border-radius:4px;" />
        <button class="btn-ghost" id="fb-new-object-btn">+ Add Object</button>
      </div>

      ${v.status === 'ACTIVE' ? `
      <h3 style="margin-top:20px;font-size:13px;">Last Run</h3>
      <div id="fb-run-status" style="font-size:12px;color:var(--ib-text-2);">
        Not run yet in this session. Runs go through a mock adapter — no live Oracle sandbox
        is connected in this environment, so results demonstrate the real execution pipeline
        (pass/fail per step, evidence recording) against simulated steps, not a real Fusion instance.
      </div>` : `
      <p style="margin-top:20px;font-size:11px;color:var(--ib-text-2);">
        Only an ACTIVE version can be run.
      </p>`}
    </div>
  `;

  // Re-attach listeners the innerHTML replace just destroyed.
  document.getElementById('fb-save-draft-btn')?.addEventListener('click', fbSaveDraft);
  document.getElementById('fb-add-step-btn')?.addEventListener('click', () => fbAddStep());
  document.getElementById('fb-submit-btn')?.addEventListener('click', fbSubmitForReview);
  document.getElementById('fb-approve-btn')?.addEventListener('click', fbApprove);
  document.getElementById('fb-reject-btn')?.addEventListener('click', fbReject);
  document.getElementById('fb-activate-btn')?.addEventListener('click', fbActivate);
  document.getElementById('fb-new-draft-btn')?.addEventListener('click', fbNewDraftFromCurrent);
  document.getElementById('fb-new-object-btn')?.addEventListener('click', fbCreateObjectInline);
  document.getElementById('fb-run-btn')?.addEventListener('click', fbRunVersion);
  document.getElementById('fb-kb-generate-btn')?.addEventListener('click', fbGenerateFromKB);
  document.getElementById('fb-scenario-generate-btn')?.addEventListener('click', fbGenerateFromScenario);

  // Wave 3 Packet 1D — re-show durable OTM Scenario Library lineage/readiness
  // on every render (including a plain page reload), not just right after
  // generation. GET .../flow-versions/{id} attaches lineage/readiness only
  // when a lineage row exists, so this is a no-op for any non-library flow.
  if (v.lineage) {
    const statusEl = document.getElementById('fb-scenario-generate-status');
    if (statusEl) statusEl.innerHTML = _fbLineageStatusHtml(v.lineage, v.readiness);
  }
}

// Wave 3 Packet 1D — shared lineage/readiness summary, used both by
// fbRenderDetail() (so a version generated from the OTM Scenario Library
// keeps showing its provenance and current readiness gaps after a plain
// page reload — durable lineage, not just an in-memory API response) and
// by _fbRenderScenarioGenerateResult() below (right after generation).
// Pure function: only reads the lineage/readiness objects the backend
// already computed, never re-derives them client-side.
function _fbLineageStatusHtml(lineage, readiness) {
  if (!lineage) return '';
  const parts = [];
  parts.push(`<div style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--border);">` +
    `<strong>OTM Scenario Library:</strong> ${_fbEsc(lineage.scenario_title)} (${_fbEsc(lineage.canonical_id)})` +
    ` — ${_fbEsc(lineage.generation_outcome || '')}, ${(lineage.oracle_source_refs || []).length} Oracle source reference(s).</div>`);
  if (readiness && readiness.applicable) {
    parts.push(`<div style="margin-top:4px;">${readiness.steps_requiring_review} step(s) still need review, ` +
      `${readiness.locator_resolution_gap_count} step(s) need locator resolution` +
      (readiness.environment_binding_present ? '' : ', no environment profile bound to this draft') + '.</div>');
    if (!readiness.project_overlay_present) {
      parts.push('<div style="margin-top:4px;color:var(--ib-red);">No project-specific environment/config mapping recorded yet for this collection.</div>');
    }
    if ((readiness.blocking_reasons || []).length) {
      parts.push(`<div style="margin-top:4px;color:var(--ib-red);">Blocking submit/activate: ${readiness.blocking_reasons.map(r => `<div>&bull; ${_fbEsc(r)}</div>`).join('')}</div>`);
    }
  }
  return parts.join(' ');
}

// Wave 3 Packet 1D — shared result renderer for BOTH the free-text
// "Generate from Scenario" flow and the new OTM Scenario Library "Create
// Draft Flow" flow. Applies the generated steps to UI state, re-renders
// the step editor, and builds the status block: outcome + step-level
// breakdown (KB-reused / grounded-generated / unresolved / review-required
// / locator-resolution gaps), interpreted process/modules, warnings, and
// (only when result.readiness is present — i.e. an OTM-derived draft) a
// missing-project-mapping note. No forked copy of this logic anywhere else.
function _fbRenderScenarioGenerateResult(result, statusElId) {
  _fbSelectedVersion = result.version;
  _fbSelectedVersion.lineage = result.lineage || null;
  _fbSelectedVersion.readiness = result.readiness || null;
  _fbDraftSteps = JSON.parse(JSON.stringify(result.version.steps || []));
  fbRenderDetail();

  const statusEl = document.getElementById(statusElId);
  if (!statusEl) return;

  const c = result.coverage || {};
  const interp = result.interpreted || {};
  const steps = result.version.steps || [];
  const reviewRequired = steps.filter(s => s.review_required).length;
  const locatorGaps = steps.filter(s => s.needs_locator_resolution).length;

  const parts = [];
  parts.push(`<strong>${_fbEsc(result.outcome || '')}</strong> — ${c.safely_matched || 0} matched from KB` +
    (c.grounded_generated ? `, ${c.grounded_generated} AI-generated (needs review)` : '') +
    (c.unresolved ? `, ${c.unresolved} unresolved` : '') + '.');
  parts.push(`<div style="margin-top:4px;">${reviewRequired} step(s) still need review, ` +
    `${locatorGaps} step(s) need locator resolution.</div>`);
  if (interp.process) parts.push(`Process: ${_fbEsc(interp.process)}.`);
  if (interp.modules && interp.modules.length) parts.push(`Modules: ${interp.modules.map(_fbEsc).join(', ')}.`);
  if (interp.assumptions && interp.assumptions.length) {
    parts.push(`<div style="margin-top:4px;">Assumptions: ${interp.assumptions.map(a => `<div>&bull; ${_fbEsc(a)}</div>`).join('')}</div>`);
  }
  if ((result.warnings || []).length) {
    parts.push(`<div style="margin-top:4px;color:var(--ib-red);">Needs attention: ${result.warnings.map(w => `<div>&bull; ${_fbEsc(w)}</div>`).join('')}</div>`);
  }
  parts.push('<div style="margin-top:4px;">Review every step before submitting — some may need a real locator or object reference.</div>');
  parts.push(_fbLineageStatusHtml(result.lineage, result.readiness));
  statusEl.style.color = '';
  statusEl.innerHTML = parts.join(' ');
}

async function fbGenerateFromScenario() {
  if (!_fbSelectedVersion) return;
  const text = document.getElementById('fb-scenario-text')?.value.trim();
  const statusEl = document.getElementById('fb-scenario-generate-status');
  if (!text) { if (statusEl) { statusEl.style.color = ''; statusEl.textContent = 'Describe a scenario first.'; } return; }
  if (statusEl) { statusEl.style.color = ''; statusEl.textContent = 'Interpreting scenario and searching KB…'; }
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flow-versions/${_fbSelectedVersion.id}/generate-from-scenario`, {
      method: 'POST',
      body: JSON.stringify({ scenario_text: text, module_hint: _fbSelectedFlow?.flow?.module || '' }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      const newStatusEl = document.getElementById('fb-scenario-generate-status');
      if (newStatusEl) { newStatusEl.style.color = 'var(--ib-red)'; newStatusEl.textContent = `Could not generate a draft: ${err.detail || res.status}`; }
      return;
    }
    const result = await res.json();
    _fbRenderScenarioGenerateResult(result, 'fb-scenario-generate-status');
  } catch (e) {
    console.error('[flow-builder] generate-from-scenario failed:', e);
    const newStatusEl = document.getElementById('fb-scenario-generate-status');
    if (newStatusEl) { newStatusEl.style.color = 'var(--ib-red)'; newStatusEl.textContent = 'Could not generate a draft — see console for details.'; }
  }
}

async function fbGenerateFromKB() {
  if (!_fbSelectedVersion) return;
  const query = document.getElementById('fb-kb-query')?.value.trim();
  const statusEl = document.getElementById('fb-kb-generate-status');
  if (!query) { if (statusEl) statusEl.textContent = 'Enter a business process name first.'; return; }
  if (statusEl) statusEl.textContent = 'Searching KB…';
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flow-versions/${_fbSelectedVersion.id}/generate-draft-steps`, {
      method: 'POST',
      body: JSON.stringify({ query, module: _fbSelectedFlow?.flow?.module || '' }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      if (statusEl) statusEl.textContent = res.status === 404
        ? 'No matching KB test case found for that description.'
        : `Could not generate steps: ${err.detail || res.status}`;
      return;
    }
    const result = await res.json();
    _fbSelectedVersion = result.version;
    _fbDraftSteps = JSON.parse(JSON.stringify(result.version.steps || []));
    fbRenderDetail();
    const newStatusEl = document.getElementById('fb-kb-generate-status');
    const matched = result.matched || [];
    let msg;
    if (matched.length <= 1) {
      msg = `Drafted from "${result.matched_tc_name}" — review and edit each step before submitting.`;
    } else {
      const sources = matched.map(m => `"${m.tc_name}"`).join(', ');
      const unmatchedCount = (query.split(/,|;| and /i).filter(c => c.trim()).length) - matched.length;
      msg = `Drafted from ${matched.length} matching KB test cases: ${sources}` +
        (unmatchedCount > 0 ? ` (${unmatchedCount} step${unmatchedCount > 1 ? 's' : ''} had no KB match, skipped)` : '') +
        ' — review and edit each step before submitting.';
    }
    if (newStatusEl) newStatusEl.textContent = msg;
  } catch (e) {
    console.error('[flow-builder] generate-from-kb failed:', e);
    if (statusEl) statusEl.textContent = 'Could not generate steps — see console for details.';
  }
}

async function fbRunVersion() {
  if (!_fbSelectedVersion) return;
  const statusEl = document.getElementById('fb-run-status');
  const btn = document.getElementById('fb-run-btn');
  if (btn) btn.disabled = true;
  if (statusEl) statusEl.textContent = 'Starting run…';
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flow-versions/${_fbSelectedVersion.id}/execute`, {
      method: 'POST',
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      if (statusEl) statusEl.textContent = `Could not start run: ${err.detail || res.status}`;
      if (btn) btn.disabled = false;
      return;
    }
    const { job_id } = await res.json();
    _fbPollRunJob(job_id, statusEl, btn);
  } catch (e) {
    console.error('[flow-builder] run failed:', e);
    if (statusEl) statusEl.textContent = 'Could not start run — see console for details.';
    if (btn) btn.disabled = false;
  }
}

async function _fbPollRunJob(jobId, statusEl, btn) {
  try {
    const res = await _apiFetch(`/status/${jobId}`);
    if (!res.ok) throw new Error(`status ${res.status}`);
    const job = await res.json();
    if (job.status === 'complete') {
      const outcome = (job.result && job.result.overall_status) || 'UNKNOWN';
      if (statusEl) statusEl.textContent = `${outcome} — ${job.message || ''}`;
      if (btn) btn.disabled = false;
      return;
    }
    if (job.status === 'failed') {
      if (statusEl) statusEl.textContent = `Failed: ${job.message || job.error || 'unknown error'}`;
      if (btn) btn.disabled = false;
      return;
    }
    if (statusEl) statusEl.textContent = `${job.message || job.status}… (${job.progress || 0}%)`;
    setTimeout(() => _fbPollRunJob(jobId, statusEl, btn), 1500);
  } catch (e) {
    if (statusEl) statusEl.textContent = `Polling error: ${e.message}`;
    if (btn) btn.disabled = false;
  }
}

function _fbEsc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function _fbEscAttr(s) { return _fbEsc(s); }

// ─────────────── Wave 3 Packet 1C — OTM Scenario Library ───────────────
// Talks only to /api/copilot/projects/{id}/otm-scenario-library and its /overlay and
// /journey-draft sub-routes (app.py, thin layer over
// core/otm_scenario_library.py). Nothing here ever renders a Run/Automate
// control — this collection is not executable, by design, regardless of
// automation_design_classification. The 28-scenario collection and its
// frozen conceptual journey are read-only; only the project-scoped journey
// DRAFT (add/remove/replace/reorder/reset) and the environment-mapping
// overlay are ever written here.

let _fbOtmLibrary = null;           // full collection payload from the API
let _fbOtmLibraryFilters = { journey: '', maturity: '', classification: '' };
let _fbOtmLibrarySelectedId = null;
let _fbOtmLibraryOverlayDraft = {};
let _fbOtmLibraryAddSelection = '';

const FB_OTM_BADGE_CLASS = {
  DESIGN_ONLY: 'fb-draft',
  SOURCE_VERIFIED: 'fb-approved',
  AI_FUNCTIONAL_REVIEWED: 'fb-approved',
  ENVIRONMENT_MAPPING_REQUIRED: 'fb-in-review',
  BLOCKED_NEEDS_EVIDENCE: 'fb-retired',
  AUTOMATION_DESIGN_CANDIDATE: 'fb-active',
  SPLIT_SCOPE: 'fb-in-review',
  NOT_A_CANDIDATE: 'fb-retired',
};

async function fbLoadOtmScenarioLibraryCard() {
  const card = document.getElementById('fb-otm-scenario-library-card');
  if (!_fbProjectId) { card?.classList.add('hidden'); return; }
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/otm-scenario-library`);
    if (!res.ok) { card?.classList.add('hidden'); _fbOtmLibrary = null; return; }
    _fbOtmLibrary = await res.json();
    card?.classList.remove('hidden');
  } catch (e) {
    console.error('[flow-builder] failed to load OTM Scenario Library:', e);
    card?.classList.add('hidden');
    _fbOtmLibrary = null;
  }
}

async function fbOpenOtmScenarioLibrary() {
  if (!_fbOtmLibrary) { await fbLoadOtmScenarioLibraryCard(); }
  if (!_fbOtmLibrary) return;
  _fbSelectedFlowId = null;
  _fbOtmLibrarySelectedId = null;
  _fbOtmLibraryOverlayDraft = { ..._fbOtmLibrary.project_overlay.overlay };
  fbRenderFlowList();
  fbRenderOtmLibraryDetail();
}

function _fbOtmLibraryFilteredScenarios() {
  const { journey, maturity, classification } = _fbOtmLibraryFilters;
  return (_fbOtmLibrary.scenarios || []).filter(s =>
    (!journey || s.journey_name === journey) &&
    (!maturity || s.source_maturity === maturity || s.ai_functional_review_status === maturity) &&
    (!classification || s.automation_design_classification === classification)
  );
}

function fbSetOtmLibraryFilter(field, value) {
  _fbOtmLibraryFilters[field] = value;
  fbRenderOtmLibraryDetail();
}

function fbSelectOtmLibraryScenario(canonicalId) {
  _fbOtmLibrarySelectedId = canonicalId;
  fbRenderOtmLibraryDetail();
}

function _fbOtmLibraryScenarioById(canonicalId) {
  return (_fbOtmLibrary.scenarios || []).find(s => s.canonical_id === canonicalId) || null;
}

function fbRenderOtmLibraryDetail() {
  const el = document.getElementById('fb-detail-panel');
  if (!el || !_fbOtmLibrary) return;

  const journeyNames = [...new Set((_fbOtmLibrary.scenarios || []).map(s => s.journey_name))];
  const scenarios = _fbOtmLibraryFilteredScenarios();
  const selected = _fbOtmLibraryScenarioById(_fbOtmLibrarySelectedId);
  const totals = _fbOtmLibrary.classification_totals || {};
  const draft = _fbOtmLibrary.project_journey_draft || { is_customized: false, steps: [] };
  const draftSteps = draft.steps || [];

  const usedIds = new Set(draftSteps.map(s => s.scenario_ref).filter(Boolean));
  const addableScenarios = (_fbOtmLibrary.scenarios || []).filter(s => !usedIds.has(s.canonical_id));
  const addableOptionsHtml = addableScenarios.map(s =>
    `<option value="${_fbEscAttr(s.canonical_id)}">${_fbEsc(s.canonical_id)} — ${_fbEsc(s.title)}</option>`
  ).join('');

  const draftStepRows = draftSteps.map((step, i) => {
    const scn = step.step_type === 'SCENARIO' ? _fbOtmLibraryScenarioById(step.scenario_ref) : null;
    return `
    <div class="fb-step-row" style="align-items:center;flex-wrap:wrap;">
      <div style="width:26px;height:26px;border-radius:50%;background:${step.step_type === 'ORCHESTRATION_ONLY' ? '#e5e5e5' : 'var(--brand,#2f6fed)'};color:${step.step_type === 'ORCHESTRATION_ONLY' ? '#666' : '#fff'};display:flex;align-items:center;justify-content:center;font-size:12px;flex-shrink:0;">${i + 1}</div>
      <div style="flex:1;min-width:160px;">
        <div style="font-size:13px;font-weight:600;">${_fbEsc(step.step_label)}</div>
        <div style="font-size:12px;color:var(--text-secondary,#666);">
          ${step.step_type === 'ORCHESTRATION_ONLY'
            ? 'ORCHESTRATION_ONLY — not a scenario entry'
            : `<a href="#" onclick="fbSelectOtmLibraryScenario('${_fbEscAttr(step.scenario_ref)}');return false;">${_fbEsc(step.scenario_ref)}</a>${scn ? ` — ${_fbEsc(scn.title)}` : ''}`}
        </div>
      </div>
      <div style="display:flex;gap:4px;flex-shrink:0;align-items:center;">
        ${step.step_type === 'SCENARIO' ? `
          <select id="fb-otm-replace-select-${_fbEscAttr(step.key)}" style="font-size:11px;padding:4px 6px;border:1px solid var(--border);border-radius:5px;max-width:160px;">
            <option value="">Replace with…</option>
            ${addableOptionsHtml}
          </select>
          <button class="btn-ghost" title="Replace" onclick="fbReplaceOtmLibraryDraftStep('${_fbEscAttr(step.key)}')">&#8646;</button>
        ` : ''}
        <button class="btn-ghost" title="Move up" ${i === 0 ? 'disabled' : ''} onclick="fbMoveOtmLibraryDraftStep('${_fbEscAttr(step.key)}', -1)">&uarr;</button>
        <button class="btn-ghost" title="Move down" ${i === draftSteps.length - 1 ? 'disabled' : ''} onclick="fbMoveOtmLibraryDraftStep('${_fbEscAttr(step.key)}', 1)">&darr;</button>
        ${step.step_type === 'SCENARIO' ? `
          <button class="btn-ghost" title="Remove" onclick="fbRemoveOtmLibraryDraftStep('${_fbEscAttr(step.key)}')">&times;</button>
        ` : ''}
      </div>
    </div>
  `;
  }).join('') || '<div class="fb-empty-state">No steps in this journey.</div>';

  const scenarioRows = scenarios.map(s => `
    <div class="fb-flow-list-item${s.canonical_id === _fbOtmLibrarySelectedId ? ' active' : ''}" onclick="fbSelectOtmLibraryScenario('${_fbEscAttr(s.canonical_id)}')">
      <div style="font-weight:600;">${_fbEsc(s.canonical_id)}</div>
      <div style="font-size:12px;margin-top:2px;">${_fbEsc(s.title)}</div>
      <div class="fb-flow-module">${_fbEsc(s.journey_name)}</div>
      <div style="margin-top:4px;display:flex;gap:4px;flex-wrap:wrap;">
        <span class="status-badge ${FB_OTM_BADGE_CLASS[s.source_maturity] || ''}">${s.source_maturity}</span>
        <span class="status-badge ${FB_OTM_BADGE_CLASS[s.ai_functional_review_status] || ''}">${s.ai_functional_review_status}</span>
        <span class="status-badge ${FB_OTM_BADGE_CLASS[s.automation_design_classification] || ''}">${s.automation_design_classification}</span>
      </div>
    </div>
  `).join('') || '<div class="fb-empty-state">No scenarios match this filter.</div>';

  const inspector = selected ? `
    <div class="card" style="margin-top:14px;">
      <div class="card-title">${_fbEsc(selected.canonical_id)} — ${_fbEsc(selected.title)}</div>
      <div style="font-size:13px;line-height:1.6;margin-top:8px;">
        <div><strong>Journey:</strong> ${_fbEsc(selected.journey_name)}</div>
        <div><strong>Oracle source:</strong> ${
          selected.oracle_source_url
            ? `<a href="${_fbEscAttr(selected.oracle_source_url)}" target="_blank" rel="noopener noreferrer">${_fbEsc(selected.oracle_source_title || selected.oracle_source_url)}</a>
               (${_fbEsc(selected.source_release || '—')}, ${_fbEsc(selected.source_validation_status || 'NOT_DOCUMENTED')})`
            : `<span style="color:var(--text-secondary,#666);">Source unavailable — ${_fbEsc(selected.source_validation_status || 'NOT_DOCUMENTED')} (no trusted docs.oracle.com citation resolved for this scenario)</span>`
        }</div>
        <div><strong>Business outcome:</strong> ${_fbEsc(selected.business_outcome)}</div>
        <div><strong>OTM status:</strong> ${_fbEsc(selected.otm_status_group)} / ${_fbEsc(selected.otm_status_code)}</div>
        <div><strong>Integration response:</strong> ${_fbEsc(selected.integration_response)}</div>
        <div><strong>Trigger:</strong> ${_fbEsc(selected.trigger_text)}</div>
        <div><strong>Evidence required:</strong> ${_fbEsc(selected.evidence_required || '—')}</div>
        <div><strong>Configuration dependencies:</strong> ${(selected.configuration_dependencies || []).map(_fbEsc).join(', ') || '—'}</div>
        <div><strong>Version dependency:</strong> ${_fbEsc(selected.version_dependency || '—')}</div>
        ${selected.blocking_reason ? `<div style="margin-top:6px;color:#b00;"><strong>Blocking reason:</strong> ${_fbEsc(selected.blocking_reason)}</div>` : ''}
        <div style="margin-top:8px;"><span class="status-badge fb-retired">Not executable</span></div>
        ${_fbOtmCreateDraftFlowSectionHtml(selected)}
      </div>
    </div>
  ` : '<div class="fb-empty-state" style="margin-top:14px;">Select a scenario to inspect its title, Oracle source, evidence, and dependencies.</div>';

  const overlay = _fbOtmLibrary.project_overlay || { completed_fields: [], missing_fields: [] };
  const overlayFields = [...(overlay.completed_fields || []), ...(overlay.missing_fields || [])].sort();
  const overlayRows = overlayFields.map(f => `
    <div style="display:flex;gap:8px;align-items:center;margin-bottom:6px;">
      <span style="width:8px;height:8px;border-radius:50%;flex-shrink:0;background:${(overlay.completed_fields || []).includes(f) ? '#2e9e5b' : '#ddd'};"></span>
      <label style="font-size:12px;width:170px;flex-shrink:0;color:var(--text-secondary,#666);">${_fbEsc(f)}</label>
      <input type="text" data-otm-overlay-field="${_fbEscAttr(f)}" value="${_fbEscAttr(_fbOtmLibraryOverlayDraft[f] || '')}" style="flex:1;font-size:12px;padding:5px 8px;border:1px solid var(--border);border-radius:5px;" />
    </div>
  `).join('');

  el.innerHTML = `
    <div class="card">
      <div class="card-title">OTM Scenario Library — Global 3PL and Transportation Operations</div>
      <div style="font-size:13px;margin-top:6px;color:var(--text-secondary,#666);">
        Source-grounded Oracle Transportation Management scenarios for global 3PL and transportation
        operations, covering order ingestion, planning, tendering, shipment execution, tracking,
        exceptions and freight settlement.
      </div>
    </div>

    <div class="card" style="margin-top:14px;border:1px solid #e8b4b4;background:#fff8f8;">
      <div style="font-size:13px;font-weight:600;color:#a33;">Not executable</div>
      <div style="font-size:12px;margin-top:4px;color:#755;">
        ${_fbEsc(_fbOtmLibrary.journey.not_executable_reason)}
        This library is AI-assisted functional review only — no SME approval, no automation.
        Environment mapping and functional approval are required before automation or execution.
      </div>
    </div>

    <div class="card" style="margin-top:14px;">
      <div class="card-title">Classification totals (28 total)</div>
      <div style="display:flex;gap:14px;flex-wrap:wrap;margin-top:8px;font-size:12px;">
        ${Object.entries(totals).map(([k, v]) => `<div><strong>${v}</strong> ${_fbEsc(k)}</div>`).join('')}
      </div>
    </div>

    <div class="card" style="margin-top:14px;">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <div class="card-title">Project journey ${draft.is_customized ? '(customized)' : '(frozen baseline)'}</div>
        ${draft.is_customized ? `<button class="btn-ghost" onclick="fbResetOtmLibraryDraft()">Reset to baseline</button>` : ''}
      </div>
      <div style="font-size:12px;margin-top:4px;color:var(--text-secondary,#666);">
        ${(_fbOtmLibrary.journey.status || []).join(' · ')} — the global collection and its frozen journey never change; this is your project's own copy (revision ${draft.revision ?? 0}).
      </div>
      ${_fbOtmLibraryConflictMessage ? `
        <div style="margin-top:8px;padding:8px 10px;background:#fff4e5;border:1px solid #e8c48a;border-radius:5px;font-size:12px;color:#8a5a00;">
          ${_fbEsc(_fbOtmLibraryConflictMessage)}
        </div>
      ` : ''}
      <div style="margin-top:12px;display:flex;flex-direction:column;gap:6px;">${draftStepRows}</div>
      <div style="display:flex;gap:8px;margin-top:12px;align-items:center;">
        <select id="fb-otm-add-scenario-select" style="flex:1;font-size:12px;padding:6px 8px;border:1px solid var(--border);border-radius:5px;">
          <option value="">Add a scenario from the 28-case collection…</option>
          ${addableScenarios.map(s => `<option value="${_fbEscAttr(s.canonical_id)}">${_fbEsc(s.canonical_id)} — ${_fbEsc(s.title)}</option>`).join('')}
        </select>
        <button class="btn-outline" onclick="fbAddOtmLibraryDraftStep()">Add</button>
      </div>
    </div>

    <div style="display:flex;gap:14px;margin-top:14px;flex-wrap:wrap;">
      <div class="card" style="flex:1;min-width:320px;">
        <div class="card-title">Scenarios</div>
        <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;">
          <select onchange="fbSetOtmLibraryFilter('journey', this.value)" style="font-size:12px;padding:5px 8px;border:1px solid var(--border);border-radius:5px;">
            <option value="">All journeys</option>
            ${journeyNames.map(j => `<option value="${_fbEscAttr(j)}" ${_fbOtmLibraryFilters.journey === j ? 'selected' : ''}>${_fbEsc(j)}</option>`).join('')}
          </select>
          <select onchange="fbSetOtmLibraryFilter('maturity', this.value)" style="font-size:12px;padding:5px 8px;border:1px solid var(--border);border-radius:5px;">
            <option value="">All maturity/review states</option>
            ${['DESIGN_ONLY', 'SOURCE_VERIFIED', 'AI_FUNCTIONAL_REVIEWED', 'ENVIRONMENT_MAPPING_REQUIRED', 'BLOCKED_NEEDS_EVIDENCE'].map(m => `<option value="${m}" ${_fbOtmLibraryFilters.maturity === m ? 'selected' : ''}>${m}</option>`).join('')}
          </select>
          <select onchange="fbSetOtmLibraryFilter('classification', this.value)" style="font-size:12px;padding:5px 8px;border:1px solid var(--border);border-radius:5px;">
            <option value="">All classifications</option>
            ${Object.keys(totals).map(c => `<option value="${c}" ${_fbOtmLibraryFilters.classification === c ? 'selected' : ''}>${c}</option>`).join('')}
          </select>
        </div>
        <div id="fb-otm-scenario-list" style="margin-top:10px;max-height:420px;overflow-y:auto;">${scenarioRows}</div>
        ${inspector}
      </div>

      <div class="card" style="flex:1;min-width:320px;">
        <div class="card-title">Project environment mapping</div>
        <div style="font-size:12px;margin-top:4px;color:var(--text-secondary,#666);">
          ${overlay.completed_fields.length} of ${overlayFields.length} fields mapped. Values are stored for this project only — the shared scenario definitions above never change. Saving replaces the whole mapping: clear a field's box before saving to remove it.
        </div>
        <div style="margin-top:12px;max-height:420px;overflow-y:auto;">${overlayRows}</div>
        <button class="btn-primary" style="margin-top:10px;" onclick="fbSaveOtmLibraryOverlay()">Save Mapping</button>
        <span id="fb-otm-overlay-status" style="font-size:12px;margin-left:8px;color:var(--text-secondary,#666);"></span>
      </div>
    </div>
  `;
}

// Wave 3 Packet 1D — client-side mirror of
// core/otm_scenario_library.py::classify_scenario_readiness(), for the
// disabled-button/tooltip UX only. The server route re-validates from the
// governed scenario row independently — this never substitutes for that
// check, it only avoids a round-trip for an obviously-blocked scenario.
const FB_OTM_BLOCKED_CLASSIFICATIONS = new Set(['BLOCKED_NEEDS_EVIDENCE', 'NOT_A_CANDIDATE']);
const FB_OTM_WARNING_CLASSIFICATIONS = new Set(['ENVIRONMENT_MAPPING_REQUIRED', 'SPLIT_SCOPE']);

function _fbOtmScenarioReadiness(scenario) {
  const classification = scenario.automation_design_classification || '';
  const reviewStatus = scenario.ai_functional_review_status || '';
  const missing = ['title', 'trigger_text', 'business_outcome'].filter(f => !(scenario[f] || '').trim());

  if (FB_OTM_BLOCKED_CLASSIFICATIONS.has(classification)) {
    return { allowed: false, reason: scenario.blocking_reason || `scenario is classified ${classification}` };
  }
  if (reviewStatus === 'BLOCKED_NEEDS_EVIDENCE') {
    return { allowed: false, reason: scenario.blocking_reason || `scenario's functional review status is ${reviewStatus}` };
  }
  if (missing.length) {
    return { allowed: false, reason: `scenario is missing required field(s): ${missing.join(', ')}` };
  }
  if (FB_OTM_WARNING_CLASSIFICATIONS.has(classification)) {
    return { allowed: true, reason: null, warning: `Classified ${classification} — draft creation is allowed, but this scenario is not execution-ready.` };
  }
  return { allowed: true, reason: null, warning: null };
}

function _fbOtmCreateDraftFlowSectionHtml(scenario) {
  const readiness = _fbOtmScenarioReadiness(scenario);
  const disabledAttr = readiness.allowed ? '' : 'disabled';
  const title = readiness.allowed ? '' : ` title="${_fbEscAttr(readiness.reason)}"`;
  return `
    <div style="margin-top:10px;">
      <button class="btn-primary" ${disabledAttr}${title} onclick="fbGenerateFromOtmScenario('${_fbEscAttr(scenario.canonical_id)}')">Create Draft Flow</button>
      ${!readiness.allowed ? `<div style="margin-top:4px;font-size:12px;color:#b00;">${_fbEsc(readiness.reason)}</div>` : ''}
      ${readiness.warning ? `<div style="margin-top:4px;font-size:12px;color:#a15c00;">${_fbEsc(readiness.warning)}</div>` : ''}
      <div id="fb-otm-generate-status" style="margin-top:6px;font-size:12px;"></div>
    </div>
  `;
}

async function fbGenerateFromOtmScenario(canonicalId) {
  const scenario = _fbOtmLibraryScenarioById(canonicalId);
  if (!scenario) return;
  const statusEl = document.getElementById('fb-otm-generate-status');

  let targetVersion = _fbSelectedFlowId ? _fbSelectedVersion : null;
  if (!targetVersion || targetVersion.status !== 'DRAFT') {
    if (statusEl) { statusEl.style.color = ''; statusEl.textContent = 'Creating a new flow…'; }
    const created = await fbCreateFlowAndInitialVersion(scenario.title, 'Transportation Management');
    if (!created) return;
    targetVersion = created.version;
  } else if ((targetVersion.steps || []).length > 0) {
    const proceed = confirm(`This will replace ${targetVersion.steps.length} existing step(s) in the selected draft. Continue?`);
    if (!proceed) return;
  }

  if (statusEl) { statusEl.style.color = ''; statusEl.textContent = 'Generating grounded steps…'; }
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flow-versions/${targetVersion.id}/generate-from-otm-scenario`, {
      method: 'POST',
      body: JSON.stringify({ canonical_id: canonicalId }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      const newStatusEl = document.getElementById('fb-otm-generate-status');
      if (newStatusEl) { newStatusEl.style.color = 'var(--ib-red)'; newStatusEl.textContent = `Could not generate a draft: ${err.detail || res.status}`; }
      return;
    }
    const result = await res.json();
    // The generate route persisted onto targetVersion, but Flow Builder's
    // main panel is still showing the OTM library view — switch to the
    // flow detail view first so fb-scenario-generate-status (rendered
    // whenever a DRAFT version is open, same block the free-text flow
    // uses) exists in the DOM for the shared renderer to target.
    _fbSelectedFlowId = result.version.flow_id;
    await fbSelectFlow(_fbSelectedFlowId);
    _fbRenderScenarioGenerateResult(result, 'fb-scenario-generate-status');
  } catch (e) {
    console.error('[flow-builder] generate-from-otm-scenario failed:', e);
    const newStatusEl = document.getElementById('fb-otm-generate-status');
    if (newStatusEl) { newStatusEl.style.color = 'var(--ib-red)'; newStatusEl.textContent = 'Could not generate a draft — see console for details.'; }
  }
}

async function fbSaveOtmLibraryOverlay() {
  const inputs = document.querySelectorAll('[data-otm-overlay-field]');
  const overlay = {};
  inputs.forEach(inp => {
    const v = inp.value.trim();
    if (v) overlay[inp.getAttribute('data-otm-overlay-field')] = v;
  });
  const statusEl = document.getElementById('fb-otm-overlay-status');
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/otm-scenario-library/overlay`, {
      method: 'PUT', body: JSON.stringify({ overlay }),
    });
    if (!res.ok) { if (statusEl) statusEl.textContent = 'Save failed.'; return; }
    await fbLoadOtmScenarioLibraryCard();
    _fbOtmLibraryOverlayDraft = { ..._fbOtmLibrary.project_overlay.overlay };
    // fbRenderOtmLibraryDetail() replaces #fb-detail-panel's innerHTML, which
    // would wipe a status message set on the OLD #fb-otm-overlay-status
    // element — set it on the NEW one, after re-render, instead.
    fbRenderOtmLibraryDetail();
    const newStatusEl = document.getElementById('fb-otm-overlay-status');
    if (newStatusEl) newStatusEl.textContent = 'Saved.';
  } catch (e) {
    if (statusEl) statusEl.textContent = `Save failed: ${e.message}`;
  }
}

// ─────────────── Project journey draft mutations ───────────────
// Each of these sends the revision _fbOtmLibrary.project_journey_draft.revision
// last held (the server's optimistic-concurrency token), then reloads the
// whole collection (so the re-fetched project_journey_draft/project_overlay
// stay in sync) and re-renders. A 409 means someone else's edit landed
// first — core/otm_scenario_library.py's DraftRevisionConflictError, mapped
// to HTTP 409 by app.py — never a silently-lost change: we reload the
// latest draft and tell the user plainly, rather than retrying blind or
// pretending nothing happened. The global collection/journey are never
// written by any of these — only /journey-draft/* routes are ever called.

let _fbOtmLibraryConflictMessage = '';

function _fbOtmLibraryCurrentDraftRevision() {
  return (_fbOtmLibrary.project_journey_draft && _fbOtmLibrary.project_journey_draft.revision) || 0;
}

async function _fbOtmLibraryHandleDraftResponse(res, actionLabel) {
  if (res.status === 409) {
    _fbOtmLibraryConflictMessage =
      `The journey changed elsewhere while you were editing — your ${actionLabel} was not applied. Showing the latest version.`;
    await fbLoadOtmScenarioLibraryCard();
    fbRenderOtmLibraryDetail();
    return false;
  }
  if (!res.ok) {
    console.error(`[flow-builder] ${actionLabel} failed:`, await res.text());
    return false;
  }
  _fbOtmLibraryConflictMessage = '';
  await fbLoadOtmScenarioLibraryCard();
  fbRenderOtmLibraryDetail();
  return true;
}

async function fbAddOtmLibraryDraftStep() {
  const sel = document.getElementById('fb-otm-add-scenario-select');
  const canonicalId = sel ? sel.value : '';
  if (!canonicalId) return;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/otm-scenario-library/journey-draft/scenarios`, {
      method: 'POST',
      body: JSON.stringify({ canonical_id: canonicalId, expected_revision: _fbOtmLibraryCurrentDraftRevision() }),
    });
    await _fbOtmLibraryHandleDraftResponse(res, 'add');
  } catch (e) {
    console.error('[flow-builder] add scenario to draft failed:', e);
  }
}

async function fbReplaceOtmLibraryDraftStep(stepKey) {
  const sel = document.getElementById(`fb-otm-replace-select-${stepKey}`);
  const newCanonicalId = sel ? sel.value : '';
  if (!newCanonicalId) return;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/otm-scenario-library/journey-draft/scenarios`, {
      method: 'PATCH',
      body: JSON.stringify({
        step_key: stepKey, new_canonical_id: newCanonicalId, expected_revision: _fbOtmLibraryCurrentDraftRevision(),
      }),
    });
    await _fbOtmLibraryHandleDraftResponse(res, 'replace');
  } catch (e) {
    console.error('[flow-builder] replace draft step failed:', e);
  }
}

async function fbRemoveOtmLibraryDraftStep(stepKey) {
  try {
    const qs = new URLSearchParams({ expected_revision: String(_fbOtmLibraryCurrentDraftRevision()) });
    const res = await _apiFetch(
      `/api/copilot/projects/${_fbProjectId}/otm-scenario-library/journey-draft/scenarios/${encodeURIComponent(stepKey)}?${qs}`,
      { method: 'DELETE' },
    );
    await _fbOtmLibraryHandleDraftResponse(res, 'remove');
  } catch (e) {
    console.error('[flow-builder] remove draft step failed:', e);
  }
}

async function fbMoveOtmLibraryDraftStep(stepKey, direction) {
  const steps = (_fbOtmLibrary.project_journey_draft && _fbOtmLibrary.project_journey_draft.steps) || [];
  const keys = steps.map(s => s.key);
  const i = keys.indexOf(stepKey);
  const j = i + direction;
  if (i < 0 || j < 0 || j >= keys.length) return;
  [keys[i], keys[j]] = [keys[j], keys[i]];
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/otm-scenario-library/journey-draft/order`, {
      method: 'PUT', body: JSON.stringify({ step_keys: keys, expected_revision: _fbOtmLibraryCurrentDraftRevision() }),
    });
    await _fbOtmLibraryHandleDraftResponse(res, 'reorder');
  } catch (e) {
    console.error('[flow-builder] reorder draft failed:', e);
  }
}

async function fbResetOtmLibraryDraft() {
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/otm-scenario-library/journey-draft/reset`, {
      method: 'POST', body: JSON.stringify({ expected_revision: _fbOtmLibraryCurrentDraftRevision() }),
    });
    await _fbOtmLibraryHandleDraftResponse(res, 'reset');
  } catch (e) {
    console.error('[flow-builder] reset draft failed:', e);
  }
}
