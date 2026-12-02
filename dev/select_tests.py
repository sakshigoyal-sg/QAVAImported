#!/usr/bin/env python3
"""Pick the tests a change set needs: one batch, run once. Not a replacement for ./dev/verify.py.

    dev/select_tests.py                 # changed files vs HEAD (+ untracked), print the selection
    dev/select_tests.py --run           # then run it once with pytest
    dev/select_tests.py core/auth.py    # explicit files
    dev/select_tests.py --base a69a4f4a # files changed in commits since a ref (plus uncommitted ones)

Rules, in order:
  1. A changed test file selects itself.
  2. A changed module selects every test that imports or names it (text index of tests/).
  3. Cross-cutting paths add fixed sets (auth/tenancy/schema/frontend/knowledge), because a textual
     import graph cannot see them. See CROSS_CUTTING.
  4. docs/, skills, rules, memory and other non-code files select nothing.
  5. A changed code file that nothing maps to is reported as UNMAPPED and the selection is
     marked "expand": run the wider area or ./dev/verify.py. It is never silently dropped.
"""
from __future__ import annotations

import fnmatch
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"

CROSS_CUTTING = [
    (("app.py", "core/auth*.py", "core/rbac.py", "core/security_*.py", "core/request_guard.py", "core/scope_context.py"),
     ["tests/test_api_authz_matrix.py", "tests/test_security_hardening.py", "tests/test_cross_project_idor.py",
      "tests/test_scope_context.py", "tests/test_scope_context_routes.py"]),
    (("core/database.py", "core/repository*.py", "core/schema/*", "core/kb_*.py", "core/knowledge_base.py",
      "core/knowledge_graph/*"),
     ["tests/test_schema_snapshot.py", "tests/test_kb_tenant_scoping.py", "tests/test_project_membership.py",
      "tests/test_repository_scope_enforcement.py"]),
    (("static/*.js", "static/pages/*.js", "static/index.html"),
     ["tests/test_inline_handler_lint.py", "tests/test_workspace_navigation_ui.py", "tests/test_portal_output_xss.py",
      "tests/test_portal_ui_review.py"]),
    (("core/call_ai*", "core/test_generator.py", "core/enterprise_provider.py", "core/data_minimization.py",
      "core/prompt_safety.py", "core/model_router/*"),
     ["tests/test_testgen_review_fixes.py", "tests/test_customer_content_provider_allowlist.py"]),
    (("data/oracle_*.json", "data/entity_registry.json", "data/oracle_knowledge/*", "core/release_knowledge.py",
      "core/knowledge_service.py", "scripts/build_oracle_knowledge_pack.py"),
     ["tests/test_release_knowledge.py", "tests/test_oracle_knowledge_pack.py"]),
]
NON_CODE = ("docs/", "analysis/", ".claude/", "work/", "knowledge_base/", "security-assessment/", "*.md", "data/")


def changed_files(base: str = "") -> list[str]:
    out = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=ROOT, text=True, capture_output=True).stdout
    files = {l[3:].split(" -> ")[-1] for l in out.splitlines() if l[3:]}
    if base:
        diff = subprocess.run(["git", "diff", "--name-only", f"{base}...HEAD"], cwd=ROOT, text=True, capture_output=True).stdout
        files |= {l for l in diff.splitlines() if l}
    return sorted(files)


def module_names(path: str) -> list[str]:
    p = path[:-3] if path.endswith(".py") else path
    dotted = p.replace("/", ".")
    names = [dotted, path]
    if dotted.endswith(".__init__"):
        names.append(dotted[: -len(".__init__")])
    return names


def select(files: list[str]) -> tuple[list[str], list[str], list[str]]:
    tests = {f for f in files if re.match(r"(tests|fusion_test_studio/tests)/test_.*\.py$", f)}
    texts = {t: t.read_text(errors="ignore") for t in TESTS.glob("test_*.py")}
    unmapped, reasons = [], []
    for f in files:
        if f in tests or any(fnmatch.fnmatch(f, g) or f.startswith(g) for g in NON_CODE if not g.startswith("data/")):
            continue
        hit = False
        for pats, sel in CROSS_CUTTING:
            if any(fnmatch.fnmatch(f, p) for p in pats):
                tests.update(s for s in sel if (ROOT / s).exists())
                hit = True
        if f.endswith(".py"):
            names = module_names(f)
            for t, txt in texts.items():
                if any(n in txt for n in names):
                    tests.add(str(t.relative_to(ROOT)))
                    hit = True
            if f.startswith("fusion_test_studio/") and (ROOT / "fusion_test_studio/tests").exists():
                tests.add("fusion_test_studio/tests")
                hit = True
        if not hit and (f.endswith((".py", ".js", ".html", ".css", ".yml", ".toml")) or f.startswith("data/")):
            unmapped.append(f)
    return sorted(tests), unmapped, reasons


def main(argv: list[str]) -> int:
    run = "--run" in argv
    base = ""
    if "--base" in argv:
        i = argv.index("--base")
        base = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    files = [a for a in argv if not a.startswith("--")] or changed_files(base)
    tests, unmapped, _ = select(files)
    print(f"changed={len(files)} selected_tests={len(tests)} unmapped_code={len(unmapped)}")
    for u in unmapped[:15]:
        print(f"  UNMAPPED {u}")
    if unmapped:
        print("  -> expand: run the wider area or ./dev/verify.py for these")
    if any(u.startswith("core/api_routes/") for u in unmapped):
        print("  -> an extracted router is exercised over HTTP, not by import name: also run tests/test_api_authz_matrix.py "
              "and the tests that call its routes")
    manual = [f for f in files if f.startswith("tests/playwright/") and not f.endswith("package-lock.json")]
    for m in manual[:10]:
        print(f"  MANUAL {m}")
    if manual:
        print("  -> TypeScript Playwright smoke suite: not run by this tool or by verify.py. Run `npm test` in tests/playwright "
              "against a running dev server (QAVA_E2E_EMAIL, QAVA_E2E_PASSWORD), or report it as NOT RUN")
    if not tests:
        print("no Python tests selected" + (" (manual suite above is NOT covered)" if manual else ": no application tests needed for this change set"))
        return 0
    if not run:
        print(" ".join(tests))
        return 0
    return subprocess.call([str(ROOT / ".venv/bin/python3"), "-m", "pytest", "-q", "-x", "--no-header", *tests], cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
