// QAVA unified project context (navigation roadmap Stage A, Decision 4 of
// docs/architecture/navigation/02-proposed-information-architecture.md).
//
// The topbar switcher <select id="product-project-context"> is the ONE project
// context for the whole portal. This module is the contract around it:
//
//   QavaProjectContext.get()                  -> current project id (int) or null ("All projects")
//   QavaProjectContext.set(id, {source})      -> select it, remember it, notify; returns the id applied
//   QavaProjectContext.subscribe(fn)          -> fn({projectId, previousProjectId, source}); returns unsubscribe
//   document 'qava:project-change' event      -> same payload in event.detail
//   QavaProjectContext.validate(id, visible)  -> id if it is one of the visible ids, else null
//   QavaProjectContext.resolve(opts)          -> topbar -> remembered -> first visible -> null (doc 04 §5.1/5.5)
//
// Full contract, precedence and migration notes:
// docs/architecture/navigation/07-project-context-contract.md
//
// It only SELECTS among projects the server already returned for this account
// (/api/copilot/projects). It never grants access: every project-scoped route
// re-checks visibility server-side. Nothing here goes into a URL, and only a
// project id is persisted (never a token), keyed per signed-in user.
(function () {
  'use strict';

  var SELECT_ID = 'product-project-context';
  var EVENT = 'qava:project-change';
  var STORAGE_PREFIX = 'qava.projectContext.u';

  var _last = null;        // last project id this module notified (or initialised to)
  var _userId = null;      // set by reset({userId}); falls back to portal.js's _currentUserId
  var _bound = null;       // the select element whose 'change' we listen to

  function toId(v) {
    if (v === null || v === undefined || v === '') return null;
    var s = String(v).trim();
    if (!/^[0-9]+$/.test(s)) return null;  // "", "__new__", junk -> not a project
    var n = parseInt(s, 10);
    return n > 0 ? n : null;
  }

  function selectEl() {
    var el = (typeof document !== 'undefined' && document.getElementById) ? document.getElementById(SELECT_ID) : null;
    if (el && el !== _bound) bind(el);
    return el;
  }

  function optionIds(el) {
    var ids = [];
    if (!el || !el.options) return ids;
    for (var i = 0; i < el.options.length; i++) {
      var id = toId(el.options[i].value);
      if (id !== null) ids.push(id);
    }
    return ids;
  }

  function currentUserId() {
    if (_userId !== null) return _userId;
    try {
      // portal.js declares `let _currentUserId` at top level (shared global scope).
      // eslint-disable-next-line no-undef
      if (typeof _currentUserId !== 'undefined' && _currentUserId !== null) return _currentUserId;
    } catch (e) { /* not defined yet */ }
    return null;
  }

  function storageKey() {
    var uid = currentUserId();
    // No identity -> no persistence, so one account can never inherit another's choice.
    return (uid === null || uid === undefined || uid === '') ? null : STORAGE_PREFIX + String(uid);
  }

  function remember(id) {
    var key = storageKey();
    if (!key) return;
    try {
      if (id === null) localStorage.removeItem(key);
      else localStorage.setItem(key, String(id));
    } catch (e) { /* storage blocked (private window, policy) — context still works in memory */ }
  }

  function remembered() {
    var key = storageKey();
    if (!key) return null;
    try { return toId(localStorage.getItem(key)); } catch (e) { return null; }
  }

  function notify(projectId, source) {
    if (projectId === _last) return false;  // de-duplicate: nothing changed
    var previous = _last;
    _last = projectId;
    var detail = { projectId: projectId, previousProjectId: previous, source: source || 'api' };
    try {
      var ev;
      if (typeof CustomEvent === 'function') ev = new CustomEvent(EVENT, { detail: detail });
      else { ev = document.createEvent('CustomEvent'); ev.initCustomEvent(EVENT, false, false, detail); }
      document.dispatchEvent(ev);
    } catch (e) {
      if (typeof console !== 'undefined') console.warn('[project-context] notify failed', e);
    }
    return true;
  }

  function onSelectChange() {
    var el = _bound;
    if (!el) return;
    // "__new__" is the "+ New project…" action, not a project: product-shell.js
    // handles it and puts the previous value back through set(), so ignore it here.
    if (el.value === '__new__') return;
    var id = toId(el.value);
    remember(id);
    notify(id, 'topbar');
  }

  function bind(el) {
    if (_bound && _bound.removeEventListener) _bound.removeEventListener('change', onSelectChange);
    _bound = el;
    if (el.addEventListener) el.addEventListener('change', onSelectChange);
    if (_last === null) _last = toId(el.value);
  }

  function validate(id, visibleIds) {
    var n = toId(id);
    if (n === null || !visibleIds) return null;
    for (var i = 0; i < visibleIds.length; i++) if (toId(visibleIds[i]) === n) return n;
    return null;
  }

  // doc 04 §5.1 precedence (mirrors studio.js:207-211): topbar value if visible,
  // else the remembered value if visible, else the first visible project, else null.
  // Every option defaults to the live state; pass any of them to override.
  function resolve(opts) {
    opts = opts || {};
    var visible = opts.visibleIds || optionIds(selectEl());
    var topbar = ('topbar' in opts) ? opts.topbar : get();
    var saved = ('remembered' in opts) ? opts.remembered : remembered();
    var hit = validate(topbar, visible);
    if (hit !== null) return hit;
    hit = validate(saved, visible);
    if (hit !== null) return hit;
    return visible.length ? toId(visible[0]) : null;
  }

  function get() {
    var el = selectEl();
    if (el) return toId(el.value);
    return _last;
  }

  // Select a project. An id that is not one of the switcher's options is an
  // invalid/stale reference (deleted, membership revoked): per doc 04 §5.5 it
  // falls back to the first visible project, or null ("All projects") when none.
  // Never fires the select's 'change' event — that one is the user's pick and
  // navigates (product-shell.js); programmatic selection must not.
  function set(id, options) {
    var source = (options && options.source) || 'api';
    var el = selectEl();
    var want = toId(id);
    if (el) {
      var visible = optionIds(el);
      if (want !== null && validate(want, visible) === null) want = visible.length ? visible[0] : null;
      el.value = want === null ? '' : String(want);
    }
    remember(want);
    notify(want, source);
    return want;
  }

  function subscribe(fn) {
    if (typeof fn !== 'function') return function () {};
    var handler = function (e) {
      try { fn(e.detail); } catch (err) { if (typeof console !== 'undefined') console.warn('[project-context] subscriber failed', err); }
    };
    document.addEventListener(EVENT, handler);
    return function unsubscribe() { document.removeEventListener(EVENT, handler); };
  }

  // Reconcile after code wrote the select directly (e.g. studio.js's
  // stSyncTopbarProject, until it migrates to set()). Notifies only on a real change.
  function sync(options) {
    var id = get();
    remember(id);
    return notify(id, (options && options.source) || 'sync');
  }

  // Called by portal.js's _onAuthSuccess after it resets the switcher to
  // "All projects": switch the persistence key to the new account and drop the
  // previous account's in-memory selection (notifying subscribers that the
  // context is now null, so nothing keeps rendering the old account's project).
  function reset(options) {
    var uid = options && options.userId;
    _userId = (uid === undefined || uid === null || uid === '') ? null : uid;
    var el = selectEl();
    notify(el ? toId(el.value) : null, 'auth');
  }

  var api = {
    EVENT: EVENT,
    get: get,
    set: set,
    subscribe: subscribe,
    validate: validate,
    resolve: resolve,
    remembered: remembered,
    visibleIds: function () { return optionIds(selectEl()); },
    sync: sync,
    reset: reset,
  };
  if (Object.freeze) Object.freeze(api);
  window.QavaProjectContext = api;

  // The switcher is in the static markup above this script, so bind now; any
  // later call also binds lazily (selectEl) if the element appears afterwards.
  selectEl();
})();
