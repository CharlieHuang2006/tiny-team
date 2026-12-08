#!/bin/bash
# T-06 step 3b: independent re-read of two 64 KB windows per board, compared
# byte-for-byte with the full image taken minutes earlier.  Same idea as T-01's
# spot check: a full read can be long enough to hide a stall, so prove the
# image is reproducible instead of trusting one pass.
set -u
LOG=~/.cline/data/workspaces/chat/learning-loop/mini-team/测试/raw
OUT=~/esp/backup/T-06
TMP=$(mktemp -d)
: > "$LOG/T-06-spotcheck.txt"

spot() {  # name port file offset [offset...]
  local name=$1 port=$2 file=$3
  shift 3
  for off in "$@"; do
    # offset 0 stops at 0x8000: 0x9000-0xf000 is NVS, which the firmware
    # rewrites (mesh config) between two reads of the same board, so a diff
    # there says nothing about the read being sound
    local size=0x10000
    [ "$off" = "0x0" ] && size=0x8000
    esptool --port "$port" -b 230400 read-flash "$off" "$size" "$TMP/$name-$off.bin" \
      > "$LOG/T-06-spot-$name-$off.log" 2>&1
    local rc=$?
    dd if="$file" of="$TMP/$name-ref-$off.bin" bs=1 skip=$((off)) count=$((size)) 2>/dev/null
    if [ $rc -ne 0 ]; then
      echo "$name off=$off read rc=$rc FAIL(read)" >> "$LOG/T-06-spotcheck.txt"
    elif cmp -s "$TMP/$name-$off.bin" "$TMP/$name-ref-$off.bin"; then
      echo "$name off=$off $size identical PASS" >> "$LOG/T-06-spotcheck.txt"
    else
      echo "$name off=$off $size differ FAIL" >> "$LOG/T-06-spotcheck.txt"
    fi
  done
}

# one board at a time: two concurrent esptool runs on one port cannot both lock it
spot coordinator "$1" "$OUT/cu.usbserial-COORD-38-18-2b-db-67-18-full.bin" 0x0 0x7f0000
spot A "$2" "$OUT/cu.usbmodem-A-e8-f6-0a-a7-9b-14-full.bin" 0x0 0x3f0000
spot B "$3" "$OUT/cu.usbmodem-B-44-b1-76-ba-a7-e0-full.bin" 0x0 0x7f0000
cat "$LOG/T-06-spotcheck.txt"
rm -rf "$TMP"
