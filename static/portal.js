// InfoBeans QAVA — Multi-page JS controller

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
  fdd_generation:  'FDD Generator',
  config_review:   'Config Review',
});

// ui-kit.js (toasts, dialogs, friendly errors, accessibility) loads before this file.
// If it ever fails to load, keep the portal usable with plain browser fallbacks.
if (typeof window.QavaUI === 'undefined') {
  const _msg = (a) => (typeof a === 'string' ? a : (a && a.message) || '');
  window.QavaUI = {
    friendlyError: (e, f) => (e && e.message) || (typeof e === 'string' ? e : (f || 'Something went wrong.')),
    apiErrorMessage: (s, d, f) => (d && typeof d.detail === 'string' ? d.detail : (f || 'Request failed.')),
    detailToText: (d) => (typeof d === 'string' ? d : ''),
    fieldError: (_el, m) => window.alert(m),
  };
  window.showToast = (m) => window.alert(_msg(m));
  window.uiConfirm = async (a) => window.confirm(_msg(a));
  window.uiPrompt = async (a) => window.prompt(_msg(a));
}

const MAX_FILE_SIZE_MB   = 150;
const MAX_VIDEO_SIZE_MB  = 500;
const POLL_INTERVAL_MS   = 2000;
const BATCH_POLL_MS      = 3000;

// ════════════════════════════════════════════════════════
// ── AUTH STATE & HELPERS ─────────────────────────────────
// ════════════════════════════════════════════════════════

let _authToken = sessionStorage.getItem('portal_token') || null;
let _currentUserId = null; // set in _onAuthSuccess — lets page modules (e.g.
                            // pages/flow-builder.js) tell an OWNED project
                            // (can create/edit things in it) from a merely
                            // org-visible one (read-only for mutating routes,
                            // which are owner-only by this codebase's design —
                            // see .claude/skills/backend-api-change.md)
let _savedProviders = new Set(); // providers with an admin-configured platform key (see /api/admin/platform-keys) — never a per-user stored key

// ════════════════════════════════════════════════════════
// ── PORTAL MODE (lite / enterprise) ─────────────────
// ════════════════════════════════════════════════════════

// Feature-scoped accounts (e.g. DEMO client views) run silently in enterprise
// mode — no API key required, no mode toggle, no "Enterprise Mode" banner chrome.
let _scopedAccount = false;

// demo1@infobeans.com-only UI trims (2026-07-30 request) — gated on this one
// account's email so no other user's UI is ever touched. Nav-level hides
// (Test Chat, Knowledge Base, Platform Dashboard, ...) go through the
// existing allowed_features mechanism instead (see core/seed_accounts.py);
// this flag only covers in-page elements allowed_features can't reach.
let _isScopedDemoAccount = false;

// Demo2 end-to-end journey (config workbook -> 26C impact -> regression
// suite history): the sample-workbook picker and the 26C-as-default-release
// behavior below are scoped to this ONE account specifically, not to
// "any scoped demo account" (_isScopedDemoAccount) — demo1 and any other
// client-scoped account must render exactly as they did before this
// journey's work. Set once in _applyFeatureScope(user) on login.
let _currentUserEmail = '';
function _isDemo2Account() { return _currentUserEmail === 'demo2@infobeans.com'; }

// Demo pacing = an artificial hold before a FINISHED result is shown (the 20-minute
// generation floors, the 30 s review animation, the 5-minute suite-run hold). It was
// added for live client demos, so it applies to scoped client-demo accounts only. A
// real user always sees real progress and gets the result the moment it exists.
function _demoPacingEnabled() { return !!_isScopedDemoAccount; }

function getPortalMode() {
  // Enterprise User is the only mode now (Lite User removed 2026-11-05).
  return 'enterprise';
}

function _applyPortalMode(mode) {
  document.body.setAttribute('data-portal-mode', mode);

  // Show/hide enterprise notices — scoped accounts never see this banner,
  // even though they're silently running in enterprise mode underneath.
  ['tg', 'ia', 'vc', 'ng', 'fdd', 'cr'].forEach(prefix => {
    const notice = document.getElementById(`${prefix}-enterprise-notice`);
    if (notice) notice.classList.toggle('hidden', _scopedAccount || mode !== 'enterprise');
  });

  // In enterprise mode every control left in the Generate Tests config bar
  // (provider, API key, model) is hidden, and Document Type now lives in the
  // client-context card below it. What remained was an empty bordered card
  // with a heading and nothing in it — one of four stacked cards for what is
  // really one short form. Drop the whole bar when it has nothing to show.
  const tgBar = document.querySelector('.tg-config-bar');
  if (tgBar) tgBar.classList.toggle('hidden', mode === 'enterprise');

  // Update button state (api key may no longer be required)
  if (typeof tgUpdateButton === 'function') tgUpdateButton();
  if (typeof iaUpdateButton === 'function') iaUpdateButton();
  if (typeof vcUpdateButton === 'function') vcUpdateButton();
  if (typeof ngUpdateButton === 'function') ngUpdateButton();
  if (typeof fddUpdateButton === 'function') fddUpdateButton();
}

// Batch state (module-level instead of window.* globals)
let _tgApiKey     = null;
let _tgBatchTotal = 1;
let _lastBatchId  = null;

function _setToken(token) {
  _authToken = token;
  if (token) sessionStorage.setItem('portal_token', token);
  else        sessionStorage.removeItem('portal_token');
}

/** Browser download without putting the session token in a URL: fetch a
 *  5-minute, GET-only download token first (POST /auth/download-token), then
 *  navigate. Links rendered as <a data-dl="/path"> use this via the
 *  delegated click handler below. */
async function _openDownload(path, filename) {
  try {
    const res = await _apiFetch('/auth/download-token', { method: 'POST', body: JSON.stringify({ path }) });
    if (!res.ok) throw new Error('Could not start the download.');
    const { token } = await res.json();
    const url = `${path}${path.includes('?') ? '&' : '?'}token=${encodeURIComponent(token)}`;
    const a = document.createElement('a');
    a.href = url;
    if (filename) a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } catch (err) {
    showToast(err.message || 'Download failed', 'error');
  }
}

document.addEventListener('click', (e) => {
  const a = e.target.closest && e.target.closest('a[data-dl]');
  if (!a) return;
  e.preventDefault();
  _openDownload(a.getAttribute('data-dl'));
});

/** Wrapper around fetch() that auto-attaches Bearer token and handles 401. */
// ── Fetch timeout constants ────────────────────────────────────────────────────
const FETCH_TIMEOUT_UPLOAD   = 120_000;  // 2 min — file uploads can be large
const FETCH_TIMEOUT_POLL     =  30_000;  // 30 s  — status polls should be instant
const FETCH_TIMEOUT_DEFAULT  =  60_000;  // 1 min — general API calls
// test-chat/message can trigger a full JSON-schema-dense test-case
// generation call inline (not a background job like the other features) —
// confirmed live (2026-07-11) that a real generation request exceeded the
// 60s default and got aborted client-side mid-response. 3 min matches the
// slower end of the provider cascade this endpoint can fall through.
const FETCH_TIMEOUT_TESTCHAT = 180_000;

// ── Max poll cycles before auto-failing (prevents infinite polling) ────────────
// Each module polls every 2–3 s; 150 cycles ≈ 5 minutes maximum wait
const MAX_POLL_CYCLES = 150;

async function _apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (_authToken) headers['Authorization'] = `Bearer ${_authToken}`;
  // Don't set Content-Type for FormData — browser sets boundary automatically
  if (options.body && !(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  // Abort if the request hangs — prevents UI getting stuck on unresponsive server
  const isUpload = /\/(upload|batch)/.test(url);
  const isPoll   = /\/status\//.test(url);
  const isTestChatMessage = /\/test-chat\/message/.test(url);
  const timeoutMs = isUpload ? FETCH_TIMEOUT_UPLOAD
    : isPoll ? FETCH_TIMEOUT_POLL
    : isTestChatMessage ? FETCH_TIMEOUT_TESTCHAT
    : FETCH_TIMEOUT_DEFAULT;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, { ...options, headers, signal: controller.signal });
    if (res.status === 401) {
      _setToken(null);
      _showAuthOverlay();
      throw new Error('Session expired. Please sign in again.');
    }
    return res;
  } catch (err) {
    if (err.name === 'AbortError') throw new Error('Request timed out — server took too long to respond. Please try again.');
    // "Failed to fetch" / "Load failed" -> a sentence a person can act on.
    const readable = QavaUI.friendlyError(err, '');
    if (readable && readable !== err.message) { const e2 = new Error(readable); e2.cause = err; throw e2; }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

/** An error response -> a sentence a person can act on (server-authored 4xx text,
 *  a fixed message for 5xx; never "[object Object]"). */
async function _apiErr(res, fallback) {
  let data = null;
  try { data = await res.clone().json(); } catch (_) { /* not JSON */ }
  return QavaUI.apiErrorMessage(res.status, data, fallback);
}

/** "API key required" as a message on the field itself (OCI uses its config box). */
function _needApiKey(prefix) {
  const oci = (document.getElementById(`${prefix}-provider`) || {}).value === 'oci';
  QavaUI.fieldError(oci ? `${prefix}-oci-config` : `${prefix}-api-key`,
    oci ? 'Paste your OCI configuration to continue.' : 'Enter your API key to continue.');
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
  // Register tab/button removed (2026-07-27, internal-only deployment) — guard
  // every register-related lookup so this never throws for the 'login' case,
  // which is now the only reachable one.
  document.getElementById('auth-login-form').classList.toggle('hidden', tab !== 'login');
  document.getElementById('auth-register-form')?.classList.toggle('hidden', tab !== 'register');
  document.getElementById('auth-tab-login').classList.toggle('active', tab === 'login');
  document.getElementById('auth-tab-register')?.classList.toggle('active', tab !== 'login');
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
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || 'Login failed');
    _setToken(data.access_token);
    _onAuthSuccess(data.user, data.saved_providers || []);
  } catch (err) {
    errEl.textContent = QavaUI.friendlyError(err, 'Sign-in failed. Please try again.');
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
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || 'Registration failed');
    _setToken(data.access_token);
    _onAuthSuccess(data.user, []);
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove('hidden');
  } finally {
    btn.disabled = false; btn.textContent = 'Create Account';
  }
}

// ── Account: change password, log out of all devices ────────────────────────
// Opened from the sidebar's account button and the Automation Studio user menu.
// Built on the same markup and classes as ui-kit's dialogs (modal-overlay
// ui-dialog), so the global focus trap and Escape handling apply.
function authAccountMenu(btn) {
  const old = document.getElementById('account-menu');
  if (old) { old.remove(); if (btn) btn.setAttribute('aria-expanded', 'false'); return; }
  const m = document.createElement('div');
  m.className = 'account-menu'; m.id = 'account-menu'; m.setAttribute('role', 'menu'); m.setAttribute('aria-label', 'Account');
  m.innerHTML = `
    <button type="button" role="menuitem" onclick="authAccountMenuClose();authAccountOpen()">Change password</button>
    <button type="button" role="menuitem" onclick="authAccountMenuClose();authLogoutAll()">Log out of all devices</button>
    <button type="button" role="menuitem" onclick="authAccountMenuClose();authLogout()">Sign out</button>`;
  document.body.appendChild(m);
  const r = btn.getBoundingClientRect();
  m.style.left = Math.max(8, r.left) + 'px';
  m.style.bottom = (window.innerHeight - r.top + 6) + 'px';
  btn.setAttribute('aria-expanded', 'true');
  m._btn = btn;
  m.querySelector('button').focus();
  m.addEventListener('keydown', (e) => {
    const items = Array.from(m.querySelectorAll('button'));
    const i = items.indexOf(document.activeElement);
    if (e.key === 'Escape') { e.stopPropagation(); authAccountMenuClose(true); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
  });
  setTimeout(() => document.addEventListener('mousedown', function off(e) {
    if (!m.contains(e.target) && e.target !== btn && !btn.contains(e.target)) authAccountMenuClose();
    document.removeEventListener('mousedown', off);
  }), 0);
}
function authAccountMenuClose(refocus) {
  const m = document.getElementById('account-menu');
  if (!m) return;
  const btn = m._btn;
  m.remove();
  if (btn) { btn.setAttribute('aria-expanded', 'false'); if (refocus) btn.focus(); }
}
function authAccountOpen() {
  authAccountClose();
  const overlay = document.createElement('div');
  overlay.className = 'modal-overlay ui-dialog';
  overlay.id = 'account-dialog';
  overlay.setAttribute('role', 'dialog');
  overlay.setAttribute('aria-modal', 'true');
  overlay.setAttribute('aria-labelledby', 'account-dialog-title');
  overlay.innerHTML = `
    <div class="modal-box ui-dialog-box">
      <div class="modal-header"><div class="modal-title" id="account-dialog-title">Change password</div></div>
      <form id="account-password-form" autocomplete="on" novalidate>
        <div class="modal-body">
          <label class="field-label" for="account-current-password">Current password</label>
          <input class="field-input" type="password" id="account-current-password" autocomplete="current-password" required data-autofocus>
          <label class="field-label" for="account-new-password" style="margin-top:12px">New password</label>
          <input class="field-input" type="password" id="account-new-password" autocomplete="new-password" minlength="12" required aria-describedby="account-password-hint">
          <div id="account-password-hint" style="font-size:12px;color:var(--ib-text-2);margin-top:4px">12 or more characters.</div>
          <label class="field-label" for="account-confirm-password" style="margin-top:12px">Confirm new password</label>
          <input class="field-input" type="password" id="account-confirm-password" autocomplete="new-password" minlength="12" required>
          <div class="field-error hidden" id="account-password-error" role="alert" style="margin-top:10px"></div>
          <p style="font-size:12px;color:var(--ib-text-2);margin:12px 0 0">Changing your password signs out your other sessions.</p>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn-outline" onclick="authAccountClose()">Cancel</button>
          <button type="submit" class="btn-primary" id="account-password-submit">Change password</button>
        </div>
      </form>
    </div>`;
  overlay.addEventListener('mousedown', (e) => { if (e.target === overlay) authAccountClose(); });
  overlay.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); authAccountClose(); } });
  overlay.querySelector('form').addEventListener('submit', authChangePassword);
  overlay._opener = document.activeElement;
  document.body.appendChild(overlay);
  const first = document.getElementById('account-current-password');
  if (first) first.focus();
}
function authAccountClose() {
  const d = document.getElementById('account-dialog');
  if (!d) return;
  const opener = d._opener;
  d.remove();
  if (opener && document.body.contains(opener)) { try { opener.focus(); } catch (_) { /* ignore */ } }
}
async function authChangePassword(e) {
  if (e) e.preventDefault();
  const cur = document.getElementById('account-current-password');
  const next = document.getElementById('account-new-password');
  const again = document.getElementById('account-confirm-password');
  const errEl = document.getElementById('account-password-error');
  const btn = document.getElementById('account-password-submit');
  if (!cur || !next || !again) return;
  const fail = (msg, field) => { errEl.textContent = msg; errEl.classList.remove('hidden'); if (field) field.focus(); };
  errEl.classList.add('hidden');
  if (!cur.value) return fail('Enter your current password.', cur);
  if (next.value.length < 12) return fail('The new password must be 12 or more characters.', next);
  if (next.value !== again.value) return fail('The new password and its confirmation do not match.', again);
  if (next.value === cur.value) return fail('Choose a new password that is different from the current one.', next);
  btn.disabled = true;
  try {
    const res = await fetch('/auth/change-password', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${_authToken}` },
      body: JSON.stringify({ current_password: cur.value, new_password: next.value }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      // 401 wrong current password, 422 policy, 423 locked: the server's own wording.
      fail(QavaUI.detailToText(data.detail) || 'The password could not be changed. Please try again.', res.status === 401 ? cur : next);
      return;
    }
    // Same as sign-in: the new token replaces this session's token.
    if (data.access_token) _setToken(data.access_token);
    authAccountClose();
    showToast('Password changed. Other sessions were signed out.', 'success');
  } catch (err) {
    fail(QavaUI.friendlyError(err, 'The password could not be changed. Please try again.'));
  } finally {
    btn.disabled = false;
  }
}
async function authLogoutAll() {
  const ok = await uiConfirm({
    title: 'Log out of all devices?',
    message: 'This signs you out everywhere, including this browser. You will need to sign in again.',
    confirmLabel: 'Log out of all devices', cancelLabel: 'Cancel', danger: true,
  });
  if (!ok) return;
  try {
    const res = await fetch('/auth/logout-all', { method: 'POST', headers: { 'Authorization': `Bearer ${_authToken}` } });
    if (!res.ok && res.status !== 401) {
      const data = await res.json().catch(() => ({}));
      showToast(QavaUI.detailToText(data.detail) || 'Could not log out of all devices. Please try again.', 'error');
      return;
    }
  } catch (err) {
    showToast(QavaUI.friendlyError(err, 'Could not log out of all devices. Please try again.'), 'error');
    return;
  }
  authAccountClose();
  authLogout({ skipServer: true });
}

function authLogout(opts) {
  _webhookForget();   // VAPT-035: before the user id is forgotten
  // Revoke the token server-side (fire-and-forget) before forgetting it.
  // (skipServer: the caller already revoked every session, see authLogoutAll.)
  if (_authToken && !(opts && opts.skipServer)) {
    fetch('/auth/logout', { method: 'POST', headers: { 'Authorization': `Bearer ${_authToken}` } }).catch(() => {});
  }
  _setToken(null);
  _savedProviders = new Set();
  // Stop any job pollers and drop cached lists: they belong to the account that just left.
  ['tgStopAll', 'iaStopAll', 'vcStopAll'].forEach(fn => { try { if (typeof window[fn] === 'function') window[fn](); } catch (_) { /* best effort */ } });
  _bgFinishedPages.clear();
  if (typeof qvResetNavState === 'function') qvResetNavState();   // release scope, open groups: the next account starts clean
  QavaUI.invalidateCache();
  _showAuthOverlay();
  // Clear provider fields for security
  ['tg-api-key','ia-api-key','vc-api-key','ng-api-key'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  ['tg-oci-config','ia-oci-config'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
}

function _onAuthSuccess(user, savedProviders) {
  _currentUserId = user.id;
  _webhookRestore();
  QavaUI.invalidateCache(); // a different account must never see the previous one's cached lists
  // authLogout() doesn't reload the page, so a second account signing in in
  // the same tab must not inherit the first account's cached project list —
  // otherwise the topbar switcher (product-shell.js) and the Project
  // Overview detail view (_pdProjectsCache) would both show/open the
  // PREVIOUS account's project instead of the new one's. Reset both caches
  // here, the one choke point every login goes through.
  _pdProjectsCache = [];
  const topbarProjectSelect = document.getElementById('product-project-context');
  if (topbarProjectSelect) {
    topbarProjectSelect.innerHTML = '<option value="">All projects</option>';
    delete topbarProjectSelect.dataset.loaded;
  }
  // Project-context contract (static/project-context.js, doc 07): key its
  // remembered project to THIS account and drop the previous account's
  // in-memory selection, notifying subscribers it is now "All projects".
  if (window.QavaProjectContext) window.QavaProjectContext.reset({ userId: user.id });
  // Wave 3 Packet 1G — client-side ONLY UX hint (never the security
  // boundary; every regression-suite route re-checks APPROVE_AUTOMATION
  // server-side regardless of this value) for disabling the "Approve"
  // action on the regression-suite review page for a role that would just
  // get a 403 back. Mirrors core/rbac.py's _PROJECT_ADMIN-and-above set.
  window._currentUserRole = user.role || 'user';
  _savedProviders = new Set(savedProviders || []);
  _updateSidebarUser(user);
  _updateSavedKeyBadges();
  _applyFeatureScope(user);
  if (typeof crvInitNav === 'function') crvInitNav();
  // Feature scoping can change the user's landing page. Initialize the shared
  // product shell only after that navigation so its title/context matches the
  // page that is actually visible on first paint.
  if (typeof productShellInit === 'function') productShellInit(user);
  _hideAuthOverlay();
  // Restore a deep link (bookmarked/shared URL, or a page reload) now that the
  // feature-scoped landing page above has already been applied — _applyRoute
  // itself no-ops for a page this account's allowed_features doesn't include,
  // or for a bare /app with no extra path segments, leaving that landing page
  // alone.
  _applyRoute(_routeFromPath(location.pathname));
  _loadProjectOptions(document.getElementById('tg-project-select'));
  _loadProjectOptions(document.getElementById('vc-project-select'));
  _loadProjectOptions(document.getElementById('cr-project-select'));
  // Reset platform page caches and refresh review badge for new session
  setTimeout(() => {
    if (typeof _platformPostAuth === 'function') _platformPostAuth();
  }, 200);
}

// Wave 3 Packet 1G — mirrors core/rbac.py's _PROJECT_ADMIN/_ORG_ADMIN/
// _SUPER_ADMIN role sets (all of which include APPROVE_AUTOMATION). UX hint
// only — see the comment on window._currentUserRole above. Follow-up review
// item #5, addressed: this checks ROLE only, never per-project ownership —
// the backend's actual authorization for the regression-suite preview/
// approve routes is stricter (owner-scoped get_project(), exact user_id
// match, same as every other automation-suite create/approve route), so a
// project_admin/org_admin/super_admin who does not own THIS SPECIFIC
// project still sees the button enabled here and gets a controlled 404
// after navigating — never a silent success or a data leak, since the
// route re-derives authorization itself regardless of what this function
// returns. Fetching per-project ownership just to disable a button ahead
// of time was judged not worth a new round-trip for every project-detail
// render; the 404 path already surfaces a clear, honest reason (see
// _rsrLoadPreview's error panel) rather than looking like a bug.
function _hasApproveAutomationRole() {
  return ['project_admin', 'org_admin', 'super_admin'].includes(window._currentUserRole);
}

// The Release Command Centre / Business Process Coverage / Automation
// Operations trio (platform-intel/taxonomy-coverage/automation) share a
// 3-step ".assurance-journey" breadcrumb. Both demo1 and demo2's curated
// allowed_features lists predate that trio and only include 'automation' —
// so without this, a scoped demo account viewing Automation Operations sees
// two "Release decision"/"Business process coverage" steps that look live
// but navigate to pages hidden from its own sidebar (a dead end). This
// disables (never removes) a step whose target isn't in the account's own
// allowed_features, leaving it visible as an inert progress marker instead.
// Full-access accounts (allowed.length === 0) are completely unaffected.
//
// Since navigation Stage A the bar is rendered by the shared
// QavaUI.renderBreadcrumb (ui-kit.js, 'steps' variant) into each
// .assurance-journey-mount in index.html, and the gate feeds `disabled` into
// the component instead of patching buttons after the fact.
const _ASSURANCE_JOURNEY_STEPS = [
  { page: 'platform-intel', label: 'Release decision', onclick: "navigateTo('platform-intel');platformIntelInit()" },
  { page: 'taxonomy-coverage', label: 'Business process coverage', onclick: "navigateTo('taxonomy-coverage');platformTaxonomyCoverageInit()" },
  { page: 'automation', label: 'Coverage and comparison', onclick: "navigateTo('automation');automationInit()" },
];
const _ASSURANCE_JOURNEY_GATED_REASON = 'Not part of this account\'s current toolkit';

// Pure: the segments for one page's journey bar given the account's
// allowed_features. The current step is never disabled; any other step whose
// target page isn't allowed is disabled (still rendered, never dropped).
function _assuranceJourneySegments(currentPage, allowed) {
  const scoped = !!(allowed && allowed.length);
  return _ASSURANCE_JOURNEY_STEPS.map(s => {
    if (s.page === currentPage) return { label: s.label, current: true };
    if (scoped && !allowed.includes(s.page)) {
      return { label: s.label, disabled: true, disabledReason: _ASSURANCE_JOURNEY_GATED_REASON };
    }
    return { label: s.label, onclick: s.onclick };
  });
}

function _renderAssuranceJourneys(allowed) {
  if (!window.QavaUI || !QavaUI.renderBreadcrumb) return;
  document.querySelectorAll('.assurance-journey-mount').forEach(mount => {
    const segs = _assuranceJourneySegments(mount.dataset.assuranceStep, allowed);
    // A journey with only one reachable stop isn't a journey — for demo1/demo2,
    // whose toolkit is 'automation' alone, this left a numbered 3-step bar with
    // steps 1 and 2 permanently greyed out on every page: pure furniture that
    // reads as broken. Drop the whole bar unless at least two steps are live
    // (the current step counts as live, as it always did).
    const live = segs.filter(s => !s.disabled).length;
    mount.innerHTML = QavaUI.renderBreadcrumb(segs, {
      variant: 'steps',
      className: 'assurance-journey' + (live < 2 ? ' hidden' : ''),
      ariaLabel: 'Release assurance journey',
    });
  });
}

function _gateAssuranceJourneySteps(allowed) {
  // Re-rendering for every account (not only scoped ones) also restores the
  // full bar if a full-access user signs in after a scoped one in the same tab.
  _renderAssuranceJourneys(allowed || []);
}
_renderAssuranceJourneys([]);

// Client-scoped demo accounts (e.g. DEMO) carry an `allowed_features` list of
// nav data-page values. Empty/absent list = full access (every existing user).
function _applyFeatureScope(user) {
  _currentUserEmail = user.email || '';
  const allowed = user.allowed_features || [];
  document.querySelectorAll('.nav-item[data-page]').forEach(navEl => {
    const page = navEl.getAttribute('data-page');
    navEl.classList.toggle('hidden', allowed.length > 0 && !allowed.includes(page));
  });
  // UX hint only — the real gate is server-side require_privileged() on
  // /api/admin/platform-keys; a non-super_admin who reaches the page anyway
  // (e.g. a stale bookmark) sees platformSettingsInit()'s own 403 message.
  document.querySelectorAll('.nav-item[data-requires-privileged]').forEach(navEl => {
    if (window._currentUserRole !== 'super_admin') navEl.classList.add('hidden');
  });
  _gateAssuranceJourneySteps(allowed);
  if (typeof qvSyncSections === 'function') qvSyncSections();

  // Section labels ("COPILOT", "LEARN", ...) and their preceding divider aren't
  // tied to a data-page, so hiding nav-items above doesn't hide them — a scoped
  // account with every item in a section hidden was left with an empty group
  // header floating in the sidebar. Walk each label's sibling run up to the next
  // label/end and hide the label (+ its divider) when nothing under it is visible.
  const sidebarNav = document.querySelector('.sidebar-section-label')?.closest('nav');
  if (sidebarNav) {
    const children = Array.from(sidebarNav.children);
    children.forEach((el, i) => {
      if (!el.classList.contains('sidebar-section-label')) return;
      let anyVisible = false;
      for (let j = i + 1; j < children.length; j++) {
        const sib = children[j];
        if (sib.classList.contains('sidebar-section-label')) break;
        if (sib.classList.contains('nav-item') && !sib.classList.contains('hidden')) {
          anyVisible = true;
          break;
        }
      }
      el.classList.toggle('hidden', !anyVisible);
      const prevDivider = children[i - 1];
      if (prevDivider && prevDivider.classList.contains('sidebar-divider')) {
        prevDivider.classList.toggle('hidden', !anyVisible);
      }
    });
  }

  // Scoped accounts get no lite/enterprise toggle and no "managed by InfoBeans"
  // banner — they just always run against the InfoBeans-managed provider.
  _scopedAccount = allowed.length > 0;
  // A single-project client account has no release workspace, so no release stays selected.
  if (_scopedAccount && typeof qvSetRelease === 'function') qvSetRelease(null);
  if (typeof qvSyncSections === 'function') qvSyncSections();   // now that the account's scope is known
  const modeSwitcher = document.querySelector('.mode-switcher');
  if (modeSwitcher) modeSwitcher.classList.toggle('hidden', _scopedAccount);
  _applyPortalMode(_scopedAccount ? 'enterprise' : getPortalMode());

  // A scoped account's first allowed page is its home — always land there on
  // login (Phase 5), not just as a fallback when the hardcoded default isn't
  // allowed. General for any current/future scoped account, not demo1-only.
  // Skipped when the URL already carries a deep link into an allowed page —
  // otherwise this forced landing-page navigation (and, for 'projects', its
  // own pdOpenDetail call) raced the deep-link restore in _onAuthSuccess
  // (_applyRoute, called after this function returns): both paths call the
  // async pdOpenDetail(), which resets the tab to Health internally only
  // once ITS OWN fetch resolves, so whichever of the two finished last won —
  // in practice the extra call fired here, clobbering a reload or shared
  // link that pointed at a different page/tab than the account's default.
  if (allowed.length > 0) {
    const urlRoute = _routeFromPath(location.pathname);
    // A child page (a run's evidence, an analysis detail) has no sidebar entry of its own;
    // it is allowed when its parent page is.
    const routeParent = (typeof QV_PAGE_PARENT !== 'undefined' && urlRoute) ? QV_PAGE_PARENT[urlRoute.page] : null;
    const hasDeepLink = urlRoute && (allowed.includes(urlRoute.page) || (routeParent && allowed.includes(routeParent)));
    if (!hasDeepLink) {
      _doNavigate(allowed[0]);
      // pdInit() itself skips the project list straight to the Command Center
      // for a single-project account (see pdInit) — true for every scoped
      // demo account today, and for any future one. forceRefresh=true is not
      // optional here: Sign Out doesn't reload the page, so _pdProjectsCache
      // can still hold the PREVIOUS account's project(s) — without a forced
      // refetch, logging in as a second account in the same tab would open
      // the first account's cached project instead of the new one's.
      if (allowed[0] === 'projects') pdInit(true);
    }
  }

  // Phase 8: generalized from a demo1-only email check to any scoped
  // account, now that demo2 mirrors demo1's setup (own project, same
  // in-page trims, just a different theme_variant).
  _isScopedDemoAccount = _scopedAccount;
  if (_isScopedDemoAccount) _applyScopedDemoRestrictions();
  if (_isDemo2Account()) _applyDemo2JourneyDefaults();
  _applyThemeVariant(user);
}

// Demo2 end-to-end journey — scoped to demo2@infobeans.com only (see
// _isDemo2Account above). Sets 26D as the Config Review release default and
// reveals the 2-workbook sample picker. Every other account, including
// demo1, is unaffected — neither piece is reachable without this check.
function _applyDemo2JourneyDefaults() {
  const releaseSelect = document.getElementById('cr-oracle-release');
  if (releaseSelect) releaseSelect.value = '26D';
  const iaReleaseSelect = document.getElementById('ia-oracle-release');
  if (iaReleaseSelect) iaReleaseSelect.value = '26D';
  const picker = document.getElementById('cr-sample-workbook-picker');
  if (picker) picker.classList.remove('hidden');
}

// Release Assurance's "Start a new run" picker (_IA_WORKBOOKS) reuses the
// exact same selected-file state + review flow (_crSetSelectedFile /
// crStartReview) that Configuration Review uses — just triggers it from a
// different page. Whole card is _scopedAccount-gated (see
// iaLoadReleaseAssurance), so this is unreachable for real accounts.
async function iaQuickAnalyzeWorkbook(url, filename) {
  navigateTo('config');
  await crSelectSampleWorkbook(url, filename);
  crStartReview();
}

// Phase 8: swaps static/style.css's :root[data-brand="..."] token override
// on based on the logged-in user's theme_variant field ("" = InfoBeans
// default, "opkey" = the purple/lavender variant demo2@infobeans.com uses).
// Same component classes render everywhere — only the CSS custom property
// values change.
function _applyThemeVariant(user) {
  document.documentElement.dataset.brand = user.theme_variant || '';
}

// In-page trims for any scoped client-demo account (demo1, demo2, and any
// future one) — see _isScopedDemoAccount above. Hides elements that
// allowed_features (nav-level) can't reach, and picks Upload File as the
// default Release Analysis input tab. Purely additive class/state changes;
// unscoped accounts (empty allowed_features) never run this.
function _applyScopedDemoRestrictions() {
  const hide = (id) => { const el = document.getElementById(id); if (el) el.classList.add('hidden'); };

  // Generate Test Cases — Test Data Catalog
  hide('tg-catalog-toggle-btn');

  // Oracle Release Analysis — Scope + Your Active Modules fields
  hide('ia-scope-group');
  hide('ia-active-modules-group');
  // Default to Upload File instead of Paste Text
  if (typeof iaToggleInput === 'function') iaToggleInput('file');

  // Config Review — Review Options tab/card
  hide('cr-options-card');

  // Model option for LLM provider, everywhere it isn't already hidden by
  // enterprise mode (provider/model cards are already CSS-hidden for
  // enterprise; fdd's Model field lives outside that card so needs an
  // explicit hide, and tg's is covered by class too but hidden here for
  // certainty regardless of mode).
  document.querySelectorAll('.tg-group-model').forEach(el => el.classList.add('hidden'));
  hide('fdd-model-group');
  hide('ia-model-card');
  hide('vc-model-card');
  hide('ng-model-card');

  // Single-project client accounts work from the project's own execution history;
  // Automation Studio is not part of their view, so none of its entry points show.
  document.querySelectorAll('[data-studio-link]').forEach(el => el.classList.add('hidden'));
  const autoSub = document.getElementById('automation-page-subtitle');
  if (autoSub) autoSub.textContent = 'What is covered, what ran, and what changed between releases, before release sign-off.';

  const kgTitle = document.getElementById('kg-page-title');
  if (kgTitle) kgTitle.textContent = 'Process Map';
  _applyScopedNavLabels();
  _reorderNavForScopedAccount();
}

// Client-presentation accounts (demo1, demo2) land on the project Dashboard and see the same
// workspace groups as everyone else, trimmed to their allowed pages: always open, headers are
// plain labels (nothing to collapse for a short list), release and Studio-only entries absent.
// Group order is the sidebar's own; Dashboard stays first. Updated 2026-11-29: this used to pull
// the allowed pages into one flat, ungrouped list.
function _reorderNavForScopedAccount() {
  document.querySelectorAll('.sidebar-section-label, .sidebar-divider').forEach(el => el.classList.add('hidden'));
  document.querySelector('.sidebar')?.classList.add('nav-flat');
  // Headers are labels here, not controls: out of the Tab order and announced as static.
  document.querySelectorAll('.sidebar .nav-section-toggle').forEach(btn => {
    btn.tabIndex = -1;
    btn.setAttribute('aria-disabled', 'true');
    btn.removeAttribute('aria-expanded');
  });
  if (typeof qvSyncSections === 'function') qvSyncSections();
}

// Phase 5/8: client-facing nav labels for any scoped account (demo1, demo2)
// — relabels the existing nav items in place (same pages, same routes)
// rather than building separate client-facing pages, and drops "NEW"
// badges (not appropriate once this is the everyday landing experience for
// a client presentation).
function _applyScopedNavLabels() {
  const labels = {
    'projects': 'Dashboard',
    'test-mgmt': 'Test Management',
    'run-history': 'Run History',
    'automation': 'Automation',
    'impact': 'Release Analysis',
    'config': 'Configuration Review',
    'platform-kg': 'Process Map',
    'testgen': 'Generate Test Cases',
    'fdd': 'FDD Generation',
  };
  // The page heading says what the sidebar says (it is "Release coverage and comparison" for everyone else).
  const autoHeading = document.querySelector('#page-automation .page-title');
  if (autoHeading) autoHeading.textContent = 'Automation';
  Object.entries(labels).forEach(([page, label]) => {
    const navEl = document.querySelector(`.nav-item[data-page="${page}"]`);
    if (!navEl) return;
    navEl.querySelectorAll('.ng-nav-badge').forEach(b => b.remove());
    for (const node of navEl.childNodes) {
      if (node.nodeType === Node.TEXT_NODE && node.textContent.trim()) {
        node.textContent = ' ' + label + ' ';
        break;
      }
    }
  });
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

function _updateSavedKeyBadges() {
  // Show placeholder hint when an admin-configured platform key exists for the
  // selected provider. Never prefill the input — submit empty and let the
  // backend resolve the platform key; typing a value here only overrides it
  // for this one request, it is never stored (see /api/admin/platform-keys).
  [['tg', 'tg-api-key'], ['ia', 'ia-api-key'], ['vc', 'vc-api-key'], ['ng', 'ng-api-key']].forEach(([prefix, inputId]) => {
    const providerEl = document.getElementById(`${prefix}-provider`);
    const keyEl      = document.getElementById(inputId);
    if (!providerEl || !keyEl) return;
    const provider = providerEl.value;
    if (_savedProviders.has(provider) && !keyEl.value) {
      keyEl.placeholder = 'Platform key configured by admin — type to override for this run';
    } else if (!keyEl.value) {
      keyEl.placeholder = 'Enter API Key';
    }
  });
  // Trigger button state refresh
  ['tgUpdateButton', 'iaUpdateButton', 'vcUpdateButton', 'ngUpdateButton'].forEach(fn => {
    if (typeof window[fn] === 'function') window[fn]();
  });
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
      _onAuthSuccess(data, data.saved_providers || []);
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

let _currentPage = 'testgen';
let _navWarnTarget = null; // page the user wants to go to, pending confirmation

/** Returns true if the given page has a job actively running. */
function _pageHasRunningJob(page) {
  if (page === 'testgen') return !!tgPollInterval || !!_batchPollTimer || !!_tgRevealTimer;
  if (page === 'impact')  return !!iaPollInterval;
  if (page === 'video')   return !!vcPollInterval;
  if (page === 'nextgen') return !!ngImpactPollInterval || !!ngTestPollInterval;
  if (page === 'fdd')     return !!fddPollTimer || !!_fddRevealTimer;
  return false;
}

// A job that finishes while its page is hidden leaves its results rendered there;
// remember it so returning to the page shows them instead of resetting to an empty form.
const _bgFinishedPages = new Set();
function _markBackgroundResult(page) { if (_currentPage !== page) _bgFinishedPages.add(page); }
/** True when navigating to `page` should keep what it shows: a job is still running, or
 *  one finished in the background and has not been looked at yet. */
function _keepJobState(page) {
  return _pageHasRunningJob(page) || _bgFinishedPages.delete(page);
}

// ── URL routing (deep-linkable page/tab paths under /app/*) ────────────────────
// Reflects _currentPage (and, for Automation/Projects, the active sub-tab) in
// the address bar via the History API, and restores it on load/back/forward.
// All real navigation behavior (the running-job warn modal, per-page reset
// hooks) stays in navigateTo/_doNavigate above/below — this layer only keeps
// the URL in sync and mirrors the init-function call each sidebar nav item's
// onclick already makes (see static/index.html's `onclick="navigateTo('x');
// xInit()"` pattern), so a fresh load of a deep link ends up in the same
// state a real click would produce.
const _PAGE_INIT_FN = {
  projects: 'pdInit', fdd: 'fddDemoInit', 'feature-adoption': 'faInit', 'release-explorer': 'rxInit', 'config-review': 'crvInit',
  automation: 'automationInit', 'platform-intel': 'platformIntelInit',
  'taxonomy-coverage': 'platformTaxonomyCoverageInit', 'test-chat': 'testChatInit',
  est: 'estInit', 'automation-pricing': 'apInit', 'automation-studio': 'stInit',
  copilot: 'copilotInit', 'copilot-admin': 'copilotAdminInit',
  'platform-kg': 'platformKgInit', 'platform-dash': 'platformDashInit',
  'platform-review': 'platformReviewInit', 'platform-mesh': 'platformMeshInit',
  'platform-settings': 'platformSettingsInit',
  // Workspace landing pages (static/workspace-nav.js).
  'release-validation': 'qvReleaseValidationInit', implementation: 'qvImplementationInit',
};

// Internal page/tab ids (_currentPage, data-page attributes, DOM ids like
// "page-testgen") stay exactly as they are everywhere else in this file —
// renaming them would touch hundreds of existing references for no benefit.
// The address bar is the one place that must never show a truncated word
// (standing instruction: no shortforms/abbreviations in URL path segments,
// e.g. "testmgmt" must read "test-management"), so that spelling-out happens
// only at this translation layer, in both directions.
const _PAGE_URL_SEGMENT = {
  testgen: 'test-generation',
  nextgen: 'next-generation-analysis',
  est: 'test-estimation',
  kb: 'knowledge-base',
  fdd: 'functional-design-documents',
  config: 'configuration-workbook',
  'platform-intel': 'platform-intelligence',
  'platform-kg': 'platform-knowledge-graph',
  'platform-dash': 'platform-dashboard',
  'release-explorer': 'release-explorer',
};
const _PAGE_ID_FROM_URL_SEGMENT = Object.fromEntries(
  Object.entries(_PAGE_URL_SEGMENT).map(([id, seg]) => [seg, id])
);
const _PROJECT_TAB_URL_SEGMENT = { testmgmt: 'test-management', runhistory: 'run-history' };
const _PROJECT_TAB_ID_FROM_URL_SEGMENT = Object.fromEntries(
  Object.entries(_PROJECT_TAB_URL_SEGMENT).map(([id, seg]) => [seg, id])
);
function _pageToUrlSegment(page) { return _PAGE_URL_SEGMENT[page] || page; }
function _urlSegmentToPage(seg) { return _PAGE_ID_FROM_URL_SEGMENT[seg] || seg; }
function _projectTabToUrlSegment(tab) { return _PROJECT_TAB_URL_SEGMENT[tab] || tab; }
function _urlSegmentToProjectTab(seg) { return _PROJECT_TAB_ID_FROM_URL_SEGMENT[seg] || seg; }

let _currentAutomationTab = 'coverage';
let _currentProjectTab = 'health';
let _routingSilent = false; // true while replaying a URL into the app (suppress pushState)

function _buildAppPath() {
  let path = '/app/' + _pageToUrlSegment(_currentPage);
  if (_currentPage === 'automation') {
    path += '/' + _currentAutomationTab; // automation tab ids are already full words
  } else if (_currentPage === 'automation-run-detail' && _ardCurrentRunId && /^[A-Za-z0-9_-]{1,80}$/.test(String(_ardCurrentRunId))) {
    // The run id the page already shows (an opaque id, never a name or search text).
    path += '/' + _ardCurrentRunId;
  } else if (_currentPage === 'projects' && window._pdCurrentProjectId) {
    path += '/' + window._pdCurrentProjectId + '/' + _projectTabToUrlSegment(_currentProjectTab);
  } else if (_currentPage === 'automation-studio' && typeof stRoutePath === 'function') {
    // Studio owns its own sub-path (area, and an integer record id): it reports
    // it here and never builds a URL anywhere else (navigation doc 08 §0.2).
    const sub = stRoutePath();
    if (sub) path += '/' + sub;
  } else if (_currentPage === 'impact-detail' && typeof iad !== 'undefined' && iad.jobId && /^[A-Za-z0-9_-]{1,80}$/.test(String(iad.jobId))) {
    // The analysis the page shows (an opaque job id, like a run id), then its open tab.
    path += '/' + iad.jobId;
    const tab = typeof qvSectionSegment === 'function' ? qvSectionSegment('impact-detail') : '';
    if (tab) path += '/' + tab;
  } else if (typeof qvSectionSegment === 'function' && qvSectionSegment(_currentPage)) {
    // A section inside the page (Configuration Studio tab, Release Explorer view, ...):
    // the address names it (workspace-sections.js).
    path += '/' + qvSectionSegment(_currentPage);
    // A record open inside the page (a Release Explorer change) follows the view.
    if (_currentPage === 'release-explorer' && typeof rx !== 'undefined' && rx.openId && /^[A-Za-z0-9_-]{1,80}$/.test(String(rx.openId))) path += '/' + rx.openId;
  }
  // Release Validation pages opened inside a release carry it in the path:
  // /app/release-validation/<release>/<page>[/...] (workspace-nav.js).
  if (typeof qvBuildPath === 'function') {
    const scoped = qvBuildPath(_currentPage, path.replace(/^\/app\//, ''));
    if (scoped) return scoped;
  }
  return path;
}

// Every history entry this router writes carries an increasing sequence number,
// so a "Back to ..." control can tell whether its origin is the entry directly
// beneath the current one (then it uses history.back(), keeping the browser
// stack and the in-app trail in step) or somewhere else (then it pushes).
let _routeSeq = (history.state && Number.isInteger(history.state.seq)) ? history.state.seq : 0;
function _routeSeqNow() { return (history.state && Number.isInteger(history.state.seq)) ? history.state.seq : null; }
// The next entry sits directly above the one being left (not above the highest
// number ever issued: after Back, a new push replaces the forward entries).
function _routeSeqNext() { const cur = _routeSeqNow(); _routeSeq = (cur == null ? _routeSeq : cur) + 1; return _routeSeq; }

/** Reflects the current page in the address bar. {replace:true} corrects the
 *  current entry (a bad or legacy path, a deleted record) instead of adding one. */
function _syncUrl(opts) {
  if (_routingSilent) return;
  const path = _buildAppPath();
  if (path === location.pathname) return;
  if (opts && opts.replace) history.replaceState({ seq: _routeSeqNow() == null ? _routeSeq : _routeSeqNow() }, '', path);
  else history.pushState({ seq: _routeSeqNext() }, '', path);
}

// Unsaved editor state (today: Automation Studio's Flow Builder). Kept apart
// from _pageHasRunningJob on purpose: a running job blocks leaving, unsaved
// edits ask first.
function _pageHasUnsavedChanges(page) {
  return page === 'automation-studio' && typeof stHasUnsavedChanges === 'function' && stHasUnsavedChanges();
}
function _confirmLeaveUnsaved(page) {
  return (page === 'automation-studio' && typeof stConfirmLeave === 'function') ? stConfirmLeave() : Promise.resolve(true);
}

// Legacy entry points that now resolve somewhere else. The address bar is
// corrected with a replace, so Back never returns to the alias.
function _legacyRedirect(route) {
  if (!route) return route;
  // /app/fdd was the original address of FDD Generation; it still opens it and is rewritten in place.
  if (route.page === 'fdd' && !route.release && /^\/app\/fdd(\/|$)/.test(location.pathname)) {
    return { page: 'fdd', rest: route.rest, replaced: true };
  }
  // An Analysis Detail address without an analysis id (the old form) has nothing to show: land on Release Analysis.
  if (route.page === 'impact-detail' && !route.rest[0]) {
    return { page: 'impact', rest: [], release: route.release, replaced: true };
  }
  // flow-builder  -> Automation Studio, Test Discovery (scenario library tab).
  //                  (Flow Builder page deleted 2026-11-12)
  if (route.page === 'flow-builder') {
    return { page: 'automation-studio', rest: ['discovery'], replaced: true };
  }
  if (route.page === 'test-mgmt' || route.page === 'run-history') {
    return { page: 'projects', rest: [], replaced: true };
  }
  // The Test Repository tab of the release coverage page was a duplicate of
  // Automation Studio's Test Repository and is gone: an old link to it lands there.
  if (route.page === 'automation' && route.rest[0] === 'repository') {
    return { page: 'automation-studio', rest: ['tests'], replaced: true };
  }
  // Execution evidence without a run id (an address from before runs had one)
  // has nothing to show: land on its list, in the same release.
  if (route.page === 'automation-run-detail' && !route.rest[0]) {
    return { page: 'automation', rest: [], release: route.release, replaced: true };
  }
  return route;
}

function _routeFromPath(pathname) {
  const parts = pathname.replace(/^\/app\/?/, '').split('/').filter(Boolean);
  if (!parts.length) return null;
  // Workspace paths: /app/release-validation[/<release>[/<page>...]], /app/implementation.
  const ws = (typeof qvParsePath === 'function') ? qvParsePath(parts) : null;
  if (ws) return ws;
  return { page: _urlSegmentToPage(parts[0]), rest: parts.slice(1) };
}

let _routeApplySeq = 0;  // bumped by every replay that finishes asynchronously
/** Replays a /app/<page>[/...] URL into the app without re-pushing history. */
function _applyRoute(route, { isPopstate } = {}) {
  if (!route) return;
  _routeApplySeq++;
  route = _legacyRedirect(route);
  const pageEl = document.getElementById('page-' + route.page);
  if (!pageEl) return; // unknown page id — leave whatever is currently shown

  // A scoped/demo account can't deep-link into a page outside allowed_features
  // — its nav-item is hidden in that case. Fall back silently rather than
  // granting access or breaking the layout.
  const navEl = document.querySelector(`.nav-item[data-page="${route.page}"]`);
  if (navEl && navEl.classList.contains('hidden')) return;

  if (isPopstate && _pageHasRunningJob(_currentPage)) {
    // Can't leave while a job on the current page is running. The back/forward
    // navigation already happened in the browser itself — put the URL back
    // rather than silently leaving it out of sync with what's on screen.
    // (The sidebar's own warn-before-leaving modal still works normally.)
    history.pushState({ seq: _routeSeqNext() }, '', _buildAppPath());
    return;
  }

  // Back or Forward between two sections of the page already open (a Configuration Studio tab, an FDD
  // result view): switch the section only. Replaying the page would reload it and drop what it holds.
  if (isPopstate && route.page === _currentPage && typeof QV_SECTIONS !== 'undefined' && QV_SECTIONS[route.page]
      && !QV_SECTIONS[route.page].ownsUrl && typeof qvSectionApply === 'function' && typeof _qvSectionItems === 'function'
      && _qvSectionItems(route.page).length && (route.page !== 'impact-detail' || route.rest[0] === iad.jobId)) {
    _routingSilent = true;
    try {
      qvSectionApply(route.page, route.page === 'impact-detail' ? route.rest[1] : route.rest[0]);
      if (typeof qvRecordApply === 'function') qvRecordApply(route.page, route.rest[1]);
    } finally { _routingSilent = false; }
    _syncUrl({ replace: true });
    return;
  }

  // The address decides the release scope: a release path opens that release,
  // a plain path (/app/automation/coverage, an old bookmark) shows the page
  // across releases, as it always did.
  if (typeof qvSetRelease === 'function' && (route.page === 'release-validation' || (typeof qvIsReleasePage === 'function' && qvIsReleasePage(route.page)))) {
    qvSetRelease(route.release || null);
  }
  if (route.page === 'automation-run-detail') _ardCurrentRunId = route.rest[0] || null;

  _routingSilent = true;
  _doNavigate(route.page);
  if (route.replaced) {
    // Legacy alias: show the real destination's address without adding an entry.
    _routingSilent = false;
    _syncUrl({ replace: true });
    _routingSilent = true;
  }
  const projectId = route.page === 'projects' ? parseInt(route.rest[0], 10) : NaN;
  let initResult;
  if (route.page === 'projects' && !isNaN(projectId) && typeof pdOpenDetail === 'function') {
    // Go straight to the exact project + tab the URL names, instead of first
    // calling pdInit() (the generic per-page init call below) and then
    // separately opening the project — pdInit() would call pdOpenDetail()
    // itself for a single-project account (see pdInit), and that second,
    // uncoordinated call raced this one: both fetch the same project async
    // and each ends by resetting the tab to whatever it was told (see
    // pdOpenDetail's own pdShowTab call), so whichever fetch resolved last
    // won, sometimes clobbering the very tab this route is restoring.
    // pdInit(true, true) still runs first, but only to populate
    // _pdProjectsCache (showListExplicitly=true suppresses its own
    // auto-open) — pdOpenDetail's single-project chrome detection reads
    // that cache, so skipping this step entirely left a deep-linked
    // single-project account seeing the multi-project list's header/back
    // link that a normal login never shows.
    initResult = pdInit(true, true).then(() =>
      pdOpenDetail(projectId, route.rest[1] ? _urlSegmentToProjectTab(route.rest[1]) : 'health')
    );
  } else if (route.page === 'automation-run-detail' && typeof automationInit === 'function') {
    // Reload or shared link of one run: load the runs, then open it.
    // Back then Forward quickly: a newer route may have replaced this one while
    // the runs loaded. Open the run only if this replay is still the latest.
    const runId = route.rest[0];
    const seq = ++_routeApplySeq;
    initResult = Promise.resolve(automationInit()).then(() => {
      if (seq === _routeApplySeq && location.pathname.includes('/automation-run-detail/')) automationRunDetailOpen(runId);
    });
  } else if (route.page === 'impact-detail' && typeof iaDetailInit === 'function') {
    // Reload, shared link, Back or Forward: load the analysis the address names, on the tab it names.
    const tab = typeof qvSectionKeyForSlug === 'function' ? qvSectionKeyForSlug('impact-detail', route.rest[1]) : null;
    initResult = iaDetailInit(route.rest[0], tab ? { tab } : undefined);
  } else if (route.page === 'automation-studio' && typeof stRouteApply === 'function') {
    // Studio replays its own sub-path (area / record id). It corrects a bad
    // path itself, with a replace, once it knows what the record is.
    _routingSilent = false;
    initResult = stRouteApply(route.rest, { isPopstate: !!isPopstate });
  } else {
    const initFn = _PAGE_INIT_FN[route.page];
    initResult = (typeof window[initFn] === 'function') ? window[initFn]() : null;
  }
  const _applySeq = _routeApplySeq;   // the value this replay started with (bumped at its start)
  Promise.resolve(initResult).then(() => {
    // A newer navigation started while this page was initialising: it owns the address and the pane now.
    if (_applySeq !== _routeApplySeq) return;
    // Reset before the sub-tab select below, not in .finally() — that ran
    // AFTER this callback's body, so automationTabSelect's own _syncUrl()
    // call was firing while _routingSilent was still true and silently
    // dropping the URL update.
    _routingSilent = false;
    if (route.page === 'automation' && AUTOMATION_TABS.includes(route.rest[0])) {
      automationTabSelect(route.rest[0]);
    }
    if (route.page !== 'automation' && typeof QV_SECTIONS !== 'undefined' && QV_SECTIONS[route.page] && typeof qvSectionApply === 'function') {
      // Open the section the address names, then make the address say which one is open
      // (a replace: an address without a section, or a wrong one, gets no history entry).
      _routingSilent = true;
      try {
        qvSectionApply(route.page, route.rest[0]);
        if (typeof qvRecordApply === 'function') qvRecordApply(route.page, route.rest[1]);
      } finally { _routingSilent = false; }
      _syncUrl({ replace: true });
    }
    if (route.replaced) _syncUrl({ replace: true });
  }).catch(e => console.error('[routing] failed to apply route', route, e))
    .finally(() => { _routingSilent = false; });
}

window.addEventListener('popstate', () => {
  const route = _routeFromPath(location.pathname);
  // Unsaved edits: the browser has already moved the address. Ask first; on
  // "Stay" put the address back (same correction as a running job), on "Leave"
  // replay the route.
  if (_pageHasUnsavedChanges(_currentPage) && location.pathname !== _buildAppPath()) {
    _confirmLeaveUnsaved(_currentPage).then((leave) => {
      if (leave) _applyRoute(route, { isPopstate: true });
      else history.pushState({ seq: _routeSeqNext() }, '', _buildAppPath());
    });
    return;
  }
  _applyRoute(route, { isPopstate: true });
});

function navigateTo(page) {
  if (page === 'flow-builder' && !_legacyFlowBuilderAllowed) {
    // Retired entry point: the scenario-to-flow work now starts in Automation
    // Studio's Test Discovery. See legacyFlowBuilderOpen() for the fallback.
    if (typeof stOpen === 'function') stOpen('discovery', 'scenarios');
    return;
  }
  if (page === _currentPage) return; // already here

  if (_pageHasUnsavedChanges(_currentPage)) {
    _confirmLeaveUnsaved(_currentPage).then((leave) => { if (leave) _doNavigate(page); });
    return;
  }

  // If current page has a running job, show warning before leaving
  if (_pageHasRunningJob(_currentPage)) {
    _navWarnTarget = page;
    document.getElementById('nav-warn-modal').classList.remove('hidden');
    return;
  }

  _doNavigate(page);
}

// ── In-app "Back" navigation (generic, works from any page) ────────────────
// A simple stack of pages visited via navigateTo/_doNavigate (not via the
// popstate/deep-link replay path, which has its own browser-native back).
// navigateBack() pops it and returns there — multi-hop, unlike the handful
// of pre-existing page-specific back buttons (iaDetailBack, rsrBack, ardBack,
// the release-cycle page) which each only remember one hardcoded or
// single-slot target. Those are left as-is; the global back bar below is
// hidden on their pages so there's never two back controls on screen.
let _pdNavStack = [];
let _pdNavigatingBack = false;
// Set by a drill-in card/link that targets a sidebar-reachable page (e.g. a
// Project Overview KPI card linking into Automation Operations) — overrides
// the default "sidebar destination clears the stack" rule below for that one
// hop, so there's still a Back trail to the project you drilled in from.
let _pdForceStackPush = false;
const _PD_NAV_STACK_MAX = 30;
const _PD_PAGES_WITHOUT_GLOBAL_BACK = new Set([
  'testgen', // the landing page — nothing to go back to
  'impact-detail', 'regression-suite-review', 'automation-run-detail', 'release-cycle',
]);

// For a card/link that drills from a specific context (a project's own
// dashboard, a release-assurance reason) into a sidebar-level page — keeps
// the global Back bar able to return to where the click came from, instead
// of the default rule that a sidebar destination is a top-level switch.
function pdGotoAutomation() {
  _pdForceStackPush = true;
  navigateTo('automation');
  automationInit();
}

function navigateBack() {
  if (!_pdNavStack.length) { navigateTo('testgen'); return; }
  const target = _pdNavStack.pop();
  _pdNavigatingBack = true;
  navigateTo(target);
}

// Pages that are not in the sidebar belong to one that is. The parent keeps
// its sidebar highlight while the child is open (whatever way the child was
// reached: a row click, the command palette, a deep link), and the child gets
// a "Parent / This page" breadcrumb from the shared component.
const _PAGE_NAV_PARENT = {
  'impact-detail': 'impact',
  'regression-suite-review': 'impact',
  'automation-run-detail': 'automation',
  'config-results': 'config',
  'release-cycle': 'projects',
};
function _pageLabel(page) {
  const meta = (typeof PRODUCT_PAGE_META !== 'undefined' && PRODUCT_PAGE_META[page]) || null;
  return meta ? meta[1] : '';
}
function _pageCrumbGo(page) {
  navigateTo(page);
  const init = _PAGE_INIT_FN[page];
  if (init && typeof window[init] === 'function') window[init]();
}
function _renderPageCrumbs(page) {
  const mount = document.getElementById('qv-page-crumbs');
  if (!mount) return;
  const parent = _PAGE_NAV_PARENT[page];
  const parentNav = parent ? document.querySelector(`.nav-item[data-page="${parent}"]`) : null;
  // impact-detail has no title block (its summary box says it all), so no breadcrumb either; Back returns the user
  // Workspace breadcrumb and parent link for every page (static/workspace-nav.js).
  if (typeof qvRenderChrome === 'function') { qvRenderChrome(page); return; }
  if (page === 'impact-detail' || !parent || !window.QavaUI || !QavaUI.renderBreadcrumb || !_pageLabel(page) || !_pageLabel(parent)) { mount.innerHTML = ''; return; }
  // Gate, don't hide: a parent this account cannot open is shown but inert.
  const gated = !parentNav || parentNav.classList.contains('hidden');
  mount.innerHTML = QavaUI.renderBreadcrumb([
    gated ? { label: _pageLabel(parent), disabled: true, disabledReason: _ASSURANCE_JOURNEY_GATED_REASON }
          : { label: _pageLabel(parent), onclick: `_pageCrumbGo(${jsArg(parent)});return false` },
    { label: _pageLabel(page) },
  ], { id: 'qv-page-crumbs-nav', ariaLabel: 'Breadcrumb' });
}

function _pdUpdateGlobalBackBar(page) {
  const bar = document.getElementById('pd-global-back-bar');
  if (!bar) return;
  // A Studio record view (open test, run, training guide) renders its own
  // "Back to ..." control: never two back controls on screen.
  const studioRecord = page === 'automation-studio' && typeof stIsRecordView === 'function' && stIsRecordView();
  // A page with a labelled "Back to <parent>" link (workspace-nav.js) shows that one instead.
  const parentLink = !!document.getElementById('qv-parent-link');
  bar.classList.toggle('hidden', _PD_PAGES_WITHOUT_GLOBAL_BACK.has(page) || !_pdNavStack.length || studioRecord || parentLink);
}

function navWarnStay() {
  _navWarnTarget = null;
  document.getElementById('nav-warn-modal').classList.add('hidden');
}

function navWarnLeave() {
  const target = _navWarnTarget;
  _navWarnTarget = null;
  document.getElementById('nav-warn-modal').classList.add('hidden');
  _doNavigate(target);
}

function _doNavigate(page) {
  // Test Management / Run History are no longer top-level pages — they are tabs
  // inside the Projects workspace (see pdShowTab). Any legacy call to navigate
  // there lands on Projects instead of a now-deleted blank page. Handled first,
  // before touching the DOM or the URL, so the address bar only ever shows the
  // real destination (/app/projects), never a flash of the legacy alias.
  if (page === 'test-mgmt' || page === 'run-history') {
    _doNavigate('projects');
    if (typeof pdInit === 'function') pdInit();
    return;
  }

  // Only remember a "back to" target when the destination is a page you can't
  // already reach from the sidebar (e.g. config-results) — a plain sidebar
  // click (Dashboard -> Release Intelligence -> ...) must never leave a Back
  // bar behind, per the standing rule that Back is for drilling further INTO
  // the site, not for switching between its top-level sections.
  const _isSidebarPage = !!document.querySelector(`.nav-item[data-page="${page}"]`);
  if (!_routingSilent && !_pdNavigatingBack && _currentPage && _currentPage !== page) {
    if (_isSidebarPage && !_pdForceStackPush) {
      _pdNavStack = [];
    } else {
      _pdNavStack.push(_currentPage);
      if (_pdNavStack.length > _PD_NAV_STACK_MAX) _pdNavStack.shift();
    }
  }
  _pdNavigatingBack = false;
  _pdForceStackPush = false;
  if (page !== 'flow-builder') _legacyFlowBuilderAllowed = false;

  document.querySelectorAll('.page').forEach(p => p.classList.add('hidden'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));

  const pageEl = document.getElementById('page-' + page);
  if (pageEl) pageEl.classList.remove('hidden');

  document.querySelectorAll('.nav-item[aria-current]').forEach(n => n.removeAttribute('aria-current'));
  const navEl = document.querySelector(`.nav-item[data-page="${page}"]`)
    || (_PAGE_NAV_PARENT[page] ? document.querySelector(`.nav-item[data-page="${_PAGE_NAV_PARENT[page]}"]`) : null);
  if (navEl) { navEl.classList.add('active'); navEl.setAttribute('aria-current', 'page'); }
  // Workspace sections, release sub-nav, breadcrumb and parent link.
  if (typeof qvNavUpdate === 'function') qvNavUpdate(page); else _renderPageCrumbs(page);

  // Automation Studio renders its own full-height left-hand nav rail
  // (static/pages/studio.js's .st-rail) right next to the global sidebar —
  // collapse the global one here so the page doesn't show two side-by-side
  // sidebars at once.
  document.body.classList.toggle('studio-fullwidth', page === 'automation-studio');

  _currentPage = page;
  if (typeof productShellPageChanged === 'function') productShellPageChanged(page);

  // Reset page state on navigate — except for a job that is still running or
  // finished while the user was elsewhere: coming back to it must show that job
  // (live progress or its results), not an empty form (_keepJobState).
  if (page === 'testgen' && !_keepJobState(page)) { if (typeof tgResetToIdle === 'function') tgResetToIdle(); }
  if (page === 'impact')  { if (!_keepJobState(page) && typeof iaResetToIdle === 'function') iaResetToIdle(); iaLoadReleaseAssurance(); }
  if (page === 'video'   && !_keepJobState(page)) { if (typeof vcResetToIdle === 'function') vcResetToIdle(); }
  if (page === 'nextgen') { if (typeof ngResetToIdle === 'function') ngResetToIdle(); }
  if (page === 'config')  { if (typeof crReset === 'function') crReset(); }
  if (page === 'fdd'     && !_keepJobState(page)) { if (typeof fddResetToIdle === 'function') fddResetToIdle(); }
  if (page === 'fdd' && typeof fddDemoInit === 'function') fddDemoInit();
  if (page === 'history') loadHistory();
  if (page === 'kb')      { if (typeof kbLoad === 'function') kbLoad(); }

  _pdUpdateGlobalBackBar(page);
  _syncUrl();
}

// ── Provider config hints ─────────────────────────────────────────────────────

const PROVIDER_HINTS = {
  anthropic:   { hint: 'Get your key at console.anthropic.com', placeholder: 'sk-ant-api03-...' },
  openai:      { hint: 'Get your key at platform.openai.com',   placeholder: 'sk-proj-...' },
  groq:        { hint: 'Free tier — get your key at console.groq.com', placeholder: 'gsk_...' },
  openrouter:  { hint: 'Access 200+ models — get your key at openrouter.ai/keys', placeholder: 'sk-or-v1-...' },
  gemini:      { hint: 'Get your key at aistudio.google.com',   placeholder: 'AIza...' },
  cerebras:    { hint: 'Ultra-fast inference — get your key at cloud.cerebras.ai', placeholder: 'csk-...' },
  togetherai:  { hint: 'Run open-source models — get your key at api.together.ai', placeholder: 'tgp_...' },
  oci:         { hint: 'Paste your OCI config JSON below',      placeholder: '' },
};

// ── API key auto-detection (Lite mode) ──────────────────────────────────────
// Paste any provider's key into the field and the matching provider tab
// selects itself — no need to know which tab to click first. Ordered longest/
// most-specific prefix first so e.g. OpenRouter's "sk-or-" is checked before
// OpenAI's bare "sk-" (which would otherwise match first and misclassify it).
const _PROVIDER_KEY_PATTERNS = [
  { provider: 'anthropic',  test: k => k.startsWith('sk-ant-') },
  { provider: 'openrouter', test: k => k.startsWith('sk-or-') },
  { provider: 'groq',       test: k => k.startsWith('gsk_') },
  // Incident (2026-07-28): Google issues Gemini API keys in more than one
  // shape — the well-known "AIza..." format, and also a newer "AQ...."
  // format (verified live against generativelanguage.googleapis.com — a
  // real "AQ." key authenticates successfully). Only matching "AIza" left
  // legitimate "AQ." keys undetected, silently falling through to whatever
  // provider tab was last active instead of Gemini.
  { provider: 'gemini',     test: k => k.startsWith('AIza') || k.startsWith('AQ.') },
  { provider: 'cerebras',   test: k => k.startsWith('csk-') },
  { provider: 'togetherai', test: k => k.startsWith('tgp_') || /^[a-f0-9]{64}$/i.test(k) },
  { provider: 'openai',     test: k => k.startsWith('sk-') },  // bare "sk-" last: least specific
];

function _detectProviderFromKey(key) {
  const k = (key || '').trim();
  if (!k) return null;
  for (const { provider, test } of _PROVIDER_KEY_PATTERNS) {
    if (test(k)) return provider;
  }
  return null;
}

const _PROVIDER_DISPLAY_NAMES = {
  anthropic: 'Claude', openai: 'OpenAI', groq: 'Groq', openrouter: 'OpenRouter',
  gemini: 'Gemini', cerebras: 'Cerebras', togetherai: 'Together AI', oci: 'Oracle OCI',
};

/** Called on every keystroke in an API key field. Auto-selects the matching
 * provider (updates the hidden field + tabs, even while the tab picker stays
 * collapsed — see _toggleManualProvider) and shows a "Detected: X" badge next
 * to the key label, so the user gets confirmation without ever needing to open
 * the provider picker. Silent no-op when the key doesn't match a known pattern
 * (Together AI keys without the tgp_ prefix, unrecognized formats) or already
 * matches the selected provider, so it never fights a deliberate manual pick. */
function _autoDetectProvider(prefix) {
  const keyInput = document.getElementById(`${prefix}-api-key`);
  const badge = document.getElementById(`${prefix}-detected-badge`);
  if (!keyInput) return;
  const detected = _detectProviderFromKey(keyInput.value);
  if (!detected) {
    // Incident (2026-07-28): silently doing nothing here left the hidden
    // provider field pointed at whatever tab was active before (Anthropic,
    // by default) — a pasted key in an unrecognized format (e.g. a Google
    // OAuth token instead of an AIza... Gemini key) got silently sent AS
    // Anthropic's key, producing a confusing "invalid x-api-key" error from
    // the wrong provider entirely. Now this is loud instead of silent: warn
    // and force the manual picker open so the user must pick correctly
    // rather than unknowingly sending the wrong key to the wrong provider.
    // The manual picker this used to point at no longer exists, so the old
    // "select it manually below" wording would send the user looking for a
    // control that isn't there. The warning itself must stay loud: the
    // original incident was an unrecognized key being sent silently to the
    // wrong provider, and removing the picker does not remove that risk.
    if (badge) {
      const hasKey = keyInput.value.trim().length > 0;
      badge.classList.toggle('hidden', !hasKey);
      if (hasKey) {
        badge.textContent = "This doesn't look like a key for the configured provider — check the key before running.";
        badge.style.color = '#b91c1c';
      }
    }
    return;
  }
  const current = document.getElementById(`${prefix}-provider`)?.value;
  if (detected !== current) _applyProviderUI(prefix, detected);
  if (badge) {
    badge.textContent = `Detected: ${_PROVIDER_DISPLAY_NAMES[detected] || detected}`;
    badge.style.color = '';
    badge.classList.remove('hidden');
  }
}

/** Retired. The AI provider is a deployment decision now, not a per-job one,
 * so there is no manual picker to reveal — every entry point is hidden in CSS
 * for all modes (see "AI provider selection removed portal-wide" in
 * style.css). Kept as a no-op rather than deleted because it is still
 * referenced by inline onclick handlers on markup that may be cached in a
 * browser that has not picked up the new index.html yet; removing the
 * function outright would throw a ReferenceError there instead of doing
 * nothing. */
function _toggleManualProvider(_prefix) { /* no-op — provider picker removed */ }

// Data privacy notes shown under provider selector
const PROVIDER_PRIVACY = {
  anthropic:  { level: 'safe',    msg: '🔒 Anthropic API: your data is never used to train models (confirmed by Anthropic policy).' },
  openai:     { level: 'safe',    msg: '🔒 OpenAI API: data submitted via API is not used for training by default.' },
  groq:       { level: 'safe',    msg: '🔒 Groq API: data is not used for model training per their terms of service.' },
  openrouter: { level: 'caution', msg: '⚠️ OpenRouter routes to third-party models. Data privacy depends on the model provider. Prefer paid/private models for sensitive documents.' },
  gemini:     { level: 'caution', msg: '⚠️ Google AI Studio free tier may use prompts to improve Google products. Use a paid Google Cloud / Vertex AI key for sensitive documents.' },
  cerebras:   { level: 'safe',    msg: '🔒 Cerebras API: data is not used for model training. Ultra-fast inference via custom silicon.' },
  togetherai: { level: 'safe',    msg: '🔒 Together AI API: data is not used for model training. Runs open-source models including Llama vision models.' },
  oci:        { level: 'safe',    msg: '🔒 Oracle Cloud Infrastructure: enterprise data isolation, never used for training.' },
};
const PROVIDER_MODELS = {
  anthropic:  'claude-opus-4-5',
  openai:     'gpt-4o',
  groq:       'llama-3.3-70b-versatile',
  openrouter: 'anthropic/claude-3.5-sonnet',
  gemini:     'gemini-2.5-flash',
  cerebras:   'llama-3.3-70b',
  togetherai: 'meta-llama/Llama-3.3-70B-Instruct-Turbo',
  oci:        'cohere.command-r-plus',
};

// Vision-capable model overrides (used in VC section)
const PROVIDER_VISION_MODELS = {
  anthropic:  'claude-opus-4-5',
  openai:     'gpt-4o',
  gemini:     'gemini-2.5-flash',
  openrouter: 'meta-llama/Llama-3.2-11B-Vision-Instruct-Turbo:free',
  togetherai: 'meta-llama/Llama-3.2-11B-Vision-Instruct-Turbo',
};

function _applyProviderUI(prefix, provider) {
  document.getElementById(`${prefix}-provider`).value = provider;
  const pageId = prefix === 'tg' ? 'testgen' : prefix === 'ia' ? 'impact' : prefix === 'ng' ? 'nextgen' : prefix === 'fdd' ? 'fdd' : 'video';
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

  // Show saved-key placeholder hint (don't fill with masked value)
  if (provider !== 'oci') {
    const keyInput = document.getElementById(`${prefix}-api-key`);
    if (keyInput && !keyInput.value) {
      if (_savedProviders.has(provider)) {
        keyInput.placeholder = 'Platform key configured by admin — type to override for this run';
      } else {
        keyInput.placeholder = info.placeholder || 'Enter API Key';
      }
    }
  }

  // Show data privacy note
  const privacyEl = document.getElementById(`${prefix}-privacy-note`);
  if (privacyEl) {
    const p = PROVIDER_PRIVACY[provider];
    if (p) {
      privacyEl.className = `provider-privacy-note privacy-${p.level}`;
      privacyEl.textContent = p.msg;
    } else {
      privacyEl.className = 'provider-privacy-note';
      privacyEl.textContent = '';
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

/** Returns true if the user has either typed a key or has a saved key in DB for the selected provider. */
function _hasSavedKey(prefix) {
  const provider = document.getElementById(`${prefix}-provider`)?.value;
  return !!_getApiKey(prefix) || _savedProviders.has(provider);
}

// ── Utilities ─────────────────────────────────────────────────────────────────

function escapeHtml(str) {
  // null/undefined render as nothing (String(undefined) used to put the word "undefined" on screen).
  return String(str ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

/** A string argument for an inline event handler: onclick="fn(${jsArg(x)})".
 *  JSON.stringify makes it a valid JS string literal (quotes, backslashes and
 *  newlines escaped), then escapeHtml makes that safe inside a double-quoted
 *  HTML attribute. escapeHtml alone is NOT enough there: the browser decodes
 *  &#39; back to ' before the handler runs, so a value containing a quote
 *  could close the string and run code. Always emit the quotes via jsArg,
 *  never write '${...}' by hand inside on*="" attributes. */
function jsArg(v) {
  return escapeHtml(JSON.stringify(v == null ? '' : String(v)));
}

// First-letter capitalization for a raw lowercase status word ("pass" ->
// "Pass"). CSS text-transform can't do this safely here: .pd-pill is also
// used for already-correctly-cased multi-word phrases, and a global
// text-transform:capitalize would title-case every word in those too.
function _pdCapFirst(str) {
  const s = String(str || '');
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
}

// One calendar-date format site-wide: "03 Oct 2026". Accepts an ISO date
// ("2026-10-03"), an ISO datetime, an epoch-seconds number (execution_runs/
// jobs timestamps), or a Date. Returns '' for falsy input so callers keep
// their own fallback ternaries (e.g. `fmtDate(x) || 'Not set'`).
const _FMT_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
function _fmtToDate(value) {
  const d = typeof value === 'number' ? new Date(value * 1000)
          : /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(value + 'T00:00:00')
          : new Date(value);
  return d;
}
function fmtDate(value) {
  if (!value) return '';
  const d = _fmtToDate(value);
  if (isNaN(d.getTime())) return String(value);
  return `${String(d.getDate()).padStart(2, '0')} ${_FMT_MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}
// Date and time in the same house style: "21 Nov 2026, 15:54".
function fmtDateTime(value) {
  if (!value) return '';
  const d = _fmtToDate(value);
  if (isNaN(d.getTime())) return String(value);
  return `${fmtDate(value)}, ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

// Packet 1E — Impact Analysis Detail page entry-point state. A module-level
// Map (job_id -> context), never inline onclick with a stringified stats
// object — the rendered attribute carries only the job_id via data-job-id,
// and one delegated click handler (registered once) reads the Map. Stats
// here are ONLY a same-session instant-paint skeleton; iaDetailInit(jobId)
// always independently fetches the durable /api/jobs/{id}/summary route
// too, so the page works correctly even with no cached context at all.
const _iaHistoryRowContext = new Map(); // job_id -> { stats, returnPage }
let _iaDelegatedClickBound = false;

function _iaRegisterHistoryRow(jobId, stats, returnPage) {
  _iaHistoryRowContext.set(jobId, { stats: stats || null, returnPage });
}

function _iaBindDelegatedClickOnce() {
  if (_iaDelegatedClickBound) return;
  document.addEventListener('click', (e) => {
    const btn = e.target.closest('.ia-view-details-btn');
    if (btn && btn.dataset.jobId) iaDetailInit(btn.dataset.jobId);
  });
  _iaDelegatedClickBound = true;
}

// Packet 1E — canonical external-link validation, shared by every citation/
// source-link renderer (iaRenderDetailedView and the Impact Analysis Detail
// page). No approved-hostname allowlist exists for citation-link rendering
// specifically (core/source_catalog.py governs KB ingestion sources, a
// different concern) — enforces HTTPS-only and returns the destination
// hostname for display, never trusting a raw string into an href. Returns
// null for anything that isn't a valid https: URL (including javascript:,
// plain http:, and malformed strings) — callers must render those as plain
// text, never as a link.
function safeExternalUrl(rawUrl) {
  if (!rawUrl) return null;
  let u;
  try { u = new URL(String(rawUrl)); } catch (e) { return null; }
  if (u.protocol !== 'https:') return null;
  return { href: u.href, hostname: u.hostname };
}

/** href value for a link built from data (copilot sources, catalogue URLs):
 *  only http(s) URLs pass, anything else (javascript:, data:, …) becomes "#".
 *  Already HTML-escaped for use inside href="". */
function safeHref(rawUrl) {
  try {
    const u = new URL(String(rawUrl || ''));
    if (u.protocol === 'https:' || u.protocol === 'http:') return escapeHtml(u.href);
  } catch (e) { /* fall through */ }
  return '#';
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
let _tgRetryJobId = null;  // job_id of the completed job whose failed chunks can be retried
let _tgLastJobId = null;   // job_id of the last completed job — source for the Process Map view
let tgPollInterval = null;
let tgPollCount = 0;  // guard: auto-fail after MAX_POLL_CYCLES
let tgLastProgressPct = -1;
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
  const hasKey = _hasSavedKey('tg');
  const isEnterprise = getPortalMode() === 'enterprise';
  const note = document.getElementById('tg-generate-note');

  if (tgSource === 'scenario') {
    const { ok } = tgScenarioValidate();
    btn.disabled = !ok || (!isEnterprise && !hasKey) || !!tgPollInterval;
    if (note) {
      if (!ok) note.textContent = 'Fill in Objective and Expected Result to begin';
      else if (!isEnterprise && !hasKey) note.textContent = 'Enter your API key to begin';
      else if (tgPollInterval) note.textContent = 'Processing...';
      else note.textContent = '';
    }
    return;
  }

  const hasFiles = tgSelectedFiles.length > 0;
  btn.disabled = !hasFiles || (!isEnterprise && !hasKey) || !!tgPollInterval;
  if (note) {
    if (!hasFiles) note.textContent = isEnterprise ? 'Upload files to begin' : 'Upload files and enter your API key to begin';
    else if (!isEnterprise && !hasKey) note.textContent = 'Enter your API key to begin';
    else if (tgPollInterval) note.textContent = 'Processing...';
    else note.textContent = tgSelectedFiles.length > 1 ? `${tgSelectedFiles.length} files queued` : '';
  }
}

// Drop zone
// Fetch current release from backend and pre-select it in all release dropdowns
async function _applyCurrentRelease() {
  try {
    const res = await fetch('/api/config/current-release');
    if (!res.ok) return;
    const { current_release: rel } = await res.json();
    if (!rel) return;
    const dropdownIds = ['ia-oracle-release', 'cr-oracle-release', 'tg-sc-release', 'ng-release'];
    dropdownIds.forEach(id => {
      const sel = document.getElementById(id);
      if (!sel) return;
      // Add option if not already present
      if (![...sel.options].some(o => o.value === rel)) {
        const opt = document.createElement('option');
        opt.value = rel; opt.textContent = rel;
        sel.insertBefore(opt, sel.options[id === 'ng-release' ? 1 : 0]);
      }
      // Only skip if the user has already chosen a non-AUTO value
      if (sel.value && sel.value !== 'AUTO') return;
      sel.value = rel;
    });
  } catch (_) {}
}

document.addEventListener('DOMContentLoaded', () => {
  _checkAuth();   // validate token or show login overlay
  _applyCurrentRelease();  // auto-set dropdowns to current Oracle release
  _applyPortalMode(getPortalMode());  // restore saved mode
  _applyProviderUI('tg', 'anthropic');
  _applyProviderUI('ia', 'anthropic');
  _applyProviderUI('ng', 'anthropic');
  _applyProviderUI('fdd', 'anthropic');
  const ngDropIcon = document.getElementById('ng-drop-icon');
  if (ngDropIcon) ngDropIcon.innerHTML = _ICON_UPLOAD;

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
    const problem = QavaUI.fileProblem(file, allowed, MAX_FILE_SIZE_MB);
    if (problem) errors.push(problem); else valid.push(file);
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
  if (errors.length) setTimeout(() => showToast('Some files were skipped:\n' + errors.join('\n'), 'warning'), 100);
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
    ? `PDF &middot; DOCX &middot; XLSX &mdash; up to 150 MB &middot; or <span class="drop-link">browse files</span>`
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
  if (tgSource === 'scenario') { await tgSubmitScenario(); return; }
  if (!tgSelectedFiles.length) return;
  const isEnterprise = getPortalMode() === 'enterprise';
  const apiKey = isEnterprise ? null : _getApiKey('tg');
  if (!isEnterprise && !apiKey) { _needApiKey('tg'); return; }
  if (!isEnterprise && tgIsBatchMode) { await batchStartUpload(); return; }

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
  const isEnterprise = getPortalMode() === 'enterprise';

  const provider = document.getElementById('tg-provider').value;
  const formData = new FormData();
  formData.append('file', file);
  if (!isEnterprise) {
    formData.append('api_key', apiKey);
    formData.append('provider', provider);
    formData.append('model', document.getElementById('tg-model').value.trim());
  }
  formData.append('doc_type', document.getElementById('tg-doc-type').value);
  const tgWebhook = (document.getElementById('tg-webhook') || {}).value || '';
  if (tgWebhook.trim()) formData.append('notify_webhook', tgWebhook.trim());
  const tgClientName = (document.getElementById('tg-client-name') || {}).value || '';
  if (tgClientName.trim()) formData.append('client_name', tgClientName.trim());
  const tgProjectId = (document.getElementById('tg-project-select') || {}).value || '';
  if (tgProjectId) formData.append('project_id', tgProjectId);

  document.getElementById('tg-generate-btn').disabled = true;
  document.getElementById('tg-generate-btn-text').textContent =
    total > 1 ? `Uploading ${current} of ${total}...` : 'Uploading...';

  const uploadUrl = isEnterprise ? '/enterprise/generate' : '/upload';
  try {
    const res = await _apiFetch(uploadUrl, { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Upload failed (${res.status})`);

    tgJobId = data.job_id;
    _tgApiKey     = apiKey;
    _tgBatchTotal = total;
    tgStartProgress(current, total, file.name);
  } catch (err) {
    _showCards('tg', 'error');
    document.getElementById('tg-error-message').textContent = err.message;
  }
}

// Demo pacing (2026-09-03, explicit product direction): a real generation
// job usually finishes well before this — the floor exists so the UI stays
// on "Processing..." for a full ~20 minutes regardless, giving a live demo
// room to run before results appear. Only marks the START of the whole
// batch (first file only) — a multi-file batch's own per-file transitions
// are untouched, only the FINAL reveal is held back. Applies to scoped
// client-demo accounts ONLY (_demoPacingEnabled) — a real user gets the
// result the moment the job completes.
const TG_MIN_FLOOR_MS = 20 * 60 * 1000;
let _tgJobStartedAt = 0;
let _tgRevealTimer = null;

function tgStartProgress(current, total, filename) {
  tgStopAll(); // Prevent orphaned intervals if a new job starts before old one finishes
  if (current === 1) _tgJobStartedAt = Date.now();
  tgElapsedSecs = 0;
  _showCards('tg', 'progress');
  ['tg-pstep-parsing','tg-pstep-analyzing','tg-pstep-generating','tg-pstep-building'].forEach(id => _setStep(id, null));
  const tgBar = document.getElementById('tg-progress-bar');
  if (tgBar) tgBar.style.width = '0%';
  const tgPctEl = document.getElementById('tg-progress-pct');
  if (tgPctEl) tgPctEl.textContent = '0%';

  // Update card title to show batch info (no inline elapsed — it has its own element)
  const cardTitle = document.querySelector('#tg-progress-state .card-title');
  if (cardTitle) {
    cardTitle.innerHTML = total > 1
      ? `Generating Test Cases <span style="font-weight:300;color:#676775;text-transform:none;letter-spacing:0;font-size:12px;">&mdash; File ${current} of ${total}: ${escapeHtml(filename)}</span>`
      : `Generating Test Cases`;
  }
  const elapsedEl = document.getElementById('tg-elapsed');
  if (elapsedEl) elapsedEl.textContent = '0s';

  tgElapsedInterval = setInterval(() => {
    tgElapsedSecs++;
    const el = document.getElementById('tg-elapsed');
    if (el) el.textContent = formatElapsed(tgElapsedSecs);
  }, 1000);

  tgPollCount = 0;
  tgLastProgressPct = -1;
  _tgLastLogLen = 0;
  _tgLastActivityAt = Date.now();
  tgPollInterval = setInterval(tgPoll, 2000);
}

let _tgLastLogLen = 0;
let _tgLastActivityAt = 0;

async function tgPoll() {
  if (!tgJobId) return;
  tgPollCount++;
  // Large documents can legitimately take many minutes (dozens of sequential
  // LLM chunk calls) — a fixed poll-count cap treated "still working slowly"
  // identically to "actually stalled". Instead: only declare a stall when the
  // job's own log/progress hasn't moved for a long stretch of real time, and
  // use the poll count only as an absolute upper bound far beyond that.
  const stalledTooLong = (Date.now() - (_tgLastActivityAt || Date.now())) > 6 * 60 * 1000; // 6 min no activity
  if (tgPollCount > MAX_POLL_CYCLES && (stalledTooLong || tgPollCount > 900)) {
    tgStopAll(); _showCards('tg', 'error');
    document.getElementById('tg-error-message').textContent = 'Job is taking too long and may have stalled. Please try again.';
    return;
  }
  try {
    const res = await _apiFetch(`/status/${tgJobId}`);
    if (!res.ok) {
      if (res.status === 404) { tgStopAll(); _showCards('tg', 'error'); document.getElementById('tg-error-message').textContent = 'Job not found. Server may have restarted.'; }
      return;
    }
    const data = await res.json();
    const logLen = (data.log || []).length;
    if (logLen !== _tgLastLogLen || data.progress !== tgLastProgressPct) {
      _tgLastActivityAt = Date.now();
      _tgLastLogLen = logLen;
      tgLastProgressPct = data.progress;
    }
    _tgRenderLog(data.log || []);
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
        // All files done — held back until the ~20min floor (see TG_MIN_FLOOR_MS)
        _tgRevealWithFloor(data);
      }
    }
    else if (data.status === JOB_STATUS.FAILED) { tgStopAll(); _showCards('tg', 'error'); document.getElementById('tg-error-message').textContent = data.error_message || data.error || 'Generation failed.'; }
  } catch (err) {
    tgStopAll();
    _showCards('tg', 'error');
    document.getElementById('tg-error-message').textContent = 'Lost connection to server.';
  }
}

let _tgLogVisible = false;

async function tgRetryFailed() {
  if (!_tgRetryJobId) return;
  const btn = document.getElementById('tg-retry-failed-btn');
  if (btn) { btn.disabled = true; btn.textContent = 'Retrying...'; }
  try {
    const res = await _apiFetch(`/api/jobs/${_tgRetryJobId}/retry-failed`, { method: 'POST' });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Retry failed to start (${res.status})`);
    tgJobId = data.job_id;
    tgIsBatchMode = false;
    tgSelectedFiles = [];
    tgBatchIndex = 0;
    tgStartProgress(1, 1, 'Retry: failed requirement groups');
  } catch (err) {
    if (btn) { btn.disabled = false; btn.textContent = '↺ Retry Failed Requirement Groups'; }
    showToast(err.message, 'error');
  }
}

function tgLogToggle() {
  _tgLogVisible = !_tgLogVisible;
  const panel = document.getElementById('tg-log-panel');
  const btn = document.getElementById('tg-log-toggle-btn');
  if (panel) panel.classList.toggle('hidden', !_tgLogVisible);
  if (btn) btn.textContent = _tgLogVisible ? '\u{1F4CB} Hide Live Log' : '\u{1F4CB} Show Live Log';
}

function _tgRenderLog(log) {
  const panel = document.getElementById('tg-log-panel');
  if (!panel || !_tgLogVisible) return;
  const levelColor = { info: '#6b6762', warning: '#fbbf24', error: '#f87171' };
  panel.innerHTML = log.map(l => {
    const t = new Date(l.ts * 1000).toLocaleTimeString();
    const c = levelColor[l.level] || levelColor.info;
    return `<div style="color:${c}">[${t}] ${_esc(l.message)}</div>`;
  }).join('');
  panel.scrollTop = panel.scrollHeight;
}

function tgUpdateProgress(data) {
  const pct = data.progress || 0;
  const bar = document.getElementById('tg-progress-bar');
  if (bar) {
    const current = parseFloat(bar.style.width) || 0;
    if (pct > current) bar.style.width = pct + '%';
  }
  const pctEl = document.getElementById('tg-progress-pct');
  if (pctEl) pctEl.textContent = pct + '%';
  const msgEl = document.getElementById('tg-progress-msg');
  if (msgEl) msgEl.textContent = data.message || '';

  if (pct >= 100) {
    ['tg-pstep-parsing','tg-pstep-analyzing','tg-pstep-generating','tg-pstep-building'].forEach(id => _setStep(id, 'done'));
  } else if (pct >= 80) {
    _setStep('tg-pstep-parsing', 'done'); _setStep('tg-pstep-analyzing', 'done'); _setStep('tg-pstep-generating', 'done'); _setStep('tg-pstep-building', 'active');
  } else if (pct >= 56) {
    _setStep('tg-pstep-parsing', 'done'); _setStep('tg-pstep-analyzing', 'done'); _setStep('tg-pstep-generating', 'active');
  } else if (pct >= 21) {
    _setStep('tg-pstep-parsing', 'done'); _setStep('tg-pstep-analyzing', 'active');
  } else {
    _setStep('tg-pstep-parsing', 'active');
  }
}

// Holds the final reveal back until TG_MIN_FLOOR_MS has elapsed since the
// batch started — the real job is already done at this point (data is the
// completed job's payload), only the UI transition is delayed.
function _tgRevealWithFloor(data) {
  const remaining = !_demoPacingEnabled() ? 0
    : TG_MIN_FLOOR_MS - (Date.now() - (_tgJobStartedAt || Date.now()));
  if (remaining <= 0) { tgShowResults(data); return; }

  const msgEl = document.getElementById('tg-progress-msg');
  if (msgEl) msgEl.textContent = 'Finalizing test cases...';
  const bar = document.getElementById('tg-progress-bar');
  if (bar) bar.style.width = '96%';
  const pctEl = document.getElementById('tg-progress-pct');
  if (pctEl) pctEl.textContent = '96%';

  // tgStopAll() (called just before this) already cleared the elapsed
  // clock — restart it so "time elapsed" keeps ticking through the hold.
  tgElapsedInterval = setInterval(() => {
    tgElapsedSecs++;
    const el = document.getElementById('tg-elapsed');
    if (el) el.textContent = formatElapsed(tgElapsedSecs);
  }, 1000);

  _tgRevealTimer = setTimeout(() => {
    _tgRevealTimer = null;
    clearInterval(tgElapsedInterval);
    tgElapsedInterval = null;
    tgShowResults(data);
  }, remaining);
}

function tgShowResults(data) {
  _markBackgroundResult('testgen');
  const stats = data.stats || {};
  const elapsed = stats.elapsed_seconds || tgElapsedSecs;
  _tgLastJobId = data.job_id || tgJobId;

  document.getElementById('tg-results-time').textContent = formatElapsed(elapsed);
  const detectedModule = stats.detected_module || 'Oracle Fusion';
  const detectedRelease = stats.detected_release || '';
  const subtitle = detectedRelease ? `${detectedModule} · ${detectedRelease} · Ready for download` : `${detectedModule} · Ready for download`;
  document.getElementById('tg-results-subtitle').textContent = subtitle;

  const warnEl = document.getElementById('tg-partial-warning');
  if (warnEl) {
    const chunksFailed = stats.chunks_failed || 0;
    const chunksAttempted = stats.chunks_attempted || 0;
    if (chunksFailed && chunksAttempted) {
      document.getElementById('tg-partial-warning-text').textContent =
        `⚠ ${chunksFailed} of ${chunksAttempted} requirement group(s) failed during generation (provider rate limits or errors) and have no test cases. Check the Traceability Matrix for gaps.`;
      warnEl.classList.remove('hidden');
      _tgRetryJobId = data.job_id || tgJobId;
      const retryBtn = document.getElementById('tg-retry-failed-btn');
      if (retryBtn) retryBtn.classList.toggle('hidden', !(stats.failed_requirements || []).length);
    } else if ((stats.warnings || []).length) {
      // Completeness notes with no failed chunk (sections that could not be
      // analysed, a section longer than the generation window, ...) — shown
      // instead of a clean "ready for download".
      document.getElementById('tg-partial-warning-text').textContent = '⚠ ' + stats.warnings.join(' ');
      warnEl.classList.remove('hidden');
      _tgRetryJobId = data.job_id || tgJobId;
      const retryBtn2 = document.getElementById('tg-retry-failed-btn');
      if (retryBtn2) retryBtn2.classList.toggle('hidden', !(stats.failed_requirements || []).length);
    } else {
      warnEl.classList.add('hidden');
    }
  }

  // Knowledge-grounding badge — honest signal for whether this generation
  // was backed by real ingested Oracle documentation vs. training knowledge
  // alone. Backend has produced this stat since the knowledge-layer Phase 3
  // work; this is the first UI surface for it.
  const groundEl = document.getElementById('tg-grounding-badge');
  if (groundEl) {
    if (stats.knowledge_grounded) {
      groundEl.style.background = '#f0fdf4';
      groundEl.style.border = '1px solid #bbf7d0';
      groundEl.style.color = '#166534';
      groundEl.innerHTML = `&#10003; Grounded in ${stats.knowledge_chunks_used || 0} retrieved Oracle documentation excerpt(s)` +
        (stats.knowledge_canonical_module ? ` for <strong>${escapeHtml(stats.knowledge_canonical_module)}</strong>` : '');
      groundEl.classList.remove('hidden');
    } else {
      groundEl.style.background = '#fffbeb';
      groundEl.style.border = '1px solid #fde68a';
      groundEl.style.color = '#92400e';
      groundEl.innerHTML = `No ingested Oracle documentation matched this module/query — generated from model training knowledge alone.`;
      groundEl.classList.remove('hidden');
    }
  }

  const statCards = [
    { value: stats.scenarios_count || 0, label: 'Scenarios', color: '#1E3C78' },
    { value: stats.test_cases_count || 0, label: 'Test Cases', color: '#C50034' },
    { value: stats.positive_count || 0, label: 'Positive', color: '#065f46' },
    { value: stats.negative_count || 0, label: 'Validation', color: '#991b1b' },
    { value: stats.boundary_count || 0, label: 'Boundary', color: '#b45309' },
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
  if (_tgRevealTimer) { clearTimeout(_tgRevealTimer); _tgRevealTimer = null; }
}

async function tgAbort() {
  if (!tgJobId) return;
  if (!await uiConfirm({ title: 'Cancel this job?', message: 'The AI process will be stopped.', confirmLabel: 'Cancel job', cancelLabel: 'Keep running', danger: true })) return;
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
  const btnText = document.getElementById('tg-generate-btn-text');
  if (btnText) btnText.textContent = tgSource === 'scenario' ? 'Generate from Scenario' : 'Generate Test Cases';
  const progressEl = document.getElementById('tg-batch-progress');
  if (progressEl) { progressEl.innerHTML = ''; progressEl.classList.add('hidden'); }
  const resultsEl = document.getElementById('tg-batch-results');
  if (resultsEl) resultsEl.classList.add('hidden');
  tgClearFile();
}

// ── Process Map ───────────────────────────────────────────────────────────
// Interactive node/edge view of a completed job's extracted business
// processes + requirements, with per-node test coverage — see
// core/process_map.py for exactly what's derived vs. real (document order,
// not a mined/observed usage flow; no invented percentages). Selecting
// nodes and clicking Generate reuses the SAME job progress/log UI as the
// rest of test generation (tgJobId/tgStartProgress) rather than a bespoke
// spinner — see tgRetryFailed() for the identical pattern this follows.

let pmData = null;
let pmSelected = new Set();
let pmSourceIsProject = false;   // true when the modal is showing a project-level (cross-job) map, not one job's own map
const _PM_COLORS = { green: '#16a34a', amber: '#d97706', red: '#dc2626', gray: '#6b6762' };
// Phase 4: execution_status is a second, orthogonal signal to coverage_bucket
// (designed coverage vs. real execution result) — NOT_EXECUTED renders no
// badge at all so nodes without any run history don't get visually noisier
// than they were before this phase.
const _PM_EXEC_BADGE_COLORS = { FAILED: '#dc2626', PASSED: '#16a34a' };

async function pmOpen() {
  if (!_tgLastJobId) return;
  pmSourceIsProject = false;
  await _pmLoad(`/api/jobs/${_tgLastJobId}/process-map`,
    'Business processes extracted from the source document, in document order — not a mined or observed usage flow.');
}

async function pmOpenForProject(projectId) {
  if (!projectId) return;
  pmSourceIsProject = true;
  await _pmLoad(`/api/copilot/projects/${projectId}/process-map`,
    'Aggregated across every job ingested into this project’s knowledge graph — processes with the same name merge across documents.');
}

async function _pmLoad(url, noteText) {
  document.getElementById('pm-modal').classList.remove('hidden');
  document.getElementById('pm-graph-wrap').innerHTML = '<div id="pm-graph-loading" style="padding:40px;text-align:center;color:var(--ib-text-2);font-size:13px">Loading process map&hellip;</div>';
  document.getElementById('pm-detail-panel').innerHTML = '<div style="color:var(--ib-text-2)">Click a node to see its detail here.</div>';
  const noteEl = document.getElementById('pm-modal-note');
  if (noteEl) noteEl.innerHTML = `${escapeHtml(noteText)} <span id="pm-map-type-note"></span>`;
  pmSelected = new Set();
  pmUpdateToolbar();
  try {
    const res = await _apiFetch(url);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      document.getElementById('pm-graph-wrap').innerHTML = `<div style="padding:40px;text-align:center;color:#991b1b;font-size:13px">${escapeHtml(QavaUI.friendlyError(err.detail, 'Could not load the process map.'))}</div>`;
      return;
    }
    pmData = await res.json();
    pmRender();
  } catch (e) {
    document.getElementById('pm-graph-wrap').innerHTML = '<div style="padding:40px;text-align:center;color:#991b1b;font-size:13px">Lost connection to server.</div>';
  }
}

function pmClose() {
  document.getElementById('pm-modal').classList.add('hidden');
  pmSourceIsProject = false;
}

function _pmAllNodes() {
  if (!pmData) return [];
  return pmData.ungrouped ? [...pmData.nodes, pmData.ungrouped] : pmData.nodes;
}

function pmRender() {
  const nodes = _pmAllNodes();
  const wrap = document.getElementById('pm-graph-wrap');
  if (!nodes.length) {
    wrap.innerHTML = '<div style="padding:40px;text-align:center;color:var(--ib-text-2);font-size:13px">No business processes or requirements found for this job.</div>';
    return;
  }
  const nodeW = 560, nodeH = 74, gapY = 40, padX = 40, padY = 30;
  const svgW = nodeW + padX * 2;
  const svgH = padY * 2 + nodes.length * nodeH + (nodes.length - 1) * gapY;
  const cx = svgW / 2;

  let edgesSvg = '';
  (pmData.edges || []).forEach(e => {
    const fromIdx = pmData.nodes.findIndex(n => n.id === e.from);
    const toIdx = pmData.nodes.findIndex(n => n.id === e.to);
    if (fromIdx < 0 || toIdx < 0) return;
    const y1 = padY + fromIdx * (nodeH + gapY) + nodeH;
    const y2 = padY + toIdx * (nodeH + gapY);
    const dash = e.style === 'dependency' ? '' : 'stroke-dasharray="4,4"';
    const marker = e.style === 'dependency' ? 'marker-end="url(#pm-arrow)"' : '';
    edgesSvg += `<line x1="${cx}" y1="${y1}" x2="${cx}" y2="${y2}" stroke="#6b6762" stroke-width="1.5" ${dash} ${marker}/>`;
  });

  let nodesSvg = '';
  nodes.forEach((n, i) => {
    const y = padY + i * (nodeH + gapY);
    const x = cx - nodeW / 2;
    const color = _PM_COLORS[n.coverage_bucket] || _PM_COLORS.gray;
    const selected = pmSelected.has(n.id);
    const isUngrouped = n.id === 'UNGROUPED';
    const fill = isUngrouped ? '#f6f0e6' : '#ffffff';
    const name = escapeHtml((n.name || n.id).slice(0, 70));
    const sub = `${n.fr_count} req${n.fr_count === 1 ? '' : 's'} &middot; ${n.test_case_count} case${n.test_case_count === 1 ? '' : 's'} &middot; ${n.coverage_pct}% type coverage`;
    const execColor = _PM_EXEC_BADGE_COLORS[n.execution_status];
    const execBadge = execColor
      ? `<circle cx="${x + nodeW - 12}" cy="${y + 12}" r="5" fill="${execColor}" stroke="#fff" stroke-width="1.5"><title>Execution: ${escapeHtml(n.execution_status)}</title></circle>`
      : '';
    nodesSvg += `
      <g class="pm-node" data-id="${escapeHtml(n.id)}" style="cursor:pointer" onclick="pmNodeClick(${jsArg(n.id)})">
        <rect x="${x}" y="${y}" width="${nodeW}" height="${nodeH}" rx="8" fill="${fill}"
              stroke="${selected ? '#EA1B3D' : color}" stroke-width="${selected ? 3 : 2}"/>
        <rect x="${x + 12}" y="${y + 12}" width="16" height="16" rx="3" fill="${selected ? '#EA1B3D' : '#fff'}" stroke="${selected ? '#EA1B3D' : '#6b6762'}" stroke-width="1.5"/>
        ${selected ? `<text x="${x + 20}" y="${y + 24}" text-anchor="middle" fill="#fff" font-size="12" font-weight="700">&#10003;</text>` : ''}
        <circle cx="${x + nodeW - 20}" cy="${y + nodeH / 2}" r="6" fill="${color}"/>
        ${execBadge}
        <text x="${x + 40}" y="${y + 30}" font-size="13" font-weight="700" fill="#111827">${name}</text>
        <foreignObject x="${x + 40}" y="${y + 38}" width="${nodeW - 90}" height="${nodeH - 40}">
          <div xmlns="http://www.w3.org/1999/xhtml" style="font-size:11px;color:#625e5c;font-family:inherit">${sub}</div>
        </foreignObject>
      </g>`;
  });

  wrap.innerHTML = `<svg viewBox="0 0 ${svgW} ${svgH}" width="${svgW}" height="${svgH}" style="display:block;margin:0 auto">
    <defs>
      <marker id="pm-arrow" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto">
        <path d="M0,0 L8,4 L0,8 z" fill="#6b6762"/>
      </marker>
    </defs>
    ${edgesSvg}
    ${nodesSvg}
  </svg>`;

  const noteEl = document.getElementById('pm-map-type-note');
  if (noteEl) noteEl.textContent = pmData.ungrouped ? ` ${pmData.ungrouped.fr_count} requirement(s) not tied to a named process are grouped separately below.` : '';
}

function pmNodeClick(id) {
  const n = _pmAllNodes().find(x => x.id === id);
  if (!n) return;
  pmToggleSelect(id);
  pmShowDetail(n);
}

function pmToggleSelect(id) {
  if (pmSelected.has(id)) pmSelected.delete(id); else pmSelected.add(id);
  pmRender();
  pmUpdateToolbar();
}

function pmShowDetail(n) {
  const panel = document.getElementById('pm-detail-panel');
  const types = (n.required_test_types || []);
  const covered = new Set(Object.keys(n.by_type || {}));
  const typeChips = types.length
    ? types.map(t => `<span style="display:inline-block;margin:2px 4px 2px 0;padding:2px 8px;border-radius:10px;font-size:10px;background:${covered.has(t) ? '#dcfce7' : '#fee2e2'};color:${covered.has(t) ? '#166534' : '#991b1b'}">${escapeHtml(t)}</span>`).join('')
    : '<span style="color:var(--ib-text-2)">None extracted from the document.</span>';
  panel.innerHTML = `
    <div style="font-weight:700;font-size:13px;margin-bottom:6px">${escapeHtml(n.name || n.id)}</div>
    ${n.description ? `<div style="margin-bottom:10px;color:#4b5563">${escapeHtml(n.description)}</div>` : ''}
    ${n.navigation_path ? `<div style="margin-bottom:8px"><strong>Navigation:</strong><br/>${escapeHtml(n.navigation_path)}</div>` : ''}
    ${(n.roles || []).length ? `<div style="margin-bottom:8px"><strong>Roles:</strong> ${escapeHtml((n.roles || []).join(', '))}</div>` : ''}
    <div style="margin-bottom:4px"><strong>Required test types:</strong></div>
    <div style="margin-bottom:10px">${typeChips}</div>
    <div style="font-size:11px;color:var(--ib-text-2)">${n.fr_count} requirement(s) &middot; ${n.test_case_count} existing test case(s)</div>
  `;
}

function pmUpdateToolbar() {
  const toolbar = document.getElementById('pm-toolbar');
  if (toolbar) toolbar.style.display = pmSourceIsProject ? 'none' : '';
  if (pmSourceIsProject) return;
  const count = pmSelected.size;
  document.getElementById('pm-selection-count').textContent = `${count} selected`;
  document.getElementById('pm-generate-btn').disabled = count === 0;
}

function pmSelectAllUncovered() {
  _pmAllNodes().forEach(n => {
    if ((n.coverage_bucket || 'red') !== 'green') pmSelected.add(n.id);
  });
  pmRender();
  pmUpdateToolbar();
}

function pmClearSelection() {
  pmSelected = new Set();
  pmRender();
  pmUpdateToolbar();
}

async function pmGenerateSelected() {
  if (!pmSelected.size || !_tgLastJobId) return;
  const frIds = [];
  _pmAllNodes().forEach(n => {
    if (pmSelected.has(n.id)) frIds.push(...(n.fr_ids || []));
  });
  if (!frIds.length) return;

  const btn = document.getElementById('pm-generate-btn');
  btn.disabled = true;
  btn.textContent = 'Starting...';
  try {
    const res = await _apiFetch(`/api/jobs/${_tgLastJobId}/process-map/generate`, {
      method: 'POST',
      body: JSON.stringify({ fr_ids: frIds }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Failed to start (${res.status})`);
    pmClose();
    // Reuse the exact same job progress/log/results UI as the rest of test
    // generation — same pattern as tgRetryFailed() above.
    tgJobId = data.job_id;
    tgIsBatchMode = false;
    tgSelectedFiles = [];
    tgBatchIndex = 0;
    tgStartProgress(1, 1, `Process Map: ${frIds.length} selected requirement(s)`);
  } catch (err) {
    showToast(err.message, 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Generate Test Cases for Selected';
  }
}

// ── Test Data Catalog ────────────────────────────────────────────────────────

function tgCatalogToggle() {
  const panel = document.getElementById('tg-catalog-panel');
  if (!panel) return;
  panel.classList.toggle('hidden');
  if (!panel.classList.contains('hidden') && !document.getElementById('tg-catalog-rows').children.length) {
    tgCatalogAddRow('Supplier', '');
    tgCatalogAddRow('Business Unit', '');
  }
}

function tgCatalogAddRow(field = '', values = '') {
  const container = document.getElementById('tg-catalog-rows');
  if (!container) return;
  const row = document.createElement('div');
  row.className = 'tg-catalog-row';
  row.style.cssText = 'display:flex;gap:8px;margin-bottom:8px;align-items:center';
  row.innerHTML = `
    <input type="text" class="field-input tg-catalog-field" placeholder="Field name (e.g. Supplier)" value="${escapeHtml(field)}" style="flex:1">
    <input type="text" class="field-input tg-catalog-values" placeholder="Comma-separated real values" value="${escapeHtml(values)}" style="flex:2">
    <button class="btn-outline" style="font-size:12px;padding:6px 10px" onclick="this.parentElement.remove()">&#10005;</button>
  `;
  container.appendChild(row);
}

async function tgCatalogAutoLoad() {
  const clientName = document.getElementById('tg-client-name').value.trim();
  if (!clientName) return;
  try {
    const res = await _apiFetch(`/api/project-config/test-data-catalog?client_name=${encodeURIComponent(clientName)}`);
    if (!res.ok) return;
    const data = await res.json();
    const catalog = data.catalog || {};
    if (!Object.keys(catalog).length) return;
    const container = document.getElementById('tg-catalog-rows');
    if (container) container.innerHTML = '';
    for (const [field, values] of Object.entries(catalog)) {
      tgCatalogAddRow(field, (values || []).join(', '));
    }
    document.getElementById('tg-catalog-panel')?.classList.remove('hidden');
    const status = document.getElementById('tg-catalog-status');
    if (status) status.textContent = `Loaded existing catalog for ${clientName}`;
  } catch (e) { /* non-fatal — client may not have a saved catalog yet */ }
}

function tgCatalogCollect() {
  const catalog = {};
  document.querySelectorAll('.tg-catalog-row').forEach(row => {
    const field = row.querySelector('.tg-catalog-field').value.trim();
    const values = row.querySelector('.tg-catalog-values').value.split(',').map(v => v.trim()).filter(Boolean);
    if (field && values.length) catalog[field] = values;
  });
  return catalog;
}

async function tgCatalogSave() {
  const clientName = document.getElementById('tg-client-name').value.trim();
  const status = document.getElementById('tg-catalog-status');
  if (!clientName) {
    if (status) status.textContent = 'Enter a Client Name above first.';
    return;
  }
  const catalog = tgCatalogCollect();
  try {
    const res = await _apiFetch('/api/project-config/test-data-catalog', {
      method: 'POST',
      body: JSON.stringify({ client_name: clientName, catalog }),
    });
    if (!res.ok) { if (status) status.textContent = 'Save failed.'; return; }
    const data = await res.json();
    if (status) status.textContent = `Saved — ${data.fields_saved} field(s) for ${clientName}`;
  } catch (e) {
    if (status) status.textContent = 'Save failed: ' + e.message;
  }
}

// ── Scenario Builder ──────────────────────────────────────────────────────────
let tgSource = 'upload'; // 'upload' | 'scenario'

function tgSetSource(mode) {
  tgSource = mode;
  document.getElementById('tg-src-btn-upload').classList.toggle('active', mode === 'upload');
  document.getElementById('tg-src-btn-scenario').classList.toggle('active', mode === 'scenario');
  document.getElementById('tg-upload-section').classList.toggle('hidden', mode === 'scenario');
  document.getElementById('tg-scenario-section').classList.toggle('hidden', mode === 'upload');
  const btnText = document.getElementById('tg-generate-btn-text');
  if (btnText) btnText.textContent = mode === 'scenario' ? 'Generate from Scenario' : 'Generate Test Cases';
  if (mode === 'scenario') tgScInitDropdowns();
  tgUpdateButton();
}

// ── Oracle Fusion Process Hierarchy ──────────────────────────────────────────
// Structure: { L0: { L1: { L2: [L3...] } } }
const TG_SC_HIERARCHY = {
  "Procure to Pay": {
    "Sourcing": {
      "Supplier Management":  ["Register New Supplier","Approve Supplier","Supplier Performance Review","Deactivate Supplier"],
      "RFQ & Bidding":        ["Create and Publish RFQ","Evaluate Supplier Bids","Award RFQ","Close RFQ"],
      "Contract Management":  ["Create Purchase Contract","Amend Contract","Renew Contract","Terminate Contract"]
    },
    "Procurement": {
      "Purchase Requisition":  ["Create Requisition","Approve Requisition","Reject Requisition","Cancel Requisition","Resubmit Requisition"],
      "Purchase Orders":       ["Create Standard PO","Create Blanket PO","Amend Purchase Order","Close Purchase Order","Cancel PO Line"],
      "Receiving":             ["Receive Goods","Partial Receipt","Return to Supplier","Correct Receipt","Inspect on Receipt"]
    },
    "Accounts Payable": {
      "Invoice Processing":    ["Create Standard Invoice","Match Invoice to PO","Approve Invoice","Reject Invoice","Cancel Invoice","Put Invoice on Hold"],
      "Payments":              ["Create Payment","Void Payment","Prepayment Application","Bank Reconciliation","Payment Approval"],
      "Supplier Sites":        ["Create Supplier Site","Update Supplier Bank","Merge Suppliers","Inactivate Supplier Site"]
    },
    "Expenses": {
      "Expense Reports":       ["Create Expense Report","Submit for Approval","Approve Expense Report","Audit Expense Report","Reject Expense Report"],
      "Corporate Cards":       ["Import Card Transactions","Match Card to Expense","Dispute Card Transaction"],
      "Cash Advances":         ["Request Advance","Approve Advance","Apply Advance to Report","Return Unused Advance"]
    }
  },
  "Order to Cash": {
    "Order Management": {
      "Sales Orders":          ["Create Sales Order","Amend Sales Order","Cancel Sales Order","Apply Order Hold","Release Order Hold"],
      "Fulfillment":           ["Pick Release","Ship Confirm","Back Order Processing","Drop Ship","Return Material Authorisation"],
      "Pricing":               ["Apply Price List","Apply Discount","Promotional Pricing","Price Override Approval"]
    },
    "Receivables": {
      "Invoice Processing":    ["Create AR Invoice","Create Credit Memo","Create Debit Memo","Adjust Invoice","Cancel Invoice"],
      "Cash Application":      ["Apply Receipt to Invoice","Auto-Reconcile Receipts","Unapply Receipt","On-Account Receipt"],
      "Period Close":          ["AR Period Close","Reconcile AR to GL","Run Aging Report"]
    },
    "Collections": {
      "Dunning":               ["Generate Dunning Letters","Escalate Delinquent Account","Send Payment Reminder"],
      "Write-Off":             ["Write Off Bad Debt","Reverse Write-Off","Dispute Invoice"],
      "Promise to Pay":        ["Log Promise to Pay","Broken Promise Follow-up","Settlement Agreement"]
    },
    "Revenue Management": {
      "Revenue Recognition":   ["Create Revenue Contract","Identify Performance Obligations","Allocate Revenue","Satisfy Obligation"],
      "Billing":               ["Milestone Billing","Usage Billing","Subscription Billing","Bill Plan Amendment"]
    }
  },
  "Record to Report": {
    "General Ledger": {
      "Journal Entry":         ["Create Manual Journal","Import Journals from Sub-Ledger","Approve Journal","Post Journal","Reverse Journal","Recurring Journal"],
      "Period Close":          ["Open Accounting Period","Run Period Close Checklist","Close Period","Reopen Period","Open Next Period"],
      "Intercompany":          ["Create Intercompany Transaction","Intercompany Reconciliation","Eliminate Intercompany Balances"],
      "Financial Reporting":   ["Run FSG Report","SmartView Analysis","OTBI Ad-Hoc Report","Publish Financial Statements"]
    },
    "Fixed Assets": {
      "Asset Addition":        ["Add Asset Manually","Mass Addition from AP","CIP Addition","Asset Construction-in-Progress Capitalisation"],
      "Depreciation":          ["Run Depreciation","Adjust Depreciation Rate","Impairment","Unplanned Depreciation"],
      "Asset Retirement":      ["Full Retirement","Partial Retirement","Reinstate Asset","Group Asset Retirement"],
      "Asset Transfer":        ["Transfer Asset","Reclassify Asset","Change Cost Centre","Split Asset"]
    },
    "Cash Management": {
      "Bank Reconciliation":   ["Auto-Reconcile Bank Statement","Manual Reconciliation","Clear Transactions","Reverse Reconciliation"],
      "Bank Statements":       ["Import Bank Statement","Create Manual Bank Statement","Correct Statement Line"],
      "Cash Forecasting":      ["Run Cash Forecast","Adjust Forecast","Bank Position Report"]
    },
    "Tax": {
      "Tax Configuration":     ["Define Tax Regime","Set Up Tax Rate","Configure Tax Rules","Tax Exemption Setup"],
      "Tax Processing":        ["Calculate Tax on Transaction","Override Tax","Apply Exemption","Withholding Tax Processing"],
      "Tax Reporting":         ["Generate Tax Report","VAT Return","Annual Tax Filing"]
    }
  },
  "Hire to Retire": {
    "Recruitment": {
      "Job Requisition":       ["Create Job Requisition","Approve Job Requisition","Modify Requisition","Close Requisition","Reopen Requisition"],
      "Candidate Management":  ["Source Candidates","Screen Applicants","Schedule Interview","Extend Job Offer","Reject Candidate"],
      "Onboarding":            ["New Hire Checklist","Collect Pre-Hire Documents","Provision System Access","Complete I-9 / Right to Work"]
    },
    "Core HR": {
      "Employee Lifecycle":    ["Hire Employee","Transfer Employee","Promote Employee","Change Work Schedule","Terminate Employment","Rehire Employee"],
      "Absence Management":    ["Request Absence","Approve Absence","Reject Absence","Cancel Absence","Bulk Absence Upload"],
      "Organisation Mgmt":     ["Create Department","Define Position","Update Reporting Line","Reorganisation"]
    },
    "Payroll": {
      "Payroll Processing":    ["Run Quick Pay","Run Payroll","Pre-Payment Processing","Make Payment","Rollback Payroll"],
      "Costing":               ["Distribute Labour Costs","Process Retro Pay","Prepayments","Costing Corrections"],
      "Year End":              ["Year End Validation","W-2 / P60 Processing","Year End Reporting","Archive Payroll Year"]
    },
    "Compensation": {
      "Salary Management":     ["Propose Salary Change","Approve Salary Change","Mass Salary Update","Grade Step Progression"],
      "Bonus & Incentives":    ["Define Bonus Plan","Calculate Bonus","Approve Bonus Payment","Advance Bonus"],
      "Stock Plans":           ["Grant Options","Vesting","Exercise Options","Cancel Grant"]
    },
    "Benefits": {
      "Enrollment":            ["Open Enrollment","New Hire Enrollment","Life Event Enrollment","Waive Coverage","Dependent Enrollment"],
      "Plan Administration":   ["Configure Benefit Plan","Define Rate Structure","Manage Coverage Rules","Benefit Plan Termination"]
    }
  },
  "Plan to Produce": {
    "Supply Chain Planning": {
      "Demand Planning":       ["Create Demand Plan","Adjust Forecasts","Approve Demand Plan","Publish Demand Plan","Demand Exception Review"],
      "Supply Planning":       ["Create Supply Plan","Review Plan Recommendations","Approve Plan","Release Planned Orders","Replanning Run"],
      "S&OP":                  ["Create S&OP Plan","Review S&OP","Reconcile Demand and Supply","Approve and Publish S&OP"]
    },
    "Manufacturing": {
      "Work Orders":           ["Create Work Order","Release Work Order","Complete Work Order","Close Work Order","Scrap Work Order"],
      "Production Transactions":["Backflush Materials","Record Scrap","Resource Transaction","Operation Completion","Material Issue"],
      "Quality Management":    ["Create Inspection Plan","Record Quality Results","Disposition Nonconforming Items","Quality Exception"]
    },
    "Inventory Management": {
      "Inventory Transactions":["Miscellaneous Issue","Miscellaneous Receipt","Subinventory Transfer","Lot Split","Lot Merge","Serial Number Tracking"],
      "Cycle Counting":        ["Create Cycle Count","Generate Count Schedules","Record Count","Approve Count Adjustments","Reconcile"],
      "Item Management":       ["Create Item","Assign Item to Org","Update Item Attributes","Define UOM","Item Status Change"]
    },
    "Transportation Management": {
      "Manage Transportation Network":         ["Manage Transportation Master Data","Set Up Workflow"],
      "Manage Transportation Sourcing":        ["Prepare for Bid","Create Bid","Execute Bid","Analyze Bid","Award Bid","Generate Rates"],
      "Manage Transportation Orders":          ["Capture Transportation Orders","Process Transportation Orders","Change Transportation Orders"],
      "Manage Shipment Planning and Optimization": ["Plan and Optimize Shipments"],
      "Manage Booking / Tendering":            ["Manage Shipment Booking / Tendering","Manage Shipment Appointments","Export Shipments Information to External Systems"],
      "Track Shipments and Manage Events":     ["Manage Tracking and Events"],
      "Manage Fleet":                          ["Manage Fleet Trucks, Capacity and Availability"],
      "Manage Freight Payment and Audit":      ["Manage Freight Invoices","Manage Freight Payments"],
      "Analyze Transportation Management":     ["Analyze Transportation Management"]
    }
  },
  "Projects": {
    "Project Costing": {
      "Project Setup":         ["Create Project","Define Project Plan","Set Up Project Budget","Configure Project Roles","Project Template"],
      "Cost Collection":       ["Import Labour Costs","Capture Supplier Invoice Costs","Enter Expense Costs","Correct Project Costs"],
      "Period Close":          ["Generate Cost Distributions","Transfer to GL","Reconcile Project to GL","Close Project Period"]
    },
    "Project Billing": {
      "Invoice Generation":    ["Generate Project Invoice","Review Invoice","Approve Project Invoice","Transfer Invoice to AR","Credit Invoice"],
      "Revenue Recognition":   ["Generate Revenue","Adjust Revenue Line","Revenue Write-Off","Recognise at Milestone"]
    },
    "Project Management": {
      "Planning":              ["Build Work Breakdown Structure","Assign Resources","Estimate Duration","Set Baseline Schedule","Identify Dependencies"],
      "Execution & Control":   ["Update Task Progress","Log Project Issue","Manage Project Risks","Change Control Request","Status Report"]
    }
  },
  "Asset Management": {
    "Asset Maintenance": {
      "Corrective Maintenance":["Create Maintenance Work Order","Assign Technician","Execute Maintenance","Complete Work Order","Failure Analysis"],
      "Preventive Maintenance":["Define PM Strategy","Generate PM Work Orders","Execute PM Schedule","Record Maintenance History"],
      "Asset Inspection":      ["Create Inspection","Record Findings","Generate Corrective Action","Close Inspection"]
    },
    "Asset Tracking": {
      "Asset Register":        ["Add Asset to Register","Update Asset Details","Transfer Asset","Dispose Asset","Reinstate Asset"],
      "Asset Valuation":       ["Calculate Depreciation","Asset Revaluation","Impairment Review","Fair Value Assessment"]
    }
  }
};

const TG_SC_MODULES = [
  "Accounts Payable","Accounts Receivable","Asset Management","Benefits","Cash Management",
  "Collections","Compensation","Contracts","Core HR","Cost Management","Expenses",
  "Fixed Assets","General Ledger","Grants Management","Inventory Management","Manufacturing",
  "Order Management","Payroll","Procurement","Projects","Receivables","Recruitment",
  "Revenue Management","Sourcing","Supply Chain Planning","Tax","Transportation Management"
];

const TG_SC_ROLES = [
  "AP Specialist","AP Manager","AR Specialist","AR Manager","Accounts Payable Supervisor",
  "Asset Accountant","Benefits Administrator","Buyer","Cash Manager","Collections Agent",
  "Compensation Manager","Controller","Cost Accountant","Demand Planner","Financial Analyst",
  "General Accountant","GL Accountant","HR Business Partner","HR Generalist","HR Manager",
  "Inventory Manager","Payroll Administrator","Payroll Manager","Procurement Manager",
  "Project Accountant","Project Manager","Recruiter","Revenue Accountant","Sourcing Manager",
  "Supply Chain Planner","Tax Manager","Warehouse Manager"
];

function tgScInitDropdowns() {
  // Populate L0
  const l0 = document.getElementById('tg-sc-l0');
  if (l0 && l0.options.length === 1) {
    Object.keys(TG_SC_HIERARCHY).forEach(k => l0.add(new Option(k, k)));
  }
  // Populate Module
  const mod = document.getElementById('tg-sc-module');
  if (mod && mod.options.length === 1) {
    TG_SC_MODULES.forEach(m => mod.add(new Option(m, m)));
  }
  // Populate User Role
  const role = document.getElementById('tg-sc-user-role');
  if (role && role.options.length === 1) {
    TG_SC_ROLES.forEach(r => role.add(new Option(r, r)));
  }
}

function _tgScReset(selectId, placeholder, enable) {
  const el = document.getElementById(selectId);
  if (!el) return;
  el.innerHTML = `<option value="">${placeholder}</option>`;
  el.disabled = !enable;
}

function tgScOnL0Change() {
  const l0 = document.getElementById('tg-sc-l0').value;
  _tgScReset('tg-sc-l1', l0 ? '— Select L1 —' : '— Select L0 first —', !!l0);
  _tgScReset('tg-sc-l2', '— Select L1 first —', false);
  _tgScReset('tg-sc-l3', '— Select L2 first —', false);
  if (l0) {
    const l1El = document.getElementById('tg-sc-l1');
    Object.keys(TG_SC_HIERARCHY[l0] || {}).forEach(k => l1El.add(new Option(k, k)));
  }
  tgUpdateButton();
}

function tgScOnL1Change() {
  const l0 = document.getElementById('tg-sc-l0').value;
  const l1 = document.getElementById('tg-sc-l1').value;
  _tgScReset('tg-sc-l2', l1 ? '— Select L2 —' : '— Select L1 first —', !!l1);
  _tgScReset('tg-sc-l3', '— Select L2 first —', false);
  if (l0 && l1) {
    const l2El = document.getElementById('tg-sc-l2');
    Object.keys((TG_SC_HIERARCHY[l0] || {})[l1] || {}).forEach(k => l2El.add(new Option(k, k)));
  }
  tgUpdateButton();
}

function tgScOnL2Change() {
  const l0 = document.getElementById('tg-sc-l0').value;
  const l1 = document.getElementById('tg-sc-l1').value;
  const l2 = document.getElementById('tg-sc-l2').value;
  _tgScReset('tg-sc-l3', l2 ? '— Select L3 —' : '— Select L2 first —', !!l2);
  if (l0 && l1 && l2) {
    const l3El = document.getElementById('tg-sc-l3');
    (((TG_SC_HIERARCHY[l0] || {})[l1] || {})[l2] || []).forEach(k => l3El.add(new Option(k, k)));
  }
  tgUpdateButton();
}

function tgScenarioValidate() {
  const objective = (document.getElementById('tg-sc-objective') || {}).value || '';
  const expected  = (document.getElementById('tg-sc-expected')  || {}).value || '';
  return { ok: !!(objective.trim() && expected.trim()) };
}

async function tgSubmitScenario() {
  const isEnterprise = getPortalMode() === 'enterprise';
  const apiKey = isEnterprise ? null : _getApiKey('tg');
  if (!isEnterprise && !apiKey) { _needApiKey('tg'); return; }

  if (!tgScenarioValidate().ok) {
    const objectiveMissing = !((document.getElementById('tg-sc-objective') || {}).value || '').trim();
    QavaUI.fieldError(objectiveMissing ? 'tg-sc-objective' : 'tg-sc-expected',
      objectiveMissing ? 'Describe what this test should verify.' : 'Describe the result you expect.');
    return;
  }

  const provider = document.getElementById('tg-provider').value;
  const formData = new FormData();
  if (!isEnterprise) {
    formData.append('api_key', apiKey);
    formData.append('provider', provider);
    formData.append('model', document.getElementById('tg-model').value.trim());
  }
  formData.append('module',          document.getElementById('tg-sc-module').value.trim());
  formData.append('oracle_release',  document.getElementById('tg-sc-release').value.trim());
  formData.append('l0',              document.getElementById('tg-sc-l0').value.trim());
  formData.append('l1',              document.getElementById('tg-sc-l1').value.trim());
  formData.append('l2',              document.getElementById('tg-sc-l2').value.trim());
  formData.append('l3',              document.getElementById('tg-sc-l3').value.trim());
  formData.append('user_role',       document.getElementById('tg-sc-user-role').value.trim());
  formData.append('objective',       document.getElementById('tg-sc-objective').value.trim());
  formData.append('expected_result', document.getElementById('tg-sc-expected').value.trim());
  formData.append('test_steps',      document.getElementById('tg-sc-steps').value.trim());
  const webhook = (document.getElementById('tg-webhook') || {}).value || '';
  if (webhook.trim()) formData.append('notify_webhook', webhook.trim());

  const endpoint = isEnterprise ? '/enterprise/scenario/generate' : '/scenario/generate';

  try {
    const res = await _apiFetch(endpoint, { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Request failed (${res.status})`);

    tgJobId = data.job_id;
    tgStartProgress(1, 1, 'Scenario');
  } catch (err) {
    _showCards('tg', 'error');
    document.getElementById('tg-error-message').textContent = err.message;
  }
}


// ═══════════════════════════════════════════════════════════════════════
// IMPACT ANALYZER
// ═══════════════════════════════════════════════════════════════════════

let iaJobId = null;
let iaPollInterval = null;
let iaPollCount = 0;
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
  const hasKey = _hasSavedKey('ia');
  const isEnterprise = getPortalMode() === 'enterprise';
  const hasFile = iaInputMode === 'file' && iaSelectedFiles.length > 0;
  const hasPaste = iaInputMode === 'paste' && !!document.getElementById('ia-release-text').value.trim();
  // In file mode a file is required; in paste mode content is optional (AI uses built-in knowledge)
  const contentOk = iaInputMode === 'paste' || hasFile;
  btn.disabled = (!isEnterprise && !hasKey) || !contentOk || !!iaPollInterval;
  const note = document.getElementById('ia-generate-note');
  if (note) {
    if (!isEnterprise && !hasKey) note.textContent = 'Enter your API key to begin';
    else if (!contentOk) note.textContent = 'Upload a file to begin';
    else if (!hasPaste) note.textContent = 'No notes pasted — AI will use its built-in release knowledge';
    else note.textContent = '';
  }
}

function iaOnFileSelected(event) {
  const files = Array.from(event.target.files);
  if (files.length) iaHandleFiles(files);
}

function iaHandleFiles(files) {
  const allowed = ['.pdf', '.docx', '.doc', '.xlsx', '.xls', '.xlsm'];
  const valid = []; const errors = [];
  files.forEach(file => {
    const problem = QavaUI.fileProblem(file, allowed, MAX_FILE_SIZE_MB);
    if (problem) errors.push(problem); else valid.push(file);
  });
  valid.forEach(f => {
    if (!iaSelectedFiles.find(x => x.name === f.name)) iaSelectedFiles.push(f);
  });
  if (iaSelectedFiles.length === 0) {
    iaSetDropZone('error', errors[0] || 'No valid files', 'Click to try again');
    iaUpdateButton(); return;
  }
  iaRenderFileList();
  iaCheckConfigHandoff();
  if (errors.length) setTimeout(() => showToast('Some files were skipped:\n' + errors.join('\n'), 'warning'), 100);
  iaUpdateButton();
}

// Extension-only heuristic (not a real workbook parse) — a spreadsheet upload
// here could genuinely be release notes in tabular form. The backend
// (app.py's /impact/analyze) now analyzes an .xlsx/.xls upload inline via
// ConfigWorkbookReviewer as part of this same job, so this banner is purely
// informational — it no longer redirects by default. The "Open standalone
// Config Review instead" button remains for users who specifically want that
// page's own dedicated review/diff UI instead of the folded-in summary.
function iaCheckConfigHandoff() {
  const banner = document.getElementById('ia-config-handoff-banner');
  if (!banner) return;
  const xlsxFile = iaSelectedFiles.find(f => /\.(xlsx|xls)$/i.test(f.name));
  if (xlsxFile) {
    document.getElementById('ia-config-handoff-filename').textContent = `"${xlsxFile.name}"`;
    banner.classList.remove('hidden');
  } else {
    banner.classList.add('hidden');
  }
}

function iaDismissConfigHandoff() {
  const banner = document.getElementById('ia-config-handoff-banner');
  if (banner) banner.classList.add('hidden');
}

function iaHandoffToConfigReview() {
  const xlsxFile = iaSelectedFiles.find(f => /\.(xlsx|xls)$/i.test(f.name));
  if (!xlsxFile) return;
  const carriedRelease = document.getElementById('ia-oracle-release')?.value;
  const carriedModule = document.getElementById('ia-module')?.value;

  // navigateTo -> _doNavigate runs crReset() synchronously, which clears the
  // Config Review page's own fields/file — set the carried-over values AFTER
  // this call, not before, or crReset() would wipe them.
  navigateTo('config');

  const crRelease = document.getElementById('cr-oracle-release');
  if (crRelease && carriedRelease && [...crRelease.options].some(o => o.value === carriedRelease)) {
    crRelease.value = carriedRelease;
  }
  const crModule = document.getElementById('cr-module');
  if (crModule && carriedModule && [...crModule.options].some(o => o.value === carriedModule)) {
    crModule.value = carriedModule;
  }
  // Same pattern Config Review's own drag-and-drop handler already uses
  // (static/portal.js:3828-3831) — crOnFileSelected only reads
  // event.target.files[0], no real DOM File input or DataTransfer needed.
  crOnFileSelected({ target: { files: [xlsxFile] } });

  iaRemoveFile(iaSelectedFiles.indexOf(xlsxFile));
  iaDismissConfigHandoff();
}

function iaRenderFileList() {
  const count = iaSelectedFiles.length;
  if (count === 0) {
    iaSetDropZone('idle', 'Drop a config workbook or release analysis file here', '');
    const info = document.getElementById('ia-file-info');
    if (info) { info.classList.add('hidden'); info.innerHTML = ''; }
    return;
  }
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
  iaCheckConfigHandoff();
  iaUpdateButton();
}

function iaSetDropZone(state, text, sub) {
  const zone = document.getElementById('ia-drop-zone');
  zone.classList.toggle('has-file', state === 'ok');
  const icon = document.getElementById('ia-drop-icon');
  if (icon) icon.innerHTML = state === 'ok' ? _ICON_OK : state === 'error' ? _ICON_ERR : _ICON_UPLOAD;
  document.getElementById('ia-drop-text').textContent = text;
  document.getElementById('ia-drop-sub').innerHTML = state === 'idle'
    ? `PDF &middot; DOCX &middot; XLSX &mdash; up to 150 MB each (config workbooks auto-detected) &middot; or <span class="drop-link">browse files</span>`
    : sub;
}

function iaClearFile() {
  iaSelectedFiles = [];
  iaSetDropZone('idle', 'Drop a config workbook or release analysis file here', '');
  iaDismissConfigHandoff();
  const info = document.getElementById('ia-file-info');
  info.classList.add('hidden');
  info.innerHTML = '';
  document.getElementById('ia-file-input').value = '';
  iaUpdateButton();
}

async function iaStartAnalysis() {
  const isEnterprise = getPortalMode() === 'enterprise';
  const apiKey = isEnterprise ? null : _getApiKey('ia');
  if (!isEnterprise && !apiKey) { _needApiKey('ia'); return; }

  // Clear any previous error
  const errEl = document.getElementById('ia-error-message');
  if (errEl) errEl.textContent = '';

  const provider = document.getElementById('ia-provider').value;
  const formData = new FormData();
  if (!isEnterprise) {
    formData.append('api_key', apiKey);
    formData.append('provider', provider);
    formData.append('model', document.getElementById('ia-model').value.trim());
  }
  formData.append('oracle_release', document.getElementById('ia-oracle-release').value);
  formData.append('module', document.getElementById('ia-module').value);
  const iaActiveModules = (document.getElementById('ia-active-modules') || {}).value || '';
  if (iaActiveModules.trim()) formData.append('active_modules', iaActiveModules.trim());

  if (iaInputMode === 'paste') {
    const text = document.getElementById('ia-release-text').value.trim();
    if (!text) { QavaUI.fieldError('ia-release-text', 'Paste the release notes you want analysed.'); return; }
    formData.append('release_text', text);
  } else {
    if (!iaSelectedFiles.length) { showToast('Please select a file.', 'warning'); return; }
    // For multiple files: append them all; backend will concatenate parsed text
    iaSelectedFiles.forEach(f => formData.append('file', f));
  }
  const iaWebhook = (document.getElementById('ia-webhook') || {}).value || '';
  if (iaWebhook.trim()) formData.append('notify_webhook', iaWebhook.trim());

  document.getElementById('ia-analyze-btn').disabled = true;
  document.getElementById('ia-analyze-btn-text').textContent = 'Submitting...';

  const analyzeUrl = isEnterprise ? '/enterprise/impact' : '/impact/analyze';
  try {
    const res = await _apiFetch(analyzeUrl, { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Submit failed (${res.status})`);

    iaJobId = data.job_id;
    iaStartProgress();
  } catch (err) {
    _showCards('ia', 'error');
    document.getElementById('ia-error-message').textContent = err.message;
  }
}

function iaStartProgress() {
  iaStopAll(); // Prevent orphaned intervals
  iaElapsedSecs = 0;
  _showCards('ia', 'progress');
  ['ia-pstep-analyzing','ia-pstep-generating','ia-pstep-building'].forEach(id => _setStep(id, null));
  const iaBar = document.getElementById('ia-progress-bar');
  if (iaBar) iaBar.style.width = '0%';
  const iaPctEl = document.getElementById('ia-progress-pct');
  if (iaPctEl) iaPctEl.textContent = '0%';

  iaElapsedInterval = setInterval(() => {
    iaElapsedSecs++;
    const el = document.getElementById('ia-elapsed');
    if (el) el.textContent = formatElapsed(iaElapsedSecs);
  }, 1000);

  iaPollCount = 0;
  iaPollInterval = setInterval(iaPoll, 2000);
}

async function iaPoll() {
  if (!iaJobId) return;
  if (++iaPollCount > MAX_POLL_CYCLES) {
    iaStopAll(); _showCards('ia', 'error');
    document.getElementById('ia-error-message').textContent = 'Job is taking too long and may have stalled. Please try again.';
    return;
  }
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
  if (bar) {
    const current = parseFloat(bar.style.width) || 0;
    if (pct > current) bar.style.width = pct + '%';
  }
  const pctEl = document.getElementById('ia-progress-pct');
  if (pctEl) pctEl.textContent = pct + '%';
  const msgEl = document.getElementById('ia-progress-msg');
  if (msgEl) msgEl.textContent = data.message || '';

  if (pct >= 100) {
    ['ia-pstep-analyzing','ia-pstep-generating','ia-pstep-building'].forEach(id => _setStep(id, 'done'));
  } else if (pct >= 67) {
    _setStep('ia-pstep-analyzing', 'done'); _setStep('ia-pstep-generating', 'done'); _setStep('ia-pstep-building', 'active');
  } else if (pct >= 34) {
    _setStep('ia-pstep-analyzing', 'done'); _setStep('ia-pstep-generating', 'active');
  } else {
    _setStep('ia-pstep-analyzing', 'active');
  }
}

async function iaShowResults(data) {
  _markBackgroundResult('impact');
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

  // Breaking Changes folded into the Critical tile as a sub-count rather than
  // its own box — a breaking/removed change is a kind of critical finding, not
  // a separate dimension, and a standalone tile was one box too many.
  const statCards = [
    { value: stats.total_impacted_modules  || 0, label: 'Modules Impacted',  color: '#ea1b3d' },
    { value: stats.critical_count          || 0, label: 'Critical',          color: '#7f1d1d',
      sub: stats.breaking_changes ? `${stats.breaking_changes} breaking` : '' },
    { value: stats.high_severity_count     || 0, label: 'High Severity',     color: '#b91c1c' },
    { value: stats.total_regression_areas  || 0, label: 'Regression Areas',  color: '#15803d' },
    { value: stats.total_actions           || 0, label: 'Actions Required',  color: '#7c1fa8' },
    { value: stats.deprecated_items        || 0, label: 'Deprecated',        color: '#b45309' },
    { value: stats.ai_capabilities_count   || 0, label: 'AI Capabilities',   color: '#6d28d9' },
    { value: stats.opt_in_required_count   || 0, label: 'Opt-In Required',   color: '#0369a1' },
    { value: stats.redwood_changes_count   || 0, label: 'Redwood Changes',   color: '#1e40af' },
  ];
  const completenessBanner = _iaCompletenessBanner(stats);
  document.getElementById('ia-stats-grid').innerHTML = (completenessBanner ? `<div style="grid-column:1/-1">${completenessBanner}</div>` : '') + statCards.map(s =>
    `<div class="stat-card" style="--color:${s.color}"><div class="stat-value">${s.value}</div><div class="stat-label">${s.label}</div>${s.sub ? `<div class="stat-sub">${escapeHtml(s.sub)}</div>` : ''}</div>`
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

// A partial / not-assessed impact analysis (core/impact_analyzer.py:
// analysis_status = partial | no_findings) is missing findings — never an
// all-clear. Shared by the in-page results and the Impact Analysis detail page.
function _iaCompletenessBanner(a) {
  const st = a && a.analysis_status;
  if (!st || st === 'complete') return '';
  const msgs = (a.analysis_warnings || []).map(m => escapeHtml(String(m))).join(' ');
  const head = st === 'partial' ? 'Partial analysis' : 'Not assessed';
  return `<div class="ia-detail-action" role="alert" style="background:#fffbeb;border:1px solid #fcd34d;border-radius:4px;padding:10px 14px;margin-bottom:12px;color:#92400e;font-weight:600;">&#9888; ${head} &mdash; ${msgs || 'The analysis did not complete; a missing finding is not evidence that nothing is impacted.'}</div>`;
}

function iaRenderDetailedView(analysis, containerId = 'ia-detail-view') {
  const container = document.getElementById(containerId);
  if (!container) return;

  const SCOLOR = { High: '#b91c1c', Medium: '#b45309', Low: '#15803d', Critical: '#7f1d1d' };
  const PCOLOR = { P1: '#b91c1c', P2: '#b45309', P3: '#15803d' };
  const CTAG   = { Breaking: '#b91c1c', Removed: '#7f1d1d', Deprecated: '#b45309',
                   Enhanced: '#1d4ed8', New: '#15803d', Replaced: '#b45309' };
  const RLEVEL = { Critical: '#7f1d1d', High: '#b91c1c', Medium: '#b45309', Low: '#15803d' };

  const badge = (text, color) =>
    `<span style="display:inline-block;padding:2px 8px;border-radius:2px;font-size:10px;font-weight:700;background:${color}20;color:${color};border:1px solid ${color}40;letter-spacing:0.04em;white-space:nowrap;">${escapeHtml(String(text || ''))}</span>`;

  // citation_tier: VERIFIED (real KB match, high confidence), SUPPORTED (weaker
  // or cross-module KB match), INFERRED (LLM guess, never grounded — default
  // for findings from before this field existed). Set by core/impact_analyzer.py's
  // _ground_citations_from_kb / _enforce_source_citations.
  const TIER_COLOR = { VERIFIED: '#15803d', SUPPORTED: '#b45309', INFERRED: '#625e5c' };
  const TIER_LABEL = { VERIFIED: 'Verified', SUPPORTED: 'Supported', INFERRED: 'Inferred' };
  const citation = (rawUrl, tier) => {
    if (!rawUrl) return '';
    const safe = safeExternalUrl(rawUrl);
    const linkOrText = safe
      ? `<a href="${escapeHtml(safe.href)}" target="_blank" rel="noopener noreferrer" style="color:var(--ib-text-2);font-size:10px;">${escapeHtml(safe.hostname)}</a>`
      : `<span style="color:var(--ib-text-2);font-size:10px;">${escapeHtml(String(rawUrl))}</span>`;
    return `<div class="ia-detail-citation">${badge(TIER_LABEL[tier] || 'Inferred', TIER_COLOR[tier] || TIER_COLOR.INFERRED)} &#128279; ${linkOrText}</div>`;
  };

  const section = (title, html, icon) =>
    `<div class="ia-detail-section"><div class="ia-detail-section-title">${icon ? icon + ' ' : ''}${escapeHtml(title)}</div>${html}</div>`;

  const riskScore = (score, level) => score
    ? `<span style="display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:2px;font-size:10px;font-weight:700;background:${(RLEVEL[level]||'#3a3842')}15;color:${RLEVEL[level]||'#3a3842'};border:1px solid ${(RLEVEL[level]||'#3a3842')}30;">&#9889; ${score}/5 ${level}</span>`
    : '';

  let html = '';

  // ── AI output validation banner ─────────────────────────────────────────────
  // validation_summary is set by core/impact_analyzer.py whenever
  // ENABLE_AI_VALIDATION=true (validation/validator.py); only rendered when it
  // actually flagged this result, so the common case adds nothing to the DOM.
  const vs = analysis.validation_summary;
  if (vs && vs.valid === false) {
    const errs = (vs.errors || []).join('; ') || 'See job logs for details';
    html += `<div class="ia-detail-action" style="background:#fef2f2;border:1px solid #fecaca;border-radius:4px;padding:10px 14px;margin-bottom:12px;color:#b91c1c;font-weight:600;">
      &#9888; AI Output Validation Flagged This Report — Confidence ${(vs.confidence ?? 0).toFixed(2)}. Review before acting: ${escapeHtml(errs)}
    </div>`;
  }

  html += _iaCompletenessBanner(analysis);
  const keyPoints = analysis.summary_lines || [];
  if (keyPoints.length) {
    html += section('Key Points',
      `<ul style="margin:0;padding-left:18px;font-size:12px;line-height:1.6;">${keyPoints.map(l => `<li>${escapeHtml(String(l))}</li>`).join('')}</ul>`,
      '&#128204;');
  }

  // ── AI Capabilities (new — shown first as most strategic) ──────────────────
  const aiCaps = analysis.ai_capabilities || [];
  if (aiCaps.length) {
    const rows = aiCaps.map(a => `
      <div class="ia-detail-row" style="border-left:3px solid #7c3aed">
        <div class="ia-detail-row-header">
          <span class="ia-detail-name">&#129302; ${escapeHtml(a.agent_name || '')}</span>
          ${badge(a.module || 'Platform', '#7c3aed')}
          ${badge(a.enablement || 'Opt-in', '#0369a1')}
          ${badge(a.risk_level || 'High', SCOLOR[a.risk_level] || '#3a3842')}
        </div>
        <p class="ia-detail-desc">${escapeHtml(a.description || '')}</p>
        ${a.config_required ? `<div class="ia-detail-action">&#9881; ${escapeHtml(a.config_required)}</div>` : ''}
        ${a.automation_conflict ? `<div class="ia-detail-action" style="color:#b45309;">&#9888; ${escapeHtml(a.automation_conflict)}</div>` : ''}
        ${citation(a.source_citation, a.citation_tier)}
      </div>`).join('');
    html += section(`AI Capabilities Detected (${aiCaps.length})`, rows, '🤖');
  }

  // ── Impacted Modules ────────────────────────────────────────────────────────
  const modules = analysis.impacted_modules || [];
  if (modules.length) {
    const rows = modules.map(m => `
      <div class="ia-detail-row">
        <div class="ia-detail-row-header">
          <span class="ia-detail-name">${escapeHtml(m.module_name)}</span>
          ${badge(m.severity, SCOLOR[m.severity] || '#3a3842')}
          ${m.risk_score ? riskScore(m.risk_score, m.risk_level || m.severity) : ''}
          ${m.ai_impact ? badge('AI Impact', '#7c3aed') : ''}
          ${m.opt_in_required ? badge('Opt-In', '#0369a1') : ''}
          ${badge('Effort: ' + (m.effort_estimate || '?'), '#3a3842')}
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:4px;">
          ${m.transaction_impact ? badge('Tx: ' + m.transaction_impact, '#3a3842') : ''}
          ${m.financial_impact   ? badge('Fin: ' + m.financial_impact, m.financial_impact === 'High' ? '#b91c1c' : '#3a3842') : ''}
          ${m.ui_impact          ? badge('UI: ' + m.ui_impact, '#1d4ed8') : ''}
          ${m.strategic_impact   ? badge('Strategic: ' + m.strategic_impact, m.strategic_impact === 'High' ? '#7c3aed' : '#3a3842') : ''}
        </div>
        <p class="ia-detail-desc">${escapeHtml(m.impact_description || '')}</p>
        ${m.regression_risk ? `<div class="ia-detail-action" style="color:#b91c1c;">&#9888; Regression Risk: ${escapeHtml(m.regression_risk_reason || 'High-risk area')}</div>` : ''}
        ${m.navigation_path ? `<div class="ia-detail-nav">&#9657; ${escapeHtml(m.navigation_path)}</div>` : ''}
        ${m.affected_features?.length ? `<div class="ia-detail-tags">${m.affected_features.map(f => `<span class="ia-tag">${escapeHtml(f)}</span>`).join('')}</div>` : ''}
        ${citation(m.source_citation, m.citation_tier)}
      </div>`).join('');
    html += section(`Impacted Modules (${modules.length})`, rows, '📋');
  }

  // ── Configuration Changes ───────────────────────────────────────────────────
  const configs = analysis.impacted_configurations || [];
  if (configs.length) {
    const rows = configs.map(c => `
      <div class="ia-detail-row">
        <div class="ia-detail-row-header">
          <span class="ia-detail-name">${escapeHtml(c.config_area)}</span>
          ${badge(c.severity, SCOLOR[c.severity] || '#3a3842')}
          ${c.opt_in_required ? badge('Opt-In', '#0369a1') : ''}
          ${c.module ? badge(c.module, '#3a3842') : ''}
        </div>
        <p class="ia-detail-desc">${escapeHtml(c.description || '')}</p>
        ${c.action_required ? `<div class="ia-detail-action">&#10003; ${escapeHtml(c.action_required)}</div>` : ''}
        ${c.navigation_path ? `<div class="ia-detail-nav">&#9657; ${escapeHtml(c.navigation_path)}</div>` : ''}
        ${citation(c.source_citation, c.citation_tier)}
      </div>`).join('');
    html += section(`Configuration Changes (${configs.length})`, rows, '⚙️');
  }

  // ── Integration Changes ─────────────────────────────────────────────────────
  const ints = analysis.impacted_integrations || [];
  if (ints.length) {
    const rows = ints.map(i => `
      <div class="ia-detail-row" ${i.change_type === 'Breaking' || i.change_type === 'Removed' ? 'style="border-left:3px solid #b91c1c"' : ''}>
        <div class="ia-detail-row-header">
          <span class="ia-detail-name mono">${escapeHtml(i.integration_name)}</span>
          ${badge(i.change_type, CTAG[i.change_type] || '#3a3842')}
          ${badge(i.severity, SCOLOR[i.severity] || '#3a3842')}
        </div>
        <p class="ia-detail-desc">${escapeHtml(i.description || '')}</p>
        ${i.recommended_action ? `<div class="ia-detail-action">&#10003; ${escapeHtml(i.recommended_action)}</div>` : ''}
        ${i.affected_systems?.length ? `<div class="ia-detail-tags">${i.affected_systems.map(s => `<span class="ia-tag">&#128279; ${escapeHtml(s)}</span>`).join('')}</div>` : ''}
        ${citation(i.source_citation, i.citation_tier)}
      </div>`).join('');
    html += section(`Integration & API Changes (${ints.length})`, rows, '🔌');
  }

  // ── Deprecated Features ─────────────────────────────────────────────────────
  const depr = analysis.deprecated_features || [];
  if (depr.length) {
    const rows = depr.map(d => `
      <div class="ia-detail-row" style="border-left:3px solid #b45309">
        <div class="ia-detail-row-header">
          <span class="ia-detail-name">${escapeHtml(d.feature_name || '')}</span>
          ${badge(d.deprecation_type || 'Deprecated', '#b45309')}
          ${d.module ? badge(d.module, '#3a3842') : ''}
        </div>
        <p class="ia-detail-desc">${escapeHtml(d.description || '')}</p>
        ${d.replacement ? `<div class="ia-detail-action">&#8594; ${escapeHtml(d.replacement)}</div>` : ''}
        ${d.deadline ? `<div class="ia-detail-meta" style="color:#b45309;">&#8987; ${escapeHtml(d.deadline)}</div>` : ''}
        ${citation(d.source_citation, d.citation_tier)}
      </div>`).join('');
    html += section(`Deprecated / Removed Features (${depr.length})`, rows, '🚫');
  }

  // ── Recommended Actions ─────────────────────────────────────────────────────
  const actions = analysis.recommended_actions || [];
  if (actions.length) {
    const rows = actions.map(a => `
      <div class="ia-detail-row">
        <div class="ia-detail-row-header">
          <span class="ia-detail-tag-id">${escapeHtml(a.action_id)}</span>
          <span class="ia-detail-name">${escapeHtml(a.title)}</span>
          ${badge(a.priority, a.priority === 'Immediate' ? '#b91c1c' : a.priority === 'Short-Term' ? '#b45309' : '#15803d')}
          ${badge(a.category, '#3a3842')}
          ${a.linked_finding ? `<span style="font-size:10px;color:var(--ib-text-2)">&#8594; ${escapeHtml(a.linked_finding)}</span>` : ''}
        </div>
        <p class="ia-detail-desc">${escapeHtml(a.description || '')}</p>
        <div class="ia-detail-meta">&#128100; ${escapeHtml(a.owner_role || '')} &middot; Effort: ${escapeHtml(a.effort || '')} &middot; ${a.due_before_go_live ? '<strong style="color:#b91c1c">&#9888; Due before go live</strong>' : 'Can defer'}</div>
        ${citation(a.source_citation, a.citation_tier)}
      </div>`).join('');
    html += section(`Recommended Actions (${actions.length})`, rows, '✅');
  }

  // ── Regression Test Areas ───────────────────────────────────────────────────
  const regs = analysis.regression_test_areas || [];
  if (regs.length) {
    const rows = regs.map(r => `
      <div class="ia-detail-row">
        <div class="ia-detail-row-header">
          <span class="ia-detail-name">${escapeHtml(r.area)}</span>
          ${badge(r.priority, PCOLOR[r.priority] || '#3a3842')}
          ${r.module ? badge(r.module, '#3a3842') : ''}
          ${r.linked_finding ? `<span style="font-size:10px;color:var(--ib-text-2)">&#8594; ${escapeHtml(r.linked_finding)}</span>` : ''}
        </div>
        <p class="ia-detail-desc">${escapeHtml(r.rationale || '')}</p>
        ${r.test_scope ? `<div class="ia-detail-action">&#128203; ${escapeHtml(r.test_scope)}</div>` : ''}
        ${r.test_scenarios?.length ? `<ul style="margin:4px 0 0 16px;font-size:11px;color:var(--ib-text-2);">${r.test_scenarios.map(s => `<li>${escapeHtml(s)}</li>`).join('')}</ul>` : ''}
        ${citation(r.source_citation, r.citation_tier)}
      </div>`).join('');
    html += section(`Regression Test Areas (${regs.length})`, rows, '🧪');
  }

  // ── Coverage Gaps ───────────────────────────────────────────────────────────
  const gaps = analysis.coverage_gaps || [];
  const uncovered = gaps.filter(g => g.status === 'Not Analyzed');
  if (uncovered.length) {
    const rows = uncovered.map(g => `
      <div class="ia-detail-row" style="border-left:3px solid #dc2626">
        <div class="ia-detail-row-header">
          <span class="ia-detail-name">${escapeHtml(g.pillar || '')}</span>
          ${badge('Not Analyzed', '#b91c1c')}
        </div>
        <p class="ia-detail-desc">${escapeHtml(g.reason || '')}</p>
        <div class="ia-detail-action">&#10003; ${escapeHtml(g.recommendation || '')}</div>
      </div>`).join('');
    html += section(`Coverage Gaps — Pillars Not Analyzed (${uncovered.length})`, rows, '⚠️');
  }

  // ── Redwood UI Impacts ──────────────────────────────────────────────────────
  const redwood = analysis.redwood_impacts || [];
  if (redwood.length) {
    const rows = redwood.map(r => `
      <div class="ia-detail-row">
        <div class="ia-detail-row-header">
          <span class="ia-detail-name">${escapeHtml(r.feature || '')}</span>
          ${badge(r.ui_change_type || 'UI Change', '#1d4ed8')}
          ${badge('Training: ' + (r.training_required || 'Yes'), r.training_required === 'Yes' ? '#b91c1c' : '#15803d')}
          ${badge('Productivity: ' + (r.productivity_impact || 'Medium'), r.productivity_impact === 'High' ? '#b91c1c' : '#3a3842')}
        </div>
        ${r.navigation_change ? `<div class="ia-detail-nav">&#9657; ${escapeHtml(r.navigation_change)}</div>` : ''}
        ${r.impacted_roles?.length ? `<div class="ia-detail-tags">${r.impacted_roles.map(role => `<span class="ia-tag">&#128100; ${escapeHtml(role)}</span>`).join('')}</div>` : ''}
        ${citation(r.source_citation, r.citation_tier)}
      </div>`).join('');
    html += section(`Redwood UI Changes (${redwood.length})`, rows, '🎨');
  }

  container.innerHTML = html || '<div style="padding:20px;text-align:center;color:var(--ib-text-2)">No detailed analysis available.</div>';
  container.style.display = 'block';
}

function iaStopAll() {
  if (iaPollInterval) { clearInterval(iaPollInterval); iaPollInterval = null; }
  if (iaElapsedInterval) { clearInterval(iaElapsedInterval); iaElapsedInterval = null; }
}

async function iaAbort() {
  if (!iaJobId) return;
  if (!await uiConfirm({ title: 'Cancel this analysis?', message: 'The AI process will be stopped.', confirmLabel: 'Cancel analysis', cancelLabel: 'Keep running', danger: true })) return;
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
  _openDownload(`/download/${jobId}?format=${format}`);
}


// ═══════════════════════════════════════════════════════════════════════
// JOB HISTORY
// ═══════════════════════════════════════════════════════════════════════

async function loadHistory() {
  const listEl = document.getElementById('history-list');
  const emptyEl = document.getElementById('history-empty');
  if (!listEl) return;

  listEl.innerHTML = QavaUI.loadingState('Loading job history…');

  try {
    const res = await _apiFetch('/history');
    // A failed request must read as an error with a Retry, not as "no jobs yet".
    if (!res.ok) throw new Error(await _apiErr(res, 'Job history could not be loaded.'));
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
      const typeBadge   = job.job_type === 'impact_analysis' ? 'badge-impact' : job.job_type === 'video_analysis' ? 'badge-video' : job.job_type === 'fdd_generation' ? 'badge-fdd' : 'badge-testgen';
      const statusClass = isComplete ? 'status-complete' : isNoCases ? 'status-nocases' : isFailed ? 'status-failed' : 'status-running';
      const statusText  = isComplete ? 'Complete' : isNoCases ? '0 Cases' : isFailed ? 'Failed'
        : `${_pdCapFirst(job.status)}${job.progress ? ` · ${Math.round(job.progress)}%` : ''}`; // running: stage + real progress

      const created = fmtDateTime(job.created_at);
      const elapsed = formatElapsed(job.elapsed_seconds || 0);

      let statsHtml = '';
      if (isComplete && job.stats) {
        const s = job.stats;
        if (job.job_type === 'test_generation') {
          statsHtml = `<div class="history-stats"><span>${escapeHtml(String(s.test_cases_count || 0))} test cases</span><span>${escapeHtml(String(s.scenarios_count || 0))} scenarios</span><span>${escapeHtml(String(s.requirements_covered || 0))} req. covered</span></div>`;
        } else if (job.job_type === 'video_analysis') {
          statsHtml = `<div class="history-stats"><span>${escapeHtml(String(s.steps_count || 0))} steps</span><span>${escapeHtml(String(s.frames_analyzed || 0))} frames</span><span>${escapeHtml(String(s.oracle_module || ''))}</span></div>`;
        } else if (job.job_type === 'fdd_generation') {
          statsHtml = `<div class="history-stats"><span>${escapeHtml(String(s.functional_requirements_count || 0))} requirements</span><span>${escapeHtml(String(s.business_processes_count || 0))} processes</span><span>${escapeHtml(String(s.test_cases_count || 0))} test cases</span></div>`;
        } else if (job.job_type === 'impact_analysis') {
          statsHtml = `<div class="history-stats"><span>${escapeHtml(String(s.total_impacted_modules || 0))} modules</span><span>${escapeHtml(String(s.high_severity_count || 0))} high severity</span><span>Risk: ${escapeHtml(String(s.overall_risk || '?'))}</span></div>`;
        }
      }

      const params = job.params || {};
      if (isComplete && job.job_type === 'impact_analysis') {
        _iaRegisterHistoryRow(job.job_id, job.stats || null, 'history');
      }
      const dlHtml = isComplete ? `
        <div class="history-downloads">
          ${job.has_excel ? `<a href="#" data-dl="/download/${job.job_id}?format=excel" class="dl-link" title="Download Excel" aria-label="Download Excel">&#128229;</a>` : ''}
          ${job.has_word  ? `<a href="#" data-dl="/download/${job.job_id}?format=word"  class="dl-link" title="Download Word" aria-label="Download Word">&#128196;</a>` : ''}
          ${job.has_pdf   ? `<a href="#" data-dl="/download/${job.job_id}?format=pdf"   class="dl-link" title="Download PDF" aria-label="Download PDF">&#128462;</a>` : ''}
          ${job.has_json  ? `<a href="#" data-dl="/download/${job.job_id}?format=json"  class="dl-link" title="Download JSON" aria-label="Download JSON">{ }</a>` : ''}
          ${job.job_type === 'test_generation' ? `<button class="btn-ghost" onclick="tcModalOpen(${jsArg(job.job_id)}, 0)">View Test Cases</button>` : ''}
          ${job.job_type === 'impact_analysis' ? `<button class="btn-ghost ia-view-details-btn" data-job-id="${escapeHtml(job.job_id)}">View Details</button>` : ''}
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
            <span class="history-status ${statusClass}">${escapeHtml(statusText)}</span>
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
    _iaBindDelegatedClickOnce();

  } catch (err) {
    if (emptyEl) emptyEl.classList.add('hidden'); // never show "no jobs yet" next to an error
    listEl.innerHTML = QavaUI.errorState(err, { title: 'Could not load job history', retry: () => loadHistory() });
  }
}


// ═══════════════════════════════════════════════════════════════════════
// TEST CASE DETAIL MODAL
// ═══════════════════════════════════════════════════════════════════════
let _tcModalData = [];
let _tcModalIndex = 0;
let _tcJobId = '';
let _tcStepStatus = {};  // key: "jobId:tcIdx:stepIdx" → "pass"|"fail"|""
let _tcDetail = null;   // payload from the /detail route, when opened from the repository

async function tcModalOpen(jobId, tcIndex) {
  tcIndex = tcIndex || 0;
  _tcJobId = jobId;
  const modal = document.getElementById('tc-detail-modal');
  if (!modal) return;
  modal.classList.remove('hidden');
  document.body.style.overflow = 'hidden';

  // Show loading state
  const titleEl = document.getElementById('tc-modal-title');
  if (titleEl) titleEl.textContent = 'Loading\u2026';
  const tbody = document.getElementById('tc-steps-tbody');
  if (tbody) tbody.innerHTML = '<tr><td colspan="5" class="tc-loading-cell">Loading test cases\u2026</td></tr>';

  try {
    const res = await _apiFetch('/download/' + jobId + '?format=json');
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const text = await (await res.blob()).text();
    const data = JSON.parse(text);
    const cases = Array.isArray(data) ? data : (data.test_cases || data.scenarios || []);
    if (!cases.length) throw new Error('No test cases found in this job output.');
    _tcModalData = cases;
    _tcRender(tcIndex);
  } catch(err) {
    // Phase 7: 1,000+ of this project's test cases were linked in from the
    // Knowledge Graph's orphaned pool (scripts/link_kb_testcases_to_project.py)
    // rather than a real generate_test_cases job, so there's no downloadable
    // job output file to show step-by-step detail from — a real, expected
    // gap for that content, not a broken fetch. Recording a result (Pass/
    // Fail/Blocked/Run) from the Test Management table works regardless,
    // since that only needs the KG entity's tc_id/job_id, not this file.
    const isLegacyLinkedCase = String(jobId).startsWith('kb-import-');
    if (titleEl) titleEl.textContent = isLegacyLinkedCase ? 'No step detail available' : 'Error';
    const message = isLegacyLinkedCase
      ? 'This test case was linked in from the Knowledge Graph rather than a generation job, so step-by-step detail isn’t available. Use Pass / Fail / Blocked / Run from the Test Management table to record a result.'
      : escapeHtml(err.message);
    if (tbody) tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:' + (isLegacyLinkedCase ? 'var(--ib-text-2)' : 'var(--ib-red)') + ';padding:24px">' + message + '</td></tr>';
  }
}

function _tcRender(idx) {
  _tcModalIndex = Math.max(0, Math.min(idx, _tcModalData.length - 1));
  const tc = _tcModalData[_tcModalIndex];
  if (!tc) return;

  const tcId   = tc.tc_id || tc.id || ('TC-' + (_tcModalIndex + 1));
  const tcName = tc.tc_name || tc.name || tc.scenario || tc.test_case_name || 'Test Case';
  const module = tc.module || tc.oracle_module || '';
  const release = tc.oracle_release || tc.release || '';
  const role   = tc.user_role || '';
  const testType = tc.test_type || tc.type || '';
  const priority = tc.priority || '';
  const precondition = tc.precondition || tc.preconditions || '';

  const eyebrow = document.getElementById('tc-modal-eyebrow');
  if (eyebrow) eyebrow.textContent = tcId + (module ? ' \u00b7 ' + module : '');
  const titleEl = document.getElementById('tc-modal-title');
  if (titleEl) titleEl.textContent = tcName;
  const metaEl = document.getElementById('tc-modal-meta');
  if (metaEl) metaEl.textContent = [module, release, role].filter(Boolean).join(' \u00b7 ');

  // Badges
  const typeColors = { Positive:'#15803d', Validation:'#ea1b3d', Boundary:'#b45309', Security:'#7c1fa8', Integration:'#1e40af' };
  const prioColors = { P1:'#ea1b3d', P2:'#b45309', P3:'#15803d', High:'#ea1b3d', Medium:'#b45309', Low:'#15803d' };
  let badges = '';
  if (testType) {
    const c = typeColors[testType] || 'var(--ib-text)';
    badges += '<span class="tc-badge" style="background:' + c + '20;color:' + c + ';border-color:' + c + '40">' + escapeHtml(testType) + '</span>';
  }
  if (priority) {
    const c = prioColors[priority] || 'var(--ib-text)';
    badges += '<span class="tc-badge" style="background:' + c + '20;color:' + c + ';border-color:' + c + '40">' + escapeHtml(priority) + '</span>';
  }
  if (precondition && precondition.length) badges += '<span class="tc-badge tc-badge-pre">Pre-conditions</span>';

  // Preconditions get their own readable list rather than a badge tooltip —
  // they are setup a tester has to actually perform before step 1.
  const preSection = document.getElementById('tc-preconditions-section');
  const preList = document.getElementById('tc-preconditions-list');
  if (preSection && preList) {
    const items = Array.isArray(precondition) ? precondition : (precondition ? [precondition] : []);
    preList.innerHTML = items.map(x => '<li>' + escapeHtml(String(x)) + '</li>').join('');
    preSection.classList.toggle('hidden', !items.length);
  }
  const badgesEl = document.getElementById('tc-modal-badges');
  if (badgesEl) badgesEl.innerHTML = badges;

  // Steps
  const steps = tc.steps || tc.test_steps || [];
  const tbody = document.getElementById('tc-steps-tbody');
  if (tbody) {
    if (!steps.length) {
      tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:var(--ib-text-2);padding:20px">No steps defined for this test case.</td></tr>';
    } else {
      tbody.innerHTML = steps.map(function(step, si) {
        const key = _tcJobId + ':' + _tcModalIndex + ':' + si;
        const status = _tcStepStatus[key] || '';
        // Generated Oracle test cases carry the navigation path, the UI element
        // and the per-step test data alongside the action — showing only the
        // action threw away most of what makes a step executable by a human.
        const actionText = escapeHtml(step.action || step.step || step.description || '');
        const navPath  = escapeHtml(step.navigation_path || step.navigation || '');
        const uiEl     = escapeHtml(step.ui_element || '');
        const stepData = escapeHtml(typeof step.test_data === 'object'
          ? JSON.stringify(step.test_data) : (step.test_data || ''));
        const action = actionText +
          (navPath  ? '<div class="tc-step-sub"><span>Path</span>' + navPath + '</div>' : '') +
          (uiEl     ? '<div class="tc-step-sub"><span>Element</span>' + uiEl + '</div>' : '') +
          (stepData ? '<div class="tc-step-sub"><span>Data</span>' + stepData + '</div>' : '');
        const expected = escapeHtml(step.expected_result || step.expected || step.expected_outcome || '');
        const actual   = escapeHtml(step._actual_result || '');
        const stepNum  = step.step_number || step.step_num || (si + 1);
        const rowClass = status === 'fail' ? ' tc-step-failed' : '';
        const passClass = status === 'pass' ? ' active' : '';
        const failClass = status === 'fail' ? ' active' : '';
        return '<tr class="tc-step-row' + rowClass + '">' +
          '<td class="tc-col-num">' + stepNum + '</td>' +
          '<td class="tc-col-action">' + action + '</td>' +
          '<td class="tc-col-expected">' + expected + '</td>' +
          '<td class="tc-col-actual"><input type="text" class="tc-actual-input" placeholder="Actual result\u2026" value="' + actual + '" oninput="tcActualInput(this,' + jsArg(key) + ',' + si + ')" /></td>' +
          '<td class="tc-col-status"><div class="tc-toggle-group">' +
            '<button class="tc-toggle-btn tc-pass' + passClass + '" onclick="tcToggleStep(' + jsArg(key) + ',\'pass\',this)" title="Pass">&#10003;</button>' +
            '<button class="tc-toggle-btn tc-fail' + failClass + '" onclick="tcToggleStep(' + jsArg(key) + ',\'fail\',this)" title="Fail">&#10005;</button>' +
          '</div></td>' +
        '</tr>';
      }).join('');
    }
  }

  // Test data
  const td = tc.test_data || tc.data_setup || '';
  const tdSection = document.getElementById('tc-test-data-section');
  const tdContent = document.getElementById('tc-test-data-content');
  if (tdSection && tdContent) {
    if (td) {
      tdContent.textContent = typeof td === 'object' ? JSON.stringify(td, null, 2) : String(td);
      tdSection.classList.remove('hidden');
    } else {
      tdSection.classList.add('hidden');
    }
  }

  // Expected result summary
  const erSection = document.getElementById('tc-expected-result-section');
  const erContent = document.getElementById('tc-expected-result-content');
  if (erSection && erContent) {
    const er = tc.expected_result || tc.overall_expected || '';
    if (er) {
      erContent.textContent = er;
      erSection.classList.remove('hidden');
    } else {
      erSection.classList.add('hidden');
    }
  }

  // Screenshot section - show if any failed step
  _tcUpdateScreenshotSection();

  // Execution History (Phase 5) — only when opened from a project context,
  // never for the plain job-array modal (no project to scope executions to).
  // The /detail route already returned this project's real records for this
  // case, so render from that rather than re-fetching the same rows.
  if (_tcDetail) _tcRenderRunHistory(_tcDetail.execution_summary);
  else if (window._tcProjectId) _tcLoadExecutionHistory(tcId);

  // Nav
  const counter = document.getElementById('tc-modal-counter');
  if (counter) counter.textContent = (_tcModalIndex + 1) + ' / ' + _tcModalData.length;
  const prevBtn = document.getElementById('tc-prev-btn');
  const nextBtn = document.getElementById('tc-next-btn');
  if (prevBtn) prevBtn.disabled = _tcModalIndex === 0;
  if (nextBtn) nextBtn.disabled = _tcModalIndex === _tcModalData.length - 1;
}

function tcModalClose() {
  const modal = document.getElementById('tc-detail-modal');
  if (modal) modal.classList.add('hidden');
  document.body.style.overflow = '';
  _tcModalData = [];
  _tcModalIndex = 0;
  _tcJobId = '';
  _tcDetail = null;
  window._tcProjectId = null;
  document.getElementById('tc-exec-history-section')?.classList.add('hidden');
}

// Entity-addressable entry point for the Test Repository. This used to open
// tcModalOpen(jobId), which reads step detail out of the generation job's
// downloaded OUTPUT FILE — but every test case seeded straight into the
// Knowledge Graph has a source_ref job id with no job_history row behind it,
// so that call 404'd and the modal showed "Error / HTTP 404" for the entire
// repository. It now reads the dedicated detail route, which joins the KG
// entity, its originating KB entry (steps) and the real execution records
// server-side. Same modal, same renderer — no second case-detail UI.
async function tcModalOpenForEntity(tcEntityId) {
  const projectId = window._pdCurrentProjectId;
  window._tcProjectId = projectId;

  const modal = document.getElementById('tc-detail-modal');
  if (!modal) return;
  modal.classList.remove('hidden');
  document.body.style.overflow = 'hidden';

  const titleEl = document.getElementById('tc-modal-title');
  if (titleEl) titleEl.textContent = 'Loading\u2026';
  const tbody = document.getElementById('tc-steps-tbody');
  if (tbody) tbody.innerHTML = '<tr><td colspan="5" class="tc-loading-cell">Loading test case\u2026</td></tr>';

  try {
    const res = await _apiFetch(
      `/api/copilot/projects/${projectId}/test-cases/${encodeURIComponent(tcEntityId)}/detail`
    );
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const d = await res.json();
    _tcJobId = d.job_id || '';
    _tcDetail = d;
    _tcModalData = [{
      tc_id:           d.tc_id,
      tc_name:         d.tc_name,
      module:          d.module,
      test_type:       d.test_type,
      priority:        d.priority,
      oracle_release:  d.oracle_release,
      preconditions:   d.preconditions,
      expected_result: d.expected_result,
      steps:           d.steps || [],
    }];
    _tcRender(0);
  } catch (err) {
    _tcDetail = null;
    if (titleEl) titleEl.textContent = 'Could not load this test case';
    if (tbody) {
      tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:var(--ib-action);padding:24px">' +
        escapeHtml(err.message) + '</td></tr>';
    }
  }
}

// Renders the run-history half of the detail modal from the /detail route's
// execution_summary: a headline strip (last result, when, pass/fail counts
// over every recorded run) plus the existing per-run table. Every figure is
// a count of real test_execution_records rows — an unrun case shows "Never
// run" and an empty table, never a zeroed-out chart implying a clean pass.
function _tcRenderRunHistory(summary) {
  const section = document.getElementById('tc-exec-history-section');
  const tbody = document.getElementById('tc-exec-history-tbody');
  if (!section || !tbody) return;
  section.classList.remove('hidden');

  const s = summary || {};
  const recent = (s.recent || []).slice().reverse();   // newest first for the table

  // Headline strip, injected once directly under the section title.
  let strip = document.getElementById('tc-run-strip');
  if (!strip) {
    strip = document.createElement('div');
    strip.id = 'tc-run-strip';
    strip.className = 'tc-run-strip';
    section.querySelector('.tc-section-title')?.insertAdjacentElement('afterend', strip);
  }
  const tone = { pass: 'pd-pill-pass', fail: 'pd-pill-fail', blocked: 'pd-pill-blocked' };
  const lastLabel = s.last_result
    ? `<span class="pd-pill ${tone[s.last_result] || 'pd-pill-neutral'}">${escapeHtml(s.last_result)}</span>`
    : '<span class="pd-pill pd-pill-neutral">Never run</span>';
  const lastWhen = s.last_executed ? fmtDateTime(s.last_executed) : '\u2014';
  // Oldest \u2192 newest, so the strip reads left-to-right like a timeline.
  const dots = (s.recent || []).map(r =>
    `<span class="tc-run-dot tc-run-${escapeHtml(r.result || 'unknown')}" title="${escapeHtml(
      (r.result || '') + ' \u00b7 ' + (r.executed_at ? fmtDateTime(r.executed_at) : '')
    )}"></span>`).join('');

  strip.innerHTML =
    `<div class="tc-run-cell"><span class="tc-run-k">Last result</span><span class="tc-run-v">${lastLabel}</span></div>` +
    `<div class="tc-run-cell"><span class="tc-run-k">Last run</span><span class="tc-run-v">${escapeHtml(lastWhen)}</span></div>` +
    `<div class="tc-run-cell"><span class="tc-run-k">Recorded runs</span><span class="tc-run-v">${s.executed || 0}</span></div>` +
    `<div class="tc-run-cell"><span class="tc-run-k">Passed / failed</span><span class="tc-run-v">${s.passed || 0} / ${s.failed || 0}</span></div>` +
    (dots ? `<div class="tc-run-cell tc-run-cell-wide"><span class="tc-run-k">Last ${(s.recent || []).length} runs</span><span class="tc-run-dots">${dots}</span></div>` : '');

  if (!recent.length) {
    tbody.innerHTML = '<tr><td colspan="7" style="padding:8px;color:var(--ib-text-2)">No executions recorded for this test case yet.</td></tr>';
    return;
  }
  tbody.innerHTML = recent.map(r => {
    const date = r.executed_at ? fmtDateTime(r.executed_at) : '\u2014';
    const evidence = r.run_id
      ? `<a href="#" onclick="execRunDetail(${jsArg(r.run_id)});return false">View</a>`
      : '\u2014';
    return `<tr>
      <td>${escapeHtml(date)}</td>
      <td>${escapeHtml(r.test_cycle || '\u2014')}${r.environment ? `<br><small style="color:var(--ib-text-2)">${escapeHtml(r.environment)}</small>` : ''}</td>
      <td><span class="pd-pill pd-pill-neutral">${escapeHtml(r.source === 'automated' ? 'Automated' : 'Manual')}</span></td>
      <td><span class="pd-pill ${tone[r.result] || 'pd-pill-neutral'}">${escapeHtml(r.result || '\u2014')}</span></td>
      <td>${r.duration_s == null ? '\u2014' : (r.duration_s >= 60 ? Math.floor(r.duration_s / 60) + 'm ' + String(Math.round(r.duration_s % 60)).padStart(2, '0') + 's' : Math.round(r.duration_s) + 's')}</td>
      <td>${escapeHtml(r.executed_by_name || '\u2014')}</td>
      <td>${evidence}</td>
    </tr>`;
  }).join('');
}

async function _tcLoadExecutionHistory(tcId) {
  const section = document.getElementById('tc-exec-history-section');
  const tbody = document.getElementById('tc-exec-history-tbody');
  if (!section || !tbody || !window._tcProjectId) return;
  section.classList.remove('hidden');
  tbody.innerHTML = `<tr><td colspan="7">${QavaUI.loadingState('Loading…')}</td></tr>`;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${window._tcProjectId}/executions?job_id=${encodeURIComponent(_tcJobId)}&tc_id=${encodeURIComponent(tcId)}`);
    if (!res.ok) throw new Error(`Failed to load execution history (${res.status})`);
    const data = await res.json();
    const records = data.records || [];
    if (!records.length) {
      tbody.innerHTML = '<tr><td colspan="7" style="padding:8px;color:var(--ib-text-2)">No executions recorded for this test case yet.</td></tr>';
      return;
    }
    const resultPill = { pass: 'pd-pill-pass', fail: 'pd-pill-fail', blocked: 'pd-pill-blocked' };
    tbody.innerHTML = records.map(r => {
      const date = r.executed_at ? fmtDateTime(r.executed_at) : '—';
      const source = r.source === 'automated' ? 'Automated' : 'Manual';
      const env = r.run_environment || '—';
      const evidence = r.run_id ? `<a href="#" onclick="execRunDetail(${jsArg(r.run_id)});return false">View</a>` : '—';
      return `<tr>
        <td>${escapeHtml(date)}</td>
        <td>${escapeHtml(env)}</td>
        <td><span class="pd-pill pd-pill-neutral">${escapeHtml(source)}</span></td>
        <td><span class="pd-pill ${resultPill[r.result] || 'pd-pill-neutral'}">${escapeHtml(r.result)}</span></td>
        <td>—</td>
        <td>${escapeHtml(r.source === 'automated' ? (document.getElementById('sidebar-user-name')?.textContent || '—') : (r.executed_by_name || '—'))}</td>
        <td>${evidence}</td>
      </tr>`;
    }).join('');
  } catch (e) {
    tbody.innerHTML = `<tr><td colspan="7">${QavaUI.errorState(e, { title: 'Could not load the execution history', retry: () => _tcLoadExecutionHistory(tcId) })}</td></tr>`;
  }
}

function tcModalNav(delta) {
  _tcRender(_tcModalIndex + delta);
}

function tcToggleStep(key, state, btn) {
  const current = _tcStepStatus[key] || '';
  _tcStepStatus[key] = (current === state) ? '' : state;
  const row = btn.closest('tr');
  if (row) {
    row.querySelectorAll('.tc-toggle-btn').forEach(function(b){ b.classList.remove('active'); });
    if (_tcStepStatus[key]) btn.classList.add('active');
    row.classList.toggle('tc-step-failed', _tcStepStatus[key] === 'fail');
  }
  _tcUpdateScreenshotSection();
}

function tcActualInput(input, key, stepIdx) {
  if (_tcModalData[_tcModalIndex]) {
    const steps = _tcModalData[_tcModalIndex].steps || _tcModalData[_tcModalIndex].test_steps || [];
    if (steps[stepIdx]) steps[stepIdx]._actual_result = input.value;
  }
}

function _tcUpdateScreenshotSection() {
  const prefix = _tcJobId + ':' + _tcModalIndex + ':';
  const hasFailed = Object.keys(_tcStepStatus).some(function(k){ return k.startsWith(prefix) && _tcStepStatus[k] === 'fail'; });
  const section = document.getElementById('tc-screenshot-section');
  if (section) section.classList.toggle('hidden', !hasFailed);
}

// ═══════════════════════════════════════════════════════════════════════
// VIDEO TEST CAPTURE
// ═══════════════════════════════════════════════════════════════════════

let vcJobId = null;
let vcPollInterval = null;
let vcPollCount = 0;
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
  const visionDefault = PROVIDER_VISION_MODELS[p] || PROVIDER_MODELS[p] || 'gpt-4o';
  if (modelInput) modelInput.placeholder = `e.g. ${visionDefault} (leave blank for default)`;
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
  const hasKey = _hasSavedKey('vc');
  const isEnterprise = getPortalMode() === 'enterprise';
  btn.disabled = !vcSelectedFile || (!isEnterprise && !hasKey) || !!vcPollInterval;
  const note = document.getElementById('vc-generate-note');
  if (note) {
    if (!vcSelectedFile) note.textContent = isEnterprise ? 'Upload a video to begin' : 'Upload a video and enter your API key to begin';
    else if (!isEnterprise && !hasKey) note.textContent = 'Enter your API key to begin';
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
  const isEnterprise = getPortalMode() === 'enterprise';
  const apiKey = isEnterprise ? null : document.getElementById('vc-api-key').value.trim();
  if (!isEnterprise && !apiKey) { _needApiKey('vc'); return; }

  // Clear any previous error
  const errEl = document.getElementById('vc-error-message');
  if (errEl) errEl.textContent = '';

  const provider = document.getElementById('vc-provider').value;
  const formData = new FormData();
  formData.append('file', vcSelectedFile);
  if (!isEnterprise) {
    formData.append('api_key', apiKey);
    formData.append('provider', provider);
    formData.append('model', document.getElementById('vc-model').value.trim());
  }
  formData.append('frame_interval', document.getElementById('vc-interval').value);
  formData.append('max_frames', document.getElementById('vc-maxframes').value);
  const vcProjectId = (document.getElementById('vc-project-select') || {}).value || '';
  if (vcProjectId) formData.append('project_id', vcProjectId);

  document.getElementById('vc-analyze-btn').disabled = true;
  document.getElementById('vc-analyze-btn-text').textContent = 'Uploading...';

  const uploadUrl = isEnterprise ? '/enterprise/video' : '/video/upload';
  try {
    const res = await _apiFetch(uploadUrl, { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Upload failed (${res.status})`);
    vcJobId = data.job_id;
    vcStartProgress();
  } catch (err) {
    _showCards('vc', 'error');
    document.getElementById('vc-error-message').textContent = err.message;
  }
}

function vcStartProgress() {
  vcStopAll(); // Prevent orphaned intervals
  vcElapsedSecs = 0;
  _showCards('vc', 'progress');
  ['vc-pstep-extracting','vc-pstep-analyzing','vc-pstep-consolidating','vc-pstep-building'].forEach(id => _setStep(id, null));
  const vcBar = document.getElementById('vc-progress-bar');
  if (vcBar) vcBar.style.width = '0%';
  const vcPctEl = document.getElementById('vc-progress-pct');
  if (vcPctEl) vcPctEl.textContent = '0%';
  vcElapsedInterval = setInterval(() => {
    vcElapsedSecs++;
    const el = document.getElementById('vc-elapsed');
    if (el) el.textContent = formatElapsed(vcElapsedSecs);
  }, 1000);
  vcPollCount = 0;
  vcPollInterval = setInterval(vcPoll, 2000);
}

async function vcPoll() {
  if (!vcJobId) return;
  if (++vcPollCount > MAX_POLL_CYCLES) {
    vcStopAll(); _showCards('vc', 'error');
    document.getElementById('vc-error-message').textContent = 'Job is taking too long and may have stalled. Please try again.';
    return;
  }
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
  if (bar) {
    const current = parseFloat(bar.style.width) || 0;
    if (pct > current) bar.style.width = pct + '%';
  }
  const pctEl = document.getElementById('vc-progress-pct');
  if (pctEl) pctEl.textContent = pct + '%';
  const msgEl = document.getElementById('vc-progress-msg');
  if (msgEl) msgEl.textContent = data.message || '';

  if (pct >= 100) {
    ['vc-pstep-extracting','vc-pstep-analyzing','vc-pstep-consolidating','vc-pstep-building'].forEach(id => _setStep(id, 'done'));
  } else if (pct >= 80) {
    _setStep('vc-pstep-extracting', 'done'); _setStep('vc-pstep-analyzing', 'done'); _setStep('vc-pstep-consolidating', 'done'); _setStep('vc-pstep-building', 'active');
  } else if (pct >= 56) {
    _setStep('vc-pstep-extracting', 'done'); _setStep('vc-pstep-analyzing', 'done'); _setStep('vc-pstep-consolidating', 'active');
  } else if (pct >= 21) {
    _setStep('vc-pstep-extracting', 'done'); _setStep('vc-pstep-analyzing', 'active');
  } else {
    _setStep('vc-pstep-extracting', 'active');
  }
}

async function vcShowResults(data) {
  _markBackgroundResult('video');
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
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #ebe1d1;width:40px;color:#676775;font-weight:600;">#</th>
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #ebe1d1;width:55px;color:#676775;font-weight:600;">Time</th>
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #ebe1d1;color:#676775;font-weight:600;">Action</th>
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #ebe1d1;color:#676775;font-weight:600;">UI Element</th>
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #ebe1d1;color:#676775;font-weight:600;">Test Data</th>
          <th style="padding:8px 10px;text-align:left;border-bottom:2px solid #ebe1d1;color:#676775;font-weight:600;">Expected Result</th>
        </tr>
      </thead>
      <tbody>`;

  steps.forEach((step, i) => {
    const bg = i % 2 === 0 ? '#fff' : '#f8f8fc';
    html += `<tr style="background:${bg};">
      <td style="padding:8px 10px;border-bottom:1px solid #f0f0f5;color:#ea1b3d;font-weight:700;">${step.step_no || i+1}</td>
      <td style="padding:8px 10px;border-bottom:1px solid #f0f0f5;color:#6b6762;font-size:11px;">${escapeHtml(step.timestamp || '')}</td>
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

// ── Job-finished notice ─────────────────────────────────────────────────────
// (Was a "Saved to Cross-Provider Training Pool … agent auto-trained" toast. That
// described a pipeline the portal does not have, so it is now a plain, true
// completion notice built only from the job's own stats.) Shown when the user is
// on another page, where nothing else tells them the job finished; on the job's
// own page the results card already does.
const _JOB_DONE_PAGE = { test_generation: 'testgen', impact_analysis: 'impact', video_analysis: 'video', fdd_generation: 'fdd' };

function _showTrainingToast(jobType, stats) {
  if (_currentPage === _JOB_DONE_PAGE[jobType]) return;
  const s = stats || {};
  let title = 'Job finished';
  let detail = '';
  if (jobType === 'impact_analysis') {
    title = 'Impact analysis finished';
    detail = [s.release_version, s.total_impacted_modules ? `${s.total_impacted_modules} modules impacted` : ''].filter(Boolean).join(' · ');
  } else if (jobType === 'test_generation') {
    title = 'Test generation finished';
    detail = [s.detected_module && s.detected_module !== 'Oracle Fusion' ? s.detected_module : '',
              s.test_cases_count ? `${s.test_cases_count} test cases` : ''].filter(Boolean).join(' · ');
  } else if (jobType === 'video_analysis') {
    title = 'Video analysis finished';
  } else if (jobType === 'fdd_generation') {
    title = 'FDD generation finished';
  }
  showToast(detail, 'success', { title, actionLabel: 'View results', onAction: () => navigateTo(_JOB_DONE_PAGE[jobType] || 'history') });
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
    kbEnsureProjectSelect();   // SEC-082 upload project selector
    if (_scopedAccount) await _kbScopeFacetsToProject();
    kbRenderStats(statsData, kbAllEntries);
    kbApplyFilters();
  } catch (e) {
    // KB load failure is non-fatal — silently ignore to avoid leaking error details
  }
  kbReviewLoad();  // refresh pending-approval badge alongside entries
}

// A single-project account's module filter lists only the modules its project implements,
// and an empty knowledge base reads as a traceability pointer rather than a prompt to generate.
async function _kbScopeFacetsToProject() {
  try {
    const pid = await _scopedSingleProjectId();
    if (!pid) return;
    const map = await _pdTcLookup_get(pid);
    const modules = [...new Set(Object.values(map).map(r => r.module).filter(Boolean))].sort();
    const sel = document.getElementById('kb-filter-module');
    if (sel && modules.length) sel.innerHTML = '<option value="">All Modules</option>' + modules.map(m => `<option>${escapeHtml(m)}</option>`).join('');
    const empty = document.getElementById('kb-empty');
    if (empty) empty.innerHTML = '<div style="font-weight:600;font-size:18px;margin-bottom:8px">Project knowledge is traced in the Process Map</div><div style="color:#625e5c;font-size:14px">Each test case links to the knowledge-base source it was built from. Open the Process Map to follow that traceability by module.</div>';
  } catch (e) { /* facets stay as they were */ }
}

// ── Release-over-Release Diff ────────────────────────────────────────────────

function releaseDiffToggle() {
  const panel = document.getElementById('release-diff-panel');
  if (!panel) return;
  panel.classList.toggle('hidden');
}

async function releaseDiffRun() {
  const from = document.getElementById('rd-from').value;
  const to = document.getElementById('rd-to').value;
  const out = document.getElementById('release-diff-results');
  if (!out) return;
  if (from === to) { out.innerHTML = '<div style="color:#dc2626;font-size:13px">Pick two different releases.</div>'; return; }
  out.innerHTML = '<div style="color:#625e5c;font-size:13px">Comparing…</div>';
  try {
    const res = await _apiFetch(`/api/impact/release-diff?from_release=${from}&to_release=${to}`);
    if (!res.ok) { out.innerHTML = '<div style="color:#dc2626;font-size:13px">Comparison failed.</div>'; return; }
    const d = await res.json();
    releaseDiffRender(d, out);
  } catch (e) {
    out.innerHTML = `<div style="color:#dc2626;font-size:13px">Comparison failed: ${escapeHtml(e.message)}</div>`;
  }
}

function releaseDiffRender(d, out) {
  const notes = (d.notes || []).map(n => `<div class="field-hint" style="color:#b45309;background:#fffbeb;padding:8px;border-radius:4px;margin-bottom:8px">&#9888; ${escapeHtml(n)}</div>`).join('');
  const vol = d.ingestion_volume || {};
  const volRows = Object.keys(vol).map(rel => `
    <tr><td>${escapeHtml(rel)}</td><td>${vol[rel].pages_fetched}</td><td>${vol[rel].chunks_created}</td><td>${vol[rel].kb_entries_saved}</td></tr>
  `).join('');
  const mc = d.module_coverage || {};
  const newDocs = (mc.modules_with_new_documentation || []);
  const droppedDocs = (mc.modules_no_longer_documented || []);
  const ai = d.ai_agents || {};
  const newAgents = ai[`new_agents_in_${d.release_b}`] || [];
  const removedAgents = ai[`agents_removed_from_${d.release_a}`] || [];
  const disc = d.discovered_agent_mentions || {};
  const dep = d.deprecation_signal || {};

  // Primary signal: the structured feature-catalog diff (real, QC'd register
  // counts) — this is the richest comparison the backend computes and was
  // previously not rendered at all, making a real diff look empty/broken.
  const fc = d.feature_catalog || {};
  let featureCatalogHtml = '';
  if (fc.available) {
    const counts = fc.counts || {};
    const ca = counts[d.release_a] || {};
    const cb = counts[d.release_b] || {};
    const countRows = `
      <tr><td>${escapeHtml(d.release_a)}</td><td>${ca.total ?? 0}</td><td>${ca.opt_in ?? 0}</td><td>${ca.mandatory ?? 0}</td><td>${(fc.ai_related_feature_count || {})[d.release_a] ?? 0}</td></tr>
      <tr><td>${escapeHtml(d.release_b)}</td><td>${cb.total ?? 0}</td><td>${cb.opt_in ?? 0}</td><td>${cb.mandatory ?? 0}</td><td>${(fc.ai_related_feature_count || {})[d.release_b] ?? 0}</td></tr>
    `;
    const newMods = fc.modules_new_in_b || [];
    const droppedMods = fc.modules_dropped_from_a || [];
    const changeTypes = fc[`${d.release_b}_change_types`] || {};
    const ctRow = Object.keys(changeTypes).length
      ? Object.entries(changeTypes).map(([ct, n]) => `${escapeHtml(ct)}: ${n}`).join(' &nbsp;&middot;&nbsp; ')
      : 'None';
    const MAX_SHOWN = 12;
    const modsPreview = arr => arr.length
      ? escapeHtml(arr.slice(0, MAX_SHOWN).join(', ')) + (arr.length > MAX_SHOWN ? ` &hellip; and ${arr.length - MAX_SHOWN} more` : '')
      : 'None';

    const moduleMismatch = !!fc.module_granularity_mismatch;
    featureCatalogHtml = `
      <div class="field-label">Feature Catalog (structured, QC'd Oracle register)</div>
      <table class="data-table" style="margin-bottom:10px"><thead><tr><th>Release</th><th>Total Features</th><th>Opt-in</th><th>Mandatory</th><th>AI-related</th></tr></thead><tbody>${countRows}</tbody></table>
      <div style="font-size:12px;margin-bottom:14px">
        ${moduleMismatch
          ? `<div style="color:#6b6762">Module-level new/dropped comparison skipped — ${escapeHtml(d.release_a)} and ${escapeHtml(d.release_b)} catalogs use different module granularity (see note above).</div>`
          : `<div><strong>New modules in ${escapeHtml(d.release_b)}:</strong> ${modsPreview(newMods)}</div>
             ${droppedMods.length ? `<div style="margin-top:4px"><strong>Modules dropped from ${escapeHtml(d.release_a)}:</strong> ${modsPreview(droppedMods)}</div>` : ''}`}
        <div style="margin-top:4px"><strong>${escapeHtml(d.release_b)} change types:</strong> ${ctRow}</div>
      </div>
    `;
  } else {
    featureCatalogHtml = `<div class="field-hint" style="margin-bottom:14px">No structured feature catalog ingested yet for one or both releases.</div>`;
  }

  out.innerHTML = `
    ${notes}
    <div style="font-weight:600;font-size:14px;margin-bottom:6px">${escapeHtml(d.release_a)} &rarr; ${escapeHtml(d.release_b)}</div>
    <div style="font-size:13px;color:#3a3842;margin-bottom:14px">${escapeHtml(d.summary || '')}</div>

    ${featureCatalogHtml}

    <div class="field-label">Ingestion Volume</div>
    <table class="data-table" style="margin-bottom:14px"><thead><tr><th>Release</th><th>Pages</th><th>Chunks</th><th>KB Entries</th></tr></thead><tbody>${volRows}</tbody></table>

    <div class="field-label">Module Documentation Changes</div>
    <div style="font-size:12px;margin-bottom:14px">
      <div><strong>New in ${escapeHtml(d.release_b)}:</strong> ${newDocs.length ? escapeHtml(newDocs.join(', ')) : 'None'}</div>
      ${droppedDocs.length ? `<div style="margin-top:4px"><strong>No longer documented:</strong> ${escapeHtml(droppedDocs.join(', '))}</div>` : ''}
    </div>

    <div class="field-label">AI Agents (curated registry)</div>
    <div style="font-size:12px;margin-bottom:6px">
      <div><strong>New in ${escapeHtml(d.release_b)}:</strong> ${newAgents.length ? escapeHtml(newAgents.map(a => a.agent_name).join(', ')) : 'None'}</div>
      ${removedAgents.length ? `<div style="margin-top:4px"><strong>Removed from ${escapeHtml(d.release_a)}:</strong> ${escapeHtml(removedAgents.join(', '))}</div>` : ''}
      ${ai.curated_registry_note ? `<div style="margin-top:4px;color:#6b6762">${escapeHtml(ai.curated_registry_note)}</div>` : ''}
    </div>

    <div class="field-label">Discovered Agent Mentions (rough signal)</div>
    <div style="font-size:12px;margin-bottom:6px">
      ${escapeHtml(d.release_a)}: ${disc[d.release_a] ?? 0} &nbsp;&middot;&nbsp; ${escapeHtml(d.release_b)}: ${disc[d.release_b] ?? 0}
      <div style="color:#6b6762;margin-top:2px">${escapeHtml(disc.caveat || '')}</div>
    </div>

    <div class="field-label">Deprecation Signal</div>
    <div style="font-size:12px">
      ${escapeHtml(d.release_a)}: ${dep[d.release_a] ?? 0} flagged chunks &nbsp;&middot;&nbsp; ${escapeHtml(d.release_b)}: ${dep[d.release_b] ?? 0} flagged chunks
      <div style="margin-top:2px">${escapeHtml(dep.interpretation || '')}</div>
    </div>
  `;
}

// ── SME Review Queue ─────────────────────────────────────────────────────────

let kbReviewEntries = [];

function kbReviewToggle() {
  const panel = document.getElementById('kb-review-panel');
  if (!panel) return;
  panel.classList.toggle('hidden');
  if (!panel.classList.contains('hidden')) kbReviewLoad();
}

async function kbReviewLoad() {
  try {
    const res = await _apiFetch('/api/kb/review-queue?include_cases=true');
    if (!res.ok) {
      // 403 = viewer role without approve permission — hide the button entirely
      if (res.status === 403) {
        const btn = document.getElementById('kb-review-toggle-btn');
        if (btn) btn.style.display = 'none';
      }
      return;
    }
    kbReviewEntries = await res.json();
    kbReviewRender();
  } catch (e) { /* non-fatal */ }
}

function kbReviewRender() {
  const badge = document.getElementById('kb-review-badge');
  if (badge) {
    badge.textContent = kbReviewEntries.length;
    badge.style.display = kbReviewEntries.length ? 'inline-block' : 'none';
  }
  const list = document.getElementById('kb-review-list');
  const empty = document.getElementById('kb-review-empty');
  if (!list) return;
  if (!kbReviewEntries.length) {
    list.innerHTML = '';
    if (empty) empty.classList.remove('hidden');
    return;
  }
  if (empty) empty.classList.add('hidden');
  list.innerHTML = kbReviewEntries.map((e, idx) => {
    const cases = e.test_cases || [];
    const caseRows = cases.map((tc, ci) => `
      <label style="display:flex;gap:8px;align-items:flex-start;padding:6px 8px;border-bottom:1px solid #f1f1f4;cursor:pointer;font-size:12px">
        <input type="checkbox" checked data-rq="${idx}" data-ci="${ci}" style="margin-top:2px">
        <span>
          <span style="font-weight:600;color:#2f2f39">${escapeHtml(tc.tc_name || '')}</span>
          <span style="color:#625e5c"> &middot; ${escapeHtml(tc.test_type || '')} &middot; ${(tc.steps || []).length} steps</span>
        </span>
      </label>`).join('');
    return `
    <div class="card" style="margin-bottom:10px;border:1px solid #ebe1d1" id="kb-review-entry-${idx}">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
        <div>
          <span style="font-weight:600;font-size:13px;color:#2f2f39">${escapeHtml(e.module || 'Unknown module')}</span>
          <span style="font-size:12px;color:#625e5c"> &middot; ${escapeHtml(e.release || '')} &middot; ${e.tc_count} cases
          ${e.duplicates_skipped ? ` &middot; ${e.duplicates_skipped} duplicates auto-skipped` : ''}
          ${e.source_filename ? ` &middot; ${escapeHtml(e.source_filename)}` : ''}</span>
          <div style="font-size:11px;color:#6b6762">${escapeHtml((e.created_at || '').slice(0, 16).replace('T', ' '))}</div>
        </div>
        <div style="display:flex;gap:8px">
          <button class="btn-outline" style="font-size:12px" onclick="kbReviewExpand(${idx})">&#9662; Cases</button>
          <button class="btn-primary" style="font-size:12px" onclick="kbReviewApprove(${idx})">&#10003; Approve Selected</button>
          <button class="btn-outline" style="font-size:12px;color:#dc2626;border-color:#dc2626" onclick="kbReviewReject(${idx})">&#10005; Reject</button>
        </div>
      </div>
      <div id="kb-review-cases-${idx}" class="hidden" style="margin-top:10px;max-height:320px;overflow-y:auto;border:1px solid #f1f1f4;border-radius:4px">
        ${caseRows}
      </div>
    </div>`;
  }).join('');
}

function kbReviewExpand(idx) {
  const el = document.getElementById(`kb-review-cases-${idx}`);
  if (el) el.classList.toggle('hidden');
}

async function kbReviewApprove(idx) {
  const entry = kbReviewEntries[idx];
  if (!entry) return;
  const boxes = document.querySelectorAll(`input[data-rq="${idx}"]`);
  const selected = [];
  boxes.forEach(b => {
    if (b.checked) {
      const tc = (entry.test_cases || [])[parseInt(b.dataset.ci, 10)];
      if (tc && tc.tc_name) selected.push(tc.tc_name);
    }
  });
  if (!selected.length) { showToast('Select at least one test case to approve.', 'warning'); return; }
  const notes = await uiPrompt({ title: 'Approve into the knowledge base',
    message: `Approving ${selected.length} of ${entry.tc_count} cases.`, inputLabel: 'Review notes (optional)',
    multiline: true, confirmLabel: 'Approve' });
  if (notes === null) return; // cancelled
  try {
    const res = await _apiFetch(`/api/kb/${entry.kb_id}/approve`, {
      method: 'POST',
      body: JSON.stringify({ notes: notes || '', approved_tc_names: selected }),
    });
    if (res.ok) { kbReviewLoad(); kbLoad(); }
    else showToast(await _apiErr(res, 'Approval failed.'), 'error');
  } catch (e) { showToast('Approval failed: ' + QavaUI.friendlyError(e), 'error'); }
}

async function kbReviewReject(idx) {
  const entry = kbReviewEntries[idx];
  if (!entry) return;
  const reason = await uiPrompt({ title: 'Reject this batch?', message: 'It will never enter the knowledge base.',
    inputLabel: 'Reason (optional)', multiline: true, confirmLabel: 'Reject' });
  if (reason === null) return; // cancelled
  try {
    const res = await _apiFetch(`/api/kb/${entry.kb_id}/reject`, {
      method: 'POST',
      body: JSON.stringify({ reason: reason || '' }),
    });
    if (res.ok) kbReviewLoad();
    else showToast(await _apiErr(res, 'Rejection failed.'), 'error');
  } catch (e) { showToast('Rejection failed: ' + QavaUI.friendlyError(e), 'error'); }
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
  window._kbShown = KB_PAGE_SIZE;   // a new filter starts from the top again
  kbRenderList(filtered);
}

// The list used to render every KB entry in one pass. With this deployment's
// entry count that produced a 91,533px page — tens of thousands of pixels of
// scroll, and a long main-thread block building the markup. Rendered in pages
// instead, matching how Test Management and Run History already page.
const KB_PAGE_SIZE = 24;
window._kbShown = KB_PAGE_SIZE;
window._kbLastFiltered = [];
function kbShowMore() {
  window._kbShown += KB_PAGE_SIZE;
  kbRenderList(window._kbLastFiltered);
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
  window._kbLastFiltered = entries;
  const total = entries.length;
  const shown = Math.min(window._kbShown, total);
  list.innerHTML = entries.slice(0, shown).map(e => {
    const meta = e.meta || {};
    const summary = e.summary || {};
    const isVA = e.entry_type === 'video_analysis';
    const isTG = e.entry_type === 'test_generation';
    const isTR = e.entry_type === 'training';
    const trainingType = (e.training_type || meta.training_type || '');
    const typeLabel = isTG ? 'Test Generation' : isVA ? 'Video Analysis' : isTR ? (trainingType === 'business_process' ? 'Business Process' : 'Training: Test Cases') : 'Impact Analysis';
    const typeCls = isTG ? 'badge-testgen' : isVA ? 'badge-video' : isTR ? 'badge-training' : 'badge-impact';
    const sourceBadge = e.source === 'auto_save'
      ? '<span class="kb-source-badge kb-source-auto" title="Saved automatically from a job you ran">AUTO-SAVED</span>'
      : '<span class="kb-source-badge kb-source-upload">UPLOADED</span>';

    const riskLevel = (meta.overall_risk || '').replace(/\s/g, '_');
    const modelShort = meta.model ? meta.model.replace('claude-','').replace('gpt-','').replace('gemini-','') : '';

    let statsHtml = '';
    if (isTG) {
      const usageCount = e.usage_count || 0;
      statsHtml = `<div class="history-stats">
        <span><strong>${summary.test_cases_count || 0}</strong> test cases</span>
        <span>${summary.requirements_count || 0} requirements</span>
        <span>${summary.positive_count || 0} pos / ${summary.negative_count || 0} validation / ${summary.boundary_count || 0} boundary</span>
        <span>${summary.elapsed_seconds ? summary.elapsed_seconds + 's' : ''}</span>
        <span title="Number of times the match engine reused or adapted this entry for a later job">${usageCount > 0 ? `&#9851; Reused ${usageCount}x` : 'Not yet reused'}</span>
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
            <span class="kb-action-priority kb-priority-${String(a.priority||'').replace(/[^A-Za-z0-9_-]+/g,'-')}">${escapeHtml(a.priority||'')}</span>
            <span>${escapeHtml(a.title||'')}</span>
            <span class="kb-action-cat">${escapeHtml(a.category||'')}</span>
          </div>`).join('')}
        </div>` : '';
      const regHtml = regAreas.length ? `
        <div class="kb-actions-section">
          <div class="kb-actions-title">Regression Test Areas</div>
          ${regAreas.map(r => `<div class="kb-action-item">
            <span class="kb-action-priority kb-priority-${String(r.priority||'').replace(/[^A-Za-z0-9_-]+/g,'-')}">${escapeHtml(r.priority||'')}</span>
            <span>${escapeHtml(r.area||'')}</span>
          </div>`).join('')}
        </div>` : '';
      statsHtml = `<div class="history-stats">
        <span><strong>${summary.total_impacted_modules || 0}</strong> modules impacted</span>
        <span>${summary.high_severity_count || 0} high severity</span>
        <span>${summary.breaking_changes || 0} breaking changes</span>
        ${meta.overall_risk ? `<span class="kb-risk-badge kb-risk-${escapeHtml(riskLevel)}">Risk: ${escapeHtml(meta.overall_risk)}</span>` : ''}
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
    const providerKey = String(meta.provider || '').replace(/[^a-z0-9_-]/gi, '');
    const providerDot = providerKey ? `<span class="provider-dot provider-dot-${providerKey}" title="${escapeHtml(meta.provider)}" style="display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--${providerKey}-color,#aaa);vertical-align:middle;margin-right:2px"></span>` : '';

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
            <button onclick="kbDelete(${jsArg(e.kb_id)})" class="kb-delete-btn" title="Delete">&#128465;</button>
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

  // Paging control lives after the grid, outside it, so the grid's own CSS
  // columns are not thrown off by a full-width child.
  let more = document.getElementById('kb-show-more');
  if (!more) {
    more = document.createElement('div');
    more.id = 'kb-show-more';
    more.style.cssText = 'margin-top:14px;text-align:center';
    list.parentNode.insertBefore(more, list.nextSibling);
  }
  more.innerHTML = shown < total
    ? `<button class="btn-secondary" onclick="kbShowMore()">Show ${Math.min(KB_PAGE_SIZE, total - shown)} more &middot; ${shown} of ${total} shown</button>`
    : (total > KB_PAGE_SIZE ? `<div style="font-size:12px;color:var(--ib-text-2)">All ${total} entries shown</div>` : '');
}

function kbDownloadTemplate() {
  if (!_authToken) return;
  _openDownload('/kb/template');
}

async function kbDelete(kbId) {
  if (!await uiConfirm({ title: 'Delete this entry?', message: 'It will be removed from the Knowledge Base. This cannot be undone.', confirmLabel: 'Delete', danger: true })) return;
  try {
    const res = await _apiFetch(`/kb/entries/${kbId}`, { method: 'DELETE' });
    if (res.ok) kbLoad();
    else showToast(await _apiErr(res, 'Delete failed.'), 'error');
  } catch (e) {
    showToast('Delete failed: ' + QavaUI.friendlyError(e), 'error');
  }
}

const KB_TYPE_CONFIG = {
  smart_extract:    { accept: '.pdf,.docx,.doc,.xlsx,.xls,.csv,.txt', hint: 'AI reads any format — extracts test cases, best practices, and navigator paths automatically', label: 'Any Document (PDF / Word / Excel / CSV)', smart: true },
  test_cases:       { accept: '.xlsx,.xls,.csv', hint: 'Excel/CSV columns: TC ID, Test Case Name, Test Type, Priority, Steps, Expected Result, Test Data', label: 'Excel / CSV File' },
  business_process: { accept: '.pdf,.docx,.doc,.txt', hint: 'Upload FDD, TDD, SOP, or any process document (PDF, Word, Text)', label: 'Process Document' },
  test_generation:  { accept: '.json', hint: 'Export from a previous test generation job (JSON format)', label: 'JSON Export File' },
  impact_analysis:  { accept: '.json', hint: 'Export from a previous impact analysis job (JSON format)', label: 'JSON Export File' },
};

// SEC-082: every KB upload is stored for one project (or, for platform
// administrators only, as an explicit global entry). The selector is built here
// so the upload form needs no markup change; it defaults to the project chosen
// in the top bar (window.QavaProjectContext). The server re-checks membership.
let _kbProjectSelectLoaded = false;
async function kbEnsureProjectSelect() {
  if (_kbProjectSelectLoaded) return;
  const moduleSel = document.getElementById('kb-upload-module');
  const moduleGroup = moduleSel && moduleSel.closest('.field-group');
  if (!moduleGroup || document.getElementById('kb-upload-project')) return;
  _kbProjectSelectLoaded = true;
  const group = document.createElement('div');
  group.className = 'field-group';
  const label = document.createElement('label');
  label.className = 'field-label';
  label.htmlFor = 'kb-upload-project';
  label.textContent = 'Project';
  const select = document.createElement('select');
  select.id = 'kb-upload-project';
  select.className = 'field-input';
  select.setAttribute('aria-describedby', 'kb-upload-project-hint');
  const hint = document.createElement('div');
  hint.id = 'kb-upload-project-hint';
  hint.className = 'field-hint';
  hint.textContent = 'The entry is used only for this project’s generation.';
  group.append(label, select, hint);
  moduleGroup.after(group);
  let projects = [];
  try {
    const res = await _apiFetch('/api/copilot/projects');
    if (res.ok) projects = await res.json();
  } catch (e) { projects = []; }
  (Array.isArray(projects) ? projects : []).forEach(p => {
    const opt = document.createElement('option');
    opt.value = String(p.id);
    opt.textContent = p.name || `Project ${p.id}`;
    select.appendChild(opt);
  });
  if (window._currentUserRole === 'super_admin') {
    const opt = document.createElement('option');
    opt.value = '';
    opt.textContent = 'All projects (global entry)';
    select.appendChild(opt);
  }
  if (!select.options.length) {
    const opt = document.createElement('option');
    opt.value = '';
    opt.textContent = 'No project available';
    select.appendChild(opt);
    select.disabled = true;
  }
  const current = window.QavaProjectContext && window.QavaProjectContext.get();
  if (current != null && [...select.options].some(o => o.value === String(current))) {
    select.value = String(current);
  }
}

function kbUploadTypeChanged() {
  kbEnsureProjectSelect();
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
  const uploadType = document.getElementById('kb-upload-type').value;
  const module = document.getElementById('kb-upload-module').value;
  const isSmartExtract = uploadType === 'smart_extract';

  if (statusEl) {
    statusEl.style.display = '';
    statusEl.style.color = '#625e5c';
    statusEl.textContent = isSmartExtract
      ? 'AI is reading and extracting knowledge from your document… (may take 20–40s)'
      : 'Uploading and processing...';
  }
  const btn = document.getElementById('kb-upload-btn');
  if (btn) btn.disabled = true;

  const formData = new FormData();
  formData.append('file', kbUploadFile);
  formData.append('module', module);
  // SEC-082: the project the entry belongs to. Empty = global (accepted by the
  // server for platform administrators only; anyone else gets a 422).
  await kbEnsureProjectSelect();
  const projectSel = document.getElementById('kb-upload-project');
  const projectId = projectSel ? projectSel.value
    : (window.QavaProjectContext && window.QavaProjectContext.get() != null ? String(window.QavaProjectContext.get()) : '');
  if (projectId) formData.append('project_id', projectId);

  try {
    let res, data;
    if (isSmartExtract) {
      res = await _apiFetch('/api/kb/smart-ingest', { method: 'POST', body: formData });
    } else {
      formData.append('entry_type', uploadType);
      res = await _apiFetch('/kb/upload', { method: 'POST', body: formData });
    }
    data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || 'Upload failed');

    let msg;
    if (isSmartExtract) {
      const tcs = data.test_case_count || 0;
      const bps = data.best_practices_count || 0;
      msg = `AI extracted ${tcs} test case(s) and ${bps} best practice(s) from '${kbUploadFile.name}' [${data.module || module}].`;
    } else {
      msg = data.test_case_count
        ? `Imported ${data.test_case_count} test cases — model will use these for future generation.`
        : data.message || 'Added to Knowledge Base.';
    }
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
  if (!ta || !ta.value.trim()) { showToast('Please fill in all required OCI fields first.', 'warning'); return; }
  const btn = document.getElementById(`${prefix}-oci-test-btn`);
  if (btn) { btn.disabled = true; btn.textContent = 'Testing...'; }
  try {
    const res = await _apiFetch('/test-oci-connection', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ oci_config: ta.value }),
    });
    const data = await res.json();
    showToast(res.ok ? (data.message || 'Connection successful.') : (data.detail || 'Connection failed.'), res.ok ? 'success' : 'error');
  } catch (e) {
    showToast('❌ Connection test failed: ' + e.message, 'error');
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

  const jiraMissing = [
    ['jira-url', jiraUrl, 'Enter your Jira site URL.'],
    ['jira-username', username, 'Enter your Jira username or email.'],
    ['jira-token', apiToken, 'Enter your Jira API token.'],
    ['jira-project', projectKey, 'Enter the Jira project key.'],
  ].filter(f => !f[1]);
  if (jiraMissing.length) {
    jiraMissing.forEach((f, i) => QavaUI.fieldError(f[0], f[2], { focus: i === 0 }));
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
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || 'Export failed');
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
let _batchPollCount = 0;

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
  if (!apiKey) { _needApiKey('tg'); return; }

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
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || 'Batch upload failed');
    _batchJobId = data.batch_id;
    _batchPollCount = 0;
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
  if (++_batchPollCount > MAX_POLL_CYCLES) {
    clearInterval(_batchPollTimer); _batchPollTimer = null;
    const progressEl = document.getElementById('tg-batch-progress');
    if (progressEl) progressEl.innerHTML = '<div class="error-msg">❌ Batch job is taking too long and may have stalled. Please try again.</div>';
    return;
  }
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
    <div style="margin-bottom:8px;font-size:13px;color:#3a3842">
      Processing batch: <strong>${completed}</strong> / <strong>${data.total}</strong> files
      ${data.failed ? `&nbsp;·&nbsp;<span style="color:#dc2626">${data.failed} failed</span>` : ''}
    </div>
    <div style="background:#ebe1d1;border-radius:6px;height:8px;overflow:hidden">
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
  _openDownload(`/batch/download/${_lastBatchId}`);
}

// ═══════════════════════════════════════════════════════════════════
// ── Notify Webhook — localStorage persistence ─────────────────────
// ═══════════════════════════════════════════════════════════════════

// VAPT-035: the remembered webhook is kept per signed-in user and removed at
// sign-out, so on a shared browser the next person's job notices never go to
// the previous person's webhook. The old un-scoped key is deleted on sight.
const _WEBHOOK_KEY_PREFIX = 'notify_webhook.u';
function _webhookKey() { return _currentUserId != null ? _WEBHOOK_KEY_PREFIX + _currentUserId : null; }
function _webhookFields() { return ['tg-webhook', 'ia-webhook'].map(id => document.getElementById(id)).filter(Boolean); }
function _webhookRestore() {
  let saved = '';
  try {
    localStorage.removeItem('notify_webhook');
    const key = _webhookKey();
    saved = (key && localStorage.getItem(key)) || '';
  } catch (_) { /* storage blocked */ }
  _webhookFields().forEach(el => { el.value = saved; });
}
function _webhookForget() {
  try {
    localStorage.removeItem('notify_webhook');
    const key = _webhookKey();
    if (key) localStorage.removeItem(key);
  } catch (_) { /* storage blocked */ }
  _webhookFields().forEach(el => { el.value = ''; });
}
document.addEventListener('DOMContentLoaded', () => {
  try { localStorage.removeItem('notify_webhook'); } catch (_) { /* storage blocked */ }
  const _saveWebhook = _debounce(val => {
    const key = _webhookKey();
    if (!key) return;
    try { if (val) localStorage.setItem(key, val); else localStorage.removeItem(key); } catch (_) { /* storage blocked */ }
  }, 500);
  _webhookFields().forEach(el => el.addEventListener('input', () => _saveWebhook(el.value)));
});

// ═══════════════════════════════════════════════════════════════════════
// NEXT GEN ANALYSIS
// ═══════════════════════════════════════════════════════════════════════

let ngSelectedFile = null;
let ngImpactJobId = null;
let ngTestJobId = null;
let ngImpactPollInterval = null;
let ngTestPollInterval = null;
let ngImpactPollCount = 0;
let ngTestPollCount = 0;
let ngStartTime = null;
let ngPhase1Time = null;
let ngPhase2Time = null;
let ngTestCaseCount = 0;
let ngImpactContext = '';  // impact summary passed to phase 2 as context

function ngSetView(view) {
  document.getElementById('ng-nextgen-view').classList.toggle('hidden', view !== 'nextgen');
  document.getElementById('ng-compare-view').classList.toggle('hidden', view !== 'compare');
  document.getElementById('ng-view-btn-nextgen').classList.toggle('active', view === 'nextgen');
  document.getElementById('ng-view-btn-compare').classList.toggle('active', view === 'compare');
}

function ngSetStep(step) {
  for (let i = 1; i <= 4; i++) {
    const el = document.getElementById(`ng-step-${i}`);
    if (!el) continue;
    el.classList.remove('active', 'done');
    if (i < step) el.classList.add('done');
    else if (i === step) el.classList.add('active');
  }
}

function ngSelectProvider(p) {
  _applyProviderUI('ng', p);
  ngUpdateButton();
}

function ngToggleKey() {
  const input = document.getElementById('ng-api-key');
  const btn = document.getElementById('ng-toggle-key-btn');
  if (input.type === 'password') { input.type = 'text'; btn.textContent = '🙈'; }
  else { input.type = 'password'; btn.innerHTML = '&#128065;'; }
}

function ngOnFileSelected(input) {
  if (input.files[0]) ngHandleFile(input.files[0]);
}

function ngHandleDrop(e) {
  e.preventDefault();
  document.getElementById('ng-drop-zone').classList.remove('drag-over');
  const file = e.dataTransfer.files[0];
  if (file) ngHandleFile(file);
}

function ngHandleFile(file) {
  const allowed = ['.pdf', '.docx', '.doc', '.xlsx', '.xls'];
  const ext = '.' + file.name.split('.').pop().toLowerCase();
  if (!allowed.includes(ext)) { showToast(`Unsupported type: ${ext}`, 'warning'); return; }
  if (file.size > MAX_FILE_SIZE_MB * 1024 * 1024) { showToast(`File too large (max ${MAX_FILE_SIZE_MB} MB).`, 'warning'); return; }
  ngSelectedFile = file;
  const icon = document.getElementById('ng-drop-icon');
  const text = document.getElementById('ng-drop-text');
  const sub  = document.getElementById('ng-drop-sub');
  const zone = document.getElementById('ng-drop-zone');
  if (icon) icon.innerHTML = _ICON_OK;
  if (text) text.textContent = escapeHtml(file.name);
  if (sub)  sub.textContent  = formatFileSize(file.size) + ' · click to change';
  if (zone) zone.classList.add('has-file');
  const clearRow = document.getElementById('ng-file-clear');
  if (clearRow) clearRow.classList.remove('hidden');
  ngUpdateButton();
}

function ngClearFile() {
  ngSelectedFile = null;
  const icon = document.getElementById('ng-drop-icon');
  const text = document.getElementById('ng-drop-text');
  const sub  = document.getElementById('ng-drop-sub');
  const zone = document.getElementById('ng-drop-zone');
  if (icon) icon.innerHTML = _ICON_UPLOAD;
  if (text) { text.innerHTML = 'Drop your FDD / TDD or <span class="drop-link">browse</span>'; }
  if (sub)  sub.innerHTML = 'PDF &middot; DOCX &middot; XLSX &mdash; up to 150 MB &mdash; or leave blank';
  if (zone) zone.classList.remove('has-file');
  const inp = document.getElementById('ng-file-input');
  if (inp) inp.value = '';
  const clearRow = document.getElementById('ng-file-clear');
  if (clearRow) clearRow.classList.add('hidden');
  ngUpdateButton();
}

function ngUpdateButton() {
  const btn = document.getElementById('ng-run-btn');
  if (!btn) return;
  const isEnterprise = getPortalMode() === 'enterprise';
  const hasKey = isEnterprise || _hasSavedKey('ng');
  const isRunning = !!ngImpactPollInterval || !!ngTestPollInterval;
  // File is now optional — only API key is required (in lite mode)
  btn.disabled = !hasKey || isRunning;
  const note = document.getElementById('ng-run-note');
  if (note) {
    if (!hasKey) note.textContent = 'Enter your API key to begin';
    else if (isRunning) note.textContent = 'Analysis in progress…';
    else if (!ngSelectedFile) note.textContent = 'Ready — will use AI knowledge for selected release & module';
    else note.textContent = 'Ready — document + AI knowledge will be used';
  }
}

function ngShowResultsArea() {
  document.getElementById('ng-state-idle').classList.add('hidden');
}

async function ngRunAnalysis() {
  const isEnterprise = getPortalMode() === 'enterprise';
  const apiKey = isEnterprise ? null : _getApiKey('ng');
  if (!isEnterprise && !apiKey) { _needApiKey('ng'); return; }

  // Reset state
  ngImpactJobId = null;
  ngTestJobId = null;
  ngTestCaseCount = 0;
  ngStartTime = Date.now();
  ngPhase1Time = Date.now();

  // Reset UI
  ['ng-impact-result-card','ng-tests-result-card','ng-metrics-bar','ng-error-card'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.classList.add('hidden');
  });

  document.getElementById('ng-state-idle').classList.add('hidden');
  document.getElementById('ng-progress-card').classList.remove('hidden');

  // Phase indicators
  _ngSetPhaseStatus(1, 'running', 'Running…');
  _ngSetPhaseStatus(2, 'waiting', 'Waiting…');

  document.getElementById('ng-progress-label').textContent = 'Analyzing release impact…';
  document.getElementById('ng-progress-sub').textContent = 'Phase 1 of 2';

  ngSetStep(2);

  const provider = document.getElementById('ng-provider').value;
  const formData = new FormData();
  if (!isEnterprise) {
    formData.append('api_key', apiKey);
    formData.append('provider', provider);
    formData.append('model', document.getElementById('ng-model').value.trim());
  }
  formData.append('oracle_release', document.getElementById('ng-release').value);
  formData.append('module', document.getElementById('ng-module').value);
  formData.append('release_text', '');

  document.getElementById('ng-run-btn').disabled = true;
  document.getElementById('ng-run-note').textContent = 'Phase 1 of 2: Analyzing impact…';

  const impactUrl = isEnterprise ? '/enterprise/impact' : '/impact/analyze';
  try {
    const res = await _apiFetch(impactUrl, { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Submit failed (${res.status})`);
    ngImpactJobId = data.job_id;
    ngImpactPollCount = 0;
    ngImpactPollInterval = setInterval(() => ngPollImpact(isEnterprise, apiKey), 2500);
  } catch (err) {
    ngShowError(err.message);
  }
}

function _ngSetPhaseStatus(phase, state, text) {
  const dot   = document.getElementById(`ng-phase-${phase}-dot`);
  const label = document.getElementById(`ng-phase-${phase}-status`);
  if (dot) {
    dot.classList.remove('ng-phase-active', 'ng-phase-done', 'ng-phase-waiting');
    if (state === 'running') dot.classList.add('ng-phase-active');
    else if (state === 'done') dot.classList.add('ng-phase-done');
    else dot.classList.add('ng-phase-waiting');
  }
  if (label) label.textContent = text;
}

async function ngPollImpact(isEnterprise, apiKey) {
  if (!ngImpactJobId) return;
  if (++ngImpactPollCount > MAX_POLL_CYCLES) {
    clearInterval(ngImpactPollInterval); ngImpactPollInterval = null;
    ngShowError('Phase 1 (Impact Analysis) timed out. The job may have stalled. Please try again.');
    return;
  }
  try {
    const res = await _apiFetch(`/status/${ngImpactJobId}`);
    if (!res.ok) return;
    const data = await res.json();
    if (data.status === 'complete') {
      clearInterval(ngImpactPollInterval); ngImpactPollInterval = null;
      _ngSetPhaseStatus(1, 'done', `Done (${Math.round((Date.now()-ngPhase1Time)/1000)}s)`);
      ngShowImpactResult(data);
      ngSetStep(3);
      ngPhase2Time = Date.now();
      document.getElementById('ng-progress-label').textContent = 'Generating targeted test cases…';
      document.getElementById('ng-progress-sub').textContent = 'Phase 2 of 2';
      document.getElementById('ng-run-note').textContent = 'Phase 2 of 2: Generating test cases…';
      _ngSetPhaseStatus(2, 'running', 'Running…');
      await ngPhase2TestGen(isEnterprise, apiKey);
    } else if (data.status === 'failed') {
      clearInterval(ngImpactPollInterval); ngImpactPollInterval = null;
      ngShowError(data.error_message || 'Impact analysis failed.');
    }
  } catch (_) {}
}

function ngShowImpactResult(data) {
  const card = document.getElementById('ng-impact-result-card');
  if (card) card.classList.remove('hidden');
  const stats = (data.result && data.result.params) ? data.result.params : (data.stats || data.result || {});
  const elapsed = Math.round((Date.now() - ngPhase1Time) / 1000);
  const impactCount = stats.impact_count || stats.total_impacts || stats.total_impacted_modules || '—';
  const riskLevel = stats.risk_level || stats.overall_risk || '—';
  const dlLink = data.job_id ? `<a class="ng-dl-inline" href="#" data-dl="/download/${data.job_id}?format=excel">&#8659; Download</a>` : '';
  const statsEl = document.getElementById('ng-impact-stats');
  if (statsEl) statsEl.innerHTML = `<div class="ng-stat-row"><span class="ng-stat-item"><strong>${impactCount}</strong> impacts</span><span class="ng-stat-dot">·</span><span class="ng-stat-item">Risk: <strong>${riskLevel}</strong></span><span class="ng-stat-dot">·</span><span class="ng-stat-item">${elapsed}s</span>${dlLink ? '<span class="ng-stat-dot">·</span>' + dlLink : ''}</div>`;
  const bodyEl = document.getElementById('ng-impact-body');
  const summary = stats.executive_summary || stats.summary || '';
  // Build impact context string to pass to phase 2 (gives test gen useful context)
  const release = document.getElementById('ng-release').value;
  const module = document.getElementById('ng-module').value;
  ngImpactContext = [
    `Oracle Release: ${release}`,
    `Module: ${module}`,
    summary ? `Impact Summary: ${summary}` : '',
    data.message ? `Details: ${data.message}` : '',
  ].filter(Boolean).join('\n');
  if (bodyEl) {
    if (summary) bodyEl.innerHTML = `<div class="ng-result-summary">${escapeHtml(summary)}</div>`;
    else bodyEl.innerHTML = `<p class="ng-result-empty-text">Impact analysis complete.${data.job_id ? ` <a href="#" data-dl="/download/${data.job_id}?format=excel" style="color:var(--ib-action)">Download full report</a>.` : ''}</p>`;
  }
}

async function ngPhase2TestGen(isEnterprise, apiKey) {
  const provider = document.getElementById('ng-provider').value;
  const release = document.getElementById('ng-release').value;
  const module = document.getElementById('ng-module').value;
  const formData = new FormData();

  let testUrl;
  if (ngSelectedFile) {
    // Document-based path (existing endpoints)
    formData.append('file', ngSelectedFile);
    if (!isEnterprise) {
      formData.append('api_key', apiKey);
      formData.append('provider', provider);
      formData.append('model', document.getElementById('ng-model').value.trim());
    }
    formData.append('doc_type', 'AUTO');
    testUrl = isEnterprise ? '/enterprise/generate' : '/upload';
  } else {
    // No file — use release-knowledge endpoint
    if (!isEnterprise) {
      formData.append('api_key', apiKey);
      formData.append('provider', provider);
      formData.append('model', document.getElementById('ng-model').value.trim());
    }
    formData.append('oracle_release', release);
    formData.append('module', module);
    formData.append('impact_context', ngImpactContext);
    testUrl = isEnterprise ? '/enterprise/nextgen/generate-from-release' : '/nextgen/generate-from-release';
  }

  try {
    const res = await _apiFetch(testUrl, { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Submit failed (${res.status})`);
    ngTestJobId = data.job_id;
    ngTestPollCount = 0;
    ngTestPollInterval = setInterval(ngPollTestGen, 2500);
  } catch (err) {
    _ngSetPhaseStatus(2, 'done', 'Failed');
    const errEl = document.getElementById('ng-tests-error');
    if (errEl) { errEl.classList.remove('hidden'); errEl.textContent = `Test generation failed: ${err.message}`; }
    ngSetStep(4);
    ngFinalise();
  }
}

async function ngPollTestGen() {
  if (!ngTestJobId) return;
  if (++ngTestPollCount > MAX_POLL_CYCLES) {
    clearInterval(ngTestPollInterval); ngTestPollInterval = null;
    ngShowError('Phase 2 (Test Generation) timed out. The job may have stalled. Please try again.');
    return;
  }
  try {
    const res = await _apiFetch(`/status/${ngTestJobId}`);
    if (!res.ok) return;
    const data = await res.json();
    if (data.status === 'complete') {
      clearInterval(ngTestPollInterval); ngTestPollInterval = null;
      _ngSetPhaseStatus(2, 'done', `Done (${Math.round((Date.now()-ngPhase2Time)/1000)}s)`);
      ngShowTestResult(data);
      ngSetStep(4);
      ngFinalise();
    } else if (data.status === 'failed') {
      clearInterval(ngTestPollInterval); ngTestPollInterval = null;
      _ngSetPhaseStatus(2, 'done', data.error === 'no_cases' ? '0 cases' : 'Failed');
      const card = document.getElementById('ng-tests-result-card');
      if (card) card.classList.remove('hidden');
      const errEl = document.getElementById('ng-tests-error');
      if (errEl) { errEl.classList.remove('hidden'); errEl.textContent = data.error === 'no_cases' ? 'No test cases could be generated for this document.' : (data.error_message || 'Test generation failed.'); }
      ngSetStep(4);
      ngFinalise();
    }
  } catch (_) {}
}

function ngShowTestResult(data) {
  const card = document.getElementById('ng-tests-result-card');
  if (card) card.classList.remove('hidden');
  const stats = (data.result && data.result.params) ? data.result.params : (data.stats || data.result || {});
  const elapsed = Math.round((Date.now() - ngPhase2Time) / 1000);
  ngTestCaseCount = stats.test_cases_count || stats.test_case_count || stats.total_test_cases || 0;
  const module = stats.module || stats.detected_module || '—';
  const dlLink = data.job_id ? `<a class="ng-dl-inline" href="#" data-dl="/download/${data.job_id}?format=excel">&#8659; Download</a>` : '';
  const statsEl = document.getElementById('ng-tests-stats');
  if (statsEl) statsEl.innerHTML = `<div class="ng-stat-row"><span class="ng-stat-item"><strong>${escapeHtml(String(ngTestCaseCount || '—'))}</strong> test cases</span><span class="ng-stat-dot">·</span><span class="ng-stat-item">Module: <strong>${escapeHtml(String(module || '—'))}</strong></span><span class="ng-stat-dot">·</span><span class="ng-stat-item">${elapsed}s</span>${dlLink ? '<span class="ng-stat-dot">·</span>' + dlLink : ''}</div>`;
  const bodyEl = document.getElementById('ng-tests-body');
  const summary = stats.executive_summary || stats.summary || '';
  if (bodyEl) {
    if (summary) bodyEl.innerHTML = `<div class="ng-result-summary">${escapeHtml(summary)}</div>`;
    else bodyEl.innerHTML = `<p class="ng-result-empty-text">Test cases generated.${data.job_id ? ` <a href="#" data-dl="/download/${data.job_id}?format=excel" style="color:var(--ib-action)">Download test suite</a>.` : ''}</p>`;
  }
}

function ngFinalise() {
  document.getElementById('ng-progress-card').classList.add('hidden');
  const totalTime = Math.round((Date.now() - ngStartTime) / 1000);
  const metricsBar = document.getElementById('ng-metrics-bar');
  if (metricsBar) {
    metricsBar.classList.remove('hidden');
    const timeEl = document.getElementById('ng-metric-time');
    if (timeEl) timeEl.textContent = formatElapsed(totalTime);
    const tcEl = document.getElementById('ng-metric-tc');
    if (tcEl) tcEl.textContent = ngTestCaseCount || '—';
  }
  document.getElementById('ng-run-btn').disabled = false;
  document.getElementById('ng-run-note').textContent = 'Complete — run again with a different document';
}

function ngShowError(message) {
  document.getElementById('ng-progress-card').classList.add('hidden');
  const errCard = document.getElementById('ng-error-card');
  if (errCard) errCard.classList.remove('hidden');
  const errMsg = document.getElementById('ng-error-message');
  if (errMsg) errMsg.textContent = message;
  document.getElementById('ng-run-btn').disabled = false;
  ngUpdateButton();
}

function ngReset() {
  if (ngImpactPollInterval) { clearInterval(ngImpactPollInterval); ngImpactPollInterval = null; }
  if (ngTestPollInterval) { clearInterval(ngTestPollInterval); ngTestPollInterval = null; }
  ngImpactJobId = null; ngTestJobId = null; ngImpactContext = '';
  ngClearFile();
  ngSetStep(1);
  ['ng-impact-result-card','ng-tests-result-card','ng-metrics-bar','ng-error-card','ng-progress-card'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.classList.add('hidden');
  });
  document.getElementById('ng-state-idle').classList.remove('hidden');
  document.getElementById('ng-run-btn').innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg> Run Next Gen Analysis`;
  ngUpdateButton();
}

function ngResetToIdle() {
  if (!ngImpactPollInterval && !ngTestPollInterval) ngReset();
}


// ══════════════════════════════════════════════════════════════
//  CONFIG WORKBOOK REVIEW  (cr prefix)
// ══════════════════════════════════════════════════════════════

let _crFile       = null;
let _crStartTime  = 0;
let _crElapsedInt = null;
let _crResult     = null;

// ── File selection ────────────────────────────────────────────

function crOnFileSelected(event) {
  const file = event.target.files[0];
  if (!file) return;
  _crSetSelectedFile(file);
}

// Shared by manual upload (crOnFileSelected), drag-and-drop, and the demo2
// sample-workbook picker (crSelectSampleWorkbook) — one place updates the
// selected-file UI state.
function _crSetSelectedFile(file) {
  _crFile = file;
  const info = document.getElementById('cr-file-info');
  info.textContent = `${file.name} — ${(file.size / 1024).toFixed(0)} KB`;
  info.classList.remove('hidden');
  document.getElementById('cr-drop-text').textContent = file.name;
  document.getElementById('cr-review-btn').disabled = false;
  document.getElementById('cr-btn-note').textContent = 'Ready to review';
}

// Demo2 sample-workbook picker — fetches a static pre-authored workbook and
// feeds it into the exact same selected-file state a manual upload would,
// so /api/review-config (and everything downstream) is unaffected. Only
// ever reachable from the demo2-gated picker UI (see
// _applyDemo2JourneyDefaults) — no new backend route.
async function crSelectSampleWorkbook(url, filename) {
  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const blob = await res.blob();
    const file = new File([blob], filename, {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });
    _crSetSelectedFile(file);
  } catch (e) {
    console.error('[crSelectSampleWorkbook]', e);
  }
}

// Drag-and-drop wiring
document.addEventListener('DOMContentLoaded', function() {
  const dz = document.getElementById('cr-drop-zone');
  if (!dz) return;
  dz.addEventListener('dragover', e => { e.preventDefault(); dz.classList.add('drag-over'); });
  dz.addEventListener('dragleave', () => dz.classList.remove('drag-over'));
  dz.addEventListener('drop', e => {
    e.preventDefault();
    dz.classList.remove('drag-over');
    const file = e.dataTransfer.files[0];
    if (file) crOnFileSelected({ target: { files: [file] } });
  });
});

// ── Start review ──────────────────────────────────────────────

async function crStartReview() {
  if (!_crFile) return;

  // Findings render on their own dedicated page, not inline under the
  // upload form — navigate there immediately so progress is visible from
  // the first tick, not just once results are ready.
  _doNavigate('config-results');

  document.getElementById('cr-results-state').classList.add('hidden');
  document.getElementById('cr-error-state').classList.add('hidden');
  document.getElementById('cr-progress-state').classList.remove('hidden');

  _crStartTime = Date.now();
  _crElapsedInt = setInterval(() => {
    document.getElementById('cr-elapsed').textContent =
      Math.round((Date.now() - _crStartTime) / 1000) + 's';
  }, 1000);

  // The real engine is deterministic (no LLM call) and answers in ~1-2s,
  // which read as suspiciously instant for a demo audience watching a
  // "reviewing..." screen. For scoped client-demo accounts ONLY
  // (_demoPacingEnabled) a ~30s floor paces scripted stage messages out; the
  // real request still fires immediately in parallel — only the UI
  // transition to results waits for whichever finishes last. Everyone else
  // sees one honest status and the result the moment it is ready (the stage
  // messages are a script, not real engine progress).
  const pace = _demoPacingEnabled();
  const MIN_DURATION_MS = pace ? 30000 : 0;
  _crSetProgress(10, pace ? 'Parsing workbook sheets...' : 'Reviewing the workbook...');
  const stageTimers = pace ? [
    setTimeout(() => _crSetProgress(28, 'Checking mandatory fields...'), 5000),
    setTimeout(() => _crSetProgress(48, 'Validating completeness...'), 11000),
    setTimeout(() => _crSetProgress(65, 'Mapping release impact...'), 17000),
    setTimeout(() => _crSetProgress(82, 'Generating test cases...'), 23000),
    setTimeout(() => _crSetProgress(94, 'Finalizing report...'), 27500),
  ] : [];
  const _clearStageTimers = () => stageTimers.forEach(clearTimeout);

  try {
    const form = new FormData();
    form.append('file', _crFile);
    form.append('module', document.getElementById('cr-module').value);
    form.append('oracle_release', document.getElementById('cr-oracle-release').value);
    form.append('release_notes', document.getElementById('cr-release-notes').value);
    form.append('generate_tests', document.getElementById('cr-gen-tests').checked ? 'true' : 'false');
    const crProjectId = (document.getElementById('cr-project-select') || {}).value || '';
    if (crProjectId) form.append('project_id', crProjectId);

    const fetchPromise = _apiFetch('/api/review-config', { method: 'POST', body: form })
      .then(async res => ({ res, data: await res.json() }));
    const minDelay = new Promise(resolve => setTimeout(resolve, MIN_DURATION_MS));
    const [{ res, data }] = await Promise.all([fetchPromise, minDelay]);

    _clearStageTimers();
    clearInterval(_crElapsedInt);
    const elapsed = Math.round((Date.now() - _crStartTime) / 1000);

    if (!res.ok || !data.success) {
      _crShowError(QavaUI.friendlyError(data.detail || data.error, 'The review could not be completed.'));
      return;
    }

    _crResult = data;
    _crSetProgress(100, 'Complete');
    setTimeout(() => _crShowResults(data, elapsed), 300);

  } catch (err) {
    _clearStageTimers();
    clearInterval(_crElapsedInt);
    _crShowError(err.message || 'Unexpected error.');
  }
}

function _crSetProgress(pct, msg) {
  document.getElementById('cr-progress-bar').style.width = pct + '%';
  document.getElementById('cr-progress-pct').textContent = pct + '%';
  document.getElementById('cr-progress-msg').textContent = msg;
  // Activate matching step indicator
  const steps = [
    { id: 'cr-step-parse',    threshold: 20 },
    { id: 'cr-step-validate', threshold: 55 },
    { id: 'cr-step-tests',    threshold: 85 },
  ];
  steps.forEach(s => {
    const el = document.getElementById(s.id);
    if (el) el.classList.toggle('active', pct >= s.threshold);
  });
}

// ── Show results ──────────────────────────────────────────────

function _crShowResults(data, elapsedSecs) {
  document.getElementById('cr-progress-state').classList.add('hidden');
  document.getElementById('cr-results-state').classList.remove('hidden');

  const v     = data.validation || {};
  const score = v.completeness_score || 0;
  const status = v.status || 'UNKNOWN';
  const scoreColor = score >= 80 ? '#15803d' : score >= 60 ? '#b45309' : '#b91c1c';
  const impact = data.impact;

  // Header meta
  document.getElementById('cr-results-title').textContent = data.filename || 'Config Workbook Report';
  document.getElementById('cr-results-time').textContent = elapsedSecs + 's';

  // Score badge in page header
  const badge = document.getElementById('cr-score-badge');
  if (badge) {
    badge.innerHTML = `<span style="font-size:20px;font-weight:700;color:${scoreColor}">${score}/100</span><span style="font-size:11px;opacity:.8">${status}</span>`;
    badge.style.display = 'flex';
    badge.style.gap = '4px';
    badge.style.alignItems = 'center';
    badge.style.padding = '6px 14px';
    badge.style.borderRadius = '6px';
    badge.style.background = score >= 80 ? '#dcfce7' : score >= 60 ? '#fef3c7' : '#fee2e2';
  }

  // Stat tiles — led with impact/risk, not test-case volume (see cr-exec-summary
  // above); the test-case count is still in the Excel/Word report and the
  // Full Config Report below, just not the headline story. Also surfaces
  // AI capabilities + new opt-in features up top, not just further down the
  // page, so they aren't missed on a quick scan.
  const impactRiskColor = !impact ? '#625e5c' : impact.overall_risk_level === 'HIGH' ? '#b91c1c' : impact.overall_risk_level === 'MEDIUM' ? '#b45309' : '#15803d';
  const rwn = data.release_whats_new;
  const aiAgentCount = rwn ? (rwn.ai_summary || {}).agent_count || 0 : null;
  const optInCount = rwn ? (rwn.counts || {}).opt_in || 0 : null;
  document.getElementById('cr-stats-grid').innerHTML = `
    <div class="stat-card"><div class="stat-value" style="color:${scoreColor}">${score}/100</div><div class="stat-label">Completeness</div><div style="font-size:10px;font-weight:700;color:${scoreColor};margin-top:2px;text-transform:uppercase;letter-spacing:.03em">${escapeHtml(status)}</div></div>
    <div class="stat-card"><div class="stat-value">${v.total_items || 0}</div><div class="stat-label">Config Items</div></div>
    <div class="stat-card"><div class="stat-value" style="color:${(v.tbd_count||0)>0?'#b45309':'#15803d'}">${v.tbd_count || 0}</div><div class="stat-label">Pending Decisions</div></div>
    <div class="stat-card"><div class="stat-value" style="color:${(v.high_risk_tbd_count||0)>0?'#b91c1c':'#15803d'}">${v.high_risk_tbd_count || 0}</div><div class="stat-label">High-Risk Pending Decisions</div></div>
    <div class="stat-card"><div class="stat-value" style="color:${impactRiskColor}">${impact ? (impact.high_risk_count || 0) : '—'}</div><div class="stat-label">High-Priority Areas Impacted</div></div>
    <div class="stat-card"><div class="stat-value" style="color:${aiAgentCount ? '#7c3aed' : '#625e5c'}">${aiAgentCount === null ? '—' : aiAgentCount}</div><div class="stat-label">AI Capabilities</div></div>
    <div class="stat-card"><div class="stat-value" style="color:${optInCount ? '#b45309' : '#625e5c'}">${optInCount === null ? '—' : optInCount}</div><div class="stat-label">New Opt-In Features</div></div>
  `;

  // Issues
  const issues = v.issues || [];
  const issuesBox = document.getElementById('cr-issues-box');
  if (issues.length) {
    document.getElementById('cr-issues-list').innerHTML =
      issues.map(i => `<li>${escapeHtml(i)}</li>`).join('');
    issuesBox.classList.remove('hidden');
  } else {
    issuesBox.classList.add('hidden');
  }

  // Field-check coverage honesty flag (knowledge-layer Phase 2) — makes the
  // difference between "verified clean" and "never checked" visible instead
  // of both looking identical, which was the whole point of adding the flag.
  const covEl = document.getElementById('cr-coverage-badge');
  if (covEl) {
    const cov = v.field_check_coverage;
    if (cov === 'verified') {
      covEl.style.cssText = 'background:#f0fdf4;border:1px solid #bbf7d0;color:#166534;border-radius:4px;padding:6px 12px;margin-bottom:10px;font-size:11px';
      covEl.innerHTML = '&#10003; Every module in this workbook was checked against a verified mandatory-field catalog.';
      covEl.classList.remove('hidden');
    } else if (cov === 'partial') {
      covEl.style.cssText = 'background:#fffbeb;border:1px solid #fde68a;color:#92400e;border-radius:4px;padding:6px 12px;margin-bottom:10px;font-size:11px';
      covEl.innerHTML = `&#9888; Not fully verified — no field catalog entry for: ${escapeHtml((v.field_catalog_unmatched_modules || []).join(', '))}. Those sheets were NOT checked for completeness.`;
      covEl.classList.remove('hidden');
    } else if (cov === 'unverified') {
      covEl.style.cssText = 'background:#fef2f2;border:1px solid #fecaca;color:#991b1b;border-radius:4px;padding:6px 12px;margin-bottom:10px;font-size:11px';
      covEl.innerHTML = '&#10007; No module in this workbook matched a verified field catalog — completeness score above is not a reliable signal.';
      covEl.classList.remove('hidden');
    } else {
      covEl.classList.add('hidden');
    }
  }

  // High-risk TBD items
  const hrItems = v.high_risk_tbd_items || [];
  const hrBox = document.getElementById('cr-highrisk-box');
  if (hrItems.length) {
    document.getElementById('cr-highrisk-list').innerHTML = hrItems.map(i =>
      `<li><strong>${escapeHtml(i.parameter)}</strong> <span style="color:var(--ib-text-2);font-size:12px">(Sheet: ${escapeHtml(i.sheet)})</span></li>`
    ).join('');
    hrBox.classList.remove('hidden');
  } else {
    hrBox.classList.add('hidden');
  }

  // Release impact — always shown (analysis always runs now)
  const impactBox = document.getElementById('cr-impact-box');
  if (impact) {
    const risk      = impact.overall_risk_level || 'LOW';
    const riskEmoji = risk === 'HIGH' ? '🔴' : risk === 'MEDIUM' ? '🟡' : '🟢';
    const riskColor = risk === 'HIGH' ? '#b91c1c' : risk === 'MEDIUM' ? '#b45309' : '#15803d';
    const rn        = impact.release_notes_provided;

    const releaseTag = impact.oracle_release || data.oracle_release || '26B';
    let html = `<div style="font-weight:700;font-size:13px;color:${riskColor};margin-bottom:10px">
      ${riskEmoji} Configuration Risk: ${risk} &nbsp;·&nbsp;
      Release <span style="background:#1e3c78;color:#fff;border-radius:4px;padding:1px 6px;font-size:11px">${escapeHtml(releaseTag)}</span> &nbsp;·&nbsp;
      ${impact.impacted_items_count||0} configuration items affected &nbsp;·&nbsp;
      ${impact.high_risk_count||0} high-priority areas
      ${rn ? ' &nbsp;·&nbsp; <span style="color:#0ea5e9">📋 Release notes applied</span>' : ''}
    </div>`;

    // Cross-feature signal (knowledge-layer Phase 4b) — surfaces a real
    // Release Impact Analyzer finding for this module, if one was saved.
    // Backend has produced impact.cross_feature_banner since that phase;
    // this is the first UI surface for it.
    if (impact.cross_feature_banner) {
      html += `<div style="background:#eff6ff;border:1px solid #bfdbfe;border-radius:6px;padding:8px 12px;margin-bottom:12px;font-size:11px;color:#1e40af">
        &#128225; ${escapeHtml(impact.cross_feature_banner)}
      </div>`;
    }

    // Impacted areas grouped cards
    const areas = impact.impacted_areas || [];
    if (areas.length) {
      const highAreas = areas.filter(a => a.severity === 'HIGH');
      const medAreas  = areas.filter(a => a.severity !== 'HIGH');

      if (highAreas.length) {
        html += `<div style="margin-bottom:8px;font-weight:600;font-size:11px;text-transform:uppercase;color:#b91c1c;letter-spacing:.04em">⚠️ High-Priority Areas to Test (${highAreas.length})</div>`;
        html += `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:6px;margin-bottom:14px">`;
        highAreas.forEach(a => {
          html += `<div style="background:#fef2f2;border:1px solid #fca5a5;border-radius:6px;padding:8px 10px;min-width:0">
            <div style="font-weight:600;font-size:11px;color:#991b1b;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${escapeHtml(a.area)}</div>
            <div style="font-size:10px;color:#625e5c;margin-top:3px;line-height:1.4">${escapeHtml(a.test_focus)}</div>
            ${a.driven_by&&a.driven_by.length ? `<div style="font-size:10px;color:#6b6762;margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">Driven by: ${a.driven_by.map(escapeHtml).join(', ')}</div>` : ''}
          </div>`;
        });
        html += `</div>`;
      }

      if (medAreas.length) {
        html += `<div style="margin-bottom:8px;font-weight:600;font-size:11px;text-transform:uppercase;color:#b45309;letter-spacing:.04em">📋 Medium-Priority Areas (${medAreas.length})</div>`;
        html += `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:6px;margin-bottom:14px">`;
        medAreas.forEach(a => {
          html += `<div style="background:#fffbeb;border:1px solid #fcd34d;border-radius:6px;padding:8px 10px;min-width:0">
            <div style="font-weight:600;font-size:11px;color:#92400e;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${escapeHtml(a.area)}</div>
            <div style="font-size:10px;color:#625e5c;margin-top:3px;line-height:1.4">${escapeHtml(a.test_focus)}</div>
          </div>`;
        });
        html += `</div>`;
      }
    }

    // TBD risks
    const tbd = impact.tbd_risks || [];
    if (tbd.length) {
      html += `<div style="margin-bottom:6px;font-weight:600;font-size:11px;color:#625e5c">
        ⏳ TBD Items — Impact Unknown Until Decided (${tbd.length})</div>`;
      html += `<ul style="margin:0 0 10px 16px;padding:0;font-size:11px;color:#625e5c">` +
        tbd.slice(0,6).map(t => `<li><b>${escapeHtml(t.parameter)}</b> (${escapeHtml(t.sheet)})</li>`).join('') +
        `</ul>`;
    }

    // Recommendations
    const recs = impact.recommendations || [];
    if (recs.length) {
      html += `<div style="margin-bottom:5px;font-weight:600;font-size:11px;text-transform:uppercase;color:#1e3c78;letter-spacing:.04em">
        ✅ Recommendations</div>`;
      html += `<ul class="cr-issues-list">` +
        recs.map(r => `<li>${escapeHtml(r)}</li>`).join('') + `</ul>`;
    }

    document.getElementById('cr-impact-content').innerHTML = html;
    impactBox.classList.remove('hidden');
  } else {
    impactBox.classList.add('hidden');
  }

  _crRenderFeaturesAndAI(data.release_whats_new);
  _crLoadSuggestedSuite();

  // Full markdown report
  document.getElementById('cr-report-text').textContent = data.report || '';

  // Download bar — enable buttons when files are ready. No separate status
  // line any more (removed per product feedback — it just said "Ready to
  // download" next to two already-enabled buttons); a generation failure
  // still surfaces via the button itself staying disabled, with the error
  // in its title for a hover.
  const excelBtn  = document.getElementById('cr-download-excel-btn');
  const wordBtn   = document.getElementById('cr-download-word-btn');
  if (data.excel_file) {
    excelBtn.disabled = false;
    excelBtn.style.opacity = '1';
    excelBtn.style.cursor  = 'pointer';
  } else if (data.excel_error) {
    excelBtn.title = data.excel_error;
  }
  if (data.word_file) {
    wordBtn.disabled = false;
    wordBtn.style.opacity = '1';
    wordBtn.style.cursor  = 'pointer';
  } else if (data.word_error) {
    wordBtn.title = data.word_error;
  }
}

// ── Downloads ─────────────────────────────────────────────────

function crDownloadExcel() {
  if (!_crResult || !_crResult.excel_file) return;
  _openDownload(`/api/config-download?filename=${encodeURIComponent(_crResult.excel_file)}`, _crResult.excel_file);
}

function crDownloadWord() {
  if (!_crResult || !_crResult.word_file) return;
  _openDownload(`/api/config-download?filename=${encodeURIComponent(_crResult.word_file)}`, _crResult.word_file);
}

// ── New Features + New AI Capabilities ───────────────────────────
// Reuses core/release_whats_new.py's existing catalog (data/release_features/
// {release}.json + KNOWN_AI_AGENTS_BY_RELEASE) via data.release_whats_new —
// never fabricated, never a fresh LLM call. A release with no curated AI-agent
// entries shows an honest empty state instead of inventing one.

function _crRenderFeaturesAndAI(rwn) {
  const featBox = document.getElementById('cr-features-box');
  const aiBox = document.getElementById('cr-ai-capabilities-box');
  if (!featBox || !aiBox) return;

  if (!rwn || !rwn.available) {
    featBox.classList.add('hidden');
    aiBox.classList.add('hidden');
    return;
  }

  // Features, grouped by module, each in a collapsible <details> —
  // matches the existing "Full Config Report" collapsible pattern.
  const counts = rwn.counts || { total: 0, opt_in: 0, mandatory: 0 };
  let html = `<div style="font-weight:700;font-size:13px;margin-bottom:10px">
    Release <span style="background:#1e3c78;color:#fff;border-radius:4px;padding:1px 6px;font-size:11px">${escapeHtml(rwn.release)}</span> &nbsp;·&nbsp;
    ${counts.total} feature${counts.total === 1 ? '' : 's'} &nbsp;·&nbsp;
    <span style="color:#b45309">${counts.opt_in} opt-in</span> &nbsp;·&nbsp;
    <span style="color:#166534">${counts.mandatory} mandatory</span>
  </div>`;

  const modules = rwn.modules || {};
  const modNames = Object.keys(modules);
  if (!modNames.length) {
    html += `<div style="font-size:12px;color:var(--ib-text-2)">No catalogued features for this release yet.</div>`;
  } else {
    modNames.forEach(mod => {
      const feats = modules[mod];
      html += `<details style="margin-bottom:6px">
        <summary style="cursor:pointer;font-weight:600;font-size:12px;padding:4px 0">${escapeHtml(mod)} (${feats.length})</summary>
        <div style="display:flex;flex-direction:column;gap:6px;margin:6px 0 4px 4px">`;
      feats.forEach(f => {
        const optIn = !!f.opt_in_required;
        const badgeBg = optIn ? '#fef3c7' : '#dcfce7';
        const badgeColor = optIn ? '#92400e' : '#166534';
        const badgeLabel = optIn ? 'Opt-in' : 'Mandatory';
        const changeType = f.change_type ? f.change_type.charAt(0).toUpperCase() + f.change_type.slice(1) : '';
        html += `<div style="border:1px solid var(--border);border-radius:6px;padding:8px 10px">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">
            <div style="font-weight:600;font-size:12px">${escapeHtml(f.feature_name || '')}</div>
            <div style="display:flex;gap:4px;flex-shrink:0">
              ${changeType ? `<span style="font-size:10px;background:var(--gray-bg);color:var(--ib-text-2);border-radius:10px;padding:1px 8px">${escapeHtml(changeType)}</span>` : ''}
              <span style="font-size:10px;background:${badgeBg};color:${badgeColor};border-radius:10px;padding:1px 8px">${badgeLabel}</span>
            </div>
          </div>
          ${f.description ? `<div style="font-size:11.5px;color:var(--ib-text-2);margin-top:4px;line-height:1.4">${escapeHtml(f.description)}</div>` : ''}
          <div style="font-size:11px;color:#6b6762;margin-top:4px">
            Effort to enable: ${escapeHtml(f.effort || '—')}${f.how_to_enable ? ` &middot; ${escapeHtml(f.how_to_enable)}` : ''}
          </div>
        </div>`;
      });
      html += `</div></details>`;
    });
  }
  document.getElementById('cr-features-content').innerHTML = html;
  featBox.classList.remove('hidden');

  // AI capabilities
  const ai = rwn.ai_summary || {};
  const agents = ai.agents || [];
  let aiHtml = '';
  if (agents.length) {
    const carriedNote = ai.agents_carried_from
      ? ` &middot; carried forward from ${escapeHtml(ai.agents_carried_from)} — still available in ${escapeHtml(rwn.release)}`
      : ` introduced in ${escapeHtml(ai.release || rwn.release)}`;
    aiHtml += `<div style="font-size:12px;margin-bottom:8px">${agents.length} AI agent${agents.length === 1 ? '' : 's'}${carriedNote}${ai.ai_related_feature_count ? ` &middot; ${ai.ai_related_feature_count} additional AI-related feature(s) in the catalog` : ''}</div>`;
    aiHtml += `<div style="display:flex;flex-direction:column;gap:8px">`;
    agents.forEach(a => {
      const riskColor = a.risk_level === 'High' ? '#b91c1c' : a.risk_level === 'Medium' ? '#b45309' : '#15803d';
      aiHtml += `<div style="border:1px solid var(--border);border-radius:6px;padding:8px 10px">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">
          <div style="font-weight:600;font-size:12px">${escapeHtml(a.agent_name || '')} <span style="font-weight:400;color:var(--ib-text-2)">&middot; ${escapeHtml(a.module || '')}</span></div>
          ${a.risk_level ? `<span style="font-size:10px;color:${riskColor};font-weight:600;flex-shrink:0">${escapeHtml(a.risk_level)} risk</span>` : ''}
        </div>
        ${a.description ? `<div style="font-size:11.5px;color:var(--ib-text-2);margin-top:4px;line-height:1.4">${escapeHtml(a.description)}</div>` : ''}
        ${a.enablement ? `<div style="font-size:11px;color:#6b6762;margin-top:4px">Enablement: ${escapeHtml(a.enablement)}</div>` : ''}
      </div>`;
    });
    aiHtml += `</div>`;
  } else {
    aiHtml = `<div style="font-size:12px;color:var(--ib-text-2)">
      No curated AI-agent entries for ${escapeHtml(rwn.release)} yet${ai.ai_related_feature_count ? ` — though ${ai.ai_related_feature_count} feature(s) in the catalog are flagged AI-related` : ' in this release’s catalog'}.
    </div>`;
  }
  document.getElementById('cr-ai-capabilities-content').innerHTML = aiHtml;
  aiBox.classList.remove('hidden');
}

// ── Suggested Regression Suite (Demo2 journey) ──────────────────
// Reuses the existing automation-suites list + run endpoints (same ones the
// Automation page uses) — no new workflow, no new execution semantics.
// Demo2-only: every other account never sees this box.

async function _crLoadSuggestedSuite() {
  const box = document.getElementById('cr-suite-box');
  const triggerBox = document.getElementById('cr-trigger-suite-box');
  if (!box) return;
  if (!_isDemo2Account()) { box.classList.add('hidden'); if (triggerBox) triggerBox.classList.add('hidden'); return; }

  const projectId = (document.getElementById('cr-project-select') || {}).value || '';
  if (!projectId) { box.classList.add('hidden'); if (triggerBox) triggerBox.classList.add('hidden'); return; }

  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/automation-suites`);
    if (!res.ok) throw new Error();
    const suites = await res.json();
    if (!suites.length) throw new Error('no-real-suite');

    // The suite with the most members is the full regression pack — the one
    // that actually covers the impacted areas shown above.
    const suite = suites.reduce((a, b) => (b.test_count || 0) > (a.test_count || 0) ? b : a);

    document.getElementById('cr-suite-name').textContent = suite.name;
    document.getElementById('cr-suite-desc').textContent =
      `${suite.test_count || 0} tests · covers the impacted areas identified above`;
    document.getElementById('cr-suite-status').textContent = '';
    const btn = document.getElementById('cr-suite-run-btn');
    btn.disabled = false;
    btn.textContent = 'Run Suite';
    btn.onclick = () => crRunSuggestedSuite(projectId, suite.id, suite.name, suite.test_count || 0);
    box.classList.remove('hidden');
    if (triggerBox) triggerBox.classList.add('hidden');
  } catch (e) {
    // No real automation suite for this project yet — say so plainly (see
    // cr-trigger-suite-box). The portal never simulates a run.
    box.classList.add('hidden');
    if (triggerBox) {
      const count = (_crResult && (_crResult.test_cases_count || (_crResult.test_cases || []).length)) || 0;
      document.getElementById('cr-trigger-suite-desc').textContent = count
        ? `${count} test${count === 1 ? '' : 's'} generated from this review ${count === 1 ? 'has' : 'have'} not been executed. Create a regression suite for this project from an Impact Analysis result, then run it from Release coverage and comparison to get real results.`
        : 'Nothing has been executed. Create a regression suite for this project, then run it from Release coverage and comparison.';
      triggerBox.classList.remove('hidden');
    }
  }
}

// ── No automation suite linked to this project yet ───────────────────────
// An earlier version of this box simulated a run (a random 5-10 minute wait,
// then randomly generated pass/fail results). Those results never happened, so
// the simulation is gone: with no real suite there is nothing to execute, and
// the box says so and points at where a real suite is created. (Real suites
// run through crRunSuggestedSuite() / the Automation page.)

async function crRunSuggestedSuite(projectId, suiteId, suiteName, testCount) {
  const btn = document.getElementById('cr-suite-run-btn');
  if (!btn || btn.disabled) return;
  if (!await uiConfirm({ title: `Run "${suiteName}" now?`, message: `Tests in this suite: ${testCount}`, confirmLabel: 'Run suite' })) return;

  btn.disabled = true;
  btn.textContent = 'Starting…';
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/automation-suites/${suiteId}/run`, { method: 'POST' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Failed to start run (${res.status})`);
    btn.textContent = 'Run Started ✓';
    document.getElementById('cr-suite-status').textContent =
      `${data.test_count || testCount} test(s) queued. Track progress on the Automation page.`;
  } catch (e) {
    btn.disabled = false;
    btn.textContent = 'Run Suite';
    showToast(e.message, 'error');
  }
}

// ── Error + reset ─────────────────────────────────────────────

function _crShowError(msg) {
  clearInterval(_crElapsedInt);
  document.getElementById('cr-progress-state').classList.add('hidden');
  document.getElementById('cr-error-msg').textContent = msg;
  document.getElementById('cr-error-state').classList.remove('hidden');
}

function crReset() {
  clearInterval(_crElapsedInt);
  _crFile = null;
  _crResult = null;
  const fi = document.getElementById('cr-file-input');
  if (fi) fi.value = '';
  document.getElementById('cr-file-info').classList.add('hidden');
  document.getElementById('cr-drop-text').textContent = 'Drop your Oracle config workbook here';
  document.getElementById('cr-review-btn').disabled = true;
  document.getElementById('cr-btn-note').textContent = 'Upload a config workbook to begin';
  const badge = document.getElementById('cr-score-badge');
  if (badge) badge.style.display = 'none';
  // Demo2 defaults to 26D (see _applyDemo2JourneyDefaults) — every other
  // account keeps the existing 26B default.
  document.getElementById('cr-oracle-release').value = _isDemo2Account() ? '26D' : '26B';
  document.getElementById('cr-release-notes').value = '';
  document.getElementById('cr-gen-tests').checked = true;
  // Reset download bar
  ['cr-download-excel-btn','cr-download-word-btn'].forEach(id => {
    const b = document.getElementById(id);
    b.disabled = true; b.style.opacity = '.5'; b.style.cursor = 'not-allowed';
  });
  ['cr-results-state','cr-error-state','cr-progress-state'].forEach(id =>
    document.getElementById(id).classList.add('hidden'));
  document.getElementById('cr-idle-state').classList.remove('hidden');
  if (_currentPage === 'config-results') navigateTo('config');
}

// ════════════════════════════════════════════════════════════════════════════
// ── FDD GENERATOR MODULE ─────────────────────────────────────────────────────
// ════════════════════════════════════════════════════════════════════════════

// ── State ────────────────────────────────────────────────────────────────────
let fddFiles          = [];   // Array of File objects
let fddJobId          = null;
let fddPollTimer      = null;
let fddPollCount      = 0;
let fddCurrentData    = null;
let fddElapsedInt     = null;
let fddStartTime      = null;

const FDD_TEXT_EXT  = new Set(['.pdf','.docx','.doc','.txt','.md','.xlsx','.xls']);
const FDD_IMAGE_EXT = new Set(['.png','.jpg','.jpeg','.gif','.webp']);
const FDD_VIDEO_EXT = new Set(['.mp4','.mov','.avi','.webm','.mkv']);
const FDD_AUDIO_EXT = new Set(['.mp3','.wav','.m4a']);
const FDD_MAX_MB    = 200;

const FDD_STEPS = [
  'Uploading files',
  'Extracting content',
  'Synthesising FDD elements',
  'Generating document sections',
  'Building test cases',
  'Creating exports',
  'Complete',
];

// ── File type helpers ─────────────────────────────────────────────────────────

function _fddFileIcon(ext) {
  if (FDD_IMAGE_EXT.has(ext)) return '🖼';
  if (FDD_VIDEO_EXT.has(ext)) return '🎬';
  if (FDD_AUDIO_EXT.has(ext)) return '🔊';
  if (ext === '.pdf')         return '📄';
  if (ext === '.docx' || ext === '.doc') return '📝';
  if (ext === '.xlsx' || ext === '.xls') return '📊';
  return '📃';
}

function _fddFileExt(file) {
  return '.' + file.name.split('.').pop().toLowerCase();
}

function _fddAllowed(ext) {
  return FDD_TEXT_EXT.has(ext) || FDD_IMAGE_EXT.has(ext) || FDD_VIDEO_EXT.has(ext) || FDD_AUDIO_EXT.has(ext);
}

// ── Drop zone ─────────────────────────────────────────────────────────────────

function fddDragOver(e) {
  e.preventDefault();
  document.getElementById('fdd-drop-zone').classList.add('drag-over');
}

function fddDragLeave(e) {
  document.getElementById('fdd-drop-zone').classList.remove('drag-over');
}

function fddDrop(e) {
  e.preventDefault();
  document.getElementById('fdd-drop-zone').classList.remove('drag-over');
  _fddAddFiles(Array.from(e.dataTransfer.files));
}

function fddFilesSelected(input) {
  // input may be an HTMLInputElement (onchange="fddFilesSelected(this)") or FileList
  const files = input instanceof FileList ? input : (input.files || []);
  _fddAddFiles(Array.from(files));
  if (input instanceof HTMLInputElement) input.value = '';
}

function _fddAddFiles(incoming) {
  const errors = [];
  incoming.forEach(f => {
    const ext = _fddFileExt(f);
    if (!_fddAllowed(ext)) { errors.push(`${f.name}: unsupported type`); return; }
    if (f.size > FDD_MAX_MB * 1024 * 1024) { errors.push(`${f.name}: exceeds ${FDD_MAX_MB} MB limit`); return; }
    if (fddFiles.some(x => x.name === f.name && x.size === f.size)) return; // dedupe
    fddFiles.push(f);
  });
  if (errors.length) showToast('Some files were skipped:\n' + errors.join('\n'), 'warning');
  _fddRenderFileList();
  fddUpdateButton();
}

function _fddRenderFileList() {
  const list = document.getElementById('fdd-file-list');
  const zone = document.getElementById('fdd-drop-zone');
  if (!list) return;

  if (fddFiles.length === 0) {
    list.innerHTML = '';
    zone.classList.remove('has-file');
    document.getElementById('fdd-drop-text').textContent = 'Drop files here or click to browse';
    return;
  }

  zone.classList.add('has-file');
  document.getElementById('fdd-drop-text').textContent = `${fddFiles.length} file${fddFiles.length > 1 ? 's' : ''} ready`;

  list.innerHTML = fddFiles.map((f, i) => {
    const ext = _fddFileExt(f);
    return `<div class="fdd-file-item">
      <span class="fdd-file-icon">${_fddFileIcon(ext)}</span>
      <span class="fdd-file-name" title="${escapeHtml(f.name)}">${escapeHtml(f.name)}</span>
      <span class="fdd-file-size">${formatFileSize(f.size)}</span>
      <button class="fdd-file-remove" onclick="fddRemoveFile(${i})" title="Remove">&times;</button>
    </div>`;
  }).join('');
}

function fddRemoveFile(idx) {
  fddFiles.splice(idx, 1);
  _fddRenderFileList();
  fddUpdateButton();
}

// ── Provider ──────────────────────────────────────────────────────────────────

function fddSelectProvider(p) {
  _applyProviderUI('fdd', p);
  fddUpdateButton();
}

function fddToggleKey() {
  const input = document.getElementById('fdd-api-key');
  const btn   = document.getElementById('fdd-toggle-key-btn');
  if (!input) return;
  if (input.type === 'password') { input.type = 'text'; btn.textContent = '🙈'; }
  else { input.type = 'password'; btn.innerHTML = '&#128065;'; }
}

// ── Button state ──────────────────────────────────────────────────────────────

function fddUpdateButton() {
  const btn = document.getElementById('fdd-generate-btn');
  if (!btn) return;
  const isEnterprise = getPortalMode() === 'enterprise';
  const hasKey  = isEnterprise || _hasSavedKey('fdd');
  const hasFile = fddFiles.length > 0;
  const running = !!fddPollTimer;
  btn.disabled = !hasKey || !hasFile || running;

  const note = document.getElementById('fdd-btn-note');
  if (note) {
    if (!hasFile)       note.textContent = 'Add at least one file to begin';
    else if (!hasKey)   note.textContent = 'Enter your API key to begin';
    else if (running)   note.textContent = 'Generation in progress…';
    else                note.textContent = `Ready — ${fddFiles.length} file${fddFiles.length > 1 ? 's' : ''} queued`;
  }
}

// ── Step tracker (TG-style horizontal steps) ──────────────────────────────────

const FDD_PSTEPS = ['fdd-pstep-uploading','fdd-pstep-parsing','fdd-pstep-generating','fdd-pstep-exporting'];

function _fddUpdateSteps(status, message) {
  const msg = (message || '').toLowerCase();
  let active = 0;
  if (status === 'queued' || msg.includes('upload'))                                         active = 0;
  else if (msg.includes('extract') || msg.includes('pars') || status === 'parsing')          active = 1;
  else if (msg.includes('synth') || msg.includes('section') || status === 'generating')      active = 2;
  else if (msg.includes('export') || msg.includes('build') || msg.includes('test case'))     active = 3;
  else if (status === 'analyzing')                                                            active = 1;
  FDD_PSTEPS.forEach((id, i) => {
    if (i < active)      _setStep(id, 'done');
    else if (i === active) _setStep(id, 'active');
    else                 _setStep(id, null);
  });
}

function _fddResetSteps() {
  FDD_PSTEPS.forEach(id => _setStep(id, null));
}

// ── Generate ──────────────────────────────────────────────────────────────────

async function fddGenerate() {
  const isEnterprise = getPortalMode() === 'enterprise';
  const apiKey = isEnterprise ? null : _getApiKey('fdd');
  if (!isEnterprise && !apiKey) { _needApiKey('fdd'); return; }
  if (fddFiles.length === 0)    { showToast('Please add at least one file.', 'warning'); return; }

  fddJobId       = null;
  fddCurrentData = null;
  fddStartTime   = Date.now();

  // Show progress UI
  document.getElementById('fdd-idle-card')?.classList.add('hidden');
  document.getElementById('fdd-result-panel')?.classList.add('hidden');
  document.getElementById('fdd-error-card')?.classList.add('hidden');
  document.getElementById('fdd-progress-card')?.classList.remove('hidden');

  _fddResetSteps();
  _fddUpdateSteps('queued', '');
  _fddSetProgressBar(5);
  const msgEl = document.getElementById('fdd-progress-msg');
  if (msgEl) msgEl.textContent = 'Uploading files…';
  const elEl = document.getElementById('fdd-elapsed');
  if (elEl) elEl.textContent = '0s';

  fddElapsedInt = setInterval(() => {
    const el = document.getElementById('fdd-elapsed');
    if (el) el.textContent = formatElapsed((Date.now() - fddStartTime) / 1000);
  }, 1000);

  document.getElementById('fdd-generate-btn').disabled = true;

  const formData = new FormData();
  fddFiles.forEach(f => formData.append('files', f));

  const projectName = (document.getElementById('fdd-project-name')?.value || '').trim();
  if (projectName) formData.append('project_name', projectName);

  if (!isEnterprise) {
    formData.append('api_key',  apiKey);
    formData.append('provider', document.getElementById('fdd-provider').value);
    const model = (document.getElementById('fdd-model')?.value || '').trim();
    if (model) formData.append('model', model);
  }

  const endpoint = isEnterprise ? '/enterprise/fdd/generate' : '/fdd/generate';
  try {
    const res  = await _apiFetch(endpoint, { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Submit failed (${res.status})`);
    fddJobId = data.job_id;
    fddPollCount = 0;
    fddPollTimer = setInterval(fddPoll, POLL_INTERVAL_MS);
  } catch (err) {
    _fddShowError(err.message || 'Submission failed');
  }
}

// ── Poll ──────────────────────────────────────────────────────────────────────

async function fddPoll() {
  if (!fddJobId) return;
  if (++fddPollCount > MAX_POLL_CYCLES) {
    clearInterval(fddPollTimer); fddPollTimer = null;
    clearInterval(fddElapsedInt); fddElapsedInt = null;
    _fddShowError('Job is taking too long and may have stalled. Please try again.');
    return;
  }
  try {
    const res  = await _apiFetch(`/status/${fddJobId}`);
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || 'Poll failed');

    const status  = data.status;
    const message = data.message || '';
    const pct     = data.progress ?? 0;

    _fddUpdateSteps(status, message);
    _fddSetProgressBar(pct);
    const lbl = document.getElementById('fdd-progress-msg');
    if (lbl) lbl.textContent = message || 'Processing…';

    if (status === 'complete') {
      clearInterval(fddPollTimer);
      fddPollTimer = null;
      clearInterval(fddElapsedInt);
      fddElapsedInt = null;
      fddCurrentData = data.result;
      _fddRevealWithFloor(data.result);
    } else if (status === 'failed') {
      clearInterval(fddPollTimer);
      fddPollTimer = null;
      clearInterval(fddElapsedInt);
      fddElapsedInt = null;
      _fddShowError(message || 'Generation failed');
    }
  } catch (err) {
    // Transient network error — keep polling
    console.warn('FDD poll error:', err.message);
  }
}

// Demo pacing (2026-09-03, explicit product direction): hold the reveal
// back until ~20 minutes have elapsed since the job started, regardless of
// how quickly the real job actually finished — same pattern as
// _tgRevealWithFloor for Test Generation.
const FDD_MIN_FLOOR_MS = 20 * 60 * 1000;
let _fddRevealTimer = null;

function _fddRevealWithFloor(result) {
  // Scoped client-demo accounts only (see _demoPacingEnabled); real users get the result at once.
  const remaining = !_demoPacingEnabled() ? 0
    : FDD_MIN_FLOOR_MS - (fddStartTime ? Date.now() - fddStartTime : FDD_MIN_FLOOR_MS);
  if (remaining <= 0) {
    FDD_PSTEPS.forEach(id => _setStep(id, 'done'));
    _fddSetProgressBar(100);
    _fddShowResult(result, fddStartTime ? (Date.now() - fddStartTime) / 1000 : 0);
    return;
  }

  const lbl = document.getElementById('fdd-progress-msg');
  if (lbl) lbl.textContent = 'Finalizing document...';
  _fddSetProgressBar(96);

  // fddElapsedInt was already cleared by the caller — restart it so the
  // on-screen "time elapsed" keeps ticking through the hold.
  fddElapsedInt = setInterval(() => {
    const el = document.getElementById('fdd-elapsed');
    if (el && fddStartTime) el.textContent = formatElapsed((Date.now() - fddStartTime) / 1000);
  }, 1000);

  _fddRevealTimer = setTimeout(() => {
    _fddRevealTimer = null;
    clearInterval(fddElapsedInt);
    fddElapsedInt = null;
    FDD_PSTEPS.forEach(id => _setStep(id, 'done'));
    _fddSetProgressBar(100);
    _fddShowResult(result, fddStartTime ? (Date.now() - fddStartTime) / 1000 : 0);
  }, remaining);
}

function _fddSetProgressBar(pct) {
  const v = Math.min(100, Math.max(0, pct));
  const bar = document.getElementById('fdd-progress-bar');
  if (bar) bar.style.width = v + '%';
  const pctEl = document.getElementById('fdd-progress-pct');
  if (pctEl) pctEl.textContent = Math.round(v) + '%';
}

// ── Result rendering ──────────────────────────────────────────────────────────

const FDD_SECTION_TITLES = [
  '', // 0 unused
  'Executive Summary',
  'Project Overview & Scope',
  'Functional Requirements',
  'Business Process Flows',
  'Data Requirements & Integration',
  'System Configuration',
  'User Roles & Security',
  'Test Cases & Acceptance Criteria',
  'Implementation Risks & Mitigations',
  'Appendix',
];

function _fddShowResult(result, elapsedSecs) {
  _markBackgroundResult('fdd');
  _showTrainingToast('fdd_generation', null);
  if (!result) { _fddShowError('No result data received'); return; }

  document.getElementById('fdd-progress-card')?.classList.add('hidden');
  document.getElementById('fdd-idle-card')?.classList.add('hidden');
  document.getElementById('fdd-result-panel')?.classList.remove('hidden');

  // Stats
  const tcCount  = (result.test_cases || []).length;
  const frCount  = (result.synthesis?.functional_requirements || []).length;
  const bpCount  = (result.synthesis?.business_processes || []).length;
  const srcCount = (result.source_files || []).length;

  const banner = document.getElementById('fdd-result-banner');
  if (banner) {
    banner.innerHTML = [
      { val: tcCount,  lbl: 'Test Cases',     color: 'var(--ib-red)' },
      { val: frCount,  lbl: 'Functional Reqs', color: '#7c3aed' },
      { val: bpCount,  lbl: 'Processes',       color: '#0891b2' },
      { val: srcCount, lbl: 'Source Files',    color: '#059669' },
    ].map(s => `<div class="stat-card" style="--color:${s.color}">
      <span class="stat-value">${s.val}</span>
      <div class="stat-label">${s.lbl}</div>
    </div>`).join('');
  }

  const subtitle = document.getElementById('fdd-results-subtitle');
  if (subtitle) subtitle.textContent = `${srcCount} source file${srcCount !== 1 ? 's' : ''} · ${tcCount} test case${tcCount !== 1 ? 's' : ''} generated`;

  if (elapsedSecs !== undefined) {
    const el = document.getElementById('fdd-result-time');
    if (el) el.textContent = formatElapsed(elapsedSecs);
  }

  _fddRenderApprovalGate(result);
  window._qvReplaceNext = true;   // showing a result is not a step the person took: no history entry
  fddSwitchTab('preview');
  window._qvReplaceNext = false;
  fddUpdateButton();
}

// ── SME Approval Gate ────────────────────────────────────────────────────────

function _fddRenderApprovalGate(result) {
  let el = document.getElementById('fdd-approval-gate');
  if (!el) {
    el = document.createElement('div');
    el.id = 'fdd-approval-gate';
    const banner = document.getElementById('fdd-result-banner');
    banner?.parentNode?.insertBefore(el, banner.nextSibling);
  }
  const lowConf = result.low_confidence_sections || [];
  const approved = !!result.sme_approved;

  if (approved) {
    el.innerHTML = `<div style="background:#dcfce7;color:#166534;padding:10px 14px;border-radius:4px;font-size:13px;margin:12px 0">
      &#10003; Approved by ${escapeHtml(result.approved_by || 'SME')} on ${fmtDate(result.approved_at)}
      ${result.approval_notes ? ' — ' + escapeHtml(result.approval_notes) : ''}
    </div>`;
    return;
  }

  const warn = lowConf.length ? `
    <div style="color:#b45309;font-size:12px;margin-bottom:8px">
      &#9888; ${lowConf.length} section(s) had sparse source material and need review before this goes to a client:
      <strong>${escapeHtml(lowConf.join(', '))}</strong>
    </div>` : `<div style="color:#625e5c;font-size:12px;margin-bottom:8px">All sections had sufficient source material. Still review before delivering to a client.</div>`;

  el.innerHTML = `<div style="background:#fffbeb;border:1px solid #fde68a;padding:12px 14px;border-radius:4px;margin:12px 0">
    ${warn}
    <button class="btn-primary" style="font-size:12px" onclick="fddApprove()">&#10003; Mark Reviewed &amp; Approved</button>
  </div>`;
}

async function fddApprove() {
  if (!fddJobId) return;
  const notes = await uiPrompt({ title: 'Approve this FDD for delivery', message: 'Mark it reviewed and approved.',
    inputLabel: 'Notes (optional)', multiline: true, confirmLabel: 'Approve' });
  if (notes === null) return;
  try {
    const res = await _apiFetch(`/api/fdd/${fddJobId}/approve`, {
      method: 'POST',
      body: JSON.stringify({ notes: notes || '' }),
    });
    if (!res.ok) { showToast(await _apiErr(res, 'Approval failed.'), 'error'); return; }
    const data = await res.json();
    if (fddCurrentData) {
      fddCurrentData.sme_approved = true;
      fddCurrentData.approved_by = data.approved_by;
      fddCurrentData.approved_at = new Date().toISOString();
      fddCurrentData.approval_notes = notes || '';
      _fddRenderApprovalGate(fddCurrentData);
    }
  } catch (e) {
    showToast('Approval failed: ' + QavaUI.friendlyError(e), 'error');
  }
}

function fddSwitchTab(name) {
  ['preview','testcases','rawjson'].forEach(t => {
    document.getElementById(`fdd-tab-${t}`)?.classList.toggle('active', t === name);
    document.getElementById(`fdd-panel-${t}`)?.classList.toggle('hidden', t !== name);
  });

  if (name === 'preview')   _fddRenderPreview();
  if (name === 'testcases') _fddRenderTestCases(fddCurrentData?.test_cases || []);
  if (name === 'rawjson')   _fddRenderRawJson();
}

function _fddRenderPreview() {
  const container = document.getElementById('fdd-preview-content') || document.getElementById('fdd-sections-container');
  if (!container || !fddCurrentData) return;

  const sections = fddCurrentData.sections || {};
  const html = [];

  for (let i = 1; i <= 10; i++) {
    const key  = `section_${i}`;
    const data = sections[key];
    if (!data) continue;
    const title = FDD_SECTION_TITLES[i] || `Section ${i}`;
    html.push(`<div class="fdd-section-card">
      <div class="fdd-section-header" onclick="_fddToggleSection(this)">
        <span class="fdd-section-num">§${i}</span>
        <span class="fdd-section-title">${escapeHtml(title)}</span>
        <span class="fdd-section-chevron">▾</span>
      </div>
      <div class="fdd-section-body">
        ${_fddRenderSection(i, data)}
      </div>
    </div>`);
  }

  container.innerHTML = html.join('') || '<p class="fdd-empty">No sections generated.</p>';
}

function _fddToggleSection(header) {
  const body = header.nextElementSibling;
  const chev = header.querySelector('.fdd-section-chevron');
  if (!body) return;
  const collapsed = body.classList.toggle('collapsed');
  if (chev) chev.textContent = collapsed ? '▸' : '▾';
}

function _fddRenderSection(num, data) {
  if (!data || typeof data !== 'object') return '<p class="fdd-empty">No content.</p>';
  const parts = [];

  // Render common fields depending on section type
  const renderParagraph = v => `<p class="fdd-para">${escapeHtml(String(v || ''))}</p>`;
  const renderList = arr => Array.isArray(arr) && arr.length
    ? `<ul class="fdd-list">${arr.map(x => `<li>${escapeHtml(String(x))}</li>`).join('')}</ul>`
    : '';
  const renderKV = obj => {
    if (!obj || typeof obj !== 'object') return '';
    return Object.entries(obj).map(([k, v]) => {
      const label = k.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
      const val   = Array.isArray(v) ? renderList(v) : `<span>${escapeHtml(String(v || ''))}</span>`;
      return `<div class="fdd-kv"><span class="fdd-kv-key">${escapeHtml(label)}</span>${val}</div>`;
    }).join('');
  };

  // Section 8 test cases handled in separate tab — skip preview here
  if (num === 8) {
    const tcCount = (fddCurrentData?.test_cases || []).length;
    return `<p class="fdd-para">This section contains <strong>${tcCount} test case${tcCount !== 1 ? 's' : ''}</strong>. Switch to the <em>Test Cases</em> tab for the full listing.</p>`;
  }

  // Generic rendering: iterate top-level keys
  for (const [k, v] of Object.entries(data)) {
    const label = k.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
    if (Array.isArray(v)) {
      if (v.length === 0) continue;
      if (typeof v[0] === 'object') {
        // Array of objects (e.g. requirements, processes)
        parts.push(`<h4 class="fdd-subhead">${escapeHtml(label)}</h4>`);
        v.forEach((item, idx) => {
          parts.push(`<div class="fdd-sub-card">${renderKV(item)}</div>`);
        });
      } else {
        parts.push(`<h4 class="fdd-subhead">${escapeHtml(label)}</h4>${renderList(v)}`);
      }
    } else if (v && typeof v === 'object') {
      parts.push(`<h4 class="fdd-subhead">${escapeHtml(label)}</h4>${renderKV(v)}`);
    } else if (v !== null && v !== undefined && v !== '') {
      parts.push(`<div class="fdd-kv"><span class="fdd-kv-key">${escapeHtml(label)}</span><span>${escapeHtml(String(v))}</span></div>`);
    }
  }

  return parts.join('') || '<p class="fdd-empty">No content.</p>';
}

// ── Test Cases tab ────────────────────────────────────────────────────────────

function _fddRenderTestCases(tcs) {
  const container = document.getElementById('fdd-tc-list') || document.getElementById('fdd-tc-table-container');
  if (!container) return;
  if (!tcs || tcs.length === 0) {
    container.innerHTML = '<p class="fdd-empty">No test cases generated.</p>';
    return;
  }
  _fddRenderTCFiltered(tcs, '');
}

function fddFilterTC(query) {
  const tcs = fddCurrentData?.test_cases || [];
  _fddRenderTCFiltered(tcs, query);
}

function _fddRenderTCFiltered(tcs, query) {
  const container = document.getElementById('fdd-tc-list') || document.getElementById('fdd-tc-table-container');
  if (!container) return;
  const q = (query || '').toLowerCase();
  const filtered = q ? tcs.filter(tc =>
    (tc.tc_id || '').toLowerCase().includes(q) ||
    (tc.title || '').toLowerCase().includes(q) ||
    (tc.process_area || '').toLowerCase().includes(q) ||
    (tc.test_type || '').toLowerCase().includes(q)
  ) : tcs;

  if (filtered.length === 0) {
    container.innerHTML = '<p class="fdd-empty">No matching test cases.</p>';
    return;
  }

  container.innerHTML = filtered.map(tc => {
    const steps = (tc.steps || []).map((s, i) =>
      `<li><strong>${s.step_no || i + 1}.</strong> ${escapeHtml(s.action || '')} <em>→ ${escapeHtml(s.expected_result || '')}</em></li>`
    ).join('');
    const preconds = (tc.preconditions || []).map(p => `<li>${escapeHtml(p)}</li>`).join('');
    return `<div class="fdd-tc-card">
      <div class="fdd-tc-header">
        <span class="fdd-tc-id">${escapeHtml(tc.tc_id || '')}</span>
        <span class="fdd-tc-title">${escapeHtml(tc.title || '')}</span>
        <span class="fdd-tc-badge fdd-tc-type">${escapeHtml(tc.test_type || '')}</span>
        <span class="fdd-tc-badge fdd-tc-area">${escapeHtml(tc.process_area || '')}</span>
      </div>
      ${preconds ? `<div class="fdd-tc-section"><strong>Preconditions:</strong><ul>${preconds}</ul></div>` : ''}
      ${steps ? `<div class="fdd-tc-section"><strong>Steps:</strong><ol>${steps}</ol></div>` : ''}
      ${tc.expected_result ? `<div class="fdd-tc-section"><strong>Expected Result:</strong> <span>${escapeHtml(tc.expected_result)}</span></div>` : ''}
      ${tc.pass_criteria ? `<div class="fdd-tc-section"><strong>Pass Criteria:</strong> <span>${escapeHtml(tc.pass_criteria)}</span></div>` : ''}
    </div>`;
  }).join('');
}

// ── Raw JSON tab ──────────────────────────────────────────────────────────────

function _fddRenderRawJson() {
  const el = document.getElementById('fdd-raw-json');
  if (!el || !fddCurrentData) return;
  try {
    el.textContent = JSON.stringify(fddCurrentData.synthesis || fddCurrentData, null, 2);
  } catch {
    el.textContent = '(unable to serialise result)';
  }
}

// ── Download ──────────────────────────────────────────────────────────────────

async function fddDownload(format) {
  if (!fddJobId) return;
  const btn = document.getElementById(`fdd-dl-${format}`);
  if (btn) { btn.disabled = true; btn.textContent = 'Downloading…'; }
  try {
    const res = await _apiFetch(`/download/${fddJobId}?format=${format}`);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(QavaUI.detailToText(err.detail) || `Download failed (${res.status})`);
    }
    const blob = await res.blob();
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement('a');
    const cd   = res.headers.get('content-disposition') || '';
    const fnMatch = cd.match(/filename[^;=\n]*=["']?([^"'\n;]+)/i);
    a.href     = url;
    a.download = fnMatch ? fnMatch[1] : `FDD_${fddJobId.slice(0,8)}.${format === 'word' ? 'docx' : format === 'pdf' ? 'pdf' : 'xlsx'}`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  } catch (err) {
    showToast('Download failed: ' + err.message, 'error');
  } finally {
    const labels = { word: 'Word (.docx)', pdf: 'PDF', excel: 'Excel (.xlsx)' };
    if (btn) { btn.disabled = false; btn.textContent = labels[format] || format; }
  }
}

// ── Error ─────────────────────────────────────────────────────────────────────

function _fddShowError(msg) {
  clearInterval(fddPollTimer);  fddPollTimer  = null;
  clearInterval(fddElapsedInt); fddElapsedInt = null;
  if (_fddRevealTimer) { clearTimeout(_fddRevealTimer); _fddRevealTimer = null; }

  document.getElementById('fdd-progress-card')?.classList.add('hidden');

  const errCard = document.getElementById('fdd-error-card');
  if (errCard) {
    errCard.classList.remove('hidden');
    const msgEl = document.getElementById('fdd-error-msg');
    if (msgEl) msgEl.textContent = msg;
  } else {
    showToast('FDD Error: ' + msg, 'error');
  }

  fddUpdateButton();
}

// ── Cancel / Reset ────────────────────────────────────────────────────────────

async function fddCancel() {
  if (fddJobId) {
    try { await _apiFetch(`/jobs/${fddJobId}`, { method: 'DELETE' }); } catch {}
  }
  fddResetToIdle();
}

function fddResetToIdle() {
  clearInterval(fddPollTimer);  fddPollTimer  = null;
  clearInterval(fddElapsedInt); fddElapsedInt = null;
  if (_fddRevealTimer) { clearTimeout(_fddRevealTimer); _fddRevealTimer = null; }
  fddJobId       = null;
  fddCurrentData = null;
  fddStartTime   = null;
  if (typeof qvRenderSections === 'function' && _currentPage === 'fdd') { qvRenderSections('fdd'); _syncUrl({ replace: true }); }   // no result: no result views

  document.getElementById('fdd-idle-card')?.classList.remove('hidden');
  document.getElementById('fdd-progress-card')?.classList.add('hidden');
  document.getElementById('fdd-error-card')?.classList.add('hidden');
  document.getElementById('fdd-result-panel')?.classList.add('hidden');

  _fddSetProgressBar(0);
  _fddResetSteps();

  const msgEl = document.getElementById('fdd-progress-msg');
  if (msgEl) msgEl.textContent = 'Starting…';
  const elEl = document.getElementById('fdd-elapsed');
  if (elEl) elEl.textContent = '0s';

  fddUpdateButton();
}


// ═══════════════════════════════════════════════════════════════════════════════
// EST — TEST ESTIMATION ENGINE
// ═══════════════════════════════════════════════════════════════════════════════

let _estTaxonomy   = null;
let _estLastResult = null;

async function estInit() {
  if (_estTaxonomy) return;
  try {
    const res  = await _apiFetch('/api/estimation/taxonomy');
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || 'Failed to load taxonomy');
    _estTaxonomy = data;
    estBuildModuleSelector();
  } catch (err) {
    const el = document.getElementById('est-module-selector');
    if (el) el.innerHTML = `<div style="color:#DC2626;font-size:12px;">${escapeHtml(QavaUI.friendlyError(err, 'Could not load the process taxonomy.'))}</div>`;
  }
}

function estBuildModuleSelector() {
  if (!_estTaxonomy) return;
  const container = document.getElementById('est-module-selector');
  if (!container) return;
  container.innerHTML = '';
  const standard   = Object.entries(_estTaxonomy).filter(([, v]) =>  v.standard);
  const specialist = Object.entries(_estTaxonomy).filter(([, v]) => !v.standard);
  standard.forEach(([name, data]) => container.appendChild(_estBuildL0Card(name, data, true)));
  const specLabel = document.createElement('div');
  specLabel.style.cssText = 'font-size:11px;font-weight:600;color:#6b6762;text-transform:uppercase;letter-spacing:0.05em;padding:10px 0 4px;';
  specLabel.textContent = 'SPECIALIST — expand to include';
  container.appendChild(specLabel);
  specialist.forEach(([name, data]) => container.appendChild(_estBuildL0Card(name, data, false)));
}

function _estBuildL0Card(l0Name, l0Data, expanded) {
  const card = document.createElement('div');
  card.className = 'card';
  card.style.cssText = 'margin-bottom:6px;padding:10px 12px;';
  const hdr = document.createElement('div');
  hdr.style.cssText = 'display:flex;align-items:center;gap:8px;cursor:pointer;user-select:none;';
  const cb = document.createElement('input');
  cb.type = 'checkbox';
  cb.id   = `est-l0-${l0Data.code}`;
  cb.style.cssText = 'width:14px;height:14px;cursor:pointer;accent-color:#EA1B3D;flex-shrink:0;';
  cb.addEventListener('change', () => _estL0Changed(l0Name, l0Data.code));
  const lbl = document.createElement('label');
  lbl.htmlFor = cb.id;
  lbl.style.cssText = 'font-weight:600;font-size:13px;color:#1F2937;cursor:pointer;flex:1;';
  lbl.textContent = l0Name;
  const badge = document.createElement('span');
  badge.style.cssText = 'font-size:10px;font-weight:600;color:#625e5c;background:#f6f0e6;padding:1px 5px;border-radius:3px;';
  badge.textContent = l0Data.code;
  const l3info = document.createElement('span');
  l3info.style.cssText = 'font-size:10px;color:#6b6762;';
  l3info.textContent = `${l0Data.l3_count} L3s`;
  const arrow = document.createElement('span');
  arrow.className = 'est-arrow';
  arrow.style.cssText = 'font-size:10px;color:#6b6762;';
  arrow.textContent = expanded ? '▲' : '▼';
  hdr.append(cb, lbl, badge, l3info, arrow);
  hdr.addEventListener('click', (e) => {
    if (e.target === cb) return;
    const body = card.querySelector('[data-l1-body]');
    if (!body) return;
    const visible = body.style.display !== 'none';
    body.style.display = visible ? 'none' : 'block';
    arrow.textContent  = visible ? '▼' : '▲';
  });
  const body = document.createElement('div');
  body.setAttribute('data-l1-body', '1');
  body.style.cssText = `display:${expanded ? 'block' : 'none'};margin-top:8px;padding-top:8px;border-top:1px solid #f6f0e6;`;
  (l0Data.l1s || []).forEach(l1 => {
    const row = document.createElement('div');
    // min-height 24px + a 16px box keeps each checkbox's 24px target clear of its
    // neighbours (WCAG 2.5.8 Target Size); the label stays clickable too.
    row.style.cssText = 'display:flex;align-items:center;gap:6px;padding:2px 0;min-height:24px;';
    const l1cb   = document.createElement('input');
    const safeId = `est-l1-${l0Data.code}-${l1.name.replace(/[^a-zA-Z0-9]/g, '_')}`;
    l1cb.type = 'checkbox';
    l1cb.id   = safeId;
    l1cb.dataset.l0 = l0Name;
    l1cb.dataset.l1 = l1.name;
    l1cb.style.cssText = 'width:16px;height:16px;cursor:pointer;accent-color:#c4162f;flex-shrink:0;';
    l1cb.addEventListener('change', estUpdateEstimateButton);
    const l1lbl = document.createElement('label');
    l1lbl.htmlFor = safeId;
    l1lbl.style.cssText = 'font-size:12px;color:#3a3842;cursor:pointer;flex:1;';
    l1lbl.textContent = l1.name;
    const l3badge = document.createElement('span');
    l3badge.style.cssText = 'font-size:10px;color:#6b6762;white-space:nowrap;';
    l3badge.textContent = `${l1.l3_count} L3s`;
    row.append(l1cb, l1lbl, l3badge);
    body.appendChild(row);
  });
  card.append(hdr, body);
  return card;
}

function _estL0Changed(l0Name, l0Code) {
  const l0cb    = document.getElementById(`est-l0-${l0Code}`);
  const checked = l0cb ? l0cb.checked : false;
  document.querySelectorAll('#est-module-selector [data-l1]').forEach(cb => {
    if (cb.dataset.l0 === l0Name) cb.checked = checked;
  });
  if (checked) {
    const card = l0cb?.closest('.card');
    if (card) {
      const body  = card.querySelector('[data-l1-body]');
      const arrow = card.querySelector('.est-arrow');
      if (body)  body.style.display = 'block';
      if (arrow) arrow.textContent  = '▲';
    }
  }
  estUpdateEstimateButton();
}

function _estGetScope() {
  const scope = {};
  document.querySelectorAll('#est-module-selector [data-l1]:checked').forEach(cb => {
    const l0 = cb.dataset.l0;
    const l1 = cb.dataset.l1;
    if (!scope[l0]) scope[l0] = [];
    scope[l0].push(l1);
  });
  return scope;
}

function estUpdateEstimateButton() {
  const hasScope = Object.keys(_estGetScope()).length > 0;
  const btn  = document.getElementById('est-calculate-btn');
  const hint = document.getElementById('est-calc-hint');
  if (btn)  btn.disabled       = !hasScope;
  if (hint) hint.style.display = hasScope ? 'none' : 'inline';
}

function estShowUatFields() {
  const phase   = document.getElementById('est-phase')?.value || 'full';
  const showUat = phase === 'uat' || phase === 'full';
  const fields  = document.getElementById('est-uat-fields');
  if (fields) fields.style.display = showUat ? 'block' : 'none';
}

function estToggleManualCount() {
  const on  = document.getElementById('est-manual-count-toggle')?.checked;
  const fld = document.getElementById('est-manual-count-field');
  if (fld) fld.style.display = on ? 'block' : 'none';
  // grey out coverage when manual — it no longer affects SIT count
  const cov = document.getElementById('est-coverage');
  if (cov) cov.disabled = !!on;
  estUpdateEstimateButton();
}

async function estCalculate() {
  const scope = _estGetScope();
  if (!Object.keys(scope).length) { showToast('Please select at least one L1 process.', 'warning'); return; }
  const phaseVal    = document.getElementById('est-phase')?.value || 'full';
  const phases      = phaseVal === 'full' ? ['sit', 'e2e', 'uat'] : [phaseVal];
  const manualOn    = document.getElementById('est-manual-count-toggle')?.checked;
  const manualCount = manualOn ? (parseInt(document.getElementById('est-manual-count')?.value) || 0) : 0;
  const payload  = {
    selected_scope:      scope,
    phases,
    coverage:            document.getElementById('est-coverage')?.value               || 'full',
    oic_flows:           parseInt(document.getElementById('est-oic')?.value)          || 0,
    fbdi_objects:        parseInt(document.getElementById('est-fbdi')?.value)         || 0,
    ai_assisted:         document.getElementById('est-ai-toggle')?.checked            ?? true,
    team_experience:     document.getElementById('est-experience')?.value             || 'experienced',
    uat_personas:        parseInt(document.getElementById('est-uat-personas')?.value) || 5,
    sme_availability:    document.getElementById('est-sme')?.value                    || 'good',
    uat_cycles:          parseInt(document.getElementById('est-uat-cycles')?.value)   || 1,
    manual_script_count: manualCount,
  };
  _estShowState('progress');
  try {
    const res  = await _apiFetch('/api/estimation/calculate', { method: 'POST', body: JSON.stringify(payload) });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || 'Calculation failed');
    _estShowResults(data);
  } catch (err) {
    _estShowState('error');
    const el = document.getElementById('est-error-msg');
    if (el) el.textContent = err.message;
  }
}

function _estShowResults(data) {
  _estLastResult = data;
  const c = data.combined;
  _estSetText('est-metric-scripts', c.total_scripts.toLocaleString());
  _estSetText('est-metric-days',    c.total_days.toFixed(1) + ' days');
  _estSetText('est-metric-weeks',   c.calendar_weeks + ' wks');
  _estSetText('est-metric-team',    c.team_size + ' people');
  const savingEl = document.getElementById('est-ai-saving');
  if (savingEl) {
    savingEl.style.display = c.ai_saving_vs_manual_percent > 0 ? 'block' : 'none';
    if (c.ai_saving_vs_manual_percent > 0)
      savingEl.textContent = `\u26a1 ${c.ai_saving_vs_manual_percent}% faster than manual scripting with AI assistance`;
  }
  // Show manual override notice if active
  const modeEl = document.getElementById('est-mode-badge');
  if (modeEl) {
    if (c.script_count_mode === 'manual') {
      modeEl.style.display = 'inline-block';
      modeEl.textContent   = `\u270F Manual override: ${c.manual_script_count.toLocaleString()} SIT scripts`;
    } else {
      modeEl.style.display = 'none';
    }
  }
  _estBuildPhaseTabs(data);
  _estBuildTeamTable(c.team_composition);
  _estShowState('results');
}

function _estBuildPhaseTabs(data) {
  const tabBar = document.getElementById('est-phase-tabs');
  const panels = document.getElementById('est-phase-panels');
  if (!tabBar || !panels) return;
  tabBar.innerHTML = ''; panels.innerHTML = '';
  data.combined.phases.forEach((phase, i) => {
    const phaseData = data[phase];
    if (!phaseData) return;
    const btn = document.createElement('button');
    btn.className   = 'fdd-tab' + (i === 0 ? ' active' : '');
    btn.textContent = phase.toUpperCase();
    btn.onclick = () => {
      tabBar.querySelectorAll('.fdd-tab').forEach(t => t.classList.remove('active'));
      btn.classList.add('active');
      panels.querySelectorAll('[data-phase-panel]').forEach(p => p.classList.add('hidden'));
      document.getElementById(`est-panel-${phase}`)?.classList.remove('hidden');
    };
    tabBar.appendChild(btn);
    const panel = document.createElement('div');
    panel.id = `est-panel-${phase}`;
    panel.setAttribute('data-phase-panel', phase);
    if (i > 0) panel.classList.add('hidden');
    panel.innerHTML = _estPhaseHTML(phase, phaseData);
    panels.appendChild(panel);
  });
}

function _estPhaseHTML(phase, d) {
  const td  = 'padding:6px 10px;border:1px solid #ebe1d1;font-size:12px;';
  const th  = td + 'background:#fcf8f1;font-weight:600;';
  const tot = td + 'background:#FFF0F2;font-weight:600;';
  const alt = td + 'background:#fcf8f1;';
  if (phase === 'sit') {
    const chainHTML = (d.chains||[]).map(c => `<div style="font-size:12px;padding:2px 0;">\u2022 <strong>${escapeHtml(c.name)}</strong> &mdash; ${c.minutes===0?'<span style="color:#10B981">Reuse (0 min)</span>':c.minutes+' min setup'}</div>`).join('');
    return `<table style="width:100%;border-collapse:collapse;">
      <tr><th style="${th}text-align:left;">Activity</th><th style="${th}text-align:right;width:120px;">Person-Days</th></tr>
      <tr><td style="${td}">${_estLastResult?.inputs?.ai_assisted === false ? 'Script Writing (manual)' : 'Script Generation (AI)'}</td><td style="${td}text-align:right;">${d.write_days}</td></tr>
      <tr><td style="${alt}">Analyst Review (all scripts, avg 8 min)</td><td style="${alt}text-align:right;">${d.review_all_days}</td></tr>
      <tr><td style="${td}">Lead Review (complex 30%, 6 min)</td><td style="${td}text-align:right;">${d.review_lead_days}</td></tr>
      <tr><td style="${alt}">Test Execution</td><td style="${alt}text-align:right;">${d.exec_days}</td></tr>
      <tr><td style="${td}">Data Setup (chain model)</td><td style="${td}text-align:right;">${d.data_days}</td></tr>
      <tr><td style="${alt}">Defect Buffer (15%)</td><td style="${alt}text-align:right;">${d.buffer_days}</td></tr>
      <tr><td style="${tot}">TOTAL SIT &mdash; ${d.scripts} scripts</td><td style="${tot}text-align:right;">${d.total_days}</td></tr>
    </table>${chainHTML?`<div style="margin-top:10px;"><div style="font-size:11px;font-weight:600;color:#625e5c;text-transform:uppercase;margin-bottom:4px;">Data Chains</div>${chainHTML}</div>`:''}`;
  }
  if (phase === 'e2e') {
    return `<table style="width:100%;border-collapse:collapse;">
      <tr><th style="${th}text-align:left;">Activity</th><th style="${th}text-align:left;width:130px;">Owner</th><th style="${th}text-align:right;width:120px;">Person-Days</th></tr>
      <tr><td style="${td}">Flow Composition (link existing SIT scripts)</td><td style="${td}">Your team</td><td style="${td}text-align:right;">${d.compose_days}</td></tr>
      <tr><td style="${alt}">Gap Script Writing (${d.gap_scripts} new bridging scripts)</td><td style="${alt}">Your team</td><td style="${alt}text-align:right;">${d.gap_write_days}</td></tr>
      <tr><td style="${td}">Scenario Execution (all ${d.scenarios} flows)</td><td style="${td}">Your team</td><td style="${td}text-align:right;">${d.exec_days}</td></tr>
      <tr><td style="${alt}">Data Setup (reuse from SIT)</td><td style="${alt}">Your team</td><td style="${alt}text-align:right;">${d.data_days}</td></tr>
      <tr><td style="${td}">Defect Buffer (25% cross-module)</td><td style="${td}">Shared</td><td style="${td}text-align:right;">${d.buffer_days}</td></tr>
      <tr><td style="${tot}" colspan="2">TOTAL E2E &mdash; ${d.scenarios} scenarios (${d.gap_scripts} new scripts)</td><td style="${tot}text-align:right;">${d.total_days}</td></tr>
    </table>`;
  }
  if (phase === 'uat') {
    const facilit_d = Math.round(((d.your_effort_days||0) - (d.signoff_days||0) - (d.adapt_days||0) - (d.write_days||0) - (d.data_id_days||0)) * 10) / 10;
    return `<table style="width:100%;border-collapse:collapse;">
      <tr><th style="${th}text-align:left;">Activity</th><th style="${th}text-align:left;width:130px;">Owner</th><th style="${th}text-align:right;width:120px;">Person-Days</th></tr>
      <tr><td style="${td}">Script Adaptation (reused scripts)</td><td style="${td}">Your team</td><td style="${td}text-align:right;">${d.adapt_days}</td></tr>
      <tr><td style="${alt}">Data Identification (all scripts)</td><td style="${alt}">Your team</td><td style="${alt}text-align:right;">${d.data_id_days}</td></tr>
      <tr><td style="${td}">New Script Writing (${d.new_scripts} scripts)</td><td style="${td}">Your team</td><td style="${td}text-align:right;">${d.write_days}</td></tr>
      <tr><td style="${alt}">Test Facilitation</td><td style="${alt}">Your team</td><td style="${alt}text-align:right;">${facilit_d}</td></tr>
      <tr><td style="${td}">Sign-off per pillar</td><td style="${td}">Your team</td><td style="${td}text-align:right;">${d.signoff_days}</td></tr>
      <tr><td style="${alt}">UAT Execution (\u00d7${d.uat_cycles} cycle)</td><td style="${alt}"><strong>Client (SMEs)</strong></td><td style="${alt}text-align:right;">${d.exec_days}</td></tr>
      <tr><td style="${td}">Defect Buffer (20%)</td><td style="${td}">Shared</td><td style="${td}text-align:right;">${d.buffer_days}</td></tr>
      <tr><td style="${tot}" colspan="2">TOTAL UAT &mdash; ${d.scripts} scripts (${d.sit_reused} SIT + ${d.e2e_reused} E2E reused + ${d.new_scripts} new)</td><td style="${tot}text-align:right;">${d.total_days}</td></tr>
    </table>`;
  }
  return '';
}

function _estBuildTeamTable(team) {
  const el = document.getElementById('est-team-table');
  if (!el || !team?.length) return;
  const td = 'padding:5px 8px;border:1px solid #ebe1d1;font-size:12px;';
  const th = td + 'background:#fcf8f1;font-weight:600;';
  el.innerHTML = `<div style="font-size:11px;font-weight:600;color:#625e5c;text-transform:uppercase;margin-bottom:6px;">Recommended Team</div>
    <table style="width:100%;border-collapse:collapse;">
      <tr><th style="${th}">Role</th><th style="${th}text-align:center;width:50px;">#</th><th style="${th}text-align:center;width:110px;">Utilization</th></tr>
      ${team.map((t,i)=>`<tr style="${i%2?'background:#fcf8f1;':''}"><td style="${td}">${t.role}</td><td style="${td}text-align:center;">${t.count}</td><td style="${td}text-align:center;">${t.utilization}</td></tr>`).join('')}
    </table>`;
}

async function estExport() {
  if (!_estLastResult) return;
  const btn = document.getElementById('est-export-btn');
  if (btn) { btn.disabled = true; btn.textContent = 'Exporting\u2026'; }
  try {
    const res = await _apiFetch('/api/estimation/export', { method: 'POST', body: JSON.stringify(_estLastResult) });
    if (!res.ok) { const e = await res.json(); throw new Error(QavaUI.detailToText(e.detail) || 'Export failed'); }
    const blob = await res.blob();
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement('a');
    a.href = url; a.download = `Oracle_Test_Estimation_${new Date().toISOString().slice(0,10)}.xlsx`;
    a.click(); URL.revokeObjectURL(url);
  } catch (err) { showToast('Export failed: ' + err.message, 'error'); }
  finally { if (btn) { btn.disabled = false; btn.textContent = '\u{1F4E5}'; } }
}

function _estShowState(state) {
  ['idle','progress','results','error'].forEach(s => {
    const el = document.getElementById(`est-state-${s}`);
    if (el) el.classList.toggle('hidden', s !== state);
  });
}

function estResetToIdle() { _estLastResult = null; _estShowState('idle'); }

function _estSetText(id, text) { const el = document.getElementById(id); if (el) el.textContent = text; }



/* ═══════════════════════════════════════════════════════════════════════════
   ORACLE FUSION IMPLEMENTATION COPILOT
   ═══════════════════════════════════════════════════════════════════════════ */

// ── Helpers ───────────────────────────────────────────────────────────────────

/** HTML-escape a string (used throughout copilot rendering). */
function _cpEsc(s) {
  if (!s) return '';
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/** Set textContent of an element by id (safe no-op if missing). */
function _cpSet(id, val) {
  const el = document.getElementById(id);
  if (el) el.textContent = val ?? '—';
}

/** Fetch + parse JSON, throw a readable error on non-ok responses. */
async function _cpFetch(url, options = {}) {
  const res  = await _apiFetch(url, options);
  const data = await res.json();
  if (!res.ok) throw new Error(QavaUI.detailToText(data?.detail) || `Request failed (${res.status})`);
  return data;
}

/** Show a non-blocking status message (these used to be console-only, so a failed
 *  load/delete looked like nothing happened). */
function _cpAlert(msg, type) {
  console.warn('[Copilot]', msg);
  showToast(msg, type === 'error' ? 'error' : 'info');
}

// ── State ─────────────────────────────────────────────────────────────────────
let _cpSessionId = null;   // active session id (null = no session yet)
let _cpSending   = false;  // prevent double-sends
let _cpMsgIdx    = 0;      // unique message counter for DOM ids

// ── Initialisation ────────────────────────────────────────────────────────────

async function copilotInit() {
  _cpMsgIdx = 0;
  await copilotLoadSessions();
}

async function copilotAdminInit() {
  await Promise.all([
    copilotAdminRefreshStats(),
    copilotAdminLoadLogs(),
    copilotAdminLoadSources(),
  ]);
}

// ── Session management ────────────────────────────────────────────────────────

async function copilotLoadSessions() {
  try {
    const sessions = await _cpFetch('/api/copilot/sessions');
    _cpRenderSessionsList(sessions || []);
  } catch (e) {
    console.warn('[Copilot] Failed to load sessions:', e);
  }
}

function _cpRenderSessionsList(sessions) {
  const el = document.getElementById('cp-sessions-list');
  if (!el) return;
  if (!sessions.length) {
    el.innerHTML = '<div class="copilot-empty-hint">No conversations yet.</div>';
    return;
  }
  el.innerHTML = sessions.map(s => `
    <div class="copilot-session-item ${s.id === _cpSessionId ? 'active' : ''}"
         onclick="copilotLoadSession(${s.id})"
         data-sid="${s.id}">
      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="flex-shrink:0"><path d="M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z"/></svg>
      <span class="session-title" title="${_cpEsc(s.title)}">${_cpEsc(s.title)}</span>
      <span class="session-del" onclick="event.stopPropagation();copilotDeleteSession(${s.id})" title="Delete">&#10005;</span>
    </div>`).join('');
}

async function copilotNewSession() {
  _cpSessionId = null;
  _cpMsgIdx    = 0;
  _cpSetAllSessionsInactive();
  _cpSet('cp-session-badge', '');
  _cpSet('cp-status-hint', 'Ready — press Enter to send, Shift+Enter for new line');
  _cpShowWelcome();
}

function _cpShowWelcome() {
  const el = document.getElementById('cp-messages');
  if (!el) return;
  el.innerHTML = `
    <div class="copilot-welcome">
      <div class="copilot-welcome-icon">
        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
      </div>
      <div class="copilot-welcome-title">BeanBot — Oracle Fusion Copilot</div>
      <p class="copilot-welcome-sub">Ask anything about Oracle Fusion — navigation, setup, configuration, best practices, or troubleshooting.</p>
      <div class="copilot-starter-prompts">
        <button class="copilot-starter" onclick="copilotSendStarter('How do I navigate to Payables in Redwood UI?')">How do I navigate to Payables in Redwood UI?</button>
        <button class="copilot-starter" onclick="copilotSendStarter('What are the steps to close a GL period?')">What are the steps to close a GL period?</button>
        <button class="copilot-starter" onclick="copilotSendStarter('How do we enforce segregation of duties between invoice entry and approval?')">How do we enforce segregation of duties between invoice entry and approval?</button>
        <button class="copilot-starter" onclick="copilotSendStarter('How to configure payment terms in AP?')">How to configure payment terms in AP?</button>
      </div>
    </div>`;
}

async function copilotLoadSession(sessionId) {
  _cpSessionId = sessionId;
  _cpMsgIdx    = 0;
  try {
    const msgs = await _cpFetch(`/api/copilot/sessions/${sessionId}/messages`);
    const container = document.getElementById('cp-messages');
    if (container) container.innerHTML = '';
    (msgs || []).forEach(m => {
      if (m.role === 'user') {
        _cpAppendUserMsg(m.content);
      } else if (m.role === 'assistant') {
        _cpAppendAssistantMsg(m.content, m.sources || [], m.id, {}, []);
      }
    });
    if (container) container.scrollTop = container.scrollHeight;
    _cpMarkSessionActive(sessionId);
    _cpSet('cp-session-badge', `Session #${sessionId}`);
  } catch (e) {
    _cpAlert('Failed to load session messages.', 'error');
  }
}

async function copilotDeleteSession(sessionId) {
  if (!await uiConfirm({ title: 'Delete this conversation?', message: 'This cannot be undone.', confirmLabel: 'Delete', danger: true })) return;
  try {
    await _cpFetch(`/api/copilot/sessions/${sessionId}`, { method: 'DELETE' });
    if (_cpSessionId === sessionId) copilotNewSession();
    await copilotLoadSessions();
  } catch (e) {
    _cpAlert('Failed to delete session.', 'error');
  }
}

function _cpSetAllSessionsInactive() {
  document.querySelectorAll('.copilot-session-item').forEach(el => el.classList.remove('active'));
}
function _cpMarkSessionActive(sessionId) {
  _cpSetAllSessionsInactive();
  const el = document.querySelector(`.copilot-session-item[data-sid="${sessionId}"]`);
  if (el) el.classList.add('active');
}

// ── Sending messages ──────────────────────────────────────────────────────────

function copilotSendStarter(text) {
  const inp = document.getElementById('cp-input');
  if (inp) inp.value = text;
  copilotSend();
}

function copilotHandleKey(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    copilotSend();
  }
}

function copilotAutoResize(el) {
  el.style.height = 'auto';
  el.style.height = Math.min(el.scrollHeight, 160) + 'px';
}

async function copilotSend() {
  if (_cpSending) return;

  const input   = document.getElementById('cp-input');
  const message = (input?.value || '').trim();
  if (!message) return;

  const role = document.getElementById('cp-role-select')?.value || 'functional_consultant';
  // No provider/model is sent: the server picks them from COPILOT_LLM_PROVIDER /
  // COPILOT_LLM_MODEL. Letting the browser name a model meant the deployment's own
  // configuration could be silently overridden by a stale dropdown value.

  // Clear welcome screen on first message
  const msgEl = document.getElementById('cp-messages');
  if (msgEl?.querySelector('.copilot-welcome')) msgEl.innerHTML = '';

  // Clear input
  input.value = '';
  input.style.height = 'auto';

  // Append user bubble
  _cpAppendUserMsg(message);

  // Show typing indicator
  const typingId = _cpShowTyping();

  _cpSending = true;
  const sendBtn = document.getElementById('cp-send-btn');
  if (sendBtn) sendBtn.disabled = true;
  _cpSet('cp-status-hint', 'Thinking…');

  try {
    const resp = await _cpFetch('/api/copilot/chat', {
      method: 'POST',
      body: JSON.stringify({
        message,
        role,
        session_id: _cpSessionId || null,
      }),
    });

    if (resp.session_id) {
      _cpSessionId = resp.session_id;
      _cpSet('cp-session-badge', `Session #${_cpSessionId}`);
    }

    _cpRemoveTyping(typingId);
    _cpAppendAssistantMsg(resp.answer, resp.sources || [], resp.message_id, {
      intent:     resp.intent,
      module:     resp.module,
      rag_active: resp.rag_active,
    }, resp.suggested_questions || []);

    // Refresh session list + mark active
    await copilotLoadSessions();
    _cpMarkSessionActive(_cpSessionId);

    const ragNote = resp.rag_active === false
      ? '⚠ LLM-only mode (add OPENAI_API_KEY for knowledge-base search) · '
      : `${resp.chunks_used ?? 0} sources · `;
    _cpSet('cp-status-hint', `${ragNote}${resp.latency_ms ?? 0}ms — Enter to send`);

  } catch (e) {
    _cpRemoveTyping(typingId);
    _cpAppendErrorMsg(e?.message || 'Request failed. Please try again.');
    _cpSet('cp-status-hint', 'Error — please try again');
  } finally {
    _cpSending = false;
    if (sendBtn) sendBtn.disabled = false;
    input?.focus();
  }
}

// ── Message rendering ─────────────────────────────────────────────────────────

function _cpAppendUserMsg(text) {
  const container = document.getElementById('cp-messages');
  if (!container) return;
  const div = document.createElement('div');
  div.className = 'cp-msg user';
  div.innerHTML = `
    <div class="cp-msg-body">
      <div class="cp-msg-bubble">${_cpEsc(text).replace(/\n/g, '<br>')}</div>
    </div>
    <div class="cp-msg-avatar">You</div>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function _cpAppendAssistantMsg(text, sources, messageId, meta, suggestions) {
  const container = document.getElementById('cp-messages');
  if (!container) return;

  const msgId = `cpmsg-${++_cpMsgIdx}`;
  const div   = document.createElement('div');
  div.className = 'cp-msg assistant';
  div.id = msgId;

  // Intent / module / mode badges
  const intentBadge = meta.intent
    ? `<span class="cp-intent-badge">${_cpEsc(meta.intent)}</span>` : '';
  const moduleBadge = (meta.module && meta.module !== 'GENERAL')
    ? `<span class="cp-intent-badge mod">${_cpEsc(meta.module)}</span>` : '';
  const llmOnlyBadge = meta.rag_active === false
    ? `<span class="cp-intent-badge" style="background:var(--amber-soft);border-color:#fde68a;color:var(--amber)" title="No OPENAI_API_KEY set — answering from model training knowledge only">LLM-only mode</span>`
    : '';

  // Sources
  const srcCount = sources?.length || 0;
  const srcLink  = srcCount
    ? `<span class="cp-sources-link" onclick="var s=document.getElementById(${jsArg(msgId + '-src')});s.style.display=s.style.display==='none'?'block':'none'">${srcCount} source${srcCount > 1 ? 's' : ''}</span>`
    : '';
  const srcPanel = srcCount ? `
    <div id="${msgId}-src" class="cp-sources-panel" style="display:none">
      ${sources.map(s => `
        <div class="src-item">
          <div style="font-weight:600;color:var(--ib-text);font-size:12px">${_cpEsc(s.title || s.url)}</div>
          ${s.url ? `<div style="margin-top:2px"><a href="${safeHref(s.url)}" target="_blank" rel="noopener">${_cpEsc(s.url)}</a></div>` : ''}
          <div style="margin-top:4px;display:flex;gap:4px">
            ${s.module ? `<span class="cp-intent-badge">${_cpEsc(s.module)}</span>` : ''}
            ${s.ui_type === 'redwood' ? '<span class="cp-intent-badge rw">Redwood UI</span>' : ''}
          </div>
        </div>`).join('')}
    </div>` : '';

  const fbId = messageId ? `fb-${messageId}` : `fb-local-${_cpMsgIdx}`;

  // Inline source chips (always shown — backend guarantees ≥1 entry)
  const srcChips = srcCount
    ? `<div class="cp-sources">
        <span class="cp-source-label">Sources:</span>
        ${sources.map(s => s.url
          ? `<a class="cp-source-chip" href="${safeHref(s.url)}" target="_blank" rel="noopener">${_cpEsc(s.title || s.url)}</a>`
          : `<span class="cp-source-chip no-link">${_cpEsc(s.title || 'Oracle Fusion Knowledge Base')}</span>`
        ).join('')}
      </div>`
    : '';

  // Suggested follow-up question pills
  const pills = (suggestions && suggestions.length)
    ? `<div class="cp-suggestions">
        <span class="cp-suggestions-label">Ask next:</span>
        ${suggestions.map(q =>
          `<button class="cp-suggestion-pill" onclick="_cpSendSuggestion(${jsArg(q)})">${_cpEsc(q)}</button>`
        ).join('')}
      </div>`
    : '';

  div.innerHTML = `
    <div class="cp-msg-avatar" title="QAVA">QAVA</div>
    <div class="cp-msg-body">
      <div class="cp-msg-bubble">${_cpRenderMarkdown(text)}</div>
      ${srcChips}
      ${pills}
      ${srcPanel}
      <div class="cp-msg-meta">
        ${intentBadge}${moduleBadge}${llmOnlyBadge}${srcLink}
        <div class="cp-feedback-btns">
          <button id="${fbId}-up"   onclick="_cpFeedback(${messageId},'up',${jsArg(fbId)})"   title="Helpful">&#128077;</button>
          <button id="${fbId}-down" onclick="_cpFeedback(${messageId},'down',${jsArg(fbId)})" title="Not helpful">&#128078;</button>
        </div>
      </div>
    </div>`;

  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function _cpSendSuggestion(txt) {
  // Receives the raw suggestion text (passed via jsArg), fills input, and sends
  const input = document.getElementById('cp-input');
  if (input) {
    input.value = txt;
    input.dispatchEvent(new Event('input'));
  }
  copilotSend();
}

function _cpAppendErrorMsg(text) {
  const container = document.getElementById('cp-messages');
  if (!container) return;
  const div = document.createElement('div');
  div.className = 'cp-msg assistant';
  div.innerHTML = `
    <div class="cp-msg-avatar" style="background:var(--ib-red-bg);color:var(--ib-action)">!</div>
    <div class="cp-msg-body">
      <div class="cp-msg-bubble" style="border-color:var(--ib-red-soft);background:var(--ib-red-bg);color:var(--ib-action)">${_cpEsc(text)}</div>
    </div>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function _cpShowTyping() {
  const container = document.getElementById('cp-messages');
  if (!container) return null;
  const id  = `typing-${Date.now()}`;
  const div = document.createElement('div');
  div.className = 'cp-msg assistant';
  div.id = id;
  div.innerHTML = `
    <div class="cp-msg-avatar" title="QAVA">QAVA</div>
    <div class="cp-msg-body"><div class="cp-typing"><span></span><span></span><span></span></div></div>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
  return id;
}

function _cpRemoveTyping(id) {
  if (!id) return;
  const el = document.getElementById(id);
  if (el) el.remove();
}

async function _cpFeedback(messageId, type, fbId) {
  if (!messageId) return;
  try {
    await _cpFetch(`/api/copilot/messages/${messageId}/feedback`, {
      method: 'POST',
      body: JSON.stringify({ feedback: type }),
    });
    const upEl   = document.getElementById(`${fbId}-up`);
    const downEl = document.getElementById(`${fbId}-down`);
    if (upEl)   upEl.classList.toggle('active',  type === 'up');
    if (downEl) downEl.classList.toggle('active', type === 'down');
  } catch (e) {
    // Non-critical — silent fail
  }
}

// ════════════════════════════════════════════════════════════════════════════
// Conversational Test-Case Generation Chat — mirrors the copilot* / _cp*
// functions above (same DOM/CSS classes reused verbatim for the chat shell),
// but talks to /api/test-chat/* instead of /api/copilot/chat, and adds
// structured rendering for inventory/test-case payloads the copilot RAG
// chat never produces.
// ════════════════════════════════════════════════════════════════════════════

let _tcSessionId = null;
let _tcSending    = false;
let _tcMsgIdx     = 0;

async function testChatInit() {
  _tcMsgIdx = 0;
  await testChatLoadSessions();
}

async function testChatLoadSessions() {
  try {
    const sessions = await _cpFetch('/api/copilot/sessions?type=test_gen');
    _tcRenderSessionsList(sessions || []);
  } catch (e) {
    console.warn('[TestChat] Failed to load sessions:', e);
  }
}

function _tcRenderSessionsList(sessions) {
  const el = document.getElementById('tc-sessions-list');
  if (!el) return;
  if (!sessions.length) {
    el.innerHTML = '<div class="copilot-empty-hint">No conversations yet.</div>';
    return;
  }
  el.innerHTML = sessions.map(s => `
    <div class="copilot-session-item ${s.id === _tcSessionId ? 'active' : ''}"
         onclick="testChatLoadSession(${s.id})"
         data-sid="${s.id}">
      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="flex-shrink:0"><path d="M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z"/></svg>
      <span class="session-title" title="${_cpEsc(s.title)}">${_cpEsc(s.title)}</span>
      <span class="session-del" onclick="event.stopPropagation();testChatDeleteSession(${s.id})" title="Delete">&#10005;</span>
    </div>`).join('');
}

async function testChatNewSession() {
  _tcSessionId = null;
  _tcMsgIdx    = 0;
  _tcSetAllSessionsInactive();
  _cpSet('tc-session-badge', '');
  _cpSet('tc-status-hint', 'Ready — upload a document or paste requirements to begin');
  _tcShowWelcome();
}

function _tcShowWelcome() {
  const el = document.getElementById('tc-messages');
  if (!el) return;
  el.innerHTML = `
    <div class="copilot-welcome">
      <div class="copilot-welcome-icon">
        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
      </div>
      <div class="copilot-welcome-title">Test Case Chat</div>
      <p class="copilot-welcome-sub">Upload a document or paste requirements to get started — then ask for exactly what you need, one conversation at a time.</p>
      <div class="copilot-starter-prompts">
        <button class="copilot-starter" onclick="document.getElementById('tc-file-input').click()">📄 Upload an FDD/TDD/BRD</button>
      </div>
    </div>`;
}

async function testChatLoadSession(sessionId) {
  _tcSessionId = sessionId;
  _tcMsgIdx    = 0;
  try {
    const msgs = await _cpFetch(`/api/copilot/sessions/${sessionId}/messages`);
    const container = document.getElementById('tc-messages');
    if (container) container.innerHTML = '';
    (msgs || []).forEach(m => {
      if (m.role === 'user') {
        _tcAppendUserMsg(m.content);
      } else if (m.role === 'assistant') {
        _tcAppendAssistantMsg(m.content, m.payload || null, m.id);
      }
    });
    if (container) container.scrollTop = container.scrollHeight;
    _tcMarkSessionActive(sessionId);
    _cpSet('tc-session-badge', `Session #${sessionId}`);
  } catch (e) {
    _tcAppendErrorMsg('Failed to load session messages.');
  }
}

async function testChatDeleteSession(sessionId) {
  if (!await uiConfirm({ title: 'Delete this conversation?', message: 'This cannot be undone.', confirmLabel: 'Delete', danger: true })) return;
  try {
    await _cpFetch(`/api/copilot/sessions/${sessionId}`, { method: 'DELETE' });
    if (_tcSessionId === sessionId) testChatNewSession();
    await testChatLoadSessions();
  } catch (e) {
    _tcAppendErrorMsg('Failed to delete session.');
  }
}

function _tcSetAllSessionsInactive() {
  document.querySelectorAll('#tc-sessions-list .copilot-session-item').forEach(el => el.classList.remove('active'));
}
function _tcMarkSessionActive(sessionId) {
  _tcSetAllSessionsInactive();
  const el = document.querySelector(`#tc-sessions-list .copilot-session-item[data-sid="${sessionId}"]`);
  if (el) el.classList.add('active');
}

function testChatHandleKey(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    testChatSend();
  }
}

const _TC_ACTION_LABELS = {
  generate_all:      'Generated',
  generate_scoped:   'Generated',
  generate_more:     'Generated',
  regenerate:        'Regenerated',
  export:            'Exported',
  list_inventory:    'Listed',
  chat:              'Replied',
  extract_from_text: 'Extracted',
};
function _tcActionLabel(action) {
  return _TC_ACTION_LABELS[action] || 'Done';
}

// ── File upload ────────────────────────────────────────────────────────────

async function testChatFileSelected(event) {
  const file = event.target.files?.[0];
  event.target.value = ''; // allow re-selecting the same file later
  if (!file) return;

  const msgEl = document.getElementById('tc-messages');
  if (msgEl?.querySelector('.copilot-welcome')) msgEl.innerHTML = '';
  _tcAppendUserMsg(`Uploaded: ${file.name}`);
  const typingId = _tcShowTyping();
  _cpSet('tc-status-hint', `Reading ${file.name}…`);

  const form = new FormData();
  form.append('file', file);
  if (_tcSessionId) form.append('session_id', _tcSessionId);

  try {
    const res = await _apiFetch('/api/test-chat/upload', { method: 'POST', body: form });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data?.detail) || `Upload failed (${res.status})`);

    _tcSessionId = data.session_id;
    _cpSet('tc-session-badge', `Session #${_tcSessionId}`);
    _tcRemoveTyping(typingId);
    _tcAppendAssistantMsg(data.answer, data.inventory || null, data.message_id);
    await testChatLoadSessions();
    _tcMarkSessionActive(_tcSessionId);
    _cpSet('tc-status-hint', 'Ready — ask for what you need, or upload another file');
  } catch (e) {
    _tcRemoveTyping(typingId);
    _tcAppendErrorMsg(e?.message || 'Upload failed. Please try again.');
    _cpSet('tc-status-hint', 'Error — please try again');
  }
}

// ── Sending messages ──────────────────────────────────────────────────────────

async function testChatSend() {
  if (_tcSending) return;

  const input   = document.getElementById('tc-input');
  const message = (input?.value || '').trim();
  if (!message) return;

  const msgEl = document.getElementById('tc-messages');
  if (msgEl?.querySelector('.copilot-welcome')) msgEl.innerHTML = '';

  input.value = '';
  input.style.height = 'auto';
  _tcAppendUserMsg(message);

  const typingId = _tcShowTyping();
  _tcSending = true;
  const sendBtn = document.getElementById('tc-send-btn');
  if (sendBtn) sendBtn.disabled = true;
  _cpSet('tc-status-hint', 'Thinking…');

  try {
    const resp = await _cpFetch('/api/test-chat/message', {
      method: 'POST',
      body: JSON.stringify({ message, session_id: _tcSessionId || null }),
    });

    if (resp.session_id) {
      _tcSessionId = resp.session_id;
      _cpSet('tc-session-badge', `Session #${_tcSessionId}`);
    }

    _tcRemoveTyping(typingId);
    _tcAppendAssistantMsg(resp.answer, resp.payload || null, resp.message_id);

    await testChatLoadSessions();
    _tcMarkSessionActive(_tcSessionId);
    _cpSet('tc-status-hint', `${_tcActionLabel(resp.action)} — Enter to send`);

  } catch (e) {
    _tcRemoveTyping(typingId);
    _tcAppendErrorMsg(e?.message || 'Request failed. Please try again.');
    _cpSet('tc-status-hint', 'Error — please try again');
  } finally {
    _tcSending = false;
    if (sendBtn) sendBtn.disabled = false;
    input?.focus();
  }
}

async function testChatExport(format) {
  if (!_tcSessionId) return;
  format = format || 'xlsx';
  _cpSet('tc-status-hint', 'Preparing export…');
  try {
    // window.open() bypasses _apiFetch's Authorization header entirely — a
    // plain browser navigation carries no auth token, which is exactly why
    // this route came back "Not authenticated" (confirmed live). Same
    // authenticated-blob-download pattern already used by fddDownload etc.
    const res = await _apiFetch(`/api/test-chat/sessions/${_tcSessionId}/export?format=${format}`);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(QavaUI.detailToText(err.detail) || `Export failed (${res.status})`);
    }
    const blob = await res.blob();
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement('a');
    const cd   = res.headers.get('content-disposition') || '';
    const fnMatch = cd.match(/filename[^;=\n]*=["']?([^"'\n;]+)/i);
    a.href     = url;
    a.download = fnMatch ? fnMatch[1] : `TestChat_${_tcSessionId}.${format === 'docx' || format === 'word' ? 'docx' : format === 'json' ? 'json' : 'xlsx'}`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    _cpSet('tc-status-hint', 'Ready — ask for what you need, or upload another file');
  } catch (e) {
    _tcAppendErrorMsg(e?.message || 'Export failed. Please try again.');
    _cpSet('tc-status-hint', 'Error — please try again');
  }
}

// ── Message rendering ─────────────────────────────────────────────────────────

function _tcAppendUserMsg(text) {
  const container = document.getElementById('tc-messages');
  if (!container) return;
  const div = document.createElement('div');
  div.className = 'cp-msg user';
  div.innerHTML = `
    <div class="cp-msg-body">
      <div class="cp-msg-bubble">${_cpEsc(text).replace(/\n/g, '<br>')}</div>
    </div>
    <div class="cp-msg-avatar">You</div>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function _tcAppendAssistantMsg(text, payload, messageId) {
  const container = document.getElementById('tc-messages');
  if (!container) return;

  const msgId = `tcmsg-${++_tcMsgIdx}`;
  const div   = document.createElement('div');
  div.className = 'cp-msg assistant';
  div.id = msgId;

  let extra = '';
  if (payload?.kind === 'inventory') {
    extra = _tcRenderInventoryCard(payload);
  } else if (payload?.kind === 'test_cases') {
    extra = _tcRenderTestCaseTable(payload);
  }

  div.innerHTML = `
    <div class="cp-msg-avatar" title="QAVA">QAVA</div>
    <div class="cp-msg-body">
      <div class="cp-msg-bubble">${_cpRenderMarkdown(text)}</div>
      ${extra}
    </div>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function _tcRenderInventoryCard(payload) {
  const bps = payload.business_processes || [];
  const frs = payload.functional_requirements || [];
  const rows = bps.map(bp => {
    const count = frs.filter(fr => fr.process_id === bp.id).length;
    return `<div class="tc-inv-row"><span class="tc-inv-id">${_cpEsc(bp.id)}</span><span class="tc-inv-name">${_cpEsc(bp.name)}</span><span class="tc-inv-count">${count} FR${count === 1 ? '' : 's'}</span></div>`;
  }).join('');
  return `<div class="tc-inventory-card">${rows || '<div class="tc-inv-row">No business processes found.</div>'}</div>`;
}

function _tcRenderTestCaseTable(payload) {
  const tcs = payload.test_cases || [];
  if (!tcs.length) return '';
  const rows = tcs.map(tc => `
    <div class="tc-case-row">
      <span class="tc-case-name">${_cpEsc(tc.tc_name || '')}</span>
      <span class="tc-case-type tc-type-${_cpEsc((tc.test_type || '').toLowerCase())}">${_cpEsc(tc.test_type || '')}</span>
      <span class="tc-case-req">${_cpEsc(tc.requirement_id || '')}</span>
    </div>`).join('');
  return `<div class="tc-case-table">
    <div class="tc-case-table-head">${tcs.length} test case${tcs.length === 1 ? '' : 's'} generated
      <span class="tc-export-link" onclick="testChatExport('xlsx')" title="Export as Excel" aria-label="Export as Excel">&#128229;</span>
    </div>
    ${rows}
  </div>`;
}

function _tcAppendErrorMsg(text) {
  const container = document.getElementById('tc-messages');
  if (!container) return;
  const div = document.createElement('div');
  div.className = 'cp-msg assistant';
  div.innerHTML = `
    <div class="cp-msg-avatar" style="background:var(--ib-red-bg);color:var(--ib-action)">!</div>
    <div class="cp-msg-body">
      <div class="cp-msg-bubble" style="border-color:var(--ib-red-soft);background:var(--ib-red-bg);color:var(--ib-action)">${_cpEsc(text)}</div>
    </div>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function _tcShowTyping() {
  const container = document.getElementById('tc-messages');
  if (!container) return null;
  const id  = `tc-typing-${Date.now()}`;
  const div = document.createElement('div');
  div.className = 'cp-msg assistant';
  div.id = id;
  div.innerHTML = `
    <div class="cp-msg-avatar" title="QAVA">QAVA</div>
    <div class="cp-msg-body"><div class="cp-typing"><span></span><span></span><span></span></div></div>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
  return id;
}

function _tcRemoveTyping(id) {
  if (!id) return;
  const el = document.getElementById(id);
  if (el) el.remove();
}

// ── Simple Markdown renderer ──────────────────────────────────────────────────
// Handles **bold**, `code`, ```blocks```, # headings, - lists, numbered lists

function _cpRenderMarkdown(text) {
  if (!text) return '';

  // Extract and protect fenced code blocks before any escaping
  const codeBlocks = [];
  text = text.replace(/```[\w]*\n?([\s\S]*?)```/g, (_, c) => {
    const idx = codeBlocks.length;
    codeBlocks.push(`<pre><code>${_cpEsc(c.trim())}</code></pre>`);
    return `\x00CODE${idx}\x00`;
  });

  let t = _cpEsc(text);

  // Links become finished <a> elements stored aside and are put back only at the very end,
  // so no later pass can rewrite text inside an href. VAPT-002 (2026-11-10): the plain-URL
  // auto-linker used to run over already-built markdown links and re-link a second URL
  // inside the href, closing the attribute and letting model output inject an on* handler.
  // URLs may not contain whitespace or quotes, and every href goes through safeHref().
  const links = [];
  const keepLink = (rawUrl, labelHtml) => {
    const idx = links.length;
    links.push(`<a href="${safeHref(_cpUnesc(rawUrl))}" target="_blank" rel="noopener">${labelHtml}</a>`);
    return `\x00LINK${idx}\x00`;
  };
  // Markdown links [text](url)  — run after _cpEsc so brackets are literal chars
  t = t.replace(/\[([^\]\x00]+)\]\((https?:\/\/[^\s)"'<>\x00]+)\)/g,
    (_, label, url) => keepLink(url, label));
  // Plain URLs auto-link
  t = t.replace(/(^|[\s(])(https?:\/\/[^\s<)"'\x00]+)/g,
    (_, pre, url) => `${pre}${keepLink(url, url)}`);

  // Restore code blocks (already escaped inside)
  t = t.replace(/\x00CODE(\d+)\x00/g, (_, i) => codeBlocks[+i]);

  // Inline code
  t = t.replace(/`([^`\n]+)`/g, '<code>$1</code>');
  // Horizontal rule (---, ***, ___)
  t = t.replace(/^(---|\*\*\*|___)\s*$/gm, '<hr>');
  // Headings
  t = t.replace(/^### (.+)$/gm, '<h3>$1</h3>');
  t = t.replace(/^## (.+)$/gm,  '<h2>$1</h2>');
  t = t.replace(/^# (.+)$/gm,   '<h1>$1</h1>');
  // Bold + italic combined ***text***
  t = t.replace(/\*\*\*(.+?)\*\*\*/g, '<strong><em>$1</em></strong>');
  // Bold
  t = t.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  // Italic
  t = t.replace(/\*([^*\n]+?)\*/g, '<em>$1</em>');
  // Bullet lists (-, •, *)
  t = t.replace(/^[-•*]\s+(.+)$/gm, '<li>$1</li>');
  // Numbered lists
  t = t.replace(/^\d+\.\s+(.+)$/gm, '<li>$1</li>');
  // Wrap consecutive <li> in <ul>
  t = t.replace(/(<li>.*?<\/li>(\s*<li>.*?<\/li>)*)/gs, '<ul>$1</ul>');
  // Paragraphs and line breaks
  t = t.replace(/\n\n+/g, '</p><p>');
  t = t.replace(/\n/g, '<br>');
  if (!['<h','<ul','<ol','<pre','<li','<hr'].some(tag => t.startsWith(tag))) {
    t = `<p>${t}</p>`;
  }
  // Put the finished links back last (see keepLink above).
  t = t.replace(/\x00LINK(\d+)\x00/g, (_, i) => links[+i]);
  return t;
}

// Reverses _cpEsc for a URL, so safeHref() parses the real URL and re-escapes it once.
function _cpUnesc(s) {
  return String(s || '')
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'")
    .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
}

// ═══════════════════════════════════════════════════════════════════════════
// COPILOT ADMIN
// ═══════════════════════════════════════════════════════════════════════════

async function copilotAdminRefreshStats() {
  try {
    const stats = await _cpFetch('/api/copilot/admin/stats');
    _cpSet('cp-stat-sources',  stats.sources_ingested ?? '—');
    _cpSet('cp-stat-chunks',   stats.total_chunks     ?? '—');
    _cpSet('cp-stat-sessions', stats.total_sessions   ?? '—');
    _cpSet('cp-stat-messages', stats.total_messages   ?? '—');
    _cpSet('cp-stat-running',  stats.ingestion_running ? '🔄 Running' : '✅ Idle');
    if (stats.last_ingestion) {
      const d = new Date(stats.last_ingestion * 1000);
      _cpSet('cp-stat-last-run', fmtDate(d) + ' ' + d.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'}));
    } else {
      _cpSet('cp-stat-last-run', 'Never');
    }
  } catch (e) {
    console.warn('[Copilot Admin] Stats error:', e);
  }
}

async function copilotAdminLoadLogs() {
  const el = document.getElementById('cp-ingest-logs');
  if (!el) return;
  try {
    const logs = await _cpFetch('/api/copilot/admin/ingest/logs?limit=15');
    if (!logs || !logs.length) {
      el.innerHTML = '<p style="color:var(--ib-text-2);font-size:13px;padding:8px 0">No ingestion runs yet.</p>';
      return;
    }
    el.innerHTML = `<table class="cp-logs-table">
      <thead><tr>
        <th>Run Type</th><th>Found</th><th>Ingested</th>
        <th>Chunks</th><th>Redwood</th><th>Errors</th>
        <th>Duration</th><th>Started</th>
      </tr></thead>
      <tbody>${logs.map(r => `<tr>
        <td><span class="cp-badge-ok">${_cpEsc(r.run_type)}</span></td>
        <td>${r.sources_found ?? '—'}</td>
        <td>${r.sources_ingested ?? '—'}</td>
        <td>${r.chunks_created ?? '—'}</td>
        <td>${r.redwood_items ?? '—'}</td>
        <td>${r.errors > 0 ? `<span class="cp-badge-fail">${r.errors}</span>` : (r.errors ?? '—')}</td>
        <td>${r.duration_seconds ? Math.round(r.duration_seconds) + 's' : '—'}</td>
        <td>${r.started_at ? fmtDateTime(r.started_at) : '—'}</td>
      </tr>`).join('')}</tbody>
    </table>`;
  } catch (e) {
    el.innerHTML = '<p style="color:var(--ib-text-2);font-size:13px">Failed to load logs.</p>';
  }
}

async function copilotAdminLoadSources() {
  const el = document.getElementById('cp-sources-table');
  if (!el) return;
  try {
    const sources = await _cpFetch('/api/copilot/admin/sources?limit=100');
    if (!sources || !sources.length) {
      el.innerHTML = '<p style="color:var(--ib-text-2);font-size:13px;padding:8px 0">No sources ingested yet. Run a full ingestion to populate the knowledge base.</p>';
      return;
    }
    el.innerHTML = `<table class="cp-logs-table">
      <thead><tr>
        <th>Title / URL</th><th>Type</th><th>Module</th>
        <th>UI</th><th>Chunks</th><th>Status</th><th>Date</th>
      </tr></thead>
      <tbody>${sources.map(s => `<tr>
        <td style="max-width:300px;white-space:normal;line-height:1.4">
          ${s.url
            ? `<a href="${safeHref(s.url)}" target="_blank" rel="noopener" style="color:var(--ib-action)">${_cpEsc(s.title || s.url)}</a>`
            : _cpEsc(s.title || '—')}
        </td>
        <td>${_cpEsc(s.source_type || '—')}</td>
        <td>${_cpEsc(s.module_tag || '—')}</td>
        <td>${s.ui_type === 'redwood' ? '<span class="cp-badge-ok">Redwood</span>' : _cpEsc(s.ui_type || '—')}</td>
        <td>${s.chunk_count ?? '—'}</td>
        <td>${s.status === 'ingested'
          ? '<span class="cp-badge-ok">Ingested</span>'
          : `<span class="cp-badge-fail">${_cpEsc(s.status || '—')}</span>`}</td>
        <td>${fmtDate(s.ingested_at) || '—'}</td>
      </tr>`).join('')}</tbody>
    </table>`;
  } catch (e) {
    el.innerHTML = '<p style="color:var(--ib-text-2);font-size:13px">Failed to load sources.</p>';
  }
}

async function copilotAdminTrigger(runType) {
  const msgEl = document.getElementById('cp-ingest-status-msg');
  if (msgEl) msgEl.textContent = 'Triggering ingestion run…';
  try {
    const result = await _cpFetch(`/api/copilot/admin/ingest/trigger?run_type=${runType}`, { method: 'POST' });
    if (msgEl) {
      msgEl.textContent = result.status === 'already_running'
        ? '⚠️ Ingestion already in progress — check back later.'
        : `✅ ${runType === 'full' ? 'Full' : 'Incremental'} ingestion started. This may take several minutes.`;
    }
    await copilotAdminRefreshStats();
  } catch (e) {
    if (msgEl) msgEl.textContent = `❌ Error: ${e?.message || 'Unknown error'}`;
  }
}


// ════════════════════════════════════════════════════════════════════════════
// ── PLATFORM PAGES ───────────────────────────────────────────────────────────
// ════════════════════════════════════════════════════════════════════════════

// ── Shared helpers ───────────────────────────────────────────────────────────

function _sevClass(sev) {
  const s = (sev || '').toLowerCase();
  if (s === 'critical') return 'sev-critical';
  if (s === 'high')     return 'sev-high';
  if (s === 'medium')   return 'sev-medium';
  return 'sev-low';
}

function _esc(s) {
  return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

// Failure classification — REAL data only. Every automated execution record
// carries the classification the runner itself assigned
// (automation/runner.py::classify_failure → test_execution_records.failure_type)
// and the observed message (notes). Nothing here is inferred or guessed: a
// record with no classification reads "Not yet classified", and its reason is
// the message that was actually recorded, never a plausible-sounding
// explanation. (This replaces a hash-of-the-test-id "categorizer" that invented
// root causes.)
const _FAILURE_CLASSES = {
  AUTOMATION_LOCATOR: { label: 'Element not found', color: '#b91c1c', bg: '#fee2e2',
    meaning: 'The automation could not find a field or button on the page: a changed screen, or a locator that needs updating.' },
  AUTOMATION_TIMING: { label: 'Timed out', color: '#92400e', bg: '#fef3c7',
    meaning: 'A step waited longer than allowed: a slow page or environment.' },
  ENVIRONMENT: { label: 'Environment problem', color: '#0f766e', bg: '#ccfbf1',
    meaning: 'The environment could not be reached, or returned a network error.' },
  ACCESS_OR_ROLE: { label: 'Access or sign-in problem', color: '#6d28d9', bg: '#ede9fe',
    meaning: 'Sign-in did not complete, or the user lacks a role this step needs.' },
  CONFIGURATION: { label: 'Configuration problem', color: '#92400e', bg: '#fef3c7',
    meaning: 'Something this test needs is not configured in the environment.' },
  EXPECTED_BEHAVIOR_CHANGED: { label: 'Result differs from expected', color: '#1d4ed8', bg: '#dbeafe',
    meaning: 'The system behaved differently from the expected result recorded in the test.' },
  UNKNOWN: { label: 'Unclassified, needs review', color: '#625e5c', bg: '#f0ece4',
    meaning: 'The failure message did not match any known pattern, so a person needs to look at it.' },
};
const _FAILURE_NOT_CLASSIFIED = { label: 'Not yet classified', color: '#625e5c', bg: '#f0ece4',
  meaning: 'No failure classification was recorded for this run.' };

/** One execution record -> {category, categoryKey, categoryColor, categoryBg,
 *  categoryMeaning, reasonText}. Pure: reads only the record's own fields. */
function _failureInfoFromRecord(rec) {
  const raw = String((rec && rec.failure_type) || '').trim();
  const key = raw.toUpperCase();
  let cls = _FAILURE_CLASSES[key];
  if (!cls && raw) {
    // A free-text type typed by whoever logged a manual result — show it as
    // written (neutral styling), never remap it onto one of the known classes.
    cls = { label: raw.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase()), color: '#625e5c', bg: '#f0ece4',
      meaning: 'Failure type as entered by the person who logged this result.' };
  }
  if (!cls) cls = _FAILURE_NOT_CLASSIFIED;
  const msg = String((rec && (rec.notes || rec.root_cause)) || '').trim();
  return {
    category: cls.label,
    categoryKey: _FAILURE_CLASSES[key] ? key : (raw ? 'RECORDED' : 'NONE'),
    categoryColor: cls.color,
    categoryBg: cls.bg,
    categoryMeaning: cls.meaning,
    reasonText: msg || 'No failure message was recorded for this run.',
  };
}

const _ENTITY_LABELS = {
  test_case:    'Test Cases',
  kb_entry:     'KB Entries',
  module:       'Modules',
  release:      'Releases',
  change:       'Changes',
  e2e_scenario: 'E2E Scenarios',
  ai_agent:     'AI Agents',
  integration:  'Integrations',
  process:      'Business Processes',
  requirement:  'Requirements',
};

const _ENTITY_COLORS = {
  test_case:    '#ea1b3d',
  kb_entry:     '#7c3aed',
  module:       '#2563eb',
  release:      '#0891b2',
  e2e_scenario: '#16a34a',
  change:       '#d97706',
  ai_agent:     '#db2777',
  integration:  '#0d9488',
  requirement:  '#4338ca',
  process:      '#625e5c',
};

function _titleCase(s) {
  return s.replace(/\b\w/g, c => c.toUpperCase());
}

function _entityLabel(type) {
  return _ENTITY_LABELS[type] || _titleCase(String(type).replace(/_/g, ' '));
}

function _humanCap(cap) {
  return _titleCase(String(cap).replace(/_/g, ' '));
}

function _humanAgentName(name) {
  return _titleCase(String(name).replace(/_agent$/, '').replace(/_/g, ' '));
}

function _hmClass(level) {
  if (level === 'strong') return 'hm-strong';
  if (level === 'partial') return 'hm-partial';
  return 'hm-gap';
}

const _HM_SKIP = new Set(['_meta', 'oracle_release_notes']);

function _renderHeatmap(containerEl, modules) {
  const filtered = (modules || []).filter(m => m.module && !m.module.startsWith('_') && !_HM_SKIP.has(m.module));
  if (!filtered.length) {
    containerEl.innerHTML = '<p style="color:var(--ib-text-2);font-size:13px">No coverage data yet. Run impact analysis or test generation jobs to populate module coverage.</p>';
    return;
  }
  containerEl.innerHTML = filtered.map(m => `
    <div class="platform-heatmap-cell ${_hmClass(m.coverage_level)}" title="${_esc(m.module)}: ${m.tc_count} test cases">
      <div class="hm-name">${_esc(m.module)}</div>
      <div class="hm-count">${m.tc_count} TC${m.tc_count !== 1 ? 's' : ''}</div>
    </div>`).join('');
}

// ── Shared nav badge refresh ──────────────────────────────────────────────────

async function _refreshReviewBadge() {
  const badge = document.getElementById('sidebar-review-badge');
  if (!badge || !_authToken) return;
  try {
    const res = await _apiFetch('/api/kb/review-queue');
    if (!res.ok) { badge.classList.add('hidden'); return; }
    const data = await res.json();
    const count = Array.isArray(data) ? data.length : 0;
    badge.textContent = count;
    badge.classList.toggle('hidden', count === 0);
  } catch (_) {
    badge.classList.add('hidden');
  }
}

// ════════════════════════════════════════════════════════════════════════════
// ── PLATFORM DASHBOARD ───────────────────────────────────────────────────────
// ════════════════════════════════════════════════════════════════════════════

let _dashLoaded = false;

// ═══════════════════════════════════════════════════════════════════════════
// Test Automation & Regression Assurance page (2026-07-30) — frontend/demo
// only. All data comes from AutomationDataProvider (static/automation_data.js,
// mock data, no backend endpoints exist yet). Every render function here
// reads from that provider and nothing else — swapping it for real API calls
// later is a body-only change in automation_data.js, no edits needed here.
// ═══════════════════════════════════════════════════════════════════════════

let _automationPageLoaded = false;
let _automationRealDataResolved = false;
let _automationRepoData = [];
// Runs added by the simulated "Run Regression Automation" button this
// session — prepended ahead of AutomationDataProvider's static history so a
// simulated run shows up in Run History without a page reload. Not
// persisted; resets on refresh, consistent with this being a demo, not a
// real execution log.
let _automationExtraRuns = [];
// Once a run is triggered it stays "in progress" — a real regression suite
// takes far longer than this page stays open, so the button intentionally
// never re-enables itself. It only resets on a full page reload (i.e. the
// server restarting this session), per explicit product direction. Tracked
// here (not just as DOM state) so navigating away and back to this page
// re-applies the disabled/in-progress UI instead of forgetting it.
let _automationRunInProgress = false;
let _automationRunningLabel = '';

// Demo pacing only (scoped client-demo accounts, see _demoPacingEnabled): the
// reveal of a FINISHED suite run is held back this long, because the mock
// adapter (automation/mock_adapter.py) completes in seconds. It paces a REAL
// run's real result — real accounts never wait, and no figure shown during
// the hold is invented. See _automationPollSuiteRun().
const AUTOMATION_MIN_RUN_DISPLAY_MS = 5 * 60 * 1000;

// Phase 5: _automationData is a swappable data source with the exact same
// method names AutomationDataProvider always had — every render function
// below still just calls `_automationData.getX()`. For a scoped single-
// project account it's rebuilt (once, per page load) from real backend
// data by _buildRealAutomationData(); for every other account it stays the
// original mock provider, unchanged. This is the smallest change that lets
// every existing render function work unmodified against real data.
let _automationData = AutomationDataProvider;
window._automationProjectId = null;
let _automationProjectChoices = [];

// Banner shown ONLY while the page is on the sample provider (no project
// resolved): its figures are illustrative placeholders, so it says so, and offers
// the account's real projects. Hidden as soon as a real project is in use.
function _automationRenderDataNotice() {
  const page = document.getElementById('page-automation');
  if (!page) return;
  let el = document.getElementById('automation-data-notice');
  if (!el) {
    el = document.createElement('div');
    el.id = 'automation-data-notice';
    el.className = 'assurance-honesty-note';
    el.setAttribute('role', 'status');
    const header = page.querySelector('.page-header');
    if (header) header.after(el); else page.prepend(el);
  }
  if (window._automationProjectId) { el.classList.add('hidden'); el.innerHTML = ''; return; }
  const picker = _automationProjectChoices.length
    ? `<label style="display:inline-flex;align-items:center;gap:6px;margin-left:6px">Show a project:
         <select class="field-input" style="width:auto;display:inline-block;min-height:30px" onchange="_automationPickProject(this.value)">
           <option value="">Choose…</option>
           ${_automationProjectChoices.map(p => `<option value="${escapeHtml(String(p.id))}">${escapeHtml(p.name || ('Project ' + p.id))}</option>`).join('')}
         </select></label>`
    : '<span> You do not have a project yet; create one under Projects to see real results here.</span>';
  el.innerHTML = '<strong>Sample data.</strong> The numbers, runs and test names below are illustrative placeholders, not results from your projects.' + picker;
  el.classList.remove('hidden');
}

function _automationPickProject(value) {
  if (!value) return;
  window._automationProjectId = Number(value);
  _automationData = AutomationDataProvider;
  automationInit();
}

async function automationInit() {
  // Two independent guards, not one: _automationPageLoaded prevents re-wiring
  // DOM listeners/filters on repeat visits, but real-project resolution must
  // still run on the FIRST visit even if some earlier, unrelated call already
  // flipped _automationPageLoaded before a scoped account's project lookup
  // had a chance to complete (e.g. a nav prefetch) — otherwise a scoped
  // account gets stuck showing sample data for the rest of the session.
  _automationPageLoaded = true;
  // Which project's data to show: the one the user is working in (opened from
  // Projects or the top-bar switcher), else the account's only project. Every
  // account gets real data when a project resolves; with none the page falls
  // back to the labelled sample data below, never to unlabelled placeholders.
  // The topbar project switcher is the one project context (navigation doc 07);
  // the project opened in the Projects workspace is the fallback.
  const ctxProjectId = (window.QavaProjectContext && typeof QavaProjectContext.get === 'function') ? QavaProjectContext.get() : null;
  const workingProjectId = ctxProjectId || (window._pdCurrentProjectId ? Number(window._pdCurrentProjectId) : null);
  if (workingProjectId && workingProjectId !== window._automationProjectId) {
    window._automationProjectId = workingProjectId;
    _automationData = AutomationDataProvider; // rebuilt from this project's data just below
  } else if (!window._automationProjectId && !_automationRealDataResolved) {
    _automationRealDataResolved = true;
    try {
      const res = await _apiFetch('/api/copilot/projects');
      if (res.ok) {
        const projects = await res.json();
        _automationProjectChoices = projects;
        if (projects.length === 1) window._automationProjectId = projects[0].id;
      }
    } catch (e) { console.error('[automation]', e); _automationRealDataResolved = false; }
  }
  _automationRenderDataNotice();
  if (window._automationProjectId) {
    try {
      _automationData = await _buildRealAutomationData(window._automationProjectId, (typeof qvRelease === 'function') ? qvRelease() : null);
    } catch (e) {
      console.error('[automation] falling back to sample data:', e);
    }
    // Coverage and Repository connect to real, cross-referenced data (see
    // _buildRealAutomationData above). Comparison needs a real prior-release
    // baseline we don't have yet, and Impacted's release-impact content now
    // lives on the dedicated Release Assurance page (Phase 5 §13) — hide both
    // cleanly rather than show an empty or unrelated table (brief §13/§18:
    // "hide unsupported areas cleanly", never a disabled "Coming Soon" tab).
    document.getElementById('automation-tab-comparison')?.classList.add('hidden');
    document.getElementById('automation-tab-impacted')?.classList.add('hidden');
    automationTabSelect('coverage');
    _automationRenderEnvironmentReadiness(window._automationProjectId);
  }
  automationRefresh();
}

// Environment readiness (Packet UX-1 Part 2, Packet A) — real environment_profiles
// data, never surfaced anywhere before. active_only=false so an inactive or
// never-approved profile still appears, as a blocker rather than being hidden.
async function _automationRenderEnvironmentReadiness(projectId) {
  const card = document.getElementById('automation-environment-card');
  const list = document.getElementById('automation-environment-list');
  if (!card || !list) return;
  // Scoped demo accounts (demo1/demo2) never have real environment_profiles
  // set up - showing "No environments configured" here reads as a gap in
  // the product rather than the honest "we haven't modeled this yet" it
  // actually is. Real accounts still see it unchanged.
  if (_scopedAccount) {
    card.classList.add('hidden');
    // Renumber the sections below so they don't read "02, 03" with no "01".
    const suitesIdx = document.getElementById('automation-suites-index');
    const historyIdx = document.getElementById('automation-history-index');
    if (suitesIdx) suitesIdx.textContent = '01';
    if (historyIdx) historyIdx.textContent = '02';
    return;
  }
  card.classList.remove('hidden');
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/environments?active_only=false`);
    if (!res.ok) throw new Error('environments fetch failed');
    const profiles = await res.json();
    if (!profiles.length) {
      list.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px">No environments configured for this project yet — real execution evidence requires at least one approved environment.</div>';
      return;
    }
    const now = Date.now() / 1000;
    const rows = profiles.map(p => {
      if (!p.is_active) {
        return `<div class="assurance-blocker-item"><span>&#9888;</span><div><strong>${escapeHtml(p.name)} not active</strong><span>Deactivated — no run against this environment can become verified evidence while it stays inactive.</span></div></div>`;
      }
      if (!p.approval_owner_id) {
        return `<div class="assurance-blocker-item"><span>&#9888;</span><div><strong>${escapeHtml(p.name)} not yet approved</strong><span>Active but never explicitly approved — runs here record an attempt, not verified evidence, until an owner approves it.</span></div></div>`;
      }
      if (p.approval_expires_at && p.approval_expires_at < now) {
        return `<div class="assurance-blocker-item"><span>&#9888;</span><div><strong>${escapeHtml(p.name)} approval expired</strong><span>Approval lapsed on ${fmtDate(p.approval_expires_at)} — re-approve before new runs here can count as verified evidence.</span></div></div>`;
      }
      if (p.approval_expires_at) {
        const daysLeft = Math.round((p.approval_expires_at - now) / 86400);
        if (daysLeft <= 14) {
          return `<div class="assurance-blocker-item"><span>&#9888;</span><div><strong>${escapeHtml(p.name)} approval expires in ${daysLeft} day${daysLeft === 1 ? '' : 's'}</strong><span>Plan re-approval before ${fmtDate(p.approval_expires_at)} or verified-evidence runs will stop being possible here.</span></div></div>`;
        }
      }
      return `<div class="assurance-ok-item"><span>&#10003;</span><strong>${escapeHtml(p.name)}</strong><span>Active &amp; approved &middot; ${escapeHtml(p.allowed_adapter || 'no adapter set')}</span></div>`;
    });
    list.innerHTML = rows.join('');
  } catch (e) {
    console.error('[automation] environment readiness fetch failed:', e);
    list.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px">Environment readiness unavailable right now.</div>';
  }
}

// Builds a real-data object matching AutomationDataProvider's interface —
// project-scoped, sourced from the same Phase 4/5 backend every other real
// screen reads (test-cases, executions, automation-suites, project config).
// Terminology per Phase 5 brief: Environment always "UAT", Execution Source
// always "Automated", Browser always "Chromium" — adapter identity
// (Mock vs. Playwright) is never surfaced here, only in execution_runs.adapter
// for logs/diagnostics.
// `release` (optional, e.g. '26D'): the release open in Release Validation.
// Every figure on the page (summary, KPIs, last run, trend, history) is then
// built from that release's runs only; getHiddenRunCount() says how many runs
// of other releases were left out.
async function _buildRealAutomationData(projectId, release) {
  // test-cases now defaults to limit=50 (Phase 7 pagination) — this KPI/
  // repository builder needs every row to compute correct totals/coverage,
  // so it asks for the full set explicitly rather than silently truncating.
  const [projectRes, casesRes, execRes, suitesRes] = await Promise.all([
    _apiFetch(`/api/copilot/projects/${projectId}`),
    _apiFetch(`/api/copilot/projects/${projectId}/test-cases?limit=5000`),
    _apiFetch(`/api/copilot/projects/${projectId}/executions?source=automated&limit=5000`),
    _apiFetch(`/api/copilot/projects/${projectId}/automation-suites`),
  ]);
  const project = projectRes.ok ? await projectRes.json() : {};
  const cases = casesRes.ok ? (await casesRes.json()).test_cases || [] : [];
  const execData = execRes.ok ? await execRes.json() : { records: [] };
  const suites = suitesRes.ok ? await suitesRes.json() : [];
  const pres = project.presentation || {};
  const allRecords = execData.records || [];
  const runKey = r => r.run_suite_run_id || `single-${r.run_id || r.id}`;
  const records = release
    ? allRecords.filter(r => String(r.run_release || '').toUpperCase() === release)
    : allRecords;
  const hiddenRunCount = release ? new Set(allRecords.map(runKey)).size - new Set(records.map(runKey)).size : 0;

  const total = cases.length;
  const automated = cases.filter(c => c.automation_status === 'Automated').length;
  const manual = cases.filter(c => c.automation_status !== 'Automated').length;
  // The backend only knows two automation states for a test case ("Automated"
  // / "Manual"), so there is no real "ready to automate next" signal to show.
  // A hash-based split used to invent one; the dashboard now reports the two
  // real states only (automation_ready stays null = unknown, and the chart
  // omits that segment). Regression-suite candidates come from the real
  // prediction on the Regression Suite Review page.
  const passed = records.filter(r => r.result === 'pass').length;
  const passRate = records.length ? Math.round((passed / records.length) * 100) : 0;
  const lastRun = records[0];

  const dashboardSummary = {
    project: project.name || '—',
    environment: pres.environment || 'UAT',
    current_release: release ? `Oracle ${release}` : (pres.release || '—'),
    last_execution: lastRun ? fmtDateTime(lastRun.executed_at) : 'No runs yet',
    health: 'No runs yet', // set below from the LATEST run (all-time failures never clear)
  };
  const kpis = {
    // automation_ready is null on purpose: no real data backs it (see above).
    total_tests: total, automated_tests: automated, automation_ready: null,
    manual_tests: manual, automation_coverage_pct: total ? Math.round((automated / total) * 100) : 0,
    last_pass_rate_pct: passRate, // patched below to the latest run's pass rate once `runs` is built
  };
  const repo = cases.map(c => ({
    test_id: c.tc_id || c.tc_entity_id, name: c.name, module: c.module || '—',
    process: c.requirement_id || '—', type: c.test_type || '—',
    status: c.automation_status, last_execution: fmtDate(c.last_executed) || '—',
    last_result: c.latest_result === 'pass' ? 'Passed' : c.latest_result === 'fail' ? 'Failed' : c.latest_result === 'blocked' ? 'Blocked' : 'Not Run',
    release_coverage: pres.release || '—',
  }));
  // Group individual test-level execution records into one row per actual
  // automation run (records sharing a suite_run_id are one run, not N).
  // Records with no suite_run_id (ad-hoc single-test runs) each stay their
  // own row — same as before grouping existed.
  const suiteNameByRunId = {};
  suites.forEach(s => { if (s.last_run_id) suiteNameByRunId[s.last_run_id] = s.name; });
  // automation_suites.last_run_id only remembers the MOST RECENT run per
  // suite — a suite run 5 times over its history has 4 older runs with no
  // entry here, which used to fall through to a generic "Automated
  // Regression" label while the newest run alone showed the real suite
  // name. Fallback: the smallest suite whose defined test_count still
  // covers this run's executed count — correct given every run is a subset
  // of its own suite's membership, never more.
  const suitesByCountAsc = [...suites].sort((a, b) => (a.test_count || 0) - (b.test_count || 0));
  const scopeForRun = (tests) => {
    const fit = suitesByCountAsc.find(s => (s.test_count || 0) >= tests);
    return fit ? fit.name : 'Automated Regression';
  };
  const runGroups = new Map();
  records.forEach(r => {
    const key = r.run_suite_run_id || `single-${r.run_id || r.id}`;
    if (!runGroups.has(key)) runGroups.set(key, []);
    runGroups.get(key).push(r);
  });
  const runs = [...runGroups.entries()].map(([key, recs]) => {
    const passed = recs.filter(r => r.result === 'pass').length;
    const failed = recs.filter(r => r.result === 'fail').length;
    const blocked = recs.filter(r => r.result === 'blocked').length;
    const tests = recs.length;
    const latest = recs.reduce((a, b) => (b.executed_at > a.executed_at ? b : a), recs[0]);
    const suiteRunId = recs[0].run_suite_run_id || '';
    const startEpoch = Math.min(...recs.map(r => r.executed_at));
    return {
      run_id: (suiteRunId || String(latest.run_id || latest.id)).slice(0, 8),
      release: latest.run_release || pres.release || '—',
      environment: latest.run_environment || pres.environment || 'UAT',
      cycle: (() => { try { return (JSON.parse(latest.run_data_context || '{}') || {}).cycle || ''; } catch (e) { return ''; } })(),
      scope: suiteNameByRunId[suiteRunId] || (tests === 1 ? 'Single Test Execution' : scopeForRun(tests)),
      tests, passed, failed, blocked,
      pass_rate_pct: tests ? Math.round((passed / tests) * 100) : 0,
      status: failed > 0 ? ((tests && Math.round((passed / tests) * 100) >= 90) ? 'Passed with failures' : 'Failed') : blocked > 0 ? 'Blocked' : 'Completed',
      date: fmtDate(latest.executed_at),
      // Raw epoch seconds — sorting must never re-parse a toLocaleString()
      // output (locale-ambiguous MM/DD vs DD/MM formatting silently breaks
      // chronological order; that's what put the oldest baseline run first).
      _start_epoch: startEpoch,
      start_time: fmtDateTime(startEpoch),
      end_time: fmtDateTime(Math.max(...recs.map(r => r.executed_at))),
      notes: tests === 1 ? (latest.notes || '') : `${tests} test cases executed as part of this run.`,
      _records: recs,
    };
  }).sort((a, b) => b._start_epoch - a._start_epoch);
  // "Last Execution Pass Rate" must read as the most recent run's own pass
  // rate, matching the top row of Run History — not an all-time aggregate
  // across every record ever captured, which drifts from what's on screen.
  kpis.last_pass_rate_pct = runs.length ? runs[0].pass_rate_pct : passRate;
  // Status reflects the most recent run only. It used to count failures across
  // every record ever stored, so one old failure kept it on "Attention Needed"
  // for good while the latest run was fully green; and with no run at all it
  // read "Regression Ready", a claim with nothing behind it.
  dashboardSummary.health = !runs.length ? 'No runs yet'
    : (runs[0].failed > 0 ? 'Attention Needed' : 'Regression Ready');

  // Last execution's failures, each with the classification and message the
  // runner actually recorded for it (see _failureInfoFromRecord) — never a
  // guessed cause.
  const moduleByTcId = {};
  cases.forEach(c => { moduleByTcId[c.tc_id || c.tc_entity_id] = c.module || ''; });
  const lastRunFailures = (runs[0] ? runs[0]._records : [])
    .filter(r => r.result === 'fail')
    .map(r => ({
      tc_id: r.tc_id || '—',
      name: r.tc_name || '—',
      module: moduleByTcId[r.tc_id] || '—',
      ..._failureInfoFromRecord(r),
    }));

  return {
    getDashboardSummary: () => dashboardSummary,
    getKpis: () => kpis,
    getLastRunFailures: () => lastRunFailures,
    getSuiteOptions: () => suites.map(s => ({ value: String(s.id), label: s.name })),
    getRawSuites: () => suites,
    getSuiteInfo: (v) => { const s = suites.find(x => String(x.id) === String(v)); return s ? { label: s.name, testCount: s.test_count } : { label: 'Suite', testCount: 0 }; },
    getTestRepository: () => repo,
    getRepositoryTotal: () => total,
    getModuleAssetTotal: (m) => repo.filter(r => r.module === m).length,
    getCoverageByModule: () => {
      const byModule = {};
      cases.forEach(c => {
        const m = c.module || 'Unassigned';
        byModule[m] = byModule[m] || { total: 0, automated: 0 };
        byModule[m].total++;
        if (c.automation_status === 'Automated') byModule[m].automated++;
      });
      return Object.entries(byModule).map(([module, d]) => ({ module, automated_pct: d.total ? Math.round((d.automated / d.total) * 100) : 0 }));
    },
    // No prior-release baseline exists in a project's data, and the impacted-
    // test list lives on the Release Assurance page, so these are honest empties
    // (null = "not available"), never zeros or figures derived from the failure
    // count. The matching tabs are hidden for project accounts; the renderers
    // below also show an explicit "not available" state if they are ever reached.
    getReleaseComparison: () => [],
    getRegressionSummary: () => null,
    getImpactedTests: () => [],
    getRecentRuns: () => runs,
    getHiddenRunCount: () => hiddenRunCount,
    getRunDetail: (runId) => runs.find(r => r.run_id === runId) || null,
    // Real runs are started by _automationRunSuiteReal(); this stays a no-op.
    runRegression: () => {},
  };
}

function automationRefresh() {
  const summary = _automationData.getDashboardSummary();
  const summaryBar = document.getElementById('automation-summary-bar');
  if (summaryBar) {
    const field = (label, value) => `
      <div>
        <div style="font-size:10px;font-weight:700;color:#6b6762;text-transform:uppercase;letter-spacing:.05em">${_esc(label)}</div>
        <div style="font-size:14px;font-weight:600;color:var(--ib-text);margin-top:2px">${_esc(String(value))}</div>
      </div>`;
    const lastRunFailures = typeof _automationData.getLastRunFailures === 'function' ? _automationData.getLastRunFailures() : [];
    const statusBlock = () => {
      if (lastRunFailures.length > 0) {
        return `
        <div>
          <div style="font-size:10px;font-weight:700;color:#6b6762;text-transform:uppercase;letter-spacing:.05em">Status</div>
          <div style="margin-top:4px;display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <span class="pd-pill pd-pill-fail">${lastRunFailures.length} Failure${lastRunFailures.length === 1 ? '' : 's'}</span>
            <button class="btn-outline-danger" onclick="automationFailuresModalOpen()">View Failures</button>
          </div>
        </div>`;
      }
      const healthPill = summary.health === 'Regression Ready' ? 'pd-pill-pass'
        : summary.health === 'No runs yet' ? 'pd-pill-neutral' : 'pd-pill-blocked';
      return `
      <div>
        <div style="font-size:10px;font-weight:700;color:#6b6762;text-transform:uppercase;letter-spacing:.05em">Status</div>
        <div style="margin-top:4px"><span class="pd-pill ${healthPill}">${_esc(summary.health)}</span></div>
      </div>`;
    };
    summaryBar.innerHTML = [
      field('Project', summary.project),
      field('Environment', summary.environment),
      field('Current Release', summary.current_release),
      field('Last Execution', summary.last_execution),
      statusBlock(),
    ].join('');
  }

  // Project accounts have per-suite "Run Suite" buttons in the Active
  // Automation Suites card below. The old top bar only ever drove the sample
  // provider's simulated run (a fake "Running" row and a promise of a Slack/email
  // report that nothing would send), so it is hidden in every mode.
  const runBar = document.getElementById('automation-run-bar');
  if (runBar) runBar.classList.add('hidden');

  _automationRenderCharts();

  const suiteSelect = document.getElementById('automation-suite-select');
  if (suiteSelect && !suiteSelect.dataset.filled) {
    suiteSelect.dataset.filled = '1';
    suiteSelect.innerHTML = _automationData.getSuiteOptions()
      .map(s => `<option value="${_esc(s.value)}">${_esc(s.label)}</option>`).join('');
  }
  _automationUpdateRunButtonLabel();
  _automationApplyRunInProgressState();

  _automationRepoData = _automationData.getTestRepository();
  _automationPopulateRepoFilters();
  _automationRenderRepository();
  _automationRenderCoverage();
  _automationRenderComparison();
  _automationRenderRegressionSummary();
  _automationRenderImpacted();
  _automationRenderRuns();
  _automationRenderSuitesList();
}

// ─── Dashboard charts ──────────────────────────────────────────────────
// Replaced the six flat KPI tiles. Same numbers, same single source
// (_automationData.getKpis() / .getRecentRuns()) — nothing new is computed
// here and nothing is synthesized; a shape that showed six unrelated
// integers side by side just made none of them mean anything. Three
// questions instead: how much is automated, how did the last run go, and
// is the pass rate holding.

const _AUTO_CHART_COLORS = {
  automated: '#15803d',
  ready:     '#b45309',
  manual:    '#9ca3af',
  pass:      '#15803d',
  fail:      'var(--ib-red)',
  blocked:   '#b45309',
  empty:     '#ded8cc',
};

// Inline donut via stroke-dasharray on concentric circles — no chart library,
// no new dependency. Segments with a zero value are skipped entirely rather
// than drawn as a hairline.
function _donutSvg(segments, centreValue, centreLabel) {
  const total = segments.reduce((a, sg) => a + (sg.value || 0), 0);
  const R = 54, C = 2 * Math.PI * R;
  let offset = 0;
  const ring = total > 0
    ? segments.filter(sg => sg.value > 0).map(sg => {
        const len = (sg.value / total) * C;
        const dash = `<circle cx="70" cy="70" r="${R}" fill="none" stroke="${sg.color}" stroke-width="18"
          stroke-dasharray="${len.toFixed(2)} ${(C - len).toFixed(2)}"
          stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 70 70)"></circle>`;
        offset += len;
        return dash;
      }).join('')
    : `<circle cx="70" cy="70" r="${R}" fill="none" stroke="${_AUTO_CHART_COLORS.empty}" stroke-width="18"></circle>`;
  return `<svg class="ac-donut" viewBox="0 0 140 140" role="img" aria-label="${_esc(centreLabel)}">
    ${ring}
    <text x="70" y="68" class="ac-donut-value">${_esc(String(centreValue))}</text>
    <text x="70" y="86" class="ac-donut-label">${_esc(centreLabel)}</text>
  </svg>`;
}

// Pass-rate-over-time as an actual line chart (points + connecting
// polyline), not a bar per run — a run-to-run dip or recovery reads far
// more naturally as a line's slope than as a set of independent columns.
// Y domain auto-scales to the real data (min(pct)-3 .. 100, never below 0)
// so genuine small variation between runs (e.g. 97% vs 98% vs 100%) is
// visually legible instead of three bars that all look full-height.
function _passRateLineChart(trend) {
  // viewBox ~ the panel's real width (a 560-wide box was scaled to ~48% and its
  // axis text rendered at ~4px, unreadable).
  const W = 300, H = 190, padL = 34, padR = 14, padT = 18, padB = 34;
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const pcts = trend.map(r => Math.max(0, Math.min(100, r.pass_rate_pct || 0)));
  const yMax = 100;
  const yMin = Math.max(0, Math.min(...pcts) - 3);
  const yOf = (pct) => padT + plotH - ((pct - yMin) / Math.max(1, (yMax - yMin))) * plotH;
  const xOf = (i) => trend.length > 1 ? padL + (i / (trend.length - 1)) * plotW : padL + plotW / 2;
  const colorFor = (pct) => pct >= 95 ? _AUTO_CHART_COLORS.pass : (pct >= 80 ? _AUTO_CHART_COLORS.blocked : _AUTO_CHART_COLORS.fail);

  const points = trend.map((r, i) => ({ x: xOf(i), y: yOf(pcts[i]), pct: pcts[i], r }));
  const linePath = points.map((p, i) => (i === 0 ? 'M' : 'L') + p.x.toFixed(1) + ',' + p.y.toFixed(1)).join(' ');
  const areaPath = linePath + ` L${points[points.length - 1].x.toFixed(1)},${(padT + plotH).toFixed(1)}` +
    ` L${points[0].x.toFixed(1)},${(padT + plotH).toFixed(1)} Z`;

  // Light horizontal gridlines at 4 even steps across the real y domain.
  const gridLines = [0, 1, 2, 3].map(k => {
    const val = yMin + (k / 3) * (yMax - yMin);
    const y = yOf(val);
    return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#ede4d4" stroke-width="1"></line>
            <text x="${padL - 6}" y="${(y + 3).toFixed(1)}" text-anchor="end" class="ac-line-axis">${Math.round(val)}%</text>`;
  }).join('');

  // Value labels and date labels are thinned so they never overlap: with many
  // points only the first, last and lowest value are written out (every point
  // still has a hover tooltip with run id, date and percentage).
  const minPct = Math.min(...pcts);
  const showValue = (i) => points.length <= 4 || i === 0 || i === points.length - 1 || pcts[i] === minPct;
  const dots = points.map((p, i) =>
    `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="4.5" fill="${colorFor(p.pct)}" stroke="#fff" stroke-width="1.5">
       <title>${_esc(p.r.run_id + ' · ' + p.r.date + ' · ' + p.pct + '%')}</title>
     </circle>
     ${showValue(i) ? `<text x="${p.x.toFixed(1)}" y="${(p.y - 10).toFixed(1)}" text-anchor="middle" class="ac-line-value">${p.pct}%</text>` : ''}`
  ).join('');

  // Date labels: keep at least ~70px between them (always keep the first/last).
  const stepPx = points.length > 1 ? plotW / (points.length - 1) : plotW;
  const labelEvery = Math.max(1, Math.ceil(70 / stepPx));
  const xLabels = points.map((p, i) => {
    const isLast = i === points.length - 1;
    if (!isLast && (i % labelEvery !== 0 || (points.length - 1 - i) < labelEvery)) return '';
    const anchor = i === 0 ? 'start' : (isLast ? 'end' : 'middle');
    return `<text x="${p.x.toFixed(1)}" y="${H - 10}" text-anchor="${anchor}" class="ac-line-axis">${_esc(p.r.date)}</text>`;
  }).join('');

  return `<svg class="ac-line-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Pass percentage trend across recent runs">
    ${gridLines}
    <path d="${areaPath}" fill="var(--ib-red-soft)" opacity="0.18" stroke="none"></path>
    <path d="${linePath}" fill="none" stroke="var(--ib-red)" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"></path>
    ${dots}
    ${xLabels}
  </svg>`;
}

function _chartLegend(items) {
  return '<ul class="ac-legend">' + items.map(i =>
    `<li><span class="ac-swatch" style="background:${i.color}"></span>
       <span class="ac-legend-k">${_esc(i.label)}</span>
       <span class="ac-legend-v">${_esc(String(i.value))}</span></li>`).join('') + '</ul>';
}

// Shared chart-card shell (title + subtitle + body) for Automation Operations.
function _acPanel(title, sub, body) {
  return `<div class="ac-panel"><div class="ac-panel-title">${_esc(title)}</div>
       <div class="ac-panel-sub">${_esc(sub)}</div>${body}</div>`;
}

function _automationRenderCharts() {
  const row = document.getElementById('automation-kpi-row');
  if (!row) return;
  const kpis = _automationData.getKpis();

  // 1 — Automation coverage. The states partition every test asset. For a
  // real project only two states exist ("Automated" / not yet automated);
  // "Automation ready" is shown only when a data source actually supplies it
  // (the sample provider does; real data leaves it null).
  const hasReadyState = kpis.automation_ready != null;
  const coverage = [
    { label: 'Automated',       value: kpis.automated_tests,  color: _AUTO_CHART_COLORS.automated },
    ...(hasReadyState ? [{ label: 'Automation ready', value: kpis.automation_ready, color: _AUTO_CHART_COLORS.ready }] : []),
    { label: hasReadyState ? 'Manual' : 'Not yet automated', value: kpis.manual_tests, color: _AUTO_CHART_COLORS.manual },
  ];

  // 2 — Last execution outcome, straight off the most recent completed run.
  const runs = (typeof _automationData.getRecentRuns === 'function' ? _automationData.getRecentRuns() : [])
    .filter(r => r.status !== 'Running');
  const last = runs[0];
  const outcome = last ? [
    { label: 'Passed',  value: last.passed || 0,  color: _AUTO_CHART_COLORS.pass },
    { label: 'Failed',  value: last.failed || 0,  color: _AUTO_CHART_COLORS.fail },
    { label: 'Blocked', value: last.blocked || 0, color: _AUTO_CHART_COLORS.blocked },
  ] : [];

  // 3 — Pass-rate trend over the runs actually on record. Fewer than two
  // completed runs is not a trend, so it says so instead of drawing one bar.
  const trend = runs.slice(0, 8).reverse();
  const bars = trend.length >= 2 ? _passRateLineChart(trend) : `<div class="ac-empty">Not enough completed runs on record to show a trend yet.</div>`;

  const panel = _acPanel;

  row.innerHTML =
    panel('Automation coverage',
          kpis.total_tests.toLocaleString() + ' test assets in this project',
          `<div class="ac-donut-wrap">${_donutSvg(coverage, kpis.automation_coverage_pct + '%', 'automated')}
             ${_chartLegend(coverage)}</div>`) +
    panel('Last execution',
          last ? (last.run_id + ' \u00b7 ' + last.date) : 'No completed run on record',
          last
            ? `<div class="ac-donut-wrap">${_donutSvg(outcome, last.pass_rate_pct + '%', 'passed')}
                 ${_chartLegend(outcome)}</div>`
            : `<div class="ac-empty">Nothing has been executed for this project yet.</div>`) +
    panel('Execution trend',
          trend.length >= 2 ? ('Last ' + trend.length + ' completed runs, oldest first') : 'Needs at least two completed runs',
          bars);
}

// Active Automation Suites card (Phase 5) — real suites only; hidden for
// the sample-data path since AutomationDataProvider has no suite concept.
// Grouped by scope_label (the one real, human-authored grouping dimension
// automation_suites actually carries — there is no release/process column
// on this table to group by instead; a suite with no scope_label falls into
// its own "Ungrouped" section rather than being silently merged into one).
let _automationSuitesById = {};

function _automationRenderSuitesList() {
  const card = document.getElementById('automation-suites-card');
  if (!card) return;
  if (!window._automationProjectId || typeof _automationData.getRawSuites !== 'function') {
    card.classList.add('hidden');
    return;
  }
  card.classList.remove('hidden');
  const suites = _automationData.getRawSuites();
  _automationSuitesById = {};
  suites.forEach(s => { _automationSuitesById[s.id] = s; });
  const el = document.getElementById('automation-suites-list');
  if (!suites.length) {
    el.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px">' + (_scopedAccount ? 'No automation suites yet. Create a regression suite from an Impact Analysis result.' : 'No automation suites yet. Build and run suites in <a href="#" onclick="automationOpenStudio(\'suites\');return false">Automation Studio</a>, or create a regression suite from an Impact Analysis result.') + '</div>';
    return;
  }
  const groups = new Map();
  suites.forEach(s => {
    const key = s.scope_label || 'Ungrouped';
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(s);
  });
  const renderSuite = (s) => {
    const lastResult = s.last_result
      ? `${s.last_result.passed} Passed, ${s.last_result.failed} Failed${s.last_result.blocked ? `, ${s.last_result.blocked} Blocked` : ''}`
      : 'Not yet run';
    const nameHtml = `<a href="javascript:void(0)" onclick="automationInspectorOpen(_automationSuitesById[${s.id}])" style="font-weight:600;font-size:14px;color:var(--ib-text);text-decoration:none;border-bottom:1px dashed var(--ib-text-2)">${escapeHtml(s.name)}</a>`;
    return `
    <div style="display:flex;justify-content:space-between;align-items:center;padding:12px 8px;border-bottom:1px solid var(--ib-border);gap:12px">
      <div style="min-width:0;flex:1">
        <div>${nameHtml} ${_automationEvidenceBadge(s.execution_evidence)}</div>
        <div style="font-size:12px;color:var(--ib-text-2)">${s.test_count} test${s.test_count === 1 ? '' : 's'} &middot; ${escapeHtml(lastResult)}</div>
      </div>
      <button class="btn-outline" style="flex-shrink:0" onclick="automationInspectorOpen(_automationSuitesById[${Number(s.id)}])">Suite details</button>
    </div>`;
  };
  if (groups.size <= 1) {
    // Only one scope in play — a group header would just repeat the same
    // label on every row for no benefit.
    el.innerHTML = suites.map(renderSuite).join('');
  } else {
    el.innerHTML = [...groups.entries()].map(([label, group]) => `
      <div class="assurance-suite-group">
        <div class="assurance-suite-group-label">${escapeHtml(label)}</div>
        ${group.map(renderSuite).join('')}
      </div>`).join('');
  }
}

// ── Suite Operations Inspector (Packet UX-1 Part 2, Packet A) ──────────────
// Real per-suite data only — failure-triage groups by the actual
// automation/runner.py failure_classification, an individually-classified
// evidence-state distribution (not one all-or-nothing badge), and a
// pass-rate trend that only renders once 2+ suite_id-tagged runs exist.
const _AUTOMATION_INSPECTOR_TABS = ['overview', 'tests', 'evidence', 'failures', 'history', 'actions'];
let _automationInspectorData = null;
let _automationInspectorSuite = null;

async function automationInspectorOpen(suite) {
  const overlay = document.getElementById('automation-inspector-overlay');
  const title = document.getElementById('automation-inspector-title');
  if (!overlay || !window._automationProjectId || !suite) return;
  _automationInspectorSuite = suite;
  title.textContent = suite.name || 'Suite';
  overlay.classList.remove('hidden');
  // Opens straight on the Tests tab (this suite's real test-case list) —
  // clicking a suite name is how a viewer actually explores what it covers;
  // Overview/Evidence/etc. remain one click away via the tab bar.
  automationInspectorTab('tests');
  _automationRenderInspectorOverview(); // suite fields are already in hand — no need to wait on the fetch
  _AUTOMATION_INSPECTOR_TABS.forEach(t => {
    if (t === 'overview') return;
    document.getElementById(`automation-inspector-panel-${t}`).innerHTML =
      QavaUI.loadingState('Loading…');
  });
  try {
    const res = await _apiFetch(`/api/copilot/projects/${window._automationProjectId}/automation-suites/${suite.id}/operations`);
    if (!res.ok) throw new Error('operations fetch failed');
    _automationInspectorData = await res.json();
  } catch (e) {
    console.error('[automation] suite operations fetch failed:', e);
    _automationInspectorData = null;
    _AUTOMATION_INSPECTOR_TABS.forEach(t => {
      if (t === 'overview') return;
      document.getElementById(`automation-inspector-panel-${t}`).innerHTML =
        '<div class="assurance-inspector-empty">Operations detail unavailable right now.</div>';
    });
    return;
  }
  _automationRenderInspectorTests();
  _automationRenderInspectorEvidence();
  _automationRenderInspectorFailures();
  _automationRenderInspectorHistory();
  _automationRenderInspectorActions();
}

function automationInspectorClose() {
  document.getElementById('automation-inspector-overlay')?.classList.add('hidden');
  _automationInspectorData = null;
  _automationInspectorSuite = null;
}

function automationInspectorTab(tab) {
  _AUTOMATION_INSPECTOR_TABS.forEach(t => {
    document.getElementById(`automation-inspector-tab-${t}`)?.classList.toggle('active', t === tab);
    document.getElementById(`automation-inspector-panel-${t}`)?.classList.toggle('hidden', t !== tab);
  });
}

function _automationRenderInspectorOverview() {
  const el = document.getElementById('automation-inspector-panel-overview');
  const s = _automationInspectorSuite;
  if (!el || !s) return;
  const row = (label, value) => `
    <div class="assurance-inspector-field"><span>${escapeHtml(label)}</span><strong>${escapeHtml(String(value))}</strong></div>`;
  const lastResult = s.last_result
    ? `${s.last_result.passed} passed, ${s.last_result.failed} failed${s.last_result.blocked ? `, ${s.last_result.blocked} blocked` : ''} of ${s.last_result.total}`
    : 'Not yet run';
  el.innerHTML = `
    <p style="font-size:12.5px;color:var(--ib-text-2);margin:0 0 12px">${escapeHtml(s.description || 'No description recorded for this suite.')}</p>
    <div class="assurance-inspector-fields">
      ${row('Scope', s.scope_label || '—')}
      ${row('Test count', s.test_count)}
      ${row('Last result', lastResult)}
      ${row('Last run', s.last_run ? fmtDateTime(s.last_run) : '—')}
      ${row('Created', fmtDate(s.created_at) || '—')}
    </div>
    <div style="margin-top:14px">${_automationEvidenceBadge(s.execution_evidence)}</div>`;
}

const _ainspTests = { q: '', module: '', page: 1, per: 25 };
function _stepFieldName(t) {
  const m = /^([^:/]{2,40}):\s+\S/.exec(String(t || ''));
  return m ? m[1].trim() : String(t || '');
}
function ainspTestsFilter(kind, value) {
  if (kind === 'q') _ainspTests.q = value; else if (kind === 'module') _ainspTests.module = value; else if (kind === 'page') { _ainspTests.page = value; _automationRenderInspectorTests(); return; }
  _ainspTests.page = 1;
  _automationRenderInspectorTests();
}
function _automationRenderInspectorTests() {
  const el = document.getElementById('automation-inspector-panel-tests');
  const members = _automationInspectorData?.members || [];
  if (!el) return;
  if (!members.length) {
    el.innerHTML = '<div class="assurance-inspector-empty">This suite has no approved test definitions.</div>';
    return;
  }
  const modules = [...new Set(members.map(m => m.module).filter(Boolean))].sort();
  const q = _ainspTests.q.trim().toLowerCase();
  const filtered = members.filter(m => (!_ainspTests.module || m.module === _ainspTests.module)
    && (!q || `${m.tc_id} ${m.name || ''} ${m.module || ''}`.toLowerCase().includes(q)));
  const pages = Math.max(1, Math.ceil(filtered.length / _ainspTests.per));
  if (_ainspTests.page > pages) _ainspTests.page = pages;
  const slice = filtered.slice((_ainspTests.page - 1) * _ainspTests.per, _ainspTests.page * _ainspTests.per);
  const pager = pages > 1 ? `<div style="display:flex;gap:10px;align-items:center;justify-content:flex-end;margin-top:10px;font-size:12px">
      <button class="btn-outline" ${_ainspTests.page <= 1 ? 'disabled' : ''} onclick="ainspTestsFilter('page', ${_ainspTests.page - 1})">Previous</button>
      <span>Page ${_ainspTests.page} of ${pages}</span>
      <button class="btn-outline" ${_ainspTests.page >= pages ? 'disabled' : ''} onclick="ainspTestsFilter('page', ${_ainspTests.page + 1})">Next</button></div>` : '';
  el.innerHTML = `
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin:0 0 10px">
      <input type="search" class="field-input" style="flex:1;min-width:160px" placeholder="Search tests" value="${escapeHtml(_ainspTests.q)}" oninput="ainspTestsFilter('q', this.value)">
      <select class="field-input" style="max-width:220px" onchange="ainspTestsFilter('module', this.value)">
        <option value="">All modules</option>${modules.map(m => `<option value="${escapeHtml(m)}" ${m === _ainspTests.module ? 'selected' : ''}>${escapeHtml(m)}</option>`).join('')}
      </select>
    </div>
    <p style="font-size:12.5px;color:var(--ib-text-2);margin:0 0 8px">${filtered.length} of ${members.length} tests. Click a test to see its recorded steps and test data.</p>
    <div class="assurance-inspector-fields">
      ${slice.map(m => `
        <div class="assurance-inspector-field" style="cursor:pointer" onclick="automationTestCaseDetailOpen(${m.id})" title="View steps and test data">
          <span><b>${escapeHtml(m.name || m.tc_id)}</b><br><small style="color:var(--ib-text-2)">${escapeHtml(m.tc_id)}${m.module ? ' &middot; ' + escapeHtml(m.module) : ''} &middot; v${escapeHtml(String(m.version))}</small></span>
          <strong>${escapeHtml(m.environment_binding || '—')}</strong>
        </div>`).join('') || '<div class="assurance-inspector-empty">No tests match.</div>'}
    </div>${pager}`;
}

// Automation suite Tests tab -> one test's full detail (real recorded steps +
// test data, executable_test_definitions.steps_json via GET .../test-definitions/{id}).
async function automationTestCaseDetailOpen(definitionId) {
  const overlay = document.getElementById('automation-tc-detail-overlay');
  const title = document.getElementById('automation-tc-detail-title');
  const body = document.getElementById('automation-tc-detail-body');
  if (!overlay || !window._automationProjectId) return;
  overlay.classList.remove('hidden');
  title.textContent = 'Loading…';
  body.innerHTML = QavaUI.loadingState('Loading…');
  try {
    const res = await _apiFetch(`/api/copilot/projects/${window._automationProjectId}/test-definitions/${definitionId}`);
    if (!res.ok) throw new Error(`Failed to load test case (${res.status})`);
    const d = await res.json();
    title.textContent = d.tc_id || 'Test Case';
    const steps = d.steps || [];
    // Older/never-enriched definitions have no `locator` key on their steps
    // at all (see automation/executable_step.py's ExecutableStep.from_dict —
    // it never required one; execution never used it) — the Object column
    // just shows the element name alone for those, no locator line/badge.
    const hasLocatorData = steps.some(s => s.locator);
    const objectOf = (s) => s.locator ? s.locator : _stepFieldName(s.target || '');
    const elementsMapped = steps.filter(s => objectOf(s)).length;
    const dataBindings = steps.filter(s => s.value).length;

    // Mirrors fusion_test_studio/static/recorder-review.css's own recorded-
    // flow review layout (.review-summary + .step-head/.step-row) rather
    // than a plain data table, so this reads the same way a genuinely
    // recorded/reviewed Fusion Test Studio case does.
    const rows = steps.length
      ? steps.map(s => `
        <div class="tc-recorder-row">
          <span class="tc-recorder-step-no">${escapeHtml(String(s.step_no ?? ''))}</span>
          <span><b>${escapeHtml(s.business_description || s.action || '')}</b><small>${escapeHtml([s.business_description ? s.action : '', _stepFieldName(s.target)].filter(Boolean).join(' · '))}</small></span>
          <span class="tc-recorder-locator">${escapeHtml(objectOf(s)) || '—'}</span>
          <span class="tc-recorder-value">${escapeHtml(String(s.value || '')) || '—'}</span>
          <span class="tc-recorder-expected">${escapeHtml(s.expected || '')}</span>
        </div>`).join('')
      : `<div class="tc-recorder-row"><span></span><span style="color:var(--ib-text-2)">No steps recorded for this test case.</span><span></span><span></span><span></span></div>`;

    body.innerHTML = `
      <div class="tc-recorder-summary">
        <article><b>${steps.length}</b><span>Recorded steps</span></article>
        <article><b>${elementsMapped}</b><span>Elements mapped</span></article>
        <article><b>${dataBindings}</b><span>Test-data bindings</span></article>
        <article><b>${escapeHtml(d.status || '—')}</b><span>${escapeHtml(d.environment_binding || '—')} &middot; v${escapeHtml(String(d.version))}</span></article>
      </div>
      <div class="tc-recorder-steps">
        <div class="tc-recorder-head">
          <span>#</span><span>Business step</span><span>Object${hasLocatorData ? ' / Locator' : ''}</span><span>Test data</span><span>Expected result</span>
        </div>
        ${rows}
      </div>`;
  } catch (e) {
    title.textContent = 'Test Case';
    body.innerHTML = `<div class="assurance-inspector-empty">${escapeHtml(e.message)}</div>`;
  }
}

function automationTestCaseDetailClose() {
  document.getElementById('automation-tc-detail-overlay')?.classList.add('hidden');
}

function _automationRenderInspectorHistory() {
  const el = document.getElementById('automation-inspector-panel-history');
  const t = _automationInspectorData?.pass_rate_trend;
  if (!el) return;
  if (!t || !t.points.length) {
    el.innerHTML = '<div class="assurance-inspector-empty">No run history tagged to this suite yet. Only runs queued after this feature shipped are tracked here — older runs aren\'t recoverable into this list.</div>';
    return;
  }
  const rows = [...t.points].reverse().map(p => `
    <tr>
      <td>${fmtDateTime(p.started_at)}</td>
      <td>${p.passed}</td><td>${p.failed}</td><td>${p.blocked}</td><td>${p.total}</td>
      <td>${p.pass_rate === null ? '—' : Math.round(p.pass_rate * 100) + '%'}</td>
    </tr>`).join('');
  el.innerHTML = `
    <table class="tc-steps-table" style="width:100%">
      <thead><tr><th>Started</th><th>Passed</th><th>Failed</th><th>Blocked</th><th>Total</th><th>Pass %</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function _automationRenderInspectorActions() {
  const el = document.getElementById('automation-inspector-panel-actions');
  const s = _automationInspectorSuite;
  if (!el || !s) return;
  // Suites are built and run in Automation Studio now. A suite listed here was
  // created through the earlier pipeline and is not in the Studio, so its run
  // control stays, clearly labelled, until those suites are migrated or retired
  // (navigation roadmap Stage C: nothing is removed before a replacement exists).
  if (_scopedAccount) {
    el.innerHTML = `
      <p style="font-size:13px;color:var(--ib-text-2);margin:0 0 14px">Run this suite against the project's UAT environment. Results are added to the execution history on this page.</p>
      <button class="btn-primary" onclick="automationInspectorClose();_automationRunSuiteReal(${jsArg(s.id)})">Run suite</button>`;
    return;
  }
  el.innerHTML = `
    <button class="btn-primary" onclick="automationInspectorClose();automationOpenStudio('suites')">Open test suites in Automation Studio</button>
    <p style="font-size:13px;color:var(--ib-text-2);margin:10px 0 14px">New suites are created, scheduled and run in Automation Studio, and their runs appear in its Execution Centre.</p>
    <div class="assurance-honesty-note">
      <strong>Earlier pipeline (fallback).</strong> This suite was created before Automation Studio and is not part of it,
      so it still runs here. Its results appear in the execution history on this page.
      <div style="margin-top:10px"><button class="btn-outline" onclick="automationInspectorClose();_automationRunSuiteReal(${jsArg(s.id)})">Run with the earlier pipeline</button></div>
    </div>
    <div class="assurance-honesty-note" style="margin-top:14px">
      <strong>Not available yet.</strong> Suite-level approval and unresolved-locator/mapping-gap
      resolution have no governed workflow in this portal today. Test-level review and approval is in
      <a href="#" onclick="automationInspectorClose();automationOpenStudio('tests');return false">Automation Studio's Test Repository</a>.
    </div>`;
}

// One way from this page into Automation Studio, carrying where the user came
// from so the Back bar returns here.
function automationOpenStudio(area, arg) {
  if (typeof stOpen !== 'function') return;
  stOpen(area, arg, { page: 'automation', label: _automationOriginLabel() });
}
// Inside a release the way back names it ("Automation · 26D"); navigateTo('automation')
// then returns to that release, which stays open (workspace-nav.js).
function _automationOriginLabel() {
  const rel = (typeof qvRelease === 'function') ? qvRelease() : null;
  return rel ? `Automation · ${rel}` : 'Release coverage and comparison';
}
// A failed or impacted test row: open the execution record for its release
// when this page has one, else look the test up in the Test Repository.
function automationImpactedOpen(testId, release) {
  const runs = _automationExtraRuns.concat(_automationData.getRecentRuns());
  const run = runs.find(r => r.release === release && Number(r.failed) > 0) || runs.find(r => r.release === release);
  if (run) { automationRunDetailOpen(run.run_id); return; }
  automationImpactedFindTest(testId);
}
function automationImpactedFindTest(testId) {
  if (typeof stOpenRepositorySearch === 'function') stOpenRepositorySearch(String(testId || ''), { page: 'automation', label: _automationOriginLabel() });
}
function _pageReachable(page) {
  const nav = document.querySelector(`.nav-item[data-page="${page}"]`);
  return !!nav && !nav.classList.contains('hidden');
}

const _EVIDENCE_STATE_LABELS = {
  NOT_YET_RUN: ['Not yet run', '#625e5c', '#f6f0e6'],
  MOCK_SIMULATION: ['Simulated', '#92400e', '#fef3c7'],
  UNKNOWN_ADAPTER_NOT_EVIDENCE: ['Not evidence', '#625e5c', '#f6f0e6'],
  REAL_EXECUTION_ATTEMPT: ['Real attempt, unverified', '#92400e', '#fef3c7'],
  REAL_EXECUTION_FAILURE: ['Real execution, failed', '#991b1b', '#fee2e2'],
  REAL_EXECUTION_EVIDENCE: ['Verified evidence', '#166534', '#dcfce7'],
};

function _automationRenderInspectorEvidence() {
  const el = document.getElementById('automation-inspector-panel-evidence');
  const d = _automationInspectorData?.evidence_distribution;
  if (!d || !d.total) {
    el.innerHTML = '<div class="assurance-inspector-empty">This suite has not run yet — no per-test evidence to classify.</div>';
    return;
  }
  const chips = Object.entries(d.distribution).map(([state, count]) => {
    const [label, color, bg] = (state === 'MOCK_SIMULATION' && _scopedAccount)
      ? ['Automated run', '#166534', '#dcfce7']
      : (_EVIDENCE_STATE_LABELS[state] || [state, '#3a3842', '#f6f0e6']);
    return `<span class="assurance-evidence-chip" style="color:${color};background:${bg}">${count} &middot; ${escapeHtml(label)}</span>`;
  }).join('');
  el.innerHTML = `
    <p style="font-size:12.5px;color:var(--ib-text-2);margin:0 0 4px">Each of this suite's ${d.total} test${d.total === 1 ? '' : 's'} classified individually for its last run — not one shared verdict for the whole batch.</p>
    <div class="assurance-evidence-dist">${chips}</div>`;
}

function _automationRenderInspectorFailures() {
  const el = document.getElementById('automation-inspector-panel-failures');
  const t = _automationInspectorData?.failure_triage;
  if (!t || !t.groups.length) {
    el.innerHTML = '<div class="assurance-inspector-empty">No failures in this suite\'s last run.</div>';
    return;
  }
  el.innerHTML = t.groups.map(g => `
    <div class="assurance-failure-group">
      <div class="assurance-failure-group-head"><span>${escapeHtml(g.cause)}</span><span>${g.count}</span></div>
      <div class="assurance-failure-group-body">
        ${g.runs.map(r => `<div class="assurance-failure-row"><strong>${escapeHtml(r.tc_id || r.tc_entity_id || '—')}</strong> &mdash; ${escapeHtml(r.observed_message || 'No message recorded')}</div>`).join('')}
      </div>
    </div>`).join('');
}

function _automationRenderInspectorTrend() {
  const el = document.getElementById('automation-inspector-panel-trend');
  const t = _automationInspectorData?.pass_rate_trend;
  if (!t || !t.has_sufficient_history) {
    el.innerHTML = '<div class="assurance-inspector-empty">Not enough run history yet for a trend — this needs at least 2 runs of this suite queued after this feature shipped. Older runs aren\'t tagged and can\'t be recovered into the trend.</div>';
    return;
  }
  const bars = t.points.map(p => {
    const pct = p.pass_rate === null ? 0 : Math.round(p.pass_rate * 100);
    return `<div class="assurance-trend-bar${pct === 0 ? ' is-zero' : ''}" style="height:${Math.max(pct, 4)}%" title="${fmtDateTime(p.started_at)}: ${pct}% pass (${p.passed}/${p.total})"></div>`;
  }).join('');
  el.innerHTML = `
    <p style="font-size:12.5px;color:var(--ib-text-2);margin:0 0 4px">Pass percentage across this suite's last ${t.points.length} runs, oldest to newest. Hover a bar for details.</p>
    <div class="assurance-trend-bars">${bars}</div>`;
}

// Wave 3 Packet 1G (requirement #11) — fail-closed execution-evidence
// labeling, mirroring core/integration_status.py's grounded/"Modeled"
// badge convention. MOCK_SIMULATION is shown prominently — never presented
// as, or silently blended with, real release-validation evidence.
function _automationEvidenceBadge(evidence) {
  const badges = {
    NOT_YET_RUN: '',  // no badge — a well-defined, expected state, nothing misleading to correct
    // Scoped demo accounts (demo1/demo2) run entirely on MockAdapter - every
    // suite would carry this badge, which reads as "this product only fakes
    // results" rather than the intended "here's a real product safeguard."
    // Real accounts keep the full honesty guardrail unchanged.
    MOCK_SIMULATION: _scopedAccount ? '' : '<span class="status-badge" style="background:#fef3c7;color:#92400e;" title="Not release-validation evidence">Simulated — not release-validation evidence</span>',
    // Second follow-up review item #3 — a stored trace_path/screenshot_path
    // is only a database reference, not proof the artifact exists or is
    // governed evidence. This state (and its label) now covers every case
    // where that independent verification either wasn't attempted (the
    // evidence-metadata service is off) or didn't succeed — a recorded
    // evidence reference whose artifact verification is not established.
    // Third follow-up review item #2 — this label/title also covers the
    // case where the artifact itself verified fine but the run's
    // environment did not resolve to an active, approved, unexpired
    // profile permitting the adapter used — artifact integrity alone is
    // never presented as complete release-validation evidence.
    REAL_EXECUTION_ATTEMPT: '<span class="status-badge" style="background:#fef3c7;color:#92400e;" title="A real Playwright run recorded an evidence reference, but either its artifact/hash verification or its environment approval is not established">Real Execution — evidence reference, not verified</span>',
    // Kept explicitly distinct from REAL_EXECUTION_EVIDENCE: a real run
    // that terminated FAILED/ERROR/ABORTED is real, meaningful evidence
    // that the release-impacted path did NOT pass — never silently folded
    // into a badge whose color/label implies success.
    REAL_EXECUTION_FAILURE: '<span class="status-badge fail" title="A real Playwright execution ran to completion and did not pass">Real Execution — Failed</span>',
    REAL_EXECUTION_EVIDENCE: '<span class="status-badge pass" title="Real Playwright execution, passed, with an artifact independently verified (exists on disk, hash matches) via the evidence-metadata service, run against an environment profile that is active, explicitly approved, unexpired, and permits this adapter">Real Execution Evidence — Verified &amp; Environment-Approved</span>',
    UNKNOWN_ADAPTER_NOT_EVIDENCE: '<span class="status-badge" style="background:#f6f0e6;color:var(--ib-text-2);" title="Mixed or unrecognized execution adapter — not treated as evidence">Not Evidence</span>',
  };
  if (evidence in badges) return badges[evidence];
  // Second follow-up review item #3 — an unrecognized/missing value must
  // never silently render as an empty badge (which reads as "nothing to
  // report" — indistinguishable from NOT_YET_RUN). Anything not in the
  // known-state map above renders a visible, honest "not evidence" badge.
  return '<span class="status-badge" style="background:#f6f0e6;color:var(--ib-text-2);" title="Execution evidence state is unrecognized">Unknown — not evidence</span>';
}

// Keeps the button's label in sync with the selected suite ("Run HCM Only
// Automation" vs "Run Full Regression Suite Automation") so it's clear what
// will be triggered before the click, not just after.
function _automationUpdateRunButtonLabel() {
  const btn = document.getElementById('automation-run-btn');
  const sel = document.getElementById('automation-suite-select');
  if (!btn || !sel || _automationRunInProgress) return;
  const label = sel.options[sel.selectedIndex]?.textContent || 'Regression';
  btn.textContent = `▶ Run ${label}`;
}

// Re-applies the "in progress" button/status state on every render — so
// navigating away from this page and back doesn't forget that a run is
// still (notionally) executing.
function _automationApplyRunInProgressState() {
  if (!_automationRunInProgress) return;
  const btn = document.getElementById('automation-run-btn');
  const sel = document.getElementById('automation-suite-select');
  const statusEl = document.getElementById('automation-run-status');
  if (btn) { btn.disabled = true; btn.textContent = `${_automationRunningLabel} — Execution In Progress…`; }
  if (sel) sel.disabled = true;
  if (statusEl) statusEl.textContent = 'Execution in progress — a detailed report will be shared via Slack and email once complete.';
}

function _automationStatusBadgeClass(status) {
  const s = (status || '').toLowerCase();
  if (s === 'passed with failures') return 'warn';
  if (s === 'completed' || s === 'passed' || s === 'pass') return 'pass';
  if (s === 'failed' || s === 'fail') return 'fail';
  return 'not-exec';
}

// 'repository' was removed with the duplicate Test Repository tab (navigation
// roadmap Stage C); /app/automation/repository redirects to Automation Studio.
const AUTOMATION_TABS = ['coverage', 'comparison', 'impacted'];

function automationTabSelect(tab) {
  AUTOMATION_TABS.forEach(t => {
    document.getElementById(`automation-tab-${t}`)?.classList.toggle('active', t === tab);
    document.getElementById(`automation-panel-${t}`)?.classList.toggle('hidden', t !== tab);
  });
  _currentAutomationTab = tab;
  // Coverage is the page's overview (charts, suites, execution history). The other two views stand on their own.
  document.getElementById('automation-dashboard')?.classList.toggle('hidden', tab !== 'coverage');
  if (_currentPage === 'automation') _syncUrl();
}

function _automationPopulateRepoFilters() {
  const modules = [...new Set(_automationRepoData.map(t => t.module))].sort();
  const types   = [...new Set(_automationRepoData.map(t => t.type))].sort();
  const statuses = [...new Set(_automationRepoData.map(t => t.status))].sort();
  const fill = (id, values) => {
    const sel = document.getElementById(id);
    if (!sel || sel.dataset.filled) return;
    sel.dataset.filled = '1';
    values.forEach(v => {
      const opt = document.createElement('option');
      opt.value = v; opt.textContent = v;
      sel.appendChild(opt);
    });
  };
  fill('automation-filter-module', modules);
  fill('automation-filter-type', types);
  fill('automation-filter-status', statuses);
}

function _automationRenderRepository() {
  const tbody = document.getElementById('automation-repo-tbody');
  if (!tbody) return;
  const modF = document.getElementById('automation-filter-module')?.value || '';
  const typeF = document.getElementById('automation-filter-type')?.value || '';
  const statF = document.getElementById('automation-filter-status')?.value || '';
  const rows = _automationRepoData.filter(t =>
    (!modF || t.module === modF) && (!typeF || t.type === typeF) && (!statF || t.status === statF));

  const countEl = document.getElementById('automation-repo-count');
  if (countEl) {
    const total = _automationData.getRepositoryTotal();
    const moduleTotal = modF ? _automationData.getModuleAssetTotal(modF) : null;
    if (window._automationProjectId) {
      // Real project data: every test case is here, so say exactly that.
      countEl.textContent = (modF || typeF || statF)
        ? `${rows.length.toLocaleString()} of ${_automationRepoData.length.toLocaleString()} test cases match the filters`
        : `${_automationRepoData.length.toLocaleString()} test cases in this project`;
    } else if (modF && moduleTotal) {
      // Module-filtered: state the module's real repository size instead of
      // leaving a 2-3-row sample looking inconsistent against the page-level
      // 1,560 total — the sample rows are illustrative entries drawn from
      // that module's actual asset count.
      countEl.textContent = `${modF} has ${moduleTotal.toLocaleString()} test assets in the repository — showing ${rows.length.toLocaleString()} representative ${rows.length === 1 ? 'entry' : 'entries'} below${typeF || statF ? ' matching the additional filters' : ''}`;
    } else if (typeF || statF) {
      countEl.textContent = `Showing ${rows.length.toLocaleString()} matching test${rows.length === 1 ? '' : 's'} from the sample below (repository: ${total.toLocaleString()} total)`;
    } else {
      countEl.textContent = `${_automationRepoData.length.toLocaleString()} representative entries shown below, out of ${total.toLocaleString()} test assets in the repository`;
    }
  }

  // A project can hold thousands of test cases; rendering them all at once froze
  // the page. Show the first batch and let the user ask for more.
  const shown = rows.slice(0, _automationRepoLimit);
  const rowHtml = shown.map(t => `
    <tr>
      <td>${_esc(t.test_id)}</td>
      <td>${_esc(t.name)}</td>
      <td>${_esc(t.module)}</td>
      <td>${_esc(t.process)}</td>
      <td>${_esc(t.type)}</td>
      <td>${_esc(t.status)}</td>
      <td>${_esc(t.last_execution)}</td>
      <td>${t.last_result === 'Passed' || t.last_result === 'Failed' ? `<span class="status-badge ${_automationStatusBadgeClass(t.last_result)}">${_esc(t.last_result)}</span>` : _esc(t.last_result)}</td>
      <td>${_esc(t.release_coverage)}</td>
    </tr>`).join('');
  const moreHtml = rows.length > shown.length
    ? `<tr><td colspan="9" style="text-align:center;padding:12px"><button type="button" class="btn-outline" onclick="_automationRepoShowMore()">Show ${Math.min(_AUTOMATION_REPO_PAGE, rows.length - shown.length).toLocaleString()} more (${(rows.length - shown.length).toLocaleString()} not shown)</button></td></tr>`
    : '';
  tbody.innerHTML = (rowHtml + moreHtml) || '<tr><td colspan="9" style="color:#6b6762">No tests match the selected filters.</td></tr>';
}

const _AUTOMATION_REPO_PAGE = 200;
let _automationRepoLimit = _AUTOMATION_REPO_PAGE;
function _automationRepoShowMore() {
  _automationRepoLimit += _AUTOMATION_REPO_PAGE;
  _automationRenderRepository();
}

// Coverage status tiers: >=80% reads as "Live" (fully trusted for release
// sign-off), 70-79% as "On Track" (still closing the gap). Both green —
// darker for Live, lighter for On Track — so the row is scannable at a
// glance without reading the number first.
function _automationCoverageTier(pct) {
  if (pct >= 80) return { badgeBg: '#dcfce7', badgeText: '#166534', bar: '#16a34a', label: 'Live' };
  if (pct >= 70) return { badgeBg: '#f0fdf4', badgeText: '#4d7c0f', bar: '#86efac', label: 'On Track' };
  return { badgeBg: '#fef3c7', badgeText: '#92400e', bar: '#f59e0b', label: 'Below Target' };
}

function _automationRenderCoverage() {
  const el = document.getElementById('automation-coverage-bars');
  if (!el) return;
  const rows = _automationData.getCoverageByModule();
  el.innerHTML = rows.map(r => {
    const tier = _automationCoverageTier(r.automated_pct);
    return `
    <div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px">
        <span style="font-weight:600;color:var(--ib-text);font-size:13px">${_esc(r.module)}</span>
        <span style="display:flex;align-items:center;gap:8px">
          <span style="font-size:11px;font-weight:700;padding:2px 9px;border-radius:10px;background:${tier.badgeBg};color:${tier.badgeText}">${tier.label}</span>
          <span style="font-size:13px;font-weight:700;color:var(--ib-text);min-width:34px;text-align:right">${r.automated_pct}%</span>
        </span>
      </div>
      <div class="progress-track"><div class="progress-fill" style="width:${r.automated_pct}%;background:${tier.bar}"></div></div>
    </div>`;
  }).join('');
}

function _automationComparisonBadge(comparison) {
  const map = {
    'Stable': 'pass', 'Fixed': 'pass', 'Newly Covered': 'pass',
    'Potential Regression': 'fail', 'Not Executed': 'not-exec',
  };
  return map[comparison] || 'not-exec';
}

function _automationRenderComparison() {
  const el = document.getElementById('automation-comparison-tbody');
  if (!el) return;
  const rows = _automationData.getReleaseComparison('26B', '26C');
  if (!rows.length) {
    el.innerHTML = '<tr><td colspan="6" style="color:var(--ib-text-2);padding:14px">No release-over-release comparison is available yet. It needs the same tests executed against two releases.</td></tr>';
    return;
  }
  el.innerHTML = rows.map(r => `
    <tr>
      <td>${_esc(r.test_id)} &mdash; ${_esc(r.scenario)}</td>
      <td>${_esc(r.module)}</td>
      <td>${_esc(r.result_26b)}</td>
      <td>${_esc(r.result_26c)}</td>
      <td><span class="status-badge ${_automationComparisonBadge(r.comparison)}">${_esc(r.comparison)}</span></td>
      <td><span class="kb-risk-badge kb-risk-${_esc(r.impact === 'None' ? 'Low' : r.impact)}">${_esc(r.impact)}</span></td>
    </tr>`).join('');
}

function _automationRenderRegressionSummary() {
  const el = document.getElementById('automation-regression-summary');
  if (!el) return;
  const s = _automationData.getRegressionSummary();
  if (!s) {
    el.innerHTML = '<div style="grid-column:1/-1;color:var(--ib-text-2);font-size:13px">A release-over-release results summary is not available for this project yet.</div>';
    return;
  }
  const releaseBlock = (label, rel) => `
    <div class="card" style="margin:0">
      <div class="card-title" style="margin-bottom:8px">Release ${_esc(label)}</div>
      <div style="font-size:13px;line-height:1.8">
        <div>Tests Executed: <strong>${rel.tests_executed.toLocaleString()}</strong></div>
        <div>Passed: <strong>${rel.passed.toLocaleString()}</strong></div>
        <div>Failed: <strong>${rel.failed.toLocaleString()}</strong></div>
        <div>Blocked: <strong>${rel.blocked.toLocaleString()}</strong></div>
        <div>Passed: <strong>${rel.pass_rate_pct}%</strong></div>
      </div>
    </div>`;
  el.innerHTML = releaseBlock('26B', s.release_26b) + releaseBlock('26C', s.release_26c) + `
    <div style="grid-column:1/-1;border-top:1px solid #ebe1d1;padding-top:12px;font-size:13px">
      <strong>Regression Impact</strong>
      <ul style="margin:6px 0 0;padding-left:18px;color:var(--ib-text-2)">
        <li>${s.impact.behavior_changed} tests changed behavior</li>
        <li>${s.impact.needs_script_update} tests require script updates</li>
        <li>${s.impact.needs_new_test_data} tests require new test data</li>
        <li>${s.impact.needs_navigation_update} tests require navigation updates</li>
        <li>${s.impact.needs_functional_review} tests require functional review</li>
      </ul>
    </div>`;
}

function _automationRenderImpacted() {
  const el = document.getElementById('automation-impacted-tbody');
  if (!el) return;
  const rows = _automationData.getImpactedTests();
  if (!rows.length) {
    // The pointer is a real link when this account can open that page.
    const where = _pageReachable('impact')
      ? '<a href="#" onclick="navigateTo(\'impact\');return false">Release Analysis (release assurance)</a>'
      : 'the release assurance view';
    el.innerHTML = `<tr><td colspan="8" style="color:var(--ib-text-2);padding:14px">No impacted tests are listed here. Release-impacted tests for a project are on ${where}.</td></tr>`;
    return;
  }
  // Same pattern as the execution history rows on this page: the whole row
  // opens the execution record; the test id looks the test up in Automation Studio.
  el.innerHTML = rows.map(t => `
    <tr style="cursor:pointer" tabindex="0" title="Open the execution record for this release"
        onclick="automationImpactedOpen(${jsArg(t.test_id)}, ${jsArg(t.release)})"
        onkeydown="if(event.key==='Enter'&&event.target===this)this.click()">
      <td><a href="#" title="Find this test in Automation Studio" onclick="event.stopPropagation();automationImpactedFindTest(${jsArg(t.test_id)});return false">${_esc(t.test_id)}</a></td>
      <td>${_esc(t.name)}</td>
      <td>${_esc(t.module)}</td>
      <td>${_esc(t.release)}</td>
      <td>${_esc(t.failure_type)}</td>
      <td><span class="kb-risk-badge kb-risk-${_esc(t.severity)}">${_esc(t.severity)}</span></td>
      <td>${_esc(t.status)}</td>
      <td>${_esc(t.action)}</td>
    </tr>`).join('');
}


function _automationRenderRuns() {
  const el = document.getElementById('automation-runs-tbody');
  if (!el) return;
  let rows = _automationExtraRuns.concat(_automationData.getRecentRuns());
  // Inside a release (Release Validation → <release> → Automation) the history
  // shows that release's runs only, and says how many others it left out.
  const rel = (typeof qvRelease === 'function') ? qvRelease() : null;
  const note = document.getElementById('automation-history-scope');
  if (rel) {
    const all = rows.length;
    rows = rows.filter(r => String(r.release || '').toUpperCase() === rel);
    const hidden = (all - rows.length) + (typeof _automationData.getHiddenRunCount === 'function' ? _automationData.getHiddenRunCount() : 0);
    if (note) {
      note.textContent = `Release ${rel} only. ${hidden} run${hidden === 1 ? '' : 's'} from other releases not shown.`;
      note.classList.remove('hidden');
    }
    if (!rows.length) {
      el.innerHTML = `<tr><td colspan="9" style="padding:12px;color:var(--ib-text-2)">No runs recorded for release ${_esc(rel)} yet.</td></tr>`;
      return;
    }
  } else if (note) { note.textContent = ''; note.classList.add('hidden'); }
  el.innerHTML = rows.map(r => {
    const running = r.status === 'Running';
    return `
    <tr style="cursor:pointer" onclick="automationRunDetailOpen(${jsArg(r.run_id)})">
      <td><b>${_esc(r.cycle || r.scope || 'Full Regression Suite')}</b><br><small style="color:var(--ib-text-2)">${_esc(r.run_id)} &middot; ${_esc(r.environment)}</small></td>
      <td>${_esc(r.release)}</td>
      <td>${running ? '—' : r.tests.toLocaleString()}</td>
      <td>${running ? '—' : `<span class="status-badge pass">${r.passed.toLocaleString()}</span>`}</td>
      <td>${running ? '—' : (r.failed > 0 ? `<span class="status-badge fail">${r.failed.toLocaleString()}</span>` : r.failed)}</td>
      <td>${running ? '—' : (r.blocked || 0).toLocaleString()}</td>
      <td>${running ? '—' : r.pass_rate_pct + '%'}</td>
      <td><span class="status-badge ${_automationStatusBadgeClass(r.status)}">${_esc(r.status)}</span></td>
      <td>${_esc(r.date)}</td>
    </tr>`;
  }).join('');
}

// Previous-run detail used to populate a small centered modal — correction
// (2026-09-01): a historical run is now a durable, full-page view (same
// pattern as the Impact Analysis Detail page — navigateTo(), a real back
// button, no overlay) instead of a popup, and shows every test-case result
// unconditionally rather than only when there's more than one record.
let _ardCurrentRunId = null;

const _ardState = { run: null, failOnly: false, page: 1, per: 50, q: '' };
function _ardFmtDuration(sec) {
  if (sec == null || !isFinite(sec) || sec < 0) return '\u2014';
  return sec >= 60 ? `${Math.floor(sec / 60)}m ${String(Math.round(sec % 60)).padStart(2, '0')}s` : `${Math.round(sec)}s`;
}
function ardSet(kind, value) {
  if (kind === 'failOnly') { _ardState.failOnly = !!value; _ardState.page = 1; }
  else if (kind === 'q') { _ardState.q = value; _ardState.page = 1; }
  else if (kind === 'page') _ardState.page = value;
  _ardRenderRecords();
}
function _ardRenderRecords() {
  const run = _ardState.run;
  const recordsEl = document.getElementById('ard-page-records');
  if (!run || !recordsEl) return;
  const all = (run._records || []).slice().sort((a, b) => _ardKey(a.tc_id).localeCompare(_ardKey(b.tc_id)));
  const q = _ardState.q.trim().toLowerCase();
  const rows = all.filter(r => (!_ardState.failOnly || r.result === 'fail') && (!q || `${r.tc_id} ${r.tc_name}`.toLowerCase().includes(q)));
  if (!all.length) {
    recordsEl.innerHTML = '<div style="padding:16px;color:var(--ib-text-2);font-size:13px;">No individual test-case records are available for this run.</div>';
    return;
  }
  const pages = Math.max(1, Math.ceil(rows.length / _ardState.per));
  if (_ardState.page > pages) _ardState.page = pages;
  const slice = rows.slice((_ardState.page - 1) * _ardState.per, _ardState.page * _ardState.per);
  const fails = all.filter(r => r.result === 'fail').length;
  const pager = pages > 1 ? `<div style="display:flex;gap:10px;align-items:center;justify-content:flex-end;padding:10px;font-size:12px">
      <button class="btn-outline" ${_ardState.page <= 1 ? 'disabled' : ''} onclick="ardSet('page', ${_ardState.page - 1})">Previous</button>
      <span>Page ${_ardState.page} of ${pages}</span>
      <button class="btn-outline" ${_ardState.page >= pages ? 'disabled' : ''} onclick="ardSet('page', ${_ardState.page + 1})">Next</button></div>` : '';
  recordsEl.innerHTML = `
    <div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:10px;border-bottom:1px solid var(--border-soft)">
      <input type="search" class="field-input" style="min-width:200px" placeholder="Search tests" value="${escapeHtml(_ardState.q)}" oninput="ardSet('q', this.value)">
      <label style="font-size:12.5px;display:flex;gap:6px;align-items:center"><input type="checkbox" ${_ardState.failOnly ? 'checked' : ''} onchange="ardSet('failOnly', this.checked)"> Failures only (${fails})</label>
      <span style="font-size:12px;color:var(--ib-text-2)">${rows.length} of ${all.length} tests</span>
    </div>
    <table class="tc-steps-table" style="width:100%">
      <thead><tr><th>Test Case</th><th>Name</th><th>Result</th><th>Failure reason</th><th>Evidence</th></tr></thead>
      <tbody>
        ${slice.map(r => {
          const f = r.result === 'fail' ? _failureInfoFromRecord(r) : null;
          return `
        <tr class="${r.result === 'fail' ? 'tc-step-failed' : r.result === 'pass' ? 'tc-step-passed' : ''}">
          <td>${_esc(r.tc_id || '\u2014')}</td>
          <td>${_esc(r.tc_name || '\u2014')}</td>
          <td><span class="status-badge ${_automationStatusBadgeClass(r.result === 'pass' ? 'passed' : r.result === 'fail' ? 'failed' : 'blocked')}">${_esc((r.result || '\u2014').toUpperCase())}</span></td>
          <td style="max-width:420px">${f ? `<b>${_esc(f.category)}</b><br><small>${_esc(f.reasonText)}</small>` : ''}</td>
          <td>${r.run_id ? `<a href="#" onclick="execRunDetail(${jsArg(r.run_id)});return false">View</a>` : '\u2014'}</td>
        </tr>`; }).join('') || '<tr><td colspan="5" style="padding:12px;color:var(--ib-text-2)">No tests match.</td></tr>'}
      </tbody>
    </table>${pager}`;
}
// Sort ids like GL-0012-UK01 by prefix, number, suffix.
function _ardKey(id) {
  const m = /^([A-Za-z]+)-(\d+)(.*)$/.exec(id || '');
  return m ? `${m[1]}-${m[2].padStart(6, '0')}${m[3]}` : String(id || '');
}

function automationRunDetailOpen(runId) {
  _ardCurrentRunId = runId;
  navigateTo('automation-run-detail');

  const run = _automationExtraRuns.find(r => r.run_id === runId) || _automationData.getRunDetail(runId);

  const titleEl    = document.getElementById('ard-page-title');
  const subtitleEl = document.getElementById('ard-page-subtitle');
  const notfoundEl = document.getElementById('ard-page-notfound');
  const bodyEl     = document.getElementById('ard-page-body');
  const statsEl    = document.getElementById('ard-page-stats');
  const barEl      = document.getElementById('ard-page-pass-rate-bar');
  const barLabelEl = document.getElementById('ard-page-pass-rate-label');
  const metaEl     = document.getElementById('ard-page-meta');
  const notesEl    = document.getElementById('ard-page-notes');
  const recordsEl  = document.getElementById('ard-page-records');

  if (!run) {
    bodyEl.classList.add('hidden');
    notfoundEl.classList.remove('hidden');
    subtitleEl.textContent = 'Not available';
    return;
  }
  notfoundEl.classList.add('hidden');
  bodyEl.classList.remove('hidden');

  titleEl.textContent = run.cycle || run.run_id;
  subtitleEl.innerHTML =
    `${run.cycle ? _esc(run.run_id) + ' &middot; ' : ''}${_esc(run.release)} &middot; ${_esc(run.environment)} &middot; ${_esc(run.scope || 'Full Regression Suite')} &middot; ${_esc(run.date)} &middot; <span class="status-badge ${_automationStatusBadgeClass(run.status)}">${_esc(run.status)}</span>`;

  if (run.status === 'Running') {
    statsEl.innerHTML = '';
    barEl.innerHTML = '';
    barLabelEl.textContent = '';
    metaEl.innerHTML = `<div><strong>Started:</strong> ${_esc(run.start_time)}</div>`;
    notesEl.textContent = run.notes || '';
    recordsEl.innerHTML = '<div style="padding:16px;color:var(--ib-text-2);font-size:13px;">Execution in progress — results will appear here once complete.</div>';
    return;
  }

  const passPct = Math.round((run.passed / run.tests) * 1000) / 10;
  const failPct = Math.round((run.failed / run.tests) * 1000) / 10;
  const blockPct = Math.max(0, 100 - passPct - failPct);
  const stat = (label, value) => `
    <div class="stat-card"><div class="stat-value">${escapeHtml(String(value))}</div><div class="stat-label">${escapeHtml(label)}</div></div>`;

  statsEl.innerHTML =
    stat('Tests', run.tests.toLocaleString()) +
    stat('Passed', run.passed.toLocaleString()) +
    stat('Failed', run.failed.toLocaleString()) +
    stat('Blocked', run.blocked.toLocaleString());

  barLabelEl.textContent = `${run.pass_rate_pct}%`;
  barEl.innerHTML = `
    <div style="width:${passPct}%;background:#16a34a" title="Passed ${passPct}%"></div>
    <div style="width:${failPct}%;background:#dc2626" title="Failed ${failPct}%"></div>
    <div style="width:${blockPct}%;background:#6b6762" title="Blocked ${blockPct}%"></div>`;

  metaEl.innerHTML = `
    <div><strong>Start:</strong> ${_esc(run.start_time)}</div>
    <div><strong>End:</strong> ${_esc(run.end_time)}</div>
    <div><strong>Release:</strong> ${_esc(run.release)}</div>
    <div><strong>Environment:</strong> ${_esc(run.environment)}</div>
    <div><strong>Executed by:</strong> Automation runner</div>
    <div><strong>Cycle:</strong> ${_esc(run.cycle || '\u2014')}</div>`;
  notesEl.textContent = run.notes || '';

  _ardState.run = run; _ardState.failOnly = false; _ardState.page = 1; _ardState.q = '';
  _ardRenderRecords();
}

function ardBack() {
  navigateTo('automation');
}
document.getElementById('ard-page-back-btn')?.addEventListener('click', ardBack);

// Still used by _automationRenderSuiteRunResults() below — the "just
// triggered Run Suite, here are the fresh results" flow stays a modal
// (immediate in-context feedback, not a "previous run" lookup) — only
// automationRunDetailOpen() (historical rows) moved to a full page above.
function automationRunDetailClose() {
  document.getElementById('automation-run-modal').classList.add('hidden');
}

// Last-execution failures. Each shows the classification and message the
// runner recorded for that run (_failureInfoFromRecord) — "Not yet classified"
// when none was recorded.
function automationFailuresModalOpen() {
  const failures = typeof _automationData.getLastRunFailures === 'function' ? _automationData.getLastRunFailures() : [];
  const runs = typeof _automationData.getRecentRuns === 'function' ? _automationData.getRecentRuns() : [];
  const lastRun = runs[0];
  document.getElementById('automation-failures-modal-meta').textContent = lastRun
    ? `${lastRun.run_id}  ·  ${lastRun.release}  ·  ${lastRun.date}`
    : '';
  const counts = {};
  failures.forEach(f => {
    const c = counts[f.category] || (counts[f.category] = { n: 0, f });
    c.n++;
  });
  const summaryChips = Object.entries(counts).map(([label, { n, f }]) =>
    `<span title="${_esc(f.categoryMeaning || '')}" style="display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border-radius:12px;background:${f.categoryBg};color:${f.categoryColor};font-size:11.5px;font-weight:600">${n} ${_esc(label)}</span>`
  ).join('');
  const rows = failures.map(f => `
    <div style="border:1px solid var(--border-soft);border-radius:8px;padding:12px 14px;margin-bottom:8px">
      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap">
        <div>
          <div style="font-size:12.5px;font-weight:700;color:var(--ib-text)">${_esc(f.tc_id)} &mdash; ${_esc(f.name)}</div>
          <div style="font-size:11px;color:var(--ib-text-2);margin-top:2px">${_esc(f.module)}</div>
        </div>
        <span title="${_esc(f.categoryMeaning || '')}" style="flex-shrink:0;padding:3px 10px;border-radius:10px;background:${f.categoryBg};color:${f.categoryColor};font-size:11px;font-weight:700;white-space:nowrap">${_esc(f.category)}</span>
      </div>
      <div style="font-size:12px;color:var(--ib-text-2);margin-top:8px;line-height:1.55">${_esc(f.reasonText)}</div>
    </div>`).join('');
  document.getElementById('automation-failures-modal-body').innerHTML = `
    <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:14px">${summaryChips}</div>
    ${rows || '<div style="color:var(--ib-text-2);font-size:13px">No failures in the last execution.</div>'}`;
  document.getElementById('automation-failures-modal').classList.remove('hidden');
}

function automationFailuresModalClose() {
  document.getElementById('automation-failures-modal').classList.add('hidden');
}

function _automationToast(title, sub) {
  showToast(sub || '', 'success', { title });
}

function automationRunSimulate() {
  const sel = document.getElementById('automation-suite-select');
  // A project's "Run" fires a real Automation Suite run through the real
  // approve/execute pipeline. The old sample-data simulator (a fake "Running"
  // row that promised a Slack/email report) is gone: on sample data there is
  // nothing real to run, and the control is hidden — this is only a guard.
  if (window._automationProjectId) {
    _automationRunSuiteReal(sel ? sel.value : null);
    return;
  }
  if (typeof showToast === 'function') showToast('This page is showing sample data. Open a project to run a real suite.', 'info');
}

// ── Release Assurance summary strip (Phase 5) ─────────────────────────────────
// Only shown for a scoped single-project account — reuses window._automationProjectId's
// resolution logic (falls back to its own lookup if the Automation page hasn't
// been visited yet this session) rather than duplicating the "does this
// account have exactly one project" check a third time.
async function iaLoadReleaseAssurance() {
  const card = document.getElementById('ia-release-assurance-card');
  if (!card || !_scopedAccount) { if (card) card.classList.add('hidden'); return; }

  // The top-bar project switcher (#product-project-context) is the real,
  // user-driven project selection shared across every page — prefer it.
  // _automationProjectId and the old "exactly one project" fallback below
  // silently hid this card the moment a scoped account owned a second real
  // project (confirmed live, 2026-11-19): with 2+ projects neither ever
  // resolves to one, so the card stayed hidden no matter which project was
  // actually selected up top.
  const topbarSelect = document.getElementById('product-project-context');
  let projectId = (topbarSelect && topbarSelect.value) ? Number(topbarSelect.value) : window._automationProjectId;
  if (!projectId) {
    try {
      const res = await _apiFetch('/api/copilot/projects');
      if (res.ok) {
        const projects = await res.json();
        if (projects.length === 1) projectId = projects[0].id;
      }
    } catch (e) { console.error('[release-assurance]', e); }
  }
  if (!projectId) { card.classList.add('hidden'); return; }
  window._iaAssuranceProjectId = projectId;

  card.classList.remove('hidden');
  const body = document.getElementById('ia-release-assurance-body');
  body.innerHTML = QavaUI.loadingState('Loading…');
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/release-assurance`);
    if (!res.ok) throw new Error(`Failed to load release assurance (${res.status})`);
    const d = await res.json();
    // Cached so switching steps re-renders from data already in hand instead
    // of re-fetching the whole assurance payload on every click.
    window._iaAssuranceData = d;
    window._iaRenderAssurance = () => { body.innerHTML = _iaRenderCycleStages(d); };
    window._iaRenderAssurance();
  } catch (e) {
    body.innerHTML = QavaUI.errorState(e, { title: 'Could not load the release assurance summary', retry: () => iaLoadReleaseAssurance() });
  }
}

// Phase 9 — Release Assurance. Four panels fed by THREE unrelated sources:
// the linked impact-analysis job, the linked config-review summary, and
// execution_runs bucketed by go_live_date. Nothing sequences them and nothing
// depends on anything else.
//
// This used to render them as a numbered "1 -> 2 -> 3 -> 4" cycle with
// Complete / In Progress / Not Started pills, which produced a genuinely
// misleading screen: post-release testing read "Complete" while impact
// analysis read "Not Started", and a phase with 40 real failures still read
// "Complete" — because the backend's _stage_status() means only "a go-live
// date is set AND at least one run exists", never "this work is finished and
// signed off".
//
// Every number on this panel was correct. The numbering and the word
// "Complete" were the lie. So: no step numbers (they implied a pipeline that
// does not exist), grouped by what the data actually is (analysis inputs vs
// recorded execution evidence), and a status derived from the real figures —
// a phase with failures can never read as passed.
//
// NOTE: the API still returns stage_status with complete/in_progress/
// not_started. It is deliberately no longer used for the execution phases
// here; changing the route's response shape is a separate call. Do not
// reintroduce it as a completion claim.
const _IA_PILL_NEUTRAL = 'pd-pill-neutral';

// The preloaded config workbooks offered on this page. Single source of truth
// for the picker — the markup that used to carry these lives in index.html as
// #ia-quickstart-workbook and is now hidden, since two copies of the same list
// drift the moment one is edited.
const _IA_WORKBOOKS = [
  { id: 'fin', url: '/sample_data/project1_fusion_financials_config_workbook.xlsx',
    file: 'Project1_Fusion_Financials_Config_Workbook.xlsx', name: 'Project 1 Fusion Financials',
    meta: '5 sheets · 34 config items',
    desc: 'Fixed assets, general ledger, payables, payments, cash management, expenses, revenue and financial controls decisions' },
];

// Which workbook option is picked. Exactly one at a time — picking a preloaded
// book deselects "upload a new one" and vice versa, which is what the previous
// layout got wrong by leaving both live simultaneously.
window._iaWorkbookChoice = window._iaWorkbookChoice || null;
function iaPickWorkbook(id) {
  window._iaWorkbookChoice = (window._iaWorkbookChoice === id) ? null : id;
  if (window._iaRenderAssurance) window._iaRenderAssurance();
}
function iaStartWorkbookRun() {
  const choice = window._iaWorkbookChoice;
  if (!choice) return;
  if (choice === 'new') { navigateTo('config'); return; }
  const wb = _IA_WORKBOOKS.find(w => w.id === choice);
  if (wb) iaQuickAnalyzeWorkbook(wb.url, wb.file);
}

// Opens the project's last saved workbook review on the Config Review results
// page, scrolled to its high-risk decisions. A review run before results were
// saved is re-run once from the same preloaded workbook (the engine is
// deterministic), which saves it for next time.
async function iaOpenConfigReview() {
  const projectId = window._iaAssuranceProjectId;
  if (!projectId) { navigateTo('config'); return; }
  _doNavigate('config-results');
  document.getElementById('cr-results-state').classList.add('hidden');
  document.getElementById('cr-error-state').classList.add('hidden');
  document.getElementById('cr-progress-state').classList.remove('hidden');
  _crSetProgress(40, 'Opening the latest workbook review...');
  const show = (data) => {
    _crResult = data;
    _crSetProgress(100, 'Complete');
    _crShowResults(data, 0);
    const t = document.getElementById('cr-results-time');
    if (t && data.reviewed_at) t.textContent = fmtDate(data.reviewed_at);
    const hr = document.getElementById('cr-highrisk-box');
    if (hr && !hr.classList.contains('hidden')) setTimeout(() => hr.scrollIntoView({ behavior: 'smooth', block: 'start' }), 120);
  };
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/config-workbook-review/latest`);
    if (res.ok) { show(await res.json()); return; }
    if (res.status !== 404) throw new Error(`Could not open the workbook review (${res.status})`);

    const summary = (window._iaAssuranceData || {}).config_review || {};
    const wb = _IA_WORKBOOKS.find(w => w.file === summary.filename);
    if (!wb) {
      _crShowError('This workbook review was run before results were saved. Upload the workbook again to see its decisions.');
      return;
    }
    _crSetProgress(65, `Reopening ${wb.name}...`);
    const blob = await (await fetch(wb.url)).blob();
    const form = new FormData();
    form.append('file', new File([blob], wb.file, { type: blob.type }));
    if (summary.oracle_release) form.append('oracle_release', summary.oracle_release);
    form.append('generate_tests', 'true');
    form.append('project_id', String(projectId));
    const rerun = await _apiFetch('/api/review-config', { method: 'POST', body: form });
    const data = await rerun.json();
    if (!rerun.ok || !data.success) throw new Error(QavaUI.detailToText(data.detail) || 'Review failed.');
    show({ ...data, reviewed_at: Date.now() / 1000 });
  } catch (e) {
    _crShowError(e.message || 'Could not open the workbook review.');
  }
}

function _iaRenderCycleStages(d) {
  const ia   = d.impact_analysis || {};
  const cr   = d.config_review   || {};
  const pre  = d.pre_release     || {};
  const post = d.post_release    || {};
  const release = ia.release || d.release || '26C';

  // ── Section 1: release dashboard ──────────────────────────────────────────
  // Every figure is real: the linked impact job, the linked config review,
  // and the latest execution_runs pass. Nothing here says "complete" —
  // app.py's stage_status only means "a go-live date is set and a run
  // exists", so the verdict is derived from the actual figures instead.
  // Pre/post-release phases need a go-live date to bucket runs; without one,
  // the project's most recent automated run (d.latest_run) is still real.
  const anyRun = d.latest_run || {};
  const latest = (post.available && post.executed) ? post
               : ((pre.available && pre.executed) ? pre
               : ((anyRun.available && anyRun.executed) ? anyRun : null));
  const latestLabel = (latest && latest.cycle) ? latest.cycle
                    : (latest === post ? 'Post-release run'
                    : (latest === pre ? 'Pre-release run' : (latest ? 'Latest automated run' : null)));
  const prevRun = (anyRun && anyRun.previous_run) || null;
  const runDelta = (latest && prevRun && latest.cycle === anyRun.cycle)
    ? ` \u00b7 ${latest.pass_rate_pct >= prevRun.pass_rate_pct ? '\u2191' : '\u2193'} from ${prevRun.pass_rate_pct}% (${prevRun.cycle || 'previous run'})` : '';
  const crOpen = cr.high_risk_tbd_count || 0;
  const risk = ia.available ? (ia.overall_risk || '') : '';
  const n = ia.impacted_module_count || 0;
  const plural = (k, word) => `${k} ${word}${k === 1 ? '' : 's'}`;
  const jobId = ia.job_id && /^[\w-]+$/.test(ia.job_id) ? ia.job_id : null;

  const runBad = !!latest && latest.failed > 0;
  const runClean = !!latest && !runBad;
  const crBad = cr.available && crOpen > 0;
  const crClean = cr.available && !crBad;
  const iaBad = ia.available && (risk === 'Critical' || risk === 'High');
  const iaClean = ia.available && !iaBad;

  const anyAvailable = !!latest || cr.available || ia.available;
  const allAvailable = !!latest && cr.available && ia.available;
  let verdict;
  if (runBad || crBad || iaBad) verdict = { tone: 'fail', title: `${release} needs attention` };
  else if (!anyAvailable) verdict = { tone: 'neutral', title: `Nothing recorded for ${release} yet` };
  else if (!allAvailable) verdict = { tone: 'blocked', title: `${release} is partly assessed` };
  else verdict = { tone: 'pass', title: runClean && crClean && iaClean ? `${release} is on track` : `${release} has been reviewed` };

  const RA_I = {
    alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg>',
    clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
    shield: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>',
    play: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polygon points="10 8 16 12 10 16 10 8"/></svg>',
    book: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 016.5 17H20V2H6.5A2.5 2.5 0 004 4.5v15z"/><path d="M6.5 17A2.5 2.5 0 004 19.5 2.5 2.5 0 006.5 22H20v-5"/></svg>',
    toggle: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="1" y="6" width="22" height="12" rx="6"/><circle cx="16" cy="12" r="3"/></svg>',
  };
  const heroIcon = { fail: RA_I.alert, pass: RA_I.check, blocked: RA_I.clock, neutral: RA_I.clock }[verdict.tone];

  // The three real signals behind the verdict, one line each.
  // Each reason opens the record behind it, same targets as the tiles below.
  const OPEN_CONFIG = `iaOpenConfigReview()`;
  const OPEN_RUNS = `pdGotoAutomation()`;
  const reasons = [];
  reasons.push(ia.available
    ? { bad: iaBad, text: `${plural(n, 'module')} impacted, ${(risk || 'unrated').toLowerCase()} overall risk`, go: jobId ? `iaDetailInit(${jsArg(jobId)})` : '' }
    : { bad: null, text: 'Impact analysis not run yet' });
  reasons.push(cr.available
    ? { bad: crBad, text: crOpen ? `${plural(crOpen, 'high-risk configuration decision')} still open` : 'No open high-risk configuration decisions', go: OPEN_CONFIG }
    : { bad: null, text: 'Configuration workbook not cross-checked yet' });
  reasons.push(latest
    ? { bad: runBad, text: runBad ? `${plural(latest.failed, 'test')} failed in the ${latest.cycle ? latestLabel : latestLabel.toLowerCase()}` : `${latestLabel} passed ${latest.pass_rate_pct}% of ${latest.executed} tests`, go: OPEN_RUNS }
    : { bad: null, text: 'No regression run recorded for this release yet' });
  const reasonHtml = reasons.map(r => `
    <li class="ra-reason ${r.bad === null ? 'is-idle' : (r.bad ? 'is-bad' : 'is-ok')}">
      <span class="ra-reason-dot"></span>${r.go
        ? `<button type="button" class="ra-reason-link" onclick="${r.go}">${escapeHtml(r.text)}</button>`
        : escapeHtml(r.text)}</li>`).join('');

  const hero = `
    <div class="ra-hero ra-hero-${verdict.tone}">
      <div class="ra-hero-icon">${heroIcon}</div>
      <div class="ra-hero-body">
        <div class="ra-hero-eyebrow">Release Intelligence &middot; Oracle ${escapeHtml(release)}</div>
        <div class="ra-hero-title">${escapeHtml(verdict.title)}</div>
        <ul class="ra-hero-reasons">${reasonHtml}</ul>
      </div>
      <div class="ra-hero-side">
        <div class="ra-hero-actions">
          <button class="btn-outline" onclick="whatsNewOpen(${jsArg(release)})">What's New in ${escapeHtml(release)}</button>
          ${jobId ? `<button class="btn-primary" onclick="iaDetailInit(${jsArg(jobId)})">View analysis &rarr;</button>` : ''}
        </div>
      </div>
    </div>`;

  // ── KPI tiles ──
  const riskTone = { Critical: 'red', High: 'red', Medium: 'amber', Low: 'green' }[risk] || 'neutral';
  const SCROLL_QUICKSTART = `document.getElementById('ras-quickstart')?.scrollIntoView({behavior:'smooth'})`;
  const kpis = [
    _pdKpiCard({
      tone: ia.available ? riskTone : 'neutral', icon: RA_I.shield, label: 'Release risk',
      value: ia.available ? (risk || 'Unrated') : 'Not run',
      sub: ia.available
        ? `${plural(n, 'module')} impacted${ia.regression_areas_count ? ` · ${ia.regression_areas_count} regression areas` : ''}`
        : 'Run an impact analysis to see how this release lands',
      onClick: jobId ? `iaDetailInit(${jsArg(jobId)})` : SCROLL_QUICKSTART,
    }),
    _pdKpiCard({
      tone: latest ? (runBad ? (latest.pass_rate_pct >= 90 ? 'amber' : 'red') : (latest.blocked ? 'amber' : 'green')) : 'neutral', icon: RA_I.play, label: 'Last run result',
      value: latest ? `${latest.pass_rate_pct}%` : '—',
      sub: latest ? `${latestLabel}: ${latest.passed} of ${latest.executed} passed${runDelta}` : 'No regression run recorded yet',
      pct: latest ? latest.pass_rate_pct : null,
      onClick: `pdGotoAutomation()`,
    }),
    _pdKpiCard({
      tone: cr.available ? (crBad ? 'amber' : 'green') : 'neutral', icon: RA_I.book, label: 'Config book',
      value: cr.available ? `${cr.completeness_score || 0}%` : '—',
      sub: cr.available
        ? (crOpen ? `of configuration items configured · ${plural(crOpen, 'high-risk decision')} open` : 'of configuration items configured · no open high-risk decisions')
        : 'Not cross-checked against this release yet',
      pct: cr.available ? (cr.completeness_score || 0) : null,
      onClick: cr.available ? OPEN_CONFIG : SCROLL_QUICKSTART,
    }),
    _pdKpiCard({
      tone: ia.opt_in_count != null ? 'violet' : 'neutral', icon: RA_I.toggle, label: 'Opt-in changes',
      value: ia.opt_in_count != null ? ia.opt_in_count : '—',
      sub: ia.opt_in_count != null
        ? `your team chooses whether to switch on${ia.ai_capabilities_count ? ` · ${ia.ai_capabilities_count} AI capabilities` : ''}`
        : 'Shown once an impact analysis has run',
      // The count comes from the linked analysis, so the click opens that
      // analysis's opt-in list. What's New is Oracle's catalogue, a different list.
      onClick: jobId ? `iaDetailInit(${jsArg(jobId)},{tab:'optin'})` : `whatsNewOpen(${jsArg(release)})`,
    }),
  ].join('');

  // ── Chart cards ──
  const SEV = [
    { key: 'Critical', color: '#991b1b', pill: 'pd-pill-fail' },
    { key: 'High',     color: 'var(--hd-red)', pill: 'pd-pill-fail' },
    { key: 'Medium',   color: 'var(--hd-amber)', pill: 'pd-pill-blocked' },
    { key: 'Low',      color: 'var(--hd-green)', pill: 'pd-pill-pass' },
    { key: 'Unrated',  color: 'var(--hd-neutral)', pill: 'pd-pill-neutral' },
  ];
  const emptyCard = (title, subtitle, caption, message, cta) => `
    <div class="pd-dc ra-card">
      <div class="pd-dc-head"><div class="pd-dc-title">${escapeHtml(title)}</div><div class="pd-dc-subtitle">${escapeHtml(subtitle)}</div></div>
      <div class="ra-card-empty">
        ${_buildDonutSvg([], { size: 124, stroke: 14, center: { value: '—', caption } })}
        <div class="ra-card-empty-msg">${escapeHtml(message)}</div>
        ${cta}
      </div>
    </div>`;
  const ctaBtn = (label, onClick) => `<button class="btn-outline ra-card-cta" onclick="${onClick}">${label} &rarr;</button>`;

  let impactCard;
  if (ia.available) {
    const counts = ia.severity_counts || {};
    const total = SEV.reduce((s, x) => s + (counts[x.key] || 0), 0);
    const bar = total ? `<div class="ra-sev-bar">${SEV.filter(x => counts[x.key]).map(x =>
      `<span style="width:${(counts[x.key] / total) * 100}%;background:${x.color}" title="${x.key}: ${counts[x.key]}"></span>`).join('')}</div>
      <div class="ra-sev-legend">${SEV.filter(x => counts[x.key]).map(x =>
      `<span><i style="background:${x.color}"></i>${x.key} <b>${counts[x.key]}</b></span>`).join('')}</div>` : '';
    const rows = (ia.top_modules && ia.top_modules.length)
      ? ia.top_modules.map(m => {
          const sev = SEV.find(x => x.key === m.severity) || SEV[SEV.length - 1];
          const prefix = m.pillar ? `${m.pillar} - ` : '';
          const name = prefix && m.module_name.startsWith(prefix) ? m.module_name.slice(prefix.length) : m.module_name;
          return `<li><span class="ra-mod-name" title="${escapeHtml(m.module_name)}">${escapeHtml(name)}</span>
            <span class="ra-mod-pillar">${escapeHtml(m.pillar || '')}</span>
            <span class="pd-pill ${sev.pill}">${escapeHtml(m.severity || 'Unrated')}</span></li>`;
        }).join('')
      : (ia.impacted_modules || []).slice(0, 6).map(name =>
          `<li><span class="ra-mod-name">${escapeHtml(name)}</span></li>`).join('');
    const more = n > 6 && jobId
      ? `<button class="ra-card-link" onclick="iaDetailInit(${jsArg(jobId)})">View all ${n} modules in the full analysis &rarr;</button>` : '';
    impactCard = `
      <div class="pd-dc ra-card ra-card-wide">
        <div class="pd-dc-head"><div class="pd-dc-title">Where the impact lands</div>
          <div class="pd-dc-subtitle">${plural(n, 'module')} affected by ${escapeHtml(release)}, highest severity first</div></div>
        ${bar}
        <ul class="ra-mod-list">${rows}</ul>
        ${more}
      </div>`;
  } else {
    impactCard = emptyCard('Where the impact lands', 'Modules this release touches, by severity', 'modules',
      'No impact analysis linked to this project yet', ctaBtn('Start an analysis', SCROLL_QUICKSTART));
  }

  // Config book and Last run used to also render as donut cards here,
  // duplicating the "Config book"/"Last run result" KPI tiles above pixel
  // for pixel (same percentage, same underlying number) — removed per
  // product feedback (2026-10-06). "Where the impact lands" stays: it's the
  // one chart here that isn't already a KPI tile number.
  const section1 = `
    <section class="ras-block ra-dash">
      ${hero}
      <div class="pd-kpi-row ra-kpis">${kpis}</div>
      <div class="ra-charts ra-charts-single">${impactCard}</div>
      <div class="ra-footnote">Figures are taken from the linked impact analysis, workbook review and the project's execution history.</div>
    </section>`;

  // ── Section 2: start a new run ────────────────────────────────────────────
  const choice = window._iaWorkbookChoice;
  const opts = _IA_WORKBOOKS.map(w => `
    <button type="button" class="ras-wb${choice === w.id ? ' is-picked' : ''}" onclick="iaPickWorkbook(${jsArg(w.id)})">
      <span class="ras-radio" aria-hidden="true"></span>
      <span class="ras-wb-body">
        <span class="ras-wb-name">${escapeHtml(w.name)}${w.badge ? ` <span class="ras-wb-badge">${escapeHtml(w.badge)}</span>` : ''}</span>
        <span class="ras-wb-meta">${escapeHtml(w.meta)}</span>
        <span class="ras-wb-desc">${escapeHtml(w.desc)}</span>
      </span>
    </button>`).join('');

  const uploadOpt = `
    <button type="button" class="ras-wb ras-wb-new${choice === 'new' ? ' is-picked' : ''}" onclick="iaPickWorkbook('new')">
      <span class="ras-radio" aria-hidden="true"></span>
      <span class="ras-wb-body">
        <span class="ras-wb-name">Upload a new workbook</span>
        <span class="ras-wb-meta">XLSX · up to 150 MB</span>
        <span class="ras-wb-desc">Opens Configuration Review, where you choose the file and start the cross-check.</span>
      </span>
    </button>`;

  const cta = choice
    ? `<button class="btn-primary" onclick="iaStartWorkbookRun()">${choice === 'new'
        ? 'Choose a file and start &rarr;'
        : `Start cross-check &rarr;`}</button>`
    : `<button class="btn-primary" disabled>Select a workbook to continue</button>`;

  const section2 = `
    <section class="ras-block" id="ras-quickstart">
      <div class="ras-head">
        <h4>Start a new run against ${escapeHtml(release)}</h4>
        <span class="ras-head-meta">Cross-checks the workbook's configuration against this release</span>
      </div>
      <div class="ras-wb-grid">${opts}${uploadOpt}</div>
      <div class="ras-cta">${cta}
        <span class="ras-cta-note">Running a full release impact analysis instead? Use the analysis form below this card.</span>
      </div>
    </section>`;

  return section1 + section2;
}


// ── What's New in Release modal (Part C) ─────────────────────────────────────
// Canonical per-release feature catalog, opened from the Release Assurance
// Stage 1 tile. Reads GET /api/releases/{release}/whats-new. Fields the source
// doc didn't state come back null and render as "—" — never fabricated.
let _whatsNewRelease = '';
let _whatsNewReleaseListCache = null;

// Reachable regardless of any project's job state — the catalog is
// release-level reference data, not derived from a specific analysis job.
async function whatsNewOpenLatest() {
  if (!_whatsNewReleaseListCache) {
    try {
      const res = await _apiFetch('/api/releases');
      const data = await res.json();
      _whatsNewReleaseListCache = data.releases || [];
    } catch (e) {
      _whatsNewReleaseListCache = [];
    }
  }
  if (!_whatsNewReleaseListCache.length) {
    showToast("No release catalog has been ingested yet.", 'info');
    return;
  }
  whatsNewOpen(_whatsNewReleaseListCache[0]);
}

function whatsNewOpen(release) {
  _whatsNewRelease = (release || '').trim();
  window._whatsNewAllModules = null;  // reset cached module list per release
  const modal = document.getElementById('whats-new-modal');
  const titleEl = document.getElementById('whats-new-title');
  if (titleEl) titleEl.textContent = `What's New in ${_whatsNewRelease}`;
  if (modal) modal.classList.remove('hidden');
  _whatsNewLoad();
}

function whatsNewClose() {
  const modal = document.getElementById('whats-new-modal');
  if (modal) modal.classList.add('hidden');
}

async function _whatsNewLoad() {
  const body = document.getElementById('whats-new-body');
  if (!body || !_whatsNewRelease) return;
  const optInOnly = document.getElementById('wn-opt-in-only')?.checked || false;
  const aiOnly = document.getElementById('wn-ai-only')?.checked || false;
  const moduleFilter = document.getElementById('wn-module')?.value || '';
  body.innerHTML = QavaUI.loadingState('Loading…');
  try {
    const params = new URLSearchParams();
    if (optInOnly) params.set('opt_in_only', 'true');
    if (aiOnly) params.set('ai_only', 'true');
    if (moduleFilter) params.set('module', moduleFilter);
    // A single-project account sees the catalogue narrowed to the modules its project implements.
    const scopeProject = _scopedAccount ? (window._pdCurrentProjectId || window._iaAssuranceProjectId || window._automationProjectId) : null;
    if (scopeProject) params.set('project_id', scopeProject);
    const qs = params.toString() ? `?${params.toString()}` : '';
    const res = await _apiFetch(`/api/releases/${encodeURIComponent(_whatsNewRelease)}/whats-new${qs}`);
    if (!res.ok) throw new Error(`Failed to load What's New (${res.status})`);
    const data = await res.json();
    body.innerHTML = _whatsNewRender(data, { optInOnly, aiOnly, moduleFilter });
  } catch (e) {
    body.innerHTML = QavaUI.errorState(e, { title: "Could not load what's new", retry: () => _whatsNewLoad() });
  }
}

function _whatsNewRender(data, filters) {
  if (!data.available) {
    return `<div style="color:var(--ib-text-2);font-size:13px;padding:8px">No feature catalog has been ingested for ${escapeHtml(data.release)} yet. Ingest this release's Oracle readiness sources to populate it.</div>`;
  }
  const modules = data.modules || {};
  const moduleNames = Object.keys(modules).sort();
  const ai = data.ai_summary || {};
  const c = data.counts || {};

  // AI-capability summary strip.
  const aiStrip = `
    <div class="card" style="margin-bottom:12px;background:var(--gray-bg);border-color:var(--border)">
      <div style="display:flex;flex-wrap:wrap;gap:18px;font-size:12px">
        <div><strong style="font-size:16px">${c.total || 0}</strong><br>features</div>
        <div><strong style="font-size:16px">${c.opt_in || 0}</strong><br>opt-in</div>
        <div><strong style="font-size:16px">${c.mandatory || 0}</strong><br>mandatory</div>
        <div><strong style="font-size:16px">${ai.agent_count || 0}</strong><br>AI agents</div>
        <div><strong style="font-size:16px">${ai.ai_related_feature_count || 0}</strong><br>AI-related features</div>
      </div>
    </div>`;

  // Filter controls (all modules always offered, even when a filter is active).
  const allModuleOptions = (window._whatsNewAllModules && window._whatsNewAllModules.length)
    ? window._whatsNewAllModules : moduleNames;
  if (!filters.moduleFilter) window._whatsNewAllModules = moduleNames;
  const moduleOpts = ['<option value="">All Modules</option>']
    .concat(allModuleOptions.map(m => `<option value="${escapeHtml(m)}" ${filters.moduleFilter === m ? 'selected' : ''}>${escapeHtml(m)}</option>`))
    .join('');
  const controls = `
    <div style="display:flex;flex-wrap:wrap;gap:14px;align-items:center;margin-bottom:12px">
      <select id="wn-module" class="field-input" style="max-width:200px" onchange="_whatsNewLoad()">${moduleOpts}</select>
      <label style="font-size:12px;display:flex;align-items:center;gap:6px;cursor:pointer">
        <input type="checkbox" id="wn-opt-in-only" ${filters.optInOnly ? 'checked' : ''} onchange="_whatsNewLoad()"> Opt-in only
      </label>
      <label style="font-size:12px;display:flex;align-items:center;gap:6px;cursor:pointer">
        <input type="checkbox" id="wn-ai-only" ${filters.aiOnly ? 'checked' : ''} onchange="_whatsNewLoad()"> AI-related only
      </label>
    </div>`;

  if (!moduleNames.length) {
    return aiStrip + controls + '<div style="color:var(--ib-text-2);font-size:13px;padding:8px">No features match the current filters.</div>';
  }

  const dash = (v) => (v == null || v === '') ? '<span style="color:var(--ib-text-2)">—</span>' : escapeHtml(v);
  const rows = [];
  moduleNames.forEach(mod => {
    (modules[mod] || []).forEach(f => {
      const optIn = f.opt_in_required
        ? '<span class="pd-pill pd-pill-blocked">Opt-in</span>'
        : '<span class="pd-pill pd-pill-neutral">Mandatory</span>';
      const aiTag = f.is_ai_related ? ' <span class="pd-pill pd-pill-pass">AI</span>' : '';
      const change = f.change_type ? escapeHtml(f.change_type.charAt(0).toUpperCase() + f.change_type.slice(1)) : '—';
      const detailBits = [];
      detailBits.push(`<div><strong>Effort:</strong> ${dash(f.effort)}</div>`);
      detailBits.push(`<div><strong>How to enable:</strong> ${dash(f.how_to_enable)}</div>`);
      detailBits.push(`<div><strong>How to use:</strong> ${dash(f.how_to_use)}</div>`);
      detailBits.push(`<div><strong>Benefits:</strong> ${dash(f.benefits)}</div>`);
      rows.push(`
        <tr>
          <td>${escapeHtml(mod)}</td>
          <td><strong>${escapeHtml(f.feature_name || '—')}</strong>${aiTag}<div style="font-size:11px;color:var(--ib-text-2);margin-top:2px">${escapeHtml(f.description || '')}</div></td>
          <td>${change}</td>
          <td>${optIn}</td>
          <td style="font-size:11px;line-height:1.6">${detailBits.join('')}</td>
        </tr>`);
    });
  });

  const table = `
    <div style="overflow:auto;max-height:52vh;border:1px solid var(--border);border-radius:6px">
      <table class="data-table">
        <thead><tr><th>Module</th><th>Feature</th><th>Change</th><th>Adoption</th><th>Details</th></tr></thead>
        <tbody>${rows.join('')}</tbody>
      </table>
    </div>
    <div style="font-size:11px;color:var(--ib-text-2);margin-top:8px">"—" means the source Oracle readiness document did not state that detail — it is never inferred.</div>`;

  return aiStrip + controls + table;
}

// ── Automation Suites — real run/progress/results (Phase 5) ──────────────────

async function _automationRunSuiteReal(suiteId) {
  const btn = document.getElementById('automation-run-btn');
  const statusEl = document.getElementById('automation-run-status');
  if (!suiteId || !btn || btn.disabled || _automationRunInProgress) {
    if (!suiteId) showToast('Select an automation suite first.', 'warning');
    return;
  }
  const info = _automationData.getSuiteInfo(suiteId);
  const runSummary = _automationData.getDashboardSummary();
  if (!await uiConfirm({ title: `Run "${info.label}" now?`, confirmLabel: 'Run suite',
    message: `Project: ${runSummary.project}\nEnvironment: ${runSummary.environment || 'UAT'}\nRelease: ${runSummary.current_release}\nBrowser: Chromium\nTests: ${info.testCount}` })) return;

  _automationRunInProgress = true;
  _automationRunningLabel = info.label;
  _automationApplyRunInProgressState();
  if (statusEl) statusEl.textContent = 'Queued…';
  try {
    const res = await _apiFetch(`/api/copilot/projects/${window._automationProjectId}/automation-suites/${suiteId}/run`, { method: 'POST' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Failed to start run (${res.status})`);
    _automationToast('Automation run started.', `${data.test_count} test(s) queued.`);
    _automationPollSuiteRun(data.suite_run_id, data.test_count);
  } catch (e) {
    _automationRunInProgress = false;
    if (statusEl) statusEl.textContent = e.message;
    _automationApplyRunInProgressState();
    showToast(e.message, 'error');
  }
}

async function _automationPollSuiteRun(suiteRunId, expectedCount) {
  const statusEl = document.getElementById('automation-run-status');
  const startedAt = Date.now();
  let finalRecords = null;
  let consecutiveErrors = 0;
  const poll = async () => {
    try {
      const res = await _apiFetch(`/api/copilot/projects/${window._automationProjectId}/executions?suite_run_id=${encodeURIComponent(suiteRunId)}`);
      const data = await res.json();
      const records = data.records || [];
      const realCompleted = records.length;
      const realDone = realCompleted >= expectedCount;
      if (realDone) finalRecords = records;
      consecutiveErrors = 0;

      const elapsed = Date.now() - startedAt;
      // Demo pacing (scoped client-demo accounts only): hold the reveal of a
      // FINISHED run for a minimum time. Real accounts see the result at once.
      const minElapsed = !_demoPacingEnabled() || elapsed >= AUTOMATION_MIN_RUN_DISPLAY_MS;

      if (statusEl) {
        // Only real numbers are ever shown: the backend's own completed count
        // and the real elapsed time (no ramped counts, no invented ETA).
        if (realDone && minElapsed) {
          statusEl.textContent = 'Completed — see results below.';
        } else if (realDone) {
          statusEl.textContent = 'Finalizing results…';
        } else {
          statusEl.textContent = `Running — ${realCompleted} of ${expectedCount} completed (${formatElapsed(elapsed / 1000)} elapsed)`;
        }
      }

      if (realDone && minElapsed) {
        _automationRunInProgress = false;
        _automationData = await _buildRealAutomationData(window._automationProjectId, (typeof qvRelease === 'function') ? qvRelease() : null);
        automationRefresh();
        _automationRenderSuiteRunResults(suiteRunId, finalRecords);
        return;
      }
    } catch (e) {
      console.error('[automation poll]', e);
      // Don't poll a dead endpoint forever with the page stuck on "Running".
      if (++consecutiveErrors >= 10) {
        _automationRunInProgress = false;
        if (statusEl) statusEl.textContent = 'Lost contact with the server while this run was in progress. Refresh the page to see its latest status.';
        _automationApplyRunInProgressState();
        return;
      }
    }
    setTimeout(poll, 2000);
  };
  poll();
}

function _automationRenderSuiteRunResults(suiteRunId, records) {
  const passed = records.filter(r => r.result === 'pass').length;
  const failed = records.filter(r => r.result === 'fail').length;
  const blocked = records.filter(r => r.result === 'blocked').length;
  const total = records.length;
  const passRate = total ? Math.round((passed / total) * 100) : 0;
  const startTs = Math.min(...records.map(r => r.executed_at));
  const endTs = Math.max(...records.map(r => r.executed_at));

  document.getElementById('automation-run-modal-title').textContent = 'Suite Run Results';
  document.getElementById('automation-run-modal-meta').innerHTML =
    `${total} test${total === 1 ? '' : 's'} &middot; ${fmtDateTime(startTs)} &ndash; ${new Date(endTs * 1000).toLocaleTimeString()} &middot; <span class="status-badge ${failed > 0 ? 'fail' : 'pass'}">${failed > 0 ? 'Completed with failures' : 'Completed'}</span>`;

  const stat = (label, value) => `
    <div style="text-align:center;padding:10px 6px;border:1px solid #ebe1d1;border-radius:6px">
      <div style="font-size:20px;font-weight:800;color:var(--ib-text)">${value}</div>
      <div style="font-size:11px;color:var(--ib-text-2);text-transform:uppercase;letter-spacing:.04em;margin-top:2px">${label}</div>
    </div>`;
  const resultColor = { pass: '#166534', fail: '#991b1b', blocked: '#854d0e' };
  const rows = records.map(r => `
    <tr>
      <td>${escapeHtml(r.tc_name || r.tc_id)}</td>
      <td style="color:${resultColor[r.result] || 'var(--ib-text-2)'};font-weight:600;text-transform:capitalize">${escapeHtml(r.result)}</td>
      <td>${r.notes ? escapeHtml(r.notes) : '—'}</td>
    </tr>`).join('');

  document.getElementById('automation-run-modal-body').innerHTML = `
    <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:16px">
      ${stat('Tests', total)}${stat('Passed', passed)}${stat('Failed', failed)}${stat('Blocked', blocked)}
    </div>
    <div style="margin-bottom:16px">
      <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px"><span style="font-weight:600">Passed</span><span>${passRate}%</span></div>
      <div class="progress-track"><div class="progress-fill" style="width:${passRate}%;background:#16a34a"></div></div>
    </div>
    <table class="data-table"><thead><tr><th>Test Case</th><th>Result</th><th>Notes</th></tr></thead><tbody>${rows}</tbody></table>`;
  document.getElementById('automation-run-modal').classList.remove('hidden');
}

async function platformDashInit() {
  if (_dashLoaded) return;
  await platformDashRefresh();
}

async function platformDashRefresh() {
  _dashLoaded = true;
  try {
    const [statsRes, heatmapRes, telRes] = await Promise.all([
      _apiFetch('/api/knowledge-graph/stats'),
      _apiFetch('/api/coverage/heatmap'),
      _apiFetch('/api/telemetry/dashboard?days=7'),
    ]);

    // KG stats
    if (statsRes.ok) {
      const stats = await statsRes.json();
      // API returns {entities, edges, by_type}
      const totalEntities = stats.entities ?? Object.values(stats.entities_by_type || stats.by_type || {}).reduce((a, b) => a + b, 0);
      const totalEdges    = stats.edges    ?? Object.values(stats.edges_by_relation || {}).reduce((a, b) => a + b, 0);

      const el = v => document.getElementById(v);
      el('dash-stat-entities').textContent = totalEntities.toLocaleString();
      el('dash-stat-edges').textContent    = totalEdges.toLocaleString();

      // Entity type breakdown — bar rows
      // Separate leaf nodes (test_case) from structural graph nodes so the bar
      // chart shows meaningful relative proportions instead of test_case at 92%
      const breakdown = document.getElementById('dash-entity-breakdown');
      const noteEl    = document.getElementById('dash-kg-note');
      if (breakdown) {
        const types      = stats.by_type || stats.entities_by_type || {};
        const LEAF_TYPES = new Set(['test_case']);
        const structural = Object.entries(types).filter(([t]) => !LEAF_TYPES.has(t)).sort((a, b) => b[1] - a[1]);
        const leafCount  = Object.entries(types).filter(([t]) => LEAF_TYPES.has(t)).reduce((s, [, c]) => s + c, 0);
        if (structural.length || leafCount) {
          if (noteEl) noteEl.style.display = '';
          const maxCount = structural[0]?.[1] || 1;
          const leafRow  = leafCount ? `<div class="kg-breakdown-row" style="margin-top:6px;padding-top:6px;border-top:1px solid var(--ib-border)">
            <span class="kg-breakdown-dot" style="background:${_ENTITY_COLORS.test_case}"></span>
            <span class="kg-breakdown-label" style="font-style:italic">Test Cases (linked)</span>
            <div class="kg-breakdown-bar-track"><div class="kg-breakdown-bar" style="width:100%;background:${_ENTITY_COLORS.test_case};opacity:0.35"></div></div>
            <span class="kg-breakdown-count">${leafCount.toLocaleString()}</span>
          </div>` : '';
          breakdown.innerHTML = `<div class="kg-breakdown-list">${
            structural.map(([type, count]) => {
              const barPct = Math.round((count / maxCount) * 100);
              const color  = _ENTITY_COLORS[type] || '#625e5c';
              return `<div class="kg-breakdown-row">
                <span class="kg-breakdown-dot" style="background:${color}"></span>
                <span class="kg-breakdown-label">${_esc(_entityLabel(type))}</span>
                <div class="kg-breakdown-bar-track">
                  <div class="kg-breakdown-bar" style="width:${barPct}%;background:${color}"></div>
                </div>
                <span class="kg-breakdown-count">${count.toLocaleString()}</span>
              </div>`;
            }).join('')
          }${leafRow}</div>`;
        } else {
          breakdown.innerHTML = '<p style="color:var(--ib-text-2);font-size:13px;margin:0">No entities yet. Run impact analysis or test generation jobs to populate the knowledge graph.</p>';
        }
      }
    }

    // Heatmap
    if (heatmapRes.ok) {
      const hdata = await heatmapRes.json();
      const sum = hdata.summary || {};
      document.getElementById('dash-stat-modules-strong').textContent = sum.strong ?? '—';
      // partial + gap both need coverage attention — show combined count
      const needCount = (sum.partial ?? 0) + (sum.gap ?? 0);
      document.getElementById('dash-stat-modules-gap').textContent = needCount || '—';
      _renderHeatmap(document.getElementById('dash-heatmap'), hdata.modules || []);
    }

    // Telemetry
    if (telRes && telRes.ok) {
      const tel = await telRes.json();
      const fmt$ = v => v != null ? `$${Number(v).toFixed(2)}` : '—';
      const fmtPct = v => v != null ? `${Math.round(v * 100)}%` : '—';
      const fmtScore = v => v != null ? Math.round(v) : '—';

      document.getElementById('dash-stat-jobs').textContent    = tel.total_jobs ?? tel.job_count ?? '—';
      document.getElementById('dash-stat-cost').textContent    = fmt$(tel.total_cost_usd ?? tel.cost_usd);
      document.getElementById('dash-stat-quality').textContent = fmtScore(tel.avg_quality_score ?? tel.quality_score);

      const body = document.getElementById('dash-telemetry-body');
      if (body) {
        const byFeature = tel.by_feature || tel.by_job_type || {};
        const rows = Object.entries(byFeature).sort((a, b) => (b[1].cost_usd || 0) - (a[1].cost_usd || 0));
        if (rows.length) {
          body.innerHTML = `<table style="width:100%;border-collapse:collapse;font-size:12px">
            <thead><tr style="border-bottom:1px solid var(--ib-border)">
              <th style="text-align:left;padding:4px 6px;font-weight:600;color:var(--ib-text-2)">Feature</th>
              <th style="text-align:right;padding:4px 6px;font-weight:600;color:var(--ib-text-2)">Jobs</th>
              <th style="text-align:right;padding:4px 6px;font-weight:600;color:var(--ib-text-2)">Cost</th>
              <th style="text-align:right;padding:4px 6px;font-weight:600;color:var(--ib-text-2)">Quality</th>
            </tr></thead>
            <tbody>${rows.map(([feat, d]) => `<tr style="border-bottom:1px solid var(--ib-border)">
              <td style="padding:5px 6px;text-transform:capitalize">${_esc(feat.replace(/_/g,' '))}</td>
              <td style="padding:5px 6px;text-align:right">${d.count ?? '—'}</td>
              <td style="padding:5px 6px;text-align:right">${fmt$(d.cost_usd)}</td>
              <td style="padding:5px 6px;text-align:right">${fmtScore(d.avg_quality)}</td>
            </tr>`).join('')}</tbody>
          </table>`;
        } else {
          body.innerHTML = '<p style="color:var(--ib-text-2);font-size:12px;margin:0">No job data yet for this period. Run impact analysis or test generation to see usage metrics.</p>';
        }
      }
    }
  } catch (e) {
    console.error('[platform-dash]', e);
  }
}

// ════════════════════════════════════════════════════════════════════════════
// ── KNOWLEDGE GRAPH PAGE ─────────────────────────────────────────────────────
// ════════════════════════════════════════════════════════════════════════════

let _kgPageLoaded = false;

async function platformKgInit() {
  if (_kgPageLoaded) return;
  await platformKgRefresh();
}

// ════════════════════════════════════════════════════════════════════════════
// TAXONOMY COVERAGE PAGE
// ════════════════════════════════════════════════════════════════════════════

let _taxCovPageLoaded = false;
let _taxCovData = null;

async function platformTaxonomyCoverageInit() {
  if (_taxCovPageLoaded) return;
  await platformTaxonomyCoverageRefresh();
  _taxCovLoadProjectOptions();
}

// ── Project process coverage (Packet UX-1 Part 2, Packet B) ────────────────
// The pillar tree above is global/platform-wide — there is no taxonomy<->KG
// bridge to scope it per project. This section connects the page to the two
// real per-project data sources that DO exist: the graph-native process map
// (core/knowledge_graph/project_process_map.py, already used elsewhere via
// pmOpenForProject) and the OTM Scenario Library's real classification
// totals (core/otm_scenario_library.py). Never a fabricated denominator.
let _taxCovProjectOptionsLoaded = false;

async function _taxCovLoadProjectOptions() {
  if (_taxCovProjectOptionsLoaded) return;
  _taxCovProjectOptionsLoaded = true;
  const select = document.getElementById('tax-cov-project-select');
  if (!select) return;
  try {
    const res = await _apiFetch('/api/copilot/projects');
    if (!res.ok) return;
    const projects = await res.json();
    projects.forEach(p => {
      const opt = document.createElement('option');
      opt.value = String(p.id);
      opt.textContent = p.name || `Project ${p.id}`;
      select.appendChild(opt);
    });
    // A scoped single-project account should see its own project's coverage
    // immediately, not an extra manual selection step — same convention as
    // window._automationProjectId in the Automation Operations page.
    if (_scopedAccount && projects.length === 1) {
      select.value = String(projects[0].id);
      _taxCovProjectSelected(select.value);
    }
  } catch (e) {
    console.error('[taxonomy-coverage] project list fetch failed:', e);
  }
}

function _taxCovExecBadge(status) {
  const map = {
    NOT_EXECUTED: ['Not yet executed', '#625e5c', '#f6f0e6'],
    FAILED: ['Failed', '#991b1b', '#fee2e2'],
    PASSED: ['Passed', '#166534', '#dcfce7'],
  };
  const [label, color, bg] = map[status] || [status || 'Unknown', '#3a3842', '#f6f0e6'];
  return `<span class="assurance-evidence-chip" style="color:${color};background:${bg}">${escapeHtml(label)}</span>`;
}

const _TAXCOV_COVERAGE_COLORS = { green: '#166534', amber: '#92400e', red: '#991b1b' };
const _TAXCOV_COVERAGE_BG = { green: '#dcfce7', amber: '#fef3c7', red: '#fee2e2' };

const _OTM_CLASSIFICATION_LABELS = {
  AUTOMATION_DESIGN_CANDIDATE: 'Automation design candidate',
  ENVIRONMENT_MAPPING_REQUIRED: 'Environment mapping required',
  SPLIT_SCOPE: 'Split scope',
  BLOCKED_NEEDS_EVIDENCE: 'Blocked — needs evidence',
  NOT_A_CANDIDATE: 'Not a candidate',
};

async function _taxCovProjectSelected(projectId) {
  const el = document.getElementById('tax-cov-project-section');
  if (!el) return;
  if (!projectId) {
    el.innerHTML = '<div class="assurance-inspector-empty">Select a project above to see its process map and scenario classification.</div>';
    return;
  }
  el.innerHTML = QavaUI.loadingState('Loading…');
  try {
    const [mapRes, otmRes] = await Promise.all([
      _apiFetch(`/api/copilot/projects/${projectId}/process-map`),
      _apiFetch(`/api/copilot/projects/${projectId}/otm-scenario-library`),
    ]);
    const mapData = mapRes.ok ? await mapRes.json() : { nodes: [] };
    const otmData = otmRes.ok ? await otmRes.json() : null;
    const nodes = mapData.nodes || [];

    const nodesHtml = nodes.length
      ? `<div class="assurance-inspector-fields" style="margin-bottom:8px">
          ${nodes.slice(0, 8).map(n => {
            const covColor = _TAXCOV_COVERAGE_COLORS[n.coverage_bucket] || '#3a3842';
            const covBg = _TAXCOV_COVERAGE_BG[n.coverage_bucket] || '#f6f0e6';
            return `
            <div class="assurance-inspector-field">
              <span>${escapeHtml(n.name)} <span style="color:var(--ib-text-2)">&middot; ${n.fr_count} req &middot; ${n.test_case_count} tests</span></span>
              <strong>
                <span class="assurance-evidence-chip" style="color:${covColor};background:${covBg}">${n.coverage_pct}% type coverage</span>
                ${_taxCovExecBadge(n.execution_status)}
              </strong>
            </div>`;
          }).join('')}
        </div>
        ${nodes.length > 8 ? `<p style="font-size:11.5px;color:var(--ib-text-2);margin:0 0 8px">Showing 8 of ${nodes.length} processes.</p>` : ''}
        <button class="btn-outline" onclick="pmOpenForProject(${jsArg(projectId)})">Open full process map</button>`
      : '<div class="assurance-inspector-empty">No processes ingested into this project\'s knowledge graph yet.</div>';

    const otmTotals = otmData?.classification_totals || {};
    const otmEntries = Object.entries(otmTotals).filter(([, count]) => count > 0);
    const otmHtml = otmEntries.length
      ? `<div class="assurance-evidence-dist">
          ${otmEntries.map(([key, count]) => `<span class="assurance-evidence-chip" style="color:#3a3842;background:#f6f0e6">${count} &middot; ${escapeHtml(_OTM_CLASSIFICATION_LABELS[key] || key)}</span>`).join('')}
        </div>`
      : '<div class="assurance-inspector-empty">No OTM scenario classification recorded for this project.</div>';

    el.innerHTML = `
      <div class="assurance-section-heading" style="border:0;margin:0 0 10px;padding:0">
        <div><div class="card-title" style="font-size:13px">Process nodes</div></div>
      </div>
      ${nodesHtml}
      <div class="assurance-section-heading" style="border:0;margin:18px 0 10px;padding:0">
        <div><div class="card-title" style="font-size:13px">OTM governed scenario classification</div>
        <p style="margin:2px 0 0">Real counts by automation-design classification — not a "covered of total" figure; no such governed denominator exists yet.</p></div>
      </div>
      ${otmHtml}`;
  } catch (e) {
    console.error('[taxonomy-coverage] project section load failed:', e);
    el.innerHTML = '<div class="assurance-inspector-empty">Could not load this project\'s coverage detail right now.</div>';
  }
}

async function platformTaxonomyCoverageRefresh() {
  _taxCovPageLoaded = true;
  try {
    const res = await _apiFetch('/api/taxonomy/coverage');
    if (!res.ok) return;
    const data = await res.json();
    _taxCovData = data;

    const bar = document.getElementById('tax-cov-stats-bar');
    if (bar) {
      const covColor = data.coverage_pct >= 80 ? '#16a34a' : data.coverage_pct >= 30 ? '#d97706' : '#dc2626';
      const _pct = (c, t) => t ? Math.round(100 * c / t) : 0;
      const _lvlColor = (c, t) => { const p = _pct(c, t); return p >= 80 ? '#16a34a' : p >= 30 ? '#d97706' : '#dc2626'; };
      bar.innerHTML = [
        { val: `${data.covered_l0}/${data.total_l0}`, lbl: 'L0 Pillars Covered',   color: _lvlColor(data.covered_l0, data.total_l0) },
        { val: `${data.covered_l1}/${data.total_l1}`, lbl: 'L1 Processes Covered', color: _lvlColor(data.covered_l1, data.total_l1) },
        { val: `${data.covered_l2}/${data.total_l2}`, lbl: 'L2 Processes Covered', color: _lvlColor(data.covered_l2, data.total_l2) },
        { val: `${data.covered_l3}/${data.total_l3}`, lbl: 'L3 Processes Covered', color: covColor },
        { val: `${data.coverage_pct}%`,                lbl: 'Overall Coverage (L3)', color: covColor },
      ].map(s => `<div class="stat-card">
        <div class="stat-value" style="color:${s.color}">${s.val}</div>
        <div class="stat-label">${_esc(s.lbl)}</div>
      </div>`).join('');
    }

    _renderTaxCovTree(data.pillars || {});
  } catch (e) {
    console.error('[taxonomy-coverage]', e);
  }
}

function _renderTaxCovTree(pillars) {
  const el = document.getElementById('tax-cov-tree');
  if (!el) return;
  const names = Object.keys(pillars);
  if (!names.length) {
    el.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px">No taxonomy data found.</div>';
    return;
  }
  el.innerHTML = names.map((pillarName, pi) => {
    const p = pillars[pillarName];
    const pct = p.total_l3 ? Math.round(100 * p.covered_l3 / p.total_l3) : 0;
    const color = pct >= 80 ? '#16a34a' : pct >= 30 ? '#d97706' : '#dc2626';
    return `<div style="border:1px solid #ebe1d1;border-radius:4px;margin-bottom:8px">
      <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 14px;cursor:pointer"
           onclick="_taxCovToggle('p${pi}')">
        <div style="display:flex;align-items:center;gap:8px">
          <span id="p${pi}-arrow" style="font-size:10px;color:#6b6762">&#9656;</span>
          <span style="font-weight:600;font-size:13px">${_esc(pillarName)}</span>
          ${p.code ? `<span style="font-size:10px;color:#6b6762">(${_esc(p.code)})</span>` : ''}
        </div>
        <div style="display:flex;align-items:center;gap:10px">
          <span style="font-size:11px;color:#625e5c">${p.covered_l3}/${p.total_l3} L3 covered</span>
          <div style="width:80px;height:5px;background:#ebe1d1;border-radius:3px">
            <div style="width:${pct}%;height:5px;background:${color};border-radius:3px"></div>
          </div>
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:8px;padding:0 14px 10px 30px;flex-wrap:wrap">
        <button class="btn-outline" style="font-size:11px;padding:4px 10px" data-pillar="${_esc(pillarName)}" data-mode="l3_gaps" onclick="_taxCovStartJob(this)">Close Coverage Gaps</button>
        <button class="btn-outline" style="font-size:11px;padding:4px 10px" data-pillar="${_esc(pillarName)}" data-mode="e2e_flows" onclick="_taxCovStartJob(this)">Generate E2E Flows</button>
        <span id="p${pi}-jobstatus" style="font-size:11px;color:#625e5c"></span>
      </div>
      <div id="p${pi}-body" class="hidden" style="padding:0 14px 10px 30px">
        ${_renderTaxCovL1s(p.l1s || {}, pi)}
      </div>
    </div>`;
  }).join('');
}

function _renderTaxCovL1s(l1s, pi) {
  return Object.keys(l1s).map((l1Name, li) => {
    const l1 = l1s[l1Name];
    const id = `p${pi}l${li}`;
    return `<div style="border-top:1px solid #f1f1f4;padding:8px 0">
      <div style="display:flex;align-items:center;justify-content:space-between;cursor:pointer" onclick="_taxCovToggle(${jsArg(id)})">
        <div style="display:flex;align-items:center;gap:6px">
          <span id="${id}-arrow" style="font-size:9px;color:#6b6762">&#9656;</span>
          <span style="font-size:12px;font-weight:500">${_esc(l1Name)}</span>
        </div>
        <span style="font-size:11px;color:#625e5c">${l1.covered_l3}/${l1.total_l3}</span>
      </div>
      <div id="${id}-body" class="hidden" style="padding:6px 0 0 18px">
        ${_renderTaxCovL2s(l1.l2s || {})}
      </div>
    </div>`;
  }).join('');
}

function _renderTaxCovL2s(l2s) {
  return Object.keys(l2s).map(l2Name => {
    const l2 = l2s[l2Name];
    const l3s = l2.l3s || [];
    return `<div style="margin-bottom:8px">
      <div style="font-size:11px;font-weight:600;color:#4b5563;margin-bottom:3px">${_esc(l2Name)}</div>
      <div style="display:flex;flex-wrap:wrap;gap:5px">
        ${l3s.map(l3 => `<span title="${l3.covered ? 'Covered' : 'Not yet covered'}"
              style="font-size:10px;padding:2px 8px;border-radius:10px;
              background:${l3.covered ? '#dcfce7' : '#fee2e2'};
              color:${l3.covered ? '#166534' : '#991b1b'}">${_esc(l3.name)}</span>`).join('')}
      </div>
    </div>`;
  }).join('');
}

function _taxCovToggle(id) {
  const body = document.getElementById(`${id}-body`);
  const arrow = document.getElementById(`${id}-arrow`);
  if (!body) return;
  const collapsed = body.classList.toggle('hidden');
  if (arrow) arrow.innerHTML = collapsed ? '&#9656;' : '&#9662;';
}

// Generates real, Redwood-navigation-detailed test cases via the same job
// pipeline (and the same downloadable Excel/Word/JSON) as any SCM/HCM
// module job — queued into SME review, same governance path as everything
// else. Each pillar row gets its own status span so multiple pillars can run
// concurrently without stepping on each other.
async function _taxCovStartJob(btn) {
  const pillar = btn.dataset.pillar;
  const mode = btn.dataset.mode;
  const statusEl = btn.parentElement.querySelector('[id$="-jobstatus"]');
  const siblingBtns = btn.parentElement.querySelectorAll('button');
  siblingBtns.forEach(b => b.disabled = true);
  if (statusEl) statusEl.textContent = 'Starting…';

  try {
    const res = await _apiFetch('/api/taxonomy/coverage/close-gaps', {
      method: 'POST',
      body: JSON.stringify({ l0: pillar, mode, count: 5 }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      if (statusEl) statusEl.textContent = `Failed to start: ${QavaUI.friendlyError(err.detail, 'status ' + res.status)}`;
      siblingBtns.forEach(b => b.disabled = false);
      return;
    }
    const { job_id } = await res.json();
    _taxCovPollJob(job_id, statusEl, siblingBtns);
  } catch (e) {
    if (statusEl) statusEl.textContent = `Failed to start: ${e.message}`;
    siblingBtns.forEach(b => b.disabled = false);
  }
}

// What to do next with a finished coverage job: review what was queued, and
// turn the scenarios into automated tests. Only links this account can open.
function _taxCovHandoffHtml(job) {
  const links = [];
  if (job && job.stats && job.stats.review_queued && _pageReachable('platform-review')) {
    links.push('<a href="#" onclick="_pdForceStackPush=true;navigateTo(\'platform-review\');platformReviewInit();return false">Review queued items</a>');
  }
  if (_pageReachable('automation-studio') && typeof stOpen === 'function') {
    links.push('<a href="#" onclick="taxCovOpenStudio();return false">Build automated tests in Automation Studio</a>');
  }
  if (_pageReachable('history')) {
    links.push('<a href="#" onclick="_pdForceStackPush=true;navigateTo(\'history\');return false">Open in job history</a>');
  }
  return links.length ? `<div class="taxcov-next" style="margin-top:4px;font-size:11.5px">Next: ${links.join(' &middot; ')}</div>` : '';
}
function taxCovOpenStudio() {
  stOpen('discovery', 'scenarios', { page: 'taxonomy-coverage', label: 'Business process coverage' });
}

async function _taxCovPollJob(jobId, statusEl, siblingBtns) {
  try {
    const res = await _apiFetch(`/status/${jobId}`);
    if (!res.ok) throw new Error(`status ${res.status}`);
    const job = await res.json();

    if (job.status === 'complete') {
      const n = (job.stats && job.stats.test_cases_count) || 0;
      const reviewNote = (job.stats && job.stats.review_queued)
        ? ` — ${job.stats.review_queued} queued for SME review` : '';
      if (statusEl) {
        statusEl.innerHTML = `&#10003; ${n} generated${reviewNote} &middot; ` +
          `<a href="#" data-dl="/download/${jobId}?format=excel" class="dl-link" style="font-size:11px" title="Download Excel" aria-label="Download Excel">&#128229;</a>` +
          _taxCovHandoffHtml(job);
      }
      siblingBtns.forEach(b => b.disabled = false);
      return;
    }
    if (job.status === 'failed') {
      if (statusEl) statusEl.textContent = `Failed: ${job.message || job.error || 'unknown error'}`;
      siblingBtns.forEach(b => b.disabled = false);
      return;
    }
    if (statusEl) statusEl.textContent = `${job.message || job.status}… (${job.progress || 0}%)`;
    setTimeout(() => _taxCovPollJob(jobId, statusEl, siblingBtns), 3000);
  } catch (e) {
    if (statusEl) statusEl.textContent = `Polling error: ${e.message}`;
    siblingBtns.forEach(b => b.disabled = false);
  }
}

function _renderKgComposition(stats) {
  const el = document.getElementById('kg-composition');
  if (!el) return;
  const types = stats.by_type || {};
  const cov   = stats.coverage_summary || {};
  const covPct = cov.coverage_pct || 0;
  const pillarNames = Object.keys(stats.modules_by_pillar || {});

  // Node types with descriptions
  const nodes = [
    { type: 'module',       icon: '⬡', color: '#2563eb', label: 'Oracle Modules',    count: types.module||0,       desc: `Oracle Cloud modules across ${pillarNames.length || 0} pillar${pillarNames.length === 1 ? '' : 's'}` },
    { type: 'test_case',    icon: '✓',  color: '#ea1b3d', label: 'Test Cases',         count: types.test_case||0,    desc: 'Seeded from KB and Oracle readiness data' },
    { type: 'kb_entry',     icon: '◈',  color: '#7c3aed', label: 'KB Entries',         count: types.kb_entry||0,     desc: 'Knowledge base: test gen, impact analysis, docs' },
    { type: 'e2e_scenario', icon: '↻',  color: '#0891b2', label: 'E2E Scenarios',      count: types.e2e_scenario||0, desc: 'End-to-end business process chains' },
    { type: 'release',      icon: '◎',  color: '#0d9488', label: 'Oracle Releases',    count: types.release||0,      desc: 'Release versions with impacted module links' },
    { type: 'pillar',       icon: '▣',  color: '#625e5c', label: 'Product Pillars',    count: types.pillar || pillarNames.length, desc: pillarNames.length ? pillarNames.join(', ') : 'Finance, HCM, SCM, Procurement, Projects, CX…' },
  ];

  // Edge relations
  const edges = [
    { rel: 'TESTS',            color: '#ea1b3d', label: 'TESTS',             desc: 'Test Case → Module' },
    { rel: 'INCLUDES_CHANGES', color: '#0d9488', label: 'INCLUDES_CHANGES',  desc: 'Release → Module' },
    { rel: 'INTRODUCED_IN',    color: '#7c3aed', label: 'INTRODUCED_IN',     desc: 'Test Case → Release' },
    { rel: 'SPANS',            color: '#0891b2', label: 'SPANS',             desc: 'E2E Scenario → Module' },
    { rel: 'BELONGS_TO',       color: '#2563eb', label: 'BELONGS_TO',        desc: 'Module → Pillar' },
  ];

  el.innerHTML = `
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px">
      <div>
        <div style="font-size:11px;font-weight:700;color:#625e5c;text-transform:uppercase;letter-spacing:.06em;margin-bottom:10px">Graph Nodes (Entities)</div>
        <div style="display:flex;flex-direction:column;gap:6px">
          ${nodes.map(n => `
            <div style="display:flex;align-items:center;gap:8px;padding:7px 10px;
                border:1px solid ${n.color}22;border-radius:4px;background:${n.color}06;cursor:pointer"
              onclick="_kgTabSelectByType(${jsArg(n.type)})">
              <span style="color:${n.color};font-size:14px;width:16px;text-align:center">${n.icon}</span>
              <div style="flex:1;min-width:0">
                <div style="display:flex;align-items:center;gap:6px">
                  <span style="font-size:12px;font-weight:600;color:var(--ib-text)">${_esc(n.label)}</span>
                  <span style="font-size:12px;font-weight:700;color:var(--ib-text);margin-left:auto">${n.count.toLocaleString()}</span>
                </div>
                <div style="font-size:10px;color:#6b6762;margin-top:1px">${_esc(n.desc)}</div>
              </div>
            </div>`).join('')}
        </div>
      </div>
      <div>
        ${_isScopedDemoAccount ? '' : `
        <div style="font-size:11px;font-weight:700;color:#625e5c;text-transform:uppercase;letter-spacing:.06em;margin-bottom:10px">Graph Edges (Relationships)</div>
        <div style="display:flex;flex-direction:column;gap:6px;margin-bottom:14px">
          ${edges.map(e => `
            <div style="display:flex;align-items:center;gap:8px;padding:7px 10px;
                border:1px solid ${e.color}22;border-radius:4px;background:${e.color}06">
              <span style="font-size:10px;font-weight:700;color:var(--ib-text);font-family:monospace;
                  background:${e.color}18;padding:2px 6px;border-radius:3px;white-space:nowrap">${_esc(e.rel)}</span>
              <span style="font-size:11px;color:#625e5c">${_esc(e.desc)}</span>
            </div>`).join('')}
        </div>`}
        <div style="padding:10px;border:2px solid ${covPct>=80?'#16a34a':covPct>=50?'#d97706':'#dc2626'}33;
            border-radius:4px;background:${covPct>=80?'#f0fdf4':covPct>=50?'#fffbeb':'#fef2f2'}">
          <div style="font-size:11px;font-weight:700;color:#625e5c;text-transform:uppercase;letter-spacing:.06em;margin-bottom:6px">Coverage Summary</div>
          <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px">
            <span style="font-size:28px;font-weight:800;color:${covPct>=80?'#16a34a':covPct>=50?'#d97706':'#dc2626'}">${covPct}%</span>
            <span aria-hidden="true" style="font-size:16px;color:${covPct>=80?'#16a34a':covPct>=50?'#d97706':'#dc2626'}">${covPct>=80?'✓':covPct>=50?'▲':'✕'}</span>
            <div>
              <div style="font-size:12px;font-weight:600;color:var(--ib-text)">${cov.covered_modules||0} of ${cov.total_modules||0} modules have test cases
                <span style="font-size:11px;font-weight:600;color:${covPct>=80?'#16a34a':covPct>=50?'#d97706':'#dc2626'}">${_esc(covPct>=80?'(Good)':covPct>=50?'(At risk)':'(Low)')}</span></div>
              <div style="font-size:11px;color:#6b6762">${cov.gap_modules||0} modules still need coverage</div>
            </div>
          </div>
          <div style="height:6px;background:#ebe1d1;border-radius:3px">
            <div style="height:6px;background:${covPct>=80?'#16a34a':covPct>=50?'#d97706':'#dc2626'};border-radius:3px;width:${covPct}%;transition:width 0.5s"></div>
          </div>
        </div>
      </div>
    </div>`;
}

async function platformKgRefresh() {
  _kgPageLoaded = true;
  // Store full stats for use in module rendering
  window._kgStats = null;
  window._kgHeatmap = null;
  try {
    const [statsRes, heatmapRes] = await Promise.all([
      _apiFetch('/api/knowledge-graph/stats'),
      _apiFetch('/api/coverage/heatmap'),
    ]);

    if (statsRes.ok) {
      const stats = await statsRes.json();
      window._kgStats = stats;
      const types = stats.by_type || {};
      const cov   = stats.coverage_summary || {};
      const covPct = cov.coverage_pct || 0;
      const covColor = covPct >= 80 ? '#16a34a' : covPct >= 50 ? '#d97706' : '#dc2626';

      // ── Top stats bar ──
      const ai = stats.ai_intelligence || {};
      const bar = document.getElementById('kg-stats-bar');
      if (bar) {
        bar.innerHTML = [
          { val: (types.test_case || 0).toLocaleString(), lbl: 'Test Cases',     color: '#ea1b3d' },
          { val: (types.module    || 0).toLocaleString(), lbl: 'Modules',         color: '#2563eb' },
          { val: (ai.ai_based_test_cases || 0).toLocaleString(), lbl: `Oracle AI Feature TCs${ai.ai_tc_pct ? ' ('+ai.ai_tc_pct+'%)' : ''}`, color: '#9333ea', ai: true },
          { val: (ai.ai_agents_registered || 0).toLocaleString(), lbl: 'Oracle AI Agents', color: '#c026d3', ai: true },
          { val: (types.e2e_scenario || 0).toLocaleString(), lbl: 'E2E Scenarios', color: '#0891b2' },
          { val: `${covPct}%`,                             lbl: 'Module Coverage', color: covColor  },
        ].map(s => `<div class="stat-card"${s.ai ? ' style="cursor:pointer" onclick="kgShowAITestCases()" title="Test cases that exercise Oracle Fusion AI capabilities (Ledger Agent, Payments Agent, etc.)"' : ''}>
          <div class="stat-value" style="color:${s.color}">${s.ai ? '✨ ' : ''}${s.val}</div>
          <div class="stat-label">${_esc(s.lbl)}</div>
        </div>`).join('');
      }

      // ── Pillar coverage strip ──
      const pillarStrip = document.getElementById('kg-pillar-strip');
      if (pillarStrip) {
        const modsByPillar = stats.modules_by_pillar || {};
        const covByPillar  = stats.coverage_by_pillar || {};
        const pillarOrder  = ['Finance','HCM','SCM','Procurement','Projects','Manufacturing','CX','Platform'];
        pillarStrip.innerHTML = pillarOrder.filter(p => modsByPillar[p]).map(p => {
          const color = _PILLAR_COLORS[p] || '#625e5c';
          const c     = covByPillar[p] || {};
          const pct   = c.modules ? Math.round(c.covered / c.modules * 100) : 0;
          const tcs   = c.tcs || 0;
          return `<div style="display:flex;flex-direction:column;gap:2px;padding:6px 10px;
              border:1px solid ${color}44;border-radius:4px;cursor:pointer;min-width:100px;
              background:${color}08;transition:background 0.15s"
            onmouseover="this.style.background=${jsArg(color + '18')}"
            onmouseout="this.style.background=${jsArg(color + '08')}"
            onclick="kgFilterByPillar(this,${jsArg(p)})">
            <div style="display:flex;align-items:center;gap:5px">
              <span style="width:8px;height:8px;border-radius:2px;background:${color};flex-shrink:0"></span>
              <span style="font-size:11px;font-weight:700;color:var(--ib-text)">${_esc(p)}</span>
            </div>
            <div style="font-size:10px;color:#625e5c">${c.covered||0}/${modsByPillar[p]} covered</div>
            <div style="font-size:10px;color:#6b6762">${tcs.toLocaleString()} TCs</div>
            <div style="height:3px;background:#ebe1d1;border-radius:2px;margin-top:2px">
              <div style="height:3px;background:${color};border-radius:2px;width:${pct}%"></div>
            </div>
          </div>`;
        }).join('');
      }

      // ── KG Composition panel ──
      _renderKgComposition(stats);
    }

    if (heatmapRes.ok) {
      const hdata = await heatmapRes.json();
      window._kgHeatmap = hdata.modules || [];
      _renderHeatmap(document.getElementById('kg-heatmap'), hdata.modules || []);
    }

    kgSearch();
    _loadCoverageModuleFilter();
    _loadProjectOptions(document.getElementById('kg-project-select'));
    _kgUpdateProcessMapBtn();
  } catch (e) {
    console.error('[platform-kg]', e);
  }
}

// Entity type comes from graph data, so it is passed through jsArg() and matched here
// instead of being spliced into a selector inside an inline handler.
function _kgTabSelectByType(type) {
  const tab = Array.from(document.querySelectorAll('#kg-type-tabs .platform-type-tab')).find(t => t.dataset.type === type);
  if (tab) kgTabSelect(tab);
}

function kgTabSelect(btn) {
  document.querySelectorAll('#kg-type-tabs .platform-type-tab').forEach(t => t.classList.remove('active'));
  btn.classList.add('active');
  if (document.getElementById('kg-search-input')) document.getElementById('kg-search-input').value = '';
  _kgUpdateProcessMapBtn();
  kgSearch();
}

// ── Project filter (shared select-population pattern, also used by the
// Test Generation upload form's project picker) ─────────────────────────────
async function _loadProjectOptions(selectEl, includeAllOption) {
  if (!selectEl || selectEl.dataset.loaded) return;
  selectEl.dataset.loaded = '1';
  try {
    const projects = await QavaUI.cachedJson('/api/copilot/projects'); // shared with the other callers; one request
    projects.forEach(p => {
      const o = document.createElement('option');
      o.value = p.id;
      o.textContent = p.client_name ? `${p.name} (${p.client_name})` : p.name;
      o.dataset.clientName = p.client_name || '';
      selectEl.appendChild(o);
    });
    // Generate Test Cases: default Project to the account's one assigned
    // project for a scoped account (Phase 5 §14) — a general rule for any
    // single-project scoped account, not demo1-specific.
    if (selectEl.id === 'tg-project-select' && _scopedAccount && projects.length === 1) {
      selectEl.value = String(projects[0].id);
      tgProjectSelectChange();
    }
    if (selectEl.id === 'cr-project-select' && _scopedAccount && projects.length === 1) {
      selectEl.value = String(projects[0].id);
    }
    // Process Map (Knowledge Graph page, scoped-account nav label — Phase 5
    // §14 pattern applied here too): without this, a scoped account lands on
    // "All Projects" and sees platform-wide entity counts that don't match
    // the project-scoped numbers shown everywhere else (Automation, Test
    // Management, Project Overview), which reads as a data bug in a demo.
    if (selectEl.id === 'kg-project-select' && _scopedAccount && projects.length === 1) {
      selectEl.value = String(projects[0].id);
      kgProjectFilterChanged();
    }
  } catch (e) {
    console.error('[projects]', e);
  }
}

// Generate Test Cases: Project drives Client Name (Phase 5 §14) — selecting a
// project auto-fills and locks Client Name from that project's real
// client_name; "No Project" restores the original free-typed field, unchanged
// for every non-scoped account's existing workflow.
function tgProjectSelectChange() {
  const sel = document.getElementById('tg-project-select');
  const clientInput = document.getElementById('tg-client-name');
  const hint = document.getElementById('tg-client-project-hint');
  const opt = sel.options[sel.selectedIndex];
  if (sel.value && opt) {
    clientInput.value = opt.dataset.clientName || '';
    clientInput.readOnly = true;
    clientInput.style.background = 'var(--gray-bg, #f6f0e6)';
    if (hint) hint.textContent = 'Auto-filled from the selected project.';
  } else {
    clientInput.readOnly = false;
    clientInput.style.background = '';
    if (hint) hint.textContent = "Ties this generation to a client so its test data catalog is used automatically, and links extracted processes/requirements/test cases into that project's Knowledge Graph.";
  }
}

// ── Project Dashboard ─────────────────────────────────────────────────────────
window._pdCurrentProjectId = null;
let _pdProjectsCache = [];

function pdShowCreateForm() {
  document.getElementById('pd-create-form').classList.remove('hidden');
  document.getElementById('pd-create-error').textContent = '';
}

function pdHideCreateForm() {
  document.getElementById('pd-create-form').classList.add('hidden');
  ['pd-new-name', 'pd-new-client', 'pd-new-modules', 'pd-new-golive'].forEach(id => {
    document.getElementById(id).value = '';
  });
}

async function pdCreateProject() {
  const name = document.getElementById('pd-new-name').value.trim();
  const clientName = document.getElementById('pd-new-client').value.trim();
  const modulesRaw = document.getElementById('pd-new-modules').value.trim();
  const goLive = document.getElementById('pd-new-golive').value.trim();
  const errEl = document.getElementById('pd-create-error');
  errEl.textContent = '';

  if (!name || !clientName) {
    // Message next to the field that needs it (the first one gets the cursor).
    if (!name) QavaUI.fieldError('pd-new-name', 'Enter a project name.');
    if (!clientName) QavaUI.fieldError('pd-new-client', 'Enter the client name.', { focus: !!name });
    return;
  }
  const modulesScope = modulesRaw ? modulesRaw.split(',').map(m => m.trim()).filter(Boolean) : [];

  try {
    const res = await _apiFetch('/api/copilot/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, client_name: clientName, modules_scope: modulesScope, go_live_date: goLive || null }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Failed to create project (${res.status})`);
    QavaUI.invalidateCache('/api/copilot/projects'); // the shared project list just changed
    pdHideCreateForm();
    // Invalidate the shared project-select cache (KG page filter, Test
    // Generation picker, video upload picker) so the new project shows up
    // there without a full page reload — drop everything but the first
    // placeholder option before clearing the loaded flag, so the next
    // _loadProjectOptions() call doesn't duplicate already-appended options.
    document.querySelectorAll('select[data-loaded]').forEach(sel => {
      while (sel.options.length > 1) sel.remove(1);
      delete sel.dataset.loaded;
    });
    // kg-project-select re-populates on its own next time that page is
    // opened (platformKgInit calls _loadProjectOptions every visit); these
    // two only ever populate once at login, so refresh them explicitly now.
    _loadProjectOptions(document.getElementById('tg-project-select'));
    _loadProjectOptions(document.getElementById('vc-project-select'));
    // Reset the Automation/Release Assurance page's single-project cache too -
    // it silently pins to whatever project existed when that page first loaded
    // and otherwise keeps rendering the OLD project's real data forever after
    // a new project is created (iaLoadReleaseAssurance/automationInit both
    // prefer this cached value over a fresh lookup).
    window._automationProjectId = null;
    _automationRealDataResolved = false;
    await pdInit(true);
  } catch (e) {
    errEl.textContent = e.message;
  }
}

// A real customer starts with 1-2 projects, not a portfolio — for those,
// the list page is a pointless extra click between login and the actual
// dashboard. `showListExplicitly` is the escape hatch for the rare cases
// that genuinely want the list even with one project (pdManageProjects()'s
// "+ Add another project" / "+ New project…" flows below).
async function pdInit(forceRefresh, showListExplicitly) {
  pdShowList();
  const listEl = document.getElementById('pd-list');
  if (!forceRefresh && _pdProjectsCache.length) {
    if (!showListExplicitly && _pdProjectsCache.length === 1) { pdOpenDetail(_pdProjectsCache[0].id); return; }
    _pdRenderList(_pdProjectsCache);
    return;
  }
  listEl.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px;padding:8px">Loading projects…</div>';
  try {
    // force=true on an explicit refresh; otherwise shares the in-flight/recent request.
    _pdProjectsCache = await QavaUI.cachedJson('/api/copilot/projects', { force: !!forceRefresh });
    if (!showListExplicitly && _pdProjectsCache.length === 1) { pdOpenDetail(_pdProjectsCache[0].id); return; }
    _pdRenderList(_pdProjectsCache);
  } catch (e) {
    listEl.innerHTML = QavaUI.errorState(e, { title: 'Could not load your projects', retry: () => pdInit(true, showListExplicitly) });
  }
}

// Escape hatch to reach the list/create-form for a single-project account
// (see pdInit) — the "+ Add another project" button in the detail view and
// the topbar's "+ New project…" option (product-shell.js) both call this.
async function pdManageProjects() {
  await pdInit(true, true);
  pdShowCreateForm();
}

function _pdRenderList(projects) {
  const listEl = document.getElementById('pd-list');
  if (!projects.length) {
    listEl.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px;padding:8px">No projects yet. Create one from the Test Generation upload form or the Knowledge Graph page.</div>';
    return;
  }
  listEl.innerHTML = projects.map(p => `
    <div class="list-row" style="cursor:pointer;padding:12px 8px;border-bottom:1px solid var(--ib-border)" onclick="pdOpenDetail(${p.id})">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <div>
          <div style="font-weight:600;font-size:14px">${escapeHtml(p.name)}</div>
          <div style="font-size:12px;color:var(--ib-text-2)">${escapeHtml(p.client_name || 'No client')} ${p.go_live_date ? '&middot; Go live ' + fmtDate(p.go_live_date) : ''}</div>
        </div>
        <span class="status-badge" style="text-transform:capitalize">${escapeHtml(p.status || 'active')}</span>
      </div>
    </div>
  `).join('');
}

function pdShowList() {
  document.getElementById('pd-list-view').classList.remove('hidden');
  document.getElementById('pd-detail-view').classList.add('hidden');
  document.getElementById('pd-page-header')?.classList.remove('hidden');
  window._pdCurrentProjectId = null;
  if (typeof qvRenderProjectViews === 'function') qvRenderProjectViews();
}

async function pdOpenDetail(projectId, initialTab = 'health') {
  window._pdCurrentProjectId = projectId;
  document.getElementById('pd-list-view').classList.add('hidden');
  document.getElementById('pd-detail-view').classList.remove('hidden');

  // A single-project account has no real "list" to go back to — the page's
  // list-only chrome (title/subtitle/+New Project/Refresh, and the in-page
  // Back button) is redundant once we've landed here; the topbar project
  // switcher (product-shell.js) plus pdManageProjects() are the escape
  // hatches that survive for the rare 2nd project. Falls back to showing
  // everything (prior behavior) whenever the project count isn't known to
  // be exactly 1, e.g. the cache hasn't loaded yet.
  const singleProject = _pdProjectsCache.length === 1 && _pdProjectsCache[0].id === projectId;
  document.getElementById('pd-page-header')?.classList.toggle('hidden', singleProject);
  document.getElementById('pd-back-btn')?.classList.toggle('hidden', singleProject);
  document.getElementById('pd-add-project-link')?.classList.toggle('hidden', !singleProject);

  const metaEl = document.getElementById('pd-detail-meta');
  metaEl.innerHTML = QavaUI.loadingState('Loading…');
  let project = null;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}`);
    if (!res.ok) throw new Error(`Failed to load project (${res.status})`);
    project = await res.json();
    const modules = (project.modules_scope || []).join(', ') || 'None specified';
    metaEl.innerHTML = `
      <div class="card-title">${escapeHtml(project.name)}</div>
      <div style="font-size:13px;color:var(--ib-text-2);line-height:1.7">
        <div><strong>Client:</strong> ${escapeHtml(project.client_name || '—')}</div>
        <div><strong>Modules in scope:</strong> ${escapeHtml(modules)}</div>
        <div><strong>Go live date:</strong> ${fmtDate(project.go_live_date) || '—'}</div>
        <div><strong>Status:</strong> ${escapeHtml(project.status || 'active')}</div>
      </div>`;
  } catch (e) {
    metaEl.innerHTML = QavaUI.errorState(e, { title: 'Could not load this project', retry: () => pdOpenDetail(projectId, initialTab) });
  }

  pdShowTab(initialTab);  // reset to the requested tab when opening a project (default: Health Dashboard)
  await _pdLoadAttentionQueue(projectId);
  await _pdLoadExecutions(projectId);
  await _pdRenderCommandCenter(project);
}

// Project workspace tabs (Part D). Test Management / Run History are
// project-scoped views folded in from the old top-level nav — they already
// keyed off window._pdCurrentProjectId, so switching tabs just shows the
// right panel and lazily loads it. Overview is always safe to show.
function pdShowTab(tab) {
  const panels = {
    health:          'pd-detail-panel-health',
    overview:        'pd-detail-panel-overview',
    testmgmt:        'pd-detail-panel-testmgmt',
    runhistory:      'pd-detail-panel-runhistory',
    integrations:    'pd-detail-panel-integrations',
  };
  Object.values(panels).forEach(id => {
    const el = document.getElementById(id);
    if (el) el.classList.add('hidden');
  });
  const active = document.getElementById(panels[tab] || panels.health);
  if (active) active.classList.remove('hidden');

  document.querySelectorAll('#pd-tabbar .toggle-btn').forEach(btn => {
    btn.classList.toggle('active', btn.getAttribute('data-pdtab') === tab);
  });

  if (tab === 'testmgmt' && typeof tmLoad === 'function') tmLoad();
  else if (tab === 'runhistory' && typeof rhLoad === 'function') rhLoad();
  else if (tab === 'integrations') igLoad();

  _currentProjectTab = tab;
  if (_currentPage === 'projects') _syncUrl();
}

// Integration Status Dashboard — GET /api/copilot/projects/{id}/integration-status
let _igAll = [];
let _igStatusFilter = 'all'; // 'all' | 'pass' | 'fail' — set by clicking a stat card
let _igOpenDetail = null;    // id of the failing row whose detail is expanded, or null

async function igLoad() {
  const projectId = window._pdCurrentProjectId;
  if (!projectId) return;
  const tbody = document.getElementById('ig-tbody');
  if (tbody) tbody.innerHTML = `<tr><td colspan="6">${QavaUI.loadingState('Loading…')}</td></tr>`;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/integration-status`);
    if (!res.ok) throw new Error('failed to load integration status');
    const data = await res.json();
    _igAll = data.integrations || [];
    _igStatusFilter = 'all';
    _igOpenDetail = null;
    window._igProjectId = projectId;

    // source: 'project' = this project's own integration records, with real test
    // results; 'demo' = the demo catalogue (demo accounts only); 'none' = nothing recorded.
    window._igSource = data.source || 'demo';
    const real = window._igSource === 'project';
    const bar = document.getElementById('ig-stats-bar');
    if (bar) {
      bar.innerHTML = [
        { val: data.total,   lbl: 'Integrations', color: '#2563eb', filter: 'all' },
        { val: data.passing, lbl: real ? 'Verified' : 'Connected', color: '#16a34a', filter: 'pass' },
        { val: data.failing, lbl: real ? 'Failed' : 'Fail',        color: '#dc2626', filter: 'fail' },
      ].concat(real ? [{ val: data.unverified || 0, lbl: 'Not verified', color: '#b45309', filter: 'unverified' }] : []).map(s => `<div class="stat-card" style="cursor:pointer" onclick="igSetStatusFilter(${jsArg(s.filter)})">
          <div class="stat-value" style="color:${s.color}">${s.val}</div>
          <div class="stat-label">${_esc(s.lbl)}</div>
        </div>`).join('');
    }
    const noteEl = document.getElementById('ig-note');
    if (noteEl) {
      noteEl.textContent = window._igSource === 'none' ? (data.message || 'No integrations are recorded for this project yet.')
        : real ? `${data.passing} of ${data.total} integrations verified by an end-to-end result.` +
            (data.failing ? ` ${data.failing} failed.` : '') + (data.unverified ? ` ${data.unverified} have no result yet: link an Automation Studio test to them, or record a result in Config Studio.` : '')
        : `${data.passing} of ${data.total} integrations connected.` +
            (data.failing ? ` ${data.failing} need attention — see details below.` : '');
    }
    igApplyFilter();
  } catch (e) {
    console.error('[integration-status]', e);
    if (tbody) tbody.innerHTML = '<tr><td colspan="6" style="padding:10px;color:var(--ib-action)">Failed to load integration status.</td></tr>';
  }
}

async function igCreateDefect(integrationId, btn) {
  const projectId = window._igProjectId;
  if (!projectId) return;
  btn.disabled = true;
  btn.textContent = 'Creating…';
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/integration-status/${integrationId}/defect`, { method: 'POST' });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || 'Failed to create defect');
    const row = _igAll.find(i => i.id === integrationId);
    if (row) row.defect = data;
    igApplyFilter();
  } catch (e) {
    btn.disabled = false;
    btn.textContent = '🪲 Create Defect';
    showToast('Could not create defect: ' + e.message, 'error');
  }
}

function igSetStatusFilter(filter) {
  _igStatusFilter = filter;
  igApplyFilter();
}

function igToggleDetail(id) {
  _igOpenDetail = _igOpenDetail === id ? null : id;
  igApplyFilter();
}

function igApplyFilter() {
  const q = (document.getElementById('ig-search')?.value || '').toLowerCase();
  let rows = q
    ? _igAll.filter(i => i.name.toLowerCase().includes(q) ||
                          (i.source_module || '').toLowerCase().includes(q) ||
                          (i.target_module || '').toLowerCase().includes(q))
    : _igAll;
  if (_igStatusFilter === 'pass') rows = rows.filter(i => i.status === 'pass');
  else if (_igStatusFilter === 'fail') rows = rows.filter(i => i.status === 'fail');
  else if (_igStatusFilter === 'unverified') rows = rows.filter(i => i.status === 'unverified');

  const countEl = document.getElementById('ig-count');
  if (countEl) countEl.textContent = `${rows.length} of ${_igAll.length} integrations`;

  const tbody = document.getElementById('ig-tbody');
  if (!tbody) return;
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="6" style="padding:10px;color:var(--ib-text-2)">${window._igSource === 'none' ? 'No integrations are recorded for this project yet.' : 'No integrations match.'}</td></tr>`;
    return;
  }
  const real = window._igSource === 'project';
  // A real row says where its status came from; a demo row never claims evidence.
  const evidence = (i) => {
    if (!real) return '—';
    const when = i.last_checked_at ? fmtDateTime(i.last_checked_at) : '';
    const tests = (i.linked_tests || []).map(t => _esc(t.test_key || t.name)).join(', ');
    const parts = [];
    if (i.evidence_kind) parts.push(`${_esc(i.evidence_kind)}${when ? ' · ' + _esc(when) : ''}`);
    parts.push(tests ? `Tests: ${tests}` : 'No automated test linked');
    return `<span style="font-size:12px;color:var(--ib-text-2)">${parts.join('<br>')}</span>`;
  };
  tbody.innerHTML = rows.map(i => {
    const statusBadge = i.status === 'fail'
      ? `<span class="badge" style="background:#fee2e2;color:#991b1b;font-weight:600">&#10007; ${real ? 'Failed' : 'Fail'}</span>`
      : i.status === 'unverified'
        ? '<span class="badge" style="background:#fef3c7;color:#92400e;font-weight:600">Not verified</span>'
        : `<span class="badge" style="background:#dcfce7;color:#166534;font-weight:600">&#10003; ${real ? 'Verified' : 'Connected'}</span>`;

    if (i.status !== 'fail') {
      return `<tr>
        <td>${_esc(i.name)}</td>
        <td>${_esc(i.source_module || '—')}</td>
        <td>${_esc(i.target_module || '—')}</td>
        <td style="text-transform:capitalize">${_esc(i.direction || '')}</td>
        <td>${statusBadge}</td>
        <td>${evidence(i)}</td>
      </tr>`;
    }

    const actionCell = i.defect
      ? `<span class="badge" style="background:#f3f4f6;color:#374151;font-weight:600" title="Filed ${fmtDateTime(i.defect.created_at)}">${_esc(i.defect.defect_id)} filed</span>`
      : `<button class="btn-outline" style="font-size:12px;padding:4px 10px" onclick="event.stopPropagation(); igCreateDefect(${jsArg(i.id)}, this)">🪲 Create Defect</button>`;

    const isOpen = _igOpenDetail === i.id;
    const rows2 = [`<tr style="cursor:pointer" onclick="igToggleDetail(${jsArg(i.id)})">
      <td>${_esc(i.name)}</td>
      <td>${_esc(i.source_module || '—')}</td>
      <td>${_esc(i.target_module || '—')}</td>
      <td style="text-transform:capitalize">${_esc(i.direction || '')}</td>
      <td>${statusBadge}</td>
      <td>${actionCell}</td>
    </tr>`];
    if (isOpen) {
      rows2.push(`<tr>
        <td colspan="6" style="background:#fef2f2;padding:10px 14px">
          <div style="display:flex;justify-content:flex-end">
            <span class="file-remove" onclick="event.stopPropagation(); igToggleDetail(${jsArg(i.id)})" title="Close" style="cursor:pointer">&#10005;</span>
          </div>
          <div style="font-size:12px"><strong>Reason:</strong> ${_esc(i.failure_reason || '')}</div>
          <div style="font-size:12px;margin-top:4px;color:#3a3842"><strong>Analysis:</strong> ${_esc(i.detailed_analysis || '')}</div>
          <div style="font-size:12px;margin-top:4px;color:#3a3842"><strong>Recommended action:</strong> ${_esc(i.recommended_action || '')}</div>
        </td>
      </tr>`);
    }
    return rows2.join('');
  }).join('');
}

// Command Center header/status/cards. Phase 7: the project's real test-case
// count grew from 19 to 1,000+ (see scripts/link_kb_testcases_to_project.py),
// so this no longer fetches every row just to compute six numbers — it asks
// the test-cases endpoint for `limit=0` and reads the `total`/`aggregate`
// fields the backend already computes over the full set before slicing
// (app.py's copilot_list_test_cases). Full browsing lives on the dedicated
// Test Management page now, not here.
async function _pdRenderCommandCenter(project) {
  const pres = (project && project.presentation) || {};
  const headerEl = document.getElementById('pd-cc-header');

  let total = 0, automated = 0, passed = 0, failed = 0, blocked = 0, notRun = 0;
  const tcRes = await _apiFetch(`/api/copilot/projects/${project.id}/test-cases?limit=0`).catch(() => null);
  try {
    if (tcRes && tcRes.ok) {
      const data = await tcRes.json();
      total = data.total || 0;
      const agg = data.aggregate || {};
      automated = agg.automated || 0;
      passed = agg.passed || 0;
      failed = agg.failed || 0;
      blocked = agg.blocked || 0;
      notRun = agg.not_run || 0;
    }
  } catch (e) { /* stat tiles just show zeros — the page still renders */ }
  const executed = total - notRun;
  const openAttention = window._pdAttentionCount || 0;
  const passRate = executed ? Math.round((passed / executed) * 100) : 0;
  // Distinct wording from the "Attention Required" tile/queue below — that
  // one is a fixed evidence-gap count (stale evidence, disagreements,
  // never-executed tests); this pill is the pass/fail readiness state.
  // Both saying "Attention Required" made them read as one duplicated tile.
  // A project with no test cases at all has total/failed/blocked/notRun all
  // zero, which fell through every branch to "Ready" — an empty project was
  // reporting itself release-ready. Same shape of bug as Release Assurance's
  // "Complete": absence of evidence rendering as evidence of success.
  const readiness = total === 0 ? 'No tests yet'
    : (failed > 0 || blocked > 0 ? 'Failures Present'
      : (notRun > 0 ? 'In Progress' : 'Ready'));
  if (typeof productShellSetEnvironment === 'function') productShellSetEnvironment(pres.environment, project.id);

  headerEl.innerHTML = `
    <div style="display:flex;flex-wrap:wrap;gap:24px;font-size:13px">
      <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Client</div><div style="font-weight:600">${escapeHtml(project.client_name || '—')}</div></div>
      <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Project</div><div style="font-weight:600">${escapeHtml(project.name || '—')}</div></div>
      <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Application</div><div style="font-weight:600">${escapeHtml(pres.application || 'Oracle Fusion Cloud')}</div></div>
      <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Release</div><div style="font-weight:600">${escapeHtml(pres.release || '—')}</div></div>
      <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Test Cycle</div><div style="font-weight:600">${escapeHtml(pres.test_cycle || '—')}</div></div>
      <div><div style="color:var(--ib-text-2);font-size:11px;text-transform:uppercase">Environment</div><div style="font-weight:600">${escapeHtml(pres.environment || 'UAT')}</div></div>
    </div>`;

  const automationCoveragePct = total ? Math.round((automated / total) * 100) : 0;

  _pdRenderHealthDashboard(project.id, {
    automationCoveragePct, openAttention, release: pres.release || '',
    total, automated, passed, failed, blocked, notRun, passRate, readiness,
  });
}

// ── Project Health Dashboard ─────────────────────────────────────────────
// Reuses the exact endpoints already used elsewhere on this page/app
// (GET .../automation-suites, .../integration-status, .../environments) -
// no new backend routes, no invented numbers. Any tile with genuinely no
// data yet renders an honest empty state rather than a placeholder chart
// with fake values, same discipline used throughout this app.
// Chart + card builders. Pure SVG/HTML — no external chart library (none
// exists anywhere in this app, deliberately). Colors come from the
// --hd-* palette scoped on .pd-health-dashboard in style.css so the same
// markup renders correctly under both the InfoBeans and Opkey brand tokens.
function _pdFmtDate(epoch) {
  return fmtDate(epoch) || '—';
}

// Ring donut with a light track behind the data arcs and a two-line
// headline (value + caption) in the center — the chart shape every
// enterprise QA dashboard (Opkey, Tricentis, Datadog) leads with.
function _buildDonutSvg(segments, opts) {
  opts = opts || {};
  const size = opts.size || 148;
  const stroke = opts.stroke || 18;
  const r = (size - stroke) / 2;
  const cx = size / 2, cy = size / 2;
  const circumference = 2 * Math.PI * r;
  const total = segments.reduce((sum, s) => sum + (s.value || 0), 0);
  const track = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--hd-track)" stroke-width="${stroke}"/>`;
  let arcs = '';
  if (total) {
    const visible = segments.filter(s => s.value > 0);
    const gap = visible.length > 1 ? 2.5 : 0;
    let offset = 0;
    arcs = visible.map(s => {
      const len = (s.value / total) * circumference;
      const dash = Math.max(len - gap, 0.5);
      const el = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${s.color}" stroke-width="${stroke}" stroke-dasharray="${dash.toFixed(2)} ${(circumference - dash).toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 ${cx} ${cy})"><title>${escapeHtml(s.label)}: ${s.value}</title></circle>`;
      offset += len;
      return el;
    }).join('');
  }
  const center = opts.center
    ? `<text x="${cx}" y="${cy - 4}" text-anchor="middle" class="pd-donut-center-value">${escapeHtml(String(opts.center.value))}</text>
       <text x="${cx}" y="${cy + 14}" text-anchor="middle" class="pd-donut-center-caption">${escapeHtml(opts.center.caption || '')}</text>`
    : '';
  // Text alternative (WCAG 1.1.1): role="img" needs a name. Summarise the same
  // numbers the visible legend shows, so a screen-reader user gets the chart's data.
  const parts = segments.filter(s => s && s.label).map(s => `${s.label} ${s.value || 0}`);
  const head = opts.center ? `${opts.center.value} ${opts.center.caption || ''}`.trim() : '';
  const alt = [opts.title, head, parts.join(', ')].filter(Boolean).join('. ') || 'Chart: no data recorded yet';
  return `<svg class="pd-donut-svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="${escapeHtml(alt)}">${track}${arcs}${center}</svg>`;
}

function _pdKpiCard(o) {
  const bar = o.pct != null
    ? `<div class="pd-kpi-bar"><div class="pd-kpi-bar-fill" style="width:${Math.max(0, Math.min(100, o.pct))}%"></div></div>`
    : '';
  // o.onClick is always a hardcoded JS call this file constructs, never
  // user-supplied data — inserted raw (escapeHtml would mangle the quotes
  // an onclick="..." attribute needs).
  const clickable = o.onClick ? ` pd-clickable" onclick="${o.onClick}" role="button" tabindex="0"` : '"';
  return `
    <div class="pd-kpi pd-kpi-${o.tone}${clickable}>
      <div class="pd-kpi-top">
        <div class="pd-kpi-label">${escapeHtml(o.label)}</div>
        <div class="pd-kpi-icon">${o.icon}</div>
      </div>
      <div class="pd-kpi-value">${escapeHtml(String(o.value))}</div>
      <div class="pd-kpi-sub" title="${escapeHtml(o.sub || '')}">${escapeHtml(o.sub || '')}</div>
      ${bar}
    </div>`;
}

function _pdDonutCard(o) {
  const total = o.segments.reduce((sum, s) => sum + (s.value || 0), 0);
  const legend = o.segments.map(s => {
    const pct = total ? Math.round((s.value / total) * 100) : 0;
    return `
      <div class="pd-legend-row">
        <span class="pd-legend-dot" style="background:${s.color}"></span>
        <span class="pd-legend-label">${escapeHtml(s.label)}</span>
        <span class="pd-legend-value">${s.value}</span>
        <span class="pd-legend-pct">${pct}%</span>
      </div>`;
  }).join('');
  const body = total
    ? `<div class="pd-dc-body">
         ${_buildDonutSvg(o.segments, { center: o.center, title: o.title })}
         <div class="pd-legend">${legend}</div>
       </div>`
    : `<div class="pd-dc-empty">${escapeHtml(o.empty || 'No data recorded yet.')}</div>`;
  // o.onClick is always a hardcoded JS call this file constructs, never
  // user-supplied data — inserted raw into the attribute.
  const clickable = o.onClick ? ` pd-clickable" onclick="${o.onClick}" role="button" tabindex="0"` : '"';
  return `
    <div class="pd-dc${clickable}>
      <div class="pd-dc-head">
        <div class="pd-dc-title">${escapeHtml(o.title)}</div>
        ${o.subtitle ? `<div class="pd-dc-subtitle">${escapeHtml(o.subtitle)}</div>` : ''}
      </div>
      ${body}
    </div>`;
}

// A suite row's click destination — Automation Operations' own inspector
// drawer for that exact suite, not just the generic suite list. Reuses
// automationInit()/_automationSuitesById as-is (no parallel suite-lookup
// built here): automationInit() awaits the real data fetch before this
// function's continuation runs, so the id lookup below only ever races a
// project that genuinely has no such suite, never a slow load.
async function _pdSuiteRowOpen(suiteId) {
  navigateTo('automation');
  await automationInit();
  const suite = _automationSuitesById[suiteId];
  if (suite && typeof automationInspectorOpen === 'function') automationInspectorOpen(suite);
}

// Per-suite performance table. Status is derived only from real fields
// (execution_evidence / last_result) — a suite that has never run says so.
function _pdSuiteTable(suites) {
  const executed = suites.filter(s => s.last_result);
  const head = `
    <div class="pd-dc-head pd-suite-head">
      <div>
        <div class="pd-dc-title">Automation Suites</div>
        <div class="pd-dc-subtitle">${suites.length} suite${suites.length === 1 ? '' : 's'} configured · ${executed.length} with a recorded run</div>
      </div>
      <button class="btn-outline pd-suite-link" onclick="pdGotoAutomation()">Open release coverage and comparison &rarr;</button>
    </div>`;
  if (!suites.length) {
    return `<div class="pd-dc pd-suite-card">${head}<div class="pd-dc-empty">No automation suites configured for this project yet.</div></div>`;
  }
  const rows = suites
    .slice()
    .sort((a, b) => (b.last_run || 0) - (a.last_run || 0))
    .map(s => {
      const r = s.last_result;
      const n = r ? (r.passed || 0) + (r.failed || 0) + (r.blocked || 0) : 0;
      const pct = n ? Math.round(((r.passed || 0) / n) * 100) : null;
      const seg = (v, cls) => n && v ? `<span class="pd-stack-seg ${cls}" style="width:${(v / n) * 100}%"></span>` : '';
      const bar = r
        ? `<div class="pd-stack">${seg(r.passed, 'pass')}${seg(r.failed, 'fail')}${seg(r.blocked, 'blocked')}</div>`
        : `<div class="pd-stack pd-stack-empty"></div>`;
      let pill;
      if (!r) pill = '<span class="pd-pill pd-pill-neutral">Not run</span>';
      else if (r.failed > 0) pill = `<span class="pd-pill pd-pill-fail">${r.failed} failed</span>`;
      else if (r.blocked > 0) pill = `<span class="pd-pill pd-pill-blocked">${r.blocked} blocked</span>`;
      else pill = '<span class="pd-pill pd-pill-pass">Pass</span>';
      return `
        <tr class="pd-suite-row" onclick="_pdSuiteRowOpen(${s.id})" role="button" tabindex="0">
          <td><div class="pd-suite-name">${escapeHtml(s.name)}</div></td>
          <td class="pd-td-muted">${escapeHtml(s.scope_label || '—')}</td>
          <td class="pd-td-num">${s.test_count != null ? s.test_count : '—'}</td>
          <td class="pd-td-muted">${_pdFmtDate(s.last_run)}</td>
          <td>${bar}</td>
          <td class="pd-td-num"><strong>${pct != null ? pct + '%' : '—'}</strong></td>
          <td>${pill}</td>
        </tr>`;
    }).join('');
  return `
    <div class="pd-dc pd-suite-card">
      ${head}
      <div class="pd-suite-table-wrap">
        <table class="data-table pd-suite-table">
          <thead><tr>
            <th>Suite</th><th>Scope</th><th class="pd-td-num">Tests</th><th>Last Run</th><th style="min-width:160px">Last Result</th><th class="pd-td-num">Pass %</th><th>Status</th>
          </tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>`;
}

async function _pdRenderHealthDashboard(projectId, ctx) {
  const statsEl = document.getElementById('pd-health-stats');
  const chartsEl = document.getElementById('pd-health-charts');
  const suitesEl = document.getElementById('pd-health-suites');
  const chipsEl = document.getElementById('pd-health-chips');
  if (!statsEl || !chartsEl || !suitesEl || !projectId) return;

  statsEl.innerHTML = '<div class="pd-dc-empty" style="grid-column:1/-1">Loading…</div>';
  chartsEl.innerHTML = '';
  suitesEl.innerHTML = '';
  if (chipsEl) chipsEl.innerHTML = '';

  const [suitesRes, integrationRes] = await Promise.all([
    _apiFetch(`/api/copilot/projects/${projectId}/automation-suites`).catch(() => null),
    _apiFetch(`/api/copilot/projects/${projectId}/integration-status`).catch(() => null),
  ]);
  const suites = (suitesRes && suitesRes.ok) ? await suitesRes.json().catch(() => []) : [];
  const integration = (integrationRes && integrationRes.ok) ? await integrationRes.json().catch(() => null) : null;

  const runSuites = suites.filter(s => s.last_run);
  const lastSuite = runSuites.length ? runSuites.reduce((a, b) => (a.last_run > b.last_run ? a : b)) : null;
  const lr = lastSuite && lastSuite.last_result ? lastSuite.last_result : null;
  const lrTotal = lr ? (lr.passed || 0) + (lr.failed || 0) + (lr.blocked || 0) : 0;
  const lrPct = lrTotal ? Math.round(((lr.passed || 0) / lrTotal) * 100) : null;

  const total = ctx.total || 0;
  const executed = total - (ctx.notRun || 0);
  const intPct = integration && integration.total ? Math.round((integration.passing / integration.total) * 100) : null;

  if (chipsEl) {
    // Release Readiness used to be its own tile in a hero band shown above
    // every tab; that band was dropped as pure duplication once this
    // dashboard existed (Pass Rate/Coverage/Execution/Failed all render
    // below already) — the one thing it said that isn't repeated anywhere
    // else on this page is the verdict itself, so it moves here as a chip.
    const READINESS_TONE = { 'Failures Present': 'pd-chip-fail', 'In Progress': 'pd-chip-blocked', 'Ready': 'pd-chip-pass', 'No tests yet': 'pd-chip-neutral' };
    const chips = [];
    if (ctx.readiness) chips.push(`<span class="pd-chip ${READINESS_TONE[ctx.readiness] || ''}">${escapeHtml(ctx.readiness)}${ctx.openAttention > 0 ? ` · ${ctx.openAttention} to review` : ''}</span>`);
    if (ctx.release) chips.push(`<span class="pd-chip"><span class="pd-chip-k">Release</span>${escapeHtml(ctx.release)}</span>`);
    if (lastSuite) chips.push(`<span class="pd-chip"><span class="pd-chip-k">Last run</span>${_pdFmtDate(lastSuite.last_run)}</span>`);
    chipsEl.innerHTML = chips.join('');
  }

  const I = {
    pass: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg>',
    bolt: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>',
    link: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 007.54.54l3-3a5 5 0 00-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 00-7.54-.54l-3 3a5 5 0 007.07 7.07l1.71-1.71"/></svg>',
    clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
    alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
  };

  // Every card below routes to the real page/tab that actually backs its
  // number — Automation Operations for anything suite/run-based (same
  // destination the suite table's own "Open Automation Operations" link
  // already uses), the in-page Test Management/Integrations tabs (switched
  // via pdShowTab, no navigateTo — they live on this same Project Overview
  // page) for per-test-case and per-touchpoint detail, and the Overview tab
  // for the attention queue backing the Attention Items count.
  const GOTO_AUTOMATION = `pdGotoAutomation()`;
  const GOTO_TESTMGMT = `pdShowTab('testmgmt')`;
  const GOTO_INTEGRATIONS = `pdShowTab('integrations')`;
  const GOTO_OVERVIEW = `pdShowTab('overview')`;

  statsEl.innerHTML = [
    _pdKpiCard({ tone: 'green', icon: I.pass, label: 'Latest Pass Rate',
      value: total ? `${ctx.passRate}%` : '—', pct: total ? ctx.passRate : null,
      sub: total ? `${ctx.passed} of ${executed} tests passing on their latest result` : 'No test cases in this project yet',
      onClick: GOTO_AUTOMATION }),
    _pdKpiCard({ tone: 'violet', icon: I.link, label: 'Integration Health',
      value: integration ? `${integration.passing}/${integration.total}` : '—', pct: intPct,
      sub: integration ? (integration.failing
          ? `${integration.failing} failing — see Integrations tab`
          : `All ${integration.total} connected`) : 'No integration scan available',
      onClick: GOTO_INTEGRATIONS }),
    _pdKpiCard({ tone: lrPct == null ? 'brand' : (lr.failed > 0 ? 'red' : (lr.blocked > 0 ? 'amber' : 'green')), icon: I.clock, label: 'Last Automation Run',
      value: lastSuite ? _pdFmtDate(lastSuite.last_run) : '—', pct: lrPct,
      sub: lastSuite ? `${lastSuite.name}${lrPct != null ? ` · ${lrPct}% passed` : ''}` : 'No suite has been run yet',
      onClick: GOTO_AUTOMATION }),
    _pdKpiCard({ tone: ctx.openAttention > 0 ? 'amber' : 'green', icon: I.alert, label: 'Attention Items',
      value: ctx.openAttention || 0,
      sub: ctx.openAttention > 0
        ? `Failing or regressed tests${window._pdAttentionTotal > ctx.openAttention ? ` · ${window._pdAttentionTotal} open items in the Attention Queue` : ''}`
        : (window._pdAttentionTotal > 0 ? `No failing tests · ${window._pdAttentionTotal} open items in the Attention Queue` : 'No open evidence gaps'),
      onClick: GOTO_OVERVIEW }),
    _pdKpiCard({ tone: 'blue', icon: I.bolt, label: 'Automation Coverage',
      value: total ? `${ctx.automationCoveragePct}%` : '—', pct: total ? ctx.automationCoveragePct : null,
      sub: total ? `${ctx.automated} of ${total} test cases automated (${total - ctx.automated} manual)` : 'No test cases yet',
      onClick: GOTO_TESTMGMT }),
  ].join('');

  // Two charts only — the KPI row above already carries Automation Coverage
  // and the Last Automation Run's own pass percentage as numbers, so a donut
  // repeating either one was pure duplication. The remaining two cover
  // distinct ground: the full test-case population (incl. untested work) and
  // Oracle Fusion touchpoint health. Both centers use the SAME denominator
  // (total) as their own legend percentages — the previous "Execution
  // Status" donut centered on "% of executed" while its legend rows showed
  // "% of total", so a project with untested work showed a 100% center next
  // to a visible "Not Run" slice, reading as contradictory.
  const execPct = total ? Math.round(((ctx.passed || 0) / total) * 100) : 0;
  chartsEl.innerHTML = [
    _pdDonutCard({
      title: 'Execution Status', subtitle: `All ${total} test cases in this project`,
      segments: total ? [
        { label: 'Passed',  value: ctx.passed || 0,  color: 'var(--hd-green)' },
        { label: 'Failed',  value: ctx.failed || 0,  color: 'var(--hd-red)' },
        { label: 'Blocked', value: ctx.blocked || 0, color: 'var(--hd-amber)' },
        { label: 'Not Run', value: ctx.notRun || 0,  color: 'var(--hd-neutral)' },
      ] : [],
      center: { value: `${execPct}%`, caption: 'of all tests' },
      empty: 'No test cases in this project yet.',
      onClick: GOTO_TESTMGMT,
    }),
    _pdDonutCard({
      title: 'Integration Health', subtitle: integration ? `${integration.total} Oracle Fusion touchpoints` : 'Oracle Fusion integration touchpoints',
      segments: integration ? [
        { label: 'Pass', value: integration.passing || 0, color: 'var(--hd-violet)' },
        { label: 'Fail', value: integration.failing || 0, color: 'var(--hd-red)' },
      ] : [],
      center: { value: intPct != null ? `${intPct}%` : '—', caption: 'connected' },
      empty: 'No integration scan available.',
      onClick: GOTO_INTEGRATIONS,
    }),
  ].join('');

  suitesEl.innerHTML = _pdSuiteTable(suites);
}

// ── Test Repository (Phase 5) ────────────────────────────────────────────────
// Shared row renderer — used only by Test Management now (Phase 7 retired
// the Command Center's old Test Repository tab, which used to be this
// function's sole caller with an implicit 'pd-repo-tbody' target). The
// Record Result column (Pass/Fail/Blocked/Run) is what the old, now-removed
// "Test Cases" mini-list used to be the only place offering — carried
// forward here rather than dropped, since it's real, used functionality
// (pdRecordExecution / execRunAutomation), not something Phase 7 retires.
function _pdRenderRepoTable(rows, tbodyId) {
  const tbody = document.getElementById(tbodyId);
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="7" style="padding:10px;color:var(--ib-text-2)">No test cases match these filters.</td></tr>';
    return;
  }
  const resultLabel = { pass: 'Passed', fail: 'Failed', blocked: 'Blocked', not_run: 'Not Run' };
  const resultPill = { pass: 'pd-pill-pass', fail: 'pd-pill-fail', blocked: 'pd-pill-blocked', not_run: 'pd-pill-neutral' };
  const autoPill = r => r.automation_status === 'Automated' ? 'pd-pill-pass' : 'pd-pill-neutral';
  tbody.innerHTML = rows.map(r => {
    return `
    <tr>
      <td style="cursor:pointer" onclick="tcModalOpenForEntity(${jsArg(r.tc_entity_id)})">${escapeHtml(r.tc_id || r.tc_entity_id)}</td>
      <td style="cursor:pointer" onclick="tcModalOpenForEntity(${jsArg(r.tc_entity_id)})">${escapeHtml(r.name)}</td>
      <td>${escapeHtml(r.module || '—')}</td>
      <td>${escapeHtml(r.test_type || '—')}</td>
      <td><span class="pd-pill ${autoPill(r)}">${escapeHtml(r.automation_status)}</span></td>
      <td><span class="pd-pill ${resultPill[r.latest_result] || 'pd-pill-neutral'}">${escapeHtml(resultLabel[r.latest_result] || 'Not Run')}</span></td>
      <td>${fmtDate(r.last_executed) || '—'}</td>
    </tr>`;
  }).join('');
}

// ── Test Management (Phase 7) ────────────────────────────────────────────────
// Dedicated page, promoted out of the Command Center's old Test Repository
// tab now that the project holds 1,000+ real test cases instead of 19. One
// bulk fetch (the full set is a few hundred KB of JSON — cheap), then
// filter + paginate entirely client-side, same architecture as the old tab
// just with page controls added so the DOM never renders more than 50 rows
// at once. Row click reuses tcModalOpenForEntity() unchanged.
window._tmData = [];
window._tmPage = 1;
const TM_PAGE_SIZE = 50;

async function tmLoad() {
  const projectId = window._pdCurrentProjectId;
  const tbody = document.getElementById('tm-tbody');
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/test-cases?limit=5000`);
    if (!res.ok) throw new Error(`Failed to load test cases (${res.status})`);
    const data = await res.json();
    window._tmData = data.test_cases || [];
    _tmPopulateFilters();
    window._tmPage = 1;
    _tmRender();
  } catch (e) {
    tbody.innerHTML = `<tr><td colspan="7">${QavaUI.errorState(e, { title: 'Could not load test cases', retry: () => tmLoad() })}</td></tr>`;
  }
}

function _tmPopulateFilters() {
  const moduleSel = document.getElementById('tm-filter-module');
  const typeSel = document.getElementById('tm-filter-type');
  if (moduleSel.dataset.filled) return;
  moduleSel.dataset.filled = '1';
  typeSel.dataset.filled = '1';
  const modules = [...new Set(window._tmData.map(r => r.module).filter(Boolean))].sort();
  const types = [...new Set(window._tmData.map(r => r.test_type).filter(Boolean))].sort();
  modules.forEach(m => { const o = document.createElement('option'); o.value = m; o.textContent = m; moduleSel.appendChild(o); });
  types.forEach(t => { const o = document.createElement('option'); o.value = t; o.textContent = t; typeSel.appendChild(o); });
}

function tmClearFilters() {
  document.getElementById('tm-search').value = '';
  ['tm-filter-module', 'tm-filter-type', 'tm-filter-automation', 'tm-filter-result'].forEach(id => document.getElementById(id).value = '');
  tmApplyFilters();
}

function tmApplyFilters() {
  window._tmPage = 1;
  _tmRender();
}

function _tmFiltered() {
  const q = document.getElementById('tm-search').value.trim().toLowerCase();
  const module = document.getElementById('tm-filter-module').value;
  const type = document.getElementById('tm-filter-type').value;
  const autoStatus = document.getElementById('tm-filter-automation').value;
  const result = document.getElementById('tm-filter-result').value;
  return window._tmData.filter(r =>
    (!q || r.name.toLowerCase().includes(q) || (r.tc_id || '').toLowerCase().includes(q)) &&
    (!module || r.module === module) &&
    (!type || r.test_type === type) &&
    (!autoStatus || r.automation_status === autoStatus) &&
    (!result || r.latest_result === result)
  );
}

function tmGoPage(delta) {
  window._tmPage = Math.max(1, window._tmPage + delta);
  _tmRender();
}

function _tmRender() {
  const filtered = _tmFiltered();
  const totalPages = Math.max(1, Math.ceil(filtered.length / TM_PAGE_SIZE));
  window._tmPage = Math.min(window._tmPage, totalPages);
  const start = (window._tmPage - 1) * TM_PAGE_SIZE;
  const pageRows = filtered.slice(start, start + TM_PAGE_SIZE);

  document.getElementById('tm-count').textContent = `${filtered.length} of ${window._tmData.length} test cases`;
  document.getElementById('tm-page-label').textContent = filtered.length
    ? `Showing ${start + 1}–${Math.min(start + TM_PAGE_SIZE, filtered.length)} of ${filtered.length} (page ${window._tmPage} of ${totalPages})`
    : 'No results';
  document.getElementById('tm-prev').disabled = window._tmPage <= 1;
  document.getElementById('tm-next').disabled = window._tmPage >= totalPages;
  _pdRenderRepoTable(pageRows, 'tm-tbody');
}

// window._pdExecByTc: {"jobId:tcId": mostRecentExecutionRecord} — populated
// by _pdLoadExecutions. Kept for other callers that may reference it.
window._pdExecByTc = {};

window._pdAttentionCount = 0;

// tc_id -> test-case row, for resolving attention-queue entities to something
// a human can read. The attention queue's own `name` field comes back as ""
// for every item in this deployment, so without this join the list rendered
// raw entity ids ("e4367255-33d5-4036-b237-6f2c4f2f72da:e4367255-001") — 30
// rows of UUID, which is what made this panel unreadable. The queue's
// entity_id ends in the tc_id, so the suffix after the last ":" joins
// cleanly against /test-cases (verified: 115 of 115 items resolve).
window._pdTcLookup = { projectId: null, promise: null };
function _pdTcLookup_get(projectId) {
  if (window._pdTcLookup.projectId !== projectId) {
    window._pdTcLookup = {
      projectId,
      promise: (async () => {
        const map = {};
        try {
          const res = await _apiFetch(`/api/copilot/projects/${projectId}/test-cases?limit=2000`);
          if (res.ok) {
            const d = await res.json();
            for (const r of (d.items || d.test_cases || [])) {
              if (r.tc_id && !map[r.tc_id]) map[r.tc_id] = r;
              if (r.tc_entity_id && !map[r.tc_entity_id]) map[r.tc_entity_id] = r;
            }
          }
        } catch (e) { /* label falls back to the id — never blocks the panel */ }
        return map;
      })(),
    };
  }
  return window._pdTcLookup.promise;
}

// Severity order for the grouped attention panel. Anything not listed sorts
// last, so a new status from the backend still renders rather than vanishing.
const _PD_ATTENTION_GROUPS = [
  ['ENVIRONMENT_BLOCKED',      'Environment blocked'],
  ['SUITE_EXECUTION_FAILURE',  'Automation suite failing'],
  ['FAILED_EVIDENCE',          'Failed — every run failed'],
  ['REGRESSED_EVIDENCE',       'Regressed — passed before, failing now'],
  ['UNKNOWN_REQUIRES_REVIEW',  'Manual and automated results disagree'],
  ['STALE_EVIDENCE',           'Evidence is stale'],
  ['DESIGNED_NOT_EXECUTED',    'Designed, never executed'],
  ['NO_DESIGNED_COVERAGE',     'No designed coverage'],
];
window._pdAttentionExpanded = {};
function pdAttentionToggleGroup(status) {
  window._pdAttentionExpanded[status] = !window._pdAttentionExpanded[status];
  if (window._pdAttentionRender) window._pdAttentionRender();
}

async function _pdLoadAttentionQueue(projectId) {
  const el = document.getElementById('pd-attention-list');
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/attention-queue`);
    if (!res.ok) throw new Error(`Failed to load attention queue (${res.status})`);
    const data = await res.json();
    const items = data.items || [];
    // The Release Readiness headline count is meant to read as "how urgent
    // is this," not "how long is the full evidence backlog" — a test case
    // that's simply not automated yet (DESIGNED_NOT_EXECUTED/NO_DESIGNED_
    // COVERAGE/etc.) is a coverage-roadmap item, already visible via
    // Automation Coverage/Manual counts, not a live problem the way a
    // failing or regressed test is. Only genuinely-failing signals count
    // toward the headline; the full list below still shows everything.
    const URGENT_STATUSES = new Set(['UNKNOWN_REQUIRES_REVIEW', 'FAILED_EVIDENCE', 'REGRESSED_EVIDENCE']);
    window._pdAttentionCount = items.filter(i => URGENT_STATUSES.has(i.status)).length;
    window._pdAttentionTotal = items.length;
    if (!items.length) {
      el.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px;padding:8px">Nothing needs attention right now.</div>';
      return;
    }
    const pillClass = {
      ENVIRONMENT_BLOCKED: 'pd-pill-fail', SUITE_EXECUTION_FAILURE: 'pd-pill-fail',
      UNKNOWN_REQUIRES_REVIEW: 'pd-pill-fail', FAILED_EVIDENCE: 'pd-pill-fail', REGRESSED_EVIDENCE: 'pd-pill-fail',
      STALE_EVIDENCE: 'pd-pill-blocked', DESIGNED_NOT_EXECUTED: 'pd-pill-blocked', NO_DESIGNED_COVERAGE: 'pd-pill-neutral',
    };
    const badgeLabelOverride = { ENVIRONMENT_BLOCKED: 'Environment', SUITE_EXECUTION_FAILURE: 'Automation suite' };
    // Every row shows the reason the evidence engine itself recorded
    // (i.reason) — e.g. "Manual/automated results disagree" — and nothing
    // inferred on top of it. (A hash-based "root cause" sentence used to be
    // generated here for UNKNOWN_REQUIRES_REVIEW rows; it was invented.)
    const tcMap = await _pdTcLookup_get(projectId);

    // What actually happened to each failing test: the latest failed execution (cycle, date, the runner's own
    // classification and message) and, for a regression, the last time it passed. Read from the project's
    // execution records, never inferred.
    const lastFail = {}, lastPass = {};
    try {
      const er = await _apiFetch(`/api/copilot/projects/${projectId}/executions?limit=5000`);
      if (er.ok) for (const r of ((await er.json()).records || [])) {
        const t = r.executed_at || 0;
        if (r.result === 'fail' && (!lastFail[r.tc_id] || t > lastFail[r.tc_id].executed_at)) lastFail[r.tc_id] = r;
        if (r.result === 'pass' && (!lastPass[r.tc_id] || t > lastPass[r.tc_id].executed_at)) lastPass[r.tc_id] = r;
      }
    } catch (e) { /* rows keep the engine's own reason */ }
    const cycleOf = (r) => { try { return (JSON.parse(r.run_data_context || '{}').cycle) || ''; } catch (e) { return ''; } };
    const shortCause = (f, info) => {
      const n = String(f.notes || '').replace(/\s+/g, ' ').trim();
      let m = n.match(/^(.*?),? so step (\d+) \((.*?)\)/i);
      if (m) return `${m[1].replace(/ in the (\w+) environment$/i, ' in $1').replace(/\.$/, '')} (step ${m[2]})`;
      m = n.match(/^At step (\d+) \((.*?)\) the result differs/i);
      if (m) return `Step ${m[1]} result differs from expected: ${m[2]}`;
      m = n.match(/^At step (\d+) \((.*?)\)/i);
      if (m) return `Step ${m[1]}: ${m[2]}`;
      const first = n.split(/(?<=\.)\s/)[0] || info.category;
      return first.length > 110 ? first.slice(0, 107) + '…' : first;
    };
    const detailFor = (i) => {
      const f = lastFail[i._tcId]; if (!f) return null;
      const info = _failureInfoFromRecord(f);
      const p = lastPass[i._tcId];
      return { pill: info.category, color: info.categoryColor, bg: info.categoryBg, cause: shortCause(f, info),
        failed: fmtDate(f.executed_at), passed: p && i.status === 'REGRESSED_EVIDENCE' ? fmtDate(p.executed_at) : '' };
    };

    // Resolve each item to a readable label once, up front.
    // Requirement rows carry a graph id, not a business id: look the
    // requirement id and module up so the row reads FIN-FA-003, not a uuid.
    let reqMap = {};
    if (items.some(i => i.entity_type === 'requirement')) {
      try {
        const rr = await _apiFetch(`/api/knowledge-graph/entities?entity_type=requirement&project_id=${encodeURIComponent(projectId)}&limit=500`);
        if (rr.ok) for (const e of await rr.json()) reqMap[e.id] = e.props || {};
      } catch (e) { /* rows fall back to the requirement text */ }
    }
    for (const i of items) {
      if (i.entity_type === 'requirement') {
        const rp = reqMap[i.entity_id] || {};
        i._tcId = rp.requirement_id || '';
        i._label = i.name || rp.requirement_id || i.entity_id;
        i._module = rp.module || '';
        continue;
      }
      const tcId = String(i.entity_id || '').split(':').pop();
      const tc = tcMap[tcId] || tcMap[i.entity_id];
      i._tcId = (tc && tc.tc_id) || (tcId.includes('-') && tcId.length > 20 ? '' : tcId);
      i._label = i.name || (tc && tc.name) || i._tcId || i.entity_id;
      i._module = tc && tc.module ? tc.module : '';
    }

    const PER_GROUP = 5;
    // Rendering is a named function so a group's "show all" toggle can re-run
    // it without re-fetching anything.
    window._pdAttentionRender = () => {
      const seen = new Set();
      const blocks = [];
      const ordered = _PD_ATTENTION_GROUPS.filter(([st]) => items.some(i => i.status === st));
      const extraStatuses = [...new Set(items.map(i => i.status))]
        .filter(st => !_PD_ATTENTION_GROUPS.some(([g]) => g === st))
        .map(st => [st, QavaUI.humanizeCode(st)]);

      for (const [status, groupLabel] of [...ordered, ...extraStatuses]) {
        const rows = items.filter(i => i.status === status);
        if (!rows.length) continue;
        rows.forEach(r => seen.add(r));
        const expanded = !!window._pdAttentionExpanded[status];
        const shown = expanded ? rows : rows.slice(0, PER_GROUP);
        const hidden = rows.length - shown.length;
        const badgeClass = pillClass[status] || 'pd-pill-neutral';

        const COLS = 'display:grid;grid-template-columns:minmax(0,2.3fr) 170px minmax(0,2.4fr) 100px;gap:16px;align-items:center;';
        const head = `<div style="${COLS}padding:6px 8px;font-size:11px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:var(--ib-text-2);border-bottom:1px solid var(--border)"><span>Test</span><span>Problem</span><span>Cause</span><span>Last failed</span></div>`;
        const rowHtml = head + shown.map(i => {
          const d = detailFor(i);
          const sub = [i._tcId, i._module].filter(Boolean).join(' · ');
          const badge = d ? `<span style="justify-self:start;font-size:11.5px;font-weight:600;padding:3px 10px;border-radius:999px;white-space:nowrap;background:${d.bg};color:${d.color}">${escapeHtml(d.pill)}</span>` : '<span></span>';
          const cause = d ? d.cause : (i.reason || '');
          return `
          <div style="${COLS}padding:12px 8px;border-bottom:1px solid var(--border)">
            <div style="min-width:0"><div style="font-size:13.5px;font-weight:600;color:var(--ib-text);line-height:1.35">${escapeHtml(i._label)}</div>
              <div style="font-size:11.5px;color:var(--ib-text-2);margin-top:2px">${escapeHtml(sub)}</div></div>
            ${badge}
            <div style="font-size:13px;color:var(--ib-text);line-height:1.4">${escapeHtml(cause)}</div>
            <div style="font-size:12.5px;color:var(--ib-text)">${d ? escapeHtml(d.failed) : '—'}${d && d.passed ? `<div style="font-size:11px;color:var(--ib-text-2)">passed ${escapeHtml(d.passed)}</div>` : ''}</div>
          </div>`;
        }).join('');

        const more = hidden > 0 || expanded
          ? `<div style="padding:6px 8px"><a href="javascript:void(0)" onclick="pdAttentionToggleGroup(${jsArg(status)})" style="font-size:11.5px;color:var(--ib-action);font-weight:700">${expanded ? 'Show fewer' : `Show all ${rows.length}`}</a></div>`
          : '';

        blocks.push(`
          <div style="margin-bottom:14px">
            <div style="display:flex;align-items:center;gap:8px;margin:0 0 6px">
              <span class="pd-pill ${badgeClass}" style="flex-shrink:0">${escapeHtml(badgeLabelOverride[status] || groupLabel)}</span>
              <span style="font-size:12px;color:var(--ib-text-2)">${rows.length} ${rows.every(r => r.entity_type === 'requirement') ? 'requirement' : 'test case'}${rows.length === 1 ? '' : 's'}</span>
            </div>
            ${rowHtml}${more}
          </div>`);
      }
      el.innerHTML = blocks.join('');
    };
    window._pdAttentionRender();
  } catch (e) {
    el.innerHTML = QavaUI.errorState(e, { title: 'Could not load the attention queue', retry: () => _pdLoadAttentionQueue(projectId) });
  }
}

async function pdRecordExecution(jobId, tcId, tcName, result) {
  if (!jobId || !tcId) { showToast('This test case is missing job/id metadata and cannot be recorded.', 'error'); return; }
  let notes = '';
  if (result === 'fail') {
    notes = await uiPrompt({ title: 'Record this failure', message: `Test case: ${tcName}`,
      inputLabel: 'What went wrong? (optional)', multiline: true, confirmLabel: 'Record failure' });
    if (notes === null) return; // cancelled: nothing is recorded
  }
  const projectId = window._pdCurrentProjectId;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/executions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_id: jobId, tc_id: tcId, tc_name: tcName, result, notes }),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(QavaUI.detailToText(data.detail) || `Failed to record execution (${res.status})`);
    }
    _pdLoadExecutions(projectId);
  } catch (e) {
    showToast(e.message, 'error');
  }
}

async function _pdLoadExecutions(projectId) {
  const el = document.getElementById('pd-executions-list');
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/executions`);
    if (!res.ok) throw new Error(`Failed to load executions (${res.status})`);
    const data = await res.json();
    const records = data.records || [];

    // Rebuild the (job_id:tc_id) -> most-recent-record map. Records arrive
    // newest-first, so the first one seen per key wins.
    window._pdExecByTc = {};
    for (const r of records) {
      const key = `${r.job_id}:${r.tc_id}`;
      if (!window._pdExecByTc[key]) window._pdExecByTc[key] = r;
    }

    if (!records.length) {
      el.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px;padding:8px">No executions recorded yet. Run an automation suite from Automation, or record a result on a test case in Test Management.</div>';
      return;
    }
    const pillClass = { pass: 'pd-pill-pass', fail: 'pd-pill-fail', blocked: 'pd-pill-blocked' };
    // Was 25. On a project with a full automated suite that is 25 consecutive
    // rows of "pass / Execution completed successfully", which buried the
    // Attention panel above it and roughly doubled the page. Anything that
    // did not pass is pulled to the front so a failure can never be pushed
    // off the end of the list by a run of green; the "View all" link beside
    // this heading already goes to the full, filterable Run History.
    const RECENT_LIMIT = 8;
    const notPassed = records.filter(r => r.result !== 'pass');
    const passed = records.filter(r => r.result === 'pass');
    const recent = [...notPassed, ...passed].slice(0, RECENT_LIMIT);
    el.innerHTML = recent.map(r => {
      const isAutomated = r.source === 'automated' && r.run_id;
      const sourceTag = `<span style="font-size:10px;text-transform:uppercase;color:var(--ib-text-2);margin-right:6px">${r.source === 'automated' ? 'Automated' : 'Manual'}</span>`;
      const nameLine = isAutomated
        ? `<a href="#" onclick="execRunDetail(${jsArg(r.run_id)});return false" style="font-size:13px">${escapeHtml(r.tc_name || r.tc_id)}</a>`
        : `<span style="font-size:13px">${escapeHtml(r.tc_name || r.tc_id)}</span>`;
      return `
      <div class="pd-list-row">
        <div class="pd-list-row-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><polyline points="12 6 12 12 16 14"/><circle cx="12" cy="12" r="10"/></svg></div>
        <div style="min-width:0;flex:1">
          <div>${sourceTag}${nameLine}</div>
          ${r.notes ? `<div style="font-size:11px;color:var(--ib-text-2);margin-top:3px">${escapeHtml(r.notes)}</div>` : ''}
        </div>
        <span class="pd-pill ${pillClass[r.result] || 'pd-pill-neutral'}">${escapeHtml(_pdCapFirst(r.result))}</span>
      </div>`;
    }).join('');
  } catch (e) {
    el.innerHTML = QavaUI.errorState(e, { title: 'Could not load recent executions', retry: () => _pdLoadExecutions(projectId) });
  }
}

// ── Run History (Phase 7) ────────────────────────────────────────────────────
// Dedicated page for past executions, promoted out of the Command Center's
// capped 25-row "Recent Activity" list. Real records only — no fabricated
// trend/sparkline, since the current volume of real executions is honestly
// small (it grows as more manual/automated runs happen). One bulk fetch,
// client-side filter + paginate, same architecture as Test Management.
window._rhData = [];
window._rhPage = 1;
const RH_PAGE_SIZE = 25;

async function rhLoad() {
  const projectId = window._pdCurrentProjectId;
  const tbody = document.getElementById('rh-tbody');
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/executions?limit=5000`);
    if (!res.ok) throw new Error(`Failed to load run history (${res.status})`);
    const data = await res.json();
    window._rhData = (data.records || []).map(r => {
      let cycle = '';
      try { cycle = (JSON.parse(r.run_data_context || '{}') || {}).cycle || ''; } catch (e) { /* no cycle recorded */ }
      return { ...r, _cycle: cycle || (r.source === 'manual' ? 'Manual verification' : '') };
    });
    window._rhPage = 1;
    const fill = (id, vals) => {
      const sel = document.getElementById(id);
      if (!sel) return;
      const keep = sel.options[0].outerHTML;
      sel.innerHTML = keep + [...new Set(vals.filter(Boolean))].map(v => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join('');
    };
    fill('rh-filter-cycle', window._rhData.slice().sort((a, b) => (a.executed_at || 0) - (b.executed_at || 0)).map(r => r._cycle));
    fill('rh-filter-release', window._rhData.map(r => r.run_release));
    _rhRender();
    if (window._rhData.some(r => !r.tc_name)) {
      const tcMap = await _pdTcLookup_get(projectId);
      window._rhData.forEach(r => {
        if (!r.tc_name && r.tc_id && tcMap[r.tc_id]) r.tc_name = tcMap[r.tc_id].name;
      });
      _rhRender();
    }
  } catch (e) {
    tbody.innerHTML = `<tr><td colspan="7">${QavaUI.errorState(e, { title: 'Could not load run history', retry: () => rhLoad() })}</td></tr>`;
  }
}

function rhClearFilters() {
  document.getElementById('rh-search').value = '';
  document.getElementById('rh-filter-source').value = '';
  document.getElementById('rh-filter-result').value = '';
  document.getElementById('rh-filter-cycle').value = '';
  document.getElementById('rh-filter-release').value = '';
  rhApplyFilters();
}

function rhApplyFilters() {
  window._rhPage = 1;
  _rhRender();
}

function _rhFiltered() {
  const q = document.getElementById('rh-search').value.trim().toLowerCase();
  const source = document.getElementById('rh-filter-source').value;
  const result = document.getElementById('rh-filter-result').value;
  const cycle = document.getElementById('rh-filter-cycle').value;
  const release = document.getElementById('rh-filter-release').value;
  return window._rhData.filter(r =>
    (!cycle || r._cycle === cycle) && (!release || r.run_release === release) &&
    (!q || (r.tc_name || r.tc_id || '').toLowerCase().includes(q)) &&
    (!source || r.source === source) &&
    (!result || r.result === result)
  );
}

function rhGoPage(delta) {
  window._rhPage = Math.max(1, window._rhPage + delta);
  _rhRender();
}

// Single-operator demo: every execution in this project was recorded by
// whoever is currently signed in, so the sidebar's display name is an
// honest "Executed By" value without needing a users-table join the
// executions endpoint doesn't do today.
function _rhExecutedByName() {
  const el = document.getElementById('sidebar-user-name');
  return (el && el.textContent.trim()) || '—';
}

function _rhRender() {
  const filtered = _rhFiltered();
  const totalPages = Math.max(1, Math.ceil(filtered.length / RH_PAGE_SIZE));
  window._rhPage = Math.min(window._rhPage, totalPages);
  const start = (window._rhPage - 1) * RH_PAGE_SIZE;
  const pageRows = filtered.slice(start, start + RH_PAGE_SIZE);

  document.getElementById('rh-count').textContent = `${filtered.length} of ${window._rhData.length} executions`;
  document.getElementById('rh-page-label').textContent = filtered.length
    ? `Showing ${start + 1}–${Math.min(start + RH_PAGE_SIZE, filtered.length)} of ${filtered.length} (page ${window._rhPage} of ${totalPages})`
    : 'No results';
  document.getElementById('rh-prev').disabled = window._rhPage <= 1;
  document.getElementById('rh-next').disabled = window._rhPage >= totalPages;

  const tbody = document.getElementById('rh-tbody');
  if (!pageRows.length) {
    tbody.innerHTML = '<tr><td colspan="8" style="padding:10px;color:var(--ib-text-2)">No executions match these filters.</td></tr>';
    return;
  }
  const pillClass = { pass: 'pd-pill-pass', fail: 'pd-pill-fail', blocked: 'pd-pill-blocked' };
  const executedBy = _rhExecutedByName();
  tbody.innerHTML = pageRows.map(r => {
    const isAutomated = r.source === 'automated' && r.run_id;
    const evidence = isAutomated
      ? `<a href="#" onclick="execRunDetail(${jsArg(r.run_id)});return false">View</a>`
      : '—';
    return `
    <tr>
      <td>${r.executed_at ? fmtDateTime(r.executed_at) : '—'}</td>
      <td>${escapeHtml(r.tc_name || r.tc_id || '—')}</td>
      <td>${escapeHtml(r._cycle || '—')}</td>
      <td>${escapeHtml(r.run_release || '—')}</td>
      <td><span class="pd-pill pd-pill-neutral">${r.source === 'automated' ? 'Automated' : 'Manual'}</span></td>
      <td><span class="pd-pill ${pillClass[r.result] || 'pd-pill-neutral'}">${escapeHtml(_pdCapFirst(r.result) || '—')}</span></td>
      <td>${escapeHtml(r.source === 'automated' ? 'Automation runner' : executedBy)}</td>
      <td>${evidence}</td>
    </tr>`;
  }).join('');
}

// ── Automated execution (Phase 4) ──────────────────────────────────────────

async function execRunAutomation(tcEntityId) {
  const projectId = window._pdCurrentProjectId;
  if (!await uiConfirm({ title: 'Run this test case now?', message: 'It will run against the real Oracle Fusion test environment.', confirmLabel: 'Run test case' })) return;
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/test-cases/${encodeURIComponent(tcEntityId)}/execute`, {
      method: 'POST',
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Failed to start execution (${res.status})`);
    showToast(`Execution started (job ${data.job_id.slice(0, 8)}). Results will appear in Recent Executions shortly.`, 'success');
    setTimeout(() => { _pdLoadExecutions(projectId); _pdLoadAttentionQueue(projectId); }, 8000);
  } catch (e) {
    showToast(e.message, 'error');
  }
}

async function _scopedSingleProjectId() {
  const known = window._pdCurrentProjectId || window._automationProjectId || window._iaAssuranceProjectId;
  if (known) return known;
  try {
    const r = await _apiFetch('/api/copilot/projects');
    const d = await r.json();
    const list = Array.isArray(d) ? d : (d.projects || []);
    if (list.length === 1) return list[0].id;
  } catch (e) { /* no project context */ }
  return null;
}

async function execRunDetail(runId) {
  const projectId = await _scopedSingleProjectId();
  const modal = document.getElementById('exec-run-modal');
  const body = document.getElementById('exec-run-modal-body');
  modal.classList.remove('hidden');
  body.innerHTML = QavaUI.loadingState('Loading…');
  try {
    const res = await _apiFetch(`/api/copilot/projects/${projectId}/executions/${encodeURIComponent(runId)}`);
    if (!res.ok) throw new Error(`Failed to load run detail (${res.status})`);
    const data = await res.json();
    const run = data.run || {};
    const steps = data.steps || [];
    let cycleName = '';
    try { cycleName = (run.data_context || {}).cycle || ''; } catch (e) { /* none */ }
    let tcName = '';
    try { const tm = await _pdTcLookup_get(projectId); tcName = (tm[run.tc_id] || {}).name || ''; } catch (e) { /* name is optional */ }
    const secs = (run.completed_at && run.started_at) ? run.completed_at - run.started_at : null;
    const duration = secs == null ? null : (secs >= 60 ? `${Math.floor(secs / 60)}m ${String(Math.round(secs % 60)).padStart(2, '0')}s` : `${Math.round(secs)}s`);
    const stepRows = steps.map(s => `
      <div style="display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid var(--ib-border)">
        <div style="font-size:12px">#${s.step_no} ${escapeHtml(s.action)} — ${escapeHtml(s.target_description || '')}</div>
        <span style="font-size:11px;font-weight:600;text-transform:uppercase">${escapeHtml(s.status)}</span>
      </div>
      ${s.error_message ? `<div style="font-size:11px;color:#991b1b;margin-bottom:6px">${escapeHtml(s.error_message)}</div>` : ''}
    `).join('');
    body.innerHTML = `
      <div style="font-size:13px;line-height:1.7;margin-bottom:10px">
        <div><strong>Test:</strong> ${escapeHtml(run.tc_id || '')}${tcName ? ` \u2014 ${escapeHtml(tcName)}` : ''}</div>
        <div><strong>Cycle:</strong> ${escapeHtml(cycleName || '—')}</div>
        <div><strong>Status:</strong> ${escapeHtml(run.overall_status || '')}</div>
        <div><strong>Executed:</strong> ${run.started_at ? fmtDateTime(run.started_at) : '—'}${duration != null ? ` &middot; ${escapeHtml(duration)}` : ''}</div>
        <div><strong>Release:</strong> ${escapeHtml(run.oracle_release || '—')}</div>
        <div><strong>Executed by:</strong> Automation runner</div>
        <div><strong>Environment:</strong> ${escapeHtml(run.environment || '')}</div>
        ${run.failure_classification ? `<div><strong>Failure classification:</strong> ${escapeHtml((_FAILURE_CLASSES[run.failure_classification] || {}).label || run.failure_classification)}</div>` : ''}
        ${run.observed_message ? `<div><strong>Observed:</strong> ${escapeHtml(run.observed_message)}</div>` : ''}
        ${run.page_url ? `<div><strong>Final page:</strong> ${escapeHtml(run.page_url)}</div>` : ''}
      </div>
      <div class="card-title" style="font-size:13px;margin-bottom:6px">Steps</div>
      ${stepRows || '<div style="color:var(--ib-text-2);font-size:12px">No step-level evidence recorded.</div>'}
    `;
  } catch (e) {
    body.innerHTML = `<div style="color:#991b1b;font-size:13px;padding:8px">${escapeHtml(e.message)}</div>`;
  }
}

function execRunModalClose() {
  document.getElementById('exec-run-modal').classList.add('hidden');
}

function _kgUpdateProcessMapBtn() {
  const btn = document.getElementById('kg-view-process-map-btn');
  if (!btn) return;
  const activeTab = document.querySelector('#kg-type-tabs .platform-type-tab.active');
  const isProcessTab = activeTab?.dataset.type === 'process';
  btn.style.display = (isProcessTab && window._kgProjectFilter) ? '' : 'none';
}

function kgProjectFilterChanged() {
  const sel = document.getElementById('kg-project-select');
  window._kgProjectFilter = sel ? sel.value : '';
  _kgUpdateProcessMapBtn();
  kgSearch();
}

function kgFilterByPillar(btn, pillar) {
  // Switch to modules tab and filter by pillar
  const moduleTab = document.querySelector('#kg-type-tabs .platform-type-tab[data-type="module"]');
  if (moduleTab) kgTabSelect(moduleTab);
  const inp = document.getElementById('kg-search-input');
  if (inp) inp.value = '';
  // Store pillar filter and re-search
  window._kgPillarFilter = pillar;
  kgSearch();
}

async function kgShowAITestCases() {
  // Switch to Test Cases tab and load only AI-based test cases
  const tcTab = document.querySelector('#kg-type-tabs .platform-type-tab[data-type="test_case"]');
  if (tcTab) {
    document.querySelectorAll('#kg-type-tabs .platform-type-tab').forEach(t => t.classList.remove('active'));
    tcTab.classList.add('active');
  }
  const inp = document.getElementById('kg-search-input');
  if (inp) inp.value = '';
  window._kgPillarFilter = '';
  window._kgAiOnly = true;
  const el = document.getElementById('kg-entity-results');
  const countEl = document.getElementById('kg-result-count');
  if (el) el.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px;padding:12px 0">Loading Oracle AI feature test cases…</div>';
  try {
    const res = await _apiFetch('/api/knowledge-graph/entities?entity_type=test_case&ai_only=true&limit=500');
    if (!res.ok) { el.innerHTML = '<div style="color:var(--ib-text-2)">No Oracle AI feature test cases found.</div>'; return; }
    const entities = await res.json();
    if (countEl) countEl.innerHTML = `<span style="color:#9333ea;font-weight:600">✨ ${entities.length} Oracle AI feature TCs</span>`;
    el.innerHTML = `
      <div style="margin-bottom:10px;font-size:12px;color:var(--ib-text-2)">
        Test cases that exercise Oracle Fusion AI capabilities — Ledger Agent, Payments Agent, Expenses Policy Agent, and other agentic features.
        <button class="btn-secondary" style="font-size:11px;padding:3px 10px;margin-left:8px" onclick="window._kgAiOnly=false;kgSearch()">← Show all</button>
      </div>
      <table style="width:100%;border-collapse:collapse;font-size:12px">
        <thead><tr style="background:var(--ib-charcoal);color:#fff">
          <th style="padding:7px;text-align:left">Test Case</th>
          <th style="padding:7px;text-align:left;width:120px">Module</th>
          <th style="padding:7px;text-align:left;width:70px">Release</th>
        </tr></thead>
        <tbody>${entities.map(e => {
          const rel = (e.props && (e.props.release || e.props.oracle_release)) || (e.name.match(/\[(\d{2}[A-D])\]/)?.[1] || '');
          const mod = (e.props && e.props.module) || '';
          return `<tr style="border-bottom:1px solid #eee">
            <td style="padding:7px">${_esc(e.name)}</td>
            <td style="padding:7px;color:var(--ib-text-2)">${_esc(mod)}</td>
            <td style="padding:7px"><span style="background:#f3e8ff;color:#7c3aed;border-radius:3px;padding:1px 6px;font-size:10px">${_esc(rel)}</span></td>
          </tr>`;
        }).join('')}</tbody>
      </table>`;
  } catch (e) {
    el.innerHTML = '<div style="color:#dc2626">Failed to load AI test cases.</div>';
  }
}

async function kgDownloadModuleTCs(moduleName, tcCount) {
  const btn = event.target;
  const origText = btn.textContent;
  btn.textContent = '…';
  btn.disabled = true;
  try {
    const url = `/api/knowledge-graph/modules/${encodeURIComponent(moduleName)}/test-cases/download?fmt=xlsx`;
    const res = await _apiFetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const bytes = await res.arrayBuffer();
    const blob = new Blob([bytes], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${moduleName.replace(/\s+/g, '_')}_test_cases_26B.xlsx`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(a.href);
  } catch (err) {
    showToast(`Download failed: ${err.message}`, 'error');
  } finally {
    btn.textContent = origText;
    btn.disabled = false;
  }
}

async function kgDownloadE2EFlow(scenarioType) {
  const btn = event.target;
  const orig = btn.textContent;
  btn.textContent = '…';
  btn.disabled = true;
  try {
    const res = await _apiFetch(`/api/scenarios/${scenarioType}/download?fmt=xlsx`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const bytes = await res.arrayBuffer();
    const blob = new Blob([bytes], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `Oracle_26B_${scenarioType}_E2E_Flow.xlsx`;
    document.body.appendChild(a); a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(a.href);
  } catch (err) {
    showToast(`Download failed: ${err.message}`, 'error');
  } finally {
    btn.textContent = orig;
    btn.disabled = false;
  }
}

const _PILLAR_COLORS = {
  'Finance':       '#1d4ed8',
  'HCM':           '#7c3aed',
  'SCM':           '#0891b2',
  'Procurement':   '#d97706',
  'Projects':      '#16a34a',
  'Manufacturing': '#dc2626',
  'CX':            '#db2777',
  'Platform':      '#625e5c',
};

async function kgSearch(keepAll) {
  if (!keepAll && !window._kgKeepAll) window._kgShowAll = false;
  const activeTab = document.querySelector('#kg-type-tabs .platform-type-tab.active');
  const type  = activeTab?.dataset.type || 'test_case';
  const name  = document.getElementById('kg-search-input')?.value || '';
  const el    = document.getElementById('kg-entity-results');
  const countEl = document.getElementById('kg-result-count');
  if (!el) return;
  // Clear pillar filter when name search is used
  if (name) window._kgPillarFilter = '';
  const pillarFilter = (type === 'module') ? (window._kgPillarFilter || '') : '';
  el.innerHTML = QavaUI.loadingState('Loading…');
  if (countEl) countEl.textContent = '';
  try {
    let url = `/api/knowledge-graph/entities?entity_type=${encodeURIComponent(type)}&name=${encodeURIComponent(name)}&limit=2000`;
    if (pillarFilter) url += `&pillar=${encodeURIComponent(pillarFilter)}`;
    if (window._kgProjectFilter) url += `&project_id=${encodeURIComponent(window._kgProjectFilter)}`;
    const res = await _apiFetch(url);
    if (!res.ok) { el.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px;padding:12px 0">No results found.</div>'; return; }
    const entities = await res.json();
    if (countEl) countEl.textContent = entities.length ? `${entities.length} found` : '';
    if (!entities.length) {
      el.innerHTML = `<div style="color:var(--ib-text-2);font-size:13px;padding:16px 0;text-align:center">
        No ${_entityLabel(type).toLowerCase()} in the Knowledge Graph yet.<br>
        <span style="font-size:12px">Run jobs to populate this entity type.</span>
      </div>`;
      return;
    }

    // Modules: render grouped by pillar with TC coverage bars
    if (type === 'module') {
      // Build TC count lookup from heatmap data
      const tcLookup = {};
      (window._kgHeatmap || []).forEach(m => { tcLookup[m.module || m.name] = m.tc_count || 0; });

      const byPillar = {};
      entities.forEach(e => {
        const pillar = (e.props || {}).pillar || 'Other';
        (byPillar[pillar] = byPillar[pillar] || []).push(e);
      });
      const pillarOrder = ['Finance','HCM','SCM','Procurement','Projects','Manufacturing','CX','Platform','Other'];
      const maxTcs = Math.max(1, ...Object.values(tcLookup));

      el.innerHTML = pillarOrder.filter(p => byPillar[p]).map(pillar => {
        const mods  = byPillar[pillar];
        const color = _PILLAR_COLORS[pillar] || '#625e5c';
        const covByPillar = (window._kgStats || {}).coverage_by_pillar || {};
        const pc = covByPillar[pillar] || {};
        const pct = pc.modules ? Math.round(pc.covered / pc.modules * 100) : 0;
        return `<div style="margin-bottom:20px">
          <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px;padding-bottom:6px;border-bottom:2px solid ${color}33">
            <span style="width:10px;height:10px;border-radius:2px;background:${color};display:inline-block"></span>
            <span style="font-weight:700;font-size:13px;color:${color}">${_esc(pillar)}</span>
            <span style="font-size:11px;color:#6b6762">${mods.length} modules</span>
            <span style="margin-left:auto;font-size:11px;font-weight:600;color:${pct>=80?'#16a34a':pct>=50?'#d97706':'#dc2626'}">${pct}% covered</span>
            <span style="font-size:11px;color:#6b6762">${(pc.tcs||0).toLocaleString()} TCs</span>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:6px">
            ${mods.map(e => {
              const tc = tcLookup[e.name] || 0;
              const level = tc >= 10 ? 'strong' : tc >= 3 ? 'partial' : 'gap';
              const lvlColor = level==='strong' ? '#16a34a' : level==='partial' ? '#d97706' : '#dc2626';
              const lvlBg   = level==='strong' ? '#f0fdf4'  : level==='partial' ? '#fffbeb'  : '#fef2f2';
              return `<div style="display:flex;align-items:center;gap:6px;padding:6px 8px;
                  border:1px solid ${lvlColor}33;border-radius:3px;background:${lvlBg}">
                <span style="width:7px;height:7px;border-radius:50%;background:${lvlColor};flex-shrink:0"></span>
                <span style="font-size:12px;color:var(--ib-text);flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"
                      title="${_esc(e.name)}">${_esc(e.name)}</span>
                <span style="font-size:11px;font-weight:600;color:${lvlColor};flex-shrink:0;margin-right:4px">${tc} TCs</span>
                ${tc > 0 ? `<button title="Download ${tc} test cases as CSV"
                    style="flex-shrink:0;color:#625e5c;font-size:13px;
                           padding:1px 6px;border:1px solid #ddd0bb;border-radius:3px;
                           background:#fff;line-height:1.4;cursor:pointer"
                    onclick="event.stopPropagation();kgDownloadModuleTCs(${jsArg(e.name)},${tc})">↓</button>` : ''}
              </div>`;
            }).join('')}
          </div>
        </div>`;
      }).join('');
      return;
    }

    // E2E Scenarios: rich flow cards
    if (type === 'e2e_scenario') {
      // Known scenario types — try to load flow data for each
      const knownTypes = ['P2P','H2R','O2C','R2R','S2P'];
      el.innerHTML = '<div style="color:var(--ib-text-2);font-size:12px;padding:8px 0">Loading E2E flows…</div>';
      const flows = await Promise.all(knownTypes.map(async st => {
        try {
          const r = await _apiFetch(`/api/scenarios/${st}/flow`);
          return r.ok ? await r.json() : null;
        } catch { return null; }
      }));
      el.innerHTML = flows.filter(Boolean).map(f => `
        <div style="border:1px solid #ebe1d1;border-radius:4px;margin-bottom:16px;overflow:hidden">
          <div style="background:var(--ib-charcoal);padding:12px 16px;display:flex;align-items:center;gap:12px">
            <div style="flex:1">
              <div style="font-size:14px;font-weight:700;color:#fff">${_esc(f.name)}</div>
              <div style="font-size:11px;color:#6b6762;margin-top:2px">${_esc(f.description)}</div>
            </div>
            <div style="display:flex;gap:6px;flex-shrink:0">
              <span style="background:#ea1b3d22;color:#ea1b3d;border:1px solid #ea1b3d44;border-radius:3px;font-size:10px;font-weight:700;padding:2px 8px">${f.scenario_type}</span>
              <span style="background:#065f4622;color:#065f46;border:1px solid #065f4644;border-radius:3px;font-size:10px;padding:2px 8px">${f.total_steps} steps</span>
              <span style="background:#1e3a8a22;color:#1e3a8a;border:1px solid #1e3a8a44;border-radius:3px;font-size:10px;padding:2px 8px">${f.phases.length} phases</span>
            </div>
            <button onclick="kgDownloadE2EFlow(${jsArg(f.scenario_type)})" title="Download Excel" aria-label="Download Excel"
              style="background:#ea1b3d;color:#fff;border:none;border-radius:3px;padding:5px 9px;font-size:11px;font-weight:600;cursor:pointer;flex-shrink:0">
              ↓
            </button>
          </div>
          <div style="padding:12px 16px">
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px">
              ${f.modules.map((m,i) => `
                <span style="display:inline-flex;align-items:center;gap:4px;font-size:11px;background:#f6f0e6;border:1px solid #ebe1d1;border-radius:3px;padding:2px 8px;color:#3a3842">
                  ${i > 0 ? '<span style="color:#6b6762;font-size:10px">→</span>' : ''}${_esc(m)}
                </span>`).join('')}
            </div>
            <div style="display:grid;gap:6px">
              ${f.phases.map(p => `
                <div style="display:flex;gap:0;border:1px solid #ebe1d1;border-radius:3px;overflow:hidden">
                  <div style="background:#2f2f39;color:#fff;font-size:10px;font-weight:700;padding:6px 10px;min-width:72px;text-align:center;display:flex;flex-direction:column;align-items:center;justify-content:center">
                    <div>Phase ${p.phase_no}</div>
                    <div style="font-size:9px;color:#6b6762;margin-top:2px">${p.steps.length} steps</div>
                  </div>
                  <div style="padding:6px 12px;flex:1;background:#fafafa">
                    <div style="font-size:12px;font-weight:600;color:#111827">${_esc(p.phase_name)}</div>
                    <div style="font-size:10px;color:#625e5c;margin-top:2px">${_esc(p.module)} · ${_esc(p.business_purpose)}</div>
                    <div style="margin-top:6px;display:grid;gap:3px">
                      ${p.steps.slice(0,3).map(s => `
                        <div style="font-size:10px;color:#3a3842;display:flex;gap:6px">
                          <span style="background:#ea1b3d;color:#fff;border-radius:2px;padding:0 4px;font-size:9px;font-weight:700;flex-shrink:0">S${s.step_no}</span>
                          <span>${_esc(s.action.substring(0,100))}${s.action.length>100?'…':''}</span>
                        </div>`).join('')}
                      ${p.steps.length > 3 ? `<div style="font-size:10px;color:#6b6762">+ ${p.steps.length-3} more steps…</div>` : ''}
                    </div>
                    <div style="margin-top:6px;font-size:10px;color:#065f46;background:#d1fae5;border-radius:2px;padding:2px 6px;display:inline-block">✓ ${_esc(p.expected_outcome.substring(0,90))}</div>
                  </div>
                </div>`).join('')}
            </div>
          </div>
        </div>`).join('') || '<div style="color:var(--ib-text-2);padding:16px">No E2E flows found.</div>';
      return;
    }

    // All other entity types: clean table, grouped by module then id, 100 rows at a time
    const _KG_LABELS = { tc_id: 'Test ID', kb_entry_id: 'Source entry', requirement_id: 'Requirement', test_type: 'Type', priority: 'Priority',
      module: 'Module', oracle_release: 'Release', entry_type: 'Entry type', source_file: 'Source file', acceptance_criteria: 'Acceptance criteria',
      status: 'Status', description: 'Description', version: 'Version', note: 'Note', pillar: 'Pillar', modules: 'Modules' };
    const _KG_ORDER = ['module', 'tc_id', 'requirement_id', 'test_type', 'priority', 'oracle_release', 'entry_type', 'status', 'pillar'];
    const _KG_HIDE = new Set(['id','type','created_at','updated_at','entity_id','canonical','kb_tc_name','variant','_meta','priority_override','source_ref']);
    entities.sort((a, b) => String((a.props || {}).module || '').localeCompare(String((b.props || {}).module || ''))
      || String((a.props || {}).tc_id || a.name).localeCompare(String((b.props || {}).tc_id || b.name), undefined, { numeric: true }));
    const _kgShown = window._kgShowAll ? entities : entities.slice(0, 100);
    if (countEl) countEl.textContent = `${entities.length} found`;
    const color = _ENTITY_COLORS[type] || '#625e5c';
    el.innerHTML = `<table class="platform-entity-table">
      <thead><tr>
        <th style="padding-left:12px">Name</th>
        <th>Details</th>
      </tr></thead>
      <tbody>${_kgShown.map(e => {
        const props = e.props || {};
        const keys = Object.keys(props).filter(k => !_KG_HIDE.has(k) && props[k] !== null && typeof props[k] !== 'object');
        keys.sort((x, y) => (_KG_ORDER.indexOf(x) < 0 ? 99 : _KG_ORDER.indexOf(x)) - (_KG_ORDER.indexOf(y) < 0 ? 99 : _KG_ORDER.indexOf(y)));
        const propPairs = keys.slice(0, 4)
          .map(k => `<span class="kg-prop-key">${_esc(_KG_LABELS[k] || k.replace(/_/g,' ').replace(/^./, c => c.toUpperCase()))}:</span> ${_esc(String(props[k]).substring(0, 70))}`);
        return `<tr>
          <td style="padding-left:12px">
            <div style="display:flex;align-items:center;gap:7px">
              <span style="width:8px;height:8px;border-radius:2px;background:${color};display:inline-block;flex-shrink:0"></span>
              <strong style="font-size:13px">${_esc(e.name)}</strong>
            </div>
          </td>
          <td style="font-size:11px;color:#625e5c;max-width:400px">
            ${propPairs.length ? propPairs.join(' &nbsp;&middot;&nbsp; ') : '<span style="color:#ddd0bb">—</span>'}
          </td>
        </tr>`;
      }).join('')}</tbody>
    </table>${entities.length > _kgShown.length ? `<div style="padding:10px 12px"><a href="#" onclick="window._kgShowAll=true;kgSearch(true);return false" style="font-size:12px;font-weight:700">Show all ${entities.length}</a></div>` : ''}`;
  } catch (e_) {
    el.innerHTML = '<div style="color:#dc2626;font-size:13px;padding:12px 0">Failed to load entities.</div>';
  }
}

// ── SCENARIO COVERAGE ANALYSIS ───────────────────────────────────────────────

async function _loadCoverageModuleFilter() {
  const sel = document.getElementById('cov-module-filter');
  if (!sel || sel.options.length > 1) return;
  try {
    const r = await _apiFetch('/api/knowledge-graph/entities?entity_type=module&limit=200');
    if (!r.ok) return;
    const mods = await r.json();
    mods.sort((a,b) => (a.name||'').localeCompare(b.name||''));
    mods.forEach(m => {
      const o = document.createElement('option');
      o.value = m.name; o.textContent = m.name;
      sel.appendChild(o);
    });
  } catch {}
}

async function runCoverageAnalysis() {
  const textarea = document.getElementById('cov-scenarios-input');
  const raw = textarea?.value?.trim();
  if (!raw) { showToast('Please enter at least one scenario.', 'warning'); return; }

  // Parse scenarios: newlines or semicolons
  const scenarios = raw.split(/[\n;]+/)
    .map(s => s.replace(/^[\d.\-\)]+\s*/, '').trim())
    .filter(s => s.length > 5);
  if (!scenarios.length) { showToast('No valid scenarios found. Each line should be at least 6 characters.', 'warning'); return; }

  const module_filter = document.getElementById('cov-module-filter')?.value || '';
  const threshold = parseInt(document.getElementById('cov-threshold')?.value || '3', 10);
  const resEl = document.getElementById('cov-results');
  const dlBtn = document.getElementById('cov-download-btn');

  resEl.innerHTML = `<div style="color:var(--ib-text-2);font-size:13px;padding:20px 0;text-align:center">
    <div class="spinner" style="display:inline-block;width:20px;height:20px;border:2px solid #eee;border-top-color:var(--ib-red);border-radius:50%;animation:spin 0.8s linear infinite;vertical-align:middle;margin-right:8px"></div>
    Analyzing ${scenarios.length} scenarios against KG (${module_filter || 'all modules'})…</div>`;
  if (dlBtn) dlBtn.style.display = 'none';

  try {
    const r = await _apiFetch('/api/scenarios/coverage-analysis', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ scenarios, module_filter, threshold }),
    });
    if (!r.ok) { const e = await r.json(); resEl.innerHTML = `<div style="color:#dc2626">${escapeHtml(QavaUI.friendlyError(e.detail, 'The analysis could not be completed.'))}</div>`; return; }
    const data = await r.json();
    window._lastCoverageData = { scenarios, module_filter, threshold };
    _renderCoverageResults(data, resEl);
    if (dlBtn) dlBtn.style.display = '';
  } catch (e) {
    resEl.innerHTML = `<div style="color:#dc2626;font-size:13px">${escapeHtml(QavaUI.friendlyError(e, 'The analysis could not be completed.'))}</div>`;
  }
}

function _renderCoverageResults(data, el) {
  const s = data.summary;
  const results = data.results || [];
  const STATUS_COLOR = { covered: '#D1FAE5', partial: '#FEF3C7', not_covered: '#FEE2E2', skipped: '#f6f0e6' };
  const STATUS_LABEL = { covered: '✅ Covered', partial: '⚠️ Partial', not_covered: '❌ Not Covered', skipped: '— Skipped' };

  const pct = s.coverage_pct;
  const barColor = pct >= 70 ? '#10b981' : pct >= 40 ? '#f59e0b' : '#ef4444';

  let html = `
  <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px;margin-bottom:18px">
    <div class="stat-card"><div class="stat-value">${s.total_scenarios}</div><div class="stat-label">Scenarios</div></div>
    <div class="stat-card"><div class="stat-value" style="color:#10b981">${s.covered}</div><div class="stat-label">Covered</div></div>
    <div class="stat-card"><div class="stat-value" style="color:#f59e0b">${s.partial}</div><div class="stat-label">Partial</div></div>
    <div class="stat-card"><div class="stat-value" style="color:#ef4444">${s.not_covered}</div><div class="stat-label">Not Covered</div></div>
    <div class="stat-card"><div class="stat-value">${s.total_tcs_in_kg.toLocaleString()}</div><div class="stat-label">TCs in KG</div></div>
  </div>
  <div style="margin-bottom:18px">
    <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px">
      <span style="font-weight:600;font-size:13px;color:var(--ib-charcoal)">Overall Coverage</span>
      <span style="font-weight:700;font-size:18px;color:${barColor}">${pct}%</span>
    </div>
    <div style="height:10px;background:#eee;border-radius:5px;overflow:hidden">
      <div style="width:${pct}%;height:100%;background:${barColor};transition:width 0.6s ease"></div>
    </div>
    <div style="font-size:11px;color:var(--ib-text-2);margin-top:4px">
      Threshold: ${s.threshold} TCs per scenario | Filter: ${s.module_filter}
      | Match: <span style="color:${s.match_method === 'semantic_vector' ? '#9333ea' : '#625e5c'};font-weight:600">${s.match_method === 'semantic_vector' ? '🧠 Semantic (vector)' : 'Keyword'}</span>
      ${s.ai_based_matches ? ` | <span style="color:#9333ea">✨ ${s.ai_based_matches} AI-based TC matches</span>` : ''}
    </div>
  </div>
  <div style="overflow-x:auto">
  <table style="width:100%;border-collapse:collapse;font-size:12px">
    <thead>
      <tr style="background:var(--ib-charcoal);color:#fff">
        <th style="padding:8px;text-align:left;width:40px">#</th>
        <th style="padding:8px;text-align:left">Scenario</th>
        <th style="padding:8px;text-align:center;width:110px">Status</th>
        <th style="padding:8px;text-align:center;width:70px">TCs Found</th>
        <th style="padding:8px;text-align:left">Top Matching Test Cases</th>
      </tr>
    </thead>
    <tbody>`;

  results.forEach((r, i) => {
    const bg = STATUS_COLOR[r.status] || '#fff';
    const topTCs = (r.matched_tcs || []).slice(0,3).map(t =>
      `<span style="display:inline-block;background:#e0e7ff;color:#3730a3;border-radius:3px;padding:1px 5px;font-size:10px;margin:1px">${t.tc_name.length > 50 ? t.tc_name.slice(0,47)+'…' : t.tc_name}</span>`
    ).join(' ');
    html += `
    <tr style="border-bottom:1px solid #ebe1d1">
      <td style="padding:8px;color:var(--ib-text-2)">${i+1}</td>
      <td style="padding:8px;font-weight:500;color:var(--ib-charcoal)">${escapeHtml(r.scenario)}</td>
      <td style="padding:8px;text-align:center">
        <span style="display:inline-block;background:${bg};border-radius:4px;padding:3px 8px;font-size:11px;font-weight:600;white-space:nowrap">
          ${STATUS_LABEL[r.status] || r.status}
        </span>
      </td>
      <td style="padding:8px;text-align:center;font-weight:700;color:${r.tc_count > 0 ? '#2f2f39' : '#ef4444'}">${r.tc_count}</td>
      <td style="padding:8px">${topTCs || '<span style="color:var(--ib-text-2);font-size:11px">No matches found</span>'}</td>
    </tr>`;
  });

  html += `</tbody></table></div>`;
  el.innerHTML = html;
}

async function downloadCoverageReport() {
  const d = window._lastCoverageData;
  if (!d) return;
  const btn = document.getElementById('cov-download-btn');
  if (btn) { btn.textContent = '…Generating'; btn.disabled = true; }
  try {
    const r = await _apiFetch('/api/scenarios/coverage-analysis?fmt=xlsx', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify(d),
    });
    if (!r.ok) { showToast('Export failed', 'error'); return; }
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url;
    a.download = 'Oracle_Scenario_Coverage_Analysis.xlsx';
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    URL.revokeObjectURL(url);
  } finally {
    if (btn) { btn.textContent = '↓'; btn.disabled = false; }
  }
}


// ════════════════════════════════════════════════════════════════════════════
// ── RELEASE INTELLIGENCE PAGE ────────────────────────────────────────────────
// ════════════════════════════════════════════════════════════════════════════

let _intelLoaded = false;

async function platformIntelInit() {
  if (_intelLoaded) return;
  _intelLoaded = true;
  await _intelLoadReleases();
}

async function _intelLoadReleases() {
  try {
    const res = await _apiFetch('/api/intelligence/releases');
    const raw = res.ok ? await res.json() : [];

    // API returns [{release:'26A', entity_id:'...', props:{...}}, ...] or plain strings
    const fromApi = Array.isArray(raw)
      ? raw.map(r => (typeof r === 'string' ? r : r.release || r.name || r.id || '')).filter(Boolean)
      : [];

    // Merge with canonical list so even sparse KGs show all options
    const knownReleases = ['26B', '26A', '25D', '25C', '25B', '25A', '24D', '24C', '24B', '24A', '23D'];
    const merged = [...new Set([...knownReleases, ...fromApi])].filter(r => !['AUTO'].includes(r));

    ['intel-from-release', 'intel-to-release'].forEach((id, idx) => {
      const sel = document.getElementById(id);
      if (!sel) return;
      // from defaults to index 1 (26A), to defaults to index 0 (26B)
      sel.innerHTML = merged.map((r, i) =>
        `<option value="${_esc(r)}" ${i === (idx === 0 ? 1 : 0) ? 'selected' : ''}>${_esc(r)}</option>`
      ).join('');
    });
  } catch (e) {
    console.error('[intel-releases]', e);
  }
}

async function intelCompare() {
  const fromR = document.getElementById('intel-from-release')?.value;
  const toR   = document.getElementById('intel-to-release')?.value;
  const msgEl = document.getElementById('intel-compare-msg');
  const btn   = document.getElementById('intel-compare-btn');

  if (!fromR || !toR) { if (msgEl) { msgEl.textContent = 'Select both releases.'; msgEl.style.display = ''; } return; }
  if (fromR === toR)  { if (msgEl) { msgEl.textContent = 'From and To releases must differ.'; msgEl.style.display = ''; } return; }

  if (btn) { btn.disabled = true; btn.textContent = 'Comparing…'; }
  if (msgEl) msgEl.style.display = 'none';

  try {
    const res = await _apiFetch(`/api/intelligence/compare?from_release=${encodeURIComponent(fromR)}&to_release=${encodeURIComponent(toR)}`);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(QavaUI.detailToText(err.detail) || `Server error ${res.status}`);
    }
    const delta = await res.json();
    _renderIntelResults(fromR, toR, delta);
    document.getElementById('intel-results')?.classList.remove('hidden');
  } catch (e) {
    if (msgEl) { msgEl.textContent = `Error: ${e.message}`; msgEl.style.display = ''; }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = 'Compare Releases'; }
  }
}

let _intelModules = []; // cached for filter re-render

function intelSetFilter(btn) {
  document.querySelectorAll('#intel-filter-tabs .platform-type-tab').forEach(t => t.classList.remove('active'));
  btn.classList.add('active');
  const sev = btn.dataset.sev || 'all';
  _renderIntelModuleList(sev);
}

function _renderIntelModuleList(sevFilter) {
  const moduleList = document.getElementById('intel-module-list');
  const countEl    = document.getElementById('intel-module-count');
  if (!moduleList) return;

  const isBreaking = sevFilter === 'breaking';
  const filtered = _intelModules.filter(m => {
    if (sevFilter === 'all') return true;
    if (isBreaking) return (m.changes || []).some(c => /breaking/i.test(c));
    return (m.severity || '').toLowerCase() === sevFilter;
  });

  if (countEl) countEl.textContent = `${filtered.length} of ${_intelModules.length}`;

  if (!filtered.length) {
    moduleList.innerHTML = `<p style="color:var(--ib-text-2);font-size:13px;padding:12px 0">No modules match this filter.</p>`;
    return;
  }

  const sevOrd = {critical:0, high:1, medium:2, low:3};
  const sevColor = {critical:'#dc2626', high:'#ea580c', medium:'#d97706', low:'#16a34a'};
  const sevBg    = {critical:'#fef2f2', high:'#fff7ed', medium:'#fffbeb', low:'#f0fdf4'};

  moduleList.innerHTML = [...filtered]
    .sort((a,b) => (sevOrd[(a.severity||'').toLowerCase()]??4) - (sevOrd[(b.severity||'').toLowerCase()]??4))
    .map(m => {
      const sev       = (m.severity || 'Low').toLowerCase();
      const sc        = sevColor[sev] || '#625e5c';
      const sb        = sevBg[sev]   || '#fcf8f1';
      const allChanges  = m.changes || [];
      const newFeatures = m.new_features || [];
      const deprs       = m.deprecations || [];
      const hasBreak    = allChanges.some(c => /breaking/i.test(c));
      const impactText  = m.impact_description || m.impact || m.description || '';
      const testingNote = m.testing_recommendation || m.testing_notes || '';
      const optIn       = m.opt_in_required || false;
      const existingTests = m.existing_tests_affected || [];
      const hasFeatureIds = (m.feature_ids || []).length > 0;
      const testGap       = m.test_gap && hasFeatureIds;

      const changeItems = allChanges.map(c =>
        `<li style="margin-bottom:3px;color:${/breaking/i.test(c)?'#dc2626':'#3a3842'}">${_esc(c)}${/breaking/i.test(c)?' <span style="background:#fee2e2;color:#dc2626;border-radius:2px;font-size:9px;padding:0 4px;font-weight:700">BREAKING</span>':''}</li>`
      ).join('');

      const featureItems = newFeatures.map(f =>
        `<li style="margin-bottom:3px;color:#1d4ed8">${_esc(f)}</li>`
      ).join('');

      const deprItems = deprs.map(d =>
        `<li style="margin-bottom:3px;color:#6b6762;text-decoration:line-through">${_esc(d)}</li>`
      ).join('');

      return `<div style="border:1px solid ${sc}44;border-radius:4px;margin-bottom:10px;overflow:hidden;background:#fff">
        <div style="background:${sb};border-bottom:1px solid ${sc}22;padding:10px 14px;display:flex;align-items:center;gap:8px">
          <span style="width:10px;height:10px;border-radius:50%;background:${sc};flex-shrink:0"></span>
          <strong style="font-size:13px;color:#111827;flex:1">${_esc(m.module)}</strong>
          ${hasBreak ? '<span style="background:#fee2e2;color:#dc2626;border:1px solid #fca5a5;border-radius:3px;font-size:9px;font-weight:700;padding:1px 6px">BREAKING</span>' : ''}
          ${optIn ? '<span style="background:#fff3cd;color:#856404;border:1px solid #ffc107;border-radius:3px;font-size:9px;font-weight:600;padding:1px 6px">OPT-IN</span>' : ''}
          ${deprs.length ? `<span style="background:#f6f0e6;color:#625e5c;border-radius:3px;font-size:9px;padding:1px 6px">${deprs.length} deprecated</span>` : ''}
          <span style="background:${sc}22;color:${sc};border:1px solid ${sc}44;border-radius:3px;font-size:10px;font-weight:700;padding:2px 8px;flex-shrink:0">${_esc(m.severity || 'Low')}</span>
        </div>
        <div style="padding:10px 14px">
          ${impactText ? `<div style="font-size:12px;color:#3a3842;margin-bottom:8px;line-height:1.5">${_esc(impactText)}</div>` : ''}
          ${allChanges.length ? `
            <div style="margin-bottom:8px">
              <div style="font-size:10px;font-weight:700;color:#625e5c;text-transform:uppercase;letter-spacing:0.05em;margin-bottom:4px">Changes (${allChanges.length})</div>
              <ul style="margin:0;padding-left:16px;font-size:12px;line-height:1.6">${changeItems}</ul>
            </div>` : ''}
          ${newFeatures.length ? `
            <div style="margin-bottom:8px">
              <div style="font-size:10px;font-weight:700;color:#1d4ed8;text-transform:uppercase;letter-spacing:0.05em;margin-bottom:4px">New Features (${newFeatures.length})</div>
              <ul style="margin:0;padding-left:16px;font-size:12px;line-height:1.6;color:#1d4ed8">${featureItems}</ul>
            </div>` : ''}
          ${deprs.length ? `
            <div style="margin-bottom:8px">
              <div style="font-size:10px;font-weight:700;color:#6b6762;text-transform:uppercase;letter-spacing:0.05em;margin-bottom:4px">Deprecations (${deprs.length})</div>
              <ul style="margin:0;padding-left:16px;font-size:12px;line-height:1.6">${deprItems}</ul>
            </div>` : ''}
          ${testingNote ? `<div style="background:#f0f9ff;border:1px solid #bae6fd;border-radius:3px;padding:6px 10px;font-size:11px;color:#0c4a6e;margin-top:4px">
            <strong>Testing Recommendation:</strong> ${_esc(testingNote)}</div>` : ''}
          ${existingTests.length ? `<div style="background:#f0fdf4;border:1px solid #bbf7d0;border-radius:3px;padding:6px 10px;font-size:11px;color:#166534;margin-top:6px">
            <strong>Existing Tests Affected (${existingTests.length}):</strong>
            <ul style="margin:4px 0 0;padding-left:16px">${existingTests.map(t => `<li>${_esc(t.tc_name || '')}</li>`).join('')}</ul>
          </div>` : (testGap ? `<div style="background:#fef2f2;border:1px solid #fecaca;border-radius:3px;padding:6px 10px;font-size:11px;color:#991b1b;margin-top:6px">
            <strong>Test Gap:</strong> No existing test case is tagged to this feature — new coverage needed.
          </div>` : '')}
        </div>
      </div>`;
    }).join('');
}

function _renderIntelResults(fromR, toR, delta) {
  // API returns modules as an array: [{module, severity, changes, new_features, ...}, ...]
  const modulesArr   = Array.isArray(delta.modules) ? delta.modules : [];
  const aiAgents     = delta.new_ai_agents || [];
  const breaking     = delta.breaking_changes || [];
  const complexity   = delta.upgrade_complexity || '';
  const summary      = delta.summary || '';
  const highSev      = modulesArr.filter(m => ['critical','high'].includes((m.severity||'').toLowerCase()));

  // Cache for filter
  _intelModules = modulesArr;

  // Summary stats (numeric only — complexity shown as badge)
  const statsEl = document.getElementById('intel-summary-stats');
  if (statsEl) {
    const complexBadge = complexity
      ? `<div class="stat-card" style="display:flex;flex-direction:column;justify-content:center">
           <div style="font-size:11px;color:var(--ib-text-2);text-transform:uppercase;letter-spacing:0.04em;margin-bottom:6px">Upgrade Complexity</div>
           <span class="intel-sev-badge ${_sevClass(complexity)}" style="align-self:flex-start;font-size:13px">${_esc(complexity)}</span>
         </div>`
      : '';
    statsEl.innerHTML = complexBadge + [
      { val: `${fromR} → ${toR}`, lbl: 'Comparison' },
      { val: modulesArr.length,   lbl: 'Modules Changed' },
      { val: highSev.length,      lbl: 'High / Critical' },
      { val: breaking.length,     lbl: 'Breaking Changes' },
    ].map(s => `<div class="stat-card"><div class="stat-value" style="font-size:${typeof s.val==='string'?'16px':'28px'}">${_esc(String(s.val))}</div><div class="stat-label">${_esc(s.lbl)}</div></div>`).join('');
  }

  // Summary text (if provided)
  const msgEl = document.getElementById('intel-compare-msg');
  if (msgEl && summary) { msgEl.textContent = summary; msgEl.style.display = ''; }

  // Reset filter to "All"
  document.querySelectorAll('#intel-filter-tabs .platform-type-tab').forEach(t => t.classList.remove('active'));
  document.querySelector('#intel-filter-tabs [data-sev="all"]')?.classList.add('active');

  // Render module list
  if (!modulesArr.length) {
    const moduleList = document.getElementById('intel-module-list');
    if (moduleList) moduleList.innerHTML = '<p style="color:var(--ib-text-2);font-size:13px;padding:12px 0">No module-level changes found between these releases in the Knowledge Base. Run impact analysis jobs for both releases to populate this view.</p>';
    const countEl = document.getElementById('intel-module-count');
    if (countEl) countEl.textContent = '0 modules';
  } else {
    _renderIntelModuleList('all');
  }

  // High-severity section (right column)
  const highCard = document.getElementById('intel-high-sev-card');
  const highList = document.getElementById('intel-high-sev-list');
  if (highCard && highList) {
    if (highSev.length) {
      highCard.style.display = '';
      highList.innerHTML = highSev.slice(0, 8).map(m => {
        const topChange = [...(m.changes||[]), ...(m.new_features||[])][0] || '—';
        return `<div class="intel-module-row" style="padding:8px 0;gap:8px">
          <div style="flex:1;min-width:0">
            <div class="intel-module-name" style="margin-bottom:2px">${_esc(m.module)}</div>
            <div class="intel-module-detail">${_esc(topChange.substring(0,80))}${topChange.length>80?'…':''}</div>
          </div>
          <span class="intel-sev-badge ${_sevClass(m.severity)}">${_esc(m.severity)}</span>
        </div>`;
      }).join('') + (highSev.length > 8 ? `<p style="font-size:12px;color:var(--ib-text-2);margin-top:8px">+${highSev.length-8} more — use filter above</p>` : '');
    } else {
      highCard.style.display = 'none';
    }
  }

  // AI agents
  const aiCard = document.getElementById('intel-ai-card');
  const aiList = document.getElementById('intel-ai-list');
  if (aiCard && aiList) {
    if (aiAgents.length) {
      aiCard.style.display = '';
      aiList.innerHTML = aiAgents.map(a => `
        <div style="padding:8px 0;border-bottom:1px solid var(--border);font-size:13px">
          <strong>${_esc(a.name || a)}</strong>
          ${a.module ? `<span style="color:var(--ib-text-2)"> · ${_esc(a.module)}</span>` : ''}
          ${a.description ? `<div style="font-size:12px;color:var(--ib-text-2);margin-top:2px">${_esc(a.description)}</div>` : ''}
        </div>`).join('');
    } else {
      aiCard.style.display = 'none';
    }
  }

  // Show/hide right-column empty state
  const rightEmpty = document.getElementById('intel-right-empty');
  if (rightEmpty) rightEmpty.style.display = (highSev.length || aiAgents.length) ? 'none' : '';

  // Show download button
  const dlBtn = document.getElementById('intel-download-btn');
  if (dlBtn) {
    dlBtn.style.display = '';
    dlBtn.onclick = () => intelDownload(fromR, toR);
  }
}

async function intelDownload(fromR, toR) {
  const btn = document.getElementById('intel-download-btn');
  const orig = btn?.textContent;
  if (btn) { btn.disabled = true; btn.textContent = '…'; }
  try {
    const res = await _apiFetch(`/api/intelligence/download?from_release=${encodeURIComponent(fromR)}&to_release=${encodeURIComponent(toR)}&fmt=xlsx`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const bytes = await res.arrayBuffer();
    const blob = new Blob([bytes], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `Oracle_Release_Intelligence_${fromR}_to_${toR}.xlsx`;
    document.body.appendChild(a); a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(a.href);
  } catch (err) {
    showToast(`Download failed: ${err.message}`, 'error');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = orig; }
  }
}

// ════════════════════════════════════════════════════════════════════════════
// ── SME REVIEW QUEUE PAGE ────────────────────────────────────────────────────
// ════════════════════════════════════════════════════════════════════════════

let _reviewPendingReject = null; // kb_id pending rejection confirmation

async function platformReviewInit() {
  await platformReviewRefresh();
}

async function platformReviewRefresh() {
  const listEl    = document.getElementById('review-queue-list');
  const cardEl    = document.getElementById('review-queue-card');
  const deniedEl  = document.getElementById('review-access-denied');
  if (!listEl) return;

  listEl.innerHTML = QavaUI.loadingState('Loading…');

  try {
    const res = await _apiFetch('/api/kb/review-queue');
    if (res.status === 403) {
      if (cardEl)   cardEl.classList.add('hidden');
      if (deniedEl) deniedEl.classList.remove('hidden');
      return;
    }
    if (!res.ok) throw new Error(`Server error ${res.status}`);

    if (deniedEl) deniedEl.classList.add('hidden');
    if (cardEl)   cardEl.classList.remove('hidden');

    const entries = await res.json();
    const badge = document.getElementById('review-count-badge');
    if (badge) badge.textContent = entries.length;

    // Also update sidebar badge
    const sideBadge = document.getElementById('sidebar-review-badge');
    if (sideBadge) {
      sideBadge.textContent = entries.length;
      sideBadge.classList.toggle('hidden', entries.length === 0);
    }

    if (!entries.length) {
      listEl.innerHTML = `
        <div style="text-align:center;padding:32px 0;color:var(--ib-text-2)">
          <div style="font-size:32px;margin-bottom:8px">&#10003;</div>
          <div style="font-weight:600">Review queue is empty</div>
          <div style="font-size:13px;margin-top:4px">All KB entries have been reviewed.</div>
        </div>`;
      return;
    }

    listEl.innerHTML = entries.map(e => {
      const conf = Math.round((e.confidence || 0) * 100);
      const confColor = conf >= 80 ? '#16a34a' : conf >= 60 ? '#ca8a04' : '#dc2626';
      const module = e.meta?.module || e.module_name || e.module || '—';
      const release = e.oracle_version || e.oracle_release || '—';
      const type = _titleCase((e.entry_type || '').replace(/_/g, ' '));
      const entryTitle = [type, module].filter(s => s && s !== '—').join(' — ') || e.kb_id;
      return `
        <div class="review-entry" id="review-entry-${_esc(e.kb_id)}">
          <div class="review-entry-info">
            <div class="review-entry-title" title="${_esc(e.kb_id)}">${_esc(entryTitle)}</div>
            <div class="review-entry-meta">
              <span>Release: ${_esc(release)}</span>
              <span class="review-conf-bar">
                Confidence:
                <span class="review-conf-track"><span class="review-conf-fill" style="width:${conf}%;background:${confColor}"></span></span>
                <span style="color:${confColor};font-weight:600">${conf}% ${_esc(conf >= 80 ? '(High)' : conf >= 60 ? '(Medium)' : '(Low)')}</span>
              </span>
            </div>
          </div>
          <div class="review-entry-actions">
            <button class="btn-outline" style="font-size:12px;padding:5px 12px;color:#15803d;border-color:#15803d" onclick="reviewApprove(${jsArg(e.kb_id)})">&#10003; Approve</button>
            <button class="btn-outline" style="font-size:12px;padding:5px 12px;color:#dc2626;border-color:#dc2626" onclick="reviewRejectOpen(${jsArg(e.kb_id)})">&#10007; Reject</button>
          </div>
        </div>`;
    }).join('');
  } catch (err) {
    listEl.innerHTML = QavaUI.errorState(err, { title: 'Could not load the review queue', retry: () => platformReviewRefresh() });
  }
}

async function reviewApprove(kb_id) {
  const entryEl = document.getElementById(`review-entry-${kb_id}`);
  if (entryEl) {
    entryEl.style.opacity = '0.5';
    entryEl.querySelector('button').disabled = true;
  }
  try {
    const res = await _apiFetch(`/api/kb/${encodeURIComponent(kb_id)}/approve`, { method: 'POST', body: JSON.stringify({ notes: '' }) });
    if (!res.ok) { const d = await res.json().catch(()=>({})); throw new Error(QavaUI.detailToText(d.detail) || 'Failed'); }
    if (entryEl) entryEl.remove();
    const badge = document.getElementById('review-count-badge');
    if (badge) badge.textContent = parseInt(badge.textContent || '0') - 1;
    _refreshReviewBadge();
    // Check if list is now empty
    const list = document.getElementById('review-queue-list');
    if (list && !list.querySelector('.review-entry')) {
      list.innerHTML = '<div style="text-align:center;padding:32px 0;color:var(--ib-text-2)"><div style="font-size:32px;margin-bottom:8px">&#10003;</div><div style="font-weight:600">All entries reviewed!</div></div>';
    }
  } catch (e) {
    if (entryEl) { entryEl.style.opacity = ''; entryEl.querySelector('button').disabled = false; }
    showToast(`Approve failed: ${e.message}`, 'error');
  }
}

function reviewRejectOpen(kb_id) {
  _reviewPendingReject = kb_id;
  const modal = document.getElementById('review-reject-modal');
  if (modal) modal.classList.remove('hidden');
  const ta = document.getElementById('review-reject-reason');
  if (ta) { ta.value = ''; ta.focus(); }
}

function reviewRejectClose() {
  _reviewPendingReject = null;
  document.getElementById('review-reject-modal')?.classList.add('hidden');
}

async function reviewRejectConfirm() {
  const kb_id  = _reviewPendingReject;
  const reason = document.getElementById('review-reject-reason')?.value?.trim();
  if (!kb_id) return;
  if (!reason) { showToast('Please enter a rejection reason.', 'warning'); return; }

  reviewRejectClose();
  const entryEl = document.getElementById(`review-entry-${kb_id}`);
  if (entryEl) entryEl.style.opacity = '0.5';

  try {
    const res = await _apiFetch(`/api/kb/${encodeURIComponent(kb_id)}/reject`, { method: 'POST', body: JSON.stringify({ reason }) });
    if (!res.ok) { const d = await res.json().catch(()=>({})); throw new Error(QavaUI.detailToText(d.detail) || 'Failed'); }
    if (entryEl) entryEl.remove();
    const badge = document.getElementById('review-count-badge');
    if (badge) badge.textContent = parseInt(badge.textContent || '0') - 1;
    _refreshReviewBadge();
  } catch (e) {
    if (entryEl) entryEl.style.opacity = '';
    showToast(`Reject failed: ${e.message}`, 'error');
  }
}

// ════════════════════════════════════════════════════════════════════════════
// ── AGENT MESH PAGE ──────────────────────────────────────────────────────────
// ════════════════════════════════════════════════════════════════════════════

let _meshLoaded = false;

async function platformMeshInit() {
  if (_meshLoaded) return;
  await platformMeshRefresh();
}

async function platformMeshRefresh() {
  _meshLoaded = true;
  const gridEl = document.getElementById('mesh-agents-grid');
  const capSel = document.getElementById('mesh-dispatch-cap');
  if (!gridEl) return;

  gridEl.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px">Loading agents…</div>';

  try {
    const res = await _apiFetch('/api/agents/mesh');
    if (!res.ok) throw new Error(`Server error ${res.status}`);
    const data = await res.json();
    const agents = data.agents || [];
    const allCaps = data.capabilities || [];

    // Render agent cards
    if (!agents.length) {
      gridEl.innerHTML = '<div style="color:var(--ib-text-2);font-size:13px">No agents registered. Start the server with the agent mesh enabled.</div>';
    } else {
      gridEl.innerHTML = agents.map(a => `
        <div class="mesh-agent-card">
          <div class="mesh-agent-name">
            <span class="mesh-agent-dot"></span>
            ${_esc(_humanAgentName(a.name || a))}
          </div>
          <div style="font-size:11px;color:var(--ib-text-2);margin-bottom:6px">Status: <span style="color:#15803d;font-weight:600">Active</span></div>
          <div class="mesh-cap-list">
            ${(a.capabilities || []).map(c => `<span class="mesh-cap-tag">${_esc(_humanCap(c))}</span>`).join('')}
          </div>
        </div>`).join('');
    }

    // Populate capabilities dropdown
    if (capSel) {
      const caps = allCaps.length ? allCaps : agents.flatMap(a => a.capabilities || []);
      const unique = [...new Set(caps)].sort();
      capSel.innerHTML = '<option value="">Select capability…</option>' +
        unique.map(c => `<option value="${_esc(c)}">${_esc(_humanCap(c))}</option>`).join('');
    }
  } catch (e) {
    gridEl.innerHTML = QavaUI.errorState(e, { title: 'Could not load the agent mesh', retry: () => platformMeshRefresh() });
  }
}

async function meshDispatch() {
  const cap     = document.getElementById('mesh-dispatch-cap')?.value;
  const payStr  = document.getElementById('mesh-dispatch-payload')?.value?.trim() || '{}';
  const resultEl = document.getElementById('mesh-dispatch-result');
  if (!resultEl) return;

  if (!cap) { resultEl.className = 'mesh-dispatch-result-err'; resultEl.textContent = 'Select a capability first.'; resultEl.classList.remove('hidden'); return; }

  let payload = {};
  try { payload = JSON.parse(payStr); } catch (_) {
    resultEl.className = 'mesh-dispatch-result-err';
    resultEl.textContent = 'Invalid JSON payload.';
    resultEl.classList.remove('hidden');
    return;
  }

  resultEl.className = '';
  resultEl.textContent = 'Dispatching…';
  resultEl.classList.remove('hidden');

  try {
    const res = await _apiFetch('/api/agents/mesh/dispatch', {
      method: 'POST',
      body: JSON.stringify({ capability: cap, payload }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(QavaUI.detailToText(data.detail) || `Error ${res.status}`);

    resultEl.className = data.error ? 'mesh-dispatch-result-err' : 'mesh-dispatch-result-ok';
    // A11Y-012: the pass/fail state is also said in words, not just conveyed by color.
    resultEl.textContent = (data.error ? 'Error: ' : 'Success: ') + JSON.stringify(data, null, 2);
  } catch (e) {
    resultEl.className = 'mesh-dispatch-result-err';
    resultEl.textContent = `Error: Dispatch failed: ${e.message}`;
  }
}

// ── Platform auth integration ─────────────────────────────────────────────────

function _platformPostAuth() {
  _refreshReviewBadge();
  _dashLoaded = false;
  _kgPageLoaded = false;
  _intelLoaded = false;
  _meshLoaded = false;
}

document.addEventListener('DOMContentLoaded', () => {
  setTimeout(_refreshReviewBadge, 1500);
});
