# Pilot Test-Case Quality Inventory

Modules: Source to Pay, Receiving, Common Procurement, Procurement Contracts, Self Service Procurement
Files scanned: **22** | Test cases: **126**
Source grounding: `used (local embeddings)`

## Dimension Breakdown

**ui_type**

| Value | Count |
|---|---|
| Classic | 79 |
| Unknown | 47 |

**taxonomy_status**

| Value | Count |
|---|---|
| Valid | 80 |
| Ambiguous | 40 |
| Missing | 6 |

**source_tier**

| Value | Count |
|---|---|
| SUPPORTED | 74 |
| VERIFIED | 27 |
| INFERRED | 25 |

**navigation**

| Value | Count |
|---|---|
| Present | 80 |
| Missing | 46 |

**expected_result**

| Value | Count |
|---|---|
| Deterministic | 113 |
| Weak | 13 |

**test_data**

| Value | Count |
|---|---|
| Executable | 125 |
| Missing | 1 |

**coverage_type**

| Value | Count |
|---|---|
| Positive | 95 |
| Negative | 16 |
| Boundary | 5 |
| Exception | 4 |
| Integration | 4 |
| Configuration | 2 |

**decision**

| Value | Count |
|---|---|
| Update | 60 |
| Keep | 51 |
| Review | 15 |

## Modules Missing Key Coverage Types

- **Common Procurement**: missing Security, Reconciliation, Resilience
- **Source to Pay**: missing Negative, Boundary, Security, Integration, Reconciliation, Resilience
- **Procurement Contracts**: missing Security, Reconciliation, Resilience
- **Self Service Procurement**: missing Security, Reconciliation, Resilience
- **Receiving**: missing Boundary, Security, Integration, Reconciliation, Resilience

## Top 30 Highest-Risk Test Cases

| Risk | Module | tc_id | Name | Taxonomy | Source | Navigation | Expected Result | Decision |
|---|---|---|---|---|---|---|---|---|
| 7 | Procurement Contracts | 3475fd92-001 | Create New Enterprise Contract - Positiv | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Procurement Contracts | 3475fd92-005 | Approve Contract Workflow - Unauthorized | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Procurement Contracts | 3475fd92-008 | Add Contract to Favorites and Access via | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Procurement Contracts | 3475fd92-011 | Configure Contract Settings - Enable Aut | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Procurement Contracts | 3475fd92-014 | Boundary Test: Maximum Contract Value | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Procurement Contracts | 3475fd92-015 | Boundary Test: Exceed Maximum Contract V | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Procurement Contracts | 3475fd92-016 | Exception: Duplicate Contract Number | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Common Procurement | 35f6cef7-004 | Create Unit of Measure with Extreme Conv | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Common Procurement | 35f6cef7-010 | Create RFQ with Missing Mandatory Fields | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Common Procurement | 35f6cef7-012 | AI Word Add‑In Failure Due to Network Ou | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Self Service Procurement | 4deec4fe-002 | Reject Requisition Exceeding User Purcha | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Self Service Procurement | 4deec4fe-005 | Access Noncatalog Request from Home Page | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Self Service Procurement | 4deec4fe-006 | Submit Noncatalog Request Missing Mandat | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Self Service Procurement | 4deec4fe-009 | Assign Hazard Class to Requisition Line  | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 7 | Self Service Procurement | 4deec4fe-011 | Create and Share Public Shopping List | Ambiguous | INFERRED | Missing | Deterministic | Review |
| 4 | Procurement Contracts | 3475fd92-002 | Contract Creation - Missing Mandatory Fi | Ambiguous | SUPPORTED | Missing | Deterministic | Update |
| 4 | Procurement Contracts | 3475fd92-003 | Contract Creation - End Date Before Star | Ambiguous | SUPPORTED | Missing | Deterministic | Update |
| 4 | Procurement Contracts | 3475fd92-004 | Approve Contract Workflow - Positive | Ambiguous | SUPPORTED | Missing | Deterministic | Update |
| 4 | Procurement Contracts | 3475fd92-006 | Contract Renewal - Positive Scenario | Ambiguous | SUPPORTED | Missing | Deterministic | Update |
| 4 | Procurement Contracts | 3475fd92-007 | Contract Renewal - Attempt After Expirat | Ambiguous | SUPPORTED | Missing | Deterministic | Update |
| 4 | Procurement Contracts | 3475fd92-010 | Contract Deactivation - Negative Status  | Ambiguous | SUPPORTED | Missing | Deterministic | Update |
| 4 | Procurement Contracts | 3475fd92-013 | Integration: Contract Visibility in Sour | Ambiguous | SUPPORTED | Missing | Deterministic | Update |
| 4 | Procurement Contracts | 3475fd92-017 | Create Approved Supplier List (ASL) Entr | Ambiguous | VERIFIED | Missing | Deterministic | Update |
| 4 | Common Procurement | 35f6cef7-002 | Attempt Requisition Creation by Non‑Agen | Ambiguous | SUPPORTED | Missing | Deterministic | Update |
| 4 | Common Procurement | 35f6cef7-003 | Configure Basic Enterprise Structure for | Ambiguous | VERIFIED | Missing | Deterministic | Update |
| 4 | Common Procurement | 35f6cef7-007 | Configure Supplier Portal Privileges – V | Ambiguous | SUPPORTED | Missing | Deterministic | Update |
| 4 | Common Procurement | 35f6cef7-009 | Create RFQ Negotiation and Receive Suppl | Ambiguous | SUPPORTED | Missing | Deterministic | Update |
| 4 | Common Procurement | 35f6cef7-011 | Draft Procurement Contract Using AI‑Powe | Ambiguous | VERIFIED | Missing | Deterministic | Update |
| 4 | Common Procurement | 35f6cef7-015 | Register New Supplier Using Moody's Trus | Ambiguous | SUPPORTED | Missing | Deterministic | Update |
| 4 | Common Procurement | 35f6cef7-016 | Attempt Supplier Registration Without Ac | Ambiguous | VERIFIED | Missing | Deterministic | Update |
