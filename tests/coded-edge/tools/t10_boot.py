#!/usr/bin/env python3
"""T-10: capture the coordinator console from boot, sending no bytes at all.

Evidence for "the children were joined while the fix was measured": the root
prints `child connected:` for each S3 and `layer change` lines on boot, and
this tool records them verbatim.  It writes nothing to the port, so it cannot
be the reason a reply comes out (that is the whole point of T-10).

    python3 tools/t10_boot.py --seconds 35 --log raw/T-10-after-boot.log
"""
import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "coded"))

import dispatch   # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=dispatch.HOST_PORT)
    ap.add_argument("--seconds", type=float, default=35.0)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()
    if args.port in dispatch.FORBIDDEN or args.port not in dispatch.ALLOWED:
        sys.exit("refusing port %s" % args.port)

    subprocess.run(["esptool", "--port", args.port, "-b", "115200",
                    "--before", "default_reset", "--after", "hard_reset",
                    "chip-id"], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, check=False)

    link = dispatch.Link(args.port)
    t0 = time.monotonic()
    seen = 0
    with open(args.log, "w", encoding="utf-8") as f:
        f.write("# boot capture port=%s seconds=%.0f mac=%s (no bytes sent)\n"
                % (args.port, args.seconds, link.mac))
        f.flush()
        while time.monotonic() - t0 < args.seconds:
            link.pump(min(time.monotonic() + 0.5, t0 + args.seconds))
            for ln in link.lines[seen:]:
                f.write("%7.3f %s\n" % (time.monotonic() - t0, ln))
            seen = len(link.lines)
            f.flush()
    link.close()
    print("captured %d lines -> %s" % (seen, args.log))


if __name__ == "__main__":
    main()
