"""
Defect records created from the Integration Status Dashboard's failing rows
(core/integration_status.py). Local, persisted JSON — not a live Jira/Zephyr
push (that's core/jira_exporter.py's job, and needs real credentials the
user supplies via the Jira export modal). This gives the dashboard's
"Create Defect" button a real, durable effect: once created, the defect
record persists and the same integration shows it as already filed on
every later page load, rather than the button silently doing nothing.
"""
import json
import time
import uuid
from pathlib import Path
from typing import Optional

_ROOT = Path(__file__).resolve().parent.parent
_DEFECTS_PATH = _ROOT / "data" / "integration_defects.json"


def _load() -> dict:
    if not _DEFECTS_PATH.exists():
        return {}
    try:
        return json.loads(_DEFECTS_PATH.read_text())
    except Exception:
        return {}


def _save(data: dict) -> None:
    _DEFECTS_PATH.write_text(json.dumps(data, indent=2))


def get_defect(integration_id: str) -> Optional[dict]:
    return _load().get(integration_id)


def create_defect(integration_id: str, name: str, reason: str, created_by: str = "") -> dict:
    """Idempotent: calling this again for an integration that already has a
    defect returns the existing record rather than creating a duplicate."""
    data = _load()
    existing = data.get(integration_id)
    if existing:
        return existing
    record = {
        "defect_id": f"DEF-{uuid.uuid4().hex[:8].upper()}",
        "integration_id": integration_id,
        "integration_name": name,
        "reason": reason,
        "created_by": created_by,
        "created_at": time.time(),
        "status": "OPEN",
    }
    data[integration_id] = record
    _save(data)
    return record
