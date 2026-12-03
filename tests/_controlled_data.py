"""Skip helper for tests that read controlled local datasets (ADR-096 / ADR-100).

Those datasets are listed in data/oracle_knowledge/controlled_datasets.json and are not published to git. A test may skip for a
missing input only under these rules, all enforced here:

* the path must be registered (exactly, or under a registered prefix); an unregistered path raises, so a typo or a shipped file
  cannot become grounds for skipping;
* the test is skipped only when the whole registered dataset is absent from the checkout;
* when a dataset is present but a specific input of the test is missing or unreadable JSON (a partial or damaged install) the test is NOT
  skipped, even if another input's dataset is absent: it runs and fails; a present dataset is always tested in full;
* paths must be canonical relative paths (no absolute path, no '..', '.', empty or backslash segments), so a path cannot reach an
  unregistered file through a registered prefix;
* list every real input of the assertions, not a proxy file from another dataset.

Assertions against shipped (committed) data are never gated here.
"""
import json
from pathlib import Path
from typing import List, Optional

import pytest

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "data" / "oracle_knowledge" / "controlled_datasets.json"


def load_registry(registry: Optional[Path] = None) -> List[str]:
    """Registered controlled paths. A missing or malformed registry raises: the gate cannot be evaluated without it."""
    data = json.loads(Path(registry or REGISTRY).read_text(encoding="utf-8"))
    paths = [d["path"] for d in data["datasets"]]
    if not paths or not all(isinstance(p, str) and p for p in paths):
        raise ValueError("controlled_datasets.json: 'datasets' must list non-empty paths")
    return paths


def _covering_entry(path: str, entries: List[str]) -> Optional[str]:
    for e in entries:
        if path == e or (e.endswith("/") and path.startswith(e)):
            return e
    return None


def _canonical(path: str) -> None:
    parts = path.rstrip("/").split("/")
    if not path or path.startswith("/") or "\\" in path or any(seg in ("", ".", "..") for seg in parts):
        raise ValueError(f"{path!r} is not a canonical relative path")


def _input_intact(root: Path, path: str) -> bool:
    f = root / path
    if path.endswith("/"):
        return f.is_dir()
    if not f.is_file():
        return False
    if path.endswith(".json"):
        try:
            json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
    return True


def skip_reason(paths, root: Optional[Path] = None, registry: Optional[Path] = None) -> Optional[str]:
    """None when the test must run; otherwise the reason to skip. Raises ValueError for an unregistered or non-canonical path."""
    root = Path(root or ROOT)
    entries = load_registry(registry)
    absent, present_inputs = [], []
    for p in paths:
        _canonical(p)
        entry = _covering_entry(p, entries)
        if entry is None:
            raise ValueError(f"{p!r} is not a registered controlled dataset; only paths listed in controlled_datasets.json may be skipped")
        if (root / entry.rstrip("/")).exists():
            present_inputs.append(p)
        else:
            absent.append(entry)
    if not absent:
        return None  # dataset present: run in full (a missing file inside it fails the test, it does not skip it)
    if not all(_input_intact(root, p) for p in present_inputs):
        return None  # a present dataset is partial or damaged: run so the test fails, rather than hide it behind another dataset's absence
    return "controlled dataset not present in this checkout (not published to git; ADR-096/ADR-100): " + ", ".join(sorted(set(absent)))


def requires_dataset(*rel_paths: str):
    return pytest.mark.skipif(skip_reason(rel_paths) is not None, reason=skip_reason(rel_paths) or "")
