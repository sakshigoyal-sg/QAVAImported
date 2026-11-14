"""Single source of truth for the application version (OPS-027).

The repository-root ``VERSION`` file is read once at import. Everything that
reports a version (FastAPI metadata / OpenAPI, the schema-migration ledger,
the ops tooling) imports ``APP_VERSION`` from here instead of carrying its own
literal. ``/health`` deliberately reports no version (VAPT-017).
"""
from pathlib import Path

VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"
_FALLBACK = "0.0.0"


def read_version(path: Path = VERSION_FILE) -> str:
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return _FALLBACK
    return text.splitlines()[0].strip() if text else _FALLBACK


APP_VERSION = read_version()
