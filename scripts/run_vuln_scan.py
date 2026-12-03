#!/usr/bin/env python3
"""
Recurring dependency vulnerability scan + remediation SLA tracker (G3-5).

CI's existing `pip-audit` job (`.gitlab-ci.yml`, OPS-020/G1-4) is a per-push advisory check — it
tells you a merge introduced a new CVE, but nothing re-checks `develop` against newly published
CVEs for packages that haven't changed, and nothing tracks how long a known finding has sat
unfixed. G3-5 asks for an ongoing program, not a point-in-time check: recurring scanning, a formal
remediation SLA, and periodic access recertification (the access half is already `scripts/
access_review_report.py`, G2-3 — this script is the vulnerability-scanning half, meant to run on
the same quarterly cadence).

    .venv/bin/python3 scripts/run_vuln_scan.py [--json] [--sla-days-critical 7]
                                               [--sla-days-high 30] [--sla-days-medium 90]

Exit code: 0 = no finding has breached its SLA window (new findings still count, just not yet
overdue), 1 = at least one finding has been open longer than its severity's SLA.

State (`data/vuln_scan_state.json`, gitignored): a finding is first-seen-dated the first time this
script observes it (package + vulnerability id), and that date persists across runs so the SLA
clock survives a scan that finds the same CVE again — only a finding that stops appearing (fixed,
or the package was upgraded) is dropped from state. This mirrors `core/enterprise_provider.py`'s
circuit-breaker state file pattern: small, local JSON, no new dependency.

Severity SLA defaults (not an industry standard, a starting point — tune per `--sla-days-*` or the
SLA_DAYS_* env vars once the owner has a preference): critical 7 days, high 30 days, medium 90 days,
low/unscored unlimited (reported, never fails the gate on its own).

Degrades the same way `core/upload_scan.py`'s optional ClamAV scan does: `pip-audit` not installed
is a WARN, not a crash — this script adds no new hard dependency on `requirements.txt` (`pip-audit`
is already a documented, CI-only tool, not a runtime one).

Suggested cadence (same quarterly rhythm as `scripts/access_review_report.py`):
    0 6 1 */3 * cd /srv/qava && .venv/bin/python3 scripts/run_vuln_scan.py --quiet || <alert>
Or rely on OPS_ALERT_WEBHOOK (same `core.url_safety`-validated path as `ops_healthcheck.py` /
`run_scheduled_backup.sh`) and run it from cron/systemd without a separate alert command.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "data" / "vuln_scan_state.json"

DEFAULT_SLA_DAYS = {"critical": 7, "high": 30, "medium": 90}


def _run_pip_audit(requirements: Path) -> Optional[List[Dict]]:
    """Returns a list of {package, version, id, severity, fix_versions} dicts, or None if
    pip-audit itself isn't available (not installed — CI-only tool, see module docstring)."""
    pip_audit = shutil.which("pip-audit")
    cmd = [pip_audit, "-r", str(requirements), "--format", "json"] if pip_audit else \
        [sys.executable, "-m", "pip_audit", "-r", str(requirements), "--format", "json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired:
        return [{"package": "<scan>", "version": "", "id": "SCAN_TIMEOUT",
                  "severity": "high", "fix_versions": [], "_scan_error": True}]
    # "No module named pip_audit" (via `python -m pip_audit`) still exits 1 — same code as "found
    # vulnerabilities" — so check for the missing-module message before trusting returncode==1.
    if "No module named pip_audit" in (proc.stderr or ""):
        return None
    if proc.returncode not in (0, 1):  # pip-audit exits 1 when it finds vulnerabilities — not a tool error
        if "not found" in (proc.stderr or "").lower():
            return None
        return [{"package": "<scan>", "version": "", "id": "SCAN_ERROR",
                  "severity": "high", "fix_versions": [], "_scan_error": True,
                  "_detail": (proc.stderr or "")[:300]}]
    try:
        raw = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return [{"package": "<scan>", "version": "", "id": "SCAN_OUTPUT_UNPARSEABLE",
                  "severity": "high", "fix_versions": [], "_scan_error": True}]
    findings = []
    for dep in raw.get("dependencies", []):
        for vuln in dep.get("vulns", []):
            findings.append({
                "package": dep.get("name", "?"),
                "version": dep.get("version", "?"),
                "id": vuln.get("id", "?"),
                # pip-audit's JSON doesn't carry a normalized severity field for every source
                # (OSV entries often omit it) — default to "high" rather than silently under-
                # counting an unscored CVE as low-priority.
                "severity": (vuln.get("severity") or "high").lower() if isinstance(vuln.get("severity"), str) else "high",
                "fix_versions": vuln.get("fix_versions", []),
                "description": (vuln.get("description") or "")[:300],
            })
    return findings


def _load_state() -> Dict:
    if not STATE_FILE.exists():
        return {}
    try:
        return json.loads(STATE_FILE.read_text())
    except (json.JSONDecodeError, OSError):
        return {}


def _save_state(state: Dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True))


def evaluate(findings: List[Dict], sla_days: Dict[str, int]) -> Dict:
    """Merges findings against persisted first-seen dates, returns the full report. Pure function
    (state isn't saved here) so it's testable without touching the real state file."""
    now = time.time()
    state = _load_state()
    key_of = lambda f: "%s::%s" % (f["package"], f["id"])
    seen_keys = set()
    rows = []
    for f in findings:
        key = key_of(f)
        seen_keys.add(key)
        first_seen = state.get(key, {}).get("first_seen", now)
        state[key] = {"first_seen": first_seen, "last_seen": now, **f}
        age_days = (now - first_seen) / 86400.0
        sla = sla_days.get(f["severity"], None)
        overdue = sla is not None and age_days > sla
        rows.append({**f, "first_seen": first_seen, "age_days": round(age_days, 1),
                     "sla_days": sla, "overdue": overdue})
    # Drop findings that no longer appear (fixed or package upgraded) — state should not grow
    # unboundedly with every CVE ever observed.
    state = {k: v for k, v in state.items() if k in seen_keys}
    overdue_count = sum(1 for r in rows if r["overdue"])
    return {"findings": rows, "overdue_count": overdue_count, "total_count": len(rows), "_state": state}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="G3-5: recurring dependency vuln scan with a remediation SLA.")
    ap.add_argument("--requirements", default=str(ROOT / "requirements.txt"))
    ap.add_argument("--sla-days-critical", type=int,
                     default=int(os.environ.get("VULN_SLA_DAYS_CRITICAL", DEFAULT_SLA_DAYS["critical"])))
    ap.add_argument("--sla-days-high", type=int,
                     default=int(os.environ.get("VULN_SLA_DAYS_HIGH", DEFAULT_SLA_DAYS["high"])))
    ap.add_argument("--sla-days-medium", type=int,
                     default=int(os.environ.get("VULN_SLA_DAYS_MEDIUM", DEFAULT_SLA_DAYS["medium"])))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="print only when something is overdue or the scan failed")
    ap.add_argument("--alert-webhook", default=os.environ.get("OPS_ALERT_WEBHOOK", ""),
                     help="POST a JSON summary here when something is overdue (default: $OPS_ALERT_WEBHOOK).")
    args = ap.parse_args(argv)

    sla_days = {"critical": args.sla_days_critical, "high": args.sla_days_high, "medium": args.sla_days_medium}

    findings = _run_pip_audit(Path(args.requirements))
    if findings is None:
        msg = ("pip-audit is not installed in this environment — install it to run this scan "
               "('pip install pip-audit'), or rely on the CI pipeline's own pip-audit job for "
               "per-push coverage. No scan performed.")
        if args.json:
            print(json.dumps({"status": "SKIPPED", "detail": msg}))
        else:
            print("SKIPPED: %s" % msg)
        return 0  # not installed is not a failure — same degrade-gracefully posture as core/upload_scan.py

    report = evaluate(findings, sla_days)
    _save_state(report.pop("_state"))

    if args.json:
        print(json.dumps(report, indent=2))
    elif not args.quiet or report["overdue_count"]:
        print("Vulnerability scan: %d finding(s), %d overdue (past SLA)" %
              (report["total_count"], report["overdue_count"]))
        for r in report["findings"]:
            if args.quiet and not r["overdue"]:
                continue
            flag = "OVERDUE" if r["overdue"] else "ok"
            print("  [%s] %s %s (%s) — %.1fd old%s" % (
                flag, r["package"], r["id"], r["severity"], r["age_days"],
                (" / SLA %dd" % r["sla_days"]) if r["sla_days"] else ""))

    if report["overdue_count"] and args.alert_webhook:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from core.url_safety import validate_outbound_url
        import urllib.request
        try:
            safe_url = validate_outbound_url(args.alert_webhook, label="OPS_ALERT_WEBHOOK")
            body = json.dumps({"scan": "vuln_scan", "overdue_count": report["overdue_count"],
                                "findings": [r for r in report["findings"] if r["overdue"]]}).encode()
            req = urllib.request.Request(safe_url, data=body, method="POST",
                                          headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10.0)
        except Exception as e:
            print("alert webhook failed: %s" % e, file=sys.stderr)

    return 1 if report["overdue_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
