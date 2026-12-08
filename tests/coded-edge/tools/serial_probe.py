#!/usr/bin/env python3
"""Serial probe for the mini-team coordinator (stdlib only, no pyserial).

Opens the port raw 8N1 at a fixed baud, optionally sends one line after a
delay, records everything received to a raw binary file plus a readable log
with wall-clock timestamps.

Ports are passed explicitly by the caller; this script only accepts the three
mini-team ports (T-06: unit B / usbmodem-B is one of them) and still
refuses /dev/cu.usbmodem-X so a typo cannot touch it.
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
    attrs[0] = 0  # iflag
    attrs[1] = 0  # oflag
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL  # cflag
    attrs[3] = 0  # lflag
    attrs[4] = speed  # ispeed
    attrs[5] = speed  # ospeed
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--boot", type=float, default=10.0,
                    help="seconds to listen before sending (board reboot)")
    ap.add_argument("--send", default=None, help="one line to send (no newline)")
    ap.add_argument("--duration", type=float, default=20.0,
                    help="seconds to listen after sending")
    ap.add_argument("--raw", required=True)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()

    if args.port in FORBIDDEN or args.port not in ALLOWED:
        sys.exit("refusing port %s (allowed: %s)" % (args.port, sorted(ALLOWED)))

    fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    configure(fd, args.baud)
    raw = open(args.raw, "wb")
    log = open(args.log, "w")
    log.write("# port=%s baud=%d boot=%.1fs send=%r duration=%.1fs\n"
              % (args.port, args.baud, args.boot, args.send, args.duration))
    log.flush()

    t0 = time.time()
    sent = args.send is None
    buf = b""

    def pump(until):
        nonlocal buf
        while time.time() < until:
            r, _, _ = select.select([fd], [], [], 0.2)
            if not r:
                continue
            try:
                chunk = os.read(fd, 4096)
            except BlockingIOError:
                continue
            if not chunk:
                continue
            raw.write(chunk)
            raw.flush()
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                log.write("[%8.3f] RX %r\n" % (time.time() - t0, line))
                log.flush()

    pump(t0 + args.boot)

    if not sent:
        payload = (args.send + "\n").encode()
        os.write(fd, payload)
        log.write("[%8.3f] TX %r\n" % (time.time() - t0, payload))
        log.flush()
        sent = True

    pump(time.time() + args.duration)
    if buf:
        log.write("[%8.3f] RX(partial) %r\n" % (time.time() - t0, buf))
    log.write("# done, %d raw bytes\n" % raw.tell())
    log.close()
    raw.close()
    termios.tcflush(fd, termios.TCIOFLUSH)
    os.close(fd)


if __name__ == "__main__":
    main()
