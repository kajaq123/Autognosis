#!/bin/bash
# Start the swarm monitor on z440:  bash ~/free-swarm/start.sh
set -e
cd /home/kamil/free-swarm
. .venv/bin/activate
if [ -f webui.pid ] && kill -0 "$(cat webui.pid)" 2>/dev/null; then
  echo "monitor już działa (pid $(cat webui.pid))"
else
  nohup python webui.py > webui.log 2>&1 < /dev/null &
  echo $! > webui.pid
  sleep 3
fi
echo "monitor: http://192.168.188.45:8777"
curl -s http://127.0.0.1:8777/api/health || true
