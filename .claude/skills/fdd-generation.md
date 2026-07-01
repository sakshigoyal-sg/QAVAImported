# Skill: FDD Generation

Use this skill when the user asks about Functional Design Documents (FDDs), generating FDDs from requirements, FDD sections, FDD export formats, or the FDD pipeline.

---

## What Is an FDD?

A Functional Design Document describes how Oracle Fusion will be configured for a business process. It covers: as-is process, to-be process, configuration requirements, integration points, data migration, reports, test scenarios.

---

## Pipeline (`generators/fdd_generator.py`)

```
POST /fdd/generate  OR  POST /enterprise/fdd/generate
  → extract_file_content()
      Supports: PDF, DOCX, XLSX, images (PNG/JPG via vision API)
      Images → _describe_image(client, provider, model) → text description
  → synthesize_content()
      LLM synthesizes all extracted content → structured dict:
        {process_name, business_context, as_is, to_be, stakeholders,
         config_items, integration_points, data_migration, risks}
  → generate_fdd_sections()
      Sections 1–7 and 9–10 generated in one LLM call
  → generate_test_cases_section()
      Section 8: generates test scenarios from synthesis
  → Exports:
      fdd_excel_export.py → Excel workbook (one tab per section)
      fdd_docx_export.py  → Word document with proper headings/tables
      fdd_pdf_export.py   → PDF (via docx → PDF conversion)
```

---

## FDD Sections

| # | Section |
|---|---|
| 1 | Executive Summary |
| 2 | As-Is Process |
| 3 | To-Be Process |
| 4 | Oracle Fusion Configuration Requirements |
| 5 | Integration Points |
| 6 | Data Migration |
| 7 | Reports & Analytics |
| 8 | Test Scenarios (generated separately) |
| 9 | Risks & Mitigations |
| 10 | Open Items / Decision Log |

---

## API Endpoints

```
POST /fdd/generate
Content-Type: multipart/form-data
Fields:
  files[]         — one or more source files (PDF, DOCX, XLSX, PNG, JPG)
  module          — Oracle module (e.g. Procurement)
  oracle_release  — release version (e.g. 26A)
  provider        — AI provider
  model           — model name
  project_name    — client/project name for document header

POST /enterprise/fdd/generate
  Same fields + enterprise provider selection
```

---

## Output Files

```
outputs/FDD_<ProjectName>_<Module>_<timestamp>.xlsx
outputs/FDD_<ProjectName>_<Module>_<timestamp>.docx
outputs/FDD_<ProjectName>_<Module>_<timestamp>.pdf
```

---

## Image / Screenshot Support

If source files include PNG/JPG (e.g. screenshots of current system):
- Anthropic: `claude-opus-4-8` vision → describes UI elements
- OpenAI: `gpt-4o` vision
- Gemini: `gemini-2.0-flash` vision

Vision providers: Anthropic, OpenAI, Gemini, OpenRouter, TogetherAI. Groq/OCI not supported for images.

---

## Key Files

| File | Role |
|---|---|
| `generators/fdd_generator.py` | Core pipeline — all 4 stages |
| `generators/fdd_excel_export.py` | Excel output |
| `generators/fdd_docx_export.py` | Word output |
| `generators/fdd_pdf_export.py` | PDF output |
| `app.py:/fdd/generate` | Standard route |
| `app.py:/enterprise/fdd/generate` | Enterprise route |

---

## Progress Tracking

FDD generation uses a progress callback (`_prog`). Frontend polls `/status/{job_id}` to display:
```
10% — Extracting content from files
30% — Synthesizing requirements
52% — Generating FDD sections
75% — Generating test scenarios
90% — Exporting to Excel/Word/PDF
```
