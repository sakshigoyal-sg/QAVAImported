"""
Defect records created from the Integration Status Dashboard's failing rows
(core/integration_status.py). Local, persisted JSON — not a live Jira/Zephyr
push (that's core/jira_exporter.py's job, and needs real credentials the
user supplies via the Jira export modal). This gives the dashboard's
"Create Defect" button a real, durable effect: once created, the defect
record persists and the same integration shows it as already filed on
every later page load, rather than the button silently doing nothing.

Defects are PROJECT-scoped. The dashboard's integration ids are the same for every
project (it is a platform-wide catalogue), so a store keyed by integration id alone
showed project A's defect - including the reporter's e-mail address - on project B's
dashboard. New records are keyed ``"<project_id>:<integration_id>"``. A record written
before that change (no ``project_id``) is kept and still shown, as before.
"""
import json
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

_ROOT = Path(__file__).resolve().parent.parent
_DEFECTS_PATH = _ROOT / "data" / "integration_defects.json"
_lock = threading.Lock()


def _load() -> dict:
    if not _DEFECTS_PATH.exists():
        return {}
    try:
        data = json.loads(_DEFECTS_PATH.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(data: dict) -> None:
    # Write-then-rename so a crash mid-write cannot leave a truncated file (which _load
    # would read as "no defects" and the next save would then overwrite).
    _DEFECTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(_DEFECTS_PATH.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, _DEFECTS_PATH)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _key(integration_id: str, project_id: Optional[str]) -> str:
    return f"{project_id}:{integration_id}" if project_id not in (None, "") else integration_id


def get_defect(integration_id: str, project_id: Optional[str] = None) -> Optional[dict]:
    data = _load()
    if project_id not in (None, ""):
        scoped = data.get(_key(integration_id, project_id))
        if scoped:
            return scoped
        legacy = data.get(integration_id)          # pre-scoping record: shown to every project, as before
        return legacy if legacy and not legacy.get("project_id") else None
    return data.get(integration_id)


def create_defect(integration_id: str, name: str, reason: str, created_by: str = "",
                  project_id: Optional[str] = None) -> dict:
    """Idempotent: calling this again for an integration that already has a
    defect (in this project) returns the existing record rather than creating a duplicate."""
    with _lock:
        existing = get_defect(integration_id, project_id)
        if existing:
            return existing
        data = _load()
        record = {
            "defect_id": f"DEF-{uuid.uuid4().hex[:8].upper()}",
            "integration_id": integration_id,
            "integration_name": name,
            "reason": reason,
            "created_by": created_by,
            "created_at": time.time(),
            "status": "OPEN",
        }
        if project_id not in (None, ""):
            record["project_id"] = str(project_id)
        data[_key(integration_id, project_id)] = record
        _save(data)
        return record
