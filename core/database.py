"""
SQLite persistence for users, API keys, and job history.
"""
import aiosqlite, json, logging, os, time, uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from cryptography.fernet import Fernet

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent.parent
DB_PATH = BASE_DIR / "data" / "portal.db"
_FERNET_KEY_PATH = BASE_DIR / "data" / ".fernet_key"

_fernet: Optional[Fernet] = None


def _init_fernet() -> Fernet:
    global _fernet
    if _fernet:
        return _fernet
    env_key = os.environ.get("PORTAL_FERNET_KEY", "").strip().encode()
    if env_key:
        key = env_key
    elif _FERNET_KEY_PATH.exists():
        key = _FERNET_KEY_PATH.read_bytes().strip()
    else:
        key = Fernet.generate_key()
        _FERNET_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
        _FERNET_KEY_PATH.write_bytes(key)
        logger.warning("Generated new Fernet key at %s — back this up!", _FERNET_KEY_PATH)
    _fernet = Fernet(key)
    return _fernet


def encrypt_api_key(raw: str) -> str:
    return _init_fernet().encrypt(raw.encode()).decode()


def decrypt_api_key(enc: str) -> str:
    try:
        return _init_fernet().decrypt(enc.encode()).decode()
    except Exception:
        return ""


async def init_db() -> None:
    """Create tables and indexes. Called at app startup."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    _init_fernet()
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;

            CREATE TABLE IF NOT EXISTS users (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                email        TEXT    NOT NULL UNIQUE,
                username     TEXT    NOT NULL,
                hashed_pw    TEXT    NOT NULL,
                created_at   REAL    NOT NULL,
                last_login   REAL
            );

            CREATE TABLE IF NOT EXISTS api_keys (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                provider      TEXT    NOT NULL,
                encrypted_key TEXT    NOT NULL,
                updated_at    REAL    NOT NULL,
                UNIQUE(user_id, provider)
            );

            CREATE TABLE IF NOT EXISTS job_history (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id            TEXT    NOT NULL UNIQUE,
                user_id           INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                job_type          TEXT    NOT NULL,
                status            TEXT    NOT NULL,
                progress          INTEGER NOT NULL DEFAULT 0,
                message           TEXT    NOT NULL DEFAULT '',
                error             TEXT,
                created_at        REAL    NOT NULL,
                completed_at      REAL,
                params_json       TEXT    NOT NULL DEFAULT '{}',
                stats_json        TEXT    NOT NULL DEFAULT '{}',
                output_excel_path TEXT,
                output_json_path  TEXT,
                output_word_path  TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_jh_user ON job_history(user_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_ak_user ON api_keys(user_id);
        """)
        await conn.commit()
    logger.info("Database initialised at %s", DB_PATH)


# ── User operations ───────────────────────────────────────────────────────────

async def create_user(email: str, username: str, hashed_pw: str) -> dict:
    now = time.time()
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "INSERT INTO users (email, username, hashed_pw, created_at) VALUES (?,?,?,?)",
            (email.lower().strip(), username.strip(), hashed_pw, now)
        )
        await conn.commit()
        user_id = cur.lastrowid
    return {"id": user_id, "email": email, "username": username}


async def get_user_by_email(email: str) -> Optional[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT id, email, username, hashed_pw, created_at, last_login FROM users WHERE email=?",
            (email.lower().strip(),)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def get_user_by_id(user_id: int) -> Optional[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT id, email, username, created_at, last_login FROM users WHERE id=?",
            (user_id,)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def update_last_login(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("UPDATE users SET last_login=? WHERE id=?", (time.time(), user_id))
        await conn.commit()


# ── API key operations ────────────────────────────────────────────────────────

async def upsert_api_key(user_id: int, provider: str, raw_key: str) -> None:
    if not raw_key or not raw_key.strip():
        return
    enc = encrypt_api_key(raw_key.strip())
    now = time.time()
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("""
            INSERT INTO api_keys (user_id, provider, encrypted_key, updated_at)
            VALUES (?,?,?,?)
            ON CONFLICT(user_id, provider) DO UPDATE SET
                encrypted_key = excluded.encrypted_key,
                updated_at    = excluded.updated_at
        """, (user_id, provider, enc, now))
        await conn.commit()


async def get_api_keys_for_user(user_id: int) -> dict:
    """Returns {provider: decrypted_key} for all saved providers."""
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT provider, encrypted_key FROM api_keys WHERE user_id=?", (user_id,)
        ) as cur:
            rows = await cur.fetchall()
    result = {}
    for row in rows:
        result[row["provider"]] = decrypt_api_key(row["encrypted_key"])
    return result


# ── Job history operations ────────────────────────────────────────────────────

async def upsert_job(job, user_id: int) -> None:
    """Persist a job to history. Accepts the in-memory Job dataclass."""
    try:
        params = dict(getattr(job, "params", {}) or {})
        params.pop("api_key", None)  # never store the raw API key
        stats = dict(getattr(job, "stats", {}) or {})

        async with aiosqlite.connect(DB_PATH) as conn:
            await conn.execute("""
                INSERT INTO job_history
                    (job_id, user_id, job_type, status, progress, message, error,
                     created_at, completed_at, params_json, stats_json,
                     output_excel_path, output_json_path, output_word_path)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status            = excluded.status,
                    progress          = excluded.progress,
                    message           = excluded.message,
                    error             = excluded.error,
                    completed_at      = excluded.completed_at,
                    stats_json        = excluded.stats_json,
                    output_excel_path = excluded.output_excel_path,
                    output_json_path  = excluded.output_json_path,
                    output_word_path  = excluded.output_word_path
            """, (
                job.job_id,
                user_id,
                getattr(job, "job_type", "unknown").value if hasattr(getattr(job, "job_type", None), "value") else str(getattr(job, "job_type", "")),
                getattr(job, "status", "unknown").value if hasattr(getattr(job, "status", None), "value") else str(getattr(job, "status", "")),
                getattr(job, "progress", 0),
                getattr(job, "message", ""),
                getattr(job, "error", None),
                getattr(job, "created_at", time.time()),
                time.time(),
                json.dumps(params, default=str),
                json.dumps(stats, default=str),
                getattr(job, "output_excel_path", None),
                getattr(job, "output_json_path", None),
                getattr(job, "output_word_path", None),
            ))
            await conn.commit()
    except Exception as e:
        logger.warning("upsert_job failed for %s: %s", getattr(job, "job_id", "?"), e)


async def get_all_activity(limit: int = 200, job_type: str = "") -> list:
    """Return job history across ALL users — for agent/admin use."""
    import os as _os
    type_filter = "WHERE jh.job_type = ?" if job_type else ""
    params = (job_type, limit) if job_type else (limit,)
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(f"""
            SELECT jh.job_id, jh.job_type, jh.status, jh.progress, jh.message, jh.error,
                   jh.created_at, jh.completed_at, jh.params_json, jh.stats_json,
                   jh.output_excel_path, jh.output_json_path, jh.output_word_path,
                   u.email AS user_email, u.username AS user_name
            FROM job_history jh
            JOIN users u ON u.id = jh.user_id
            {type_filter}
            ORDER BY jh.created_at DESC
            LIMIT ?
        """, params) as cur:
            rows = await cur.fetchall()
    result = []
    for r in rows:
        params_d = json.loads(r["params_json"] or "{}")
        stats_d  = json.loads(r["stats_json"]  or "{}")
        completed_at = r["completed_at"] or time.time()
        elapsed = round(completed_at - r["created_at"], 1)
        result.append({
            "job_id":          r["job_id"],
            "job_type":        r["job_type"],
            "status":          r["status"],
            "progress":        r["progress"],
            "message":         r["message"],
            "error":           r["error"],
            "created_at":      r["created_at"],
            "completed_at":    r["completed_at"],
            "elapsed_seconds": elapsed,
            "stats":           stats_d,
            "params":          params_d,
            "user_email":      r["user_email"],
            "user_name":       r["user_name"],
            "has_excel": bool(r["output_excel_path"] and _os.path.exists(r["output_excel_path"])),
            "has_json":  bool(r["output_json_path"]  and _os.path.exists(r["output_json_path"])),
            "has_word":  bool(r["output_word_path"]  and _os.path.exists(r["output_word_path"])),
        })
    return result


async def get_history_for_user(user_id: int, limit: int = 200) -> list:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("""
            SELECT job_id, job_type, status, progress, message, error,
                   created_at, completed_at, params_json, stats_json,
                   output_excel_path, output_json_path, output_word_path
            FROM job_history
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (user_id, limit)) as cur:
            rows = await cur.fetchall()

    import os as _os
    result = []
    for r in rows:
        params = json.loads(r["params_json"] or "{}")
        stats  = json.loads(r["stats_json"]  or "{}")
        completed_at = r["completed_at"] or time.time()
        elapsed = round(completed_at - r["created_at"], 1)
        result.append({
            "job_id":          r["job_id"],
            "job_type":        r["job_type"],
            "status":          r["status"],
            "progress":        r["progress"],
            "message":         r["message"],
            "error":           r["error"],
            "created_at":      r["created_at"],
            "completed_at":    r["completed_at"],
            "elapsed_seconds": elapsed,
            "stats":           stats,
            "params":          params,
            "has_excel": bool(r["output_excel_path"] and _os.path.exists(r["output_excel_path"])),
            "has_json":  bool(r["output_json_path"]  and _os.path.exists(r["output_json_path"])),
            "has_word":  bool(r["output_word_path"]  and _os.path.exists(r["output_word_path"])),
        })
    return result
