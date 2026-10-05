# Skill: Config Workbook Review & Diff

Use this skill when the user asks about reviewing Oracle configuration workbooks, config completeness, TBD fields, config diffs between versions, or uploading config Excel files.

---

## What Is a Config Workbook?

An Oracle Fusion configuration workbook is an Excel file with ≥3 of these sheet name patterns:
`Configuration`, `Setup`, `Master Data`, `Parameters`, `Chart of Accounts`, `Business Units`, `Legal Entities`, `Security`, `Flexfields`, `Lookups`, `Profile Options`

Detection: `is_config_workbook(sheet_names)` → True if ≥3 matched. Used automatically in `KnowledgeIngester.ingest_file()` to route Excel files to the config reviewer instead of test-case parsing.

---

## Config Review Pipeline

```
Upload Excel → KnowledgeIngester.ingest_file() (agent) OR POST /kb/upload (manual)
  → is_config_workbook() → True → ConfigWorkbookReviewer.parse_workbook()
      Reads all sheets → extracts config items:
        {field_name, value, sheet, row, is_tbd, is_missing, risk_level}
      → validate_completeness():
          completeness_score  (0–100)
          tbd_count           (items with "TBD" or blank value)
          high_risk_tbd_count (mandatory fields still blank)
          missing_mandatory_fields (list)
          status: COMPLETE | INCOMPLETE | NEEDS_REVIEW
  → AgentMemory.store_config_workbook() → saves summary in agent state
  → Returns full workbook_data + validation dict
```

---

## Config Diff Engine (`agent/config_diff_engine.py`)

**Corrected 2026-09-12 — there is no `compare()` method; verified against
the actual class.** Compares two ALREADY-PARSED workbook dicts (the output
of `ConfigWorkbookReviewer.parse_workbook()`), not file paths:

```python
from agent.config_diff_engine import ConfigDiffEngine

engine = ConfigDiffEngine()
old_data = reviewer.parse_workbook("baseline.xlsx")
new_data = reviewer.parse_workbook("current.xlsx")
diff = engine.diff_workbook_versions(old_data, new_data)
# diff contains: added, removed, modified, total_changes, overall_risk, high_risk_change_count

impact = engine.identify_test_script_impact(diff)
# maps changed config fields to potentially-affected test scripts
```

Used by the autonomous agent to detect when a config workbook has changed between project phases.

---

## Completeness Scoring

**Corrected 2026-09-12** — actual thresholds/status values
(`agent/config_workbook_reviewer.py::validate_completeness()`):

| Score | Status | Meaning |
|---|---|---|
| ≥80 | PASS | Ready for review sign-off |
| 60–79 | WARNING | Some TBD items — review before UAT |
| <60 | FAIL | Significant gaps — not ready for testing |

**High-risk TBD fields**: mandatory config items (chart of accounts codes, legal entity params, business unit assignments) left blank. These block test execution.

`validate_completeness()`'s return shape has grown beyond a flat check —
it now does **per-module** mandatory-field checking (guarded by a minimum
items-per-module threshold, `_MIN_ITEMS_FOR_MANDATORY_CHECK`, to avoid
false "missing" flags on modules only cross-referenced in a few rows), and
also returns `field_catalog_matched_modules`, `field_catalog_unmatched_modules`,
and `field_check_coverage` (verified/partial/unverified) — read the current
function before assuming the older flat shape.

---

## Triggering via Agent

The agent's `ingest_document` tool automatically routes config workbooks:
```
file_path = "/path/to/Oracle_Config_Workbook_Finance.xlsx"
# → detected as config workbook → ConfigWorkbookReviewer → stored in agent memory
```

Agent memory records: `filename`, `module`, `config_items_count`, `completeness_score`, `tbd_count`, `high_risk_tbd_count`, `sheet_names`

---

## Manual Upload (Frontend)

**KB page → Import → AI Smart Extract** (or standard upload with `.xlsx`)

If the file is detected as a config workbook, it's automatically routed through ConfigWorkbookReviewer regardless of the selected type.

---

## Key Files

| File | Role |
|---|---|
| `agent/config_workbook_reviewer.py` | `is_config_workbook()`, `ConfigWorkbookReviewer.parse_workbook()`, `validate_completeness()` |
| `agent/config_diff_engine.py` | `ConfigDiffEngine.diff_workbook_versions()` / `identify_test_script_impact()` — baseline vs current diff |
| `core/config_output_builder.py` | Exports config review to Excel/Word |
| `agent/knowledge_ingester.py:ingest_file()` | Auto-detection + routing |

---

## Common Patterns

```python
# Check if an Excel is a config workbook
from agent.config_workbook_reviewer import is_config_workbook
import openpyxl
wb = openpyxl.load_workbook("Config.xlsx", read_only=True)
print(is_config_workbook(list(wb.sheetnames)))  # True/False

# Full review
from agent.config_workbook_reviewer import ConfigWorkbookReviewer
reviewer = ConfigWorkbookReviewer(memory=None)
data = reviewer.parse_workbook("Config.xlsx")
validation = reviewer.validate_completeness(data)
print(f"Score: {validation['completeness_score']}, TBDs: {validation['tbd_count']}")
```
