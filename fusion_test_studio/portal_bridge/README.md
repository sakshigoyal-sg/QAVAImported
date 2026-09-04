# Portal recording entry

This is the conflict-safe integration seam for the Oracle portal branch.
Including `record-test-entry.js` and mounting it in Automation or Test Manager
adds **Record a test** without importing recorder internals.

The first integration opens the signed local agent UI. It intentionally does
not make cross-origin calls from the portal to localhost: a hostile website
could otherwise probe or control the recorder. A later production pairing
protocol must use a short-lived, project-bound challenge approved visibly in
the local agent. Query-string project identifiers are context hints only and
must never authorize or select a destination project silently.

Finishing a recording creates a local DRAFT test case and DRAFT flow. Portal
import remains a separately reviewed signed-package operation.

