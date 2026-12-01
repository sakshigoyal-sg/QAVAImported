---
name: kb-ingestion
description: Use for Knowledge Base ingestion: AI Smart Extract, uploading test cases or process documents, supported file types, tenant scoping and verifying what was ingested.
---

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


## Supporting reference

File lists, verification, pitfalls and operational detail: [reference.md](reference.md).
