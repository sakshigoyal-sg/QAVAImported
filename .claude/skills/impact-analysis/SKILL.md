---
name: impact-analysis
description: Use for Oracle release impact analysis: release notes in, module coverage, AI capability detection, severity calibration, chunking and honest-failure behaviour (core/impact_analyzer.py).
---

# Skill: Release Impact Analysis

Use this skill when the user asks about release impact, Oracle release notes, 26A/25D analysis, module coverage, AI capabilities detection, or severity calibration.

## Pipeline (`core/impact_analyzer.py`)

```
1. Parse document       → core/document_parser.py
2. Smart truncate       → preserves AI/deprecation sections (never truncates those)
3. LLM analysis         → structured JSON prompt → Anthropic/OpenAI/OCI
4. Post-processing (pure Python, no LLM):
   ├── _detect_ai_capabilities()      → 2-tier: LLM flags + KNOWN_AI_AGENTS_BY_RELEASE
   ├── _validate_module_coverage()    → diffs against canonical module list
   ├── _check_severity_calibration()  → warn if >60% High severity
   ├── _build_opt_in_tracker()        → all features needing explicit activation
   └── _build_redwood_impacts()       → UI migration checklist
5. Risk scoring         → (TxImpact×2) + (FinImpact×2) + (Intg×1.5) + ChangeType + AIBonus
6. Severity Rules Engine → 2-pass override (force/upgrade first, downgrade second)
7. Validate output      → validation/validator.py (ENABLE_AI_VALIDATION=true)
```

## Key Constants

- **`ORACLE_CANONICAL_MODULES`** — loaded from `data/oracle_module_registry.json` (118 functional modules as of 2026-08; falls back to the older `data/entity_registry.json` if that file is absent). Ground truth for coverage gap detection — see `core/impact_analyzer.py::_load_canonical_modules()`.
- **`KNOWN_AI_AGENTS_BY_RELEASE`** — 26A: 17 confirmed AI agents (authoritative registry)
- **Severity calibration** — fires if >60% modules flagged High (LLMs over-inflate)
- **Coverage matching** — 3 rules: exact / canonical-in-analyzed / multi-word-only (no single-word fuzzy)

## Current Release: 26A

Known AI Agents (injected if LLM detects <2): 17 agents across HCM, Finance, SCM, Procurement, CX

## Output Files

```
outputs/ReleaseImpact_<release>_<modules>_<timestamp>.xlsx
outputs/ReleaseImpact_<release>_<modules>_<timestamp>.docx
outputs/ReleaseImpact_<release>_<modules>_<timestamp>.json
```

## KB Auto-Save

After each successful analysis → `knowledge_base/impact_analysis/kb_<id>_<module>_<release>.json`

New metadata fields (P1): `oracle_version`, `confidence`, `verified_by_human`, `expires_at` (+90 days), `usage_count`

## Common Issues

| Symptom | Cause | Fix |
|---|---|---|
| AI capabilities empty | LLM missed them | KNOWN_AI_AGENTS_BY_RELEASE auto-injects |
| All modules "covered" | Fuzzy match false positives | Fixed — 3-rule strict matching |
| Everything "High severity" | LLM inflation | Severity rules engine + calibration warning |
| Opt-in tracker has 1 item | ai_capabilities not passed | Fixed — `_build_opt_in_tracker(ai_capabilities=...)` |

## API Endpoint

```
POST /impact/analyze
Content-Type: multipart/form-data
Fields: file, module, oracle_release, provider, model
```
(Enterprise-provider variant at `POST /enterprise/impact`.)

## Evidence Classification (Wave 3 Packet 1F, ADR-084, added 2026-09-01)

Each finding also gets an additive `evidence` block —
`resolution_status`/`match_strength`/`applicability_status`/`integration.status`,
computed by `_classify_finding_evidence()`/`_apply_evidence_classification()` —
alongside the frozen, unchanged legacy `impact_confidence` field. Several of
its states (`RESOLVED_CONFIG`, `DIRECT_CONFIG_MATCH`, `CONFIRMED_IMPACT`,
`NOT_APPLICABLE`, `integration.CUSTOMER_CONFIRMED`) are defined but
deliberately unreachable today — no governed-configuration-evidence or
customer-integration-record input exists yet (Option B, deferred). Don't
assume a finding will ever show those states without checking whether that
input source has since been built. `RegressionPredictor` is never called
from this pipeline; `linked_regression_tests` is a static
`{"available": false, "reason": "PROJECT_SCOPING_REQUIRED"}` stub — see
`core/regression_predictor.py`/`core/regression_suite_lineage.py` (Wave 3
Packet 1G) for the real, separately-invoked regression-suite path.

## Related: Release "What's New" Catalog

`core/release_whats_new.py` is a second, independent consumer of the same
`data/release_features/{release}.json` this analysis produces structural
diffs from — it backs `GET /api/releases/{release}/whats-new` (a per-release
opt-in/mandatory/AI-capability catalog surfaced on the portal, not derived
per-job). See `release-ingestion` for how that file gets its structured
`effort`/`how_to_enable`/`how_to_use`/`benefits` fields populated.

Method notes adapted from Oracle's release adoption advisor (source rules, consolidation, confidence labels, output shape): [release-adoption-method.md](release-adoption-method.md).
