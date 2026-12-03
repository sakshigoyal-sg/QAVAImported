---
paths:
  - "static/**/*.js"
  - "static/**/*.css"
  - "static/index.html"
---

Frontend rules: handler arguments use `jsArg(x)`, links use `safeHref()`; use `showToast`/`uiConfirm`/`uiPrompt`, never native dialogs; never put the session token in a URL (use `_openDownload`). A new sidebar page needs entries in `QV_PAGE_SECTION` (and `QV_RELEASE_PAGES`) in `static/workspace-nav.js`; tabs are registered in `QV_SECTIONS`. Navigation detail: `docs/reference/api-routes-and-navigation.md`. Tests: `tests/test_inline_handler_lint.py`, `tests/test_workspace_navigation_ui.py`.
