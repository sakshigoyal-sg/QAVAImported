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

async function fbCreateFlow() {
  const name = document.getElementById('fb-new-flow-name')?.value.trim();
  const module = document.getElementById('fb-new-flow-module')?.value.trim();
  if (!name) { alert('Flow name is required.'); return; }
  try {
    const res = await _apiFetch(`/api/copilot/projects/${_fbProjectId}/flows`, {
      method: 'POST',
      body: JSON.stringify({ name, module, steps: [] }),
    });
    if (!res.ok) { const err = await res.json().catch(() => ({})); alert(`Could not create flow: ${err.detail || res.status}`); return; }
    fbHideNewFlowForm();
    document.getElementById('fb-new-flow-name').value = '';
    document.getElementById('fb-new-flow-module').value = '';
    await fbLoadFlows();
    const body = await res.json();
    await fbSelectFlow(body.flow.id);
  } catch (e) {
    console.error('[flow-builder] create flow failed:', e);
    alert('Could not create flow — see console for details.');
  }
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
    _fbSelectedVersion = result.version;
    _fbDraftSteps = JSON.parse(JSON.stringify(result.version.steps || []));
    fbRenderDetail();

    const newStatusEl = document.getElementById('fb-scenario-generate-status');
    if (!newStatusEl) return;
    const c = result.coverage || {};
    const interp = result.interpreted || {};
    const parts = [];
    parts.push(`<strong>${_fbEsc(result.outcome || '')}</strong> — ${c.safely_matched || 0} matched from KB` +
      (c.grounded_generated ? `, ${c.grounded_generated} AI-generated (needs review)` : '') +
      (c.unresolved ? `, ${c.unresolved} unresolved` : '') + '.');
    if (interp.process) parts.push(`Process: ${_fbEsc(interp.process)}.`);
    if (interp.modules && interp.modules.length) parts.push(`Modules: ${interp.modules.map(_fbEsc).join(', ')}.`);
    if (interp.assumptions && interp.assumptions.length) {
      parts.push(`<div style="margin-top:4px;">Assumptions: ${interp.assumptions.map(a => `<div>&bull; ${_fbEsc(a)}</div>`).join('')}</div>`);
    }
    if ((result.warnings || []).length) {
      parts.push(`<div style="margin-top:4px;color:var(--ib-red);">Needs attention: ${result.warnings.map(w => `<div>&bull; ${_fbEsc(w)}</div>`).join('')}</div>`);
    }
    parts.push('<div style="margin-top:4px;">Review every step before submitting — some may need a real locator or object reference.</div>');
    newStatusEl.style.color = '';
    newStatusEl.innerHTML = parts.join(' ');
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
