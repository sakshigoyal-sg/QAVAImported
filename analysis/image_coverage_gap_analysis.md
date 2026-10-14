# Image coverage gap analysis (26D)

Step 1 of the knowledge-layer implementation. This is analysis only — it inspects the existing, already-QC'd image-evidence baseline (`work/image_evidence_26D.json`, 707-task inspection layer) to identify what remains uninspected and whether any of it is high-value enough to flag for a future targeted pass. **No new image was inspected to produce this document**, per the standing instruction not to repeat the 707-image inspection effort.

## Headline numbers (recomputed directly from the register and evidence file, not copied from a prior doc)

- Total 26D features: **643**
- Total image count across the register (`image_count` field, summed): **2,262**
- Features with at least one associated image: **383** of 643 (59.6%)
- Features with structured inspection evidence present (`image_evidence` populated, i.e. a key in `work/image_evidence_26D.json`): **321**
- **Features that have images but no inspection evidence at all: 62**

That 62-feature gap is the real, remaining coverage question — not the oft-quoted "68.7% of raw images uninspected" figure (which counts images, including many redundant/duplicate screenshots on features that already got at least one image inspected). 62 is the number of *features* where the existing selection rule (every image of an AI-related / Oracle "Larger scale" / high-UI-risk / HIGH-impact feature, plus the first image of every other Redwood feature — `work/image_rubric.md`) didn't select any image at all.

## Breakdown of the 62-feature gap

By pillar:
| Pillar | Gap count |
|---|---|
| Supply Chain Manufacturing | 24 |
| Enterprise Resource Planning | 19 |
| Human Capital Management | 14 |
| Industries | 3 |
| Cross-pillar | 2 |

## Of the 62, how many are actually risk-worth revisiting?

Applying the *same* selection criteria the original rubric used (AI-related, Oracle "Larger scale", medium/high Redwood UI-automation risk, or HIGH customer impact) to this gap set: **14 of 62** meet at least one of those criteria. This is the honest, rubric-consistent "should this have been selected" check — not a new, looser bar invented for this document.

All 14 were flagged on **`redwood_ui_automation_risk=medium`** alone (none is AI-related, none is Oracle "Larger scale", none is `our_customer_impact=HIGH`) — meaning every one of these 62 features was correctly *not* selected by the rubric's AI/Larger-scale/HIGH-impact triggers, and only arguably should have been swept in by the "first image of every other Redwood feature" clause. Listing them for transparency, not as a recommendation to inspect:

| Feature | Images | Area |
|---|---|---|
| 26D-F50330 | 48 | Inventory striping attributes |
| 26D-F50482 | 11 | Multiunit asset/equipment lease amendments |
| 26D-F50484 | 7 | Leases with nonstandard payment schedules |
| 26D-F50750 | 2 | Receivables transaction classification |
| 26D-F50770 | 2 | Bulk transaction printing, Billing |
| 26D-F51240 | 1 | Compensatory plan balances |
| 26D-F50317 | 2 | Targeted job alerts for candidates |
| 26D-F50318 | 1 | Candidate application experience |
| 26D-F51323 | 2 | Shift assignment, Workforce Schedule Gantt |
| 26D-F51375 | 3 | Workforce Schedule enhancements |
| 26D-F50242 | 2 | Scheduled cycle counts, locator-controlled subinventory |
| 26D-F50243 | 2 | On-hand quantity during cycle count (mobile) |
| 26D-F50247 | 1 | Item description during cycle/physical count |
| 26D-F50252 | 1 | Manual cycle count selection |

Notable: `26D-F50330` carries **48 images** and no inspection at all — by image *volume* this is the single largest uninspected pocket in the entire corpus (more images than many already-inspected features combined), concentrated on one feature (inventory striping attributes for manual transfer). This is worth flagging specifically, distinct from the other 13 which carry 1-3 images each.

## Recommendation (not an instruction to act — this is analysis, not a new inspection task)

- **Do not launch a new inspection pass on these 62 on the strength of this document alone.** None meets the rubric's AI/Larger-scale/HIGH-impact bar; the "medium Redwood risk" signal is the weakest of the rubric's four triggers and was already a secondary ("first image of every other Redwood feature") clause, not the primary selection criterion.
- **If a future pass does prioritize among these 62**, `26D-F50330` (48 images, inventory striping) is the one genuinely disproportionate pocket and the most defensible place to start — not because of its classification flags, but because of sheer uninspected image volume concentrated on a single feature.
- **This gap does not block any of steps 2–10** of the knowledge-layer implementation — `release_image_evidence` (step 8) persists exactly what the existing 321-feature evidence file already contains; it does not need or assume the 62-feature gap to be closed first.
