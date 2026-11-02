// Configuration Studio (2026-11-01) and Setup › Fusion connections.
//
// Renders the configuration execution platform: customer design documents and
// requirements with provenance, integration readiness, the planning assistant,
// change requests with their two approvals and real event timeline, and the
// implementation readiness report. Every number and status on screen comes from
// /api/config-platform/*; long FSCR steps run on the server and this page only
// polls their recorded events, so there is no simulated progress anywhere.
//
// Inline handlers build string arguments with jsArg(); all data goes through
// escapeHtml(). Downloads go through _openDownload() (no token in a URL).

const CS_TABS = [
  ['documents', 'Documents'], ['requirements', 'Requirements'], ['integrations', 'Integrations'],
  ['environments', 'Environments'], ['assistant', 'Assistant'], ['changes', 'Changes'], ['readiness', 'Readiness'],
];
const CS_ACTIVE_STATES = new Set(['PREPARING', 'EXECUTING']);
const CS_STATE_TONE = {
  VERIFIED: 'ok', PASS: 'ok', CONFIGURED_AND_VERIFIED: 'ok', DOCUMENTED: 'info', confirmed: 'ok',
  PARTIAL: 'warn', OUTCOME_UNKNOWN: 'bad', RECONCILIATION_REQUIRED: 'bad', FAILED: 'bad', FAIL: 'bad',
  conflict: 'bad', open_question: 'warn', assumption: 'warn', proposed: 'info', outdated: 'mute',
  BLOCKED: 'bad', NOT_EXECUTED: 'mute', NEEDS_MANUAL_VALIDATION: 'warn', APPROVAL_EXPIRED: 'warn',
  MISSING_ENDPOINT: 'bad', DESIGN_INFORMATION_MISSING: 'warn', MAPPING_INCOMPLETE: 'bad',
};

const cs = { projects: [], projectId: null, tab: 'documents', chat: [], changeId: null, poll: null, envs: [] };

function _csEl(id) { return document.getElementById(id); }
function _csBadge(s) {
  return `<span class="cs-badge cs-${CS_STATE_TONE[s] || 'info'}">${escapeHtml(String(s ?? '').replace(/_/g, ' '))}</span>`;
}
function _csTime(t) { return t ? new Date(t * 1000).toLocaleString() : ''; }
async function _csJson(url, opts) {
  const res = await _apiFetch(url, opts);
  let body = null;
  try { body = await res.json(); } catch (e) { /* non-JSON body */ }
  if (!res.ok) throw new Error((body && (body.detail || body.error)) || `Request failed (${res.status})`);
  return body;
}
function _csBase() { return `/api/config-platform/projects/${cs.projectId}`; }
function _csMsg(text, tone) {
  const el = _csEl('cs-msg');
  if (!el) return;
  el.className = `cs-msg ${tone ? 'cs-' + tone : ''}`;
  el.textContent = text || '';
}

async function csInit() {
  try {
    cs.projects = await _csJson('/api/copilot/projects');
  } catch (e) {
    _csEl('cs-body').innerHTML = `<div class="cs-empty">Projects could not be loaded: ${escapeHtml(e.message)}</div>`;
    return;
  }
  if (!cs.projects.length) {
    _csEl('cs-body').innerHTML = '<div class="cs-empty">No projects are visible to you yet.</div>';
    return;
  }
  if (!cs.projects.some((p) => p.id === cs.projectId)) cs.projectId = cs.projects[0].id;
  _csEl('cs-project').innerHTML = cs.projects
    .map((p) => `<option value="${p.id}" ${p.id === cs.projectId ? 'selected' : ''}>${escapeHtml(p.name)}</option>`).join('');
  _csEl('cs-tabs').innerHTML = CS_TABS
    .map(([k, l]) => `<button class="cs-tab ${k === cs.tab ? 'active' : ''}" onclick="csTab(${jsArg(k)})">${l}</button>`).join('');
  csRender();
}
function csSelectProject(id) { cs.projectId = Number(id); cs.chat = []; cs.changeId = null; csRender(); }
function csTab(t) {
  cs.tab = t;
  document.querySelectorAll('#cs-tabs .cs-tab').forEach((b, i) => b.classList.toggle('active', CS_TABS[i][0] === t));
  csRender();
}
async function csRender() {
  clearTimeout(cs.poll);
  _csMsg('');
  const body = _csEl('cs-body');
  body.innerHTML = '<div class="cs-empty">Loading…</div>';
  try {
    const fn = { documents: _csDocuments, requirements: _csRequirements, integrations: _csIntegrations,
      environments: _csEnvironments, assistant: _csAssistant, changes: _csChanges, readiness: _csReadiness }[cs.tab];
    body.innerHTML = await fn();
  } catch (e) {
    body.innerHTML = `<div class="cs-empty">${escapeHtml(e.message)}</div>`;
  }
}

// ── Documents ──────────────────────────────────────────────────────────────────
async function _csDocuments() {
  const { documents } = await _csJson(`${_csBase()}/design-documents`);
  if (documents.some((d) => d.extraction_state === 'PENDING')) cs.poll = setTimeout(csRender, 5000);
  return `
  <div class="card cs-card">
    <h3>Add a design document</h3>
    <p class="cs-note">FDD, TDD, KDD or other design documents (PDF, DOCX, MD, TXT). Every requirement extracted keeps its document, version, page, section and exact quote; a requirement whose quote is not verbatim in the document is rejected.</p>
    <form class="cs-form" onsubmit="csUpload(event)">
      <label>Type <select id="cs-doc-type">${['FDD', 'TDD', 'KDD', 'WORKBOOK', 'OTHER'].map((t) => `<option>${t}</option>`).join('')}</select></label>
      <label>Title <input id="cs-doc-title" required maxlength="200" placeholder="e.g. FDD-HCM-ORG-01 Organisation Structures"></label>
      <label>Version <input id="cs-doc-version" value="1" maxlength="20"></label>
      <label>File <input id="cs-doc-file" type="file" accept=".pdf,.docx,.md,.txt" required></label>
      <button class="btn-primary" type="submit">Upload and extract</button>
    </form>
  </div>
  <div class="card cs-card"><h3>Documents</h3>${documents.length ? `
    <table class="cs-table"><tr><th>Type</th><th>Title</th><th>Version</th><th>Pages</th><th>Extraction</th><th>Uploaded</th></tr>
    ${documents.map((d) => `<tr><td>${escapeHtml(d.doc_type)}</td><td>${escapeHtml(d.title)}</td><td>${escapeHtml(d.version)}</td>
      <td>${d.page_count}</td><td>${_csBadge(d.extraction_state)} <span class="cs-note">${escapeHtml(d.extraction_note)}</span></td>
      <td>${_csTime(d.uploaded_at)}</td></tr>`).join('')}</table>` : '<div class="cs-empty">No design documents yet.</div>'}</div>`;
}
async function csUpload(ev) {
  ev.preventDefault();
  const f = _csEl('cs-doc-file').files[0];
  if (!f) return;
  const fd = new FormData();
  fd.append('file', f);
  fd.append('doc_type', _csEl('cs-doc-type').value);
  fd.append('title', _csEl('cs-doc-title').value);
  fd.append('version', _csEl('cs-doc-version').value || '1');
  try {
    await _csJson(`${_csBase()}/design-documents`, { method: 'POST', body: fd });
    _csMsg('Uploaded. Extraction is running; this list refreshes on its own.', 'ok');
    csRender();
  } catch (e) { _csMsg(e.message, 'bad'); }
}

// ── Requirements ───────────────────────────────────────────────────────────────
cs.reqFilter = '';
async function _csRequirements() {
  const q = cs.reqFilter ? `?status=${encodeURIComponent(cs.reqFilter)}` : '';
  const { requirements } = await _csJson(`${_csBase()}/design-requirements${q}`);
  const filters = ['', 'confirmed', 'conflict', 'assumption', 'open_question', 'proposed', 'outdated'];
  return `<div class="card cs-card">
    <div class="cs-row"><h3>Design requirements</h3>
      <select onchange="cs.reqFilter=this.value;csRender()">${filters.map((f) => `<option value="${f}" ${f === cs.reqFilter ? 'selected' : ''}>${f ? f.replace('_', ' ') : 'All statuses'}</option>`).join('')}</select></div>
    <p class="cs-note">Conflicts, assumptions and open questions cannot drive a configuration change until an authorised decision is recorded.</p>
    ${requirements.length ? `<table class="cs-table"><tr><th>Status</th><th>Requirement</th><th>Configures</th><th>Source</th><th></th></tr>
    ${requirements.map((r) => `<tr>
      <td>${_csBadge(r.status)}${r.status_note ? `<div class="cs-note">${escapeHtml(r.status_note)}</div>` : ''}</td>
      <td>${escapeHtml(r.text)}<details><summary>Quote</summary><blockquote>${escapeHtml(r.quote)}</blockquote></details></td>
      <td>${r.target_object ? `${escapeHtml(r.target_object)}.${escapeHtml(r.target_field)} = <b>${escapeHtml(r.expected_value)}</b>${r.scope ? `<div class="cs-note">${escapeHtml(r.scope)}</div>` : ''}` : '<span class="cs-note">—</span>'}</td>
      <td>${escapeHtml(r.doc_type)} ${escapeHtml(r.document_title)} v${escapeHtml(r.document_version)}<div class="cs-note">${r.page ? 'p.' + r.page : ''} ${escapeHtml(r.section_path || '')}</div></td>
      <td>${['conflict', 'assumption', 'open_question'].includes(r.status) ? `<button class="btn-outline" onclick="csDecide(${r.id}, ${jsArg(r.expected_value || '')})">Record decision</button>` : ''}</td>
    </tr>`).join('')}</table>` : '<div class="cs-empty">No requirements match.</div>'}</div>`;
}
async function csDecide(reqId, current) {
  const value = window.prompt('Value the project will use (authorised decision):', current);
  if (value === null) return;
  const reason = window.prompt('Reason and authority for this decision (recorded with your name):', '');
  if (reason === null) return;
  try {
    await _csJson(`${_csBase()}/design-decisions`, { method: 'POST', body: JSON.stringify({ requirement_id: reqId, chosen_value: value, reason }) });
    _csMsg('Decision recorded.', 'ok');
    csRender();
  } catch (e) { _csMsg(e.message, 'bad'); }
}

// ── Integrations ───────────────────────────────────────────────────────────────
async function _csIntegrations() {
  const { integrations } = await _csJson(`${_csBase()}/integrations`);
  return `<div class="card cs-card"><div class="cs-row"><h3>Integration dependencies</h3>
    <button class="btn-outline" onclick="csConnectivity()">Check documented endpoints</button></div>
    <p class="cs-note">From the design documents. Connectivity proves only that an endpoint answers; a working mapping needs a real end-to-end transaction result, recorded with its evidence.</p>
    ${integrations.length ? integrations.map((i) => `<div class="cs-int">
      <div class="cs-row"><b>${escapeHtml(i.name)}</b> ${_csBadge(i.readiness)}</div>
      <div class="cs-note">${escapeHtml(i.source_system)} → ${escapeHtml(i.target_system)} · ${escapeHtml(i.interface)} · ${escapeHtml(i.direction)} · schedule ${escapeHtml(i.schedule)}</div>
      <div class="cs-grid3"><div>Endpoint: ${escapeHtml(i.endpoint)}</div><div>Authentication: ${escapeHtml(i.auth_method)}</div><div>Mapping: ${escapeHtml(i.data_mapping)}</div></div>
      <div class="cs-grid3"><div>Connectivity ${_csBadge(i.connectivity.status)} <span class="cs-note">${escapeHtml(i.connectivity.note || '')}</span></div>
        <div>Transaction ${_csBadge(i.transaction.status)}</div>
        <div><button class="btn-ghost" onclick="csTxn(${jsArg(i.subject)})">Record test result</button></div></div>
      ${i.outstanding.length ? `<ul class="cs-list">${i.outstanding.map((o) => `<li>${escapeHtml(o)}</li>`).join('')}</ul>` : ''}
    </div>`).join('') : '<div class="cs-empty">No integrations found in the design documents.</div>'}</div>`;
}
async function csConnectivity() {
  try { await _csJson(`${_csBase()}/integrations/check-connectivity`, { method: 'POST' }); csRender(); } catch (e) { _csMsg(e.message, 'bad'); }
}
async function csTxn(subject) {
  const status = window.prompt('Result of the real end-to-end test: PASS, FAIL, BLOCKED or NEEDS_MANUAL_VALIDATION', 'PASS');
  if (!status) return;
  const evidence = window.prompt('Evidence (run id, ticket, file name):', '');
  if (evidence === null) return;
  try {
    await _csJson(`${_csBase()}/integrations/transaction-result`, { method: 'POST', body: JSON.stringify({ subject, status: status.trim().toUpperCase(), evidence }) });
    csRender();
  } catch (e) { _csMsg(e.message, 'bad'); }
}

// ── Environments and snapshots ────────────────────────────────────────────────
async function _csEnvironments() {
  const { environments } = await _csJson(`${_csBase()}/environments`);
  cs.envs = environments;
  const blocks = await Promise.all(environments.map(async (e) => {
    const { snapshot } = await _csJson(`${_csBase()}/snapshots/latest?environment_id=${e.environment_profile_id}`);
    return `<div class="cs-int"><div class="cs-row"><b>${escapeHtml(e.environment_name)}</b> ${_csBadge(e.tier)} ${_csBadge(e.connection_state)}
      ${e.preflight_passed ? _csBadge('PASS') : '<span class="cs-note">preflight not passed</span>'}
      <button class="btn-outline" onclick="csSnapshot(${e.environment_profile_id})" ${e.preflight_passed ? '' : 'disabled'}>Read current Departments</button></div>
      <div class="cs-note">${escapeHtml(e.pod_url)} · release ${escapeHtml(e.fusion_release || 'unknown')} · maintenance pack ${escapeHtml(e.maintenance_pack || 'unknown')}</div>
      ${snapshot ? `<div class="cs-note">Snapshot ${_csTime(snapshot.captured_at)} · ${snapshot.rows.length} department(s) · sha ${escapeHtml(snapshot.sha256.slice(0, 12))}</div>
        <table class="cs-table">${snapshot.rows.slice(0, 50).map((r) => `<tr><td>${escapeHtml(JSON.stringify(r))}</td></tr>`).join('')}</table>`
        : '<div class="cs-note">Nothing read from this environment yet.</div>'}</div>`;
  }));
  return `<div class="card cs-card"><h3>Fusion environments</h3>
    <p class="cs-note">Connections are registered and connected by platform administrators in Setup › Fusion connections. Reads run through Oracle FSCR's own workflow.</p>
    ${blocks.join('') || '<div class="cs-empty">No Fusion environment is connected to this project.</div>'}</div>`;
}
async function csSnapshot(envId) {
  try {
    await _csJson(`${_csBase()}/snapshots`, { method: 'POST', body: JSON.stringify({ environment_id: envId }) });
    _csMsg('Reading through FSCR. This can take a few minutes; refresh this tab to see the result.', 'ok');
  } catch (e) { _csMsg(e.message, 'bad'); }
}

// ── Assistant ──────────────────────────────────────────────────────────────────
async function _csAssistant() {
  return `<div class="card cs-card"><h3>Configuration assistant</h3>
    <p class="cs-note">Describe the change. The assistant uses your design documents and the latest Fusion read, says what is automatable and what is manual, and can save a draft change request. It cannot change Fusion.</p>
    <div id="cs-chat" class="cs-chat">${cs.chat.map(_csChatLine).join('') || '<div class="cs-note">Example: “Create the Finance Shared Services department for the India legal employer as per the approved design.”</div>'}</div>
    <form class="cs-chatform" onsubmit="csSend(event)"><textarea id="cs-chat-input" rows="2" maxlength="4000" required></textarea>
      <button class="btn-primary" id="cs-send" type="submit">Send</button></form></div>`;
}
function _csChatLine(m) {
  return `<div class="cs-bubble cs-${m.role}">${escapeHtml(m.text).replace(/\n/g, '<br>')}${(m.links || []).map((id) => `<div><a href="#" onclick="csOpenChange(${id});return false;">Open change request #${id}</a></div>`).join('')}</div>`;
}
async function csSend(ev) {
  ev.preventDefault();
  const input = _csEl('cs-chat-input');
  const text = input.value.trim();
  if (!text) return;
  cs.chat.push({ role: 'user', text });
  input.value = '';
  _csEl('cs-chat').innerHTML = cs.chat.map(_csChatLine).join('') + '<div class="cs-note">Planning…</div>';
  _csEl('cs-send').disabled = true;
  try {
    const out = await _csJson(`${_csBase()}/assistant/chat`, { method: 'POST',
      body: JSON.stringify({ history: cs.chat.map((m) => ({ role: m.role, text: m.text })) }) });
    cs.chat.push({ role: 'assistant', text: out.reply || out.error || 'No reply.', links: out.change_request_ids || [] });
  } catch (e) {
    cs.chat.push({ role: 'assistant', text: `Error: ${e.message}` });
  }
  _csEl('cs-chat').innerHTML = cs.chat.map(_csChatLine).join('');
  _csEl('cs-send').disabled = false;
}

// ── Change requests ────────────────────────────────────────────────────────────
function csOpenChange(id) { cs.changeId = id; csTab('changes'); }
async function _csChanges() {
  if (cs.changeId) return _csChangeDetail(cs.changeId);
  const { change_requests } = await _csJson(`${_csBase()}/change-requests`);
  return `<div class="card cs-card"><h3>Change requests</h3>${change_requests.length ? `
    <table class="cs-table"><tr><th>#</th><th>Title</th><th>Operation</th><th>State</th><th>Updated</th></tr>
    ${change_requests.map((r) => `<tr class="cs-click" onclick="csOpenChange(${r.id})"><td>${r.id}</td><td>${escapeHtml(r.title)}</td>
      <td>${escapeHtml(r.task_code)} ${escapeHtml(r.operation)}</td><td>${_csBadge(r.state)}</td><td>${_csTime(r.updated_at)}</td></tr>`).join('')}</table>`
    : '<div class="cs-empty">No change requests. Use the assistant to draft one.</div>'}</div>`;
}
const CS_ACTIONS = {
  DRAFT: [['propose', 'Validate and propose']],
  PLAN_PROPOSED: [['approve-plan', 'Approve plan'], ['close/reject', 'Reject']],
  PLAN_APPROVED: [['prepare', 'Prepare through FSCR'], ['close/cancel', 'Cancel']],
  APPROVAL_EXPIRED: [['prepare', 'Prepare again']],
  EXECUTION_APPROVAL_PENDING: [['approve-execution', 'Approve this exact execution'], ['close/reject', 'Reject']],
  EXECUTION_APPROVED: [['execute', 'Run approved execution']],
  OUTCOME_UNKNOWN: [['reconcile', 'Reconcile with Fusion']],
  RECONCILIATION_REQUIRED: [['reconcile', 'Check Fusion again'], ['resolve', 'Record reconciliation decision']],
  APPLIED_UNVERIFIED: [['verify', 'Verify by Fusion readback']],
  VERIFIED: [['tests/select', 'Select tests'], ['tests/collect', 'Import test results']],
  PARTIAL: [['tests/select', 'Select tests']],
};
async function _csChangeDetail(id) {
  const d = await _csJson(`${_csBase()}/change-requests/${id}`);
  const r = d.change_request;
  const plan = r.plan || {};
  if (CS_ACTIVE_STATES.has(r.state) || d.sessions.some((s) => s.status === 'RUNNING')) cs.poll = setTimeout(csRender, 4000);
  const ap = d.execution_approval;
  const pc = r.pending_command;
  return `<div class="card cs-card"><a href="#" onclick="cs.changeId=null;csRender();return false;">← All change requests</a>
    <div class="cs-row"><h3>#${r.id} ${escapeHtml(r.title)}</h3>${_csBadge(r.state)}</div>
    <div class="cs-actions">${(CS_ACTIONS[r.state] || []).map(([a, l]) => `<button class="${a.includes('reject') || a.includes('cancel') ? 'btn-ghost' : 'btn-primary'}" onclick="csAct(${r.id}, ${jsArg(a)})">${l}</button>`).join('')}</div>
    <h4>Plan</h4><table class="cs-table"><tr><th>Field</th><th>Value</th><th>Source</th></tr>
    ${Object.entries(plan.target || {}).map(([f, v]) => `<tr><td>${escapeHtml(f)}</td><td><b>${escapeHtml(v)}</b></td><td class="cs-note">${escapeHtml(JSON.stringify((plan.field_sources || {})[f] || 'none'))}</td></tr>`).join('')}</table>
    ${(plan.manual_items || []).length ? `<h4>Manual items</h4><ul class="cs-list">${plan.manual_items.map((m) => `<li>${escapeHtml(m.text)} <span class="cs-note">${escapeHtml(m.reason || '')}</span></li>`).join('')}</ul>` : ''}
    ${d.validation ? `<h4>Validation</h4>${d.validation.blockers.length ? `<ul class="cs-list cs-bad">${d.validation.blockers.map((b) => `<li>${escapeHtml(b)}</li>`).join('')}</ul>` : '<div class="cs-ok">No blockers.</div>'}` : ''}
    <div class="cs-risk"><b>Execution risk: ${escapeHtml((r.reversibility || '').replace(/_/g, ' ').toLowerCase())}</b><div>${escapeHtml(r.recovery_procedure)}</div></div>
    ${pc ? `<h4>What will run (recorded from FSCR, never edited)</h4><div class="cs-mono">${escapeHtml(pc.script)} ${escapeHtml((pc.args || []).join(' '))}</div>
      <div class="cs-note">Command sha256 ${escapeHtml(pc.argv_sha256)}</div>
      ${Object.entries(pc.workspace_files || {}).map(([f, h]) => `<div class="cs-note">Artifact ${escapeHtml(f)} · sha256 ${escapeHtml(h)}</div>`).join('')}` : ''}
    ${ap ? `<h4>Execution approval</h4><div class="cs-note">Approved by user ${ap.approver_id} at ${_csTime(ap.approved_at)}, expires ${_csTime(ap.expires_at)} · FSCR ${escapeHtml(ap.fscr_commit.slice(0, 10))} · environment fingerprint ${escapeHtml(ap.instance_fingerprint.slice(0, 12))} · baseline ${escapeHtml(ap.baseline_sha256.slice(0, 12))}</div>` : ''}
    <h4>Timeline</h4><ol class="cs-timeline">${d.events.map((e) => `<li>${_csBadge(e.to_state)} <span class="cs-note">${_csTime(e.at)}${e.actor_id ? ' · user ' + e.actor_id : ''}</span><div>${escapeHtml(e.note)}</div></li>`).join('')}</ol>
    <h4>FSCR sessions</h4>${d.sessions.length ? d.sessions.map((s) => `<div><a href="#" onclick="csSession(${s.id});return false;">Session ${s.id}</a> ${escapeHtml(s.purpose)} ${_csBadge(s.status)}</div>`).join('') : '<div class="cs-note">None yet.</div>'}
    <div id="cs-session-log"></div>
    <h4>Checks</h4>${d.checks.length ? `<table class="cs-table"><tr><th>Type</th><th>Subject</th><th>Status</th><th>Expected / actual</th><th>Evidence</th></tr>
      ${d.checks.map((c) => `<tr><td>${escapeHtml(c.check_type)}</td><td>${escapeHtml(c.subject)}</td><td>${_csBadge(c.status)}${c.executed ? '' : '<div class="cs-note">not executed</div>'}</td>
      <td class="cs-note">${escapeHtml(JSON.stringify(c.expected))} / ${escapeHtml(JSON.stringify(c.actual))}</td><td class="cs-note">${escapeHtml(c.evidence_ref)} ${escapeHtml(c.note)}</td></tr>`).join('')}</table>
      <p class="cs-note">A configuration readback PASS shows the setup exists as approved. It is not proof that the business process works.</p>` : '<div class="cs-note">No checks yet.</div>'}
  </div>`;
}
async function csAct(id, action) {
  let body;
  if (action === 'approve-execution' && !window.confirm('Approve running exactly this command against this DEV/TEST environment? The approval expires if anything changes.')) return;
  if (action === 'execute' && !window.confirm('Run the approved execution now? It runs once and is never retried automatically.')) return;
  if (action === 'resolve') {
    const outcome = window.prompt('Outcome after checking Fusion: APPLIED_UNVERIFIED or FAILED', 'FAILED');
    if (!outcome) return;
    const note = window.prompt('What did you check? (recorded)', '');
    if (note === null) return;
    action = 'resolve-reconciliation';
    body = JSON.stringify({ outcome: outcome.trim().toUpperCase(), note });
  }
  try {
    const out = await _csJson(`${_csBase()}/change-requests/${id}/${action}`, { method: 'POST', body });
    if (out && out.blockers && out.blockers.length) _csMsg('Blocked: ' + out.blockers.join('; '), 'bad');
    else _csMsg(out && out.started ? 'Started on the server; the timeline updates as it runs.' : 'Done.', 'ok');
  } catch (e) { _csMsg(e.message, 'bad'); }
  csRender();
}
async function csSession(id) {
  try {
    const { events } = await _csJson(`${_csBase()}/sessions/${id}/events`);
    _csEl('cs-session-log').innerHTML = `<ol class="cs-timeline">${events.map((e) => `<li><b>${escapeHtml(e.kind)}</b> <span class="cs-note">${_csTime(e.at)}</span><div class="cs-mono">${escapeHtml(JSON.stringify(e.payload)).slice(0, 600)}</div></li>`).join('')}</ol>`;
  } catch (e) { _csMsg(e.message, 'bad'); }
}

// ── Readiness ──────────────────────────────────────────────────────────────────
async function _csReadiness() {
  const rep = await _csJson(`${_csBase()}/readiness`);
  const o = rep.overall;
  const tiles = [['Requirements', o.requirements_identified], ['Configured and verified', o.requirements_configured_and_verified],
    ['Open (conflict, assumption, question)', o.requirements_open], ['Changes verified', o.changes_verified],
    ['Changes failed or partial', o.changes_failed_or_partial], ['Outcome unknown', o.changes_outcome_unknown],
    ['Tests passed', o.tests_passed], ['Tests failed', o.tests_failed], ['Tests blocked or not run', o.tests_blocked_or_not_executed],
    ['Integrations verified', `${o.integrations_verified} / ${o.integrations_identified}`]];
  return `<div class="card cs-card"><div class="cs-row"><h3>Implementation readiness</h3>
    <span><button class="btn-ghost" onclick="_openDownload(${jsArg(_csBase() + '/readiness.md')}, 'readiness.md')">Markdown</button>
    <button class="btn-ghost" onclick="_openDownload(${jsArg(_csBase() + '/readiness.xlsx')}, 'readiness.xlsx')">Excel</button></span></div>
    <p class="cs-note">${escapeHtml(rep.basis)}</p>
    <div class="cs-tiles">${tiles.map(([l, v]) => `<div class="cs-tile"><div class="cs-tile-v">${escapeHtml(v)}</div><div class="cs-note">${l}</div></div>`).join('')}</div>
    <h4>Processes</h4>${Object.keys(rep.processes).length ? Object.entries(rep.processes).map(([name, p]) => `
      <table class="cs-table"><tr><th colspan="2">${escapeHtml(name)}</th></tr>
      <tr><td>Configuration</td><td>${escapeHtml(p.configuration)}</td></tr><tr><td>Functional testing</td><td>${escapeHtml(p.functional_testing)}</td></tr>
      <tr><td>Integration</td><td>${escapeHtml(p.integration)}</td></tr><tr><td>Security</td><td>${escapeHtml(p.security)}</td></tr>
      <tr><td>End to end</td><td><b>${escapeHtml(p.end_to_end_label)}</b></td></tr></table>`).join('') : '<div class="cs-note">No process has configuration requirements yet.</div>'}
    <h4>Outstanding actions</h4>${rep.outstanding_actions.length ? `<ol class="cs-list">${rep.outstanding_actions.map((a) => `<li>${escapeHtml(a)}</li>`).join('')}</ol>` : '<div class="cs-note">None recorded.</div>'}
  </div>`;
}

// ── Setup › Fusion connections (platform administrators) ──────────────────────
async function fcInit() {
  const body = _csEl('fc-body');
  body.innerHTML = '<div class="cs-empty">Loading…</div>';
  let conns, fscr, projects;
  try {
    [conns, fscr, projects] = await Promise.all([_csJson('/api/config-platform/connections'),
      _csJson('/api/config-platform/fscr'), _csJson('/api/copilot/projects')]);
  } catch (e) {
    body.innerHTML = `<div class="cs-empty">${escapeHtml(e.message)}</div>`;
    return;
  }
  body.innerHTML = `
  <div class="card cs-card"><h3>Oracle FSCR</h3>
    <div>${fscr.ready ? _csBadge('PASS') + ' Installed' : _csBadge('BLOCKED') + ' ' + escapeHtml(fscr.problem)} · pinned commit ${escapeHtml(fscr.pinned_commit.slice(0, 10))} · ${fscr.skills} skills catalogued</div>
    <div class="cs-note">Executable in this phase: ${fscr.executable_operations.map((o) => escapeHtml(o.task_code + ' ' + o.operation)).join(', ')} · configuration writes ${fscr.config_execution_enabled ? 'enabled (ENABLE_CONFIG_EXECUTION)' : 'disabled (ENABLE_CONFIG_EXECUTION is off)'}</div>
    <div class="cs-risk"><b>Pilot connection model.</b> Sign-in uses FSCR's PKCE login, which opens a browser on the QAVA server host. Tokens stay in FSCR's own cache for each environment; QAVA never stores or shows them. Hosted, multi-customer use needs a redirect-based OAuth flow and encrypted, tenant-isolated token storage first.</div></div>
  <div class="card cs-card"><h3>Register a Fusion environment</h3>
    <form class="cs-form" onsubmit="fcRegister(event)">
      <label>Project <select id="fc-project">${projects.map((p) => `<option value="${p.id}">${escapeHtml(p.name)}</option>`).join('')}</select></label>
      <label>Environment name <input id="fc-name" required maxlength="64" placeholder="northwind-dev"></label>
      <label>Tier <select id="fc-tier"><option>DEV</option><option>TEST</option><option>PROD</option></select></label>
      <label>Fusion URL <input id="fc-url" required placeholder="https://xxxx-dev1.fa.ocs.oraclecloud.com"></label>
      <label>OAuth public client id <input id="fc-client" required></label>
      <label>Identity domain URL (optional) <input id="fc-iam"></label>
      <label>OAuth scope <input id="fc-scope" placeholder="as created in the identity domain"></label>
      <button class="btn-primary" type="submit">Register</button></form>
    <p class="cs-note">PROD can be registered for reads only. Writes are refused outside DEV and TEST.</p></div>
  <div class="card cs-card"><h3>Connections</h3>${conns.connections.length ? conns.connections.map((c) => {
    const pf = c.last_preflight || {};
    return `<div class="cs-int"><div class="cs-row"><b>${escapeHtml(c.environment_name)}</b> ${_csBadge(c.tier)} ${_csBadge(c.login_state)}
      ${c.instance_fingerprint ? _csBadge('PASS') : '<span class="cs-note">preflight not passed</span>'}</div>
      <div class="cs-note">project ${c.project_id} · ${escapeHtml(c.pod_url)} · release ${escapeHtml(c.fusion_release || 'unknown')} · maintenance pack ${escapeHtml(c.maintenance_pack || 'unknown')}</div>
      ${pf.checks ? `<div class="cs-note">Last preflight: ${Object.entries(pf.checks).map(([k, v]) => `${escapeHtml(k)} ${v ? '✓' : '✗'}`).join(' · ')} — ${escapeHtml(pf.summary || '')}</div>` : ''}
      <div class="cs-actions">
        <button class="btn-outline" onclick="fcAct(${c.project_id}, ${c.environment_profile_id}, 'approve')">Approve for 90 days</button>
        <button class="btn-outline" onclick="fcAct(${c.project_id}, ${c.environment_profile_id}, 'connect')">Connect (sign in)</button>
        <button class="btn-outline" onclick="fcAct(${c.project_id}, ${c.environment_profile_id}, 'status')">Refresh status</button>
        <button class="btn-outline" onclick="fcAct(${c.project_id}, ${c.environment_profile_id}, 'preflight')">Run preflight</button>
        <button class="btn-ghost" onclick="fcAct(${c.project_id}, ${c.environment_profile_id}, 'disconnect')">Disconnect</button></div></div>`;
  }).join('') : '<div class="cs-empty">No Fusion environments registered.</div>'}</div>
  <div id="fc-msg" class="cs-msg"></div>`;
}
async function fcRegister(ev) {
  ev.preventDefault();
  const scope = _csEl('fc-scope').value.trim();
  try {
    await _csJson('/api/config-platform/connections', { method: 'POST', body: JSON.stringify({
      project_id: Number(_csEl('fc-project').value), environment_name: _csEl('fc-name').value.trim(),
      tier: _csEl('fc-tier').value, pod_url: _csEl('fc-url').value.trim(), oauth_client_id: _csEl('fc-client').value.trim(),
      iam_domain_url: _csEl('fc-iam').value.trim(), scopes: scope ? { scope } : {} }) });
    fcInit();
  } catch (e) { alert(e.message); }
}
async function fcAct(projectId, envId, action) {
  const base = `/api/config-platform/projects/${projectId}/connections/${envId}`;
  try {
    const out = action === 'status' ? await _csJson(`${base}/status`)
      : await _csJson(`${base}/${action}`, { method: 'POST', body: action === 'approve' ? JSON.stringify({ days: 90 }) : undefined });
    const msg = action === 'connect' ? (out.note || out.error || out.output || JSON.stringify(out))
      : action === 'preflight' ? 'Preflight started through FSCR; refresh status in a few minutes.' : 'Done.';
    await fcInit();
    _csEl('fc-msg').textContent = msg;
  } catch (e) { alert(e.message); }
}
