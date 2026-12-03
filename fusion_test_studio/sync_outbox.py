"""Durable at-least-once delivery outbox for recorded portal drafts."""

import json
import sqlite3
from pathlib import Path
from typing import Callable, Dict, List


class SyncOutbox:
    def __init__(self, path: str):
        self.path = str(Path(path).resolve())
        if self.path.endswith("portal.db"):
            raise ValueError("portal database is forbidden")
        with self._db() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS recorder_sync_outbox(
                delivery_id TEXT PRIMARY KEY, project_id INTEGER NOT NULL,
                payload_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING',
                attempt_count INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '',
                portal_result_json TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                acknowledged_at TEXT)""")

    def _db(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def enqueue(self, delivery: Dict) -> None:
        with self._db() as conn:
            existing = conn.execute(
                "SELECT payload_json FROM recorder_sync_outbox WHERE delivery_id=?", (delivery["delivery_id"],)
            ).fetchone()
            payload = json.dumps(delivery, sort_keys=True, separators=(",", ":"))
            if existing and existing["payload_json"] != payload:
                raise ValueError("delivery ID already belongs to different content")
            conn.execute(
                "INSERT OR IGNORE INTO recorder_sync_outbox(delivery_id,project_id,payload_json) VALUES(?,?,?)",
                (delivery["delivery_id"], delivery["project_id"], payload),
            )

    def pending(self) -> List[Dict]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT * FROM recorder_sync_outbox WHERE status!='ACKNOWLEDGED' ORDER BY created_at"
            ).fetchall()
        return [dict(row) for row in rows]

    def flush(self, sender: Callable[[Dict], Dict]) -> List[Dict]:
        outcomes = []
        for row in self.pending():
            payload = json.loads(row["payload_json"])
            try:
                result = sender(payload)
                if result.get("status") not in {"DRAFT_CREATED", "IDEMPOTENT_REPLAY"}:
                    raise RuntimeError("portal did not acknowledge the draft")
                with self._db() as conn:
                    conn.execute(
                        "UPDATE recorder_sync_outbox SET status='ACKNOWLEDGED',attempt_count=attempt_count+1,last_error='',portal_result_json=?,acknowledged_at=CURRENT_TIMESTAMP WHERE delivery_id=?",
                        (json.dumps(result, sort_keys=True), row["delivery_id"]),
                    )
                outcomes.append(result)
            except Exception as exc:
                with self._db() as conn:
                    conn.execute(
                        "UPDATE recorder_sync_outbox SET status='RETRY',attempt_count=attempt_count+1,last_error=? WHERE delivery_id=?",
                        (type(exc).__name__, row["delivery_id"]),
                    )
        return outcomes
