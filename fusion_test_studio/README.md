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

Open `http://localhost:8090`. Install the optional Playwright dependency and
Chromium runtime only when connecting the managed recorder to a permitted test
environment. Simulated runs are labeled and never count as verified evidence.

