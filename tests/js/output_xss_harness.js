// Node-side checks that model output rendered by the portal SPA cannot inject markup
// (VAPT-002 Copilot/test-chat markdown, VAPT-003 KB priority class). No browser, no DOM.
// Run by tests/test_portal_output_xss.py, which asserts on the JSON printed here.
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..', '..');
const portal = fs.readFileSync(path.join(ROOT, 'static', 'portal.js'), 'utf8');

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

const ctx = { URL };
vm.createContext(ctx);
for (const fn of ['escapeHtml', 'safeHref', '_cpEsc', '_cpUnesc', '_cpRenderMarkdown']) {
  vm.runInContext(functionSource(fn), ctx);
}
const render = (s) => vm.runInContext('_cpRenderMarkdown', ctx)(s);

const payloads = {
  // The exact VAPT-002 proof of concept: a space in a markdown-link URL plus a second https://.
  poc: "See the [Oracle guide](https://docs.oracle.example/ https://docs.oracle.example/x/onmouseover=document.title='XSS';//) for details.",
  quoteInUrl: '[x](https://a.example/"onmouseover="alert(1))',
  apostropheInUrl: "[x](https://a.example/'onfocus='alert(1))",
  nestedLabel: '[https://inner.example/ onmouseover=alert(1)](https://outer.example/)',
  plainTwice: 'go https://a.example/x https://b.example/"onclick="alert(1)',
  jsScheme: '[x](javascript:alert(1))',
  boldInUrl: 'https://a.example/**x**/y and **bold**',
  codeBlock: '```\nhttps://in-code.example/ "onmouseover=x\n```',
};

const results = {};
for (const [k, v] of Object.entries(payloads)) results[k] = render(v);

// Every tag in the output, and whether any tag carries an event-handler attribute.
function tags(html) { return html.match(/<[^>]*>/g) || []; }
const report = {};
for (const [k, html] of Object.entries(results)) {
  const all = tags(html);
  report[k] = {
    html,
    handlerAttr: all.some(t => /\son[a-z]+\s*=/i.test(t)),
    anchors: all.filter(t => t.startsWith('<a ')),
    // every <a> must be exactly: href, target, rel — nothing else
    anchorsWellFormed: all.filter(t => t.startsWith('<a ')).every(
      t => /^<a href="[^"\s<>]*" target="_blank" rel="noopener">$/.test(t)),
  };
}

// Plain, legitimate markdown keeps working.
report.normal = {
  link: render('Read [the notes](https://docs.oracle.com/en/cloud/) now.'),
  plain: render('See https://docs.oracle.com/a?b=1&c=2 today.'),
  bold: render('**Bold** and *it*'),
};

// VAPT-003: the KB priority class sanitiser, taken verbatim from portal.js.
const m = portal.match(/kb-priority-\$\{String\(a\.priority\|\|''\)(\.replace\([^}]*\))\}/);
report.kbPriority = { found: !!m };
if (m) {
  const sanitize = vm.runInNewContext('(p) => String(p||"")' + m[1]);
  report.kbPriority.poc = sanitize(`x"onmouseover="document.title='XSS-KB'`);
  report.kbPriority.normal = sanitize('High');
  report.kbPriority.spaced = sanitize('Very High');
}

process.stdout.write(JSON.stringify(report));
