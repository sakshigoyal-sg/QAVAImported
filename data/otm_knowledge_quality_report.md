# OTM Knowledge Base — Coverage Matrix & Quality Report

Generated from 12 KB entries tagged module="Transportation Management" (91 total test cases; 1 verified_by_human, 11 queued for SME review).

## Coverage Matrix (Transportation Management L1 — 20 L3 leaves)

**20 / 20 L3 leaves have at least one queued test case.** Note: `core/taxonomy_coverage.py`'s live engine will show 0% until these entries are SME-approved (verified_by_human=True) — this table previews queued coverage so gaps are visible before approval.

| L3 Process | Status |
|---|---|
| Order to Cash > Transportation Management > Manage Transportation Network > Manage Transportation Master Data | COVERED |
| Order to Cash > Transportation Management > Manage Transportation Network > Set Up Workflow | COVERED |
| Order to Cash > Transportation Management > Manage Transportation Sourcing > Prepare for Bid | COVERED |
| Order to Cash > Transportation Management > Manage Transportation Sourcing > Create Bid | COVERED |
| Order to Cash > Transportation Management > Manage Transportation Sourcing > Execute Bid | COVERED |
| Order to Cash > Transportation Management > Manage Transportation Sourcing > Analyze Bid | COVERED |
| Order to Cash > Transportation Management > Manage Transportation Sourcing > Award Bid | COVERED |
| Order to Cash > Transportation Management > Manage Transportation Sourcing > Generate Rates | COVERED |
| Order to Cash > Transportation Management > Manage Transportation Orders > Capture Transportation Orders | COVERED |
| Order to Cash > Transportation Management > Manage Transportation Orders > Process Transportation Orders | COVERED |
| Order to Cash > Transportation Management > Manage Transportation Orders > Change Transportation Orders | COVERED |
| Order to Cash > Transportation Management > Manage Shipment Planning and Optimization > Plan and Optimize Shipments | COVERED |
| Order to Cash > Transportation Management > Manage Booking / Tendering > Manage Shipment Booking / Tendering | COVERED |
| Order to Cash > Transportation Management > Manage Booking / Tendering > Manage Shipment Appointments | COVERED |
| Order to Cash > Transportation Management > Manage Booking / Tendering > Export Shipments Information to Eernal Systems | COVERED |
| Order to Cash > Transportation Management > Track Shipments and Manage Events > Manage Tracking and Events | COVERED |
| Order to Cash > Transportation Management > Manage Fleet > Manage Fleet Trucks, Capacity and Availability | COVERED |
| Order to Cash > Transportation Management > Manage Freight Payment and Audit > Manage Freight Invoices | COVERED |
| Order to Cash > Transportation Management > Manage Freight Payment and Audit > Manage Freight Payments | COVERED |
| Order to Cash > Transportation Management > Analyze Transportation Management > Analyze Transportation Management | COVERED |

## Knowledge Quality Report

- Average quality score (QualityEvaluator, 4-dimension): **50.8/100**
- Test cases marked `synthetic_data: true`: **70** / 91
- Capability-map sub-capabilities flagged `UNVERIFIED_FLAG_FOR_SME`: **4**
- Duplicate `tc_name` across entries: **0**
- Entries with hallucination-detector flags: **11**

### Hallucination-detector flags
- review_queue/rq_9e2bc2e6_Transportation_Manag_AUTO.json: [('release_version', "Unrecognised release format: 'AUTO'")]
- review_queue/rq_ea5abea6_Transportation_Manag_AUTO.json: [('release_version', "Unrecognised release format: 'AUTO'")]
- review_queue/rq_105a858a_Transportation_Manag_AUTO.json: [('release_version', "Unrecognised release format: 'AUTO'")]
- review_queue/rq_19a24308_Transportation_Manag_AUTO.json: [('release_version', "Unrecognised release format: 'AUTO'")]
- review_queue/rq_68373f82_Transportation_Manag_AUTO.json: [('release_version', "Unrecognised release format: 'AUTO'")]
- review_queue/rq_a816d089_Transportation_Manag_AUTO.json: [('release_version', "Unrecognised release format: 'AUTO'")]
- review_queue/rq_ef7717e3_Transportation_Manag_AUTO.json: [('release_version', "Unrecognised release format: 'AUTO'")]
- review_queue/rq_65495167_Transportation_Manag_AUTO.json: [('release_version', "Unrecognised release format: 'AUTO'")]
- review_queue/rq_263a0231_Transportation_Manag_AUTO.json: [('release_version', "Unrecognised release format: 'AUTO'")]
- review_queue/rq_5ec90afe_Transportation_Manag_AUTO.json: [('release_version', "Unrecognised release format: 'AUTO'")]
- review_queue/rq_90a40090_Transportation_Manag_AUTO.json: [('release_version', "Unrecognised release format: 'AUTO'")]

## Per-entry quality scores

| File | Overall | Granularity | Test Data | Coverage Balance | Oracle UI Specificity |
|---|---|---|---|---|---|
| test_generation/kb_5e4d7ff0_Transportation_Management_26B.json | 54.1 | 83.3 | 3.3 | 33.3 | 100 |
| review_queue/rq_9e2bc2e6_Transportation_Manag_AUTO.json | 48.5 | 79.2 | 99.0 | 0 | 0 |
| review_queue/rq_ea5abea6_Transportation_Manag_AUTO.json | 42.8 | 37.5 | 99.0 | 16.7 | 13.3 |
| review_queue/rq_105a858a_Transportation_Manag_AUTO.json | 45.4 | 68.8 | 99.0 | 0 | 0 |
| review_queue/rq_19a24308_Transportation_Manag_AUTO.json | 48.6 | 64.6 | 99.0 | 17.9 | 0 |
| review_queue/rq_68373f82_Transportation_Manag_AUTO.json | 46.5 | 100 | 66.0 | 0 | 0 |
| review_queue/rq_a816d089_Transportation_Manag_AUTO.json | 57.6 | 75.0 | 99.0 | 0 | 51.7 |
| review_queue/rq_ef7717e3_Transportation_Manag_AUTO.json | 50.0 | 73.6 | 99.0 | 12.5 | 0 |
| review_queue/rq_65495167_Transportation_Manag_AUTO.json | 38.5 | 45.8 | 99.0 | 0 | 0 |
| review_queue/rq_263a0231_Transportation_Manag_AUTO.json | 51.4 | 95.8 | 90.8 | 0 | 0 |
| review_queue/rq_5ec90afe_Transportation_Manag_AUTO.json | 68.8 | 100 | 75.4 | 0 | 100 |
| review_queue/rq_90a40090_Transportation_Manag_AUTO.json | 57.7 | 88.9 | 99.0 | 25.0 | 0 |