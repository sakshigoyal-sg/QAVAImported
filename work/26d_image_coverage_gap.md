# 26D image coverage gap — priority analysis (2026-10-05)

This extends `analysis/image_coverage_gap_analysis.md` (2026-10-04) with an explicit
P0/P1/P2/P3 priority breakdown, cross-referenced against the now-complete 643-row
structured register. **No new image was inspected to produce this document** — this is
analysis only, built entirely from the existing `release_image_evidence` table (321
already-inspected features) and the register's own structured flags
(`redwood_ui_automation_risk`, `ai_related`, `agentic_ai`, `our_customer_impact`,
`integration_api`, `image_count`), per the explicit instruction not to repeat the
inspection effort unless this analysis shows a material reason to.

## Method

1. Took the 643-row register, filtered to rows with `image_count > 0`.
2. Removed any row whose `change_id` already has a row in `release_image_evidence`
   (321 rows — the existing authoritative inspection layer).
3. Result: **62 features** with at least one image and zero inspection evidence —
   the same 62-feature gap `analysis/image_coverage_gap_analysis.md` already found
   (confirms that earlier count is still accurate and the gap hasn't silently grown).
4. Classified each of the 62 into P0–P3 using only real register fields, never a new
   inspection:
   - **P0**: `ai_related` or `agentic_ai` true, or `redwood_ui_automation_risk == "high"`.
   - **P1**: `redwood_ui_automation_risk == "medium"`, or `our_customer_impact == "HIGH"`.
   - **P2**: `integration_api` true with ≥2 images, or `image_count >= 10`.
   - **P3**: everything else (1-3 incidental images, no elevated-risk flag).

## Results

| Priority | Count | Criteria met |
|---|---:|---|
| **P0** | **0** | None of the 62 gap features are AI/agentic-flagged or high-Redwood-risk — confirms the earlier document's finding that this gap was never selected by the rubric's strongest triggers |
| **P1** | 14 | All via `redwood_ui_automation_risk=medium` alone — identical set to the earlier document's 14 "rubric-consistent" candidates |
| **P2** | 14 | Moderate-value: either integration-related or a double-digit image count |
| **P3** | 34 | 1-3 incidental images, no elevated signal |

### P1 (highest real priority in this gap — all Redwood-medium-risk)

| Feature | Images | Module |
|---|---:|---|
| 26D-F50330 | 48 | Supply Chain Orchestration |
| 26D-F50482 | 11 | Asset Acquisition, Maintenance, and Lease |
| 26D-F50484 | 7 | Asset Acquisition, Maintenance, and Lease |
| 26D-F51375 | 3 | Workforce Scheduling |
| 26D-F50242, F50243 | 2 each | Mobile Inventory |
| 26D-F50317 | 2 | Candidate Experience |
| 26D-F50750 | 2 | U.S. Federal Treasury Reporting and Interfaces |
| 26D-F50770 | 2 | Bill Management |
| 26D-F51323 | 2 | Workforce Scheduling |
| 26D-F50247, F50252, F50318, F51240 | 1 each | Mobile Inventory / Candidate Experience / Absence Management |

`26D-F50330` (48 images, "Supply Chain Orchestration") remains the single largest
genuinely-flagged pocket by volume — same conclusion as the earlier document.

### P2 (moderate — full list in `work/26d_image_coverage_gap.json`… not written; kept inline here since it's short)

Notable: **26D-F50501** ("Derive supplier site from invoice account numbers",
Collaboration Messaging module) shows **155 associated images** — by far the largest
raw count in the entire gap set, an order of magnitude above every other row. On
inspection of the register's own `associated_images` field, every one of the 155
paths resolves to the same folder
(`.../Financials Whats New 26D/Collaboration Messaging/images/`), suggesting this is
most likely a **shared per-folder image bucket attributed to one feature row**, not
155 distinct screenshots genuinely illustrating this one small feature. **Flagging
this as a data-quality anomaly to verify, not asserting it as 155 real high-value
images** — inspecting it without first confirming the attribution would risk wasting
effort on images that may belong to sibling features in the same folder instead.

Remaining P2 rows (13) are 2-11 images each, split between SCM/Finance
integration-flagged features and no-flag features with a double-digit count:
26D-F50620 (11, Pricing), 26D-F50640 (6, Manage Tax Partners), 26D-F50911 (4,
Backlog Management), 26D-F50297/F50433/F50625/F50628/F50748 (3 each), and
26D-F50256/F50483/F50902/F51283/F51287 (2 each).

### P3 (34 features, 1-9 images each, no elevated signal)

Full list in the raw classification; omitted here for brevity — none carry a Redwood,
AI, HIGH-impact, or integration signal, consistent with being incidental screenshots
on otherwise text-sufficient feature pages.

## Recommendation

**Do not launch a blanket inspection pass.** Consistent with the earlier document:
nothing in this 62-feature gap meets the AI/agentic/high-Redwood-risk bar that would
justify it. If a future pass does prioritize, the order should be:
1. Verify the `26D-F50501` / 155-image attribution anomaly first (cheap: re-check
   the register's folder-to-feature mapping, no image inspection needed yet).
2. If a budget for a handful of inspections opens up, the 14 P1 (Redwood-medium-risk)
   rows are the next most defensible, led by `26D-F50330`'s 48 images — same
   conclusion the earlier analysis reached.
3. P2/P3 remain low priority; inspecting them is unlikely to materially change
   release intelligence or retrieval quality for the Portal.

This gap does not block anything built this session — RAG/agent-registry coverage
for these 62 features' *text* content is already complete via the local-corpus
ingestion; only their *image* evidence remains uninspected, by design, pending a
future explicit decision.
