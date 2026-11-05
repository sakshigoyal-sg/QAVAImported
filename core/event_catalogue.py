"""Public, read-only access to the event-booth 26D catalogue.

Separate from core/release_explorer.py on purpose: the public/internal field
boundary for the Oracle AI World booth page is enforced by which file exists
on disk (data/event_catalogue/, built by
scripts/export_26d_event_catalogue.py), not by a runtime filter here that
could regress. This module only reads two known files; it has no concept of
a user or session, so the no-login decision for the event page lives purely
in app.py's route wiring.
"""
import gzip
import hashlib
import json
import os
from functools import lru_cache
from typing import Any, Dict, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data", "event_catalogue", "26D")
CATALOGUE_PATH = os.path.join(DATA_DIR, "catalogue.json")
RELEVANCE_PATH = os.path.join(DATA_DIR, "industry_relevance_map.json")


@lru_cache(maxsize=4)
def _load_json(path: str, mtime: float) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _json(path: str) -> Optional[Any]:
    if not os.path.isfile(path):
        return None
    return _load_json(path, os.path.getmtime(path))


def get_catalogue() -> Optional[dict]:
    """The public 26D catalogue payload, or None if it hasn't been built yet."""
    return _json(CATALOGUE_PATH)


def get_industry_relevance() -> Optional[dict]:
    """The InfoBeans-authored industry relevance map, or None if missing."""
    return _json(RELEVANCE_PATH)


# ── HTTP delivery ────────────────────────────────────────────────────────────
# The catalogue is ~850 KB of JSON that every booth visitor's phone downloads on
# conference Wi-Fi. The app has no response compression, so these two public
# files are served pre-compressed (once per file change) with a validator and a
# short cache lifetime: a reload or a second visitor on the same device costs a
# 304, and a first visit costs roughly a seventh of the bytes.
_PATHS = {"catalogue": CATALOGUE_PATH, "relevance": RELEVANCE_PATH}
_CACHE_CONTROL = "public, max-age=300"


@lru_cache(maxsize=8)
def _variants(path: str, mtime: float) -> Tuple[bytes, bytes, str]:
    with open(path, "rb") as f:
        raw = f.read()
    json.loads(raw)  # fail loudly on a truncated or hand-broken file instead of serving it
    etag = 'W/"%s"' % hashlib.sha1(raw).hexdigest()[:20]
    return raw, gzip.compress(raw, 6, mtime=0), etag


def _strip_weak(tag: str) -> str:
    tag = tag.strip()
    return tag[2:] if tag.startswith("W/") else tag


def _etag_matches(if_none_match: str, etag: str) -> bool:
    wanted = _strip_weak(etag)
    for part in (if_none_match or "").split(","):
        if part.strip() == "*" or _strip_weak(part) == wanted:
            return True
    return False


def http_parts(which: str, accept_encoding: str = "", if_none_match: str = "") -> Optional[Tuple[int, bytes, Dict[str, str]]]:
    """(status, body, headers) for one public booth file, or None if it has not been built.

    `which` is "catalogue" or "relevance". The body is the file's own JSON bytes,
    gzip-compressed when the client accepts it; a matching If-None-Match gets a
    bodiless 304."""
    path = _PATHS.get(which)
    if not path or not os.path.isfile(path):
        return None
    raw, gz, etag = _variants(path, os.path.getmtime(path))
    headers = {"ETag": etag, "Cache-Control": _CACHE_CONTROL, "Vary": "Accept-Encoding"}
    if _etag_matches(if_none_match, etag):
        return 304, b"", headers
    if "gzip" in (accept_encoding or "").lower():
        headers["Content-Encoding"] = "gzip"
        return 200, gz, headers
    return 200, raw, headers
