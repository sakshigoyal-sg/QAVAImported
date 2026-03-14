// Oracle Fusion AI Portal — Multi-page JS controller

// ── Page Router ───────────────────────────────────────────────────────────────

function navigateTo(page) {
  document.querySelectorAll('.page').forEach(p => p.classList.add('hidden'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));

  const pageEl = document.getElementById('page-' + page);
  if (pageEl) pageEl.classList.remove('hidden');

  const navEl = document.querySelector(`.nav-item[data-page="${page}"]`);
  if (navEl) navEl.classList.add('active');

  // Reset page state on navigate
  if (page === 'testgen') { if (typeof tgResetToIdle === 'function') tgResetToIdle(); }
  if (page === 'impact')  { if (typeof iaResetToIdle === 'function') iaResetToIdle(); }
  if (page === 'video')   { if (typeof vcResetToIdle === 'function') vcResetToIdle(); }
  if (page === 'history') loadHistory();
  if (page === 'kb')      { if (typeof kbLoad === 'function') kbLoad(); }
}

// ── Provider config hints ─────────────────────────────────────────────────────

const PROVIDER_HINTS = {
  anthropic: { hint: 'Get your key at console.anthropic.com', placeholder: 'sk-ant-api03-...' },
  openai:    { hint: 'Get your key at platform.openai.com',   placeholder: 'sk-proj-...' },
  groq:      { hint: 'Free tier — get your key at console.groq.com', placeholder: 'gsk_...' },
  gemini:    { hint: 'Get your key at aistudio.google.com',   placeholder: 'AIza...' },
  oci:       { hint: 'Paste your OCI config JSON below',      placeholder: '' },
};
const PROVIDER_MODELS = {
  anthropic: 'claude-opus-4-5',
  openai:    'gpt-4o',
  groq:      'llama-3.3-70b-versatile',
  gemini:    'gemini-2.0-flash',
  oci:       'cohere.command-r-plus',
};

function _applyProviderUI(prefix, provider) {
  document.getElementById(`${prefix}-provider`).value = provider;
  document.querySelectorAll(`#page-${prefix === 'tg' ? 'testgen' : 'impact'} .provider-tab`).forEach(btn => {
    btn.classList.toggle('active', btn.dataset.provider === provider);
  });

  const info = PROVIDER_HINTS[provider] || PROVIDER_HINTS.anthropic;
  const keyPanel = document.getElementById(`${prefix}-key-panel`);
  const ociPanel = document.getElementById(`${prefix}-oci-panel`);
  const modelInput = document.getElementById(`${prefix}-model`);
  const hintEl = document.getElementById(`${prefix}-provider-hint`);

  if (provider === 'oci') {
    keyPanel.classList.add('hidden');
    ociPanel.classList.remove('hidden');
  } else {
    keyPanel.classList.remove('hidden');
    ociPanel.classList.add('hidden');
    document.getElementById(`${prefix}-api-key`).placeholder = info.placeholder;
    if (hintEl) hintEl.textContent = info.hint;
  }
  if (modelInput) modelInput.placeholder = `e.g. ${PROVIDER_MODELS[provider]} (leave blank for default)`;
}

function _getApiKey(prefix) {
  const provider = document.getElementById(`${prefix}-provider`).value;
  if (provider === 'oci') {
    return document.getElementById(`${prefix}-oci-config`).value.trim();
  }
  return document.getElementById(`${prefix}-api-key`).value.trim();
}

// ── Utilities ─────────────────────────────────────────────────────────────────

function escapeHtml(str) {
  return String(str).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function formatElapsed(secs) {
  secs = Math.floor(secs);
  if (secs < 60) return secs + 's';
  return Math.floor(secs / 60) + 'm ' + (secs % 60) + 's';
}

function _showCards(prefix, active) {
  const cards = ['idle', 'progress', 'results', 'error'];
  cards.forEach(name => {
    const el = document.getElementById(`${prefix}-${name}-state`);
    if (el) el.classList.toggle('hidden', name !== active);
  });
}

function _setStep(id, state) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.remove('active', 'done');
  if (state) el.classList.add(state);
}

// ═══════════════════════════════════════════════════════════════════════
// TEST GENERATOR
// ═══════════════════════════════════════════════════════════════════════

let tgJobId = null;
let tgPollInterval = null;
let tgElapsedInterval = null;
let tgElapsedSecs = 0;
let tgSelectedFiles = [];   // multi-file queue
let tgBatchIndex = 0;       // current file being processed

function tgSelectProvider(p) { _applyProviderUI('tg', p); tgUpdateButton(); }

function tgToggleKey() {
  const input = document.getElementById('tg-api-key');
  const btn = document.getElementById('tg-toggle-key-btn');
  if (input.type === 'password') { input.type = 'text'; btn.textContent = '🙈'; }
  else { input.type = 'password'; btn.textContent = '👁'; }
}

function tgUpdateButton() {
  const btn = document.getElementById('tg-generate-btn');
  if (!btn) return;
  const apiKey = _getApiKey('tg');
  const hasFiles = tgSelectedFiles.length > 0;
  btn.disabled = !hasFiles || !apiKey || !!tgPollInterval;
  const note = document.getElementById('tg-generate-note');
  if (note) {
    if (!hasFiles) note.textContent = 'Upload files and enter your API key to begin';
    else if (!apiKey) note.textContent = 'Enter your API key to begin';
    else if (tgPollInterval) note.textContent = 'Processing...';
    else note.textContent = tgSelectedFiles.length > 1 ? `${tgSelectedFiles.length} files queued` : '';
  }
}

// Drop zone
document.addEventListener('DOMContentLoaded', () => {
  _applyProviderUI('tg', 'anthropic');
  _applyProviderUI('ia', 'anthropic');

  const tgZone = document.getElementById('tg-drop-zone');
  if (tgZone) {
    tgZone.addEventListener('dragover', e => { e.preventDefault(); tgZone.classList.add('drag-over'); });
    tgZone.addEventListener('dragleave', () => tgZone.classList.remove('drag-over'));
    tgZone.addEventListener('drop', e => {
      e.preventDefault();
      tgZone.classList.remove('drag-over');
      const files = Array.from(e.dataTransfer.files);
      if (files.length) tgHandleFiles(files);
    });
  }

  const iaZone = document.getElementById('ia-drop-zone');
  if (iaZone) {
    iaZone.addEventListener('dragover', e => { e.preventDefault(); iaZone.classList.add('drag-over'); });
    iaZone.addEventListener('dragleave', () => iaZone.classList.remove('drag-over'));
    iaZone.addEventListener('drop', e => {
      e.preventDefault();
      iaZone.classList.remove('drag-over');
      const files = Array.from(e.dataTransfer.files);
      if (files.length) iaHandleFiles(files);
    });
  }
});

function tgOnFileSelected(event) {
  const files = Array.from(event.target.files);
  if (files.length) tgHandleFiles(files);
}

function tgHandleFiles(files) {
  const allowed = ['.pdf', '.docx', '.doc', '.xlsx', '.xls'];
  const valid = []; const errors = [];

  files.forEach(file => {
    const ext = '.' + file.name.split('.').pop().toLowerCase();
    const sizeMB = file.size / (1024 * 1024);
    if (!allowed.includes(ext)) errors.push(`"${file.name}": unsupported type`);
    else if (sizeMB > 50) errors.push(`"${file.name}": too large (${sizeMB.toFixed(1)} MB, max 50 MB)`);
    else valid.push(file);
  });

  // Add valid files, deduplicate by name
  valid.forEach(f => {
    if (!tgSelectedFiles.find(x => x.name === f.name)) tgSelectedFiles.push(f);
  });

  if (tgSelectedFiles.length === 0) {
    tgSetDropZone('error', errors[0] || 'No valid files', 'Click to try again');
    tgUpdateButton();
    return;
  }

  tgRenderFileList();
  if (tgSelectedFiles.length === 1) tgAutoDetectDocType(tgSelectedFiles[0].name);
  if (errors.length) setTimeout(() => alert('Some files were skipped:\n' + errors.join('\n')), 100);
  tgUpdateButton();
}

function tgRenderFileList() {
  const count = tgSelectedFiles.length;
  if (count === 0) { tgSetDropZone('idle', 'Drop your FDD, TDD, or Test Case file here', ''); return; }

  const zone = document.getElementById('tg-drop-zone');
  zone.classList.add('has-file');
  const icon = document.getElementById('tg-drop-icon');
  if (icon) icon.innerHTML = count > 1
    ? `<div class="file-count-badge">${count}</div>`
    : _ICON_OK;
  document.getElementById('tg-drop-text').textContent = count === 1
    ? tgSelectedFiles[0].name
    : `${count} files selected`;
  document.getElementById('tg-drop-sub').textContent = count === 1
    ? `${(tgSelectedFiles[0].size / 1048576).toFixed(2)} MB · Click to add more`
    : `Click to add more files`;

  // Render file list below zone
  const info = document.getElementById('tg-file-info');
  info.classList.remove('hidden');
  info.innerHTML = tgSelectedFiles.map((f, i) => {
    const sizeMB = (f.size / 1048576).toFixed(2);
    return `<div class="file-list-row"><span class="file-list-num">${i+1}</span><span class="file-info-name">${escapeHtml(f.name)}</span><span class="file-info-size">${sizeMB} MB</span><span class="file-remove" onclick="tgRemoveFile(${i})" title="Remove">&#10005;</span></div>`;
  }).join('');
}

function tgRemoveFile(idx) {
  tgSelectedFiles.splice(idx, 1);
  tgRenderFileList();
  tgUpdateButton();
}

const _ICON_UPLOAD = `<svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="#ea1b3d" stroke-width="1.5"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>`;
const _ICON_OK    = `<svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="#15803d" stroke-width="2"><polyline points="20 6 9 17 4 12"/></svg>`;
const _ICON_ERR   = `<svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="#ea1b3d" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`;

function tgSetDropZone(state, text, sub) {
  const zone = document.getElementById('tg-drop-zone');
  zone.classList.toggle('has-file', state === 'ok');
  const icon = document.getElementById('tg-drop-icon');
  if (icon) icon.innerHTML = state === 'ok' ? _ICON_OK : state === 'error' ? _ICON_ERR : _ICON_UPLOAD;
  document.getElementById('tg-drop-text').textContent = text;
  document.getElementById('tg-drop-sub').innerHTML = state === 'idle'
    ? `PDF &middot; DOCX &middot; XLSX &mdash; up to 30 MB &middot; or <span class="drop-link">browse files</span>`
    : sub;
}

function tgClearFile() {
  tgSelectedFiles = [];
  tgSetDropZone('idle', 'Drop your FDD, TDD, or Test Case files here', '');
  const info = document.getElementById('tg-file-info');
  info.classList.add('hidden');
  info.innerHTML = '';
  document.getElementById('tg-file-input').value = '';
  tgUpdateButton();
}

function tgAutoDetectDocType(filename) {
  const lower = filename.toLowerCase();
  const sel = document.getElementById('tg-doc-type');
  if (lower.includes('fdd') || lower.includes('functional')) sel.value = 'FDD';
  else if (lower.includes('tdd') || lower.includes('technical')) sel.value = 'TDD';
  else if (lower.includes('tc') || lower.includes('test')) sel.value = 'EXISTING_TC';
  else sel.value = 'AUTO';
}

async function tgStartGeneration() {
  if (!tgSelectedFiles.length) return;
  const apiKey = _getApiKey('tg');
  if (!apiKey) { alert('Please enter your API key.'); return; }

  // Clear any previous error
  const errEl = document.getElementById('tg-error-message');
  if (errEl) errEl.textContent = '';

  tgBatchIndex = 0;
  await tgProcessNextFile(apiKey);
}

async function tgProcessNextFile(apiKey) {
  if (tgBatchIndex >= tgSelectedFiles.length) return;

  const file = tgSelectedFiles[tgBatchIndex];
  const total = tgSelectedFiles.length;
  const current = tgBatchIndex + 1;

  const provider = document.getElementById('tg-provider').value;
  const formData = new FormData();
  formData.append('file', file);
  formData.append('api_key', apiKey);
  formData.append('provider', provider);
  formData.append('model', document.getElementById('tg-model').value.trim());
  formData.append('doc_type', document.getElementById('tg-doc-type').value);
  const tgWebhook = (document.getElementById('tg-webhook') || {}).value || '';
  if (tgWebhook.trim()) formData.append('notify_webhook', tgWebhook.trim());

  document.getElementById('tg-generate-btn').disabled = true;
  document.getElementById('tg-generate-btn-text').textContent =
    total > 1 ? `Uploading ${current} of ${total}...` : 'Uploading...';

  try {
    const res = await fetch('/upload', { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `Upload failed (${res.status})`);

    tgJobId = data.job_id;
    // Store the apiKey on window so the poll callback can start the next file
    window._tgApiKey = apiKey;
    window._tgBatchTotal = total;
    tgStartProgress(current, total, file.name);
  } catch (err) {
    _showCards('tg', 'error');
    document.getElementById('tg-error-message').textContent = err.message;
  }
}

function tgStartProgress(current, total, filename) {
  tgElapsedSecs = 0;
  _showCards('tg', 'progress');
  ['tg-pstep-parsing','tg-pstep-analyzing','tg-pstep-generating','tg-pstep-building'].forEach(id => _setStep(id, null));

  // Update card title to show batch info
  const cardTitle = document.querySelector('#tg-progress-state .card-title');
  if (cardTitle) {
    cardTitle.innerHTML = total > 1
      ? `Generating Test Cases <span style="font-weight:300;color:#676775;text-transform:none;letter-spacing:0;font-size:12px;">&mdash; File ${current} of ${total}: ${escapeHtml(filename)}</span> <span class="elapsed-pill" id="tg-elapsed">0s</span>`
      : `Generating Test Cases <span class="elapsed-pill" id="tg-elapsed">0s</span>`;
  }

  tgElapsedInterval = setInterval(() => {
    tgElapsedSecs++;
    const el = document.getElementById('tg-elapsed');
    if (el) el.textContent = formatElapsed(tgElapsedSecs);
  }, 1000);

  tgPollInterval = setInterval(tgPoll, 2000);
}

async function tgPoll() {
  if (!tgJobId) return;
  try {
    const res = await fetch(`/status/${tgJobId}`);
    if (!res.ok) {
      if (res.status === 404) { tgStopAll(); _showCards('tg', 'error'); document.getElementById('tg-error-message').textContent = 'Job not found. Server may have restarted.'; }
      return;
    }
    const data = await res.json();
    tgUpdateProgress(data);
    if (data.status === 'complete') {
      tgStopAll();
      tgBatchIndex++;
      const total = window._tgBatchTotal || 1;
      if (tgBatchIndex < tgSelectedFiles.length) {
        // More files to process — show a brief "File N done" then start next
        const msgEl = document.getElementById('tg-progress-msg');
        if (msgEl) msgEl.textContent = `File ${tgBatchIndex} of ${total} complete. Starting next...`;
        setTimeout(() => tgProcessNextFile(window._tgApiKey), 800);
      } else {
        // All files done — show results for last job; history has all
        tgShowResults(data);
      }
    }
    else if (data.status === 'failed') { tgStopAll(); _showCards('tg', 'error'); document.getElementById('tg-error-message').textContent = data.error || 'Generation failed.'; }
  } catch (err) {
    tgStopAll();
    _showCards('tg', 'error');
    document.getElementById('tg-error-message').textContent = 'Lost connection to server.';
  }
}

function tgUpdateProgress(data) {
  const pct = data.progress || 0;
  const bar = document.getElementById('tg-progress-bar');
  if (bar) bar.style.width = pct + '%';
  const pctEl = document.getElementById('tg-progress-pct');
  if (pctEl) pctEl.textContent = pct + '%';
  const msgEl = document.getElementById('tg-progress-msg');
  if (msgEl) msgEl.textContent = data.message || '';

  const s = data.status;
  if (s === 'parsing') { _setStep('tg-pstep-parsing', 'active'); }
  else if (s === 'analyzing') { _setStep('tg-pstep-parsing', 'done'); _setStep('tg-pstep-analyzing', 'active'); }
  else if (s === 'generating') { _setStep('tg-pstep-parsing', 'done'); _setStep('tg-pstep-analyzing', 'done'); _setStep('tg-pstep-generating', 'active'); }
  else if (s === 'building') { _setStep('tg-pstep-parsing', 'done'); _setStep('tg-pstep-analyzing', 'done'); _setStep('tg-pstep-generating', 'done'); _setStep('tg-pstep-building', 'active'); }
  else if (s === 'complete') { ['tg-pstep-parsing','tg-pstep-analyzing','tg-pstep-generating','tg-pstep-building'].forEach(id => _setStep(id, 'done')); }
}

function tgShowResults(data) {
  const stats = data.stats || {};
  const elapsed = stats.elapsed_seconds || tgElapsedSecs;

  document.getElementById('tg-results-time').textContent = formatElapsed(elapsed);
  const detectedModule = stats.detected_module || 'Oracle Fusion';
  const detectedRelease = stats.detected_release || '';
  const subtitle = detectedRelease ? `${detectedModule} · ${detectedRelease} · Ready for download` : `${detectedModule} · Ready for download`;
  document.getElementById('tg-results-subtitle').textContent = subtitle;

  const statCards = [
    { value: stats.scenarios_count || 0, label: 'Scenarios', color: '#1E3C78' },
    { value: stats.test_cases_count || 0, label: 'Test Cases', color: '#C50034' },
    { value: stats.positive_count || 0, label: 'Positive', color: '#065f46' },
    { value: stats.negative_count || 0, label: 'Negative', color: '#991b1b' },
    { value: stats.security_count || 0, label: 'Security', color: '#9d174d' },
    { value: stats.requirements_covered || 0, label: 'Req. Covered', color: '#1a7a3c' },
  ];
  document.getElementById('tg-stats-grid').innerHTML = statCards.map(s =>
    `<div class="stat-card" style="--color:${s.color}"><div class="stat-value">${s.value}</div><div class="stat-label">${s.label}</div></div>`
  ).join('');

  const total = Math.max(stats.test_cases_count || 1, 1);
  const pos = stats.positive_count || 0;
  const neg = stats.negative_count || 0;
  const bnd = stats.boundary_count || 0;

  document.getElementById('tg-bar-positive').style.width = Math.round((pos / total) * 100) + '%';
  document.getElementById('tg-bar-negative').style.width = Math.round((neg / total) * 100) + '%';
  document.getElementById('tg-bar-boundary').style.width = Math.round((bnd / total) * 100) + '%';
  document.getElementById('tg-count-positive').textContent = pos;
  document.getElementById('tg-count-negative').textContent = neg;
  document.getElementById('tg-count-boundary').textContent = bnd;
  document.getElementById('tg-breakdown-total').textContent = `${total} total`;

  _showCards('tg', 'results');
}

function tgStopAll() {
  if (tgPollInterval) { clearInterval(tgPollInterval); tgPollInterval = null; }
  if (tgElapsedInterval) { clearInterval(tgElapsedInterval); tgElapsedInterval = null; }
}

function tgResetToIdle() {
  tgStopAll();
  tgJobId = null;
  tgBatchIndex = 0;
  _showCards('tg', 'idle');
  const bar = document.getElementById('tg-progress-bar');
  if (bar) bar.style.width = '0%';
  document.getElementById('tg-generate-btn-text').textContent = 'Generate Test Cases';
  tgClearFile();
}


// ═══════════════════════════════════════════════════════════════════════
// IMPACT ANALYZER
// ═══════════════════════════════════════════════════════════════════════

let iaJobId = null;
let iaPollInterval = null;
let iaElapsedInterval = null;
let iaElapsedSecs = 0;
let iaSelectedFiles = [];
let iaInputMode = 'paste'; // 'paste' | 'file'

function iaSelectProvider(p) { _applyProviderUI('ia', p); iaUpdateButton(); }

function iaToggleKey() {
  const input = document.getElementById('ia-api-key');
  const btn = document.getElementById('ia-toggle-key-btn');
  if (input.type === 'password') { input.type = 'text'; btn.textContent = '🙈'; }
  else { input.type = 'password'; btn.textContent = '👁'; }
}

function iaToggleInput(mode) {
  iaInputMode = mode;
  document.getElementById('ia-paste-panel').classList.toggle('hidden', mode !== 'paste');
  document.getElementById('ia-file-panel').classList.toggle('hidden', mode !== 'file');
  document.getElementById('ia-btn-paste').classList.toggle('active', mode === 'paste');
  document.getElementById('ia-btn-file').classList.toggle('active', mode === 'file');
  iaUpdateButton();
}

function iaUpdateButton() {
  const btn = document.getElementById('ia-analyze-btn');
  if (!btn) return;
  const apiKey = _getApiKey('ia');
  let hasInput = false;
  if (iaInputMode === 'paste') {
    hasInput = !!document.getElementById('ia-release-text').value.trim();
  } else {
    hasInput = iaSelectedFiles.length > 0;
  }
  btn.disabled = !hasInput || !apiKey || !!iaPollInterval;
  const note = document.getElementById('ia-generate-note');
  if (note) note.textContent = btn.disabled ? 'Enter release notes and your API key to begin' : '';
}

function iaOnFileSelected(event) {
  const files = Array.from(event.target.files);
  if (files.length) iaHandleFiles(files);
}

function iaHandleFiles(files) {
  const allowed = ['.pdf', '.docx', '.doc', '.xlsx', '.xls'];
  const valid = []; const errors = [];
  files.forEach(file => {
    const ext = '.' + file.name.split('.').pop().toLowerCase();
    const sizeMB = file.size / (1024 * 1024);
    if (!allowed.includes(ext)) errors.push(`"${file.name}": unsupported type`);
    else if (sizeMB > 50) errors.push(`"${file.name}": too large (${sizeMB.toFixed(1)} MB, max 50 MB)`);
    else valid.push(file);
  });
  valid.forEach(f => {
    if (!iaSelectedFiles.find(x => x.name === f.name)) iaSelectedFiles.push(f);
  });
  if (iaSelectedFiles.length === 0) {
    iaSetDropZone('error', errors[0] || 'No valid files', 'Click to try again');
    iaUpdateButton(); return;
  }
  iaRenderFileList();
  if (errors.length) setTimeout(() => alert('Some files were skipped:\n' + errors.join('\n')), 100);
  iaUpdateButton();
}

function iaRenderFileList() {
  const count = iaSelectedFiles.length;
  if (count === 0) { iaSetDropZone('idle', 'Drop release notes files here', ''); return; }
  const zone = document.getElementById('ia-drop-zone');
  zone.classList.add('has-file');
  const icon = document.getElementById('ia-drop-icon');
  if (icon) icon.innerHTML = count > 1 ? `<div class="file-count-badge">${count}</div>` : _ICON_OK;
  document.getElementById('ia-drop-text').textContent = count === 1 ? iaSelectedFiles[0].name : `${count} files selected`;
  document.getElementById('ia-drop-sub').textContent = count === 1
    ? `${(iaSelectedFiles[0].size / 1048576).toFixed(2)} MB · Click to add more`
    : 'Click to add more files';
  const info = document.getElementById('ia-file-info');
  info.classList.remove('hidden');
  info.innerHTML = iaSelectedFiles.map((f, i) => {
    const sizeMB = (f.size / 1048576).toFixed(2);
    return `<div class="file-list-row"><span class="file-list-num">${i+1}</span><span class="file-info-name">${escapeHtml(f.name)}</span><span class="file-info-size">${sizeMB} MB</span><span class="file-remove" onclick="iaRemoveFile(${i})" title="Remove">&#10005;</span></div>`;
  }).join('');
}

function iaRemoveFile(idx) {
  iaSelectedFiles.splice(idx, 1);
  iaRenderFileList();
  iaUpdateButton();
}

function iaSetDropZone(state, text, sub) {
  const zone = document.getElementById('ia-drop-zone');
  zone.classList.toggle('has-file', state === 'ok');
  const icon = document.getElementById('ia-drop-icon');
  if (icon) icon.innerHTML = state === 'ok' ? _ICON_OK : state === 'error' ? _ICON_ERR : _ICON_UPLOAD;
  document.getElementById('ia-drop-text').textContent = text;
  document.getElementById('ia-drop-sub').innerHTML = state === 'idle'
    ? `PDF &middot; DOCX &middot; XLSX &mdash; up to 30 MB each &middot; or <span class="drop-link">browse files</span>`
    : sub;
}

function iaClearFile() {
  iaSelectedFiles = [];
  iaSetDropZone('idle', 'Drop release notes files here', '');
  const info = document.getElementById('ia-file-info');
  info.classList.add('hidden');
  info.innerHTML = '';
  document.getElementById('ia-file-input').value = '';
  iaUpdateButton();
}

async function iaStartAnalysis() {
  const apiKey = _getApiKey('ia');
  if (!apiKey) { alert('Please enter your API key.'); return; }

  // Clear any previous error
  const errEl = document.getElementById('ia-error-message');
  if (errEl) errEl.textContent = '';

  const provider = document.getElementById('ia-provider').value;
  const formData = new FormData();
  formData.append('api_key', apiKey);
  formData.append('provider', provider);
  formData.append('model', document.getElementById('ia-model').value.trim());
  formData.append('oracle_release', document.getElementById('ia-oracle-release').value);
  formData.append('module', document.getElementById('ia-module').value);

  if (iaInputMode === 'paste') {
    const text = document.getElementById('ia-release-text').value.trim();
    if (!text) { alert('Please paste release notes text.'); return; }
    formData.append('release_text', text);
  } else {
    if (!iaSelectedFiles.length) { alert('Please select a file.'); return; }
    // For multiple files: append them all; backend will concatenate parsed text
    iaSelectedFiles.forEach(f => formData.append('file', f));
  }
  const iaWebhook = (document.getElementById('ia-webhook') || {}).value || '';
  if (iaWebhook.trim()) formData.append('notify_webhook', iaWebhook.trim());

  document.getElementById('ia-analyze-btn').disabled = true;
  document.getElementById('ia-analyze-btn-text').textContent = 'Submitting...';

  try {
    const res = await fetch('/impact/analyze', { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `Submit failed (${res.status})`);

    iaJobId = data.job_id;
    iaStartProgress();
  } catch (err) {
    _showCards('ia', 'error');
    document.getElementById('ia-error-message').textContent = err.message;
  }
}

function iaStartProgress() {
  iaElapsedSecs = 0;
  _showCards('ia', 'progress');
  ['ia-pstep-analyzing','ia-pstep-generating','ia-pstep-building'].forEach(id => _setStep(id, null));

  iaElapsedInterval = setInterval(() => {
    iaElapsedSecs++;
    const el = document.getElementById('ia-elapsed');
    if (el) el.textContent = formatElapsed(iaElapsedSecs);
  }, 1000);

  iaPollInterval = setInterval(iaPoll, 2000);
}

async function iaPoll() {
  if (!iaJobId) return;
  try {
    const res = await fetch(`/status/${iaJobId}`);
    if (!res.ok) {
      if (res.status === 404) { iaStopAll(); _showCards('ia', 'error'); document.getElementById('ia-error-message').textContent = 'Job not found.'; }
      return;
    }
    const data = await res.json();
    iaUpdateProgress(data);
    if (data.status === 'complete') { iaStopAll(); iaShowResults(data); }
    else if (data.status === 'failed') { iaStopAll(); _showCards('ia', 'error'); document.getElementById('ia-error-message').textContent = data.error || 'Analysis failed.'; }
  } catch (err) {
    iaStopAll();
    _showCards('ia', 'error');
    document.getElementById('ia-error-message').textContent = 'Lost connection to server.';
  }
}

function iaUpdateProgress(data) {
  const pct = data.progress || 0;
  const bar = document.getElementById('ia-progress-bar');
  if (bar) bar.style.width = pct + '%';
  const pctEl = document.getElementById('ia-progress-pct');
  if (pctEl) pctEl.textContent = pct + '%';
  const msgEl = document.getElementById('ia-progress-msg');
  if (msgEl) msgEl.textContent = data.message || '';

  const s = data.status;
  if (s === 'analyzing' || s === 'queued') { _setStep('ia-pstep-analyzing', 'active'); }
  else if (s === 'generating') { _setStep('ia-pstep-analyzing', 'done'); _setStep('ia-pstep-generating', 'active'); }
  else if (s === 'building') { _setStep('ia-pstep-analyzing', 'done'); _setStep('ia-pstep-generating', 'done'); _setStep('ia-pstep-building', 'active'); }
  else if (s === 'complete') { ['ia-pstep-analyzing','ia-pstep-generating','ia-pstep-building'].forEach(id => _setStep(id, 'done')); }
}

async function iaShowResults(data) {
  const stats = data.stats || {};
  const elapsed = stats.elapsed_seconds || iaElapsedSecs;
  const risk = stats.overall_risk || 'Unknown';
  const release = stats.release_version || document.getElementById('ia-oracle-release').value;

  document.getElementById('ia-results-time').textContent = formatElapsed(elapsed);
  document.getElementById('ia-results-subtitle').textContent = `Oracle ${release} · Overall Risk: ${risk}`;

  const riskBadge = document.getElementById('ia-risk-badge');
  if (riskBadge) {
    riskBadge.textContent = `Risk: ${risk}`;
    riskBadge.className = 'header-badge impact-badge risk-' + risk.toLowerCase();
    riskBadge.style.display = '';
  }

  const statCards = [
    { value: stats.total_impacted_modules || 0, label: 'Modules Impacted', color: '#ea1b3d' },
    { value: stats.high_severity_count || 0,    label: 'High Severity',    color: '#b91c1c' },
    { value: stats.breaking_changes || 0,        label: 'Breaking Changes', color: '#92400e' },
    { value: stats.total_regression_areas || 0,  label: 'Regression Areas', color: '#15803d' },
    { value: stats.total_actions || 0,            label: 'Actions Required', color: '#7c1fa8' },
    { value: stats.deprecated_items || 0,         label: 'Deprecated',      color: '#b45309' },
  ];
  document.getElementById('ia-stats-grid').innerHTML = statCards.map(s =>
    `<div class="stat-card" style="--color:${s.color}"><div class="stat-value">${s.value}</div><div class="stat-label">${s.label}</div></div>`
  ).join('');

  const summary = stats.executive_summary;
  if (summary) {
    document.getElementById('ia-summary-text').textContent = summary;
    document.getElementById('ia-summary-box').style.display = 'block';
  }

  // Fetch JSON and render in-page detailed view
  try {
    const res = await fetch(`/download/${iaJobId}?format=json`);
    if (res.ok) {
      const blob = await res.blob();
      const text = await blob.text();
      const full = JSON.parse(text);
      const analysis = full.analysis || full;
      iaRenderDetailedView(analysis);
    }
  } catch (e) { /* detail view optional */ }

  _showCards('ia', 'results');
}

function iaRenderDetailedView(analysis) {
  const container = document.getElementById('ia-detail-view');
  if (!container) return;

  const SCOLOR = { High: '#b91c1c', Medium: '#b45309', Low: '#15803d' };
  const PCOLOR = { P1: '#b91c1c', P2: '#b45309', P3: '#15803d' };
  const CTAG   = { Breaking: '#b91c1c', Removed: '#7f1d1d', Deprecated: '#b45309', Enhanced: '#1d4ed8', New: '#15803d' };

  const badge = (text, color) =>
    `<span style="display:inline-block;padding:2px 8px;border-radius:2px;font-size:10px;font-weight:700;background:${color}20;color:${color};border:1px solid ${color}40;letter-spacing:0.04em;">${escapeHtml(text)}</span>`;

  const section = (title, html) =>
    `<div class="ia-detail-section"><div class="ia-detail-section-title">${escapeHtml(title)}</div>${html}</div>`;

  let html = '';

  // Impacted Modules
  const modules = analysis.impacted_modules || [];
  if (modules.length) {
    const rows = modules.map(m => `
      <div class="ia-detail-row">
        <div class="ia-detail-row-header">
          <span class="ia-detail-name">${escapeHtml(m.module_name)}</span>
          ${badge(m.severity, SCOLOR[m.severity] || '#374151')}
          ${badge('Effort: ' + m.effort_estimate, '#374151')}
        </div>
        <p class="ia-detail-desc">${escapeHtml(m.impact_description || '')}</p>
        ${m.navigation_path ? `<div class="ia-detail-nav">&#9657; ${escapeHtml(m.navigation_path)}</div>` : ''}
        ${m.affected_features?.length ? `<div class="ia-detail-tags">${m.affected_features.map(f => `<span class="ia-tag">${escapeHtml(f)}</span>`).join('')}</div>` : ''}
      </div>`).join('');
    html += section(`Impacted Modules (${modules.length})`, rows);
  }

  // Impacted Configurations
  const configs = analysis.impacted_configurations || [];
  if (configs.length) {
    const rows = configs.map(c => `
      <div class="ia-detail-row">
        <div class="ia-detail-row-header">
          <span class="ia-detail-name">${escapeHtml(c.config_area)}</span>
          ${badge(c.severity, SCOLOR[c.severity] || '#374151')}
          ${c.module ? badge(c.module, '#374151') : ''}
        </div>
        <p class="ia-detail-desc">${escapeHtml(c.description || '')}</p>
        ${c.action_required ? `<div class="ia-detail-action">&#10003; ${escapeHtml(c.action_required)}</div>` : ''}
        ${c.navigation_path ? `<div class="ia-detail-nav">&#9657; ${escapeHtml(c.navigation_path)}</div>` : ''}
      </div>`).join('');
    html += section(`Configuration Changes (${configs.length})`, rows);
  }

  // Integrations
  const ints = analysis.impacted_integrations || [];
  if (ints.length) {
    const rows = ints.map(i => `
      <div class="ia-detail-row">
        <div class="ia-detail-row-header">
          <span class="ia-detail-name mono">${escapeHtml(i.integration_name)}</span>
          ${badge(i.change_type, CTAG[i.change_type] || '#374151')}
          ${badge(i.severity, SCOLOR[i.severity] || '#374151')}
        </div>
        <p class="ia-detail-desc">${escapeHtml(i.description || '')}</p>
        ${i.recommended_action ? `<div class="ia-detail-action">&#10003; ${escapeHtml(i.recommended_action)}</div>` : ''}
      </div>`).join('');
    html += section(`Integration Changes (${ints.length})`, rows);
  }

  // Recommended Actions
  const actions = analysis.recommended_actions || [];
  if (actions.length) {
    const rows = actions.map(a => `
      <div class="ia-detail-row">
        <div class="ia-detail-row-header">
          <span class="ia-detail-tag-id">${escapeHtml(a.action_id)}</span>
          <span class="ia-detail-name">${escapeHtml(a.title)}</span>
          ${badge(a.priority, a.priority === 'Immediate' ? '#b91c1c' : a.priority === 'Short-Term' ? '#b45309' : '#15803d')}
          ${badge(a.category, '#374151')}
        </div>
        <p class="ia-detail-desc">${escapeHtml(a.description || '')}</p>
        <div class="ia-detail-meta">Owner: ${escapeHtml(a.owner_role || '')} &middot; Effort: ${escapeHtml(a.effort || '')} &middot; ${a.due_before_go_live ? '&#9888; Due before go-live' : 'Can defer'}</div>
      </div>`).join('');
    html += section(`Recommended Actions (${actions.length})`, rows);
  }

  // Regression Areas
  const regs = analysis.regression_test_areas || [];
  if (regs.length) {
    const rows = regs.map(r => `
      <div class="ia-detail-row">
        <div class="ia-detail-row-header">
          <span class="ia-detail-name">${escapeHtml(r.area)}</span>
          ${badge(r.priority, PCOLOR[r.priority] || '#374151')}
          ${badge(r.module, '#374151')}
        </div>
        <p class="ia-detail-desc">${escapeHtml(r.rationale || '')}</p>
        ${r.test_scope ? `<div class="ia-detail-action">Scope: ${escapeHtml(r.test_scope)}</div>` : ''}
      </div>`).join('');
    html += section(`Regression Test Areas (${regs.length})`, rows);
  }

  container.innerHTML = html;
  container.style.display = 'block';
}

function iaStopAll() {
  if (iaPollInterval) { clearInterval(iaPollInterval); iaPollInterval = null; }
  if (iaElapsedInterval) { clearInterval(iaElapsedInterval); iaElapsedInterval = null; }
}

function iaResetToIdle() {
  iaStopAll();
  iaJobId = null;
  _showCards('ia', 'idle');
  const bar = document.getElementById('ia-progress-bar');
  if (bar) bar.style.width = '0%';
  document.getElementById('ia-analyze-btn-text').textContent = 'Analyze Impact';
  document.getElementById('ia-analyze-btn').disabled = true;
  document.getElementById('ia-summary-box').style.display = 'none';
  const detail = document.getElementById('ia-detail-view');
  if (detail) { detail.style.display = 'none'; detail.innerHTML = ''; }
  const riskBadge = document.getElementById('ia-risk-badge');
  if (riskBadge) { riskBadge.textContent = ''; riskBadge.style.display = 'none'; riskBadge.className = 'header-badge impact-badge'; }
  iaClearFile();
  iaUpdateButton();
}


function iaPrintPDF() {
  // Show the detail view if hidden, then trigger browser print
  const detail = document.getElementById('ia-detail-view');
  if (detail) detail.style.display = 'block';
  window.print();
}

// ═══════════════════════════════════════════════════════════════════════
// DOWNLOADS (shared)
// ═══════════════════════════════════════════════════════════════════════

function downloadFile(prefix, format) {
  const jobId = prefix === 'tg' ? tgJobId : prefix === 'ia' ? iaJobId : vcJobId;
  if (!jobId) return;
  window.location.href = `/download/${jobId}?format=${format}`;
}


// ═══════════════════════════════════════════════════════════════════════
// JOB HISTORY
// ═══════════════════════════════════════════════════════════════════════

async function loadHistory() {
  const listEl = document.getElementById('history-list');
  const emptyEl = document.getElementById('history-empty');
  if (!listEl) return;

  listEl.innerHTML = '<div class="history-loading">Loading...</div>';

  try {
    const res = await fetch('/history');
    const data = await res.json();
    const jobs = data.jobs || [];

    if (jobs.length === 0) {
      listEl.innerHTML = '';
      if (emptyEl) emptyEl.classList.remove('hidden');
      return;
    }

    if (emptyEl) emptyEl.classList.add('hidden');

    listEl.innerHTML = jobs.map(job => {
      const isComplete = job.status === 'complete';
      const isFailed = job.status === 'failed';
      const isRunning = !isComplete && !isFailed;
      const typeLabel = job.job_type === 'impact_analysis' ? 'Impact Analysis' : job.job_type === 'video_analysis' ? 'Video Capture' : 'Test Generation';
      const typeBadge = job.job_type === 'impact_analysis' ? 'badge-impact' : job.job_type === 'video_analysis' ? 'badge-video' : 'badge-testgen';
      const statusClass = isComplete ? 'status-complete' : isFailed ? 'status-failed' : 'status-running';
      const statusText = isComplete ? 'Complete' : isFailed ? 'Failed' : job.status;

      const created = new Date(job.created_at * 1000).toLocaleString();
      const elapsed = formatElapsed(job.elapsed_seconds || 0);

      let statsHtml = '';
      if (isComplete && job.stats) {
        const s = job.stats;
        if (job.job_type === 'test_generation') {
          statsHtml = `<div class="history-stats"><span>${s.test_cases_count || 0} test cases</span><span>${s.scenarios_count || 0} scenarios</span><span>${s.requirements_covered || 0} req. covered</span></div>`;
        } else if (job.job_type === 'video_analysis') {
          statsHtml = `<div class="history-stats"><span>${s.steps_count || 0} steps</span><span>${s.frames_analyzed || 0} frames</span><span>${s.oracle_module || ''}</span></div>`;
        } else {
          statsHtml = `<div class="history-stats"><span>${s.total_impacted_modules || 0} modules</span><span>${s.high_severity_count || 0} high severity</span><span>Risk: ${s.overall_risk || '?'}</span></div>`;
        }
      }

      const params = job.params || {};
      const dlHtml = isComplete ? `
        <div class="history-downloads">
          ${job.has_excel ? `<a href="/download/${job.job_id}?format=excel" class="dl-link">&#128229; Excel</a>` : ''}
          ${job.has_json  ? `<a href="/download/${job.job_id}?format=json"  class="dl-link">{ } JSON</a>` : ''}
        </div>` : '';

      return `
        <div class="history-card ${isFailed ? 'history-card-failed' : ''}">
          <div class="history-card-header">
            <div class="history-card-left">
              <span class="history-badge ${typeBadge}">${typeLabel}</span>
              <span class="history-module">${escapeHtml(params.module || params.oracle_release || '')}</span>
              <span class="history-release">${escapeHtml(params.oracle_release || '')}</span>
            </div>
            <span class="history-status ${statusClass}">${statusText}</span>
          </div>
          <div class="history-card-body">
            <div class="history-meta">
              <span>&#128336; ${created}</span>
              <span>&#9201; ${elapsed}</span>
              <span>Provider: ${escapeHtml(params.provider || '')}</span>
            </div>
            ${statsHtml}
            ${isFailed ? `<div class="history-error">${escapeHtml(job.message || '')}</div>` : ''}
            ${dlHtml}
          </div>
        </div>`;
    }).join('');

  } catch (err) {
    listEl.innerHTML = `<div class="history-error-msg">Failed to load history: ${escapeHtml(err.message)}</div>`;
  }
}


// ═══════════════════════════════════════════════════════════════════════
// VIDEO TEST CAPTURE
// ═══════════════════════════════════════════════════════════════════════

let vcJobId = null;
let vcPollInterval = null;
let vcElapsedInterval = null;
let vcElapsedSecs = 0;
let vcSelectedFile = null;

const ICON_VIDEO = `<svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="#ea1b3d" stroke-width="1.5"><polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg>`;

function vcSelectProvider(p) {
  document.getElementById('vc-provider').value = p;
  document.querySelectorAll('#page-video .provider-tab').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.provider === p);
  });
  const info = PROVIDER_HINTS[p] || PROVIDER_HINTS.anthropic;
  document.getElementById('vc-api-key').placeholder = info.placeholder;
  const hint = document.getElementById('vc-provider-hint');
  if (hint) hint.textContent = info.hint;
  const modelInput = document.getElementById('vc-model');
  if (modelInput) modelInput.placeholder = `e.g. ${PROVIDER_MODELS[p] || 'gpt-4o'} (leave blank for default)`;
  vcUpdateButton();
}

function vcToggleKey() {
  const input = document.getElementById('vc-api-key');
  const btn = document.getElementById('vc-toggle-key-btn');
  if (input.type === 'password') { input.type = 'text'; btn.textContent = '\uD83D\uDE48'; }
  else { input.type = 'password'; btn.textContent = '\uD83D\uDC41'; }
}

function vcUpdateButton() {
  const btn = document.getElementById('vc-analyze-btn');
  if (!btn) return;
  const apiKey = document.getElementById('vc-api-key').value.trim();
  btn.disabled = !vcSelectedFile || !apiKey || !!vcPollInterval;
  const note = document.getElementById('vc-generate-note');
  if (note) {
    if (!vcSelectedFile) note.textContent = 'Upload a video and enter your API key to begin';
    else if (!apiKey) note.textContent = 'Enter your API key to begin';
    else note.textContent = '';
  }
}

// Setup drag-and-drop for video drop zone (appended to existing DOMContentLoaded flow)
document.addEventListener('DOMContentLoaded', () => {
  const vcZone = document.getElementById('vc-drop-zone');
  if (vcZone) {
    vcZone.addEventListener('dragover', e => { e.preventDefault(); vcZone.classList.add('drag-over'); });
    vcZone.addEventListener('dragleave', () => vcZone.classList.remove('drag-over'));
    vcZone.addEventListener('drop', e => {
      e.preventDefault();
      vcZone.classList.remove('drag-over');
      const f = e.dataTransfer.files[0];
      if (f) vcHandleFile(f);
    });
  }
});

function vcOnFileSelected(event) {
  const f = event.target.files[0];
  if (f) vcHandleFile(f);
}

function vcHandleFile(file) {
  const allowed = ['.mp4', '.mov', '.avi', '.mkv', '.webm'];
  const ext = '.' + file.name.split('.').pop().toLowerCase();
  if (!allowed.includes(ext)) {
    vcSetDropZone('error', `Unsupported format: "${ext}"`, 'Click to try again');
    vcSelectedFile = null; vcUpdateButton(); return;
  }
  const sizeMB = file.size / (1024 * 1024);
  if (sizeMB > 500) {
    vcSetDropZone('error', `Too large (${sizeMB.toFixed(0)}MB). Max 500MB.`, 'Click to try again');
    vcSelectedFile = null; vcUpdateButton(); return;
  }
  vcSelectedFile = file;
  vcSetDropZone('ok', file.name, `${sizeMB.toFixed(1)} MB · Click to change`);
  const info = document.getElementById('vc-file-info');
  info.classList.remove('hidden');
  info.innerHTML = `<span>&#127909;</span><span class="file-info-name">${escapeHtml(file.name)}</span><span class="file-info-size">${sizeMB.toFixed(1)} MB</span><span class="file-remove" onclick="vcClearFile()">&#10005;</span>`;
  vcUpdateButton();
}

function vcSetDropZone(state, text, sub) {
  const zone = document.getElementById('vc-drop-zone');
  zone.classList.toggle('has-file', state === 'ok');
  const icon = document.getElementById('vc-drop-icon');
  if (icon) icon.innerHTML = state === 'ok' ? _ICON_OK : state === 'error' ? _ICON_ERR : ICON_VIDEO;
  document.getElementById('vc-drop-text').textContent = text;
  document.getElementById('vc-drop-sub').innerHTML = state === 'idle'
    ? `MP4 &middot; MOV &middot; AVI &middot; MKV &middot; WEBM &mdash; up to 500 MB &middot; or <span class="drop-link">browse files</span>`
    : sub;
}

function vcClearFile() {
  vcSelectedFile = null;
  vcSetDropZone('idle', 'Drop your screen recording here', '');
  document.getElementById('vc-file-info').classList.add('hidden');
  document.getElementById('vc-file-input').value = '';
  vcUpdateButton();
}

async function vcStartAnalysis() {
  if (!vcSelectedFile) return;
  const apiKey = document.getElementById('vc-api-key').value.trim();
  if (!apiKey) { alert('Please enter your API key.'); return; }

  // Clear any previous error
  const errEl = document.getElementById('vc-error-message');
  if (errEl) errEl.textContent = '';

  const provider = document.getElementById('vc-provider').value;
  const formData = new FormData();
  formData.append('file', vcSelectedFile);
  formData.append('api_key', apiKey);
  formData.append('provider', provider);
  formData.append('model', document.getElementById('vc-model').value.trim());
  formData.append('frame_interval', document.getElementById('vc-interval').value);
  formData.append('max_frames', document.getElementById('vc-maxframes').value);

  document.getElementById('vc-analyze-btn').disabled = true;
  document.getElementById('vc-analyze-btn-text').textContent = 'Uploading...';

  try {
    const res = await fetch('/video/upload', { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `Upload failed (${res.status})`);
    vcJobId = data.job_id;
    vcStartProgress();
  } catch (err) {
    _showCards('vc', 'error');
    document.getElementById('vc-error-message').textContent = err.message;
  }
}

function vcStartProgress() {
  vcElapsedSecs = 0;
  _showCards('vc', 'progress');
  ['vc-pstep-extracting','vc-pstep-analyzing','vc-pstep-consolidating','vc-pstep-building'].forEach(id => _setStep(id, null));
  vcElapsedInterval = setInterval(() => {
    vcElapsedSecs++;
    const el = document.getElementById('vc-elapsed');
    if (el) el.textContent = formatElapsed(vcElapsedSecs);
  }, 1000);
  vcPollInterval = setInterval(vcPoll, 2000);
}

async function vcPoll() {
  if (!vcJobId) return;
  try {
    const res = await fetch(`/status/${vcJobId}`);
    if (!res.ok) {
      if (res.status === 404) { vcStopAll(); _showCards('vc', 'error'); document.getElementById('vc-error-message').textContent = 'Job not found.'; }
      return;
    }
    const data = await res.json();
    vcUpdateProgress(data);
    if (data.status === 'complete') { vcStopAll(); vcShowResults(data); }
    else if (data.status === 'failed') { vcStopAll(); _showCards('vc', 'error'); document.getElementById('vc-error-message').textContent = data.error || 'Analysis failed.'; }
  } catch (err) {
    vcStopAll(); _showCards('vc', 'error');
    document.getElementById('vc-error-message').textContent = 'Lost connection to server.';
  }
}

function vcUpdateProgress(data) {
  const pct = data.progress || 0;
  const bar = document.getElementById('vc-progress-bar');
  if (bar) bar.style.width = pct + '%';
  const pctEl = document.getElementById('vc-progress-pct');
  if (pctEl) pctEl.textContent = pct + '%';
  const msgEl = document.getElementById('vc-progress-msg');
  if (msgEl) msgEl.textContent = data.message || '';

  const s = data.status;
  if (s === 'parsing') { _setStep('vc-pstep-extracting', 'active'); }
  else if (s === 'analyzing') { _setStep('vc-pstep-extracting', 'done'); _setStep('vc-pstep-analyzing', 'active'); }
  else if (s === 'generating') { _setStep('vc-pstep-extracting', 'done'); _setStep('vc-pstep-analyzing', 'done'); _setStep('vc-pstep-consolidating', 'active'); }
  else if (s === 'building') { _setStep('vc-pstep-extracting', 'done'); _setStep('vc-pstep-analyzing', 'done'); _setStep('vc-pstep-consolidating', 'done'); _setStep('vc-pstep-building', 'active'); }
  else if (s === 'complete') { ['vc-pstep-extracting','vc-pstep-analyzing','vc-pstep-consolidating','vc-pstep-building'].forEach(id => _setStep(id, 'done')); }
}

async function vcShowResults(data) {
  const stats = data.stats || {};
  const elapsed = stats.elapsed_seconds || vcElapsedSecs;

  document.getElementById('vc-results-time').textContent = formatElapsed(elapsed);
  const tcName = stats.test_case_name || stats.oracle_module || 'Video Test Case';
  document.getElementById('vc-results-subtitle').textContent = `${tcName} · Ready for download`;

  const statCards = [
    { value: stats.steps_count || 0,       label: 'Test Steps',      color: '#ea1b3d' },
    { value: stats.frames_analyzed || 0,   label: 'Frames Analyzed', color: '#1E3C78' },
    { value: stats.oracle_module || '—',   label: 'Module',          color: '#15803d' },
    { value: stats.actual_result || '—',   label: 'Result',          color: '#7c1fa8' },
  ];
  document.getElementById('vc-stats-grid').innerHTML = statCards.map(s =>
    `<div class="stat-card" style="--color:${s.color}"><div class="stat-value" style="font-size:${typeof s.value === 'string' && s.value.length > 4 ? '14px' : '28px'}">${escapeHtml(String(s.value))}</div><div class="stat-label">${s.label}</div></div>`
  ).join('');

  // Fetch JSON and render in-page step preview
  try {
    const res = await fetch(`/download/${vcJobId}?format=json`);
    if (res.ok) {
      const blob = await res.blob();
      const full = JSON.parse(await blob.text());
      const tc = full.test_case || full;
      vcRenderStepPreview(tc);
    }
  } catch (e) { /* preview optional */ }

  _showCards('vc', 'results');
}

function vcRenderStepPreview(tc) {
  const container = document.getElementById('vc-step-preview');
  if (!container) return;

  const steps = tc.steps || [];
  if (!steps.length) return;

  let html = `<div class="ia-detail-section">
    <div class="ia-detail-section-title">Extracted Test Steps (${steps.length})</div>
    <table style="width:100%;border-collapse:collapse;font-size:12px;">
      <thead>
        <tr style="background:#f8f8fc;">
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #e5e7eb;width:40px;color:#676775;font-weight:600;">#</th>
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #e5e7eb;width:55px;color:#676775;font-weight:600;">Time</th>
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #e5e7eb;color:#676775;font-weight:600;">Action</th>
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #e5e7eb;color:#676775;font-weight:600;">UI Element</th>
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #e5e7eb;color:#676775;font-weight:600;">Test Data</th>
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #e5e7eb;color:#676775;font-weight:600;">Expected Result</th>
        </tr>
      </thead>
      <tbody>`;

  steps.forEach((step, i) => {
    const bg = i % 2 === 0 ? '#fff' : '#f8f8fc';
    html += `<tr style="background:${bg};">
      <td style="padding:8px 10px;border-bottom:1px solid #f0f0f5;color:#ea1b3d;font-weight:700;">${step.step_no || i+1}</td>
      <td style="padding:8px 10px;border-bottom:1px solid #f0f0f5;color:#9ca3af;font-size:11px;">${escapeHtml(step.timestamp || '')}</td>
      <td style="padding:8px 10px;border-bottom:1px solid #f0f0f5;">${escapeHtml(step.action || '')}</td>
      <td style="padding:8px 10px;border-bottom:1px solid #f0f0f5;color:#1E3C78;font-size:11px;">${escapeHtml(step.ui_element || '')}</td>
      <td style="padding:8px 10px;border-bottom:1px solid #f0f0f5;font-family:monospace;font-size:11px;color:#15803d;">${escapeHtml(String(step.test_data || ''))}</td>
      <td style="padding:8px 10px;border-bottom:1px solid #f0f0f5;color:#676775;font-size:11px;">${escapeHtml(step.expected_result || '')}</td>
    </tr>`;
  });

  html += `</tbody></table></div>`;

  // Preconditions
  const preconds = tc.preconditions || [];
  if (preconds.length) {
    html += `<div class="ia-detail-section" style="margin-top:16px;">
      <div class="ia-detail-section-title">Preconditions</div>
      ${preconds.map(p => `<div class="ia-detail-row"><p class="ia-detail-desc">&#9656; ${escapeHtml(p)}</p></div>`).join('')}
    </div>`;
  }

  // Expected outcome
  if (tc.expected_final_outcome) {
    html += `<div class="ia-detail-section" style="margin-top:16px;">
      <div class="ia-detail-section-title">Expected Final Outcome</div>
      <div class="ia-detail-row"><p class="ia-detail-desc">${escapeHtml(tc.expected_final_outcome)}</p></div>
    </div>`;
  }

  container.innerHTML = html;
  container.style.display = 'block';
}

function vcStopAll() {
  if (vcPollInterval) { clearInterval(vcPollInterval); vcPollInterval = null; }
  if (vcElapsedInterval) { clearInterval(vcElapsedInterval); vcElapsedInterval = null; }
}

function vcResetToIdle() {
  vcStopAll();
  vcJobId = null;
  _showCards('vc', 'idle');
  const bar = document.getElementById('vc-progress-bar');
  if (bar) bar.style.width = '0%';
  document.getElementById('vc-analyze-btn-text').textContent = 'Analyze Video';
  const preview = document.getElementById('vc-step-preview');
  if (preview) { preview.style.display = 'none'; preview.innerHTML = ''; }
  vcClearFile();
}

// ── Knowledge Base ──────────────────────────────────────────────────────────

let kbAllEntries = [];
let kbUploadFile = null;

async function kbLoad() {
  try {
    const [entriesRes, statsRes] = await Promise.all([
      fetch('/kb/entries'),
      fetch('/kb/stats'),
    ]);
    const entriesData = await entriesRes.json();
    const statsData = await statsRes.json();
    kbAllEntries = entriesData.entries || [];
    kbRenderStats(statsData);
    kbApplyFilters();
  } catch (e) {
    console.error('KB load failed:', e);
  }
}

function kbRenderStats(stats) {
  const row = document.getElementById('kb-stats-row');
  if (!row) return;
  const items = [
    { label: 'Total Entries', value: stats.total_entries || 0, icon: '📚' },
    { label: 'Test Generation', value: stats.test_generation_count || 0, icon: '✅' },
    { label: 'Impact Analysis', value: stats.impact_analysis_count || 0, icon: '📊' },
    { label: 'Storage', value: (stats.storage_kb || 0) + ' KB', icon: '💾' },
  ];
  row.innerHTML = items.map(s => `
    <div class="stat-card">
      <div class="stat-icon">${s.icon}</div>
      <div class="stat-value">${s.value}</div>
      <div class="stat-label">${s.label}</div>
    </div>
  `).join('');
}

function kbApplyFilters() {
  const type = document.getElementById('kb-filter-type') ? document.getElementById('kb-filter-type').value : '';
  const module = document.getElementById('kb-filter-module') ? document.getElementById('kb-filter-module').value : '';
  let filtered = kbAllEntries;
  if (type) filtered = filtered.filter(e => e.entry_type === type);
  if (module) filtered = filtered.filter(e => (e.meta || {}).module === module);
  const countEl = document.getElementById('kb-filter-count');
  if (countEl) countEl.textContent = filtered.length + ' entries';
  kbRenderList(filtered);
}

function kbRenderList(entries) {
  const list = document.getElementById('kb-entries-grid');
  const empty = document.getElementById('kb-empty');
  if (!list) return;
  if (!entries.length) {
    list.innerHTML = '';
    if (empty) empty.classList.remove('hidden');
    return;
  }
  if (empty) empty.classList.add('hidden');
  list.innerHTML = entries.map(e => {
    const meta = e.meta || {};
    const summary = e.summary || {};
    const isTG = e.entry_type === 'test_generation';
    const typeLabel = isTG ? 'Test Gen' : 'Impact';
    const typeCls = isTG ? 'badge-testgen' : 'badge-impact';
    const sourceBadge = e.source === 'auto_save'
      ? '<span style="background:#d1fae5;color:#065f46;padding:2px 7px;border-radius:10px;font-size:10px;font-weight:600">AUTO</span>'
      : '<span style="background:#dbeafe;color:#1e40af;padding:2px 7px;border-radius:10px;font-size:10px;font-weight:600">UPLOADED</span>';
    const stats = isTG
      ? `${summary.test_cases_count || 0} test cases &middot; ${summary.requirements_count || 0} requirements`
      : `${summary.total_impacted_modules || 0} modules &middot; ${summary.high_severity_count || 0} high severity`;
    const kws = (e.keywords || []).slice(0, 6).map(k =>
      `<span style="background:#f3f4f6;padding:2px 8px;border-radius:10px;font-size:11px">${escapeHtml(k)}</span>`
    ).join(' ');
    const date = e.created_at ? new Date(e.created_at).toLocaleString() : '';
    return `
      <div class="card" style="padding:16px">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px">
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
            <span class="history-badge ${typeCls}">${typeLabel}</span>
            ${sourceBadge}
            <span style="font-weight:600">${escapeHtml(meta.module || 'Unknown')}</span>
            <span style="color:#6b7280">${escapeHtml(meta.oracle_release || '')}</span>
          </div>
          <button onclick="kbDelete('${e.kb_id}')" style="background:none;border:none;cursor:pointer;color:#ef4444;font-size:13px;white-space:nowrap;padding:0" title="Delete">&#128465; Delete</button>
        </div>
        <div style="color:#6b7280;font-size:13px;margin-top:6px">${stats}</div>
        <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:4px">${kws}</div>
        <div style="color:#9ca3af;font-size:11px;margin-top:6px">${date} &middot; ${escapeHtml(meta.provider || '')} ${escapeHtml(meta.model || '')}</div>
      </div>
    `;
  }).join('');
}

async function kbDelete(kbId) {
  if (!confirm('Delete this KB entry? This cannot be undone.')) return;
  try {
    const res = await fetch(`/kb/entries/${kbId}`, { method: 'DELETE' });
    if (res.ok) kbLoad();
    else alert('Delete failed.');
  } catch (e) {
    alert('Delete failed: ' + e.message);
  }
}

function kbOnFile(event) {
  const file = event.target.files[0];
  if (!file) return;
  kbUploadFile = file;
  const zone = document.getElementById('kb-drop-zone');
  if (zone) zone.querySelector('.drop-text').textContent = file.name;
  const btn = document.getElementById('kb-upload-btn');
  if (btn) btn.disabled = false;
}

async function kbUpload() {
  if (!kbUploadFile) return;
  const statusEl = document.getElementById('kb-upload-status');
  if (statusEl) { statusEl.style.display = ''; statusEl.style.color = '#6b7280'; statusEl.textContent = 'Uploading...'; }
  const btn = document.getElementById('kb-upload-btn');
  if (btn) btn.disabled = true;

  const formData = new FormData();
  formData.append('file', kbUploadFile);
  formData.append('entry_type', document.getElementById('kb-upload-type').value);

  try {
    const res = await fetch('/kb/upload', { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Upload failed');
    if (statusEl) { statusEl.style.color = '#065f46'; statusEl.textContent = 'Added to KB successfully.'; }
    kbUploadFile = null;
    const fileInput = document.getElementById('kb-file-input');
    if (fileInput) fileInput.value = '';
    const zone = document.getElementById('kb-drop-zone');
    if (zone) zone.querySelector('.drop-text').textContent = 'Drop JSON or Excel';
    kbLoad();
  } catch (e) {
    if (statusEl) { statusEl.style.color = '#dc2626'; statusEl.textContent = 'Error: ' + e.message; }
    if (btn) btn.disabled = false;
  }
}

// ═══════════════════════════════════════════════════════════════════
// ── OCI Config Wizard ─────────────────────────────────────────────
// ═══════════════════════════════════════════════════════════════════

function ociGoStep(prefix, step) {
  [1,2,3].forEach(n => {
    const panel = document.getElementById(`${prefix}-oci-panel-${n}`);
    const tab   = document.getElementById(`${prefix}-oci-tab-${n}`);
    if (panel) panel.classList.toggle('active', n === step);
    if (tab)   tab.classList.toggle('active',   n === step);
  });
  if (step === 3) ociUpdatePreview(prefix);
}

function ociKeyMode(prefix, mode) {
  document.querySelectorAll(`#${prefix}-oci-panel-2 .oci-key-mode-btn`).forEach(btn => {
    btn.classList.toggle('active', btn.dataset.mode === mode);
  });
  const pasteArea = document.getElementById(`${prefix}-oci-key-paste`);
  const fileArea  = document.getElementById(`${prefix}-oci-key-file-area`);
  if (pasteArea)  pasteArea.classList.toggle('hidden', mode !== 'paste');
  if (fileArea)   fileArea.classList.toggle('hidden',  mode !== 'file');
}

function ociUpdatePreview(prefix) {
  const get = id => (document.getElementById(id) || {}).value || '';
  const cfg = {
    user:        get(`${prefix}-oci-user`),
    tenancy:     get(`${prefix}-oci-tenancy`),
    region:      get(`${prefix}-oci-region`),
    fingerprint: get(`${prefix}-oci-fingerprint`),
    key_content: get(`${prefix}-oci-key-paste`) || '(uploaded key)',
    compartment_id: get(`${prefix}-oci-compartment`),
    service_endpoint: get(`${prefix}-oci-endpoint`),
    model_id: get(`${prefix}-oci-model-id`),
  };
  const pre = document.getElementById(`${prefix}-oci-preview`);
  if (pre) pre.textContent = JSON.stringify(cfg, null, 2);
}

function ociAssemble(prefix) {
  ociUpdatePreview(prefix);
  const get = id => (document.getElementById(id) || {}).value || '';
  const cfg = {
    user:        get(`${prefix}-oci-user`),
    tenancy:     get(`${prefix}-oci-tenancy`),
    region:      get(`${prefix}-oci-region`),
    fingerprint: get(`${prefix}-oci-fingerprint`),
    key_content: get(`${prefix}-oci-key-paste`) || '',
    compartment_id: get(`${prefix}-oci-compartment`),
    service_endpoint: get(`${prefix}-oci-endpoint`),
    model_id: get(`${prefix}-oci-model-id`),
  };
  const ta = document.getElementById(`${prefix}-oci-config`);
  if (ta) {
    ta.value = JSON.stringify(cfg);
    if (prefix === 'tg') tgUpdateButton();
    else if (prefix === 'ia') iaUpdateButton();
    else if (prefix === 'vc') vcUpdateButton();
  }
}

async function ociTestConnection(prefix) {
  ociAssemble(prefix);
  const ta = document.getElementById(`${prefix}-oci-config`);
  if (!ta || !ta.value.trim()) { alert('Please fill in all required OCI fields first.'); return; }
  const btn = document.getElementById(`${prefix}-oci-test-btn`);
  if (btn) { btn.disabled = true; btn.textContent = 'Testing...'; }
  try {
    const res = await fetch('/test-oci-connection', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: ta.value,
    });
    const data = await res.json();
    alert(res.ok ? '✅ ' + (data.message || 'Connection successful!') : '❌ ' + (data.detail || 'Connection failed.'));
  } catch (e) {
    alert('❌ Connection test failed: ' + e.message);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '⚡ Test Connection'; }
  }
}

// ═══════════════════════════════════════════════════════════════════
// ── Jira Export Modal ─────────────────────────────────────────────
// ═══════════════════════════════════════════════════════════════════

let _jiraTargetPrefix = 'tg';

function jiraOpenModal(prefix) {
  _jiraTargetPrefix = prefix;
  const modal = document.getElementById('jira-modal');
  if (modal) modal.classList.remove('hidden');
  const statusEl = document.getElementById('jira-status');
  if (statusEl) { statusEl.className = 'jira-status hidden'; statusEl.textContent = ''; }
  const btn = document.getElementById('jira-submit-btn');
  if (btn) { btn.disabled = false; btn.textContent = '🚀 Export Issues'; }
}

function jiraCloseModal() {
  const modal = document.getElementById('jira-modal');
  if (modal) modal.classList.add('hidden');
}

async function jiraSubmit() {
  const jiraUrl   = document.getElementById('jira-url').value.trim();
  const username  = document.getElementById('jira-username').value.trim();
  const apiToken  = document.getElementById('jira-token').value.trim();
  const projectKey = document.getElementById('jira-project').value.trim().toUpperCase();
  const issueType = document.getElementById('jira-issue-type').value;

  if (!jiraUrl || !username || !apiToken || !projectKey) {
    alert('Please fill in all required fields.');
    return;
  }

  const statusEl = document.getElementById('jira-status');
  const btn = document.getElementById('jira-submit-btn');
  statusEl.className = 'jira-status loading';
  statusEl.textContent = 'Exporting test cases to Jira…';
  statusEl.classList.remove('hidden');
  btn.disabled = true;

  // Determine job_id based on which page triggered this
  const jobId = _jiraTargetPrefix === 'tg' ? tgJobId : iaJobId;
  if (!jobId) {
    statusEl.className = 'jira-status error';
    statusEl.textContent = 'No completed job found. Please run a generation first.';
    btn.disabled = false;
    return;
  }

  try {
    const res = await fetch('/export/jira', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_id: jobId, jira_url: jiraUrl, username, api_token: apiToken, project_key: projectKey, issue_type: issueType }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Export failed');
    statusEl.className = 'jira-status success';
    statusEl.textContent = `✅ Exported ${data.created} issue(s) to Jira. ${data.failed ? data.failed + ' failed.' : ''}`;
    btn.textContent = '✅ Done';
  } catch (e) {
    statusEl.className = 'jira-status error';
    statusEl.textContent = '❌ Error: ' + e.message;
    btn.disabled = false;
    btn.textContent = '🚀 Export Issues';
  }
}

// ═══════════════════════════════════════════════════════════════════
// ── Batch ZIP Upload ──────────────────────────────────────────────
// ═══════════════════════════════════════════════════════════════════

let _batchJobId = null;
let _batchPollTimer = null;

function batchHandleFile(event) {
  const file = event.target.files[0];
  if (!file) return;
  const zone = document.getElementById('tg-batch-dropzone');
  if (zone) zone.querySelector('.drop-text').textContent = file.name;
  const btn = document.getElementById('tg-batch-start-btn');
  if (btn) btn.disabled = false;
}

async function batchStartUpload() {
  const input = document.getElementById('tg-batch-input');
  if (!input || !input.files[0]) return;
  const apiKey = _getApiKey('tg');
  if (!apiKey) { alert('Please enter your API key.'); return; }

  const provider = document.getElementById('tg-provider').value;
  const webhook  = (document.getElementById('tg-webhook') || {}).value || '';

  const formData = new FormData();
  formData.append('file', input.files[0]);
  formData.append('api_key', apiKey);
  formData.append('provider', provider);
  formData.append('model', document.getElementById('tg-model').value.trim());
  formData.append('doc_type', document.getElementById('tg-doc-type').value);
  if (webhook.trim()) formData.append('notify_webhook', webhook.trim());

  const btn = document.getElementById('tg-batch-start-btn');
  if (btn) { btn.disabled = true; btn.textContent = 'Uploading…'; }

  const progressEl = document.getElementById('tg-batch-progress');
  if (progressEl) progressEl.classList.remove('hidden');

  try {
    const res = await fetch('/batch/upload', { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Batch upload failed');
    _batchJobId = data.batch_id;
    batchRenderProgress({ status: 'running', completed: 0, total: data.total_files || '?', failed: 0, results: [] });
    _batchPollTimer = setInterval(batchPoll, 3000);
  } catch (e) {
    if (progressEl) progressEl.innerHTML = `<div class="error-msg">❌ ${escapeHtml(e.message)}</div>`;
    if (btn) { btn.disabled = false; btn.textContent = 'Start Batch'; }
  }
}

async function batchPoll() {
  if (!_batchJobId) return;
  try {
    const res = await fetch(`/batch/status/${_batchJobId}`);
    const data = await res.json();
    batchRenderProgress(data);
    if (data.status === 'done' || data.status === 'error') {
      clearInterval(_batchPollTimer);
      _batchPollTimer = null;
      batchShowResults(data);
    }
  } catch (e) {
    // ignore transient poll errors
  }
}

function batchRenderProgress(data) {
  const progressEl = document.getElementById('tg-batch-progress');
  if (!progressEl) return;
  const pct = data.total > 0 ? Math.round((data.completed / data.total) * 100) : 0;
  progressEl.innerHTML = `
    <div style="margin-bottom:8px;font-size:13px;color:#374151">
      Processing batch: <strong>${data.completed}</strong> / <strong>${data.total}</strong> files
      ${data.failed ? `&nbsp;·&nbsp;<span style="color:#dc2626">${data.failed} failed</span>` : ''}
    </div>
    <div style="background:#e5e7eb;border-radius:6px;height:8px;overflow:hidden">
      <div style="background:#c50034;height:100%;width:${pct}%;transition:width 0.4s"></div>
    </div>
  `;
}

function batchShowResults(data) {
  const resultsEl = document.getElementById('tg-batch-results');
  if (resultsEl) resultsEl.classList.remove('hidden');
  const progressEl = document.getElementById('tg-batch-progress');
  if (progressEl) progressEl.innerHTML += `<div style="margin-top:8px;font-size:13px;color:#065f46;font-weight:500">✅ Batch complete — ${data.completed} files processed</div>`;
  // Store batch_id for download
  window._lastBatchId = _batchJobId;
}

async function batchDownload() {
  if (!window._lastBatchId) return;
  window.location.href = `/batch/download/${window._lastBatchId}`;
}

// ═══════════════════════════════════════════════════════════════════
// ── Notify Webhook — localStorage persistence ─────────────────────
// ═══════════════════════════════════════════════════════════════════

document.addEventListener('DOMContentLoaded', () => {
  const saved = localStorage.getItem('notify_webhook');
  if (saved) {
    const tgEl = document.getElementById('tg-webhook');
    const iaEl = document.getElementById('ia-webhook');
    if (tgEl) tgEl.value = saved;
    if (iaEl) iaEl.value = saved;
  }
  ['tg-webhook', 'ia-webhook'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('input', () => localStorage.setItem('notify_webhook', el.value));
  });
});
