# Fusion Test Studio — TM-0

This directory is a standalone feasibility implementation for an Oracle-focused
test management and browser automation product. It deliberately has no imports
from the Oracle AI Portal and does not write to the portal database.

The Studio now provides the complete governed lifecycle:

1. browser-extension and managed-browser recording normalize immutable events into readable automation steps;
2. locator candidates are ranked without trusting dynamic Oracle-generated IDs;
3. captured values are classified and secrets are never exported as values;
4. flow packages are canonical, content-hashed, and HMAC signed;
5. playback validates readiness and records deterministic evidence.

Every completed extension recording is saved directly into the Studio as a DRAFT.
It must pass review and approval before execution, suite membership, plan execution,
or published evidence can treat it as ready.

## Browser extension recorder

1. Open `chrome://extensions`, enable Developer mode, and choose **Load unpacked**.
2. Select `fusion_test_studio/browser_extension`.
3. In Automation Studio, choose **Record a test** then **Connect browser extension**.
4. Enter the one-time pairing code in the extension.
5. Open the HTTPS application, enter the test metadata, and start recording.
6. Finish in the extension. The new DRAFT opens from Automation Studio or Test Manager.

Chrome displays the extension's HTTPS page-access requirement at installation. This
allows a recording to continue across application pages and popup tabs, including
connected non-Oracle applications, without breaking for a second permission prompt.
Capture remains inactive until the user starts a paired recording.
Tokens, passwords, cookies, authorization values, query strings, and browser storage
are not persisted as test data. The portal reclassifies every received value rather
than trusting the browser's sensitivity label.

Run the standalone tests from this worktree root:

```bash
python3 -m unittest discover -s fusion_test_studio/tests -v
```

Run the standalone application:

```bash
pip install -r fusion_test_studio/requirements.txt
export FUSION_STUDIO_API_KEYS="your-key:admin:your-name"   # key:role:actor_name, comma-separated for more
uvicorn fusion_test_studio.api:app --port 8090
```

Every route except `GET /health` requires an `Authorization: Bearer <key>` header
resolved against `FUSION_STUDIO_API_KEYS` (fails closed with 401 if the variable is
unset — see `auth.py`). Roles are `viewer < operator < admin`; the Studio UI itself
prompts once for a key on first load and stores it in the browser's `localStorage`.
`dev_server.sh` sets its own local-only dev key so local iteration needs no extra
setup — never reuse that value outside local development.

Authorize recording hosts in the local agent configuration, never in a browser
request:

```bash
export FUSION_STUDIO_ALLOWED_HOSTS="your-test.fa.oraclecloud.com,connected-order-portal.example.com"
```

The allowlist accepts multiple exact hostnames and remains server-controlled. One recording
can span approved redirects, tabs, popups, Fusion, and connected customer applications.
Unapproved top-level navigation is blocked and recorded as a policy event; third-party
subresources are not mistaken for user navigation. Finishing flushes the currently focused
field, converts captured events into semantic steps, saves a DRAFT test case, and opens the
completed flow in Studio for review. Passwords, tokens, cookies, and other sensitive values
are redacted before persistence.

For an immediate Save and Run action, authenticated browser state is handed to playback
in process memory only. Cookies and session storage are never returned to the Studio API,
written to the test case, or stored in the database. After an agent restart, execution must
use a separately approved environment authentication profile.

Provision and verify the managed Chromium runtime:

```bash
.venv/bin/playwright install chromium
RUN_PLAYWRIGHT_TESTS=true .venv/bin/python -m unittest \
  fusion_test_studio.tests.test_browser_runtime -v
```

Open `http://localhost:8090`. The managed Chromium runtime is the execution engine
and a local recording fallback. Simulated runs are labelled and never count as
verified evidence.

Commercial deployment will bundle this runtime inside the InfoBeans execution
agent. Customers should install the signed agent/desktop package, not Python,
pip, or Playwright directly. Browser versions and updates remain controlled by
the agent release lifecycle.
