# Packet UX-1 — Visual-Design Checkpoint Prototypes

**This is a prototype, not production code.** It is not linked from, or loaded by, `app.py` or
anything under `static/`. It uses synthetic data only (see `shared/mock-data.js`) and must never
be treated as real customer evidence.

## What this is

Three high-fidelity, clickable HTML prototypes exploring a redesigned, connected "Oracle Release
Assurance workspace" — built for review and approval **before** Packet UX-1's real implementation
touches any production file. See `/Users/shailesh.goyal/.claude/plans/crystalline-drifting-sloth.md`
for the full brief this was built against.

- `01-release-command-centre.html` — leading readiness verdict, change summary, impact map,
  coverage/execution funnel, evidence inspector, prioritized attention queue.
- `02-process-coverage-explorer.html` — a real branching Pillar → Module → Process → Scenario →
  Test → Automation → Execution tree with a right-side inspector, replacing today's four
  disconnected coverage views.
- `03-automation-operations.html` — an operational control centre: regression progress,
  environment readiness, suite groups with a 6-state evidence distribution, failure triage.

All three share `shared/shell.css` (design tokens + app-shell layout), `shared/shell.js` (nav,
command palette, inspector panel, dev-state toggle), and `shared/mock-data.js` (synthetic data
shaped like the real API responses documented in `DESIGN-NOTES.md`).

## How to view it

Never open these files by double-clicking (relative `<script src>`/`<link>` paths need a real
HTTP origin). From this directory:

```bash
python3 -m http.server 8791
```

Then open `http://localhost:8791/01-release-command-centre.html` (and the other two) in a
browser. Do **not** run this through `app.py` or any port the production server uses.

## Interactions to try

- `⌘K` / `Ctrl+K` — command palette, jumps between prototype pages/sections.
- Click any finding, tree node, or suite row — opens the right-side inspector.
- The bottom-right pill switches the page between Default/Loading/Empty/Error/Restricted states.
- On the Process & Coverage Explorer, click a pillar/module/process/scenario to expand it.

## What's deliberately not here

No production API calls, no auth, no real project/job data, no write actions (buttons show the
intended action but do not call anything). Everything a click does is either a client-side
re-render of the mock data or a same-directory navigation to one of the other two prototypes.
