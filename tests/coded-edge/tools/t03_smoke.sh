#!/bin/bash
# One T-03 batch: reset the mesh (root first), settle, then one short run.
# Usage: t03_smoke.sh <name> [bench args...]
set -u
cd "$(dirname "$0")/.."
name="${1:-smoke}"
shift || true
pkill -f 'coded/bench.py' 2>/dev/null
sleep 1
python3 tools/t03_run.py --name "$name" --batches 1 --runs-per-batch 1 --settle 25 \
  -- --timeout 25 --gap 2 --vec-len 4 --encoding parity --n 3 --k 2 "$@" \
  > "raw/T-03-$name-wrapper.log" 2>&1
echo "wrapper rc=$?" >> "raw/T-03-$name-wrapper.log"
