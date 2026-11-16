#!/bin/bash
# Portal watchdog — auto-restarts app.py on exit or crash
# Usage: nohup bash start_server.sh > watchdog.log 2>&1 &
# Stop:  kill <watchdog pid>  (this also stops the portal process it started)
#
# Restart policy: a portal that had been up for WATCHDOG_HEALTHY_SECONDS (default 60)
# is restarted after WATCHDOG_MIN_BACKOFF seconds (default 3, as before). One that dies
# almost immediately — bad config, port already in use — is retried with a doubling
# delay up to WATCHDOG_MAX_BACKOFF (default 60) instead of every 3 seconds forever,
# which filled app.log and hammered whatever it was failing to reach.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

source .venv/bin/activate

# Python 3.9 is end-of-life and requirements.txt needs 3.10+ (3.12 recommended). Warn, do not
# stop: a portal already running on an old venv must keep restarting until the venv is rebuilt
# (steps: security-assessment/python-upgrade-report.md).
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] WARNING: .venv is $(python3 --version 2>&1); Python 3.10+ is required. Rebuild .venv with python3.12."
fi

MIN_BACKOFF="${WATCHDOG_MIN_BACKOFF:-3}"
MAX_BACKOFF="${WATCHDOG_MAX_BACKOFF:-60}"
HEALTHY_SECONDS="${WATCHDOG_HEALTHY_SECONDS:-60}"
# OPS-009: core/logging_config.py's configure_logging() rotates this file itself
# (LOG_MAX_MB, default 50; LOG_BACKUP_COUNT, default 10) once LOG_FILE is set —
# the `>> app.log` redirect below then only ever holds uvicorn/Python startup
# output written before configure_logging() runs (import errors, crashes before
# logging is configured) and anything a library writes straight to its own
# stdout/stderr fd bypassing the logging module; that residual file is NOT
# rotated by Python and should be watched too (see docs/operations). Setting
# LOG_STDOUT=false stops configure_logging() from ALSO duplicating every record
# into that same appended file.
export LOG_FILE="${LOG_FILE:-app.log}"
export LOG_STDOUT="${LOG_STDOUT:-false}"

CHILD=""
stop_child() {
    if [ -n "$CHILD" ] && kill -0 "$CHILD" 2>/dev/null; then
        kill "$CHILD" 2>/dev/null
        wait "$CHILD" 2>/dev/null
    fi
}
# Without this a SIGTERM/SIGINT ended only the loop and left the portal running unsupervised.
trap 'echo "[$(date "+%Y-%m-%d %H:%M:%S")] Watchdog stopping — stopping the portal."; stop_child; exit 0' TERM INT

BACKOFF="$MIN_BACKOFF"
while true; do
    STARTED=$(date +%s)
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting portal (port 8000)..."
    python3 app.py >> app.log 2>&1 &
    CHILD=$!
    wait "$CHILD"
    EXIT_CODE=$?
    CHILD=""
    RAN=$(( $(date +%s) - STARTED ))
    if [ "$RAN" -ge "$HEALTHY_SECONDS" ]; then
        BACKOFF="$MIN_BACKOFF"
    fi
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Server exited (code $EXIT_CODE) after ${RAN}s. Restarting in ${BACKOFF}s..."
    sleep "$BACKOFF" &
    wait $!
    if [ "$RAN" -lt "$HEALTHY_SECONDS" ]; then
        BACKOFF=$(( BACKOFF * 2 ))
        if [ "$BACKOFF" -gt "$MAX_BACKOFF" ]; then BACKOFF="$MAX_BACKOFF"; fi
    fi
done
