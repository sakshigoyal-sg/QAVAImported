# Engineering Baseline — 2026-08-11

**Read-only observation.** No functional change. Not an ADR-worthy decision —
this is a measured snapshot, the first step of the Engineering Intelligence
Foundation initiative (see `docs/DECISIONS.md`'s E0–E3 entry; the original
planning notes for this initiative live in a local, machine-specific Claude
Code plan file, not in this repository, so treat `docs/DECISIONS.md` and
CLAUDE.md as the source of truth going forward, not that file). Written
before E1–E4 touch anything, so later phases have a real floor to reproduce
or beat.

## 1. CLAUDE.md drift found

- `## Project Structure`'s `.claude/skills/` block lists only 4 files
  (`run-agent.md`, `impact-analysis.md`, `test-generation.md`,
  `evaluate-quality.md`). **15 actually exist** — the other 11
  (`kb-ingestion.md`, `debate-engine.md`, `providers-models.md`,
  `copilot-rag.md`, `cost-monitoring.md`, `config-workbook.md`,
  `fdd-generation.md`, `frontend-portal.md`, `release-ingestion.md`,
  `estimation.md`, `video-analysis.md`, `workflow-engine.md`) grew unlisted.
- `## Project Structure`'s `tests/` block lists only `sample_run.py` and
  `test_excel_counts.py`. **5 files actually exist**: those two, plus
  `test_phase4_evidence.py`, `live/__init__.py`, `live/test_fusion_execution.py`.
- **No test-run command is documented anywhere in CLAUDE.md** — a new session
  has no way to know how to verify a change without being told.

## 2. Test fragmentation snapshot

Four real entry points, each invoked differently, no single command runs
everything:

| Entry point | Invocation | Type |
|---|---|---|
| `tests/sample_run.py` | `python3 tests/sample_run.py` (see finding below — needs `PYTHONPATH=.`) | standalone script, own pass/fail counter |
| `tests/test_excel_counts.py` | `.venv/bin/python3 -m pytest tests/test_excel_counts.py -v` | pytest |
| `tests/test_phase4_evidence.py` | `.venv/bin/python3 -m pytest tests/test_phase4_evidence.py -v` | pytest |
| `tests/live/test_fusion_execution.py` | `.venv/bin/python3 -m pytest tests/live/test_fusion_execution.py -v` | pytest, env-gated |

No `pytest.ini`, `pyproject.toml`, `setup.cfg`, or `conftest.py` exists — the
two real pytest files each duplicate their own `sys.path.insert(...)`
boilerplate, and `pytest tests/` as one command does not currently work
cleanly across all of them.

**Real bug found while establishing this baseline**: `sample_run.py`'s own
docstring says `cd oracle_test_framework` then `python3 sample_run.py`, but
the file lives at `tests/sample_run.py`, not the repo root. Its
`BASE_DIR = Path(__file__).parent` resolves to `tests/`, not the repo root,
so `python3 tests/sample_run.py` from the repo root fails with
`ModuleNotFoundError: No module named 'core'` — 6 of 8 checks fail purely on
import, not on real logic. Running with `PYTHONPATH=.` set works around it.
This is a genuine invocation-path bug, not a design choice — E2's
`dev/verify.py` must either set `PYTHONPATH` explicitly when invoking it, or
the file's `BASE_DIR` should be fixed to `.parent.parent`; either way, this
needs to be handled deliberately, not silently.

## 3. Regression baseline (real numbers, measured 2026-08-11)

| Entry point | Result | Runtime |
|---|---|---|
| `tests/sample_run.py` (with `PYTHONPATH=.`) | **8/8 passed** | ~1.0s |
| `tests/test_excel_counts.py` | **22/22 passed** | 1.65s |
| `tests/test_phase4_evidence.py` | **25/25 passed** | 0.04s |
| `tests/live/test_fusion_execution.py` | **2 skipped** (no `RUN_LIVE_FUSION_TESTS`/`FUSION_TEST_*` env vars) | 0.01s |

**Total: 55 passed, 0 failed, 2 skipped.** This is the floor `./dev/verify`
(E2) must reproduce or beat — if a future run of `./dev/verify` reports fewer
than 55 non-skipped passes without an explicit, reported reason, that's a
regression, not a flaky baseline.

## 4. Environment notes

- System `python3`/`python` are not the right interpreters for this repo —
  `python` resolves via `pyenv` to 3.13 (no dependencies installed);
  `.venv/bin/python3` is the correct one (3.9.6 when this baseline was taken; the
  runtime is Python 3.12, minimum 3.10, since 2026-11-13 — see
  `security-assessment/python-upgrade-report.md`) and is what actually has `pytest`/`openpyxl`/etc. installed.
  `dev/verify.py` (E2) must invoke `.venv/bin/python3` explicitly, not assume
  `python3` on `PATH` resolves correctly.
