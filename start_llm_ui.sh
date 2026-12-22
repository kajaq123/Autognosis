#!/usr/bin/env bash
# Launch the LLM Swarm Harness Web UI on 0.0.0.0:8778.
# Uses the venv at ~/free-swarm/.venv and writes webui.pid.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"

VENV_PY="$HOME/free-swarm/.venv/bin/python"
if [ ! -x "$VENV_PY" ]; then
  echo "ERROR: venv python not found at $VENV_PY" >&2
  exit 1
fi

# Stop a previous instance if its pid file exists.
if [ -f webui.pid ]; then
  OLD_PID="$(cat webui.pid 2>/dev/null || true)"
  if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
    echo "Stopping previous UI (pid $OLD_PID)..."
    kill "$OLD_PID" 2>/dev/null || true
    sleep 1
  fi
  rm -f webui.pid
fi

nohup "$VENV_PY" webui.py > webui.log 2>&1 &
echo $! > webui.pid
echo "LLM Swarm UI started (pid $(cat webui.pid)), log: webui.log"
echo "Dashboard: http://0.0.0.0:8778/"