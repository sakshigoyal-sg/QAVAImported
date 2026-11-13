# Automation Studio fixture application

A small static web app served on `127.0.0.1` by the Automation Studio tests
(`tests/test_automation_studio_e2e.py`). It is **not** Oracle Fusion and passing
runs against it are **not** evidence of Fusion compatibility. It reproduces
patterns that matter for recording and playback:

- `login.html`: a sign-in form (test user `tester` / `Fixture-Pass-1`, a fixture-only value).
- `home.html`: a Navigator button with a generated ADF-style id, and an external link to an
  unapproved host.
- `invoice.html`: generated colon ids (`pt1:r1:0:it1::content`), a `data-oj-subid`, an
  asynchronous list of values, a select, a checkbox, a blocking glass pane
  (`.AFBlockingGlassPane`), two identical row buttons (ambiguity), a confirmation dialog
  and a status field.
