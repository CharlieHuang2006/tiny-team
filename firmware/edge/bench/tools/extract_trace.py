#!/usr/bin/env python3
"""extract_trace.py -- turn a coupled-run serial log into a small CSV trace.

The raw logs are mostly engine chatter (steps/s, heap, cut, ...).  What a
reviewer actually wants to re-plot is two short series: the residual over time
and the link counters over time.  This pulls exactly those out, so the
package carries a few KB of numbers instead of 100 KB of noise.

Usage:
    python3 tools/extract_trace.py long2_A.log > trace_A.csv

Columns: t_s,kind,g,resid,sent,got,rej,gap,ivavg_us,ivslow
  kind = "pair" or "link"; fields not present for that kind are empty.
"""
import re
import sys

RE_PAIR = re.compile(
    r"I \((\d+)\)\s+run:\s+coupled pair: g=([\d.]+) resid=([\d.eE+-]+) peer=(\w+)")
RE_LINK = re.compile(
    r"I \((\d+)\)\s+run:\s+link: sent=(\d+) got=(\d+) rej=(\d+) gap=(\d+) "
    r"age=(-?\d+)us max=(\d+)us(?: ivavg=(\d+)us ivp50<(\S+) ivslow=(\d+)/(\d+))?")

HEADER = "t_s,kind,g,resid,sent,got,rej,gap,ivavg_us,ivslow"


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2

    out = [HEADER]
    with open(argv[1], "r", errors="replace") as fh:
        for line in fh:
            m = RE_PAIR.search(line)
            if m:
                t = int(m.group(1)) / 1000.0
                out.append(f"{t:.3f},pair,{m.group(2)},{m.group(3)},,,,,,")
                continue
            m = RE_LINK.search(line)
            if m:
                t = int(m.group(1)) / 1000.0
                ivavg = m.group(8) if m.group(8) else ""
                ivslow = m.group(10) if m.group(10) else ""
                out.append(f"{t:.3f},link,,,{m.group(2)},{m.group(3)},"
                           f"{m.group(4)},{m.group(5)},{ivavg},{ivslow}")

    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
