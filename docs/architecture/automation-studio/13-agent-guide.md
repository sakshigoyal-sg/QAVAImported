# 13 — Customer-Hosted Execution Agent

> Written 2026-11-07, from `core/automation_studio/agent_cli.py`'s own (accurate, already detailed)
> module docstring plus this session's WS4 test-coverage pass. This guide restates and organizes
> that docstring for an operations audience — it does not add undocumented behavior.

## What it is

`agent_cli.py` runs inside the **customer's own network**. It pulls the runs QAVA assigned to it
over HTTPS, executes them with the exact same engine and `PlaywrightDriver` QAVA's own runners use
(no second execution engine to maintain or drift from), and reports step results, logs and
screenshots back to QAVA. **It never touches the QAVA database directly.**

This is the real mechanism behind `09-capability-matrix.md`'s "Enterprise deployment" row and the
`10-opkey-mapping.md` framing of "runs inside your network" as a deliberate trust/compliance
decision, not a parallel-execution gap.

## Setup

```bash
set QAVA_URL=https://qava.example.com
set QAVA_AGENT_TOKEN=qwa_...            # shown once when an admin registers the agent
python -m core.automation_studio.agent_cli            # run until stopped
python -m core.automation_studio.agent_cli --once     # take at most one run, then exit
```

Other environment variables (from the CLI's own argument defaults):
- `QAVA_AGENT_NAME` — the agent's display name in QAVA's runner table.
- `QAVA_AGENT_POLL_SECONDS` (default 5) — how often it checks for assigned work.
- `QAVA_AGENT_LOG_LEVEL` (default INFO).
- `QAVA_AGENT_ALLOW_HTTP` — allows plain HTTP, **loopback only**, for local testing; refused
  otherwise. `QAVA_AGENT_CA_BUNDLE` for a private CA.

## Credentials — the part that matters for regulated customers

An environment set to `credential_mode="agent_local"` ("Keep the password on the customer agent
only") never has QAVA send or store a password or secret for it. The agent reads credentials from
its own process environment instead:

```
QAVA_ENV_PASSWORD_<environment id>   or   QAVA_ENV_PASSWORD
QAVA_SECRET_<SECRET_NAME>            (upper-case, e.g. QAVA_SECRET_FUSION_PASSWORD)
```

Values are handed only to the browser session; they are masked in every step result and never
logged.

## Safety gates — the same ones QAVA's own runners enforce

- Before every step, the agent asks QAVA to re-check that the person who started the run still has
  project access (`/check`). Access loss mid-run **blocks** the run immediately.
- A cancellation requested from QAVA's UI stops the run at the next step boundary.
- A data-changing step is **never retried**. A lost connection mid-run leaves the run to QAVA's
  lease-expiry mechanism, which marks it `BLOCKED` — never silently re-run.
- QAVA re-derives the pass/fail verdict from the reported step results server-side — the agent
  cannot report a run `PASSED` without actually-passed verifications; this is a server-side
  integrity check, not a trust-the-agent model.

## Health and runner state

`playwright_driver.browser_self_test()` runs on agent start, on request
(`POST /workers/{id}/health-check`), and every 60s while failing. The agent **claims no work** while
its own self-test is failing, and reports its `capabilities.health` to QAVA, which refuses to assign
work to an agent whose self-test failed. Runner states (`STARTING`/`ONLINE`/`BUSY`/`OFFLINE`/`ERROR`)
surface in Studio's Environments screen's runner table.

## Verified this session (WS4)

An agent with a deliberately-failed self-test is confirmed, by test, to be refused work
(`tests/test_automation_studio_env_runner.py`). The credential-isolation claim above ("never sent
from QAVA") is structurally enforced by the code path, not separately re-verified in this pass.

## Not yet verified

Operation against a real customer network boundary (firewalls, proxy configuration, outbound-only
connectivity patterns a real enterprise network would impose) — all agent testing to date has run
on the same workstation as the QAVA server itself. See `11-fusion-guide.md`'s recommended pilot.
