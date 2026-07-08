"""
KB Review Agent — weekly rule-based health review of the test-case knowledge base.

Runs every week (APScheduler cron, registered in the ingestion scheduler) and:
  1. Flags EXPIRED entries (past expires_at) and STALE entries (>90 days old,
     never used, never human-verified)
  2. Flags LOW-QUALITY test cases (placeholder names, <2 steps, missing
     expected results — same gate as the retrieval index)
  3. Finds DUPLICATE test cases inside the live KB (exact-name collisions
     across different entries)
  4. Reminds about PENDING review-queue entries older than 7 days

Output: markdown report in outputs/kb_review/ + one-line summary in the log.
Read-only by design — the agent never deletes or modifies KB entries itself;
cleanup decisions stay with the SME.
"""
import json
import logging
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

_REPORT_DIR = Path(__file__).parent.parent / "outputs" / "kb_review"
_STALE_DAYS = 90
_PENDING_REMINDER_DAYS = 7


def _parse_iso(value: str):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def run_weekly_kb_review() -> dict:
    """Scan the KB, build the health report, write it to outputs/kb_review/."""
    from core.knowledge_base import KnowledgeBase, SUBDIR_RQ

    kb = KnowledgeBase()
    now = datetime.now(timezone.utc)
    entries = kb._load_all("test_generation")

    expired, stale, low_quality, name_index = [], [], [], defaultdict(list)

    try:
        from core.database import _is_quality_tc
    except ImportError:
        def _is_quality_tc(tc):  # type: ignore[misc]
            return True

    for entry in entries:
        kb_id = entry.get("kb_id", "")[:8]
        meta = entry.get("meta", {})
        label = f"{meta.get('module', '?')}/{meta.get('oracle_release', '?')} ({kb_id})"

        exp = _parse_iso(entry.get("expires_at", ""))
        created = _parse_iso(entry.get("created_at", ""))
        if exp and exp < now:
            expired.append(label)
        elif (created and (now - created).days > _STALE_DAYS
              and not entry.get("usage_count") and not entry.get("verified_by_human")):
            stale.append(label)

        for tc in entry.get("test_cases", []):
            tc_name = tc.get("tc_name", "")
            if tc_name:
                name_index[tc_name.strip().lower()].append(label)
            if not _is_quality_tc(tc):
                low_quality.append(f"{label}: \"{(tc_name or '(unnamed)')[:70]}\"")

    duplicates = [
        f"\"{name[:70]}\" appears in {len(labels)} entries: {', '.join(sorted(set(labels))[:4])}"
        for name, labels in name_index.items() if len(set(labels)) > 1
    ]

    # Pending review-queue reminders
    pending_old = []
    if SUBDIR_RQ.exists():
        for f in SUBDIR_RQ.glob("*.json"):
            try:
                data = json.loads(f.read_text())
            except Exception:
                continue
            if data.get("review_status") != "pending":
                continue
            created = _parse_iso(data.get("created_at", ""))
            if created and (now - created).days >= _PENDING_REMINDER_DAYS:
                pending_old.append(
                    f"{data.get('meta', {}).get('module', '?')} — "
                    f"{len(data.get('test_cases', []))} cases waiting since {created.date()}"
                )

    stats = {
        "run_at": now.isoformat(),
        "entries_scanned": len(entries),
        "expired": len(expired),
        "stale": len(stale),
        "low_quality_cases": len(low_quality),
        "duplicate_names": len(duplicates),
        "pending_reviews_overdue": len(pending_old),
    }

    # ── Markdown report ──────────────────────────────────────────────────────
    def _section(title, items, empty_note):
        if not items:
            return f"## {title}\n\n{empty_note}\n"
        lines = "\n".join(f"- {i}" for i in items[:50])
        more = f"\n- ...and {len(items) - 50} more" if len(items) > 50 else ""
        return f"## {title} ({len(items)})\n\n{lines}{more}\n"

    report = "\n".join([
        f"# Knowledge Base Weekly Review — {now.date()}",
        "",
        f"Scanned **{len(entries)}** test-generation entries.",
        "",
        _section("Expired entries (past expires_at — refresh or re-verify)",
                 expired, "None — all entries within their validity window."),
        _section(f"Stale entries (>{_STALE_DAYS} days, unused, unverified)",
                 stale, "None."),
        _section("Low-quality test cases (placeholder names / missing steps or expected results)",
                 low_quality, "None — all cases meet the quality gate."),
        _section("Duplicate test-case names across entries (consolidate or delete)",
                 duplicates, "None — no cross-entry name collisions."),
        _section(f"Review queue: pending longer than {_PENDING_REMINDER_DAYS} days (SME action needed)",
                 pending_old, "None — review queue is current."),
        "---",
        "*Generated by KB Review Agent. Read-only: no entries were modified. "
        "Use the Knowledge Base page (Review Queue / entry delete) to act on findings.*",
    ])

    _REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = _REPORT_DIR / f"kb_review_{now.strftime('%Y%m%d')}.md"
    report_path.write_text(report)
    stats["report_path"] = str(report_path)

    logger.info(
        "[KBReviewAgent] Weekly review: %d entries — %d expired, %d stale, "
        "%d low-quality cases, %d duplicate names, %d overdue reviews → %s",
        len(entries), len(expired), len(stale), len(low_quality),
        len(duplicates), len(pending_old), report_path.name,
    )
    return stats
