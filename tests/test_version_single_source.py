"""OPS-027: the VERSION file is the single source of truth for the app version.
settings.app_version must read from it (core.version.read_version), not carry
its own literal that can drift (it previously said 1.4.0 while /health said
1.3.0 and VERSION said 1.0.0)."""
from pathlib import Path

from core.settings import settings
from core.version import VERSION_FILE, read_version


def test_version_file_exists_and_is_nonempty():
    assert VERSION_FILE.exists()
    assert read_version(VERSION_FILE)


def test_settings_app_version_matches_version_file():
    assert settings.app_version == read_version(VERSION_FILE)


def test_read_version_falls_back_on_missing_file(tmp_path):
    assert read_version(tmp_path / "does-not-exist") == "0.0.0"


def test_read_version_takes_first_line_only(tmp_path):
    p = tmp_path / "VERSION"
    p.write_text("2.3.4\nsome trailing note\n")
    assert read_version(p) == "2.3.4"
