// Node-side checks for the portal SPA's pure helpers (no browser, no DOM).
// Run by tests/test_portal_ui_review.py, which asserts on the JSON printed here.
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..', '..');
const kit = require(path.join(ROOT, 'static', 'ui-kit.js'));
const portal = fs.readFileSync(path.join(ROOT, 'static', 'portal.js'), 'utf8');

/** Source text of `function name(...) { ... }` (brace matched), starting at its declaration. */
function functionSource(name) {
  const start = portal.indexOf('function ' + name + '(');
  if (start < 0) throw new Error('function not found: ' + name);
  let i = portal.indexOf('{', start);
  let depth = 0;
  for (; i < portal.length; i++) {
    if (portal[i] === '{') depth++;
    else if (portal[i] === '}') { depth--; if (depth === 0) return portal.slice(start, i + 1); }
  }
  throw new Error('unbalanced: ' + name);
}
function between(startMarker, endMarker) {
  const a = portal.indexOf(startMarker);
  const b = portal.indexOf(endMarker, a);
  if (a < 0 || b < 0) throw new Error('markers not found: ' + startMarker);
  return portal.slice(a, b);
}

const out = {};

// ── ui-kit pure helpers ──────────────────────────────────────────────────────
out.friendly = {
  network: kit.friendlyError(new Error('Failed to fetch')),
  loadFailed: kit.friendlyError(new Error('Load failed')),
  jsonBody: kit.friendlyError(new SyntaxError("Unexpected token '<', \"<html>\" is not valid JSON")),
  emptyObject: kit.friendlyError({}),
  objectString: kit.friendlyError('[object Object]'),
  nullValue: kit.friendlyError(null),
  customFallback: kit.friendlyError(undefined, 'Nope'),
  emptyFallback: kit.friendlyError({}, ''),
  abort: kit.friendlyError(Object.assign(new Error('x'), { name: 'AbortError' })),
  plain: kit.friendlyError(new Error('Select at least one test case.')),
  traceback: kit.friendlyError('Traceback (most recent call last):\n  File "/srv/app.py", line 10, in x\nValueError'),
  long: kit.friendlyError('word '.repeat(200)).length,
  pydantic: kit.friendlyError({ detail: [{ loc: ['body', 'email'], msg: 'field required' }, { loc: ['body', 'password'], msg: 'too short' }] }),
  detailObject: kit.friendlyError({ detail: { message: 'Quota exceeded' } }),
};
out.apiError = {
  s500: kit.apiErrorMessage(500, { detail: 'Traceback boom internal' }),
  s404: kit.apiErrorMessage(404, {}),
  s400: kit.apiErrorMessage(400, { detail: 'Pick a project first' }),
  s429: kit.apiErrorMessage(429, null),
  s422: kit.apiErrorMessage(422, { detail: [{ loc: ['body', 'x'], msg: 'bad' }] }),
  fallback: kit.apiErrorMessage(418, null, 'Teapot'),
};
out.humanize = {
  known: kit.humanizeCode('UNKNOWN_REQUIRES_REVIEW'),
  unknown: kit.humanizeCode('SOME_NEW_CODE'),
  empty: kit.humanizeCode(null),
};
out.fileProblem = {
  ok: kit.fileProblem({ name: 'a.pdf', size: 1024 }, ['.pdf'], 150),
  type: kit.fileProblem({ name: 'a.exe', size: 1024 }, ['.pdf', '.docx'], 150),
  size: kit.fileProblem({ name: 'big.pdf', size: 151 * 1024 * 1024 }, ['.pdf'], 150),
  empty: kit.fileProblem({ name: 'e.pdf', size: 0 }, ['.pdf'], 150),
  none: kit.fileProblem(null, ['.pdf'], 150),
  noExt: kit.fileProblem({ name: 'README', size: 10 }, ['.pdf'], 150),
};
out.markup = {
  error: kit.errorState('Boom <script>alert(1)</script>', { title: 'T', retry: function () {} }),
  errorNoRetry: kit.errorState('x'),
  empty: kit.emptyState('Nothing here', 'Do <b>this</b>'),
  loading: kit.loadingState('Fetching…'),
};

// ── failure classification (real record fields only) ─────────────────────────
{
  const src = between('const _FAILURE_CLASSES = {', '\n\nconst _ENTITY_LABELS') ;
  const ctx = vm.createContext({});
  vm.runInContext(src + '\nthis._f = _failureInfoFromRecord;', ctx);
  const f = ctx._f;
  out.failure = {
    locator: f({ failure_type: 'AUTOMATION_LOCATOR', notes: 'waiting for selector "#x"' }),
    lower: f({ failure_type: 'environment', notes: 'net::ERR_CONNECTION_RESET' }).category,
    unknown: f({ failure_type: 'UNKNOWN', notes: '' }),
    none: f({ failure_type: '', notes: '' }),
    missing: f({}),
    nullRec: f(null),
    free: f({ failure_type: 'data_issue', notes: 'Supplier missing' }),
    rootCause: f({ failure_type: '', notes: '', root_cause: 'Role not assigned' }).reasonText,
    // Whatever the test-case id, with no recorded classification the answer never varies.
    sweep: Array.from(new Set(Array.from({ length: 300 }, (_, i) => f({ tc_id: 'MAN-' + i, tc_name: 'Case ' + i, failure_type: '' }).category))),
  };
}

// ── leave-and-return state keeping ───────────────────────────────────────────
{
  const src = between('const _bgFinishedPages = new Set();', '// ── URL routing');
  const ctx = vm.createContext({ _currentPage: 'history', running: {} });
  vm.runInContext('function _pageHasRunningJob(p) { return !!running[p]; }\n' + src +
    '\nthis.api = { mark: _markBackgroundResult, keep: _keepJobState };', ctx);
  const { mark, keep } = ctx.api;
  const r = {};
  r.idle = keep('testgen');
  ctx.running.testgen = true;
  r.running = keep('testgen');
  ctx.running.testgen = false;
  mark('testgen');                       // finished while the user was on 'history'
  r.finishedAway = keep('testgen');
  r.finishedAwayOnlyOnce = keep('testgen');
  ctx._currentPage = 'testgen';
  mark('testgen');                       // finished while the user was looking at it: nothing to keep
  r.finishedWhileViewing = keep('testgen');
  out.keepState = r;
}

// ── things that must stay put ────────────────────────────────────────────────
out.source = {
  jsArgStillThere: /function jsArg\(v\)/.test(portal),
  safeHrefStillThere: /function safeHref\(rawUrl\)/.test(portal),
  functionSourceSmoke: functionSource('jsArg').length > 20,
};

console.log(JSON.stringify(out));
