#!/bin/bash
# Stop the continuous experiment after the current run finishes.
cd /home/kamil/free-swarm
touch evolution.stop
echo "stop requested - loop will exit after the current run"
