"""
Parsed-JSON cache + safe-write helpers for the flat-file Knowledge Base.

The JSON files under ``knowledge_base/`` stay the single source of truth. This
module only removes repeated work and unsafe writes around them:

* ``DirCache`` — every ``list_entries()`` / retrieval call used to glob the
  directory and ``json.loads`` every file (measured on the committed KB:
  100 ms for ``list_entries()``, 66 ms for ``retrieve_test_examples``, and the
  ``/kb/entries`` route ran it directly on the event loop). Parsed entries are
  now kept per file and revalidated on every call by ``(mtime_ns, size)`` —
  one ``scandir`` + ``stat`` per file, a few milliseconds — so a file written
  by ANY process (the agent CLI, a migration script, another worker) is picked
  up on the next call. There is no TTL and no manual invalidation to forget.
  ``DirCache.invalidate(path)`` exists only so this process's own writes are
  visible even where the filesystem timestamp is coarse.

* ``atomic_write_json`` — ``Path.write_text`` truncates the file in place, so a
  concurrent reader could see an empty/partial file and log "corrupt file".
  Writes go to a temp file in the same directory and ``os.replace`` it in.

* ``safe_fs_token`` — module / release strings come from LLM extraction and
  were interpolated into file names unchanged. A module such as
  ``"Cash Management/Treasury"`` made ``open()`` fail with ENOENT (the ``/`` is
  a path separator), losing the whole save.

Cached dicts are SHARED between callers and must be treated as read-only;
``DirCache.entries`` is for scanning/scoring, and code that hands an entry to a
caller that may mutate it must ``copy.deepcopy`` it first.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_SAFE_TOKEN = re.compile(r"[^A-Za-z0-9._-]+")


def safe_fs_token(value: object, maxlen: int = 40, default: str = "x") -> str:
    """A file-name-safe fragment: ASCII letters, digits, ``.``, ``_``, ``-``.
    Anything else (including ``/``, ``\\``, spaces, quotes, non-ASCII) becomes
    ``_``; runs collapse; the result never starts with ``.``/``-`` and is
    never empty, so it cannot form ``..`` or an absolute path."""
    token = _SAFE_TOKEN.sub("_", str(value if value is not None else "")).strip("._-")
    token = token[:maxlen].strip("._-")
    return token or default


def atomic_write_json(path: Path, data: object, **dump_kwargs) -> None:
    """Write ``data`` as JSON to ``path`` so readers see either the old file or
    the complete new one — never a truncated one."""
    path = Path(path)
    dump_kwargs.setdefault("indent", 2)
    dump_kwargs.setdefault("default", str)
    payload = json.dumps(data, **dump_kwargs)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class DirCache:
    """Per-directory cache of parsed ``*.json`` files, validated per file."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # dir -> {file name -> (mtime_ns, size, parsed dict | None)}
        self._dirs: Dict[str, Dict[str, Tuple[int, int, Optional[dict]]]] = {}
        self._warned: set = set()

    def entries(self, directory: Path) -> List[Tuple[Path, dict]]:
        """(path, parsed entry) for every readable ``*.json`` file in
        ``directory`` (non-recursive). Unreadable/corrupt files are skipped and
        reported ONCE per file version, not on every call."""
        directory = Path(directory)
        key = str(directory)
        try:
            scan = [e for e in os.scandir(directory) if e.name.endswith(".json") and e.is_file()]
        except (FileNotFoundError, NotADirectoryError):
            with self._lock:
                self._dirs.pop(key, None)
            return []
        out: List[Tuple[Path, dict]] = []
        with self._lock:
            known = self._dirs.setdefault(key, {})
            seen = set()
            for de in scan:
                try:
                    st = de.stat()
                except OSError:
                    continue
                seen.add(de.name)
                sig = (st.st_mtime_ns, st.st_size)
                cached = known.get(de.name)
                if cached is None or cached[:2] != sig:
                    data = self._parse(Path(de.path), sig)
                    known[de.name] = (sig[0], sig[1], data)
                    cached = known[de.name]
                if cached[2] is not None:
                    out.append((Path(de.path), cached[2]))
            for gone in [n for n in known if n not in seen]:
                del known[gone]
        return out

    def _parse(self, path: Path, sig: Tuple[int, int]) -> Optional[dict]:
        try:
            data = json.loads(path.read_text())
        except Exception as e:
            tag = (str(path), sig)
            if tag not in self._warned:
                self._warned.add(tag)
                logger.warning("KB: skipping corrupt file %s: %s", path.name, e)
            return None
        return data if isinstance(data, dict) else None

    def invalidate(self, path: Path) -> None:
        """Forget one file (call after this process rewrites or deletes it)."""
        path = Path(path)
        with self._lock:
            self._dirs.get(str(path.parent), {}).pop(path.name, None)

    def clear(self) -> None:
        with self._lock:
            self._dirs.clear()
            self._warned.clear()


# One process-wide cache; keyed by directory path, so tests that point
# core.knowledge_base.SUBDIR_* at a tmp dir get isolated state automatically.
CACHE = DirCache()
