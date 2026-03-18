// Oracle Fusion AI Portal — Multi-page JS controller

// ════════════════════════════════════════════════════════
// ── CONSTANTS ────────────────────────────────────────────
// ════════════════════════════════════════════════════════

const JOB_STATUS = Object.freeze({
  QUEUED:     'queued',
  PARSING:    'parsing',
  ANALYZING:  'analyzing',
  GENERATING: 'generating',
  BUILDING:   'building',
  COMPLETE:   'complete',
  FAILED:     'failed',
});

const JOB_TYPE_LABELS = Object.freeze({
  test_generation: 'Test Generation',
  impact_analysis: 'Impact Analysis',
  video_analysis:  'Video Analysis',
});

const MAX_FILE_SIZE_MB   = 50;
const MAX_VIDEO_SIZE_MB  = 500;
const POLL_INTERVAL_MS   = 2000;
const BATCH_POLL_MS      = 3000;

// ════════════════════════════════════════════════════════
// ── AUTH STATE & HELPERS ─────────────────────────────────
// ════════════════════════════════════════════════════════

let _authToken = localStorage.getItem('portal_token') || null;
let _savedKeys = {};

// Batch state (module-level instead of window.* globals)
let _tgApiKey     = null;
let _tgBatchTotal = 1;
let _lastBatchId  = null;

function _setToken(token) {
  _authToken = token;
  if (token) localStorage.setItem('portal_token', token);
  else        localStorage.removeItem('portal_token');
}

/** Wrapper around fetch() that auto-attaches Bearer token and handles 401. */
async function _apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (_authToken) headers['Authorization'] = `Bearer ${_authToken}`;
  // Don't set Content-Type for FormData — browser sets boundary automatically
  if (options.body && !(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  const res = await fetch(url, { ...options, headers });
  if (res.status === 401) {
    _setToken(null);
    _showAuthOverlay();
    throw new Error('Session expired. Please sign in again.');
  }
  return res;
}

/** Open full-screen login overlay, hide the app. */
function _showAuthOverlay() {
  const overlay = document.getElementById('auth-overlay');
  const sidebar = document.querySelector('.sidebar');
  const main    = document.querySelector('.main-content');
  if (overlay) overlay.classList.remove('hidden');
  if (sidebar) sidebar.style.visibility = 'hidden';
  if (main)    main.style.visibility    = 'hidden';
}

/** Close login overlay, show the app. */
function _hideAuthOverlay() {
  const overlay = document.getElementById('auth-overlay');
  const sidebar = document.querySelector('.sidebar');
  const main    = document.querySelector('.main-content');
  if (overlay) overlay.classList.add('hidden');
  if (sidebar) sidebar.style.visibility = '';
  if (main)    main.style.visibility    = '';
}

function authShowTab(tab) {
  document.getElementById('auth-login-form').classList.toggle('hidden', tab !== 'login');
  document.getElementById('auth-register-form').classList.toggle('hidden', tab !== 'register');
  document.getElementById('auth-tab-login').classList.toggle('active', tab === 'login');
  document.getElementById('auth-tab-register').classList.toggle('active', tab !== 'login');
}

async function authLogin(e) {
  e.preventDefault();
  const btn    = document.getElementById('auth-login-btn');
  const errEl  = document.getElementById('auth-login-error');
  errEl.classList.add('hidden');
  btn.disabled = true; btn.textContent = 'Signing in…';
  try {
    const res = await fetch('/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        email:    document.getElementById('auth-login-email').value.trim(),
        password: document.getElementById('auth-login-password').value,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Login failed');
    _setToken(data.access_token);
    _onAuthSuccess(data.user, data.saved_keys || {});
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove('hidden');
  } finally {
    btn.disabled = false; btn.textContent = 'Sign In';
  }
}

async function authRegister(e) {
  e.preventDefault();
  const btn   = document.getElementById('auth-register-btn');
  const errEl = document.getElementById('auth-register-error');
  errEl.classList.add('hidden');
  btn.disabled = true; btn.textContent = 'Creating account…';
  try {
    const res = await fetch('/auth/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        username: document.getElementById('auth-reg-name').value.trim(),
        email:    document.getElementById('auth-reg-email').value.trim(),
        password: document.getElementById('auth-reg-password').value,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Registration failed');
    _setToken(data.access_token);
    _onAuthSuccess(data.user, {});
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove('hidden');
  } finally {
    btn.disabled = false; btn.textContent = 'Create Account';
  }
}

function authLogout() {
  _setToken(null);
  _savedKeys = {};
  _showAuthOverlay();
  // Clear provider fields for security
  ['tg-api-key','ia-api-key','vc-api-key'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  ['tg-oci-config','ia-oci-config'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
}

function _onAuthSuccess(user, savedKeys) {
  _savedKeys = savedKeys || {};
  _updateSidebarUser(user);
  _populateSavedKeys(_savedKeys);
  _hideAuthOverlay();
}

function _updateSidebarUser(user) {
  const widget = document.getElementById('sidebar-user');
  if (widget) widget.classList.remove('hidden');
  const nameEl   = document.getElementById('sidebar-user-name');
  const emailEl  = document.getElementById('sidebar-user-email');
  const avatarEl = document.getElementById('sidebar-avatar');
  const name = user.username || user.email || '?';
  if (nameEl)   nameEl.textContent  = name;
  if (emailEl)  emailEl.textContent = user.email || '';
  if (avatarEl) avatarEl.textContent = name.charAt(0).toUpperCase();
}

function _populateSavedKeys(savedKeys) {
  if (!savedKeys) return;
  _savedKeys = savedKeys;
  // For each prefix, fill the API key field if the current provider matches
  [['tg', 'tg-api-key'], ['ia', 'ia-api-key'], ['vc', 'vc-api-key']].forEach(([prefix, inputId]) => {
    const providerEl = document.getElementById(`${prefix}-provider`);
    const keyEl      = document.getElementById(inputId);
    if (!providerEl || !keyEl || keyEl.value) return;  // don't overwrite user-typed keys
    const provider = providerEl.value;
    if (savedKeys[provider]) keyEl.value = savedKeys[provider];
  });
  // OCI
  if (savedKeys.oci) {
    ['tg-oci-config','ia-oci-config'].forEach(id => {
      const el = document.getElementById(id);
      if (el && !el.value) el.value = savedKeys.oci;
    });
  }
}

// Called on DOMContentLoaded — validate stored token or show login
async function _checkAuth() {
  if (!_authToken) { _showAuthOverlay(); return; }
  try {
    const res = await fetch('/auth/me', {
      headers: { 'Authorization': `Bearer ${_authToken}` },
    });
    if (res.ok) {
      const data = await res.json();
      _onAuthSuccess(data, data.saved_keys || {});
    } else {
      _setToken(null);
      _showAuthOverlay();
    }
  } catch {
    // Network error — still show app if we have a token (offline tolerance)
    if (_authToken) _hideAuthOverlay();
    else _showAuthOverlay();
  }
}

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
  if (page === 'enterprise') entCheckProviders();
}

// ── Provider config hints ─────────────────────────────────────────────────────

const PROVIDER_HINTS = {
  anthropic:   { hint: 'Get your key at console.anthropic.com', placeholder: 'sk-ant-api03-...' },
  openai:      { hint: 'Get your key at platform.openai.com',   placeholder: 'sk-proj-...' },
  groq:        { hint: 'Free tier — get your key at console.groq.com', placeholder: 'gsk_...' },
  openrouter:  { hint: 'Access 200+ models — get your key at openrouter.ai/keys', placeholder: 'sk-or-v1-...' },
  gemini:      { hint: 'Get your key at aistudio.google.com',   placeholder: 'AIza...' },
  oci:         { hint: 'Paste your OCI config JSON below',      placeholder: '' },
};

// Data privacy notes shown under provider selector
const PROVIDER_PRIVACY = {
  anthropic:  { level: 'safe',    msg: '&#128274; Anthropic API: your data is never used to train models (confirmed by Anthropic policy).' },
  openai:     { level: 'safe',    msg: '&#128274; OpenAI API: data submitted via API is not used for training by default.' },
  groq:       { level: 'safe',    msg: '&#128274; Groq API: data is not used for model training per their terms of service.' },
  openrouter: { level: 'caution', msg: '&#9888;&#65039; OpenRouter routes to third-party models. Data privacy depends on the model provider. Prefer paid/private models for sensitive documents.' },
  gemini:     { level: 'caution', msg: '&#9888;&#65039; Google AI Studio free tier may use prompts to improve Google products. Use a paid Google Cloud / Vertex AI key for sensitive documents.' },
  oci:        { level: 'safe',    msg: '&#128274; Oracle Cloud Infrastructure: enterprise data isolation, never used for training.' },
};
const PROVIDER_MODELS = {
  anthropic:  'claude-opus-4-5',
  openai:     'gpt-4o',
  groq:       'llama-3.3-70b-versatile',
  openrouter: 'anthropic/claude-3.5-sonnet',
  gemini:     'gemini-2.5-flash',
  oci:        'cohere.command-r-plus',
};

function _applyProviderUI(prefix, provider) {
  document.getElementById(`${prefix}-provider`).value = provider;
  const pageId = prefix === 'tg' ? 'testgen' : prefix === 'ia' ? 'impact' : 'video';
  document.querySelectorAll(`#page-${pageId} .provider-tab`).forEach(btn => {
    btn.classList.toggle('active', btn.dataset.provider === provider);
  });

  const info = PROVIDER_HINTS[provider] || PROVIDER_HINTS.anthropic;
  const keyPanel = document.getElementById(`${prefix}-key-panel`);
  const ociPanel = document.getElementById(`${prefix}-oci-panel`);
  const modelInput = document.getElementById(`${prefix}-model`);
  const hintEl = document.getElementById(`${prefix}-provider-hint`);

  if (provider === 'oci') {
    if (keyPanel) keyPanel.classList.add('hidden');
    if (ociPanel) ociPanel.classList.remove('hidden');
  } else {
    if (keyPanel) keyPanel.classList.remove('hidden');
    if (ociPanel) ociPanel.classList.add('hidden');
    const apiKeyEl = document.getElementById(`${prefix}-api-key`);
    if (apiKeyEl) apiKeyEl.placeholder = info.placeholder;
  }
  if (modelInput) modelInput.placeholder = `e.g. ${PROVIDER_MODELS[provider]} (leave blank for default)`;

  // Auto-fill saved API key for this provider (don't overwrite if user already typed something)
  if (provider !== 'oci' && _savedKeys[provider]) {
    const keyInput = document.getElementById(`${prefix}-api-key`);
    if (keyInput && !keyInput.value) keyInput.value = _savedKeys[provider];
  }
  if (provider === 'oci' && _savedKeys.oci) {
    const ociInput = document.getElementById(`${prefix}-oci-config`);
    if (ociInput && !ociInput.value) ociInput.value = _savedKeys.oci;
  }

  // Show data privacy note
  const privacyEl = document.getElementById(`${prefix}-privacy-note`);
  if (privacyEl) {
    const p = PROVIDER_PRIVACY[provider];
    if (p) {
      privacyEl.className = `provider-privacy-note privacy-${p.level}`;
      privacyEl.innerHTML = p.msg;
    } else {
      privacyEl.className = 'provider-privacy-note';
      privacyEl.innerHTML = '';
    }
  }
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

function formatFileSize(bytes) {
  if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(2) + ' MB';
  if (bytes >= 1024)        return (bytes / 1024).toFixed(1) + ' KB';
  return bytes + ' B';
}

function _debounce(fn, delay) {
  let timer;
  return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), delay); };
}

/** Create an interval with simple exponential backoff on consecutive errors.
 *  Returns { stop } — call stop() to cancel. */
function _startPoller(pollFn, baseIntervalMs, maxIntervalMs = 30000) {
  let delay = baseIntervalMs;
  let errors = 0;
  let timer = null;

  async function tick() {
    try {
      await pollFn();
      errors = 0;
      delay = baseIntervalMs;
    } catch {
      errors++;
      delay = Math.min(delay * 2, maxIntervalMs);
    }
    if (timer !== null) timer = setTimeout(tick, delay);
  }

  timer = setTimeout(tick, delay);
  return { stop() { clearTimeout(timer); timer = null; } };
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
let tgIsBatchMode = false;  // true when a ZIP file is selected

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
  _checkAuth();   // validate token or show login overlay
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
  // ZIP file = batch mode
  if (files.length === 1 && files[0].name.toLowerCase().endsWith('.zip')) {
    tgIsBatchMode = true;
    tgSelectedFiles = [files[0]];
    tgSetDropZone('has-file', files[0].name, `${formatFileSize(files[0].size)} · Batch mode — click to change`);
    const icon = document.getElementById('tg-drop-icon');
    if (icon) icon.innerHTML = _ICON_OK;
    const info = document.getElementById('tg-file-info');
    if (info) info.classList.add('hidden');
    const btn = document.getElementById('tg-generate-btn');
    const btnText = document.getElementById('tg-generate-btn-text');
    if (btnText) btnText.textContent = 'Upload & Process Batch';
    tgUpdateButton();
    return;
  }

  // Normal mode
  tgIsBatchMode = false;
  const allowed = ['.pdf', '.docx', '.doc', '.xlsx', '.xls'];
  const valid = []; const errors = [];

  files.forEach(file => {
    const ext = '.' + file.name.split('.').pop().toLowerCase();
    const sizeMB = file.size / (1024 * 1024);
    if (!allowed.includes(ext)) errors.push(`"${file.name}": unsupported type`);
    else if (sizeMB > MAX_FILE_SIZE_MB) errors.push(`"${file.name}": too large (${sizeMB.toFixed(1)} MB, max ${MAX_FILE_SIZE_MB} MB)`);
    else valid.push(file);
  });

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
  const btnText = document.getElementById('tg-generate-btn-text');
  if (btnText) btnText.textContent = 'Generate Test Cases';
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
    ? `${formatFileSize(tgSelectedFiles[0].size)} · Click to add more`
    : `Click to add more files`;

  // Render file list below zone
  const info = document.getElementById('tg-file-info');
  info.classList.remove('hidden');
  info.innerHTML = tgSelectedFiles.map((f, i) => {
    return `<div class="file-list-row"><span class="file-list-num">${i+1}</span><span class="file-info-name">${escapeHtml(f.name)}</span><span class="file-info-size">${formatFileSize(f.size)}</span><span class="file-remove" onclick="tgRemoveFile(${i})" title="Remove">&#10005;</span></div>`;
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
  if (tgIsBatchMode) { await batchStartUpload(); return; }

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
    const res = await _apiFetch('/upload', { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `Upload failed (${res.status})`);

    tgJobId = data.job_id;
    _tgApiKey     = apiKey;
    _tgBatchTotal = total;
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
    const res = await _apiFetch(`/status/${tgJobId}`);
    if (!res.ok) {
      if (res.status === 404) { tgStopAll(); _showCards('tg', 'error'); document.getElementById('tg-error-message').textContent = 'Job not found. Server may have restarted.'; }
      return;
    }
    const data = await res.json();
    tgUpdateProgress(data);
    if (data.status === JOB_STATUS.COMPLETE) {
      tgStopAll();
      tgBatchIndex++;
      const total = _tgBatchTotal || 1;
      if (tgBatchIndex < tgSelectedFiles.length) {
        // More files to process — show a brief "File N done" then start next
        const msgEl = document.getElementById('tg-progress-msg');
        if (msgEl) msgEl.textContent = `File ${tgBatchIndex} of ${total} complete. Starting next...`;
        setTimeout(() => tgProcessNextFile(_tgApiKey), 800);
      } else {
        // All files done — show results for last job; history has all
        tgShowResults(data);
      }
    }
    else if (data.status === JOB_STATUS.FAILED) { tgStopAll(); _showCards('tg', 'error'); document.getElementById('tg-error-message').textContent = data.error || 'Generation failed.'; }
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
  _showTrainingToast('test_generation', stats);
}

function tgStopAll() {
  if (tgPollInterval) { clearInterval(tgPollInterval); tgPollInterval = null; }
  if (tgElapsedInterval) { clearInterval(tgElapsedInterval); tgElapsedInterval = null; }
}

async function tgAbort() {
  if (!tgJobId) return;
  if (!confirm('Cancel this job? The AI process will be stopped.')) return;
  try {
    await _apiFetch(`/jobs/${tgJobId}`, { method: 'DELETE' });
  } catch (e) { /* ignore */ }
  tgStopAll();
  _showCards('tg', 'error');
  document.getElementById('tg-error-message').textContent = 'Job cancelled by user.';
}

function tgResetToIdle() {
  tgStopAll();
  tgJobId = null;
  tgBatchIndex = 0;
  tgIsBatchMode = false;
  _showCards('tg', 'idle');
  const bar = document.getElementById('tg-progress-bar');
  if (bar) bar.style.width = '0%';
  document.getElementById('tg-generate-btn-text').textContent = 'Generate Test Cases';
  const progressEl = document.getElementById('tg-batch-progress');
  if (progressEl) { progressEl.innerHTML = ''; progressEl.classList.add('hidden'); }
  const resultsEl = document.getElementById('tg-batch-results');
  if (resultsEl) resultsEl.classList.add('hidden');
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
  // Text/file input is optional — AI uses its knowledge if nothing pasted
  const hasFile = iaInputMode === 'file' && iaSelectedFiles.length > 0;
  const hasPaste = iaInputMode === 'paste' && !!document.getElementById('ia-release-text').value.trim();
  const hasContent = hasFile || hasPaste;
  btn.disabled = !apiKey || !!iaPollInterval;
  const note = document.getElementById('ia-generate-note');
  if (note) {
    if (!apiKey) note.textContent = 'Enter your API key to begin';
    else if (!hasContent) note.textContent = 'No notes pasted — AI will use its built-in release knowledge';
    else note.textContent = '';
  }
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
    else if (sizeMB > MAX_FILE_SIZE_MB) errors.push(`"${file.name}": too large (${sizeMB.toFixed(1)} MB, max ${MAX_FILE_SIZE_MB} MB)`);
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
    ? `${formatFileSize(iaSelectedFiles[0].size)} · Click to add more`
    : 'Click to add more files';
  const info = document.getElementById('ia-file-info');
  info.classList.remove('hidden');
  info.innerHTML = iaSelectedFiles.map((f, i) => {
    return `<div class="file-list-row"><span class="file-list-num">${i+1}</span><span class="file-info-name">${escapeHtml(f.name)}</span><span class="file-info-size">${formatFileSize(f.size)}</span><span class="file-remove" onclick="iaRemoveFile(${i})" title="Remove">&#10005;</span></div>`;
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
    const res = await _apiFetch('/impact/analyze', { method: 'POST', body: formData });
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
    const res = await _apiFetch(`/status/${iaJobId}`);
    if (!res.ok) {
      if (res.status === 404) { iaStopAll(); _showCards('ia', 'error'); document.getElementById('ia-error-message').textContent = 'Job not found.'; }
      return;
    }
    const data = await res.json();
    iaUpdateProgress(data);
    if (data.status === JOB_STATUS.COMPLETE) { iaStopAll(); iaShowResults(data); }
    else if (data.status === JOB_STATUS.FAILED) { iaStopAll(); _showCards('ia', 'error'); document.getElementById('ia-error-message').textContent = data.error || 'Analysis failed.'; }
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
    const res = await _apiFetch(`/download/${iaJobId}?format=json`);
    if (res.ok) {
      const blob = await res.blob();
      const text = await blob.text();
      const full = JSON.parse(text);
      const analysis = full.analysis || full;
      iaRenderDetailedView(analysis);
    }
  } catch (e) { /* detail view optional */ }

  _showCards('ia', 'results');
  _showTrainingToast('impact_analysis', stats);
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

async function iaAbort() {
  if (!iaJobId) return;
  if (!confirm('Cancel this impact analysis? The AI process will be stopped.')) return;
  try {
    await _apiFetch(`/jobs/${iaJobId}`, { method: 'DELETE' });
  } catch (e) { /* ignore */ }
  iaStopAll();
  _showCards('ia', 'error');
  document.getElementById('ia-error-message').textContent = 'Analysis cancelled by user.';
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
  window.location.href = `/download/${jobId}?format=${format}&token=${_authToken || ''}`;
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
    const res = await _apiFetch('/history');
    const data = await res.json();
    const jobs = data.jobs || [];

    if (jobs.length === 0) {
      listEl.innerHTML = '';
      if (emptyEl) emptyEl.classList.remove('hidden');
      return;
    }

    if (emptyEl) emptyEl.classList.add('hidden');

    listEl.innerHTML = jobs.map(job => {
      const isComplete  = job.status === JOB_STATUS.COMPLETE;
      const isFailed    = job.status === JOB_STATUS.FAILED;
      const isNoCases   = isFailed && job.error === 'no_cases';
      const isRealFail  = isFailed && !isNoCases;
      const isRunning   = !isComplete && !isFailed;
      const typeLabel   = JOB_TYPE_LABELS[job.job_type] || job.job_type;
      const typeBadge   = job.job_type === 'impact_analysis' ? 'badge-impact' : job.job_type === 'video_analysis' ? 'badge-video' : 'badge-testgen';
      const statusClass = isComplete ? 'status-complete' : isNoCases ? 'status-nocases' : isFailed ? 'status-failed' : 'status-running';
      const statusText  = isComplete ? 'Complete' : isNoCases ? '0 Cases' : isFailed ? 'Failed' : job.status;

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
          ${job.has_excel ? `<a href="/download/${job.job_id}?format=excel&token=${_authToken || ''}" class="dl-link">&#128229; Excel</a>` : ''}
          ${job.has_json  ? `<a href="/download/${job.job_id}?format=json&token=${_authToken || ''}"  class="dl-link">{ } JSON</a>` : ''}
        </div>` : '';

      const cardClass   = isNoCases ? 'history-card-nocases' : isRealFail ? 'history-card-failed' : '';
      const messageHtml = isNoCases
        ? `<div class="history-warn">&#9888; ${escapeHtml(job.message || '0 test cases generated.')}</div>`
        : isRealFail
        ? `<div class="history-error">&#10060; ${escapeHtml(job.message || 'Job failed.')}</div>`
        : '';

      return `
        <div class="history-card ${cardClass}">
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
            ${messageHtml}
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
    const res = await _apiFetch('/video/upload', { method: 'POST', body: formData });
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
    const res = await _apiFetch(`/status/${vcJobId}`);
    if (!res.ok) {
      if (res.status === 404) { vcStopAll(); _showCards('vc', 'error'); document.getElementById('vc-error-message').textContent = 'Job not found.'; }
      return;
    }
    const data = await res.json();
    vcUpdateProgress(data);
    if (data.status === 'complete') { vcStopAll(); vcShowResults(data); _showTrainingToast('video_analysis', data.stats); }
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
    const res = await _apiFetch(`/download/${vcJobId}?format=json`);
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

// ── Training Toast ──────────────────────────────────────────────────────────

function _showTrainingToast(jobType, stats) {
  const toast = document.getElementById('training-toast');
  const sub = document.getElementById('training-toast-sub');
  if (!toast || !sub) return;

  let detail = '';
  if (jobType === 'impact_analysis') {
    const release = (stats && stats.release_version) ? ` · ${stats.release_version}` : '';
    const modules = (stats && stats.total_impacted_modules) ? ` · ${stats.total_impacted_modules} modules` : '';
    detail = `Impact Analysis${release}${modules}`;
  } else if (jobType === 'test_generation') {
    const tc = (stats && stats.test_cases_count) ? ` · ${stats.test_cases_count} test cases` : '';
    const mod = (stats && stats.detected_module && stats.detected_module !== 'Oracle Fusion') ? ` · ${stats.detected_module}` : '';
    detail = `Test Generation${mod}${tc}`;
  } else {
    detail = 'Result auto-saved';
  }

  sub.innerHTML = `${escapeHtml(detail)} &mdash; now available for Claude, Grok, OpenAI &amp; Gemini`;
  toast.classList.remove('hidden');
  // Auto-dismiss after 7s
  clearTimeout(toast._dismissTimer);
  toast._dismissTimer = setTimeout(() => toast.classList.add('hidden'), 7000);
}

// ── Knowledge Base ──────────────────────────────────────────────────────────

let kbAllEntries = [];
let kbUploadFile = null;

function kbToggleImport() {
  const panel = document.getElementById('kb-import-panel');
  const btn = document.getElementById('kb-import-toggle-btn');
  if (!panel) return;
  const isHidden = panel.classList.toggle('hidden');
  if (btn) btn.textContent = isHidden ? '↑ Import JSON' : '✕ Close Import';
}

async function kbLoad() {
  try {
    const [entriesRes, statsRes] = await Promise.all([
      _apiFetch('/kb/entries'),
      _apiFetch('/kb/stats'),
    ]);
    const entriesData = await entriesRes.json();
    const statsData = await statsRes.json();
    kbAllEntries = entriesData.entries || [];
    kbRenderStats(statsData, kbAllEntries);
    kbApplyFilters();
  } catch (e) {
    console.error('Knowledge Base load failed:', e);
  }
}

function kbRenderStats(stats, entries = []) {
  const row = document.getElementById('kb-stats-row');
  if (!row) return;

  const iaEntries = entries.filter(e => e.entry_type === 'impact_analysis');
  const tgEntries = entries.filter(e => e.entry_type === 'test_generation');
  const vaEntries = entries.filter(e => e.entry_type === 'video_analysis');

  const totalSessions      = entries.length;
  const breakingChanges    = iaEntries.reduce((s, e) => s + ((e.summary || {}).breaking_changes || 0), 0);
  const highRiskCount      = iaEntries.filter(e => ['High', 'Critical'].includes((e.meta || {}).overall_risk)).length;
  const actionsCount       = iaEntries.reduce((s, e) => s + ((e.recommended_actions || []).length) + ((e.regression_test_areas || []).length), 0);
  const testCasesTotal     = tgEntries.reduce((s, e) => s + ((e.summary || {}).test_cases_count || 0), 0);
  const videoStepsTotal    = vaEntries.reduce((s, e) => s + ((e.summary || {}).steps_count || 0), 0);

  const cards = [
    { label: 'Sessions Analysed',   value: totalSessions,   color: '#1E3C78', sub: `${tgEntries.length} doc · ${iaEntries.length} impact · ${vaEntries.length} video` },
    { label: 'Breaking Changes',    value: breakingChanges, color: '#dc2626', sub: `across ${iaEntries.length} impact analyses` },
    { label: 'High Risks Identified', value: highRiskCount, color: '#ea1b3d', sub: 'High or Critical severity' },
    { label: 'Actions Suggested',   value: actionsCount,    color: '#7c1fa8', sub: 'Remediations + regression areas' },
  ];

  row.innerHTML = cards.map(c => `
    <div class="stat-card" style="--color:${c.color}">
      <div class="stat-value">${c.value}</div>
      <div class="stat-label">${c.label}</div>
      <div class="stat-sub">${c.sub}</div>
    </div>
  `).join('');

  const badge = document.getElementById('kb-storage-badge');
  if (badge) badge.textContent = `💾 ${stats.storage_kb || 0} KB`;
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
    const isVA = e.entry_type === 'video_analysis';
    const isTG = e.entry_type === 'test_generation';
    const isTR = e.entry_type === 'training';
    const trainingType = (e.training_type || meta.training_type || '');
    const typeLabel = isTG ? 'Test Generation' : isVA ? 'Video Analysis' : isTR ? (trainingType === 'business_process' ? 'Business Process' : 'Training: Test Cases') : 'Impact Analysis';
    const typeCls = isTG ? 'badge-testgen' : isVA ? 'badge-video' : isTR ? 'badge-training' : 'badge-impact';
    const sourceBadge = e.source === 'auto_save'
      ? '<span class="kb-source-badge kb-source-auto">AUTO-TRAINED</span>'
      : '<span class="kb-source-badge kb-source-upload">UPLOADED</span>';

    const riskLevel = (meta.overall_risk || '').replace(/\s/g, '_');
    const modelShort = meta.model ? meta.model.replace('claude-','').replace('gpt-','').replace('gemini-','') : '';

    let statsHtml = '';
    if (isTG) {
      statsHtml = `<div class="history-stats">
        <span><strong>${summary.test_cases_count || 0}</strong> test cases</span>
        <span>${summary.requirements_count || 0} requirements</span>
        <span>${summary.positive_count || 0} pos / ${summary.negative_count || 0} neg / ${summary.boundary_count || 0} boundary</span>
        <span>${summary.elapsed_seconds ? summary.elapsed_seconds + 's' : ''}</span>
      </div>`;
    } else if (isVA) {
      statsHtml = `<div class="history-stats">
        <span><strong>${summary.steps_count || 0}</strong> test steps</span>
        <span>${summary.frames_analyzed || 0} frames analyzed</span>
        <span>Result: ${escapeHtml(meta.actual_result || '—')}</span>
        ${meta.process_name ? `<span>${escapeHtml(meta.process_name)}</span>` : ''}
      </div>`;
    } else if (isTR) {
      const tcCount = summary.test_case_count || (e.test_cases || []).length || 0;
      statsHtml = `<div class="history-stats">
        <span><strong>${tcCount}</strong> ${trainingType === 'business_process' ? 'pages/sections extracted' : 'test cases imported'}</span>
        <span>${escapeHtml(trainingType === 'business_process' ? 'Business Process Context' : 'Test Case Training Data')}</span>
        ${meta.source_filename ? `<span>&#128196; ${escapeHtml(meta.source_filename)}</span>` : ''}
      </div>`;
    } else {
      const actions = (e.recommended_actions || []).slice(0, 3);
      const regAreas = (e.regression_test_areas || []).slice(0, 3);
      const actionsHtml = actions.length ? `
        <div class="kb-actions-section">
          <div class="kb-actions-title">Recommended Actions</div>
          ${actions.map(a => `<div class="kb-action-item">
            <span class="kb-action-priority kb-priority-${(a.priority||'').replace(/\s+/g,'-')}">${escapeHtml(a.priority||'')}</span>
            <span>${escapeHtml(a.title||'')}</span>
            <span class="kb-action-cat">${escapeHtml(a.category||'')}</span>
          </div>`).join('')}
        </div>` : '';
      const regHtml = regAreas.length ? `
        <div class="kb-actions-section">
          <div class="kb-actions-title">Regression Test Areas</div>
          ${regAreas.map(r => `<div class="kb-action-item">
            <span class="kb-action-priority kb-priority-${escapeHtml(r.priority||'')}">${escapeHtml(r.priority||'')}</span>
            <span>${escapeHtml(r.area||'')}</span>
          </div>`).join('')}
        </div>` : '';
      statsHtml = `<div class="history-stats">
        <span><strong>${summary.total_impacted_modules || 0}</strong> modules impacted</span>
        <span>${summary.high_severity_count || 0} high severity</span>
        <span>${summary.breaking_changes || 0} breaking changes</span>
        ${meta.overall_risk ? `<span class="kb-risk-badge kb-risk-${riskLevel}">Risk: ${escapeHtml(meta.overall_risk)}</span>` : ''}
      </div>${actionsHtml}${regHtml}`;
    }

    const kws = (e.keywords || []).slice(0, 6).map(k =>
      `<span class="kb-keyword">${escapeHtml(k)}</span>`
    ).join('');

    const date = e.created_at ? new Date(e.created_at).toLocaleString() : '';
    const moduleDisplay = !meta.module || meta.module === 'All' ? 'All Modules' : meta.module;
    const release = meta.oracle_release ? `<span class="history-release">${escapeHtml(meta.oracle_release)}</span>` : '';
    const moduleSpan = `<span class="history-module">${escapeHtml(moduleDisplay)}</span>`;
    const modelBadge = modelShort ? `<span class="kb-model-badge" title="${escapeHtml(meta.model || '')}">${escapeHtml(modelShort)}</span>` : '';
    const providerDot = meta.provider ? `<span class="provider-dot provider-dot-${meta.provider}" title="${escapeHtml(meta.provider)}" style="display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--${meta.provider}-color,#aaa);vertical-align:middle;margin-right:2px"></span>` : '';

    return `
      <div class="history-card">
        <div class="history-card-header">
          <div class="history-card-left">
            <span class="history-badge ${typeCls}">${typeLabel}</span>
            ${moduleSpan}
            ${release}
            ${sourceBadge}
          </div>
          <div style="display:flex;align-items:center;gap:8px">
            ${providerDot}${modelBadge}
            <button onclick="kbDelete('${escapeHtml(e.kb_id)}')" class="kb-delete-btn" title="Delete">&#128465;</button>
          </div>
        </div>
        <div class="history-card-body">
          <div class="history-meta">
            <span>&#128336; ${escapeHtml(date)}</span>
            ${meta.doc_type ? `<span>Doc: ${escapeHtml(meta.doc_type)}</span>` : ''}
            ${meta.source_filename ? `<span title="${escapeHtml(meta.source_filename)}">&#128196; ${escapeHtml(meta.source_filename.length > 30 ? meta.source_filename.slice(0,28)+'…' : meta.source_filename)}</span>` : ''}
          </div>
          ${statsHtml}
          ${kws ? `<div class="kb-keywords-row">${kws}</div>` : ''}
        </div>
      </div>`;
  }).join('');
}

function kbDownloadTemplate() {
  if (!_authToken) return;
  window.location.href = `/kb/template?token=${encodeURIComponent(_authToken)}`;
}

async function kbDelete(kbId) {
  if (!confirm('Delete this Knowledge Base entry? This cannot be undone.')) return;
  try {
    const res = await _apiFetch(`/kb/entries/${kbId}`, { method: 'DELETE' });
    if (res.ok) kbLoad();
    else alert('Delete failed.');
  } catch (e) {
    alert('Delete failed: ' + e.message);
  }
}

const KB_TYPE_CONFIG = {
  test_cases:       { accept: '.xlsx,.xls,.csv', hint: 'Excel/CSV columns: TC ID, Test Case Name, Test Type, Priority, Steps, Expected Result, Test Data', label: 'Excel / CSV File' },
  business_process: { accept: '.pdf,.docx,.doc,.txt', hint: 'Upload FDD, TDD, SOP, or any process document (PDF, Word, Text)', label: 'Process Document' },
  test_generation:  { accept: '.json', hint: 'Export from a previous test generation job (JSON format)', label: 'JSON Export File' },
  impact_analysis:  { accept: '.json', hint: 'Export from a previous impact analysis job (JSON format)', label: 'JSON Export File' },
};

function kbUploadTypeChanged() {
  const type = document.getElementById('kb-upload-type').value;
  const cfg = KB_TYPE_CONFIG[type] || KB_TYPE_CONFIG.test_cases;
  const input = document.getElementById('kb-file-input');
  const hint = document.getElementById('kb-upload-hint');
  const label = document.getElementById('kb-file-label');
  const zone = document.getElementById('kb-drop-zone');
  if (input) input.accept = cfg.accept;
  if (hint) hint.textContent = cfg.hint;
  if (label) label.textContent = cfg.label;
  if (zone) zone.querySelector('.drop-text').textContent = 'Click to select file';
  kbUploadFile = null;
  const btn = document.getElementById('kb-upload-btn');
  if (btn) btn.disabled = true;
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
  if (statusEl) { statusEl.style.display = ''; statusEl.style.color = '#6b7280'; statusEl.textContent = 'Uploading and processing...'; }
  const btn = document.getElementById('kb-upload-btn');
  if (btn) btn.disabled = true;

  const formData = new FormData();
  formData.append('file', kbUploadFile);
  formData.append('entry_type', document.getElementById('kb-upload-type').value);
  formData.append('module', document.getElementById('kb-upload-module').value);

  try {
    const res = await _apiFetch('/kb/upload', { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Upload failed');
    const msg = data.test_case_count ? `Imported ${data.test_case_count} test cases — model will use these for future generation.`
              : data.message || 'Added to Knowledge Base.';
    if (statusEl) { statusEl.style.color = '#065f46'; statusEl.textContent = msg; }
    kbUploadFile = null;
    const fileInput = document.getElementById('kb-file-input');
    if (fileInput) fileInput.value = '';
    const zone = document.getElementById('kb-drop-zone');
    if (zone) zone.querySelector('.drop-text').textContent = 'Click to select file';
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
    const res = await _apiFetch('/test-oci-connection', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ oci_config: ta.value }),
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
    const res = await _apiFetch(`/export/jira/${jobId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jira_url: jiraUrl, username, api_token: apiToken, project_key: projectKey, issue_type: issueType }),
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
  if (!tgSelectedFiles.length || !tgIsBatchMode) return;
  const apiKey = _getApiKey('tg');
  if (!apiKey) { alert('Please enter your API key.'); return; }

  const provider = document.getElementById('tg-provider').value;
  const webhook  = (document.getElementById('tg-webhook') || {}).value || '';

  const formData = new FormData();
  formData.append('file', tgSelectedFiles[0]);
  formData.append('api_key', apiKey);
  formData.append('provider', provider);
  formData.append('model', document.getElementById('tg-model').value.trim());
  formData.append('doc_type', document.getElementById('tg-doc-type').value);
  if (webhook.trim()) formData.append('notify_webhook', webhook.trim());

  const btn = document.getElementById('tg-generate-btn');
  if (btn) { btn.disabled = true; }
  const btnText = document.getElementById('tg-generate-btn-text');
  if (btnText) btnText.textContent = 'Uploading…';

  const progressEl = document.getElementById('tg-batch-progress');
  if (progressEl) progressEl.classList.remove('hidden');

  try {
    const res = await _apiFetch('/batch/upload', { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Batch upload failed');
    _batchJobId = data.batch_id;
    batchRenderProgress({ status: 'running', completed: 0, total: data.total_files || '?', failed: 0, results: [] });
    _batchPollTimer = setInterval(batchPoll, 3000);
  } catch (e) {
    if (progressEl) progressEl.innerHTML = `<div class="error-msg">❌ ${escapeHtml(e.message)}</div>`;
    const genBtn = document.getElementById('tg-generate-btn');
    const genBtnText = document.getElementById('tg-generate-btn-text');
    if (genBtn) genBtn.disabled = false;
    if (genBtnText) genBtnText.textContent = 'Upload & Process Batch';
  }
}

async function batchPoll() {
  if (!_batchJobId) return;
  try {
    const res = await _apiFetch(`/batch/status/${_batchJobId}`);
    const data = await res.json();
    batchRenderProgress(data);
    if (data.status === 'complete' || data.status === 'partial' || data.status === 'failed' || data.status === 'done' || data.status === 'error') {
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
  // API returns 'succeeded' not 'completed'
  const completed = data.succeeded !== undefined ? data.succeeded : (data.completed || 0);
  const pct = data.total > 0 ? Math.round((completed / data.total) * 100) : 0;
  progressEl.innerHTML = `
    <div style="margin-bottom:8px;font-size:13px;color:#374151">
      Processing batch: <strong>${completed}</strong> / <strong>${data.total}</strong> files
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
  const completed = data.succeeded !== undefined ? data.succeeded : (data.completed || 0);
  const progressEl = document.getElementById('tg-batch-progress');
  if (progressEl) progressEl.innerHTML += `<div style="margin-top:8px;font-size:13px;color:#065f46;font-weight:500">✅ Batch complete — ${completed} files processed</div>`;
  // Store batch_id for download
  _lastBatchId = _batchJobId;
}

async function batchDownload() {
  if (!_lastBatchId) return;
  window.location.href = `/batch/download/${_lastBatchId}?token=${_authToken || ''}`;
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
  const _saveWebhook = _debounce(val => localStorage.setItem('notify_webhook', val), 500);
  ['tg-webhook', 'ia-webhook'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('input', () => _saveWebhook(el.value));
  });
});

// ═══════════════════════════════════════════════════════
// ENTERPRISE SECTION
// ═══════════════════════════════════════════════════════

let _entTgFile = null;
let _entVcFile = null;
let _entTgJobId = null;
let _entIaJobId = null;
let _entVcJobId = null;
let _entTgPoll = null;
let _entIaPoll = null;
let _entVcPoll = null;

/** Helper: fetch + parse JSON, throw on non-ok response */
async function _entApiFetch(url, options = {}) {
  const res = await _apiFetch(url, options);
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
}

// ── Tab switching ──────────────────────────────────────

function entSwitchTab(tab) {
  document.querySelectorAll('.ent-tab').forEach(t => t.classList.remove('active'));
  document.querySelectorAll('.ent-section').forEach(s => s.classList.add('hidden'));
  document.getElementById(`ent-tab-${tab}`).classList.add('active');
  document.getElementById(`ent-section-${tab}`).classList.remove('hidden');
}

// ── Provider status check ──────────────────────────────

async function entCheckProviders() {
  try {
    const res = await _entApiFetch('/enterprise/status');
    const dot = document.querySelector('.ent-provider-dot');
    const txt = document.getElementById('ent-provider-text');
    if (res.available) {
      dot.className = 'ent-provider-dot online';
      const names = res.providers.map(p => p.charAt(0).toUpperCase() + p.slice(1));
      txt.textContent = `AI Ready \u00b7 ${names.join(' \u203a ')}`;
    } else {
      dot.className = 'ent-provider-dot offline';
      txt.textContent = 'No AI providers configured';
    }
  } catch (e) {
    const txt = document.getElementById('ent-provider-text');
    if (txt) txt.textContent = 'Status check failed';
  }
}

// ── Test Generation ────────────────────────────────────

function entTgFileSelected(input) {
  if (input.files && input.files[0]) {
    _entTgFile = input.files[0];
    document.getElementById('ent-tg-file-name').textContent = _entTgFile.name;
    document.getElementById('ent-tg-file-chip').classList.remove('hidden');
    document.getElementById('ent-tg-drop-zone').classList.add('has-file');
    document.getElementById('ent-tg-submit').disabled = false;
  }
}

function entTgHandleDrop(e) {
  e.preventDefault();
  document.getElementById('ent-tg-drop-zone').classList.remove('drag-over');
  const f = e.dataTransfer.files[0];
  if (f) {
    const input = document.getElementById('ent-tg-file');
    const dt = new DataTransfer();
    dt.items.add(f);
    input.files = dt.files;
    entTgFileSelected(input);
  }
}

function entTgClearFile() {
  _entTgFile = null;
  document.getElementById('ent-tg-file').value = '';
  document.getElementById('ent-tg-file-chip').classList.add('hidden');
  document.getElementById('ent-tg-drop-zone').classList.remove('has-file');
  document.getElementById('ent-tg-submit').disabled = true;
}

async function entTgSubmit() {
  if (!_entTgFile) return;
  const btn = document.getElementById('ent-tg-submit');
  btn.disabled = true;
  btn.textContent = 'Submitting...';

  const fd = new FormData();
  fd.append('file', _entTgFile);
  fd.append('oracle_release', document.getElementById('ent-tg-release').value);
  fd.append('module', document.getElementById('ent-tg-module').value);
  fd.append('client_name', document.getElementById('ent-tg-client').value);

  try {
    const res = await _entApiFetch('/enterprise/generate', { method: 'POST', body: fd });
    _entTgJobId = res.job_id;
    entShowProgress('tg', 'Generating test cases...');
    if (_entTgPoll) clearInterval(_entTgPoll);
    _entTgPoll = setInterval(() => entPollJob('tg', _entTgJobId), 2000);
  } catch (e) {
    entShowError('tg', e.message || 'Submission failed');
    btn.disabled = false;
    btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5"/><path d="M2 12l10 5 10-5"/></svg> Generate Test Cases';
  }
}

// ── Impact Analysis ────────────────────────────────────

function entIaFileSelected(input) {
  if (input.files && input.files[0]) {
    input.title = input.files[0].name;
  }
}

async function entIaSubmit() {
  const btn = document.getElementById('ent-ia-submit');
  btn.disabled = true;
  btn.textContent = 'Submitting...';

  const fd = new FormData();
  fd.append('oracle_release', document.getElementById('ent-ia-release').value);
  fd.append('module', document.getElementById('ent-ia-module').value);
  fd.append('release_text', document.getElementById('ent-ia-text').value);
  const fileInput = document.getElementById('ent-ia-file');
  if (fileInput.files && fileInput.files[0]) {
    fd.append('file', fileInput.files[0]);
  }

  try {
    const res = await _entApiFetch('/enterprise/impact', { method: 'POST', body: fd });
    _entIaJobId = res.job_id;
    entShowProgress('ia', 'Analysing release impact...');
    if (_entIaPoll) clearInterval(_entIaPoll);
    _entIaPoll = setInterval(() => entPollJob('ia', _entIaJobId), 2000);
  } catch (e) {
    entShowError('ia', e.message || 'Submission failed');
    btn.disabled = false;
    btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg> Analyse Release Impact';
  }
}

// ── Video Capture ──────────────────────────────────────

function entVcFileSelected(input) {
  if (input.files && input.files[0]) {
    _entVcFile = input.files[0];
    document.getElementById('ent-vc-file-name').textContent = _entVcFile.name;
    document.getElementById('ent-vc-file-chip').classList.remove('hidden');
    document.getElementById('ent-vc-drop-zone').classList.add('has-file');
    document.getElementById('ent-vc-submit').disabled = false;
  }
}

function entVcHandleDrop(e) {
  e.preventDefault();
  document.getElementById('ent-vc-drop-zone').classList.remove('drag-over');
  const f = e.dataTransfer.files[0];
  if (f) {
    const input = document.getElementById('ent-vc-file');
    const dt = new DataTransfer();
    dt.items.add(f);
    input.files = dt.files;
    entVcFileSelected(input);
  }
}

function entVcClearFile() {
  _entVcFile = null;
  document.getElementById('ent-vc-file').value = '';
  document.getElementById('ent-vc-file-chip').classList.add('hidden');
  document.getElementById('ent-vc-drop-zone').classList.remove('has-file');
  document.getElementById('ent-vc-submit').disabled = true;
}

async function entVcSubmit() {
  if (!_entVcFile) return;
  const btn = document.getElementById('ent-vc-submit');
  btn.disabled = true;
  btn.textContent = 'Uploading...';

  const fd = new FormData();
  fd.append('file', _entVcFile);
  fd.append('frame_interval', document.getElementById('ent-vc-interval').value);
  fd.append('max_frames', document.getElementById('ent-vc-maxframes').value);

  try {
    const res = await _entApiFetch('/enterprise/video', { method: 'POST', body: fd });
    _entVcJobId = res.job_id;
    entShowProgress('vc', 'Extracting test steps from video...');
    if (_entVcPoll) clearInterval(_entVcPoll);
    _entVcPoll = setInterval(() => entPollJob('vc', _entVcJobId), 3000);
  } catch (e) {
    entShowError('vc', e.message || 'Submission failed');
    btn.disabled = false;
    btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg> Capture Test Steps';
  }
}

// ── Polling & Results ──────────────────────────────────

async function entPollJob(section, jobId) {
  try {
    const data = await _entApiFetch(`/status/${jobId}`);
    const isComplete = data.status === 'complete';
    const isFailed = data.status === 'failed';

    if (!isComplete && !isFailed) {
      entUpdateProgress(section, data.progress || 0, data.message || 'Working...');
      return;
    }

    // Stop polling
    if (section === 'tg' && _entTgPoll) { clearInterval(_entTgPoll); _entTgPoll = null; }
    if (section === 'ia' && _entIaPoll) { clearInterval(_entIaPoll); _entIaPoll = null; }
    if (section === 'vc' && _entVcPoll) { clearInterval(_entVcPoll); _entVcPoll = null; }

    if (isFailed) {
      const isNoCases = data.error === 'no_cases';
      entShowError(section, isNoCases
        ? '0 test cases generated. Try a document with clearer requirements.'
        : (data.message || 'Job failed'));
      entResetBtn(section);
      return;
    }

    // Success
    entShowResult(section, data);
    entResetBtn(section);
  } catch (e) {
    // polling error — ignore, will retry
  }
}

function entShowProgress(section, msg) {
  const el = document.getElementById(`ent-${section}-result`);
  el.innerHTML = `
    <div class="ent-progress-wrap">
      <div class="ent-spinner"></div>
      <div class="ent-progress-msg" id="ent-${section}-prog-msg">${escapeHtml(msg)}</div>
      <div class="ent-progress-bar-track"><div class="ent-progress-bar" id="ent-${section}-prog-bar" style="width:5%"></div></div>
      <div class="ent-ai-working">Enterprise AI is working \u2022 Provider auto-selected \u2022 KB-enhanced</div>
    </div>`;
}

function entUpdateProgress(section, pct, msg) {
  const msgEl = document.getElementById(`ent-${section}-prog-msg`);
  const barEl = document.getElementById(`ent-${section}-prog-bar`);
  if (msgEl) msgEl.textContent = msg;
  if (barEl) barEl.style.width = Math.max(5, pct) + '%';
}

function entShowError(section, msg) {
  const el = document.getElementById(`ent-${section}-result`);
  el.innerHTML = `<div class="ent-result-error"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg><p>${escapeHtml(msg)}</p></div>`;
}

function entResetBtn(section) {
  const labels = {
    tg: ['<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5"/><path d="M2 12l10 5 10-5"/></svg> Generate Test Cases', !!_entTgFile],
    ia: ['<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg> Analyse Release Impact', true],
    vc: ['<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg> Capture Test Steps', !!_entVcFile],
  };
  const [html, enabled] = labels[section] || ['Submit', true];
  const btn = document.getElementById(`ent-${section}-submit`);
  if (btn) { btn.innerHTML = html; btn.disabled = !enabled; }
}

function entShowResult(section, data) {
  const el = document.getElementById(`ent-${section}-result`);
  const stats = data.stats || {};
  const jobId = data.job_id;
  const providerUsed = (data.params && data.params.enterprise_provider) || stats.enterprise_provider || 'AI';
  const providerLabel = providerUsed.charAt(0).toUpperCase() + providerUsed.slice(1);

  let statsHtml = '';
  let downloadsHtml = '';

  if (section === 'tg') {
    statsHtml = `
      <div class="ent-stat-grid">
        <div class="ent-stat"><div class="ent-stat-val">${stats.test_cases_count || 0}</div><div class="ent-stat-lbl">Test Cases</div></div>
        <div class="ent-stat"><div class="ent-stat-val">${stats.scenarios_count || 0}</div><div class="ent-stat-lbl">Scenarios</div></div>
        <div class="ent-stat"><div class="ent-stat-val">${stats.elapsed_seconds || 0}s</div><div class="ent-stat-lbl">Time</div></div>
        <div class="ent-stat"><div class="ent-stat-val">${providerLabel}</div><div class="ent-stat-lbl">AI Used</div></div>
      </div>`;
    downloadsHtml = `
      <div class="ent-downloads">
        <a class="ent-dl-btn" href="/download/${jobId}?format=excel">&#8203;<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg> Excel</a>
        <a class="ent-dl-btn" href="/download/${jobId}?format=word">&#8203;<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/></svg> Word</a>
        <a class="ent-dl-btn secondary" href="/download/${jobId}?format=json">JSON</a>
      </div>`;
  } else if (section === 'ia') {
    statsHtml = `
      <div class="ent-stat-grid">
        <div class="ent-stat"><div class="ent-stat-val">${stats.total_impacted_modules || 0}</div><div class="ent-stat-lbl">Modules</div></div>
        <div class="ent-stat"><div class="ent-stat-val">${stats.high_severity_count || 0}</div><div class="ent-stat-lbl">High Risk</div></div>
        <div class="ent-stat"><div class="ent-stat-val">${stats.elapsed_seconds || 0}s</div><div class="ent-stat-lbl">Time</div></div>
        <div class="ent-stat"><div class="ent-stat-val">${providerLabel}</div><div class="ent-stat-lbl">AI Used</div></div>
      </div>`;
    downloadsHtml = `
      <div class="ent-downloads">
        <a class="ent-dl-btn" href="/download/${jobId}?format=excel">&#8203;<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg> Excel</a>
        <a class="ent-dl-btn" href="/download/${jobId}?format=word">&#8203;<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/></svg> Word</a>
        <a class="ent-dl-btn secondary" href="/download/${jobId}?format=json">JSON</a>
      </div>`;
  } else if (section === 'vc') {
    statsHtml = `
      <div class="ent-stat-grid">
        <div class="ent-stat"><div class="ent-stat-val">${stats.steps_count || 0}</div><div class="ent-stat-lbl">Steps</div></div>
        <div class="ent-stat"><div class="ent-stat-val">${stats.frames_analyzed || 0}</div><div class="ent-stat-lbl">Frames</div></div>
        <div class="ent-stat"><div class="ent-stat-val">${stats.elapsed_seconds || 0}s</div><div class="ent-stat-lbl">Time</div></div>
        <div class="ent-stat"><div class="ent-stat-val">${providerLabel}</div><div class="ent-stat-lbl">AI Used</div></div>
      </div>`;
    downloadsHtml = `
      <div class="ent-downloads">
        <a class="ent-dl-btn" href="/download/${jobId}?format=excel">&#8203;<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg> Excel</a>
        <a class="ent-dl-btn secondary" href="/download/${jobId}?format=json">JSON</a>
      </div>`;
  }

  el.innerHTML = `
    <div class="ent-result-success">
      <div class="ent-result-check">&#10003; Complete</div>
      ${statsHtml}
      ${stats.executive_summary ? `<div class="ent-summary">${escapeHtml(stats.executive_summary)}</div>` : ''}
      ${downloadsHtml}
    </div>`;
}
