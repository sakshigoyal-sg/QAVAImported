#!/bin/bash
# Automation Studio worker watchdog — auto-restarts the worker on exit or crash (OPS-015).
# Usage: nohup bash start_studio_worker.sh > studio_watchdog.log 2>&1 &
# Stop:  kill <watchdog pid>  (this also stops the worker process it started)
#
# Same restart policy as start_server.sh: a worker that had been up for
# WATCHDOG_HEALTHY_SECONDS (default 60) is restarted after WATCHDOG_MIN_BACKOFF
# seconds (default 3). One that dies almost immediately is retried with a
# doubling delay up to WATCHDOG_MAX_BACKOFF (default 60) instead of every few
# seconds forever.
#
# This script only supervises the process. Execution runs only while a worker
# is running (core/automation_studio/worker.py), and a worker down for a while
# does not queue up missed schedule runs — it logs and records how many were
# missed at the next startup (service.record_missed_schedules(), OPS-015) and
# picks the schedule back up from its next real slot.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

source .venv/bin/activate

MIN_BACKOFF="${WATCHDOG_MIN_BACKOFF:-3}"
MAX_BACKOFF="${WATCHDOG_MAX_BACKOFF:-60}"
HEALTHY_SECONDS="${WATCHDOG_HEALTHY_SECONDS:-60}"
STUDIO_WORKER_NAME="${STUDIO_WORKER_NAME:-local-1}"
STUDIO_WORKER_CONCURRENCY="${STUDIO_WORKER_CONCURRENCY:-1}"
export LOG_FILE="${STUDIO_WORKER_LOG_FILE:-studio_worker.log}"
export LOG_STDOUT="${LOG_STDOUT:-false}"

CHILD=""
stop_child() {
    if [ -n "$CHILD" ] && kill -0 "$CHILD" 2>/dev/null; then
        kill "$CHILD" 2>/dev/null
        wait "$CHILD" 2>/dev/null
    fi
}
trap 'echo "[$(date "+%Y-%m-%d %H:%M:%S")] Watchdog stopping — stopping the Studio worker."; stop_child; exit 0' TERM INT

BACKOFF="$MIN_BACKOFF"
while true; do
    STARTED=$(date +%s)
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting Studio worker (name=$STUDIO_WORKER_NAME concurrency=$STUDIO_WORKER_CONCURRENCY)..."
    python3 -m core.automation_studio.worker --name "$STUDIO_WORKER_NAME" --concurrency "$STUDIO_WORKER_CONCURRENCY" &
    CHILD=$!
    wait "$CHILD"
    EXIT_CODE=$?
    CHILD=""
    RAN=$(( $(date +%s) - STARTED ))
    if [ "$RAN" -ge "$HEALTHY_SECONDS" ]; then
        BACKOFF="$MIN_BACKOFF"
    fi
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Studio worker exited (code $EXIT_CODE) after ${RAN}s. Restarting in ${BACKOFF}s..."
    sleep "$BACKOFF" &
    wait $!
    if [ "$RAN" -lt "$HEALTHY_SECONDS" ]; then
        BACKOFF=$(( BACKOFF * 2 ))
        if [ "$BACKOFF" -gt "$MAX_BACKOFF" ]; then BACKOFF="$MAX_BACKOFF"; fi
    fi
done
