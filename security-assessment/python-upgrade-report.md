# Python runtime upgrade report (VAPT-028 / OPS-023)

Date: 2026-11-13. Branch: `claude/python-310-upgrade-887945`. Not pushed, not merged.

## Interpreter
- Chosen: **Python 3.12.13** (pyenv, `~/.pyenv/versions/3.12.13`; pyenv global untouched). Venv: `.venv312` in the worktree.
- Minimum supported: 3.10. 3.12 preferred over 3.13 because passlib still imports `crypt` (removed in 3.13).
- No 3.10+ interpreter existed on the machine before this work.

## Pins changed in `requirements.txt` (all exact)
| Package | Old | New | Why |
|---|---|---|---|
| fastapi | 0.128.8 | 0.133.1 | lowest release accepting Starlette >= 1.3.1 |
| starlette (new pin) | 0.52.1 (transitive) | 1.3.1 | 5 advisories |
| python-multipart | (old) | 0.0.31 | 6 advisories |
| pdfplumber | (old) | 0.11.10 | brings pdfminer.six 20260107 |
| requests | (old) | 2.33.0 | advisory |
| python-dotenv | (old) | 1.2.2 | advisory |
| yt-dlp | (old) | 2026.7.4 | 6 advisories |
| idna | 3.15 | 3.18 | httpx2 2.12 requires >= 3.18 |
| soupsieve | (old) | 4.0 | 4 advisories |
| pytest | 8.4.2 | 9.0.3 | advisory (conftest already had a pytest 9 shim) |
| anyio | (old) | 4.14.2 | 2 advisories |
| httpx2 / httpcore2 (new pins) | - | 2.12.0 / 2.12.0 | required by the above |
| pillow (new pin) | 12.x | 13.0.0 | 59 advisories |
| urllib3 (new pin) | 2.x | 2.8.0 | 7 advisories |
| sentence-transformers / torch / transformers (new section) | hand-installed, undeclared | 5.6.0 / 2.15.0 / 5.22.2 | were used lazily but never pinned; torch 8 and transformers 6 advisories |

`pillow`, `urllib3`, `torch`, `transformers` are pinned at the version pip resolved and audited clean, not bisected to the lowest fixed version.
`pip check` is clean.

## pip-audit
- Before (old 3.9 venv freeze): **123 known vulnerabilities in 22 packages** (tracker said 101 on 2026-11-10; the advisory database grew).
- After (3.12, new pins, torch stack included): **8 raw / 6 unique in 3 packages**.

Remaining, none fixable by us:
- **chromadb 1.5.9**: CVE-2026-45829/45830/45831/45833. No fixed release; 1.5.9 is the latest.
- **ecdsa 0.19.2**: CVE-2024-23342 (Minerva timing). Upstream will not fix; pulled in by python-jose.
- **python-jose 3.5.0**: CVE-2026-85394. No fixed release; 3.5.0 is the latest.
Follow-up options: replace python-jose with PyJWT; evaluate whether chromadb's affected surface is reachable (server mode vs embedded).

## Code changes
No application code needed changes for 3.12, Starlette 1.x or FastAPI 0.133. Stdlib scan found no removed modules; two `asyncio.get_event_loop()` uses still work.
Runtime references updated: `dev/verify.py` (min 3.10 check, `.venv/bin/python3` path kept, falls back to `sys.executable`), `start_server.sh` (non-fatal warning below 3.10 so the live server on the old venv keeps restarting), `SETUP.md`, `CLAUDE.md`, `AGENTS.md`, `windows_setup.ps1`, `scripts/security_scan.sh`, `docs/ENGINEERING_BASELINE.md`, `.gitignore` (`.venv*/`). `Dockerfile.agent` and `docker-compose.yml` pin no Python image.

## Test result (Python 3.12.13, full `pytest tests/`)
17 failed, 2494 passed, 61 skipped, 2 xfailed.
- **8 Studio tests (e2e/intelligence/migration)**: environmental. playwright 1.64.1 (`requirements-worker.txt`) needs Chromium build 1248, which is not downloaded on this machine. With playwright 1.60.0 (cached browser) all 21 Studio tests pass. Operator: run `playwright install chromium` after installing the worker requirements.
- **Pre-existing, also fail on the old 3.9 venv**: `test_f2_page_modules::test_page_titles_name_the_page_and_every_sidebar_page_has_one`, `test_flow_builder_routes::...test_full_happy_path_via_routes`, `test_platform_review_fixes::test_stopping_the_watchdog_also_stops_the_portal_it_started`, and `test_impact_job_authorization` (order/state dependent: passes alone on 3.12, 6-7 of 8 fail in combination on both interpreters).
- Zero failures attributable to the upgrade.

## Operator steps to switch the live server
1. `brew install python@3.12` (or `pyenv install 3.12`).
2. Per server-stability practice, check `ps aux` for the `start_server.sh` watchdog; stop the watchdog first, then the portal.
3. `mv .venv .venv-py39-backup`
4. `python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-worker.txt && .venv/bin/playwright install chromium`
5. `.venv/bin/pip check`; `./dev/verify.py` (or targeted tests).
6. `./start_server.sh` and confirm `GET /health`.
7. Rollback: stop, `rm -rf .venv && mv .venv-py39-backup .venv`, restart (the old requirements are in git history).
`data/.fernet_key` and `data/portal.db` are untouched by any of this.
