#!/bin/zsh
# S2-29: fetch the 516 seqs the tail --all pass lost, with the patient
# re-reader (/tmp/s229_refetch.py, bb_fetch.IDLE_S raised to 8 s).
# Ranges are the holes the tail dump itself shows in 16000..18767.
set -u
CODE="~/.cline/data/workspaces/chat/learning-loop/mini-team/Project Stage 2/3-可调试任务/code"
OUT="~/.cline/data/workspaces/chat/learning-loop/mini-team/Project Stage 2/3-可调试任务/实操测试数据"
LOG=/tmp/s229_refetch.log
: > "$LOG"

for spec in 17532:32 17596:4 17732:32 17796:4 17932:32 17996:36 18064:36 \
            18132:100 18264:36 18432:100 18564:36 18700:68; do
  a=${spec%%:*}
  n=${spec##*:}
  echo "=== refetch from=$a n=$n $(date '+%H:%M:%S')" >> "$LOG"
  python3 "$CODE/s229_portguard.py" /tmp/s229_refetch.py \
      --from "$a" --n "$n" --chunk 8 --gap 0.2 --idle 8 --timeout 30 \
      --tries 4 --out "$OUT/S2-29-refetch-$a-$((a+n-1)).dump" >> "$LOG" 2>&1
  echo "--- refetch from=$a exit=$? $(date '+%H:%M:%S')" >> "$LOG"
done
echo "=== refetch all done $(date '+%H:%M:%S')" >> "$LOG"
