"""Standalone test management: cases, suites, plans, runs, and reports."""

import hashlib, json, sqlite3, uuid
from pathlib import Path

SCHEMA = """PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY,project TEXT,title TEXT,tags TEXT,flow TEXT,status TEXT DEFAULT 'DRAFT',revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS suites(id TEXT PRIMARY KEY,project TEXT,name TEXT);
CREATE TABLE IF NOT EXISTS suite_cases(suite_id TEXT REFERENCES suites(id),case_id TEXT REFERENCES cases(id),group_name TEXT,seq INTEGER,PRIMARY KEY(suite_id,case_id));
CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY,project TEXT,name TEXT,release TEXT,environment TEXT,status TEXT DEFAULT 'DRAFT');
CREATE TABLE IF NOT EXISTS plan_suites(plan_id TEXT REFERENCES plans(id),suite_id TEXT REFERENCES suites(id),seq INTEGER,PRIMARY KEY(plan_id,suite_id));
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,project TEXT,plan_id TEXT,status TEXT,selection TEXT,results TEXT);
CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY,project TEXT,plan_id TEXT,manifest TEXT,content TEXT,content_hash TEXT);
CREATE TRIGGER IF NOT EXISTS reports_no_update BEFORE UPDATE ON reports BEGIN SELECT RAISE(ABORT,'reports are immutable'); END;
CREATE TRIGGER IF NOT EXISTS reports_no_delete BEFORE DELETE ON reports BEGIN SELECT RAISE(ABORT,'reports are immutable'); END;
CREATE TABLE IF NOT EXISTS locator_healing_events(
 id TEXT PRIMARY KEY,project TEXT NOT NULL,case_id TEXT NOT NULL,step_id TEXT NOT NULL,run_id TEXT,
 failed_locator TEXT NOT NULL,proposed_strategy TEXT NOT NULL,proposed_value TEXT NOT NULL,proposed_reason TEXT NOT NULL,
 confidence REAL NOT NULL,disposition TEXT NOT NULL,page_url TEXT,ancestor_context TEXT,
 status TEXT NOT NULL DEFAULT 'PENDING',created_at INTEGER NOT NULL,
 reviewed_by TEXT,reviewed_at INTEGER,review_decision TEXT,side TEXT NOT NULL DEFAULT 'source');
CREATE TABLE IF NOT EXISTS audit_log(
 id TEXT PRIMARY KEY,project TEXT NOT NULL,actor TEXT NOT NULL,action TEXT NOT NULL,
 target_type TEXT NOT NULL,target_id TEXT NOT NULL,detail TEXT,created_at INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log BEGIN SELECT RAISE(ABORT,'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT,'audit_log is append-only'); END;"""


def _id(prefix):
    return prefix + "-" + uuid.uuid4().hex[:12]


def _json(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"))


class TestManager:
    def __init__(self, path):
        self.path = str(Path(path).resolve())
        if self.path.endswith("portal.db"):
            raise ValueError("portal database is forbidden")
        # WAL lets concurrent readers proceed alongside a writer -- set once here,
        # not per-connection, since it's a durable property of the database file
        # itself. Reduces (does not eliminate) "database is locked" under the
        # BEGIN IMMEDIATE sections in review_healing_event/combine_into_multi_select
        # when multiple reviewers/executors touch the same project concurrently.
        with sqlite3.connect(self.path) as c:
            c.execute("PRAGMA journal_mode=WAL")
        with self.db() as c:
            c.executescript(SCHEMA)
            if "revision" not in {r[1] for r in c.execute("PRAGMA table_info(cases)")}:
                c.execute("ALTER TABLE cases ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
            if "side" not in {r[1] for r in c.execute("PRAGMA table_info(locator_healing_events)")}:
                c.execute("ALTER TABLE locator_healing_events ADD COLUMN side TEXT NOT NULL DEFAULT 'source'")

    def db(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=15000")
        return c

    def create_case(self, project, title, tags=None, flow=None):
        cid = _id("TC")
        with self.db() as c:
            c.execute(
                "INSERT INTO cases VALUES(?,?,?,?,?,?,?)",
                (cid, project, title, _json(sorted(set(tags or []))), _json(flow) if flow else None, "DRAFT", 1),
            )
        return self.case(project, cid)

    def insert_case(self, conn, cid, project, title, tags=None, flow=None):
        """Insert a case in a caller-owned transaction for atomic integrations."""
        conn.execute(
            "INSERT INTO cases VALUES(?,?,?,?,?,?,?)",
            (cid, project, title, _json(sorted(set(tags or []))), _json(flow) if flow else None, "DRAFT", 1),
        )

    def case(self, project, cid):
        with self.db() as c:
            r = c.execute("SELECT * FROM cases WHERE project=? AND id=?", (project, cid)).fetchone()
        if not r:
            raise KeyError("case not found")
        d = dict(r)
        d["tags"] = json.loads(d.pop("tags"))
        d["flow"] = json.loads(d["flow"]) if d["flow"] else None
        return d

    def update_case(self, project, cid, title, tags, flow, expected_revision):
        current = self.case(project, cid)
        if current["status"] != "DRAFT":
            raise ValueError("only draft test cases can be edited")
        with self.db() as c:
            changed = c.execute(
                "UPDATE cases SET title=?,tags=?,flow=?,revision=revision+1 WHERE project=? AND id=? AND revision=?",
                (title, _json(sorted(set(tags or []))), _json(flow), project, cid, expected_revision),
            ).rowcount
        if not changed:
            raise ValueError("draft changed elsewhere; reload before saving")
        return self.case(project, cid)

    def approve_case(self, project, cid, expected_revision):
        current = self.case(project, cid)
        if current["status"] == "READY":
            return current
        if current["status"] != "DRAFT":
            raise ValueError("only draft test cases can be approved")
        flow = current.get("flow") or {}
        steps = flow.get("steps") if isinstance(flow, dict) else None
        if not isinstance(steps, list) or not steps:
            raise ValueError("test case has no executable steps")
        pending = [
            str(step.get("step_id") or "step")
            for step in steps
            if not isinstance(step, dict) or step.get("review_required") is not False
        ]
        if pending:
            raise ValueError("review is still required for: " + ", ".join(pending[:10]))
        tags = [tag for tag in current["tags"] if tag != "status:draft"]
        if "status:ready" not in tags:
            tags.append("status:ready")
        with self.db() as c:
            changed = c.execute(
                "UPDATE cases SET status='READY',tags=?,revision=revision+1 WHERE project=? AND id=? AND status='DRAFT' AND revision=?",
                (_json(sorted(set(tags))), project, cid, expected_revision),
            ).rowcount
        if not changed:
            raise ValueError("draft changed elsewhere; reload before approving")
        return self.case(project, cid)

    def search(self, project, query="", tags=None):
        with self.db() as c:
            rows = c.execute(
                "SELECT * FROM cases WHERE project=? AND lower(title) LIKE ?", (project, "%" + query.lower() + "%")
            ).fetchall()
        wanted = set(tags or [])
        return [self.case(project, r["id"]) for r in rows if wanted.issubset(set(json.loads(r["tags"])))]

    def suites(self, project):
        with self.db() as c:
            rows = c.execute("SELECT * FROM suites WHERE project=? ORDER BY name", (project,)).fetchall()
            result = []
            for row in rows:
                members = c.execute(
                    "SELECT case_id,group_name,seq FROM suite_cases WHERE suite_id=? ORDER BY seq", (row["id"],)
                ).fetchall()
                result.append(
                    {
                        **dict(row),
                        "case_ids": [m["case_id"] for m in members],
                        "groups": {m["case_id"]: m["group_name"] for m in members},
                    }
                )
        return result

    def plans(self, project):
        with self.db() as c:
            rows = c.execute("SELECT * FROM plans WHERE project=? ORDER BY name", (project,)).fetchall()
            result = []
            for row in rows:
                suites = c.execute(
                    "SELECT suite_id FROM plan_suites WHERE plan_id=? ORDER BY seq", (row["id"],)
                ).fetchall()
                result.append({**dict(row), "suite_ids": [item["suite_id"] for item in suites]})
        return result

    def runs(self, project):
        with self.db() as c:
            rows = c.execute("SELECT * FROM runs WHERE project=? ORDER BY rowid DESC", (project,)).fetchall()
        return [
            {**dict(row), "selection": json.loads(row["selection"]), "results": json.loads(row["results"])}
            for row in rows
        ]

    def reports(self, project):
        with self.db() as c:
            rows = c.execute("SELECT * FROM reports WHERE project=? ORDER BY rowid DESC", (project,)).fetchall()
        return [
            {**dict(row), "manifest": json.loads(row["manifest"]), "content": json.loads(row["content"])}
            for row in rows
        ]

    def create_suite(self, project, name, case_ids, groups=None):
        sid = _id("SUITE")
        for cid in case_ids:
            self.case(project, cid)
        with self.db() as c:
            c.execute("INSERT INTO suites VALUES(?,?,?)", (sid, project, name))
            for n, cid in enumerate(case_ids, 1):
                c.execute("INSERT INTO suite_cases VALUES(?,?,?,?)", (sid, cid, (groups or {}).get(cid, "Default"), n))
        return sid

    def create_plan(self, project, name, release, environment, suite_ids):
        pid = _id("PLAN")
        with self.db() as c:
            found = {r[0] for r in c.execute("SELECT id FROM suites WHERE project=?", (project,))}
            if not suite_ids or not set(suite_ids).issubset(found):
                raise ValueError("foreign or missing suite")
            c.execute(
                "INSERT INTO plans(id,project,name,release,environment) VALUES(?,?,?,?,?)",
                (pid, project, name, release, environment),
            )
            for n, sid in enumerate(suite_ids, 1):
                c.execute("INSERT INTO plan_suites VALUES(?,?,?)", (pid, sid, n))
        return pid

    def plan_cases(self, project, pid):
        with self.db() as c:
            rows = c.execute(
                "SELECT DISTINCT sc.case_id FROM plan_suites ps JOIN suites s ON s.id=ps.suite_id JOIN suite_cases sc ON sc.suite_id=s.id WHERE ps.plan_id=? AND s.project=?",
                (pid, project),
            ).fetchall()
        return sorted(r[0] for r in rows)

    def run(self, project, pid, executor, selected=None):
        available = set(self.plan_cases(project, pid))
        chosen = set(selected or available)
        if not chosen or not chosen.issubset(available):
            raise ValueError("invalid selection")
        rid = _id("RUN")
        results = []
        for cid in sorted(chosen):
            try:
                result = executor(self.case(project, cid))
            except Exception as e:
                result = {"status": "ERROR", "message": type(e).__name__}
            results.append({"case_id": cid, **result})
        status = "PASSED" if all(r.get("status") == "PASSED" for r in results) else "FAILED"
        with self.db() as c:
            c.execute(
                "INSERT INTO runs VALUES(?,?,?,?,?,?)",
                (rid, project, pid, status, _json(sorted(chosen)), _json(results)),
            )
        return {"id": rid, "status": status, "results": results}

    def run_case(self, project, cid, executor):
        case = self.case(project, cid)
        rid = _id("RUN")
        if case["status"] != "READY":
            raise ValueError("test case must be approved and READY before execution")
        try:
            result = executor(case)
        except Exception as e:
            result = {"status": "ERROR", "message": type(e).__name__}
        status = result.get("status", "ERROR")
        with self.db() as c:
            c.execute(
                "INSERT INTO runs VALUES(?,?,?,?,?,?)",
                (rid, project, "ADHOC:" + cid, status, _json([cid]), _json([{"case_id": cid, **result}])),
            )
        return {
            "id": rid,
            "status": status,
            "mode": result.get("mode", "UNKNOWN"),
            "results": [{"case_id": cid, **result}],
        }

    def record_healing_event(self, project, case_id, step_id, run_id, proposal, page_url="", ancestor_context=None):
        """Persist one governed healing proposal (from healing.propose_healing).
        disposition RUNTIME_RECOVERY is durably logged even though it only ever
        affected one run in-flight (see browser_agent.py) -- there is always an
        audit trail. REVIEW_REQUIRED lands PENDING for a human to act on via
        review_healing_event(); REJECTED_LOW_CONFIDENCE is logged REJECTED and
        never surfaced for review."""
        status = {
            "RUNTIME_RECOVERY": "AUTO_RUNTIME",
            "REVIEW_REQUIRED": "PENDING",
            "REJECTED_LOW_CONFIDENCE": "REJECTED",
        }.get(proposal.disposition, "PENDING")
        import time as _time

        eid = _id("HEAL")
        side = getattr(proposal, "side", "source")
        with self.db() as c:
            c.execute(
                "INSERT INTO locator_healing_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    eid,
                    project,
                    case_id,
                    step_id,
                    run_id,
                    proposal.failed_locator,
                    proposal.candidate.strategy,
                    proposal.candidate.value,
                    proposal.reason,
                    proposal.confidence,
                    proposal.disposition,
                    page_url,
                    _json(list(ancestor_context or [])),
                    status,
                    int(_time.time()),
                    None,
                    None,
                    None,
                    side,
                ),
            )
        return eid

    def pending_healing_events(self, project):
        with self.db() as c:
            rows = c.execute(
                "SELECT * FROM locator_healing_events WHERE project=? AND status='PENDING' ORDER BY created_at DESC",
                (project,),
            ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["ancestor_context"] = json.loads(d["ancestor_context"]) if d["ancestor_context"] else []
            result.append(d)
        return result

    def review_healing_event(self, project, event_id, reviewer, decision, expected_revision=None):
        """APPROVE appends (never replaces) the healed candidate to the target
        step's locator_candidates -- preserving the original as locator history --
        re-arms that step's review_required, and demotes the case READY->DRAFT if
        needed so a human must explicitly re-run approve_case(). A case can never
        silently return to READY after a healing approval."""
        if decision not in ("APPROVE", "DISMISS"):
            raise ValueError("decision must be APPROVE or DISMISS")
        if decision == "APPROVE" and expected_revision is None:
            raise ValueError("expected_revision is required to approve")
        import time as _time

        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            event = c.execute(
                "SELECT * FROM locator_healing_events WHERE project=? AND id=? AND status='PENDING'",
                (project, event_id),
            ).fetchone()
            if not event:
                raise ValueError("healing event not found or already reviewed")
            if decision == "DISMISS":
                c.execute(
                    "UPDATE locator_healing_events SET status='DISMISSED',reviewed_by=?,reviewed_at=?,review_decision='DISMISS' WHERE id=?",
                    (reviewer, int(_time.time()), event_id),
                )
                return {"event_id": event_id, "status": "DISMISSED"}
            case_row = c.execute("SELECT * FROM cases WHERE project=? AND id=?", (project, event["case_id"])).fetchone()
            if not case_row:
                raise ValueError("case not found")
            if case_row["status"] not in ("DRAFT", "READY"):
                raise ValueError("case is not in an editable state")
            if expected_revision is not None and case_row["revision"] != expected_revision:
                raise ValueError("case changed elsewhere; reload before reviewing")
            flow = json.loads(case_row["flow"])
            steps = flow.get("steps") or []
            target = next((s for s in steps if s.get("step_id") == event["step_id"]), None)
            if target is None:
                raise ValueError("target step no longer exists on this case")
            healed_candidate = {
                "strategy": event["proposed_strategy"],
                "value": event["proposed_value"],
                "stability": 0.0,
                "uniqueness": 0.0,
                "readability": 0.0,
                "reason": "healed: " + event["proposed_reason"],
                "match_count": None,
                "frame_path": target.get("frame_path", ""),
            }
            # Appended at the END -- lowest resolution priority -- so a healed
            # candidate is only ever tried once every original candidate fails, and
            # the original recorded order (the audit trail) is never reordered.
            # side (default 'source' -- every pre-existing row, single-locator
            # actions) picks which of the step's two locator fields gets the healed
            # candidate; only a DRAG_AND_DROP target-side proposal ever writes into
            # target_locator_candidates instead.
            field = "target_locator_candidates" if event["side"] == "target" else "locator_candidates"
            target[field] = list(target.get(field) or []) + [healed_candidate]
            target["review_required"] = True
            tags = [t for t in json.loads(case_row["tags"]) if t != "status:ready"]
            if "status:draft" not in tags:
                tags.append("status:draft")
            c.execute(
                "UPDATE cases SET status=?,tags=?,flow=?,revision=revision+1 WHERE project=? AND id=?",
                ("DRAFT", _json(sorted(set(tags))), _json(flow), project, event["case_id"]),
            )
            c.execute(
                "UPDATE locator_healing_events SET status='APPROVED',reviewed_by=?,reviewed_at=?,review_decision='APPROVE' WHERE id=?",
                (reviewer, int(_time.time()), event_id),
            )
        return {"event_id": event_id, "status": "APPROVED", "case_id": event["case_id"], "case_status": "DRAFT"}

    def combine_into_multi_select(self, project, case_id, step_ids, expected_revision):
        """Merges an ordered, contiguous run of CLICK steps into one MULTI_SELECT
        step. Terminal by design (confirmed with the user): a MULTI_SELECT step
        can never be extended or un-merged in place -- to change a selection,
        delete the step and re-combine from scratch, rather than adding a second,
        incremental-mutation code path. Rejects (never silently drops or
        partially merges) unless: 2+ distinct step_ids, all contiguous in the
        flow's current order, all currently action=='CLICK' -- a MULTI_SELECT
        step anywhere in the selection is rejected too, which is what makes the
        merge terminal. Same demote-READY-to-DRAFT/optimistic-concurrency shape
        as review_healing_event() above. The client-side "which checkboxes look
        selectable" UI is convenience only -- this is the actual enforcement,
        the same principle readiness_errors() already applies to the Run button
        even though the UI also gates it."""
        if len(step_ids) < 2 or len(set(step_ids)) != len(step_ids):
            raise ValueError("combine requires at least two distinct steps")
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            case_row = c.execute("SELECT * FROM cases WHERE project=? AND id=?", (project, case_id)).fetchone()
            if not case_row:
                raise KeyError("case not found")
            if case_row["status"] not in ("DRAFT", "READY"):
                raise ValueError("case is not in an editable state")
            if case_row["revision"] != expected_revision:
                raise ValueError("case changed elsewhere; reload before combining")
            flow = json.loads(case_row["flow"]) if case_row["flow"] else None
            steps = (flow or {}).get("steps") or []
            index_by_id = {s["step_id"]: i for i, s in enumerate(steps)}
            if not set(step_ids).issubset(index_by_id):
                raise ValueError("unknown step_id in selection")
            positions = sorted(index_by_id[sid] for sid in step_ids)
            if positions != list(range(positions[0], positions[-1] + 1)):
                raise ValueError("selected steps must be contiguous")
            selected = [steps[i] for i in positions]
            if any(s.get("action") != "CLICK" for s in selected):
                raise ValueError("only CLICK steps can be combined into a multi-select")
            merged = dict(selected[0])
            merged["action"] = "MULTI_SELECT"
            merged["business_description"] = f"Select {len(selected)} rows"
            merged["additional_targets"] = [s["locator_candidates"] for s in selected[1:]]
            merged["target_locator_candidates"] = []
            merged["review_required"] = True
            merged["source_event_ids"] = [eid for s in selected for eid in (s.get("source_event_ids") or [])]
            new_steps = steps[: positions[0]] + [merged] + steps[positions[-1] + 1 :]
            # Renumbered across the WHOLE flow so FlowDefinition.validate()'s
            # contiguous-sequence invariant holds after the splice -- must happen
            # inside this same transaction, not left to the caller.
            for n, s in enumerate(new_steps, 1):
                s["step_id"] = f"step_{n:03d}"
                s["sequence"] = n
            flow["steps"] = new_steps
            tags = [t for t in json.loads(case_row["tags"]) if t != "status:ready"]
            if "status:draft" not in tags:
                tags.append("status:draft")
            c.execute(
                "UPDATE cases SET status=?,tags=?,flow=?,revision=revision+1 WHERE project=? AND id=?",
                ("DRAFT", _json(sorted(set(tags))), _json(flow), project, case_id),
            )
        return self.case(project, case_id)

    def record_audit_event(self, project, actor, action, target_type, target_id, detail=None):
        """Append-only trail of who did what -- actor must be the authenticated
        identity (auth.py's Actor.name), never a client-supplied string, so this
        is a real accountability record rather than spoofable free text."""
        import time as _time

        eid = _id("AUDIT")
        with self.db() as c:
            c.execute(
                "INSERT INTO audit_log VALUES(?,?,?,?,?,?,?,?)",
                (
                    eid,
                    project,
                    actor,
                    action,
                    target_type,
                    target_id,
                    _json(detail) if detail is not None else None,
                    int(_time.time()),
                ),
            )
        return eid

    def audit_events(self, project, limit=200):
        with self.db() as c:
            rows = c.execute(
                "SELECT * FROM audit_log WHERE project=? ORDER BY created_at DESC LIMIT ?", (project, limit)
            ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["detail"] = json.loads(d["detail"]) if d["detail"] else None
            result.append(d)
        return result

    def publish(self, project, pid, run_ids, approved_by):
        if not run_ids:
            raise ValueError("at least one completed run is required")
        with self.db() as c:
            plan = c.execute("SELECT id FROM plans WHERE project=? AND id=?", (project, pid)).fetchone()
            if not plan:
                raise ValueError("missing or foreign plan")
            rows = c.execute(
                "SELECT * FROM runs WHERE project=? AND plan_id=? AND id IN (%s)" % ",".join("?" * len(run_ids)),
                [project, pid] + run_ids,
            ).fetchall()
        if len(rows) != len(run_ids):
            raise ValueError("missing or foreign run")
        content = {"plan_id": pid, "runs": [dict(r) for r in rows]}
        digest = hashlib.sha256(_json(content).encode()).hexdigest()
        rid = _id("REPORT")
        manifest = {
            "id": rid,
            "project": project,
            "plan_id": pid,
            "run_ids": run_ids,
            "approved_by": approved_by,
            "content_hash": digest,
            "immutable": True,
        }
        with self.db() as c:
            c.execute(
                "INSERT INTO reports VALUES(?,?,?,?,?,?)", (rid, project, pid, _json(manifest), _json(content), digest)
            )
        return {"manifest": manifest, "content": content}
