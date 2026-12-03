<!-- Moved verbatim from CLAUDE.md on 2026-12-01 (context diet). Paths in this file are repo-root-relative. -->


## Multi-agent review pass (2026-11-04)

Eight parallel reviews (generation, impact/release, KB/RAG/KG, config/FDD/video/estimation, security/API,
portal UI, page modules + event booth, data layer/platform) merged into `develop`. The **recorder
(Automation Studio, `fusion_test_studio/`, `automation/`) was deliberately not touched.** Findings that were
reported but not fixed, with severity and file:line, are in
[`docs/REVIEW_2026-11-04.md`](docs/REVIEW_2026-11-04.md) — read it before assuming an area is clean.
Contract changes worth knowing (additive unless stated):

- **Honest failure instead of "completed, nothing found"** — impact analysis raises `ImpactAnalysisError` when
  every model call fails; a partial run carries `analysis_status`, `analysis_complete`, `failed_groups`,
  `groups_*`, `text_coverage` and is never linked as a project's assessment or saved to the KB. Release
  sign-off carries an (overridable) `analysis_incomplete` blocker; `POST /api/copilot/projects/{id}/release-cycles/{release}/reanalyze`
  re-runs a failed cycle. New result fields: `summary_lines`, `next_steps`, `severity_basis`, `detection_source`,
  `ai_detection_note`, `source_excerpts`. Modules: `core/impact_chunking.py`, `core/impact_result_utils.py`.
- **Test generation** — `Job.cancelled` / `Job.no_retry`; `/status/{id}` gains `error_message`;
  `generation_stats.warnings`; batch upload returns `skipped` and batch status/download are owner-only;
  `DocumentParseError` + `validate_upload` (zip-bomb guard, 422 for unreadable files); `/enterprise/generate`
  passes `project_id`; `core/testgen_support.py`. Truncated model JSON is salvaged per element and only the unmet
  slots are re-requested (no whole-chunk regeneration).
- **Knowledge layer** — copilot chat responses add `grounded` / `grounding_status`; `sources` may be `[]` (with `n`)
  and a zero-source answer shows an explicit banner instead of a fabricated "Knowledge Base" citation; 404/502 are
  now returned instead of ungrounded text. KB/KG listings are tenant-scoped inside the SQL/Chroma query (not after
  `LIMIT`); `get_context(project_id)` adds `source_status` and a per-source timeout; retrieved text is fenced
  against prompt injection; `retrieve_relevant_test_cases` fails closed without a project; JSON KB import
  quarantines instead of letting an entry declare itself global. New: `core/kb_index.py`, `core/kb_scoped_queries.py`,
  `core/copilot/ingestion/client_docs.py`. KG: `seed_from_kb_entry` used `tc_id[:8]`, which collapsed 3,219 test
  cases into 498 entities — fixed (re-seed to repair existing graphs).
- **Readiness, estimation, video, FDD** — readiness `overall` may be `null` and each dimension carries `assessed`
  ("Not assessed" instead of invented 50/70/80 defaults); estimation returns 422 for unknown input and an
  `assumptions` block; video analysis never invents steps for failed batches and adds `analysis_warnings`;
  `core/export_helpers.py`, `generators/fdd_normalize.py`; environment exceptions accept `expires_on`;
  integration defects are keyed `<project>:<id>`.
- **Platform** — `EvaluationResult.overall` may be `None` (unscored; the engine no longer invents 0.70/0.5);
  workflow status `not_implemented` and sub-agent status `incomplete` exist; `PromptStoreError`; 9 new indexes
  (suite rollup 441 → 0.04 ms, webhook lookup 8.6 → <0.01 ms on a synthetic 300k-row DB); `tests/conftest.py`
  carries a pytest ≥ 9 shim for sync tests that depend on async autouse fixtures.
- **UI** — `static/ui-kit.js` loads **before** `portal.js` and provides `showToast`, `uiConfirm`, `uiPrompt`
  (no native `alert/confirm/prompt`); page modules share `window.F2UI` (`product-shell.js`) whose toast delegates to
  `showToast`. Demo pacing/"Simulated" handling applies to demo accounts only. The event booth keeps its state in
  `sessionStorage` key `evt26d.v2`; `opt_in_ends_26d` now means *exactly* "ends with 26D"; the catalogue is served
  gzip + ETag (`core.event_catalogue.http_parts`).
