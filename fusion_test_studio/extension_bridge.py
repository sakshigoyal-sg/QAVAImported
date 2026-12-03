"""Project-bound browser-extension pairing and durable recording ingestion."""

import hashlib
import json
import secrets
import sqlite3
import time
import uuid
import re
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlsplit, urlunsplit

from .contracts import ContractError, FlowDefinition, RecordingEvent, ROW_CONTEXT_ATTRIBUTE_KEYS, ValueBinding
from .normalizer import normalize_events
from .security import classify_value, sanitize_attributes


class ExtensionBridgeError(ValueError):
    """message is the existing, unchanged wire contract (str(e)). hint is
    purely additive recovery guidance for the small, enumerable set of
    failure causes a user can actually act on -- never a generic catch-all,
    and never required (defaults None so every existing raise site and every
    existing caller/test that only reads str(e) keeps working unchanged)."""

    def __init__(self, message: str, hint: Optional[str] = None):
        super().__init__(message)
        self.hint = hint


class ExtensionBridge:
    def __init__(self, path: str, manager):
        self.path = str(Path(path).resolve())
        self.manager = manager
        with self.db() as conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS extension_pairings(
              id TEXT PRIMARY KEY,code_hash TEXT UNIQUE NOT NULL,token_hash TEXT UNIQUE,
              project TEXT NOT NULL,extension_id TEXT,status TEXT NOT NULL,
              expires_at INTEGER NOT NULL,created_at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS extension_recordings(
              id TEXT PRIMARY KEY,pairing_id TEXT NOT NULL,project TEXT NOT NULL,
              name TEXT NOT NULL,pillar TEXT NOT NULL,module TEXT NOT NULL,process TEXT NOT NULL,
              status TEXT NOT NULL,created_at INTEGER NOT NULL,test_case_id TEXT,result_json TEXT);
            CREATE TABLE IF NOT EXISTS extension_events(
              recording_id TEXT NOT NULL,event_id TEXT NOT NULL,sequence INTEGER NOT NULL,
              payload TEXT NOT NULL,PRIMARY KEY(recording_id,event_id),UNIQUE(recording_id,sequence));
            """)
            columns = {row[1] for row in conn.execute("PRAGMA table_info(extension_recordings)")}
            if "test_case_id" not in columns:
                conn.execute("ALTER TABLE extension_recordings ADD COLUMN test_case_id TEXT")
            if "result_json" not in columns:
                conn.execute("ALTER TABLE extension_recordings ADD COLUMN result_json TEXT")

    def db(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _hash(value: str) -> str:
        return hashlib.sha256(value.encode()).hexdigest()

    def create_pairing(self, project: str) -> Dict:
        if not project or len(project) > 120:
            raise ExtensionBridgeError("invalid project")
        pairing_id = "PAIR-" + uuid.uuid4().hex[:12]
        code = "-".join((secrets.token_hex(4), secrets.token_hex(4))).upper()
        expires = int(time.time()) + 600
        with self.db() as conn:
            conn.execute(
                "INSERT INTO extension_pairings VALUES(?,?,?,?,?,?,?,?)",
                (pairing_id, self._hash(code), None, project, None, "PENDING", expires, int(time.time())),
            )
        return {"pairing_id": pairing_id, "pairing_code": code, "expires_at": expires, "project": project}

    def pairing_status(self, pairing_id: str) -> Dict:
        with self.db() as conn:
            row = conn.execute(
                "SELECT id,project,status,expires_at FROM extension_pairings WHERE id=?", (pairing_id,)
            ).fetchone()
        if not row:
            raise ExtensionBridgeError("pairing is unavailable")
        status = "EXPIRED" if row["expires_at"] <= int(time.time()) and row["status"] == "PENDING" else row["status"]
        return {"pairing_id": row["id"], "project": row["project"], "status": status, "expires_at": row["expires_at"]}

    def claim(self, code: str, extension_id: str) -> Dict:
        if not re.fullmatch(r"[a-p]{32}", extension_id or ""):
            raise ExtensionBridgeError("invalid extension identity")
        with self.db() as conn:
            row = conn.execute(
                "SELECT * FROM extension_pairings WHERE code_hash=?", (self._hash(code.strip().upper()),)
            ).fetchone()
            if not row or row["status"] != "PENDING" or row["expires_at"] <= int(time.time()):
                raise ExtensionBridgeError(
                    "pairing code is invalid or expired",
                    hint="Generate a new pairing code in Test Studio and enter it again.",
                )
            token = secrets.token_urlsafe(32)
            token_expires = int(time.time()) + 28800
            conn.execute(
                "UPDATE extension_pairings SET token_hash=?,extension_id=?,status='CLAIMED',expires_at=? WHERE id=?",
                (self._hash(token), extension_id, token_expires, row["id"]),
            )
        return {"access_token": token, "project": row["project"], "expires_at": token_expires}

    def authorize(self, token: str) -> sqlite3.Row:
        with self.db() as conn:
            row = conn.execute("SELECT * FROM extension_pairings WHERE token_hash=?", (self._hash(token),)).fetchone()
        if not row or row["status"] != "CLAIMED" or row["expires_at"] <= int(time.time()):
            raise ExtensionBridgeError(
                "extension session is unauthorized or expired",
                hint="Reload the extension and pair it again from Test Studio.",
            )
        return row

    def start(self, token: str, metadata: Dict) -> Dict:
        pairing = self.authorize(token)
        required = {key: str(metadata.get(key, "")).strip() for key in ("name", "pillar", "module", "process")}
        if any(not value or len(value) > 200 for value in required.values()):
            raise ExtensionBridgeError("recording metadata is incomplete")
        recording_id = "EXTREC-" + uuid.uuid4().hex[:12]
        with self.db() as conn:
            conn.execute(
                """INSERT INTO extension_recordings
                         (id,pairing_id,project,name,pillar,module,process,status,created_at)
                         VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    recording_id,
                    pairing["id"],
                    pairing["project"],
                    required["name"],
                    required["pillar"],
                    required["module"],
                    required["process"],
                    "RECORDING",
                    int(time.time()),
                ),
            )
        return {"recording_id": recording_id, "status": "RECORDING", "project": pairing["project"]}

    def append_events(self, token: str, recording_id: str, events: List[Dict]) -> Dict:
        pairing = self.authorize(token)
        if not isinstance(events, list) or not 1 <= len(events) <= 250:
            raise ExtensionBridgeError("event batch must contain 1 to 250 events")
        with self.db() as conn:
            recording = conn.execute(
                "SELECT * FROM extension_recordings WHERE id=? AND pairing_id=? AND status='RECORDING'",
                (recording_id, pairing["id"]),
            ).fetchone()
            if not recording:
                raise ExtensionBridgeError(
                    "recording is unavailable", hint="Start a new recording session from Test Studio."
                )
            count = conn.execute(
                "SELECT COUNT(*) FROM extension_events WHERE recording_id=?", (recording_id,)
            ).fetchone()[0]
            if count + len(events) > 5000:
                raise ExtensionBridgeError(
                    "recording event limit reached", hint="Finish this recording and start a new one to continue."
                )
            for raw in events:
                event = _event_from_extension(recording_id, raw)
                payload = json.dumps(
                    {
                        "event_id": event.event_id,
                        "sequence": event.sequence,
                        "kind": event.event_type,
                        "title": event.page_title,
                        "url": event.url_pattern,
                        "ui_profile": event.ui_profile,
                        "role": event.element_role,
                        "name": event.element_name,
                        "label": event.element_label,
                        "attributes": event.attributes,
                        "classification": event.value_binding.classification,
                        "value": event.value_binding.value,
                        "frame_path": event.frame_path,
                        "ancestor_context": event.ancestor_context,
                        "bounding_box": event.bounding_box,
                        "row_context": event.row_context,
                        # Round-tripped through _event_from_extension on reload
                        # (line ~177 below re-parses this same stored payload) --
                        # omitting these would silently strip a DRAG_AND_DROP
                        # event's drop target every time a recording is reloaded.
                        "target_role": event.target_role,
                        "target_name": event.target_name,
                        "target_label": event.target_label,
                        "target_attributes": event.target_attributes,
                    },
                    sort_keys=True,
                )
                existing = conn.execute(
                    "SELECT payload FROM extension_events WHERE recording_id=? AND event_id=?",
                    (recording_id, event.event_id),
                ).fetchone()
                if existing and existing["payload"] != payload:
                    raise ExtensionBridgeError("event identity was reused with different content")
                sequence_owner = conn.execute(
                    "SELECT event_id FROM extension_events WHERE recording_id=? AND sequence=?",
                    (recording_id, event.sequence),
                ).fetchone()
                if sequence_owner and sequence_owner["event_id"] != event.event_id:
                    raise ExtensionBridgeError("event sequence was reused")
                try:
                    conn.execute(
                        "INSERT OR IGNORE INTO extension_events VALUES(?,?,?,?)",
                        (recording_id, event.event_id, event.sequence, payload),
                    )
                except sqlite3.IntegrityError as _err:
                    raise ExtensionBridgeError("event sequence was reused") from _err
            total = conn.execute(
                "SELECT COUNT(*) FROM extension_events WHERE recording_id=?", (recording_id,)
            ).fetchone()[0]
        return {"recording_id": recording_id, "accepted": len(events), "event_count": total}

    def finish(self, token: str, recording_id: str) -> Dict:
        pairing = self.authorize(token)
        with self.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            recording = conn.execute(
                "SELECT * FROM extension_recordings WHERE id=? AND pairing_id=?", (recording_id, pairing["id"])
            ).fetchone()
            if not recording:
                raise ExtensionBridgeError(
                    "recording is unavailable", hint="Start a new recording session from Test Studio."
                )
            if recording["status"] == "COMPLETED" and recording["result_json"]:
                return json.loads(recording["result_json"])
            if recording["status"] != "RECORDING":
                raise ExtensionBridgeError(
                    "recording is unavailable", hint="Start a new recording session from Test Studio."
                )
            rows = conn.execute(
                "SELECT payload FROM extension_events WHERE recording_id=? ORDER BY sequence", (recording_id,)
            ).fetchall()
            events = [_event_from_extension(recording_id, json.loads(row["payload"])) for row in rows]
            steps = normalize_events(events)
            if not steps:
                raise ExtensionBridgeError(
                    "recording contains no usable actions",
                    hint="Record at least one click, entry, or navigation before finishing.",
                )
            flow = FlowDefinition(
                "FLOW-" + recording_id,
                recording["name"],
                1,
                pairing["project"],
                recording["pillar"],
                recording["module"],
                recording["process"],
                "AUTO",
                steps,
                ["source:browser-extension", "status:draft"],
            )
            flow.validate()
            case_id = "TC-" + uuid.uuid4().hex[:12]
            self.manager.insert_case(
                conn,
                case_id,
                pairing["project"],
                recording["name"],
                ["source:browser-extension", "status:draft"],
                flow.to_dict(),
            )
            case = {
                "id": case_id,
                "project": pairing["project"],
                "title": recording["name"],
                "tags": ["source:browser-extension", "status:draft"],
                "flow": flow.to_dict(),
                "status": "DRAFT",
                "revision": 1,
            }
            result = {"status": "DRAFT_CREATED", "test_case": case, "flow": flow.to_dict(), "event_count": len(events)}
            conn.execute(
                "UPDATE extension_recordings SET status='COMPLETED',test_case_id=?,result_json=? WHERE id=?",
                (case_id, json.dumps(result, sort_keys=True), recording_id),
            )
        return result


def _event_from_extension(session_id: str, raw: Dict) -> RecordingEvent:
    if not isinstance(raw, dict):
        raise ExtensionBridgeError("event must be an object")
    sequence = raw.get("sequence")
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
        raise ExtensionBridgeError("invalid event sequence")
    value = raw.get("value")
    field_name = str(raw.get("label") or raw.get("name") or raw.get("field_type") or "field")
    binding_data = (
        classify_value(field_name, None if value is None else str(value))
        if value is not None
        else {"classification": "NONE", "reference": None, "value": None}
    )
    if raw.get("classification") == "SENSITIVE_REDACTED":
        binding_data = {"classification": "SENSITIVE_REDACTED", "reference": None, "value": None}
    raw_url = str(raw.get("url", ""))[:2000]
    try:
        parsed = urlsplit(raw_url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError
        safe_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", "", ""))[:1000]
    except ValueError as _err:
        raise ExtensionBridgeError("recorded URL must be an absolute HTTPS URL") from _err
    frame_path = str(raw.get("frame_path", ""))[:200]
    if frame_path and not re.fullmatch(r"[0-9]+(?:/[0-9]+)*", frame_path):
        frame_path = ""  # malformed/hostile frame path is dropped, never trusted as-is
    raw_ancestors = raw.get("ancestor_context") or []
    ancestor_context = [str(item)[:200] for item in raw_ancestors][:3] if isinstance(raw_ancestors, list) else []
    raw_box = raw.get("bounding_box")
    bounding_box = None
    if isinstance(raw_box, dict):
        try:
            bounding_box = {
                key: float(raw_box[key])
                for key in ("x", "y", "width", "height", "viewport_width", "viewport_height")
                if key in raw_box and isinstance(raw_box[key], (int, float)) and not isinstance(raw_box[key], bool)
            }
        except (TypeError, ValueError):
            bounding_box = None
    raw_row = raw.get("row_context")
    row_context = None
    if isinstance(raw_row, dict):
        attribute, row_value, cell_index = raw_row.get("attribute"), raw_row.get("value"), raw_row.get("cell_index")
        if (
            attribute in ROW_CONTEXT_ATTRIBUTE_KEYS
            and isinstance(row_value, str)
            and row_value
            and isinstance(cell_index, int)
            and not isinstance(cell_index, bool)
            and 0 <= cell_index < 200
        ):
            row_context = {"attribute": attribute, "value": row_value[:300], "cell_index": cell_index}
    event = RecordingEvent(
        event_id=str(raw.get("event_id", ""))[:160],
        session_id=session_id,
        sequence=sequence,
        event_type=str(raw.get("kind", "")),
        page_title=str(raw.get("title", ""))[:300],
        url_pattern=safe_url,
        ui_profile=str(raw.get("ui_profile", "AUTO")),
        element_role=str(raw.get("role", ""))[:100],
        element_name=str(raw.get("name", ""))[:200],
        element_label=str(raw.get("label", ""))[:200],
        attributes=sanitize_attributes(dict(raw.get("attributes") or {})),
        value_binding=ValueBinding(**binding_data),
        frame_path=frame_path,
        ancestor_context=ancestor_context,
        bounding_box=bounding_box or None,
        row_context=row_context,
        # DRAG_AND_DROP only -- sanitized the same way as the source
        # role/name/label/attributes quartet above; every other event type
        # leaves these at their empty defaults.
        target_role=str(raw.get("target_role", ""))[:100],
        target_name=str(raw.get("target_name", ""))[:200],
        target_label=str(raw.get("target_label", ""))[:200],
        target_attributes=sanitize_attributes(dict(raw.get("target_attributes") or {})),
    )
    try:
        event.validate()
    except ContractError as exc:
        # Every other field reaching here is pre-sanitized/pre-filtered
        # before validate() runs (frame_path, bounding_box, row_context,
        # etc.), so validate() failing was previously near-unreachable.
        # target_role/target_attributes are the first fields a client can
        # send straight through to validate() unfiltered (e.g. a DRAG_AND_DROP
        # event with no captured drop target) -- wrap so a malformed client
        # payload surfaces as a clean 4xx, not a raw ContractError/500.
        raise ExtensionBridgeError(str(exc)) from exc
    return event
