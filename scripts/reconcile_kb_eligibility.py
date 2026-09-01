#!/usr/bin/env python3
"""
Wave 3 Packet 1A (ADR-076) — manual/on-demand reconciliation over
core/kb_eligibility.py::reconcile(). Not yet wired to a scheduler (built,
not scheduled — same posture as core/durable_jobs.py's CLAIM_SQL, which was
built ahead of a future multi-worker deployment); run this by hand, or wire
it to a cron once there's an operational need.

Usage:
    .venv/bin/python3 scripts/reconcile_kb_eligibility.py [--module "X"]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core.kb_eligibility import reconcile  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", default=None, help="Restrict to one module. Default: every module.")
    args = ap.parse_args()
    result = reconcile(module=args.module, actor="reconcile_cli")
    print(result)


if __name__ == "__main__":
    main()
