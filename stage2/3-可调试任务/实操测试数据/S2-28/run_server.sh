#!/bin/sh
# S2-28 run_server.sh -- start ONE llama-server for one model and log it to cmd.txt.
# Post-reboot config (8 GB box): -c 12288 -np 2 -ngl 99 -t 4, one server at a time.
# Usage: ./run_server.sh 0.5b|1.5b
set -u
TAG=$1
case "$TAG" in
  0.5b) FILE=qwen2.5-coder-0.5b-instruct-q4_k_m.gguf; PORT=8080 ;;
  1.5b) FILE=qwen2.5-coder-1.5b-instruct-q4_k_m.gguf; PORT=8081 ;;
  *) echo "usage: run_server.sh 0.5b|1.5b"; exit 2 ;;
esac
BASE=~/.cline/data/workspaces/chat/learning-loop/mini-team/Project\ Stage\ 2/3-可调试任务/实操测试数据/S2-28
SD=<SD_CARD>/slm-S2-28
CTX=12288
NP=2
NGL=99
THREADS=4

if pgrep -x llama-server >/dev/null 2>&1; then
  echo "[$(date '+%F %T')] REFUSE $TAG: llama-server already running ($(pgrep -lx llama-server | tr '\n' ' '))" >> "$BASE/cmd.txt"
  echo "REFUSE: llama-server already running"
  exit 4
fi

MP=$(memory_pressure | tail -1)
FREE=$(printf '%s' "$MP" | sed 's/.*: //; s/%//')
echo "MEM-BEFORE $(date '+%F %T') $TAG free=${FREE}% ($MP)" >> "$BASE/cmd.txt"
if [ "$FREE" -lt 20 ]; then
  echo "BLOCKED $(date '+%F %T') $TAG free=${FREE}% < 20%: no server started" >> "$BASE/cmd.txt"
  echo "BLOCKED free=${FREE}%"
  exit 3
fi

CMD="/opt/homebrew/bin/llama-server -m $SD/$FILE -c $CTX -np $NP -ngl $NGL -t $THREADS --host 127.0.0.1 --port $PORT --no-webui"
echo "SERVER-START $(date '+%F %T') $TAG $CMD" >> "$BASE/cmd.txt"
nohup /opt/homebrew/bin/llama-server -m "$SD/$FILE" -c $CTX -np $NP -ngl $NGL -t $THREADS \
  --host 127.0.0.1 --port $PORT --no-webui \
  > "$BASE/server-$TAG.log" 2>&1 &
echo "server_pid=$! port=$PORT tag=$TAG"
