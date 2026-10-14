# Skill: KB Document Ingestion

Use this skill when the user asks about uploading documents to the Knowledge Base, feeding test cases or process docs into memory, training the model with their own files, or ingesting Oracle Fusion documentation.

---

## Two Ingestion Paths

### 1. AI Smart Extract (recommended for all formats)

**Frontend:** Knowledge Base page → Import → **"🤖 AI Smart Extract (Any Format)"**

**API:** `POST /api/kb/smart-ingest`
```
file:            any file (PDF, DOCX, XLSX, CSV, TXT)
module:          optional Oracle module hint (e.g. Procurement)
oracle_release:  optional release (e.g. 26A)
```

**What the AI extracts:**
- Document type (test_cases, requirements, process_doc, config_guide, mixed)
- Oracle module + release (auto-detected if not provided)
- Structured test cases with steps, expected results, test data, navigator paths
- Best practices → stored in agent memory
- Navigator paths (Navigator > Module > Page)
- Key processes and module context summary

**Where it saves:** `knowledge_base/training/kb_<id>_<module>_<training_type>_smart.json`
where `training_type` is `test_cases` or `business_process`
(`core/knowledge_base.py:954-955`) — don't assume it's always `test_cases`.

**What gets indexed:** All extracted test cases are individually indexed in SQLite for similarity search — used as few-shot examples in future test generation.

---

### 2. Manual Upload (structured formats only)

**Frontend:** Knowledge Base page → Import → choose type manually

**API:** `POST /kb/upload`
```
file:       .xlsx/.csv (test_cases) | .pdf/.docx (business_process) | .json (import)
entry_type: test_cases | business_process | test_generation | impact_analysis
module:     Oracle module
```

| Type | Expected Format |
|---|---|
| test_cases | Excel with columns: TC ID, Test Case Name, Test Type, Priority, Steps, Expected Result, Test Data |
| business_process | PDF/Word — raw text saved, used as process context |
| test_generation | JSON export from a previous test generation job |
| impact_analysis | JSON export from a previous impact analysis job |

**Template:** Download from KB page → "Download Template" button

---

## How Ingested Data Feeds Future Generation

```
Upload document
  → DocumentMemoryAgent.analyze_document()
      → LLM extracts test cases + best practices
  → kb.save_smart_upload()
      → knowledge_base/training/kb_*.json
      → SQLite per-TC index (for similarity search)
  → agent memory: best_practices[]

Future test generation for same module:
  → kb.retrieve_test_examples(module, release)
      → scores all training entries (module match × keyword match)
      → returns top 3 entries as few-shot examples
  → kb.retrieve_relevant_test_cases(query_text, module)
      → SQLite similarity search → top 5 individual TCs as reference
  → injected into test generator prompt as KNOWLEDGE BASE TRAINING DATA
```

---

## Autonomous Agent Tool

The agent can also ingest documents via the `ingest_document` tool:

```python
tool_name: "ingest_document"
tool_input: {
    "file_path": "/path/to/uploaded/file.pdf",
    "module": "HCM",          # optional
    "oracle_release": "26A"   # optional
}
```

The agent stores best practices in its memory and saves the full KB entry.

---

## Supported File Types

| Extension | Smart Extract | Manual |
|---|---|---|
| .pdf | ✅ | ✅ (business_process) |
| .docx / .doc | ✅ | ✅ (business_process) |
| .xlsx / .xls | ✅ | ✅ (test_cases) |
| .csv | ✅ | ✅ (test_cases) |
| .txt | ✅ | — |
| .json | — | ✅ (import only) |

---

## Key Files

| File | Role |
|---|---|
| `agent/document_memory_agent.py` | AI extraction engine — LLM prompt + fallback |
| `core/knowledge_base.py` → `save_smart_upload()` | Saves rich extracted entry |
| `app.py` → `/api/kb/smart-ingest` | FastAPI route for smart upload |
| `agent/tools.py` → `ingest_document` | Agent tool for autonomous ingestion |
| `knowledge_base/training/` | Where all uploaded training data lives |

---

## Verifying What Was Ingested

```bash
# List all training entries
curl -H "Authorization: Bearer <token>" http://localhost:8000/kb/entries?entry_type=training | python3 -m json.tool

# Check KB stats
curl -H "Authorization: Bearer <token>" http://localhost:8000/kb/stats

# See agent memory best practices
cat agent_memory/agent_state.json | python3 -c "
import json,sys; d=json.load(sys.stdin)
bps = d['oracle_knowledge']['best_practices']
print(f'{len(bps)} best practices:')
[print(f'  {b[\"practice\"]}') for b in bps[-5:]]
"
```

---

## Quality Notes

- **Smart Extract uses Haiku** (fast, cheap) by default — switches to primary provider model if Haiku unavailable
- **Fallback:** If LLM extraction fails, keyword-only extraction runs (no test cases, best practices only)
- **Best practices** from all uploads accumulate in `agent_memory/agent_state.json` and persist across sessions
- **Test case indexing** uses SQLite full-text search — similarity search fires on every test generation for the same module
