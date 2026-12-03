---
paths:
  - "data/oracle_*.json"
  - "data/entity_registry.json"
  - "data/release_features/**"
  - "docs/KNOWLEDGE_SOURCES.md"
  - "core/copilot/ingestion/**"
  - "core/release_knowledge.py"
  - "core/knowledge_service.py"
---

Oracle knowledge is never written from model memory. Only ingest from sources in `docs/KNOWLEDGE_SOURCES.md`; resolve names against `data/oracle_taxonomy.json`, new entity types go in `data/entity_registry.json`; static catalogs carry `_meta.extension_policy`; every fact carries provenance (source file, release, status). Content not yet reviewed by a subject expert must be marked `sme_review: pending`. Detail: `docs/reference/release-knowledge-layer.md`.
