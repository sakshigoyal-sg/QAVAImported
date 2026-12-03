"""
Phase 4: integration readiness for the integrations a project's design
documents require (core/design_extraction.consolidated_integrations).

Two results per integration, never merged into one:
- connectivity: an unauthenticated HTTPS reachability check of the documented
  endpoint, only when one is documented, through core/url_safety (private,
  loopback and metadata hosts refused). Reachable proves only that something
  answers at that address.
- transaction: whether a real end-to-end business transaction moved through
  the integration. QAVA cannot run that without the customer's credentials and
  test data, so it stays NOT_EXECUTED until a real result is recorded by a
  person (record_transaction_result), with the evidence they cite.

The readiness questionnaire answers the twelve questions from the product
brief from documented facts and recorded checks only; anything unknown is
reported as unknown, not assumed.

This replaces nothing in core/integration_status.py (the demo module keeps its
own documented synthetic behaviour); readiness here is per project and real.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Optional

from core.config_platform import store
from core.design_extraction import consolidated_integrations
from core.verification_status import BLOCKED, FAIL, NEEDS_MANUAL_VALIDATION, NOT_EXECUTED, PASS


def _probe(url: str, timeout: float = 8.0) -> Dict:
    import httpx

    from core.url_safety import UnsafeURLError, resolve_pinned_target

    # Pinned to the validated IP so a DNS record that changes between this
    # check and the connect below can't retarget the request (DNS rebinding).
    try:
        pinned = resolve_pinned_target(url, label="Integration endpoint")
    except UnsafeURLError as e:
        return {"status": BLOCKED, "executed": False, "note": str(e)}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as c:
            r = c.head(pinned.request_url, headers=pinned.extra_headers, extensions=pinned.extensions)
        return {"status": PASS, "executed": True, "note": f"HTTP {r.status_code} (reachability only)"}
    except Exception as e:
        return {"status": FAIL, "executed": True, "note": f"unreachable: {type(e).__name__}"}


def _subject(it: dict) -> str:
    return f"{it['name']} ({it['source_system']} -> {it['target_system']}, {it['interface']})"


def assess(project_id: int, run_connectivity: bool = False, probe: Callable = _probe) -> List[Dict]:
    integrations = consolidated_integrations(project_id)
    if not run_connectivity:
        return assess_recorded_results(integrations, store.list_checks(project_id))

    out = []
    for it in integrations:
        subject = _subject(it)
        endpoint = it["endpoint"]
        if endpoint == "MISSING" or not endpoint.lower().startswith(("http://", "https://")):
            store.add_check(project_id, None, "integration_connectivity", subject, BLOCKED, executed=False,
                            note="no documented HTTP endpoint to check")
        else:
            r = probe(endpoint)
            store.add_check(project_id, None, "integration_connectivity", subject, r["status"],
                            executed=r["executed"], actual={"endpoint": endpoint}, note=r["note"])
        checks = store.list_checks(project_id)
        out.extend(assess_recorded_results([it], checks))
    return out


def assess_recorded_results(integrations: List[dict], checks: List[dict]) -> List[dict]:
    """Evaluate recorded checks for the same snapshot as the integration definitions."""
    latest = {(check["check_type"], check["subject"]): check for check in checks}
    reports = []
    for integration in integrations:
        subject = _subject(integration)
        reports.append(_assessment(
            integration, subject, latest.get(("integration_connectivity", subject)),
            latest.get(("integration_transaction", subject)),
        ))
    return reports


def _assessment(it: dict, subject: str, conn: Optional[dict], txn: Optional[dict]) -> dict:
    endpoint = it["endpoint"]
    missing = it["missing_fields"]
    readiness = _classify(it, conn, txn)
    return {
        **it,
        "subject": subject,
        "connectivity": _brief(conn),
        "transaction": _brief(txn),
        "readiness": readiness,
        "questions": {
            "identified_in_design": True,
            "architecture_documented": it["interface"] != "MISSING" and it["direction"] != "MISSING",
            "source_system_available": "unknown",
            "target_system_available": "unknown",
            "endpoint_configured": "documented" if endpoint != "MISSING" else "missing",
            "credentials_configured": "unknown (QAVA never stores integration credentials)",
            "mappings_complete": "documented" if it["data_mapping"] != "MISSING" else "missing",
            "triggers_and_schedule": "documented" if it["schedule"] != "MISSING" else "missing",
            "error_handling_defined": "unknown",
            "connectivity_verified": (conn or {}).get("status", NOT_EXECUTED),
            "integration_test_executed": (txn or {}).get("status", NOT_EXECUTED),
        },
        "outstanding": [f"document the {f.replace('_', ' ')}" for f in missing]
                       + ([] if conn and conn["status"] == PASS else ["verify connectivity"])
                       + ([] if txn and txn["status"] == PASS else ["run an end-to-end integration test"]),
    }


def _brief(c: Optional[dict]) -> Dict:
    if not c:
        return {"status": NOT_EXECUTED, "executed": False, "note": ""}
    return {"status": c["status"], "executed": bool(c["executed"]), "note": c["note"], "at": c["created_at"]}


def _classify(it: dict, conn: Optional[dict], txn: Optional[dict]) -> str:
    if it["status"] == "MANUAL_ACTION_REQUIRED":
        return "MANUAL_ACTION_REQUIRED"
    if txn and txn["status"] == PASS and txn["executed"]:
        return "CONFIGURED_AND_VERIFIED"
    if "endpoint" in it["missing_fields"]:
        return "MISSING_ENDPOINT"
    if "data_mapping" in it["missing_fields"]:
        return "MAPPING_INCOMPLETE"
    if it["missing_fields"]:
        return "DESIGN_INFORMATION_MISSING"
    if conn and conn["status"] == FAIL:
        return "EXTERNAL_SYSTEM_UNAVAILABLE"
    if conn and conn["status"] == PASS:
        return "CONFIGURED_NOT_TESTED"
    return "DOCUMENTED"


def record_transaction_result(project_id: int, subject: str, status: str, evidence: str, user_id: int) -> int:
    """A person records the outcome of a real end-to-end integration test.
    Evidence (run id, file name, ticket) is mandatory."""
    if status not in (PASS, FAIL, BLOCKED, NEEDS_MANUAL_VALIDATION):
        raise ValueError("invalid status")
    if len((evidence or "").strip()) < 5:
        raise ValueError("cite the evidence for this result")
    executed = status in (PASS, FAIL)
    return store.add_check(project_id, None, "integration_transaction", subject, status, executed=executed,
                           evidence_ref=evidence.strip()[:500], note=f"recorded by user {user_id}")
