#!/bin/sh
# S2-28 batch inference: 2 models x 52 problems x 4 runs = 416 raw outputs.
# One process for the whole batch; appends its own heartbeat every 8 runs.
set -u
BASE=~/.cline/data/workspaces/chat/learning-loop/mini-team/Project\ Stage\ 2/3-可调试任务/实操测试数据/S2-28
SD=<SD_CARD>/slm-S2-28
HB=~/.cline/data/workspaces/chat/learning-loop/00-状态/心跳.md
LLAMA=/opt/homebrew/bin/llama-completion

mkdir -p "$BASE/raw/0.5b" "$BASE/raw/1.5b"
: > "$BASE/cmd.txt"
n=0
total=416
: > "$BASE/fail.log"

for spec in "0.5b:qwen2.5-coder-0.5b-instruct-q4_k_m.gguf" "1.5b:qwen2.5-coder-1.5b-instruct-q4_k_m.gguf"; do
  tag=${spec%%:*}
  file=${spec#*:}
  for p in $(cd "$BASE/prompt" && ls P*.txt | sed 's/\.txt$//'); do
    for k in 0 1 2 3; do
      if [ "$k" = "0" ]; then temp=0; seed=0; else temp=0.8; seed=$k; fi
      out="$BASE/raw/$tag/$p-$k.txt"
      err="$BASE/raw/$tag/$p-$k.err"
      if [ -s "$out" ]; then n=$((n+1)); continue; fi
      echo "\"$LLAMA\" -m \"$SD/$file\" -f \"$BASE/prompt/$p.txt\" -n 1024 --temp $temp -s $seed -c 4096 -ngl 99 --no-warmup --no-display-prompt > \"$out\" 2> \"$err\"" >> "$BASE/cmd.txt"
      "$LLAMA" -m "$SD/$file" -f "$BASE/prompt/$p.txt" -n 1024 --temp $temp -s $seed -c 4096 -ngl 99 --no-warmup --no-display-prompt > "$out" 2> "$err" || echo "FAIL $tag $p $k" >> "$BASE/fail.log"
      n=$((n+1))
      if [ $((n % 8)) -eq 0 ]; then
        echo "[$(date '+%Y-%m-%d %H:%M')][Logos][S2-28 推理中 $n/$total（$tag $p-$k）][进行]" >> "$HB"
      fi
    done
  done
done
echo "[$(date '+%Y-%m-%d %H:%M')][Logos][S2-28 推理完成 $n/$total 份原始输出，fail=$(wc -l < "$BASE/fail.log" 2>/dev/null || echo 0)；开始 extract/check/assemble/verdict][进行]" >> "$HB"
echo "DONE $n/$total"
