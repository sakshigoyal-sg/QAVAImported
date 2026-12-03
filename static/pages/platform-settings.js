// Platform Settings — Platform Keys (2026-11-05). super_admin-only page for
// configuring the admin-wide LLM provider keys used for every user's
// generation calls (see /api/admin/platform-keys in app.py). There is no
// per-user key storage any more — see CLAUDE.md's Security Controls.

let _psLoaded = false;
let _psProviders = [];

async function platformSettingsInit() {
  if (window._currentUserRole !== 'super_admin') {
    document.getElementById('ps-body').innerHTML = QavaUI.errorState(
      'This page is restricted to platform administrators.',
      { title: 'Not authorized' },
    );
    return;
  }
  if (!_psProviders.length) {
    try {
      // VAPT-017: /health is liveness-only now; the provider list is super_admin-only.
      const info = await (await _apiFetch('/api/admin/platform-info')).json();
      _psProviders = info.supported_providers || [];
    } catch (_) { /* falls back to whatever _psRender has already shown */ }
  }
  await _psRender();
}

async function _psRender() {
  const bodyEl = document.getElementById('ps-body');
  const msgEl = document.getElementById('ps-msg');
  msgEl.textContent = '';
  bodyEl.innerHTML = QavaUI.loadingState('Loading platform keys…');

  let res, status;
  try {
    res = await _apiFetch('/api/admin/platform-keys');
    status = await res.json().catch(() => ({}));
  } catch (e) {
    bodyEl.innerHTML = QavaUI.errorState(e, { retry: () => _psRender() });
    return;
  }
  if (!res.ok) {
    bodyEl.innerHTML = QavaUI.errorState(`Could not load platform keys (${res.status}).`, { retry: () => _psRender() });
    return;
  }

  const rows = _psProviders.map(provider => {
    const info = status[provider];
    const configured = !!info;
    return `<tr>
      <td style="font-weight:700;">${QavaUI.esc(provider)}</td>
      <td>${configured
        ? `<span class="header-badge risk-low">Configured</span> <span style="color:var(--ib-text-2);font-family:var(--font-mono, monospace);">${QavaUI.esc(info.masked_key || '')}</span>`
        : `<span class="header-badge risk-high">Not configured</span>`}</td>
      <td>${configured && info.updated_at ? new Date(info.updated_at * 1000).toLocaleString() : '—'}</td>
      <td style="text-align:right;">
        <button type="button" class="btn-outline" onclick="_psOpenSetForm(${jsArg(provider)})">Set key</button>
        ${configured ? `<button type="button" class="btn-outline" onclick="_psRemoveKey(${jsArg(provider)})">Remove</button>` : ''}
      </td>
    </tr>`;
  }).join('');

  bodyEl.innerHTML = `
    <p style="color:var(--ib-text-2);max-width:760px;">
      These keys are used for every user's test generation, impact analysis, video analysis and FDD
      generation calls, unless a user types a one-off key for a single run (never stored). No key is
      ever stored per user — only a super_admin can set or remove one here.
    </p>
    <table class="data-table">
      <thead><tr><th>Provider</th><th>Status</th><th>Last updated</th><th></th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
    <div id="ps-set-form" class="hidden" style="margin-top:20px;max-width:420px;">
      <h3 id="ps-set-form-title" style="margin-bottom:8px;"></h3>
      <input type="hidden" id="ps-set-provider" />
      <input type="password" id="ps-set-key" class="field-input" placeholder="API key" autocomplete="off" style="width:100%;margin-bottom:10px;" />
      <button type="button" class="btn-primary" onclick="_psSaveKey()">Save</button>
      <button type="button" class="btn-outline" onclick="document.getElementById('ps-set-form').classList.add('hidden')">Cancel</button>
    </div>`;
}

function _psOpenSetForm(provider) {
  document.getElementById('ps-set-provider').value = provider;
  document.getElementById('ps-set-key').value = '';
  document.getElementById('ps-set-form-title').textContent = `Set platform key — ${provider}`;
  document.getElementById('ps-set-form').classList.remove('hidden');
  document.getElementById('ps-set-key').focus();
}

async function _psSaveKey() {
  const provider = document.getElementById('ps-set-provider').value;
  const apiKey = document.getElementById('ps-set-key').value.trim();
  if (!apiKey) { showToast('Enter a key first.', 'warning'); return; }

  const form = new FormData();
  form.append('provider', provider);
  form.append('api_key', apiKey);
  let res;
  try {
    res = await _apiFetch('/api/admin/platform-keys', { method: 'POST', body: form });
  } catch (e) {
    showToast(e, 'error');
    return;
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    showToast(QavaUI.apiErrorMessage(body, `Could not save the key (${res.status}).`), 'error');
    return;
  }
  showToast(`Platform key saved for ${provider}.`, 'success');
  await _psRender();
}

async function _psRemoveKey(provider) {
  const ok = await uiConfirm(`Remove the platform key for ${provider}? Calls to this provider will fall back to its env-configured key, if any.`);
  if (!ok) return;
  let res;
  try {
    res = await _apiFetch(`/api/admin/platform-keys/${encodeURIComponent(provider)}`, { method: 'DELETE' });
  } catch (e) {
    showToast(e, 'error');
    return;
  }
  if (!res.ok) {
    showToast(`Could not remove the key (${res.status}).`, 'error');
    return;
  }
  showToast(`Platform key removed for ${provider}.`, 'success');
  await _psRender();
}
