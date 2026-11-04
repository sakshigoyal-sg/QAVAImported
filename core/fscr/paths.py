"""
Filesystem layout for the vendored FSCR checkout, its interpreter, the
per-project FSCR workspaces and the per-environment token homes.

- vendor/fscr/                          FSCR at PINNED_COMMIT (scripts/setup_fscr.py)
- .fscr-venv/                           FSCR's own Python 3.10+ venv
- vendor/fscr/project/qava_<project>/   FSCR's durable project workspace. FSCR's
                                        AGENTS.md requires workspaces under its
                                        own project/ folder, which its
                                        project/.gitignore already excludes.
- data/fscr_tokens/<env_id>/            HOME for every FSCR subprocess of that
                                        environment. FSCR's auth caches tokens at
                                        Path.home()/.fusionaim, so a per-environment
                                        HOME keeps tokens from mixing across
                                        environments and outside both repos.

Every path can be overridden through an environment variable so tests run
against a temp directory.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

# Pinned FSCR commit: "FSCR 26D Release", 2026-10-20. Bumping it requires
# scripts/check_fscr_upgrade.py and a re-review of core/fscr/script_classes.json;
# every execution approval binds this value, so a bump invalidates them.
PINNED_COMMIT = "2801695703b909891753790b60a694d2b270724e"

_PROJECT_KEY = re.compile(r"^qava_\d+$")


def fscr_root() -> Path:
    return Path(os.environ.get("FSCR_ROOT", ROOT / "vendor" / "fscr")).resolve()


def fscr_python() -> Path:
    return Path(os.environ.get("FSCR_PYTHON", ROOT / ".fscr-venv" / "bin" / "python3"))


def token_root() -> Path:
    return Path(os.environ.get("FSCR_TOKEN_ROOT", ROOT / "data" / "fscr_tokens")).resolve()


def workspace_key(project_id: int) -> str:
    return f"qava_{int(project_id)}"


def workspace_dir(project_id: int) -> Path:
    return fscr_root() / "project" / workspace_key(project_id)


def token_home(environment_id: int) -> Path:
    """HOME for one environment's FSCR subprocesses. Created 0700."""
    home = token_root() / str(int(environment_id))
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(home, 0o700)
    return home


def properties_path(environment_id: int) -> Path:
    """FSCR's fusionEnv.properties for one environment. It holds only the pod
    URL, the public OAuth client id, the redirect URL and scopes: no secret
    exists for a PKCE public client. Kept beside the token home, outside the
    FSCR workspace."""
    return token_home(environment_id) / "fusionEnv.properties"


def is_valid_workspace_key(key: str) -> bool:
    return bool(_PROJECT_KEY.match(key or ""))
