---
name: oracle-source-authorization
description: Use when anyone asks whether Oracle or customer content may be crawled, scraped, ingested, stored, embedded, quoted or reused for QAVA (docs.oracle.com, My Oracle Support, Customer Connect, Oracle GitHub repos, licences, terms of use, permission), and before changing an ingester or scheduled ingestion job. Source-specific rights gate (ADR-100): what the terms read allow per action, the code gate, how a row is reopened.
---

# Oracle source authorization

This is a development control for **what may enter QAVA knowledge**, not a legal opinion. Never declare a restricted source authorised. Only the owner or Oracle Legal can; you record their confirmation.

## Before touching any source
1. Find the source's row in `data/oracle_knowledge/source_authorization.json` (readable matrix: `docs/engineering/source-authorization-matrix.md`). Actions: discover, collect, store, extract, embed, retrieve, commercial use, customer-facing reproduction, train.
2. `allowed` and `conditional` pass; `hold`, `prohibited` and `not_determined` block. For `conditional`, check every listed condition (for GitHub: licence UPL-1.0 verified per repo in `github_licence_check.json`).
3. Not in the registry means blocked. Add a row first, with the terms you actually read and the date.

## How the gate works (verified in code)
`core/source_authorization.py`: `decision()`, `require()`, `gated()`. Every collection entry point under `core/copilot/ingestion/` carries `@gated(...)` and returns `{"skipped": True, "reason": "source_not_authorized"}` without network work; GitHub ingestion is limited to `eligible_repos()`. Any new ingester or cron job needs the same decorator and a test in `tests/test_source_authorization.py`. A restricted row can only turn `allowed` when `rights_confirmation` has `by`, `date` and `reference`; `validate_registry` and the tests enforce it.

## What the terms said (read 2026-12-02, summary)
Web Terms: Materials personal, informational, noncommercial, unmodified, not redistributed; no robots or scrapers without written permission. Support Portal terms (My Oracle Support): no automated access, confidential, no use to build or train AI, never a source. docs.oracle.com Legal Notices: no copying or display except as a licence or law allows. The AI Terms (effective 2026-09-16) were read 2026-12-02: they cover customers' use of Oracle AI features, grant no documentation rights and say nothing about crawling or embedding docs, so those actions stay not_determined (not legal advice). Public availability is not a reuse right.

## Existing stored content
Already-stored docs, readiness, packs and process models are held in place (ADR-096, ADR-100): do not delete, do not distribute, do not extend. Whether runtime retrieval over them may continue is an owner decision. Customer artifacts stay tenant-bound and never enter shared knowledge without that customer's written authorisation.

## Common failures
- Treating a publicly readable page as licensed for reuse.
- Adding an ingester or cron path with no gate.
- Putting a customer name or tenant data into shared metadata or a skill.
- Copying quotes into skills or docs (keep them in the data files only).
- Marking a row `allowed` with no recorded confirmation.

## Done when
`tests/test_source_authorization.py` passes, the matrix file is regenerated (`scripts/build_source_authorization.py`), and any new row cites the terms read and the date.
