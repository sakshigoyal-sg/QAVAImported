# Oracle Fusion AI Portal
**InfoBeans Technologies** — AI-powered testing tools for Oracle Fusion Cloud implementations

---

## Overview

The Oracle Fusion AI Portal is a full-stack web application that automates and accelerates Oracle Fusion Cloud testing across the entire project lifecycle. It supports multiple AI providers and two user modes (Lite and Enterprise), making it usable by individual consultants and large delivery teams alike.

---

## Features

### AI Test Case Generator
Upload an Oracle Fusion Functional Design Document (FDD) or Technical Design Document (TDD) and the AI generates structured test cases with:
- Positive, Negative, Boundary, and Security test types
- Oracle Fusion navigation paths (e.g., `Navigator > Procurement > Purchase Orders`)
- Realistic test data aligned to Oracle Fusion data formats
- Traceability matrix (Requirements → Test Cases)
- 25-column Excel workbook (L2/L3 taxonomy) + JSON export for automation frameworks
- Word document export
- Batch ZIP download for multiple files

### Release Impact Analyzer
Paste or upload Oracle Fusion quarterly release notes and receive an AI-generated impact assessment covering:
- Impacted modules across all Oracle Fusion pillars (Financials, HCM, SCM, Procurement, Projects, CX)
- Breaking changes and configuration risks
- Recommended regression test areas
- Risk-rated action plan
- Excel, Word, and JSON export

### FDD Generator
Describe an Oracle Fusion business process in plain language and generate a structured Functional Design Document (FDD) ready for review or further test case generation.

### Video / Screen Recording Analyzer
Upload a video screen recording of an Oracle Fusion test run or process walkthrough. The portal extracts frames, analyzes them with a vision-capable AI model, and outputs:
- Consolidated test steps with Oracle Fusion screen names and navigation paths
- Test data extracted from visible field values
- Excel and JSON output ready for test management tools

### Config Workbook Reviewer
Upload an Oracle Fusion configuration workbook (Excel). The portal detects config-style sheet patterns, reviews mandatory field completeness, flags TBD / pending items, identifies high-risk configuration areas (approval hierarchies, ledger setup, payroll, tax, SoD), and produces a structured review report.

### Test Estimation Engine
Calculate SIT, E2E, and UAT effort for an Oracle Fusion test engagement. Inputs are Oracle taxonomy (L1/L2/L3 process hierarchy), coverage level, and team composition. Outputs include:
- Script count by phase
- Hours and elapsed timeline by role (Analyst, Lead, Business User)
- AI-assisted vs manual scripting comparison
- Exportable Excel estimation workbook

### News & Updates AI Feed
Curates and summarises the latest Oracle Fusion Cloud release news, quarterly update highlights, and Oracle blog posts — presented as an in-portal AI-generated feed.

### Oracle Autonomous Agent
A background agent that monitors portal activity across all users, evaluates test case quality, identifies coverage gaps, and adds targeted training entries to the knowledge base. Runs on a schedule or on demand.

---

## Multi-Provider LLM Support

The portal supports eight AI providers. Users supply their own API key, or Enterprise mode uses server-managed keys.

| Provider | Notes |
|----------|-------|
| Anthropic | Default for test generation and impact analysis |
| OpenAI | GPT-4o and later models |
| Google Gemini | Gemini 2.0 and later |
| Groq | Fast inference via Llama and Mixtral models |
| Cerebras | Ultra-fast inference |
| OpenRouter | Aggregated access to many model families |
| Together AI | Open-source model hosting |
| Oracle GenAI (OCI) | On-premise / sovereign cloud via Oracle Cloud Infrastructure |

Model strings (e.g., `claude-opus-4-5`, `gpt-4o`) are user-configurable per request.

---

## User Modes

**Lite mode** — users supply their own API key per session. Keys are never stored server-side.

**Enterprise mode** — administrators configure server-side API keys via environment variables. Users in Enterprise mode do not need their own keys. The portal automatically selects the best available provider based on a priority cascade.

---

## Setup

### 1. Install dependencies
```bash
cd oracle_test_framework
pip3 install -r requirements.txt
```

### 2. Configure environment (optional for Lite mode)
```bash
cp .env.example .env
# Edit .env — set PORTAL_JWT_SECRET and any ENTERPRISE_* API keys
```

### 3. Start the server
```bash
python3 app.py
# or
uvicorn app:app --reload --port 8000
```

### 4. Open in browser
```
http://localhost:8000
```

---

## API Reference

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/auth/register` | Create a new user account |
| `POST` | `/auth/login` | Authenticate and receive JWT token |
| `POST` | `/upload` | Upload FDD/TDD and start test generation job |
| `GET` | `/status/{job_id}` | Poll job status and progress |
| `GET` | `/download/{job_id}` | Download generated Excel / JSON / Word |
| `POST` | `/impact` | Start release impact analysis job |
| `GET` | `/download-impact/{job_id}` | Download impact analysis output |
| `POST` | `/video` | Upload video for test step extraction |
| `GET` | `/download-video/{job_id}` | Download video analysis output |
| `POST` | `/kb/upload` | Upload knowledge base training entry |
| `GET` | `/kb/entries` | List knowledge base entries |
| `GET` | `/kb/stats` | Knowledge base aggregate statistics |
| `POST` | `/api/estimation/calculate` | Calculate SIT/E2E/UAT effort |
| `POST` | `/api/estimation/export` | Export estimation as Excel workbook |
| `GET` | `/health` | Backend health check |
| `GET` | `/docs` | FastAPI interactive API documentation |

---

## Supported File Inputs

| Format | Supported Features |
|--------|--------------------|
| PDF | Test generation, impact analysis, knowledge base upload |
| DOCX | Test generation, impact analysis, FDD upload |
| XLSX | Test generation, config workbook review, knowledge base |
| MP4 / MOV / AVI / MKV / WEBM | Video screen recording analysis |

Max file size: **30 MB** (documents), **500 MB** (video)

---

## Project Structure

```
oracle_test_framework/
├── app.py                         ← FastAPI server — all endpoints and job management
├── core/
│   ├── test_generator.py          ← AI test case generation (multi-provider)
│   ├── impact_analyzer.py         ← Release impact analysis
│   ├── video_analyzer.py          ← Video frame extraction and AI analysis
│   ├── document_parser.py         ← PDF / DOCX / XLSX text extraction
│   ├── output_builder.py          ← Test case Excel / JSON / Word export
│   ├── impact_output_builder.py   ← Impact analysis Excel / Word export
│   ├── video_output_builder.py    ← Video analysis Excel / JSON export
│   ├── estimation_engine.py       ← SIT/E2E/UAT effort calculation engine
│   ├── estimation_output_builder.py ← Estimation Excel workbook export
│   ├── knowledge_base.py          ← File-based few-shot learning store
│   ├── enterprise_provider.py     ← Server-side provider cascade (Enterprise mode)
│   ├── project_config.py          ← Module-level test generation configuration
│   ├── jira_exporter.py           ← Jira Cloud REST API export
│   ├── auth.py                    ← JWT authentication and password hashing
│   ├── database.py                ← SQLite persistence (users, keys, job history)
│   ├── settings.py                ← Centralised application settings
│   └── logging_config.py          ← Structured JSON logging (production) / dev format
├── agent/
│   ├── agent.py                   ← Oracle Autonomous Agent main loop
│   ├── tools.py                   ← LLM tool definitions and executor
│   ├── memory.py                  ← Persistent JSON agent memory
│   ├── knowledge_ingester.py      ← URL / file / text ingestion into agent memory
│   ├── portal_client.py           ← Portal REST client for agent use
│   ├── quality_evaluator.py       ← Test case quality scoring (4 dimensions)
│   └── report_builder.py          ← Agent insights report generator
├── static/
│   ├── index.html                 ← Portal frontend
│   ├── portal.js                  ← Frontend application logic
│   └── style.css                  ← Styling (Oracle red/blue branding)
├── config/
│   └── oracle_modules.json        ← Oracle module taxonomy and release notes
├── data/
│   └── oracle_taxonomy.json       ← L1/L2/L3 process taxonomy for estimation
├── knowledge_base/                ← Stored few-shot KB entries (auto-managed)
├── uploads/                       ← Temporary uploaded files (auto-cleaned)
├── outputs/                       ← Generated output files (expire after 2 hours)
├── requirements.txt
├── VERSION
└── README.md
```

---

## Oracle Release Coverage

The test generator and impact analyzer have knowledge of Oracle Fusion quarterly updates including:
- **26A** (Jan 2026) — current default
- 25D (Oct 2025), 25C (Jul 2025), 25B (Apr 2025), 25A (Jan 2025)
- 24D, 24C, 24B, 24A and earlier

---

*Oracle Fusion AI Portal — InfoBeans Technologies — v1.0.0*
