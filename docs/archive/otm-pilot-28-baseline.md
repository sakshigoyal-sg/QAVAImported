<!-- Moved verbatim from project memory (otm-pilot-28-baseline) on 2026-12-01. Historical record; frozen 2026-08-22. -->


On 2026-08-22 the user approved and **froze** a 28-scenario pilot content
baseline drawn from the 500-case OTM Design Reference Library
(`knowledge_base/design_references/`, ingested this session — see
[[project_pending_hardening_followups]] for unrelated hardening context from
the same session). This is analysis/documentation only — no code changed, no
`kb_tc_index` rows promoted, nothing committed for this baseline itself.

## Maturity split (frozen)

- **26 scenarios: `SOURCE_VERIFIED`** — validated against real Oracle
  documentation content (not link-availability alone), field-level evidence
  recorded for `process_claim`/`navigation`/`expected_result` per scenario.
- **2 scenarios: `OTM-INT-001`, `OTM-INT-002` — `DESIGN_ONLY`, deliberately
  kept in the pilot** (not dropped). Reason: inbound order integration is
  central to the DHL/3PL journey narrative, but the only pages found confirm
  REST JSON / Standard Transmission XML as *general* inbound data methods —
  never tied specifically to the "transportation order" object or to any
  acceptance/processing-result outcome. **Must not be presented as verified
  until an order-specific source is found or an OTM SME confirms behavior.**

## The five DHL/3PL journeys (frozen grouping)

1. Order Intake & Release — INT-001(DESIGN_ONLY), INT-002(DESIGN_ONLY),
   INT-005, INT-007, ORD-001, ORD-002, ORD-005, ORD-004
2. Planning & Consolidation — PLN-001, PLN-003, PLN-008, PLN-009
3. Tendering to Subcontracted Carriers — TND-002, TND-003, TND-005, TND-010
4. Execution & Visibility — EXE-001, EXE-005, EXE-010, EXE-002
5. Exceptions & Settlement — EXP-001, EXP-006, EXP-005, EXP-009, FIN-001,
   FIN-002, FIN-004, FIN-005

DHL is framed throughout as a **3PL planning/tendering to its own
subcontracted carrier panel** (Buy shipments = paying the subcontracted
carrier; Sell shipments = billing DHL's own customer) — not as a shipper
booking with an external carrier.

## Key corrections made during validation (why some titles/claims are narrower than the original 500-case library's wording)

- `INT-001`/`INT-002` retitled to claim *submission* via the documented
  method only, not order creation — no processing-result evidence exists.
- `ORD-004` replaced `ORD-008` (no page confirmed the "cancel planned but
  untendered" rule); retitled around the actually-documented
  Insert-vs-Modify transaction handling.
- `EXE-002` replaced `EXE-003` (cross-dock event — zero match in cited
  pages); `EXP-005` replaced `EXP-003` (vehicle breakdown — zero match);
  `EXP-009` replaced `EXP-004` (route-disruption *recovery* explicitly
  "not covered" by its own cited page) and was retitled to "Diagnose
  failed order releases or movements" — "recover" removed since only the
  failure-visibility half is documented, not resolution.
- `EXE-001`/`EXE-005`/`EXE-002`/`EXP-005` (Picked Up/Delivered/Departed/
  Delivery Problem) are real, literally-named OOTB event-group rows in
  Oracle's shipment-status table — stronger than first assessed — but
  expected_result is scoped to "OTM applies the tenant-configured
  event-status mapping," never an exact status transition (not documented
  generically).
- Several rows are explicitly tagged `[26B‑DEP]` (core evidence sourced
  from a 26B doc page, not yet confirmed against 26C) — must never be
  described as 26C-verified: `PLN-001`/`003`/`009` (partial, algorithm
  detail only), `EXE-001`/`002`/`005`, `EXP-001`/`005`/`009`.
- 88 (not 91) is the correct current governed `ELIGIBLE` baseline for
  Transportation Management in `kb_tc_index` — 91 was the pre-Packet-1A
  raw count across 12 KB files before the 12th file's 3 cases were
  correctly quarantined. Corrected in `~/.claude/plans/crystalline-drifting-sloth.md`.

## Packet 1B — functional review pack + 9-scenario demo journey (frozen 2026-08-22)

**Content and functional-review stage is now CLOSED.** No further wording
or classification drafts for this material — corrections below are the
final recorded state, not a re-opening.

**Governance correction — classification label:** the review pack's
per-scenario functional assessment is recorded as **`AI_FUNCTIONAL_REVIEWED`**,
never `SME_APPROVED`. **No human SME approval has occurred.** `SME_APPROVED`
remains a real, distinct future maturity stage in the lifecycle
(`DESIGN_ONLY → SOURCE_VERIFIED → AI_FUNCTIONAL_REVIEWED → SME_APPROVED →
ENVIRONMENT_MAPPED → EXECUTABLE`) that only an actual human OTM SME can
grant — this AI-authored pass does not and cannot satisfy it.

**Corrected tally (28 total):**
- **26 scenarios: `AI_FUNCTIONAL_REVIEWED`** (functional flow, steps,
  parameters, expected results, evidence, and config dependencies drafted
  and internally reviewed against the `SOURCE_VERIFIED` evidence).
  - Of these, **20 are `AUTOMATION_DESIGN_READY`** (deterministic outcome,
    no manual-judgment step, parameters fully identified): INT-005,
    INT-007, ORD-001, ORD-002, ORD-004, PLN-001, PLN-003, PLN-008,
    TND-002, TND-003, TND-005, EXE-001, EXE-005, EXE-010, EXE-002,
    EXP-005, FIN-001, FIN-002, FIN-004, FIN-005.
  - **6 are `AI_FUNCTIONAL_REVIEWED` but conditional** — automation design
    depends on a stated environment/fixture/state/harness dependency, not
    yet automation-design-ready as a bare script:
    - `ORD-005` — outcome depends on the shipment's `SECURE RESOURCES`
      status at edit time (state dependency)
    - `PLN-009` — needs a stable cross-dock network node as a reusable
      test fixture (fixture dependency)
    - `TND-010` — needs a defined acceptance rule for multiple spot/
      broadcast provider responses before scripting (environment/rule
      dependency)
    - `EXP-001` — needs the tenant's specific late-tolerance rule
      (environment dependency)
    - `EXP-006` — needs an outage-simulation capability in the test
      harness, not a normal UI/API script (harness dependency)
    - `EXP-009` — scope is diagnosis-only (failure visibility), no
      recovery outcome to automate against (scope limitation, not a
      blocking dependency, but explicitly not "ready" beyond that scope)
- **2 scenarios: `OTM-INT-001`, `OTM-INT-002` — remain `DESIGN_ONLY /
  NEEDS_CLARIFICATION`**, kept in the pilot (see reason above), still
  blocked pending an order-specific source or real SME confirmation.

**Demo journey (frozen, 9 scenarios):** `INT-001 → ORD-001 → PLN-001 →
TND-002 → TND-003 → EXE-001 → EXE-005 → FIN-002 → FIN-005`. Entry point is
labeled **"Customer order received from the source system"** — REST and
XML are explicitly NOT presented as confirmed for DHL specifically (only
confirmed generically as OTM inbound methods). Synthetic financial data
uses a **real currency code with synthetic amounts**: EUR 1,000 shipment
cost / EUR 995 invoice amount (all other fields remain clearly synthetic
placeholders, e.g. `SYN-ORDER-0001`).

## Update 2026-09-12 — the "next packet" below is DONE, not pending

This memory's "next packet" section (as originally written 2026-08-22)
described adding the frozen pilot into a governed Scenario Builder as
non-executable content. **That work shipped** as Wave 3 Packet 1C (ADR-080,
`core/otm_scenario_library.py`) and Packet 1D (ADR-082,
`core/flow_scenario_lineage.py`) — see CLAUDE.md's `core/otm_scenario_library.py`
entry for the current, authoritative description: the 28-scenario collection
is registered as a REFERENCE onto the design-reference library, projected
into the Knowledge Graph as `E2E_SCENARIO` entities tagged
`graph_maturity="DESIGN_STAGE"`/`graph_execution_status="NOT_EXECUTABLE"`,
and bridged to Flow Builder via `classify_scenario_readiness()` +
`generate-from-otm-scenario`. The hard constraints below were honored:
`is_scenario_executable()` is hardcoded `False`, no classic-OTM execution
adapter was built, and nothing claims `SME_APPROVED`. Treat CLAUDE.md as the
live source for this feature going forward — this memory now exists mainly
for the pre-registration content/classification history above (maturity
split, journey definitions, corrections), which CLAUDE.md doesn't repeat.

Original "next packet" text (kept for history, no longer an open item):
Add the frozen pilot metadata and 9-scenario journey to the governed
Scenario Builder as non-executable content. Must not create a classic-OTM
execution adapter. Must not claim human SME approval. Must not mark any
scenario `EXECUTABLE`. `EXECUTABLE_READY` remains reserved for cases with an
actual classic-OTM execution adapter, registered `automation_objects`,
credentials, and a connected environment — confirm current state in
`core/otm_scenario_library.py` before assuming this is still ungranted.
