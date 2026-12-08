#!/usr/bin/env python3
"""T-18b: F2-F5 again, this time with both child consoles recorded.

Why: ARGUS flagged a 19:35 warning that a child had been re-plugged, so a run
that only watches the coordinator cannot prove the boards did not restart
mid-cell.  This runner opens the two S3 ports FIRST (the known USB-CDC quirk:
a child opened after the root stops emitting), keeps two reader threads on them
for the whole run, and writes every line to raw/T-18b-child-{A,B}.log.

The cells themselves are T-17's, unchanged: t17_matrix.one_run with the same
seeds and the same judge.  Only the product prefix differs (T-18b).

    python3 tools/t18b_childrun.py            # F2-F5, both encodings, both policies
    python3 tools/t18b_childrun.py --runs 10 --only F2,F3
"""
import argparse
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "coded"))
sys.path.insert(0, HERE)

import dispatch       # noqa: E402
import t17_matrix as t17   # noqa: E402

RAW = os.path.join(ROOT, "raw")
CHILD_A = "/dev/cu.usbmodem-A"
CHILD_B = "/dev/cu.usbmodem-B"


class ChildReader(threading.Thread):
    """Pump one child console in the background and write every line with a stamp."""

    def __init__(self, link, path):
        super().__init__(daemon=True)
        self.link = link
        self.path = path
        self.stop = False
        self.n = 0
        self.t0 = time.monotonic()
        self.f = open(path, "w", encoding="utf-8", buffering=1)
        self.f.write("# T-18b child console port=%s mac=%s\n" % (link.port, link.mac))

    def run(self):
        while not self.stop:
            try:
                self.link.pump(time.monotonic() + 0.3)
            except OSError:
                break
            while self.n < len(self.link.lines):
                s = self.link.lines[self.n]
                self.n += 1
                self.f.write("[%8.3f] %s\n" % (time.monotonic() - self.t0, s))

    def close(self):
        self.stop = True
        self.join(timeout=3.0)
        self.f.close()


def restarts(path):
    """Boot markers a reboot would leave; the first seconds are the boot itself."""
    boot = 0
    later = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if " rst:" in line or "POWERON" in line or "ESP-ROM:" in line:
                try:
                    t = float(line[1:line.index("]")])
                except ValueError:
                    t = 1.0
                if t < 3.0:
                    boot += 1
                else:
                    later.append(line.strip()[:120])
    return {"boot_markers": boot, "after_start": later}



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="F2,F3,F4,F5")
    ap.add_argument("--encodings", default="parity,vandermonde")
    ap.add_argument("--policies", default="strict,accept_k")
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--timeout", type=float, default=12.0)
    ap.add_argument("--gap", type=float, default=0.2)
    ap.add_argument("--prefix", default="T-18b")
    args = ap.parse_args()

    t17.PREFIX = args.prefix
    os.makedirs(RAW, exist_ok=True)
    scenarios = [s.strip() for s in args.only.split(",") if s.strip()]
    encs = [e.strip() for e in args.encodings.split(",") if e.strip()]
    policies = [p.strip() for p in args.policies.split(",") if p.strip()]

    # children first (USB-CDC quirk), then the coordinator.
    a = dispatch.Link(CHILD_A)
    ra = ChildReader(a, os.path.join(RAW, "%s-child-A.log" % args.prefix))
    ra.start()
    b = dispatch.Link(CHILD_B)
    rb = ChildReader(b, os.path.join(RAW, "%s-child-B.log" % args.prefix))
    rb.start()
    link = dispatch.Link(dispatch.HOST_PORT)
    summary = {"profile": "esp-now-real", "cells": [], "children": {}}
    print("# T-18b F2-F5 with both child consoles on %s" % link.port, flush=True)
    try:
        for scenario in scenarios:
            for enc in encs:
                rows_n = t17.SMALL_ROWS
                for policy in policies:
                    rows = []
                    for run in range(args.runs):
                        t17.drain(link, 0.6)
                        rows.append(t17.one_run(link, enc, scenario, run,
                                                t17.SEED0 + run, rows_n,
                                                args.timeout, policy, args.gap))
                    path = t17.cell_file(scenario, enc, policy)
                    with open(path, "w", encoding="utf-8") as f:
                        for r in rows:
                            f.write(json.dumps(r, sort_keys=True) + "\n")
                    s = t17.summarise(rows, policy)
                    s.update({"scenario": scenario, "encoding": enc,
                              "file": os.path.relpath(path, ROOT)})
                    summary["cells"].append(s)
                    print("%-3s %-11s %-9s ok=%2d/%d fa=%d dec=%2d refused=%d/%d/%d t_k=%s"
                          % (scenario, enc, policy, s["rows_ok"], s["runs"],
                             s["false_accept"], s["decoded_ok"], s["refused_short"],
                             s["refused_unverified"], s["refused_inconsistent"],
                             s["t_k_median_s"]), flush=True)
    finally:
        link.close()
        time.sleep(0.5)
        ra.close()
        rb.close()
        for tag, path in (("A", ra.path), ("B", rb.path)):
            summary["children"][tag] = dict(restarts(path),
                                            file=os.path.relpath(path, ROOT))
        with open(os.path.join(RAW, "%s-summary.json" % args.prefix), "w",
                  encoding="utf-8") as f:
            json.dump(summary, f, indent=1, sort_keys=True)
        print("# child restarts: %s" % json.dumps(
            {k: v["after_start"] for k, v in summary["children"].items()},
            ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
