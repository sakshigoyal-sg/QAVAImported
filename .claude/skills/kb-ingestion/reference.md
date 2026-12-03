# kb-ingestion: supporting reference

Loaded on demand from SKILL.md.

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
