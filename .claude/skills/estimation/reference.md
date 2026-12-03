# estimation: supporting reference

Loaded on demand from SKILL.md.

## Key Files

| File | Role |
|---|---|
| `core/estimation_engine.py` | All calculation logic — `calculate_estimation()` |
| `core/estimation_output_builder.py` | `build_estimation_excel()` — Excel export only |
| `data/oracle_taxonomy.json` | L0/L1/L2/L3 taxonomy reference — the 6 L0 pillar names above |
| `data/oracle_modules.json` | 48 modules per its own `_meta.total_modules` (a separate, older file from the taxonomy — see `test-generation`'s caveat on this same file) |
