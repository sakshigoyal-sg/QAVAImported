/* InfoBeans QAVA — shared UI kit.
 *
 * Loaded BEFORE portal.js (see index.html). One small, dependency-free file that
 * gives every page the same behaviour for the things that were previously done
 * ad hoc, or not at all:
 *
 *   - toasts            showToast(message, kind, opts)   (aria-live, auto-dismiss)
 *   - dialogs           uiConfirm(...) / uiPrompt(...)   (replace alert/confirm/prompt)
 *   - error text        friendlyError(...), apiErrorMessage(...)  (never "[object Object]")
 *   - state markup      loadingState / emptyState / errorState (with a Retry button)
 *   - field errors      fieldError(inputOrId, message) / clearFieldError(...)
 *   - dialog focus      focus moves in, Tab is trapped, Esc closes, focus returns
 *                       (applies to every existing modal/drawer automatically)
 *   - keyboard support  Enter/Space activate clickable divs/spans/rows/anchors
 *                       that only had an onclick; unlabeled fields/icon buttons
 *                       get an accessible name
 *   - small-screen nav  the sidebar becomes a slide-in drawer under 820px
 *   - cachedJson()      tiny GET cache so repeated identical fetches share one request
 *
 * Pure helpers are also exported through module.exports so tests/test_portal_ui_review.py
 * can exercise them under node without a browser.
 */
(function (root) {
  'use strict';

  // ── pure helpers ──────────────────────────────────────────────────────────

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  /** FastAPI/Pydantic `detail` (string | list of {loc,msg} | object) -> one readable line. */
  function detailToText(detail, depth) {
    depth = depth || 0;
    if (detail == null || depth > 3) return '';
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) {
      return detail.map(function (item) {
        if (item == null) return '';
        if (typeof item === 'string') return item;
        var loc = Array.isArray(item.loc)
          ? item.loc.filter(function (p) { return p !== 'body' && p !== 'query' && p !== 'path'; }).join(' › ')
          : '';
        var msg = detailToText(item.msg != null ? item.msg : item.message, depth + 1);
        return loc && msg ? loc + ': ' + msg : msg;
      }).filter(Boolean).join('; ');
    }
    if (typeof detail === 'object') {
      var picked = detail.message != null ? detail.message
        : detail.msg != null ? detail.msg
        : detail.detail != null ? detail.detail
        : detail.error;
      return detailToText(picked, depth + 1);
    }
    return String(detail);
  }

  var NETWORK_RE = /^(failed to fetch|networkerror when attempting|load failed|network request failed|the network connection was lost|net::err)/i;
  var JSON_RE = /unexpected token|is not valid json|json\.parse|unexpected end of json|unexpected character/i;
  var TRACE_RE = /traceback \(most recent call last\)|^\s*file "[^"]+", line \d+|\bat [\w$.<>]+ \([^)]*:\d+:\d+\)/im;

  /** Any thrown value / response body / string -> a message safe to show a person.
   *  Never returns "[object Object]", "undefined", a stack trace or a raw network error. */
  function friendlyError(input, fallback) {
    var dflt = fallback == null ? 'Something went wrong. Please try again.' : fallback;
    if (input && input.name === 'AbortError') return 'The request took too long. Please try again.';
    var msg;
    if (typeof input === 'string') msg = input;
    else if (input && typeof input === 'object' && typeof input.message === 'string' && !('detail' in input)) msg = input.message;
    else if (input && typeof input === 'object') msg = detailToText('detail' in input ? input.detail : input);
    else msg = '';
    msg = String(msg == null ? '' : msg).trim();
    if (!msg || msg === '[object Object]' || msg === 'undefined' || msg === 'null') return dflt;
    if (NETWORK_RE.test(msg)) return "Can't reach the server. Check your connection and try again.";
    if (JSON_RE.test(msg)) return 'The server sent an unexpected reply. Please try again.';
    if (TRACE_RE.test(msg)) return dflt;
    if (msg.length > 280) msg = msg.slice(0, 277).replace(/\s+\S*$/, '') + '…';
    return msg;
  }

  /** HTTP status + parsed body -> message. Server-authored 4xx text wins (it is written for
   *  the user); 5xx never leaks internals. */
  function apiErrorMessage(status, data, fallback) {
    if (status >= 500) return 'The server ran into a problem. Please try again in a moment.';
    var fromServer = friendlyError(data, '');
    if (fromServer) return fromServer;
    var byStatus = {
      401: 'Your session has expired. Please sign in again.',
      403: "You don't have permission to do that.",
      404: "We couldn't find that. It may have been removed.",
      409: 'That conflicts with what is already saved. Refresh and try again.',
      413: 'That file is too large to upload.',
      422: "Some of the information entered isn't valid.",
      429: 'Too many requests right now. Please wait a moment and try again.'
    };
    return byStatus[status] || fallback || 'Something went wrong. Please try again.';
  }

  var CODE_LABELS = {
    UNKNOWN_REQUIRES_REVIEW: 'Needs human review',
    FAILED_EVIDENCE: 'Failing',
    REGRESSED_EVIDENCE: 'Regressed',
    STALE_EVIDENCE: 'Out of date',
    DESIGNED_NOT_EXECUTED: 'Not yet executed',
    NO_DESIGNED_COVERAGE: 'No test coverage',
    CURRENT_PASSING_EVIDENCE: 'Passing',
    PARTIAL_EVIDENCE: 'Partly evidenced',
    UNVERIFIED: 'Unverified',
    ENVIRONMENT_BLOCKED: 'Environment blocked',
    SUITE_EXECUTION_FAILURE: 'Suite failing',
    POTENTIAL: 'Possibly applicable',
    CUSTOM: 'Custom',
    OUT_OF_SCOPE: 'Out of scope',
    NOT_YET_RUN: 'Not yet run',
    MOCK_SIMULATION: 'Simulated',
    AUTOMATION_LOCATOR: 'Element not found',
    AUTOMATION_TIMING: 'Timed out',
    ACCESS_OR_ROLE: 'Access or sign-in problem',
    EXPECTED_BEHAVIOR_CHANGED: 'Result differs from expected'
  };

  /** Internal status code -> plain English ("UNKNOWN_REQUIRES_REVIEW" -> "Needs human review"). */
  function humanizeCode(code) {
    var c = String(code == null ? '' : code).trim();
    if (!c) return '';
    if (CODE_LABELS[c]) return CODE_LABELS[c];
    var words = c.replace(/[_-]+/g, ' ').toLowerCase();
    return words.charAt(0).toUpperCase() + words.slice(1);
  }

  /** Validates a file against allowed extensions / size; returns '' when fine, else a sentence. */
  function fileProblem(file, allowedExts, maxMb) {
    if (!file) return 'Choose a file first.';
    var name = String(file.name || '');
    var dot = name.lastIndexOf('.');
    var ext = dot >= 0 ? name.slice(dot).toLowerCase() : '';
    if (allowedExts && allowedExts.length && allowedExts.indexOf(ext) === -1) {
      return '"' + name + '" is not a supported file type. Use ' + allowedExts.join(', ') + '.';
    }
    if (maxMb && file.size > maxMb * 1024 * 1024) {
      return '"' + name + '" is ' + (file.size / (1024 * 1024)).toFixed(1) + ' MB; the limit is ' + maxMb + ' MB.';
    }
    if (file.size === 0) return '"' + name + '" is empty.';
    return '';
  }

  // ── state markup (loading / empty / error with retry) ──────────────────────

  var retries = {};
  var retrySeq = 0;

  /** HTML for a "Try again" button that runs `fn`. */
  function retryButton(fn, label) {
    var id = 'r' + (++retrySeq);
    retries[id] = fn;
    var keys = Object.keys(retries);
    if (keys.length > 60) delete retries[keys[0]];
    return '<button type="button" class="btn-outline ui-retry" onclick="QavaUI.retry(\'' + id + '\')">' +
      esc(label || 'Try again') + '</button>';
  }
  function retry(id) {
    var fn = retries[id];
    if (!fn) return;
    delete retries[id];
    try { fn(); } catch (e) { if (root.console) console.error(e); }
  }

  /** Inline error block: human message + optional Retry. `opts.retry` is a function. */
  function errorState(message, opts) {
    opts = opts || {};
    return '<div class="ui-state ui-state-error" role="alert">' +
      '<div class="ui-state-title">' + esc(opts.title || "Couldn't load this") + '</div>' +
      '<div class="ui-state-msg">' + esc(friendlyError(message, opts.fallback)) + '</div>' +
      (opts.retry ? retryButton(opts.retry, opts.retryLabel) : '') + '</div>';
  }
  /** Empty block that says what to do next. `opts.actionHtml` must already be safe HTML. */
  function emptyState(title, hint, opts) {
    opts = opts || {};
    return '<div class="ui-state ui-state-empty">' +
      '<div class="ui-state-title">' + esc(title) + '</div>' +
      (hint ? '<div class="ui-state-msg">' + esc(hint) + '</div>' : '') +
      (opts.actionHtml || '') + '</div>';
  }
  function loadingState(label) {
    return '<div class="ui-state ui-state-loading" role="status"><span class="ui-spinner" aria-hidden="true"></span>' +
      '<span>' + esc(label || 'Loading…') + '</span></div>';
  }

  // ── breadcrumb ─────────────────────────────────────────────────────────────
  // The one shared "where am I" component (docs/architecture/navigation/
  // 04-navigation-standards.md §2). Pure: returns an HTML string, the caller
  // inserts it, same contract as errorState/emptyState above.
  //
  //   QavaUI.renderBreadcrumb(segments, opts) -> HTML string ('' if < 2 segments)
  //
  //   segment = {
  //     label:          string, required, plain text (escaped here)
  //     onclick?:       raw inline JS, written by the CALLER (never from data);
  //                     any string argument inside it must be built with
  //                     jsArg(x) (portal.js), never '${escapeHtml(x)}'.
  //                     The kit appends nothing, so end with `return false`
  //                     yourself when the link is href="#".
  //     href?:          link target; only relative or http(s) URLs are kept
  //     disabled?:      true = rendered visible but inert (gate, don't hide:
  //                     a scoped account still sees the step, it just can't use it)
  //     disabledReason?: tooltip + screen-reader description for a disabled segment
  //     current?:       marks the current location. Trail: defaults to the last
  //                     segment and is always plain text. Steps: any segment.
  //     id?:            id for the segment's element (e.g. Studio's #st-crumb)
  //   }
  //   opts = {
  //     ariaLabel?: nav label, default 'Breadcrumb'
  //     variant?:   'trail' (default; "A / B / C" text trail)
  //                 'steps' (numbered step bar of buttons, e.g. the Release
  //                 assurance journey; current step gets aria-current="step")
  //     className?: extra classes on <nav> (e.g. 'st-crumbs', 'assurance-journey')
  //     id?:        id on <nav>, so a caller can re-render it in place
  //   }
  //
  // Trail markup keeps the `<a>` / `<i>/</i>` / `<b>` shape Studio's
  // .st-crumbs CSS already styles; steps markup keeps the `<button><span>N</span>`
  // shape .assurance-journey CSS already styles. Shared rules: .qv-crumbs /
  // .qv-steps in style.css.
  var crumbSeq = 0;
  function safeCrumbHref(url) {
    var u = String(url == null ? '' : url).trim();
    if (/^(https?:)?\/\//i.test(u) || /^[\/#?.]/.test(u) || !/^[a-z][a-z0-9+.\-]*:/i.test(u)) return u;
    return '#';
  }
  // onclick is caller-authored JS that already follows the jsArg() convention
  // (string args arrive attribute-escaped), so it is NOT run through esc() —
  // that would double-escape jsArg's &quot; and break the handler. Only a raw
  // double quote, which would end the attribute early, is neutralised.
  function crumbJs(js) { return String(js).replace(/"/g, '&quot;'); }
  function crumbReason(seg) {
    if (!seg.disabled || !seg.disabledReason) return { attrs: '', html: '' };
    var rid = 'qv-crumb-why-' + (++crumbSeq);
    return {
      attrs: ' title="' + esc(seg.disabledReason) + '" aria-describedby="' + rid + '"',
      html: '<span class="qv-sr-only" id="' + rid + '">' + esc(seg.disabledReason) + '</span>'
    };
  }
  function renderBreadcrumb(segments, opts) {
    opts = opts || {};
    var segs = (segments || []).filter(function (s) { return s && s.label != null && s.label !== ''; });
    if (segs.length < 2) return '';
    var steps = opts.variant === 'steps';
    var cls = (steps ? 'qv-steps' : 'qv-crumbs') + (opts.className ? ' ' + opts.className : '');
    var hasCurrent = segs.some(function (s) { return s.current; });
    var items = segs.map(function (seg, i) {
      var isLast = i === segs.length - 1;
      var isCurrent = seg.current || (!steps && !hasCurrent && isLast);
      var idAttr = seg.id ? ' id="' + esc(seg.id) + '"' : '';
      var label = esc(seg.label);
      var why = crumbReason(seg);
      var inner;
      if (steps) {
        var num = '<span aria-hidden="true">' + (i + 1) + '</span> ';
        if (isCurrent) {
          inner = '<button type="button" class="active" aria-current="step"' + idAttr + '>' + num + label + '</button>';
        } else if (seg.disabled) {
          inner = '<button type="button" disabled' + why.attrs + idAttr + '>' + num + label + '</button>' + why.html;
        } else {
          inner = '<button type="button"' + (seg.onclick ? ' onclick="' + crumbJs(seg.onclick) + '"' : '') + idAttr + '>' +
            num + label + '</button>';
        }
        return '<li>' + inner + '</li>';
      }
      if (isCurrent) {
        inner = '<b aria-current="page"' + idAttr + '>' + label + '</b>';
      } else if (seg.disabled) {
        inner = '<span class="qv-crumb-disabled" aria-disabled="true"' + why.attrs + idAttr + '>' + label + '</span>' + why.html;
      } else if (seg.onclick || seg.href) {
        inner = '<a href="' + esc(seg.href ? safeCrumbHref(seg.href) : '#') + '"' +
          (seg.onclick ? ' onclick="' + crumbJs(seg.onclick) + '"' : '') + idAttr + '>' + label + '</a>';
      } else {
        inner = '<span' + idAttr + '>' + label + '</span>';
      }
      return '<li>' + inner + (isLast ? '' : '<i aria-hidden="true">/</i>') + '</li>';
    });
    return '<nav class="' + esc(cls) + '"' + (opts.id ? ' id="' + esc(opts.id) + '"' : '') +
      ' aria-label="' + esc(opts.ariaLabel || 'Breadcrumb') + '"><ol>' + items.join('') + '</ol></nav>';
  }

  var api = {
    esc: esc,
    detailToText: detailToText,
    friendlyError: friendlyError,
    apiErrorMessage: apiErrorMessage,
    humanizeCode: humanizeCode,
    fileProblem: fileProblem,
    errorState: errorState,
    emptyState: emptyState,
    loadingState: loadingState,
    retryButton: retryButton,
    retry: retry,
    renderBreadcrumb: renderBreadcrumb
  };

  var doc = root.document;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (!doc) return;

  // ── toasts ─────────────────────────────────────────────────────────────────

  var MAX_TOASTS = 4;
  var TIMEOUTS = { success: 4500, info: 6000, warning: 9000, error: 11000 };
  var ICONS = { success: '✓', info: 'i', warning: '!', error: '×' };
  var lastToast = { key: '', at: 0 };

  function toastHost() {
    var host = doc.getElementById('qava-toasts');
    if (host) return host;
    host = doc.createElement('div');
    host.id = 'qava-toasts';
    host.className = 'ui-toasts';
    host.innerHTML =
      '<div class="ui-toast-group" id="qava-toasts-polite" role="status" aria-live="polite" aria-relevant="additions"></div>' +
      '<div class="ui-toast-group" id="qava-toasts-assertive" role="alert" aria-live="assertive" aria-relevant="additions"></div>';
    (doc.body || doc.documentElement).appendChild(host);
    return host;
  }

  /** showToast(message, kind = 'info', { title, timeout, sticky, actionLabel, onAction }) -> { close } */
  function showToast(message, kind, opts) {
    if (kind && typeof kind === 'object') { opts = kind; kind = opts.kind; }
    opts = opts || {};
    kind = TIMEOUTS[kind] ? kind : 'info';
    var text = friendlyError(message, '');
    if (!text && !opts.title) return { close: function () {} };
    var key = kind + '|' + (opts.title || '') + '|' + text;
    var now = Date.now();
    if (key === lastToast.key && now - lastToast.at < 1500) return { close: function () {} };
    lastToast = { key: key, at: now };

    toastHost();
    var group = doc.getElementById(kind === 'error' || kind === 'warning' ? 'qava-toasts-assertive' : 'qava-toasts-polite');
    var el = doc.createElement('div');
    el.className = 'ui-toast ui-toast-' + kind;
    el.innerHTML =
      '<span class="ui-toast-icon" aria-hidden="true">' + ICONS[kind] + '</span>' +
      '<div class="ui-toast-body">' +
        (opts.title ? '<div class="ui-toast-title">' + esc(opts.title) + '</div>' : '') +
        (text ? '<div class="ui-toast-msg">' + esc(text) + '</div>' : '') +
      '</div>' +
      (opts.actionLabel ? '<button type="button" class="ui-toast-action">' + esc(opts.actionLabel) + '</button>' : '') +
      '<button type="button" class="ui-toast-close" aria-label="Dismiss notification">×</button>';
    group.appendChild(el);

    var all = doc.querySelectorAll('#qava-toasts .ui-toast');
    for (var i = 0; i < all.length - MAX_TOASTS; i++) all[i].remove();

    var timer = null;
    function close() {
      if (timer) { clearTimeout(timer); timer = null; }
      if (el.parentNode) el.remove();
    }
    function arm(ms) { if (opts.sticky) return; if (timer) clearTimeout(timer); timer = setTimeout(close, ms); }
    arm(opts.timeout || TIMEOUTS[kind]);
    el.addEventListener('mouseenter', function () { if (timer) { clearTimeout(timer); timer = null; } });
    el.addEventListener('mouseleave', function () { arm(2500); });
    el.addEventListener('focusin', function () { if (timer) { clearTimeout(timer); timer = null; } });
    el.querySelector('.ui-toast-close').addEventListener('click', close);
    var act = el.querySelector('.ui-toast-action');
    if (act) act.addEventListener('click', function () { try { if (opts.onAction) opts.onAction(); } finally { close(); } });
    return { close: close };
  }

  // ── dialogs (confirm / prompt) ─────────────────────────────────────────────

  var dialogSeq = 0;
  var dialogQueue = Promise.resolve();

  function buildDialog(spec) {
    var id = 'ui-dlg-' + (++dialogSeq);
    var overlay = doc.createElement('div');
    overlay.className = 'modal-overlay ui-dialog';
    overlay.setAttribute('role', spec.danger ? 'alertdialog' : 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-labelledby', id + '-title');
    overlay.setAttribute('aria-describedby', id + '-msg');
    var box = doc.createElement('div');
    box.className = 'modal-box ui-dialog-box';
    var header = doc.createElement('div');
    header.className = 'modal-header';
    var title = doc.createElement('div');
    title.className = 'modal-title';
    title.id = id + '-title';
    title.textContent = spec.title;
    header.appendChild(title);
    var body = doc.createElement('div');
    body.className = 'modal-body';
    var msg = doc.createElement('div');
    msg.id = id + '-msg';
    msg.className = 'ui-dialog-msg';
    String(spec.message || '').split('\n').forEach(function (line) {
      if (!line.trim()) return;
      var p = doc.createElement('p');
      p.textContent = line;
      msg.appendChild(p);
    });
    body.appendChild(msg);
    var input = null;
    if (spec.prompt) {
      var label = doc.createElement('label');
      label.className = 'field-label';
      label.setAttribute('for', id + '-input');
      label.textContent = spec.inputLabel || 'Your answer';
      input = doc.createElement(spec.multiline ? 'textarea' : 'input');
      input.id = id + '-input';
      input.className = 'field-input';
      if (!spec.multiline) input.type = 'text';
      if (spec.multiline) input.rows = 3;
      input.placeholder = spec.placeholder || '';
      input.value = spec.defaultValue || '';
      input.setAttribute('data-autofocus', '');
      var err = doc.createElement('div');
      err.className = 'field-error hidden';
      err.id = id + '-err';
      err.setAttribute('role', 'alert');
      body.appendChild(label);
      body.appendChild(input);
      body.appendChild(err);
    }
    var footer = doc.createElement('div');
    footer.className = 'modal-footer';
    var cancel = doc.createElement('button');
    cancel.type = 'button';
    cancel.className = 'btn-outline';
    cancel.setAttribute('data-dialog-cancel', '');
    cancel.textContent = spec.cancelLabel || 'Cancel';
    var ok = doc.createElement('button');
    ok.type = 'button';
    ok.className = spec.danger ? 'btn-danger' : 'btn-primary';
    ok.textContent = spec.confirmLabel || 'OK';
    // A destructive confirmation starts on Cancel so a stray Enter cannot confirm it.
    (spec.danger ? cancel : ok).setAttribute('data-autofocus', '');
    footer.appendChild(cancel);
    footer.appendChild(ok);
    box.appendChild(header);
    box.appendChild(body);
    box.appendChild(footer);
    overlay.appendChild(box);
    return { overlay: overlay, input: input, ok: ok, cancel: cancel, err: input ? body.querySelector('.field-error') : null };
  }

  function runDialog(spec) {
    var result = dialogQueue.then(function () {
      return new Promise(function (resolve) {
        var d = buildDialog(spec);
        var settled = false;
        function done(value) {
          if (settled) return;
          settled = true;
          d.overlay.classList.add('hidden'); // lets the focus manager return focus
          setTimeout(function () { d.overlay.remove(); }, 0);
          resolve(value);
        }
        d.cancel.addEventListener('click', function () { done(spec.prompt ? null : false); });
        d.ok.addEventListener('click', function () {
          if (spec.prompt) {
            var v = d.input.value;
            if (spec.required && !String(v).trim()) {
              d.err.textContent = spec.requiredMessage || 'Please enter a value.';
              d.err.classList.remove('hidden');
              d.input.setAttribute('aria-invalid', 'true');
              d.input.setAttribute('aria-describedby', d.err.id);
              d.input.focus();
              return;
            }
            done(v);
          } else done(true);
        });
        d.overlay.addEventListener('mousedown', function (e) { if (e.target === d.overlay) done(spec.prompt ? null : false); });
        if (d.input && !spec.multiline) {
          d.input.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); d.ok.click(); } });
        }
        // Observed by the focus manager below: it focuses [data-autofocus], traps Tab, handles Esc.
        (doc.body || doc.documentElement).appendChild(d.overlay);
      });
    });
    dialogQueue = result.catch(function () { /* one failed dialog must not block the next */ });
    return result;
  }

  /** uiConfirm('Delete this?') or uiConfirm({title, message, confirmLabel, cancelLabel, danger}) -> Promise<boolean> */
  function uiConfirm(messageOrSpec, maybeSpec) {
    var spec = typeof messageOrSpec === 'object' && messageOrSpec ? messageOrSpec : Object.assign({}, maybeSpec, { message: messageOrSpec });
    return runDialog({
      title: spec.title || 'Please confirm',
      message: spec.message || '',
      confirmLabel: spec.confirmLabel || 'Confirm',
      cancelLabel: spec.cancelLabel || 'Cancel',
      danger: !!spec.danger
    });
  }

  /** uiPrompt({title, message, inputLabel, placeholder, defaultValue, multiline, required}) -> Promise<string|null> */
  function uiPrompt(messageOrSpec, maybeSpec) {
    var spec = typeof messageOrSpec === 'object' && messageOrSpec ? messageOrSpec : Object.assign({}, maybeSpec, { message: messageOrSpec });
    return runDialog({
      title: spec.title || 'Add a note',
      message: spec.message || '',
      inputLabel: spec.inputLabel,
      placeholder: spec.placeholder,
      defaultValue: spec.defaultValue,
      multiline: !!spec.multiline,
      required: !!spec.required,
      requiredMessage: spec.requiredMessage,
      confirmLabel: spec.confirmLabel || 'Save',
      cancelLabel: spec.cancelLabel || 'Cancel',
      prompt: true
    });
  }

  // ── field-level errors ─────────────────────────────────────────────────────

  function resolveEl(elOrId) { return typeof elOrId === 'string' ? doc.getElementById(elOrId) : elOrId; }

  /** Shows `message` directly under the field, marks it invalid, focuses it. Clears itself on input. */
  function fieldError(elOrId, message, opts) {
    var el = resolveEl(elOrId);
    if (!el) { showToast(message, 'warning'); return null; }
    clearFieldError(el);
    var anchor = el.closest('.api-key-row, .input-with-toggle') || el;
    var msgEl = doc.createElement('div');
    msgEl.className = 'field-error';
    msgEl.id = (el.id || 'field') + '-error-' + (++dialogSeq);
    msgEl.setAttribute('role', 'alert');
    msgEl.textContent = message;
    anchor.insertAdjacentElement('afterend', msgEl);
    el.setAttribute('aria-invalid', 'true');
    var prev = el.getAttribute('aria-describedby');
    el.setAttribute('data-prev-describedby', prev || '');
    el.setAttribute('aria-describedby', (prev ? prev + ' ' : '') + msgEl.id);
    el.__qvFieldErr = msgEl;
    var clear = function () { clearFieldError(el); el.removeEventListener('input', clear); el.removeEventListener('change', clear); };
    el.addEventListener('input', clear);
    el.addEventListener('change', clear);
    if (!opts || opts.focus !== false) {
      try { el.focus({ preventScroll: false }); } catch (e) { /* not focusable */ }
      if (el.scrollIntoView) el.scrollIntoView({ block: 'center', behavior: 'auto' });
    }
    return msgEl;
  }
  function clearFieldError(elOrId) {
    var el = resolveEl(elOrId);
    if (!el) return;
    if (el.__qvFieldErr) { el.__qvFieldErr.remove(); el.__qvFieldErr = null; }
    el.removeAttribute('aria-invalid');
    if (el.hasAttribute('data-prev-describedby')) {
      var prev = el.getAttribute('data-prev-describedby');
      if (prev) el.setAttribute('aria-describedby', prev); else el.removeAttribute('aria-describedby');
      el.removeAttribute('data-prev-describedby');
    }
  }

  // ── small GET cache (de-duplicates identical fetches) ──────────────────────

  var cache = {};
  /** cachedJson(url, { ttlMs = 30000, force = false }) -> Promise<parsed JSON>. Uses the global _apiFetch.
   *  Concurrent callers share one request. Failures are never cached. */
  function cachedJson(url, opts) {
    opts = opts || {};
    var ttl = opts.ttlMs == null ? 30000 : opts.ttlMs;
    var hit = cache[url];
    var now = Date.now();
    if (!opts.force && hit && (hit.pending || now - hit.at < ttl)) return hit.pending || Promise.resolve(hit.data);
    var fetcher = root._apiFetch || root.fetch.bind(root);
    var pending = fetcher(url).then(function (res) {
      if (!res.ok) { var err = new Error('Request failed (' + res.status + ')'); err.status = res.status; throw err; }
      return res.json();
    }).then(function (data) {
      cache[url] = { at: Date.now(), data: data, pending: null };
      return data;
    }, function (err) {
      if (cache[url] && cache[url].pending === pending) delete cache[url];
      throw err;
    });
    cache[url] = { at: now, data: hit ? hit.data : undefined, pending: pending };
    return pending;
  }
  /** Drop cached entries whose url starts with `prefix` (all entries when omitted). */
  function invalidateCache(prefix) {
    Object.keys(cache).forEach(function (k) { if (!prefix || k.indexOf(prefix) === 0) delete cache[k]; });
  }

  // ── dialog focus management (applies to every existing modal / drawer) ─────

  var DIALOG_SEL = '.modal-overlay, .tc-modal-overlay, .product-command-overlay, .crv-drawer, .fa-drawer, [role="dialog"], [role="alertdialog"]';
  var FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"]), [contenteditable="true"]';
  var CLOSE_SEL = '[data-dialog-cancel], [data-dismiss], [aria-label="Close"], [aria-label^="Close"], .modal-close, .tc-modal-close-btn, .assurance-inspector-close, .crv-drawer-close, .fa-drawer-close';
  var openDialogs = [];
  var uid = 0;

  function isShown(el) {
    if (!el || !el.isConnected) return false;
    if (el.classList.contains('hidden') || el.hasAttribute('hidden')) return false;
    var cs = root.getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden';
  }
  function visibleFocusables(scope) {
    return Array.prototype.filter.call(scope.querySelectorAll(FOCUSABLE), function (n) {
      return n.getClientRects().length > 0 && root.getComputedStyle(n).visibility !== 'hidden';
    });
  }
  function decorateDialog(el) {
    if (!el.getAttribute('role')) el.setAttribute('role', 'dialog');
    if (!el.hasAttribute('aria-modal')) el.setAttribute('aria-modal', 'true');
    if (!el.hasAttribute('aria-label') && !el.hasAttribute('aria-labelledby')) {
      var h = el.querySelector('.modal-title, .tc-modal-title, .card-title, h1, h2, h3, [class*="title"], strong');
      if (h && h.textContent.trim()) {
        if (!h.id) h.id = 'ui-dlg-title-' + (++uid);
        el.setAttribute('aria-labelledby', h.id);
      }
    }
  }
  function focusInto(el) {
    var target = el.querySelector('[data-autofocus]');
    if (!target || !isShown(target)) {
      var items = visibleFocusables(el);
      target = items.filter(function (n) { return /^(INPUT|SELECT|TEXTAREA)$/.test(n.tagName); })[0] ||
               items.filter(function (n) { return n.classList.contains('btn-primary'); })[0] || items[0];
    }
    if (!target) { el.setAttribute('tabindex', '-1'); target = el; }
    try { target.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
  }
  function openDialog(el) {
    if (el.parentElement && el.parentElement.closest(DIALOG_SEL)) return; // inner part of another dialog
    openDialogs.push(el);
    el.__qvReturnFocus = doc.activeElement && !el.contains(doc.activeElement) ? doc.activeElement : null;
    decorateDialog(el);
    setTimeout(function () { if (openDialogs.indexOf(el) !== -1 && !el.contains(doc.activeElement)) focusInto(el); }, 0);
  }
  function closeDialog(el) {
    var i = openDialogs.indexOf(el);
    if (i === -1) return;
    openDialogs.splice(i, 1);
    var back = el.__qvReturnFocus;
    el.__qvReturnFocus = null;
    if (back && back.isConnected && typeof back.focus === 'function' && !openDialogs.some(function (d) { return d.contains(back); })) {
      try { back.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
    }
  }
  function syncDialog(el) {
    var shown = isShown(el);
    var idx = openDialogs.indexOf(el);
    if (shown && idx === -1) openDialog(el);
    else if (!shown && idx !== -1) closeDialog(el);
  }
  function topDialog() {
    for (var i = openDialogs.length - 1; i >= 0; i--) {
      if (isShown(openDialogs[i])) return openDialogs[i];
      closeDialog(openDialogs[i]);
    }
    return null;
  }
  function dismissDialog(el) {
    var btn = el.querySelector(CLOSE_SEL);
    if (btn) { btn.click(); return true; }
    var oc = el.getAttribute('onclick') || '';
    if (/event\.target\s*===\s*this/.test(oc)) { el.click(); return true; }
    el.classList.add('hidden');
    return true;
  }
  function onDialogKeydown(e) {
    var dlg = topDialog();
    if (!dlg) return;
    if (e.key === 'Escape' && !e.defaultPrevented) {
      if (dismissDialog(dlg)) e.preventDefault();
    } else if (e.key === 'Tab') {
      var items = visibleFocusables(dlg);
      if (!items.length) { e.preventDefault(); dlg.setAttribute('tabindex', '-1'); dlg.focus(); return; }
      var first = items[0], last = items[items.length - 1], active = doc.activeElement;
      if (!dlg.contains(active)) { e.preventDefault(); first.focus(); }
      else if (e.shiftKey && active === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && active === last) { e.preventDefault(); first.focus(); }
    }
  }

  // ── keyboard + naming support for click-only elements ──────────────────────

  var CLICKABLE_SEL = '[onclick]:not(button):not(input):not(select):not(textarea):not(summary):not(label):not([tabindex]):not([role])';
  var INTERACTIVE_INSIDE = 'a[href], button, input, select, textarea, [tabindex]';

  function enhanceClickable(el) {
    var tag = el.tagName;
    if (tag === 'HTML' || tag === 'BODY') return;
    if (/scrim|overlay|backdrop/i.test(typeof el.className === 'string' ? el.className : '')) return; // click-away layers are not controls
    // Rows, cells and list items keep their structural role (a role="button" there would
    // break table/list semantics); they only become focusable and Enter-activatable.
    if (tag === 'TR' || tag === 'TD' || tag === 'TH' || tag === 'LI') { el.setAttribute('tabindex', '0'); el.setAttribute('data-kbd', '1'); return; }
    if (tag === 'A') {
      if (el.hasAttribute('href')) return; // already focusable
      el.setAttribute('tabindex', '0');
      el.setAttribute('role', el.classList.contains('nav-item') ? 'link' : 'button');
      el.setAttribute('data-kbd', '1');
      return;
    }
    // A wrapper that only forwards clicks to real controls inside it: leave it alone.
    if (el.querySelector(INTERACTIVE_INSIDE)) return;
    el.setAttribute('tabindex', '0');
    el.setAttribute('role', 'button');
    el.setAttribute('data-kbd', '1');
  }

  var CLOSE_GLYPH = /^[\s×✕✖✗✘xX]+$/;
  function nameControls(scope) {
    var els = scope.querySelectorAll ? scope.querySelectorAll('button, input, select, textarea') : [];
    for (var i = 0; i < els.length; i++) {
      var n = els[i];
      if (n.hasAttribute('aria-label') || n.hasAttribute('aria-labelledby')) continue;
      if (n.tagName === 'BUTTON') {
        var t = (n.textContent || '').trim();
        if (t && CLOSE_GLYPH.test(t) && t.length <= 2) n.setAttribute('aria-label', 'Close');
        else if (!t && !n.querySelector('img[alt]') && n.getAttribute('title')) n.setAttribute('aria-label', n.getAttribute('title'));
        continue;
      }
      if (n.type === 'hidden' || n.type === 'checkbox' && n.closest('label') || n.type === 'radio' && n.closest('label')) continue;
      if (n.labels && n.labels.length) continue;
      var name = n.getAttribute('title') || n.getAttribute('placeholder') || '';
      if (!name) {
        // Only trust a label when its wrapper holds exactly one (otherwise it could be a neighbour's).
        var group = n.closest('.field-group, .tg-group, .auth-field, div');
        var labs = group ? group.querySelectorAll('label, .field-label') : [];
        name = labs.length === 1 ? (labs[0].textContent || '').replace(/\s+/g, ' ').trim() : '';
      }
      if (!name && n.tagName === 'SELECT' && n.options && n.options.length) {
        // A filter dropdown whose first option reads "All Modules" / "Select a project…" is its own label.
        var first = (n.options[0].text || '').replace(/\s+/g, ' ').trim();
        if (/^(all|any|select|choose|filter)\b/i.test(first)) name = /^all\s/i.test(first) ? first.replace(/^all\s+/i, '') + ' filter' : first;
      }
      if (name) n.setAttribute('aria-label', name.slice(0, 120));
    }
  }

  /** Progress bars are styled divs whose width is set from JS: expose them as progressbars and
   *  announce their status line politely. Called for new subtrees and on style changes. */
  var PROGRESS_SEL = '[id$="-progress-bar"], .progress-fill';
  function syncProgress(el) {
    if (el.getAttribute('role') !== 'progressbar') {
      el.setAttribute('role', 'progressbar');
      el.setAttribute('aria-valuemin', '0');
      el.setAttribute('aria-valuemax', '100');
      if (!el.hasAttribute('aria-label')) el.setAttribute('aria-label', 'Progress');
    }
    var w = parseFloat(el.style && el.style.width);
    if (!isNaN(w)) el.setAttribute('aria-valuenow', String(Math.round(w)));
  }
  function markStatusLines(scope) {
    var els = scope.querySelectorAll ? scope.querySelectorAll('[id$="-progress-msg"]') : [];
    for (var i = 0; i < els.length; i++) if (!els[i].hasAttribute('aria-live')) els[i].setAttribute('aria-live', 'polite');
  }

  function onKbdKeydown(e) {
    if ((e.key !== 'Enter' && e.key !== ' ') || e.defaultPrevented) return;
    var t = e.target;
    if (!t || t.nodeType !== 1 || t.getAttribute('data-kbd') !== '1') return;
    if (e.key === ' ' && t.getAttribute('role') === 'link') return; // links activate on Enter only
    e.preventDefault();
    t.click();
  }

  // ── small-screen navigation drawer ─────────────────────────────────────────

  function setupNavDrawer() {
    var sidebar = doc.querySelector('nav.sidebar');
    if (!sidebar || doc.getElementById('qava-nav-toggle')) return;
    if (!sidebar.id) sidebar.id = 'qava-sidebar';
    if (!sidebar.getAttribute('aria-label')) sidebar.setAttribute('aria-label', 'Main navigation');
    var btn = doc.createElement('button');
    btn.type = 'button';
    btn.id = 'qava-nav-toggle';
    btn.className = 'ui-nav-toggle';
    btn.setAttribute('aria-controls', sidebar.id);
    btn.setAttribute('aria-expanded', 'false');
    btn.setAttribute('aria-label', 'Open navigation menu');
    var MENU_SVG = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>';
    var CLOSE_SVG = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><line x1="5" y1="5" x2="19" y2="19"/><line x1="19" y1="5" x2="5" y2="19"/></svg>';
    btn.innerHTML = MENU_SVG;
    var scrim = doc.createElement('div');
    scrim.id = 'qava-nav-scrim';
    scrim.className = 'ui-nav-scrim';
    doc.body.appendChild(btn);
    doc.body.appendChild(scrim);

    function setOpen(open) {
      doc.body.classList.toggle('nav-open', open);
      btn.setAttribute('aria-expanded', open ? 'true' : 'false');
      btn.setAttribute('aria-label', open ? 'Close navigation menu' : 'Open navigation menu');
      btn.innerHTML = open ? CLOSE_SVG : MENU_SVG;
      if (open) {
        var first = sidebar.querySelector('.nav-item:not(.hidden)');
        if (first) first.focus();
      }
    }
    btn.addEventListener('click', function () { setOpen(!doc.body.classList.contains('nav-open')); });
    scrim.addEventListener('click', function () { setOpen(false); btn.focus(); });
    sidebar.addEventListener('click', function (e) {
      if (doc.body.classList.contains('nav-open') && e.target.closest && e.target.closest('.nav-item')) setOpen(false);
    });
    doc.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && doc.body.classList.contains('nav-open') && !e.defaultPrevented) { setOpen(false); btn.focus(); }
    });
    var mq = root.matchMedia ? root.matchMedia('(max-width: 820px)') : null;
    if (mq && mq.addEventListener) mq.addEventListener('change', function () { if (!mq.matches) setOpen(false); });
  }

  // ── wire everything up ─────────────────────────────────────────────────────

  var pendingEnhance = new Set();
  var enhanceTimer = null;
  function flushEnhance() {
    enhanceTimer = null;
    pendingEnhance.forEach(function (node) {
      if (!node.isConnected) return;
      if (node.matches && node.matches(CLICKABLE_SEL)) enhanceClickable(node);
      if (node.querySelectorAll) {
        var found = node.querySelectorAll(CLICKABLE_SEL);
        for (var i = 0; i < found.length; i++) enhanceClickable(found[i]);
        nameControls(node);
        var bars = node.querySelectorAll(PROGRESS_SEL);
        for (var b = 0; b < bars.length; b++) syncProgress(bars[b]);
        markStatusLines(node);
      }
    });
    pendingEnhance.clear();
  }
  var SKIP_TAGS = { TR: 1, TD: 1, TH: 1, LI: 1, OPTION: 1, SPAN: 1, A: 1, TBODY: 1, THEAD: 1 };

  function init() {
    doc.addEventListener('keydown', onDialogKeydown);
    doc.addEventListener('keydown', onKbdKeydown);
    setupNavDrawer();
    toastHost();
    pendingEnhance.add(doc.body);
    flushEnhance();

    var mo = new root.MutationObserver(function (records) {
      var touched = new Set();
      var queued = false;
      for (var r = 0; r < records.length; r++) {
        var rec = records[r];
        if (rec.type === 'attributes') {
          if (rec.attributeName === 'onclick' && rec.target.matches && rec.target.matches(CLICKABLE_SEL)) { pendingEnhance.add(rec.target); queued = true; }
          else if (rec.attributeName === 'style' && rec.target.matches && rec.target.matches(PROGRESS_SEL)) syncProgress(rec.target);
          else if (rec.target.matches && rec.target.matches(DIALOG_SEL)) touched.add(rec.target);
          continue;
        }
        for (var a = 0; a < rec.addedNodes.length; a++) {
          var n = rec.addedNodes[a];
          if (n.nodeType !== 1) continue;
          if (n.matches(DIALOG_SEL)) touched.add(n);
          if (!SKIP_TAGS[n.tagName] && n.querySelectorAll) n.querySelectorAll(DIALOG_SEL).forEach(function (d) { touched.add(d); });
          pendingEnhance.add(n);
          queued = true;
        }
        for (var m = 0; m < rec.removedNodes.length; m++) {
          var rn = rec.removedNodes[m];
          if (rn.nodeType === 1 && openDialogs.indexOf(rn) !== -1) closeDialog(rn);
        }
      }
      touched.forEach(syncDialog);
      if (queued && !enhanceTimer) enhanceTimer = setTimeout(flushEnhance, 30);
    });
    mo.observe(doc.documentElement, {
      subtree: true, childList: true, attributes: true, attributeFilter: ['class', 'hidden', 'style', 'onclick']
    });
    // Dialogs that were already visible when the kit loaded.
    doc.querySelectorAll(DIALOG_SEL).forEach(syncDialog);
  }

  Object.assign(api, {
    showToast: showToast,
    uiConfirm: uiConfirm,
    uiPrompt: uiPrompt,
    fieldError: fieldError,
    clearFieldError: clearFieldError,
    cachedJson: cachedJson,
    invalidateCache: invalidateCache,
    _state: { openDialogs: openDialogs }
  });
  root.QavaUI = api;
  root.showToast = showToast;
  root.uiConfirm = uiConfirm;
  root.uiPrompt = uiPrompt;
  root.friendlyError = friendlyError;

  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', init);
  else init();
})(typeof window !== 'undefined' ? window : globalThis);
