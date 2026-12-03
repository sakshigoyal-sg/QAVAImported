#!/usr/bin/env bash
# Repeatable dependency + static security scan (SEC-020..SEC-039, 2026-11-08).
#
# Runs, from a throw-away scanner venv (never the project's .venv, which the dev
# server and the test suite use):
#   1. pip-audit -r requirements.txt            (what a fresh install would resolve)
#   2. pip-audit over `.venv` pip freeze          (what is actually installed; can drift)
#   3. npm audit (full and --omit=dev) for every package.json outside node_modules
#   4. npm audit of the vendored front-end bundles' pinned versions
#      (static/vendor/flow-canvas, static/marketing/.../assets/videos)
#   5. bandit -ll (medium+) over the portal's Python packages
#
# Output: outputs/security_scan/<YYYY-MM-DD_HHMMSS>/ (outputs/ is gitignored).
# Exit status is 0 even when findings exist; read summary.txt. A tool that fails
# to run is reported in summary.txt as "TOOL ERROR".
#
# Usage:  ./scripts/security_scan.sh            # full scan
#         SCAN_PYTHON=python3.11 ./scripts/security_scan.sh   # audit as another interpreter
#         SCANNER_VENV=/path/to/venv ./scripts/security_scan.sh  # reuse a scanner venv
#
# Needs network access (PyPI / npm advisory databases). Prints no secrets: it reads
# requirements and lock files only, never .env.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO"

STAMP="$(date +%Y-%m-%d_%H%M%S)"
OUT="$REPO/outputs/security_scan/$STAMP"
mkdir -p "$OUT"
SUMMARY="$OUT/summary.txt"
: > "$SUMMARY"
say() { echo "$*" | tee -a "$SUMMARY"; }

SCAN_PYTHON="${SCAN_PYTHON:-}"
if [ -z "$SCAN_PYTHON" ]; then
  # Same minor version as the project venv when possible (target is Python 3.12, minimum 3.10).
  if [ -x "$REPO/.venv/bin/python" ]; then
    PROJECT_MINOR="$("$REPO/.venv/bin/python" -c 'import sys;print("%d.%d"%sys.version_info[:2])')"
    for cand in "python$PROJECT_MINOR" /usr/bin/python3 python3; do
      if command -v "$cand" >/dev/null 2>&1 && \
         [ "$("$cand" -c 'import sys;print("%d.%d"%sys.version_info[:2])' 2>/dev/null)" = "$PROJECT_MINOR" ]; then
        SCAN_PYTHON="$cand"; break
      fi
    done
  fi
  SCAN_PYTHON="${SCAN_PYTHON:-python3}"
fi

SCANNER_VENV="${SCANNER_VENV:-${TMPDIR:-/tmp}/qava-security-scanner-venv}"
if [ ! -x "$SCANNER_VENV/bin/pip-audit" ] || [ ! -x "$SCANNER_VENV/bin/bandit" ]; then
  "$SCAN_PYTHON" -m venv "$SCANNER_VENV" || { say "TOOL ERROR: cannot create scanner venv with $SCAN_PYTHON"; exit 1; }
  "$SCANNER_VENV/bin/pip" install -q --upgrade pip >/dev/null 2>&1
  "$SCANNER_VENV/bin/pip" install -q pip-audit bandit >/dev/null 2>&1 || { say "TOOL ERROR: pip install pip-audit bandit failed"; exit 1; }
fi
export PYTHONWARNINGS=ignore

say "QAVA security scan $STAMP"
say "scanner python: $("$SCANNER_VENV/bin/python" --version 2>&1) | pip-audit $("$SCANNER_VENV/bin/pip-audit" --version 2>/dev/null | awk '{print $2}') | bandit $("$SCANNER_VENV/bin/bandit" --version 2>/dev/null | head -1 | awk '{print $2}')"
say "git: $(git rev-parse --short HEAD 2>/dev/null) ($(git rev-parse --abbrev-ref HEAD 2>/dev/null)), uncommitted changes included"
say ""

summarize_pip_audit() {  # $1 = json file
  "$SCANNER_VENV/bin/python" - "$1" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception as e:
    print("  TOOL ERROR: unreadable pip-audit output (%s)" % e); sys.exit(0)
deps = d.get("dependencies", [])
vuln = [p for p in deps if p.get("vulns")]
print("  %d known vulnerabilities in %d of %d packages" % (sum(len(p["vulns"]) for p in vuln), len(vuln), len(deps)))
for p in sorted(vuln, key=lambda p: p["name"]):
    fixes = sorted({f for v in p["vulns"] for f in v.get("fix_versions", [])[:1]})
    print("  - %-24s %-12s %2d  fixed in: %s" % (p["name"], p["version"], len(p["vulns"]), ", ".join(fixes) or "no fix"))
PY
}

# 1. requirements.txt as resolved
say "== pip-audit -r requirements.txt"
"$SCANNER_VENV/bin/pip-audit" -r requirements.txt -f json -o "$OUT/pip-audit-requirements.json" \
  > "$OUT/pip-audit-requirements.log" 2>&1
summarize_pip_audit "$OUT/pip-audit-requirements.json" | tee -a "$SUMMARY"

# 2. what .venv actually has installed
if [ -x "$REPO/.venv/bin/python" ]; then
  say "== pip-audit of installed .venv (pip freeze)"
  "$REPO/.venv/bin/python" -m pip freeze 2>/dev/null | grep -v -e '^-e ' -e ' @ file:' > "$OUT/venv-freeze.txt"
  "$SCANNER_VENV/bin/pip-audit" -r "$OUT/venv-freeze.txt" --no-deps --disable-pip -f json \
    -o "$OUT/pip-audit-venv.json" > "$OUT/pip-audit-venv.log" 2>&1
  summarize_pip_audit "$OUT/pip-audit-venv.json" | tee -a "$SUMMARY"
fi
say ""

# 3. npm audit for every package.json (outside node_modules / worktrees / venvs)
if command -v npm >/dev/null 2>&1; then
  while IFS= read -r pj; do
    dir="$(dirname "$pj")"; tag="$(echo "${dir#./}" | tr '/' '_')"
    say "== npm audit: $dir"
    if [ ! -f "$dir/package-lock.json" ]; then say "  no package-lock.json - skipped"; continue; fi
    work="$OUT/npm_$tag"; mkdir -p "$work"
    cp "$dir/package.json" "$dir/package-lock.json" "$work/"
    (cd "$work" && npm audit --omit=dev > "$OUT/npm-audit-$tag-prod.txt" 2>&1; \
                   npm audit            > "$OUT/npm-audit-$tag-full.txt" 2>&1)
    say "  prod: $(tail -n 3 "$OUT/npm-audit-$tag-prod.txt" | grep -E 'vulnerabilit' | tail -1)"
    say "  full: $(tail -n 3 "$OUT/npm-audit-$tag-full.txt" | grep -E 'vulnerabilit' | tail -1)"
    rm -rf "$work"
  done < <(find . -name package.json -not -path '*/node_modules/*' -not -path './.venv/*' \
             -not -path './.claude/*' -not -path './vendor/*' -not -path './outputs/*' | sort)

  # 4. vendored bundles: audit the exact versions they embed
  say "== npm audit: vendored front-end bundles"
  deps=""
  add_dep() { deps="$deps\"$1\":\"$2\","; }
  # flow-canvas versions are pinned in its README table.
  if [ -f static/vendor/flow-canvas/README.md ]; then
    for pkg in react react-dom @xyflow/react; do
      v="$(grep -E "^\| \`$pkg\` \|" static/vendor/flow-canvas/README.md | head -1 | awk -F'|' '{print $3}' | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)"
      [ -n "$v" ] && add_dep "$pkg" "$v"
    done
  fi
  # marketing animation bundles embed "<pkg>@<version>" banners.
  for pv in $(grep -ohE '(babel/standalone|react-dom|react)@[0-9]+\.[0-9]+\.[0-9]+' \
                static/marketing/oracle-ai-site/assets/videos/*.html 2>/dev/null | sort -u); do
    pkg="${pv%@*}"; v="${pv##*@}"; [ "$pkg" = "babel/standalone" ] && pkg="@babel/standalone"
    case "$deps" in *"\"$pkg\":"*) ;; *) add_dep "$pkg" "$v";; esac
  done
  if [ -n "$deps" ]; then
    work="$OUT/npm_vendored"; mkdir -p "$work"
    printf '{"name":"vendored-audit","private":true,"version":"1.0.0","dependencies":{%s}}\n' "${deps%,}" > "$work/package.json"
    say "  versions: $(cat "$work/package.json" | sed 's/.*"dependencies"://')"
    (cd "$work" && npm install --package-lock-only --ignore-scripts >/dev/null 2>&1 && \
       npm audit > "$OUT/npm-audit-vendored.txt" 2>&1)
    say "  $(tail -n 3 "$OUT/npm-audit-vendored.txt" | grep -E 'vulnerabilit' | tail -1)"
    rm -rf "$work"
  fi
else
  say "== npm audit: TOOL ERROR - npm not on PATH"
fi
say ""

# 5. bandit (medium+)
say "== bandit -ll core app.py agent plugins validation orchestration generators"
"$SCANNER_VENV/bin/bandit" -r core app.py agent plugins validation orchestration generators -ll -q \
  -f json -o "$OUT/bandit.json" > "$OUT/bandit.log" 2>&1
"$SCANNER_VENV/bin/bandit" -r core app.py agent plugins validation orchestration generators -ll -q \
  -f txt -o "$OUT/bandit.txt" > /dev/null 2>&1
"$SCANNER_VENV/bin/python" - "$OUT/bandit.json" <<'PY' | tee -a "$SUMMARY"
import json, sys, collections
try:
    d = json.load(open(sys.argv[1]))
except Exception as e:
    print("  TOOL ERROR: unreadable bandit output (%s)" % e); sys.exit(0)
r = d.get("results", [])
print("  %d medium/high findings" % len(r))
for (tid, name, sev), n in sorted(collections.Counter((x["test_id"], x["test_name"], x["issue_severity"]) for x in r).items()):
    print("  - %s %-32s %-6s x%d" % (tid, name, sev, n))
PY
say ""
say "Raw output: $OUT"
say "Triage of the 2026-11-08 baseline (which hits are false positives and why): docs/security/evidence/bandit-triage.txt"
