#!/bin/sh
# S2-28 stop_server.sh -- stop the one llama-server, verify it is gone, log to cmd.txt.
# Usage: ./stop_server.sh 0.5b|1.5b
set -u
TAG=$1
BASE=~/.cline/data/workspaces/chat/learning-loop/mini-team/Project\ Stage\ 2/3-可调试任务/实操测试数据/S2-28
pkill -x llama-server 2>/dev/null
sleep 2
if pgrep -x llama-server >/dev/null 2>&1; then
  sleep 3
  pkill -9 -f 'llama-server -m <SD_CARD>/slm-S2-28' 2>/dev/null
  sleep 1
fi
LEFT=$(pgrep -lx llama-server | tr '\n' ' ')
MP=$(memory_pressure | tail -1)
echo "SERVER-STOP $(date '+%F %T') $TAG pgrep_llama_server=[${LEFT}] $(printf '%s' "$MP" | sed 's/System-wide memory free percentage: /free=/; s/$/%/')" >> "$BASE/cmd.txt"
if [ -n "$LEFT" ]; then echo "STILL RUNNING: $LEFT"; exit 1; fi
echo "stopped tag=$TAG"
