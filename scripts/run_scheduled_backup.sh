#!/usr/bin/env bash
# Scheduled backup wrapper for scripts/backup_portal_data.py (G1-5 / OPS-004).
#
# backup_portal_data.py itself is correct and already tested (19+ tests, a real
# live restore drill passed) — what was missing was actually scheduling it and
# turning its encryption on by default in production, per the readiness review
# on 2026-11-22. This script is the thing a cron line or systemd timer calls;
# the Python script's own flags/behaviour are unchanged.
#
# Required environment:
#   QAVA_BACKUP_OUT_DIR         parent directory backups are written into (must exist, 0700 recommended)
#   QAVA_BACKUP_PASSPHRASE      secrets/encryption passphrase (same variable backup_portal_data.py reads)
# Optional:
#   ENV                         when "production" (or "prod"), encryption is REQUIRED — the run
#                                fails loudly instead of silently writing a plaintext backup
#   QAVA_BACKUP_RETENTION_DAYS  delete qava-backup-* dirs older than this many days (default: 14)
#   QAVA_BACKUP_ROOT            portal root to back up (default: this repo's checkout)
#   OPS_ALERT_WEBHOOK           same webhook scripts/ops_healthcheck.py posts to on failure
#
# Suggested crontab line (daily at 02:15, keeps cron mail to failures only via the exit code):
#   15 2 * * * cd /srv/qava && QAVA_BACKUP_OUT_DIR=/secure/backups QAVA_BACKUP_PASSPHRASE=... \
#       ./scripts/run_scheduled_backup.sh >> /var/log/qava-backup.log 2>&1
#
# Or as a systemd timer: a qava-backup.service (ExecStart=/srv/qava/scripts/run_scheduled_backup.sh,
# EnvironmentFile=/etc/qava/backup.env for the two required variables) plus a qava-backup.timer
# (OnCalendar=*-*-* 02:15:00). Prefer the EnvironmentFile over inlining the passphrase in the unit.
#
# This script does not itself alert on failure beyond its exit code and an optional webhook POST —
# wire its exit code into whatever already pages your on-call (the same mechanism as
# scripts/ops_healthcheck.py, which backup_freshness already reads this directory for).

set -euo pipefail

ROOT="${QAVA_BACKUP_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$ROOT"

if [ -z "${QAVA_BACKUP_OUT_DIR:-}" ]; then
  echo "run_scheduled_backup.sh: QAVA_BACKUP_OUT_DIR is required" >&2
  exit 2
fi

ENCRYPT_FLAG=()
ENV_NAME="$(printf '%s' "${ENV:-development}" | tr '[:upper:]' '[:lower:]')"
if [ "$ENV_NAME" = "production" ] || [ "$ENV_NAME" = "prod" ]; then
  if [ -z "${QAVA_BACKUP_PASSPHRASE:-}" ]; then
    echo "run_scheduled_backup.sh: ENV=$ENV_NAME but QAVA_BACKUP_PASSPHRASE is unset — refusing to" >&2
    echo "write an unencrypted production backup. Set the passphrase or run with ENV unset for a" >&2
    echo "deliberate plaintext dev backup." >&2
    exit 2
  fi
  ENCRYPT_FLAG=(--encrypt-all)
elif [ -n "${QAVA_BACKUP_PASSPHRASE:-}" ]; then
  # Non-prod with a passphrase set: still encrypt, just not a hard requirement.
  ENCRYPT_FLAG=(--encrypt-all)
fi

PY="${ROOT}/.venv/bin/python3"
[ -x "$PY" ] || PY=python3

status=0
if ! "$PY" "${ROOT}/scripts/backup_portal_data.py" --out "$QAVA_BACKUP_OUT_DIR" "${ENCRYPT_FLAG[@]}"; then
  status=1
fi

# Retention: drop backup directories older than QAVA_BACKUP_RETENTION_DAYS (default 14).
RETENTION_DAYS="${QAVA_BACKUP_RETENTION_DAYS:-14}"
find "$QAVA_BACKUP_OUT_DIR" -maxdepth 1 -type d -name 'qava-backup-*' -mtime "+${RETENTION_DAYS}" -print -exec rm -rf {} \; || true

if [ "$status" -ne 0 ] && [ -n "${OPS_ALERT_WEBHOOK:-}" ]; then
  "$PY" - "$OPS_ALERT_WEBHOOK" <<'PYEOF' || true
import json
import sys
import urllib.request
from core.url_safety import validate_outbound_url

url = sys.argv[1]
validate_outbound_url(url)
req = urllib.request.Request(
    url,
    data=json.dumps({"check": "scheduled_backup", "status": "FAIL"}).encode(),
    headers={"Content-Type": "application/json"},
)
urllib.request.urlopen(req, timeout=10)
PYEOF
fi

exit "$status"
