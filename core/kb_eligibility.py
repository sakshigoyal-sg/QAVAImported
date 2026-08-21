"""
Wave 3 Packet 1A (ADR-076) — KB eligibility lifecycle.

Fail-closed retrieval gating for kb_tc_index content: a generic governed
override mechanism, a durable review<->index synchronization operation log
(so a crash between the KB JSON write and the SQLite index write can never
silently re-expose rejected content), and reconciliation.

CANONICAL RULE: kb_tc_index.eligibility_status is written ONLY by the
functions in this module (sync_eligibility_for_kb_entry / force_quarantine /
reconcile / apply_backfill / rollback_run). No other module writes that
column directly — enforced by convention and checked by a regression test
(tests/test_kb_eligibility_policy.py::test_no_direct_eligibility_writes).

State machine:
    PENDING_REVIEW  — schema default, every new/unsynced row
        -> ELIGIBLE     only via Layer A (backing KB entry review_status=
                         'approved' AND verified_by_human=true, no override
                         downgrades it) — NEVER via an override
        -> QUARANTINED  Layer A: rejected / missing backing entry, OR an
                         active governed override, OR an unresolved REJECT
                         operation (forces QUARANTINED regardless of what
                         KB JSON currently says — this is the fix for the
                         "reconciliation re-promotes a rejected entry from
                         stale JSON" failure mode)

An expired override does NOT fall through to Layer A automatically — it
forces PENDING_REVIEW ('override_expired_re_review_required') until an
explicit, audited human re-review via clear_expired_override_and_reevaluate().

Retrieval fail-closed mechanism (core/database.py): `WHERE eligibility_status
= 'ELIGIBLE'` — an explicit allow-list, so any null/unknown/future value is
excluded automatically, gated behind settings.enforce_kb_eligibility.
"""
import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from core.repository import DatabaseDomain, router as _repo

logger = logging.getLogger(__name__)

VALID_STATUSES = {"PENDING_REVIEW", "ELIGIBLE", "QUARANTINED"}

OVERRIDES_FILE = Path(__file__).parent.parent / "data" / "kb_eligibility_overrides.json"


def _conn():
    c = _repo.connection_sync(DatabaseDomain.KNOWLEDGE)
    c.row_factory = sqlite3.Row
    return c


def _actor_user_id(actor) -> int:
    """audit_log()'s user_id field is typed int; actor here may be a real
    reviewer id (int/str-of-int) or a system label ('system', 'backfill_cli',
    'reconcile_cli') — the raw actor value always also goes into metadata,
    so nothing is lost either way."""
    try:
        return int(actor)
    except (TypeError, ValueError):
        return 0


def _audit(event_name: str, kb_entry_id, old_status, new_status, reason, source,
           actor, run_id=None, outcome="applied", error=None, tc_index_ids=None) -> None:
    try:
        from core.audit import audit_log, AuditEvent
        ev = getattr(AuditEvent, event_name)
        audit_log(
            ev,
            user_id=_actor_user_id(actor),
            project_id="",  # KB content is global — no project scope applies
            resource_id=str(kb_entry_id or run_id or ""),
            metadata={
                "tc_index_ids": tc_index_ids or [],
                "old_status": old_status,
                "new_status": new_status,
                "reason": reason,
                "source": source,
                "run_id": run_id,
                "outcome": outcome,
                "error": error,
                "actor": str(actor),
            },
        )
    except Exception as e:  # never let an audit-write failure break eligibility logic
        logger.warning("kb_eligibility audit write failed (%s): %s", event_name, e)


# ── Layer A — general, module-agnostic policy ────────────────────────────────

def _find_backing_kb_json(kb_entry_id: str) -> Optional[dict]:
    """Same glob-by-prefix lookup as core/knowledge_base.py::_entry_trust(),
    reimplemented locally (not imported) to avoid a core.knowledge_base <->
    core.kb_eligibility import cycle — core.knowledge_base calls into this
    module from approve_entry/reject_entry. Also scans
    knowledge_base/design_references/ (core/kb_design_references.py) so a
    design-reference entry's review_status='PENDING_REVIEW' is found and
    stays stably PENDING_REVIEW under reconcile() — if this directory were
    NOT scanned, Layer A would treat every design-reference row as "no
    backing entry" and flip it to QUARANTINED on the next reconciliation."""
    from core.knowledge_base import SUBDIR_TG, SUBDIR_IA, SUBDIR_VA, SUBDIR_TR
    from core.kb_design_references import SUBDIR_DR
    if not kb_entry_id:
        return None
    prefix = kb_entry_id[:8]
    for subdir in (SUBDIR_TG, SUBDIR_IA, SUBDIR_VA, SUBDIR_TR, SUBDIR_DR):
        if not subdir.exists():
            continue
        try:
            for f in subdir.glob(f"kb_{prefix}_*.json"):
                try:
                    data = json.loads(f.read_text())
                    if data.get("kb_id") == kb_entry_id:
                        return data
                except Exception:
                    continue
        except Exception:
            continue
    return None


def compute_layer_a(kb_entry_id: str, source_filename_hint: str = "") -> tuple:
    """(status, reason) from Layer A alone — no overrides. source_filename_hint
    is used ONLY to pick a more specific reason label when there's no backing
    entry (e.g. 'starter_library_unreviewed' vs. the generic
    'no_backing_kb_entry') — it never determines the branch itself, per the
    rule that filename must not be the sole quarantine mechanism."""
    data = _find_backing_kb_json(kb_entry_id)
    if data is None:
        reason = ("starter_library_unreviewed"
                  if (source_filename_hint or "").startswith("starter_library:")
                  else "no_backing_kb_entry")
        return "QUARANTINED", reason
    review_status = data.get("review_status")
    verified = bool(data.get("verified_by_human"))
    if review_status == "rejected":
        return "QUARANTINED", "kb_review_rejected"
    if review_status == "approved" and verified:
        return "ELIGIBLE", "kb_review_approved"
    return "PENDING_REVIEW", "awaiting_review"


# ── Layer B — generic, governed overrides ────────────────────────────────────

def _load_overrides() -> dict:
    if not OVERRIDES_FILE.exists():
        return {}
    try:
        data = json.loads(OVERRIDES_FILE.read_text())
    except Exception as e:
        logger.warning("%s unreadable, ignoring all overrides: %s", OVERRIDES_FILE, e)
        return {}
    out = {}
    for o in data.get("overrides", []):
        kid = o.get("kb_entry_id")
        status = o.get("status")
        if not kid or not status:
            continue
        if status == "ELIGIBLE":
            logger.error(
                "%s: entry %s attempts status=ELIGIBLE — overrides may only "
                "downgrade eligibility (promotion requires normal KB review); "
                "ignoring this override entirely.", OVERRIDES_FILE, kid
            )
            continue
        if status not in VALID_STATUSES:
            logger.error("%s: entry %s has invalid status %r — ignoring.", OVERRIDES_FILE, kid, status)
            continue
        out[kid] = o
    return out


def _override_expired(o: dict) -> bool:
    exp = o.get("expires_at")
    if not exp:
        return False
    try:
        exp_dt = datetime.fromisoformat(str(exp).replace("Z", "+00:00"))
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) > exp_dt
    except Exception:
        return False


def _apply_override(status: str, reason: str, kb_entry_id: str) -> tuple:
    """Applies Layer B on top of a Layer A (status, reason) result."""
    o = _load_overrides().get(kb_entry_id)
    if o is None:
        return status, reason
    if _override_expired(o):
        return "PENDING_REVIEW", "override_expired_re_review_required"
    return o["status"], (o.get("reason") or "override_applied")


def compute_eligibility(kb_entry_id: str, source_filename_hint: str = "") -> tuple:
    """Full policy: Layer A + Layer B. Does NOT consider unresolved review-
    sync operations — that check lives in sync_eligibility_for_kb_entry(),
    since it needs the operations table, not just static policy."""
    status, reason = compute_layer_a(kb_entry_id, source_filename_hint)
    return _apply_override(status, reason, kb_entry_id)


# ── Durable review-sync operations (kb_review_sync_operations) ──────────────

def create_operation(kb_entry_id: str, operation_type: str, requested_by) -> str:
    """Create (or reuse) a PENDING/FAILED operation of this type for this
    entry — reusing keeps retry_count meaningful across retries of the same
    logical operation instead of accumulating duplicate rows."""
    conn = _conn()
    try:
        existing = conn.execute(
            "SELECT operation_id FROM kb_review_sync_operations "
            "WHERE kb_entry_id=? AND operation_type=? AND state IN ('PENDING','FAILED') "
            "ORDER BY requested_at DESC LIMIT 1",
            (kb_entry_id, operation_type),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE kb_review_sync_operations SET state='PENDING', requested_by=?, "
                "requested_at=datetime('now') WHERE operation_id=?",
                (str(requested_by), existing["operation_id"]),
            )
            conn.commit()
            return existing["operation_id"]
        op_id = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO kb_review_sync_operations "
            "(operation_id, kb_entry_id, operation_type, state, requested_by) "
            "VALUES (?,?,?,'PENDING',?)",
            (op_id, kb_entry_id, operation_type, str(requested_by)),
        )
        conn.commit()
        return op_id
    finally:
        conn.close()


def mark_operation_completed(operation_id: str) -> None:
    if not operation_id:
        return
    conn = _conn()
    try:
        conn.execute(
            "UPDATE kb_review_sync_operations SET state='COMPLETED', completed_at=datetime('now') "
            "WHERE operation_id=?", (operation_id,),
        )
        conn.commit()
    finally:
        conn.close()


def mark_operation_failed(operation_id: str, error: str) -> None:
    if not operation_id:
        return
    conn = _conn()
    try:
        conn.execute(
            "UPDATE kb_review_sync_operations SET state='FAILED', last_error=?, "
            "retry_count = retry_count + 1 WHERE operation_id=?",
            (str(error)[:500], operation_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_unresolved_operation(kb_entry_id: str, operation_type: str) -> Optional[dict]:
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT * FROM kb_review_sync_operations WHERE kb_entry_id=? AND operation_type=? "
            "AND state IN ('PENDING','FAILED') ORDER BY requested_at DESC LIMIT 1",
            (kb_entry_id, operation_type),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# ── Canonical eligibility writes ─────────────────────────────────────────────

def sync_eligibility_for_kb_entry(kb_entry_id: str, actor="system", source="kb_review_sync") -> dict:
    """The canonical operation. Idempotent: computes eligibility (Layer A +
    B), UNLESS an unresolved REJECT operation exists — in which case it
    forces QUARANTINED without consulting KB JSON at all (a stale 'still
    approved' JSON can never re-promote a rejected entry). Diffs against
    current index rows, writes only what changed, audits every real
    transition. Never raises — always returns a result dict."""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id, eligibility_status, eligibility_reason, source_filename "
            "FROM kb_tc_index WHERE kb_entry_id=?", (kb_entry_id,)
        ).fetchall()
        if not rows:
            return {"ok": True, "kb_entry_id": kb_entry_id, "rows_updated": 0,
                     "rows_unchanged": 0, "status": None, "reason": "no_indexed_rows", "error": None}

        unresolved_reject = get_unresolved_operation(kb_entry_id, "REJECT")
        if unresolved_reject:
            status, reason = "QUARANTINED", "unresolved_rejection"
        else:
            hint = rows[0]["source_filename"] or ""
            status, reason = compute_eligibility(kb_entry_id, source_filename_hint=hint)

        changed_ids = [r["id"] for r in rows
                       if r["eligibility_status"] != status or (r["eligibility_reason"] or "") != (reason or "")]
        unchanged = len(rows) - len(changed_ids)

        if changed_ids:
            qmarks = ",".join("?" * len(changed_ids))
            conn.execute(
                f"UPDATE kb_tc_index SET eligibility_status=?, eligibility_reason=?, "
                f"eligibility_synced_at=datetime('now') WHERE id IN ({qmarks})",
                (status, reason, *changed_ids),
            )
            conn.commit()
            _audit("KB_ELIGIBILITY_SYNC", kb_entry_id, None, status, reason, source, actor,
                   tc_index_ids=changed_ids)

        return {"ok": True, "kb_entry_id": kb_entry_id, "rows_updated": len(changed_ids),
                "rows_unchanged": unchanged, "status": status, "reason": reason, "error": None}
    except Exception as e:
        logger.warning("sync_eligibility_for_kb_entry(%s) failed: %s", kb_entry_id, e)
        _audit("KB_ELIGIBILITY_SYNC_FAILED", kb_entry_id, None, None, None, source, actor,
               outcome="failed", error=str(e))
        return {"ok": False, "kb_entry_id": kb_entry_id, "rows_updated": 0, "rows_unchanged": 0,
                "status": None, "reason": None, "error": str(e)}
    finally:
        conn.close()


def force_quarantine(kb_entry_id: str, reason: str, actor="system", source="kb_review_sync") -> dict:
    """Unconditional write — used only by the rejection flow's 'quarantine
    first' step, deliberately independent of what KB JSON currently says
    (rejection's safe failure direction is 'hide first, verify later')."""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id, eligibility_status FROM kb_tc_index WHERE kb_entry_id=?", (kb_entry_id,)
        ).fetchall()
        changed_ids = [r["id"] for r in rows if r["eligibility_status"] != "QUARANTINED"]
        if changed_ids:
            qmarks = ",".join("?" * len(changed_ids))
            conn.execute(
                f"UPDATE kb_tc_index SET eligibility_status='QUARANTINED', eligibility_reason=?, "
                f"eligibility_synced_at=datetime('now') WHERE id IN ({qmarks})",
                (reason, *changed_ids),
            )
            conn.commit()
            _audit("KB_ELIGIBILITY_SYNC", kb_entry_id, None, "QUARANTINED", reason, source, actor,
                   tc_index_ids=changed_ids)
        return {"ok": True, "kb_entry_id": kb_entry_id, "rows_updated": len(changed_ids), "error": None}
    except Exception as e:
        logger.warning("force_quarantine(%s) failed: %s", kb_entry_id, e)
        return {"ok": False, "kb_entry_id": kb_entry_id, "rows_updated": 0, "error": str(e)}
    finally:
        conn.close()


def reconcile(module: Optional[str] = None, actor="system") -> dict:
    """Idempotent drift repair over every kb_entry_id in scope, via the same
    sync_eligibility_for_kb_entry() used everywhere else — reconciliation
    and live sync are the same code path, so they can never diverge."""
    conn = _conn()
    try:
        if module:
            entries = [r["kb_entry_id"] for r in conn.execute(
                "SELECT DISTINCT kb_entry_id FROM kb_tc_index WHERE module=?", (module,)
            ).fetchall()]
        else:
            entries = [r["kb_entry_id"] for r in conn.execute(
                "SELECT DISTINCT kb_entry_id FROM kb_tc_index"
            ).fetchall()]
    finally:
        conn.close()

    checked = drifted = repaired = still_failed = 0
    for kid in entries:
        checked += 1
        result = sync_eligibility_for_kb_entry(kid, actor=actor, source="reconciliation")
        if not result["ok"]:
            still_failed += 1
            continue
        if result["rows_updated"] > 0:
            drifted += 1
            repaired += 1
    report = {"checked": checked, "drifted": drifted, "repaired": repaired, "still_failed": still_failed}
    _audit("KB_ELIGIBILITY_RECONCILE", None, None, None, json.dumps(report), "reconciliation", actor)
    return report


def clear_expired_override_and_reevaluate(kb_entry_id: str, actor) -> dict:
    """Explicit, audited human action — the only path back to eligibility
    for an entry stuck at PENDING_REVIEW/override_expired_re_review_required.
    Note: this does not edit data/kb_eligibility_overrides.json itself (a
    separate, out-of-band governed data change) — if the override entry is
    still present and still expired, the very next sync/reconcile will
    re-apply the same 'override_expired' result. The JSON edit is the
    durable decision; this call is the audited, immediate re-evaluation."""
    result = sync_eligibility_for_kb_entry(kb_entry_id, actor=actor, source="override")
    _audit("KB_ELIGIBILITY_OVERRIDE_EXPIRED", kb_entry_id, None, result.get("status"),
           result.get("reason"), "override", actor)
    return result


# ── Module-scoped enforcement (governed, canonical module matching) ─────────

_MODULE_REGISTRY_PATH = Path(__file__).parent.parent / "data" / "oracle_module_registry.json"
_MODULE_REGISTRY_CACHE: Optional[dict] = None


def _load_module_registry() -> dict:
    global _MODULE_REGISTRY_CACHE
    if _MODULE_REGISTRY_CACHE is None:
        try:
            _MODULE_REGISTRY_CACHE = json.loads(_MODULE_REGISTRY_PATH.read_text())
        except Exception as e:
            logger.warning("%s unreadable, module-name resolution degraded: %s", _MODULE_REGISTRY_PATH, e)
            _MODULE_REGISTRY_CACHE = {}
    return _MODULE_REGISTRY_CACHE


def resolve_canonical_module(raw: str) -> str:
    """Resolve any module string (canonical name, known alias, or mixed
    case) to its canonical registry name via data/oracle_module_registry.json
    — the same alias_index this repo already uses elsewhere. Never invents a
    name: an unresolvable string is returned stripped-but-unchanged, so an
    operator typo in KB_ELIGIBILITY_ENFORCED_MODULES fails visibly (matches
    nothing, enforces nothing) rather than silently matching the wrong module."""
    if not raw:
        return raw
    reg = _load_module_registry()
    raw_stripped = raw.strip()
    for name in reg.get("modules", {}):
        if name.lower() == raw_stripped.lower():
            return name
    alias_hit = reg.get("alias_index", {}).get(raw_stripped.lower())
    if alias_hit:
        return alias_hit
    return raw_stripped


def _module_name_variants(canonical_module: str) -> set:
    """canonical name + every known alias that maps to it, all lowercased —
    a casing/alias-safe match set for SQL (kb_tc_index.module is free text
    written at indexing time, not guaranteed to already be canonical)."""
    reg = _load_module_registry()
    variants = {canonical_module.lower()}
    for alias, target in reg.get("alias_index", {}).items():
        if target == canonical_module:
            variants.add(alias.lower())
    return variants


def get_enforced_modules() -> set:
    """Canonicalized set of modules under module-scoped enforcement, read
    fresh from settings each call (cheap — a handful of strings) so a
    monkeypatched/updated setting is always honored immediately."""
    from core.settings import settings
    raw_list = getattr(settings, "kb_eligibility_enforced_modules", None) or []
    return {resolve_canonical_module(m) for m in raw_list if m and m.strip()}


def eligibility_sql_filter() -> tuple:
    """The single source of truth every gated retrieval function in
    core/database.py calls. Returns (sql_fragment, params) — fragment
    starts with ' AND ' (empty string if nothing should be filtered), to be
    appended directly after the query's existing WHERE clause.

    Precedence:
      1. Global enforcement (settings.enforce_kb_eligibility): every row
         must be eligibility_status='ELIGIBLE', regardless of module.
      2. Module-scoped enforcement (settings.kb_eligibility_enforced_modules,
         non-empty): a row belonging to an enforced module must be
         ELIGIBLE; every other row is unaffected — existing behavior is
         preserved for every module not explicitly listed. Per-row
         conditional, so this correctly handles cross-module/no-module
         queries (the <5-rows widen fallback, feature-tag lookup) too, not
         just single-module-scoped ones.
      3. Neither: no filtering (Stage A, fully inert — today's behavior).
    """
    from core.settings import settings
    if getattr(settings, "enforce_kb_eligibility", False):
        return " AND eligibility_status='ELIGIBLE'", []

    enforced = get_enforced_modules()
    if not enforced:
        return "", []

    all_variants: set = set()
    for m in enforced:
        all_variants |= _module_name_variants(m)
    if not all_variants:
        return "", []
    qmarks = ",".join("?" * len(all_variants))
    frag = f" AND (LOWER(module) NOT IN ({qmarks}) OR eligibility_status='ELIGIBLE')"
    return frag, list(all_variants)


def check_module_eligibility_readiness(module: str) -> dict:
    """Same fail-closed readiness semantics as check_eligibility_readiness(),
    scoped to one module (canonical-name + alias matched). The gate for
    enabling that module in KB_ELIGIBILITY_ENFORCED_MODULES.

    content_class='DESIGN_REFERENCE' rows (core/kb_design_references.py) are
    excluded from this count. They are permanently eligibility_status=
    'PENDING_REVIEW' by design — that field is never intended to become
    ELIGIBLE for this content class, since design-reference material is
    reviewed/consumed through its own dedicated surfaces, not the
    eligibility approval workflow. Counting them here would mean the design
    library's mere presence could flip an already-ready, actively-enforced
    module back to not-ready and trip the fail-closed startup gate in
    app.py's lifespan() — a readiness regression caused by content that was
    never meant to participate in eligibility readiness at all."""
    canonical = resolve_canonical_module(module)
    variants = _module_name_variants(canonical)
    conn = _conn()
    try:
        qmarks = ",".join("?" * len(variants))
        clause = (
            f"LOWER(module) IN ({qmarks}) AND ("
            f"eligibility_status='PENDING_REVIEW' OR eligibility_status IS NULL "
            f"OR eligibility_status NOT IN ('PENDING_REVIEW','ELIGIBLE','QUARANTINED')"
            f") AND (content_class IS NULL OR content_class <> 'DESIGN_REFERENCE')"
        )
        total = conn.execute(f"SELECT COUNT(*) c FROM kb_tc_index WHERE {clause}", list(variants)).fetchone()["c"]
        return {"module": canonical, "ready": total == 0, "pending_review_count": total}
    finally:
        conn.close()


# ── Readiness gate (two-stage rollout) ───────────────────────────────────────

def check_eligibility_readiness() -> dict:
    """ready=True only when zero rows anywhere in kb_tc_index are
    PENDING_REVIEW or carry a null/unrecognized status — the hard gate for
    enabling ENFORCE_KB_ELIGIBILITY. Excludes content_class='DESIGN_REFERENCE'
    rows for the same reason as check_module_eligibility_readiness() above —
    they are permanently PENDING_REVIEW by design and must never affect
    eligibility readiness."""
    conn = _conn()
    try:
        clause = ("(eligibility_status='PENDING_REVIEW' OR eligibility_status IS NULL "
                  "OR eligibility_status NOT IN ('PENDING_REVIEW','ELIGIBLE','QUARANTINED')) "
                  "AND (content_class IS NULL OR content_class <> 'DESIGN_REFERENCE')")
        total = conn.execute(f"SELECT COUNT(*) c FROM kb_tc_index WHERE {clause}").fetchone()["c"]
        by_module = conn.execute(
            f"SELECT module, COUNT(*) c FROM kb_tc_index WHERE {clause} GROUP BY module"
        ).fetchall()
        return {"ready": total == 0, "pending_review_count": total,
                "pending_by_module": {r["module"]: r["c"] for r in by_module}}
    finally:
        conn.close()


# ── Migration-run snapshot + exact rollback ──────────────────────────────────

def snapshot_rows(run_id: str, tc_index_ids: list) -> None:
    if not tc_index_ids:
        return
    conn = _conn()
    try:
        qmarks = ",".join("?" * len(tc_index_ids))
        rows = conn.execute(
            f"SELECT id, eligibility_status, eligibility_reason FROM kb_tc_index WHERE id IN ({qmarks})",
            tc_index_ids,
        ).fetchall()
        conn.executemany(
            "INSERT INTO kb_eligibility_migration_snapshot (run_id, tc_index_id, old_status, old_reason) "
            "VALUES (?,?,?,?)",
            [(run_id, r["id"], r["eligibility_status"], r["eligibility_reason"]) for r in rows],
        )
        conn.commit()
    finally:
        conn.close()


def rollback_run(run_id: str, actor="system") -> dict:
    """Restores the EXACT pre-change per-row values captured for this run_id
    — never a blanket 'set everything ELIGIBLE', which could re-expose
    rejected/unreviewed content."""
    conn = _conn()
    try:
        snap_rows = conn.execute(
            "SELECT tc_index_id, old_status, old_reason FROM kb_eligibility_migration_snapshot WHERE run_id=?",
            (run_id,),
        ).fetchall()
        if not snap_rows:
            return {"ok": False, "restored": 0, "error": f"no snapshot rows found for run_id={run_id}"}
        for r in snap_rows:
            conn.execute(
                "UPDATE kb_tc_index SET eligibility_status=?, eligibility_reason=?, "
                "eligibility_synced_at=datetime('now') WHERE id=?",
                (r["old_status"], r["old_reason"], r["tc_index_id"]),
            )
        conn.commit()
        _audit("KB_ELIGIBILITY_ROLLBACK", None, None, None, f"rollback of run {run_id}", "rollback", actor,
               run_id=run_id, tc_index_ids=[r["tc_index_id"] for r in snap_rows])
        return {"ok": True, "restored": len(snap_rows)}
    except Exception as e:
        return {"ok": False, "restored": 0, "error": str(e)}
    finally:
        conn.close()


# ── Dry-run / apply reporting (used by scripts/backfill_kb_eligibility.py) ──

def dry_run_report(modules: Optional[list] = None) -> dict:
    """Read-only. Per-module projected classification, compared against
    TODAY's actual retrieval visibility (current_total — since nothing is
    filtered yet, every row is currently retrievable regardless of its
    eligibility_status). regression=True means enforcement would remove
    rows from that module's retrieval that are visible today."""
    conn = _conn()
    try:
        if modules:
            scope = modules
        else:
            scope = [r["module"] for r in conn.execute("SELECT DISTINCT module FROM kb_tc_index").fetchall()]
    finally:
        conn.close()

    report = {}
    for mod in scope:
        conn = _conn()
        try:
            rows = conn.execute(
                "SELECT kb_entry_id, source_filename FROM kb_tc_index WHERE module=?", (mod,)
            ).fetchall()
        finally:
            conn.close()
        current_total = len(rows)
        hint_by_entry = {}
        for r in rows:
            hint_by_entry.setdefault(r["kb_entry_id"], r["source_filename"] or "")

        proj_eligible = proj_quarantined = proj_pending = 0
        status_by_entry = {}
        for kid, hint in hint_by_entry.items():
            status, _reason = compute_eligibility(kid, source_filename_hint=hint)
            status_by_entry[kid] = status
        for r in rows:
            s = status_by_entry.get(r["kb_entry_id"], "PENDING_REVIEW")
            if s == "ELIGIBLE":
                proj_eligible += 1
            elif s == "QUARANTINED":
                proj_quarantined += 1
            else:
                proj_pending += 1

        report[mod] = {
            "current_total": current_total,
            "projected_eligible": proj_eligible,
            "projected_quarantined": proj_quarantined,
            "projected_pending": proj_pending,
            "regression": proj_eligible < current_total,
        }
    return report


def apply_backfill(run_id: str, modules: list, actor="system") -> dict:
    """Applies the projected classification for exactly the given modules.
    Snapshots every row before changing it. Skips (and reports) any
    kb_entry_id with an unresolved review-sync operation rather than
    resolving it from possibly-stale JSON."""
    results = {"modules": {}, "skipped_entries": []}
    for mod in modules:
        conn = _conn()
        try:
            rows = conn.execute(
                "SELECT id, kb_entry_id FROM kb_tc_index WHERE module=?", (mod,)
            ).fetchall()
        finally:
            conn.close()
        ids_by_entry = {}
        for r in rows:
            ids_by_entry.setdefault(r["kb_entry_id"], []).append(r["id"])

        updated = 0
        for kid, ids in ids_by_entry.items():
            if get_unresolved_operation(kid, "REJECT") or get_unresolved_operation(kid, "APPROVE"):
                results["skipped_entries"].append(kid)
                continue
            snapshot_rows(run_id, ids)
            r = sync_eligibility_for_kb_entry(kid, actor=actor, source="backfill")
            updated += r["rows_updated"]
        results["modules"][mod] = {"rows_touched": updated}
    _audit("KB_ELIGIBILITY_BACKFILL", None, None, None, f"apply run {run_id} modules={modules}",
           "backfill", actor, run_id=run_id)
    return results
