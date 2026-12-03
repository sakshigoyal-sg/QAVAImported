# Vendored Flow Builder canvas engine

Self-hosted, pinned build of React + ReactDOM + `@xyflow/react`, used **only** by the Automation
Studio Flow Builder's Canvas tab (`static/pages/flow-canvas-adapter.js` / `static/pages/studio.js`).
This is the one approved exception to the app's zero-framework, zero-build-step frontend — see
`CLAUDE.md`'s "Design System" / Automation Studio sections and
`docs/architecture/automation-studio/` for why.

## Why self-hosted, not CDN

The app's CSP (`app.py::add_security_headers`) is `script-src 'self' 'unsafe-inline'` for every page
except the 4 isolated marketing video bundles. Loading React/React Flow from a CDN would require
adding that CDN host to `script-src`, loosening the policy for the whole app just for one screen's
canvas. Self-hosting needs **zero CSP changes** (confirmed: `qava-flow-canvas.bundle.js` contains no
`eval`/`new Function` calls — the one `Function(` match is a dead IE/Edge `MSApp` feature-detection
branch from React's internals, inert on any real browser), works offline for regulated/air-gapped
Oracle Fusion customers, and has no runtime dependency on a third-party CDN's uptime.

## Exact versions (pinned)

| Package | Version |
|---|---|
| `react` | 18.3.1 |
| `react-dom` | 18.3.1 (plus `react-dom/client`) |
| `@xyflow/react` | 12.12.1 |

## How it was built

One-time, offline, outside this repo (`esbuild`, a dev-only build tool, is **not** a dependency of
this project — it only ran once to produce the committed output below):

```bash
mkdir /tmp/flow-vendor-build && cd /tmp/flow-vendor-build
npm init -y
npm install react@18.3.1 react-dom@18.3.1 @xyflow/react@12.12.1 esbuild@0.24.0
# entry.js: imports React/ReactDOM/ReactDOMClient/@xyflow/react, assigns window.QavaFlowVendor
npx esbuild entry.js --bundle --minify --format=iife --platform=browser --target=es2019 \
  --define:process.env.NODE_ENV='"production"' --outfile=qava-flow-canvas.bundle.js
cp node_modules/@xyflow/react/dist/style.css qava-flow-canvas.css
```

## Files

- `qava-flow-canvas.bundle.js` — the bundle. Exposes `window.QavaFlowVendor = { React, ReactDOM,
  ReactFlowLib, __versions }`. Load via a normal `<script src="/vendor/flow-canvas/qava-flow-canvas.bundle.js?v=...">`
  tag, same `?v=` cache-busting convention as every other static asset in `static/index.html`.
- `qava-flow-canvas.css` — `@xyflow/react`'s own stylesheet (node/edge/minimap/controls base
  styles), loaded only on the Automation Studio page, scoped under `.fb2-canvas` overrides in
  `static/studio.css` — never applied globally.

## Upgrading

Re-run the build steps above with new pinned versions, re-verify no `eval`/`new Function` was
introduced (`grep -c "eval(\|new Function(" qava-flow-canvas.bundle.js`), replace both files, bump
the cache-busting version in `static/index.html`, and update the version table above and the
checksums below.

## Checksums (for this commit's build)

```
fe0ac5d52412a7bf59cc1c9c33cace30b2196c999fd332ecedddd3f25d421d8d  qava-flow-canvas.bundle.js
7ed5ae87a6c9bd664fce1802ce33fbe84faaefe33e21c82be35529df06e0c686  qava-flow-canvas.css
```
