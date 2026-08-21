#!/usr/bin/env python3
"""
Wave 3 Packet 1A (ADR-076) — KB eligibility dry-run / apply / rollback CLI.

Schema creation (the 3 kb_tc_index columns + kb_review_sync_operations +
kb_eligibility_migration_snapshot) is automatic/additive via init_db() —
but the DATA CLASSIFICATION step here is always an explicit, separate,
manually-invoked action. Never run automatically on app startup.

Usage:
    .venv/bin/python3 scripts/backfill_kb_eligibility.py --dry-run [--module "X" ...]

    .venv/bin/python3 scripts/backfill_kb_eligibility.py \\
        --apply --run-id <id-from-dry-run> --module "Transportation Management"

    .venv/bin/python3 scripts/backfill_kb_eligibility.py --rollback --run-id <id>

--apply requires an explicit --run-id (from a just-reviewed --dry-run) and at
least one explicit --module — there is no blanket "apply to everything"
mode, so a module never silently loses retrieval coverage without a human
naming it. Any module the dry run projects a regression for should be
investigated (or intentionally accepted) before being passed to --apply.
"""
import argparse
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core.kb_eligibility import dry_run_report, apply_backfill, rollback_run  # noqa: E402


def _print_report(report: dict) -> bool:
    """Prints a per-module table; returns True if every module is
    regression-free (projected ELIGIBLE >= current total, i.e. nothing that
    is retrievable today would stop being retrievable once enforced)."""
    all_clear = True
    print(f"{'module':45s} {'total':>6s} {'->ELIG':>7s} {'->QUAR':>7s} {'->PEND':>7s}  regression?")
    for mod, r in sorted(report.items()):
        flag = "YES" if r["regression"] else "no"
        if r["regression"]:
            all_clear = False
        print(f"{mod:45s} {r['current_total']:6d} {r['projected_eligible']:7d} "
              f"{r['projected_quarantined']:7d} {r['projected_pending']:7d}  {flag}")
    return all_clear


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--rollback", action="store_true")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--module", action="append", default=None,
                     help="Restrict to these module(s). Repeatable. --dry-run default: every module. "
                          "--apply requires at least one.")
    args = ap.parse_args()

    if sum([args.dry_run, args.apply, args.rollback]) != 1:
        print("Specify exactly one of --dry-run / --apply / --rollback")
        sys.exit(2)

    if args.rollback:
        if not args.run_id:
            print("--rollback requires --run-id")
            sys.exit(2)
        result = rollback_run(args.run_id)
        print(result)
        sys.exit(0 if result.get("ok") else 1)

    if args.dry_run:
        run_id = args.run_id or f"backfill_{uuid.uuid4().hex[:12]}"
        report = dry_run_report(modules=args.module)
        clear = _print_report(report)
        print(f"\nrun_id: {run_id}  (pass this exact value to --apply)")
        tm = report.get("Transportation Management")
        if tm:
            print(f"\nTransportation Management: {tm['projected_eligible']} eligible / "
                  f"{tm['projected_quarantined']} quarantined / {tm['current_total']} total")
        if not clear:
            print("\nOne or more modules show regression=YES — enforcing eligibility today would "
                  "remove content from retrieval that is currently visible. Investigate why (missing "
                  "review_status/verified_by_human data, or genuinely unreviewed content) before "
                  "including that module in an --apply run.")
        else:
            print("\nAll modules regression-free.")
        sys.exit(0)

    if args.apply:
        if not args.run_id:
            print("--apply requires --run-id from a reviewed --dry-run")
            sys.exit(2)
        if not args.module:
            print("--apply requires at least one --module (no blanket apply)")
            sys.exit(2)

        print("Re-checking dry-run projection for the modules being applied, immediately before writing:")
        before = dry_run_report(modules=args.module)
        _print_report(before)

        result = apply_backfill(args.run_id, args.module)
        print(f"\napply result: {result}")
        if result.get("skipped_entries"):
            print(f"\n{len(result['skipped_entries'])} kb_entry_id(s) skipped due to an unresolved "
                  f"review-sync operation (resolve/cancel it first, then re-run apply): "
                  f"{result['skipped_entries']}")

        after = dry_run_report(modules=args.module)
        exit_code = 0
        for mod in args.module:
            b, a = before.get(mod, {}), after.get(mod, {})
            if b.get("current_total") != a.get("current_total"):
                print(f"UNEXPECTED: {mod} total row count changed "
                      f"({b.get('current_total')} -> {a.get('current_total')}) — a non-destructive "
                      f"backfill should never change total row counts.")
                exit_code = 1
        if exit_code == 0:
            print("\nPost-apply row counts unchanged (non-destructive) for every applied module.")
        else:
            print("\nNon-zero exit — unexpected row-count change detected, see above.")
        sys.exit(exit_code)


if __name__ == "__main__":
    main()
