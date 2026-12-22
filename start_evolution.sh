#!/bin/bash
# Start the continuous self-improvement experiment.
cd /home/kamil/free-swarm
. .venv/bin/activate
rm -f evolution.stop
nohup python evolution_loop.py > evolution.log 2>&1 < /dev/null &
echo $! > evolution.pid
sleep 2
echo "evolution loop started (pid $(cat evolution.pid))"
tail -5 evolution.log
