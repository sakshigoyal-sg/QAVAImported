# Oracle 26D Local Release-Notes Corpus Audit

Source corpus: `/Users/shailesh.goyal/Downloads/New Oracle Prospects/Oracle 26C Automation/Oracle_26D_Release_Notes`
Register: `/Users/shailesh.goyal/Downloads/New Oracle Prospects/Oracle 26C Automation/analysis/change_register.json` (643 rows, release 26D)

**Scope note:** the corpus holds 3075 files total, but only 811 are `.md` (the rest, 2262, are `.png` screenshots plus 2 `.DS_Store` noise files). `change_register.json`'s `source_files` field only ever points at `.md` paths (or a literal non-path marker for summary rows), so all the reference/duplicate/content analysis below is scoped to the 811 `.md` files. Images are counted but not otherwise analyzed here.

---

## 1. Total file count, by pillar

| Pillar | All files (incl. .png) | `.md` files only |
|---|---:|---:|
| Enterprise Resource Planning | 687 (+1 `.DS_Store`) | 170 |
| Human Capital Management | 615 | 272 |
| Industries | 108 | 62 |
| Supply Chain Manufacturing | 1663 | 307 |
| **Total** | **3073** (+2 `.DS_Store` = 3075) | **811** |

Supply Chain Manufacturing dominates both file count and, especially, image count (1356 of the 2262 `.png` files, ~60%) — this pillar's modules are documented with far more screenshots per feature than the others.

## 2. File naming patterns

- **`Feature Summary.md`: 41 files.** These are per-module rollup/index pages, not individual feature articles. Verified by reading several in full (e.g. `Supply Chain Manufacturing/Sales and Operations Planning Whats/Feature Summary.md`): each is a markdown table (`| Module | Feature | Tags | Impact to Existing Processes | Action to Enable |`) listing every feature in that module with a link to its own page, preceded by a boilerplate legend defining "Large scale / Small scale / Report / None / Potential Setup." No feature prose lives here — it's pure navigation + impact/enablement classification, structurally identical to a table of contents.
- **Specific feature-title `.md` files: 770 files.** These contain real content: a title, a `**Source:**` doc link, a repeated H1, then prose sections like benefit bullets, "Try it:" numbered steps, screenshots (`![...](./images/...)`), "Steps to enable and configure," and "Tips and considerations." Example verified in full: `Supply Chain Manufacturing/.../Define sales structure for configur.md` — several paragraphs of genuine feature description plus a walkthrough.
- 41 + 770 = 811, confirming no other naming pattern exists among the `.md` files.

## 3. Duplicate files

Hashed all 811 `.md` files (SHA-256). Found **15 duplicate groups, 41 files total involved** (i.e. 41 files are copies of something else in the corpus; roughly 26 "extra" copies beyond one canonical instance per group).

- 11 groups have exactly **3** identical copies — all are "Common Technologies and User Experience" articles (Reporting and Analytics, AI Agent Studio, Configuration and Extensibility, Applications Security, User Experience) cross-listed byte-for-byte under **Human Capital Management**, **Industries/Public Sector - Common Technologies**, and **Supply Chain Manufacturing** — each pillar's "Common Technologies" section is apparently populated from one shared source document. Example: `.../Reporting and Analytics/Deprecated and new BI view objects.md` appears identically in all three, matching the pattern already seen in the `change_register.json` sample.
- 4 groups have exactly **2** copies — same phenomenon but only between HCM and Industries/Public-Sector (smaller AI Agent Studio articles, plus one `Feature Summary.md` rollup duplicated between `Human Capital Management/Common Technologies and User Experi/Feature Summary.md` and `Industries/Public Sector - Common Technologies/Feature Summary.md`).
- No duplication was found involving Enterprise Resource Planning in any group — the cross-listed "Common Technologies" content only spans HCM / Industries-Public-Sector / SCM.

Full list of the 15 groups (hash, paths) is in the JSON deliverable's `duplicate_groups` array.

## 4. Empty or near-empty files

**Zero files under ~50 bytes, and zero whitespace/heading-only files.** The smallest `.md` file in the entire corpus is 200 bytes (`Human Capital Management/Help Desk Whats New 26D/Help Desk/Visual Builder.md`). Every file carries at minimum a title, a `**Source:**` link, and a one-line product/release tag — so nothing is truly empty. However (see §6) a meaningful number of files are *thin cover pages* in the 200–650 byte range that carry no individual feature content, even though they don't meet a strict near-empty threshold.

## 5. Referenced vs. unreferenced files

Parsed `change_register.json` (a flat JSON array of 643 feature rows). Each row's `source_files` is semicolon-separated; 54 of those entries are a literal non-path marker (summary-row-only — i.e. synthesized rows with no single backing file), leaving **755 distinct referenced `.md` paths**, all of which were confirmed to exist in the corpus (zero dangling references).

- **Referenced: 755 of 811 `.md` files (93.1%).**
- **Unreferenced: 56 of 811 `.md` files (6.9%).**
  - 41 of those 56 are `Feature Summary.md` rollups (expected — they're TOC pages, not features the register would track individually).
  - **15 are specific-named files that are genuinely not referenced by any register row.**

## 6. Characterization of unreferenced files

All 15 non-`Feature Summary` unreferenced files were read in full. Every one of them is a short module-, sub-module-, or section-level **cover/title page** (200–624 bytes) — a title, a source link, a product name, and at most one short descriptive paragraph about the module as a whole, never a specific dated feature. None contain individual feature content that the register appears to have missed. Examples:

| Path | Size | What it is |
|---|---:|---|
| `Enterprise Resource Planning/Risk Management Redwood Whats New 2/Risk Management Redwood.md` | 240 B | Pure title/cover page: title + source link + "What's New Update 26D" + doc number. No prose. |
| `Human Capital Management/Help Desk Whats New 26D/Help Desk/Help Desk Request Management.md` | 228 B | Same cover-page pattern for the Help Desk module. |
| `Human Capital Management/Help Desk Whats New 26D/Help Desk/Visual Builder.md` | 200 B | Same pattern — the smallest file in the whole corpus. |
| `Human Capital Management/Learning and Development Whats New/.../Learners.md` | 206 B | Section title page only. |
| `Human Capital Management/Talent Management Whats New 26D/Talent Management/Goal Management.md` | 442 B | One umbrella paragraph describing Goal Management generically ("Oracle Goal Management enables you to transform business objectives into goals…") — not a specific tracked feature, so correctly excluded from a feature-level register. |
| `Human Capital Management/Talent Management Whats New 26D/Talent Management/Talent Management.md` | 224 B | Literally: "Features under this section are available to all talent applications." Pure navigation framing. |
| `.../Talent Management/Profile Management.md`, `Succession Management.md`, `Talent Review.md`, `Touchpoints.md`, `Performance Management.md`, `Check-Ins.md` | 201–624 B | Same umbrella-intro pattern for each Talent Management sub-area. |

**Conclusion for this question: no real/missed feature content was found among the unreferenced files.** The register's 93.1% file-coverage rate is not actually a gap — the uncovered 6.9% is entirely navigation (Feature Summary rollups) and thin cover pages that have no individual feature to extract.

## 7. File size distribution (`.md` only)

- Min: 200 bytes
- Max: 35,176 bytes
- Median: 3,499 bytes
- Total: ~3.59 MB across 811 files
- Average: ~4.4 KB/file

This is a small corpus by embedding-pipeline standards — the full `.md` text would fit comfortably in a handful of megabytes, well within normal chunking/embedding budgets. The `.png` screenshots (not measured here) are almost certainly the dominant byte volume of the overall 3075-file tree but weren't sized since they're out of scope for text ingestion.

## 8. Other structural notes

- Two `.DS_Store` macOS artifact files exist (`Oracle_26D_Release_Notes/.DS_Store` and `.../Enterprise Resource Planning/.DS_Store`) — noise, not content; must be excluded from any file-walk/ingestion filter.
- No top-level README/index file exists in the corpus itself (the "index" role is played per-module by `Feature Summary.md`).
- Folder depth for `.md` files ranges from 10 to 13 path segments relative to the corpus root (pillar → product_area → module → optional submodule → file) — mostly consistent but not perfectly uniform; any ingestion script should walk recursively rather than assume a fixed depth.
- `change_register.json` is a flat JSON array (not `{"features": [...]}`) with 18 columns per row for 26D — much leaner than the sibling `change_register_26C.json` (472 rows, 90+ columns including AI/Redwood/security/testing classification, evidence, and confidence fields), confirming 26C was a separate, more elaborate analysis pass. Only briefly inspected per the task's instructions — not a focus of this audit.
- 54 of 643 26D register rows are "summary row only" with no single backing `.md` file — these are synthesized rows (e.g. cross-cutting observations), not parse failures, since every other referenced path was confirmed to exist.

---

*Deliverable JSON counterpart: `/Users/shailesh.goyal/my-project/oracle_test_framework/work/26d_local_corpus_inventory.json`*
