# Skill: Effort Estimation Engine

Use this skill when the user asks about test effort estimation, project sizing, L0/L1/L2/L3 taxonomy, person-days, sprint/calendar planning, team composition, or the estimation output.

**Rewritten 2026-09-12 — the previous version of this file described an
engine that no longer matches the code at all (wrong function signature,
wrong output shape, wrong L0 names, a `.docx` export that doesn't exist).
Verified line-by-line against `core/estimation_engine.py` on that date.**

---

## What It Does

Pure Python calculation — no LLM. Estimates Oracle Fusion test engagement
effort (SIT / E2E / UAT, independently selectable) from a selected L0→L1
scope using taxonomy-derived script counts and fixed time-per-activity
benchmarks (`core/estimation_engine.py`'s module-level constants —
`WRITE_MINS_AI`, `EXEC_SIT_MINS`, etc.).

---

## Taxonomy Hierarchy (`data/oracle_taxonomy.json`)

```
L0 (Pillar)       Source to Pay, Order to Cash, Hire to Retire,
                  Record to Report, Acquire to Retire, Project to Result
  └─ L1 (Module)  e.g. Purchasing, Payables, Sourcing
       └─ L2 (Area)  e.g. Purchase Orders, Invoice Processing
            └─ L3 (Process)  e.g. Create Standard PO, Three-Way Match
```

These are the only 6 L0 names the engine's `_DATA_CHAINS` and
`_scripts_per_l3()` logic recognize — do not use older P2P/H2R/O2C-style
names when calling into this engine.

**Scripts per L3** (`_scripts_per_l3()`, keyed off the L1 name, not a
simple/medium/complex label a caller passes in):
- 5 scripts: any L1 whose name contains "payroll", "financial control", or
  "production"/"manufacturing"
- 4 scripts: "order fulfillment", "purchasing", or "payables"
- 3 scripts: everything else

---

## Pipeline (`core/estimation_engine.py`)

```python
from core.estimation_engine import calculate_estimation

result = calculate_estimation(
    selected_scope={"Source to Pay": ["Purchasing", "Payables"], "Hire to Retire": ["Core HR"]},
    phases=["sit", "e2e", "uat"],          # any subset
    coverage="full",                        # "full" | "critical_path" | "happy_path"
    oic_flows=0,                            # +5 scripts each
    fbdi_objects=0,                         # +3 scripts each
    ai_assisted=True,                       # AI-assisted write time (2 min) vs manual (55 min)
    team_experience="experienced",          # "expert" | "experienced" | "new"
    uat_personas=5,
    sme_availability="good",                # "good" | "limited" | "poor"
    uat_cycles=1,
    manual_script_count=0,                  # >0 overrides the auto L3-derived SIT count
)
```

There is no `oracle_release` parameter and no `selected_l0s`/`selected_l1s`
split — scope is one `selected_scope` dict (`{l0_name: [l1_name, ...]}`).

---

## Output Structure

Real return shape is `{"sit": ..., "e2e": ..., "uat": ..., "combined": ..., "inputs": ...}` — any phase not requested comes back `None`.

```json
{
  "sit": {
    "scripts": 142, "core_scripts": 130, "integration_scripts": 5, "conversion_scripts": 3,
    "write_days": 2.1, "review_days": 3.4, "exec_days": 8.9, "data_days": 0.3,
    "buffer_days": 1.3, "total_days": 16.0,
    "l1_breakdown": [{"l0": "Source to Pay", "l1": "Purchasing", "l3_count": 12, "scripts_per_l3": 4, "scripts": 45}],
    "chains": [{"name": "S2P → R2R", "l0s": [...], "minutes": 45}]
  },
  "e2e": {
    "scenarios": 22, "gap_scripts": 3, "integration_scenarios": 0,
    "compose_days": 0.9, "gap_write_days": 0.01, "write_days": 0.9,
    "exec_days": 4.1, "data_days": 0.15, "buffer_days": 1.0, "total_days": 6.2,
    "l1_detail": [{"l0": "Source to Pay", "l1": "Purchasing", "scenarios": 7}]
  },
  "uat": {
    "scripts": 58, "sit_reused": 50, "e2e_reused": 11, "new_scripts": 3, "uat_cycles": 1,
    "facilitators_needed": 2, "write_days": 0.01, "adapt_days": 0.5, "data_id_days": 1.2,
    "exec_days": 5.0, "signoff_days": 4, "buffer_days": 1.0,
    "your_effort_days": 6.7, "client_effort_days": 6.0, "total_days": 12.7
  },
  "combined": {
    "total_scripts": 142, "total_days": 34.9, "calendar_weeks": 6,
    "team_composition": [
      {"role": "Test Manager", "count": 1, "utilization": "50%"},
      {"role": "Senior Test Lead", "count": 1, "utilization": "100%"},
      {"role": "Test Analyst", "count": 2, "utilization": "100%"}
    ],
    "team_size": 4, "ai_saving_vs_manual_percent": 96,
    "phases": ["sit", "e2e", "uat"], "coverage": "full",
    "script_count_mode": "auto", "manual_script_count": 0
  },
  "inputs": { "selected_scope": {...}, "phases": [...], "coverage": "full", "...": "..." }
}
```

A `"Data Specialist"` role is appended to `team_composition` only when 3+
cross-pillar data chains apply (`need_data_spec = len(chains) >= 3`).
`team_size` is capped at 8; `calendar_weeks` divides `total_days` by
`(team_size - 0.5) * 5` (the Test Manager only counts at 50% utilization).

---

## E2E Scenario Calculation

E2E scenario count = `ceil(total_scripts * 0.15)` (`E2E_PCT`) plus
`ceil(oic_flows / 3)` integration scenarios — proportional to SIT scripts,
not a flat count per L1. Cross-pillar data chains recognized by
`_DATA_CHAINS` (fixed pairs, not open-ended): S2P→R2R, O2C→R2R, H2R→R2R,
H2R→S2P (reuse only, 0 minutes), A2R→R2R, P2R→R2R.

## UAT Composition

`sit_reused = ceil(total_scripts * 0.35)` (happy-path reuse) +
`e2e_reused = ceil(e2e_scenarios * 0.50)` + `new_scripts = ceil(reused * 0.05)`.
Execution time scales by `sme_availability` (good=1.0, limited=1.5, poor=2.2)
and `uat_cycles`. Sign-off is a flat `2 days × number of selected L0 pillars`.

---

## API Endpoints

```
GET  /api/estimation/taxonomy    → full L0/L1/L2/L3 tree for the frontend
POST /api/estimation/calculate   → body matches calculate_estimation()'s kwargs (selected_scope/phases/coverage/...)
POST /api/estimation/export      → generates the Excel workbook from a calculated result
```

## Output Files

```
core/estimation_output_builder.py::build_estimation_excel() → .xlsx only — no .docx export exists
```
Sheets: summary, L1 breakdown, team plan, assumptions (verify exact sheet
list in the builder before citing one that isn't there — it evolves).

---

## Key Files

| File | Role |
|---|---|
| `core/estimation_engine.py` | All calculation logic — `calculate_estimation()` |
| `core/estimation_output_builder.py` | `build_estimation_excel()` — Excel export only |
| `data/oracle_taxonomy.json` | L0/L1/L2/L3 taxonomy reference — the 6 L0 pillar names above |
| `data/oracle_modules.json` | 48 modules per its own `_meta.total_modules` (a separate, older file from the taxonomy — see `test-generation.md`'s caveat on this same file) |
