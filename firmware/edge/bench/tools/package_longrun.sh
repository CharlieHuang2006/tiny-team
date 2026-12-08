#!/usr/bin/env bash
# package_longrun.sh -- build the deliverable tarball for the 1 h coupled run.
#
# What goes in, and why:
#   data/trace_*.csv     the sampled series (t, resid, link counters).  This is
#                        the "运转数据取样" -- a few KB you can plot directly,
#                        instead of 100 KB of engine chatter.
#   data/*.log.gz        the raw logs, compressed.  Kept so any number in the
#                        report can be re-derived; not meant to be read by eye.
#   data/*_report.txt    the automatic verdicts (coverage, holes, delivery).
#   data/summary.txt     the human-written conclusions and caveats.
#   tools/               the three programs that produced the above, so the
#                        package is self-contained and re-runnable.
set -euo pipefail

BENCH=~/esp/chaos_slice/bench
DATA="$BENCH/data/m2b_2026-11-11"
PY=~/.espressif/python_env/idf5.3_py3.14_env/bin/python
OUT=${1:-~/esp/chaos_slice/couple-longrun-2026-11-11}
TARBALL=${2:-~/esp/chaos_slice/couple-longrun-2026-11-11.tar.gz}

rm -rf "$OUT"
mkdir -p "$OUT/data" "$OUT/tools"

# --- sampled traces: the point of the package -------------------------------
"$PY" "$BENCH/tools/extract_trace.py" "$DATA/long2_A.log" > "$OUT/data/trace_A.csv"
"$PY" "$BENCH/tools/extract_trace.py" "$DATA/long2_B.log" > "$OUT/data/trace_B.csv"

# the earlier 56 min run is kept because it contains the cable-fault hole and
# the post-reconnect reading -- it is evidence, not just a worse copy.
"$PY" "$BENCH/tools/extract_trace.py" "$DATA/long_A.log" > "$OUT/data/trace_A_56min_withhole.csv"

# --- reports and notes ------------------------------------------------------
cp "$DATA/summary.txt" "$OUT/data/"
for f in long_report.txt long2_report.txt; do
    [ -f "$DATA/$f" ] && cp "$DATA/$f" "$OUT/data/"
done

# --- raw logs, compressed ---------------------------------------------------
gzip -9c "$DATA"/long2_A.log > "$OUT/data/long2_A.log.gz"
gzip -9c "$DATA"/long2_B.log > "$OUT/data/long2_B.log.gz"

# --- the tools --------------------------------------------------------------
cp "$BENCH/tools/long_report.py" "$BENCH/tools/extract_trace.py" "$OUT/tools/"
cp "$BENCH/tools/serlog.py" "$BENCH/tools/test_serlog.py" "$OUT/tools/"
cp "$BENCH/tools/test_board_topology.c" "$OUT/tools/" 2>/dev/null || true
cp "$DATA/README-longrun.md" "$OUT/README.md" 2>/dev/null || true

chmod -R u+w "$OUT"
tar czf "$TARBALL" -C "$(dirname "$OUT")" "$(basename "$OUT")"
echo "== contents =="
tar tzf "$TARBALL"
echo "== size =="
ls -lh "$TARBALL"
