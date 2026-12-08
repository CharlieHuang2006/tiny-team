#!/usr/bin/env python3
"""T-10 debug: send one `cc` request on the root and watch BOTH consoles.

The probe says "no reply" but not which hop is silent.  This watches the root
and one child at the same time, so the log shows whether the request reached
the child (`mesh task:` line), whether the child answered, and whether the root
printed the answer.

    python3 tools/t10_pair.py --child /dev/cu.usbmodem-A \
        --seconds 25 --log raw/T-10-pair.log
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "coded"))

import dispatch   # noqa: E402
import tasks      # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=dispatch.HOST_PORT)
    ap.add_argument("--child", required=True)
    ap.add_argument("--id", type=int, default=4500)
    ap.add_argument("--seconds", type=float, default=25.0)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()
    for p in (args.port, args.child):
        if p in dispatch.FORBIDDEN or p not in dispatch.ALLOWED:
            sys.exit("refusing port %s" % p)

    # child first: the S3's USB-CDC stops emitting if its port is opened after
    # the root's, so the pairing that worked (raw/T-10-pair-A.log) opened this
    # one first.
    child = dispatch.Link(args.child)
    root = dispatch.Link(args.port)
    out = open(args.log, "w", encoding="utf-8")

    def w(line):
        print(line, flush=True)
        out.write(line + "\n")
        out.flush()

    w("# pair probe root=%s child=%s id=%d" % (args.port, args.child, args.id))
    time.sleep(3.0)
    root.pump(time.monotonic() + 0.5)
    child.pump(time.monotonic() + 0.5)
    seen = {"root": len(root.lines), "child": len(child.lines)}

    task = tasks.make_mv(20261201, 4, 1, 10)
    req = tasks.mv_request(args.id, 0, task["blocks"][0], task["x"])
    t0 = time.monotonic()
    root.send(req)
    w(">>> t=0.000 id=%d %dB" % (args.id, len(req.encode())))

    while time.monotonic() - t0 < args.seconds:
        now = time.monotonic()
        root.pump(min(now + 0.25, t0 + args.seconds))
        child.pump(min(now + 0.25, t0 + args.seconds))
        for which, link in (("root", root), ("child", child)):
            for ln in link.lines[seen[which]:]:
                w("%7.3f %-5s %s" % (time.monotonic() - t0, which, ln))
            seen[which] = len(link.lines)

    root.close()
    child.close()
    out.close()


if __name__ == "__main__":
    main()
