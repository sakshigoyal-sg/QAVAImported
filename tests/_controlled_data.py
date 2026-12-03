"""Skip helper for tests that read controlled local datasets (ADR-096 / ADR-100).

Those datasets are listed in data/oracle_knowledge/controlled_datasets.json and are not published to git. A test may skip for a
missing input only under these rules, all enforced here:

* the path must be registered (exactly, or under a registered prefix); an unregistered path raises, so a typo or a shipped file
  cannot become grounds for skipping;
* the test is skipped only when the whole registered dataset is absent from the checkout;
* when the dataset is present but the specific input is missing or unreadable (a partial or damaged install) the test is NOT skipped,
  so it runs and fails; a present dataset is always tested in full;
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


def skip_reason(paths, root: Optional[Path] = None, registry: Optional[Path] = None) -> Optional[str]:
    """None when the test must run; otherwise the reason to skip. Raises ValueError for an unregistered path."""
    root = Path(root or ROOT)
    entries = load_registry(registry)
    absent = []
    for p in paths:
        entry = _covering_entry(p, entries)
        if entry is None:
            raise ValueError(f"{p!r} is not a registered controlled dataset; only paths listed in controlled_datasets.json may be skipped")
        if not (root / entry.rstrip("/")).exists():
            absent.append(entry)
    if not absent:
        return None  # dataset present: run in full (a missing file inside it fails the test, it does not skip it)
    return "controlled dataset not present in this checkout (not published to git; ADR-096/ADR-100): " + ", ".join(sorted(set(absent)))


def requires_dataset(*rel_paths: str):
    return pytest.mark.skipif(skip_reason(rel_paths) is not None, reason=skip_reason(rel_paths) or "")
