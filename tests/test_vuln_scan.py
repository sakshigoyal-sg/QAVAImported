"""G3-5: recurring vulnerability scan + remediation SLA tracker."""
import json
import time

import scripts.run_vuln_scan as vuln_scan


def test_a_new_finding_is_not_overdue_on_first_sight(monkeypatch):
    monkeypatch.setattr(vuln_scan, "_load_state", lambda: {})
    findings = [{"package": "foo", "version": "1.0", "id": "CVE-2026-1", "severity": "critical",
                 "fix_versions": ["1.1"]}]
    report = vuln_scan.evaluate(findings, {"critical": 7, "high": 30, "medium": 90})
    assert report["total_count"] == 1
    assert report["overdue_count"] == 0
    assert report["findings"][0]["overdue"] is False


def test_a_finding_older_than_its_severity_sla_is_overdue(monkeypatch):
    findings = [{"package": "foo", "version": "1.0", "id": "CVE-2026-1", "severity": "critical",
                 "fix_versions": []}]
    state = {"foo::CVE-2026-1": {"first_seen": time.time() - 8 * 86400}}  # 8 days ago, SLA is 7
    monkeypatch.setattr(vuln_scan, "_load_state", lambda: state)
    report = vuln_scan.evaluate(findings, {"critical": 7, "high": 30, "medium": 90})
    assert report["overdue_count"] == 1
    assert report["findings"][0]["overdue"] is True


def test_an_unscored_or_low_severity_finding_never_forces_overdue_without_an_sla_entry(monkeypatch):
    monkeypatch.setattr(vuln_scan, "_load_state", lambda: {})
    findings = [{"package": "foo", "version": "1.0", "id": "CVE-2026-2", "severity": "low",
                 "fix_versions": []}]
    report = vuln_scan.evaluate(findings, {"critical": 7, "high": 30, "medium": 90})
    assert report["findings"][0]["sla_days"] is None
    assert report["findings"][0]["overdue"] is False


def test_a_fixed_finding_drops_out_of_persisted_state():
    import scripts.run_vuln_scan as mod
    state = {"foo::CVE-OLD": {"first_seen": time.time() - 100, "last_seen": time.time() - 100,
                               "package": "foo", "version": "1.0", "id": "CVE-OLD", "severity": "high"}}
    orig_load = mod._load_state
    mod._load_state = lambda: state
    try:
        report = mod.evaluate([], {"critical": 7, "high": 30, "medium": 90})
    finally:
        mod._load_state = orig_load
    assert report["total_count"] == 0
    assert report["_state"] == {}


def test_main_reports_skipped_not_failed_when_pip_audit_is_unavailable(monkeypatch, capsys):
    monkeypatch.setattr(vuln_scan, "_run_pip_audit", lambda req: None)
    rc = vuln_scan.main(["--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "SKIPPED"


def test_main_exits_1_when_a_finding_is_overdue(monkeypatch, tmp_path, capsys):
    state_file = tmp_path / "vuln_scan_state.json"
    monkeypatch.setattr(vuln_scan, "STATE_FILE", state_file)
    old_finding = [{"package": "bar", "version": "2.0", "id": "CVE-2026-3", "severity": "critical",
                    "fix_versions": ["2.1"]}]
    monkeypatch.setattr(vuln_scan, "_run_pip_audit", lambda req: old_finding)
    # Seed state with an already-overdue first_seen before the real run.
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps({"bar::CVE-2026-3": {"first_seen": time.time() - 30 * 86400}}))
    rc = vuln_scan.main(["--json", "--sla-days-critical", "7"])
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["overdue_count"] == 1
