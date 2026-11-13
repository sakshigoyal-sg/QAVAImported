"""OPS-030: Fusion Test Studio must refuse to start on a temp-directory DB
outside development/dev/test. Exercises the guard function in isolation
(fusion_test_studio.api._resolve_studio_db) rather than importing the whole
FastAPI app, which would require its full dependency stack."""
import importlib
import tempfile
from pathlib import Path

import pytest


def _load_resolver(monkeypatch, env=None, fusion_db=None):
    """Re-import fusion_test_studio.api with the given env vars, since
    _resolve_studio_db() runs at module import time. Reloaded afterwards with
    whatever the real environment had, so later tests in the suite (if any)
    importing fusion_test_studio.api get an unaffected module."""
    import sys

    if env is None:
        monkeypatch.delenv("ENV", raising=False)
    else:
        monkeypatch.setenv("ENV", env)
    if fusion_db is None:
        monkeypatch.delenv("FUSION_STUDIO_DB", raising=False)
    else:
        monkeypatch.setenv("FUSION_STUDIO_DB", fusion_db)

    sys.modules.pop("fusion_test_studio.api", None)
    mod = importlib.import_module("fusion_test_studio.api")
    return mod


@pytest.fixture(autouse=True)
def _restore_module_cache():
    import sys
    yield
    sys.modules.pop("fusion_test_studio.api", None)


def test_development_default_allows_temp_dir(monkeypatch):
    mod = _load_resolver(monkeypatch, env="development", fusion_db=None)
    assert Path(mod.DB).parent == Path(tempfile.gettempdir())


def test_unset_env_defaults_to_development_and_allows_temp_dir(monkeypatch):
    mod = _load_resolver(monkeypatch, env=None, fusion_db=None)
    assert Path(mod.DB).parent == Path(tempfile.gettempdir())


def test_production_with_explicit_persistent_path_is_allowed(monkeypatch, tmp_path):
    # NOTE: pytest's own tmp_path fixture lives under the OS temp dir, which is
    # exactly what this guard refuses — use a directory elsewhere to prove a
    # genuinely non-temp path is accepted.
    persistent_dir = Path("/private/tmp/qava-ops030-test-studio-db")
    persistent_dir.mkdir(parents=True, exist_ok=True)
    persistent = str(persistent_dir / "studio.db")
    try:
        mod = _load_resolver(monkeypatch, env="production", fusion_db=persistent)
        assert mod.DB == persistent
    finally:
        import shutil
        shutil.rmtree(persistent_dir, ignore_errors=True)


def test_production_with_unset_db_refuses_to_start(monkeypatch):
    with pytest.raises(SystemExit, match="temp directory"):
        _load_resolver(monkeypatch, env="production", fusion_db=None)


def test_production_with_explicit_temp_dir_path_refuses_to_start(monkeypatch):
    temp_path = str(Path(tempfile.gettempdir()) / "fusion-test-studio.db")
    with pytest.raises(SystemExit, match="temp directory"):
        _load_resolver(monkeypatch, env="production", fusion_db=temp_path)


def test_staging_like_env_also_enforces_the_guard(monkeypatch):
    with pytest.raises(SystemExit):
        _load_resolver(monkeypatch, env="staging", fusion_db=None)
