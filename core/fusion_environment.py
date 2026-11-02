"""
Fusion environment intelligence (Phase 1.1/1.3): admin-registered connections,
FSCR enrollment and PKCE login, preflight through a router session, and
read-only configuration snapshots.

Pilot connection model (ADR-D, stated as such everywhere it shows):
- The FSCR OAuth client is a PKCE public client: no secret exists to store.
- Login runs FSCR's own auth scripts on the server host and opens a browser
  there. That suits this locally run deployment, not a hosted multi-customer
  one (redirect-based OAuth, encrypted tenant-scoped token storage and IdP
  revocation are production gates, docs/architecture/config-execution.md).
- Tokens stay in FSCR's cache under a per-environment HOME
  (core/fscr/paths.py::token_home), never in a QAVA table, log or prompt.
  QAVA reads only whether a token file exists, never its contents.

Enrollment and login are the one place QAVA calls FSCR scripts outside a
router session: FSCR's AGENTS.md sends login and enrollment to its auth skill,
not the implementation router, and neither changes Fusion configuration.
Everything that touches Fusion data goes through core/fscr/session.py.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, Optional
from urllib.parse import urlparse

from core.config_platform import store
from core.fscr import paths, session as fscr_session

TIERS = ("DEV", "TEST", "PROD")
WRITE_TIERS = ("DEV", "TEST")
MIN_RELEASE = "26D"
MIN_MAINTENANCE_PACK = "2026-10-16"
DEPARTMENT_TASK = "PER_MANAGE_DEPARTMENT"

_AUTH = "core/auth/fusion-oauth-authentication/scripts"
_LOGIN_PROCS: Dict[int, subprocess.Popen] = {}
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_SCOPE_KEYS = ("scope", "ai_scope", "boss_scope", "fusion_common_scope")


class ConnectionError_(ValueError):
    pass


def validate_https_url(url: str, field: str) -> str:
    u = urlparse((url or "").strip())
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise ConnectionError_(f"{field} must be a plain https:// URL")
    return f"https://{u.netloc}{u.path.rstrip('/')}"


def validate_registration(tier: str, environment_name: str, pod_url: str, oauth_client_id: str,
                          scopes: Dict[str, str]) -> dict:
    if tier not in TIERS:
        raise ConnectionError_("tier must be DEV, TEST or PROD")
    if not _NAME.match(environment_name or ""):
        raise ConnectionError_("environment name: letters, digits, dot, dash, underscore; max 64")
    if not re.match(r"^[A-Za-z0-9_.:-]{8,200}$", oauth_client_id or ""):
        raise ConnectionError_("OAuth client id looks invalid")
    clean = {k: str(v).strip() for k, v in (scopes or {}).items() if k in _SCOPE_KEYS and str(v).strip()}
    for v in clean.values():
        if any(c in v for c in "\n\r="):
            raise ConnectionError_("scopes cannot contain line breaks or '='")
    return {"pod_url": validate_https_url(pod_url, "Fusion URL"), "scopes": clean}


def write_properties(conn: dict) -> Path:
    """FSCR's fusionEnv.properties for one environment. Non-secret by
    construction: pod URL, public client id, redirect URL, scopes."""
    scopes = json.loads(conn.get("scopes_json") or "{}")
    lines = [
        f"environment={conn['environment_name']}",
        f"restBaseUrl={conn['pod_url']}",
        f"clientId={conn['oauth_client_id']}",
        f"redirectUrl={conn.get('redirect_url') or 'http://127.0.0.1:8765/oauth/callback'}",
    ] + [f"{k}={scopes.get(k, '')}" for k in _SCOPE_KEYS] + ["enableProxy=false"]
    path = paths.properties_path(conn["environment_profile_id"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def fingerprint(conn: dict, release: str, maintenance_pack: str) -> str:
    raw = "|".join([conn["pod_url"], conn.get("iam_domain_url") or "", conn["oauth_client_id"],
                    release or "", maintenance_pack or ""])
    return hashlib.sha256(raw.encode()).hexdigest()


def _subprocess_env(environment_id: int) -> dict:
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(paths.token_home(environment_id)),
            "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}


def fscr_ready() -> Optional[str]:
    """None when the vendored FSCR and its interpreter are usable, else why not."""
    if not (paths.fscr_root() / "AGENTS.md").is_file():
        return "FSCR is not installed: run scripts/setup_fscr.py"
    if not paths.fscr_python().exists():
        return "FSCR's Python 3.10+ venv is missing: run scripts/setup_fscr.py"
    return None


def enroll_trust(conn: dict, replace: bool = False) -> dict:
    """FSCR's documented enrollment command (unauthenticated GETs on the pod
    root to discover the identity issuer). Writes ~/.fusionaim/oauth-trust.json
    inside this environment's HOME."""
    problem = fscr_ready()
    if problem:
        return {"ok": False, "error": problem}
    argv = [str(paths.fscr_python()), str(paths.fscr_root() / _AUTH / "fusion_auth_setup.py"), "trust",
            "--fusion-url", conn["pod_url"], "--environment", conn["environment_name"],
            "--client-id", conn["oauth_client_id"]] + (["--replace"] if replace else [])
    cp = subprocess.run(argv, cwd=str(paths.fscr_root()), env=_subprocess_env(conn["environment_profile_id"]),
                        capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
    from core.fscr.session_tools import redact
    text = redact((cp.stdout or "") + (cp.stderr or "")).strip().splitlines()
    return {"ok": cp.returncode == 0, "exit_code": cp.returncode, "output": "\n".join(text[-3:])[-800:]}


def start_login(conn: dict) -> dict:
    """Start FSCR's PKCE login on the server host. It opens a browser there and
    waits for the loopback callback; the admin completes sign-in in that
    browser. Non-blocking: poll login_status()."""
    problem = fscr_ready()
    if problem:
        return {"ok": False, "error": problem}
    env_id = conn["environment_profile_id"]
    running = _LOGIN_PROCS.get(env_id)
    if running and running.poll() is None:
        return {"ok": True, "state": "LOGIN_IN_PROGRESS"}
    props = write_properties(conn)
    argv = [str(paths.fscr_python()), str(paths.fscr_root() / _AUTH / "fusion_login.py"),
            "--properties", str(props), "--open-browser", "--callback-timeout", "300"]
    _LOGIN_PROCS[env_id] = subprocess.Popen(argv, cwd=str(paths.fscr_root()), env=_subprocess_env(env_id),
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                            stdin=subprocess.DEVNULL)
    return {"ok": True, "state": "LOGIN_IN_PROGRESS",
            "note": "Complete sign-in in the browser opened on the QAVA server host (pilot model)."}


def token_cached(environment_id: int) -> bool:
    cache = paths.token_home(environment_id) / ".fusionaim"
    return cache.is_dir() and any(p.name.endswith("_token.json") for p in cache.iterdir())


def login_status(conn: dict) -> str:
    proc = _LOGIN_PROCS.get(conn["environment_profile_id"])
    if proc and proc.poll() is None:
        return "LOGIN_IN_PROGRESS"
    return "CONNECTED" if token_cached(conn["environment_profile_id"]) else "NOT_CONNECTED"


def disconnect(conn: dict) -> None:
    """Delete this environment's FSCR token cache (local revocation). IdP-side
    revocation is a production gate, not done here."""
    proc = _LOGIN_PROCS.pop(conn["environment_profile_id"], None)
    if proc and proc.poll() is None:
        proc.terminate()
    cache = paths.token_home(conn["environment_profile_id"]) / ".fusionaim"
    if cache.exists():
        shutil.rmtree(cache)


# ── preflight and snapshots (router sessions) ──────────────────────────────────

def _release_ok(release: str, mp: str) -> bool:
    m = re.match(r"^(\d{2})([A-D])$", (release or "").strip().upper())
    if not m:
        return False
    if (int(m.group(1)), m.group(2)) < (26, "D"):
        return False
    if (int(m.group(1)), m.group(2)) > (26, "D"):
        return True
    return bool(re.match(r"^\d{4}-\d{2}-\d{2}$", mp or "")) and mp >= MIN_MAINTENANCE_PACK


def run_preflight(project_id: int, conn: dict, user_id: int, **session_kw) -> dict:
    """Environment identity and readiness through FSCR's own diagnostics,
    entered through the router. The release gate is QAVA's, applied to what
    the session reports from FSCR's outputs."""
    if not token_cached(conn["environment_profile_id"]):
        out = {"ok": False, "reason": "not connected: complete the FSCR login first"}
        store.update_connection(project_id, conn["environment_profile_id"], instance_fingerprint="",
                                last_preflight={"ok": False, "checks": {"connected": False}, "summary": out["reason"]})
        return out
    write_properties(conn)
    objective = {
        "purpose": "preflight",
        "request": ("Run FSCR's environment diagnostics for this environment before any implementation work: "
                    "environment health, instance capability detection, and a role access check for HCM "
                    "Manage Departments (task PER_MANAGE_DEPARTMENT). Report the Fusion release and the "
                    "maintenance pack date exactly as FSCR outputs show them."),
        "result_schema": {"fusion_release": "e.g. 26D", "maintenance_pack": "YYYY-MM-DD",
                          "health": "PASS|FAIL", "role_access_department_setup": "PASS|FAIL",
                          "evidence": "short quotes from script output"},
    }
    out = fscr_session.run_session(project_id, conn["environment_profile_id"], "preflight", objective, user_id,
                                   write_allowed=False, **session_kw)
    r = out.get("result") or {}
    release, mp = str(r.get("fusion_release") or ""), str(r.get("maintenance_pack") or "")
    checks = {
        "session_completed": out["status"] == "COMPLETED",
        "release_supported": _release_ok(release, mp),
        "health": str(r.get("health", "")).upper() == "PASS",
        "role_access_department_setup": str(r.get("role_access_department_setup", "")).upper() == "PASS",
    }
    ok = all(checks.values())
    fp = fingerprint(conn, release, mp) if ok else ""
    store.update_connection(project_id, conn["environment_profile_id"], fusion_release=release,
                            maintenance_pack=mp, instance_fingerprint=fp,
                            last_preflight={"ok": ok, "checks": checks, "session_id": out["session_id"],
                                            "status": out["status"], "summary": out["summary"]})
    return {"ok": ok, "checks": checks, "fusion_release": release, "maintenance_pack": mp,
            "instance_fingerprint": fp, "session_id": out["session_id"], "session_status": out["status"],
            "summary": out["summary"]}


def snapshot_departments(project_id: int, conn: dict, user_id: int, name: Optional[str] = None,
                         change_request_id: Optional[int] = None, **session_kw) -> dict:
    """Read current Departments (optionally one exact name) through the router
    and store the rows as a snapshot. Rows are exactly what the session
    reports from FSCR's read; an empty list is a real 'none found'."""
    if not conn.get("instance_fingerprint"):
        return {"ok": False, "reason": "environment has not passed preflight"}
    write_properties(conn)
    objective = {
        "purpose": "read_configuration",
        "request": ("Read the current Oracle Fusion Departments for review, read only, through the "
                    "Manage Departments workflow (PER_MANAGE_DEPARTMENT)."
                    + (f" Look up the department by exact current name: {name!r}." if name else "")
                    + " Do not create, export or change anything."),
        "result_schema": {"rows": "list of department records exactly as read (name, effective dates, "
                                  "set code, location, status where returned)", "complete": "true|false"},
    }
    out = fscr_session.run_session(project_id, conn["environment_profile_id"], "read_configuration", objective,
                                   user_id, write_allowed=False, change_request_id=change_request_id, **session_kw)
    if out["status"] != "COMPLETED":
        return {"ok": False, "reason": out["summary"], "session_id": out["session_id"], "status": out["status"]}
    rows = (out.get("result") or {}).get("rows")
    if not isinstance(rows, list):
        return {"ok": False, "reason": "session did not return rows", "session_id": out["session_id"]}
    from core.fscr.paths import PINNED_COMMIT
    sha = hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()
    sid = store.create_snapshot(project_id, conn["environment_profile_id"], conn["instance_fingerprint"],
                                DEPARTMENT_TASK, rows, sha, PINNED_COMMIT, out["session_id"])
    return {"ok": True, "snapshot_id": sid, "sha256": sha, "rows": rows, "session_id": out["session_id"]}
