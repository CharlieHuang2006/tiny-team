#!/bin/sh
# compress_check.sh -- how many bits per symbol do real compressors need?
#
# A compressor's output is an upper bound on the entropy rate of the stream it
# was given (it is a valid code).  Comparing that bound against the theoretical
# ceiling lambda_max/ln2 * dt = 0.00653 bits/symbol says how far the flow's
# information actually is from what the core's own estimators report.
#
# Needs: tri_probe has been built and run (it writes stream3.bin/stream27.bin).
set -e
cd "$(dirname "$0")"

[ -f stream3.bin ] || { echo "run ./tri_probe first"; exit 1; }

n=$(wc -c < stream3.bin)
echo "stream length = $n symbols"

# rebuild the shuffled controls every run, so the comparison always exists and is
# reproducible (fixed seed).  Same symbol frequencies, no order: this is what
# "no structure left to find" looks like at this alphabet size.
for pair in "stream3.bin:stream3-shuffled.bin" "stream27.bin:stream27-shuffled.bin"; do
    src=${pair%%:*}
    dst=${pair##*:}
    [ -f "$src" ] && python3 -c '
import random, sys
rng = random.Random(20240501)
b = bytearray(open(sys.argv[1], "rb").read())
rng.shuffle(b)
open(sys.argv[2], "wb").write(bytes(b))
' "$src" "$dst"
done

echo
printf '%-28s %10s %10s %10s\n' stream gzip-9 bzip2-9 xz-9e
for f in stream3.bin stream27.bin stream3-shuffled.bin stream27-shuffled.bin; do
    [ -f "$f" ] || continue
    g=$(gzip -9 -c "$f" | wc -c)
    b=$(bzip2 -9 -c "$f" | wc -c)
    x=$(xz -9e -c "$f" | wc -c)
    printf '%-28s %10s %10s %10s   bytes\n' "$f" "$g" "$b" "$x"
    awk -v g="$g" -v b="$b" -v x="$x" -v n="$n" 'BEGIN{
        printf "%-28s %10.5f %10.5f %10.5f   bits/symbol\n", "", 8*g/n, 8*b/n, 8*x/n
    }'
done

echo
echo "ceiling from the flow: 0.00653 bits/symbol (lambda_max/ln2 * dt)"
echo "a shuffled control keeps the same symbol frequencies but destroys the"
echo "grammar, so its compressed size is H1 (1.37 bits/symbol) -- that is what"
echo "'no structure left to find' looks like at this alphabet size."
