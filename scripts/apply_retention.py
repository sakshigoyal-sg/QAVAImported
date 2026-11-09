#!/usr/bin/env python3
"""Data retention runner (PRIV-013/014). DRY RUN unless --execute.

    .venv/bin/python3 scripts/apply_retention.py                 # counts only
    .venv/bin/python3 scripts/apply_retention.py --json          # machine-readable
    .venv/bin/python3 scripts/apply_retention.py --execute       # needs RETENTION_ENABLED=true
    .venv/bin/python3 scripts/apply_retention.py --erase-lead someone@example.com [--execute]
    .venv/bin/python3 scripts/apply_retention.py --print-migration-sql
    .venv/bin/python3 scripts/apply_retention.py --print-rollback-sql

Policies are off until their RETENTION_*_DAYS env var is set (see
core/data_retention.py POLICIES). Running --execute against data/portal.db,
and applying the trigger migration, are approval items for Shailesh — see
docs/security/privacy-data-governance-tracker.md. This script never applies
the trigger migration; it only prints it.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import data_retention as dr  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, help="SQLite DB path (default: core.database.DB_PATH)")
    ap.add_argument("--execute", action="store_true", help="actually delete (also needs RETENTION_ENABLED=true)")
    ap.add_argument("--table", action="append", choices=sorted(dr.POLICIES), help="limit to table(s)")
    ap.add_argument("--archive-dir", type=Path, help="audit_log archive directory")
    ap.add_argument("--erase-lead", metavar="EMAIL", help="erase one person's event_leads rows")
    ap.add_argument("--requested-by", default="", help="who asked for the erasure (ticket id)")
    ap.add_argument("--print-migration-sql", action="store_true")
    ap.add_argument("--print-rollback-sql", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.print_migration_sql:
        print(dr.PROPOSED_TRIGGER_MIGRATION_SQL)
        return 0
    if args.print_rollback_sql:
        print(dr.TRIGGER_ROLLBACK_SQL)
        return 0
    try:
        if args.erase_lead:
            report = dr.erase_event_leads(args.erase_lead, args.db, dry_run=not args.execute,
                                          requested_by=args.requested_by)
        else:
            report = dr.run_retention(args.db, dry_run=not args.execute, tables=args.table,
                                      archive_dir=args.archive_dir)
    except dr.RetentionError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True, default=str))
        return 0
    if args.erase_lead:
        print(f"event_leads erasure ({report['status']}): matched={report['matched_rows']} "
              f"deleted={report['deleted_rows']} guard={report['delete_guard']} "
              f"audit_log rows still referencing this email={report['audit_references']}")
        return 0
    mode = "DRY RUN" if report["dry_run"] else "EXECUTE"
    print(f"Retention {mode} (RETENTION_ENABLED={'true' if report['enabled'] else 'false'}) on {report['db']}")
    for table, e in report["tables"].items():
        bits = [f"{table:26s}", e.get("status", "?")]
        for k in ("total_rows", "eligible_rows", "deleted_rows", "days", "delete_guard"):
            if k in e:
                bits.append(f"{k}={e[k]}")
        if e.get("would_be_blocked_by_trigger"):
            bits.append("(would be blocked by append-only trigger)")
        print("  " + "  ".join(str(b) for b in bits))
    return 0


if __name__ == "__main__":
    try:  # only when run as a script, so importing main() in tests never touches os.environ
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except Exception:  # dotenv optional
        pass
    sys.exit(main())
