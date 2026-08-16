#!/usr/bin/env python3
"""
Provision one authorized sender for /api/webhooks/execution.

Wave 0 / Packet 0.1 v2 (ADR-047): each webhook source is scoped to exactly
one project + provider — that scoping IS the authorization, enforced
server-side, never trusted from the request itself. There is no admin UI or
API route for this in Wave 0; this script is the only way to create one.

Usage:
  PYTHONPATH=. .venv/bin/python3 scripts/create_webhook_source.py \\
      --source-id acme-jira-prod --project-id 3 --provider jira \\
      --created-by 1

  # Rotate an existing source's secret (old secret stays valid for the
  # grace period so in-flight senders aren't broken mid-rotation):
  PYTHONPATH=. .venv/bin/python3 scripts/create_webhook_source.py \\
      --rotate acme-jira-prod --grace-seconds 86400

The generated secret is printed once, to stdout, and never stored in
plaintext anywhere — give it to the sender out-of-band and configure it as
their X-Webhook-Signature HMAC key.
"""
import argparse
import asyncio
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.database import create_webhook_source, init_db, rotate_webhook_source_secret


async def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source-id", help="Unique public identifier, e.g. 'acme-jira-prod'")
    parser.add_argument("--project-id", type=int, help="The one project this source may affect")
    parser.add_argument("--provider", choices=["jira", "zephyr", "qtest", "custom"])
    parser.add_argument("--created-by", type=int, help="users.id of the operator provisioning this source")
    parser.add_argument("--rotate", metavar="SOURCE_ID", help="Rotate an existing source's secret instead of creating a new one")
    parser.add_argument("--grace-seconds", type=int, default=86400, help="Rotation grace window (default 24h)")
    args = parser.parse_args()

    await init_db()

    if args.rotate:
        new_secret = secrets.token_hex(32)
        ok = await rotate_webhook_source_secret(args.rotate, new_secret, args.grace_seconds)
        if not ok:
            print(f"No webhook source with source_id={args.rotate!r}", file=sys.stderr)
            sys.exit(1)
        print(f"Rotated secret for {args.rotate!r} (old secret valid for {args.grace_seconds}s more).")
        print(f"New secret (give to the sender out-of-band, not stored anywhere in plaintext):\n  {new_secret}")
        return

    if not (args.source_id and args.project_id and args.provider and args.created_by):
        parser.error("--source-id, --project-id, --provider, and --created-by are required unless --rotate is used")

    secret = secrets.token_hex(32)
    row = await create_webhook_source(args.source_id, args.project_id, args.provider, secret, args.created_by)
    print(f"Created webhook source {row['source_id']!r} — project_id={row['project_id']} provider={row['provider']}")
    print(f"Secret (give to the sender out-of-band, not stored anywhere in plaintext):\n  {secret}")
    print(f"\nSender configures: X-Webhook-Source-Id: {row['source_id']}")


if __name__ == "__main__":
    asyncio.run(main())
