#!/usr/bin/env python3
"""bb_send -- send a prepared frame stream and wait for every acknowledgement.

Used by the vector test: the Python model already decided what the frames are,
so this tool does not build any -- it only pushes the bytes and counts
``BBA|<msg>|<seq>`` answers.  A message that is not acknowledged is sent again
(RETRY_S), up to --retries times, then reported.

    python3 bb_send.py --frames /tmp/v01.frames --expect 1 --out /tmp/v01.acks
"""
import argparse
import os
import select
import sys
import termios
import time

ALLOWED = {
    "/dev/cu.usbserial-COORD",
    "/dev/cu.usbmodem-A",
    "/dev/cu.usbmodem-B",
}
FORBIDDEN = {"/dev/cu.usbmodem-X"}
RETRY_S = 1.5


def configure(fd, baud):
    speed = getattr(termios, "B%d" % baud)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0
    attrs[1] = 0
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0
    attrs[4] = speed
    attrs[5] = speed
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/cu.usbserial-COORD")
    ap.add_argument("--frames", required=True)
    ap.add_argument("--expect", type=int, required=True,
                    help="how many distinct msg_ids must be acknowledged")
    ap.add_argument("--timeout", type=float, default=90.0)
    ap.add_argument("--out", help="write every BBA/BBD line here")
    args = ap.parse_args(argv)

    if args.port in FORBIDDEN or args.port not in ALLOWED:
        sys.exit("refusing port %s" % args.port)

    with open(args.frames, "rb") as f:
        lines = [ln + b"\n" for ln in f.read().split(b"\n") if ln]

    by_msg = {}
    for ln in lines:
        try:
            mid = int(ln.split(b"|")[1])
        except (IndexError, ValueError):
            sys.exit("bad frame: %r" % ln[:40])
        by_msg.setdefault(mid, []).append(ln)

    fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    configure(fd, 115200)

    acked = {}
    seen = []
    buf = b""
    pending = dict(by_msg)
    last_sent = {}
    t_end = time.monotonic() + args.timeout

    while pending and time.monotonic() < t_end:
        now = time.monotonic()
        for mid, frames in list(pending.items()):
            if now - last_sent.get(mid, 0.0) < RETRY_S:
                continue
            for fr in frames:
                os.write(fd, fr)
                time.sleep(0.01)
            last_sent[mid] = now

        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            chunk = os.read(fd, 4096)
            if chunk:
                buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            text = line.decode("ascii", "replace")
            if text.startswith("BBA|"):
                seen.append(text)
                try:
                    mid, seq = (int(x) for x in text.split("|")[1:3])
                except (ValueError, IndexError):
                    continue
                if mid in pending:
                    acked[mid] = seq
                    del pending[mid]

    os.close(fd)
    if args.out:
        with open(args.out, "w", encoding="ascii") as f:
            f.write("\n".join(seen))
            if seen:
                f.write("\n")

    print("sent %d messages, acked %d, missing %d"
          % (len(by_msg), len(acked), len(pending)))
    if pending:
        print("unacked msg_ids: %s" % sorted(pending)[:8])
        return 5
    if len(acked) != args.expect:
        print("expected %d acknowledgements, got %d" % (args.expect, len(acked)))
        return 6
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
