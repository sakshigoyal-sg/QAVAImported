# Drift comparison method (reference for config and snapshot diffs)

Idea adapted, in our own words, from oracle-samples/fusion-ai-skills (UPL-1.0, commit 308e912e4c7fc2952c3fee0361ab97767e8801cf),
skills `fusion-bicc-schema-drift-detect`, `fusion-bicc-data-drift-detect`, `fusion-bicc-drift-remediation`. No code or text was copied and
no shipped script is run. Status: development guidance for reviewing QAVA's own config-snapshot and release-diff features; not a new runtime feature.

1. **Structural drift**: compare two snapshots (baseline vs current) and, where one exists, a target contract. Classify each difference with a
   policy table instead of ad-hoc judgement: removed key fields, a type change on a key measure (numeric/date to string) and a required target-contract field missing are the upstream's
   examples of the most severe class; nullability changes (relaxed or tightened) are a separate drift type whose severity upstream leaves to its policy file (not read);
   added fields are described as usually additive and low. Five levels: critical, high, medium, low, info. Spot-checked against the upstream references 2026-12-01. Keep the severity table in a data file so it can be reviewed.
2. **Data drift** (when structure is unchanged): compare profile snapshots (null rate, distinct count, numeric range) against thresholds.
3. **Remediation plan**: derive actions from the two reports, critical first, mapped to approved actions only. Never auto-apply.
4. **Safety of the source skills (read 2026-12-01)**: the scripts import only standard-library modules and write only to caller-given output paths
   (unconfined: validate them if ever ported); `allowed-tools` grants `Bash(python:*)` and the remediation skill also `Bash(sh:*)`: do not import those grants;
   the shipped test-pack runs `rm -rf` on a results directory: do not carry it over. CSV profiles can contain customer data: treat as customer content.
5. Two other skills in that repo declare Apache-2.0 in frontmatter while shipping UPL-1.0 (`ateam-fusion-skill-prompt-architect`,
   `fusion-resilient-agentic-data-pipeline`): do not copy them. `fusion-integration-design-assistant` (14 authored reference cards, no scripts) is reference-only,
   a development-skill pattern: router file, indexed references with authority and freshness metadata, "cite only what you used".
