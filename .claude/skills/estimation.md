# Skill: Effort Estimation Engine

Use this skill when the user asks about test effort estimation, project sizing, L0/L1/L2/L3 taxonomy, person-days, sprint planning, team composition, or the estimation output.

---

## What It Does

Pure Python calculation — no LLM. Estimates Oracle Fusion test engagement effort from selected process areas using a hierarchical taxonomy.

---

## Taxonomy Hierarchy (`data/oracle_taxonomy.json`)

```
L0 (Pillar)       e.g. Procure-to-Pay, Hire-to-Retire, Order-to-Cash
  └─ L1 (Module)  e.g. Purchasing, Payables, Sourcing
       └─ L2 (Area)  e.g. Purchase Orders, Invoice Processing
            └─ L3 (Process)  e.g. Create Standard PO, Three-Way Match
```

**Scripts per L3 (complexity-based):**
- Simple module: 3 scripts (happy path + 1 negative + edge)
- Medium module: 4 scripts
- Complex module (e.g. Payroll, Manufacturing): 5 scripts

---

## Pipeline (`core/estimation_engine.py`)

```python
from core.estimation_engine import calculate_estimation

result = calculate_estimation(
    selected_l0s=["Procure-to-Pay", "Hire-to-Retire"],
    selected_l1s={"Procure-to-Pay": ["Purchasing", "Payables"], "Hire-to-Retire": ["Core HR"]},
    oracle_release="26A",
    manual_script_count=0,  # 0 = auto-calculate from L3 count
)
```

---

## Output Structure

```json
{
  "total_sit_scripts": 142,
  "total_e2e_scenarios": 18,
  "total_person_days": 87,
  "total_sprints": 5,
  "team_composition": {
    "lead_tester": 1,
    "senior_testers": 2,
    "junior_testers": 1
  },
  "l1_breakdown": [
    {"l1": "Purchasing", "scripts": 45, "person_days": 28},
    {"l1": "Payables", "scripts": 38, "person_days": 24}
  ],
  "data_chains": ["P2P integration chain: Purchasing → Payables → GL"],
  "assumptions": ["1 tester = 1 script/day SIT", "E2E = 3 days each"]
}
```

---

## E2E Scenario Calculation

E2E scenarios derive proportionally from SIT scripts (not flat per-L1). Identified by data chains — cross-process flows like:
- P2P: Requisition → PO → Receipt → Invoice → Payment → GL
- H2R: Recruitment → Hire → Payroll → Benefits → Termination
- O2C: Quote → Order → Pick → Ship → Invoice → Cash → AR

---

## API Endpoints

```
POST /api/estimation/calculate
{
  "selected_l0s": ["Procure-to-Pay"],
  "selected_l1s": {"Procure-to-Pay": ["Purchasing", "Payables"]},
  "oracle_release": "26A"
}

GET /api/estimation/taxonomy
→ returns full L0/L1/L2/L3 taxonomy for frontend tree display
```

---

## Output Files

```
outputs/Estimation_<Modules>_<timestamp>.xlsx
outputs/Estimation_<Modules>_<timestamp>.docx
```

Excel contains: summary, L1 breakdown, team plan, sprint schedule, assumptions.

---

## Key Files

| File | Role |
|---|---|
| `core/estimation_engine.py` | All calculation logic |
| `core/estimation_output_builder.py` | Excel/Word export |
| `data/oracle_taxonomy.json` | L0/L1/L2/L3 taxonomy reference |
| `data/oracle_modules.json` | 51 canonical modules (different from taxonomy) |
