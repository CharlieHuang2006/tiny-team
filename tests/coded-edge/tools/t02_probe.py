#!/usr/bin/env python3
"""Scripted serial probe for the T-02 acceptance run (stdlib only).

Opens the coordinator's USB port raw 8N1, drains the boot log, then sends the
lines from a request file one at a time, recording everything received to a
raw binary file and a timestamped text log.  One connection for the whole
script: the board is only reset once, so every reply in the log belongs to the
same boot.

Request file format: one line per request; blank lines and lines starting
with '#' are skipped.  A line may start with "@N " (N = seconds, float) to
override the gap *before* that request.

Ports are passed explicitly; only the three mini-team ports are accepted
(T-06: unit B / usbmodem-B is one of them) and /dev/cu.usbmodem-X
is still refused so a typo cannot touch it.
"""
import argparse
import os
import select
import sys
import termios
import time
import tty

ALLOWED = {
    "/dev/cu.usbserial-COORD",   # coordinator (T-Display)
    "/dev/cu.usbmodem-A",     # S3 unit A (edge-coding)
    "/dev/cu.usbmodem-B",     # S3 unit B (edge-debugging), T-06
}
FORBIDDEN = {
    "/dev/cu.usbmodem-X",
}


def configure(fd, baud):
    speed = getattr(termios, "B%d" % baud)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0                                    # iflag
    attrs[1] = 0                                    # oflag
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0                                    # lflag: no echo/canon
    attrs[4] = speed
    attrs[5] = speed
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--lines", required=True, help="request file")
    ap.add_argument("--raw", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--boot", type=float, default=8.0,
                    help="seconds to drain boot output before the first send")
    ap.add_argument("--gap", type=float, default=1.5,
                    help="default seconds to listen after each request")
    ap.add_argument("--tail", type=float, default=3.0,
                    help="seconds to listen after the last request")
    args = ap.parse_args()

    if args.port in FORBIDDEN or args.port not in ALLOWED:
        sys.exit("refusing port %s (allowed: %s)" % (args.port, sorted(ALLOWED)))

    reqs = []
    with open(args.lines, "r", encoding="utf-8") as f:
        for ln in f.read().splitlines():
            if not ln.strip() or ln.lstrip().startswith("#"):
                continue
            gap = args.gap
            if ln.startswith("@"):
                head, _, rest = ln.partition(" ")
                gap = float(head[1:])
                ln = rest
            reqs.append((gap, ln))

    fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    configure(fd, args.baud)
    raw = open(args.raw, "wb")
    log = open(args.log, "w", encoding="utf-8")
    t0 = time.monotonic()
    buf = ""
    pending = len(reqs)

    def pump(until, own=""):
        nonlocal buf, pending
        chunk = b""
        while time.monotonic() < until:
            r, _, _ = select.select([fd], [], [], 0.1)
            if not r:
                continue
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            raw.write(data)
            raw.flush()
            buf += data.decode("utf-8", "replace")
            while "\n" in buf:
                line, _, buf = buf.partition("\n")
                stamp = "[%7.2fs%s] " % (time.monotonic() - t0, own)
                log.write(stamp + line.rstrip("\r") + "\n")
                log.flush()
                own = ""

    log.write("# port=%s baud=%d boot=%.1fs requests=%d\n"
              % (args.port, args.baud, args.boot, len(reqs)))
    log.flush()

    pump(time.monotonic() + args.boot, " boot")
    for i, (gap, line) in enumerate(reqs):
        os.write(fd, (line + "\n").encode())
        log.write("[%7.2fs req%02d] >>> %s\n" % (time.monotonic() - t0, i, line))
        log.flush()
        pump(time.monotonic() + gap, " req%02d" % i)
    pump(time.monotonic() + args.tail, " tail")
    if buf:
        log.write("[%7.2fs tail] %s\n" % (time.monotonic() - t0, buf.rstrip("\r")))
    log.write("# done, pending=%d\n" % pending)
    log.close()
    raw.close()
    os.close(fd)


if __name__ == "__main__":
    main()
