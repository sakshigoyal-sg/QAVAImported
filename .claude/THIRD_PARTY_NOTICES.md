# Third-party skill content

Text-based content only; no scripts, hooks or plugins were installed. Pinned to the commit shown. Licence texts are in `.claude/third-party-licenses/`.
Register and verdicts: `docs/engineering/skill-acquisition-register.md`.

| Local file | Source | Commit | Licence | Change |
|---|---|---|---|---|
| `skills/systematic-debugging/*` | obra/superpowers `skills/systematic-debugging` | 22f0b463e7a5e579904dd6211a520321035526f7 | MIT, (c) 2025 Jesse Vincent | References to other superpowers skills and shipped scripts removed |
| `skills/owasp-security/*` | agamm/claude-code-owasp `.claude/skills/owasp-security` | 1ae29cb22518560e3625d77f2ae64f61647d9201 | MIT | QAVA scope block added to SKILL.md; two example secret literals in `reference/` replaced by a placeholder so the repo secret scan passes |
| `agents/code-reviewer.md` | anthropics/claude-plugins-official `pr-review-toolkit` | d9e78ca5fbf5333a08959c6a0f0ae8cdda83c938 | Apache-2.0 | Read-only tools; confidence filter replaced |
| `agents/silent-failure-hunter.md`, `skills/refactor-behaviour-preserving` | same repo (`silent-failure-hunter`, `code-simplifier`) | same | Apache-2.0 | Rewritten for Python/QAVA |
| `skills/code-review-workflow` | obra/superpowers `requesting-code-review`, `receiving-code-review` | 22f0b463e7a5 | MIT | Condensed; GitHub actions removed |
| `skills/ai-security-testing`, `skills/api-security-review` | OWASP/secure-agent-playbook | 65d4efd2cd0b081d52101e9708792b944e4ddebb | CC BY 4.0; taxonomy: Arcanum PI Taxonomy, Jason Haddix (CC BY 4.0) | Condensed; authorisation and environment guards added |
| `skills/skill-authoring` | anthropics/skills `skill-creator` | e4bb5d960d87126ff3b3a8af1a104b7db67560ba | Apache-2.0 | Condensed; scripts and viewer not imported |
| `skills/impact-analysis/release-adoption-method.md` | oracle-samples/fusion-ai-skills `release-management/fusion-release-adoption-advisor` | 308e912e4c7fc2952c3fee0361ab97767e8801cf | UPL-1.0, (c) 2026 Oracle | Condensed adaptation; no scripts or data imported |
| `skills/oracle-ai-studio-agentic/*`, `data/oracle_knowledge/upl_intelligence/*` | oracle/fusion-ai-studio, oracle/Fusion-Setup-Configuration-Registry, oracle-samples/fusion-ai-skills and 19 sample repos (commits in `data/oracle_knowledge/upl_staging_manifest.json`) | per manifest | UPL-1.0, (c) 2026 / earlier Oracle per repo | Counts, frontmatter, graph edges and condensed prose only; two skills declaring Apache-2.0 excluded; no scripts imported |

Not imported: Trail of Bits `differential-review` (CC-BY-SA-4.0, share-alike, pending licence decision). `skills/differential-review` is an independent QAVA procedure.
`claude-md-improver`: not installed; its guidance was used to review the existing structure only.
