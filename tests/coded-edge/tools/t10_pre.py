#!/usr/bin/env python3
"""T-10 step 1: falsify "the app drains one mesh packet per 1 s tick".

Reads the T-08 before/after logs that already exist (no board access, no code
change) and turns two quantities out of them:

  downlink  `[route] task -> mesh broadcast`  ->  child `mesh task:` print
            (how long a broadcast takes to be *taken off the mesh queue* by
            the child application)
  uplink    child answer  ->  coordinator `[mesh] <json>` print
            (how long a reply sits before the root application reads it)

The 1 s-tick hypothesis predicts: downlink spread over 0..1 s with a hard cut
at 1 s (one poll per reporter period), and uplink gated on whatever wakes the
root's console task.  A radio-latency explanation predicts both being small
(tens of ms) and independent of the poll phase.

    python3 tools/t10_pre.py --log raw/T-08-before.log --log raw/T-08-after.log \
        > raw/T-10-pre.txt

Stdlib only.  Times are seconds since the recorder started and come from three
USB serial ports read in one select() loop, so the same clock stamps every
line and the deltas are good to a few ms.
"""
import argparse
import re
import statistics

RE_LINE = re.compile(r"^\[(\d+\.\d+) (coord|child)\] (.*)$")
RE_ROUTE = re.compile(r"\[route\] task -> mesh broadcast")
RE_REPLY = re.compile(r"\[mesh\] \{")
RE_TASK = re.compile(r"mesh task:")

BUCKETS = [(0.0, 0.1), (0.1, 0.2), (0.2, 0.3), (0.3, 0.4), (0.4, 0.5),
           (0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.0),
           (1.0, 1.5), (1.5, 2.5), (2.5, 1e9)]


def parse(path):
    routes, replies, tasks = [], [], []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = RE_LINE.match(line)
            if not m:
                continue
            t, side, body = float(m.group(1)), m.group(2), m.group(3)
            if side == "coord":
                if RE_ROUTE.search(body):
                    routes.append(t)
                elif RE_REPLY.search(body):
                    replies.append(t)
            elif RE_TASK.search(body):
                tasks.append(t)
    return routes, tasks, replies


def pct(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    i = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return s[i]


def bucket_name(lo, hi):
    if hi >= 1e8:
        return ">2.5"
    return "%.1f-%.1f" % (lo, hi)


def report(name, path, window=2.5):
    routes, tasks, replies = parse(path)
    print("=" * 78)
    print("%s   (%s)" % (name, path))
    print("  lines: routes=%d  child 'mesh task'=%d  coord '[mesh]' replies=%d"
          % (len(routes), len(tasks), len(replies)))
    if not routes:
        print("  no [route] lines - cannot judge, not a zero (L02)")
        return

    per_route = []
    for r in routes:
        per_route.append([c - r for c in tasks if 0.0 < c - r <= window])
    dl = sorted(d for arr in per_route for d in arr)
    print("\n  DOWNLINK  route -> child 'mesh task'")
    if dl:
        print("    n=%d  median=%.3f s  p95=%.3f s  max=%.3f s  min=%.3f s"
              % (len(dl), statistics.median(dl), pct(dl, 0.95), dl[-1], dl[0]))
        print("    histogram (0.1 s bins, then 1.0-1.5 / 1.5-2.5 / >2.5):")
        for lo, hi in BUCKETS:
            k = sum(1 for d in dl if lo <= d < hi)
            if k:
                print("      %-8s %4d  %s" % (bucket_name(lo, hi), k, "#" * min(k, 60)))
        over1 = sum(1 for d in dl if d >= 1.0)
        print("    share >= 1.0 s: %d/%d = %.1f%%  (a 1 s poll cuts hard here)"
              % (over1, len(dl), 100.0 * over1 / len(dl)))
    else:
        print("    n=0 - no child ever printed a task; that is 'unknown', not 0 s (L02)")

    two = sum(1 for arr in per_route if len(arr) >= 2)
    one = sum(1 for arr in per_route if len(arr) == 1)
    zero = sum(1 for arr in per_route if not arr)
    print("    broadcasts seen by both children: %d/%d, by one: %d, by none: %d"
          % (two, len(routes), one, zero))
    gaps_routes = [b - a for a, b in zip(routes, routes[1:])]
    if gaps_routes:
        print("    route spacing: median=%.2f s (queue is empty at each send here;"
              " growth needs the burst probe)" % statistics.median(gaps_routes))

    print("\n  UPLINK  child answer -> coord '[mesh]' print")
    if replies:
        gaps, ages = [], []
        for m in replies:
            nxt = [r for r in routes if r > m]
            prev = [r for r in routes if r < m]
            if nxt:
                gaps.append(nxt[0] - m)
            if prev:
                ages.append(m - prev[-1])
        if gaps:
            print("    reply sits until the next console line, then prints:"
                  "  median=%.3f s  max=%.3f s  n=%d"
                  % (statistics.median(gaps), max(gaps), len(gaps)))
            near = sum(1 for g in gaps if g <= 0.10)
            print("    replies printed within 0.10 s BEFORE the next [route]: %d/%d = %.1f%%"
                  % (near, len(gaps), 100.0 * near / len(gaps)))
        if ages:
            print("    reply age since the route it answers: median=%.3f s  max=%.3f s  n=%d"
                  % (statistics.median(ages), max(ages), len(ages)))
    else:
        print("    n=0 replies - unknown, not zero (L02)")

    print("\n  30 s windows (routes / child tasks / downlink median / replies)")
    span = int(routes[-1]) + 1
    for lo in range(0, span, 30):
        hi = lo + 30
        d = [x for r, arr in zip(routes, per_route) if lo <= r < hi for x in arr]
        rep = sum(1 for m in replies if lo <= m < hi)
        rt = sum(1 for r in routes if lo <= r < hi)
        if rt or d or rep:
            med = "%.3f" % statistics.median(d) if d else "-"
            print("    %3d-%3d s  routes=%2d  child_tasks=%2d  dl_median=%s  replies=%d"
                  % (lo, hi, rt, len(d), med, rep))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", action="append", default=[])
    args = ap.parse_args()
    print("T-10 step 1: does the application drain one mesh packet per 1 s tick?")
    print("Offline only: reads existing T-08 logs, touches no board, changes no code.")
    print()
    for path in args.log:
        report(path.split("/")[-1], path)


if __name__ == "__main__":
    main()
