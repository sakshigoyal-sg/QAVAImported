"""SEC-006: scripts/rotate_fernet_key.py must also re-encrypt Automation Studio's
Fernet-encrypted columns (studio_environments.credential_secret_enc,
studio_secrets.value_enc), not just platform_api_keys/webhook_sources.

Isolated temp SQLite DB + a temp Fernet key file — never data/portal.db or
data/.fernet_key. The script is imported as a module and driven via main(),
never run as a subprocess against real data.
"""
import importlib
import sys
import time
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

import core.database as _database
from core.repository import DatabaseDomain, router as _repo

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated(monkeypatch, tmp_path):
    db_path = tmp_path / "isolated_portal.db"
    key_path = tmp_path / ".fernet_key"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setattr(_database, "_FERNET_KEY_PATH", key_path)
    monkeypatch.delenv("PORTAL_FERNET_KEY", raising=False)
    monkeypatch.setattr(_database, "_fernet", None)
    key = Fernet.generate_key()
    _database.write_secret_file(key_path, key)
    await _database.init_db()   # creates platform_api_keys, webhook_sources, studio_* tables
    sys.modules.pop("rotate_fernet_key", None)
    mod = importlib.import_module("rotate_fernet_key")
    yield mod, key_path
    sys.modules.pop("rotate_fernet_key", None)


async def _seed_studio_rows():
    old_key = _database._FERNET_KEY_PATH.read_bytes().strip()
    f = Fernet(old_key)
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute(
            "INSERT INTO studio_environments (id, project_id, name, application_type, tier, base_url, "
            "tenant, allowed_hosts_json, login_profile_json, credential_mode, credential_username, "
            "credential_secret_enc, oidc_json, runner_provider, is_fixture, active, created_by, created_at, "
            "updated_at) "
            "VALUES (1,1,'env','generic_web','TEST','http://x/','', '[]','{}','password','tester',?,'{}',"
            "'local',0,1,1,?,?)",
            (f.encrypt(b"super-secret-password").decode(), time.time(), time.time()),
        )
        await conn.execute(
            "INSERT INTO studio_secrets (id, project_id, name, value_enc, description, created_by, "
            "created_at, updated_at) VALUES (1,1,'api_token',?,'',1,?,?)",
            (f.encrypt(b"studio-secret-value").decode(), time.time(), time.time()),
        )
        await conn.commit()


async def test_dry_run_reports_studio_rows_without_writing(_isolated):
    mod, key_path = _isolated
    await _seed_studio_rows()
    old_key_bytes = key_path.read_bytes()
    rc = await mod.main(dry_run=True)
    assert rc == 0
    assert key_path.read_bytes() == old_key_bytes   # untouched


async def test_rotation_reencrypts_studio_columns_and_old_key_still_works_via_retired_file(_isolated):
    mod, key_path = _isolated
    await _seed_studio_rows()
    old_key = Fernet(key_path.read_bytes().strip())

    rc = await mod.main(dry_run=False)
    assert rc == 0

    new_key = Fernet(key_path.read_bytes().strip())
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        row = await (await conn.execute(
            "SELECT credential_secret_enc FROM studio_environments WHERE id=1")).fetchone()
        assert new_key.decrypt(row[0].encode()) == b"super-secret-password"
        row2 = await (await conn.execute(
            "SELECT value_enc FROM studio_secrets WHERE id=1")).fetchone()
        assert new_key.decrypt(row2[0].encode()) == b"studio-secret-value"

    # The retired key file still decrypts what it originally wrote (manual recovery path).
    retired = [p for p in key_path.parent.glob(".fernet_key.retired-*")]
    assert len(retired) == 1
    assert Fernet(retired[0].read_bytes().strip()).decrypt(old_key.encrypt(b"x")) == b"x"


async def test_rotation_is_idempotent_safe_to_run_twice(_isolated):
    mod, key_path = _isolated
    await _seed_studio_rows()
    assert await mod.main(dry_run=False) == 0
    # Running it again rotates onto a THIRD key, re-encrypting from the now-current key —
    # must not abort just because it was already rotated once.
    assert await mod.main(dry_run=False) == 0
    newest_key = Fernet(key_path.read_bytes().strip())
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        row = await (await conn.execute(
            "SELECT credential_secret_enc FROM studio_environments WHERE id=1")).fetchone()
        assert newest_key.decrypt(row[0].encode()) == b"super-secret-password"
