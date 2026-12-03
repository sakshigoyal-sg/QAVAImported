---
name: test-generation
description: Use for test case generation from documents: parsing, requirement extraction, generation passes, coverage mix, TDD/FDD inputs and Oracle module test design (core/test_generator.py).
---

# Skill: Test Case Generation

Use this skill when the user asks about generating test cases, TDDs, FDDs, test scenarios, coverage mix, or Oracle module test design.

## Pipeline (`core/test_generator.py`)

```
1. Parse document        → core/document_parser.py (PDF/DOCX/XLSX)
2. Extract requirements  → extract_requirements() → structured dict
3. Load module context   → data/oracle_modules.json (nav paths/roles/test-data notes per pillar — a DIFFERENT, older file from core/impact_analyzer.py's `oracle_module_registry.json`; the two were never reconciled into one. `data/oracle_modules.json`'s own `_meta.total_modules` claims 110 but the actual content sums to 48 across 8 pillars, last updated 2026-03 for release 26A — stale even by its own count, verify before citing a number.)
4. LLM generation        → multi-provider: Anthropic / OpenAI / OCI / Groq / Gemini
5. Coverage balancing    → 40% Positive / 30% Negative / 20% Boundary / 10% Security
6. Validate output       → validation/validator.py (ENABLE_AI_VALIDATION=true)
7. Auto-save to KB       → knowledge_base/test_generation/
```

## Coverage Mix (enforced)

| Type | Target | Oracle Examples |
|---|---|---|
| Positive | 40% | Standard PO creation with valid supplier |
| Negative | 30% | Invalid supplier ID, missing mandatory field |
| Boundary | 20% | Max PO amount, zero quantity, date edge cases |
| Security | 10% | Unauthorized role access, SoD violation attempt |

## Oracle Navigation Standard

All test steps must include Navigator paths:
```
Navigator > Procurement > Purchase Orders > Manage Orders
Navigator > Payables > Invoices > Create Invoice
Navigator > HCM > Workforce > Hire Employee
```

## Supported Modules (illustrative — see the module-count caveat above, don't cite an exact total)

Financials: GL, AP, AR, Fixed Assets, Cash Management, Expenses, Tax, Intercompany, Treasury, Joint Ventures
HCM: Core HR, Payroll, Benefits, Absence, Talent, Learning, Recruiting, Compensation, Workforce Management
SCM: Inventory, Order Management, Shipping, Receiving, Manufacturing, Quality, Costing, Logistics
Procurement: Purchasing, Sourcing, Supplier Management, Contracts
Projects: Project Management, Project Costing, Project Billing, Grants
EPM: Planning, Financial Consolidation, Account Reconciliation
CX: Sales, Service, Marketing
OIC: Oracle Integration Cloud
Analytics, Security, Audit

## Output Formats

```
outputs/<Module>_<Release>_TDD_<timestamp>_TestCases.xlsx  (25-column Excel)
outputs/<Module>_<Release>_TDD_<timestamp>_TestCases.docx
outputs/<Module>_<Release>_TDD_<timestamp>_TestCases.json
```

## Quality Criteria (agent evaluates these)

- **Granularity**: ≥6 steps per test case
- **Test data**: Oracle-specific values (PO-2024-10001, SUPP-001, not "test value")
- **Coverage balance**: within 5% of target mix
- **UI specificity**: Navigator paths, field names, button labels

## API Endpoint

```
POST /upload
Content-Type: multipart/form-data
Fields: file, module, oracle_release, provider, model, doc_type
```
(Scenario-builder variant at `POST /scenario/generate`.)

## Data File Location

```
data/oracle_modules.json   ← module metadata (moved from config/ in cleanup)
data/oracle_taxonomy.json  ← L1/L2/L3 taxonomy for estimation
```
