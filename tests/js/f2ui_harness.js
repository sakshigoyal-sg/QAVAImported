// Loads static/pages/product-shell.js (the shared F2UI helpers and the shell metadata) in a Node vm with a
// minimal DOM stub and prints JSON about them. No browser needed.
// Usage: node tests/js/f2ui_harness.js <repo root>
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = process.argv[2];
const src = fs.readFileSync(path.join(root, 'static/pages/product-shell.js'), 'utf8');
const sandbox = {
  console: { log() {}, error() {}, warn() {} }, setTimeout, clearTimeout, Promise, Set, Array, Object, JSON, Math, String, Number,
  document: { title: '', getElementById: () => null, addEventListener() {}, querySelectorAll: () => [], head: { appendChild() {} }, createElement: () => ({}) },
  CSS: { escape: (s) => s }, URL: { createObjectURL() {}, revokeObjectURL() {} }, Blob: function () {}, navigator: {},
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

const F = sandbox.window.F2UI;
const out = {};
const netErr = new TypeError('Failed to fetch');
const engineErr = new TypeError("Cannot read properties of undefined (reading 'x')");
const apiErr = Object.assign(new Error('Session expired. Please sign in again.'), { status: 401 });
out.friendly = {
  network: F.friendlyError(netErr), engine: F.friendlyError(engineErr), api: F.friendlyError(apiErr),
  empty: F.friendlyError(null), fallback: F.friendlyError(null, 'Custom fallback'), plain: F.friendlyError(new Error('Plain message')),
};
out.detail = {
  string: F.formatDetail('text'), list: F.formatDetail([{ msg: 'm1' }, { msg: 'm2' }]),
  blockers: F.formatDetail({ message: 'Override needed.', blockers: [{ reason: 'r1' }, { reason: 'r2' }] }),
  empty: F.formatDetail({}), none: F.formatDetail(null, 'fallback'),
};
out.csv = { formula: F.csvCell('=cmd|calc'), plus: F.csvCell('+1'), at: F.csvCell('@SUM(A1)'), comma: F.csvCell('a,b'), quote: F.csvCell('say "hi"'),
  newline: F.csvCell('a\nb'), nul: F.csvCell(null), plain: F.csvCell('plain') };
sandbox.productShellPageChanged('release-explorer');
out.titleRx = sandbox.document.title;
sandbox.productShellPageChanged('some-new-page');
out.titleUnknown = sandbox.document.title;
let left = null;
F.onPageLeave('feature-adoption', () => { left = 'ran'; });
sandbox.productShellPageChanged('feature-adoption');
sandbox.productShellPageChanged('projects');
out.leaveHookRan = left;
out.metaPages = Object.keys(vm.runInContext('PRODUCT_PAGE_META', sandbox));
out.commandPages = vm.runInContext('PRODUCT_COMMANDS', sandbox).map((c) => c[2]);
process.stdout.write(JSON.stringify(out));
