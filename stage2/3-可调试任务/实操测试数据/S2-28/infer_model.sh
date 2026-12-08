#!/bin/sh
# S2-28 batch inference, one model per process: 52 problems x 4 runs = 208.
# Usage: ./infer_model.sh 0.5b|1.5b
set -u
TAG=$1
case "$TAG" in
  0.5b) FILE=qwen2.5-coder-0.5b-instruct-q4_k_m.gguf ;;
  1.5b) FILE=qwen2.5-coder-1.5b-instruct-q4_k_m.gguf ;;
  *) echo "usage: infer_model.sh 0.5b|1.5b"; exit 2 ;;
esac
BASE=~/.cline/data/workspaces/chat/learning-loop/mini-team/Project\ Stage\ 2/3-可调试任务/实操测试数据/S2-28
SD=<SD_CARD>/slm-S2-28
HB=~/.cline/data/workspaces/chat/learning-loop/00-状态/心跳.md
LLAMA=/opt/homebrew/bin/llama-completion

mkdir -p "$BASE/raw/$TAG"
: > "$BASE/cmd-$TAG.txt"
: > "$BASE/fail-$TAG.log"
n=0
total=208
for p in $(cd "$BASE/prompt" && ls P*.txt | sed 's/\.txt$//'); do
  case "$p" in P*) ;; *) continue ;; esac
  for k in 0 1 2 3; do
    if [ "$k" = "0" ]; then temp=0; seed=0; else temp=0.8; seed=$k; fi
    out="$BASE/raw/$TAG/$p-$k.txt"
    err="$BASE/raw/$TAG/$p-$k.err"
    if [ -s "$out" ] && [ -f "$err" ] && grep -q 'total time' "$err"; then
      n=$((n+1)); continue
    fi
    echo "\"$LLAMA\" -m \"$SD/$FILE\" -f \"$BASE/prompt/$p.txt\" -n 1024 --temp $temp -s $seed -c 4096 -ngl 99 --no-warmup --no-display-prompt > \"$out\" 2> \"$err\"" >> "$BASE/cmd-$TAG.txt"
    "$LLAMA" -m "$SD/$FILE" -f "$BASE/prompt/$p.txt" -n 1024 --temp $temp -s $seed -c 4096 -ngl 99 --no-warmup --no-display-prompt > "$out" 2> "$err" || echo "FAIL $TAG $p $k" >> "$BASE/fail-$TAG.log"
    n=$((n+1))
    if [ $((n % 8)) -eq 0 ]; then
      echo "[$(date '+%Y-%m-%d %H:%M')][Logos][S2-28 推理中 $TAG $n/$total（$p-$k）][进行]" >> "$HB"
    fi
  done
done
echo "[$(date '+%Y-%m-%d %H:%M')][Logos][S2-28 $TAG 推理跑完 $n/$total，fail=$(wc -l < "$BASE/fail-$TAG.log" | tr -d ' ')][进行]" >> "$HB"
echo "DONE $TAG $n/$total"
