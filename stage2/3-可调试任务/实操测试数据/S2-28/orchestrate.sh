#!/bin/sh
# S2-28 orchestrate.sh -- finish the batch: 0.5b (already running), stop, 1.5b, stop, post-process.
# One llama-server at a time; every step logged to pipeline.log.
set -u
BASE=~/.cline/data/workspaces/chat/learning-loop/mini-team/Project\ Stage\ 2/3-可调试任务/实操测试数据/S2-28
HB=~/.cline/data/workspaces/chat/learning-loop/00-状态/心跳.md
cd "$BASE" || exit 1
log() { echo "[$(date '+%F %T')] $*" >> pipeline.log; }
hb() { echo "[$(date '+%F %Y-%m-%d %H:%M' | cut -d' ' -f2-)][Logos]$*" >> "$HB"; }

wait_health() {
  PORT=$1
  i=0
  while [ $i -lt 90 ]; do
    if curl -sf -o /dev/null "http://127.0.0.1:$PORT/health"; then log "health $PORT ok after $i polls"; return 0; fi
    i=$((i+1)); sleep 5
  done
  log "health $PORT TIMEOUT"; return 1
}

run_model() {
  TAG=$1; PORT=$2
  pass=1
  while [ $pass -le 3 ]; do
    log "$TAG pass $pass start"
    python3 infer_client.py "$TAG" "$PORT" 2 >> "infer-$TAG.log" 2>&1
    log "$TAG pass $pass exit=$?"
    n=$(ls raw/$TAG/*.txt 2>/dev/null | wc -l | tr -d ' ')
    log "$TAG nonempty raw=$n/208"
    [ "$n" -ge 208 ] && return 0
    pass=$((pass+1))
    if ! pgrep -f 'llama-server -m <SD_CARD>/slm-S2-28' >/dev/null 2>&1; then
      log "$TAG server dead -> restart"
      ./run_server.sh "$TAG" >> pipeline.log 2>&1
      wait_health "$PORT"
    fi
  done
  return 1
}

log "orchestrate start; waiting for 0.5b client pid 35051"
while kill -0 35051 2>/dev/null; do sleep 20; done
log "0.5b client exited: $(tail -1 infer-0.5b.log)"

run_model 0.5b 8080
log "0.5b done, stopping server"
./stop_server.sh 0.5b >> pipeline.log 2>&1
hb "S2-28 0.5b 跑完并已关 server（pgrep 已核空）；起 1.5b"

./run_server.sh 1.5b >> pipeline.log 2>&1
wait_health 8081
run_model 1.5b 8081
log "1.5b done, stopping server"
./stop_server.sh 1.5b >> pipeline.log 2>&1
log "raw counts: 0.5b=$(ls raw/0.5b/*.txt 2>/dev/null | wc -l | tr -d ' ') 1.5b=$(ls raw/1.5b/*.txt 2>/dev/null | wc -l | tr -d ' ')"
hb "S2-28 两个模型推理全部结束并已关 server；开始 extract/assemble/check/pool/judge/report"

log "extract"; python3 extract.py >> pipeline.log 2>&1; log "extract exit=$?"
log "assemble"; python3 assemble.py >> pipeline.log 2>&1; log "assemble exit=$?"
log "check"; python3 check_tasks.py >> pipeline.log 2>&1; log "check exit=$?"
log "pool"; python3 build_pool.py >> pipeline.log 2>&1; log "pool exit=$?"
log "judge"; python3 judge.py >> pipeline.log 2>&1; log "judge exit=$?"
log "report"; python3 report.py >> pipeline.log 2>&1; log "report exit=$?"
log "PIPELINE-DONE"
hb "S2-28 流水线跑完（extract/assemble/check/pool/judge/report），待 Logos 写 REPORT 与回报"
