#!/usr/bin/env python3
"""S2-09 serial helper: open whitelisted ports, capture, send one line.

Usage:
  s209_serial.py listen <A|B|C> <seconds>
  s209_serial.py send <A|B|C> <seconds> <line...>
  s209_serial.py tri <seconds> [line]      # drain, send line on C, capture all three
"""
import os
import select
import sys
import termios
import time

PORTS = {
    "A": "/dev/cu.usbmodem-A",
    "B": "/dev/cu.usbmodem-B",
    "C": "/dev/cu.usbserial-COORD",
}
FORBIDDEN = {"/dev/cu.usbmodem-X"}


def open_port(key):
    path = PORTS[key]
    assert path not in FORBIDDEN
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    sp = getattr(termios, "B115200")
    a = termios.tcgetattr(fd)
    a[0] = 0
    a[1] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[3] = 0
    a[4] = sp
    a[5] = sp
    termios.tcsetattr(fd, termios.TCSANOW, a)
    return fd


def capture(fds, seconds, sink):
    end = time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select(list(fds.values()), [], [], 0.2)
        for fd in r:
            key = [k for k, v in fds.items() if v == fd][0]
            try:
                sink[key] += os.read(fd, 8192)
            except (BlockingIOError, OSError):
                pass


def show(sink, last=12):
    for k, buf in sink.items():
        txt = buf.decode("utf-8", "replace").replace("\r\n", "\n")
        lines = [l for l in txt.split("\n") if l.strip()]
        print("===== %s : %d lines" % (k, len(lines)))
        for l in (lines[-last:] if last else lines):
            print(l[:220])


def reset(fd):
    """Classic ESP reset through the CDC lines: RTS->EN, DTR->GPIO0."""
    import fcntl
    import struct
    TIOCM_DTR = 0x0002
    TIOCM_RTS = 0x0004
    TIOCMSET = 0x8004746D          # macOS termios.h

    def mset(dtr, rts):
        bits = (TIOCM_DTR if dtr else 0) | (TIOCM_RTS if rts else 0)
        fcntl.ioctl(fd, TIOCMSET, struct.pack("i", bits))

    mset(False, True)              # GPIO0 high, EN low
    time.sleep(0.15)
    mset(False, False)             # EN high -> boot
    time.sleep(0.05)


def main():
    cmd = sys.argv[1]
    if cmd == "boot":
        key, secs = sys.argv[2], float(sys.argv[3])
        fd = open_port(key)
        sink = {key: b""}
        reset(fd)
        capture({key: fd}, secs, sink)
        os.close(fd)
        show(sink, 0)
    elif cmd == "listen":
        key, secs = sys.argv[2], float(sys.argv[3])
        fd = open_port(key)
        sink = {key: b""}
        capture({key: fd}, secs, sink)
        os.close(fd)
        show(sink, 0)
    elif cmd == "send":
        key, secs, line = sys.argv[2], float(sys.argv[3]), sys.argv[4]
        fd = open_port(key)
        sink = {key: b""}
        capture({key: fd}, 0.8, sink)          # drain old output
        sink[key] = b""
        os.write(fd, (line + "\n").encode())
        capture({key: fd}, secs, sink)
        os.close(fd)
        show(sink, 30)
    elif cmd == "tri":
        secs = float(sys.argv[2])
        line = sys.argv[3] if len(sys.argv) > 3 else None
        fds = {k: open_port(k) for k in ("A", "B", "C")}
        sink = {k: b"" for k in fds}
        capture(fds, 1.0, sink)
        for k in sink:
            sink[k] = b""
        if line:
            os.write(fds["C"], (line + "\n").encode())
        capture(fds, secs, sink)
        for fd in fds.values():
            os.close(fd)
        show(sink, 12)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
