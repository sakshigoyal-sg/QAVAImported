"""Release Explorer: read access to the per-release change dataset.

The data is built offline by scripts/export_26d_explorer_data.py and
scripts/build_26d_feature_details.py from Oracle's readiness notes and our change
register, and lives under data/release_explorer/<release>/:

    changes.json        compact list rows (one per Oracle feature id)
    detail-<shard>.json full Oracle write-up, matched tests and analysis per change
    images/<id>/<n>.webp Oracle's own screenshots

Nothing here calls a model or the network. Every public function validates its
identifiers before they touch the filesystem, because they arrive from URLs.
"""
import json
import os
import re
from functools import lru_cache
from typing import Any, Dict, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_ROOT = os.path.join(ROOT, "data", "release_explorer")

_RELEASE_RX = re.compile(r"^\d{2}[A-D]$")
_CHANGE_RX = re.compile(r"^\d{2}[A-D]-F\d{3,8}$")
_IMAGE_RX = re.compile(r"^\d{1,3}\.webp$")
_SHARDS = ("erp", "scm", "hcm", "ind", "ext")


def _release_dir(release: str) -> Optional[str]:
    if not _RELEASE_RX.match(release or ""):
        return None
    path = os.path.join(DATA_ROOT, release.upper())
    return path if os.path.isdir(path) else None


def list_releases() -> list:
    if not os.path.isdir(DATA_ROOT):
        return []
    return sorted((d for d in os.listdir(DATA_ROOT) if _RELEASE_RX.match(d)), reverse=True)


# One release = changes.json + 5 detail shards (+ the id index below), so the old
# maxsize=4 could never hold a release's working set: browsing change pages across
# shards evicted and re-parsed a 1-1.5 MB shard on nearly every request.
@lru_cache(maxsize=16)
def _load_json(path: str, mtime: float) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _json(path: str) -> Any:
    return _load_json(path, os.path.getmtime(path))


@lru_cache(maxsize=4)
def _rows_by_id(path: str, mtime: float) -> Dict[str, Dict[str, Any]]:
    """{change id: list row} for one changes.json, built once per file version —
    get_change() used to scan all ~730 rows linearly on every request."""
    listing = _load_json(path, mtime)
    return {r["id"]: r for r in (listing or {}).get("rows", []) if isinstance(r, dict) and "id" in r}


def get_changes(release: str) -> Optional[Dict[str, Any]]:
    """The list payload the explorer filters in the browser, or None for an unknown release."""
    d = _release_dir(release)
    if not d or not os.path.isfile(os.path.join(d, "changes.json")):
        return None
    return _json(os.path.join(d, "changes.json"))


def get_change(release: str, change_id: str) -> Optional[Dict[str, Any]]:
    """One change: its list row merged with the heavy detail record, or None."""
    d = _release_dir(release)
    if not d or not _CHANGE_RX.match(change_id or ""):
        return None
    changes_path = os.path.join(d, "changes.json")
    if not os.path.isfile(changes_path):
        return None
    row = _rows_by_id(changes_path, os.path.getmtime(changes_path)).get(change_id)
    if not row or row.get("sh") not in _SHARDS:
        return None
    shard_path = os.path.join(d, f"detail-{row['sh']}.json")
    if not os.path.isfile(shard_path):
        return None
    detail = _json(shard_path).get(change_id)
    if detail is None:
        return None
    return {"row": row, "detail": detail}


def image_path(release: str, change_id: str, name: str) -> Optional[str]:
    """Absolute path of one screenshot, or None. Both parts are pattern-checked, so a
    request cannot walk out of the images directory."""
    d = _release_dir(release)
    if not d or not _CHANGE_RX.match(change_id or "") or not _IMAGE_RX.match(name or ""):
        return None
    p = os.path.join(d, "images", change_id, name)
    return p if os.path.isfile(p) else None
