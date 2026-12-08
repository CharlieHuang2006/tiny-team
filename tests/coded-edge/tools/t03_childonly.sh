set -u
cd ~/.cline/data/workspaces/chat/learning-loop/mini-team/测试
pkill -f 'coded/bench.py' 2>/dev/null
sleep 1
for p in /dev/cu.usbmodem-A /dev/cu.usbmodem-B; do
  esptool --port "$p" -b 115200 chip-id >/dev/null 2>&1
  echo "reset $p at $(date +%T)"
done
sleep 30
python3 coded/bench.py --task mv --encoding parity --n 3 --k 2 --runs 1 --runs-all 0 \
  --vec-len 4 --seed 20261128 --timeout 20 --gap 2 --boot 0 --id-base 2000 \
  --out raw/T-03-childonly.jsonl --summary raw/T-03-childonly-summary.json \
  > raw/T-03-childonly.log 2>&1
echo "bench rc=$? at $(date +%T)"
