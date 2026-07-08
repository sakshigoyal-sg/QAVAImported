#!/bin/bash
# Portal watchdog — auto-restarts app.py on exit or crash
# Usage: nohup bash start_server.sh > watchdog.log 2>&1 &

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

source .venv/bin/activate

while true; do
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting portal (port 8000)..."
    python3 app.py >> app.log 2>&1
    EXIT_CODE=$?
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Server exited (code $EXIT_CODE). Restarting in 3s..."
    sleep 3
done
