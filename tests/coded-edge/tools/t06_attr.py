#!/usr/bin/env python3
"""Attribute every reply in a probe log to the request it answers, by order:
a reply belongs to the most recent `>>>` line.  Prints one row per request with
the number of replies and, for the unit-tagged harness replies, which unit."""
import re
import sys

STAMP = re.compile(r"^\[\s*([0-9.]+)s([^\]]*)\]\s?(.*)$")
req = None
t0 = None
rows = []
for raw in open(sys.argv[1], encoding="utf-8", errors="replace"):
    m = STAMP.match(raw.rstrip("\n"))
    if not m:
        continue
    t, own, text = float(m.group(1)), m.group(2), m.group(3)
    if ">>> " in text:
        req = text.split(">>> ", 1)[1][:60]
        t0 = t
        rows.append([t, req, 0, [], None])
    elif "[mesh] " in text and rows:
        rows[-1][2] += 1
        u = re.search(r'"unit":"([AB])"', text)
        if u:
            rows[-1][3].append(u.group(1))
        rows[-1][4] = t - rows[-1][0]
for t, r, n, units, dt in rows:
    print("%6.2fs  replies=%d%s  first_latency=%s  %s" % (
        t, n, (" units=" + ",".join(units)) if units else "",
        ("%.2fs" % dt) if dt else "-", r))
print("total requests=%d, requests with >=1 reply=%d, replies=%d"
      % (len(rows), sum(1 for r in rows if r[2]), sum(r[2] for r in rows)))
