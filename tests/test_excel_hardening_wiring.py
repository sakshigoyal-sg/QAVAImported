"""Brief item 1: every workbook builder in the Fusion-features area runs core.excel_safety.harden_workbook
immediately before it saves. A static guard (a builder added later cannot forget it silently) plus one
behavioural check per builder lives next to each builder's own tests."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUILDERS = [
    "core/config_output_builder.py",
    "core/estimation_output_builder.py",
    "core/video_output_builder.py",
    "core/configuration_review.py",
    "core/implementation_readiness.py",
    "generators/fdd_excel_export.py",
]
_WORKBOOK_SAVE = re.compile(r"\b(?:wb|workbook)\.save\(")


@pytest.mark.parametrize("relpath", BUILDERS)
def test_every_workbook_save_is_preceded_by_harden_workbook(relpath):
    source = (ROOT / relpath).read_text(encoding="utf-8")
    saves = [m.start() for m in _WORKBOOK_SAVE.finditer(source)]
    assert saves, f"{relpath} no longer saves a workbook - update this guard"
    previous = 0
    for position in saves:
        assert "harden_workbook(" in source[previous:position], (
            f"{relpath}: a workbook is saved without harden_workbook(wb) since the previous save")
        previous = position


def test_the_hardener_is_imported_from_the_shared_module():
    for relpath in BUILDERS:
        source = (ROOT / relpath).read_text(encoding="utf-8")
        assert "from core.excel_safety import harden_workbook" in source or \
               "from .excel_safety import harden_workbook" in source, relpath
