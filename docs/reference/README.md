# Reference documents (moved out of CLAUDE.md, 2026-12-01)

Content was moved verbatim, then classified. **Authoritative** means update that file when the area changes; the dated entries inside are the change history of the area, not separate instructions.

| File | Class | Authoritative source / note |
|---|---|---|
| `security-controls.md` | Current rules + dated history | Rules in each bullet are current; dated headers (VAPT, SEC-nnn) are the audit trail. Detail docs: `docs/security/` |
| `privacy-data-governance.md` | Current rules + decisions | Tracker: `docs/security/privacy-data-governance-tracker.md` is authoritative for status |
| `tenant-scope.md` | Current rules | `core/scope_context.py` docstrings |
| `feature-flags-and-ops.md` | Current (flags, tunables); status lines drift | `.env` and `core/settings.py` are authoritative; "currently active" lines are not |
| `platform-services.md` | Current | Code under `core/model_router/`, `core/prompt_store/`, `plugins/`, `agent/mesh/` |
| `automation-studio-rules.md` | Current rules | Design: `docs/architecture/automation-studio/` |
| `api-routes-and-navigation.md` | Summary | Authoritative: `docs/architecture/api-routes.md`, `docs/architecture/navigation/` |
| `release-knowledge-layer.md` | Mixed: current design plus 2026-10 implementation journal | Design: `docs/architecture/knowledge-graph.md`; "Resolved" notes supersede earlier "Known gaps" text |
| `release-explorer-event-config.md` | Current | Event booth: `docs/architecture/event-26d-impact.md`; config platform: `docs/architecture/config-execution.md` |
| `review-pass-2026-11-04.md` | Historical contract-change record | Open findings: `docs/REVIEW_2026-11-04.md` |
| `testing-and-lint.md` | Current; test selection superseded by `dev/select_tests.py` for choosing batches | `pyproject.toml`, `dev/verify.py` |
| `architecture-notes.md` | Current summaries | Code and `docs/architecture/data-flows.md` |

Superseded and stale statements noted so far: the 26D "known gaps" in `release-knowledge-layer.md` that its later sections close; "verify against `.env`" status lines in `feature-flags-and-ops.md`. Do not add new status text here; put current status in the execution checkpoint only.
