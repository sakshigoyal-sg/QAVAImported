# config-workbook: supporting reference

Loaded on demand from SKILL.md.

## Key Files

| File | Role |
|---|---|
| `agent/config_workbook_reviewer.py` | `is_config_workbook()`, `ConfigWorkbookReviewer.parse_workbook()`, `validate_completeness()` |
| `agent/config_diff_engine.py` | `ConfigDiffEngine.diff_workbook_versions()` / `identify_test_script_impact()` — baseline vs current diff |
| `core/config_output_builder.py` | Exports config review to Excel/Word |
| `agent/knowledge_ingester.py:ingest_file()` | Auto-detection + routing |

---
