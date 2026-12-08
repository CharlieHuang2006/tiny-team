#!/bin/sh
# S2-28 phase2.sh -- after the 1.5b client (pid in client-1.5b.pid): retry gaps, stop server, post-process.
set -u
BASE=~/.cline/data/workspaces/chat/learning-loop/mini-team/Project\ Stage\ 2/3-可调试任务/实操测试数据/S2-28
HB=~/.cline/data/workspaces/chat/learning-loop/00-状态/心跳.md
cd "$BASE" || exit 1
log() { echo "[$(date '+%F %T')] $*" >> pipeline.log; }
hb() { echo "[$(date '+%F %H:%M')][Logos]$*" >> "$HB"; }

PID=$(cat client-1.5b.pid)
log "phase2 start; waiting for 1.5b client pid $PID"
while kill -0 "$PID" 2>/dev/null; do sleep 20; done
log "1.5b client exited: $(tail -1 infer-1.5b.log)"

pass=1
while [ $pass -le 3 ]; do
  n=$(ls raw/1.5b/*.txt 2>/dev/null | wc -l | tr -d ' ')
  log "1.5b pass $pass check nonempty raw=$n/208"
  [ "$n" -ge 208 ] && break
  if pgrep -x llama-server >/dev/null 2>&1; then
    log "1.5b retry pass $pass (server alive)"
    python3 infer_client.py 1.5b 8081 2 >> infer-1.5b.log 2>&1
  else
    log "1.5b server dead -> restart for retry"
    ./run_server.sh 1.5b >> pipeline.log 2>&1
    i=0; while [ $i -lt 90 ]; do curl -sf -o /dev/null http://127.0.0.1:8081/health && break; i=$((i+1)); sleep 5; done
    python3 infer_client.py 1.5b 8081 2 >> infer-1.5b.log 2>&1
  fi
  pass=$((pass+1))
done

log "stopping 1.5b server"
./stop_server.sh 1.5b >> pipeline.log 2>&1
log "raw counts: 0.5b=$(ls raw/0.5b/*.txt 2>/dev/null | wc -l | tr -d ' ') 1.5b=$(ls raw/1.5b/*.txt 2>/dev/null | wc -l | tr -d ' ')"
hb "S2-28 两个模型推理结束（0.5b 208、1.5b 见 pipeline.log）并已关 server；开始 extract/assemble/check/pool/judge/report"

log "extract"; python3 extract.py >> pipeline.log 2>&1; log "extract exit=$?"
log "assemble"; python3 assemble.py >> pipeline.log 2>&1; log "assemble exit=$?"
log "check"; python3 check_tasks.py >> pipeline.log 2>&1; log "check exit=$?"
log "pool"; python3 build_pool.py >> pipeline.log 2>&1; log "pool exit=$?"
log "judge"; python3 judge.py >> pipeline.log 2>&1; log "judge exit=$?"
log "report"; python3 report.py >> pipeline.log 2>&1; log "report exit=$?"
log "PIPELINE-DONE"
hb "S2-28 流水线跑完（extract/assemble/check/pool/judge/report），待 Logos 写 REPORT 与回报"
