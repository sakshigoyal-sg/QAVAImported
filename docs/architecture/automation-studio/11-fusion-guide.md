# 11 — Pointing Automation Studio at a Real Oracle Fusion Environment

> Written 2026-11-07. States only what is verified. **No live Oracle Fusion DEV/TEST pod has ever
> been connected to Automation Studio** — every execution claim elsewhere in these docs is verified
> against the local fixture app (`tests/fixtures/studio_app/`) only. This guide describes the
> real, built mechanism for connecting a Fusion environment; it does not claim that mechanism has
> been exercised against a real pod.

## What exists today

Automation Studio's Environments screen (`static/pages/studio.js` `stEnvironments`, Configure group)
registers an environment with:
- A base URL (validated as HTTPS, confirmed via the same `core/url_safety.py` outbound-URL
  validation used elsewhere in the portal — see `CLAUDE.md`'s Security Controls section).
- A credential mode: either stored (encrypted, same Fernet mechanism as the rest of the portal) or
  `agent_local` — never sent from QAVA, read by a customer-hosted agent from its own environment
  (see `13-agent-guide.md`).
- Activate/deactivate state — a deactivated environment is refused by run preflight, recording start,
  and run claim (both the QAVA runner and a customer agent).

Connection check classifies the result (`REFUSED`, DNS failure, 401/403, a sign-in form detected,
500) from the real exception chain, and follows redirects only to approved HTTPS hosts.

## What this guide cannot yet state

- Whether Oracle Fusion's actual Redwood UI (ADF component structure, row-anchored tables, LOV
  pickers) is correctly handled end-to-end by the recorder/normalizer and the Flow Builder's
  semantic step vocabulary — this was designed for Fusion specifically (per
  `02-competitive-matrix.md`'s "Fusion-aware semantic steps" differentiator) but has only been
  exercised against the local fixture app in this testing pass.
- Login/session behavior against Oracle's real SSO/IDCS sign-in flow.
- Performance or reliability characteristics against a real pod's latency.

## Setup steps, as the code supports them today

1. In Automation Studio → Environments, register a new environment with the Fusion pod's base URL.
2. Choose a credential mode. For regulated customers, `agent_local` keeps the password inside their
   network at all times (never transmitted to or stored by QAVA) — see `13-agent-guide.md` for the
   agent's own setup.
3. Run "Check connection" — expect either a clean reachability result or a detected sign-in
   requirement (401/403 or a form), both handled explicitly, not silently misclassified.
4. Record or author a test against the environment; verify evidence and run results in Execution
   Centre as with the fixture app.

## Known blockers (carried forward from `PROGRESS.md`, unchanged)

- No live DEV/TEST pod connected — this is the single largest open item before any Fusion-specific
  claim in `09`/`10` can be upgraded from "verified against a fixture" to "verified against real
  Fusion."
- Branded Chrome and Edge refuse `--load-extension` for the QAVA Recorder — the automated extension
  test path uses Playwright Chromium instead; a real customer recording session would need to work
  around the same browser-vendor restriction (unbranded Chromium, or a different capture mechanism).
- Firefox cannot start on the verification workstation (OS policy) — unrelated to Fusion itself.

**Recommended next step, not yet scheduled:** a supervised pilot run against one real Fusion DEV pod,
scoped to a handful of representative business processes, specifically to validate the ADF/Redwood
assumptions above before any Fusion-specific marketing claim is made.
