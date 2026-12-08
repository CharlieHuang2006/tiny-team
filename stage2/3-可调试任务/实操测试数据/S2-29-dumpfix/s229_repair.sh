#!/bin/zsh
# S2-29: re-fetch the 516 seqs the tail --all pass could not get.
# Ranges come from the tail dump itself (every seq 16000..chain-end present
# there), not from the truncated "MISSING seqs" line.  Small chunks + more
# tries: 17532 arrived on the 2nd request when asked alone.
set -u
CODE="~/.cline/data/workspaces/chat/learning-loop/mini-team/Project Stage 2/3-可调试任务/code"
BB="~/.cline/data/workspaces/chat/learning-loop/mini-team/Project Stage 2/2-黑盒记录/code"
OUT="~/.cline/data/workspaces/chat/learning-loop/mini-team/Project Stage 2/3-可调试任务/实操测试数据"
LOG=/tmp/s229_repair.log
: > "$LOG"

for spec in 17532:32 17596:4 17732:32 17796:4 17932:32 17996:36 18064:36 \
            18132:100 18264:36 18432:100 18564:36 18700:68; do
  a=${spec%%:*}
  n=${spec##*:}
  f="$OUT/S2-29-repair-$a-$((a+n-1)).dump"
  echo "=== repair from=$a n=$n $(date '+%H:%M:%S')" >> "$LOG"
  ( cd "$BB" && python3 -u "$CODE/s229_portguard.py" bb_dump.py \
      --from "$a" --n "$n" --chunk 8 --tries 20 --out "$f" >> "$LOG" 2>&1 )
  echo "--- repair from=$a exit=$? $(date '+%H:%M:%S')" >> "$LOG"
done
echo "=== repair all done $(date '+%H:%M:%S')" >> "$LOG"
