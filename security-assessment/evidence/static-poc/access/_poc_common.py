"""Shared isolation for the access-control PoCs (throwaway, not part of the repo).

Isolated temp SQLite DB for EVERY domain (identity forced off Postgres), temp
upload/evidence/catalog dirs, rate limits relaxed, durable job queue off.
No network, no live server, never data/portal.db.
"""
import uuid

import httpx
import pytest

import app as app_module
import core.database as _database
import core.settings as _settings
from app import app
from core.auth import create_access_token, hash_password
from core.database import create_project, create_user_with_role, init_db


@pytest.fixture(autouse=True)
async def iso(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "poc.db")
    for k in list(_settings.settings.database_backend_map):
        monkeypatch.setitem(_settings.settings.database_backend_map, k, "sqlite")
    monkeypatch.setattr(_settings.settings, "enable_durable_job_queue", False, raising=False)
    monkeypatch.setenv("STUDIO_EVIDENCE_ROOT", str(tmp_path / "evidence"))
    monkeypatch.setenv("STUDIO_ALLOW_LOOPBACK_HTTP", "true")
    from cryptography.fernet import Fernet
    monkeypatch.setenv("PORTAL_FERNET_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(_database, "_fernet", None)
    up = tmp_path / "uploads"
    up.mkdir()
    monkeypatch.setattr(app_module, "UPLOAD_DIR", up)
    import core.project_config as pc
    monkeypatch.setattr(pc, "_CATALOG_DIR", tmp_path / "catalogs")
    from core.cost_tracker import cost_tracker
    monkeypatch.setattr(app_module, "_PER_USER_RPM", 100000)
    monkeypatch.setattr(app_module, "_user_request_times", {})
    monkeypatch.setattr(app_module, "_LOGIN_IP_RATE_LIMIT_PER_MIN", 100000)
    monkeypatch.setattr(app_module, "_login_ip_attempt_times", {})
    monkeypatch.setattr(cost_tracker, "pre_flight", lambda *a, **k: None)
    await init_db()
    yield


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                             base_url="http://test", timeout=60)


async def user(role="project_admin", email=None, org_id=None):
    email = email or f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    u = await create_user_with_role(email, email.split("@")[0], hash_password("[REDACTED]"), role,
                                    org_id=org_id)
    return u, {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


async def project(owner, name="P", client_name="Client"):
    return await create_project(owner["id"], name, client_name, ["AP"])
