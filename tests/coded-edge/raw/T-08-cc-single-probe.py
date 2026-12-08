#!/usr/bin/env python3
"""T-08 diagnostic: send one real `cc` shard line and watch all three consoles.

The bench broadcasts `cc` and gets nothing back, while `team_ping` (tiny line)
gets 120/120 replies.  This probe takes a byte-exact `cc` line that the bench
actually sent, re-issues it (fresh id), and prints what each board says about
it, so the failure is located: line never reaches the children (H1) or the
children answer and the reply is lost (H2).
"""
import os
import re
import select
import sys
import termios
import time

ROOT = "/dev/cu.usbserial-COORD"
CHILDREN = [("A", "/dev/cu.usbmodem-A"), ("B", "/dev/cu.usbmodem-B")]
LOG = "~/.cline/data/workspaces/chat/learning-loop/mini-team/测试/raw/T-08-dbg-boot.out"


def open_port(path, baud=115200):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    speed = getattr(termios, "B%d" % baud)
    a = termios.tcgetattr(fd)
    a[0] = 0
    a[1] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[3] = 0
    a[4] = speed
    a[5] = speed
    termios.tcsetattr(fd, termios.TCSANOW, a)
    return fd


def main():
    src = None
    with open(LOG, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.search(r">>> (\{\"t\":\"cc\".*)$", line.rstrip("\r\n"))
            if m:
                src = m.group(1)
                break
    if src is None:
        sys.exit("no cc line found in %s" % LOG)
    new_id = int(re.search(r'"i":(\d+)', src).group(1)) + 50000
    line = re.sub(r'"i":\d+', '"i":%d' % new_id, src, count=1)
    print("line %d B, id %d" % (len(line.encode()), new_id), flush=True)

    fds = {"coord": open_port(ROOT)}
    for name, path in CHILDREN:
        fds[name] = open_port(path)
    bufs = {k: "" for k in fds}
    t0 = time.monotonic()
    sent = False
    hits = []
    while time.monotonic() - t0 < 30.0:
        el = time.monotonic() - t0
        if not sent and el >= 4.0:
            os.write(fds["coord"], (line + "\n").encode())
            print(">>> sent at t=%.1fs" % el, flush=True)
            sent = True
        r, _, _ = select.select(list(fds.values()), [], [], 0.05)
        for fd in r:
            who = [k for k, v in fds.items() if v == fd][0]
            try:
                data = os.read(fd, 4096).decode("utf-8", "replace")
            except OSError:
                continue
            bufs[who] += data
            while "\n" in bufs[who]:
                ln, _, bufs[who] = bufs[who].partition("\n")
                ln = ln.rstrip("\r")
                if who == "coord" and ("[route] cc" in ln or '"k":"r"' in ln):
                    hits.append((round(time.monotonic() - t0, 1), who, ln[:150]))
                    print("t=%6.1f %-5s %s" % (time.monotonic() - t0, who, ln[:150]), flush=True)
                elif who != "coord" and ("mesh task" in ln or '"k":"r"' in ln or "cc" in ln and "{" in ln):
                    hits.append((round(time.monotonic() - t0, 1), who, ln[:150]))
                    print("t=%6.1f %-5s %s" % (time.monotonic() - t0, who, ln[:150]), flush=True)
    print("hits=%d" % len(hits), flush=True)
    for fd in fds.values():
        os.close(fd)


if __name__ == "__main__":
    main()
