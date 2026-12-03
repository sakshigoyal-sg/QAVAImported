"""Skip helper for tests that read controlled local datasets (ADR-096 / ADR-100): those files are kept out of the shared git
history and exist only where the owner has them. A test that needs one is skipped with the reason stated; its assertions are
unchanged and run in full wherever the dataset is present. Runtime code keeps returning its explicit unavailable result."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def requires_dataset(*rel_paths: str):
    missing = [p for p in rel_paths if not (ROOT / p).exists()]
    return pytest.mark.skipif(
        bool(missing),
        reason="controlled dataset not present in this checkout (not published to git; ADR-096/ADR-100): " + ", ".join(missing))
