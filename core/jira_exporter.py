"""
Jira Cloud REST API exporter — pushes Oracle Fusion test cases as Jira issues.
Supports Jira Cloud (uses Atlassian Document Format for descriptions).

Outbound-request rules (CLAUDE.md "Security Controls"): the base URL goes through
``core.url_safety.validate_outbound_url`` HERE, not only in the route that happens to
call this - any future caller (the plugin registry, an agent) is gated too. Redirects
are never followed. The API token travels only in the Authorization header and is never
logged or returned.
"""
import asyncio
import logging
import re
from typing import Optional

from core.export_helpers import as_list, as_text, clean_text

logger = logging.getLogger(__name__)

MAX_ISSUES_PER_EXPORT = 200          # one request per test case: bound the run time and the load on Jira
_MAX_RETRY_WAIT_SECONDS = 30.0
_PROJECT_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,19}$")


def _adf_doc(blocks: list) -> dict:
    """Wrap content blocks in an Atlassian Document Format document."""
    return {"version": 1, "type": "doc", "content": blocks}


def _adf_heading(text: str, level: int = 3) -> dict:
    return {
        "type": "heading",
        "attrs": {"level": level},
        "content": [{"type": "text", "text": text or " "}],
    }


def _adf_para(text: str) -> dict:
    return {
        "type": "paragraph",
        "content": [{"type": "text", "text": text or " "}],
    }


def _adf_bullet_list(items: list) -> dict:
    return {
        "type": "bulletList",
        "content": [
            {
                "type": "listItem",
                "content": [_adf_para(as_text(item))],
            }
            for item in (items or ["None"])
        ],
    }


def _build_description(tc: dict) -> dict:
    """Build an ADF description for a test case issue."""
    blocks = []

    # Summary
    if tc.get("summary"):
        blocks += [_adf_heading("Summary", 3), _adf_para(as_text(tc["summary"]))]

    # Metadata
    meta_text = (
        f"Type: {as_text(tc.get('test_type'))}  |  Priority: {as_text(tc.get('priority'))}  |  "
        f"Pillar: {as_text(tc.get('pillar'))}  |  Module: {as_text(tc.get('module'))}  |  "
        f"Sub-Module: {as_text(tc.get('sub_module'))}  |  Created: {as_text(tc.get('created_date'))}"
    )
    blocks += [_adf_heading("Test Details", 3), _adf_para(meta_text)]

    # Preconditions (a string is ONE precondition, never a list of characters)
    preconds = as_list(tc.get("preconditions"))
    if preconds:
        blocks += [_adf_heading("Preconditions", 3), _adf_bullet_list(preconds)]

    # Steps (a model sometimes returns plain strings instead of step objects)
    steps = as_list(tc.get("steps"))
    if steps:
        step_lines = []
        for i, s in enumerate(steps):
            if isinstance(s, dict):
                step_lines.append(f"Step {s.get('step_no', i + 1)}: {as_text(s.get('action'))} → "
                                  f"{as_text(s.get('expected_result'))}")
            else:
                step_lines.append(f"Step {i + 1}: {as_text(s)}")
        blocks += [_adf_heading("Test Steps", 3), _adf_bullet_list(step_lines)]

    # Expected outcome
    outcome = as_text(tc.get("expected_final_outcome"))
    if outcome:
        blocks += [_adf_heading("Expected Final Outcome", 3), _adf_para(outcome)]

    # Error message
    err_msg = as_text(tc.get("expected_error_message"))
    if err_msg and err_msg.lower() not in ("null", "none", ""):
        blocks += [_adf_heading("Expected Error Message", 3), _adf_para(err_msg)]

    # Oracle notes
    oracle_notes = as_text(tc.get("oracle_notes"))
    if oracle_notes and oracle_notes.lower() not in ("null", "none", ""):
        blocks += [_adf_heading("Oracle Notes", 3), _adf_para(oracle_notes)]

    return _adf_doc(blocks)


def _map_priority(priority: str) -> str:
    mapping = {"P1": "Highest", "P2": "High", "P3": "Medium", "High": "High", "Medium": "Medium", "Low": "Low"}
    return mapping.get(priority, "Medium")


def _summary(tc: dict) -> str:
    """A single-line summary: Jira rejects a summary containing a line break (HTTP 400)."""
    tc_id = clean_text(tc.get("tc_id", ""))
    title = as_text(tc.get("tc_name", tc.get("summary", "Test Case"))) or "Test Case"
    text = re.sub(r"\s+", " ", f"[{tc_id}] {title}").strip()
    return text[:255]


def _labels(tc: dict) -> list:
    """Jira labels cannot be empty or contain spaces; an empty test_type used to add "" and fail the issue."""
    raw = ["oracle-fusion", "oracle-ai-assistant", as_text(tc.get("test_type")).lower().replace(" ", "-")]
    labels = []
    for label in raw:
        label = re.sub(r"[^A-Za-z0-9_.\-]", "", label)[:255]
        if label and label not in labels:
            labels.append(label)
    return labels


def _friendly_http_error(status: int, body: str, project_key: str) -> str:
    if status == 401:
        return "Jira rejected the credentials (HTTP 401). Check the username and API token."
    if status == 403:
        return f"The Jira account is not permitted to create issues in project {project_key} (HTTP 403)."
    if status == 404:
        return "Jira did not find the site or project (HTTP 404). Check the Jira URL and the project key."
    return f"HTTP {status}: {body[:300]}"


def _retry_after(response) -> float:
    try:
        return min(_MAX_RETRY_WAIT_SECONDS, max(1.0, float(response.headers.get("Retry-After", "5"))))
    except (TypeError, ValueError):
        return 5.0


async def export_to_jira(
    test_cases: list,
    jira_url: str,
    username: str,
    api_token: str,
    project_key: str,
    issue_type: str = "Task",
) -> dict:
    """
    Create one Jira issue per test case (Jira Cloud REST API v3).
    Returns: {"created": int, "failed": int, "issues": [...], "errors": [...]}
    Raises core.url_safety.UnsafeURLError when ``jira_url`` is not a public http(s) URL.
    """
    try:
        import httpx
    except ImportError as _err:
        raise ImportError("httpx is required for Jira export. Run: pip install httpx") from _err
    from core.url_safety import resolve_pinned_target

    # DNS resolution blocks, so it runs off the event loop. Pinned to the
    # validated IP (all requests below reuse the same pin) so a DNS record
    # that changes mid-export can't retarget later issue-creation calls.
    pinned = await asyncio.to_thread(resolve_pinned_target, jira_url, label="Jira URL")

    project_key = (project_key or "").strip().upper()
    if not _PROJECT_KEY_RE.match(project_key):
        return {"created": 0, "failed": len(test_cases or []), "issues": [],
                "errors": [{"tc_id": "", "error": "The Jira project key looks invalid (letters, digits and underscores, "
                                                  "starting with a letter, e.g. QA)."}]}
    test_cases = [tc for tc in (test_cases or []) if isinstance(tc, dict)]
    skipped = max(0, len(test_cases) - MAX_ISSUES_PER_EXPORT)
    test_cases = test_cases[:MAX_ISSUES_PER_EXPORT]

    base_url = jira_url.strip().rstrip("/")  # display links only, e.g. "created" issue URLs
    api_base = f"{pinned.request_url.rstrip('/')}/rest/api/3"
    auth = (username, api_token)
    created = []
    errors = []

    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(auth=auth, timeout=timeout, follow_redirects=False,
                                  headers=pinned.extra_headers) as client:
        for tc in test_cases:
            tc_id = clean_text(tc.get("tc_id", ""))
            payload = {
                "fields": {
                    "project": {"key": project_key},
                    "summary": _summary(tc),
                    "description": _build_description(tc),
                    "issuetype": {"name": (issue_type or "Task").strip()[:60]},
                    "priority": {"name": _map_priority(as_text(tc.get("priority")))},
                    "labels": _labels(tc),
                }
            }
            try:
                resp = await _post_issue(client, f"{api_base}/issue", payload, extensions=pinned.extensions)
                if 300 <= resp.status_code < 400:
                    errors.append({"tc_id": tc_id, "error": f"Jira redirected the request (HTTP {resp.status_code}). "
                                                            "Use the exact https base URL of your Jira site."})
                    continue
                resp.raise_for_status()
                data = resp.json()
                created.append({
                    "tc_id": tc_id,
                    "jira_key": data["key"],
                    "url": f"{base_url}/browse/{data['key']}",
                })
                logger.info("Jira issue created: %s for %s", data['key'], tc_id)
            except httpx.HTTPStatusError as e:
                errors.append({"tc_id": tc_id, "error": _friendly_http_error(e.response.status_code, e.response.text, project_key)})
                logger.warning("Jira issue creation failed for %s: %s", tc_id, e.response.status_code)
            except Exception as e:
                # The exception text can carry the request URL; report the kind of failure only.
                errors.append({"tc_id": tc_id, "error": f"Request to Jira failed ({type(e).__name__})."})
                logger.warning("Jira issue creation error for %s: %s", tc_id, type(e).__name__)

    if skipped:
        errors.append({"tc_id": "", "error": f"Only the first {MAX_ISSUES_PER_EXPORT} test cases were exported; "
                                             f"{skipped} were not sent. Export the remainder in a second run."})
    return {
        "created": len(created),
        "failed": len(errors),
        "issues": created,
        "errors": errors,
    }


async def _post_issue(client, url: str, payload: dict, attempts: int = 3, extensions: Optional[dict] = None):
    """POST one issue. A 429/503 waits for Jira's Retry-After (bounded) and tries again; a 400 that
    complains about the priority (Jira projects can use their own priority scheme) is retried
    once without it. Anything else is returned to the caller unchanged."""
    resp = None
    dropped_priority = False
    for attempt in range(attempts):
        resp = await client.post(url, json=payload, extensions=extensions or {})
        if resp.status_code in (429, 503) and attempt < attempts - 1:
            await asyncio.sleep(_retry_after(resp))
            continue
        if resp.status_code == 400 and not dropped_priority and "priority" in resp.text.lower():
            payload["fields"].pop("priority", None)
            dropped_priority = True
            continue
        return resp
    return resp
