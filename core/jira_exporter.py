"""
Jira Cloud REST API exporter — pushes Oracle Fusion test cases as Jira issues.
Supports Jira Cloud (uses Atlassian Document Format for descriptions).
"""
import logging
from typing import Optional

logger = logging.getLogger(__name__)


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
                "content": [_adf_para(str(item))],
            }
            for item in (items or ["None"])
        ],
    }


def _build_description(tc: dict) -> dict:
    """Build an ADF description for a test case issue."""
    blocks = []

    # Summary
    if tc.get("summary"):
        blocks += [_adf_heading("Summary", 3), _adf_para(tc["summary"])]

    # Metadata
    meta_text = (
        f"Type: {tc.get('test_type', '')}  |  Priority: {tc.get('priority', '')}  |  "
        f"Pillar: {tc.get('pillar', '')}  |  Module: {tc.get('module', '')}  |  "
        f"Sub-Module: {tc.get('sub_module', '')}  |  Created: {tc.get('created_date', '')}"
    )
    blocks += [_adf_heading("Test Details", 3), _adf_para(meta_text)]

    # Preconditions
    preconds = tc.get("preconditions", [])
    if preconds:
        blocks += [_adf_heading("Preconditions", 3), _adf_bullet_list(preconds)]

    # Steps
    steps = tc.get("steps", [])
    if steps:
        step_lines = [
            f"Step {s.get('step_no', i+1)}: {s.get('action', '')} → {s.get('expected_result', '')}"
            for i, s in enumerate(steps)
        ]
        blocks += [_adf_heading("Test Steps", 3), _adf_bullet_list(step_lines)]

    # Expected outcome
    outcome = tc.get("expected_final_outcome", "")
    if outcome:
        blocks += [_adf_heading("Expected Final Outcome", 3), _adf_para(outcome)]

    # Error message
    err_msg = tc.get("expected_error_message", "")
    if err_msg and err_msg.lower() not in ("null", "none", ""):
        blocks += [_adf_heading("Expected Error Message", 3), _adf_para(err_msg)]

    # Oracle notes
    oracle_notes = tc.get("oracle_notes", "")
    if oracle_notes and oracle_notes.lower() not in ("null", "none", ""):
        blocks += [_adf_heading("Oracle Notes", 3), _adf_para(oracle_notes)]

    return _adf_doc(blocks)


def _map_priority(priority: str) -> str:
    mapping = {"P1": "Highest", "P2": "High", "P3": "Medium", "High": "High", "Medium": "Medium", "Low": "Low"}
    return mapping.get(priority, "Medium")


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
    """
    try:
        import httpx
    except ImportError:
        raise ImportError("httpx is required for Jira export. Run: pip install httpx")

    base_url = jira_url.rstrip("/")
    api_base = f"{base_url}/rest/api/3"
    auth = (username, api_token)
    created = []
    errors = []

    async with httpx.AsyncClient(auth=auth, timeout=30.0) as client:
        for tc in test_cases:
            tc_id = tc.get("tc_id", "")
            summary = f"[{tc_id}] {tc.get('tc_name', tc.get('summary', 'Test Case'))}"[:255]
            payload = {
                "fields": {
                    "project": {"key": project_key},
                    "summary": summary,
                    "description": _build_description(tc),
                    "issuetype": {"name": issue_type},
                    "priority": {"name": _map_priority(tc.get("priority", ""))},
                    "labels": [
                        "oracle-fusion",
                        "oracle-ai-assistant",
                        tc.get("test_type", "").lower().replace(" ", "-"),
                    ],
                }
            }
            try:
                resp = await client.post(f"{api_base}/issue", json=payload)
                resp.raise_for_status()
                data = resp.json()
                created.append({
                    "tc_id": tc_id,
                    "jira_key": data["key"],
                    "url": f"{base_url}/browse/{data['key']}",
                })
                logger.info(f"Jira issue created: {data['key']} for {tc_id}")
            except httpx.HTTPStatusError as e:
                errors.append({
                    "tc_id": tc_id,
                    "error": f"HTTP {e.response.status_code}: {e.response.text[:300]}",
                })
                logger.warning(f"Jira issue creation failed for {tc_id}: {e.response.status_code}")
            except Exception as e:
                errors.append({"tc_id": tc_id, "error": str(e)})
                logger.warning(f"Jira issue creation error for {tc_id}: {e}")

    return {
        "created": len(created),
        "failed": len(errors),
        "issues": created,
        "errors": errors,
    }
