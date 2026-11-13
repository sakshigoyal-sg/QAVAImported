# QAVA Quarterly Release Integration Architecture — Open Questions and Assumptions

Prepared 2026-11-11, grounded in the `oracle_test_framework` repository (`develop` branch) —
`core/automation_studio/` (agent_cli.py, routes.py, worker.py, service.py), `core/impact_chunking.py`,
`core/regression_*.py`, `core/release_cycle.py`, `core/integration_defects.py`, `CLAUDE.md`, and
`docs/security/`. This note records where the brief's reference material and requested details
diverge from what the repository actually shows, so the deck is not mistaken for more than it is.

## 1. The reference image is not InfoBeans' architecture

The diagram supplied with this request (Azure Cloud Agents, VMs, "Tosca", "Tosca Commander",
"Elastic Execution Grid") is **Tricentis Tosca's own published architecture diagram** — a
different, unrelated commercial test-automation product. It is not QAVA's architecture, and none
of its components (Tosca Commander, Tosca's Elastic Execution Grid) exist in this codebase.

I reused the diagram's *structural idea* — two clearly bounded zones, a labeled connectivity
layer, explicit agent/runner placement — on Slide 1, but every component shown is a real QAVA
component, not a Tosca one. I did not retain Jenkins or Allure Reports from the brief's component
list; see §2.

## 2. Components the brief asked to retain that are not real QAVA components

| Brief asked for | What the repository actually shows |
|---|---|
| Jenkins | No Jenkins integration exists. In fact, `reports/QAVA gaps vs Opkey Winfo Panaya.md` (this repo's own competitive research) lists Jenkins CI/CD orchestration as something **Opkey has and QAVA lacks** — the opposite of a QAVA capability. |
| Allure Reports | Zero references anywhere in the repository. QAVA's own execution evidence and reporting is produced by Automation Studio's Execution Centre (`core/automation_studio/`), not Allure. |
| "AI services" fully inside InfoBeans' secure cloud | QAVA calls up to **seven external LLM providers** (Anthropic, OpenAI, Google, Groq, OpenRouter, Together AI, Cerebras) via a policy-based router — processing is not self-contained the way the reference diagram implies. Slide 1 and Slide 2 show this honestly as data leaving the QAVA boundary. |

Where the brief's component list matched something real (test runner, content store, portal
database, test data, Slack notifications, customer-controlled Fusion environment, secure
connectivity), I kept the underlying capability but renamed it to QAVA's actual terms (Automation
Studio, Knowledge Base / test case library, test-data catalog, Slack — no email notification path
exists in the repository, so email was dropped rather than invented).

## 3. Color palette — deviated from the brief on purpose

The brief asked for "a restrained InfoBeans purple, white and grey colour palette." **InfoBeans'
actual brand has no purple.** `static/style.css`'s `:root` defines the real tokens:
`--ib-red: #ea1b3d`, `--ib-charcoal: #2f2f39`, `--ib-cream: #fff9ed`, `--ib-text: #373742`,
`--ib-text-2: #676775`. I used these — cream background, charcoal as the dominant structural
color, red as a single deliberate accent — rather than purple, which would itself have been an
invented brand element. This matches the correction already applied to the other two QAVA decks
built earlier in this session.

## 4. Verified vs. not verified (per the brief's own accuracy requirements)

**Confirmed in code, shown as implemented:**
- Role-based access control, encryption in transit (HTTPS), customer- and project-scoped data
  isolation, customer-controlled execution permissions (revocable agent token, non-production
  target only).
- Two real Automation Studio connection modes: a QAVA-hosted runner reaching an
  internet-reachable test environment directly, and a **customer-hosted agent**
  (`core/automation_studio/agent_cli.py`) that authenticates with a `qwa_...` token and polls QAVA
  over **outbound-only** HTTPS (confirmed from the agent's actual 5-second poll loop) — no inbound
  firewall change is needed for that mode. The deck now presents only the QAVA-hosted mode.
- Release intelligence, impact analysis, regression-suite generation/selection, and the readiness
  workflow described on Slide 1 (`core/release_cycle.py`, `core/regression_*.py`,
  `core/impact_chunking.py`).
- A real defect-tracking concept (`core/integration_defects.py`, `failure_type`/`root_cause`
  fields on execution records).

**NOT verified — marked "pending confirmation" or "in progress" on the slides, not claimed:**
- **Cloud hosting provider.** No AWS (or any other named provider) reference exists anywhere in
  the repository, `.env.example`, or deployment docs. Slide 3 explicitly says "hosting provider
  and region: pending confirmation" rather than asserting AWS, which the brief's own deployment
  pattern language implied.
- **AI-provider data handling.** Customer content sent to the LLM router today has no redaction
  and no per-tenant control (tracked internally as PRIV-004). Shown as "in progress" on Slide 2,
  not "approved."
- **Data residency and tenant-isolation guarantees** — no formal claim exists in the repository;
  shown as "pending confirmation."
- **Controlled data storage and retention** — mixed in practice (some data auto-sweeps on a
  schedule, some is retained indefinitely); shown as "partial," not "implemented."
- **VPN / IP allow-listing** — shown on Slide 1 as "where applicable," i.e. an option to configure
  per customer, not a standing capability already in place for every deployment.

## 5. Explicit non-claims (per the brief's own instructions)

- No existing Cummins or DHL integration is implied anywhere in this deck.
- No slide implies QAVA accesses the customer's **production** Oracle Fusion environment for
  regression execution — every execution target is described as the customer's designated
  non-production environment.
- No ISO 27001, SOC 2, CERT-In, or GDPR compliance claim is made (consistent with the other QAVA
  decks produced this session and with `docs/security/privacy-data-governance-tracker.md`, which
  states explicitly that it "does not claim GDPR or any other compliance").

## 6. Decisions that still need your input

1. **Execution model.** Decided: QAVA-hosted execution only (Slide 3). The customer-hosted agent
   is real in code but is left out of the deck. The QAVA-hosted model has not been exercised
   end-to-end against a live customer Fusion environment, so the slide presents it as the model
   to validate before a pilot.
2. **Hosting disclosure.** If you want to name a specific cloud provider to Cummins/DHL, confirm
   it first — this repository gives no basis for that claim either way.
3. **AI-provider disclosure.** Slide 2 states AI-provider data processing is "in progress," which
   a technical reviewer is likely to probe further. Decide how much detail to volunteer versus
   field in Q&A.

## 7. Deck structure after review

The deck is three slides: system interaction, data exchange and security boundaries, and how tests
run. The quarterly validation flow slide was removed and the customer-hosted agent pattern was
dropped, both at the reviewer's direction.

The slides no longer carry status labels ("implemented", "partial", "in progress", "pending
confirmation"). Slide 2 states only the controls confirmed in code as plain facts, and lists data
retention, AI processing and hosting/residency as items agreed with the customer during
onboarding. The verified / not verified breakdown in section 4 is still accurate and is now
internal preparation for Q&A rather than slide content. The fact that the QAVA-hosted model has
not yet been run against a live customer Fusion environment is likewise in the speaker notes
only, not on Slide 3.
