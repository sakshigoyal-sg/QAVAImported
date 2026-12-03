# 10 — Opkey Mapping (as-built)

> Written 2026-11-07. Honest, evidence-based update of `02-competitive-matrix.md`'s Opkey column
> against what's actually built today (see `09-capability-matrix.md`). Opkey's column is unchanged
> from `02` — it reflects Opkey's own public material, not re-researched in this pass.

| Capability | Opkey (public claim) | QAVA today | Verdict |
|---|---|---|---|
| No-code authoring | Drag-and-drop + NLP plain-language | Flow Builder: React Flow canvas, step list, form-driven step editing | **Comparable** for drag-and-drop; no NLP authoring |
| Recording | Business-user recorder | QAVA Recorder (MV3 extension), live editable preview | **Comparable** |
| Playback | Hosted multi-browser cloud | Real Playwright (Chromium/WebKit/installed browsers); no hosted multi-browser cloud, customer-hosted agent instead | **Different model, not yet parity** — QAVA's agent model trades Opkey's hosted convenience for staying inside the customer's network (a real differentiator for regulated Fusion customers, not just a gap) |
| Object repository + auto-detect | Automatic property-change detection | Manual "save to repository" + fragility scoring; no automatic re-detection | **Behind** |
| Reusable components | Not stated publicly | Extract-component, tested | **At or ahead of public claims** (Opkey doesn't publicly detail this) |
| Test data | Data-driven/parameterised | Datasets, CSV import, parameterise/variants, generated/variable values | **Comparable** |
| Assertions | Not detailed publicly | Full extended vocabulary (url/count/hidden/enabled/hover/text/value/variable) | **At or ahead** |
| Suites + smart regression | Smart regression suite recommendations | AI regression-pack recommendation (`agents.regression_selection`) + schedules | **Comparable** |
| Execution management | Scheduler, agent, Jenkins add-on | Background worker, schedules, re-run; no CI-trigger API confirmed built | **Partial** |
| Parallel/distributed execution | Hosted multi-browser parallel | Worker concurrency exists; not independently load-tested | **Unverified at scale** |
| Failure analysis | Not detailed publicly | Connection/sign-in/assertion classification | **At or ahead** of public claims, still basic vs. a hypothetical AI root-cause feature |
| Self-healing | Self-healing + propagation | **Not built** | **Behind** — the single largest confirmed gap |
| Reporting | Quality lifecycle + impact reports | Run/step reports, evidence gallery; shallow trend/flaky analytics | **Partial** |
| Enterprise deployment | Cloud + on-prem agent, CI add-ons | Customer-hosted agent exists (never touches QAVA's DB); CI add-on not confirmed | **Comparable on the agent story specifically** |
| Prebuilt Oracle library | 7,000+ prebuilt tests | Starter OTM-scenario generation only, and it's reachable only through a navigation-orphaned legacy page today | **Far behind, and what little exists is hard to find** — this is as much a navigation problem as a content-depth one |
| Release-impact → regression | Impact Analysis Agent | Pre-existing, hash-bound, auditable lineage from release note → impacted config → suite → evidence | **QAVA's clearest real advantage** — nothing in Opkey's public material claims this level of auditable chain |
| Process mining / discovery | Process-mining-based discovery | Studio has its own Test Discovery area, disconnected from the richer OTM/taxonomy data | **Partial, and disconnected** |
| Governed automation (DRAFT→APPROVED→ACTIVE lifecycle, append-only locator history) | Not a publicized Opkey claim | Real, verified | **A genuine differentiator for SOX-regulated Fusion customers**, not claimed by Opkey publicly |

## Where to lead in a competitive conversation

1. **Release-impact-to-regression auditability** — still the strongest, least-contested claim.
2. **Governed automation lifecycle + tenant isolation** — appeals specifically to regulated
   enterprises Opkey's public material doesn't emphasize.
3. **Customer-hosted execution agent** — frame as "runs inside your network," not as a parallel-
   execution gap; it's a deliberate trust/compliance choice, not an oversight.

## Where NOT to compete yet

- Self-healing — simply not built; do not claim it.
- Prebuilt library breadth — a thin library is worse than none; lead with the governed-automation
  story instead until this is deliberately invested in.
- Hosted multi-browser cloud scale claims — unverified at any real scale.

This mapping should be re-run whenever `09-capability-matrix.md` changes materially (self-healing or
a CI-trigger API shipping, in particular), and whenever new Opkey public material is reviewed.
