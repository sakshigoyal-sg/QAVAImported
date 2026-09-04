# Fusion Test Studio — TM-0

This directory is a standalone feasibility implementation for an Oracle-focused
test management and browser automation product. It deliberately has no imports
from the Oracle AI Portal and does not write to the portal database.

TM-0 proves five boundaries:

1. immutable recording events can be normalized into readable automation steps;
2. locator candidates are ranked without trusting dynamic Oracle-generated IDs;
3. captured values are classified and secrets are never exported as values;
4. flow packages are canonical, content-hashed, and HMAC signed;
5. playback validates readiness and records deterministic evidence.

The package contract is the future integration seam. Import into the portal must
always create a DRAFT and must never bypass its existing review, environment,
activation, or execution gates.

Run the standalone tests from this worktree root:

```bash
python3 -m unittest discover -s fusion_test_studio/tests -v
```

Run the standalone application:

```bash
pip install -r fusion_test_studio/requirements.txt
uvicorn fusion_test_studio.api:app --port 8090
```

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

Open `http://localhost:8090`. Simulated runs are labelled and never count as
verified evidence.

Commercial deployment will bundle this runtime inside the InfoBeans execution
agent. Customers should install the signed agent/desktop package, not Python,
pip, or Playwright directly. Browser versions and updates remain controlled by
the agent release lifecycle.
